/** Making and changing a choice by hand. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, test } from "vitest";
import type { Choice, ChoicePath, ChoiceRule, Choices, Problem, StepValues } from "./api";
import { App } from "./App";
import { placesOf } from "./choice";
import { StepForm } from "./StepForm";
import { applyChanges, output, result, type EditedStep } from "./steps";
import { named, serve } from "./testing";

const MESSAGE = { name: "message", value: "", step: "__initial__", artifact: null };
const step = (id: string, next: string[], more: Partial<StepValues> = {}): StepValues => ({
  id, agent: "writer", handler: null, inputs: [MESSAGE], repeats: null, next, when: "ready", stops_run: true, others: {}, choice: null, ...more,
});
const TEAM = result("sort", "team", "");
const rule = (test: ChoiceRule["test"], values: ChoiceRule["values"], source = TEAM): ChoiceRule => ({ source, test, values, others: {} });
const path = (when: ChoiceRule[], to: string[] | null, name = ""): ChoicePath => ({ name, when, to, others: {} });
const choice = (paths: ChoicePath[], otherwise: string[] | null = ["reply"]): Choice => ({ take: "first", paths, otherwise });
const which = (made: Choice) => step("which", placesOf(made), { agent: null, inputs: [], choice: made });
const BILLING = path([rule("is", ["billing"])], ["refund"]);
const TECHNICAL = path([rule("is", ["technical"])], ["fix"]);
const support = (made: Choice = choice([BILLING, TECHNICAL]), sorter = "sorter"): StepValues[] => [
  step("sort", ["which"], { agent: sorter }), which(made), step("refund", ["reply"], { inputs: [output("__initial__")] }),
  step("fix", ["reply"], { inputs: [output("__initial__")] }), step("reply", [], { inputs: [output("refund", "refund"), output("fix", "fix")] }),
];
const CHOICES = {
  providers: [], models: {}, texts: [], tools: [], defaults: {}, agents: ["sorter", "writer"],
  handlers: [{ name: "count", label: "Count", description: "", lists: ["rows"], results: null }],
  results: {
    writer: [], sorter: [
      { name: "team", kind: "choice", choices: ["billing", "technical", "other"] }, { name: "amount", kind: "number", choices: [] },
      { name: "sure", kind: "yes or no", choices: [] }, { name: "parts", kind: "list", choices: [] }, { name: "title", kind: "text", choices: [] },
    ],
  },
} as Choices;

// ── The form by itself ───────────────────────────────────────────────────────

let now: EditedStep[];
function Form({ steps, problems }: { steps: StepValues[]; problems: Problem[] }) {
  const [edited, setEdited] = useState(applyChanges(steps, null));
  now = edited;
  const nothing = () => {};
  return (
    <StepForm
      step={edited.find(({ id }) => id === "which")!} steps={edited} choices={CHOICES} problems={problems} locked={{}} grouped={false} asking={false}
      onChange={setEdited} onRenamed={nothing} onAddAfter={nothing} onAsk={nothing} onDelete={nothing} onOpenLine={nothing}
    />
  );
}
const show = (steps = support(), problems: Problem[] = []) => render(<Form {...{ steps, problems }} />);
const made = () => now.find(({ id }) => id === "which")!.choice!;
const group = (name: string) => within(screen.getByRole("group", { name }));
const options = (select: HTMLElement) => within(select).getAllByRole<HTMLOptionElement>("option").map(({ text }) => text);
const press = (name: string | RegExp) => userEvent.click(screen.getByRole("button", { name }));
const problem = (setting: string, message: string): Problem => ({ severity: "error", message, file: "f", setting, fix: null });
const only = (...args: Parameters<typeof rule>) => show(support(choice([path([rule(...args)], ["refund"])])));

describe("the form", () => {
  test("has only what a choice has", () => {
    show();
    expect(screen.getAllByRole("group").map((each) => each.getAttribute("aria-label") ?? each.querySelector("legend")?.textContent)).toEqual(
      ["Take", "Path 1", "When", "Answers", "Path 2", "When", "Answers", "Otherwise", "Connections"]);
    expect(screen.queryByLabelText("What it does")).toBeNull();
    expect(screen.queryByText("If it fails")).toBeNull();
    expect(screen.getByLabelText<HTMLInputElement>("Step name").value).toBe("which");
  });

  test("no words for developers", () => {
    show([step("sort", ["which"], { agent: null, handler: "count" }), ...support().slice(1)]);
    const controls = [...document.querySelectorAll("[aria-label], [title], [placeholder]")].flatMap((each) => ["aria-label", "title", "placeholder"].map((name) => each.getAttribute(name)));
    expect([document.body.textContent, ...controls].join(" ")).not.toMatch(/yaml|schema|\bnodes?\b|foreach|artifact|\ba?sync\b|__/i);
  });

  test("takes the first path that fits, or every one", async () => {
    show();
    expect(screen.getByLabelText<HTMLInputElement>("The first path that fits").checked).toBe(true);
    await userEvent.click(screen.getByLabelText("Every path that fits"));
    expect(made().take).toBe("every");
  });

  test("offers what earlier steps found, and the run's message", () => {
    show();
    expect(options(group("Path 1").getByLabelText("Look at"))).toEqual([
      "team from sort (one of a list)", "amount from sort (number)", "sure from sort (yes or no)", "parts from sort (list)", "title from sort (text)",
      "The output of sort", "The run's message"]);
  });

  test.each<[string, ChoiceRule, string[]]>([
    ["one of a list", rule("is", []), ["is", "is not", "was left out"]],
    ["a number", rule("is", [3], result("sort", "amount", "")), ["is", "is above", "is at least", "is below", "is at most", "was left out"]],
    ["yes or no", rule("is", [true], result("sort", "sure", "")), ["is", "was left out"]],
    ["a list", rule("has_items", [true], result("sort", "parts", "")), ["has items", "has no items", "was left out"]],
    ["text", rule("is", ["a"], output("sort", "")), ["is exactly", "contains", "was left out"]],
  ])("rules suit %s", (_, { test: how, values, source }, wanted) => {
    only(how, values, source);
    expect(options(screen.getByLabelText("Rule"))).toEqual(wanted);
  });

  test("answers are ticked, and one that isn't an answer can be taken out", async () => {
    only("is", ["billing", "tecnical"]);
    await userEvent.click(screen.getByLabelText("technical"));
    expect(made().paths[0]!.when[0]!.values).toEqual(["billing", "tecnical", "technical"]);
    await userEvent.click(screen.getByLabelText("tecnical, which isn't an answer"));
    await userEvent.click(screen.getByLabelText("billing"));
    expect(made().paths[0]!.when[0]!.values).toEqual(["technical"]);
  });

  test("a number keeps what was typed, and says if it isn't one", async () => {
    only("above", [""], result("sort", "amount", ""));
    const field = screen.getByLabelText<HTMLInputElement>("Number");
    await userEvent.type(field, "2.");
    expect(field.value).toBe("2.");
    await userEvent.type(field, "50");
    expect([field.value, made().paths[0]!.when[0]!.values]).toEqual(["2.50", [2.5]]);
    await userEvent.type(field, "x");
    expect([field.value, made().paths[0]!.when[0]!.values]).toEqual(["2.50x", ["2.50x"]]);
    expect(screen.getByText("Write a number, such as 100 or 2.5.")).toBeTruthy();
  });

  test("yes or no, and a list, are chosen", async () => {
    show(support(choice([path([rule("is", ["no"], result("sort", "sure", "")), rule("has_items", [true], result("sort", "parts", ""))], ["refund"])])));
    const value = screen.getByLabelText<HTMLSelectElement>("Answer");
    expect(value.selectedOptions[0]!.text).toBe("No");
    await userEvent.selectOptions(value, "Yes");
    await userEvent.selectOptions(screen.getAllByLabelText("Rule")[1]!, "has no items");
    expect(made().paths[0]!.when.map(({ values }) => values)).toEqual([[true], [false]]);
  });

  test("text can have several values", async () => {
    only("is", ["Stop"], output("__initial__", ""));
    await press("Or another text");
    await userEvent.type(screen.getAllByLabelText(/^Text/)[1]!, "End");
    expect(made().paths[0]!.when[0]!.values).toEqual(["Stop", "End"]);
    await press("Remove text 1");
    expect(made().paths[0]!.when[0]!.values).toEqual(["End"]);
  });

  test("looking at something else keeps the rule if it suits", async () => {
    only("is_not", ["billing"]);
    await userEvent.selectOptions(screen.getByLabelText("Look at"), "amount from sort (number)");
    expect(made().paths[0]!.when).toEqual([rule("is", [""], result("sort", "amount", ""))]);
    await userEvent.selectOptions(screen.getByLabelText("Rule"), "is at least");
    expect(made().paths[0]!.when[0]!.test).toBe("at_least");
  });

  test("a whole output that contains something has a warning", () => {
    only("contains", ["refund"], output("sort", ""));
    expect(screen.getByText("It also fits “not a refund”. A named result is safer.")).toBeTruthy();
  });

  test("rules are added and removed", async () => {
    show(support(choice([BILLING])));
    await press("And another rule");
    expect(made().paths[0]!.when).toHaveLength(2);
    expect(screen.getAllByRole("group", { name: /When|And/ })).toHaveLength(2);
    await press("Remove rule 1");
    expect(made().paths[0]!.when).toEqual([rule("is", [])]);
    expect(screen.queryByRole("button", { name: /Remove rule/ })).toBeNull();
  });

  test("a path goes to any step that can follow, to several, or to nothing more", async () => {
    show();
    const first = group("Path 1");
    expect(options(first.getByLabelText("Goes to"))).toEqual(["refund", "fix", "reply", "Nothing more"]);
    await userEvent.selectOptions(first.getByLabelText("Goes to"), "reply");
    expect(made().paths[0]!.to).toEqual(["reply"]);
    await userEvent.click(first.getByRole("button", { name: "Also to another step" }));
    await userEvent.selectOptions(first.getByLabelText("And to"), "fix");
    expect(made().paths[0]!.to).toEqual(["reply", "fix"]);
    expect(now.find(({ id }) => id === "which")!.next).toEqual(["reply", "fix"]);
    await userEvent.selectOptions(first.getByLabelText("And to"), "No other step");
    await userEvent.selectOptions(first.getByLabelText("Goes to"), "Nothing more");
    expect(made().paths[0]!.to).toEqual([]);
  });

  test("a place that isn't decided has to be chosen", async () => {
    show(support(choice([{ ...BILLING, to: null }], null)));
    expect(group("Path 1").getByText("Choose where this path goes.")).toBeTruthy();
    expect(group("Otherwise").getByText("Choose what happens if no path fits.")).toBeTruthy();
    expect(options(group("Otherwise").getByLabelText("Goes to"))[0]).toBe("Choose one");
    await userEvent.selectOptions(group("Otherwise").getByLabelText("Goes to"), "Nothing more");
    expect(made().otherwise).toEqual([]);
  });

  test("moving a path says so and keeps the focus", async () => {
    show();
    await press("Move path 1 down");
    expect(made().paths).toEqual([TECHNICAL, BILLING]);
    expect(screen.getByText("billing is now path 2.")).toBeTruthy();
    expect(document.activeElement?.getAttribute("aria-label")).toBe("Move path 2 up");
    await press("Remove path 2");
    expect(made().paths).toEqual([TECHNICAL]);
    expect(screen.queryByRole("button", { name: "Remove path 1" })).toBeNull(); // The last one
  });

  test("a path can have a name", async () => {
    show();
    fireEvent.change(group("Path 1").getByLabelText("Name on its line (optional)"), { target: { value: "Money" } });
    expect(made().paths[0]!.name).toBe("Money");
  });

  test("a path for each answer", async () => {
    show(support(choice([BILLING])));
    await press("Add a path for each answer of team");
    expect(made().paths.map(({ when, to }) => [when[0]!.values, to])).toEqual([[["billing"], ["refund"]], [["technical"], null], [["other"], null]]);
    expect(screen.queryByRole("button", { name: /for each answer/ })).toBeNull();
  });

  test("another path looks at the same thing, and gets the focus", async () => {
    show(support(choice([path([rule("above", [3], result("sort", "amount", ""))], ["refund"])])));
    expect(screen.queryByRole("button", { name: /for each answer/ })).toBeNull();
    await press("Add a path");
    expect(made().paths[1]).toEqual(path([rule("is", [""], result("sort", "amount", ""))], null));
    expect(document.activeElement).toBe(group("Path 2").getByLabelText("Look at"));
  });

  test("without named results it says where to make some", () => {
    show(support(choice([path([rule("is", ["a"], output("sort", ""))], ["refund"])]), "writer"));
    expect(screen.getByText(/No earlier step gives back named results to choose by\./)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Add one on writer's page" }).getAttribute("href")).toBe("#/edit/agent/writer");
  });

  test("a result that nobody knows has its name typed", async () => {
    show([step("sort", ["which"], { agent: null, handler: "count" }), ...support(choice([path([rule("is", ["a"], result("sort", "total", ""))], ["refund"])])).slice(1)]);
    expect(screen.getByLabelText<HTMLSelectElement>("Look at").selectedOptions[0]!.text).toBe("A named result of sort");
    const name = screen.getByLabelText<HTMLInputElement>("Name of the result");
    fireEvent.change(name, { target: { value: "sum" } });
    expect(made().paths[0]!.when[0]!.source).toEqual(result("sort", "sum", ""));
  });

  test("what is gone needs something else", () => {
    show(support().slice(1));
    expect(screen.getAllByText("This used team from sort, which isn't in this workflow any more.")).toHaveLength(2);
  });

  test("each mistake is beside what it is about", () => {
    show(support(), [
      problem("nodes.which.paths.1.when.0", "No such answer."), problem("nodes.which.paths.0.to", "No such step."), problem("nodes.which.otherwise", "Nowhere."),
      problem("nodes.which.paths.0", "Never taken."), problem("nodes.which.paths", "Too few."), problem("nodes.which.choose", "How?"),
    ]);
    expect(group("Path 2").getByText("No such answer.")).toBeTruthy();
    for (const words of ["No such step.", "Never taken."]) expect(group("Path 1").getByText(words)).toBeTruthy();
    expect(group("Otherwise").getByText("Nowhere.")).toBeTruthy();
    for (const words of ["Too few.", "How?", "No such answer."]) expect(screen.getAllByText(words)).toHaveLength(1);
  });
});

// ── In the page ──────────────────────────────────────────────────────────────

const PROJECT = {
  name: "Helper", problems: [], tool_labels: {}, restart_needed: [], editing: null, texts: [], deleted: [], agents: [],
  workflows: [{ ...named("support", "workflows"), description: "", variables: [], graph: [], problems: [] }],
};
const FILE = "context/workflows/support.workflow.md";
const open = (steps = support(), locked = {}) => {
  history.replaceState(null, "", "/#/edit/workflow/support");
  const requests = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: PROJECT }, "GET /api/runs": { body: { runs: [] } }, "GET /api/edit/choices": { body: CHOICES },
    "POST /api/edit/open": { body: {
      kind: "workflow", name: "support", file: FILE, hash: "h1", same_name: [], others: {}, problems: [], values: { name: "support", description: "", steps, body: "" },
      locked, unreadable: null, used_by: [] } },
    "POST /api/edit/preview": { body: { name: "support", problems: [], blocked: false, tries: [], files: [{ file: FILE, was: null, lines: [["added", "new"]] }] } },
  });
  render(<App />);
  const latest = () => (requests.filter((request) => request[1] === "/api/edit/preview").at(-1)?.[2] as any)?.changes.steps;
  return async () => { // The first is from before any change
    await waitFor(() => expect(latest()).toBeTruthy());
    return latest();
  };
};
const diagram = () => within(document.querySelector<HTMLElement>(".graph")!);
const pick = async (name: string) => userEvent.click(within(await screen.findByRole("list", { name: "Steps" })).getByRole("button", { name: new RegExp(`^${name} `) }));
const dotOf = (id: string) => document.querySelector<HTMLElement>(`.react-flow__node[data-id="${id}"] .dot`)!;
afterEach(() => sessionStorage.clear());

describe("in the page", () => {
  test("the diagram says what it is, and when each line is taken", async () => {
    open();
    await pick("which");
    const box = diagram().getByRole("button", { name: /^which/ });
    expect(box.textContent).toBe("whichChoice");
    expect(box.querySelector(".fork")?.getAttribute("aria-hidden")).toBe("true");
    for (const label of ["billing", "technical", "otherwise"]) expect(diagram().getByText(label)).toBeTruthy();
    expect(within(screen.getByRole("list", { name: "What the lines mean" })).getByText("Taken when what is written on it fits")).toBeTruthy();
    expect(screen.queryByText("Only sets the order")).toBeTruthy(); // From sort, which passes nothing to it
    expect(within(screen.getByRole("list", { name: "Steps" })).getByRole("button", { name: /^which Choice/ })).toBeTruthy();
  });

  test("one is added on a line", async () => {
    const sent = open([step("sort", ["reply"], { agent: "sorter" }), step("reply", [], { inputs: [output("sort")] })]);
    await userEvent.click(await screen.findByRole("button", { name: "Add a step after sort" }));
    const list = within(screen.getByRole("list", { name: "What it can do" })).getAllByRole("button");
    expect(list[0]!.textContent).toBe("Choose a path Send the run one way or another, by what an earlier step found.");
    await userEvent.click(list[0]!);
    expect(screen.getByLabelText<HTMLInputElement>("Step name").value).toBe("choice");
    expect(await sent()).toEqual({
      changed: { sort: { next: ["choice"] } },
      added: [{ id: "choice", after: "sort", choice: choice([path([rule("is", [])], null)]) }],
    });
  });

  test("a line drawn from it opens the new path", async () => {
    open([...support(), step("extra", [])]);
    await pick("sort");
    fireEvent.click(dotOf("which"));
    fireEvent.click(document.querySelector(`.react-flow__node[data-id="extra"] .goal`)!);
    expect(screen.getByLabelText<HTMLInputElement>("Step name").value).toBe("which");
    await waitFor(() => expect(document.activeElement).toBe(group("Path 3").getByLabelText("Look at")));
    expect(screen.getByText("which now has a path to extra.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Undo: change how which chooses" })).toBeTruthy();
  });

  test("its lines say when they are taken, and pass nothing", async () => {
    open();
    await pick("which");
    expect(screen.getByRole("button", { name: "To reply: taken otherwise" })).toBeTruthy();
    await press("To refund: taken for billing");
    const line = within(screen.getByRole("region", { name: "From which to refund" }));
    expect(line.getByText("billing")).toBeTruthy();
    expect(line.queryByText("What it passes")).toBeNull();
    await userEvent.click(line.getByRole("button", { name: "Change how which chooses" }));
    await press("From sort: only sets the order");
    expect(screen.getByText("A choice receives nothing. Its rules look at earlier steps.")).toBeTruthy();
  });

  test("deleting one asks first", async () => {
    const sent = open();
    await pick("which");
    await press("Delete step");
    expect(screen.getByText("refund, fix and reply will then always run.")).toBeTruthy();
    await press("Delete which");
    expect(await sent()).toMatchObject({ removed: ["which"], changed: { sort: { next: ["refund", "fix", "reply"] } } });
  });

  test("deleting a step that only follows a choice says what its users get", async () => {
    open();
    await pick("refund");
    await press("Delete step");
    expect(screen.getByText("reply uses its output, and will receive the run's message instead.")).toBeTruthy();
    await press("Keep it");
    await pick("sort");
    await press("Delete step");
    expect(screen.getByText("which uses its output, and will need something else.")).toBeTruthy();
  });

  test("one that holds a key can't be changed, and nor can its lines", async () => {
    open(support(), { "steps.which.choice": "This holds a key." });
    await pick("which");
    expect(screen.getByLabelText<HTMLInputElement>("Every path that fits").disabled).toBe(true);
    expect(group("Path 1").getByLabelText<HTMLSelectElement>("Goes to").disabled).toBe(true);
    expect(screen.queryByRole("button", { name: "Add a path" })).toBeNull();
    expect(dotOf("which")).toBeNull();
  });

  test("every step can have the run's message", async () => {
    const sent = open();
    await pick("reply");
    await userEvent.selectOptions(screen.getByLabelText("Part 1 comes from"), "The run's message");
    expect((await sent()).changed.reply.inputs[0]).toEqual(output("__initial__", "request"));
  });
});
