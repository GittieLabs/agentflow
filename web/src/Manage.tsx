/** Copying, deleting and restoring everything that has a file. */
import { Fragment, useCallback, useEffect, useState } from "react";
import { asApiError, call, type ChosenTool, type Editable, type EditKind, type Project, type Target, type Use, type Version } from "./api";
import { hasUnsaved, keptAt } from "./edit";
import { FromFile } from "./GitState";
import { usePolling } from "./live";
import { Markdown } from "./Markdown";
import { inWords } from "./steps";

/** Where something is. What says where messages go is part of asking. */
export const addressOf = (page: string, name: string) => (page === "router" ? "#/ask" : `#/${page}/${encodeURIComponent(name)}`);
export const ROUTER_LABEL = "Where messages go";
const nameOf = ({ kind, name }: Pick<Use, "kind" | "name">) => (kind === "router" ? ROUTER_LABEL : name);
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
  /** Whether a copy would be of any use. */
  copies?: boolean;
  onDeleted: () => void;
}

export function Actions({ project, kind, name, label, editable = true, copies = kind !== "server" && kind !== "router", onDeleted }: Props) {
  const [shown, setShown] = useState<"delete" | "versions" | null>(null);
  if (project.editing) return <EditingOff why={project.editing} />;
  const edit = addressOf(`edit/${kind}`, name);
  const unsaved = hasUnsaved(keptAt(project, kind, name));
  return (
    <div className="actions">
      {unsaved && <p className="notice">You have unsaved changes to this.</p>}
      <div className="buttons">
        {editable
          ? <a className="button primary" href={edit}>{unsaved ? "Continue editing" : "Edit"}</a>
          : <p className="quiet">This chooses other files, so it has to be edited by hand.</p>}
        {editable && copies && <a className="button" href={addressOf(`copy/${kind}`, name)}>Copy</a>}
        <button aria-expanded={shown === "versions"} onClick={() => setShown(shown === "versions" ? null : "versions")}>Earlier versions</button>
        <button aria-expanded={shown === "delete"} onClick={() => setShown(shown === "delete" ? null : "delete")}>Delete</button>
      </div>
      {shown === "versions" && <Versions kind={kind} name={name} />}
      {shown === "delete" && <Delete kind={kind} name={name} label={label} asks={project.asking !== null} onDeleted={onDeleted} />}
    </div>
  );
}

/** What to do about other files that have the same name. */
export function SameName({ project, kind, target, fixed = false, onDeleted }: {
  project: Project;
  kind: EditKind;
  target: Pick<Target, "name" | "address" | "same_name">;
  /** Whether this one can't be changed here. */
  fixed?: boolean;
  onDeleted: () => void;
}) {
  const [deleting, setDeleting] = useState(false);
  const { name, address, same_name: others } = target;
  if (!others.length) return null;
  const runs = kind === "tool" || kind === "server" ? "be used" : "run";
  const links = others.map((file, index) => (
    <Fragment key={file}>{index > 0 && (index === others.length - 1 ? " and " : ", ")}
      {file.endsWith(".md") ? <a href={addressOf(kind, file)}>{file}</a> : file}</Fragment>
  ));
  return (
    <section className="notice bad same-name" aria-labelledby="same-name">
      <h3 id="same-name">{others.length === 1 ? "Two" : others.length + 1} files use this name</h3>
      {others.length === 1 ? <p>Neither can {runs} until one is renamed or deleted. The other is {links}.</p>
        : <p>None can {runs} until each has its own name. The others are {links}.</p>}
      {!project.editing && !fixed && (
        <div className="buttons">
          <a className="button" href={addressOf(`edit/${kind}`, address)}>Rename this one</a>
          <button aria-expanded={deleting} onClick={() => setDeleting(!deleting)}>Delete this one</button>
        </div>
      )}
      {deleting && <Delete kind={kind} name={address} label={name} asks={project.asking !== null} onDeleted={onDeleted} />}
    </section>
  );
}

function Delete({ kind, name, label, asks, onDeleted }: { asks: boolean; kind: EditKind; name: string; label: string; onDeleted: () => void }) {
  const [opened, setOpened] = useState<Editable | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    call<Editable>("/api/edit/open", { kind, start: { source: "file", name } })
      .then(setOpened, (error) => setProblem(asApiError(error).message));
  }, [kind, name]);
  const shared = opened?.same_name ?? [];
  const tools = kind === "server" && !shared.length ? ((opened?.values.tools ?? []) as ChosenTool[]).map((tool) => tool.name) : [];
  const users = [...new Set(opened?.used_by.map(nameOf))];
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
      {opened && opened.used_by.length > 0 && !shared.length && (
        <><p>This can't be deleted, because it is used by:</p><UsedBy uses={opened.used_by} asks={asks} /></>
      )}
      {opened && (!opened.used_by.length || shared.length > 0) && (
        <>
          {opened.used_by.length > 0 && (
            <p>
              {shared.length > 1
                ? `${shared.length} files will still use this name, so ${inWords(users)} can't run.`
                : `${inWords(users)} will then use the one in ${shared[0]}.`}
            </p>
          )}
          {tools.length > 0 && <p>{tools.length === 1 ? "Its tool is" : "Its tools are"} deleted too: {inWords(tools)}.</p>}
          <p>Delete “{label}”? You can restore it later, from the list of what was deleted.</p>
          <button className="danger" disabled={busy} onClick={confirm}>Delete {label}</button>
        </>
      )}
      {problem && <p role="alert">{problem}</p>}
    </section>
  );
}

/** @param asks Whether the project has a page for asking. Without domains, what says where messages go only has a form. */
export function UsedBy({ uses, asks = true }: { uses: Pick<Use, "kind" | "name">[]; asks?: boolean }) {
  return (
    <ul aria-label="Used by">
      {uses.map((use) => <li key={`${use.kind}/${use.name}`}><a href={use.kind === "router" && !asks ? "#/edit/router/router" : addressOf(use.kind, use.name)}>{nameOf(use)}</a></li>)}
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
      <FromFile file={text.file} git={text.git} />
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
