/** Earlier states of an edit, and words for what changed between two of them. */
import type { Choice, Source, Values } from "./api";
import { inWords, RUN, type EditedStep } from "./steps";

const MOST = 100;

export interface Change {
  did: string;
  /** The step to show, now that this has happened. */
  step: string | null;
  /** The field that was typed in, if that is all that happened. */
  typing: string | null;
  /** The line that was added. */
  line?: readonly [string, string];
}

interface Entry {
  changes: Values;
  typing: string | null;
}

export interface History {
  past: Entry[];
  future: Entry[];
}

export const NONE: History = { past: [], future: [] };

export const isEqual = (one: unknown, other: unknown) => JSON.stringify(one) === JSON.stringify(other);

/** Remember what there was before a change. Typing in one field counts once, and not at all if it ends where it began. */
export function record({ past }: History, before: Values, after: Values, typing: string | null): History {
  const last = past.at(-1);
  if (typing === null || last?.typing !== typing) return { past: [...past, { changes: before, typing }].slice(-MOST), future: [] };
  return { past: isEqual(last.changes, after) ? past.slice(0, -1) : past, future: [] };
}

/** Go one change back, or forward again. Typing after that is a change of its own. */
export function goBack({ past, future }: History, now: Values): { history: History; changes: Values } {
  const rest = past.slice(0, -1);
  const last = rest.at(-1);
  if (last) rest[rest.length - 1] = { ...last, typing: null };
  return { history: { past: rest, future: [{ changes: now, typing: null }, ...future] }, changes: past.at(-1)!.changes };
}

export const goForward = ({ past, future }: History, now: Values): { history: History; changes: Values } =>
  ({ history: { past: [...past, { changes: now, typing: null }], future: future.slice(1) }, changes: future[0]!.changes });

const SOMETHING: Change = { did: "change the workflow", step: null, typing: null };

/** What was done, as it's said after "Undo:". Steps are as they are while editing. */
export function whatChanged(before: Values, after: Values): Change {
  const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])].filter((key) => !isEqual(before[key], after[key]));
  const [key] = keys;
  if (keys.length !== 1) return SOMETHING;
  if (key === "name" || key === "description") return { did: `change the ${key}`, step: null, typing: key };
  return key === "steps" ? inSteps((before.steps ?? []) as EditedStep[], (after.steps ?? []) as EditedStep[]) : SOMETHING;
}

/** Inputs in the file beside one called "message", which is then the only one that runs use. They stay while it does. */
const unused = ({ inputs, others }: EditedStep): string[] =>
  (inputs.length === 1 && inputs[0]!.name === "message" && inputs[0]!.value ? Object.keys((others["inputs that aren't used"] ?? {}) as object) : []);

/** What to say after a change, if it isn't plain from what was pressed. */
export function whatHappened(before: EditedStep[], after: EditedStep[]): string {
  const going = after.flatMap((step) => {
    const was = before.find((each) => each.was !== null && each.was === step.was);
    const names = was && !unused(step).length ? unused(was) : [];
    return names.length ? [`Runs never used ${inWords(names)} in ${step.id}, and saving removes ${names.length > 1 ? "them" : "it"} from the file.`] : [];
  });
  return [inLines(before, after), ...going].filter(Boolean).join(" ");
}

function inLines(before: EditedStep[], after: EditedStep[]): string {
  const [added, deleted] = [[after, before], [before, after]].map(([some, others]) => (
    some!.length === others!.length + 1 ? whatChanged({ steps: others }, { steps: some }).step : null));
  if (added) return `${added} was added.`;
  if (deleted) return `${deleted} was deleted.`;
  const { line } = whatChanged({ steps: before }, { steps: after });
  const gone = line ? undefined : whatChanged({ steps: after }, { steps: before }).line;
  const [from, to] = line ?? gone ?? [];
  if (!from) return "";
  if (after.find(({ id }) => id === from)?.choice) return line ? `${from} now has a path to ${to}.` : `${from} no longer leads to ${to}.`;
  const [was, is] = [before, after].map((steps) => steps.find(({ id }) => id === to)!);
  const receives = ({ inputs, repeats }: EditedStep) => [...inputs, repeats].some((source) => source?.step === from);
  if (line) {
    if (!receives(is!)) return `${to} now starts after ${from}, but doesn't receive its output.`;
    if (receives(was!)) return `${to} now starts after ${from}, and still receives from it.`;
    const all = is!.inputs.filter(({ step, value }) => value === `${step}.text` && after.some(({ id }) => id === step)).map(({ step }) => step!);
    return `${to} now receives the output of ${inWords(all)}.`;
  }
  if (!receives(was!) || receives(is!)) return `${to} no longer waits for ${from}.`;
  const starts = is!.inputs.some(({ step }) => step === RUN) && !was!.inputs.some(({ step }) => step === RUN);
  return `${to} no longer receives anything from ${from}.${starts ? " It receives the run's message." : ""}`;
}

function inSteps(before: EditedStep[], after: EditedStep[]): Change {
  const without = (steps: EditedStep[], others: EditedStep[]) =>
    steps.filter((step) => !others.some(({ was, id }) => (step.was === null ? was === null && id === step.id : was === step.was)));
  const [added, removed] = [without(after, before), without(before, after)];
  if (after.length === before.length + 1 && added.length === 1) return { did: `add ${added[0]!.id}`, step: added[0]!.id, typing: null };
  if (after.length === before.length - 1 && removed.length === 1) {
    const index = before.indexOf(removed[0]!);
    return { did: `delete ${removed[0]!.id}`, step: (after[index - 1] ?? after[index])?.id ?? null, typing: null };
  }
  if (before.length !== after.length || before.some(({ was }, index) => after[index]!.was !== was)) return SOMETHING;

  const renamed = before.flatMap(({ id }, index) => (after[index]!.id === id ? [] : [index]));
  if (renamed.length) {
    const [index] = renamed as [number];
    const name = after[index]!.id;
    return renamed.length > 1 ? SOMETHING : { did: `rename ${before[index]!.id} to ${name}`, step: name, typing: `name ${index}` };
  }

  const lines = (steps: EditedStep[]) => steps.flatMap(({ id, next }) => next.map((to) => [id, to] as const));
  const only = (some: (readonly [string, string])[], others: (readonly [string, string])[]) =>
    some.filter(([from, to]) => !others.some((other) => other[0] === from && other[1] === to));
  const [was, now] = [lines(before), lines(after)];
  const [drawn, gone] = [only(now, was), only(was, now)];
  // Its lines come and go with its paths. Steps that it leads to may say that they use the run's message
  const chosen = after.flatMap((step, index) => (isEqual(step.choice ?? null, before[index]!.choice ?? null) ? [] : [index]));
  const [one] = chosen;
  if (one !== undefined) {
    const { id, choice } = after[one]!;
    const { choice: old } = before[one]!;
    if (chosen.length > 1 || !choice || !old || [...drawn, ...gone].some(([from]) => from !== id)) return SOMETHING;
    const typed = typedInChoice(old, choice);
    return {
      did: `change how ${id} chooses`, step: id, typing: typed && `choice ${one} ${typed}`,
      ...(drawn.length === 1 && !gone.length && { line: drawn[0]! }),
    };
  }
  if (drawn.length + gone.length > 1) return SOMETHING;
  if (drawn[0]) return { did: `connect ${drawn[0][0]} to ${drawn[0][1]}`, step: drawn[0][1], typing: null, line: drawn[0] };
  if (gone[0]) return { did: `remove the connection from ${gone[0][0]} to ${gone[0][1]}`, step: gone[0][1], typing: null };

  const changed = after.flatMap((step, index) => (isEqual(step, before[index]) ? [] : [index]));
  const [index] = changed;
  return index === undefined || changed.length > 1 ? SOMETHING : inStep(before[index]!, after[index]!, index);
}

function inStep(before: EditedStep, after: EditedStep, index: number): Change {
  const { id } = after;
  const differs = (...names: (keyof EditedStep)[]) => names.some((name) => !isEqual(before[name], after[name]));
  const change = (did: string, typing: string | null = null): Change => ({ did, step: id, typing });
  if (differs("agent", "handler")) return change(`change what ${id} does`);
  if (differs("repeats")) {
    const typed = before.repeats && after.repeats && !differs("inputs") && typedIn(before.repeats, after.repeats);
    return change(`change what ${id} repeats for`, typed ? `repeats ${index} ${typed}` : null);
  }
  if (differs("inputs")) {
    const parts = after.inputs.flatMap((part, number) => (isEqual(part, before.inputs[number]) ? [] : [number]));
    const [part] = parts;
    const typed = before.inputs.length === after.inputs.length && parts.length === 1
      && typedIn(before.inputs[part!]!, after.inputs[part!]!);
    return change(`change what ${id} receives`, typed ? `part ${index} ${part} ${typed}` : null);
  }
  if (differs("when")) return change(`change when ${id} runs`);
  if (differs("stops_run")) return change(`change what happens if ${id} fails`);
  return SOMETHING;
}

/** Which name or value of a choice was typed in, if only one was. */
function typedInChoice(before: Choice, after: Choice): string | null {
  const texts = ({ paths }: Choice) => new Map(paths.flatMap(({ name, when }, path): [string, unknown][] => [
    [`${path} name`, name], ...when.flatMap(({ values }, rule) => (values.length ? values : [""]).map((value, at): [string, unknown] => [`${path} ${rule} ${at}`, value])),
  ]));
  const shape = (choice: Choice) => ({
    ...choice, paths: choice.paths.map((path) => ({ ...path, name: "", when: path.when.map((rule) => ({ ...rule, values: [] })) })),
  });
  const [was, now] = [texts(before), texts(after)];
  const changed = [...now].filter(([place, value]) => was.get(place) !== value);
  const [place, value] = changed[0] ?? [];
  const isText = typeof value !== "boolean" && typeof was.get(place!) !== "boolean";
  return changed.length === 1 && was.size === now.size && isText && isEqual(shape(before), shape(after)) ? place! : null;
}

/** Which text of a source was typed in, if only one was. */
function typedIn(before: Source, after: Source): "name" | "value" | null {
  if (before.step !== after.step || (before.artifact === null) !== (after.artifact === null)) return null;
  if (before.name !== after.name) return before.value === after.value ? "name" : null;
  return after.step === null || after.artifact !== null ? "value" : null;
}
