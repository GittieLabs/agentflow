/** What steps give back by name. */
import type { Choices, NamedResult } from "./api";
import type { EditedStep } from "./steps";

export const listIn = (step: string, value: string) =>
  (value.startsWith(`${step}.artifacts.`) ? value.slice(`${step}.artifacts.`.length) : null);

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
