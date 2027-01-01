/** What a step receives, and the list it repeats for. */
import { useRef } from "react";
import type { Choices, NamedResult, Source } from "./api";
import { Notes } from "./Field";
import type { FindFlaw } from "./flow";
import { moved, useListFocus } from "./focus";
import { Check, Group, problemsWith, type StepProps } from "./StepForm";
import { addressOf } from "./Manage";
import { isGiven, nameFor } from "./receives";
import { KINDS } from "./Returns";
import {
  earlier, isFirst, ITEM, lostSources, output, result, RUN, SO_FAR, theRunsMessage, updateStep, type EditedStep,
} from "./steps";

type Props = StepProps & { lockedBy?: string };

/** Which choice a source is. One that the form doesn't know is "other". */
function choiceOf({ step, value }: Source): string {
  if (step === null) return "text";
  if (step === RUN) return !value || value === `${RUN}.text` ? RUN : "other";
  if (step === ITEM || step === SO_FAR) return value === `${step}.text` ? step : "other";
  if (value === `${step}.text`) return `output ${step}`;
  const list = listIn(step, value);
  return list !== null && !list.includes(".") ? `result ${step}` : "other";
}

export const listIn = (step: string, value: string) =>
  (value.startsWith(`${step}.artifacts.`) ? value.slice(`${step}.artifacts.`.length) : null);

const describe = ({ step, value }: Source) => (
  step === RUN ? "the run's message" : step === ITEM ? "the current item" : step === SO_FAR ? "the results so far"
    : value === `${step}.text` ? `the output of ${step}` : value
);

/** Why a source can't be used any more. */
function whyLost(source: Source, steps: EditedStep[]): string {
  if (source.step === RUN) return "Only the first steps of a workflow receive the run's message.";
  if (source.step === ITEM || source.step === SO_FAR) return "This only exists while a step repeats.";
  return steps.some(({ id }) => id === source.step)
    ? `This used ${describe(source)}, which may not have finished by then.`
    : `This used ${describe(source)}, which isn't in this workflow any more.`;
}

/** What a step gives back by name, and whether that is certain to be all. */
export function resultsOf(step: EditedStep | undefined, choices: Choices): { known: NamedResult[]; certain: boolean } {
  if (step?.repeats) return { known: [{ name: "results", kind: "list" }], certain: true };
  if (step?.handler) {
    const used = choices.handlers.find(({ name }) => name === step.handler);
    if (used?.results) return { known: used.results, certain: true };
    return { known: (used?.lists ?? []).map((name) => ({ name, kind: "list" })), certain: false }; // Made in past runs
  }
  if (!step?.agent) return { known: [], certain: true };
  const isKnown = Object.hasOwn(choices.results, step.agent);
  return { known: isKnown ? choices.results[step.agent]! : [], certain: isKnown };
}

const areLists = (results: NamedResult[]) => results.filter(({ kind }) => kind === "list");

/** Looks for named results that can't be what they are used for. */
export const findFlaws = (steps: EditedStep[], choices: Choices): FindFlaw => ({ step, artifact }, isList) => {
  const from = steps.find(({ id }) => id === step);
  if (!from || artifact === null) return "";
  const { known, certain } = resultsOf(from, choices);
  const found = known.find(({ name }) => name === artifact);
  if (!certain || (from.repeats && artifact === "error_index")) return ""; // That is the item that failed
  return !found ? "doesn't exist" : isList && found.kind !== "list" ? "isn't a list" : "";
};

/** Steps that have finished, in the order they are listed. */
const before = (steps: EditedStep[], id: string) => {
  const done = earlier(steps, id);
  return steps.map((step) => step.id).filter((each) => done.includes(each));
};

export function Receives({ step, steps, choices, problems, onChange, lockedBy }: Props) {
  const { inputs } = step;
  const first = isFirst(steps, step.id);
  const done = before(steps, step.id);
  const lost = lostSources(steps, step.id);
  const { list, changed } = useListFocus<HTMLUListElement>();

  /** A single part that was given a name in the file, which the agent is shown. */
  const hasOwnName = inputs.length === 1 && inputs[0]!.name !== "message";
  const set = (next: Source[]) => {
    const [only] = next;
    // One source is the message itself. Several become parts of it, each with a name
    const all = next.length === 1 && !hasOwnName
      ? [only!.step === RUN && first ? theRunsMessage : { ...only!, name: "message" }]
      : next.map((each) => (each.step === RUN ? output(RUN, each.name) : each));
    onChange(updateStep(steps, step.id, { inputs: all }));
  };
  const replace = (index: number, source: Source) => {
    const others = inputs.filter((_, each) => each !== index);
    const old = inputs[index]!;
    const name = inputs.length === 1 ? old.name : isGiven(old) ? old.name : nameFor(source, others);
    set(inputs.map((each, at) => (at === index ? { ...source, name } : each)));
  };
  const add = () => {
    const unused = [...done].reverse().find((id) => !inputs.some((each) => each.step === id));
    const made = unused ? output(unused) : { name: "", value: "", step: null, artifact: null };
    const now = inputs.length === 1 && !hasOwnName ? [{ ...inputs[0]!, name: nameFor(inputs[0]!, []) }] : inputs;
    set([...now, { ...made, name: nameFor(made, now) }]);
  };
  const move = (from: number, by: number) => {
    set(moved(inputs, from, from + by));
    changed(by < 0 ? "up" : "down", from + by);
  };

  const several = inputs.length > 1 || hasOwnName;
  const own = (source: Source) => problemsWith(step, problems, `inputs.${source.name}`);
  const inRows = new Set(inputs.flatMap(own));
  return (
    <Group
      legend="Receives" id="inputs" locked={lockedBy}
      problems={problemsWith(step, problems, "inputs").filter((problem) => !inRows.has(problem))}
      hint={several && "Each part is given to the step under its name, in this order."}
    >
      {!inputs.length && <p>Nothing.{step.handler && " A Python function can still look at earlier steps."}</p>}
      <ul className="choices" ref={list}>
        {inputs.map((source, index) => (
          <li key={index} className="source">
            {several && (
              <div className="above">
                <div>
                  <label htmlFor={`part-${index}`}>Name of part {index + 1}</label>
                  <input
                    id={`part-${index}`} autoComplete="off" value={source.name} disabled={!!lockedBy}
                    onChange={({ target }) => set(inputs.map((each, at) => (at === index ? { ...each, name: target.value } : each)))}
                  />
                </div>
                {!lockedBy && (
                  <span className="move">
                    <button type="button" aria-label={`Move part ${index + 1} up`} disabled={index === 0} onClick={() => move(index, -1)}>↑</button>
                    <button type="button" aria-label={`Move part ${index + 1} down`} disabled={index === inputs.length - 1} onClick={() => move(index, 1)}>↓</button>
                  </span>
                )}
              </div>
            )}
            <OneSource
              id={`source-${index}`} label={several ? `Part ${index + 1} comes from` : "Comes from"} source={source}
              {...{ step, steps, choices, done, first }} locked={!!lockedBy}
              problems={lost.includes(source.name)
                ? [{ severity: "error", message: whyLost(source, steps), fix: "Choose something else." }] : own(source)}
              onChange={(next) => (next ? replace(index, next) : set([]))} alone={!several}
            />
            {several && !lockedBy && (
              <button type="button" className="plain" onClick={() => set(inputs.filter((_, at) => at !== index))}>Remove part {index + 1}</button>
            )}
          </li>
        ))}
      </ul>
      {!lockedBy && <button type="button" onClick={add}>{inputs.length ? "Add another source" : "Add a source"}</button>}
    </Group>
  );
}

interface OneProps {
  id: string;
  label: string;
  source: Source;
  step: EditedStep;
  steps: EditedStep[];
  choices: Choices;
  done: string[];
  first: boolean;
  /** Whether it is all that the step receives. */
  alone: boolean;
  locked: boolean;
  problems: Parameters<typeof Notes>[0]["problems"];
  /** Given nothing if the step should receive nothing. */
  onChange: (source: Source | null) => void;
}

function OneSource({ id, label, source, step, steps, choices, done, first, alone, locked, problems, onChange }: OneProps) {
  const chosen = choiceOf(source);
  const find = (name: string) => steps.find((each) => each.id === name);
  const hasNames = (name: string) => {
    const { known, certain } = resultsOf(find(name), choices);
    return known.length > 0 || !certain;
  };
  const offered: [string, string][] = [
    ...(first ? [[RUN, "The run's message"]] as [string, string][] : []),
    ...(step.repeats ? [[ITEM, "The current item"], [SO_FAR, "The results so far"]] as [string, string][] : []),
    ...done.map((each): [string, string] => [`output ${each}`, `The output of ${each}`]),
    ...done.filter((each) => chosen === `result ${each}` || hasNames(each)).map((each): [string, string] => [`result ${each}`, `A named result of ${each}`]),
    ["text", "Fixed text"],
    ...(alone && !first ? [["nothing", "Nothing"]] as [string, string][] : []),
  ];
  const known = offered.some(([value]) => value === chosen);
  const notes = `notes-${id}`;
  const wrong = problems.some(({ severity }) => severity === "error") || undefined;
  const choose = (choice: string) => {
    const [kind, ...rest] = choice.split(" ");
    const from = rest.join(" ");
    onChange(
      choice === "nothing" ? null
        : choice === "text" ? { name: "", value: "", step: null, artifact: null }
          : kind === "result" ? result(from, resultsOf(find(from), choices).known[0]?.name ?? "")
            : output(kind === "output" ? from : choice),
    );
  };
  const from = source.step ?? "";
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={known ? chosen : "kept"} disabled={locked} aria-describedby={notes} aria-invalid={wrong} onChange={({ target }) => choose(target.value)}>
        {!known && <option value="kept">{chosen === "other" ? `As written: ${source.value}` : `Was ${describe(source)}`}</option>}
        {offered.map(([value, words]) => <option key={value} value={value}>{words}</option>)}
      </select>
      {chosen === "text" && (
        <>
          <label htmlFor={`${id}-text`}>Text</label>
          <textarea
            id={`${id}-text`} rows={3} value={source.value} disabled={locked} aria-describedby={notes} aria-invalid={wrong}
            onChange={({ target }) => onChange({ ...source, value: target.value })}
          />
        </>
      )}
      {known && chosen.startsWith("result ") && (
        <ResultName
          id={`${id}-result`} label="Name of the result" notes={notes} locked={locked} value={listIn(from, source.value)!}
          source={find(from)} {...{ steps, choices }} onChange={(name) => onChange(result(from, name))}
        />
      )}
      <Notes id={notes} problems={problems} />
    </div>
  );
}

interface ResultNameProps {
  id: string;
  label: string;
  notes: string;
  value: string;
  locked: boolean;
  /** The step that gives it back. */
  source: EditedStep | undefined;
  steps: EditedStep[];
  choices: Choices;
  /** Whether it has to be a list. */
  isList?: boolean;
  onChange: (name: string) => void;
}

/** One of the results that a step gives back. Its name is typed if nobody can tell what they are. */
export function ResultName({ id, label, notes, value, locked, source, steps, choices, isList = false, onChange }: ResultNameProps) {
  const { known, certain } = resultsOf(source, choices);
  if (certain) {
    const offered = isList ? areLists(known) : known;
    const flaw = findFlaws(steps, choices)({ step: source?.id ?? null, artifact: value }, isList);
    return (
      <>
        <label htmlFor={id}>{label}</label>
        <select id={id} value={value} disabled={locked} aria-describedby={notes} aria-invalid={flaw !== "" || undefined} onChange={({ target }) => onChange(target.value)}>
          {!offered.some(({ name }) => name === value) && (
            <option value={value}>{!value ? "Choose one" : flaw ? `${value} (${flaw})` : value}</option>
          )}
          {offered.map(({ name, kind }) => <option key={name} value={name}>{name} ({KINDS[kind]})</option>)}
        </select>
      </>
    );
  }
  return (
    <>
      <label htmlFor={id}>{label}</label>
      <input id={id} autoComplete="off" value={value} list={`${id}-known`} disabled={locked} aria-describedby={notes} onChange={({ target }) => onChange(target.value)} />
      <datalist id={`${id}-known`}>{known.map(({ name }) => <option key={name} value={name} />)}</datalist>
      <p className="quiet">{known.length ? `It has made ${known.map(({ name }) => name).join(", ")} before.`
        : source?.handler ? "The step's Python code decides this name. Ask its developer if you don't know it."
          : "The step's agent can't be found, so this name can't be checked."}</p>
    </>
  );
}

export function Repeats({ step, steps, choices, problems, onChange, lockedBy }: Props) {
  const { repeats } = step;
  const done = before(steps, step.id);
  const lost = lostSources(steps, step.id).includes("repeats");
  const list = repeats && listIn(repeats.step ?? "", repeats.value);
  const find = (id: string) => steps.find((each) => each.id === id);
  const listsOf = (from: string) => areLists(resultsOf(find(from), choices).known);
  const repeatFor = (from: string, name?: string) => result(from, name ?? listsOf(from)[0]?.name ?? "", "");
  const source = find(repeats?.step ?? "");
  const hasNone = source !== undefined && resultsOf(source, choices).certain && !listsOf(source.id).length;
  // What was there before the last change, so that changing it back loses nothing
  const earlierInputs = useRef<Source[] | null>(null);
  const earlierList = useRef<Source | null>(null);
  const each = [output(ITEM)];
  const toggle = () => {
    if (repeats) {
      earlierList.current = repeats;
      const untouched = JSON.stringify(step.inputs) === JSON.stringify(each);
      onChange(updateStep(steps, step.id, {
        repeats: null, ...(untouched && earlierInputs.current && { inputs: earlierInputs.current }),
      }));
      return;
    }
    const usesItem = step.inputs.some((from) => from.step === ITEM || from.step === SO_FAR);
    if (!usesItem) earlierInputs.current = step.inputs;
    const inputs = usesItem ? step.inputs : each;
    if (earlierList.current && done.includes(earlierList.current.step ?? "")) {
      onChange(updateStep(steps, step.id, { repeats: earlierList.current, inputs }));
      return;
    }
    // The closest step that is known to make a list, or else the closest
    const closest = [...done].reverse();
    const from = closest.find((id) => listsOf(id).length) ?? closest.find((id) => !resultsOf(find(id), choices).certain) ?? closest[0]!;
    onChange(updateStep(steps, step.id, { repeats: repeatFor(from), inputs }));
  };
  return (
    <Group
      id="repeats" locked={lockedBy}
      hint={!repeats && !done.length ? "Only a step that follows another can repeat." : undefined}
      problems={lost ? [{ severity: "error", message: whyLost(repeats!, steps), fix: "Choose another list." }] : problemsWith(step, problems, "foreach")}
    >
      <Check
        label="Repeat for each item in a list" hint="The step runs once for each, and its results make a new list."
        checked={repeats !== null} disabled={!!lockedBy || (!repeats && !done.length)} onChange={toggle}
      />
      {repeats && (
        <div className="field">
          <label htmlFor="repeats-from">Step that makes the list</label>
          <select
            id="repeats-from" value={repeats.step ?? ""} disabled={!!lockedBy} aria-describedby="notes-step-repeats"
            onChange={({ target }) => onChange(updateStep(steps, step.id, { repeats: repeatFor(target.value) }))}
          >
            {!done.includes(repeats.step ?? "") && <option value={repeats.step ?? ""}>{repeats.step ?? repeats.value}</option>}
            {[...done].sort((a, b) => Number(!listsOf(a).length) - Number(!listsOf(b).length)).map((id) => <option key={id}>{id}</option>)}
          </select>
          {list === null && <p>As written: {repeats.value}</p>}
          {list !== null && !(hasNone && !list) && (
            <ResultName
              id="repeats-list" label="Name of the list" notes="notes-step-repeats" value={list} locked={!!lockedBy}
              isList {...{ source, steps, choices }}
              onChange={(name) => onChange(updateStep(steps, step.id, { repeats: repeatFor(repeats.step ?? "", name) }))}
            />
          )}
          {hasNone && (
            <p>
              {source.id} doesn't give back a list. {source.agent
                ? <><a href={addressOf("agent", source.agent)}>Add one on its agent's page</a>.</>
                : source.handler && "Its Python code decides that, so ask its developer."}
            </p>
          )}
          {resultsOf({ ...step, repeats: null }, choices).known.length > 0 && (
            <p className="quiet">This step repeats, so it gives back one list, with the output of each repetition.</p>
          )}
        </div>
      )}
    </Group>
  );
}
