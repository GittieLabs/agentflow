import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { FakeEventSource, named, serve } from "./testing";

const step = (id: string, next: string[] = []) => ({ id, agent: id, handler: null, repeats: false, next });
const PROJECT = {
  name: "Helper", texts: [], deleted: [], editing: null,
  workflows: [{ ...named("Weekly report", "workflows"), description: "Writes the report", variables: ["topic"], graph: [step("draft")], problems: [] }],
  agents: [{ ...named("writer"), description: "", variables: [], graph: [step("writer")], problems: [] as object[] }],
  problems: [], tool_labels: {}, restart_needed: [] as string[],
};
const run = (id: string, changes = {}) => ({
  id, kind: "workflow", target: "Weekly report", message: "hi", status: "completed",
  started_at: new Date().toISOString(), finished_at: new Date().toISOString(), waiting: 0, ...changes,
});
const writer = (changes: object) => ({ agents: [{ ...PROJECT.agents[0]!, ...changes }] });
type Answers = Parameters<typeof serve>[0];
const open = (address: string, answers: Answers = {}, project = {}, runs: object[] = []) => {
  history.replaceState(null, "", `/${address}`);
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: { ...PROJECT, ...project } },
    "GET /api/runs": { body: { runs } }, ...answers,
  });
  render(<App />);
  return made;
};
const starts = (made: ReturnType<typeof serve>) => made.filter(([method]) => method === "POST").map(([, , body]) => body);
afterEach(() => vi.useRealTimers());

test("the sidebar lists what can be run and past runs by day", async () => {
  const yesterday = new Date(Date.now() - 24 * 60 * 60 * 1000).toISOString();
  open("", {}, {}, [
    run("1", { status: "running", waiting: 2 }), run("2", { status: "failed" }), run("3", { started_at: yesterday }),
  ]);
  const sidebar = await screen.findByRole("navigation");
  expect(within(sidebar).getByRole("link", { name: /^writer/ }).getAttribute("href")).toBe("#/agent/writer");
  const today = within(sidebar).getByRole("list", { name: "Today" });
  const [waiting, failed] = within(today).getAllByRole("link");
  expect(waiting!.textContent).toContain("2 waiting for approval");
  expect(waiting!.getAttribute("href")).toBe("#/run/1");
  expect(failed!.textContent).toContain("Failed");
  expect(within(within(sidebar).getByRole("list", { name: "Yesterday" })).getAllByRole("link")).toHaveLength(1);
});

test("starting a workflow once, however often Run is pressed", async () => {
  const made = open("#/workflow/Weekly%20report", { "POST /api/runs": { status: 201, body: { id: "9" } } });
  await screen.findByRole("heading", { name: "Weekly report" });
  expect(within(screen.getByRole("main")).getByText("Writes the report")).toBeTruthy();
  await userEvent.type(screen.getByLabelText("Message"), "tea");
  await userEvent.click(screen.getByRole("button", { name: "Run" }));
  expect(starts(made)).toEqual([]); // The topic is still missing
  await userEvent.type(screen.getByLabelText("topic"), "history");
  await userEvent.dblClick(screen.getByRole("button", { name: "Run" }));
  await waitFor(() => expect(location.hash).toBe("#/run/9"));
  expect(starts(made)).toEqual([
    { kind: "workflow", target: "Weekly report", message: "tea", variables: { topic: "history" } },
  ]);
  expect(FakeEventSource.open[0]!.url).toContain("/api/runs/9/stream");
});

test("what was typed is kept when a run can't start", async () => {
  open("#/agent/writer", {
    "POST /api/runs": { status: 422, body: { message: "The project has problems.", problems: [
      { severity: "error", message: "No key is set.", file: null, setting: "MY_KEY", fix: "Add MY_KEY to .env." }] } },
  });
  await userEvent.type(await screen.findByLabelText("Message"), "tea");
  await userEvent.click(screen.getByRole("button", { name: "Run" }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("Add MY_KEY to .env.");
  expect((screen.getByLabelText("Message") as HTMLTextAreaElement).value).toBe("tea");
  expect((screen.getByRole("button", { name: "Run" }) as HTMLButtonElement).disabled).toBe(false);
});

test("errors replace the Run button, and warnings don't", async () => {
  const warning = { severity: "warning", message: "Unused setting.", file: "a.md", setting: "x", fix: "Remove it." };
  open("#/agent/writer", {}, writer({ problems: [warning] }));
  await screen.findByRole("button", { name: "Run" });
  expect(screen.getByText("Unused setting.")).toBeTruthy();
});

test("errors say where they are and how to fix them", async () => {
  const error = { severity: "error", message: "There is no agent 'x'.", file: "w.md", setting: "nodes.a", fix: "Did you mean 'y'?" };
  open("#/agent/writer", {}, writer({ problems: [error] }));
  const problem = (await screen.findByText("There is no agent 'x'.")).closest("li")!;
  for (const text of ["w.md", "nodes.a", "Did you mean 'y'?"]) expect(problem.textContent).toContain(text);
  expect(screen.queryByRole("button", { name: "Run" })).toBeNull();
});

test("a mistake elsewhere doesn't stop a run, and isn't shown with it", async () => {
  const error = { severity: "error", message: "Another file is broken.", file: "x.md", setting: null, fix: null };
  open("#/agent/writer", {}, { problems: [error] });
  await screen.findByRole("button", { name: "Run" });
  expect(screen.queryByText("Another file is broken.")).toBeNull();
});

test("an agent whose file can't be used is listed, and says why", async () => {
  const error = { severity: "error", message: "The settings can't be read.", file: "w.md", setting: null, fix: null };
  open("#/agent/writer", {}, writer({ graph: [], problems: [error] }));
  expect(await screen.findByText("The settings can't be read.")).toBeTruthy();
  expect(screen.queryByLabelText("Message")).toBeNull();
  expect(screen.getByRole("link", { name: /^writer/ }).textContent).toContain("Has a mistake");
});

test("changed tool files need a restart", async () => {
  open("", {}, { restart_needed: ["tools/a.py", ".env"] });
  expect((await screen.findByText(/restart/i)).closest("[role=status]")!.textContent).toMatch(/\.env.*tools\/a\.py|tools\/a\.py.*\.env/);
});

test("a hidden tab still says that an approval is waiting", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let waiting = 0;
  open("#/run/1", { "GET /api/runs": () => ({ body: { runs: [run("1", { status: "running", waiting })] } }) });
  await screen.findByRole("navigation");
  await waitFor(() => expect(document.title).toBe("Helper")); // Set just after the page is drawn
  Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
  await act(async () => { document.dispatchEvent(new Event("visibilitychange")); });
  waiting = 1;
  await act(() => vi.advanceTimersByTimeAsync(16_000));
  expect(document.title).toBe("(1) Approval needed, Helper");
  expect(FakeEventSource.open).toHaveLength(0);
  Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
});

test("past runs are updated as soon as the run being watched changes", async () => {
  const made = open("#/run/1", {}, {}, [run("1", { status: "running" })]);
  await waitFor(() => expect(FakeEventSource.open).toHaveLength(1));
  const asked = () => made.filter(([, path]) => path === "/api/runs").length;
  const before = asked();
  const state = { ...run("1"), variables: {}, tokens: {}, answer: "", error: null, steps: {}, graph: [step("draft")] };
  act(() => FakeEventSource.open[0]!.send("state", { run: state, approvals: [], mine: true }));
  await waitFor(() => expect(asked()).toBe(before + 1));
});

test("something that no longer exists", async () => {
  open("#/workflow/gone");
  expect(await screen.findByText(/no workflow called “gone”/i)).toBeTruthy();
});

test("lists are refreshed while the tab is visible, and streams closed while it isn't", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const made = open("#/run/1", {}, {}, [run("1", { status: "running" })]);
  await screen.findByRole("navigation");
  const asked = () => made.filter(([, path]) => path === "/api/runs").length;
  const before = asked();
  await act(() => vi.advanceTimersByTimeAsync(3100));
  expect(asked()).toBeGreaterThan(before);
  expect(FakeEventSource.open).toHaveLength(1);

  const show = (state: string) => act(async () => {
    Object.defineProperty(document, "visibilityState", { value: state, configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  act(() => FakeEventSource.open[0]!.send("events", [{ seq: 7, time: "", type: "x", data: {} }]));
  await show("hidden");
  expect(FakeEventSource.open).toHaveLength(0);
  const hidden = asked();
  await act(() => vi.advanceTimersByTimeAsync(10_000));
  expect(asked()).toBe(hidden);
  await show("visible");
  expect(asked()).toBe(hidden + 1);
  expect(FakeEventSource.open[0]!.url).toContain("after=7");
});
