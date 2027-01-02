/** Changes to a list of steps. Everything here returns new steps, and leaves those it was given alone. */
import type { Source, StepChanges, StepValues } from "./api";
import { addPlace, blankRule, mapPlaces, placesOf } from "./choice";
import { receive, stopReceiving, swap } from "./receives";

/** A step with its changes, and the name it has in the file, or null if it's new. */
export type EditedStep = StepValues & { was: string | null };

export const RUN = "__initial__";
export const ITEM = "__loop__";
export const SO_FAR = "__loop_accumulator__";
const FIELDS = ["id", "agent", "handler", "inputs", "repeats", "next", "when", "stops_run", "choice"] as const;

const source = (step: string, name: string, value: string, artifact: string | null = null): Source =>
  ({ name, value, step, artifact });
export const output = (step: string, name = "message") => source(step, name, `${step}.text`);
export const result = (step: string, artifact: string, name = "message") =>
  source(step, name, `${step}.artifacts.${artifact}`, artifact);
/** The run's message needs no setting when it is all that a first step receives. */
export const theRunsMessage = source(RUN, "message", "");

const BLANK: Omit<EditedStep, "id"> = {
  agent: null, handler: null, inputs: [theRunsMessage], repeats: null, next: [], when: "ready",
  stops_run: true, // Otherwise a later step could take an error for an answer
  others: {}, choice: null, was: null,
};
export const FIRST_STEP: StepChanges = { added: [{ after: null, ...sent({ ...BLANK, id: "step-1" }) }] };

function sent(step: EditedStep): Partial<StepValues> & { id: string } {
  const { was: _, others: __, choice, ...fields } = step;
  return choice ? { id: step.id, choice } : fields;
}

// ── Changes ──────────────────────────────────────────────────────────────────

/** The steps of a file with some changes made. */
export function applyChanges(base: StepValues[], changes: StepChanges | null): EditedStep[] {
  const { changed = {}, added = [], removed = [] } = changes ?? {};
  const steps: EditedStep[] = base.filter(({ id }) => !removed.includes(id))
    .map((step) => ({ ...step, ...changed[step.id], was: step.id }));
  for (const { after, ...fields } of added) {
    const before = steps.findIndex(({ id }) => id === after);
    steps.splice(after === null ? 0 : before < 0 ? steps.length : before + 1, 0, { ...BLANK, ...fields });
  }
  // Where a choice leads is worked out, and it receives nothing
  return steps.map((step) => (step.choice ? { ...step, next: placesOf(step.choice), inputs: [] } : step));
}

/** What has to be sent for a file to have these steps, or null if it has them. */
export function changesFrom(base: StepValues[], steps: EditedStep[]): StepChanges | null {
  const changed: NonNullable<StepChanges["changed"]> = {};
  const added: NonNullable<StepChanges["added"]> = [];
  steps.forEach((step, index) => {
    const old = base.find(({ id }) => id === step.was);
    if (!old) {
      added.push({ after: steps[index - 1]?.id ?? null, ...sent(step) });
      return;
    }
    const fields = FIELDS.filter((name) => !isSame(old, step, name, isFirst(steps, step.id)));
    if (fields.length) changed[old.id] = Object.fromEntries(fields.map((name) => [name, step[name]]));
  });
  const removed = base.map(({ id }) => id).filter((id) => !steps.some(({ was }) => was === id));
  const changes = {
    ...(Object.keys(changed).length && { changed }), ...(added.length && { added }), ...(removed.length && { removed }),
  };
  return Object.keys(changes).length ? changes : null;
}

function isSame(old: StepValues, step: StepValues, name: (typeof FIELDS)[number], first: boolean) {
  if (name === "inputs" && first && hasOnlyTheRunsMessage(old) && hasOnlyTheRunsMessage(step)) return true;
  if (name === "choice") return JSON.stringify(old.choice ?? null) === JSON.stringify(step.choice ?? null);
  if (step.choice && name !== "id") return true; // Worked out from it
  return JSON.stringify(old[name]) === JSON.stringify(step[name]);
}

const hasOnlyTheRunsMessage = ({ inputs }: StepValues) => inputs.length === 1 && inputs[0]!.step === RUN;

/** Steps that were changed here, and that the file doesn't have any more. */
export const gone = (base: StepValues[], changes: StepChanges | null) =>
  Object.keys(changes?.changed ?? {}).filter((name) => !base.some(({ id }) => id === name));

// ── Order ────────────────────────────────────────────────────────────────────

export function reached(from: string, leads: (id: string) => string[]): string[] {
  const found = new Set<string>();
  const waiting = leads(from);
  for (let id = waiting.pop(); id !== undefined; id = waiting.pop()) {
    if (found.has(id)) continue;
    found.add(id);
    waiting.push(...leads(id));
  }
  return [...found];
}

const after = (steps: StepValues[], id: string) =>
  reached(id, (each) => [...(steps.find((step) => step.id === each)?.next ?? [])]);

export const isFirst = (steps: StepValues[], id: string) => !steps.some(({ next }) => next.includes(id));

/** Steps that have always finished before this one starts. */
export const earlier = (steps: StepValues[], id: string) =>
  reached(id, (each) => steps.filter(({ next }) => next.includes(each)).map((step) => step.id))
    .filter((each) => each !== id);

/** Steps that this one can lead to without going round in a loop. */
export const canFollow = (steps: StepValues[], id: string) =>
  steps.map((step) => step.id).filter((other) => other !== id && !after(steps, other).includes(id));

/** Later steps that run a Python function, which may look up other steps by name. */
export function handlersAfter(steps: StepValues[], id: string): string[] {
  const later = after(steps, id);
  return steps.filter((step) => step.handler && step.id !== id && later.includes(step.id)).map((step) => step.id);
}

/** Steps that use this one's output. */
export const usersOf = (steps: StepValues[], id: string) =>
  steps.filter((step) => [...step.inputs, step.repeats, ...rulesOf(step).map(({ source }) => source)].some((from) => from?.step === id))
    .map((step) => step.id);

const rulesOf = ({ choice }: StepValues) => choice?.paths.flatMap(({ when }) => when) ?? [];

/** What a step uses and can't have any more: names of parts, "repeats", or places of rules such as "paths.0.when.1". */
export function lostSources(steps: StepValues[], id: string): string[] {
  const step = steps.find((each) => each.id === id)!;
  const before = earlier(steps, id);
  const isLost = ({ step: from }: Source) => (
    from === null || from === RUN ? false
        : from === ITEM || from === SO_FAR ? !step.repeats : !before.includes(from)
  );
  return [
    ...(step.repeats && (step.repeats.step === RUN || isLost(step.repeats)) ? ["repeats"] : []),
    ...step.inputs.filter(isLost).map(({ name }) => name),
    ...(step.choice?.paths ?? []).flatMap(({ when }, path) => when.flatMap(({ source }, at) => (isLost(source) ? [`paths.${path}.when.${at}`] : []))),
  ];
}

// ── Editing ──────────────────────────────────────────────────────────────────

/** Say that a step uses the run's message, where it can no longer be left unsaid, and give it to new first steps. */
export const settle = (steps: EditedStep[]): EditedStep[] => steps.map((step) => {
  if (step.choice) return step;
  if (isFirst(steps, step.id)) return step.inputs.length ? step : { ...step, inputs: [theRunsMessage] };
  return step.inputs.some((each) => each.step === RUN && !each.value)
    ? { ...step, inputs: step.inputs.map((each) => (each.step === RUN ? output(RUN, each.name) : each)) } : step;
});

export const updateStep = (steps: EditedStep[], id: string, values: Partial<StepValues>): EditedStep[] =>
  steps.map((step) => (step.id === id ? { ...step, ...values } : step));

/** Lead to these steps. A choice takes the others out of its paths, and gets a path for each new one. */
export const setNext = (steps: EditedStep[], id: string, next: string[]) => settle(steps.map((step) => {
  if (step.id !== id) return step;
  if (!step.choice) return { ...step, next };
  const left = mapPlaces(step.choice, (places) => places.filter((to) => next.includes(to)));
  const choice = next.filter((to) => !step.next.includes(to)).reduce(addPlace, left);
  return { ...step, choice, next: placesOf(choice) };
}));

export const inWords = (names: string[]) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`);

/** What a step can be called. */
export const NAME = /^[\p{L}\p{N}][\p{L}\p{M}\p{N}_-]{0,59}$/u;

const withInputs = (steps: EditedStep[], id: string, change: (inputs: Source[]) => Source[]) =>
  steps.map((step) => (step.id === id ? { ...step, inputs: change(step.inputs) } : step));

/** Why a line can't go from one step to another, or nothing. */
export function whyNot(steps: EditedStep[], from: string, to: string): string {
  if (from === to) return "A step can't lead to itself.";
  if (steps.find(({ id }) => id === from)?.next.includes(to)) return `${from} already leads to ${to}.`;
  return canFollow(steps, from).includes(to) ? "" : `${to} already leads to ${from}, so ${from} can't lead back to ${to}.`;
}

/** Lead from one step to another, and pass its output. Without `passes`, this only sets the order. */
export function connect(steps: EditedStep[], from: string, to: string, passes = true): EditedStep[] {
  const [start, end] = [from, to].map((id) => steps.find((step) => step.id === id));
  if (!start || !end || start.next.includes(to) || !canFollow(steps, from).includes(to)) return steps;
  // A first step got the run's message without asking, so this takes its place. A step that repeats for the list has it already
  const first = isFirst(steps, to);
  const received = passes && !start.choice && !end.choice ? withInputs(steps, to, (inputs) => (
    end.repeats?.step !== from ? receive(inputs, from, first) : first ? stopReceiving(inputs, RUN) : inputs)) : steps;
  return setNext(received, from, [...start.next, to]);
}

/** Take a line away, with everything that the second step received from the first. */
export function disconnect(steps: EditedStep[], from: string, to: string, passes = true): EditedStep[] {
  const start = steps.find((step) => step.id === from)!;
  if (!start.next.includes(to)) return steps;
  // Choices pass nothing, so after those alone it would have nothing to go by
  const others = steps.filter(({ id, next }) => id !== from && next.includes(to));
  const instead = others.length > 0 && others.every(({ choice }) => choice) ? [output(RUN)] : [];
  const left = passes && !start.choice ? withInputs(steps, to, (inputs) => {
    const kept = stopReceiving(inputs, from);
    return kept.length || !inputs.length ? kept : instead;
  }) : steps;
  return setNext(left, from, start.next.filter((id) => id !== to));
}

/** Change what a line passes. The part keeps its place, and the name that someone gave it. */
export function pass(steps: EditedStep[], from: string, to: string, what: "output" | "nothing" | { result: string }): EditedStep[] {
  if ([from, to].some((id) => steps.find((step) => step.id === id)?.choice)) return steps;
  if (what === "nothing") return withInputs(steps, to, (inputs) => stopReceiving(inputs, from));
  return withInputs(steps, to, (inputs) => receive(inputs, from, false).map((each) => (
    each.step !== from ? each : what === "output" ? output(from, each.name) : result(from, what.result, each.name))));
}

/** Where a step goes: after another or at the start, between it and those that follow, or only on the line to one of them. */
export interface Place {
  after: string | null;
  before?: string;
  branch?: boolean;
}

export type Does = { agent: string } | { handler: string } | { choice: true };

/**
 * Add a step. Those that now follow it receive its output in place of what they had. `kept` can't be changed here.
 *
 * A choice passes nothing, so they keep what they had, and it leads to them if no path fits.
 */
export function addStep(
  steps: EditedStep[], { after: previous, before: only, branch }: Place, does?: Does, kept: string[] = [],
): { steps: EditedStep[]; added: string } {
  const added = newName(steps, does);
  const before = steps.find(({ id }) => id === previous);
  const next = branch || (before?.choice && only === undefined) ? [] : only !== undefined ? [only]
    : before ? before.next : steps.filter(({ id }) => isFirst(steps, id)).map(({ id }) => id);
  const isChoice = !!does && "choice" in does;
  const step: EditedStep = {
    ...BLANK, id: added, next, inputs: [before ? output(before.choice ? RUN : before.id) : theRunsMessage], ...does,
    ...(isChoice && { inputs: [] }), choice: isChoice
      ? { take: "first", paths: [{ name: "", when: [blankRule], to: null, others: {} }], otherwise: next.length ? next : null } : null,
  };
  const connected = steps.map((each) => {
    if (each === before && each.choice) {
      const choice = only === undefined ? addPlace(each.choice, added) : mapPlaces(each.choice, (places) => places.map((id) => (id === only ? added : id)));
      return { ...each, choice, next: placesOf(choice) };
    }
    if (each === before) {
      return { ...each, next: branch ? [...each.next, added] : only !== undefined ? each.next.map((id) => (id === only ? added : id)) : [added] };
    }
    return !isChoice && next.includes(each.id) && !kept.includes(each.id) ? { ...each, inputs: swap(each.inputs, previous ?? RUN, [added]) } : each;
  });
  connected.splice(before ? steps.indexOf(before) + 1 : 0, 0, step);
  return { steps: settle(connected), added };
}

function newName(steps: EditedStep[], does?: Does): string {
  const wanted = does && ("agent" in does ? does.agent : "handler" in does ? does.handler : "choice");
  const taken = steps.map(({ id }) => id);
  if (wanted && NAME.test(wanted)) return taken.includes(wanted) ? freeName(wanted, taken) : wanted;
  let number = 1;
  while (taken.includes(`step-${number}`)) number++;
  return `step-${number}`;
}

/**
 * Take a step out, and connect the steps on both sides. Its output is replaced by those of the steps before it, or by
 * the run's message if only a choice came before. A path that went there and now has no place isn't decided.
 */
export function removeStep(steps: EditedStep[], id: string, kept: string[] = []): EditedStep[] {
  const { next, choice: removed } = steps.find((step) => step.id === id)!;
  const before = steps.filter((step) => step.id !== id && step.next.includes(id)).map((step) => step.id);
  const left = steps.filter((step) => step.id !== id).map((step) => {
    if (!step.next.includes(id)) return step;
    const sendOn = (places: string[]) => [...new Set(places.flatMap((each) => (each === id ? next.filter((n) => n !== id && n !== step.id) : [each])))];
    if (!step.choice) return { ...step, next: sendOn(step.next) };
    const choice = mapPlaces(step.choice, sendOn);
    return { ...step, choice, next: placesOf(choice) };
  });
  const isChoice = (name: string) => !!steps.find((step) => step.id === name)!.choice;
  return settle(left.map((step) => {
    if (removed || !next.includes(step.id) || kept.includes(step.id)) return step;
    const from = before.filter((each) => each !== step.id && !isChoice(each));
    // Choices pass nothing, so after those alone it would have nothing to go by
    const alone = step.inputs.every((each) => each.step === id) && left.every((each) => each.choice || !each.next.includes(step.id));
    return { ...step, inputs: swap(step.inputs, id, from.length ? from : before.length || alone || isFirst(left, step.id) ? [RUN] : []) };
  }));
}

/** Rename a step everywhere in the workflow. The name must not be another step's. */
export const renameStep = (steps: EditedStep[], id: string, to: string) => renameAll(steps, new Map([[id, to]]));

/** Rename steps all at once, so that two can swap names. */
function renameAll(steps: EditedStep[], names: Map<string, string>): EditedStep[] {
  const now = (id: string) => names.get(id) ?? id;
  const follow = (from: Source): Source => (from.step !== null && names.has(from.step)
    ? { ...from, step: now(from.step), value: now(from.step) + from.value.slice(from.step.length) } : from);
  return steps.map((step) => ({
    ...step, id: now(step.id), next: step.next.map(now), inputs: step.inputs.map(follow),
    repeats: step.repeats && follow(step.repeats),
    ...(step.choice && {
      choice: {
        ...step.choice, otherwise: step.choice.otherwise?.map(now) ?? null, paths: step.choice.paths.map((path) => (
          { ...path, to: path.to?.map(now) ?? null, when: path.when.map((rule) => ({ ...rule, source: follow(rule.source) })) })),
      },
    }),
  }));
}

/** Start some steps as soon as they're ready. */
export const allReady = (steps: EditedStep[], ids: string[]): EditedStep[] =>
  steps.map((step) => (ids.includes(step.id) ? { ...step, when: "ready" } : step));

/** Steps, or changes to one, that version 0.18.0 kept in the tab. It only knew whether a step ran with its group. */
export function converted<Values extends object>(older: Values): Values {
  const { mode, ...others } = ("others" in older ? older.others : {}) as StepValues["others"];
  const isReady = mode === "async";
  return Object.fromEntries(Object.entries(older).map(([name, value]) => (
    name === "parallel" ? ["when", value ? "group" : isReady ? "ready" : "turn"]
      : name === "others" && isReady ? [name, others] : [name, value]))) as Values;
}

// ── When someone else has changed the file ───────────────────────────────────

/** Settings that only make sense together, and how to speak of them. */
const TOGETHER: [(typeof FIELDS)[number][], (id: string) => string][] = [
  [["agent", "handler"], (id) => `what ${id} does`], [["inputs"], (id) => `what ${id} receives`],
  [["repeats"], (id) => `what ${id} repeats for`], [["when"], (id) => `when ${id} runs`],
  [["stops_run"], (id) => `what happens if ${id} fails`], [["choice"], (id) => `how ${id} chooses`],
];

/**
 * Make changes again to a newer file, keeping what someone else did to it.
 *
 * Returns the changes to send, and what a person should know about them.
 */
export function rebase(
  base: StepValues[], changes: StepChanges | null, newer: StepValues[],
): { changes: StepChanges | null; notes: string[] } {
  if (!changes || JSON.stringify(base) === JSON.stringify(newer)) return { changes, notes: [] };
  const notes: string[] = [];
  const removed = changes.removed ?? [];
  const has = (steps: StepValues[], id: string) => steps.some((step) => step.id === id);

  // A name that they have used since can't be used for a step of mine
  let mine = applyChanges(base, changes);
  for (const { id, was } of mine) {
    if (id === was || !has(newer, id) || removed.includes(id) || (changes.changed?.[id]?.id ?? id) !== id) continue;
    const free = freeName(id, [...mine, ...newer].map((step) => step.id));
    mine = renameStep(mine, id, free);
    notes.push(`Someone else added a step called ${id}, so yours is now called ${free}.`);
  }
  for (const id of removed) {
    const theirs = newer.find((step) => step.id === id);
    if (theirs && JSON.stringify(theirs) !== JSON.stringify(base.find((step) => step.id === id))) {
      notes.push(`You deleted ${id}, which someone else has changed.`);
    }
  }

  // Take the same steps out of all three, and use my names, so that only real differences are left
  const names = new Map(mine.flatMap(({ was, id }) => (was !== null && was !== id ? [[was, id] as const] : [])));
  const without = (steps: EditedStep[], ids: string[]) =>
    ids.reduce((left, id) => (has(left, id) ? removeStep(left, id) : left), steps);
  const lost = base.map(({ id }) => id).filter((id) => !has(newer, id) && !removed.includes(id));
  const before = renameAll(without(applyChanges(base, null), [...removed, ...lost]), names);
  const theirs = renameAll(without(applyChanges(newer, null), removed), names);
  const ours = without(mine, lost.map((id) => names.get(id) ?? id));

  const merged = theirs.map((their) => {
    const my = ours.find(({ was }) => was === their.was);
    const old = before.find(({ was }) => was === their.was);
    if (!my || !old) return their;
    if (!my.choice !== !their.choice) { // Deleted, and made again with the same name
      if (JSON.stringify(my) !== JSON.stringify(old)) notes.push(`Someone else made ${my.id} something else, so your changes to it aren't kept.`);
      return their;
    }
    const step = { ...their, next: mergeNext(old.next, my.next, their.next) };
    for (const [fields, words] of TOGETHER) {
      const [was, now, other] = [old, my, their].map((each) => JSON.stringify(fields.map((name) => each[name])));
      if (now === was || now === other) continue;
      Object.assign(step, Object.fromEntries(fields.map((name) => [name, my[name]])));
      if (other !== was) notes.push(`You both changed ${words(my.id)}. Your change is used.`);
    }
    return step;
  });
  ours.forEach((step, index) => {
    if (step.was === null) merged.splice(merged.findIndex(({ id }) => id === ours[index - 1]?.id) + 1, 0, step);
  });

  // A choice is taken from one of us as a whole, so it may lead to a step that the other took away
  const whole = merged.map((step) => {
    if (!step.choice) return step;
    const choice = mapPlaces(step.choice, (places) => places.filter((id) => has(merged, id)));
    return { ...step, choice, next: placesOf(choice) };
  });
  const sending = changesFrom(newer, settle(whole));
  // Changes to steps that they removed are kept, so that a person can be told
  const unusable = Object.entries(changes.changed ?? {}).filter(([id]) => lost.includes(id));
  if (!unusable.length) return { changes: sending, notes };
  return { changes: { ...sending, changed: { ...sending?.changed, ...Object.fromEntries(unusable) } }, notes };
}

/** Their steps, with those that I added and without those that I took away. */
function mergeNext(old: string[], mine: string[], theirs: string[]): string[] {
  if (JSON.stringify(old) === JSON.stringify(theirs)) return mine;
  const added = mine.filter((id) => !old.includes(id));
  return [...new Set([...added, ...theirs.filter((id) => mine.includes(id) || !old.includes(id))])];
}

function freeName(id: string, taken: string[]): string {
  const stem = id.replace(/-\d+$/, "").slice(0, 50);
  let number = 2;
  while (taken.includes(`${stem}-${number}`)) number++;
  return `${stem}-${number}`;
}
