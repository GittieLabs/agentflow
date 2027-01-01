import { describe, expect, it } from "vitest";
import type { StepValues, Values } from "./api";
import { NONE, record, whatChanged, whatHappened, type History } from "./history";
import { addStep, applyChanges, connect, disconnect, output, removeStep, renameStep, result, updateStep, type EditedStep } from "./steps";

const step = (id: string, next: string[], from: string | null, more: Partial<StepValues> = {}): StepValues => ({
  id, agent: "writer", handler: null, inputs: from ? [output(from)] : [], repeats: null, next, when: "turn", stops_run: false, others: {}, ...more,
});
const OPEN = applyChanges([step("draft", ["edit"], null), step("edit", [], "draft"), step("save", [], null)], null);
const text = (value: string, name = "message") => ({ name, value, step: null, artifact: null });
const edit = (values: Partial<StepValues>) => (steps: EditedStep[]) => updateStep(steps, "edit", values);

describe("words for a change", () => {
  it.each<[string, string, (steps: EditedStep[]) => EditedStep[]]>([
    ["connect edit to save", "save", (steps) => connect(steps, "edit", "save")],
    ["remove the connection from draft to edit", "edit", (steps) => disconnect(steps, "draft", "edit")],
    ["add writer", "writer", (steps) => addStep(steps, { after: "draft" }, { agent: "writer" }).steps],
    ["delete edit", "draft", (steps) => removeStep(steps, "edit")],
    ["rename draft to outline", "outline", (steps) => renameStep(steps, "draft", "outline")],
    ["change what edit does", "edit", edit({ agent: null, handler: "split" })],
    ["change what edit receives", "edit", edit({ inputs: [text("Be kind")] })],
    ["change what edit repeats for", "edit", edit({ repeats: result("draft", "items", ""), inputs: [output("__loop__")] })],
    ["change when edit runs", "edit", edit({ when: "ready" })],
    ["change what happens if edit fails", "edit", edit({ stops_run: true })],
  ])("%s", (did, chosen, change) => {
    expect(whatChanged({ steps: OPEN }, { steps: change(OPEN) })).toMatchObject({ did, step: chosen });
  });
  it("for the workflow itself", () => {
    expect(whatChanged({ name: "a", steps: OPEN }, { name: "b", steps: OPEN })).toEqual({ did: "change the name", step: null, typing: "name" });
    expect(whatChanged({ description: "a" }, { description: "b" }).did).toBe("change the description");
    expect(whatChanged({ body: "a" }, { body: "b" }).did).toBe("change the workflow");
    expect(whatChanged({ steps: OPEN }, { steps: disconnect(connect(OPEN, "draft", "save"), "draft", "edit") }).did).toBe("change the workflow");
  });
});

describe("what is said after a change", () => {
  const said = (change: (steps: EditedStep[]) => EditedStep[], steps = OPEN) => whatHappened(steps, change(steps));
  it("is about what the step receives now", () => {
    expect(said((steps) => connect(steps, "draft", "save"))).toBe("save now receives the output of draft.");
    const both = connect(OPEN, "draft", "save");
    expect(said((steps) => connect(steps, "edit", "save"), both)).toBe("save now receives the output of draft and edit.");
    expect(said((steps) => connect(steps, "draft", "save", false))).toBe("save now starts after draft, but doesn't receive its output.");
    const has = updateStep(OPEN, "save", { inputs: [result("draft", "title")] });
    expect(said((steps) => connect(steps, "draft", "save"), has)).toBe("save now starts after draft, and still receives from it.");
    expect(said((steps) => disconnect(steps, "draft", "edit"))).toBe("edit no longer receives anything from draft. It receives the run's message.");
    expect(said((steps) => disconnect(steps, "draft", "save"), connect(OPEN, "draft", "save", false))).toBe("save no longer waits for draft.");
  });
  it("says when text in the file that runs never used will go", () => {
    const has = updateStep(OPEN, "edit", { others: { "inputs that aren't used": { tone: "Be kind", "length": "Short" } } });
    const sides = connect(has, "save", "edit");
    expect(whatHappened(has, sides)).toBe("edit now receives the output of draft and save. Runs never used tone and length in edit, and saving removes them from the file.");
    expect(whatHappened(has, disconnect(has, "draft", "edit"))).toMatch(/ Runs never used tone and length in edit, /);
    expect(whatHappened(has, updateStep(has, "edit", { inputs: [] }))).toMatch(/^Runs never used tone and length in edit, /);
    expect(whatHappened(has, updateStep(has, "edit", { inputs: [result("draft", "title")] }))).toBe("");
    expect(whatHappened(sides, disconnect(sides, "save", "edit"))).toBe("edit no longer receives anything from save.");
  });
  it("names steps that come and go, and says nothing about the rest", () => {
    expect(said((steps) => addStep(steps, { after: "draft" }, { agent: "writer" }).steps)).toBe("writer was added.");
    expect(said((steps) => removeStep(steps, "edit"))).toBe("edit was deleted.");
    expect(said(edit({ when: "ready" }))).toBe("");
    expect(said((steps) => renameStep(steps, "draft", "outline"))).toBe("");
  });
});

describe("earlier changes", () => {
  /** Make changes one after another, each to the steps before. */
  const after = (...changes: ((steps: EditedStep[]) => EditedStep[])[]) => {
    let [steps, history] = [OPEN, NONE];
    for (const change of changes) {
      const next = change(steps);
      history = record(history, { steps }, { steps: next }, whatChanged({ steps }, { steps: next }).typing);
      steps = next;
    }
    return { history, steps };
  };
  const types = (...values: string[]) => values.map((value) => edit({ inputs: [text(value)] }));
  const count = ({ history }: { history: History }) => history.past.length;

  it("count typing in one field once", () => {
    expect(count(after(edit({ inputs: [text("")] }), ...types("h", "he", "hel")))).toBe(2);
    expect(count(after(...["o", "ou", "out"].map((to, index) => (steps: EditedStep[]) => renameStep(steps, steps[0]!.id, to + index))))).toBe(1);
    expect(count(after(edit({ inputs: [result("draft", "a")] }), edit({ inputs: [result("draft", "ab")] })))).toBe(2);
  });
  it("count each choice", () => {
    expect(count(after(edit({ when: "ready" }), edit({ when: "turn" }), edit({ when: "ready" })))).toBe(3);
    expect(count(after(edit({ inputs: [text("a", "x"), text("b", "y")] }), edit({ inputs: [text("ab", "x"), text("b", "y")] }),
      edit({ inputs: [text("ab", "x"), text("bc", "y")] }), edit({ inputs: [text("abc", "x"), text("bc", "y")] })))).toBe(4);
  });
  it("leave nothing when typing ends where it began", () => {
    expect(count(after((steps) => renameStep(steps, "draft", "d"), (steps) => renameStep(steps, "d", "draft")))).toBe(0);
  });
  it("forget what was undone after something new, and the oldest after 100", () => {
    const undone = { past: [], future: [{ changes: {}, typing: null }] };
    expect(record(undone, {}, { name: "a" }, null)).toEqual({ past: [{ changes: {}, typing: null }], future: [] });
    let history = NONE;
    for (let n = 0; n < 101; n++) history = record(history, { n }, { n: n + 1 } as Values, null);
    expect([history.past.length, history.past[0]!.changes]).toEqual([100, { n: 1 }]);
  });
});
