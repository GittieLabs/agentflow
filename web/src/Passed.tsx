/** What one step of a run passed to another. */
import { useEffect, useRef } from "react";
import type { Run, StepRecord } from "./api";
import { carried, OUTPUT } from "./flow";
import type { Round } from "./run";
import { Text } from "./StepDetail";

interface Props {
  from: string;
  to: string;
  run: Run;
  /** What each repetition of the second step did. */
  rounds: Round[];
  onClose: () => void;
}

export function Passed({ from, to, run, rounds, onClose }: Props) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), [from, to]);
  return (
    <section className="detail" aria-label={`From ${from} to ${to}`}>
      <header>
        <h3 ref={heading} tabIndex={-1}>From {from} to {to}</h3>
        <button type="button" onClick={onClose}>Close</button>
      </header>
      <What from={from} to={to} run={run} rounds={rounds} />
    </section>
  );
}

function What({ from, to, run, rounds }: Omit<Props, "onClose">) {
  const [source, target]: (StepRecord | undefined)[] = [run.steps[from], run.steps[to]];
  const running = run.status === "running";
  const following = run.graph.find(({ id }) => id === to);
  const carries = following ? carried(from, following) : null;
  if (!carries) return <p>This run is from an earlier version, which didn't record what was passed.</p>;
  if (!source) return <p>{from} {running ? "hasn't started" : "didn't run"}.</p>;
  if (source.status === "running" || source.status === "cancelled") {
    return <p>{from} {running ? "hasn't finished" : "didn't finish"}.</p>;
  }
  const failed = source.status === "failed";
  if (failed && !target && !running) return <p>{from} failed, so nothing was passed to {to}.</p>;
  const verb = target ? "passed" : "passes";
  const ending = target ? "." : `, which ${running ? "hasn't started" : "didn't run"}.`;
  if (!carries.length) {
    return (
      <p>
        {to} {target ? "started" : "starts"} after {from}, but {target ? "didn't" : "doesn't"} receive its output.
        {following!.handler && " Python functions can also read earlier steps."}
      </p>
    );
  }
  const named = carries.filter((name) => name !== OUTPUT);
  // A name can be mistyped, so this doesn't say that they were passed
  const repeats = following!.repeats;
  const said = !target ? `, but ${running ? "hasn't started" : "didn't run"}.`
    : target.input || rounds.some(({ input }) => input) ? `. Runs don't keep named results, so this is what ${to} received:`
      : target.status === "running" ? `. ${repeats ? "None of them has finished yet." : "It hasn't finished yet."}`
        : `, but received nothing. ${from} may not have a result with that name${repeats ? ", or its list was empty" : ""}.`;
  return (
    <>
      {carries.includes(OUTPUT) && (
        <>
          <p>{from} {verb} its output to {to}{ending}</p>
          {failed && <p className="notice bad">{from} failed, so this is its error message.</p>}
          {/* This is what the next step receives when nothing else was returned */}
          <Text title="Output" text={source.output || (failed ? `Error: ${source.error}` : "")} open />
        </>
      )}
      {named.length > 0 && (
        <>
          <p>
            {to} takes the {named.length > 1 ? "results" : "result"} {named.join(", ")} from {from}{said}
          </p>
          {target?.input && <Text title="Input" text={target.input} open />}
          {rounds.some(({ input }) => input) && (
            <ol>{rounds.map(({ input }, index) => input && (
              <li key={index}><Text title={`Item ${index + 1}`} text={input} open={index < 3} /></li>
            ))}</ol>
          )}
        </>
      )}
    </>
  );
}
