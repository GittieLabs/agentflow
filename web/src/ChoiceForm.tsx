/** The form for a choice. It takes the place of a step's form. */
import { useEffect, useRef, useState } from "react";
import type { Choice, ChoicePath, ChoiceRule, Problem, ResultKind, Source, Test } from "./api";
import { OtherSettings } from "./AgentFields";
import { kindOf, labelFor, nearest, nameOf, nextPath, pathForEach, setChoice, TESTS, withSource, withTest } from "./choice";
import { Notes } from "./Field";
import { moved, useListFocus } from "./focus";
import { listIn, resultsOf } from "./giving";
import { KINDS } from "./Returns";
import { whyLost } from "./Sources";
import { Check, Delete, Group, Lines, NameField, problemsWith, Radio, type Props } from "./StepForm";
import { canFollow, lostSources, output, result, RUN } from "./steps";

type Value = ChoiceRule["values"][number];
type ForRule = Props & { rule: ChoiceRule; id: string; isLocked: boolean; set: (rule: ChoiceRule) => void };

const setting = (step: { id: string }, problems: Problem[], name: string) => problemsWith(step as Props["step"], problems, name);
const mistake = (message: string) => ({ severity: "error" as const, message, fix: null });

export function ChoiceForm(props: Props) {
  const { step, steps, choices, problems, locked, onChange, onAddAfter, startAt } = props;
  const choice = step.choice!;
  const why = locked[`steps.${step.was}.choice`];
  const { list, changed } = useListFocus<HTMLOListElement>();
  const [said, setSaid] = useState("");
  const set = (values: Partial<Choice>) => onChange(setChoice(steps, step.id, { ...choice, ...values }));
  const setPath = (index: number, path: ChoicePath) => set({ paths: choice.paths.map((each, at) => (at === index ? path : each)) });
  useEffect(() => {
    if (startAt) list.current?.children[startAt.path]?.querySelector("select")?.focus();
  }, [startAt, list]);

  const own = (name: string) => setting(step, problems, name);
  const before = nearest(steps, step.id);
  const given = before.map((each) => ({ each, ...resultsOf(each, choices) }));
  const agent = before.find((each) => each.agent && choices.agents.includes(each.agent))?.agent;
  const noNames = given.every(({ known, certain }) => certain && !known.length);

  // A result that is one of a list, with answers that no path asks about
  const asked = choice.paths.flatMap(({ when }) => when.map(({ source }) => source))
    .find((source) => kindOf(source, steps, choices) === "choice");
  const answers = asked ? answersOf(asked, props) : [];
  const filled = asked && pathForEach(choice, asked, answers);
  const hasMore = filled && filled.paths.filter(({ to }) => to === null).length > choice.paths.filter(({ to }) => to === null).length;

  const move = (from: number, by: number) => {
    const words = labelFor(choice.paths[from]!);
    set({ paths: moved(choice.paths, from, from + by) });
    setSaid(`${words === "not decided yet" ? "It" : words} is now path ${from + by + 1}.`);
    changed(by < 0 ? "up" : "down", from + by);
  };
  const add = () => {
    const path = nextPath(choice);
    const [rule] = path.when as [ChoiceRule];
    set({ paths: [...choice.paths, { ...path, when: [withSource(rule, rule.source, kindOf(rule.source, steps, choices))] }] });
    changed("added", choice.paths.length);
  };
  const inPaths = new Set(choice.paths.flatMap((_, index) => own(`paths.${index}`)));
  const known = new Set([...["id", "choose", "paths", "otherwise"].flatMap(own)]);
  return (
    <section className="detail step-form choice-form" aria-labelledby="step-heading">
      <h4 id="step-heading" tabIndex={-1}>{step.id}</h4>
      <Notes id="notes-step" hint="A choice sends the run one way or another, by what earlier steps found. It uses no model." locked={why} problems={problems.filter((problem) => !known.has(problem))} />
      <NameField {...props} />
      <Group legend="Take" id="take" problems={own("choose")}>
        <Radio name="take" label="The first path that fits" checked={choice.take === "first"} disabled={!!why} onChange={() => set({ take: "first" })} />
        <Radio name="take" label="Every path that fits" hint="Those after it run at the same time." checked={choice.take === "every"} disabled={!!why} onChange={() => set({ take: "every" })} />
      </Group>
      {noNames && (
        <div className="notice">
          <p>
            {before.length > 0 ? "No earlier step gives back named results to choose by." : "No step comes before this, so it can only look at the run's message."}{" "}
            {agent && <><a href={`#/edit/agent/${encodeURIComponent(agent)}`}>Add one on {agent}'s page</a>.</>}
          </p>
        </div>
      )}
      <ol className="paths" ref={list} aria-label="Paths">
        {choice.paths.map((path, index) => (
          <li key={index}>
            <OnePath
              {...props} path={path} index={index} isLocked={!!why} last={choice.paths.length - 1}
              set={(next) => setPath(index, next)} onMove={(by) => move(index, by)}
              onRemove={() => { set({ paths: choice.paths.filter((_, at) => at !== index) }); changed("removed", index); }}
            />
          </li>
        ))}
      </ol>
      <p role="status" className={said ? "quiet" : "announce"}>{said}</p>
      <Notes id="notes-step-paths" problems={own("paths").filter((problem) => !inPaths.has(problem))} />
      {!why && (
        <div className="buttons">
          <button type="button" onClick={add}>Add a path</button>
          {hasMore && <button type="button" onClick={() => onChange(setChoice(steps, step.id, filled))}>Add a path for each answer of {nameOf(asked!)}</button>}
          <button type="button" onClick={() => onAddAfter()}>
            {choice.paths.some(({ to }) => to === null) ? "Add a step for the next path" : "Add a step on a new path"}
          </button>
        </div>
      )}
      <Group legend="Otherwise" id="otherwise" problems={choice.otherwise === null ? [mistake("Choose what happens if no path fits.")] : own("otherwise")}>
        <GoesTo {...props} id="otherwise" to={choice.otherwise} isLocked={!!why} set={(otherwise) => set({ otherwise })} />
      </Group>
      <Lines {...props} />
      <OtherSettings values={step.others} />
      <Delete {...props} />
    </section>
  );
}

interface PathProps extends Props {
  path: ChoicePath;
  index: number;
  last: number;
  isLocked: boolean;
  set: (path: ChoicePath) => void;
  onMove: (by: number) => void;
  onRemove: () => void;
}

function OnePath({ path, index, last, isLocked, set, onMove, onRemove, ...props }: PathProps) {
  const { step, steps, problems, choices } = props;
  const number = index + 1;
  const own = (name: string) => setting(step, problems, `paths.${index}.${name}`);
  const inParts = new Set([...path.when.flatMap((_, at) => own(`when.${at}`)), ...own("to"), ...own("name")]);
  const setRule = (at: number, rule: ChoiceRule) => set({ ...path, when: path.when.map((each, place) => (place === at ? rule : each)) });
  const another = () => {
    const source = path.when.at(-1)?.source ?? output(RUN, "");
    set({ ...path, when: [...path.when, withSource({ source, test: "is", values: [], others: {} }, source, kindOf(source, steps, choices))] });
  };
  return (
    <fieldset className="path">
      <legend>Path {number}</legend>
      {!isLocked && last > 0 && (
        <span className="move">
          <button type="button" aria-label={`Move path ${number} up`} disabled={index === 0} onClick={() => onMove(-1)}>↑</button>
          <button type="button" aria-label={`Move path ${number} down`} disabled={index === last} onClick={() => onMove(1)}>↓</button>
          <button type="button" className="remove" aria-label={`Remove path ${number}`} onClick={onRemove}>Remove</button>
        </span>
      )}
      {path.when.map((rule, at) => (
        <Rule
          key={at} {...props} rule={rule} isLocked={isLocked} id={`path-${index}-${at}`} word={at ? "And" : "When"} set={(next) => setRule(at, next)}
          lost={lostSources(steps, step.id).includes(`paths.${index}.when.${at}`)} mistakes={own(`when.${at}`)}
          onRemove={path.when.length > 1 && !isLocked ? () => set({ ...path, when: path.when.filter((_, place) => place !== at) }) : undefined}
          removes={`Remove rule ${at + 1}`}
        />
      ))}
      {!isLocked && <button type="button" className="plain" onClick={another}>{path.when.length ? "And another rule" : "Add a rule"}</button>}
      <GoesTo {...props} id={`path-${index}`} to={path.to} isLocked={isLocked} set={(to) => set({ ...path, to })} />
      <Notes
        id={`notes-path-${index}`}
        problems={[
          ...(path.to === null ? [mistake("Choose where this path goes.")] : own("to")),
          ...setting(step, problems, `paths.${index}`).filter((problem) => !inParts.has(problem)),
        ]}
      />
      <div className="field">
        <label htmlFor={`path-${index}-name`}>Name on its line (optional)</label>
        <input
          id={`path-${index}-name`} autoComplete="off" value={path.name} disabled={isLocked} placeholder={path.name ? undefined : labelFor({ ...path, name: "" })}
          onChange={({ target }) => set({ ...path, name: target.value })}
        />
        <Notes id={`notes-path-${index}-name`} problems={own("name")} />
      </div>
    </fieldset>
  );
}

// ── Where it goes ────────────────────────────────────────────────────────────

const NOTHING = " nothing"; // No step can be called this
const UNDECIDED = " undecided";

function GoesTo({ step, steps, id, to, isLocked, set }: Props & { id: string; to: string[] | null; isLocked: boolean; set: (to: string[]) => void }) {
  const [more, setMore] = useState(false);
  const possible = canFollow(steps, step.id);
  const places = to ?? [];
  const follow = steps.map((each) => each.id).filter((name) => possible.includes(name) || places.includes(name));
  const left = follow.filter((name) => !places.includes(name));
  const shown: string[] = !to ? [UNDECIDED] : !to.length ? [NOTHING] : more && left.length ? [...to, UNDECIDED] : to;
  const choose = (index: number, value: string) => {
    setMore(false);
    if (value === NOTHING) set(index ? places.filter((_, at) => at !== index) : []);
    else if (value !== UNDECIDED) set([...places.slice(0, index), value, ...places.slice(index + 1)]);
  };
  return (
    <div className="field goes-to">
      {shown.map((place, index) => (
        <div key={index}>
          <label htmlFor={`${id}-to-${index}`}>{index ? "And to" : "Goes to"}</label>
          <select id={`${id}-to-${index}`} value={place} disabled={isLocked} aria-invalid={place === UNDECIDED && !index ? true : undefined} onChange={({ target }) => choose(index, target.value)}>
            {place === UNDECIDED && <option value={UNDECIDED}>Choose one</option>}
            {follow.filter((name) => name === place || !places.includes(name) || (shown.length === 1)).map((name) => <option key={name}>{name}</option>)}
            {place !== UNDECIDED && place !== NOTHING && !follow.includes(place) && <option value={place}>{place}, which doesn't exist</option>}
            {(index > 0 || shown.length === 1) && <option value={NOTHING}>{index ? "No other step" : "Nothing more"}</option>}
          </select>
        </div>
      ))}
      {!isLocked && places.length > 0 && left.length > 0 && !more && (
        <button type="button" className="plain" onClick={() => setMore(true)}>Also to another step</button>
      )}
    </div>
  );
}

// ── Rules ────────────────────────────────────────────────────────────────────

interface RuleProps extends ForRule {
  word: string;
  lost: boolean;
  mistakes: Problem[];
  removes: string;
  onRemove?: () => void;
}

const SAID: Record<Test, string> = {
  is: "is", is_not: "is not", above: "is above", at_least: "is at least", below: "is below", at_most: "is at most", contains: "contains",
  has_items: "has items", left_out: "was left out",
};

function Rule({ word, lost, mistakes, removes, onRemove, ...props }: RuleProps) {
  const { rule, id, isLocked, steps, choices, set } = props;
  const { source, test, values } = rule;
  const kind = kindOf(source, steps, choices);
  const notes = `notes-${id}`;
  // A list has items or none, which is one choice for a person
  const tests = [...new Set([...TESTS[kind], ...(test ? [test] : [])])].flatMap((each) => (each === "has_items" ? ["has_items", "has_no_items"] : [each]));
  const chosen = test === "has_items" && !values[0] ? "has_no_items" : test;
  const choose = (next: string) => set(next === "has_items" || next === "has_no_items"
    ? { ...rule, test: "has_items", values: [next === "has_items"] } : withTest(rule, next as Test, kind));
  const isWhole = source.step !== null && source.value === `${source.step}.text` && source.step !== RUN;
  return (
    <div className="rule" role="group" aria-label={word}>
      <span className="word" aria-hidden="true">{word}</span>
      <LooksAt {...props} notes={notes} lost={lost} />
      <div className="field">
        <label htmlFor={`${id}-test`}>Rule</label>
        <select id={`${id}-test`} value={chosen} disabled={isLocked} aria-describedby={notes} onChange={({ target }) => choose(target.value)}>
          {!test && <option value="">Choose one</option>}
          {tests.map((each) => (
            <option key={each} value={each}>{each === "has_no_items" ? "has no items" : each === "is" && kind === "text" ? "is exactly" : SAID[each as Test]}</option>
          ))}
        </select>
      </div>
      <Compared {...props} kind={kind} notes={notes} />
      {onRemove && <button type="button" className="plain" onClick={onRemove}>{removes}</button>}
      <Notes
        id={notes} hint={test === "contains" && isWhole && "It also fits “not a refund”. A named result is safer."}
        problems={lost ? [{ severity: "error", message: whyLost(source, steps), fix: "Choose something else." }] : mistakes}
      />
    </div>
  );
}

/** What a rule looks at: a named result, a whole output, or the run's message. */
function LooksAt({ step, steps, choices, rule, id, isLocked, set, notes, lost }: ForRule & { notes: string; lost: boolean }) {
  const { source } = rule;
  const offered = nearest(steps, step.id).filter((each) => !each.choice).map((each) => ({ each, ...resultsOf(each, choices) }));
  const named = offered.flatMap(({ each, known }) => known.map(({ name, kind }) => ({ source: result(each.id, name, ""), words: `${name} from ${each.id} (${KINDS[kind].toLowerCase()})` })));
  // Nobody can tell what these give back, so a name can be typed
  const unsure = offered.filter(({ certain }) => !certain).map(({ each }) => ({ key: `named ${each.id}`, source: result(each.id, "", ""), words: `A named result of ${each.id}` }));
  const whole = [...offered.map(({ each }) => ({ source: output(each.id, ""), words: `The output of ${each.id}` })), { source: output(RUN, ""), words: "The run's message" }];
  const all = [...named.map((one) => ({ ...one, key: one.source.value })), ...unsure, ...whole.map((one) => ({ ...one, key: one.source.value }))];
  const typed = source.step !== null && !named.some((one) => one.source.value === source.value) && unsure.some(({ key }) => key === `named ${source.step}`)
    ? listIn(source.step, source.value) : null;
  const key = typed !== null ? `named ${source.step}` : source.value;
  const isOffered = all.some((one) => one.key === key);
  const look = (next: Source) => set(withSource(rule, next, kindOf(next, steps, choices)));
  return (
    <div className="field looks-at">
      <label htmlFor={`${id}-source`}>Look at</label>
      <select
        id={`${id}-source`} value={isOffered ? key : "kept"} disabled={isLocked} aria-describedby={notes} aria-invalid={lost || undefined}
        onChange={({ target }) => look(all.find((one) => one.key === target.value)!.source)}
      >
        {!isOffered && <option value="kept">{!source.value ? "Choose one" : `${lost ? "Was " : ""}${source.step === null ? source.value : `${nameOf(source)}${source.artifact ? ` from ${source.step}` : ""}`}`}</option>}
        {all.map((one) => <option key={one.key} value={one.key}>{one.words}</option>)}
      </select>
      {typed !== null && (
        <>
          <label htmlFor={`${id}-name`}>Name of the result</label>
          <input id={`${id}-name`} autoComplete="off" value={typed} disabled={isLocked} aria-describedby={notes} onChange={({ target }) => set({ ...rule, source: result(source.step!, target.value, "") })} />
          <p className="quiet">The step's code or agent decides this name.</p>
        </>
      )}
    </div>
  );
}

const answersOf = ({ step, artifact }: Source, { steps, choices }: Pick<Props, "steps" | "choices">) =>
  resultsOf(steps.find(({ id }) => id === step), choices).known.find(({ name }) => name === artifact)?.choices ?? [];

/** What the result is compared with. */
function Compared({ kind, notes, ...props }: ForRule & { kind: ResultKind | ""; notes: string }) {
  const { rule, id, isLocked, set } = props;
  const { test, values } = rule;
  const setValues = (next: Value[]) => set({ ...rule, values: next });
  const shared = { disabled: isLocked, "aria-describedby": notes };
  if (!test || test === "left_out" || test === "has_items") return null;
  const isList = test === "is" || test === "is_not";
  if (isList && kind === "choice") {
    const answers = answersOf(rule.source, props);
    return (
      <div className="field answers" role="group" aria-label="Answers">
        {[...answers, ...values.map(String).filter((value) => !answers.includes(value))].map((answer) => (
          <Check
            key={answer} label={answers.includes(answer) ? answer : `${answer}, which isn't an answer`} checked={values.map(String).includes(answer)} disabled={isLocked}
            onChange={() => setValues(values.map(String).includes(answer) ? values.filter((value) => String(value) !== answer) : [...values, answer])}
          />
        ))}
      </div>
    );
  }
  if (isList && kind === "yes or no" && values.length < 2) {
    const [value] = values;
    const isYes = value === true || String(value).toLowerCase() === "yes";
    const isNo = value === false || String(value).toLowerCase() === "no";
    return (
      <div className="field">
        <label htmlFor={`${id}-value`}>Answer</label>
        <select id={`${id}-value`} value={isYes ? "yes" : isNo ? "no" : "kept"} {...shared} onChange={({ target }) => setValues([target.value === "yes"])}>
          {!isYes && !isNo && <option value="kept">{value === undefined ? "Choose one" : String(value)}</option>}
          <option value="yes">Yes</option>
          <option value="no">No</option>
        </select>
      </div>
    );
  }
  const isNumber = kind === "number" || !(isList || test === "contains");
  const shown = values.length ? values : [""];
  const change = (index: number, value: Value) => setValues(shown.map((each, at) => (at === index ? value : each)));
  const word = isNumber ? "Number" : "Text";
  return (
    <div className="field values">
      {shown.map((value, index) => (
        <div key={index}>
          <Typed id={`${id}-value-${index}`} label={shown.length > 1 ? `${word} ${index + 1}` : word} value={value} {...{ isNumber, isLocked, notes }} onChange={(next) => change(index, next)} />
          {shown.length > 1 && !isLocked && (
            <button type="button" className="plain" onClick={() => setValues(shown.filter((_, at) => at !== index))}>Remove {word.toLowerCase()} {index + 1}</button>
          )}
        </div>
      ))}
      {isList && !isLocked && <button type="button" className="plain" onClick={() => setValues([...shown, ""])}>Or another {word.toLowerCase()}</button>}
    </div>
  );
}

const NUMBER = /^-?(\d+\.?\d*|\.\d+)$/;

interface TypedProps {
  id: string;
  label: string;
  value: Value;
  isNumber: boolean;
  isLocked: boolean;
  notes: string;
  onChange: (value: Value) => void;
}

function Typed({ id, label, value, isNumber, isLocked, notes, onChange }: TypedProps) {
  const read = (text: string): Value => (isNumber && NUMBER.test(text.trim()) ? Number(text) : text);
  const typed = useRef(String(value)); // As it was typed, such as "2." on the way to "2.5"
  const text = read(typed.current) === value ? typed.current : String(value);
  const isWrong = isNumber && typeof value !== "number" && text.trim() !== "";
  return (
    <>
      <label htmlFor={id}>{label}</label>
      <input
        id={id} autoComplete="off" inputMode={isNumber ? "decimal" : undefined} value={text} disabled={isLocked} aria-describedby={`${notes} ${id}-wrong`} aria-invalid={isWrong || undefined}
        onChange={({ target }) => {
          typed.current = target.value;
          onChange(read(target.value));
        }}
      />
      <Notes id={`${id}-wrong`} problems={isWrong ? [mistake("Write a number, such as 100 or 2.5.")] : []} />
    </>
  );
}
