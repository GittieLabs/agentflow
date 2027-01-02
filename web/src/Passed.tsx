/** What one step of a run passed to another. */
import { useEffect, useRef } from "react";
import type { ResultValue, Run, Step, StepRecord } from "./api";
import { carried, OUTPUT } from "./flow";
import { Results } from "./Results";
import type { Round } from "./run";
import { Text } from "./StepDetail";
import { inWords } from "./steps";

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
  const isChoice = (id: string) => !!run.graph.find((step) => step.id === id)?.choice;
  const following = run.graph.find(({ id }) => id === to);
  const carries = following ? carried(from, following) : null;
  if (!carries) return <p>This run is from an earlier version, which didn't record what was passed.</p>;
  if (!source) return <p>{from} {running ? "hasn't started" : "didn't run"}.</p>;
  if (source.status === "running" || source.status === "cancelled") {
    return <p>{from} {running ? "hasn't finished" : "didn't finish"}.</p>;
  }
  const failed = source.status === "failed";
  if (isChoice(from) && !source.chose) return <p>{from} failed, so no path was taken.</p>;
  if (source.chose) {
    const { paths, to: led, why } = source.chose;
    const took = paths.length ? inWords(paths) : "otherwise";
    return led.includes(to) ? <p className="lines">{from} took {took}, which leads to {to}. {why}.</p> : <p>{from} took {took}, which doesn't lead to {to}.</p>;
  }
  const left = [[from, source], [to, target]].find(([, record]) => (record as StepRecord | undefined)?.status === "not_chosen");
  if (left) return <p>{left[0] as string} wasn't on the chosen path, so nothing was passed.</p>;
  if (failed && !target && !running) return <p>{from} failed, so nothing was passed to {to}.</p>;
  if (isChoice(to)) return <p>{to} {target ? "started" : "starts"} after {from}. Its rules can look at what earlier steps found.</p>;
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
  const isRecorded = !!source.results?.length || (failed && !!source.results && !run.graph.find(({ id }) => id === from)?.repeats);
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
      {named.length > 0 && isRecorded && (
        <Named {...{ from, following: following!, named, source, target }} ending={ending} />
      )}
      {named.length > 0 && !isRecorded && (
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

interface NamedProps {
  from: string;
  following: Step;
  named: string[];
  source: StepRecord;
  target?: StepRecord;
  /** How to end what is said, which depends on whether the second step has started. */
  ending: string;
}

/** The values of named results, for a step that said what it would give back. */
function Named({ from, following, named, source, target, ending }: NamedProps) {
  const to = following.id;
  if (source.status === "failed") return <p>{from} failed, so it has no {named.join(" or ")}.</p>;
  const values = named.map((name) => source.results!.find((each) => each.name === name) ?? name);
  const unknown = values.filter((each) => typeof each === "string");
  const given = values.filter((each): each is ResultValue => typeof each !== "string");
  const leftOut = given.filter(({ value }) => value === null);
  const list = following.repeats_for?.step === from ? given.find(({ name }) => name === following.repeats_for!.artifact) : undefined;
  const isList = list && Array.isArray(list.value);
  const passed = given.filter((each) => each.value !== null
    && (!isList || each !== list || following.inputs?.some(({ step, artifact }) => step === from && artifact === each.name)));
  return (
    <>
      {isList && <p>{repeated(to, list, target)}</p>}
      {passed.length > 0 && <p>{from} {target ? "passed" : "passes"} {inWords(passed.map(({ name }) => name))} to {to}{ending}</p>}
      {leftOut.length > 0 && <p>{from} left out {inWords(leftOut.map(({ name }) => name))}.</p>}
      {unknown.length > 0 && <p>{from} didn't give back {unknown.join(" or ")}.</p>}
      <Results results={given.filter(({ value }) => value !== null && !(Array.isArray(value) && !value.length))} />
    </>
  );
}

function repeated(to: string, { name, value }: ResultValue, target?: StepRecord): string {
  const { length } = value as unknown[];
  if (!length) return `${name} was empty, so ${to} had nothing to repeat for.`;
  const isDone = target?.status === "completed";
  const ending = target ? "." : ", once it starts.";
  if (length === 1) return `${to} ${isDone ? "ran" : "runs"} once, for the only item in ${name}${ending}`;
  return `${to} ${isDone ? "repeated" : "repeats"} for each of ${length} ${name}${ending}`;
}
