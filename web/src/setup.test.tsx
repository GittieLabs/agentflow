import { act, render, screen, waitFor, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { App } from "./App";
import { FakeEventSource, named, serve } from "./testing";

const graph = [{ id: "draft", agent: "writer/1", handler: null, repeats: false, next: [] }];
const PROJECT = {
  name: "Helper", texts: [], deleted: [], editing: null, problems: [], tool_labels: {}, restart_needed: [],
  workflows: [{ ...named("report", "workflows"), description: "", variables: [], graph, problems: [] }],
  agents: [{ ...named("writer/1"), description: "", variables: [], graph, problems: [] }],
};
const AGENT = {
  name: "writer/1", description: "", file: "context/agents/writer.prompt.md", instructions: "Write **well** about {{topic}}.",
  provider: "google", model: "gemini-x", model_from: "agentflow.yaml",
  tools: [
    { name: "search", label: "Search documents", description: "Looks things up.", needs_approval: false, found: true },
    { name: "send", label: "Send", description: "", needs_approval: true, found: true },
    { name: "serch", label: "serch", description: "", needs_approval: false, found: false },
  ],
  context: [
    { name: "shared/style.context.md", file: "context/shared/style.context.md", text: "Be brief.", when: null },
    { name: "shared/blog.context.md", file: "context/shared/blog.context.md", text: "For blogs.", when: "'blog' in message" },
    { name: "shared/gone.context.md", file: "context/shared/gone.context.md", text: null, when: null },
  ],
  settings: {
    temperature: 0.7, max_tokens: 4096, max_tool_rounds: 3, max_total_tokens: null, max_seconds: 90,
    parallel_tool_calls: false, params: { effort: "high" },
  },
  chosen: ["max_seconds", "max_tool_rounds", "params"], results: [],
};
const source = (name: string, value: string, step: string | null = null, artifact: string | null = null) => ({ name, value, step, artifact });
const step = (id: string, changes = {}) => ({
  id, agent: "writer/1", handler: null, label: "writer/1", description: "", inputs: [], repeats: null, next: [],
  mode: "sync", stops_run: false, ...changes,
});
const WORKFLOW = {
  name: "report", description: "", file: "context/workflows/report.workflow.md",
  steps: [
    step("split", { agent: null, handler: "split_up", label: "Split up", results: [{ name: "items" }, { name: "count" }], description: "Makes a list.", inputs: [source("message", "", "__initial__")], next: ["each", "say"] }),
    step("each", { repeats: source("", "split.artifacts.items", "split", "items"), inputs: [source("message", "__loop__.text", "__loop__")], stops_run: true }),
    step("say", { agent: "gone", mode: "parallel", inputs: [source("task", "Be brief."), source("list", "split.text", "split")] }),
    step("last"),
  ],
};
const open = (address: string, answers: Parameters<typeof serve>[0]) => {
  history.replaceState(null, "", `/${address}`);
  const made = serve({
    "GET /api/session": { status: 204 }, "GET /api/project": { body: PROJECT }, "GET /api/runs": { body: { runs: [] } }, ...answers,
  });
  render(<App />);
  return made;
};
const setup = () => screen.findByRole("region", { name: "How it's set up" });

test("an agent's setup", async () => {
  open("#/agent/writer%2F1", { "GET /api/config/agent/writer%2F1": { body: AGENT } });
  const shown = await setup();
  const text = shown.textContent!;
  expect(text).toContain("context/agents/writer.prompt.md");
  expect(text).toContain("gemini-x, from google");
  expect(text).toContain("Set in agentflow.yaml");
  expect(within(shown).getByText("well").tagName).toBe("STRONG");
  const [search, send, missing] = within(within(shown).getByRole("list", { name: "Tools" })).getAllByRole("listitem");
  expect(search!.textContent).toContain("Search documents");
  expect(search!.textContent).toContain("Looks things up.");
  expect(search!.textContent).not.toMatch(/approval/i);
  expect(send!.textContent).toContain("Needs your approval");
  expect(missing!.textContent).toContain("This tool doesn't exist");
  const [style, blog, gone] = within(within(shown).getByRole("list", { name: "Shared text" })).getAllByRole("listitem");
  expect(style!.textContent).toContain("Be brief.");
  expect(style!.textContent).not.toContain("Only when");
  expect(blog!.textContent).toContain("Only when 'blog' in message");
  expect(gone!.textContent).toContain("This file can't be read");
});

test("limits say which are defaults", async () => {
  open("#/agent/writer%2F1", { "GET /api/config/agent/writer%2F1": { body: AGENT } });
  const row = (name: string) => within(screen.getByText(name).closest("div")!).getByRole("definition").textContent;
  await setup();
  expect(row("Longest reply")).toBe("4,096 tokens (default)");
  expect(row("Rounds of tool use")).toBe("3");
  expect(row("Total tokens")).toBe("No limit (default)");
  expect(row("Time")).toBe("90 seconds");
  expect(screen.queryByText("Temperature")).toBeNull(); // Not every model uses it, so only if chosen
  expect(row("Options for the model")).toContain('"effort": "high"');
});

test("an agent with nothing extra", async () => {
  open("#/agent/writer%2F1", { "GET /api/config/agent/writer%2F1": { body: {
    ...AGENT, instructions: "", provider: null, model: null, model_from: null, tools: [], context: [],
  } } });
  const shown = await setup();
  const text = shown.textContent!;
  expect(text).toContain("No model is chosen");
  expect(text).toContain("It can't use any tools");
  expect(text).toContain("It has no instructions");
  expect(within(shown).queryByText("Shared text")).toBeNull();
});

test("a workflow's setup, in words", async () => {
  open("#/workflow/report", { "GET /api/config/workflow/report": { body: WORKFLOW } });
  const shown = await setup();
  const [split, each, say, last] = within(shown).getAllByRole("listitem").map((item) => item);
  expect(split!.textContent).toContain("Split up");
  expect(split!.textContent).toContain("Makes a list.");
  expect(split!.textContent).toContain("Gives back items and count");
  expect(split!.textContent).toContain("Receives the run's message");
  expect(split!.textContent).toContain("Then each and say");
  expect(each!.textContent).toContain("Repeats for each item in items from split");
  expect(each!.textContent).toContain("Receives the current item");
  expect(each!.textContent).toContain("If it fails, the run stops");
  expect(within(each!).getByRole("link", { name: "writer/1" }).getAttribute("href")).toBe("#/agent/writer%2F1");
  expect(say!.textContent).toContain("Receives task: “Be brief.”, and list: the output of split");
  expect(within(say!).queryByRole("link")).toBeNull(); // There is no such agent
  expect(say!.textContent).toContain("Can run at the same time as other steps");
  expect(each!.textContent).not.toContain("same time");
  expect(last!.textContent).toContain("Receives an empty message");
});

test("a choice's setup, in words", async () => {
  const choice = {
    take: "first", lines: [], otherwise: [],
    paths: [
      { label: "Money", to: ["refund", "reply"], rules: ["team from sort is billing", "amount is above 100"] },
      { label: "fix", to: [], rules: ["team from sort is fix"] },
    ],
  };
  const steps = [{ ...WORKFLOW.steps[0], id: "which", agent: null, handler: null, label: "", description: "", inputs: [], next: ["refund", "reply"], results: null, choice }];
  open("#/workflow/report", { "GET /api/config/workflow/report": { body: { ...WORKFLOW, steps } } });
  const shown = await setup();
  expect(shown.textContent).toContain("Takes the first path that fits");
  expect(within(within(shown).getByRole("list", { name: "Paths" })).getAllByRole("listitem").map(({ textContent }) => textContent)).toEqual([
    "Money: if team from sort is billing and amount is above 100. Goes to refund and reply.", "fix: if team from sort is fix. Nothing more runs.", "Otherwise: nothing more runs."]);
  expect(shown.textContent).not.toMatch(/Receives|Python|Then |same time/);
});

test("it stays up to date, and keeps what it has if the server can't be reached", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let agent: object = AGENT;
  let status = 200;
  open("#/agent/writer%2F1", { "GET /api/config/agent/writer%2F1": () => ({ status, body: agent }) });
  await setup();
  agent = { ...AGENT, instructions: "Changed" };
  await act(() => vi.advanceTimersByTimeAsync(3100));
  expect(screen.getByText("Changed")).toBeTruthy();
  status = 500;
  await act(() => vi.advanceTimersByTimeAsync(3100));
  expect(screen.getByText("Changed")).toBeTruthy();
  vi.useRealTimers();
});

test("a step in a run links to how its agent is set up now", async () => {
  open("#/run/1", {});
  await waitFor(() => expect(FakeEventSource.open).toHaveLength(1));
  const run = {
    id: "1", kind: "workflow", target: "report", message: "hi", variables: {}, status: "completed", started_at: "", finished_at: "",
    tokens: {}, answer: "", error: null, steps: {}, graph,
  };
  const show = (agent: string) => act(() => FakeEventSource.open[0]!.send("state", {
    run: { ...run, status: "running", graph: [{ ...graph[0], agent }] }, approvals: [], mine: true }));
  show("writer/1");
  expect(screen.getByRole("link", { name: "How writer/1 is set up now" }).getAttribute("href")).toBe("#/agent/writer%2F1");
  show("deleted");
  expect(screen.queryByRole("link", { name: /is set up now/ })).toBeNull();
});
