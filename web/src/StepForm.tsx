/** The form for one step of a workflow. */
import { useId, useRef, useState, type ReactNode } from "react";
import type { Choices, Problem, StepValues } from "./api";
import { OtherSettings } from "./AgentFields";
import { Notes } from "./Field";
import { addressOf } from "./Manage";
import { ChoiceForm } from "./ChoiceForm";
import { asStep, beside, heldUpBy } from "./flow";
import { passes } from "./LinePanel";
import { Receives, Repeats } from "./Sources";
import { allReady, canFollow, connect, disconnect, handlersAfter, inWords, isFirst, lostSources, NAME, removeStep, renameStep, setNext, updateStep, usersOf, type EditedStep } from "./steps";

export interface StepProps {
  step: EditedStep;
  steps: EditedStep[];
  choices: Choices;
  /** Only this step's. */
  problems: Problem[];
  locked: Record<string, string>;
  onChange: (steps: EditedStep[]) => void;
}

export interface Props extends StepProps {
  /** Whether it runs with its group in the file. Most never need that choice. */
  grouped: boolean;
  onRenamed: (name: string) => void;
  onAddAfter: (how?: "branch") => void;
  /** Whether it is being asked if this step should be deleted. */
  asking: boolean;
  onAsk: (asking: boolean) => void;
  onDelete: () => void;
  /** Show the line between two steps. */
  onOpenLine: (from: string, to: string) => void;
  /** A path of a choice that was just added, which gets the focus. */
  startAt?: { path: number } | null;
}

const SETTINGS = ["id", "agent", "handler", "inputs", "foreach", "next", "mode", "on_error", "onError"];

/** The problems with some of a step's settings, or with what is inside them. */
export const problemsWith = (step: StepValues, problems: Problem[], ...settings: string[]) =>
  problems.filter(({ setting }) => settings.some((name) => `${setting}.`.startsWith(`nodes.${step.id}.${name}.`)));

/** Steps whose inputs can't be changed here. */
export const canNotReceive = (steps: EditedStep[], locked: Record<string, string>) =>
  steps.filter(({ was }) => was !== null && locked[`steps.${was}.inputs`]).map(({ id }) => id);

export const StepForm = (props: Props) => (props.step.choice ? <ChoiceForm {...props} /> : <OrdinaryForm {...props} />);

function OrdinaryForm(props: Props) {
  const { step, steps, choices, problems, locked, onChange, onAddAfter } = props;
  const lockedField = (field: string) => locked[`steps.${step.was}.${field}`];
  const set = (values: Partial<StepValues>) => onChange(updateStep(steps, step.id, values));
  const known = new Set(SETTINGS.flatMap((name) => problemsWith(step, problems, name)));
  const possible = canFollow(steps, step.id);
  const follow = steps.map(({ id }) => id).filter((id) => possible.includes(id) || step.next.includes(id));
  const missing = step.next.filter((id) => !follow.includes(id));
  return (
    <section className="detail step-form" aria-labelledby="step-heading">
      <h4 id="step-heading" tabIndex={-1}>{step.id}</h4>
      <Notes id="notes-step" problems={problems.filter((problem) => !known.has(problem))} />
      <NameField {...props} />
      <Does step={step} choices={choices} problems={problemsWith(step, problems, "agent", "handler")} locked={lockedField("agent") ?? lockedField("handler")} set={set} />
      <Repeats {...props} lockedBy={lockedField("repeats")} />
      <Receives {...props} lockedBy={lockedField("inputs")} />
      <Group legend="Then" id="next" problems={problemsWith(step, problems, "next")} locked={lockedField("next")}>
        {!follow.length && !missing.length && <p>Nothing. This is the last step.</p>}
        {[...follow, ...missing].map((id) => (
          <Check
            key={id} label={follow.includes(id) ? id : `${id}, which doesn't exist`} checked={step.next.includes(id)}
            disabled={!!lockedField("next")}
            onChange={() => onChange(missing.includes(id) ? setNext(steps, step.id, step.next.filter((each) => each !== id))
              : (step.next.includes(id) ? disconnect : connect)(steps, step.id, id, !canNotReceive(steps, locked).includes(id)))}
          />
        ))}
        <button type="button" onClick={() => onAddAfter(step.next.length ? "branch" : undefined)}>
          {step.next.length ? "Add another step to follow this" : "Add a step to follow this"}
        </button>
      </Group>
      <Lines {...props} />
      <Group legend="If it fails" id="fails" problems={problemsWith(step, problems, "on_error", "onError")}>
        <Radio name="fails" label="Stop the run" checked={step.stops_run} onChange={() => set({ stops_run: true })} />
        <Radio
          name="fails" label="Carry on" hint="Later steps receive the error message as its output."
          checked={!step.stops_run} onChange={() => set({ stops_run: false })}
        />
      </Group>
      <WhenItRuns {...props} />
      <OtherSettings values={step.others} />
      <Delete {...props} />
    </section>
  );
}

/** Its lines, for those who can't press them in the diagram. */
export function Lines({ step, steps, choices, onOpenLine }: Props) {
  const says = (from: string, to: string) => passes(steps, choices, from, to);
  const before = steps.filter(({ next }) => next.includes(step.id)).map(({ id }) => id);
  const after = step.next.filter((to) => steps.some(({ id }) => id === to));
  if (!before.length && !after.length) return null;
  return (
    <Group legend="Connections" id="lines">
      {before.map((id) => <button key={id} type="button" onClick={() => onOpenLine(id, step.id)}>From {id}: {says(id, step.id)}</button>)}
      {after.map((id) => <button key={id} type="button" onClick={() => onOpenLine(step.id, id)}>To {id}: {says(step.id, id)}</button>)}
    </Group>
  );
}

export function NameField({ step, steps, problems, onChange, onRenamed }: Props) {
  const [typed, setTyped] = useState<string | null>(null); // Only while it can't be used
  const [before, setBefore] = useState(step.id); // What it was called when typing began
  const handlers = handlersAfter(steps, step.id);
  const why = (name: string) => (
    !name ? "Give this step a name."
      : !NAME.test(name) ? "Use up to 60 letters, numbers, “-” and “_”, starting with a letter or number. Spaces aren't allowed."
        : steps.some(({ id }) => id === name && id !== step.id) ? "Another step has this name." : ""
  );
  const rename = (to: string) => {
    if (to === step.id) return;
    onChange(renameStep(steps, step.id, to));
    onRenamed(to);
  };
  const wrong = typed === null ? "" : why(typed);
  const mistakes = wrong
    ? [{ severity: "error" as const, message: wrong, fix: `It is still called ${step.id}.` }] : problemsWith(step, problems, "id");
  return (
    <div className="field">
      <label htmlFor="step-id">Step name</label>
      <input
        id="step-id" autoComplete="off" aria-describedby="notes-step-id" aria-invalid={mistakes.length > 0 || undefined}
        value={typed ?? step.id} onFocus={() => setBefore(step.id)}
        onChange={({ target }) => {
          // Half a name could be another step's, so nothing is renamed to one that can't be used
          const unusable = why(target.value) !== "";
          setTyped(unusable ? target.value : null);
          rename(unusable ? before : target.value);
        }}
      />
      <Notes
        id="notes-step-id" problems={mistakes}
        hint={handlers.length > 0 && !step.choice && `${inWords(handlers)} ${handlers.length > 1 ? "run Python functions" : "runs a Python function"} later, which may look this step up by name. Ask a developer before renaming it.`}
      />
    </div>
  );
}

const WHEN: [StepValues["when"], string, string][] = [
  ["ready", "As soon as it's ready", "Beside any other steps. Later steps still wait for it."],
  ["turn", "In turn", "Never at the same time as another step that runs in turn. Choose this for steps that change the same thing."],
  ["group", "With its group", "Starts with the others that are ready, and the next steps wait for them all."],
];

function WhenItRuns({ step, steps, problems, grouped, onChange }: Props) {
  const choices = useRef<HTMLDivElement>(null);
  const plain = steps.map((each) => asStep(each));
  const late = step.when === "ready" ? heldUpBy(plain, step.id) : [];
  const [inTurn, inGroup] = (["turn", "group"] as const).map((when) => late.filter((id) => steps.find((each) => each.id === id)!.when === when));
  const why = [
    inTurn!.length && `${inWords(inTurn!)} ${inTurn!.length > 1 ? "run" : "runs"} in turn`,
    inGroup!.length && `${inWords(inGroup!)} ${inGroup!.length > 1 ? "run with their" : "runs with its"} group`,
  ].filter(Boolean).join(" and ");
  return (
    <Group
      legend="When it runs" id="mode" problems={problemsWith(step, problems, "mode")}
      hint={!beside(plain, step.id).length && "Nothing else runs at the same time as this step, so either works."}
    >
      <div className="choices" ref={choices}>
        {WHEN.filter(([when]) => when !== "group" || grouped || step.when === when).map(([when, label, hint]) => (
          <Radio
            key={when} name="when" label={label} hint={hint} checked={step.when === when}
            onChange={() => onChange(updateStep(steps, step.id, { when }))}
          />
        ))}
      </div>
      {late.length > 0 && (
        <div className="notice">
          <p>This may start late, because {why}.</p>
          <button
            type="button" onClick={() => {
              onChange(allReady(steps, late));
              choices.current?.querySelector<HTMLElement>(":checked")?.focus(); // This button is about to go
            }}
          >
            Start them all as soon as they're ready
          </button>
        </div>
      )}
    </Group>
  );
}

interface DoesProps {
  step: EditedStep;
  choices: Choices;
  problems: Problem[];
  locked?: string;
  set: (values: Partial<StepValues>) => void;
}

function Does({ step, choices, problems, locked, set }: DoesProps) {
  const { agent, handler } = step;
  const used = choices.handlers.find(({ name }) => name === handler);
  const value = agent !== null ? `agent ${agent}` : handler !== null ? `handler ${handler}` : "";
  const isKnown = agent !== null ? choices.agents.includes(agent) : handler === null || used !== undefined;
  return (
    <div className="field">
      <label htmlFor="step-does">What it does</label>
      <select
        id="step-does" value={value} disabled={!!locked} aria-describedby="notes-step-does"
        aria-invalid={problems.some(({ severity }) => severity === "error") || undefined}
        onChange={({ target }) => {
          const [kind, ...name] = target.value.split(" ");
          const chosen = name.join(" ");
          set({ agent: kind === "agent" ? chosen : null, handler: kind === "handler" ? chosen : null });
        }}
      >
        {!value && <option value="">Choose an agent or a Python function</option>}
        {!isKnown && <option value={value}>{agent ?? handler}</option>}
        <optgroup label="Agents">
          {choices.agents.map((name) => <option key={name} value={`agent ${name}`}>{name}</option>)}
        </optgroup>
        {choices.handlers.length > 0 && (
          <optgroup label="Python functions">
            {choices.handlers.map(({ name, label }) => <option key={name} value={`handler ${name}`}>{label}</option>)}
          </optgroup>
        )}
      </select>
      <Notes
        id="notes-step-does" locked={locked} problems={problems}
        hint={agent !== null && isKnown ? <a href={addressOf("agent", agent)}>How {agent} is set up</a>
          : used?.description ? <span className="lines">{used.description}</span> : undefined}
      />
    </div>
  );
}

/** Whether to ask before deleting a step, as something else uses it. */
export const isUsed = (steps: EditedStep[], id: string) => usersOf(steps, id).length + handlersAfter(steps, id).length > 0
  || alwaysAfter(steps.find((step) => step.id === id)!).length > 0;

/** Steps that a choice decides about, and that would run without it. */
const alwaysAfter = ({ choice, next }: EditedStep) => (choice ? next : []);

export function Delete({ step, steps, locked, asking, onAsk, onDelete }: Props) {
  const users = usersOf(steps, step.id);
  const handlers = handlersAfter(steps, step.id);
  if (!asking) {
    return (
      <button type="button" className="start-aligned" onClick={() => (isUsed(steps, step.id) ? onAsk(true) : onDelete())}>
        Delete step
      </button>
    );
  }
  const left = removeStep(steps, step.id, canNotReceive(steps, locked));
  const before = steps.filter(({ next, choice }) => next.includes(step.id) && !choice).map(({ id }) => id);
  const onlyChoices = !before.length && !isFirst(steps, step.id);
  const lost = users.filter((id) => lostSources(left, id).length);
  const others = users.filter((id) => !lost.includes(id));
  const first = others.filter((id) => isFirst(left, id) || (onlyChoices && step.next.includes(id)));
  const groups: [string[], string][] = [
    [others.filter((id) => !first.includes(id)), before.length ? `will receive ${inWords(before.map((id) => `${id}'s`))} instead` : "won't receive it any more"],
    [first, "will receive the run's message instead"], [lost, "will need something else"],
  ];
  return (
    <section className="notice" aria-label={`Delete ${step.id}`}>
      {groups.filter(([ids]) => ids.length).map(([ids, then]) => (
        <p key={then}>{inWords(ids)} {ids.length > 1 ? "use" : "uses"} its output, and {then}.</p>
      ))}
      {alwaysAfter(step).length > 0 && <p>{inWords(alwaysAfter(step))} will then always run.</p>}
      {handlers.length > 0 && !step.choice && <p>{inWords(handlers)} {handlers.length > 1 ? "run Python functions" : "runs a Python function"}, which may look this step up by name.</p>}
      <div className="buttons">
        <button type="button" className="danger" autoFocus onClick={onDelete}>Delete {step.id}</button>
        <button type="button" onClick={() => onAsk(false)}>Keep it</button>
      </div>
    </section>
  );
}

// ── Controls ─────────────────────────────────────────────────────────────────

interface GroupProps {
  legend?: string;
  id: string;
  hint?: ReactNode;
  locked?: string;
  problems?: Pick<Problem, "severity" | "message" | "fix">[];
  children: ReactNode;
}

export function Group({ legend, id, hint, locked, problems = [], children }: GroupProps) {
  return (
    <fieldset aria-describedby={`notes-step-${id}`}>
      {legend && <legend>{legend}</legend>}
      {children}
      <Notes id={`notes-step-${id}`} hint={hint} locked={locked} problems={problems} />
    </fieldset>
  );
}

interface TickProps {
  label: string;
  hint?: string;
  checked: boolean;
  disabled?: boolean;
  onChange: () => void;
}

export const Check = (props: TickProps) => <Tick type="checkbox" {...props} />;
export const Radio = (props: TickProps & { name: string }) => <Tick type="radio" {...props} />;

function Tick({ label, hint, ...control }: TickProps & { type: string; name?: string }) {
  const id = useId();
  return (
    <label className="tick">
      <input aria-labelledby={`${id}label`} aria-describedby={hint && `${id}hint`} {...control} />
      <span><span id={`${id}label`}>{label}</span>{hint && <span className="quiet" id={`${id}hint`}>{hint}</span>}</span>
    </label>
  );
}
