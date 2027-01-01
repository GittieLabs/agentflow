import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test } from "vitest";
import { App } from "./App";
import { named, serve } from "./testing";

const step = { id: "plan", agent: "plan", handler: null, repeats: false, next: [] };
const PROJECT = {
  name: "Helper", workflows: [], problems: [], tool_labels: {}, restart_needed: [], editing: null as string | null, texts: [], deleted: [],
  agents: [{ ...named("plan"), description: "", variables: [], graph: [step], problems: [] }],
};
const part = (name: string, changes = {}) => ({ name, kind: "text", about: "", choices: [] as string[], optional: false, ...changes });
const row = (name: string, changes = {}) => ({ ...part(name), each: null, was: name as string | null, ...changes });
const ROWS = [
  row("title", { about: "A short title" }), row("verdict", { kind: "choice", choices: ["ready", "not yet"] }),
  row("sections", { kind: "list", each: [part("heading"), part("words", { kind: "number", optional: true })] }),
];
const FILE = "context/agents/plan.prompt.md";
const opened = (returns?: object[], changes = {}) => ({
  kind: "agent", name: "plan", file: FILE, hash: "h1", values: { name: "plan", body: "Plan.", ...(returns && { returns }) },
  same_name: [], others: {}, problems: [], locked: {}, unreadable: null, used_by: [], ...changes,
});
const PREVIEW = { name: "plan", problems: [] as object[], blocked: false, tries: [], files: [{ file: FILE, was: null, lines: [] }] };
const CHOICES = { providers: [], models: {}, texts: [], tools: [], defaults: {}, agents: [], handlers: [], results: {} };
const open = async (found: object = opened(ROWS), answers: Parameters<typeof serve>[0] = {}) => {
  history.replaceState(null, "", "/#/edit/agent/plan");
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: PROJECT }, "GET /api/runs": { body: { runs: [] } },
    "GET /api/edit/choices": { body: CHOICES }, "POST /api/edit/open": { body: found }, "POST /api/edit/preview": ({ changes }) => ({ body: Object.keys(changes).length ? PREVIEW : { ...PREVIEW, files: [] } }), ...answers,
  });
  render(<App />);
  await screen.findByLabelText("Instructions");
  return made;
};
type Made = ReturnType<typeof serve>;
const previews = (made: Made) => made.filter(([, path]) => path === "/api/edit/preview").map(([, , body]) => (body as any).changes);
const sends = (made: Made, returns: unknown) =>
  waitFor(() => expect(previews(made).at(-1)).toEqual(returns === undefined ? {} : { returns }));
const all = () => screen.getByRole("group", { name: "Gives back" });
const one = (name: string) => within(all()).getByRole("group", { name });
const radio = (name: string) => within(all()).getByRole<HTMLInputElement>("radio", { name });
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const at = (group: string, label: string) => within(one(group)).getAllByLabelText<HTMLInputElement>(label)[0]!;
const type = (element: HTMLElement, value: string) => fireEvent.change(element, { target: { value } });
const press = (name: string) => userEvent.click(button(name));
afterEach(() => sessionStorage.clear());

test("an agent gives back text until it is given named results, and again after", async () => {
  const made = await open(opened());
  const fields = [...document.querySelectorAll("form label, form legend")].map((each) => each.textContent);
  expect(fields.indexOf("Gives back")).toBe(fields.indexOf("Instructions") + 1);
  expect(radio("Text, as it writes it").checked).toBe(true);
  await userEvent.click(radio("Named results"));
  expect(document.activeElement).toBe(at("result 1", "Name"));
  type(at("result 1", "Name"), "title");
  await sends(made, [row("title", { was: null })]);
  await userEvent.click(radio("Text, as it writes it"));
  expect(within(all()).queryByLabelText("Name")).toBeNull();
  await sends(made, undefined);
  await userEvent.click(radio("Named results"));
  expect(at("title", "Name").value).toBe("title");
  await sends(made, [row("title", { was: null })]);
});

test("what each result has", async () => {
  const made = await open();
  expect(radio("Named results").checked).toBe(true);
  expect(at("title", "What it is").value).toBe("A short title");
  expect(at("verdict", "Choices, one on each line").value).toBe("ready\nnot yet");
  expect(within(one("title")).queryByLabelText("Choices, one on each line")).toBeNull();
  const kinds = (group: string) => within(at(group, "Kind")).getAllByRole("option").map((option) => option.textContent);
  expect(kinds("title")).toEqual(["Text", "One of a list", "Yes or no", "Number", "List"]);
  expect(kinds("words in sections")).toEqual(["Text", "One of a list", "Yes or no", "Number"]);
  expect(at("words in sections", "Can be left out").checked).toBe(true);
  type(at("title", "What it is"), "Its name");
  await userEvent.click(at("title", "Can be left out"));
  await sends(made, [{ ...ROWS[0], about: "Its name", optional: true }, ROWS[1], ROWS[2]]);
});

test("choices can be typed as they come", async () => {
  const made = await open();
  const choices = at("verdict", "Choices, one on each line");
  type(choices, "yes \n\n no\n");
  expect(at("verdict", "Choices, one on each line").value).toBe("yes \n\n no\n");
  await sends(made, [ROWS[0], { ...ROWS[1], choices: ["yes", "no"] }, ROWS[2]]);
  type(choices, "ready\nnot yet\n"); // The same as in the file
  await sends(made, undefined);
});

test("parts of a list's items", async () => {
  const made = await open(opened([row("all", { kind: "list" })]));
  const items = at("all", "Each item is") as unknown as HTMLSelectElement;
  expect(within(items).getAllByRole("option").map((option) => option.textContent)).toEqual(["Text", "Several named parts"]);
  items.focus();
  await userEvent.selectOptions(items, "Several named parts");
  expect(document.activeElement).toBe(items); // The choice may still be being typed
  type(at("part 1 in all", "Name"), "heading");
  await press("Add a part to all");
  expect(document.activeElement).toBe(at("part 2 in all", "Name"));
  await sends(made, [row("all", { kind: "list", each: [part("heading"), part("")] })]);
  await press("Remove part 2 in all");
  expect(document.activeElement).toBe(button("Remove heading in all"));
  await userEvent.selectOptions(items, "Text");
  await sends(made, undefined);
  await userEvent.selectOptions(items, "Several named parts");
  expect(at("heading in all", "Name").value).toBe("heading");
  await press("Remove heading in all"); // Without any parts, each item is text
  expect(document.activeElement).toBe(items);
  expect(items.selectedOptions[0]!.textContent).toBe("Text");
  await sends(made, undefined);
});

test("changing the kind and back keeps the choices and parts, and sends only what fits", async () => {
  const made = await open();
  await userEvent.selectOptions(at("verdict", "Kind"), "Text");
  await userEvent.selectOptions(at("sections", "Kind"), "Number");
  await sends(made, [ROWS[0], { ...ROWS[1], kind: "text", choices: [] }, { ...ROWS[2], kind: "number", each: null }]);
  await userEvent.selectOptions(at("verdict", "Kind"), "One of a list");
  await userEvent.selectOptions(at("sections", "Kind"), "List");
  await sends(made, undefined);
  expect(at("heading in sections", "Name").value).toBe("heading");
});

test("ordering and removing keep the focus", async () => {
  const made = await open();
  expect(screen.getByText("The model makes them in this order, so put reasons before a decision.")).toBeTruthy();
  expect(button("Move title up").disabled).toBe(true);
  await press("Move sections up");
  expect(document.activeElement).toBe(button("Move sections up"));
  await press("Move sections up");
  expect(document.activeElement).toBe(button("Move sections down"));
  await sends(made, [ROWS[2], ROWS[0], ROWS[1]]);
  await press("Move words in sections up");
  expect(document.activeElement).toBe(button("Move words in sections down"));
  await press("Remove title");
  expect(document.activeElement).toBe(button("Remove verdict"));
  await press("Remove verdict");
  expect(document.activeElement).toBe(button("Remove sections"));
  expect(screen.queryByText(/The model makes them in this order/)).toBeNull();
  await press("Remove sections");
  expect(document.activeElement).toBe(radio("Text, as it writes it"));
  await sends(made, []);
});

test("one that was added is reached at once, and is called by its place until it has a name", async () => {
  const made = await open();
  await press("Add a result");
  expect(document.activeElement).toBe(at("result 4", "Name"));
  expect(button("Move result 4 up")).toBeTruthy();
  expect(button("Remove result 4")).toBeTruthy();
  await sends(made, [...ROWS, row("", { was: null })]);
});

test("a new name is sent with the old one, and taking it back leaves nothing to save", async () => {
  const made = await open();
  type(at("title", "Name"), "heading");
  await sends(made, [{ ...ROWS[0], name: "heading" }, ROWS[1], ROWS[2]]);
  expect(button("Review and save").disabled).toBe(false);
  type(at("heading", "Name"), "title");
  await sends(made, undefined);
  expect(button("Review and save").disabled).toBe(true);
});

test("a mistake is beside its field", async () => {
  const wrong = (setting: string, message: string) => ({ severity: "error", message, file: FILE, setting, fix: "Fix it." });
  await open(opened(ROWS), { "POST /api/edit/preview": { body: { ...PREVIEW, blocked: true, problems: [
    wrong("returns.0.name", "Bad name."), wrong("returns.2.each.1.kind", "Bad kind."), wrong("returns.1.choices", "Few choices."),
    wrong("returns", "It is used."),
  ] } } });
  type(at("title", "What it is"), "x");
  for (const [group, label, message] of [
    ["title", "Name", "Bad name."], ["words in sections", "Kind", "Bad kind."], ["verdict", "Choices, one on each line", "Few choices."],
  ] as const) {
    const said = await screen.findByText(message);
    const control = at(group, label);
    expect(control.getAttribute("aria-invalid")).toBe("true");
    expect(document.getElementById(control.getAttribute("aria-describedby")!)!.contains(said)).toBe(true);
    expect(screen.getAllByText(message)).toHaveLength(1);
  }
  expect(at("sections", "Name").getAttribute("aria-invalid")).toBeNull();
  expect(document.getElementById(all().getAttribute("aria-describedby")!)!.textContent).toContain("It is used.");
  expect(screen.queryByRole("list", { name: "Problems" })).toBeNull();
});

test("one that can't be changed says why, and can be read", async () => {
  await open(opened(ROWS, { locked: { returns: "It holds an API key." } }));
  expect(within(all()).getByText("It holds an API key.")).toBeTruthy();
  expect([at("title", "Name").value, at("title", "Name").disabled]).toEqual(["title", true]);
  expect(radio("Named results").disabled).toBe(true);
  expect(within(all()).queryAllByRole("button")).toEqual([]);
});

test("a mistake made by hand isn't shown as if it gave back text", async () => {
  await open(opened([], { locked: { returns: "This has a mistake." } }));
  expect(within(all()).getByText("This has a mistake.")).toBeTruthy();
  expect(within(all()).queryAllByRole("radio")).toEqual([]);
});

test("changes can be moved to a newer file that has other results", async () => {
  let newer = false;
  const made = await open(opened(ROWS), {
    "POST /api/edit/open": () => ({ body: newer ? opened([ROWS[1]!], { hash: "h2" }) : opened(ROWS) }),
    "POST /api/edit/preview": ({ hash }) => (newer && hash === "h1" ? { status: 409, body: { message: "It changed." } } : { body: PREVIEW }),
  });
  newer = true;
  type(at("title", "What it is"), "x");
  await userEvent.click(await screen.findByRole("button", { name: "Apply my changes to the new version" }));
  await sends(made, [{ ...ROWS[0], about: "x", was: null }, ROWS[1], { ...ROWS[2], was: null }]);
});

test("an agent's page says what it gives back", async () => {
  const config = {
    name: "plan", description: "", file: FILE, instructions: "Plan.", provider: null, model: null, model_from: null, tools: [], context: [],
    settings: { max_tokens: 1, max_tool_rounds: 1 }, chosen: [], results: [...ROWS, row("done", { kind: "yes or no", optional: true })],
  };
  history.replaceState(null, "", "/#/agent/plan");
  const answers = {
    "GET /api/session": { status: 204 }, "GET /api/project": { body: PROJECT }, "GET /api/runs": { body: { runs: [] } },
    "GET /api/config/agent/plan": { body: config },
  };
  serve(answers);
  const { unmount } = render(<App />);
  const list = await screen.findByRole("list", { name: "Gives back" });
  expect(within(list).getAllByRole("listitem").map((item) => item.textContent)).toEqual([
    "title TextA short title", "verdict One of a listready, not yet",
    "sections ListEach item has: heading (Text), words (Number, can be left out)", "done Yes or no, can be left out",
  ]);
  unmount();
  serve({ ...answers, "GET /api/config/agent/plan": { body: { ...config, results: [] } } });
  render(<App />);
  await screen.findByText("It can't use any tools.");
  expect(screen.queryByText("Gives back")).toBeNull();
});
