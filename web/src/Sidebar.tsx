import type { Project, RunSummary, Target } from "./api";
import { clock, day, STATUS_WORDS } from "./text";

interface Props {
  project: Project;
  runs: RunSummary[];
  place: string;
}

export function Sidebar({ project, runs, place }: Props) {
  const days = Map.groupBy(runs, (run) => day(run.started_at));
  const waiting = runs.reduce((total, run) => total + run.waiting, 0);
  return (
    <nav aria-label="Project">
      <h1><a href="#/">{project.name}</a></h1>
      <Targets title="Workflows" page="workflow" targets={project.workflows} place={place} />
      <Targets title="Agents" page="agent" targets={project.agents} place={place} />
      <details open={waiting > 0 || !isNarrow()}>
        <summary><h2>Past runs</h2></summary>
        {!runs.length && <p className="quiet">Runs appear here once you start one.</p>}
        {[...days].map(([name, group]) => (
          <section key={name}>
            <h3>{name}</h3>
            <ul aria-label={name}>
              {group.map((run) => <PastRun key={run.id} run={run} place={place} />)}
            </ul>
          </section>
        ))}
      </details>
    </nav>
  );
}

export const isNarrow = () => typeof matchMedia === "function" && matchMedia("(max-width: 760px)").matches;

function Targets({ title, page, targets, place }: { title: string; page: string; targets: Target[]; place: string }) {
  if (!targets.length) return null;
  return (
    <section>
      <h2>{title}</h2>
      <ul aria-label={title}>
        {targets.map(({ name, problems }) => {
          const address = `#/${page}/${encodeURIComponent(name)}`;
          return (
            <li key={name}>
              <a href={address} aria-current={place === address ? "page" : undefined}>
                {name}
                {problems.some(({ severity }) => severity === "error") && <span className="state failed">Has a mistake</span>}
              </a>
            </li>
          );
        })}
      </ul>
    </section>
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
          {run.waiting ? `${run.waiting} waiting for approval` : STATUS_WORDS[run.status]}
        </span>
      </a>
    </li>
  );
}
