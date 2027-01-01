/** Turning a run's events into what each step did. */

export interface RunEvent {
  seq: number;
  time: string;
  type: string;
  data: Record<string, any>;
}

export interface Decision {
  approved: boolean;
  reason: string;
}

/** Which tool call something is about. */
interface Call {
  /** Chosen by the model, which can use one twice. */
  id: string;
  tool: string;
  /** Ours, and unique. Missing from runs saved by 0.14.0. */
  call?: string;
}

const isSame = (a: Call, b: Call) => (a.call && b.call ? a.call === b.call : a.id === b.id && a.tool === b.tool);

export interface ToolItem extends Call {
  kind: "tool";
  seq: number;
  input: unknown;
  startedAt: string;
  endedAt?: string;
  result?: string;
  failed?: boolean;
  decision?: Decision;
}

export type Item =
  | ToolItem
  | { kind: "said"; seq: number; text: string; thinking: string }
  | { kind: "limit"; seq: number; limit: string };

/** One repetition of a step. Steps that don't repeat have one. */
export interface Round {
  items: Item[];
  done: boolean;
  /** What it was given and returned, once it is done, if the step repeats. */
  input?: string;
  output?: string;
  /** Decisions whose tool call hasn't been announced yet. */
  decided: (Call & { decision: Decision })[];
}

export type StepActivity = Record<string, Round[]>;

/** Return the activity with more events added, leaving what it was given unchanged. */
export function addEvents(before: StepActivity, events: RunEvent[]): StepActivity {
  const activity = { ...before };
  const copied = new Set<string>();

  /** The repetition in progress, safe to change. */
  const current = (step: string): Round => {
    if (!copied.has(step)) {
      copied.add(step);
      const rounds = activity[step] ?? [];
      const last = rounds.at(-1);
      activity[step] = last
        ? [...rounds.slice(0, -1), { ...last, items: [...last.items], decided: [...last.decided] }]
        : [];
    }
    const rounds = activity[step]!;
    if (!rounds.length || rounds.at(-1)!.done) rounds.push({ items: [], done: false, decided: [] });
    return rounds.at(-1)!;
  };

  for (const { seq, time, type, data } of events) {
    const step = data.node;
    if (typeof step !== "string") continue;
    if (type === "llm_call_completed") {
      if (data.text || data.thinking) {
        current(step).items.push({ kind: "said", seq, text: data.text ?? "", thinking: data.thinking ?? "" });
      }
    } else if (type === "tool_approval") {
      const decision = { approved: data.approved, reason: data.reason ?? "" };
      current(step).decided.push({ ...callOf(data), decision });
    } else if (type === "tool_called") {
      const round = current(step);
      const decision = takeDecision(round, callOf(data), true);
      round.items.push({
        kind: "tool", seq, ...callOf(data), input: data.input, startedAt: time,
        ...(decision && { decision }),
      });
    } else if (type === "tool_result") {
      const round = current(step);
      const outcome = { endedAt: time, result: String(data.result ?? ""), failed: Boolean(data.is_error) };
      const denied = takeDecision(round, callOf(data), false);
      // Without a unique number, this is the result of the first call that has none
      const index = denied ? -1 : round.items.findIndex(
        (item) => item.kind === "tool" && isSame(item, callOf(data)) && item.result === undefined,
      );
      if (index >= 0) {
        round.items[index] = { ...(round.items[index] as ToolItem), ...outcome };
      } else {
        // Calls that were refused have a result, but were never made
        round.items.push({
          kind: "tool", seq, ...callOf(data), input: data.input, startedAt: time, ...outcome,
          ...(denied && { decision: denied }),
        });
      }
    } else if (type === "loop_limit_reached") {
      current(step).items.push({ kind: "limit", seq, limit: data.limit });
    } else if (type === "foreach_iteration") {
      // Repetitions run one after another
      Object.assign(current(step), { done: true, input: data.input ?? "", output: data.output ?? "" });
    }
  }
  return activity;
}

const callOf = ({ id, tool, call }: Record<string, any>): Call => ({ id, tool, ...(call && { call }) });

/** Find what a person decided about a tool call, and remove it from those waiting to be matched. */
function takeDecision(round: Round, call: Call, approved: boolean): Decision | undefined {
  const index = round.decided.findIndex(
    (entry) => isSame(entry, call) && entry.decision.approved === approved,
  );
  return index >= 0 ? round.decided.splice(index, 1)[0]!.decision : undefined;
}

/** How many times each repeated step will run. */
export function addTotals(before: Record<string, number>, events: RunEvent[]): Record<string, number> {
  const found = events.filter(({ type, data }) => type === "node_started" && typeof data.total === "number");
  return found.length ? { ...before, ...Object.fromEntries(found.map(({ data }) => [data.node, data.total])) } : before;
}

/** When a step ran. */
export interface Times {
  started: string;
  /** Missing until it ends, and if the run ended first. */
  ended?: string;
  /** When it waited for a person: from and to, in milliseconds. */
  waits: [number, number][];
  /** When each repetition ended. */
  items: string[];
}

export type StepTimes = Record<string, Times>;

/** Put waits in order, and join those that overlap, so that none is counted twice. */
export function joined(waits: [number, number][]): [number, number][] {
  const result: [number, number][] = [];
  for (const [from, to] of [...waits].sort((a, b) => a[0] - b[0])) {
    const last = result.at(-1);
    if (last && from <= last[1]) last[1] = Math.max(last[1], to);
    else result.push([from, to]);
  }
  return result;
}

/** Return when steps ran with more events added, leaving what it was given unchanged. */
export function addTimes(before: StepTimes, events: RunEvent[]): StepTimes {
  let times = before;
  for (const { time, type, data } of events) {
    const step = data.node;
    if (typeof step !== "string") continue;
    if (type === "node_started") {
      times = { ...times, [step]: { started: time, waits: [], items: [] } };
      continue;
    }
    const now = times[step];
    if (!now) continue;
    let more: Partial<Times> | undefined;
    if (type === "node_completed" || type === "error") more = { ended: time };
    else if (type === "foreach_iteration") more = { items: [...now.items, time] };
    else if (type === "tool_approval" && data.waited > 0) {
      const answered = Date.parse(time);
      more = { waits: joined([...now.waits, [Math.round(answered - data.waited * 1000), answered]]) };
    }
    if (more) times = { ...times, [step]: { ...now, ...more } };
  }
  return times;
}
