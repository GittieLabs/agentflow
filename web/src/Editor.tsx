import { useEffect, useState } from "react";
import { asApiError, call, type Choices, type EditKind, type EditStart, type Problem, type Project } from "./api";
import { AgentFields, Body, OtherSettings } from "./AgentFields";
import { ProblemList } from "./App";
import { DomainFields } from "./DomainFields";
import { keptAt, useEdit, type Editing } from "./edit";
import { fieldId, mistakesIn, TextField } from "./Field";
import { allOf, findAt } from "./find";
import { ROUTER_LABEL, Versions } from "./Manage";
import { Review } from "./Review";
import { ServerFields } from "./ServerFields";
import { ToolFields } from "./ToolFields";
import { isFromServer, TryEdit } from "./TryTool";
import { WorkflowFields } from "./WorkflowFields";

interface Props {
  project: Project;
  kind: EditKind;
  start: EditStart;
  onSaved: (kind: EditKind, name: string) => void;
  onStarted: (id: string) => void;
}

const WORDS = { agent: "agent", text: "shared text", workflow: "workflow", tool: "tool", server: "server", domain: "domain", router: ROUTER_LABEL };
const FIELDS = {
  agent: ["name", "description", "body", "returns", "provider", "model", "tools", "require_approval", "context_files",
    "max_tokens", "max_tool_rounds", "max_total_tokens", "max_seconds"],
  text: ["name", "body"],
  workflow: ["name", "description", "steps", "nodes"],
  tool: ["label", "name", "body", "method", "address", "inputs", "always", "keys", "take", "approval", "seconds", "send", "server", "tool", "schema"],
  server: ["label", "name", "address", "keys", "tools", "body"],
  domain: ["name", "description", "members", "context_files", "rules", "fallback", "router_model", "body"],
  router: ["rules", "fallback", "ask_a_model", "router_model", "body"],
};
const NEEDS_CHOICES: EditKind[] = ["agent", "workflow", "domain", "router"];

/** A form for anything that has a file. */
export function Editor({ project, kind, start, onSaved, onStarted }: Props) {
  const [at] = useState(() => (start.source === "file" ? keptAt(project, kind, start.name) : location.hash));
  const editing = useEdit(kind, start, at);
  const [choices, setChoices] = useState<Choices | null>(null);
  const [failed, setFailed] = useState("");
  const { opened, problem, conflict, preview } = editing;
  useEffect(() => {
    if (NEEDS_CHOICES.includes(kind)) {
      call<Choices>("/api/edit/choices").then(setChoices, (error) => setFailed(asApiError(error).message));
    }
  }, [kind]);

  const shared = start.source === "file" && !!opened?.same_name.length;
  const ready = opened !== null && (!NEEDS_CHOICES.includes(kind) || choices !== null);
  useEffect(() => {
    if (!shared || !ready) return; // Its name is what has to change
    const name = document.getElementById(fieldId("name"));
    if (!(name instanceof HTMLInputElement)) return;
    name.focus();
    name.select();
  }, [shared, ready]);

  const called = (address: string) => {
    if (kind === "text") return project.texts.find(({ name }) => name === address)?.label ?? address;
    if (kind === "router") return ROUTER_LABEL;
    const found = findAt<{ name: string; label?: string; file: string }>(allOf(project, kind), address);
    return found?.label ?? found?.name ?? address;
  };
  const title = kind === "router" && start.source !== "version" ? ROUTER_LABEL : start.source === "new" ? `New ${WORDS[kind]}`
    : start.source === "copy" ? `Copy of ${called(start.name)}`
      : start.source === "file" ? `Edit ${called(start.name)}` : `Restore ${kind === "router" ? `“${ROUTER_LABEL}”` : opened?.values.name ?? ""}`;
  if (!ready) {
    const wrong = problem?.message || failed;
    return <section><h2>{title}</h2><p role={wrong ? "alert" : undefined}>{wrong || "Loading…"}</p></section>;
  }
  const review = (
    <Review
      editing={editing} whole={start.source === "version"}
      noTry={(kind === "domain" || kind === "router") && preview && !preview.blocked && !preview.asks
        ? kind === "router" && !project.domains.length ? "There are no domains yet, so there's nowhere for a message to go."
          : "This can't be tried until mistakes in other files are corrected."
        : kind === "text" && preview?.tries.length === 0 ? "No agent uses this yet, so there's nothing to try it with." : ""}
      // Without a new name, it is still where it was
      onSaved={(name) => onSaved(kind, start.source === "file" && name === opened.name ? start.name : name)} onStarted={onStarted}
    />
  );
  if (opened.unreadable !== null) {
    const earlier = start.source === "version";
    return (
      <section className="editor">
        <h2>{title}</h2>
        <p className="notice bad">
          The form can't show this file. {earlier ? "You can still restore it exactly as it was."
            : "Restore an earlier version, or correct the file by hand."}
        </p>
        <ProblemList problems={opened.problems} />
        {start.source === "file" && <Versions kind={kind} name={start.name} />}
        {opened.file && <h3>{opened.file}</h3>}
        <pre className="notice">{opened.unreadable}</pre>
        {earlier && problem && <p className="notice bad" role="alert">{problem.message}</p>}
        {earlier && review}
      </section>
    );
  }
  return (
    <section className="editor">
      <h2>{title}</h2>
      {start.source === "version" && <p>Nothing changes until you save this.</p>}
      {conflict && (
        <div className="notice bad" role="alert">
          <p>Someone else has changed this file since you started. Nothing of theirs or yours is lost yet.</p>
          <div className="buttons">
            <button onClick={editing.reapply}>Apply my changes to the new version</button>
            <button onClick={editing.discard}>Discard my changes</button>
          </div>
        </div>
      )}
      {editing.notes.length > 0 && !conflict && (
        <div className="notice" role="status">
          <p>Your changes are now on the new version. Check these before you save:</p>
          <ul>{editing.notes.map((note) => <li key={note}>{note}</li>)}</ul>
        </div>
      )}
      <form onSubmit={(event) => event.preventDefault()}>
        {kind === "agent" && <AgentFields editing={editing} choices={choices!} />}
        {kind === "tool" && <ToolFields editing={editing} isNew={start.source === "new"} />}
        {kind === "server" && <ServerFields editing={editing} isNew={start.source === "new"} />}
        {kind === "text" && <TextFields editing={editing} />}
        {(kind === "domain" || kind === "router") && <DomainFields editing={editing} choices={choices!} project={project} />}
        {kind === "workflow" && <WorkflowFields editing={editing} choices={choices!} agents={project.agents} />}
        {(kind === "tool" || kind === "server") && !isFromServer(editing) && <OtherSettings values={opened.others} />}
      </form>
      {problem && <div className="notice bad" role="alert"><p>{problem.message}</p><ProblemList problems={problem.problems} /></div>}
      <ProblemList problems={elsewhere(editing)} />
      {kind === "tool" && start.source !== "version" && <TryEdit editing={editing} />}
      {review}
    </section>
  );
}

/** Problems that aren't shown beside a field. */
function elsewhere(editing: Editing): Problem[] {
  const shown = new Set(FIELDS[editing.kind].flatMap((field) => mistakesIn(editing, field)));
  return (editing.preview?.problems ?? editing.opened!.problems).filter((problem) => !shown.has(problem));
}

function TextFields({ editing }: { editing: Editing }) {
  return (
    <>
      <TextField editing={editing} field="name" label="Name" hint="Without spaces. It is also the file's name." />
      <Body editing={editing} label="Text" hint="Added to the instructions of every agent that uses it." />
    </>
  );
}
