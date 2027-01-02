import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type { EditKind, GitFile, Problem, Project, RunSummary } from "./api";
import { baseName, hostIn, matches, subtitles, toolSubtitles, usedBy } from "./find";
import { addressOf, ROUTER_LABEL } from "./Manage";
import { clock, day, STATUS_WORDS } from "./text";

interface Props {
  project: Project;
  runs: RunSummary[];
  place: string;
}

const MANY = 10; // More than this can be searched

export function Sidebar({ project, runs, place }: Props) {
  const { workflows, agents, tools, servers, domains, texts, deleted } = project;
  const [typed, setTyped] = useState("");
  const many = workflows.length + agents.length + tools.length + servers.length + texts.length > MANY;
  const query = many ? typed.trim() : "";
  const sections = useSections(project.name, query, place);
  const waiting = runs.reduce((total, run) => total + run.waiting, 0);
  const reading = /^#\/./.test(place); // On a narrow screen, a long list above would push it away

  const waitingFiles = project.to_commit?.files.length ?? 0;

  const toolAbout = toolSubtitles(tools);
  const about = subtitles([...workflows, ...agents]);
  const listed: Record<Exclude<EditKind, "router">, Listed[]> = {
    workflow: workflows.map((target, index) => ({ ...target, label: target.name, about: about[index]! })),
    agent: agents.map((target, index) => ({ ...target, label: target.name, about: about[workflows.length + index]! })),
    tool: tools.map((tool, index) => ({ ...tool, about: toolAbout[index]! })),
    server: servers.map((server) => ({ ...server, about: server.kind === "program" ? "Program" : hostIn(server.place) || baseName(server.file) })),
    domain: domains.map((domain) => ({ ...domain, label: domain.name, about: domain.description || baseName(domain.file) })),
    text: texts.map((text) => ({ ...text, address: text.name, about: usedBy(text.used_by) })),
  };
  const found = (items: Listed[]) => items.filter(({ label, name = "", description = "", file }) => matches(query, label, name, description, baseName(file)));
  const foundRuns = runs.filter((run) => matches(query, run.target, run.message));
  const days = Map.groupBy(foundRuns, (run) => day(run.started_at));
  const total = foundRuns.length + Object.values(listed).reduce((sum, items) => sum + found(items).length, 0);

  const targets = (title: string, page: keyof typeof listed, create?: string) => {
    const items = found(listed[page]);
    if (query ? !items.length : !items.length && (project.editing || !create)) return null;
    const wrong = items.filter(({ problems }) => problems?.some(({ severity }) => severity === "error")).length;
    return (
      <Section
        title={title} count={items.length} {...sections(page, !isNarrow())}
        needs={wrong > 0 && <span className="state failed">{wrong} {wrong === 1 ? "has a mistake" : "have mistakes"}</span>}
      >
        <ul aria-label={title}>
          {items.map((item) => <Item key={item.address} item={item} address={addressOf(page, item.address)} place={place} />)}
          {create && !project.editing && !query && (
            <li><a className="create" href={`#/new/${page}`} aria-current={place === `#/new/${page}` ? "page" : undefined}>{create}</a></li>
          )}
        </ul>
      </Section>
    );
  };
  return (
    <nav aria-label="Project">
      <h1><a href="#/">{project.name}</a></h1>
      {(waitingFiles > 0 || project.git_missing) && (
        <p className="committing">
          <a href="#/commit" aria-current={place === "#/commit" ? "page" : undefined}>
            {project.git_missing ? "Git isn't installed here" : `${waitingFiles} ${waitingFiles === 1 ? "file" : "files"} to commit`}
          </a>
        </p>
      )}
      {many && <Find typed={typed} onType={setTyped} query={query} total={total} />}
      {targets("Workflows", "workflow", "New workflow")}
      {targets("Agents", "agent", "New agent")}
      {targets("Tools", "tool", "New tool")}
      {targets("Servers", "server")}
      {targets("Shared text", "text", "New shared text")}
      {deleted.length > 0 && !project.editing && !query && (
        <Section title="Deleted" count={deleted.length} {...sections("deleted", false)}>
          <ul aria-label="Deleted">
            {deleted.map(({ id, kind, name }) => {
              const label = kind === "router" ? ROUTER_LABEL : name.replace(/^shared\/|\.context\.md$/g, "");
              return <li key={id}><a href={addressOf(`restore/${kind}`, id)}>Restore {label}</a></li>;
            })}
          </ul>
        </Section>
      )}
      {(!query || foundRuns.length > 0) && (
        <Section
          title="Past runs" count={foundRuns.length} {...sections("run", (waiting > 0 && !reading) || !isNarrow())}
          needs={waiting > 0 && <span className="state held">{waiting} waiting for approval</span>}
        >
          {!runs.length && <p className="quiet">Runs appear here once you start one.</p>}
          {[...days].map(([name, group]) => (
            <section key={name}>
              <h3>{name}</h3>
              <ul aria-label={name}>
                {group.map((run) => <PastRun key={run.id} run={run} place={place} />)}
              </ul>
            </section>
          ))}
        </Section>
      )}
    </nav>
  );
}

export const isNarrow = () => typeof matchMedia === "function" && matchMedia("(max-width: 760px)").matches;

// ── Finding ──────────────────────────────────────────────────────────────────

function Find({ typed, onType, query, total }: { typed: string; onType: (text: string) => void; query: string; total: number }) {
  const box = useRef<HTMLInputElement>(null);
  const clear = () => {
    onType("");
    box.current?.focus();
  };
  const leave = (event: KeyboardEvent) => {
    if (event.key !== "Escape" || !typed) return;
    event.preventDefault(); // Some browsers clear it themselves
    clear();
  };
  return (
    <div className="find">
      <label htmlFor="find">Find</label>
      <input id="find" ref={box} type="search" autoComplete="off" value={typed} onChange={(e) => onType(e.target.value)} onKeyDown={leave} />
      <p role="status" className="quiet">{query && (total ? `${total} found` : `Nothing matches “${query}”`)}</p>
      {query && !total && <button onClick={clear}>Clear</button>}
    </div>
  );
}

// ── Sections ─────────────────────────────────────────────────────────────────

interface Toggle {
  open: boolean;
  onToggle: (open: boolean) => void;
}

/** Which sections are open. What someone chose is kept for this project, in this browser. */
function useSections(project: string, query: string, place: string): (section: string, usually: boolean) => Toggle {
  const [chosen, setChosen] = useState(() => readChosen(project));
  const [closed, setClosed] = useState<{ query: string; sections: string[] }>({ query, sections: [] }); // While finding
  const first = useRef(true);
  const page = /^#\/(?:edit\/|new\/)?(workflow|agent|tool|server|text|run)\b/.exec(place)?.[1];
  useEffect(() => {
    // On a narrow screen the list is above, and would push down what was opened
    if (!first.current && page && !isNarrow()) setChosen((now) => ({ ...now, [page]: true }));
    first.current = false;
  }, [page, place]);
  const closedNow = closed.query === query ? closed.sections : [];
  return (section, usually) => ({
    open: query ? !closedNow.includes(section) : chosen[section] ?? usually,
    onToggle: (open) => {
      if (query) {
        setClosed({ query, sections: open ? closedNow.filter((each) => each !== section) : [...closedNow, section] });
        return;
      }
      setChosen((now) => ({ ...now, [section]: open }));
      try {
        localStorage.setItem(keyOf(project), JSON.stringify({ ...readChosen(project), [section]: open }));
      } catch {
        // Then it is only remembered until the page closes
      }
    },
  });
}

const keyOf = (project: string) => `sections:${project}`;

function readChosen(project: string): Record<string, boolean> {
  try {
    const kept: unknown = JSON.parse(localStorage.getItem(keyOf(project)) ?? "{}");
    return Object.fromEntries(Object.entries(kept ?? {}).filter(([, open]) => typeof open === "boolean"));
  } catch {
    return {};
  }
}

interface SectionProps extends Toggle {
  title: string;
  count: number;
  /** What needs attention, said while it is closed. */
  needs?: ReactNode;
  children: ReactNode;
}

function Section({ title, count, needs, open, onToggle, children }: SectionProps) {
  return (
    // It also says so after the page changed it, which isn't someone's choice
    <details open={open} onToggle={(event) => event.currentTarget.open !== open && onToggle(event.currentTarget.open)}>
      <summary><h2>{title}</h2> <span className="count">{count}</span> {!open && needs}</summary>
      {children}
    </details>
  );
}

// ── What is in them ──────────────────────────────────────────────────────────

interface Listed {
  name?: string;
  label: string;
  about: string;
  address: string;
  file: string;
  description?: string;
  problems?: Problem[];
  git?: GitFile | null;
}

function Item({ item: { label, about, problems, git }, address, place }: { item: Listed; address: string; place: string }) {
  const id = useId();
  return (
    <li>
      <a href={address} aria-current={place === address ? "page" : undefined} aria-describedby={id}>
        {label}
        {problems?.some(({ severity }) => severity === "error") && <span className="state failed">Has a mistake</span>}
      </a>
      <div id={id}>
        <p className="about">{about}</p>
        {git?.state === "changed" && <p className="git">{git.commit ? `Changed since ${git.commit}` : "Changed since it was committed"}</p>}
        {git?.state === "new" && <p className="git">Not in Git yet</p>}
      </div>
    </li>
  );
}

function PastRun({ run, place }: { run: RunSummary; place: string }) {
  const address = `#/run/${run.id}`;
  return (
    <li>
      <a href={address} aria-current={place === address ? "page" : undefined} title={run.message}>
        <span className="run-name">{run.target}</span>
        <time dateTime={run.started_at}>{clock(run.started_at)}</time>
        <span className={`state ${run.waiting ? "held" : run.status}`}>
          {run.waiting ? `${run.waiting} waiting for approval` : STATUS_WORDS[run.status]}{run.unsaved && ", not saved"}
        </span>
      </a>
    </li>
  );
}
