import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test } from "vitest";
import { App } from "./App";
import { named, serve } from "./testing";

const step = { id: "writer", agent: "writer", handler: null, repeats: false, next: [] };
const PROJECT = {
  name: "Helper", workflows: [], problems: [], tool_labels: {}, restart_needed: [], editing: null as string | null,
  agents: [{ ...named("writer"), description: "", variables: [], graph: [step], problems: [] }],
  texts: [{ name: "shared/style.context.md", label: "style", used_by: ["writer"], editable: true, file: "context/shared/style.context.md" }], deleted: [],
};
const VALUES = {
  name: "writer", description: "Writes", provider: "google", model: "g-1", tools: ["search", "send"],
  context_files: ["shared/a.context.md", "shared/b.context.md"], max_tokens: 500, body: "# Write\n\nWell.",
};
const OPENED = {
  kind: "agent", name: "writer", file: "context/agents/writer.prompt.md", hash: "h1", values: VALUES,
  same_name: [], others: { temperature: 0.2 }, problems: [], locked: {}, unreadable: null,
  used_by: [{ kind: "workflow", name: "report", file: "w.md" }],
};
const text = (name: string) => ({ name: `shared/${name}.context.md`, label: name, used_by: [], editable: true, file: `context/shared/${name}.context.md` });
const CHOICES = {
  providers: [{ name: "google", why_not: null }, { name: "anthropic", why_not: "ANTHROPIC_API_KEY isn't set." }],
  models: { google: ["g-1", "g-2"] }, texts: [text("a"), text("b"), text("c")],
  tools: [
    { name: "search", label: "Search the library", description: "Finds books", always_asks: false },
    { name: "send", label: "Send an email", description: "", always_asks: true },
    { name: "print", label: "Print", description: "", always_asks: false },
  ],
  defaults: { max_tokens: 4096, max_tool_rounds: 6, max_total_tokens: null, max_seconds: null, provider: "google", model: "g-1" },
};
const PREVIEW = {
  name: "writer", problems: [] as object[], blocked: false, tries: [{ name: "writer", variables: ["topic"] }],
  files: [{ file: OPENED.file, was: null, lines: [["same", "---"], ["removed", "old"], ["added", "new"]] }],
};
type Answers = Parameters<typeof serve>[0];
const open = (address = "#/edit/agent/writer", answers: Answers = {}, project = {}) => {
  history.replaceState(null, "", `/${address}`);
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: { ...PROJECT, ...project } },
    "GET /api/runs": { body: { runs: [] } }, "GET /api/edit/choices": { body: CHOICES },
    "POST /api/edit/open": { body: OPENED }, "POST /api/edit/save": { body: { name: "writer" } },
    "POST /api/edit/preview": ({ changes }) => ({ body: Object.keys(changes).length ? PREVIEW : { ...PREVIEW, files: [] } }),
    ...answers,
  });
  render(<App />);
  return made;
};
const sent = (made: ReturnType<typeof serve>, path: string) =>
  made.filter((request) => request[1] === `/api/edit/${path}`).map((request) => request[2] as any);
const field = (name: string) => screen.findByLabelText<HTMLInputElement>(name);
const button = (name: string | RegExp) => screen.getByRole<HTMLButtonElement>("button", { name });
const type = (element: HTMLElement, value: string) => fireEvent.change(element, { target: { value } });
const lastChanges = (made: ReturnType<typeof serve>) => sent(made, "preview").at(-1)?.changes;
afterEach(() => sessionStorage.clear());

test("the form shows what the file has, and sends only what changed", async () => {
  const made = open();
  expect((await field("Name")).value).toBe("writer");
  expect((await field("Instructions")).value).toBe(VALUES.body);
  expect((await field("Provider")).value).toBe("google");
  expect((await field("Model name")).value).toBe("g-1");
  expect((await field("Longest reply, in tokens")).value).toBe("500");
  expect((await field("Rounds of tool use")).placeholder).toBe("6 (default)");
  expect(screen.getByText("temperature")).toBeTruthy();
  type(await field("Description"), "New");
  type(await field("Longest reply, in tokens"), "");
  await waitFor(() => expect(lastChanges(made)).toEqual({ description: "New", max_tokens: null }));
  expect(sent(made, "preview").at(-1)).toMatchObject({ kind: "agent", hash: "h1", start: { source: "file", name: "writer" } });
  type(await field("Description"), "Writes"); // Back to what it was
  await waitFor(() => expect(lastChanges(made)).toEqual({ max_tokens: null }));
});

test("choosing tools, and which of them ask first", async () => {
  const made = open();
  const always = await screen.findByLabelText<HTMLInputElement>("Ask before using Send an email");
  expect([always.checked, always.disabled]).toEqual([true, true]);
  expect(screen.getByText(/set in the tool's code/)).toBeTruthy();
  expect(screen.queryByLabelText("Ask before using Print")).toBeNull();
  await userEvent.click(await field("Print"));
  await userEvent.click(await field("Ask before using Print"));
  await waitFor(() => expect(lastChanges(made)).toEqual({ tools: ["search", "send", "print"], require_approval: ["print"] }));
  await userEvent.click(await field("Print")); // Without it, there is nothing to ask about
  await waitFor(() => expect(lastChanges(made)).toEqual({}));
});

test("a tool that doesn't exist can be taken away", async () => {
  const made = open(undefined, { "POST /api/edit/open": { body: { ...OPENED, values: { ...VALUES, tools: ["gone"] } } } });
  await userEvent.click(await field("gone"));
  await waitFor(() => expect(lastChanges(made)).toEqual({ tools: [] }));
});

test("ordering shared text keeps the focus on what was moved", async () => {
  const made = open();
  await screen.findByLabelText("Name");
  await userEvent.click(button("Move b up"));
  expect(document.activeElement?.getAttribute("aria-label")).toBe("Move b down"); // It can't go further up
  await userEvent.click(await field("c"));
  await waitFor(() => expect(lastChanges(made)).toEqual({
    context_files: ["shared/b.context.md", "shared/a.context.md", "shared/c.context.md"] }));
});

test("the provider and model", async () => {
  const made = open();
  const provider = await field("Provider");
  const options = within(provider).getAllByRole<HTMLOptionElement>("option");
  expect(options.map((option) => [option.value, option.disabled])).toEqual([["", false], ["google", false], ["anthropic", true]]);
  expect(screen.getByText(/ANTHROPIC_API_KEY isn't set/)).toBeTruthy();
  await userEvent.selectOptions(provider, "");
  type(await field("Model name"), "");
  await waitFor(() => expect(lastChanges(made)).toEqual({ provider: null, model: null }));
});

test("mistakes are beside their field, and stop it being saved", async () => {
  const wrong = { severity: "error", message: "Use a number above 0.", file: OPENED.file, setting: "max_tokens", fix: null };
  const other = { severity: "error", message: "A workflow broke.", file: "w.md", setting: "nodes", fix: null };
  open(undefined, { "POST /api/edit/preview": { body: { ...PREVIEW, problems: [wrong, other], blocked: true } } });
  const limit = await field("Longest reply, in tokens");
  type(limit, "0");
  const message = await screen.findByText("Use a number above 0.");
  expect(limit.getAttribute("aria-describedby")).toContain(message.closest("[id]")!.id);
  expect(limit.getAttribute("aria-invalid")).toBe("true");
  expect(within(screen.getByRole("list", { name: "Problems" })).getByText("A workflow broke.")).toBeTruthy();
  expect(button("Review and save").disabled).toBe(true);
  expect(button("Try it").disabled).toBe(true);
});

test("saving shows the change first, and saves once", async () => {
  const made = open();
  type(await field("Description"), "New");
  expect(button("Review and save").disabled).toBe(true); // Until it has been checked
  await waitFor(() => expect(button("Review and save").disabled).toBe(false));
  await userEvent.click(button("Review and save"));
  const review = screen.getByRole("region", { name: "What will change" });
  expect(review.textContent).toContain(OPENED.file);
  expect(within(review).getByText("new").closest("ins")).toBeTruthy();
  expect(within(review).getByText("old").closest("del")).toBeTruthy();
  await userEvent.dblClick(within(review).getByRole("button", { name: "Save" }));
  await waitFor(() => expect(location.hash).toBe("#/agent/writer"));
  expect(sent(made, "save")).toHaveLength(1);
  expect(sessionStorage).toHaveLength(0);
});

test("edits are kept when the page is loaded again", async () => {
  open();
  type(await field("Description"), "Kept");
  await waitFor(() => expect(sessionStorage).toHaveLength(1));
  expect(dispatchEvent(new Event("beforeunload", { cancelable: true }))).toBe(false); // The browser asks
  cleanup();
  const made = open();
  expect((await field("Description")).value).toBe("Kept");
  await waitFor(() => expect(lastChanges(made)).toEqual({ description: "Kept" }));
  await userEvent.click(button("Discard changes"));
  await waitFor(async () => expect((await field("Description")).value).toBe("Writes"));
  expect(sessionStorage).toHaveLength(0);
});

test("unsaved changes are pointed out on the agent's own page", async () => {
  open();
  type(await field("Description"), "Kept");
  await waitFor(() => expect(sessionStorage).toHaveLength(1));
  location.hash = "#/agent/writer";
  const link = await screen.findByRole("link", { name: "Continue editing" });
  expect(link.getAttribute("href")).toBe("#/edit/agent/writer");
  expect(screen.getByText(/unsaved changes/)).toBeTruthy();
});

test("a file changed by someone else", async () => {
  let now = "h1";
  const made = open(undefined, {
    "POST /api/edit/open": () => ({ body: { ...OPENED, hash: now, values: { ...VALUES, model: now === "h1" ? "g-1" : "g-2" } } }),
    "POST /api/edit/preview": ({ hash }) => hash === now ? { body: PREVIEW } : { status: 409, body: { message: "It changed." } },
  });
  await field("Description");
  now = "h2";
  type(await field("Description"), "Mine");
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("changed");
  expect(button("Review and save").disabled).toBe(true);
  await userEvent.click(within(alert).getByRole("button", { name: "Apply my changes to the new version" }));
  await waitFor(() => expect(sent(made, "preview").at(-1)).toMatchObject({ hash: "h2", changes: { description: "Mine" } }));
  expect((await field("Model name")).value).toBe("g-2");
  expect((await field("Description")).value).toBe("Mine");
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
});

test("trying a change without saving it", async () => {
  const made = open(undefined, { "POST /api/runs": { status: 201, body: { id: "9" } } });
  type(await field("Instructions"), "New");
  await waitFor(() => expect(button("Try it").disabled).toBe(false));
  await userEvent.click(button("Try it"));
  const panel = screen.getByRole("region", { name: "Try it" });
  expect(panel.textContent).toContain("Tools run for real");
  type(within(panel).getByLabelText("Message"), "hi");
  type(within(panel).getByLabelText("topic"), "tea");
  await userEvent.click(within(panel).getByRole("button", { name: "Run without saving" }));
  await waitFor(() => expect(location.hash).toBe("#/run/9"));
  expect(made.find(([, path, body]) => path === "/api/runs" && body)![2]).toEqual({
    kind: "agent", target: "writer", message: "hi", variables: { topic: "tea" },
    edit: { kind: "agent", start: { source: "file", name: "writer" }, hash: "h1", changes: { body: "New" } },
  });
  location.hash = "#/edit/agent/writer";
  expect((await field("Instructions")).value).toBe("New");
});

test("fields that can't be edited say why", async () => {
  open(undefined, { "POST /api/edit/open": { body: { ...OPENED, locked: { body: "This contains an API key." } } } });
  const body = await field("Instructions");
  expect(body.readOnly || body.disabled).toBe(true);
  expect(screen.getByText("This contains an API key.")).toBeTruthy();
});

test("a formatted preview of the instructions", async () => {
  open();
  await field("Instructions");
  await userEvent.click(button("Show formatted"));
  expect(screen.getByRole("heading", { name: "Write" })).toBeTruthy();
});

test("a file whose settings can't be read shows its text and earlier versions", async () => {
  const problem = { severity: "error", message: "The settings can't be read.", file: OPENED.file, setting: null, fix: "Look for a quote." };
  open(undefined, {
    "POST /api/edit/open": { body: { ...OPENED, values: {}, locked: { name: "x", body: "x" }, problems: [problem], unreadable: "name: [" } },
    "POST /api/edit/versions": { body: { versions: [{ id: "v/1.md", kind: "agent", name: "writer", saved_at: "2026-12-31T10:00:00Z", why: "edited" }] } },
  });
  expect(await screen.findByText("name: [")).toBeTruthy();
  expect(screen.getByText("The settings can't be read.")).toBeTruthy();
  expect(screen.queryByLabelText("Name")).toBeNull();
  expect((await screen.findByRole("link", { name: /^Restore/ })).getAttribute("href")).toBe("#/restore/agent/v%2F1.md");
});

test("a new agent", async () => {
  const made = open("#/new/agent", {
    "POST /api/edit/open": { body: { ...OPENED, name: "", file: null, hash: null, values: { body: "" }, same_name: [], others: {}, used_by: [] } },
    "POST /api/edit/save": { body: { name: "Poet" } },
  });
  expect(await screen.findByRole("heading", { name: "New agent" })).toBeTruthy();
  expect(screen.queryByText("Give it a name.")).toBeNull(); // Nothing is wrong until they begin
  type(await field("Name"), "Poet");
  await waitFor(() => expect(button("Review and save").disabled).toBe(false));
  expect(sent(made, "preview").at(-1)).toMatchObject({ start: { source: "new" }, hash: null, changes: { name: "Poet" } });
  await userEvent.click(button("Review and save"));
  await userEvent.click(button("Save"));
  await waitFor(() => expect(location.hash).toBe("#/agent/Poet"));
});

test.each([
  ["read-only", /turned off/], ["no permission", /permission/], ["no permission in Docker", /\.\/context:\/project\/context/],
])("when editing is off (%s), the page says why", async (editing, words) => {
  const config = { name: "writer", description: "", file: "w.md", instructions: "", provider: null, model: null, model_from: null, tools: [], context: [], settings: {}, chosen: [], results: [] };
  open("#/agent/writer", { "GET /api/config/agent/writer": { body: config } }, { editing });
  expect(await screen.findByText(words)).toBeTruthy();
  expect(screen.queryByRole("link", { name: "Edit" })).toBeNull();
  expect(screen.queryByRole("link", { name: "New agent" })).toBeNull();
});

test("another change closes the review, so that what is saved was looked at", async () => {
  open();
  type(await field("Description"), "New");
  await waitFor(() => expect(button("Review and save").disabled).toBe(false));
  await userEvent.click(button("Review and save"));
  type(await field("Description"), "Newer");
  await waitFor(() => expect(button("Review and save").disabled).toBe(false));
  expect(screen.queryByRole("region", { name: "What will change" })).toBeNull();
});

test("a number with a point can be typed", async () => {
  const made = open();
  const seconds = await field("Time, in seconds");
  await userEvent.type(seconds, "1.05");
  expect(seconds.value).toBe("1.05");
  await waitFor(() => expect(lastChanges(made)).toEqual({ max_seconds: 1.05 }));
  await userEvent.click(button("Discard changes"));
  await waitFor(() => expect(seconds.value).toBe(""));
});

test("edits to a file that was deleted can be discarded", async () => {
  let there = true;
  open(undefined, {
    "POST /api/edit/open": () => there ? { body: OPENED } : { status: 404, body: { message: "This isn't here any more." } },
    "POST /api/edit/preview": () => there ? { body: PREVIEW } : { status: 409, body: { message: "It changed." } },
  });
  await field("Description");
  there = false;
  type(await field("Description"), "Mine");
  await userEvent.click(within(await screen.findByRole("alert")).getByRole("button", { name: "Discard my changes" }));
  expect((await screen.findByText("This isn't here any more.")).getAttribute("role")).toBe("alert");
  expect(screen.queryByRole("button", { name: "Discard my changes" })).toBeNull();
  expect(sessionStorage).toHaveLength(0);
});

test("an earlier version that the form can't show can still be restored", async () => {
  const made = open("#/restore/agent/v%2F1.md", {
    "POST /api/edit/open": { body: { ...OPENED, name: "", hash: null, values: {}, same_name: [], others: {}, used_by: [], locked: { body: "x" }, unreadable: "name: [" } },
    "POST /api/edit/preview": { body: PREVIEW },
  });
  expect(await screen.findByText("name: [")).toBeTruthy();
  expect(made.some(([, path]) => path === "/api/edit/versions")).toBe(false);
  await waitFor(() => expect(button("Review and save").disabled).toBe(false));
  await userEvent.click(button("Review and save"));
  await userEvent.click(button("Save"));
  await waitFor(() => expect(sent(made, "save")[0]).toMatchObject({ start: { source: "version", version: "v/1.md" }, changes: {} }));
});
