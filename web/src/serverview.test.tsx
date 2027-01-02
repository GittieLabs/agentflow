import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test } from "vitest";
import { App } from "./App";
import { serve } from "./testing";

const FILE = "context/tools/library.server.md";
const target = (name: string, changes: object = {}) => ({
  name, label: name[0]!.toUpperCase() + name.slice(1), kind: "address", place: `https://${name}.example/mcp`, address: name, file: `context/tools/${name}.server.md`,
  tools: [] as string[], used_by: [] as string[], same_name: [] as string[], problems: [] as object[], git: null, ...changes });
const LIBRARY = target("library", { tools: ["library_search", "library_order"], used_by: ["writer"] });
const FILES = target("files", { kind: "program", place: "uvx example-files-server==1.4.0 --folder 'my files'", file: "agentflow.yaml" });
const tool = (name: string, changes: object = {}) => ({
  name: `library_${name}`, label: `The ${name}`, description: `Does ${name}.`, kind: "server", used_by: [] as string[], asks: true, address: `library_${name}`,
  file: `context/tools/library_${name}.tool.md`, same_name: [], problems: [], git: null, ...changes });
const PROJECT = {
  name: "Helper", workflows: [], agents: [], problems: [], tool_labels: {}, restart_needed: [], editing: null as string | null, texts: [], deleted: [],
  tools: [tool("search", { used_by: ["writer"] }), tool("order")], servers: [LIBRARY, FILES],
};
const PAGE = {
  target: LIBRARY, notes: "Ask Sam for a key.", install: null as string | null,
  keys: [{ variable: "LIBRARY_TOKEN", place: "header", name: "Authorization", problem: null }, { variable: "TEAM", place: "query", name: "team", problem: "TEAM isn't set." }],
  tools: [
    { name: "library_search", label: "The search", tool: "search", asks: true, used_by: ["writer"], address: "library_search" },
    { name: "library_order", label: "The order", tool: "order", asks: false, used_by: [], address: "library_order" }],
};
const QUERY = { name: "query", kind: "text", about: "", choices: [], optional: false };
const seen = (name: string, state: string, changes: object = {}) => ({
  tool: name, title: `The ${name}`, about: `Does ${name} now.`, inputs: [QUERY], form: { type: "object" }, says: [], name: `library_${name}`, state, before: null, warning: null, ...changes });
const kept = (name: string) => ({ tool: name, was: `library_${name}`, name: `library_${name}`, label: `The ${name}`, about: null, inputs: null });
const OPENED = {
  kind: "server", name: "library", file: FILE, hash: "h", values: { name: "library", label: "Library", address: "https://library.example/mcp", tools: [kept("search"), kept("order")] },
  same_name: [], others: {}, problems: [], locked: {}, unreadable: null, used_by: [] as object[] };

const open = (at: string, { project = {}, page = {}, opened = {}, answers = {} }: { project?: object; page?: object; opened?: object; answers?: Parameters<typeof serve>[0] } = {}) => {
  history.replaceState(null, "", `/${at}`);
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: { ...PROJECT, ...project } }, "GET /api/runs": { body: { runs: [] } },
    "GET /api/config/server/library": { body: { ...PAGE, ...page } },
    "GET /api/config/server/files": { body: { target: FILES, keys: [{ variable: "FILES_TOKEN", place: "program", name: "", problem: null }], notes: "", tools: [], install: null } },
    "POST /api/edit/open": { body: { ...OPENED, ...opened } },
    "POST /api/edit/preview": { body: { name: "library", files: [], problems: [], blocked: false, tries: [] } }, ...answers,
  });
  render(<App />);
  return made;
};
type Made = ReturnType<typeof serve>;
const sent = (made: Made, wanted: string) => made.filter(([, path]) => path === wanted).map(([, , body]) => body as any);
const press = async (name: string) => userEvent.click(await screen.findByRole("button", { name }));
const text = (element: Element | null) => element?.textContent ?? "";
const list = async (name: string) => within(await screen.findByRole("list", { name })).getAllByRole("listitem").map(text);
const main = () => document.querySelector("main")!;
afterEach(() => {
  sessionStorage.clear();
  localStorage.clear();
});

test("servers are listed after tools, with where they are", async () => {
  open("", { project: { servers: [LIBRARY, FILES, target("odd", { place: "", problems: [{ severity: "error", message: "No", file: null, setting: null, fix: null }] })] } });
  const servers = (await screen.findByRole("heading", { name: "Servers", level: 2 })).closest("details")!;
  const titles = [...document.querySelectorAll("nav summary h2")].map(text);
  expect(titles.indexOf("Servers")).toBe(titles.indexOf("Tools") + 1);
  expect([...servers.querySelectorAll("a")].map((each) => each.getAttribute("href"))).toEqual(["#/server/library", "#/server/files", "#/server/odd"]);
  expect([...servers.querySelectorAll(".about")].map(text)).toEqual(["library.example", "Program", "odd.server.md"]);
  expect(text(servers.querySelectorAll("li")[2]!)).toContain("Has a mistake");
});

test("a project without servers has no such list", async () => {
  open("", { project: { servers: [] } });
  await screen.findByRole("heading", { name: "Tools", level: 2 });
  expect(screen.queryByRole("heading", { name: "Servers" })).toBeNull();
});

test("everything about a server", async () => {
  open("#/server/library");
  await screen.findByText("https://library.example/mcp");
  expect(screen.getByRole("heading", { name: "Library", level: 2 })).toBeTruthy();
  expect(await list("Keys")).toEqual([
    "LIBRARY_TOKEN, as the header AuthorizationIt is set.", "TEAM, after the ?, as teamTEAM isn't set."]);
  const tools = await list("Its tools");
  expect(tools[0]).toContain("The search");
  expect(tools[0]).toContain("Used by writer");
  expect(tools[1]).toContain("Not used");
  expect(within(main()).getByRole("link", { name: "The search" }).getAttribute("href")).toBe("#/tool/library_search");
  expect(text(main())).toContain("Ask Sam for a key.");
  expect(screen.getByRole("link", { name: "Edit" }).getAttribute("href")).toBe("#/edit/server/library");
  expect(screen.queryByRole("link", { name: "Copy" })).toBeNull();
});

test("a program's command is shown, and can't be changed", async () => {
  open("#/server/files");
  await screen.findByText(FILES.place);
  expect(text(main())).toContain("This is set in agentflow.yaml.");
  expect(screen.queryByRole("link", { name: "Edit" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
  expect(screen.getByRole("link", { name: "Choose its tools" }).getAttribute("href")).toBe("#/edit/server/files");
  expect(await list("Keys")).toEqual(["FILES_TOKEN, given to the programIt is set."]);
  expect(text(main())).toContain("None are chosen yet.");
});

test("one that isn't there", async () => {
  open("#/server/nobody");
  await screen.findByText("There is no server called “nobody”");
});

test.each([
  ["pip install 'gittielabs-agentflow[mcp]'", "start AgentFlow again"],
  ["RUN pip install \"gittielabs-agentflow[serve,mcp]==0.24.0\"", "docker compose up --build"],
])("without the package, it says what to do: %s", async (install, then) => {
  open("#/server/library", { page: { install } });
  await screen.findByText(install);
  expect(text(main())).toContain(then);
  expect(text(main()).includes("Dockerfile")).toBe(install.startsWith("RUN"));
});

const LOOKED = { problem: null, gone: ["library_order"], tools: [
  seen("search", "changed", { before: { about: "Did search.", inputs: [], form: {} } }), seen("a", "same"), seen("b", "same"), seen("c", "new")] };

test("looking again compares, and a change can be accepted in an edit", async () => {
  const made = open("#/server/library", { answers: { "POST /api/servers/look": { body: LOOKED } } });
  await press("Look again");
  expect(await list("What was found")).toEqual(["1 has changed.", "1 is gone from the server: library_order.", "2 are the same.", "1 is new. To use it, edit this server."]);
  expect(sent(made, "/api/servers/look")).toEqual([{ name: "library" }]);
  const changed = screen.getByRole("region", { name: "The search" });
  expect(text(changed)).toContain("Did search.");
  expect(text(changed)).toContain("Does search now.");
  await userEvent.click(within(changed).getByRole("button", { name: /Accept this change/ }));
  await screen.findByRole("heading", { name: "Edit Library" });
  expect(location.hash).toBe("#/edit/server/library");
  await waitFor(() => expect(sent(made, "/api/edit/preview").at(-1)).toMatchObject({
    hash: "h", changes: { tools: [{ ...kept("search"), about: "Does search now.", inputs: { type: "object" } }, kept("order")] } }));
});

test("accepting a change keeps what else was being changed", async () => {
  sessionStorage.setItem(`edit:#/edit/server/${encodeURIComponent(FILE)}`, JSON.stringify({ hash: "h", had: ["library_search", "library_order"], changes: { label: "Ours", tools: [kept("search")] } }));
  const made = open("#/server/library", { answers: { "POST /api/servers/look": { body: LOOKED } } });
  await press("Look again");
  await press("Accept this change to The search");
  await waitFor(() => expect(sent(made, "/api/edit/preview").at(-1)?.changes).toEqual({
    label: "Ours", tools: [{ ...kept("search"), about: "Does search now.", inputs: { type: "object" } }] }));
});

test("nothing can be accepted where editing is off", async () => {
  open("#/server/library", { project: { editing: "read-only" }, answers: { "POST /api/servers/look": { body: LOOKED } } });
  await press("Look again");
  await screen.findByRole("region", { name: "The search" });
  expect(screen.queryByRole("button", { name: /Accept/ })).toBeNull();
});

test("a problem with looking is said", async () => {
  open("#/server/library", { answers: { "POST /api/servers/look": { body: { tools: [], gone: [], problem: "Library answered 401 (Unauthorized)." } } } });
  await press("Look again");
  expect(text(await screen.findByRole("alert"))).toContain("It didn't accept the key.");
  expect(screen.queryByRole("list", { name: "What was found" })).toBeNull();
});

test("deleting a server says which tools go too", async () => {
  const made = open("#/server/library", { answers: { "POST /api/edit/delete": { status: 204 } } });
  await press("Delete");
  const box = await screen.findByRole("region", { name: "Delete Library" });
  await within(box).findByText("Its tools are deleted too: library_search and library_order.");
  await press("Delete Library");
  await waitFor(() => expect(location.hash).toBe("#/"));
  expect(sent(made, "/api/edit/delete")).toEqual([{ kind: "server", name: "library", hash: "h" }]);
});

test("a server in use can't be deleted", async () => {
  open("#/server/library", { opened: { used_by: [{ kind: "agent", name: "writer", file: "x" }] } });
  await press("Delete");
  const box = await screen.findByRole("region", { name: "Delete Library" });
  expect(await within(box).findByRole("link", { name: "writer" })).toBeTruthy();
  expect(within(box).queryByRole("button")).toBeNull();
});

test("what to commit links to servers and their tools", async () => {
  const files = [[FILE, "new"], ["context/tools/library_search.tool.md", "new"], ["agentflow.yaml", "changed"]];
  open("#/commit", { project: { to_commit: { files, commands: [], merging: false } } });
  const links = within(await screen.findByRole("list", { name: "Files" })).getAllByRole("link").map((each) => each.getAttribute("href"));
  expect(links).toEqual(["#/server/library", "#/tool/library_search"]);
});

// ── A tool from one ──────────────────────────────────────────────────────────

const TOOL_PAGE = {
  target: PROJECT.tools[0], inputs: [QUERY, { ...QUERY, name: "filter", kind: null, optional: true }], calls: "search at https://library.example/mcp", service: "Library",
  always: [], keys: [], gives_back: null, form: null, server: { name: "library", label: "Library", address: "library" } };

test("a tool says which server it is from", async () => {
  const made = open("#/tool/library_search", { answers: {
    "GET /api/config/tool/library_search": { body: TOOL_PAGE }, "POST /api/tools/try": { body: { seconds: 1, answer: { n: 1 }, text: "1", failed: false } } } });
  await screen.findByText("From", { exact: false, selector: ".state" });
  expect((await screen.findByText("Library", { selector: ".state a" })).getAttribute("href")).toBe("#/server/library");
  expect(text(main())).toContain("From Library");
  expect(text(main())).toContain("This really uses search at https://library.example/mcp.");
  expect(screen.getByRole("link", { name: "Edit" })).toBeTruthy();
  const box = screen.getByLabelText<HTMLTextAreaElement>("filter");
  expect(box.tagName).toBe("TEXTAREA");
  expect(text(document.getElementById(`${box.id}-notes`))).toContain("Write this as JSON.");
  await userEvent.type(screen.getByLabelText("query"), "tea");
  await press("Try it");
  await screen.findByText("The whole answer");
  expect(sent(made, "/api/tools/try")).toEqual([{ name: "library_search", inputs: { query: "tea" } }]);
});

test("the server's words can't be changed, and the rest can", async () => {
  const words = "These are the server's words.";
  const locked = Object.fromEntries(["body", "method", "address", "inputs", "always", "keys", "send", "server", "tool", "schema"].map((name) => [name, words]));
  const made = open("#/edit/tool/library_search", {
    opened: { kind: "tool", name: "library_search", file: PROJECT.tools[0]!.file, locked, others: { server: "library", tool: "search", schema: { type: "object" } },
      values: { name: "library_search", label: "The search", body: "Does search.", approval: true } },
    answers: { [`GET /api/config/tool/${encodeURIComponent(PROJECT.tools[0]!.file)}`]: { body: TOOL_PAGE },
      "POST /api/tools/try": { body: { seconds: 1, answer: { n: 1 }, text: "1", failed: false } } },
  });
  await screen.findByText("These are the server's words, so they can't be changed here.");
  const form = document.querySelector("form")!;
  expect(text(form)).toContain("Does search.");
  expect([...form.querySelectorAll("textarea, select")]).toEqual([]);
  for (const gone of ["Address", "What it does"]) expect(screen.queryByLabelText(gone)).toBeNull();
  expect(within(form).getByRole("link", { name: "library" }).getAttribute("href")).toBe("#/server/library");
  expect(screen.queryByText("Other settings")).toBeNull();
  await userEvent.click(screen.getByLabelText(/Ask before each use/));
  await userEvent.type(await screen.findByLabelText("query"), "tea");
  expect(text(main())).toContain("This really uses search at https://library.example/mcp.");
  await press("Try it");
  await press("Give back n");
  await waitFor(() => expect(sent(made, "/api/edit/preview").at(-1).changes).toMatchObject({ approval: false, take: [{ from: "n" }] }));
});
