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
  id, agent: "writer", handler: null, inputs, repeats: null, next, when: "turn", stops_run: false, others: {}, ...more,
});
const CHOICES = {
  handlers: [
    { name: "split", label: "Split", description: "", lists: ["items", "rest"], results: null },
    { name: "sure", label: "Sure", description: "", lists: ["old"], results: [{ name: "total", kind: "number" }] },
  ],
  agents: ["planner", "titler", "writer"],
  results: {
    writer: [], titler: [{ name: "title", kind: "text" }],
    planner: [{ name: "title", kind: "text" }, { name: "verdict", kind: "choice" }, { name: "sections", kind: "list" }, { name: "links", kind: "list" }],
  },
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
    "The run's message", "The output of draft", "The output of cut", "The output of each", "A named result of cut",
    "A named result of each", "Fixed text", "Nothing"]);
});

test("a named result suggests names from past runs", async () => {
  open("side");
  await userEvent.selectOptions(from(), "A named result of cut");
  expect(inputs("side")).toEqual([["message", "cut.artifacts.items"]]);
  expect(screen.getByText("It has made items, rest before.")).toBeTruthy();
  type("Name of the result", "other");
  expect(inputs("side")).toEqual([["message", "cut.artifacts.other"]]);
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

// ── Steps that say what they give back ───────────────────────────────────────

const planned = (value = "plan.text", more: Partial<StepValues> = {}, plan: Partial<StepValues> = {}) => [
  step("plan", ["name"], [RUN], { agent: "planner", ...plan }), step("name", ["sum"], [output("plan")], { agent: "titler" }),
  step("sum", ["write"], [output("name")], { agent: null, handler: "sure" }),
  step("write", [], [{ ...output("plan"), value, artifact: value.split(".artifacts.")[1] ?? null }], more),
];
const select = (label: string) => screen.getByLabelText<HTMLSelectElement>(label);
const repeat = () => userEvent.click(screen.getByLabelText("Repeat for each item in a list"));
const repeatsFor = () => now.find(({ id }) => id === "write")!.repeats?.value;

test("a named result is chosen from what the step gives back", async () => {
  open("write", planned());
  await userEvent.selectOptions(from(), "A named result of plan");
  expect(inputs("write")).toEqual([["message", "plan.artifacts.title"]]);
  expect(options(select("Name of the result"))).toEqual(["title (Text)", "verdict (One of a list)", "sections (List)", "links (List)"]);
  await userEvent.selectOptions(select("Name of the result"), "verdict (One of a list)");
  expect(inputs("write")).toEqual([["message", "plan.artifacts.verdict"]]);
  await userEvent.selectOptions(from(), "A named result of sum"); // A function that says what it gives back
  expect(options(select("Name of the result"))).toEqual(["total (Number)"]);
});

test("a name that doesn't exist stays chosen, with its mistake", async () => {
  const wrong: Problem = { severity: "error", message: "'plan' doesn't give back 'titel'.", file: null, setting: "nodes.write.inputs.message", fix: null };
  open("write", planned("plan.artifacts.titel"), [wrong]);
  const name = select("Name of the result");
  expect(name.selectedOptions[0]!.text).toBe("titel (doesn't exist)");
  expect(name.getAttribute("aria-invalid")).toBe("true");
  expect(name.getAttribute("aria-describedby")).toBe(screen.getByText(wrong.message).closest("[id]")!.id);
  await userEvent.selectOptions(name, "title (Text)");
  expect(inputs("write")).toEqual([["message", "plan.artifacts.title"]]);
  expect(options(select("Name of the result"))).not.toContain("titel (doesn't exist)");
});

test("a named result of an agent that gives back text can still be seen, and left", async () => {
  open("side", [step("draft", ["side"], [RUN]), step("side", [], [result("draft", "title")])]);
  expect(from().selectedOptions[0]!.text).toBe("A named result of draft");
  expect(options(select("Name of the result"))).toEqual(["title (doesn't exist)"]);
  await userEvent.selectOptions(from(), "The output of draft");
  expect(options(from())).not.toContain("A named result of draft");
});

test("steps with lists come first, and only their lists are offered", async () => {
  open("write", planned());
  await repeat();
  expect(repeatsFor()).toBe("plan.artifacts.sections"); // Not the closest step, as that has none
  expect(options(select("Step that makes the list"))).toEqual(["plan", "name", "sum"]);
  expect(options(select("Name of the list"))).toEqual(["sections (List)", "links (List)"]);
  await userEvent.selectOptions(select("Name of the list"), "links (List)");
  expect(repeatsFor()).toBe("plan.artifacts.links");
});

test("a step without a list says where to add one", async () => {
  open("write", planned());
  await repeat();
  await userEvent.selectOptions(select("Step that makes the list"), "name");
  const note = screen.getByText(/name doesn't give back a list/);
  expect(note.textContent).toBe("name doesn't give back a list. Add one on its agent's page.");
  expect(within(note).getByRole("link", { name: "Add one on its agent's page" }).getAttribute("href")).toBe("#/agent/titler");
  expect(screen.queryByLabelText("Name of the list")).toBeNull();
  await userEvent.selectOptions(select("Step that makes the list"), "sum");
  expect(screen.getByText(/sum doesn't give back a list/).textContent).toBe("sum doesn't give back a list. Its Python code decides that, so ask its developer.");
});

test("something that isn't a list stays chosen, and says so", () => {
  open("write", planned("plan.text", { repeats: result("plan", "title", "") }));
  expect(options(select("Name of the list"))).toEqual(["title (isn't a list)", "sections (List)", "links (List)"]);
});

test("a repeated step says that it gives back one list", () => {
  const steps = planned("plan.text", {}, { next: ["name"] }).map((each) => (
    each.id === "name" ? { ...each, repeats: result("plan", "sections", "") } : each));
  const { unmount } = open("name", steps);
  expect(screen.getByText("This step repeats, so it gives back one list, with the output of each repetition.")).toBeTruthy();
  unmount();
  open("write", steps.map((each) => (each.id === "write" ? { ...each, inputs: [result("name", "results")] } : each)));
  expect(options(select("Name of the result"))).toEqual(["results (List)"]);
});
