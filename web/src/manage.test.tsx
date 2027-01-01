import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { App } from "./App";
import { named, serve } from "./testing";

const agent = (name: string) => ({
  ...named(name), description: "", variables: [], problems: [], graph: [{ id: name, agent: name, handler: null, repeats: false, next: [] }],
});
const STYLE = { name: "shared/style.context.md", label: "style", used_by: ["writer", "editor"], editable: true, file: "context/shared/style.context.md" };
const PROJECT = {
  name: "Helper", workflows: [], problems: [], tool_labels: {}, restart_needed: [], editing: null,
  agents: [agent("writer"), agent("editor")], texts: [STYLE], deleted: [] as object[],
};
const OPENED = {
  kind: "text", name: STYLE.name, file: "context/shared/style.context.md", hash: "h1", same_name: [], others: {}, problems: [], locked: {},
  unreadable: null, values: { name: "style", body: "Be **brief**." }, used_by: [{ kind: "agent", name: "writer", file: "w.md" }],
};
const VERSION = { id: "a/1.md", kind: "text", name: STYLE.name, saved_at: "2026-12-31T10:00:00Z", why: "deleted" };
const open = (address: string, answers: Parameters<typeof serve>[0] = {}, project = {}) => {
  history.replaceState(null, "", `/${address}`);
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: { ...PROJECT, ...project } },
    "GET /api/runs": { body: { runs: [] } }, "POST /api/edit/open": { body: OPENED },
    "POST /api/edit/versions": { body: { versions: [VERSION] } }, "POST /api/edit/delete": { status: 204 },
    "POST /api/edit/preview": { body: { name: STYLE.name, files: [], problems: [], blocked: false,
      tries: [{ name: "writer", variables: [] }, { name: "editor", variables: ["topic"] }] } },
    ...answers,
  });
  render(<App />);
  return made;
};
const TEXT = `#/text/${encodeURIComponent(STYLE.name)}`;

test("the sidebar lists shared text, and what can be made or restored", async () => {
  open("", {}, { deleted: [VERSION] });
  const sidebar = await screen.findByRole("navigation");
  const address = (name: string) => within(sidebar).getByRole("link", { name }).getAttribute("href");
  expect(address("style")).toBe(TEXT);
  expect(address("New agent")).toBe("#/new/agent");
  expect(address("New shared text")).toBe("#/new/text");
  expect(within(sidebar).getByText("Deleted")).toBeTruthy();
  expect(address("Restore style")).toBe("#/restore/text/a%2F1.md");
});

test("shared text has a page that says who uses it", async () => {
  open(TEXT);
  expect(await screen.findByRole("heading", { name: "style" })).toBeTruthy();
  expect((await screen.findByText("brief")).tagName).toBe("STRONG");
  const users = screen.getByRole("list", { name: "Used by" });
  expect(within(users).getByRole("link", { name: "writer" }).getAttribute("href")).toBe("#/agent/writer");
  expect(screen.getByRole("link", { name: "Edit" }).getAttribute("href")).toBe(TEXT.replace("#/text", "#/edit/text"));
  expect(screen.getByRole("link", { name: "Copy" }).getAttribute("href")).toBe(TEXT.replace("#/text", "#/copy/text"));
});

test("trying shared text asks which agent to try it with", async () => {
  open(TEXT.replace("#/text", "#/edit/text"));
  const button = await screen.findByRole<HTMLButtonElement>("button", { name: "Try it" });
  await waitFor(() => expect(button.disabled).toBe(false));
  await userEvent.click(button);
  const panel = screen.getByRole("region", { name: "Try it" });
  expect(within(panel).queryByLabelText("topic")).toBeNull();
  await userEvent.selectOptions(within(panel).getByLabelText("Agent"), "editor");
  expect(within(panel).getByLabelText("topic")).toBeTruthy();
});

test("shared text that nothing uses can't be tried", async () => {
  open(TEXT.replace("#/text", "#/edit/text"), {
    "POST /api/edit/preview": { body: { name: STYLE.name, files: [], problems: [], blocked: false, tries: [] } } });
  expect(await screen.findByText(/No agent uses this yet/)).toBeTruthy();
});

test("deleting asks first, and isn't offered for something in use", async () => {
  const made = open(TEXT);
  await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
  const used = await screen.findByRole("region", { name: "Delete style" });
  await waitFor(() => expect(used.textContent).toContain("used by"));
  expect(within(used).getByRole("link", { name: "writer" })).toBeTruthy();
  expect(within(used).queryByRole("button", { name: "Delete style" })).toBeNull();
  expect(made.some(([, path]) => path === "/api/edit/delete")).toBe(false);
});

test("deleting something that isn't used", async () => {
  const made = open(TEXT, { "POST /api/edit/open": { body: { ...OPENED, used_by: [] } } });
  await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
  await userEvent.click(await screen.findByRole("button", { name: "Delete style" }));
  await waitFor(() => expect(location.hash).toBe("#/"));
  expect(made.find(([, path]) => path === "/api/edit/delete")![2]).toEqual({ kind: "text", name: STYLE.name, hash: "h1" });
});

test("earlier versions open as an unsaved edit", async () => {
  open(TEXT, { "POST /api/edit/versions": { body: { versions: [{ ...VERSION, why: "edited" }] } } });
  await userEvent.click(await screen.findByRole("button", { name: "Earlier versions" }));
  const link = await screen.findByRole("link", { name: /^Restore/ });
  expect(link.closest("li")!.textContent).toContain("Before an edit");
  location.hash = link.getAttribute("href")!;
  expect(await screen.findByRole("heading", { name: "Restore style" })).toBeTruthy();
});

const REPORT = {
  ...named("report", "workflows"), description: "", variables: [], problems: [],
  graph: [{ id: "draft", agent: "writer", handler: null, repeats: false, next: [] }],
};

test("workflows can be made, changed and restored like agents", async () => {
  open("#/workflow/report", { "GET /api/config/workflow/report": { status: 500, body: { message: "no" } } }, {
    workflows: [REPORT], deleted: [{ ...VERSION, kind: "workflow", name: "old" }] });
  const sidebar = within(await screen.findByRole("navigation"));
  const address = (name: string) => screen.getByRole("link", { name }).getAttribute("href");
  expect(sidebar.getByRole("link", { name: "New workflow" }).getAttribute("href")).toBe("#/new/workflow");
  expect(address("Restore old")).toBe("#/restore/workflow/a%2F1.md");
  expect(address("Edit")).toBe("#/edit/workflow/report");
  expect(address("Copy")).toBe("#/copy/workflow/report");
  expect(screen.getByRole("button", { name: "Earlier versions" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Delete" })).toBeTruthy();
});

test("an agent says which workflows use it", async () => {
  open("#/agent/writer", { "GET /api/config/agent/writer": { status: 500, body: { message: "no" } } }, { workflows: [REPORT] });
  const users = await screen.findByRole("list", { name: "Used by" });
  expect(within(users).getByRole("link", { name: "report" }).getAttribute("href")).toBe("#/workflow/report");
});

test("with editing off, workflows say why", async () => {
  open("#/workflow/report", { "GET /api/config/workflow/report": { status: 500, body: { message: "no" } } }, {
    workflows: [REPORT], editing: "read-only" });
  expect(await screen.findByText("Editing is turned off on this server.")).toBeTruthy();
  expect(screen.queryByRole("link", { name: "New workflow" })).toBeNull();
  expect(screen.queryByRole("link", { name: "Edit" })).toBeNull();
});

test("an empty project suggests an agent first, then a workflow", async () => {
  open("", {}, { agents: [], texts: [] });
  expect((await screen.findByText(/Make an agent with “New agent”/)).textContent).toMatch(/then.*“New workflow”/);
});
