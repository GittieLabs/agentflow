import { memo, useState } from "react";
import type { Project, Step, StepRecord } from "./api";
import { carried, fartherBack, lines, OUTPUT } from "./flow";
import { Markdown } from "./Markdown";
import { Results } from "./Results";
import { SetupLink } from "./Setup";
import type { Item, Round, ToolItem } from "./run";
import { inWords as all } from "./steps";
import { asText, duration } from "./text";

const AT_FIRST = 200;

interface Props {
  step: Step;
  /** All of the steps. */
  steps: Step[];
  onReceived: (from: string) => void;
  /** Whose button to go to, after looking at what it passed. */
  returnTo: string | null;
  record?: StepRecord;
  /** Those of all steps. */
  records: Record<string, StepRecord>;
  rounds: Round[];
  words: string;
  project: Project;
}

export function StepDetail({ step, steps, onReceived, returnTo, record, records, rounds, words, project }: Props) {
  const [shown, setShown] = useState(AT_FIRST);
  const all = rounds.flatMap((round, index) => rowsOf(round, index, step.repeats ? round.output : record?.output, !!record?.results?.length));
  const items = all.slice(-shown);
  const before = [...lines(steps).filter(({ to }) => to === step.id).map(({ from }) => from), ...fartherBack(steps, step.id)];
  const tokens = Object.values(record?.tokens ?? {}).reduce((sum, count) => sum + count, 0);
  return (
    <section className="detail" aria-label={step.id}>
      <header>
        <h3>{step.id}</h3>
        <p>
          {words}. {step.choice ? "Choice." : step.agent ? `Agent: ${step.agent}.` : `Handler: ${step.handler}.`}
          {tokens > 0 && ` ${tokens.toLocaleString("en-US")} tokens.`}
        </p>
        <SetupLink agent={step.agent} project={project} />
      </header>
      {before.length > 0 && (
        <div className="received">
          <h4 id="received">Received</h4>
          <ul aria-labelledby="received">
            {before.map((from) => (
              <li key={from}>
                <button type="button" className="plain" autoFocus={from === returnTo} onClick={() => onReceived(from)}>
                  {from}: {wasChosen(from, step, records, steps) ?? inWords(carried(from, step))}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      {!record && <p className="quiet">This step hasn't started.</p>}
      {record?.status === "not_chosen" && <p className="quiet">This step wasn't on the chosen path.</p>}
      {record?.chose && <Took chose={record.chose} />}
      {record?.error && <p className="notice bad">{record.error}</p>}
      {record?.input && <Text title="Input" text={record.input} open={!record.output} />}
      {all.length > 0 && (
        <div className="activity">
          <h4>What it did</h4>
          {all.length > shown && (
            <button className="plain" onClick={() => setShown(shown + AT_FIRST)}>
              Show earlier ({all.length - shown})
            </button>
          )}
          <ol>
            {items.map(({ key, index, item, text }, position) => (
              <li key={key}>
                {step.repeats && index !== items[position - 1]?.index && <h5>Item {index + 1}</h5>}
                {item && <Activity item={item} label={item.kind === "tool" ? project.tool_labels[item.tool] ?? item.tool : ""} />}
                {text && <Text {...text} />}
              </li>
            ))}
          </ol>
        </div>
      )}
      {!!record?.results?.length && <Results titled results={record.results} />}
      {record?.output && !record.chose && <Text title="Output" text={record.output} open={!record.results?.length} />}
    </section>
  );
}

/** Which way a choice went. What its rules saw is from a model, so it is shown as it is. */
export function Took({ chose: { paths, why } }: { chose: NonNullable<StepRecord["chose"]> }) {
  return <p className="lines">Took <strong>{paths.length ? all(paths) : "otherwise"}</strong>{paths.length ? ":" : "."} {why}.</p>;
}

/** What to say about an earlier step when a path was chosen, or null if that makes no difference. */
function wasChosen(from: string, step: Step, records: Record<string, StepRecord>, steps: Step[]): string | null {
  const record = records[from];
  if (record?.chose) return record.chose.to.includes(step.id) ? "chose this step" : "took another path";
  if (record?.status === "not_chosen") return "not chosen";
  if (records[step.id]?.status === "not_chosen") return "nothing";
  return steps.find(({ id }) => id === from)?.choice ? "decides whether this runs" : null;
}

function inWords(carries: string[] | null): string {
  if (!carries) return "not recorded";
  return carries.map((name) => (name === OUTPUT ? "its output" : name)).join(", ") || "only the order";
}

interface Row {
  key: string;
  index: number;
  item?: Item;
  text?: { title: string; text: string };
}

/** How an answer with named results starts. A repeated step's output has them in words. */
const IN_A_FORM = /^\s*(```\w*\s*)?\{/;

/** What to show for one repetition: its input, what it did, and its output. */
function rowsOf(round: Round, index: number, output?: string, hasResults = false): Row[] {
  let items = round.items;
  const last = items.at(-1);
  // Its answer is shown as the output, or as the results
  const isForm = hasResults || (round.done && IN_A_FORM.test(last?.kind === "said" ? last.text : ""));
  if (last?.kind === "said" && output && (isForm || last.text.trim() === output.trim())) {
    items = [...items.slice(0, -1), ...(last.thinking ? [{ ...last, text: "" }] : [])];
  }
  return [
    ...(round.input ? [{ key: `${index} in`, index, text: { title: "Input", text: round.input } }] : []),
    ...items.map((item) => ({ key: String(item.seq), index, item })),
    ...(round.output ? [{ key: `${index} out`, index, text: { title: "Output", text: round.output } }] : []),
  ];
}

const Activity = memo(function Activity({ item, label }: { item: Item; label: string }) {
  if (item.kind === "tool") return <Tool item={item} label={label} />;
  if (item.kind === "limit") return <p className="quiet">Reached {item.limit}, so it answered with what it had.</p>;
  return (
    <>
      {item.thinking && <Text title="Thinking" text={item.thinking} />}
      {item.text && <Markdown text={item.text} />}
    </>
  );
});

function Tool({ item, label }: { item: ToolItem; label: string }) {
  const denied = item.decision && !item.decision.approved;
  let outcome = "running";
  if (item.result !== undefined) outcome = denied ? "denied" : item.failed ? "failed" : "done";
  return (
    <details className={`tool ${outcome}`} open={outcome === "failed" || outcome === "denied"}>
      <summary>
        <strong>{label}</strong> <span className="preview">{preview(item.input)}</span>
        <span className="outcome">
          {outcome}{item.endedAt && item.endedAt !== item.startedAt && ` ${duration(item.startedAt, item.endedAt)}`}
        </span>
      </summary>
      {item.decision && (
        <p className="quiet">
          {denied ? "You denied this" : "You allowed this"}{item.decision.reason && `: ${item.decision.reason}`}
        </p>
      )}
      <h5>Given</h5>
      <pre>{asText(item.input)}</pre>
      {item.result !== undefined && <><h5>Returned</h5><pre>{item.result}</pre></>}
    </details>
  );
}

function preview(input: unknown): string {
  const values = input && typeof input === "object" ? Object.values(input) : [input];
  return values.map((value) => (typeof value === "string" ? value : JSON.stringify(value))).join(", ").slice(0, 120);
}

export function Text({ title, text, open = false }: { title: string; text: string; open?: boolean }) {
  return (
    <details open={open}>
      <summary>{title}</summary>
      <Markdown text={text} />
    </details>
  );
}
