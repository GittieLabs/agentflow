import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test } from "vitest";
import { App } from "./App";
import { Graph, stepState } from "./Graph";
import { layout } from "./layout";
import { FakeEventSource, named, serve } from "./testing";
import { visible } from "./text";
import { scale } from "./Timeline";

const step = (id: string, next: string[] = [], repeats = false) => ({ id, agent: id, handler: null, repeats, next });
const progress = (status: string, changes = {}) => ({ status, input: "in", output: "", error: null, iterations: 0, tokens: {}, ...changes });
const RUN = {
  id: "1", kind: "workflow", target: "report", message: "tea", variables: { topic: "x" }, status: "running",
  started_at: new Date(Date.now() - 5000).toISOString(), updated_at: "", finished_at: null as string | null,
  tokens: { input_tokens: 8000, output_tokens: 100 }, answer: "", error: null as string | null,
  steps: { draft: progress("completed", { output: "first draft" }), check: progress("running") } as Record<string, any>,
  graph: [step("draft", ["check"]), step("check")],
};
const approval = (id: string, input: object, changes = {}) => ({
  id, tool: "send_email", label: "Send email", agent: "sender", node: "check", input, asked_at: "", ...changes,
});
let made: ReturnType<typeof serve>;
let answers: Parameters<typeof serve>[0];
beforeEach(() => {
  answers = {
    "GET /api/session": { status: 204 }, "GET /api/runs": { body: { runs: [] } },
    "GET /api/project": { body: { name: "Helper", texts: [], deleted: [], editing: null, problems: [], restart_needed: [], agents: [], tool_labels: { search: "Search documents" },
      workflows: [{ ...named("report", "workflows"), description: "", variables: ["topic"], graph: RUN.graph, problems: [] }] } },
  };
});
async function watch(run = {}, approvals: object[] = [], mine = true) {
  history.replaceState(null, "", "/#/run/1");
  made = serve(answers);
  render(<App />);
  await waitFor(() => expect(FakeEventSource.open).toHaveLength(1));
  send("state", { run: { ...RUN, ...run }, approvals, mine });
}
const send = (type: string, data: unknown) => act(() => FakeEventSource.open[0]!.send(type, data));
const ended = { status: "completed", finished_at: new Date().toISOString(), answer: "The **answer**" };

test("a running run", async () => {
  await watch();
  const header = (await screen.findByRole("heading", { name: "report" })).closest("header")!;
  expect(header.textContent).toContain("Running");
  expect(header.textContent).toContain("8,100 tokens");
  expect(header.textContent).toMatch(/[56]\.\ds/);
  expect(screen.queryByRole("button", { name: "Run again" })).toBeNull();
  answers["POST /api/runs/1/stop"] = { status: 202 };
  await userEvent.click(screen.getByRole("button", { name: "Stop" }));
  expect(made.at(-1)!.slice(0, 2)).toEqual(["POST", "/api/runs/1/stop"]);
  expect(screen.getByText(/tool that is already running may still finish/i)).toBeTruthy();
});

test("a run started in a terminal can't be stopped here", async () => {
  await watch({}, [], false);
  await screen.findByRole("heading", { name: "report" });
  expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  expect(screen.getByText(/started in a terminal/i)).toBeTruthy();
});

test("a finished run can be run again, after looking at the form", async () => {
  await watch(ended);
  expect((await screen.findByRole("region", { name: "Answer" })).textContent).toContain("The answer");
  expect(document.querySelector(".answer strong")!.textContent).toBe("answer");
  expect(FakeEventSource.open).toHaveLength(0); // Nothing more will come
  expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Run again" }));
  expect(location.hash).toBe("#/workflow/report");
  expect((screen.getByLabelText("Message") as HTMLTextAreaElement).value).toBe("tea");
  expect((screen.getByLabelText("topic") as HTMLInputElement).value).toBe("x");
  expect(made.filter(([method]) => method === "POST")).toEqual([]);
});

test("text from a model is never treated as HTML", async () => {
  const text = '<img src=x onerror="alert(1)">';
  await watch({ ...ended, answer: text });
  expect((await screen.findByRole("region", { name: "Answer" })).textContent).toContain(text);
  expect(document.querySelector("img[src=x]")).toBeNull();
});

test("the running step is shown until a person picks one", async () => {
  await watch();
  const detail = await screen.findByRole("region", { name: "check" });
  expect(detail.textContent).toContain("in");
  const steps = screen.getByRole("list", { name: "Steps" });
  await userEvent.click(within(steps).getByRole("button", { name: /draft/ }));
  expect(screen.getByRole("region", { name: "draft" }).textContent).toContain("first draft");
  send("state", { run: { ...RUN, ...ended }, approvals: [], mine: false });
  expect(screen.getByRole("region", { name: "draft" })).toBeTruthy();
});

test("tools, replies and thinking of a step", async () => {
  await watch();
  await screen.findByRole("region", { name: "check" });
  const at = (seconds: number) => `2026-01-01T00:00:0${seconds}.000Z`;
  send("events", [
    { seq: 1, time: at(1), type: "llm_call_completed", data: { node: "check", text: "Looking", thinking: "I should search" } },
    { seq: 2, time: at(2), type: "tool_called", data: { node: "check", id: "1", tool: "search", input: { query: "Q4" } } },
    { seq: 3, time: at(4), type: "tool_result", data: { node: "check", id: "1", tool: "search", result: "found it", is_error: false } },
  ]);
  const detail = screen.getByRole("region", { name: "check" });
  for (const text of ["Looking", "I should search", "Search documents", "Q4", "found it", "2.0s"]) {
    expect(detail.textContent).toContain(text);
  }
});

test("each item of a repeated step", async () => {
  const graph = [step("check", [], true)];
  await watch({ graph, steps: { check: progress("running", { input: "", iterations: 2 }) } });
  await screen.findByRole("region", { name: "check" });
  send("events", [0, 1].map((index) => ({
    seq: index + 1, time: "", type: "foreach_iteration",
    data: { node: "check", index, total: 3, input: `given ${index};`, output: `made ${index};` },
  })));
  const detail = screen.getByRole("region", { name: "check" }).textContent!;
  const order = ["Item 1", "given 0;", "made 0;", "Item 2", "given 1;", "made 1;"].map((text) => detail.indexOf(text));
  expect(order).toEqual([...order].sort((a, b) => a - b));
  expect(order).not.toContain(-1);
});

test("a step's last reply isn't shown again above its output", async () => {
  await watch({ steps: { check: progress("completed", { output: "The end" }) } });
  await userEvent.click(within(await screen.findByRole("list", { name: "Steps" })).getByRole("button", { name: /check/ }));
  send("events", ["Looking", "The end"].map((text, index) => ({
    seq: index + 1, time: "", type: "llm_call_completed", data: { node: "check", text, thinking: `thought ${index}` },
  })));
  const detail = screen.getByRole("region", { name: "check" }).textContent!;
  expect(detail.split("The end")).toHaveLength(2);
  for (const text of ["Looking", "thought 0", "thought 1"]) expect(detail).toContain(text);
});

test("only the latest activity is shown at first", async () => {
  await watch();
  await screen.findByRole("region", { name: "check" });
  send("events", Array.from({ length: 450 }, (_, index) => ({
    seq: index + 1, time: "", type: "llm_call_completed", data: { node: "check", text: `reply ${index};`, thinking: "" },
  })));
  const detail = screen.getByRole("region", { name: "check" });
  expect(detail.textContent).toContain("reply 449;");
  expect(detail.textContent).not.toContain("reply 249;");
  await userEvent.click(within(detail).getByRole("button", { name: /show earlier/i }));
  expect(detail.textContent).toContain("reply 249;");
});

test("approvals of every step, answered one by one", async () => {
  answers["POST /api/runs/1/approvals/a"] = { status: 204 };
  answers["POST /api/runs/1/approvals/b"] = { status: 409, body: { message: "This was already answered, or the run has ended." } };
  answers["GET /api/runs"] = { body: { runs: [{ ...RUN, waiting: 2 }] } };
  await watch({}, [approval("a", { to: "x@example.com", count: 3 }), approval("b", {}, { node: "draft" })]);
  const [first, second] = await screen.findAllByRole("article");
  for (const text of ["Send email", "send_email", "sender", "check", "x@example.com", "3"]) expect(first!.textContent).toContain(text);
  await waitFor(() => expect(document.title).toBe("(2) Approval needed, Helper"));
  expect(document.activeElement === document.body).toBe(true); // Typing can't answer by accident

  await userEvent.click(within(first!).getByRole("button", { name: "Deny" }));
  await userEvent.type(within(first!).getByLabelText(/reason/i), "wrong person");
  await userEvent.click(within(first!).getByRole("button", { name: "Deny" }));
  expect(made.at(-1)).toEqual(["POST", "/api/runs/1/approvals/a", { approved: false, reason: "wrong person" }]);
  expect((within(first!).getByRole("button", { name: "Allow" }) as HTMLButtonElement).disabled).toBe(true);

  await userEvent.click(within(second!).getByRole("button", { name: "Allow" }));
  expect(made.at(-1)![2]).toEqual({ approved: true, reason: "" });
  expect(await within(second!).findByText(/already answered/i)).toBeTruthy();
});

test("hidden characters in an approval are shown", async () => {
  await watch({}, [approval("a", { "t\u200bo": "abc\u202egpj.exe\nline two\u3164\u{e0041}" })]);
  const text = (await screen.findByRole("article")).textContent;
  for (const code of ["t\\u200bo", "abc\\u202egpj.exe", "\\u3164", "\\u{e0041}"]) expect(text).toContain(code);
  expect(text).toContain("\nline two");
  expect(visible("Ordinary — “text”, é, 日本語, ٣, \t.")).toBe("Ordinary — “text”, é, 日本語, ٣, \\u0009.");
});

test("a lost connection is mentioned until it returns", async () => {
  await watch();
  await screen.findByRole("heading", { name: "report" });
  act(() => { FakeEventSource.open[0]!.readyState = 0; FakeEventSource.open[0]!.onerror!(); });
  expect(screen.getByText(/reconnecting/i)).toBeTruthy();
  act(() => FakeEventSource.open[0]!.onopen!());
  expect(screen.queryByText(/reconnecting/i)).toBeNull();
});

test("a run that doesn't exist", async () => {
  history.replaceState(null, "", "/#/run/1");
  serve(answers); // The stream's address gives 404
  render(<App />);
  await waitFor(() => expect(FakeEventSource.open).toHaveLength(1));
  act(() => { const source = FakeEventSource.open[0]!; source.close(); source.onerror!(); });
  expect(await screen.findByText(/isn't here any more/i)).toBeTruthy();
});

test("steps are arranged left to right, in words as well as colour", () => {
  const graph = [step("a", ["b", "c"]), step("b", ["d"]), step("c", ["d"]), step("d")];
  const at = Object.fromEntries(layout(graph).boxes.map(({ id, x, y }) => [id, { x, y }]));
  expect(at.a!.x).toBeLessThan(at.b!.x);
  expect(at.b!.x).toBeLessThan(at.d!.x);
  expect(at.b!.y).not.toBe(at.c!.y);

  const run = { ...RUN, steps: { a: progress("running", { iterations: 2 }) } } as any;
  const repeated = step("a", [], true);
  expect(stepState(run, repeated, [], 8)).toEqual({ state: "running", words: "Running, 3 of 8" });
  expect(stepState(run, repeated, [approval("x", {}, { node: "a" })] as any, 8).words).toBe("Needs approval, 3 of 8");
  expect(stepState(run, step("b"), []).words).toBe("Waiting");
  expect(stepState({ ...run, status: "failed" }, step("b"), []).words).toBe("Not run");
  expect(stepState({ ...RUN, steps: { a: progress("failed") } } as any, step("a"), []).words).toBe("Failed");
});

test("runs saved before graphs were kept still show their steps", async () => {
  await watch({ ...ended, graph: [] });
  const steps = await screen.findByRole("list", { name: "Steps" });
  expect(within(steps).getAllByRole("button")).toHaveLength(2);
});

test("a run of something that wasn't saved says so", async () => {
  await watch({ ...ended, unsaved: true });
  expect(await screen.findByText("Tried, not saved")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Run the saved version" })).toBeTruthy();
});

test("there is nothing to run again if it was never saved", async () => {
  await watch({ ...ended, unsaved: true, target: "never saved" });
  expect(await screen.findByText("Tried, not saved")).toBeTruthy();
  expect(screen.queryByRole("button", { name: /^Run (again|the saved)/ })).toBeNull();
});

const PASSES = [
  { ...step("cut", ["each", "last"]), agent: null, handler: "split", when: "turn", inputs: [], repeats_for: null },
  { ...step("each", ["last"], true), when: "ready", inputs: [{ name: "message", step: "__loop__", artifact: null }], repeats_for: { step: "cut", artifact: "items" } },
  { ...step("last", ["end"]), when: "ready", inputs: [{ name: "message", step: "each", artifact: null }], repeats_for: null },
  { ...step("end"), when: "ready", inputs: [{ name: "message", step: "cut", artifact: null }], repeats_for: null },
] as any;

test("a diagram says what each step is, and what it waits for and repeats", () => {
  render(<Graph steps={PASSES} selected="end" onSelect={() => {}} />);
  const words = (name: string) => screen.getByRole("button", { name: new RegExp(`^${name}`) }).textContent;
  expect(words("cut")).toBe("cutPython: split");
  expect(words("each")).toBe("eachAgent: eachFor each of items");
  expect(words("last")).toBe("lastAgent: lastWaits for 2");
  expect(words("end")).toBe("endAgent: end+1 more source");
  const key = within(screen.getByRole("list", { name: "What the lines mean" }));
  expect(key.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
    "Passes its output, or the result named on it", "then: Only sets the order", "Also receives from further back"]);
});

test("the key has only what is in the diagram, and nothing for older runs", () => {
  const { unmount } = render(<Graph steps={PASSES.slice(2)} />);
  expect(screen.getByText("then:")).toBeTruthy();
  expect(screen.queryByText(/further back/)).toBeNull(); // Nothing is selected
  unmount();
  render(<Graph steps={RUN.graph} />);
  expect(screen.queryByRole("list", { name: "What the lines mean" })).toBeNull();
});

test("the list of steps says what the diagram does", async () => {
  await watch({ ...ended, graph: PASSES, steps: {} });
  const list = within(await screen.findByRole("list", { name: "Steps" }));
  expect(list.getByRole("button", { name: "last Not run Waits for 2" })).toBeTruthy();
});

// ── What was passed ──────────────────────────────────────────────────────────

const from = (step: string, artifact: string | null = null) => ({ name: "message", step, artifact });
const linked = (id: string, next: string[], inputs: object[], more = {}) =>
  ({ ...step(id, next), when: "ready", inputs, repeats_for: null, ...more }) as any;
const PASSING = [
  linked("draft", ["check", "count"], []),
  linked("check", ["cut"], [from("draft")]),
  linked("count", [], [], { agent: null, handler: "count" }),
  linked("cut", ["write", "last"], [from("check")]),
  linked("write", [], [from("__loop__")], { repeats: true, repeats_for: { step: "cut", artifact: "items" } }),
  linked("last", [], [from("cut", "title"), from("draft")]),
];
const DONE = Object.fromEntries(["draft", "check", "count", "cut", "write", "last"].map((id) =>
  [id, progress("completed", { input: `input of ${id}`, output: `output of ${id}` })]));

/** Open what was passed from one step to another, with its button. */
async function opened(source: string, target: string, run: object = {}) {
  await watch({ ...ended, graph: PASSING, steps: DONE, ...run });
  await userEvent.click(within(await screen.findByRole("list", { name: "Steps" })).getByRole("button", { name: new RegExp(`^${target} `) }));
  const received = within(screen.getByRole("list", { name: "Received" }));
  await userEvent.click(received.getByRole("button", { name: new RegExp(`^${source}:`) }));
  return screen.getByRole("region", { name: `From ${source} to ${target}` });
}

test("a step's output is shown where it was passed on", async () => {
  const panel = await opened("draft", "check");
  expect(panel.textContent).toContain("draft passed its output to check.");
  expect(panel.textContent).toContain("output of draft");
  expect(panel.textContent).not.toContain("input of check");
  expect(document.activeElement?.textContent).toBe("From draft to check");
  await userEvent.click(within(panel).getByRole("button", { name: "Close" }));
  expect(screen.getByRole("region", { name: "check" })).toBeTruthy();
  expect(document.activeElement?.textContent).toBe("draft: its output");
});

test("a named result is shown by what the next step received", async () => {
  const panel = await opened("cut", "last");
  expect(panel.textContent).toContain(
    "last takes the result title from cut. Runs don't keep named results, so this is what last received:");
  expect(panel.textContent).toContain("input of last");
  expect(panel.textContent).not.toContain("output of cut");
});

test("a list is shown by what each repetition received", async () => {
  const running = { ...ended, status: "running", finished_at: null, graph: PASSING, steps: { ...DONE, write: progress("running") } };
  await opened("cut", "write", running);
  send("events", [0, 1].map((index) => ({
    seq: index + 1, time: "", type: "foreach_iteration",
    data: { node: "write", index, total: 3, input: `given ${index};`, output: `made ${index};` },
  })));
  const text = screen.getByRole("region", { name: "From cut to write" }).textContent!;
  const order = ["write takes the result items from cut", "Item 1", "given 0;", "Item 2", "given 1;"].map((part) => text.indexOf(part));
  expect(order).toEqual([...order].sort((a, b) => a - b));
  expect(order).not.toContain(-1);
  expect(text).not.toContain("made 0;");
});

test.each([
  ["completed", "write takes the result items from cut, but received nothing. cut may not have a result with that name, or its list was empty."],
  ["running", "write takes the result items from cut. None of them has finished yet."],
])("a list isn't said to be passed when nothing was received: %s", async (status, words) => {
  const run = status === "running" ? { status, finished_at: null } : {};
  const panel = await opened("cut", "write", { ...run, steps: { ...DONE, write: progress(status, { input: "" }) } });
  expect(panel.textContent).toContain(words);
  expect(panel.textContent).not.toContain("passed");
});

// ── Named results ────────────────────────────────────────────────────────────

const gave = (results: object, changes = {}) =>
  progress("completed", { input: "in", output: "output of cut", results: Object.entries(results).map(([name, value]) => ({ name, value })), ...changes });
const withCut = (cut: object, more = {}) => ({ steps: { ...DONE, cut, ...more } });

test("a line shows the value that it passed", async () => {
  const panel = await opened("cut", "last", withCut(gave({ title: "A **fine** title", verdict: "ready" })));
  expect(panel.textContent).toContain("cut passed title to last.");
  expect(panel.querySelector("strong")!.textContent).toBe("fine");
  expect(panel.textContent).not.toMatch(/ready|input of last|Runs don't keep/);
});

test("a line to a repeated step shows each item", async () => {
  const panel = await opened("cut", "write", withCut(gave({ items: ["one", "two", "three"] })));
  expect(panel.textContent).toContain("write repeated for each of 3 items.");
  expect(within(panel).getAllByRole("listitem").map(({ textContent }) => textContent)).toEqual(["one", "two", "three"]);
});

test.each([
  ["cut failed, so it has no title.", progress("failed", { error: "Overloaded", results: [] })],
  ["cut left out title.", gave({ title: null })],
  ["cut didn't give back title.", gave({ name: "x" })],
])("nothing is said to be passed when it wasn't: %s", async (words, cut) => {
  const panel = await opened("cut", "last", withCut(cut));
  expect(panel.textContent).toContain(words);
  expect(panel.textContent).not.toContain("passed");
});

test.each([[[], "items was empty, so write had nothing to repeat for."], [["one"], "write ran once, for the only item in items."]])(
  "a short list is said in words: %j", async (items, words) => {
    const panel = await opened("cut", "write", withCut(gave({ items })));
    expect(panel.textContent).toContain(words);
  });

test("a line to a step that hasn't started says so", async () => {
  const { last: _, ...steps } = DONE;
  const panel = await opened("cut", "last", { status: "running", finished_at: null, steps: { ...steps, cut: gave({ title: "T" }) } });
  expect(panel.textContent).toContain("cut passes title to last, which hasn't started.");
});

test("a step's results are shown by name, and its output is closed", async () => {
  await watch({ ...ended, graph: PASSING, ...withCut(gave({ title: "T", items: ["one"] })) });
  await userEvent.click(within(await screen.findByRole("list", { name: "Steps" })).getByRole("button", { name: /^cut / }));
  const detail = within(screen.getByRole("region", { name: "cut" }));
  expect(detail.getByRole("heading", { name: "Results" })).toBeTruthy();
  expect(detail.getByRole("heading", { name: "title" })).toBeTruthy();
  expect(detail.getByText("Output").closest("details")!.open).toBe(false);
  await userEvent.click(within(screen.getByRole("list", { name: "Steps" })).getByRole("button", { name: /^check / }));
  const plain = within(screen.getByRole("region", { name: "check" }));
  expect(plain.queryByRole("heading", { name: "Results" })).toBeNull();
  expect(plain.getByText("Output").closest("details")!.open).toBe(true);
});

test("an answer that became results isn't shown again as the model wrote it", async () => {
  await watch({ ...ended, graph: PASSING, status: "running", finished_at: null, ...withCut(gave({ title: "T" })) });
  const say = (seq: number, node: string, text: string) => ({ seq, time: "", type: "llm_call_completed", data: { node, text, thinking: "" } });
  send("events", [say(1, "cut", '{"title": 5}'), say(2, "cut", '```json\n{"title": "T"}\n```'), say(3, "check", '{"kept": 1}')]);
  const look = async (name: string) => {
    await userEvent.click(within(await screen.findByRole("list", { name: "Steps" })).getByRole("button", { name: new RegExp(`^${name} `) }));
    return screen.getByRole("region", { name }).textContent;
  };
  send("events", [say(4, "write", '{"title": "Each"}'), { seq: 5, time: "", type: "foreach_iteration",
    data: { node: "write", index: 0, total: 1, input: "one", output: "title: Each" } }]);
  const write = await look("write");
  expect(write).toContain("title: Each");
  expect(write).not.toContain('{"title": "Each"}');
  const cut = await look("cut");
  expect(cut).toContain('{"title": 5}'); // It was asked again after this
  expect(cut).not.toContain('{"title": "T"}');
  expect(await look("check")).toContain('{"kept": 1}'); // This step has no results to show instead
});

test("a line that only sets the order says so", async () => {
  const panel = await opened("draft", "count");
  expect(panel.textContent).toContain(
    "count started after draft, but didn't receive its output. Python functions can also read earlier steps.");
  expect(panel.textContent).not.toContain("output of draft");
});

test("something from a step further back is shown too", async () => {
  const panel = await opened("draft", "last");
  expect(panel.textContent).toContain("draft passed its output to last.");
  expect(panel.textContent).toContain("output of draft");
});

test("older runs don't say what was passed", async () => {
  await watch({ ...ended, graph: RUN.graph, steps: { draft: DONE.draft, check: DONE.check } });
  await userEvent.click(within(await screen.findByRole("list", { name: "Received" })).getByRole("button", { name: "draft: not recorded" }));
  const panel = screen.getByRole("region", { name: "From draft to check" });
  expect(panel.textContent).toContain("This run is from an earlier version, which didn't record what was passed.");
  expect(panel.textContent).not.toContain("output of draft");
});

test.each([
  ["hasn't finished", { status: "running" }, { draft: progress("running") }, "draft hasn't finished."],
  ["was stopped", { status: "cancelled" }, { draft: progress("cancelled") }, "draft didn't finish."],
  ["never ran", { status: "failed" }, {}, "draft didn't run."],
  ["failed, and the run ended", { status: "failed" }, { draft: progress("failed", { error: "No model" }) },
    "draft failed, so nothing was passed to check."],
  ["failed, and the run carried on", {}, { draft: progress("failed", { error: "No model" }), check: DONE.check },
    "draft failed, so this is its error message.OutputError: No model"],
  ["finished before the next one started", { status: "running" }, { draft: DONE.draft }, "draft passes its output to check, which hasn't started."],
  ["finished, but the next one never ran", { status: "cancelled" }, { draft: DONE.draft }, "draft passes its output to check, which didn't run."],
])("when the first step %s", async (_, run, steps, words) => {
  const panel = await opened("draft", "check", { ...run, steps });
  expect(panel.textContent).toContain(words);
});

test("choosing a step closes what was passed, and a first step received nothing", async () => {
  await opened("draft", "check");
  await userEvent.click(within(screen.getByRole("list", { name: "Steps" })).getByRole("button", { name: /^draft / }));
  expect(screen.queryByRole("region", { name: /^From/ })).toBeNull();
  expect(screen.queryByRole("list", { name: "Received" })).toBeNull();
});

test("a long output is shown as the step's own is", async () => {
  const output = "word ".repeat(40_000);
  const panel = await opened("draft", "check", { steps: { ...DONE, draft: progress("completed", { output }) } });
  expect(panel.querySelector(".markdown")!.textContent!.length).toBeGreaterThan(190_000);
});

// ── When each step ran ───────────────────────────────────────────────────────

const START = Date.parse("2026-01-01T00:00:00Z");
const after = (seconds: number) => new Date(START + seconds * 1000).toISOString();
let number = 0;
const then = (seconds: number, type: string, node: string, data = {}) =>
  ({ seq: ++number, time: after(seconds), type, data: { node, ...data } });
const over = { started_at: after(0), finished_at: after(1), updated_at: after(1), answer: "Done" };
const bars = () => within(screen.getByRole("list", { name: "When each step ran" })).getAllByRole("button");
const names = () => bars().map((bar) => bar.getAttribute("aria-label"));
const bar = (index: number) => bars()[index]!.querySelector<HTMLElement>(".ran")!.style;

/** A run's events come before its state. */
async function timed(run: object, events: object[], approvals: object[] = []) {
  number = 0;
  history.replaceState(null, "", "/#/run/1");
  serve(answers);
  render(<App />);
  await waitFor(() => expect(FakeEventSource.open).toHaveLength(1));
  const source = FakeEventSource.open[0]!;
  act(() => { source.send("events", events); source.send("state", { run: { ...RUN, ...run }, approvals, mine: true }); });
}
const TWO = { draft: progress("completed"), check: progress("completed") };

test("bars are placed by when steps ran, and say so in words", async () => {
  await timed({ status: "completed", ...over, graph: [step("never"), step("check"), step("draft", ["check"])], steps: TWO }, [
    then(0, "node_started", "draft"), then(0.1, "node_completed", "draft"), then(0.1, "node_started", "check"),
    then(0.5, "tool_approval", "check", { waited: 0.2 }), then(0.6, "node_completed", "check"),
  ]);
  expect(names()).toEqual([
    "draft, started after 0.0s, took 0.1s", "check, started after 0.1s, took 0.5s, of which 0.2s waiting for approval", "never, not run"]);
  expect([bar(0).left, bar(0).width]).toEqual(["0%", "10%"]);
  expect([bar(1).left, bar(1).width]).toEqual(["10%", "50%"]);
  expect(bars()[2]!.querySelector(".ran")).toBeNull();
  expect(bars()[2]!.textContent).toContain("Not run");
  await userEvent.click(bars()[0]!);
  expect(screen.getByRole("region", { name: "draft" })).toBeTruthy();
});

test("a step that is running, or waiting for approval, goes on until now", async () => {
  const ago = (seconds: number) => new Date(Date.now() - seconds * 1000).toISOString();
  await timed({ started_at: ago(20), steps: { draft: progress("running"), check: progress("running") } }, [
    { seq: 1, time: ago(20), type: "node_started", data: { node: "draft" } },
    { seq: 2, time: ago(15), type: "node_started", data: { node: "check" } },
  ], [approval("a", {}, { asked_at: ago(12), node: "check" })]);
  expect(names()[0]).toMatch(/^draft, started after 0\.0s, running for 2\ds$/);
  expect(names()[1]).toMatch(/^check, started after 5\.\ds, running for 1[56]s, of which 1[23]s waiting for approval$/);
});

test.each([
  ["stopped", { status: "cancelled" }, "check, started after 0.2s, took 0.8s"],
  ["interrupted", { status: "interrupted", finished_at: null, updated_at: after(0.5) }, "check, started after 0.2s, took 0.3s"],
])("a step that was running when the run was %s ends then", async (_, run, words) => {
  await timed({ ...over, ...run, steps: { draft: progress("completed"), check: progress("cancelled") } }, [
    then(0, "node_started", "draft"), then(0.2, "node_completed", "draft"), then(0.2, "node_started", "check"),
  ]);
  expect(names()[1]).toBe(words);
});

test("clocks that go backwards, and steps that take no time", async () => {
  await timed({ status: "completed", ...over, steps: TWO }, [
    then(-3, "node_started", "draft"), then(-5, "node_completed", "draft"), then(0.5, "node_started", "check"), then(0.5, "node_completed", "check"),
  ]);
  expect(names()).toEqual(["draft, started after 0.0s, took 0.0s", "check, started after 0.5s, took 0.0s"]);
  expect([bar(0).left, bar(0).width, bar(1).width]).toEqual(["0%", "0%", "0%"]);
});

test("repetitions are counted, and a run of one step has no times", async () => {
  await timed({ status: "completed", ...over, graph: [step("draft", ["check"], true), step("check")], steps: TWO }, [
    then(0, "node_started", "draft"), then(0.1, "foreach_iteration", "draft"), then(0.3, "foreach_iteration", "draft"), then(0.3, "node_completed", "draft"),
  ]);
  expect(names()[0]).toBe("draft, started after 0.0s, took 0.3s, for 2 items");
  expect(bars()[0]!.querySelectorAll(".item-end")).toHaveLength(1); // The last is the end
  cleanup();
  FakeEventSource.open = [];
  await timed({ status: "completed", ...over, graph: [step("draft")], steps: { draft: TWO.draft } }, [then(0, "node_started", "draft")]);
  expect(screen.queryByRole("list", { name: "When each step ran" })).toBeNull();
});

test.each([
  [0, ["0s"]], [1, ["0s", "0.2s", "0.4s", "0.6s", "0.8s", "1s"]], [7, ["0s", "2s", "4s", "6s"]],
  [100, ["0s", "30s", "1m", "1m 30s"]], [9000, ["0s", "30m", "1h", "1h 30m", "2h", "2h 30m"]], [900_000, ["0s", "72h", "144h", "216h"]],
])("a scale of %s seconds has round times", (total, words) => {
  expect(scale(total).map(({ label }) => label)).toEqual(words);
});

test("an approval says what a web service tool calls, without hiding anything", async () => {
  await watch({}, [approval("a", { city: "Ghent" }, { calls: "GET https://api.example/v1/{city}\u202e" }), approval("b", {})]);
  const [card, other] = (await screen.findAllByRole("article")) as [HTMLElement, HTMLElement];
  const said = within(card).getByText("GET https://api.example/v1/{city}\\u202e");
  expect(said.parentElement!.textContent).toMatch(/^It calls GET/);
  expect(said.compareDocumentPosition(within(card).getByText("city")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(other.textContent).not.toContain("It calls");
});
