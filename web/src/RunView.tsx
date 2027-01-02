import { useEffect, useRef, useState } from "react";
import { asApiError, call, runPath, type Draft, type Project, type Step } from "./api";
import { Approvals } from "./Approvals";
import { VersionsUsed } from "./Commit";
import { useFill } from "./fill";
import { marks } from "./flow";
import { Graph, Marks, stepState } from "./Graph";
import { useNow, useRun } from "./live";
import { Markdown } from "./Markdown";
import { Passed } from "./Passed";
import { StepDetail } from "./StepDetail";
import { Timeline } from "./Timeline";
import { duration, STATUS_WORDS } from "./text";
import { Went } from "./Where";

interface Props {
  id: string;
  project: Project;
  onRunAgain: (draft: Draft) => void;
  onChanged: () => void;
  onSignedOut: () => void;
}

export function RunView({ id, project, onRunAgain, onChanged, onSignedOut }: Props) {
  const { state, activity, totals, times, connection } = useRun(id, onSignedOut);
  const [picked, setPicked] = useState<string | null>(null);
  /** The line whose contents are shown in place of a step, or were just now. */
  const [line, setLine] = useState<{ ends: readonly [string, string]; open: boolean } | null>(null);
  const pick = (name: string) => {
    setPicked(name);
    setLine(null);
  };
  const openLine = (from: string, to: string) => {
    setPicked(to);
    setLine({ ends: [from, to], open: true });
  };
  const look = useRef<HTMLDivElement>(null);
  const fill = useFill(look, connection === "missing");
  /** Choose a step away from its details, which may be out of view. */
  const choose = (name: string) => {
    pick(name);
    fill.bring();
  };
  const [stopping, setStopping] = useState(false);
  const [problem, setProblem] = useState("");
  const running = state?.run.status === "running";
  const now = useNow(running);
  const waiting = state?.approvals.length ?? 0;

  const status = state?.run.status;
  useEffect(() => {
    if (status) onChanged();
  }, [status, waiting, onChanged]);

  if (connection === "missing") {
    return <section><h2>This run isn't here any more</h2><p>Its files may have been deleted.</p></section>;
  }
  if (!state) return <p>{connection === "lost" ? "Reconnecting…" : "Loading…"}</p>;

  const { run, approvals, mine } = state;
  // Runs saved by 0.14.0 don't have a graph
  const steps: Step[] = run.graph.length ? run.graph : Object.keys(run.steps).map((name) => (
    { id: name, agent: name, handler: null, repeats: false, next: [] }
  ));
  const shown = Object.fromEntries(
    steps.map((step) => [step.id, stepState(run, step, approvals, totals[step.id])]),
  );
  const active = steps.find(({ id: name }) => ["running", "held"].includes(shown[name]!.state));
  const failed = steps.find(({ id: name }) => shown[name]!.state === "failed");
  const step = steps.find(({ id: name }) => name === picked)
    ?? active ?? failed ?? steps.findLast(({ id: name }) => run.steps[name] && run.steps[name].status !== "not_chosen") ?? steps[0];
  const tokens = Object.values(run.tokens).reduce((sum, count) => sum + count, 0);

  const exists = run.kind !== "ask" && (run.kind === "agent" ? project.agents : project.workflows).some(({ name }) => name === run.target);

  // Asked again, not run by itself: only what comes through a domain gets its shared text
  const again: Draft = { kind: "ask", target: "", message: run.message, variables: run.variables, needs: run.needs };

  const stop = async () => {
    setStopping(true);
    setProblem("");
    try {
      await call(runPath(id, "stop"), {});
    } catch (error) {
      setStopping(false);
      setProblem(asApiError(error).message);
    }
  };
  return (
    <section className="run">
      <header>
        <div>
          <h2>{run.target || "Ask"}</h2>
          <p>
            <span className={`state ${waiting ? "held" : run.status}`}>
              {waiting ? "Waiting for your approval" : STATUS_WORDS[run.status]}
            </span>
            {run.unsaved && <span>Tried, not saved</span>}
            <span>{duration(run.started_at, run.finished_at ?? now)}</span>
            <span>{tokens.toLocaleString("en-US")} tokens</span>
          </p>
        </div>
        {running && mine && <button onClick={stop} disabled={stopping}>Stop</button>}
        {!running && (!run.unsaved || exists) && (
          <button onClick={() => onRunAgain(run.asked ? again : { ...run })}>{run.unsaved ? "Run the saved version" : "Run again"}</button>
        )}
      </header>
      {connection === "lost" && <p className="notice" role="status">Connection lost. Reconnecting…</p>}
      {running && stopping && <p className="notice">Stopping. A tool that is already running may still finish.</p>}
      {running && !mine && (
        <p className="notice">This was started in a terminal, so stop it and answer its questions there.</p>
      )}
      {problem && <p className="notice bad" role="alert">{problem}</p>}
      <div ref={look} className="look">
        <div className="first">
          <Approvals runId={id} approvals={approvals} />
          {run.error && <p className="notice bad">{run.error}</p>}
          {!running && !!run.needs?.length && run.kind !== "ask" && (
            <div className="buttons"><button className="primary" onClick={() => onRunAgain(again)}>Fill these in</button></div>
          )}
          <p className="asked">{run.message}</p>
          {!!run.asked?.length && <Went asked={run.asked} label="How it was chosen" />}
          {running && run.kind === "ask" && <p role="status">Choosing…</p>}
          {Object.entries(run.variables).length > 0 && (
            <p className="quiet">{Object.entries(run.variables).map(([key, value]) => `${key}: ${value}`).join(", ")}</p>
          )}
        </div>
        {steps.length > 1 && (
          <Graph
            steps={steps} shown={shown} selected={step?.id} chosenStep={picked ?? undefined} onSelect={choose}
            selectedLine={line?.open ? line.ends : null} onSelectLine={(from, to) => { openLine(from, to); fill.bring(); }} fill={fill}
          />
        )}
        <div className="beside">
          {run.answer && (
            <section aria-label="Answer" className="answer"><h3>Answer</h3><Markdown text={run.answer} original /></section>
          )}
          {steps.length > 0 && <Timeline
            steps={steps} run={run} times={times} approvals={approvals} shown={shown} now={now} selected={step?.id} onSelect={choose}
          />}
          {steps.length > 0 && <div className="steps">
            <ol aria-label="Steps">
              {steps.map(({ id: name }) => (
                <li key={name}>
                  <button aria-pressed={name === step?.id} onClick={() => pick(name)}>
                    {name} <span className={`state ${shown[name]!.state}`}>{shown[name]!.words}</span>
                    <Marks of={marks(steps, name)} />
                  </button>
                </li>
              ))}
            </ol>
            {line?.open && (
              <Passed
                from={line.ends[0]} to={line.ends[1]} run={run} rounds={activity[line.ends[1]] ?? []}
                onClose={() => setLine({ ...line, open: false })}
              />
            )}
            {step && !line?.open && (
              <StepDetail
                key={step.id} step={step} steps={steps} onReceived={(from) => openLine(from, step.id)}
                returnTo={line?.ends[0] ?? null} record={run.steps[step.id]} records={run.steps} rounds={activity[step.id] ?? []}
                words={shown[step.id]!.words} project={project}
              />
            )}
          </div>}
        </div>
      </div>
      {run.files && run.files.length > 0 && <VersionsUsed files={run.files} />}
    </section>
  );
}
