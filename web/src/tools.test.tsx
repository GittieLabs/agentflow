import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { FakeEventSource, named, serve } from "./testing";

const ERROR = { severity: "error", message: "The address has no service.", file: "context/tools/b.tool.md", setting: "address", fix: "Write one." };
const agent = (name: string, tools: string[] = []) => ({
  ...named(name), description: "", variables: [], problems: [] as object[], graph: [{ id: name, agent: name, handler: null, repeats: false, next: [] }], tools,
});
const tool = (name: string, changes: object = {}) => ({
  name, label: name, description: "", kind: "web", used_by: [] as string[], asks: true, address: name, file: `context/tools/${name}.tool.md`,
  same_name: [] as string[], problems: [] as object[], git: null, ...changes,
});
const WEATHER = tool("get_forecast", { label: "Weather forecast", description: "The forecast for a city.\nUp to 7 days.", used_by: ["planner", "writer"] });
const COUNT = tool("count_words", { label: "Word count", kind: "python", file: "tools/text.py", asks: false, used_by: ["writer"], description: "Counts." });
const ADDED = tool("search_orders", { label: "search_orders", kind: "project", file: "", asks: false });
const PROJECT = {
  name: "Helper", problems: [], tool_labels: {}, restart_needed: [], editing: null as string | null, deleted: [] as object[], texts: [],
  workflows: [], agents: [agent("planner"), agent("writer")], tools: [ADDED, WEATHER, COUNT],
};
const input = (name: string, changes: object = {}) => ({ name, kind: "text", about: "", choices: [], optional: false, ...changes });
const page = (target: object, changes: object = {}) => ({
  target, inputs: [], calls: null, service: null, always: [], keys: [], gives_back: null, form: null, ...changes,
});
const WEATHER_PAGE = page(WEATHER, {
  inputs: [
    input("city", { about: "The town, in English", to: "address", sent_as: "city" }),
    input("days", { kind: "number", optional: true, to: "query", sent_as: "day_count" }),
  ],
  calls: "GET https://api.weather.example/v1/{city}/forecast", service: "api.weather.example",
  always: [{ place: "query", name: "units", value: "metric" }],
  keys: [
    { variable: "WEATHER_API_KEY", place: "header", name: "X-Api-Key", problem: null },
    { variable: "OTHER_KEY", place: "query", name: "key", problem: "OTHER_KEY isn't set." },
  ],
  gives_back: [{ name: "temperature", from: "current.temp_c", each: null }, { name: "days", from: "days", each: [{ name: "high", from: "max" }] }],
});
type Answers = Parameters<typeof serve>[0];
const open = (address = "", project: object = {}, answers: Answers = {}) => {
  history.replaceState(null, "", `/${address}`);
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: { ...PROJECT, ...project } }, "GET /api/runs": { body: { runs: [] } },
    "GET /api/config/tool/get_forecast": { body: WEATHER_PAGE }, ...answers,
  });
  render(<App />);
  return made;
};
const section = async (name: string) => (await screen.findByRole("heading", { name, level: 2 })).closest("details")!;
const text = (element: Element | null) => element?.textContent ?? "";
const part = async (name: string) => (await screen.findByRole("heading", { name, level: 4 })).parentElement!;

afterEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  vi.unstubAllGlobals();
  vi.stubGlobal("EventSource", FakeEventSource);
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
});

test("tools are listed after agents, with how many use each", async () => {
  open();
  const tools = await section("Tools");
  expect(text(tools.querySelector("summary"))).toContain("3");
  const titles = [...document.querySelectorAll("nav summary h2")].map(text);
  expect(titles.indexOf("Tools")).toBe(titles.indexOf("Agents") + 1);
  const rows = [...tools.querySelectorAll("li")];
  expect(rows.map((row) => text(row.querySelector(".about")))).toEqual(["Not used", "2 agents", "1 agent", ""]);
  expect(rows.at(-1)!.querySelector("a")!.getAttribute("href")).toBe("#/new/tool");
  expect(text(rows.at(-1)!)).toBe("New tool");
});

test("tools are found by label, name and description", async () => {
  open("", { agents: Array.from({ length: 11 }, (_, index) => agent(`a${index}`)) });
  const find = await screen.findByRole("searchbox", { name: "Find" });
  for (const words of ["weather", "get_fore", "up to 7"]) {
    await userEvent.clear(find);
    await userEvent.type(find, words);
    expect([...(await section("Tools")).querySelectorAll("a")].map(text)).toEqual(["Weather forecast"]);
  }
});

test("a closed section says that a tool has a mistake", async () => {
  open("", { tools: [WEATHER, tool("b", { problems: [ERROR] })] });
  await userEvent.click((await section("Tools")).querySelector("summary")!);
  await waitFor(async () => expect(text((await section("Tools")).querySelector("summary"))).toContain("1 has a mistake"));
});

test("tools with the same label are told apart", async () => {
  open("", { tools: [tool("one", { label: "Search" }), tool("two", { label: "Search", used_by: ["a"] })] });
  expect([...(await section("Tools")).querySelectorAll(".about")].map(text)).toEqual(["one. Not used", "two. 1 agent"]);
});

test("a page has everything about a web service tool, and no key's value", async () => {
  open("#/tool/get_forecast");
  const needs = await part("What it needs");
  const main = screen.getByRole("main");
  expect(within(main).getByRole("heading", { name: "Weather forecast", level: 2 })).toBeTruthy();
  expect(text(main)).toContain("Web service");
  expect(within(main).getByText("get_forecast")).toBeTruthy();
  expect(text(main)).toContain("Asks before each use");
  expect(text(main)).toContain("The forecast for a city.\nUp to 7 days.");
  const rows = within(needs).getAllByRole("listitem").map(text);
  expect(rows[0]).toMatch(/city.*Text.*The town, in English.*Goes in the address/);
  expect(rows[1]).toMatch(/days.*Number, can be left out.*Goes after the \?, as day_count/);
  expect(text(await part("Calls"))).toContain("GET https://api.weather.example/v1/{city}/forecast");
  expect(text(await part("Always sends"))).toMatch(/units.*metric.*After the \?/);
  const keys = within(await part("Sends keys")).getAllByRole("listitem").map(text);
  expect(keys[0]).toMatch(/WEATHER_API_KEY.*as the header X-Api-Key.*It is set/);
  expect(keys[1]).toMatch(/OTHER_KEY.*after the \?, as key.*OTHER_KEY isn't set\./);
  const back = within(await part("Gives back")).getAllByRole("listitem").map(text);
  expect(back[0]).toMatch(/temperature.*current\.temp_c/);
  expect(back[1]).toMatch(/days.*Each item has: high/);
  const users = within(screen.getByRole("list", { name: "Used by" })).getAllByRole("link");
  expect(users.map((link) => link.getAttribute("href"))).toEqual(["#/agent/planner", "#/agent/writer"]);
  expect(screen.getByRole("link", { name: "Edit" }).getAttribute("href")).toBe("#/edit/tool/get_forecast");
  expect(screen.getByRole("link", { name: "Copy" }).getAttribute("href")).toBe("#/copy/tool/get_forecast");
  expect(screen.getByRole("button", { name: "Delete" })).toBeTruthy();
});

test("a page says when the whole answer is given, and nothing is needed or uses it", async () => {
  const plain = tool("plain", { asks: false });
  open("#/tool/plain", { tools: [plain] }, { "GET /api/config/tool/plain": { body: page(plain, { calls: "GET https://a.example/", service: "a.example" }) } });
  expect(text(await part("What it needs"))).toContain("Nothing");
  expect(text(await part("Gives back"))).toContain("The whole answer");
  const main = text(screen.getByRole("main"));
  expect(main).toContain("Runs without asking, unless an agent asks for approval");
  expect(main).toContain("Nothing uses this yet. To use it, edit an agent.");
  expect(main).not.toContain("Sends keys");
});

test("a Python tool can't be changed here", async () => {
  open("#/tool/count_words", {}, { "GET /api/config/tool/count_words": { body: page(COUNT, { inputs: [input("text"), input("how", { kind: null })] }) } });
  const rows = within(await part("What it needs")).getAllByRole("listitem").map(text);
  expect(rows[1]).toMatch(/how.*Another type/);
  const main = screen.getByRole("main");
  expect(text(main)).toContain("Python function");
  expect(text(main)).toContain("To change it, edit tools/text.py.");
  for (const name of ["Edit", "Copy"]) expect(screen.queryByRole("link", { name })).toBeNull();
  for (const name of ["Delete", "Earlier versions"]) expect(screen.queryByRole("button", { name })).toBeNull();
  expect(screen.queryByRole("heading", { name: "Gives back" })).toBeNull();
});

test("a tool from project.py says so, also if nobody knows what it needs", async () => {
  open("#/tool/search_orders", {}, { "GET /api/config/tool/search_orders": { body: page(ADDED, { inputs: null }) } });
  expect(text(await part("What it needs"))).toContain("It doesn't say.");
  const main = text(screen.getByRole("main"));
  expect(main).toContain("Added by project.py");
  expect(main).toContain("It is added by project.py, so its file isn't known.");
});

test("two files with one name, and a file with a mistake", async () => {
  const files = ["context/tools/a.tool.md", "context/tools/b.tool.md"];
  const two = files.map((file, index) => tool("same", { label: "Same", file, address: file, same_name: [files[1 - index]], problems: index ? [ERROR] : [] }));
  open(`#/tool/${encodeURIComponent(files[1]!)}`, { tools: two }, {
    [`GET /api/config/tool/${encodeURIComponent(files[1]!)}`]: { body: page(two[1]!) },
  });
  const both = await screen.findByRole("region", { name: "Two files use this name" });
  expect(text(both)).toContain("Neither can be used until one is renamed or deleted.");
  expect(within(both).getByRole("link", { name: files[0] }).getAttribute("href")).toBe(`#/tool/${encodeURIComponent(files[0]!)}`);
  expect(within(both).getByRole("link", { name: "Rename this one" })).toBeTruthy();
  const main = text(screen.getByRole("main"));
  expect(main).toContain("This can't be used until its file is corrected.");
  expect(main).toContain("The address has no service.");
  expect((await section("Tools")).querySelector(".about")!.textContent).toBe("a.tool.md. Not used");
});

test("a Python tool that shares its name has nothing to rename here", async () => {
  const shared = { ...COUNT, same_name: ["context/tools/count_words.tool.md"] };
  open("#/tool/count_words", { tools: [shared] }, { "GET /api/config/tool/count_words": { body: page(shared) } });
  const both = await screen.findByRole("region", { name: "Two files use this name" });
  expect(within(both).queryByRole("link", { name: "Rename this one" })).toBeNull();
  expect(within(both).queryByRole("button")).toBeNull();
});

test("a tool that isn't there", async () => {
  open("#/tool/gone");
  expect(await screen.findByRole("heading", { name: "There is no tool called “gone”" })).toBeTruthy();
});

test("an agent's page links to its tools", async () => {
  const used = (name: string, label: string, found = true) => ({ name, label, description: "", needs_approval: false, found });
  open("#/agent/planner", {}, {
    "GET /api/config/agent/planner": { body: {
      name: "planner", description: "", file: "context/agents/planner.prompt.md", instructions: "", provider: null, model: null, model_from: null,
      tools: [used("get_forecast", "Weather forecast"), used("gone", "gone", false)], context: [], settings: {}, chosen: [], results: [],
    } },
  });
  const list = (await part("Tools")).querySelector("ul")!;
  expect(within(list).getAllByRole("link").map((link) => [link.textContent, link.getAttribute("href")])).toEqual([["Weather forecast", "#/tool/get_forecast"]]);
});

const CHOICES = { providers: [], models: {}, texts: [], defaults: {}, agents: [], handlers: [], results: {} };
const editing = (tools: object[], chosen: string[], project: object = {}) => open("#/edit/agent/planner", project, {
  "GET /api/edit/choices": { body: { ...CHOICES, tools } },
  "POST /api/edit/open": { body: {
    kind: "agent", name: "planner", file: "context/agents/planner.prompt.md", hash: "h", values: { name: "planner", body: "Plan.", tools: chosen },
    same_name: [], others: {}, problems: [], locked: {}, unreadable: null, used_by: [],
  } },
  "POST /api/edit/preview": { body: { name: "planner", problems: [], blocked: false, tries: [], files: [] } },
});
const choice = (name: string, label: string, kind: string, always_asks = false) => ({ name, label, description: "", kind, always_asks });

test("an agent's form links to each tool, and keeps what wasn't saved", async () => {
  editing([choice("get_forecast", "Weather forecast", "web", true), choice("count_words", "Word count", "python", true)], ["get_forecast", "count_words", "gone"]);
  const tools = await screen.findByRole("group", { name: "Tools" });
  const links = within(tools).getAllByRole("link");
  expect(links.map((link) => [link.getAttribute("aria-label"), link.getAttribute("href")])).toEqual([
    ["About Weather forecast", "#/tool/get_forecast"], ["About Word count", "#/tool/count_words"]]);
  expect(text(tools)).toContain("This is set on the tool, so it can't be turned off here.");
  expect(text(tools)).toContain("This is set in the tool's code, so it can't be turned off.");
  await userEvent.type(screen.getByLabelText("Description"), "New");
  await userEvent.click(links[0]!);
  expect(await part("Calls")).toBeTruthy();
  history.back();
  await waitFor(() => expect(screen.getByLabelText<HTMLInputElement>("Description").value).toBe("New"));
});

test("without any tools, a form says how to make one", async () => {
  editing([], [], { tools: [] });
  expect(text(await screen.findByRole("group", { name: "Tools" }))).toContain("This project has no tools yet. Make one under “New tool”.");
});

test("a deleted tool can be restored from the list", async () => {
  open("", { deleted: [{ id: "v1", kind: "tool", name: "get_forecast", saved_at: "2027-01-01T00:00:00Z", why: "deleted" }] });
  await userEvent.click((await section("Deleted")).querySelector("summary")!);
  expect(screen.getByRole("link", { name: "Restore get_forecast" }).getAttribute("href")).toBe("#/restore/tool/v1");
});

test("what isn't committed links to a tool's page", async () => {
  open("#/commit", { to_commit: { files: [["context/tools/get_forecast.tool.md", "new"]], commands: [], merging: false } });
  expect((await screen.findByRole("link", { name: "context/tools/get_forecast.tool.md" })).getAttribute("href")).toBe("#/tool/get_forecast");
});
