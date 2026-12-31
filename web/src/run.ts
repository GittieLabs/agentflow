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

export interface ToolItem {
  kind: "tool";
  seq: number;
  id: string;
  tool: string;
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
  /** Decisions whose tool call hasn't been announced yet. */
  decided: { id: string; tool: string; decision: Decision }[];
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
      current(step).decided.push({ id: data.id, tool: data.tool, decision });
    } else if (type === "tool_called") {
      const round = current(step);
      const decision = takeDecision(round, data, true);
      round.items.push({
        kind: "tool", seq, id: data.id, tool: data.tool, input: data.input, startedAt: time,
        ...(decision && { decision }),
      });
    } else if (type === "tool_result") {
      const round = current(step);
      const outcome = { endedAt: time, result: String(data.result ?? ""), failed: Boolean(data.is_error) };
      const denied = takeDecision(round, data, false);
      // A model can use an id twice, so this is the result of the first call without one
      const index = denied ? -1 : round.items.findIndex(
        (item) => item.kind === "tool" && item.id === data.id && item.tool === data.tool && item.result === undefined,
      );
      if (index >= 0) {
        round.items[index] = { ...(round.items[index] as ToolItem), ...outcome };
      } else {
        // Calls that were refused have a result, but were never made
        round.items.push({
          kind: "tool", seq, id: data.id, tool: data.tool, input: data.input, startedAt: time, ...outcome,
          ...(denied && { decision: denied }),
        });
      }
    } else if (type === "loop_limit_reached") {
      current(step).items.push({ kind: "limit", seq, limit: data.limit });
    } else if (type === "foreach_iteration") {
      current(step).done = true; // Repetitions run one after another
    }
  }
  return activity;
}

/** Find what a person decided about a tool call, and remove it from those waiting to be matched. */
function takeDecision(round: Round, call: { id?: string; tool?: string }, approved: boolean): Decision | undefined {
  const index = round.decided.findIndex(
    ({ id, tool, decision }) => id === call.id && tool === call.tool && decision.approved === approved,
  );
  return index >= 0 ? round.decided.splice(index, 1)[0]!.decision : undefined;
}

/** How many times each repeated step will run. */
export function addTotals(before: Record<string, number>, events: RunEvent[]): Record<string, number> {
  const found = events.filter(({ type, data }) => type === "node_started" && typeof data.total === "number");
  return found.length ? { ...before, ...Object.fromEntries(found.map(({ data }) => [data.node, data.total])) } : before;
}
