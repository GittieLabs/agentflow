/** When each step of a run started, how long it took, and how much of that was waiting for a person. */
import type { ReactNode } from "react";
import type { Approval, Run, Step } from "./api";
import type { Shown } from "./Graph";
import { joined, type StepTimes } from "./run";
import { duration } from "./text";

const ROUND = [0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14_400, 21_600, 43_200, 86_400];
const DAY = 86_400;

/** At most six round times, from the start, in seconds. */
export function scale(total: number): { at: number; label: string }[] {
  if (!(total > 0)) return [{ at: 0, label: "0s" }];
  const step = ROUND.find((size) => total / size <= 5) ?? Math.ceil(total / 5 / DAY) * DAY;
  return Array.from({ length: Math.floor(total / step + 1e-9) + 1 }, (_, count) => {
    const at = Math.round(count * step * 10) / 10;
    const [hours, minutes, seconds] = [Math.floor(at / 3600), Math.floor((at % 3600) / 60), Math.round((at % 60) * 10) / 10];
    const words = [hours && `${hours}h`, minutes && `${minutes}m`, seconds && `${seconds}s`].filter(Boolean).join(" ");
    return { at, label: words || "0s" };
  });
}

interface Props {
  steps: Step[];
  run: Run;
  times: StepTimes;
  /** Those that nobody has answered yet. */
  approvals: Approval[];
  shown: Record<string, Shown>;
  now: number;
  selected?: string;
  onSelect: (id: string) => void;
}

const took = (milliseconds: number) => duration(new Date(0).toISOString(), milliseconds);

export function Timeline({ steps, run, times, approvals, shown, now, selected, onSelect }: Props) {
  if (steps.length < 2 || !Object.keys(times).length) return null;
  const zero = Date.parse(run.started_at);
  const over = run.status === "running" ? now : Date.parse(run.finished_at ?? run.updated_at);
  const since = (time: number) => Math.max(0, time - zero);

  const ran = steps.filter(({ id }) => times[id]).map(({ id }) => {
    const { started, ended, waits, items } = times[id]!;
    const going = run.status === "running" && run.steps[id]?.status === "running";
    const from = since(Date.parse(started));
    const to = Math.max(from, since(ended && !going ? Date.parse(ended) : over));
    const asked = approvals.filter(({ node }) => going && node === id).map((each): [number, number] => [Date.parse(each.asked_at), now]);
    const waited = joined([...waits, ...asked]).map(([start, end]): [number, number] => (
      [Math.min(to, Math.max(from, since(start))), Math.min(to, Math.max(from, since(end)))]));
    return { id, from, to, going, waited, items: items.map((time) => since(Date.parse(time))) };
  }).sort((a, b) => a.from - b.from);
  const total = Math.max(since(over), ...ran.map(({ to }) => to), 1);
  const place = (time: number) => `${(time / total) * 100}%`;

  const words = ({ from, to, going, waited, items }: (typeof ran)[number]) => {
    const waiting = waited.reduce((sum, [start, end]) => sum + end - start, 0);
    return [
      `started after ${took(from)}`, `${going ? "running for" : "took"} ${took(to - from)}`,
      ...(items.length ? [`for ${items.length} item${items.length > 1 ? "s" : ""}`] : []),
      ...(waiting > 0 ? [`of which ${took(waiting)} waiting for approval`] : []),
    ].join(", ");
  };
  const row = (id: string, label: string, content: ReactNode, side: string) => (
    <li key={id}>
      <button type="button" aria-label={`${id}, ${label}`} title={`${id}, ${label}`} aria-pressed={id === selected} onClick={() => onSelect(id)}>
        <span className="name">{id}</span>
        <span className="track">{content}</span>
        <span className="took">{side}</span>
      </button>
    </li>
  );
  const left = steps.filter(({ id }) => run.steps[id]?.status === "not_chosen").length;
  const ticks = scale(total / 1000);
  return (
    <section className="timeline" aria-labelledby="times">
      <h3 id="times">When each step ran</h3>
      <div className="scale" aria-hidden="true">
        <span className="track">
          {ticks.map(({ at, label }) => <span key={at} style={{ left: place(at * 1000) }}>{label}</span>)}
        </span>
      </div>
      <ol aria-labelledby="times">
        {ran.map((each) => row(each.id, words(each), (
          <span className={`ran ${shown[each.id]?.state ?? ""}`} style={{ left: place(each.from), width: place(each.to - each.from) }}>
            {each.waited.map(([start, end]) => (
              <span key={start} className="wait" style={within(each, start, end)} />
            ))}
            {each.items.filter((time) => time > each.from && time < each.to).map((time) => (
              <span key={time} className="item-end" style={{ left: within(each, time, time).left }} />
            ))}
          </span>
        ), took(each.to - each.from)))}
        {steps.filter(({ id }) => !times[id] && run.steps[id]?.status !== "not_chosen").map(({ id }) => {
          const why = run.status === "running" ? "Waiting" : "Not run";
          return row(id, why.toLowerCase(), null, why);
        })}
      </ol>
      {left > 0 && <p className="quiet">{left} step{left > 1 ? "s weren't" : " wasn't"} on the chosen path.</p>}
      {ran.some(({ waited }) => waited.length) && <p className="key-wait">Waiting for approval</p>}
    </section>
  );
}

/** Where part of a bar is inside it. */
function within({ from, to }: { from: number; to: number }, start: number, end: number) {
  const length = to - from || 1;
  return { left: `${((start - from) / length) * 100}%`, width: `${((end - start) / length) * 100}%` };
}
