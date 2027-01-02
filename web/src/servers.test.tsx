import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test } from "vitest";
import { App } from "./App";
import { serve } from "./testing";

const FILE = "context/tools/library.server.md";
const PROJECT = {
  name: "Helper", workflows: [], agents: [], problems: [], tool_labels: {}, restart_needed: [], editing: null, texts: [], deleted: [], tools: [],
  servers: [{
    name: "library", label: "Library", kind: "address", place: "https://library.example/mcp", address: "library", file: FILE,
    tools: ["library_search_books"], used_by: [], same_name: [], problems: [], git: null,
  }, {
    name: "files", label: "Files", kind: "program", place: "uvx files", address: "files", file: "agentflow.yaml",
    tools: [], used_by: [], same_name: [], problems: [], git: null,
  }],
};
const FORM = { type: "object", properties: { query: { type: "string" } } };
const QUERY = { name: "query", kind: "text", about: "Words to find", choices: [], optional: false, each: null, to: null, sent_as: null };
const seen = (tool: string, changes: object = {}) => ({
  tool, title: `The ${tool}`, about: `Does ${tool}.\nThen stops.`, inputs: [QUERY], form: FORM, says: [] as string[], name: `library_${tool}`,
  state: "new", before: null, warning: null as string | null, ...changes,
});
const looked = (tools: object[], changes: object = {}) => ({ tools, gone: [], problem: null, ...changes });
const kept = (tool: string) => ({ tool, was: `library_${tool}`, name: `library_${tool}`, label: `The ${tool}`, about: null, inputs: null });
const chosen = (tool: string, changes: object = {}) => ({
  tool, was: null, name: `library_${tool}`, label: `The ${tool}`, about: `Does ${tool}.\nThen stops.`, inputs: FORM, ...changes });
const VALUES = { name: "library", label: "Library", address: "https://library.example/mcp", keys: [], tools: [kept("search"), kept("order")], body: "" };
const mistake = (setting: string, message: string, file: string = FILE) => ({ severity: "error", message, file, setting, fix: null });

interface Options { at?: string; values?: object | null; found?: object; preview?: object; look?: object | ((body: any) => object) }
const open = async ({ at = "#/new/server", values = null, found = {}, preview = {}, look = looked([seen("search"), seen("order")]) }: Options = {}) => {
  history.replaceState(null, "", `/${at}`);
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: PROJECT }, "GET /api/runs": { body: { runs: [] } },
    "POST /api/edit/open": { body: {
      kind: "server", name: values ? "library" : "", file: values ? FILE : null, hash: values ? "h" : null, values: values ?? {},
      same_name: [], others: {}, problems: [], locked: {}, unreadable: null, used_by: [], ...found,
    } },
    "POST /api/edit/preview": { body: { name: "library", files: [{ file: FILE, was: null, lines: [] }], problems: [], blocked: false, tries: [], says: [], ...preview } },
    "POST /api/servers/look": (body) => {
      const reply = typeof look === "function" ? look(body) : look;
      return "status" in reply ? reply : { body: reply };
    },
  });
  render(<App />);
  await screen.findByRole("group", { name: "Its tools" });
  return made;
};
type Made = ReturnType<typeof serve>;
const bodies = (made: Made, wanted: string) => made.filter(([, path]) => path === wanted).map(([, , body]) => body as any);
const sends = (made: Made, wanted: object) => waitFor(() => expect(bodies(made, "/api/edit/preview").at(-1).changes).toEqual(wanted));
const field = (label: string, where: HTMLElement = document.body) => within(where).getByLabelText<HTMLInputElement>(label);
const type = (element: HTMLElement, value: string) => fireEvent.change(element, { target: { value } });
const press = (name: string | RegExp) => userEvent.click(screen.getByRole("button", { name }));
const tick = (name: RegExp) => screen.getByRole<HTMLInputElement>("checkbox", { name });
const tools = () => screen.getByRole("group", { name: "Its tools" });
const rowOf = (tool: string) => screen.getByRole("checkbox", { name: new RegExp(`The ${tool}`) }).closest("li")!;
const fill = () => {
  type(field("What it's called"), "Library");
  type(field("Address"), "https://library.example/mcp");
};
afterEach(() => sessionStorage.clear());

test("there are two kinds of tools to make", async () => {
  history.replaceState(null, "", "/#/new/tool");
  serve({ "GET /api/session": { status: 204 }, "GET /api/project": { body: PROJECT }, "GET /api/runs": { body: { runs: [] } } });
  render(<App />);
  const choices = within(await screen.findByRole("list", { name: "Kinds of tools" })).getAllByRole("listitem");
  expect(choices.map((each) => each.querySelector("a")!.getAttribute("href"))).toEqual(["#/new/tool/web", "#/new/server"]);
  for (const each of choices) expect(each.querySelector("p")!.textContent!.length).toBeGreaterThan(20);
});

test("looking needs an address", async () => {
  const made = await open();
  const button = () => screen.getByRole<HTMLButtonElement>("button", { name: "Look at its tools" });
  expect(button().disabled).toBe(true);
  expect(tools().textContent).toContain("Write its address first.");
  type(field("Address"), "https://library.example/mcp");
  expect(button().disabled).toBe(true);
  expect(tools().textContent).toContain("Say what it's called first.");
  type(field("What it's called"), "City library");
  expect(field("Short name").value).toBe("city_library");
  expect(button().disabled).toBe(false);
  await press("Look at its tools");
  await screen.findByText("It has 2 tools.");
  expect(bodies(made, "/api/servers/look")).toEqual([{ edit: {
    kind: "server", start: { source: "new" }, hash: null,
    changes: { label: "City library", name: "city_library", address: "https://library.example/mcp" } } }]);
});

test("nothing is ticked, and everything that the server says is there", async () => {
  const made = await open({ look: looked([
    seen("search", { says: ["only reads"] }), seen("order", { warning: "Some models may not accept this tool's inputs." }),
    seen("odd", { state: "unusable", inputs: [] })]) });
  fill();
  await press("Look at its tools");
  await screen.findByText("It has 3 tools.");
  expect(screen.getAllByRole<HTMLInputElement>("checkbox").map(({ checked }) => checked)).toEqual([false, false, false]);
  expect(rowOf("search").textContent).toContain("Does search.\nThen stops.");
  expect(rowOf("search").textContent).toContain("The server says it only reads.");
  expect(rowOf("order").textContent).toContain("Some models may not accept this tool's inputs.");
  expect(tick(/The odd/).disabled).toBe(true);
  expect(rowOf("odd").textContent).toContain("can't be used");
  expect(screen.queryByLabelText("Agents know it as")).toBeNull();
  await userEvent.click(tick(/The search/));
  expect(field("Agents know it as", rowOf("search")).value).toBe("library_search");
  const before = { label: "Library", name: "library", address: "https://library.example/mcp" };
  await sends(made, { ...before, tools: [chosen("search")] });
  type(field("Agents know it as", rowOf("search")), "find");
  await sends(made, { ...before, tools: [chosen("search", { name: "find" })] });
  await userEvent.click(tick(/The search/));
  await sends(made, before);
});

test("a long list can be searched", async () => {
  const made = await open({ look: looked([...Array(40).keys()].map((n) => seen(`n${n}`))) });
  expect(screen.queryByLabelText("Find a tool")).toBeNull();
  fill();
  await press("Look at its tools");
  await screen.findByText("It has 40 tools.");
  expect(tools().textContent).toContain("0 of 40 chosen");
  await userEvent.click(tick(/The n7$|The n7 /));
  type(field("Find a tool"), "n3");
  expect(screen.getAllByRole("checkbox")).toHaveLength(11);
  await userEvent.click(tick(/The n39/));
  expect(tools().textContent).toContain("2 of 40 chosen");
  await waitFor(() => expect(bodies(made, "/api/edit/preview").at(-1).changes.tools.map((row: any) => row.tool)).toEqual(["n7", "n39"]));
  type(field("Find a tool"), "nothing");
  expect(tools().textContent).toContain("Nothing matches");
});

test("20 tools have no box to find one", async () => {
  await open({ look: looked([...Array(20).keys()].map((n) => seen(`n${n}`))) });
  fill();
  await press("Look at its tools");
  await screen.findByText("It has 20 tools.");
  expect(screen.queryByLabelText("Find a tool")).toBeNull();
});

test("what was seen may not be so after a change", async () => {
  await open();
  fill();
  await press("Look at its tools");
  await userEvent.click(await screen.findByRole("checkbox", { name: /The search/ }));
  type(field("Address"), "https://other.example/mcp");
  expect(tools().textContent).toContain("Look again, as the address has changed.");
  expect(tick(/The search/).checked).toBe(true);
  type(field("Address"), "https://library.example/mcp");
  expect(tools().textContent).not.toContain("Look again, as");
  await press("Add a key");
  type(field("Variable"), "LIBRARY_TOKEN");
  expect(tools().textContent).toContain("Look again, as the key has changed.");
  await press("Look again");
  await waitFor(() => expect(tools().textContent).not.toContain("Look again, as"));
  expect(tick(/The search/).checked).toBe(true);
});

test.each([
  ["Library answered 401 (Unauthorized).", "It needs a key. If it only lets you sign in with an account, AgentFlow can't use it yet."],
  ["Couldn't reach Library. Check that it is running.", ""],
])("a problem is where the tools would be: %s", async (problem, more) => {
  await open({ look: looked([], { problem }) });
  fill();
  await press("Look at its tools");
  const shown = await within(tools()).findByRole("alert");
  expect(shown.textContent).toBe([problem, more].filter(Boolean).join(""));
});

test("a mistake in the form is told when looking", async () => {
  await open({ look: { status: 422, body: { message: "This has mistakes.", problems: [mistake("address", "The address has a # in it.")] } } });
  fill();
  await press("Look at its tools");
  expect((await within(tools()).findByRole("alert")).textContent).toContain("The address has a # in it.");
});

test("a server without tools", async () => {
  await open({ look: looked([]) });
  fill();
  await press("Look at its tools");
  await screen.findByText("It has no tools.");
});

test("a second press while looking does nothing", async () => {
  const made = await open();
  fill();
  const button = screen.getByRole("button", { name: "Look at its tools" });
  fireEvent.click(button);
  fireEvent.click(button);
  expect(button.textContent).toBe("Looking…");
  await screen.findByText("It has 2 tools.");
  expect(bodies(made, "/api/servers/look")).toHaveLength(1);
});

test("a key goes where most servers want it", async () => {
  const made = await open();
  fill();
  await press("Add a key");
  expect([field("Its name there").value, field("Text before it").value]).toEqual(["Authorization", "Bearer "]);
  type(field("Variable"), "LIBRARY_TOKEN");
  await sends(made, { label: "Library", name: "library", address: "https://library.example/mcp",
    keys: [{ variable: "LIBRARY_TOKEN", place: "header", name: "Authorization", before: "Bearer " }] });
});

test("a key in a pasted address isn't kept", async () => {
  const made = await open();
  await userEvent.click(field("Address"));
  await userEvent.paste("https://x.example/mcp?token=abcSECRET123&team=a%20b");
  expect(field("Address").value).toBe("https://x.example/mcp?team=a+b");
  await sends(made, { address: "https://x.example/mcp?team=a+b", keys: [{ variable: "", place: "query", name: "token", before: "" }] });
  expect(JSON.stringify(made) + JSON.stringify({ ...sessionStorage })).not.toContain("abcSECRET123");
  expect(screen.getByText(/The key in this address wasn't kept/)).toBeTruthy();
});

test("what was ticked is still there after coming back", async () => {
  await open();
  fill();
  await press("Look at its tools");
  await userEvent.click(await screen.findByRole("checkbox", { name: /The search/ }));
  await userEvent.click(screen.getByRole("link", { name: "Helper" }));
  await screen.findByText("Nothing to run yet");
  location.hash = "#/new/server";
  await screen.findByRole("group", { name: "Its tools" });
  expect(tick(/The search/).checked).toBe(true);
  expect(rowOf("search").textContent).toContain("Does search.");
  expect(screen.queryByRole("checkbox", { name: /The order/ })).toBeNull();
  expect(screen.getByRole("button", { name: "Look at its tools" })).toBeTruthy();
});

// ── One that is there already ────────────────────────────────────────────────

const EDIT = { at: "#/edit/server/library", values: VALUES };

test("its tools are ticked, and taking one away can be undone", async () => {
  const made = await open({ ...EDIT, look: looked([seen("new"), seen("order", { state: "same" }), seen("search", { state: "same" })]) });
  expect(screen.getAllByRole<HTMLInputElement>("checkbox").map(({ checked }) => checked)).toEqual([true, true]);
  expect(screen.queryByLabelText("Agents know it as")).toBeNull(); // That is on its own page
  await userEvent.click(tick(/The search/));
  await sends(made, { tools: [kept("order")] });
  await press("Look at its tools");
  await userEvent.click(await screen.findByRole("checkbox", { name: /The new/ }));
  await userEvent.click(tick(/The search/));
  await sends(made, { tools: [kept("search"), kept("order"), chosen("new")] });
  await userEvent.click(tick(/The new/));
  await sends(made, {});
});

test("a change can be accepted", async () => {
  const before = { about: "Old words.", inputs: [], form: {} };
  const made = await open({ ...EDIT, look: looked([seen("search", { state: "changed", before }), seen("order", { state: "same" })]) });
  await press("Look at its tools");
  await screen.findByText("It has 2 tools.");
  expect(rowOf("search").textContent).toContain("Old words.");
  expect(rowOf("search").textContent).toContain("Does search.");
  await press("Accept this change to The search");
  await sends(made, { tools: [{ ...kept("search"), about: "Does search.\nThen stops.", inputs: FORM }, kept("order")] });
  await press("Don't accept this change to The search");
  await sends(made, {});
});

test("one that the server no longer has", async () => {
  await open({ ...EDIT, look: looked([seen("order", { state: "same" })], { gone: ["library_search"] }) });
  await press("Look at its tools");
  await screen.findByText("It has 1 tool.");
  expect(rowOf("search").textContent).toContain("The server no longer has this.");
});

test("mistakes are beside what they are about", async () => {
  await open({ ...EDIT, preview: { blocked: true, files: [{ file: "context/tools/a.tool.md", was: null, lines: [] }], problems: [
    mistake("tools", "writer uses library_search, so it can't be removed."), mistake("tools.1", "This is wrong.", "context/tools/a.tool.md"),
    mistake("address", "The address is odd.")] } });
  await userEvent.click(tick(/The search/));
  await within(tools()).findByText("writer uses library_search, so it can't be removed.");
  expect(field("Address").getAttribute("aria-invalid")).toBe("true");
  expect(screen.queryByRole("list", { name: "Problems" })).toBeNull();
});

test("a mistake with a new one", async () => {
  await open({ preview: { blocked: true, problems: [mistake("tools.0.name", "Another tool has this name.")] } });
  fill();
  await press("Look at its tools");
  await userEvent.click(await screen.findByRole("checkbox", { name: /The order/ }));
  await within(rowOf("order")).findByText("Another tool has this name.");
  expect(field("Agents know it as").getAttribute("aria-invalid")).toBe("true");
});

test("a program has only its tools to choose", async () => {
  const locked = Object.fromEntries(["name", "label", "address", "keys", "body"].map((name) => [name, "This is set in agentflow.yaml."]));
  const made = await open({ at: "#/edit/server/files", values: { tools: [] }, found: { file: "agentflow.yaml", name: "files", locked } });
  expect(screen.queryByLabelText("Address")).toBeNull();
  expect(screen.getByText("This is set in agentflow.yaml.")).toBeTruthy();
  await press("Look at its tools");
  await userEvent.click(await screen.findByRole("checkbox", { name: /The order/ }));
  await sends(made, { tools: [chosen("order")] });
});

test("someone else's tools stay when a change is moved to a newer file", async () => {
  let values: object = VALUES;
  history.replaceState(null, "", "/#/edit/server/library");
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: PROJECT }, "GET /api/runs": { body: { runs: [] } },
    "POST /api/edit/open": () => ({ body: {
      kind: "server", name: "library", file: FILE, hash: JSON.stringify(values).length + "", values, same_name: [], others: {}, problems: [], locked: {}, unreadable: null, used_by: [] } }),
    "POST /api/edit/preview": ({ hash }) => (hash === JSON.stringify(values).length + ""
      ? { body: { name: "library", files: [], problems: [], blocked: false, tries: [] } } : { status: 409, body: { message: "Changed" } }),
  });
  render(<App />);
  await screen.findByRole("group", { name: "Its tools" });
  values = { ...VALUES, tools: [kept("order"), kept("search"), kept("added")] };
  await userEvent.click(tick(/The search/));
  await userEvent.click(await screen.findByRole("button", { name: "Apply my changes to the new version" }));
  await sends(made, { tools: [kept("order"), kept("added")] });
});
