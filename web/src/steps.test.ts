import { describe, expect, it } from "vitest";
import type { StepValues } from "./api";
import {
  addStep, applyChanges, canFollow, changesFrom, earlier, FIRST_STEP, gone, handlersAfter, isFirst, lostSources,
  output, removeStep, renameStep, setNext, updateStep, type EditedStep,
} from "./steps";

const RUN = { name: "message", value: "", step: "__initial__", artifact: null };
const step = (id: string, next: string[] = [], from: string | null = null, more: Partial<StepValues> = {}): StepValues => ({
  id, agent: "writer", handler: null, inputs: from ? [output(from)] : [RUN], repeats: null, next, parallel: false,
  stops_run: false, others: {}, ...more,
});
/** draft leads to facts and style, which both lead to join. */
const BRANCH = [
  step("draft", ["facts", "style"]), step("facts", ["join"], "draft"), step("style", ["join"], "draft"),
  step("join", [], null, { handler: "split", agent: null, inputs: [output("facts", "facts"), output("style", "style")] }),
];
const LINE = [step("draft", ["check"]), step("check", [], "draft")];
const open = (base: StepValues[]) => applyChanges(base, null);
const ids = (steps: EditedStep[]) => steps.map(({ id }) => id);
const find = (steps: EditedStep[], id: string) => steps.find((each) => each.id === id)!;

/** What is sent must lead back to what is shown. */
function there(base: StepValues[], edited: EditedStep[]) {
  const sent = JSON.parse(JSON.stringify(changesFrom(base, edited)));
  expect(applyChanges(base, sent)).toEqual(edited);
  return sent;
}

describe("what is sent", () => {
  it("is nothing when nothing changed, or was changed back", () => {
    expect(changesFrom(BRANCH, open(BRANCH))).toBeNull();
    const there = updateStep(open(LINE), "check", { parallel: true });
    expect(changesFrom(LINE, updateStep(there, "check", { parallel: false }))).toBeNull();
    expect(changesFrom(LINE, renameStep(renameStep(open(LINE), "draft", "x"), "x", "draft"))).toBeNull();
    expect(changesFrom(LINE, setNext(setNext(open(LINE), "draft", []), "draft", ["check"]))).toBeNull();
  });

  it("has only the fields that changed", () => {
    expect(there(LINE, updateStep(open(LINE), "check", { parallel: true }))).toEqual({ changed: { check: { parallel: true } } });
    expect(there(LINE, renameStep(open(LINE), "draft", "write"))).toEqual({
      changed: { draft: { id: "write" }, check: { inputs: [{ ...output("write") }] } },
    });
  });

  it("leads back to the same steps after many changes", () => {
    let steps = open(BRANCH);
    for (const change of [
      (now: EditedStep[]) => addStep(now, "draft").steps,
      (now: EditedStep[]) => addStep(now, "draft", "branch").steps,
      (now: EditedStep[]) => renameStep(now, "step-1", "facts-2"),
      (now: EditedStep[]) => removeStep(now, "style"),
      (now: EditedStep[]) => addStep(now, null).steps,
      (now: EditedStep[]) => renameStep(now, "draft", "style"),
      (now: EditedStep[]) => addStep(now, "join").steps,
      (now: EditedStep[]) => removeStep(now, "facts-2"),
      (now: EditedStep[]) => setNext(now, "style", ["join"]),
    ]) {
      steps = change(steps);
      there(BRANCH, steps);
    }
    expect(new Set(ids(steps)).size).toBe(steps.length);
  });

  it("can be put onto a newer file", () => {
    const sent = changesFrom(LINE, addStep(updateStep(open(LINE), "check", { parallel: true }), "check").steps);
    const newer = [step("draft", ["theirs"], null, { agent: "better" }), step("theirs", ["check"], "draft"), step("check", [], "theirs")];
    const both = applyChanges(newer, sent);
    expect(ids(both)).toEqual(["draft", "theirs", "check", "step-1"]);
    expect(find(both, "draft").agent).toBe("better");
    expect(find(both, "check").parallel).toBe(true);
    expect(gone(newer, sent)).toEqual([]);
    expect(gone([newer[0]!], sent)).toEqual(["check"]);
  });
});

describe("adding", () => {
  it("connects a step to the one before, and uses its output", () => {
    const { steps, added } = addStep(open(LINE), "check");
    expect(added).toBe("step-1");
    expect(find(steps, "check").next).toEqual(["step-1"]);
    expect(find(steps, "step-1")).toMatchObject({ inputs: [output("check")], next: [], stops_run: true, was: null });
    expect(addStep(steps, "check").added).toBe("step-2");
  });

  it("goes between two steps, and the later one keeps its source", () => {
    const { steps } = addStep(open(LINE), "draft");
    expect(ids(steps)).toEqual(["draft", "step-1", "check"]);
    expect(steps.map(({ next }) => next)).toEqual([["step-1"], ["check"], []]);
    expect(find(steps, "check").inputs).toEqual([output("draft")]);
    expect(lostSources(steps, "check")).toEqual([]);
  });

  it("can start a branch", () => {
    const { steps } = addStep(open(LINE), "draft", "branch");
    expect(find(steps, "draft").next).toEqual(["check", "step-1"]);
    expect(find(steps, "step-1").next).toEqual([]);
  });

  it("before the first step, takes the run's message from it", () => {
    const { steps } = addStep(open(LINE), null);
    expect(ids(steps)).toEqual(["step-1", "draft", "check"]);
    expect(steps[0]).toMatchObject({ inputs: [RUN], next: ["draft"] });
    expect(lostSources(steps, "draft")).toEqual(["message"]);
    // Sent as it is, so that the server refuses it too
    expect(there(LINE, steps).changed.draft.inputs[0].value).toBe("__initial__.text");
    expect(changesFrom(LINE, removeStep(steps, "step-1"))).toBeNull();
  });

  it("a new workflow starts with one step", () => {
    expect(applyChanges([], FIRST_STEP)).toMatchObject([{ id: "step-1", inputs: [RUN], next: [], stops_run: true }]);
  });
});

describe("removing", () => {
  it("connects the steps on both sides, without repeats", () => {
    const steps = removeStep(open(BRANCH), "facts");
    expect(find(steps, "draft").next).toEqual(["join", "style"]);
    expect(removeStep(steps, "style").map(({ next }) => next)).toEqual([["join"], []]);
    expect(lostSources(steps, "join")).toEqual(["facts"]);
  });

  it("gives a step that is now first the run's message, if it had nothing", () => {
    const base = [step("a", ["b"]), step("b", [], null, { inputs: [] })];
    expect(removeStep(open(base), "a")[0]!.inputs).toEqual([RUN]);
    expect(lostSources(removeStep(open(LINE), "draft"), "check")).toEqual(["message"]);
  });
});

it("renaming changes everything that refers to a step, and keeps the names of parts", () => {
  const base = [step("draft", ["check"]), step("check", [], null, {
    repeats: { name: "", value: "draft.artifacts.items", step: "draft", artifact: "items" },
    inputs: [output("draft", "draft"), { name: "odd", value: "draft.artifacts.a.b", step: "draft", artifact: "a" }, {
      name: "say", value: "draft. Then", step: null, artifact: null }],
  })];
  const [draft, check] = renameStep(open(base), "draft", "write");
  expect(draft).toMatchObject({ id: "write", was: "draft", next: ["check"] });
  expect(check!.repeats!.value).toBe("write.artifacts.items");
  expect(check!.inputs.map(({ name, value, step }) => [name, value, step])).toEqual([
    ["draft", "write.text", "write"], ["odd", "write.artifacts.a.b", "write"], ["say", "draft. Then", null]]);
  expect(renameStep(open(base), "check", "x")[0]!.next).toEqual(["x"]);
});

describe("the order of steps", () => {
  it("is known on a branch that joins again", () => {
    const steps = open(BRANCH);
    expect(earlier(steps, "join").sort()).toEqual(["draft", "facts", "style"]);
    expect(earlier(steps, "facts")).toEqual(["draft"]);
    expect(canFollow(steps, "facts")).toEqual(["style", "join"]);
    expect(canFollow(steps, "draft")).toEqual(["facts", "style", "join"]);
    expect(canFollow(steps, "join")).toEqual([]);
    expect([isFirst(steps, "draft"), isFirst(steps, "join")]).toEqual([true, false]);
    expect(handlersAfter(steps, "draft")).toEqual(["join"]);
    expect(handlersAfter(steps, "join")).toEqual([]);
  });

  it("does not hang on steps that lead back to each other", () => {
    const steps = open([step("a", ["b"]), step("b", ["a"], "a"), step("c", ["gone"])]);
    expect(earlier(steps, "a")).toEqual(["b"]);
    expect(canFollow(steps, "a")).toEqual(["c"]);
  });
});

it("a source that may not have finished is lost", () => {
  const steps = setNext(open(LINE), "draft", []);
  expect(lostSources(steps, "check")).toEqual(["message"]);
  const repeated = open([step("a", ["b"]), step("b", [], null, {
    inputs: [{ name: "message", value: "__loop__.text", step: "__loop__", artifact: null }],
    repeats: { name: "", value: "gone.artifacts.x", step: "gone", artifact: "x" },
  })]);
  expect(lostSources(repeated, "b")).toEqual(["repeats"]);
  expect(lostSources(updateStep(repeated, "b", { repeats: null }), "b")).toEqual(["message"]);
});

it("nothing is changed in place", () => {
  const base = JSON.stringify(BRANCH);
  const steps = open(BRANCH);
  const shown = JSON.stringify(steps);
  addStep(steps, "draft");
  addStep(steps, null);
  removeStep(steps, "draft");
  renameStep(steps, "draft", "x");
  setNext(steps, "draft", []);
  expect([JSON.stringify(BRANCH), JSON.stringify(steps)]).toEqual([base, shown]);
});
