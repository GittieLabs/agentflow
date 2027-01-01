import { useCallback, useEffect, useRef, useState } from "react";
import { asApiError, call, type Draft, type Kind, type Project, type RunSummary } from "./api";
import { usePolling } from "./live";
import { RunView } from "./RunView";
import { isNarrow, Sidebar } from "./Sidebar";
import { SignIn, tokenIn } from "./SignIn";
import { StartForm } from "./StartForm";

type Place = { page: Kind | "run"; name: string } | null;

function readPlace(): Place {
  const [, page, name] = /^#\/(workflow|agent|run)\/(.+)$/.exec(location.hash) ?? [];
  try {
    return page && name ? { page: page as Kind | "run", name: decodeURIComponent(name) } : null;
  } catch {
    return null; // Not a proper address
  }
}

export function App() {
  const [signedIn, setSignedIn] = useState<boolean | null>(null);
  const [place, setPlace] = useState(readPlace);
  const [project, setProject] = useState<Project | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [offline, setOffline] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const main = useRef<HTMLElement>(null);
  const signOut = useCallback(() => setSignedIn(false), []);

  useEffect(() => {
    const arrive = (first: boolean) => {
      const token = tokenIn(location.hash);
      if (token) history.replaceState(null, "", location.pathname); // Keep it out of sight and history
      setPlace(readPlace());
      if (!token && !first) return;
      const check = () => call("/api/session");
      // They may be signed in already, even if this link is old
      (token ? call("/api/session", { token }).catch(check) : check()).then(() => setSignedIn(true), signOut);
    };
    const moved = () => arrive(false);
    arrive(true);
    addEventListener("hashchange", moved);
    return () => removeEventListener("hashchange", moved);
  }, [signOut]);

  const refresh = useCallback(async () => {
    try {
      const [found, listed] = await Promise.all([
        call<Project>("/api/project"), call<{ runs: RunSummary[] }>("/api/runs"),
      ]);
      setProject(found);
      setRuns(listed.runs);
      setOffline("");
    } catch (error) {
      const problem = asApiError(error);
      if (problem.status === 401) signOut();
      else setOffline(problem.message);
    }
  }, [signOut]);
  usePolling(refresh, signedIn === true);

  const waiting = runs.reduce((total, run) => total + run.waiting, 0);
  const name = project?.name ?? "AgentFlow";
  useEffect(() => {
    document.title = waiting ? `(${waiting}) Approval needed, ${name}` : name;
  }, [waiting, name]);

  const ready = project !== null;
  useEffect(() => {
    // On a narrow screen the list is above, and long
    if (ready && place && isNarrow()) main.current?.scrollIntoView();
  }, [ready, place]);

  if (signedIn === false) return <SignIn onSignedIn={() => setSignedIn(true)} />;
  if (!signedIn || !project) {
    return <main className="center">{offline ? <p role="alert">{offline}</p> : <p>Loading…</p>}</main>;
  }

  const runAgain = (again: Draft) => {
    setDraft(again);
    location.hash = `#/${again.kind}/${encodeURIComponent(again.target)}`;
    setPlace({ page: again.kind, name: again.target });
  };
  return (
    <div className="page">
      <Sidebar project={project} runs={runs} place={location.hash} />
      <main ref={main}>
        {offline && <p className="notice bad" role="status">{offline}</p>}
        {project.restart_needed.length > 0 && (
          <p className="notice" role="status">
            Restart the server to use your changes to {project.restart_needed.join(", ")}.
          </p>
        )}
        {place === null && <Welcome project={project} />}
        {place?.page === "run" && (
          <RunView
            key={place.name} id={place.name} project={project}
            onRunAgain={runAgain} onChanged={refresh} onSignedOut={signOut}
          />
        )}
        {place && place.page !== "run" && (
          <StartForm
            key={`${place.page}/${place.name}`} project={project} kind={place.page} name={place.name}
            draft={draft?.kind === place.page && draft.target === place.name ? draft : null}
            onStarted={(id) => {
              setDraft(null);
              location.hash = `#/run/${id}`;
              void refresh();
            }}
          />
        )}
      </main>
    </div>
  );
}

function Welcome({ project }: { project: Project }) {
  const first = project.workflows[0] ?? project.agents[0];
  return (
    <section className="welcome">
      <h2>{first ? "Choose what to run" : "Nothing to run yet"}</h2>
      <p>
        {first
          ? "Pick a workflow or an agent from the list, or open a past run to see what it did."
          : "Add an agent to context/agents or a workflow to context/workflows. It will appear here."}
      </p>
      <ProblemList problems={project.problems} />
    </section>
  );
}

export function ProblemList({ problems }: { problems: Project["problems"] }) {
  if (!problems.length) return null;
  return (
    <ul className="problems" aria-label="Problems">
      {problems.map((problem, index) => (
        <li key={index} className={problem.severity}>
          <strong>{problem.severity === "error" ? "Error" : "Warning"}</strong>
          <p>{problem.message}</p>
          {problem.fix && <p>{problem.fix}</p>}
          {(problem.file || problem.setting) && (
            <p className="where">{[problem.file, problem.setting].filter(Boolean).join(", ")}</p>
          )}
        </li>
      ))}
    </ul>
  );
}
