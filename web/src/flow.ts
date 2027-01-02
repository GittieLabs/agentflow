/** What a workflow's lines carry, and what its steps wait for. Nothing here draws anything. */
import type { From, Step } from "./api";
import { labelsOf } from "./choice";
import { ITEM, reached, RUN, SO_FAR, type EditedStep } from "./steps";

/** A connection from one step to the next. */
export interface Line {
  from: string;
  to: string;
  /** What is passed, or nothing if it only sets the order, or null if the run didn't record it. */
  carries: string[] | null;
  /** While editing: what is wrong with some of those, by name. */
  flaws?: Record<string, string>;
  /** When it is taken, if it comes from a choice. */
  label?: string;
}

export const OUTPUT = "output";
const NOT_STEPS = [RUN, ITEM, SO_FAR];

const sources = (step: Step): From[] => [...(step.inputs ?? []), ...(step.repeats_for ? [step.repeats_for] : [])];
const before = (steps: Step[], id: string) =>
  reached(id, (each) => steps.filter(({ next }) => next.includes(each)).map((step) => step.id));

/** What a step receives from another, or null if the run didn't record it. */
export const carried = (from: string, to: Step): string[] | null => (to.inputs
  ? [...new Set(sources(to).filter(({ step }) => step === from).map(({ artifact }) => artifact ?? OUTPUT))] : null);

/** How to say what a line carries. */
export const inFull = (name: string, flaws: Line["flaws"] = {}) =>
  (!name ? "a result without a name" : Object.hasOwn(flaws, name) ? `${name}, which ${flaws[name]}` : name);

/** What is wrong with what a step receives from another. */
export const flawsIn = (from: string, to: Step): Record<string, string> => Object.fromEntries(
  sources(to).filter(({ step, flaw }) => step === from && flaw).map(({ artifact, flaw }) => [artifact!, flaw!]));

export function lines(steps: Step[]): Line[] {
  return steps.flatMap(({ id, next, choice }) => [...new Set(next)].flatMap((to): Line[] => {
    const following = steps.find((step) => step.id === to);
    if (!following) return [];
    if (choice) return [{ from: id, to, carries: [], label: choice.lines.find((line) => line.to === to)?.label ?? "" }];
    const flaws = flawsIn(id, following);
    return [{ from: id, to, carries: carried(id, following), ...(Object.keys(flaws).length && { flaws }) }];
  }));
}

/** Steps that this one receives something from, without a line to it. */
export function fartherBack(steps: Step[], id: string): string[] {
  const used = sources(steps.find((step) => step.id === id)!).map(({ step }) => step);
  return steps.filter((step) => used.includes(step.id) && !NOT_STEPS.includes(step.id) && !step.next.includes(id))
    .map((step) => step.id);
}

/** How many steps lead straight to this one. It starts after all of them. */
export const waitsFor = (steps: Step[], id: string) => steps.filter(({ next }) => next.includes(id)).length;

/** Steps that are neither before nor after this one, so that they could run at the same time. */
export function beside(steps: Step[], id: string): string[] {
  const earlier = before(steps, id);
  return steps.map((step) => step.id)
    .filter((other) => other !== id && !earlier.includes(other) && !before(steps, other).includes(id));
}

/**
 * Steps that could make this one start late. The engine waits for steps that run in turn, or with
 * a group, before it starts any that have become ready. tests/test_timing.py checks that it does.
 */
export function heldUpBy(steps: Step[], id: string): string[] {
  if (!waitsFor(steps, id)) return [];
  const others = beside(steps, id);
  return steps.filter((step) => others.includes(step.id) && step.when !== undefined && step.when !== "ready")
    .map((step) => step.id);
}

/** What to say about a step in the diagram and the list. */
export function marks(steps: Step[], id: string): string[] {
  const step = steps.find((each) => each.id === id)!;
  const waits = waitsFor(steps, id);
  const farther = fartherBack(steps, id).length;
  const overlaps = step.when && step.when !== "ready" && beside(steps, id).length;
  return [
    ...(step.repeats ? [step.repeats_for?.artifact ? `For each of ${step.repeats_for.artifact}` : "Repeats"] : []),
    ...(waits > 1 ? [`Waits for ${waits}`] : []),
    ...(farther ? [`+${farther} more source${farther > 1 ? "s" : ""}`] : []),
    ...(overlaps ? [step.when === "turn" ? "In turn" : "With its group"] : []),
  ];
}

/** Says what is wrong with a source, if anything. */
export type FindFlaw = (source: From, isList: boolean) => string;

/** A step being edited, as the diagram takes it. */
export function asStep({ id, agent, handler, repeats, next, inputs, when, choice }: EditedStep, flawOf: FindFlaw = () => ""): Step {
  const from = ({ step, artifact }: From, isList = false): From => {
    const flaw = flawOf({ step, artifact }, isList);
    return { step, artifact, ...(flaw && { flaw }) };
  };
  return {
    id, agent, handler, next, when, repeats: repeats !== null, repeats_for: repeats && from(repeats, true),
    inputs: inputs.map((source) => ({ name: source.name, ...from(source) })),
    ...(choice && { choice: { take: choice.take, lines: labelsOf(choice) } }),
  };
}
