import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test } from "vitest";
import type { Problem, StepValues } from "./api";
import { App } from "./App";
import { output } from "./steps";
import { named, serve } from "./testing";

const PROJECT = {
  name: "Helper", problems: [], tool_labels: {}, restart_needed: [], editing: null, texts: [], deleted: [],
  agents: [{ ...named("writer"), description: "", variables: [], graph: [], problems: [] }],
  workflows: [{ ...named("report", "workflows"), description: "", variables: [], graph: [], problems: [] }],
};
const RUN = { name: "message", value: "", step: "__initial__", artifact: null };
const step = (id: string, next: string[], from: string | null, more: Partial<StepValues> = {}): StepValues => ({
  id, agent: "writer", handler: null, inputs: [from ? output(from) : RUN], repeats: null, next, when: "turn",
  stops_run: false, others: {}, ...more,
});
const STEPS = [
  step("draft", ["cut"], null), step("cut", ["save"], "draft", { agent: null, handler: "split" }),
  step("save", [], "cut", { stops_run: true, others: { house_rule: 1 } }),
];
const FILE = "context/workflows/report.workflow.md";
const OPENED = {
  kind: "workflow", name: "report", file: FILE, hash: "h1", same_name: [], others: { trigger: "api" }, problems: [] as Problem[],
  values: { name: "report", description: "", steps: STEPS, body: "For developers" }, locked: {}, unreadable: null, used_by: [],
};
const CHOICES = {
  providers: [], models: {}, texts: [], tools: [], defaults: {}, agents: ["checker", "planner", "writer"],
  handlers: [{ name: "split", label: "Split into parts", description: "Cuts at commas", lists: ["items"], results: null }],
  results: { checker: [], writer: [], planner: [{ name: "title", kind: "text" }, { name: "sections", kind: "list" }] },
};
const PREVIEW = {
  name: "report", problems: [] as Problem[], blocked: false, tries: [{ name: "report", variables: [] as string[] }],
  files: [{ file: FILE, was: null, lines: [["added", "new"]] }],
};
type Answers = Parameters<typeof serve>[0];
const open = (answers: Answers = {}, address = "#/edit/workflow/report") => {
  history.replaceState(null, "", `/${address}`);
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: PROJECT }, "GET /api/runs": { body: { runs: [] } },
    "GET /api/edit/choices": { body: CHOICES }, "POST /api/edit/open": { body: OPENED },
    "POST /api/edit/preview": { body: PREVIEW }, ...answers,
  });
  render(<App />);
  return made;
};
const withSteps = (steps: StepValues[], more = {}): Answers =>
  ({ "POST /api/edit/open": { body: { ...OPENED, values: { ...OPENED.values, steps }, ...more } } });
const problem = (setting: string, message: string): Problem => ({ severity: "error", message, file: FILE, setting, fix: null });
const last = (made: ReturnType<typeof serve>) =>
  (made.filter((request) => request[1] === "/api/edit/preview").at(-1)?.[2] as any)?.changes;
const field = (name: string | RegExp) => screen.findByLabelText<HTMLInputElement>(name);
const button = (name: string | RegExp) => screen.getByRole<HTMLButtonElement>("button", { name });
const type = (element: HTMLElement, value: string) => {
  element.focus();
  fireEvent.change(element, { target: { value } });
};
const list = async () => within(await screen.findByRole("list", { name: "Steps" }));
const pick = async (name: string) =>
  userEvent.click((await list()).getByRole("button", { name: new RegExp(`^${name} `) }));
const form = (name: string) => within(screen.getByRole("region", { name }));
const choose = async (label: string, words: string) => userEvent.selectOptions(await field(label), words);
afterEach(() => sessionStorage.clear());

// ── The steps ────────────────────────────────────────────────────────────────

test("a step is chosen from the list or the diagram", async () => {
  open();
  expect((await field("Step name")).value).toBe("draft");
  await pick("cut");
  expect(document.activeElement?.textContent).toBe("cut");
  expect((await field("What it does")).value).toBe("handler split");
  expect(screen.getByText("Cuts at commas")).toBeTruthy();
  const diagram = document.querySelector<HTMLElement>(".graph")!;
  fireEvent.click(within(diagram).getByText("save"));
  expect((await field("Step name")).value).toBe("save");
  expect(form("save").getByText("house_rule")).toBeTruthy();
  expect(screen.getByText("trigger")).toBeTruthy();
  expect(screen.getByText("For developers")).toBeTruthy();
});

test("each field sends only its change, and a reload keeps it", async () => {
  const made = open();
  await field("Step name");
  await choose("What it does", "checker");
  await userEvent.click(await field("As soon as it's ready"));
  await userEvent.click(await field("Stop the run"));
  await waitFor(() => expect(last(made)).toEqual({
    steps: { changed: { draft: { agent: "checker", when: "ready", stops_run: true } } } }));
  expect(JSON.parse(sessionStorage.getItem(`edit:#/edit/workflow/${encodeURIComponent(FILE)}`)!).changes).toEqual(last(made));
  await choose("What it does", "Split into parts");
  await waitFor(() => expect(last(made).steps.changed.draft).toMatchObject({ agent: null, handler: "split" }));
  await choose("What it does", "writer");
  await userEvent.click(await field("In turn"));
  await userEvent.click(await field("Carry on"));
  await waitFor(() => expect(last(made)).toEqual({}));
});

test("what comes next can't make a loop", async () => {
  const made = open();
  await pick("cut");
  const then = within(screen.getByRole("group", { name: "Then" }));
  expect(then.getAllByRole("checkbox").map((box) => (box as HTMLInputElement).labels![0]!.textContent)).toEqual(["save"]);
  await userEvent.click(then.getByLabelText("save"));
  // Nothing leads to it now, so it starts the run
  await waitFor(() => expect(last(made)).toEqual({ steps: { changed: { cut: { next: [] }, save: { inputs: [RUN] } } } }));
  await userEvent.click(then.getByLabelText("save"));
  await waitFor(() => expect(last(made)).toEqual({}));
});

test("a tick only sets the order if what the step receives can't be changed here", async () => {
  const two = [step("draft", [], null), step("save", [], null, { inputs: [output("gone")] })];
  const made = open(withSteps(two, { locked: { "steps.save.inputs": "It uses an anchor." } }));
  await pick("draft");
  await userEvent.click(within(screen.getByRole("group", { name: "Then" })).getByLabelText("save"));
  await waitFor(() => expect(last(made)).toEqual({ steps: { changed: { draft: { next: ["save"] } } } }));
});

test("adding a step selects it, ready to be named", async () => {
  const made = open();
  await userEvent.click((await list()).getByRole("button", { name: "Add a step after draft" }));
  await userEvent.click(button("Decide later"));
  const name = await field("Step name");
  expect([name.value, document.activeElement]).toEqual(["step-1", name]);
  type(name, "check");
  await choose("What it does", "checker");
  await waitFor(() => expect(last(made).steps).toEqual({
    changed: { draft: { next: ["check"] }, cut: { inputs: [output("check")] } },
    added: [{
      after: "draft", id: "check", agent: "checker", handler: null, inputs: [output("draft")], repeats: null,
      next: ["cut"], when: "ready", stops_run: true }],
  }));
  await userEvent.click(button("Add another step to follow this"));
  await userEvent.click(button("Decide later"));
  await waitFor(() => expect(last(made).steps.added.map((each: any) => [each.id, each.after, each.next])).toEqual([
    ["check", "draft", ["cut", "step-1"]], ["step-1", "check", []]]));
});

test("deleting a step asks when something uses it, and passes on what it received", async () => {
  const made = open();
  await field("Step name");
  await userEvent.click(button("Delete step"));
  const asked = screen.getByRole("region", { name: "Delete draft" });
  expect(asked.textContent).toContain("cut uses its output, and will receive the run's message instead.");
  expect(asked.textContent).toContain("may look this step up by name");
  await userEvent.click(within(asked).getByRole("button", { name: "Delete draft" }));
  expect((await field("Step name")).value).toBe("cut");
  expect(document.activeElement?.textContent).toContain("cut");
  await waitFor(() => expect(last(made)).toEqual({ steps: { changed: { cut: { inputs: [RUN] } }, removed: ["draft"] } }));
  await pick("save"); // Nothing uses it, so there is nothing to ask
  await userEvent.click(button("Delete step"));
  await waitFor(() => expect(last(made).steps.removed).toEqual(["draft", "save"]));
});

test("a step that used a named result of a deleted one needs a new source", async () => {
  const title = { ...output("cut"), value: "cut.artifacts.title", artifact: "title" };
  const steps = [STEPS[0]!, { ...STEPS[1]!, next: ["save", "keep"] }, step("save", [], null, { inputs: [title] }), step("keep", [], "cut")];
  open(withSteps(steps));
  await pick("cut");
  await userEvent.click(button("Delete step"));
  const asked = screen.getByRole("region", { name: "Delete cut" });
  expect(asked.textContent).toContain("keep uses its output, and will receive draft's instead.");
  expect(asked.textContent).toContain("save uses its output, and will need something else.");
  await userEvent.click(within(asked).getByRole("button", { name: "Delete cut" }));
  expect((await list()).getByText("Needs a new source")).toBeTruthy();
  await pick("save");
  expect(screen.getByText(/which isn't in this workflow any more/)).toBeTruthy();
});

test("renaming a step changes what refers to it, but never to a name that can't be used", async () => {
  const made = open();
  const name = await field("Step name");
  expect(screen.getByText(/cut runs a Python function later/)).toBeTruthy();
  for (const typed of ["c", "cu", "cut"]) type(name, typed);
  expect(name.value).toBe("cut");
  expect(screen.getByText("Another step has this name.")).toBeTruthy();
  await waitFor(() => expect(last(made)).toEqual({}));
  type(name, "cut 2");
  expect(screen.getByText(/Spaces aren't allowed/)).toBeTruthy();
  type(name, "cuts");
  expect(document.activeElement).toBe(name);
  await waitFor(() => expect(last(made)).toEqual({
    steps: { changed: { draft: { id: "cuts" }, cut: { inputs: [output("cuts")] } } } }));
});

test("mistakes are shown in their step, and marked on the others", async () => {
  const problems = [
    problem("nodes.draft.agent", "There is no agent called 'writer'."), problem("nodes.save.inputs.message", "No such step."),
    problem("nodes.save", "Something is odd."), problem("nodes", "These steps lead back to each other."),
  ];
  open({ "POST /api/edit/preview": { body: { ...PREVIEW, problems, blocked: true } } });
  const does = await field("What it does");
  await waitFor(() => expect(does.getAttribute("aria-invalid")).toBe("true"));
  const message = screen.getByText("There is no agent called 'writer'.");
  expect(does.getAttribute("aria-describedby")).toBe(message.closest("[id]")!.id);
  expect((await list()).getAllByText("Has a mistake")).toHaveLength(2);
  expect(screen.getByText("These steps lead back to each other.")).toBeTruthy();
  expect(screen.queryByRole("list", { name: "Problems" })).toBeNull();
  await pick("save");
  expect(form("save").getByText("No such step.")).toBeTruthy();
  expect(form("save").getByText("Something is odd.")).toBeTruthy();
});

test("changes go onto a version someone else saved", async () => {
  let newer = false;
  const theirs = [step("draft", ["theirs"], null), step("theirs", ["save"], "draft"), step("save", [], "theirs")];
  const made = open({
    "POST /api/edit/open": () => ({ body: newer ? { ...OPENED, hash: "h2", values: { ...OPENED.values, steps: theirs } } : OPENED }),
    "POST /api/edit/preview": ({ hash, changes }) => (
      newer && hash === "h1" ? { status: 409, body: { message: "changed" } } : { body: { ...PREVIEW, changes } }),
  });
  await pick("save");
  await userEvent.click(await field("As soon as it's ready"));
  await pick("cut");
  newer = true;
  await userEvent.click(await field("As soon as it's ready"));
  await userEvent.click(await screen.findByRole("button", { name: "Apply my changes to the new version" }));
  expect((await screen.findByText(/Someone else removed cut/))).toBeTruthy();
  await userEvent.click(button("Continue without them"));
  await waitFor(() => expect(last(made)).toEqual({ steps: { changed: { save: { when: "ready" } } } }));
  expect((await list()).getByText("theirs")).toBeTruthy();
});

test("a step of mine and one of theirs with the same name stay apart, even after a reload", async () => {
  const theirs = step("step-1", [], "save", { agent: "checker" });
  const newer = [STEPS[0]!, STEPS[1]!, { ...STEPS[2]!, next: ["step-1"] }, theirs];
  const mine = { after: "save", id: "step-1", agent: "writer", handler: null, inputs: [output("save")], repeats: null,
    next: [], when: "ready", stops_run: true };
  sessionStorage.setItem("edit:#/edit/workflow/report", JSON.stringify({
    hash: "h1", base: STEPS, changes: { steps: { changed: { save: { next: ["step-1"] } }, added: [mine] } } }));
  const made = open({
    "POST /api/edit/open": { body: { ...OPENED, hash: "h2", values: { ...OPENED.values, steps: newer } } },
    "POST /api/edit/preview": ({ hash }) => (hash === "h1" ? { status: 409, body: { message: "changed" } } : { body: PREVIEW }),
  });
  const apply = await screen.findByRole("button", { name: "Apply my changes to the new version" });
  expect((await list()).getAllByRole("button", { name: /^step-1 / })).toHaveLength(1); // Not both, until they choose
  await userEvent.click(apply);
  expect(await screen.findByText(/so yours is now called step-2/)).toBeTruthy();
  await pick("step-2");
  await userEvent.click(button("Delete step"));
  await waitFor(() => expect(last(made)).toEqual({}));
  expect((await list()).getByRole("button", { name: /^step-1 / })).toBeTruthy();
});

test("a new workflow starts with one step, and nothing is unsaved yet", async () => {
  const made = open({
    "POST /api/edit/open": { body: { ...OPENED, name: "", file: null, hash: null, same_name: [], others: {}, values: { steps: [] } } },
  }, "#/new/workflow");
  await screen.findByRole("heading", { name: "New workflow" });
  expect((await field("Step name")).value).toBe("step-1");
  expect((await field("Comes from") as unknown as HTMLSelectElement).selectedOptions[0]!.text).toBe("The run's message");
  expect(screen.getByText("No changes yet.")).toBeTruthy();
  expect(sessionStorage.length).toBe(0);
  type(await field("Name"), "News");
  await waitFor(() => expect(last(made)).toMatchObject({ name: "News", steps: { added: [{ id: "step-1", after: null }] } }));
  await userEvent.click(button("Discard changes"));
  expect((await field("Step name")).value).toBe("step-1");
  await waitFor(() => expect(screen.getByText("No changes yet.")).toBeTruthy());
});

test("steps and fields that can't be edited say why", async () => {
  open({ ...withSteps(STEPS, { locked: { "steps.draft.inputs": "This contains an API key." } }) });
  expect((await field("Comes from")).disabled).toBe(true);
  expect(screen.getByText("This contains an API key.")).toBeTruthy();
  expect((await field("What it does")).disabled).toBe(false);
});

test("steps with the same name can't be edited at all", async () => {
  open(withSteps([], { locked: { steps: "Two steps are called 'a'. Edit this file by hand." } }));
  expect(await screen.findByText(/Two steps are called/)).toBeTruthy();
  expect(screen.queryByText("Add the first step")).toBeNull();
});

test("trying runs the workflow with its changes", async () => {
  const made = open({
    "POST /api/edit/preview": { body: { ...PREVIEW, tries: [{ name: "report", variables: ["topic"] }] } },
    "POST /api/runs": { status: 201, body: { id: "r1" } },
  });
  await userEvent.click(await field("As soon as it's ready"));
  await waitFor(() => expect(button("Try it").disabled).toBe(false));
  await userEvent.click(button("Try it"));
  type(await field("Message"), "hello");
  type(await field("topic"), "tea");
  await userEvent.click(button("Run without saving"));
  await waitFor(() => expect(made.find(([method, path]) => method === "POST" && path === "/api/runs")?.[2]).toMatchObject({
    kind: "workflow", target: "report", message: "hello", variables: { topic: "tea" },
    edit: { kind: "workflow", changes: { steps: { changed: { draft: { when: "ready" } } } } } }));
});

// ── When a step runs ─────────────────────────────────────────────────────────

const radio = (name: string, description?: string) => screen.findByRole<HTMLInputElement>("radio", { name, description });
const SPLIT = [
  step("draft", ["slow", "other"], null), step("slow", ["after"], "draft"), step("other", [], "draft", { when: "group" }),
  step("after", [], "slow", { when: "ready" }), step("alone", [], null, { when: "ready" }),
];

test("each choice of when a step runs is explained, and read out", async () => {
  open();
  const either = "Nothing else runs at the same time as this step, so either works.";
  expect((await radio("In turn",
    "Never at the same time as another step that runs in turn. Choose this for steps that change the same thing.")).checked).toBe(true);
  expect((await radio("As soon as it's ready", "Beside any other steps. Later steps still wait for it.")).checked).toBe(false);
  expect(screen.queryByRole("radio", { name: "With its group" })).toBeNull();
  expect(screen.getByRole("group", { name: "When it runs", description: either })).toBeTruthy();
  expect(await radio("Carry on", "Later steps receive the error message as its output.")).toBeTruthy();
  expect(screen.getByRole("checkbox", { name: "Repeat for each item in a list", description: /^The step runs once for each/ })).toBeTruthy();
});

test("running with its group is offered only where the file has it, until that is saved", async () => {
  const made = open(withSteps(SPLIT));
  await pick("other");
  expect((await radio("With its group", "Starts with the others that are ready, and the next steps wait for them all.")).checked).toBe(true);
  await userEvent.click(await radio("In turn"));
  await waitFor(() => expect(last(made)).toEqual({ steps: { changed: { other: { when: "turn" } } } }));
  await userEvent.click(await radio("With its group"));
  await waitFor(() => expect(last(made)).toEqual({}));
});

test("steps that hold up one that could start are named, and can all be changed", async () => {
  const made = open(withSteps(SPLIT));
  await pick("after");
  expect(await screen.findByText("This may start late, because other runs with its group.")).toBeTruthy();
  await pick("alone");
  expect(screen.queryByText(/may start late/)).toBeNull(); // It starts at once
  await pick("slow");
  expect(screen.queryByText(/may start late/)).toBeNull(); // It runs in turn itself
  await userEvent.click(await radio("As soon as it's ready"));
  await pick("other");
  await userEvent.click(await radio("In turn"));
  await pick("slow");
  expect(screen.getByText("This may start late, because other runs in turn.")).toBeTruthy();
  await userEvent.click(button("Start them all as soon as they're ready"));
  await waitFor(() => expect(last(made)).toEqual({ steps: { changed: { slow: { when: "ready" }, other: { when: "ready" } } } }));
  expect(screen.queryByText(/may start late/)).toBeNull();
  expect(document.activeElement).toBe(await radio("As soon as it's ready"));
});

test.each([[true, "group"], [false, "turn"]])("changes that 0.18.0 kept in the tab still work: %s", async (parallel, when) => {
  const before = STEPS.map(({ when: _, ...rest }) => ({ ...rest, parallel: !parallel }));
  sessionStorage.setItem("edit:#/edit/workflow/report", JSON.stringify({
    hash: "h1", base: before, changes: { steps: { changed: { draft: { parallel } } } } }));
  const made = open(withSteps(STEPS.map((each) => ({ ...each, when: parallel ? "turn" : "group" }))));
  await waitFor(() => expect(last(made)).toEqual({ steps: { changed: { draft: { when } } } }));
});

test("every change can be undone, and done again", async () => {
  const made = open();
  const name = await field("Step name");
  expect(button("Undo").getAttribute("aria-disabled")).toBe("true");
  for (const typed of ["d", "dr", "outline"]) type(name, typed);
  await userEvent.click((await list()).getByRole("button", { name: "Add a step after cut" }));
  await userEvent.click(button("Decide later"));
  await userEvent.click(button("Delete step"));
  await userEvent.click(button("Delete step-1"));
  type(await field("Description"), "New");
  const sent = { description: "New", steps: { changed: { draft: { id: "outline" }, cut: { inputs: [output("outline")] } } } };
  await waitFor(() => expect(last(made)).toEqual(sent));
  for (const did of ["change the description", "delete step-1", "add step-1", "rename draft to outline"]) await userEvent.click(button(`Undo: ${did}`));
  await waitFor(() => expect(last(made)).toEqual({}));
  expect(document.activeElement).toBe(button("Undo"));
  await pick("draft");
  expect(screen.getByText("No changes yet.")).toBeTruthy();
  for (const did of ["rename draft to outline", "add step-1", "delete step-1", "change the description"]) await userEvent.click(button(`Redo: ${did}`));
  await waitFor(() => expect(last(made)).toEqual(sent));
});

test("undo shows the step that it changed", async () => {
  open();
  await pick("save");
  await userEvent.click(button("Delete step"));
  await pick("draft");
  await userEvent.click(button("Undo: delete save"));
  expect((await field("Step name")).value).toBe("save");
  await userEvent.click(button("Redo: delete save"));
  expect((await field("Step name")).value).toBe("cut");
});

test("the keys for undo leave text boxes to the browser", async () => {
  const made = open();
  const name = await field("Step name");
  type(name, "outline");
  await userEvent.keyboard("{Control>}z{/Control}");
  expect(name.value).toBe("outline");
  (await field("In turn")).focus();
  await userEvent.keyboard("{Meta>}z{/Meta}");
  expect(name.value).toBe("draft");
  await userEvent.keyboard("{Control>}{Shift>}Z{/Shift}{/Control}");
  expect(name.value).toBe("outline");
  await waitFor(() => expect(last(made).steps.changed.draft).toEqual({ id: "outline" }));
});

test("a deleted last step can still be brought back", async () => {
  open(withSteps([STEPS[0]!]));
  await field("Step name");
  await userEvent.click(button("Delete step"));
  await userEvent.click(button("Undo: delete draft"));
  expect((await field("Step name")).value).toBe("draft");
});

test("nothing can be undone into another version of the file", async () => {
  let opened: object = OPENED;
  let status = 200;
  open({
    "POST /api/edit/open": () => ({ body: opened }),
    "POST /api/edit/preview": () => (status === 409 ? { status, body: { code: "changed", message: "It changed." } } : { body: PREVIEW }),
  });
  type(await field("Step name"), "outline");
  opened = { ...OPENED, hash: "h2" };
  status = 409;
  type(await field("Description"), "New");
  const apply = await screen.findByRole("button", { name: "Apply my changes to the new version" });
  expect(button("Undo").getAttribute("aria-disabled")).toBe("true");
  status = 200;
  await userEvent.click(apply);
  await waitFor(() => expect(screen.queryByText("Apply my changes to the new version")).toBeNull());
  expect(button("Undo").getAttribute("aria-disabled")).toBe("true");
  type(await field("Description"), "Newer");
  await userEvent.click(button("Undo: change the description"));
  expect((await field("Description")).value).toBe("New");
});

const CHOICE = { agents: ["checker", "poet", "writer"], handlers: CHOICES.handlers };
const ABOUT = [
  { ...PROJECT.agents[0]!, description: "Writes drafts" }, { ...PROJECT.agents[0]!, ...named("poet"), description: "Rhymes" },
  { ...PROJECT.agents[0]!, ...named("checker"), description: "Checks poems and facts" },
];
const openWithAgents = (answers: Answers = {}) => open({
  "GET /api/project": { body: { ...PROJECT, agents: ABOUT } }, "GET /api/edit/choices": { body: { ...CHOICES, ...CHOICE } }, ...answers });
const offered = () => within(screen.getByRole("list", { name: "What it can do" })).getAllByRole("button").map(({ textContent }) => textContent);

test("a new step is chosen from a list that can be searched", async () => {
  const made = openWithAgents();
  await userEvent.click((await list()).getByRole("button", { name: "Add a step after draft" }));
  expect(screen.getByRole("region", { name: "Add a step after draft" })).toBeTruthy();
  expect(screen.queryByLabelText("Step name")).toBeNull();
  const search = screen.getByRole("searchbox", { name: "Find an agent or a Python function" });
  expect(document.activeElement).toBe(search);
  expect(offered()).toEqual([
    "Choose a path Send the run one way or another, by what an earlier step found.", "checker Checks poems and facts", "poet Rhymes", "writer Writes drafts", "Split into parts Cuts at commas"]);
  await userEvent.type(search, "PO");
  expect(offered()).toEqual(["poet Rhymes", "checker Checks poems and facts"]);
  await userEvent.keyboard("{ArrowDown}{ArrowDown}");
  expect(document.activeElement?.textContent).toContain("checker");
  await userEvent.keyboard("{ArrowUp}{ArrowUp}");
  expect(document.activeElement).toBe(search);
  await userEvent.keyboard("{ArrowDown}{Enter}");
  const name = await field("Step name");
  expect([name.value, document.activeElement]).toEqual(["poet", name]);
  await waitFor(() => expect(last(made).steps.added).toMatchObject([{ id: "poet", agent: "poet", next: ["cut"] }]));
});

test("adding can be left, or what the step does can wait", async () => {
  const made = openWithAgents();
  await userEvent.click(await screen.findByRole("button", { name: "Fill the window" }));
  const add = button("Add a step before these");
  await userEvent.click(add);
  expect(screen.getByRole("region", { name: "Add a step at the start" })).toBeTruthy();
  await userEvent.type(screen.getByRole("searchbox"), "xyz");
  expect(screen.getByText("Nothing matches.")).toBeTruthy();
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("searchbox")).toBeNull();
  expect(document.activeElement).toBe(add);
  expect(button("Leave the full window")).toBeTruthy();
  await waitFor(() => expect(last(made)).toEqual({}));
  await userEvent.click(button("Add another step to follow this")); // In the form that the list replaces
  await userEvent.click(button("Don't add a step"));
  expect(document.activeElement).toBe(button("Add another step to follow this"));
  await userEvent.click(add);
  await userEvent.click(button("Decide later"));
  expect((await field("Step name")).value).toBe("step-1");
});

test("choosing another step leaves the list, and so does undoing", async () => {
  openWithAgents();
  await userEvent.click((await list()).getByRole("button", { name: "Add a step after draft" }));
  await pick("cut");
  expect((await field("Step name")).value).toBe("cut");
  type(await field("Step name"), "parts");
  await userEvent.click((await list()).getByRole("button", { name: "Add a step after parts" }));
  await userEvent.click(button("Undo: rename cut to parts"));
  expect((await field("Step name")).value).toBe("cut");
});

test("without agents, it says to make one first", async () => {
  open({ "GET /api/edit/choices": { body: { ...CHOICES, agents: [], handlers: [] } } });
  await userEvent.click((await list()).getByRole("button", { name: "Add a step after draft" }));
  const region = within(screen.getByRole("region", { name: "Add a step after draft" }));
  expect(region.getByText(/Make an agent first, as steps choose from them/)).toBeTruthy();
  expect(region.getByRole("link", { name: "New agent" }).getAttribute("href")).toBe("#/new/agent");
  expect(region.queryByRole("searchbox")).toBeNull();
});

test("what a change did is said under the diagram, until the next", async () => {
  open();
  await pick("draft");
  const said = () => document.querySelector(".said")!.textContent;
  const then = () => within(screen.getByRole("group", { name: "Then" }));
  await userEvent.click(then().getByLabelText("save"));
  expect(said()).toBe("save now receives the output of cut and draft.");
  expect(document.querySelector(".said")!.getAttribute("role")).toBe("status");
  expect(document.querySelector(".react-flow__edge.new")?.getAttribute("data-id")).toBe('["draft","save"]');
  await userEvent.click(button("Undo: connect draft to save"));
  expect(said()).toBe("Undone: connect draft to save.");
  expect(document.querySelector(".react-flow__edge.new")).toBeNull();
  await userEvent.click(button("Redo: connect draft to save"));
  expect(said()).toBe("Redone: connect draft to save.");
  await userEvent.click(await field("Carry on"));
  expect(said()).toBe("");
});

const panel = (from: string, to: string) => within(screen.getByRole("region", { name: `From ${from} to ${to}` }));

test("a line can be opened from either of its steps, and changed", async () => {
  const made = open(withSteps([{ ...STEPS[0]!, agent: "planner" }, ...STEPS.slice(1)]));
  await field("Step name");
  await userEvent.click(button("To cut: passes its output"));
  const heading = screen.getByRole("heading", { name: "From draft to cut" });
  expect(document.activeElement).toBe(heading);
  expect(screen.queryByLabelText("Step name")).toBeNull();
  await userEvent.click(panel("draft", "cut").getByLabelText("A named result"));
  expect(within(panel("draft", "cut").getByLabelText("Name of the result")).getAllByRole("option").map(({ textContent }) => textContent))
    .toEqual(["title (Text)", "sections (List)"]);
  await waitFor(() => expect(last(made).steps.changed.cut.inputs).toMatchObject([{ name: "message", value: "draft.artifacts.title" }]));
  await userEvent.click(panel("draft", "cut").getByLabelText("Nothing. It only sets the order."));
  await waitFor(() => expect(last(made).steps.changed.cut.inputs).toEqual([]));
  await userEvent.click(panel("draft", "cut").getByLabelText("Its output"));
  await waitFor(() => expect(last(made)).toEqual({}));
  await userEvent.click(button("Back to draft"));
  expect(document.activeElement).toBe(button("To cut: passes its output"));
  await pick("save");
  await userEvent.click(button("From cut: passes its output"));
  await userEvent.click(panel("cut", "save").getByLabelText("A named result"));
  expect(panel("cut", "save").getByText("It has made items before.")).toBeTruthy();
});

test("a line that passes something that doesn't exist says so", async () => {
  const wrong = { ...output("draft"), value: "draft.artifacts.titel", artifact: "titel" };
  const planner = { ...STEPS[0]!, agent: "planner" };
  open(withSteps([planner, { ...STEPS[1]!, inputs: [wrong] }, STEPS[2]!]));
  await field("Step name");
  const label = document.querySelector(".line-label")!;
  expect(label.textContent).toBe("titel, which doesn't exist");
  expect(label.className).toContain("bad");
  await userEvent.click(button("To cut: passes titel, which doesn't exist"));
  await userEvent.selectOptions(panel("draft", "cut").getByLabelText("Name of the result"), "title (Text)");
  expect(document.querySelector(".line-label")!.textContent).toBe("title");
  expect(document.querySelector(".line-label")!.className).not.toContain("bad");
});

test("a line from a step that gives back text has no named results to choose", async () => {
  open();
  await field("Step name");
  await userEvent.click(button("To cut: passes its output"));
  expect(panel("draft", "cut").queryByLabelText("A named result")).toBeNull();
});

test("a line can be removed, or given a step", async () => {
  const made = open();
  await field("Step name");
  await userEvent.click(button("To cut: passes its output"));
  await userEvent.click(button("Add a step here"));
  expect(screen.getByRole("region", { name: "Add a step between draft and cut" })).toBeTruthy();
  await userEvent.keyboard("{Escape}");
  expect(document.activeElement).toBe(button("Add a step here"));
  await userEvent.click(button("Remove this connection"));
  expect((await field("Step name")).value).toBe("cut");
  expect(document.querySelector(".said")!.textContent).toBe("cut no longer receives anything from draft. It receives the run's message.");
  await waitFor(() => expect(last(made).steps.changed).toEqual({ draft: { next: [] }, cut: { inputs: [RUN] } }));
});

test("a line that passes several things, or a list, says so", async () => {
  const title = { name: "title", value: "draft.artifacts.title", step: "draft", artifact: "title" };
  const sections = { ...title, name: "", value: "draft.artifacts.sections", artifact: "sections" };
  open(withSteps([step("draft", ["cut", "each"], null, { agent: "planner" }), step("cut", [], null, { inputs: [output("draft", "draft"), title] }),
    step("each", [], null, { repeats: sections, inputs: [output("__loop__")] })]));
  await field("Step name");
  await userEvent.click(button("To each: passes sections"));
  expect(panel("draft", "each").getByText("each repeats for each item in sections.")).toBeTruthy();
  expect(screen.queryByLabelText("Its output")).toBeNull();
  await userEvent.click(button("Back to draft"));
  await userEvent.click(button("To cut: passes its output, title"));
  expect(panel("draft", "cut").getByText("cut receives its output and title.")).toBeTruthy();
  await userEvent.click(button("Change what cut receives"));
  expect((await field("Step name")).value).toBe("cut");
});

test("what can't be changed here in a line says why", async () => {
  const locked = { "steps.cut.inputs": "It uses an anchor.", "steps.draft.next": "It is shared." };
  open(withSteps(STEPS, { locked }));
  await field("Step name");
  await userEvent.click(button("To cut: passes its output"));
  expect(panel("draft", "cut").getByText(/It uses an anchor/)).toBeTruthy();
  expect(panel("draft", "cut").getByText(/It is shared/)).toBeTruthy();
  expect((panel("draft", "cut").getByLabelText("Its output") as HTMLInputElement).disabled).toBe(true);
  expect(button("Remove this connection").disabled).toBe(true);
  expect(button("Add a step here").disabled).toBe(true);
});

const key = (name: string, more = {}) => fireEvent.keyDown(screen.getByRole("group", { name: /^Diagram/ }), { key: name, ...more });

test("the Delete key never removes what wasn't chosen", async () => {
  open();
  await field("Step name");
  await userEvent.click(button("To cut: passes its output"));
  key("Delete");
  const names = async () => (await list()).getAllByRole("button", { name: /^Add a step after/ }).length;
  const before = await names();
  key("Delete", { repeat: true }); // Held down
  key("Delete"); // Pressed twice
  expect(await names()).toBe(before);
  expect(screen.queryByRole("region", { name: /^Delete/ })).toBeNull();
  expect(document.querySelector(".said")!.textContent).toBe("To delete something else, choose its step or line first.");
});

test("the Delete key says why a line can't be removed here", async () => {
  const made = open(withSteps(STEPS, { locked: { "steps.draft.next": "It is shared." } }));
  await field("Step name");
  await userEvent.click(button("To cut: passes its output"));
  key("Delete");
  expect(document.querySelector(".said")!.textContent).toBe("This connection can't be removed here. It is shared.");
  expect(panel("draft", "cut")).toBeTruthy();
  expect(last(made) ?? {}).toEqual({});
});

test("the keyboard focus stays when the only step is deleted, and when that is undone", async () => {
  open(withSteps([step("only", [], null)]));
  await field("Step name");
  await userEvent.click(button("Delete step"));
  await waitFor(() => expect(document.activeElement).toBe(button("Add the first step")));
  await userEvent.click(button("Undo: delete only"));
  await waitFor(() => expect(document.activeElement?.textContent).toMatch(/^only/));
});
