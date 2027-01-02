/** A tool: what it needs, what it calls, and who uses it. */
import { useCallback, useState, type ReactNode } from "react";
import { asApiError, call, type KeyRow, type Project, type ToolInput, type ToolPage, type ToolTarget } from "./api";
import { ProblemList } from "./App";
import { findAt } from "./find";
import { FromFile } from "./GitState";
import { usePolling } from "./live";
import { Actions, addressOf, SameName, UsedBy } from "./Manage";
import { inShort } from "./Returns";
import { inWords } from "./steps";
import { TryTool } from "./TryTool";

const KIND = { web: "Web service", python: "Python function", project: "Added by project.py", server: "From a server" };
const IN_A_FILE = ["web", "server"]; // Kinds that can be changed here
const PLACE = { query: "After the ?", header: "As a header", body: "In the message sent" };

interface Props {
  project: Project;
  /** Its address. */
  name: string;
  onDeleted: (to?: string) => void;
}

export function ToolView({ project, name, onDeleted }: Props) {
  const [page, setPage] = useState<ToolPage | null>(null);
  const [problem, setProblem] = useState("");
  const refresh = useCallback(async () => {
    try {
      setPage(await call<ToolPage>(`/api/config/tool/${encodeURIComponent(name)}`));
      setProblem("");
    } catch (error) {
      setProblem(asApiError(error).message); // Only shown if there is nothing better to show
    }
  }, [name]);
  usePolling(refresh, true);

  const target = findAt(project.tools, name);
  if (!target) {
    return (
      <section>
        <h2>There is no tool called “{name}”</h2>
        <p>It may have been renamed or deleted.</p>
        <ProblemList problems={project.problems} />
      </section>
    );
  }
  const isHere = IN_A_FILE.includes(target.kind);
  const broken = target.problems.some(({ severity }) => severity === "error");
  return (
    <section>
      <header className="tool-title">
        <h2>{target.label}</h2>
        <p><code>{target.name}</code> <span className="state">{page?.server ? <>From <a href={addressOf("server", page.server.address)}>{page.server.label}</a></> : KIND[target.kind]}</span></p>
      </header>
      {target.description && <p className="asked">{target.description}</p>}
      <SameName project={project} kind="tool" target={target} fixed={!isHere} onDeleted={() => onDeleted(addressOf("tool", target.name))} />
      {broken && <p className="notice bad">This can't be used until its file is corrected. This page updates by itself.</p>}
      <ProblemList problems={target.problems} />
      {!broken && (
        <p>{target.asks ? "Asks before each use." : "Runs without asking, unless an agent asks for approval."}</p>
      )}
      {isHere && (
        <Actions copies={target.kind === "web"} project={project} kind="tool" name={target.address} label={target.label} onDeleted={() => onDeleted()} />
      )}
      {page && !broken && (!isHere || page.calls) && (
        <TryTool
          inputs={page.inputs ?? []} service={page.service} what={{ name: target.address }}
          changes={!page.server && page.calls !== null && !page.calls.startsWith("GET ")} real={page.server ? page.calls : null}
        />
      )}
      <section className="used-by">
        <h3>Used by</h3>
        {target.used_by.length ? <UsedBy uses={target.used_by.map((agent) => ({ kind: "agent", name: agent }))} />
          : <p className="quiet">Nothing uses this yet. To use it, edit an agent.</p>}
      </section>
      <section className="setup" aria-labelledby="setup">
        <header>
          <h3 id="setup">How it's set up</h3>
          <Origin target={target} />
        </header>
        {page ? (!isHere || page.calls) && <Parts page={page} /> : problem && <p className="notice">How this is set up can't be shown. {problem}</p>}
      </section>
    </section>
  );
}

function Origin({ target: { kind, file, git } }: { target: ToolTarget }) {
  if (IN_A_FILE.includes(kind)) return <FromFile file={file} git={git} />;
  if (kind === "project") return <p>It is added by project.py, so its file isn't known.</p>;
  return <p>To change it, edit <code>{file}</code>.</p>;
}

const Part = ({ title, children }: { title: string; children: ReactNode }) => <div><h4>{title}</h4>{children}</div>;

function Parts({ page }: { page: ToolPage }) {
  const { inputs, calls, always, keys, gives_back } = page;
  return (
    <>
      <Part title="What it needs">
        {!inputs?.length ? <p>{inputs ? "Nothing." : "It doesn't say."}</p> : (
          <ul aria-label="What it needs">{inputs.map((input) => <Needed key={input.name} input={input} />)}</ul>
        )}
      </Part>
      {calls && <Part title={page.server ? "Uses" : "Calls"}><p><code>{calls}</code></p></Part>}
      {always.length > 0 && (
        <Part title="Always sends">
          <ul aria-label="Always sends">
            {always.map(({ place, name, value }) => (
              <li key={`${place}/${name}`}><strong>{name}</strong> {value} <p className="quiet">{PLACE[place]}</p></li>
            ))}
          </ul>
        </Part>
      )}
      {keys.length > 0 && (
        <Part title="Sends keys">
          <KeyRows label="Sends keys" keys={keys} />
        </Part>
      )}
      {calls && (
        <Part title="Gives back">
          {!gives_back ? <p>The whole answer.</p> : (
            <ul aria-label="Gives back">
              {gives_back.map(({ name, from, each }, index) => (
                <li key={index}>
                  {name && <><strong>{name}</strong>, from </>}<code>{from}</code>
                  {each && <p className="quiet">Each item has: {each.map((part) => part.name).join(", ")}</p>}
                </li>
              ))}
            </ul>
          )}
        </Part>
      )}
    </>
  );
}

/** Keys by their variables, and whether each is set. */
export function KeyRows({ label, keys }: { label: string; keys: KeyRow[] }) {
  const goes = ({ place, name }: KeyRow) => (place === "header" ? `as the header ${name}` : place === "query" ? `after the ?, as ${name}` : "given to the program");
  return (
    <ul aria-label={label}>
      {keys.map((key, index) => (
        <li key={index}>
          <code>{key.variable}</code>, {goes(key)}
          <p className={key.problem ? "mistake" : "quiet"}>{key.problem ?? "It is set."}</p>
        </li>
      ))}
    </ul>
  );
}

export function Needed({ input }: { input: ToolInput }) {
  const { name, about, choices, to, sent_as } = input;
  const goes = to === "address" ? "Goes in the address" : to === "query" ? "Goes after the ?" : to === "body" ? "Goes in the message sent" : null;
  return (
    <li>
      <strong>{name}</strong> {inShort(input)}
      {about && <p className="lines">{about}</p>}
      {choices.length > 0 && <p className="quiet">{choices.join(", ")}</p>}
      {input.each && <p className="quiet">Each item has: {inWords(input.each.map((part) => `${part.name} (${inShort(part)})`))}</p>}
      {goes && <p className="quiet">{goes}{sent_as && sent_as !== name && `, as ${sent_as}`}</p>}
    </li>
  );
}
