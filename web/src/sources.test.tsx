import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { fireEvent } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";
import type { Choices, Problem, Source, StepValues } from "./api";
import { Receives, Repeats } from "./Sources";
import { applyChanges, output, result, type EditedStep } from "./steps";

const RUN = { name: "message", value: "", step: "__initial__", artifact: null };
const text = (value: string, name = "message"): Source => ({ name, value, step: null, artifact: null });
const step = (id: string, next: string[], inputs: Source[], more: Partial<StepValues> = {}): StepValues => ({
  id, agent: "writer", handler: null, inputs, repeats: null, next, parallel: false, stops_run: false, others: {}, ...more,
});
const CHOICES = {
  handlers: [{ name: "split", label: "Split", description: "", lists: ["items", "rest"] }], agents: ["writer"],
} as unknown as Choices;
const EACH = result("cut", "items", "");
const STEPS = [
  step("draft", ["cut"], [RUN]), step("cut", ["each", "side"], [output("draft")], { agent: null, handler: "split" }),
  step("each", ["last"], [{ ...output("__loop__") }], { repeats: EACH }), step("side", [], [output("cut")]),
  step("last", [], [output("each")]),
];
let now: EditedStep[];
function Form({ id, steps, problems }: { id: string; steps: StepValues[]; problems: Problem[] }) {
  const [edited, setEdited] = useState(applyChanges(steps, null));
  now = edited;
  const props = { step: edited.find((each) => each.id === id)!, steps: edited, choices: CHOICES, problems, locked: {}, onChange: setEdited };
  return <><Repeats {...props} /><Receives {...props} /></>;
}
const open = (id: string, steps = STEPS, problems: Problem[] = []) => render(<Form {...{ id, steps, problems }} />);
const inputs = (id: string) => now.find((each) => each.id === id)!.inputs.map(({ name, value }) => [name, value]);
const from = (name: string | RegExp = "Comes from") => screen.getByLabelText<HTMLSelectElement>(name);
const options = (select: HTMLElement) => within(select).getAllByRole<HTMLOptionElement>("option").map(({ text }) => text);
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });

test("only what a step can have is offered", () => {
  open("draft");
  expect(options(from())).toEqual(["The run's message", "Fixed text"]);
});

test("a later step is offered only steps that have finished", () => {
  open("last");
  expect(options(from())).toEqual([
    "The output of draft", "The output of cut", "The output of each", "A named result of draft", "A named result of cut",
    "A named result of each", "Fixed text", "Nothing"]);
});

test("a named result suggests names from past runs", async () => {
  open("side");
  await userEvent.selectOptions(from(), "A named result of cut");
  expect(inputs("side")).toEqual([["message", "cut.artifacts.items"]]);
  expect(screen.getByText("It has made items, rest before.")).toBeTruthy();
  type("Name of the result", "other");
  expect(inputs("side")).toEqual([["message", "cut.artifacts.other"]]);
  await userEvent.selectOptions(from(), "A named result of draft");
  expect(inputs("side")).toEqual([["message", "draft.artifacts."]]);
  await userEvent.selectOptions(from(), "Fixed text");
  type("Text", "Be kind. Always");
  expect(inputs("side")).toEqual([["message", "Be kind. Always"]]);
  await userEvent.selectOptions(from(), "Nothing");
  expect(inputs("side")).toEqual([]);
  await userEvent.click(button("Add a source"));
  expect(inputs("side")).toEqual([["message", "cut.text"]]);
});

test("several sources become named parts, and one is the message again", async () => {
  open("side");
  await userEvent.click(button("Add another source"));
  expect(inputs("side")).toEqual([["cut", "cut.text"], ["draft", "draft.text"]]);
  await userEvent.click(button("Add another source"));
  expect(inputs("side")[2]).toEqual(["text", ""]);
  await userEvent.selectOptions(from("Part 3 comes from"), "The output of cut");
  expect(inputs("side")[2]).toEqual(["cut-2", "cut.text"]); // Follows, as nobody has named it
  type("Name of part 3", "again");
  await userEvent.selectOptions(from("Part 3 comes from"), "The output of draft");
  expect(inputs("side")[2]).toEqual(["again", "draft.text"]);
  await userEvent.click(button("Move part 2 up"));
  expect(inputs("side").map(([name]) => name)).toEqual(["draft", "cut", "again"]);
  expect(document.activeElement?.getAttribute("aria-label")).toBe("Move part 1 down");
  await userEvent.click(button("Remove part 3"));
  await userEvent.click(button("Remove part 1"));
  expect(inputs("side")).toEqual([["message", "cut.text"]]);
});

test("the run's message as one of several parts", async () => {
  open("draft");
  await userEvent.click(button("Add another source"));
  type("Text", "Be brief");
  expect(inputs("draft")).toEqual([["request", "__initial__.text"], ["text", "Be brief"]]);
  await userEvent.click(button("Remove part 2"));
  expect(inputs("draft")).toEqual([["message", ""]]);
});

test("what the form doesn't know is kept as written", async () => {
  const odd = { name: "odd", value: "draft.artifacts.a.b", step: "draft", artifact: "a" };
  open("side", [...STEPS.slice(0, 3), step("side", [], [odd, output("cut", "cut")]), STEPS[4]!]);
  expect(from("Part 1 comes from").selectedOptions[0]!.text).toBe("As written: draft.artifacts.a.b");
  type("Name of part 2", "parts");
  expect(inputs("side")).toEqual([["odd", "draft.artifacts.a.b"], ["parts", "cut.text"]]);
});

test("mistakes are beside their source", () => {
  const wrong: Problem = {
    severity: "error", message: "A run would look for a step called 'example'.", file: null, setting: "nodes.side.inputs.message", fix: null };
  open("side", [...STEPS.slice(0, 3), step("side", [], [text("example.com")]), STEPS[4]!], [wrong]);
  const box = screen.getByLabelText("Text");
  expect(box.getAttribute("aria-invalid")).toBe("true");
  expect(box.getAttribute("aria-describedby")).toBe(screen.getByText(wrong.message).closest("[id]")!.id);
});

test("repeating uses the closest list, and the current item", async () => {
  open("side");
  await userEvent.click(screen.getByLabelText("Repeat for each item in a list"));
  expect(now.find(({ id }) => id === "side")!.repeats!.value).toBe("cut.artifacts.items");
  expect(inputs("side")).toEqual([["message", "__loop__.text"]]);
  expect(options(from())).toContain("The results so far");
  type("Name of the list", "rest");
  expect(now.find(({ id }) => id === "side")!.repeats!.value).toBe("cut.artifacts.rest");
  await userEvent.click(screen.getByLabelText("Repeat for each item in a list"));
  expect(now.find(({ id }) => id === "side")!.repeats).toBeNull();
  expect(inputs("side")).toEqual([["message", "cut.text"]]); // As it was
});

test("turning Repeat off and on again loses nothing", async () => {
  open("each", STEPS.map((each) => (each.id === "each" ? { ...each, repeats: result("cut", "odd one", "") } : each)));
  const before = JSON.stringify(now);
  await userEvent.click(screen.getByLabelText("Repeat for each item in a list"));
  expect(screen.getByText(/only exists while a step repeats/)).toBeTruthy();
  await userEvent.click(screen.getByLabelText("Repeat for each item in a list"));
  expect(JSON.stringify(now)).toBe(before);
});

test("turning Repeat on and off brings back typed text", async () => {
  open("side", [...STEPS.slice(0, 3), step("side", [], [output("cut", "cut"), text("Typed", "rules")]), STEPS[4]!]);
  const before = JSON.stringify(now);
  await userEvent.click(screen.getByLabelText("Repeat for each item in a list"));
  await userEvent.click(screen.getByLabelText("Repeat for each item in a list"));
  expect(JSON.stringify(now)).toBe(before);
});

test("the results of a repeated step are a list too", async () => {
  open("last");
  await userEvent.click(screen.getByLabelText("Repeat for each item in a list"));
  expect(now.find(({ id }) => id === "last")!.repeats!.value).toBe("each.artifacts.results");
});

test("a first step can't repeat", () => {
  open("draft");
  expect(screen.getByLabelText<HTMLInputElement>("Repeat for each item in a list").disabled).toBe(true);
  expect(screen.getByText("Only a step that follows another can repeat.")).toBeTruthy();
});

test("a single source with a name of its own keeps it", async () => {
  open("side", [...STEPS.slice(0, 3), step("side", [], [output("cut", "parts")]), STEPS[4]!]);
  expect(screen.getByLabelText<HTMLInputElement>("Name of part 1").value).toBe("parts");
  await userEvent.selectOptions(from("Part 1 comes from"), "The output of draft");
  expect(inputs("side")).toEqual([["parts", "draft.text"]]);
  await userEvent.click(button("Add another source"));
  expect(inputs("side")).toEqual([["parts", "draft.text"], ["cut", "cut.text"]]);
});
