/** Changes to a list of steps. Everything here returns new steps, and leaves those it was given alone. */
import type { Source, StepChanges, StepValues } from "./api";

/** A step with its changes, and the name it has in the file, or null if it's new. */
export type EditedStep = StepValues & { was: string | null };

export const RUN = "__initial__";
export const ITEM = "__loop__";
export const SO_FAR = "__loop_accumulator__";
const FIELDS = ["id", "agent", "handler", "inputs", "repeats", "next", "parallel", "stops_run"] as const;

const source = (step: string, name: string, value: string, artifact: string | null = null): Source =>
  ({ name, value, step, artifact });
export const output = (step: string, name = "message") => source(step, name, `${step}.text`);
export const result = (step: string, artifact: string, name = "message") =>
  source(step, name, `${step}.artifacts.${artifact}`, artifact);
/** The run's message needs no setting when it is all that a first step receives. */
export const theRunsMessage = source(RUN, "message", "");

const BLANK: Omit<EditedStep, "id"> = {
  agent: null, handler: null, inputs: [theRunsMessage], repeats: null, next: [], parallel: false,
  stops_run: true, // Otherwise a later step could take an error for an answer
  others: {}, was: null,
};
export const FIRST_STEP: StepChanges = { added: [{ after: null, ...sent({ ...BLANK, id: "step-1" }) }] };

function sent(step: EditedStep): Pick<StepValues, (typeof FIELDS)[number]> {
  const { was: _, others: __, ...fields } = step;
  return fields;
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
  return steps;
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
  return JSON.stringify(old[name]) === JSON.stringify(step[name]);
}

const hasOnlyTheRunsMessage = ({ inputs }: StepValues) => inputs.length === 1 && inputs[0]!.step === RUN;

/** Steps that were changed here, and that the file doesn't have any more. */
export const gone = (base: StepValues[], changes: StepChanges | null) =>
  Object.keys(changes?.changed ?? {}).filter((name) => !base.some(({ id }) => id === name));

// ── Order ────────────────────────────────────────────────────────────────────

function reached(from: string, leads: (id: string) => string[]): string[] {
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
  steps.filter((step) => [...step.inputs, step.repeats].some((from) => from?.step === id)).map((step) => step.id);

/** The parts of what a step receives that it can't have any more, and "repeats" if that is one. */
export function lostSources(steps: StepValues[], id: string): string[] {
  const step = steps.find((each) => each.id === id)!;
  const before = earlier(steps, id);
  const first = isFirst(steps, id);
  const isLost = ({ step: from }: Source) => (
    from === null ? false
      : from === RUN ? !first
        : from === ITEM || from === SO_FAR ? !step.repeats : !before.includes(from)
  );
  return [
    ...(step.repeats && (step.repeats.step === RUN || isLost(step.repeats)) ? ["repeats"] : []),
    ...step.inputs.filter(isLost).map(({ name }) => name),
  ];
}

// ── Editing ──────────────────────────────────────────────────────────────────

/** Say that a step uses the run's message, where it can no longer be left unsaid, and give it to new first steps. */
const settle = (steps: EditedStep[]): EditedStep[] => steps.map((step) => {
  if (isFirst(steps, step.id)) return step.inputs.length ? step : { ...step, inputs: [theRunsMessage] };
  return step.inputs.some((each) => each.step === RUN && !each.value)
    ? { ...step, inputs: step.inputs.map((each) => (each.step === RUN ? output(RUN, each.name) : each)) } : step;
});

export const updateStep = (steps: EditedStep[], id: string, values: Partial<StepValues>): EditedStep[] =>
  steps.map((step) => (step.id === id ? { ...step, ...values } : step));

export const setNext = (steps: EditedStep[], id: string, next: string[]) => settle(updateStep(steps, id, { next }));

/**
 * Add a step after another, or before all of them. It goes between that step and those that
 * follow it, unless it starts a branch.
 */
export function addStep(
  steps: EditedStep[], previous: string | null, how: "between" | "branch" = "between",
): { steps: EditedStep[]; added: string } {
  const taken = new Set(steps.map(({ id }) => id));
  let number = 1;
  while (taken.has(`step-${number}`)) number++;
  const added = `step-${number}`;
  const before = steps.find(({ id }) => id === previous);
  const next = before ? before.next : steps.filter(({ id }) => isFirst(steps, id)).map(({ id }) => id);
  const step: EditedStep = {
    ...BLANK, id: added, next: how === "branch" ? [] : next, inputs: [before ? output(before.id) : theRunsMessage],
  };
  const connected = before
    ? updateStep(steps, before.id, { next: how === "branch" ? [...before.next, added] : [added] }) : [...steps];
  connected.splice(before ? steps.indexOf(before) + 1 : 0, 0, step);
  return { steps: settle(connected), added };
}

/** Take a step out, and connect the steps on both sides. What used its output has lost it. */
export function removeStep(steps: EditedStep[], id: string): EditedStep[] {
  const { next } = steps.find((step) => step.id === id)!;
  return settle(steps.filter((step) => step.id !== id).map((step) => (
    step.next.includes(id)
      ? { ...step, next: [...new Set(step.next.flatMap((each) => (each === id ? next.filter((n) => n !== id && n !== step.id) : [each])))] }
      : step
  )));
}

/** Rename a step everywhere in the workflow. The name must not be another step's. */
export function renameStep(steps: EditedStep[], id: string, to: string): EditedStep[] {
  const follow = (from: Source): Source =>
    (from.step === id ? { ...from, step: to, value: to + from.value.slice(id.length) } : from);
  return steps.map((step) => ({
    ...step,
    id: step.id === id ? to : step.id,
    next: step.next.map((each) => (each === id ? to : each)),
    inputs: step.inputs.map(follow),
    repeats: step.repeats && follow(step.repeats),
  }));
}
