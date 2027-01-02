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

const ASK = "Ask";
const MANY = 10; // More than this can be searched

export function Sidebar({ project, runs, place }: Props) {
  const { workflows, agents, tools, servers, domains, texts, deleted } = project;
  const [typed, setTyped] = useState("");
  const many = workflows.length + agents.length + tools.length + servers.length + texts.length + domains.length > MANY;
  const query = many ? typed.trim() : "";
  const [wanted, setGrouped] = useKept(`grouped:${project.name}`);
  const grouped = wanted && domains.length > 0;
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
  const groups = grouped ? grouping(project, listed) : [];
  const sections = useSections(project.name, query, place, (page, address) =>
    (grouped && ["agent", "workflow", "domain"].includes(page)
      ? groups.filter(({ items }) => items.some((item) => item.page === page && item.address === address)).map(({ section }) => section) : [page]));
  const found = <T extends Listed>(items: T[]) => items.filter(({ label, name = "", description = "", file }) => matches(query, label, name, description, baseName(file)));
  const foundRuns = runs.filter((run) => matches(query, run.target || ASK, run.message));
  const days = Map.groupBy(foundRuns, (run) => day(run.started_at));
  const total = foundRuns.length + Object.values(listed).reduce((sum, items) => sum + found(items).length, 0);

  const one = (item: Listed, page: string) => <Item key={`${page} ${item.address}`} item={item} address={addressOf(page, item.address)} place={place} />;
  const make = (page: string, words: string) => !project.editing && !query && (
    <li key={page}><a className="create" href={`#/new/${page}`} aria-current={place === `#/new/${page}` ? "page" : undefined}>{words}</a></li>
  );
  const needs = (items: Listed[]) => {
    const wrong = items.filter(({ problems }) => problems?.some(({ severity }) => severity === "error")).length;
    return wrong > 0 && <span className="state failed">{wrong} {wrong === 1 ? "has a mistake" : "have mistakes"}</span>;
  };
  const targets = (title: string, page: keyof typeof listed, create?: string) => {
    const items = found(listed[page]);
    if (query ? !items.length : !items.length && (project.editing || !create)) return null;
    return (
      <Section title={title} count={items.length} {...sections(page, page !== "domain" && !isNarrow())} needs={needs(items)}>
        <ul aria-label={title}>
          {items.map((item) => one(item, page))}
          {create && make(page, create)}
        </ul>
      </Section>
    );
  };
  const groupOf = ({ section, title, items: all, isLast }: Group) => {
    const items = found(all);
    if (!items.length && (query || (isLast && project.editing))) return null;
    return (
      <Section key={section} title={title} count={items.filter(({ page }) => page !== "domain").length} {...sections(section, !isNarrow())} needs={needs(items)}>
        <ul aria-label={title}>
          {items.map((item) => one(item, item.page))}
          {isLast && [make("workflow", "New workflow"), make("agent", "New agent"), make("domain", "New domain")]}
        </ul>
      </Section>
    );
  };
  return (
    <nav aria-label="Project">
      <h1><a href="#/">{project.name}</a></h1>
      {domains.length > 0 && <p className="asking"><a href="#/ask" aria-current={place === "#/ask" ? "page" : undefined}>{ASK}</a></p>}
      {(waitingFiles > 0 || project.git_missing) && (
        <p className="committing">
          <a href="#/commit" aria-current={place === "#/commit" ? "page" : undefined}>
            {project.git_missing ? "Git isn't installed here" : `${waitingFiles} ${waitingFiles === 1 ? "file" : "files"} to commit`}
          </a>
        </p>
      )}
      {many && <Find typed={typed} onType={setTyped} query={query} total={total} />}
      {domains.length > 0 && (
        <label className="tick grouping"><input type="checkbox" checked={grouped} onChange={({ target }) => setGrouped(target.checked)} /> Group by domain</label>
      )}
      {grouped ? groups.map(groupOf) : (
        <>
          {targets("Workflows", "workflow", "New workflow")}
          {targets("Agents", "agent", "New agent")}
        </>
      )}
      {targets("Tools", "tool", "New tool")}
      {targets("Servers", "server")}
      {targets("Shared text", "text", "New shared text")}
      {!grouped && targets("Domains", "domain", "New domain")}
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

// ── Groups ───────────────────────────────────────────────────────────────────

interface Group {
  section: string;
  title: string;
  /** What has pages of more than one kind. */
  items: (Listed & { page: "agent" | "workflow" | "domain" })[];
  isLast?: boolean;
}

/** Each domain with what belongs to it, and then the rest. */
function grouping({ domains }: Project, listed: Record<"agent" | "workflow" | "domain", Listed[]>): Group[] {
  const kinds = [["workflow", "Workflow"], ["agent", "Agent"]] as const;
  const all = kinds.flatMap(([page, word]) => listed[page].map((item) => ({ ...item, page, about: `${word}. ${item.about}` })));
  const isIn = (members: Project["domains"][number]["members"], item: (typeof all)[number]) => members.some(({ kind, name }) => kind === item.page && name === item.name);
  return [
    ...domains.map(({ members, address, name }, index) => ({
      section: `in:${address}`, title: name,
      items: [
        { ...listed.domain[index]!, page: "domain" as const, about: `Domain. ${listed.domain[index]!.about}` },
        ...members.flatMap(({ kind, name }) => all.filter((item) => item.page === kind && item.name === name)),
      ],
    })),
    { section: "in:", title: "In no domain", items: all.filter((item) => !domains.some(({ members }) => isIn(members, item))), isLast: true },
  ];
}

/** Something that is on or off, kept in this browser. */
function useKept(key: string): [boolean, (on: boolean) => void] {
  const [on, setOn] = useState(() => {
    try {
      return localStorage.getItem(key) === "true";
    } catch {
      return false;
    }
  });
  return [on, (next) => {
    setOn(next);
    try {
      localStorage.setItem(key, String(next));
    } catch {
      // Then it is only remembered until the page closes
    }
  }];
}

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
function useSections(project: string, query: string, place: string, sectionsOf: (page: string, address: string) => string[]): (section: string, usually: boolean) => Toggle {
  const [chosen, setChosen] = useState(() => readChosen(project));
  const [closed, setClosed] = useState<{ query: string; sections: string[] }>({ query, sections: [] }); // While finding
  const first = useRef(true);
  const [, page, address = ""] = /^#\/(?:edit\/|new\/)?(workflow|agent|tool|server|domain|text|run)\b\/?(.*)/.exec(place) ?? [];
  const holding = page ? JSON.stringify(sectionsOf(page, readable(address))) : "[]";
  useEffect(() => {
    // On a narrow screen the list is above, and would push down what was opened
    const sections: string[] = JSON.parse(holding);
    if (!first.current && sections.length && !isNarrow()) setChosen((now) => ({ ...now, ...Object.fromEntries(sections.map((each) => [each, true])) }));
    first.current = false;
  }, [holding, place]);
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

const readable = (address: string) => {
  try {
    return decodeURIComponent(address);
  } catch {
    return address;
  }
};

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
        <span className="run-name">{run.target || ASK}</span>
        <time dateTime={run.started_at}>{clock(run.started_at)}</time>
        <span className={`state ${run.waiting ? "held" : run.status}`}>
          {run.waiting ? `${run.waiting} waiting for approval` : STATUS_WORDS[run.status]}{run.unsaved && ", not saved"}
        </span>
      </a>
    </li>
  );
}
