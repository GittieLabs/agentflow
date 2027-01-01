import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { named, serve } from "./testing";

const PROBLEM = { severity: "error", message: "No", file: null, setting: null, fix: null };
const agent = (name: string, changes: object = {}) => ({
  ...named(name), description: `About ${name}`, variables: [], problems: [] as object[], graph: [{ id: name, agent: name, handler: null, repeats: false, next: [] }], ...changes,
});
const NAMES = ["planner", "writer", "editor", "checker", "sender", "poet", "namer", "judge", "reader"];
const STYLE = { name: "shared/style.context.md", label: "style", used_by: ["writer", "editor"], editable: true, file: "context/shared/style.context.md" };
const PROJECT = {
  name: "Helper", problems: [], tool_labels: {}, restart_needed: [], editing: null, deleted: [],
  workflows: [{ ...agent("report"), ...named("report", "workflows") }], agents: NAMES.map((name) => agent(name)), texts: [STYLE],
};
const RUNS = ["tea", "coffee"].map((message, index) => ({
  id: `2027010${index}-000000-aaaaaa`, kind: "agent", target: "writer", message, status: "completed", waiting: 0,
  started_at: `2027-01-0${index + 1}T00:00:00Z`, finished_at: null,
}));
const open = (project = {}, runs: object[] = RUNS, address = "") => {
  history.replaceState(null, "", `/${address}`);
  serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: { ...PROJECT, ...project } }, "GET /api/runs": { body: { runs } },
  });
  return render(<App />);
};
const narrow = (is: boolean) => vi.stubGlobal("matchMedia", (query: string) => ({ matches: is, media: query }));
const section = async (name: string) => (await screen.findByRole("heading", { name, level: 2 })).closest("details")!;
const press = async (name: string) => userEvent.click((await section(name)).querySelector("summary")!);
const find = () => screen.findByRole("searchbox", { name: "Find" });
const links = () => within(screen.getByRole("navigation")).getAllByRole("link").map(({ textContent }) => textContent);

afterEach(() => {
  localStorage.clear();
  vi.unstubAllGlobals();
});

test("sections say how many there are, and stay closed for this project", async () => {
  const { unmount } = open();
  expect((await section("Agents")).open).toBe(true);
  expect((await section("Agents")).querySelector("summary")!.textContent).toContain("9");
  await press("Agents");
  await waitFor(async () => expect((await section("Agents")).open).toBe(false));
  unmount();
  const again = open();
  expect((await section("Agents")).open).toBe(false);
  expect((await section("Workflows")).open).toBe(true);
  again.unmount();
  open({ name: "Another" });
  expect((await section("Agents")).open).toBe(true);
});

test("it works when the browser keeps nothing", async () => {
  vi.stubGlobal("localStorage", { getItem() { throw new Error("no"); }, setItem() { throw new Error("no"); }, clear() {} });
  open();
  await press("Agents");
  await waitFor(async () => expect((await section("Agents")).open).toBe(false));
});

test("what is kept but makes no sense is ignored", async () => {
  localStorage.setItem("sections:Helper", "[1");
  open();
  expect((await section("Agents")).open).toBe(true);
});

test("closed sections say what needs attention", async () => {
  const wrong = { problems: [PROBLEM] };
  open({ agents: [agent("a", wrong), agent("b", wrong), agent("c")], workflows: [agent("w", wrong)] }, [{ ...RUNS[0], waiting: 2 }]);
  const said = async (name: string) => (await section(name)).querySelector("summary")!.textContent;
  expect(await said("Agents")).not.toContain("mistake");
  for (const name of ["Agents", "Workflows", "Past runs"]) await press(name);
  expect(await said("Agents")).toContain("2 have mistakes");
  expect(await said("Workflows")).toContain("1 has a mistake");
  expect(await said("Past runs")).toContain("2 waiting for approval");
});

test("opening something from elsewhere opens its section", async () => {
  open();
  await press("Agents");
  act(() => { location.hash = "#/agent/writer"; });
  await waitFor(async () => expect((await section("Agents")).open).toBe(true));
  expect(screen.getByRole("link", { name: "writer" }).getAttribute("aria-current")).toBe("page");
});

test("on a narrow screen everything starts closed, unless a run waits", async () => {
  narrow(true);
  const { unmount } = open();
  for (const name of ["Workflows", "Agents", "Shared text", "Past runs"]) expect((await section(name)).open).toBe(false);
  unmount();
  open({}, [{ ...RUNS[0], waiting: 1 }]);
  expect((await section("Past runs")).open).toBe(true);
  expect((await section("Agents")).open).toBe(false);
});

test("on a narrow screen, a run that waits doesn't push down what is being read", async () => {
  narrow(true);
  open({}, [{ ...RUNS[0], waiting: 1 }], "#/agent/writer");
  const past = await section("Past runs");
  expect(past.open).toBe(false);
  expect(past.querySelector("summary")!.textContent).toContain("1 waiting for approval");
});

test("on a narrow screen, opening something doesn't push it down", async () => {
  narrow(true);
  open();
  await section("Agents");
  act(() => { location.hash = "#/agent/writer"; });
  await screen.findByRole("heading", { name: "writer" });
  expect((await section("Agents")).open).toBe(false);
});

test("names have what they are for under them, and links are called by their names", async () => {
  open();
  const writer = await screen.findByRole("link", { name: "writer" });
  expect(document.getElementById(writer.getAttribute("aria-describedby")!)!.textContent).toBe("About writer");
  const style = screen.getByRole("link", { name: "style" });
  expect(document.getElementById(style.getAttribute("aria-describedby")!)!.textContent).toBe("Used by writer and editor");
});

test("two with the same name are told apart, and each has its own address", async () => {
  const [one, two] = ["context/agents/a.prompt.md", "context/agents/b.prompt.md"] as const;
  open({ agents: [agent("writer", { address: one, file: one, same_name: [two] }), agent("writer", { address: two, file: two, same_name: [one] })] });
  const both = await screen.findAllByRole("link", { name: "writer" });
  expect(both.map((link) => link.getAttribute("href"))).toEqual([one, two].map((file) => `#/agent/${encodeURIComponent(file)}`));
  expect(both.map((link) => document.getElementById(link.getAttribute("aria-describedby")!)!.textContent))
    .toEqual(["a.prompt.md. About writer", "b.prompt.md. About writer"]);
});

test("what isn't committed is said, and what is isn't", async () => {
  const git = (state: string) => ({ git: { state, commit: "a1b2c3d", committed_at: null } });
  open({ agents: [agent("a", git("changed")), agent("b", git("new")), agent("c", git("committed")), agent("d", git("ignored"))] });
  const about = (name: string) => document.getElementById(screen.getByRole("link", { name }).getAttribute("aria-describedby")!)!.textContent;
  await screen.findByRole("link", { name: "a" });
  expect(["a", "b", "c", "d"].map(about)).toEqual(["About aChanged since a1b2c3d", "About bNot in Git yet", "About c", "About d"]);
});

test("finding is offered once there are more than ten", async () => {
  const { unmount } = open();
  await find();
  unmount();
  open({ agents: PROJECT.agents.slice(1) });
  await screen.findByRole("link", { name: "writer" });
  expect(screen.queryByRole("searchbox")).toBeNull();
});

test("finding by name, description, file and a run's message", async () => {
  open({ agents: [...PROJECT.agents, agent("odd", { description: "Checks grammar", file: "context/agents/zebra.prompt.md" })] });
  await press("Agents");
  await userEvent.type(await find(), "GRAMMAR");
  expect(links()).toEqual(["Helper", "odd"]);
  expect((await section("Agents")).open).toBe(true);
  expect(screen.queryByRole("heading", { name: "Workflows" })).toBeNull();
  expect(screen.getByText("1 found").getAttribute("role")).toBe("status");
  await userEvent.clear(await find());
  expect((await section("Agents")).open).toBe(false); // As it was
  await userEvent.type(await find(), "zebra");
  expect(links()).toEqual(["Helper", "odd"]);
  await userEvent.clear(await find());
  await userEvent.type(await find(), "coffee");
  expect(links()).toHaveLength(2);
  expect(links()[1]).toContain("writer");
});

test("nothing found, and ways back", async () => {
  open();
  await userEvent.type(await find(), "xyz");
  expect(screen.getByText("Nothing matches “xyz”")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Clear" }));
  expect(document.activeElement).toBe(await find());
  expect(links().length).toBeGreaterThan(10);
  await userEvent.type(await find(), "xyz{Escape}");
  expect(screen.queryByText(/Nothing matches/)).toBeNull();
  expect(document.activeElement).toBe(await find());
});

test("a section that was opened by finding can be closed", async () => {
  open();
  await userEvent.type(await find(), "writer");
  await press("Agents");
  await waitFor(async () => expect((await section("Agents")).open).toBe(false));
  await userEvent.type(await find(), "{Escape}");
  expect((await section("Agents")).open).toBe(true);
  expect(localStorage.length).toBe(0);
});
