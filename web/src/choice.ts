/**
 * Choices: steps that send a run one way or another, by what earlier steps found.
 *
 * The words are those of src/agentflow/workflow/choice.py. tests/data/choice_words.json tests both.
 */
import type { Choice, ChoicePath, ChoiceRule, Choices, ResultKind, Source, Test } from "./api";
import { resultsOf } from "./giving";
import { addStep, output, result, RUN, settle, type EditedStep, type Place } from "./steps";

/** The tests that suit each kind of result. Nobody knows the kind under "". */
export const TESTS: Record<ResultKind | "", Test[]> = {
  choice: ["is", "is_not", "left_out"],
  "yes or no": ["is", "left_out"],
  number: ["is", "above", "at_least", "below", "at_most", "left_out"],
  text: ["is", "contains", "left_out"],
  list: ["has_items", "left_out"],
  "": ["is", "is_not", "above", "at_least", "below", "at_most", "contains", "has_items", "left_out"],
};
export const blankRule: ChoiceRule = { source: { name: "", value: "", step: null, artifact: null }, test: "is", values: [], others: {} };

// ── Places ───────────────────────────────────────────────────────────────────

/** Every step that a choice can lead to, once. */
export const placesOf = ({ paths, otherwise }: Choice) => [...new Set([...paths.flatMap(({ to }) => to ?? []), ...(otherwise ?? [])])];

/** Change where each path goes. One that had places and has none left isn't decided any more. */
export function mapPlaces(choice: Choice, change: (places: string[]) => string[]): Choice {
  const all = (places: string[] | null) => {
    if (!places?.length) return places;
    const now = [...new Set(change(places))];
    return now.length ? now : null;
  };
  return { ...choice, paths: choice.paths.map((path) => ({ ...path, to: all(path.to) })), otherwise: all(choice.otherwise) };
}

/** Lead to one more step: by the first path that goes nowhere yet, or else by a new one. */
export function addPlace(choice: Choice, to: string): Choice {
  const index = choice.paths.findIndex((path) => path.to === null);
  if (index >= 0) return { ...choice, paths: choice.paths.map((path, at) => (at === index ? { ...path, to: [to] } : path)) };
  return { ...choice, paths: [...choice.paths, { ...nextPath(choice), to: [to] }] };
}

/** A path to fill in, which looks at the same thing as the last one. */
export function nextPath({ paths }: Choice): ChoicePath {
  return { name: "", when: [{ ...blankRule, source: paths.at(-1)?.when[0]?.source ?? blankRule.source }], to: null, others: {} };
}

export const setChoice = (steps: EditedStep[], id: string, choice: Choice): EditedStep[] =>
  settle(steps.map((step) => (step.id === id ? { ...step, choice, next: placesOf(choice) } : step)));

// ── Words ────────────────────────────────────────────────────────────────────

const COMPARES: Partial<Record<Test, string>> = { above: "above", at_least: "at least", below: "below", at_most: "at most" };
const asText = (value: string | number | boolean) => (typeof value === "boolean" ? (value ? "yes" : "no") : String(value));

/** What a rule looks at, in a few words. */
export const nameOf = ({ step, value, artifact }: Source) =>
  (step === RUN ? "the message" : value.startsWith(`${step}.artifacts.`) && artifact ? artifact : `the output of ${step}`);

const isDecided = ({ source, test, values }: ChoiceRule) =>
  source.value !== "" && test !== "" && (test === "left_out" || (values.length > 0 && values.every((value) => asText(value).trim() !== "")));

function wordsFor({ source, test, values }: ChoiceRule): string {
  const name = nameOf(source);
  if (test === "left_out") return `no ${name.replace(/^the /, "")}`;
  if (test === "has_items") return `has ${values[0] ? "" : "no "}${name}`;
  if (test === "contains") return `contains “${values[0]}”`;
  if (test && COMPARES[test]) return `${name} is ${COMPARES[test]} ${asText(values[0]!)}`;
  // A word says enough by itself. Nobody could tell what "3" or "yes" is about
  const alone = values.every((value) => typeof value === "string" && !["yes", "no"].includes(value.toLowerCase()));
  return `${alone ? "" : `${name} is `}${test === "is" ? "" : "not "}${values.map(asText).join(" or ")}`;
}

/** A path's name, or its rules in short. */
export const labelFor = ({ name, when }: ChoicePath) =>
  name.trim() || (when.length && when.every(isDecided) ? when.map(wordsFor).join(" and ") : "not decided yet");

/** The steps that a choice can lead to, each with what its line says. */
export const labelsOf = (choice: Choice): { to: string; label: string }[] => placesOf(choice).map((to) => ({
  to, label: [...new Set([
    ...choice.paths.filter((path) => path.to?.includes(to)).map(labelFor), ...(choice.otherwise?.includes(to) ? ["otherwise"] : []),
  ])].join(" or "),
}));

// ── Rules ────────────────────────────────────────────────────────────────────

/** What kind of thing a rule looks at, or "" if nobody can tell. */
export function kindOf({ step, value, artifact }: Source, steps: EditedStep[], choices: Choices): ResultKind | "" {
  if (step === null) return "";
  if (value === `${step}.text`) return "text";
  return resultsOf(steps.find(({ id }) => id === step), choices).known.find(({ name }) => name === artifact)?.kind ?? "";
}

function startingValues(test: Test | "", kind: ResultKind | ""): ChoiceRule["values"] {
  if (test === "left_out" || kind === "choice") return [];
  return test === "has_items" || (test === "is" && kind === "yes or no") ? [true] : [""];
}

/** Look at something else. The test stays if it suits that. */
export function withSource(rule: ChoiceRule, source: Source, kind: ResultKind | ""): ChoiceRule {
  const test = rule.test && TESTS[kind].includes(rule.test) ? rule.test : TESTS[kind][0]!;
  return { ...rule, source, test, values: startingValues(test, kind) };
}

/** Compare in another way, with the same values if they can be used. */
export function withTest(rule: ChoiceRule, test: Test, kind: ResultKind | ""): ChoiceRule {
  const sort = (each: Test | "") => (each === "is" || each === "is_not" ? "is" : COMPARES[each as Test] ? "number" : each);
  return { ...rule, test, values: sort(rule.test) === sort(test) ? rule.values : startingValues(test, kind) };
}

/** Add a path for each answer that no path asks about yet. */
export function pathForEach(choice: Choice, source: Source, answers: string[]): Choice {
  const asked = choice.paths.flatMap(({ when }) => when.filter((rule) => rule.source.value === source.value && rule.test === "is").flatMap(({ values }) => values));
  const isBlank = ({ name, when, to }: ChoicePath) => !name && !to && when.every((rule) => !isDecided(rule));
  return {
    ...choice, paths: [
      ...choice.paths.filter((path) => !isBlank(path)),
      ...answers.filter((answer) => !asked.includes(answer)).map((answer): ChoicePath => (
        { name: "", when: [{ ...blankRule, source: { ...source, name: "" }, values: [answer] }], to: null, others: {} })),
    ],
  };
}

// ── Adding one ───────────────────────────────────────────────────────────────

/** Steps that have finished before this one, the nearest first. */
export function nearest(steps: EditedStep[], id: string): EditedStep[] {
  const found: EditedStep[] = [];
  for (let last = [id]; last.length;) {
    const before = steps.filter((step) => !found.includes(step) && step.id !== id && step.next.some((to) => last.includes(to)));
    found.push(...before);
    last = before.map((step) => step.id);
  }
  return found;
}

/** A choice with one path to fill in. It looks at what is most likely to decide it. */
export function newChoice(steps: EditedStep[], id: string, choices: Choices, otherwise: string[] | null): Choice {
  const all = nearest(steps, id).flatMap((step) => resultsOf(step, choices).known.map(({ name, kind }) => ({ source: result(step.id, name, ""), kind })));
  const { source, kind } = all.find((each) => each.kind === "choice") ?? all.find((each) => each.kind === "yes or no")
    ?? { source: output(RUN, ""), kind: "text" as const };
  return { take: "first", paths: [{ name: "", when: [withSource(blankRule, source, kind)], to: null, others: {} }], otherwise };
}

export function addChoice(steps: EditedStep[], place: Place, choices: Choices): { steps: EditedStep[]; added: string } {
  const { steps: made, added } = addStep(steps, place, { choice: true });
  const { otherwise } = made.find(({ id }) => id === added)!.choice!;
  return { steps: setChoice(made, added, newChoice(made, added, choices, otherwise)), added };
}
