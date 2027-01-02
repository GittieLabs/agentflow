/** Sending a message to the project, which chooses what answers it. */
import { useMemo, useRef, useState, type FormEvent } from "react";
import { asApiError, call, type ApiError, type Draft, type Project } from "./api";
import { ProblemList } from "./App";
import { MESSAGE, shownFor, stepsOf } from "./asking";
import { FromFile } from "./GitState";
import { Graph, type Shown } from "./Graph";
import { Actions, addressOf, ROUTER_LABEL } from "./Manage";
import { Found, keyOf, useWhere } from "./Where";

interface Props {
  project: Project;
  /** What to start with, when asking something again. */
  draft: Draft | null;
  onStarted: (id: string) => void;
  onDeleted: () => void;
}

export function Ask({ project, draft, onStarted, onDeleted }: Props) {
  const { asking, domains, editing } = project;
  const [message, setMessage] = useState(draft?.message ?? "");
  const [values, setValues] = useState<Record<string, string>>(draft?.variables ?? {});
  const [problem, setProblem] = useState<ApiError | null>(null);
  const [starting, setStarting] = useState(false);
  const busy = useRef(false); // Changes at once, so a second press can't start another run
  const box = useRef<HTMLTextAreaElement>(null);
  const looking = useWhere();
  const steps = useMemo(() => stepsOf({ domains, asking }), [domains, asking]);
  const where = !looking.busy && looking.found?.where;
  const needs = [...new Set([...Object.keys(draft?.variables ?? {}), ...(draft?.needs ?? []), ...(looking.found?.where.needs ?? [])])];
  const shown = where && where.steps.length ? shownFor(steps, where.steps) : undefined;

  if (!asking) {
    return (
      <section>
        <h2>Ask</h2>
        {!domains.length ? (
          <>
            <p>There are no domains yet. A domain is what belongs together, such as sales or support. Once you have one, you can send a message here, and the right agent or workflow answers it.</p>
            {!editing && <div className="buttons"><a className="button primary" href="#/new/domain">New domain</a></div>}
          </>
        ) : <><p>No message can be sent here until a domain is corrected.</p><ProblemList problems={domains.flatMap(({ problems }) => problems)} /></>}
      </section>
    );
  }
  const errors = asking.problems.filter(({ severity }) => severity === "error");
  const warnings = asking.problems.filter(({ severity }) => severity !== "error");
  const ask = async () => {
    if (busy.current) return;
    busy.current = true;
    setStarting(true);
    setProblem(null);
    const variables = Object.fromEntries(needs.filter((name) => values[name]).map((name) => [name, values[name]]));
    try {
      onStarted((await call<{ id: string }>("/api/runs", { kind: "ask", message, variables })).id);
    } catch (error) {
      setProblem(asApiError(error));
      busy.current = false;
      setStarting(false);
    }
  };
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const pressed = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    if (pressed?.value === "where") void looking.look(message);
    else void ask();
  };
  const open = (id: string) => {
    const leads = steps.find((step) => step.id === id)?.leads;
    if (leads) location.hash = addressOf(leads.kind, leads.name);
    else if (id === MESSAGE) box.current?.focus();
    else if (!editing) location.hash = routerForm;
  };
  const routerForm = asking.has_router ? "#/edit/router/router" : "#/new/router";
  return (
    <section>
      <h2>Ask</h2>
      <p>Send a message, and the right agent or workflow answers it.</p>
      <form className="start" onSubmit={submit}>
        <div>
          <label htmlFor="message">Message</label>
          <textarea id="message" ref={box} rows={4} required value={message} onChange={({ target }) => setMessage(target.value)} />
        </div>
        {needs.map((name) => (
          <div key={name}>
            <label htmlFor={`value-${name}`}>{name}</label>
            <input id={`value-${name}`} value={values[name] ?? ""} autoComplete="off" onChange={({ target }) => setValues({ ...values, [name]: target.value })} />
          </div>
        ))}
        {problem && <div role="alert" className="notice bad"><p>{problem.message}</p><ProblemList problems={problem.problems} /></div>}
        {errors.length > 0 ? <Errors project={project} errors={errors} /> : (
          <div className="buttons">
            <button className="primary" disabled={starting}>Ask</button>
            <button value="where" disabled={looking.busy}>See where it goes</button>
            <p className="quiet">Seeing where it goes only chooses. Nothing runs.</p>
          </div>
        )}
        <Found looking={looking} of={keyOf(message)} />
      </form>
      <section className="places" aria-labelledby="places">
        <h3 id="places">What can answer</h3>
        <Graph steps={steps} shown={shown} onSelect={open} />
        <Places project={project} steps={steps} shown={shown} />
        <ProblemList problems={warnings} />
      </section>
      <section className="places" aria-labelledby="router">
        <h3 id="router">{ROUTER_LABEL}</h3>
        <p>The first choice, between your domains: rules, instructions for the model, and who answers if nothing fits.</p>
        {asking.has_router ? (
          <>
            <Actions project={project} kind="router" name="router" label={ROUTER_LABEL} onDeleted={onDeleted} />
            {asking.file && <FromFile file={asking.file} git={asking.git} />}
          </>
        ) : !editing && <div className="buttons"><a className="button" href={routerForm}>Set where messages go</a></div>}
      </section>
    </section>
  );
}

/** Why nothing can be asked, with what to change. */
function Errors({ project, errors }: { project: Project; errors: Project["problems"] }) {
  const { asking } = project;
  const files = new Set(errors.map(({ file }) => file));
  const domains = project.domains.filter(({ file }) => files.has(file));
  return (
    <div className="notice bad">
      <p>Nothing can be asked until this is corrected. This page updates by itself.</p>
      <ProblemList problems={errors} />
      {!project.editing && (
        <div className="buttons">
          {domains.map(({ name, address, file }) => <a key={file} className="button" href={addressOf("edit/domain", address)}>Edit {name}</a>)}
          {asking?.file && files.has(asking.file) && <a className="button" href="#/edit/router/router">Edit where messages go</a>}
        </div>
      )}
    </div>
  );
}

/** The same as the diagram, for those who don't use it. */
function Places({ project, steps, shown }: { project: Project; steps: ReturnType<typeof stepsOf>; shown?: Record<string, Shown> }) {
  const one = (id: string) => {
    const { title, note, leads } = steps.find((step) => step.id === id)!;
    const about = leads && { agent: project.agents, workflow: project.workflows, domain: project.domains }[leads.kind].find(({ name, address }) => address === leads.name || name === leads.name)?.description;
    return (
      <>
        {leads && title !== "Nothing fits" ? <a href={addressOf(leads.kind, leads.name)}>{title}</a> : title}
        {shown && <> <span className={`state ${shown[id]!.state}`}>{shown[id]!.words}</span></>}
        <p className="quiet">{[note, about].filter(Boolean).join(". ")}</p>
      </>
    );
  };
  const first = steps[0]!.next;
  return (
    <details>
      <summary>Show this as a list</summary>
      <ul aria-label="Places">
        {first.map((id) => {
          const inside = steps.find((step) => step.id === id)!.next;
          return <li key={id}>{one(id)}{inside.length > 0 && <ul>{inside.filter((each) => !first.includes(each)).map((each) => <li key={each}>{one(each)}</li>)}</ul>}</li>;
        })}
      </ul>
    </details>
  );
}
