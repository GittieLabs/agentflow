import { useRef, useState } from "react";
import type { FileUsed, Project } from "./api";
import { Commit, GitState } from "./GitState";
import { addressOf } from "./Manage";

/** Kept the same as the template's Dockerfile. */
export const DOCKER_LINE =
  "RUN apt-get update && apt-get install --yes --no-install-recommends git && rm -rf /var/lib/apt/lists/*";
const WHAT = { changed: "Changed", new: "New", deleted: "Deleted" };

/** The files that aren't committed yet, and the command that commits them. */
export function CommitPage({ project }: { project: Project }) {
  const { to_commit: found, git_missing } = project;
  const pages = new Map([
    ...project.texts.map((text) => [text.file, addressOf("text", text.name)] as const),
    ...project.agents.map((agent) => [agent.file, addressOf("agent", agent.address)] as const),
    ...project.tools.filter(({ kind }) => kind === "web" || kind === "server").map((tool) => [tool.file, addressOf("tool", tool.address)] as const),
    ...project.servers.filter(({ kind }) => kind === "address").map((server) => [server.file, addressOf("server", server.address)] as const),
    ...project.domains.map((domain) => [domain.file, addressOf("domain", domain.address)] as const),
    ...project.workflows.map((workflow) => [workflow.file, addressOf("workflow", workflow.address)] as const),
  ]);
  return (
    <section className="to-commit">
      <h2>What to commit</h2>
      {git_missing && <NoGit where={git_missing} />}
      {!git_missing && !found && <p>Git has nothing to say about this project. Either it isn't in a repository, or Git didn't answer.</p>}
      {found && !found.files.length && <p>Everything is committed.</p>}
      {found && found.files.length > 0 && (
        <>
          <p>These files decide how this project behaves, and Git doesn't have their latest versions yet.</p>
          <ul aria-label="Files">
            {found.files.map(([file, what]) => (
              <li key={file}>
                {pages.has(file) ? <a href={pages.get(file)}>{file}</a> : <span>{file}</span>}{" "}
                <span className="state">{WHAT[what]}</span>
              </li>
            ))}
          </ul>
          {found.merging
            ? <p className="notice">Finish the merge in Git first. After that, this page shows how to commit what is left.</p>
            : <Commands text={found.commands.join("\n")} />}
        </>
      )}
    </section>
  );
}

function Commands({ text }: { text: string }) {
  const shown = useRef<HTMLPreElement>(null);
  const [done, setDone] = useState("");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setDone("Copied");
    } catch {
      getSelection()?.selectAllChildren(shown.current!); // Only some addresses may use the clipboard
      setDone("It's selected. Press Ctrl-C, or ⌘C on a Mac, to copy it.");
    }
  };
  return (
    <section aria-labelledby="commands">
      <h3 id="commands">To commit them</h3>
      <p>Run this in a terminal, in the project's folder. Change the message if you like. Nothing else is committed with them.</p>
      <pre className="notice" ref={shown} tabIndex={0}>{text}</pre>
      <div className="buttons">
        <button className="primary" onClick={copy}>Copy</button>
        <p role="status">{done}</p>
      </div>
    </section>
  );
}

function NoGit({ where }: { where: NonNullable<Project["git_missing"]> }) {
  if (where === "here") {
    return <p>Git isn't installed on this computer, so it can't say what isn't committed. Install it, then start AgentFlow again.</p>;
  }
  return (
    <>
      <p>
        Git isn't installed in the container, so it can't say what isn't committed. Add this line to your Dockerfile,
        above <code>COPY requirements.txt</code>, then run <code>docker compose up --build</code>:
      </p>
      <pre className="notice" tabIndex={0}>{DOCKER_LINE}</pre>
    </>
  );
}

/** Which version of each file a run used. */
export function VersionsUsed({ files }: { files: FileUsed[] }) {
  return (
    <details className="versions-used">
      <summary><h3>Versions used</h3></summary>
      <ul>
        {files.map((each) => <li key={each.file}><code>{each.file}</code> {each.maybe && "Could use. "}<Version {...each} /></li>)}
      </ul>
    </details>
  );
}

function Version({ state, commit, committed_at }: FileUsed) {
  if (!state) return null;
  if (state === "unsaved") return "Not saved.";
  if (state === "new") return "Wasn't in Git.";
  if (state === "ignored") return "Git ignored this file.";
  if (state === "changed" && commit) {
    return <>Changed since <Commit commit={commit} committed_at={committed_at} />, so that commit isn't exactly what ran.</>;
  }
  return <GitState git={{ state, commit, committed_at }} />;
}
