import { describe, expect, test } from "vitest";
import { addEvents, addTimes, type RunEvent, type ToolItem } from "./run";

let seq = 0;
const event = (type: string, node: string, data: object = {}): RunEvent => ({
  seq: ++seq, time: `2026-01-01T00:00:${String(seq % 60).padStart(2, "0")}Z`, type, data: { node, ...data },
});
const called = (node: string, id: string, input: object = {}) =>
  event("tool_called", node, { id, tool: "search", input });
const result = (node: string, id: string, text: string, is_error = false) =>
  event("tool_result", node, { id, tool: "search", result: text, is_error });
const tools = (activity: ReturnType<typeof addEvents>, step: string, round = 0) =>
  activity[step]![round]!.items.filter((item): item is ToolItem => item.kind === "tool");

describe("addEvents", () => {
  test("keeps parallel steps apart when they call the same tool with the same id", () => {
    const activity = addEvents({}, [
      called("a", "1"), called("b", "1"), result("b", "1", "for b"), result("a", "1", "for a"),
    ]);
    expect(tools(activity, "a").map((tool) => tool.result)).toEqual(["for a"]);
    expect(tools(activity, "b").map((tool) => tool.result)).toEqual(["for b"]);
  });

  test("matches an id used twice in one step in order", () => {
    const activity = addEvents({}, [
      called("a", "1", { n: 1 }), result("a", "1", "first"),
      called("a", "1", { n: 2 }), result("a", "1", "second", true),
    ]);
    expect(tools(activity, "a").map((t) => [t.input, t.result, t.failed])).toEqual([
      [{ n: 1 }, "first", false], [{ n: 2 }, "second", true],
    ]);
  });

  test("groups what happened by repetition", () => {
    const repeat = (index: number) => event("foreach_iteration", "a", { index, total: 8, input: `in ${index}`, output: "" });
    const activity = addEvents({}, [
      called("a", "1"), result("a", "1", "one"), repeat(0), repeat(1), called("a", "1"),
    ]);
    expect(activity.a![0]).toMatchObject({ input: "in 0", output: "" });
    expect(activity.a!.map((round) => [round.items.length, round.done])).toEqual([[1, true], [0, true], [1, false]]);
    expect(tools(activity, "a", 2)[0]!.result).toBeUndefined();
  });

  describe("calls in one reply that share an id", () => {
    const about = (type: string, call: string, data: object = {}) =>
      event(type, "a", { id: "same", tool: "search", call, input: { to: call }, ...data });
    const shown = (events: RunEvent[]) => Object.fromEntries(
      tools(addEvents({}, events), "a").map((t) => [(t.input as { to: string }).to, [t.result, t.decision?.approved]]),
    );

    test.each(["allowed first", "denied first"])("one allowed and one denied, %s", (order) => {
      const results = [
        about("tool_result", "A", { result: "sent to A", is_error: false }),
        about("tool_result", "B", { result: "Denied: no", is_error: true }),
      ];
      expect(shown([
        about("tool_approval", "A", { approved: true }), about("tool_approval", "B", { approved: false }),
        about("tool_called", "A"), ...(order === "allowed first" ? results : results.reverse()),
      ])).toEqual({ A: ["sent to A", true], B: ["Denied: no", false] });
    });

    test("finishing out of order", () => {
      expect(shown([
        about("tool_called", "slow"), about("tool_called", "fast"),
        about("tool_result", "fast", { result: "found fast" }), about("tool_result", "slow", { result: "found slow" }),
      ])).toEqual({ slow: ["found slow", undefined], fast: ["found fast", undefined] });
    });
  });

  // The server doesn't announce calls that it never made
  const refused = (text: string) =>
    event("tool_result", "a", { id: "1", tool: "search", input: { n: 1 }, result: text, is_error: true });

  test("shows tools that never ran", () => {
    const activity = addEvents({}, [refused("Unknown tool"), called("a", "1"), result("a", "1", "ok")]);
    expect(tools(activity, "a").map((t) => [t.result, t.failed, t.decision])).toEqual([
      ["Unknown tool", true, undefined], ["ok", false, undefined],
    ]);
    expect(tools(activity, "a")[0]!.input).toEqual({ n: 1 });
  });

  test("shows a person's decision with the tool it was about", () => {
    const decided = (approved: boolean, reason = "") =>
      event("tool_approval", "a", { id: "1", tool: "search", approved, reason });
    const activity = addEvents({}, [
      decided(false, "wrong person"), refused("Denied: wrong person"),
      decided(true), called("a", "1"), result("a", "1", "ok"),
    ]);
    expect(tools(activity, "a").map((tool) => tool.decision)).toEqual([
      { approved: false, reason: "wrong person" }, { approved: true, reason: "" },
    ]);
  });

  test("keeps what the model said and thought, but not empty replies", () => {
    const activity = addEvents({}, [
      event("llm_call_completed", "a", { text: "", thinking: "" }),
      event("llm_call_completed", "a", { text: "hello", thinking: "hmm" }),
      event("loop_limit_reached", "a", { limit: "max_tool_rounds" }),
    ]);
    expect(activity.a![0]!.items).toMatchObject([
      { kind: "said", text: "hello", thinking: "hmm" }, { kind: "limit", limit: "max_tool_rounds" },
    ]);
  });

  test("gives the same result however events are divided, and changes nothing it was given", () => {
    const events = [
      called("a", "1"), called("b", "1"), result("a", "1", "x"),
      event("foreach_iteration", "a", {}), called("a", "2"), result("b", "1", "y"), result("a", "2", "z"),
    ];
    const whole = addEvents({}, events);
    for (let cut = 0; cut <= events.length; cut++) {
      const first = addEvents({}, events.slice(0, cut));
      const before = structuredClone(first);
      expect(addEvents(first, events.slice(cut))).toEqual(whole);
      expect(first).toEqual(before);
    }
  });

  test("ignores events about no step, and ones it doesn't know", () => {
    expect(addEvents({}, [
      { seq: 1, time: "", type: "workflow_started", data: {} }, event("something_new", "a"),
    ])).toEqual({});
  });
});

describe("addTimes", () => {
  const at = (seconds: number) => `2026-01-01T00:00:${seconds.toFixed(3).padStart(6, "0")}Z`;
  const then = (seconds: number, type: string, node: string, data: object = {}): RunEvent =>
    ({ seq: ++seq, time: at(seconds), type, data: { node, ...data } });

  test("joins waits that overlap", () => {
    expect(addTimes({}, [
      then(0, "node_started", "edit"), then(5, "tool_approval", "edit", { waited: 3 }),
      then(6, "tool_approval", "edit", { waited: 2 }), then(8, "node_completed", "edit"),
    ]).edit).toEqual({ started: at(0), ended: at(8), waits: [[Date.parse(at(2)), Date.parse(at(6))]], items: [] });
  });

  test("keeps waits apart, and adds to what it had without changing it", () => {
    const before = addTimes({}, [then(0, "node_started", "a"), then(2, "tool_approval", "a", { waited: 1 })]);
    const copy = structuredClone(before);
    const after = addTimes(before, [then(5, "tool_approval", "a", { waited: 1 }), then(5.5, "tool_approval", "a")]);
    expect(after.a!.waits.map((wait) => wait.map((time) => time % 60_000))).toEqual([[1000, 2000], [4000, 5000]]); // Older runs don't say how long
    expect(before).toEqual(copy);
    expect(addTimes(after, [then(6, "tool_called", "a"), then(6, "node_completed", "never started")])).toBe(after);
  });

  test("a step that fails ends then, and repetitions end one by one", () => {
    const times = addTimes({}, [
      then(1, "node_started", "a"), then(1, "node_started", "b"), then(2, "foreach_iteration", "a"), then(3, "foreach_iteration", "a"),
      then(3, "error", "b", { error: "No" }),
    ]);
    expect(times.a).toEqual({ started: at(1), waits: [], items: [at(2), at(3)] });
    expect(times.b!.ended).toBe(at(3));
  });
});
