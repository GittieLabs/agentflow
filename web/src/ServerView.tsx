/** An MCP server: where it is, its keys, and the tools that were chosen from it. */
import { useCallback, useState } from "react";
import { asApiError, call, type Looked, type Project, type SeenTool, type ServerPage } from "./api";
import { ProblemList } from "./App";
import { Changed, LookButton } from "./ChooseTools";
import { acceptInEdit } from "./edit";
import { findAt, usedBy } from "./find";
import { FromFile } from "./GitState";
import { usePolling } from "./live";
import { useLook } from "./look";
import { Actions, addressOf, EditingOff, SameName } from "./Manage";
import { inWords } from "./steps";
import { KeyRows } from "./ToolView";

interface Props {
  project: Project;
  /** Its address. */
  name: string;
  onDeleted: (to?: string) => void;
}

export function ServerView({ project, name, onDeleted }: Props) {
  const [page, setPage] = useState<ServerPage | null>(null);
  const [problem, setProblem] = useState("");
  const refresh = useCallback(async () => {
    try {
      setPage(await call<ServerPage>(`/api/config/server/${encodeURIComponent(name)}`));
      setProblem("");
    } catch (error) {
      setProblem(asApiError(error).message); // Only shown if there is nothing better to show
    }
  }, [name]);
  usePolling(refresh, true);

  const target = findAt(project.servers, name);
  const keys = page?.keys ?? [];
  const of = JSON.stringify([target?.place ?? "", keys.map(({ variable, place, name: called }) => [variable, place, called])]);
  const looking = useLook({ name }, of);
  if (!target) {
    return (
      <section>
        <h2>There is no server called “{name}”</h2>
        <p>It may have been renamed or deleted.</p>
        <ProblemList problems={project.problems} />
      </section>
    );
  }
  const isProgram = target.kind === "program";
  const broken = !target.place;
  const found = !looking.busy && looking.looked && !looking.looked.found.problem && !looking.problem ? looking.looked.found : null;
  return (
    <section>
      <header className="tool-title">
        <h2>{target.label}</h2>
        <p><code>{target.name}</code> <span className="state">{isProgram ? "MCP server, a program" : "MCP server"}</span></p>
      </header>
      <SameName project={project} kind="server" target={target} fixed={isProgram} onDeleted={() => onDeleted(addressOf("server", target.name))} />
      {page?.install && <Install line={page.install} />}
      <ProblemList problems={target.problems} />
      {!isProgram ? <Actions project={project} kind="server" name={target.address} label={target.label} onDeleted={() => onDeleted()} />
        : project.editing ? <EditingOff why={project.editing} />
          : <div className="buttons"><a className="button primary" href={addressOf("edit/server", target.address)}>Choose its tools</a></div>}
      <section className="setup" aria-labelledby="chosen">
        <h3 id="chosen">Its tools</h3>
        {page && !page.tools.length && <p className="quiet">None are chosen yet.</p>}
        {!!page?.tools.length && (
          <ul aria-label="Its tools">
            {page.tools.map((tool) => (
              <li key={tool.address}>
                <a href={addressOf("tool", tool.address)}>{tool.label}</a> <code>{tool.name}</code>
                <p className="quiet">{usedBy(tool.used_by)}. {tool.asks ? "Asks before each use." : "Runs without asking, unless an agent asks for approval."}</p>
              </li>
            ))}
          </ul>
        )}
        {!broken && <LookButton looking={looking} of={of} hasKey={keys.length > 0} first={target.tools.length ? "Look again" : "Look at its tools"} />}
        {found && <Found found={found} project={project} address={target.address} hasTools={target.tools.length > 0} />}
      </section>
      <section className="setup" aria-labelledby="setup">
        <header>
          <h3 id="setup">How it's set up</h3>
          {isProgram ? <p>This is set in {target.file}. Only someone who can edit that file can change it.</p> : <FromFile file={target.file} git={target.git} />}
        </header>
        {!broken && <div><h4>{isProgram ? "Command" : "Address"}</h4><p><code>{target.place}</code></p></div>}
        {keys.length > 0 && <div><h4>Keys</h4><KeyRows label="Keys" keys={keys} /></div>}
        {page?.notes && <div><h4>Notes</h4><p className="lines">{page.notes}</p></div>}
        {!page && problem && <p className="notice">How this is set up can't be shown. {problem}</p>}
      </section>
    </section>
  );
}

function Install({ line }: { line: string }) {
  const here = line.startsWith("pip ");
  return (
    <section className="notice" aria-label="What to install">
      <p>{here ? "AgentFlow needs one more package to use servers. Run this, then start AgentFlow again:"
        : <>AgentFlow needs one more package to use servers. Make this line in your Dockerfile say this, then run <code>docker compose up --build</code>:</>}</p>
      <pre tabIndex={0}>{line}</pre>
    </section>
  );
}

// ── What was found ───────────────────────────────────────────────────────────

function Found({ found: { tools, gone }, project, address, hasTools }: { found: Looked; project: Project; address: string; hasTools: boolean }) {
  const [problem, setProblem] = useState("");
  const edit = addressOf("edit/server", address);
  const changed = tools.filter(({ state }) => state === "changed");
  const count = (wanted: SeenTool["state"]) => tools.filter(({ state }) => state === wanted).length;
  const is = (number: number) => `${number} ${number === 1 ? "is" : "are"}`;
  const [same, fresh, unusable] = [count("same"), count("new"), count("unusable")];
  const accept = async (seen: SeenTool) => {
    try {
      await acceptInEdit(project, address, seen);
      location.hash = edit;
    } catch (error) {
      setProblem(asApiError(error).message);
    }
  };
  return (
    <>
      <ul aria-label="What was found">
        {changed.length > 0 && <li>{changed.length} {changed.length === 1 ? "has" : "have"} changed.</li>}
        {gone.length > 0 && <li>{is(gone.length)} gone from the server: {inWords(gone)}.</li>}
        {same > 0 && <li>{is(same)} the same.</li>}
        {fresh > 0 && <li>{is(fresh)} {hasTools ? "new" : "there to choose"}. {!project.editing && <>To use {fresh === 1 ? "it" : "them"}, <a href={edit}>edit this server</a>.</>}</li>}
        {unusable > 0 && <li>{unusable} can't be used here.</li>}
      </ul>
      {problem && <p role="alert">{problem}</p>}
      {changed.map((seen) => (
        <section key={seen.tool} aria-labelledby={`changed-${seen.name}`}>
          <h4 id={`changed-${seen.name}`}>{findAt(project.tools, seen.name)?.label ?? seen.title}</h4>
          <Changed seen={seen}>
            {!project.editing && <button type="button" aria-label={`Accept this change to ${seen.title}`} onClick={() => void accept(seen)}>Accept this change</button>}
          </Changed>
        </section>
      ))}
    </>
  );
}
