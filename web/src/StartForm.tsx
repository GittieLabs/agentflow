import { useRef, useState, type FormEvent } from "react";
import { asApiError, call, type ApiError, type Draft, type Kind, type Member, type Project } from "./api";
import { ProblemList } from "./App";
import { Graph } from "./Graph";
import { findAt } from "./find";
import { FromFile } from "./GitState";
import { Actions, addressOf, SameName, UsedBy } from "./Manage";
import { Setup } from "./Setup";

interface Props {
  project: Project;
  kind: Kind;
  /** Its address. */
  name: string;
  /** What to start with, when running something again. */
  draft: Draft | null;
  onStarted: (id: string) => void;
  onDeleted: (to?: string) => void;
}

export function StartForm({ project, kind, name, draft, onStarted, onDeleted }: Props) {
  const [message, setMessage] = useState(draft?.message ?? "");
  const [values, setValues] = useState<Record<string, string>>(draft?.variables ?? {});
  const [problem, setProblem] = useState<ApiError | null>(null);
  const [starting, setStarting] = useState(false);
  const busy = useRef(false); // Changes at once, so a second press can't start another run

  const targets = (kind === "workflow" ? project.workflows : project.agents);
  const target = findAt(targets, name);
  if (!target) {
    return (
      <section>
        <h2>There is no {kind} called “{name}”</h2>
        <p>It may have been renamed or deleted, or its file may have a mistake in it.</p>
        <ProblemList problems={project.problems} />
      </section>
    );
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy.current) return;
    busy.current = true;
    setStarting(true);
    setProblem(null);
    const variables = Object.fromEntries(target.variables.map((key) => [key, values[key] ?? ""]));
    try {
      onStarted((await call<{ id: string }>("/api/runs", { kind, target: target.name, message, variables })).id);
    } catch (error) {
      setProblem(asApiError(error));
      // Not after starting: the form stays for a moment, and could be pressed again
      busy.current = false;
      setStarting(false);
    }
  };
  const blocked = target.problems.some((found) => found.severity === "error");
  const actions = (
    <Actions project={project} kind={kind} name={target.address} label={target.name} onDeleted={() => onDeleted()} />
  );
  // The other one is then found by its name
  const shared = <SameName project={project} kind={kind} target={target} onDeleted={() => onDeleted(addressOf(kind, target.name))} />;
  const isThis = (member: Member | null | undefined) => member?.kind === kind && member.name === target.name;
  const users = [
    ...(kind === "agent" ? project.workflows : []).filter(({ graph }) => graph.some(({ agent }) => agent === target.name))
      .map((workflow) => ({ kind: "workflow" as const, name: workflow.name })),
    ...project.domains.filter(({ members, otherwise }) => members.some(isThis) || isThis(otherwise)).map(({ address }) => ({ kind: "domain" as const, name: address })),
    ...(isThis(project.asking?.otherwise) ? [{ kind: "router" as const, name: "router" }] : []),
  ];
  if (!target.graph.length) {
    return (
      <section>
        <h2>{target.name}</h2>
        {shared}
        <p className="notice bad">This can't be used until its file is corrected. This page updates by itself.</p>
        <ProblemList problems={target.problems} />
        <FromFile file={target.file} git={target.git} />
        {actions}
      </section>
    );
  }
  return (
    <section>
      <h2>{target.name}</h2>
      {target.description && <p>{target.description}</p>}
      {shared}
      {target.graph.length > 1 && <Graph steps={target.graph} />}
      <form className="start" onSubmit={submit}>
        <div>
          <label htmlFor="message">Message</label>
          <textarea id="message" rows={5} required value={message} onChange={(e) => setMessage(e.target.value)} />
        </div>
        {target.variables.map((key) => (
          <div key={key}>
            <label htmlFor={`value-${key}`}>{key}</label>
            <input
              id={`value-${key}`} required value={values[key] ?? ""} autoComplete="off"
              onChange={(e) => setValues({ ...values, [key]: e.target.value })}
            />
          </div>
        ))}
        {problem && (
          <div role="alert" className="notice bad">
            <p>{problem.message}</p>
            <ProblemList problems={problem.problems} />
          </div>
        )}
        {blocked
          ? <p className="notice bad">Correct the errors below to run this. This page updates by itself.</p>
          : <button className="primary" disabled={starting}>Run</button>}
      </form>
      <ProblemList problems={target.problems} />
      {actions}
      {users.length > 0 && <section className="used-by"><h3>Used by</h3><UsedBy uses={users} /></section>}
      <Setup project={project} kind={kind} name={target.address} git={target.git} />
    </section>
  );
}
