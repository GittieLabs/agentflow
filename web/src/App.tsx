import { useCallback, useEffect, useRef, useState } from "react";
import { asApiError, call, type Draft, type EditKind, type EditStart, type GitFile, type Project, type RunSummary } from "./api";
import { Ask } from "./Ask";
import { CommitPage } from "./Commit";
import { DomainView } from "./DomainView";
import { Editor } from "./Editor";
import { allOf, findAt } from "./find";
import { usePolling } from "./live";
import { addressOf, EditingOff, TextPage } from "./Manage";
import { NewTool } from "./NewTool";
import { RunView } from "./RunView";
import { ServerView } from "./ServerView";
import { isNarrow, Sidebar } from "./Sidebar";
import { SignIn, tokenIn } from "./SignIn";
import { StartForm } from "./StartForm";
import { ToolView } from "./ToolView";

type Place =
  | { page: EditKind | "run"; name: string }
  | { page: "edit"; kind: EditKind; start: EditStart }
  | { page: "commit" | "new tool" | "ask" }
  | null;

const KINDS = "agent|text|workflow|tool|server|domain|router"; // What can be changed here
const [MADE, PAGE, KIND] = [`^#/new/(${KINDS})(?:/web)?$`, `^#/(${KINDS}|run|edit|copy|restore)/(.+)$`, `^(${KINDS})/(.+)$`].map((text) => new RegExp(text)) as [RegExp, RegExp, RegExp];

function readPlace(): Place {
  if (location.hash === "#/commit") return { page: "commit" };
  if (location.hash === "#/ask") return { page: "ask" };
  if (location.hash === "#/new/tool") return { page: "new tool" };
  const made = MADE.exec(location.hash);
  if (made) return { page: "edit", kind: made[1] as EditKind, start: { source: "new" } };
  const [, page, rest] = PAGE.exec(location.hash) ?? [];
  const [, kind, what] = KIND.exec(rest ?? "") ?? [];
  try {
    if (page === "edit" || page === "copy" || page === "restore") {
      if (!kind || !what) return null;
      const name = decodeURIComponent(what);
      return { page: "edit", kind: kind as EditKind, start:
        page === "restore" ? { source: "version", version: name } : { source: page === "edit" ? "file" : "copy", name } };
    }
    return page && rest ? { page: page as EditKind | "run", name: decodeURIComponent(rest) } : null;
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
  const [saved, setSaved] = useState(""); // The address of what was just saved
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
      setProject({ ...found, tools: found.tools ?? [], servers: found.servers ?? [], domains: found.domains ?? [], asking: found.asking ?? null });
      setRuns(listed.runs);
      setOffline("");
    } catch (error) {
      const problem = asApiError(error);
      if (problem.status === 401) signOut();
      else setOffline(problem.message);
    }
  }, [signOut]);
  usePolling(refresh, signedIn === true);

  useEffect(() => setSaved((now) => (now === location.hash ? now : "")), [place]);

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
    if (again.kind === "ask") {
      location.hash = "#/ask";
      setPlace({ page: "ask" });
      return;
    }
    location.hash = `#/${again.kind}/${encodeURIComponent(again.target)}`;
    setPlace({ page: again.kind, name: again.target });
  };
  const go = (address: string) => {
    location.hash = address;
    void refresh();
  };
  const started = (id: string) => {
    setDraft(null);
    go(`#/run/${id}`);
  };
  const deleted = (to = "#/") => go(to);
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
        {saved !== "" && isUncommitted(project, place) && (
          <p className="notice" role="status">Saved. It isn't committed yet. <a href="#/commit">See what to commit</a></p>
        )}
        {place?.page === "commit" && <CommitPage project={project} />}
        {place?.page === "new tool" && <NewTool />}
        {place === null && <Welcome project={project} />}
        {place?.page === "run" && (
          <RunView
            key={place.name} id={place.name} project={project}
            onRunAgain={runAgain} onChanged={refresh} onSignedOut={signOut}
          />
        )}
        {place?.page === "text" && <TextPage key={place.name} project={project} name={place.name} onDeleted={deleted} />}
        {place?.page === "tool" && <ToolView key={place.name} project={project} name={place.name} onDeleted={deleted} />}
        {place?.page === "server" && <ServerView key={place.name} project={project} name={place.name} onDeleted={deleted} />}
        {place?.page === "domain" && <DomainView key={place.name} project={project} name={place.name} onDeleted={deleted} />}
        {place?.page === "ask" && <Ask key={draft?.kind === "ask" ? "again" : "ask"} project={project} draft={draft?.kind === "ask" ? draft : null} onStarted={started} onDeleted={() => deleted("#/ask")} />}
        {place?.page === "edit" && (project.editing
          ? <section><h2>Editing is off</h2><EditingOff why={project.editing} /></section>
          : (
            <Editor
              key={location.hash} project={project} kind={place.kind} start={place.start}
              onSaved={(kind, name) => {
                go(addressOf(kind, name));
                setSaved(location.hash);
              }}
              onStarted={started}
            />
          ))}
        {(place?.page === "workflow" || place?.page === "agent") && (
          <StartForm
            key={`${place.page}/${place.name}`} project={project} kind={place.page} name={place.name}
            draft={draft?.kind === place.page && draft.target === place.name ? draft : null}
            onStarted={started} onDeleted={deleted}
          />
        )}
      </main>
    </div>
  );
}

/** Whether what a page shows has a version that Git doesn't have yet. */
function isUncommitted(project: Project, place: Place): boolean {
  const isWaiting = (git?: GitFile | null) => git?.state === "changed" || git?.state === "new";
  if (place?.page === "ask") return isWaiting(project.asking?.git);
  if (!place || !("name" in place) || place.page === "run" || place.page === "router") return false;
  const all = place.page === "text" ? project.texts : allOf(project, place.page);
  return isWaiting(findAt<{ name: string; file: string; git?: GitFile | null }>(all, place.name)?.git);
}

function Welcome({ project }: { project: Project }) {
  const first = project.workflows[0] ?? project.agents[0];
  return (
    <section className="welcome">
      <h2>{first ? "Choose what to run" : "Nothing to run yet"}</h2>
      <p>
        {first
          ? "Pick a workflow or an agent from the list, or open a past run to see what it did."
          : "Make an agent with “New agent”, then join agents together with “New workflow”. Files added to context/agents appear here too."}
      </p>
      {project.domains.length > 0 && (
        <>
          <p>Or send a message, and the right agent or workflow answers it.</p>
          <div className="buttons"><a className="button" href="#/ask">Ask something</a></div>
        </>
      )}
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
