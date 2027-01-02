/** A domain: what belongs to it, and how it chooses. */
import { useCallback, useState } from "react";
import { asApiError, call, type Editable, type Member, type Project, type Rule } from "./api";
import { ProblemList } from "./App";
import { findAt } from "./find";
import { FromFile } from "./GitState";
import { usePolling } from "./live";
import { Actions, addressOf, SameName } from "./Manage";
import { Markdown } from "./Markdown";

interface Props {
  project: Project;
  /** Its address. */
  name: string;
  onDeleted: (to?: string) => void;
}

export function DomainView({ project, name, onDeleted }: Props) {
  const [page, setPage] = useState<Editable | null>(null);
  const [problem, setProblem] = useState("");
  const refresh = useCallback(async () => {
    try {
      setPage(await call<Editable>(`/api/config/domain/${encodeURIComponent(name)}`));
      setProblem("");
    } catch (error) {
      setProblem(asApiError(error).message); // Only shown if there is nothing better to show
    }
  }, [name]);
  usePolling(refresh, true);
  const target = findAt(project.domains, name);
  if (!target) {
    return (
      <section>
        <h2>There is no domain called “{name}”</h2>
        <p>It may have been renamed or deleted.</p>
        <ProblemList problems={project.problems} />
      </section>
    );
  }
  const values = page?.values ?? {};
  const members = (values.members ?? []) as Member[];
  const texts = (values.context_files ?? []) as string[];
  const description = String(values.description ?? target.description);
  const body = String(values.body ?? "");
  const otherwise = target.otherwise ?? project.asking?.otherwise;
  const exists = ({ kind, name: called }: Member) => (kind === "agent" ? project.agents : project.workflows).find((each) => each.name === called);
  return (
    <section>
      <h2>{target.name}</h2>
      {description && <p>{description}</p>}
      <SameName project={project} kind="domain" target={target} onDeleted={() => onDeleted(addressOf("domain", target.name))} />
      <ProblemList problems={target.problems} />
      <Actions project={project} kind="domain" name={target.address} label={target.name} onDeleted={() => onDeleted()} />
      <FromFile file={target.file} git={target.git} />
      {!page && <p>{problem || "Loading…"}</p>}
      {page && page.unreadable === null && (
        <>
          <section className="setup" aria-labelledby="members">
            <h3 id="members">What belongs to it</h3>
            {!members.length && <p className="quiet">Nothing does yet.</p>}
            {members.length > 0 && (
              <ul aria-label="What belongs to it">
                {members.map((each) => {
                  const found = exists(each);
                  return (
                    <li key={`${each.kind}/${each.name}`}>
                      {found ? <a href={addressOf(each.kind, each.name)}>{each.name}</a> : each.name}
                      <p className="quiet">{each.kind === "agent" ? "Agent" : "Workflow"}. {!found ? "It doesn't exist." : found.description || "It has no description."}</p>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
          {texts.length > 0 && (
            <section className="setup" aria-labelledby="texts">
              <h3 id="texts">Shared text</h3>
              <p className="quiet">Given to everything that runs because a message came through this domain.</p>
              <ul aria-label="Shared text">
                {texts.map((text) => {
                  const found = project.texts.find((each) => each.name === text);
                  return <li key={text}>{found ? <a href={addressOf("text", text)}>{found.label}</a> : `${text}, which doesn't exist`}</li>;
                })}
              </ul>
            </section>
          )}
          <section className="setup" aria-labelledby="chooses">
            <h3 id="chooses">How it chooses</h3>
            <RuleList rules={(values.rules ?? []) as Rule[]} />
            <div><h4>Model</h4><p>{values.router_model ? <code>{String(values.router_model)}</code> : "The project's own model."}</p></div>
            <div>
              <h4>If nothing fits</h4>
              <p>{otherwise ? <><a href={addressOf(otherwise.kind, otherwise.name)}>{otherwise.name}</a> answers{target.otherwise ? "." : ", as “Where messages go” says."}</> : "Nobody answers, and the run says so."}</p>
            </div>
          </section>
          {body.trim() && <section aria-label="Instructions" className="answer"><h3>Instructions for the model</h3><Markdown text={body} original /></section>}
        </>
      )}
    </section>
  );
}

/** Rules as sentences. */
export function RuleList({ rules }: { rules: Rule[] }) {
  if (!rules.length) return null;
  return (
    <div>
      <h4>Rules</h4>
      <ol aria-label="Rules" className="rule-list">
        {rules.map(({ words, written, goes_to }, index) => (
          <li key={index}>
            {written === null ? <>If the message contains <strong>{words.join(" or ")}</strong></> : <code>{written}</code>}, it goes to {goes_to === "direct" ? "nobody" : goes_to}.
          </li>
        ))}
      </ol>
    </div>
  );
}
