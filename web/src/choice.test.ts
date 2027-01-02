import { describe, expect, it, test } from "vitest";
import SUITABLE from "../../tests/data/choice_tests.json";
import WORDS from "../../tests/data/choice_words.json";
import type { Choice, ChoicePath, ChoiceRule, Choices, ResultKind, StepValues } from "./api";
import { addChoice, blankRule, kindOf, labelsOf, newChoice, pathForEach, placesOf, setChoice, TESTS, withSource, withTest } from "./choice";
import { asStep, lines, marks } from "./flow";
import { whatChanged, whatHappened } from "./history";
import { labelOf, layout } from "./layout";
import {
  addStep, applyChanges, changesFrom, connect, converted, disconnect, lostSources, output, pass, rebase, removeStep, renameStep, result, RUN, setNext,
  updateStep, usersOf, whyNot, type EditedStep,
} from "./steps";

const MESSAGE = { name: "message", value: "", step: RUN, artifact: null };
const step = (id: string, next: string[] = [], from: string | null = null, more: Partial<StepValues> = {}): StepValues => ({
  id, agent: "writer", handler: null, inputs: from === null ? [MESSAGE] : [output(from)], repeats: null, next, when: "ready",
  stops_run: true, others: {}, choice: null, ...more,
});
const TEAM = result("sort", "team", "");
const rule = (test: ChoiceRule["test"], ...values: ChoiceRule["values"]): ChoiceRule => ({ source: TEAM, test, values, others: {} });
const path = (answer: string, to: string[] | null, name = ""): ChoicePath => ({ name, when: [rule("is", answer)], to, others: {} });
const choosing = (...[paths, otherwise]: [ChoicePath[], string[] | null]): Choice => ({ take: "first", paths, otherwise });
const which = (choice: Choice): StepValues =>
  step("which", placesOf(choice), null, { agent: null, inputs: [], choice });

/** sort leads to a choice between refund and fix, or reply, where all of them end. */
const SUPPORT = [
  step("sort", ["which"], null, { agent: "sorter" }),
  which(choosing([path("billing", ["refund"]), path("technical", ["fix", "reply"])], ["reply"])),
  step("refund", ["reply"], RUN), step("fix", ["reply"], RUN), step("reply", [], null, { inputs: [output("refund", "refund"), output("fix", "fix")] }),
];
const LINE = [step("sort", ["reply"], null, { agent: "sorter" }), step("reply", [], "sort")];
const CHOICES = {
  handlers: [{ name: "count", label: "Count", description: "", lists: ["rows"], results: null }], agents: ["sorter", "writer"],
  results: { sorter: [{ name: "amount", kind: "number" }, { name: "team", kind: "choice", choices: ["billing", "technical"] }, { name: "sure", kind: "yes or no" }], writer: [] },
} as unknown as Choices;

const open = (base: StepValues[]) => applyChanges(base, null);
const find = (steps: EditedStep[], id: string) => steps.find((each) => each.id === id)!;
const choiceIn = (steps: EditedStep[], id = "which") => find(steps, id).choice!;
const places = (steps: EditedStep[], id = "which") => [...choiceIn(steps, id).paths.map(({ to }) => to), choiceIn(steps, id).otherwise];

/** What is sent must lead back to what is shown, and no place may lead nowhere. */
function there(base: StepValues[], edited: EditedStep[]) {
  const sent = JSON.parse(JSON.stringify(changesFrom(base, edited)));
  expect(applyChanges(base, sent)).toEqual(edited);
  for (const { id, next, choice } of edited) {
    if (choice) expect(next, id).toEqual(placesOf(choice));
    for (const to of next) expect(edited.map((each) => each.id)).toContain(to);
  }
  return sent;
}

// ── Words ────────────────────────────────────────────────────────────────────

test.each(WORDS)("says it as Python does: $about", ({ node, lines: wanted }) => {
  const asList = (value: unknown) => (Array.isArray(value) ? value : [value]);
  const paths = (node.paths as { name?: string; when: Record<string, unknown>[]; to: string[] }[]).map(({ name = "", when, to }) => ({
    name, to, others: {}, when: when.map(({ value, ...rest }) => {
      const [test, values] = Object.entries(rest)[0]!;
      const [from, kind, artifact] = String(value).split(".");
      return {
        source: { name: "", value, step: from, artifact: kind === "artifacts" ? artifact : null }, test, values: test === "left_out" ? [] : asList(values), others: {},
      } as ChoiceRule;
    }),
  }));
  expect(labelsOf({ take: node.choose as Choice["take"], paths, otherwise: node.otherwise })).toEqual(wanted);
});

test("offers the tests that Python has", () => expect(TESTS).toEqual(SUITABLE));

test("says when a path isn't decided yet", () => {
  const blank = { name: "", when: [rule("is")], to: ["a"], others: {} };
  expect(labelsOf(choosing([blank, { ...blank, when: [], to: ["b"] }, { ...blank, when: [rule("above", ""), rule("is", "x")], to: ["c"] }], null)))
    .toEqual([{ to: "a", label: "not decided yet" }, { to: "b", label: "not decided yet" }, { to: "c", label: "not decided yet" }]);
});

// ── In the diagram ───────────────────────────────────────────────────────────

describe("in the diagram", () => {
  const plain = open(SUPPORT).map((each) => asStep(each));
  it("each line says when it is taken, and carries nothing", () => {
    expect(lines(plain).filter(({ from }) => from === "which")).toEqual([
      { from: "which", to: "refund", carries: [], label: "billing" }, { from: "which", to: "fix", carries: [], label: "technical" },
      { from: "which", to: "reply", carries: [], label: "technical or otherwise" }]);
    expect(plain[1]!.choice).toEqual({ take: "first", lines: labelsOf(choiceIn(open(SUPPORT))) });
    expect(marks(plain, "which")).toEqual([]);
  });
  it("its words have more room than what other lines pass", () => {
    const long = setChoice(open(SUPPORT), "which", choosing([path("something quite long indeed", ["refund"])], ["reply"]));
    const line = layout(long.map((each) => asStep(each))).lines.find(({ to }) => to === "refund")!;
    expect(labelOf(line)).toBe("something quite long indeed");
    expect(line.points.at(-1)!.x - line.points[0]!.x).toBeGreaterThan(170);
  });
});

// ── Adding ───────────────────────────────────────────────────────────────────

describe("adding a choice", () => {
  it("on a line takes its place, and the line becomes otherwise", () => {
    const { steps, added } = addChoice(open(LINE), { after: "sort", before: "reply" }, CHOICES);
    expect(added).toBe("choice");
    expect(find(steps, "sort").next).toEqual(["choice"]);
    expect(places(steps, added)).toEqual([null, ["reply"]]);
    expect(find(steps, "reply").inputs).toEqual([output("sort")]);
    expect(there(LINE, steps)).toEqual({
      changed: { sort: { next: ["choice"] } }, added: [{ id: "choice", after: "sort", choice: choiceIn(steps, added) }] });
  });
  it("after a step with two lines sends both on", () => {
    const base = [step("sort", ["a", "b"]), step("a", [], "sort"), step("b", [], "sort")];
    expect(places(addChoice(open(base), { after: "sort" }, CHOICES).steps, "choice")).toEqual([null, ["a", "b"]]);
  });
  it("as another branch, or at the end, isn't decided", () => {
    expect(places(addChoice(open(LINE), { after: "sort", branch: true }, CHOICES).steps, "choice")).toEqual([null, null]);
    expect(places(addChoice(open(LINE), { after: "reply" }, CHOICES).steps, "choice")).toEqual([null, null]);
  });
  it("at the start leaves the run's message to those that had it", () => {
    const { steps } = addChoice(open(LINE), { after: null }, CHOICES);
    expect(places(steps, "choice")).toEqual([null, ["sort"]]);
    expect(find(steps, "sort").inputs).toEqual([output(RUN)]);
    expect(lostSources(steps, "sort")).toEqual([]);
    expect(choiceIn(steps, "choice").paths[0]!.when[0]).toEqual({ source: output(RUN, ""), test: "is", values: [""], others: {} });
  });
  it("starts from the nearest result that is one of a list, then yes or no, then the run's message", () => {
    const first = (steps: StepValues[], id: string) => newChoice(open(steps), id, CHOICES, null).paths[0]!.when[0]!;
    const later = [step("sort", ["write"], null, { agent: "sorter" }), step("write", ["c"], "sort"), step("c", [], "write")];
    expect(first(later, "c")).toEqual({ source: TEAM, test: "is", values: [], others: {} });
    const near = [step("old", ["sort"], null, { agent: "sorter" }), ...later.slice(0, 1).map((each) => ({ ...each, next: ["c"] })), step("c", [], "sort")];
    expect(first(near, "c").source).toEqual(TEAM);
    const only = { ...CHOICES, results: { ...CHOICES.results, sorter: CHOICES.results.sorter!.filter(({ name }) => name !== "team") } };
    expect(newChoice(open(later), "c", only, null).paths[0]!.when[0]).toEqual({ source: result("sort", "sure", ""), test: "is", values: [true], others: {} });
    expect(first([step("write", ["c"]), step("c", [], "write")], "c").source.step).toBe(RUN);
  });
  it("has a name that is free", () => {
    const one = addChoice(open(LINE), { after: "sort", before: "reply" }, CHOICES).steps;
    expect(addChoice(one, { after: "reply" }, CHOICES).added).toBe("choice-2");
  });
});

describe("adding a step to a choice", () => {
  it("after it adds a path, and gives the step the run's message", () => {
    const { steps, added } = addStep(open(SUPPORT), { after: "which" }, { agent: "writer" });
    expect(places(steps)).toEqual([["refund"], ["fix", "reply"], [added], ["reply"]]);
    expect(choiceIn(steps).paths[2]!.when).toEqual([{ ...rule("is"), values: [] }]);
    expect(find(steps, added)).toMatchObject({ next: [], inputs: [output(RUN)] });
    there(SUPPORT, steps);
  });
  it("on a line takes that place in each path that had it", () => {
    const { steps, added } = addStep(open(SUPPORT), { after: "which", before: "reply" }, { agent: "writer" });
    expect(places(steps)).toEqual([["refund"], ["fix", added], [added]]);
    expect(find(steps, added).next).toEqual(["reply"]);
    expect(find(steps, "reply").inputs).toEqual(SUPPORT[4]!.inputs);
    there(SUPPORT, steps);
  });
  it("uses a path that goes nowhere yet", () => {
    const base = open([step("sort", ["which"]), which(choosing([path("a", null), path("b", null)], null))]);
    const { steps, added } = addStep(base, { after: "which" });
    expect(places(steps)).toEqual([[added], null, null]);
    expect(places(connect(steps.concat({ ...step("x"), was: null }), "which", "x"))).toEqual([[added], ["x"], null]);
  });
});

// ── Lines ────────────────────────────────────────────────────────────────────

describe("lines", () => {
  it("one drawn from a choice adds a path, and passes nothing", () => {
    const base = [...SUPPORT, step("extra")];
    const steps = connect(open(base), "which", "extra");
    expect(places(steps)).toEqual([["refund"], ["fix", "reply"], ["extra"], ["reply"]]);
    expect(find(steps, "extra").inputs).toEqual([output(RUN)]); // It was a first step
    there(base, steps);
    expect(pass(steps, "which", "extra", "output")).toEqual(steps);
  });
  it("one to a choice passes nothing either", () => {
    const base = [...SUPPORT, step("extra")];
    const steps = connect(open(base), "extra", "which");
    expect(find(steps, "which")).toEqual(find(open(base), "which"));
    expect(find(disconnect(steps, "extra", "which"), "which").inputs).toEqual([]);
  });
  it("one taken away leaves every path, and those without a place are undecided", () => {
    const steps = disconnect(open(SUPPORT), "which", "reply");
    expect(places(steps)).toEqual([["refund"], ["fix"], null]);
    there(SUPPORT, steps);
    expect(places(disconnect(steps, "which", "refund"))).toEqual([null, ["fix"], null]);
    expect(places(setNext(open(SUPPORT), "which", ["refund"]))).toEqual([["refund"], null, null]);
  });
  it("can't make a choice go round", () => {
    expect(whyNot(open(SUPPORT), "reply", "which")).toMatch(/^which already leads to reply/);
  });
  it("a later step keeps the run's message when it receives something more", () => {
    const base = [...SUPPORT, step("extra")];
    expect(find(connect(open(base), "extra", "refund"), "refund").inputs).toEqual([output(RUN, "request"), output("extra", "extra")]);
    expect(find(connect(open(LINE.concat(step("extra"))), "sort", "extra"), "extra").inputs).toEqual([output("sort")]);
  });
  it("one taken away leaves a step that only follows a choice with the run's message", () => {
    const steps = disconnect(disconnect(open(SUPPORT), "refund", "reply"), "fix", "reply");
    expect(find(steps, "reply").inputs).toEqual([output(RUN)]);
  });
  it("taken away from a later step leaves what it chose itself", () => {
    expect(find(disconnect(open(SUPPORT), "which", "refund"), "refund").inputs).toEqual([output(RUN)]);
  });
});

// ── Renaming and deleting ────────────────────────────────────────────────────

describe("renaming and deleting", () => {
  it("a step that now only follows a choice gets the run's message", () => {
    const steps = connect(removeStep(removeStep(open(SUPPORT), "refund"), "fix"), "sort", "reply");
    const both = updateStep(steps, "reply", { inputs: [output("sort")] });
    expect(find(removeStep(both, "sort"), "reply").inputs).toEqual([output(RUN)]);
  });
  it("a new name is used in rules and places", () => {
    const steps = renameStep(renameStep(open(SUPPORT), "sort", "triage"), "reply", "answer");
    expect(choiceIn(steps).paths.map(({ when }) => when[0]!.source)).toEqual([result("triage", "team", ""), result("triage", "team", "")]);
    expect(places(steps)).toEqual([["refund"], ["fix", "answer"], ["answer"]]);
    there(SUPPORT, steps);
  });
  it("a step that a path led to sends it on", () => {
    const steps = removeStep(open(SUPPORT), "refund");
    expect(places(steps)).toEqual([["reply"], ["fix", "reply"], ["reply"]]);
    expect(find(steps, "reply").inputs).toEqual([output(RUN, "request"), output("fix", "fix")]);
    there(SUPPORT, steps);
    expect(places(removeStep(open(SUPPORT), "reply"))).toEqual([["refund"], ["fix"], null]);
  });
  it("a path to several keeps the others", () => {
    expect(places(removeStep(open(SUPPORT), "fix"))).toEqual([["refund"], ["reply"], ["reply"]]);
  });
  it("a deleted choice connects both sides", () => {
    const steps = removeStep(open(SUPPORT), "which");
    expect(find(steps, "sort").next).toEqual(["refund", "fix", "reply"]);
    expect(find(steps, "refund").inputs).toEqual([output(RUN)]);
    there(SUPPORT, steps);
  });
  it("a deleted first choice makes its places first", () => {
    const base = [which(choosing([path("a", ["refund"])], [])), step("refund", [], RUN)];
    expect(find(removeStep(open(base), "which"), "refund").inputs).toEqual([output(RUN)]);
  });
  it("rules that used a deleted step need something else", () => {
    const steps = removeStep(open(SUPPORT), "sort");
    expect(usersOf(open(SUPPORT), "sort")).toEqual(["which"]);
    expect(lostSources(steps, "which")).toEqual(["paths.0.when.0", "paths.1.when.0"]);
    expect(lostSources(open(SUPPORT), "which")).toEqual([]);
  });
});

// ── Changing one ─────────────────────────────────────────────────────────────

describe("changing one", () => {
  it("a path for each answer keeps those there are", () => {
    const team = CHOICES.results.sorter![1]!.choices!;
    const all = pathForEach(choosing([{ ...path("billing", ["refund"]), name: "Money" }], ["reply"]), TEAM, [...team, "other"]);
    expect(all.paths).toEqual([{ ...path("billing", ["refund"]), name: "Money" }, path("technical", null), path("other", null)]);
    expect(pathForEach(all, TEAM, team)).toEqual(all);
    const blank = choosing([{ ...path("", null), when: [{ ...rule("is"), values: [] }] }], null);
    expect(pathForEach(blank, TEAM, team).paths).toEqual([path("billing", null), path("technical", null)]);
  });
  it("another result keeps the test if it suits", () => {
    const amount = result("sort", "amount", "");
    expect(withSource(rule("is", "billing"), amount, "number")).toEqual({ source: amount, test: "is", values: [""], others: {} });
    expect(withSource(rule("is_not", "billing"), amount, "number").test).toBe("is");
    expect(withSource({ ...rule("above", 3), source: amount }, output(RUN, ""), "text")).toMatchObject({ test: "is", values: [""] });
    expect(withSource(rule("left_out"), amount, "number")).toMatchObject({ test: "left_out", values: [] });
  });
  it("another test keeps the values that it can use", () => {
    expect(withTest(rule("is", "a", "b"), "is_not", "choice").values).toEqual(["a", "b"]);
    expect(withTest(rule("above", 3), "at_most", "number").values).toEqual([3]);
    expect(withTest(rule("is", "a"), "left_out", "choice").values).toEqual([]);
    expect(withTest(rule("left_out"), "has_items", "list").values).toEqual([true]);
    expect(withTest(rule("is", "a", "b"), "contains", "").values).toEqual([""]);
    expect(withTest(rule("has_items", true), "above", "").values).toEqual([""]);
  });
  it("kinds are known from what gives it back", () => {
    const steps = open([...SUPPORT, step("rows", [], null, { agent: null, handler: "count" }), step("each", [], "rows", { repeats: result("rows", "rows", "") })]);
    const kinds: [ChoiceRule["source"], ResultKind | ""][] = [
      [TEAM, "choice"], [output(RUN), "text"], [output("sort"), "text"], [result("sort", "gone"), ""], [result("rows", "rows"), "list"],
      [result("rows", "other"), ""], [result("each", "results"), "list"], [blankRule.source, ""],
    ];
    for (const [source, kind] of kinds) expect(kindOf(source, steps, CHOICES), source.value).toBe(kind);
  });
});

// ── Undo ─────────────────────────────────────────────────────────────────────

describe("what undo says", () => {
  const steps = open(SUPPORT);
  const change = (edit: (choice: Choice) => void) => {
    const choice = structuredClone(choiceIn(steps));
    edit(choice);
    return setChoice(steps, "which", choice);
  };
  const said = (after: EditedStep[]) => whatChanged({ steps }, { steps: after });
  it("names the choice, whatever lines come and go", () => {
    const wanted = { did: "change how which chooses", step: "which", typing: null };
    expect(said(change((choice) => { choice.take = "every"; }))).toEqual(wanted);
    expect(said(change((choice) => { choice.paths[1]!.to = []; choice.otherwise = []; }))).toEqual(wanted);
    expect(said(change((choice) => { choice.paths.pop(); }))).toEqual(wanted);
    const added = [...SUPPORT, step("extra")];
    const drawn = connect(open(added), "which", "extra");
    expect(whatChanged({ steps: open(added) }, { steps: drawn })).toEqual({ ...wanted, line: ["which", "extra"] });
    expect(whatHappened(open(added), drawn)).toBe("which now has a path to extra.");
    expect(whatHappened(drawn, open(added))).toBe("which no longer leads to extra.");
  });
  it("counts typing once for each field", () => {
    const typing = (edit: (choice: Choice) => void) => said(change(edit)).typing;
    expect(typing((choice) => { choice.paths[0]!.name = "M"; })).toBe("choice 1 0 name");
    expect(typing((choice) => { choice.paths[1]!.when[0]!.values[0] = "t"; })).toBe("choice 1 1 0 0");
    expect(typing((choice) => { choice.paths[0]!.name = "M"; choice.paths[1]!.name = "N"; })).toBeNull();
    expect(typing((choice) => { choice.paths[0]!.when[0]!.values = ["a", "b"]; })).toBeNull();
  });
});

// ── Two people ───────────────────────────────────────────────────────────────

describe("when someone else changed the file", () => {
  const move = (edited: EditedStep[], newer: StepValues[], base = SUPPORT) => {
    const { changes, notes } = rebase(base, changesFrom(base, edited), newer);
    const steps = applyChanges(newer, changes);
    there(newer, steps);
    return { steps, notes, changes };
  };
  const theirs = (choice: Choice, ...more: StepValues[]) => [SUPPORT[0]!, which(choice), ...SUPPORT.slice(2), ...more];
  const mine = setChoice(open(SUPPORT), "which", choosing([path("billing", ["fix"])], ["reply"]));

  it("keeps theirs if I didn't change it", () => {
    const newer = theirs(choosing([path("other", ["refund"])], ["extra"]), step("extra", [], RUN));
    const { steps, notes } = move(updateStep(open(SUPPORT), "fix", { agent: "sorter" }), newer);
    expect(choiceIn(steps)).toEqual(newer[1]!.choice);
    expect(notes).toEqual([]);
  });
  it("uses mine if we both did, and says so", () => {
    const { steps, notes } = move(mine, theirs(choosing([path("other", ["refund"])], [])));
    expect(choiceIn(steps)).toEqual(choiceIn(mine));
    expect(notes).toEqual(["You both changed how which chooses. Your change is used."]);
  });
  it("sends a path on if they deleted where it goes", () => {
    const newer = [SUPPORT[0]!, which(choosing([path("billing", ["refund"])], ["reply"])), SUPPORT[2]!, step("reply", [], "refund")];
    const { steps } = move(mine, newer);
    expect(places(steps)).toEqual([["reply"], ["reply"]]);
  });
  it("sends theirs on if I deleted where it goes", () => {
    const newer = theirs(choosing([path("billing", ["refund"]), path("x", ["refund"])], ["reply"]));
    expect(places(move(removeStep(open(SUPPORT), "refund"), newer).steps)).toEqual([["reply"], ["reply"], ["reply"]]);
  });
  it("uses my new name for a step in their paths", () => {
    const { steps } = move(renameStep(open(SUPPORT), "refund", "pay"), theirs(choosing([path("x", ["refund"])], [])));
    expect(places(steps)).toEqual([["pay"], []]);
  });
  it("leaves a step alone that is a choice now, or isn't any more", () => {
    const { steps, notes } = move(mine, [SUPPORT[0]!, step("which", ["refund", "fix"], "sort"), ...SUPPORT.slice(2)]);
    expect(find(steps, "which").choice).toBeNull();
    expect(notes).toEqual(["Someone else made which something else, so your changes to it aren't kept."]);
  });
});

test("changes kept by 0.24.0 still open, and send nothing extra", () => {
  const { choice: _, ...older } = step("new", [], "reply");
  const kept = { changed: { sort: { when: "turn" as const } }, added: [{ ...older, after: "reply" }] };
  const steps = applyChanges(LINE, converted(kept));
  expect(find(steps, "new").choice ?? null).toBeNull();
  const sent = changesFrom(LINE, steps)!;
  expect(JSON.stringify(sent)).not.toContain("choice");
  expect(sent.changed).toEqual(kept.changed);
});

test("400 random changes never leave a line to nowhere, a loop, or a source that was lost by adding or connecting", () => {
  let seed = 11;
  const random = (below: number) => {
    seed = (seed * 48271) % 2147483647;
    return seed % below;
  };
  const any = <T,>(items: T[]) => items[random(items.length)]!;
  // By step, as a new path looks at the same thing as the last one, even if that was lost
  const lost = (steps: EditedStep[]) => steps.filter(({ id }) => lostSources(steps, id).length).length;
  for (let round = 0; round < 40; round++) {
    let steps = open(SUPPORT);
    for (let turn = 0; turn < 10; turn++) {
      const before = steps;
      const [one, other] = [any(steps).id, any(steps).id];
      const what = random(7);
      if (what === 0) steps = addChoice(steps, { after: one }, CHOICES).steps;
      else if (what === 1) steps = addStep(steps, { after: one, branch: random(2) === 0 }, { agent: "writer" }).steps;
      else if (what === 2) steps = connect(steps, one, other);
      else if (what === 3) steps = find(steps, one).next.length ? disconnect(steps, one, any(find(steps, one).next)) : steps;
      else if (what === 4 && steps.length > 2) steps = removeStep(steps, one);
      else if (what === 5) steps = addStep(steps, { after: null }).steps;
      else if (what === 6 && find(steps, one).next.length) steps = addChoice(steps, { after: one, before: any(find(steps, one).next) }, CHOICES).steps;
      there(SUPPORT, steps);
      if (what !== 3 && what !== 4) expect(lost(steps)).toBeLessThanOrEqual(lost(before));
      for (const { id, choice, inputs } of steps) {
        expect(steps.filter(({ next }) => next.includes(id)).every((each) => whyNot(steps, id, each.id) !== "")).toBe(true);
        if (choice) expect(inputs).toEqual([]);
        else if (steps.every((each) => !each.next.includes(id) || each.choice)) expect(inputs.length, `${id} has nothing`).toBeGreaterThan(0);
      }
    }
  }
});
