import { describe, expect, it, test } from "vitest";
import CASES from "../../tests/data/timing.json";
import type { Step } from "./api";
import { asStep, beside, fartherBack, heldUpBy, lines, marks, waitsFor } from "./flow";
import { applyChanges, ITEM, output, result, RUN } from "./steps";

const receives = (...from: [string | null, string?][]): Step["inputs"] =>
  from.map(([step, artifact], index) => ({ name: `part ${index}`, step, artifact: artifact ?? null }));
const step = (id: string, next: string[], more: Partial<Step> = {}): Step =>
  ({ id, agent: "writer", handler: null, repeats: false, next, when: "ready", inputs: [], repeats_for: null, ...more });
const STEPS = [
  step("a", ["b"], { inputs: receives([RUN]) }), step("b", ["c"], { inputs: receives(["a"], ["a"], ["a", "facts"]) }),
  step("c", [], { inputs: receives(["a"], [null]) }),
];

test.each(CASES)("$about", ({ when, held_up }) => {
  const steps = [
    step("quick", ["after"], { when: when.quick as Step["when"] }), step("slow", ["join"], { when: when.slow as Step["when"] }),
    step("after", ["join"], { when: when.after as Step["when"] }), step("join", []),
  ];
  expect(heldUpBy(steps, "after")).toEqual(held_up);
  expect(heldUpBy(steps, "quick")).toEqual([]); // It starts first
});

describe("lines", () => {
  it("say what they carry", () => {
    expect(lines(STEPS)).toEqual([
      { from: "a", to: "b", carries: ["output", "facts"] }, { from: "b", to: "c", carries: [] }]);
  });
  it("carry the list that a step repeats for", () => {
    const steps = [step("cut", ["each"]), step("each", [], { repeats: true, repeats_for: { step: "cut", artifact: "items" }, inputs: receives([ITEM]) })];
    expect(lines(steps)).toEqual([{ from: "cut", to: "each", carries: ["items"] }]);
    expect(marks(steps, "each")).toEqual(["For each of items"]);
  });
  it("don't guess about older runs", () => {
    const old = ["a", "b"].map((id) => ({ id, agent: "w", handler: null, repeats: id === "b", next: id === "a" ? ["b"] : [] }));
    expect(lines(old)).toEqual([{ from: "a", to: "b", carries: null }]);
    expect(fartherBack(old, "b")).toEqual([]);
    expect(marks(old, "b")).toEqual(["Repeats"]);
  });
  it("leave out steps that don't exist, and count a connection once", () => {
    expect(lines([step("a", ["gone", "b", "b"]), step("b", [])])).toHaveLength(1);
  });
});

describe("a step", () => {
  it("can receive from steps without a line to it", () => {
    expect(fartherBack(STEPS, "c")).toEqual(["a"]);
    expect(marks(STEPS, "c")).toEqual(["+1 more source"]);
    // Even one that isn't before it, which is a mistake in the file
    expect(fartherBack([step("a", [], { inputs: receives(["b"]) }), step("b", [])], "a")).toEqual(["b"]);
  });
  it("waits for those that lead to it", () => {
    const steps = [step("a", ["c"], { when: "turn" }), step("b", ["c"], { when: "group" }), step("c", [], { when: "turn" })];
    expect(waitsFor(steps, "c")).toBe(2);
    expect(steps.map(({ id }) => marks(steps, id))).toEqual([["In turn"], ["With its group"], ["Waits for 2"]]);
    expect(beside(steps, "a")).toEqual(["b"]);
  });
  it("doesn't hang if steps go round in a loop", () => {
    const loop = [step("a", ["b"]), step("b", ["a"])];
    expect([lines(loop).length, beside(loop, "a"), heldUpBy(loop, "a")]).toEqual([2, [], []]);
  });
  it("is the same from the editor", () => {
    const [edited] = applyChanges([{
      id: "b", agent: "w", handler: null, next: [], stops_run: true, others: {}, parallel: true,
      inputs: [output("a"), { name: "rules", value: "Secret", step: null, artifact: null }], repeats: result("a", "items", ""),
    }], null);
    expect(asStep(edited!)).toEqual(step("b", [], {
      agent: "w", repeats: true, when: "group", repeats_for: { step: "a", artifact: "items" },
      inputs: [{ name: "message", step: "a", artifact: null }, { name: "rules", step: null, artifact: null }],
    }));
  });
});
