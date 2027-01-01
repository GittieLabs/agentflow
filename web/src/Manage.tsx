/** Copying, deleting and restoring agents, shared text and workflows. */
import { useCallback, useEffect, useState } from "react";
import { asApiError, call, type Editable, type EditKind, type Project, type Use, type Version } from "./api";
import { hasUnsaved } from "./edit";
import { usePolling } from "./live";
import { Markdown } from "./Markdown";

export const addressOf = (page: string, name: string) => `#/${page}/${encodeURIComponent(name)}`;
const BEFORE = { edited: "Before an edit", renamed: "Before a rename", deleted: "Before it was deleted" };
const when = (time: string) => new Date(time).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });

/** Why nothing can be changed, and what to do about it. */
export function EditingOff({ why }: { why: NonNullable<Project["editing"]> }) {
  if (why === "read-only") return <p className="quiet">Editing is turned off on this server.</p>;
  if (why === "no permission") {
    return <p className="quiet">To edit this here, give AgentFlow permission to write to the project's config folder.</p>;
  }
  return (
    <div className="notice">
      <p>To edit this here, add this line under <code>volumes</code> in compose.yaml, then run <code>docker compose up</code> again:</p>
      <pre>      - ./context:/project/context</pre>
      <p>Tools can then change config files too. If your config folder has another name, use that.</p>
    </div>
  );
}

interface Props {
  project: Project;
  kind: EditKind;
  name: string;
  label: string;
  editable?: boolean;
  onDeleted: () => void;
}

export function Actions({ project, kind, name, label, editable = true, onDeleted }: Props) {
  const [shown, setShown] = useState<"delete" | "versions" | null>(null);
  if (project.editing) return <EditingOff why={project.editing} />;
  const edit = addressOf(`edit/${kind}`, name);
  const unsaved = hasUnsaved(edit);
  return (
    <div className="actions">
      {unsaved && <p className="notice">You have unsaved changes to this.</p>}
      <div className="buttons">
        {editable
          ? <a className="button primary" href={edit}>{unsaved ? "Continue editing" : "Edit"}</a>
          : <p className="quiet">This chooses other files, so it has to be edited by hand.</p>}
        {editable && <a className="button" href={addressOf(`copy/${kind}`, name)}>Copy</a>}
        <button aria-expanded={shown === "versions"} onClick={() => setShown(shown === "versions" ? null : "versions")}>Earlier versions</button>
        <button aria-expanded={shown === "delete"} onClick={() => setShown(shown === "delete" ? null : "delete")}>Delete</button>
      </div>
      {shown === "versions" && <Versions kind={kind} name={name} />}
      {shown === "delete" && <Delete kind={kind} name={name} label={label} onDeleted={onDeleted} />}
    </div>
  );
}

function Delete({ kind, name, label, onDeleted }: { kind: EditKind; name: string; label: string; onDeleted: () => void }) {
  const [opened, setOpened] = useState<Editable | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    call<Editable>("/api/edit/open", { kind, start: { source: "file", name } })
      .then(setOpened, (error) => setProblem(asApiError(error).message));
  }, [kind, name]);
  const confirm = async () => {
    setBusy(true);
    setProblem("");
    try {
      await call("/api/edit/delete", { kind, name, hash: opened!.hash });
      onDeleted();
    } catch (error) {
      setProblem(asApiError(error).message);
      setBusy(false);
    }
  };
  return (
    <section className="notice" aria-label={`Delete ${label}`}>
      {opened && opened.used_by.length > 0 && (
        <><p>This can't be deleted, because it is used by:</p><UsedBy uses={opened.used_by} /></>
      )}
      {opened && !opened.used_by.length && (
        <>
          <p>Delete “{label}”? You can restore it later, from the list of what was deleted.</p>
          <button className="danger" disabled={busy} onClick={confirm}>Delete {label}</button>
        </>
      )}
      {problem && <p role="alert">{problem}</p>}
    </section>
  );
}

export function UsedBy({ uses }: { uses: Pick<Use, "kind" | "name">[] }) {
  return (
    <ul aria-label="Used by">
      {uses.map(({ kind, name }) => <li key={`${kind}/${name}`}><a href={addressOf(kind, name)}>{name}</a></li>)}
    </ul>
  );
}

/** Earlier versions of something, to restore. */
export function Versions({ kind, name }: { kind: EditKind; name: string }) {
  const [versions, setVersions] = useState<Version[] | null>(null);
  const [problem, setProblem] = useState("");
  useEffect(() => {
    call<{ versions: Version[] }>("/api/edit/versions", { kind, name })
      .then((found) => setVersions(found.versions), (error) => setProblem(asApiError(error).message));
  }, [kind, name]);
  return (
    <section className="versions" aria-label="Earlier versions">
      {problem && <p role="alert">{problem}</p>}
      {versions?.length === 0 && <p className="quiet">There are none yet. One is kept each time this is saved here.</p>}
      <ul>
        {versions?.map(({ id, saved_at, why }) => (
          <li key={id}>
            <span>{BEFORE[why]}, <time dateTime={saved_at}>{when(saved_at)}</time></span>
            <a href={addressOf(`restore/${kind}`, id)} aria-label={`Restore the version from ${when(saved_at)}`}>Restore</a>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** A shared text, and what uses it. */
export function TextPage({ project, name, onDeleted }: { project: Project; name: string; onDeleted: () => void }) {
  const [opened, setOpened] = useState<Editable | null>(null);
  const [problem, setProblem] = useState("");
  const refresh = useCallback(async () => {
    try {
      setOpened(await call<Editable>("/api/edit/open", { kind: "text", start: { source: "file", name } }));
      setProblem("");
    } catch (error) {
      setProblem(asApiError(error).message);
    }
  }, [name]);
  usePolling(refresh, true);
  const text = project.texts.find((each) => each.name === name);
  if (!text) {
    return <section><h2>There is no shared text called “{name}”</h2><p>It may have been renamed or deleted.</p></section>;
  }
  const body = String(opened?.values.body ?? opened?.unreadable ?? "");
  return (
    <section>
      <h2>{text.label}</h2>
      <Actions
        project={project} kind="text" name={name} label={text.label} editable={text.editable} onDeleted={onDeleted}
      />
      {!opened && <p>{problem || "Loading…"}</p>}
      {opened && (
        <>
          <section className="used-by">
            <h3>Used by</h3>
            {opened.used_by.length ? <UsedBy uses={opened.used_by} /> : <p className="quiet">Nothing uses this yet. To use it, edit an agent.</p>}
          </section>
          <section aria-label="Text" className="answer">
            {body.trim() ? <Markdown text={body} original /> : <p className="quiet">There is no text yet.</p>}
          </section>
        </>
      )}
    </section>
  );
}
