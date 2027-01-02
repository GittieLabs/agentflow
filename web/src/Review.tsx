import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { asApiError, call, type ApiError, type Preview } from "./api";
import { ProblemList } from "./App";
import type { Editing } from "./edit";
import { WhereForm } from "./Where";

interface Props {
  editing: Editing;
  /** Whether it starts as a change, as an earlier version does. */
  whole: boolean;
  /** Why it can't be tried. */
  noTry: ReactNode;
  onSaved: (name: string) => void;
  onStarted: (id: string) => void;
}

/** What can be done with an edit: try it, save it or discard it. */
export function Review({ editing, whole, noTry, onSaved, onStarted }: Props) {
  const { preview, checked, dirty, conflict } = editing;
  const [panel, setPanel] = useState<"try" | "save" | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    heading.current?.scrollIntoView({ block: "start" }); // Otherwise the bar below would cover the rest
  }, [panel]);

  const now = JSON.stringify(editing.edit);
  useEffect(() => setPanel((shown) => (shown === "save" ? null : shown)), [now, conflict]); // Look again before saving

  const isWhere = editing.kind === "domain" || editing.kind === "router";
  const tryIt = isWhere ? "See where it goes" : "Try it";
  const ready = checked && preview !== null && !preview.blocked;
  const nothing = preview !== null && checked && !preview.files.length && !preview.blocked;
  const status = conflict ? "Someone else has changed this file."
    : !dirty && !whole ? "No changes yet."
      : !checked ? "Checking…"
        : preview?.blocked ? "Correct the mistakes above before saving."
          : nothing ? "This is the same as the file." : "Not saved yet.";
  const save = async () => {
    const name = await editing.save();
    if (name !== null) onSaved(name);
  };
  return (
    <div className="review">
      {panel === "save" && preview && ready && !nothing && (
        <section aria-labelledby="will-change">
          <h3 id="will-change" tabIndex={-1} ref={heading}>What will change</h3>
          {preview.files.map((file) => <FileLines key={file.file} {...file} />)}
          {!!preview.says?.length && (
            <ul className="notice says" aria-label="Before you save">{preview.says.map((each) => <li key={each}>{each}</li>)}</ul>
          )}
          <button className="primary" onClick={save}>Save</button>
        </section>
      )}
      {panel === "try" && preview && ready && (
        <section aria-labelledby="try">
          <h3 id="try" tabIndex={-1} ref={heading}>{tryIt}</h3>
          {isWhere ? <WhereForm edit={editing.edit} /> : <TryForm editing={editing} tries={preview.tries} onStarted={onStarted} />}
        </section>
      )}
      <div className="bar">
        <p role="status">{status}</p>
        {noTry && <p className="quiet">{noTry}</p>}
        <div className="buttons">
          {editing.kind !== "tool" && editing.kind !== "server" && <button disabled={!ready || !(isWhere ? preview?.asks : preview?.tries.length)} aria-expanded={panel === "try"} onClick={() => setPanel(panel === "try" ? null : "try")}>
            {tryIt}
          </button>}
          <button
            className="primary" disabled={!ready || nothing} aria-expanded={panel === "save"}
            onClick={() => setPanel(panel === "save" ? null : "save")}
          >
            Review and save
          </button>
          {dirty && <button className="plain" onClick={() => { setPanel(null); void editing.discard(); }}>Discard changes</button>}
        </div>
      </div>
    </div>
  );
}

function FileLines({ file, was, lines }: Preview["files"][number]) {
  return (
    <figure>
      <figcaption>{was ? <><code>{was}</code> becomes <code>{file}</code></> : <code>{file}</code>}</figcaption>
      {lines.length > 0 && (
        <pre className="lines-changed">
          {lines.map(([kind, text], index) => {
            const line = <span>{text || " "}</span>;
            return kind === "added" ? <ins key={index}>{line}</ins>
              : kind === "removed" ? <del key={index}>{line}</del>
                : <div key={index}>{kind === "gap" ? <span>⋯</span> : line}</div>;
          })}
        </pre>
      )}
    </figure>
  );
}

function TryForm({ editing, tries, onStarted }: { editing: Editing; tries: Preview["tries"]; onStarted: Props["onStarted"] }) {
  const [agent, setAgent] = useState("");
  const [message, setMessage] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [problem, setProblem] = useState<ApiError | null>(null);
  const busy = useRef(false);
  const target = tries.find(({ name }) => name === agent) ?? tries[0];
  if (!target) return null;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy.current) return;
    busy.current = true;
    setProblem(null);
    const variables = Object.fromEntries(target.variables.map((key) => [key, values[key] ?? ""]));
    try {
      const { id } = await call<{ id: string }>(
        "/api/runs", { kind: editing.kind === "workflow" ? "workflow" : "agent", target: target.name, message, variables, edit: editing.edit });
      onStarted(id);
    } catch (error) {
      setProblem(asApiError(error));
      busy.current = false;
    }
  };
  return (
    <form className="start" onSubmit={submit}>
      <p>This runs your changes without saving them. <strong>Tools run for real</strong>, so a tool that sends or changes something will do it.</p>
      {tries.length > 1 && (
        <div>
          <label htmlFor="try-agent">Agent</label>
          <select id="try-agent" value={target.name} onChange={(e) => setAgent(e.target.value)}>
            {tries.map(({ name }) => <option key={name}>{name}</option>)}
          </select>
        </div>
      )}
      <div>
        <label htmlFor="try-message">Message</label>
        <textarea id="try-message" rows={3} required value={message} onChange={(e) => setMessage(e.target.value)} />
      </div>
      {target.variables.map((key) => (
        <div key={key}>
          <label htmlFor={`try-${key}`}>{key}</label>
          <input
            id={`try-${key}`} required autoComplete="off" value={values[key] ?? ""}
            onChange={(e) => setValues({ ...values, [key]: e.target.value })}
          />
        </div>
      ))}
      {problem && <div role="alert" className="notice bad"><p>{problem.message}</p><ProblemList problems={problem.problems} /></div>}
      <button className="primary">Run without saving</button>
    </form>
  );
}
