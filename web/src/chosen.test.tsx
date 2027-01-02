/** What a run shows about the path it took. */
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { App } from "./App";
import { Graph, stepState } from "./Graph";
import { layout } from "./layout";
import { FakeEventSource, named, serve } from "./testing";

const INITIAL = [{ name: "message", step: "__initial__", artifact: null }];
const from = (step: string) => ({ name: step, step, artifact: null });
const step = (id: string, next: string[], more = {}) => ({
  id, agent: id, handler: null, repeats: false, next, when: "ready", inputs: INITIAL, repeats_for: null, ...more });
const LINES = [{ to: "refund", label: "billing" }, { to: "fix", label: "technical" }, { to: "reply", label: "otherwise" }];
const GRAPH = [
  step("sort", ["which"]), step("which", ["refund", "fix", "reply"], { agent: null, inputs: [], choice: { take: "first", lines: LINES } }),
  step("refund", ["reply"]), step("fix", ["reply"], { inputs: [from("sort")] }), step("reply", [], { inputs: [from("refund"), from("fix")] }),
];
const did = (status: string, more = {}) => ({ status, input: "", output: "", error: null, iterations: 0, tokens: {}, ...more });
const TOOK = { ...did("completed", { output: "Took billing" }), chose: { paths: ["billing"], to: ["refund"], why: "team from sort was *billing*" } };
const STEPS = { sort: did("completed", { output: "sorted" }), which: TOOK, fix: did("not_chosen"), refund: did("completed", { output: "refunded" }), reply: did("completed", { output: "done" }) };
const RUN = {
  id: "1", kind: "workflow", target: "support", message: "tea", variables: {}, status: "completed", started_at: "2027-01-01T00:00:00Z", updated_at: "",
  finished_at: "2027-01-01T00:00:10Z", tokens: {}, answer: "done", error: null, steps: STEPS as Record<string, any>, graph: GRAPH,
};
const shownOf = (run: object = {}) => Object.fromEntries(GRAPH.map((each) => [each.id, stepState({ ...RUN, ...run } as any, each as any, [])]));
const words = (run?: object) => Object.values(shownOf(run)).map((each) => each.words);
async function watch(run = {}, past: object[] = []) {
  history.replaceState(null, "", "/#/run/1");
  serve({
    "GET /api/session": { status: 204 }, "GET /api/runs": { body: { runs: [] } },
    "GET /api/project": { body: { name: "Helper", texts: [], deleted: [], editing: null, problems: [], restart_needed: [], agents: [], tool_labels: {},
      workflows: [{ ...named("support", "workflows"), description: "", variables: [], graph: GRAPH, problems: [] }] } },
  });
  render(<App />);
  await waitFor(() => expect(FakeEventSource.open).toHaveLength(1));
  act(() => {
    FakeEventSource.open[0]!.send("events", past);
    FakeEventSource.open[0]!.send("state", { run: { ...RUN, ...run }, approvals: [], mine: true });
  });
  await screen.findByRole("heading", { name: "support" });
}
const pick = async (name: string) => userEvent.click(within(screen.getByRole("list", { name: "Steps" })).getByRole("button", { name: new RegExp(`^${name} `) }));
const line = (name: string) => screen.getByRole("region", { name }).textContent;

test("each step says whether it was chosen", () => {
  expect(words()).toEqual(["Done", "Took billing", "Done", "Not chosen", "Done"]);
  expect(words({ status: "running", steps: { sort: STEPS.sort, which: TOOK, fix: STEPS.fix } })).toEqual(["Done", "Took billing", "Waiting", "Not chosen", "Waiting"]);
  expect(words({ status: "cancelled", steps: { sort: STEPS.sort, which: TOOK, fix: STEPS.fix } })).toEqual(["Done", "Took billing", "Not run", "Not chosen", "Not run"]);
  const took = (paths: string[]) => words({ steps: { which: { ...TOOK, chose: { ...STEPS.which.chose, paths } } } })[1];
  expect([took([]), took(["a", "b", "c"])]).toEqual(["Took otherwise", "Took a, b and c"]);
  expect(words({ steps: { which: did("failed") } })[1]).toBe("Failed");
});

test("the diagram shows which lines were taken", () => {
  const draw = (shown: object) => render(<Graph steps={GRAPH as any} shown={shown as any} onSelect={() => {}} onSelectLine={() => {}} />);
  const edge = (a: string, b: string) => document.querySelector(`.react-flow__edge[data-id='${JSON.stringify([a, b])}']`)!;
  const labels = () => [...document.querySelectorAll(".line-label.taken")].map(({ textContent }) => textContent);
  const { unmount } = draw(shownOf());
  expect(screen.getByRole("button", { name: /^which/ }).textContent).toBe("whichChoiceTook billing");
  expect(labels()).toEqual(["billing", "technical (not chosen)", "otherwise (not chosen)"]);
  expect([["which", "refund"], ["which", "fix"], ["which", "reply"], ["fix", "reply"], ["refund", "reply"]].map(([a, b]) => edge(a!, b!).classList.contains("left")))
    .toEqual([false, true, true, true, false]);
  expect(edge("which", "reply").classList.contains("completed")).toBe(false);
  expect(screen.getByText("Not on the chosen path")).toBeTruthy();
  unmount();
  draw(shownOf({ status: "running", steps: { sort: STEPS.sort } }));
  expect(labels()).toEqual(["billing", "technical", "otherwise"]);
  expect(document.querySelector(".react-flow__edge.left")).toBeNull();
  expect(screen.queryByText("Not on the chosen path")).toBeNull();
});

test("a diagram has room for what a line says later, so nothing moves", () => {
  const tall = (outcomes: boolean) => layout(GRAPH as any, false, outcomes);
  const [line, other] = tall(true).lines.filter(({ label }) => label && label !== "then");
  expect(Math.abs(line!.at.y - other!.at.y)).toBeGreaterThanOrEqual(44);
  expect(tall(true).width).toBeGreaterThanOrEqual(tall(false).width);
});

test("a choice says what it took, and why, as plain text", async () => {
  await watch();
  await pick("which");
  const detail = screen.getByRole("region", { name: "which" });
  expect(detail.textContent).toContain("Took billing: team from sort was *billing*.");
  expect(within(detail).getByText("billing").tagName).toBe("STRONG");
  expect(detail.textContent).toContain("Took billing. Choice.");
  expect(detail.textContent).not.toMatch(/Handler|null|Output|Input/);
});

test("a choice that no path fitted says so", async () => {
  await watch({ steps: { ...STEPS, which: { ...TOOK, chose: { paths: [], to: ["reply"], why: "No path fits: team from sort was other" } } } });
  await pick("which");
  expect(screen.getByRole("region", { name: "which" }).textContent).toContain("Took otherwise. No path fits: team from sort was other.");
});

test("what a step received says what wasn't chosen", async () => {
  await watch();
  await pick("reply");
  const received = () => within(screen.getByRole("list", { name: "Received" })).getAllByRole("button").map(({ textContent }) => textContent);
  expect(received()).toEqual(["which: took another path", "refund: its output", "fix: not chosen"]);
  await pick("refund");
  expect(received()).toEqual(["which: chose this step"]);
  await pick("fix");
  expect(screen.getByRole("region", { name: "fix" }).textContent).toContain("This step wasn't on the chosen path.");
  await userEvent.click(screen.getByRole("button", { name: "sort: nothing" }));
  expect(line("From sort to fix")).toContain("fix wasn't on the chosen path, so nothing was passed.");
});

test.each([
  ["refund", "which: chose this step", "which took billing, which leads to refund. team from sort was *billing*."],
  ["fix", "which: took another path", "which took billing, which doesn't lead to fix."],
  ["reply", "fix: not chosen", "fix wasn't on the chosen path, so nothing was passed."],
  ["which", "sort: only the order", "which started after sort. Its rules can look at what earlier steps found."],
])("the line into %s from “%s”", async (to, button, wanted) => {
  await watch();
  await pick(to);
  await userEvent.click(screen.getByRole("button", { name: button }));
  expect(line(`From ${button.split(":")[0]} to ${to}`)).toContain(wanted);
});

test("a choice that hasn't been made, or couldn't be", async () => {
  await watch({ status: "running", finished_at: null, steps: { sort: did("running") } });
  await pick("refund");
  await userEvent.click(screen.getByRole("button", { name: "which: decides whether this runs" }));
  expect(line("From which to refund")).toContain("which hasn't started.");
  act(() => FakeEventSource.open[0]!.send("state", { run: { ...RUN, status: "failed", steps: { sort: STEPS.sort, which: did("failed", { error: "No team" }) } }, approvals: [], mine: true }));
  expect(line("From which to refund")).toContain("which failed, so no path was taken.");
});

test("the step shown at first is one that ran", async () => {
  await watch({ graph: GRAPH.slice(0, 4), steps: { sort: STEPS.sort, which: TOOK, refund: STEPS.refund, fix: STEPS.fix } });
  expect(screen.getByRole("region", { name: "refund" })).toBeTruthy();
});

const at = (seconds: number, type: string, node: string) => ({ seq: seconds, time: `2027-01-01T00:00:0${seconds}Z`, type, data: { node } });
const PAST = [at(0, "node_started", "sort"), at(1, "node_completed", "sort"), at(1, "node_started", "which"), at(1, "node_completed", "which"), at(1, "node_skipped", "fix")];

test.each([
  [{}, "1 step wasn't on the chosen path."], [{ reply: did("not_chosen") }, "2 steps weren't on the chosen path."],
])("the time view leaves out what wasn't chosen, and says how many", async (more, wanted) => {
  await watch({ steps: { ...STEPS, ...more } }, PAST);
  const times = within(screen.getByRole("region", { name: "When each step ran" }));
  expect(times.queryByRole("button", { name: /^fix/ })).toBeNull();
  expect(times.getByText(wanted)).toBeTruthy();
  expect(times.getByRole("button", { name: "refund, not run" })).toBeTruthy(); // Its events are missing here
});
