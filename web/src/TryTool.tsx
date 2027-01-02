/** Using a tool once, to see what it does, and choosing what it gives back. */
import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { add, chosenAs, finished, partsOf, remove, type Part } from "./answer";
import { asApiError, call, type ApiError, type Edit, type TakenPart, type ToolInput, type ToolPage } from "./api";
import { ProblemList } from "./App";
import type { Editing } from "./edit";
import { asText, visible } from "./text";

/** What happened when a tool was used. */
interface Called {
  seconds: number;
  /** Null if nothing answered, or it has no answer of its own. */
  answer: unknown;
  /** What the model reads, or why it failed. */
  text: string;
  failed: boolean;
}

interface Props {
  inputs: ToolInput[];
  /** Null for a tool from Python. */
  service: string | null;
  /** Whether it could change something there. */
  changes: boolean;
  /** What it really uses, for a tool from a server. */
  real?: string | null;
  /** What to try, without what is filled in. */
  what: { name: string } | { edit: Edit };
  /** Where parts can be chosen. */
  choosing?: { take: TakenPart[] | null; onChange: (take: TakenPart[] | null) => void };
}

/** Try a tool that is being edited, as it is now. */
export function TryEdit({ editing }: { editing: Editing }) {
  const { values, edit } = editing;
  const address = String(values.address ?? "");
  const take = (values.take ?? null) as TakenPart[] | null;
  const inputs = ((values.inputs ?? []) as ToolInput[]).filter(({ name }) => name);
  // Parts that are still being written would stop it, and it is how to find them
  const { take: written, ...others } = edit.changes;
  const changes = written === undefined ? edit.changes : { ...others, ...trying(written as TakenPart[] | null, editing) };
  const isServers = isFromServer(editing);
  const page = useToolPage(isServers ? editing.opened!.file : null);
  if (isServers && !page?.calls) return null; // It can't be used until its file, or its server's, is corrected
  return (
    <TryTool
      {...(page ? { inputs: page.inputs ?? [], service: page.service, real: page.calls } : { inputs, service: serviceIn(address) })}
      changes={String(values.method ?? "GET") !== "GET"}
      what={{ edit: { ...edit, changes } }}
      choosing={editing.opened!.locked.take ? undefined : { take, onChange: (next) => editing.set({ take: next }) }}
    />
  );
}

/** Whether a tool is one that was chosen from a server, whose words can't be changed. */
export const isFromServer = ({ opened }: Editing) => "schema" in (opened?.locked ?? {});

function useToolPage(file: string | null): ToolPage | null {
  const [page, setPage] = useState<ToolPage | null>(null);
  useEffect(() => {
    if (file) call<ToolPage>(`/api/config/tool/${encodeURIComponent(file)}`).then(setPage, () => setPage(null));
  }, [file]);
  return page;
}

function trying(take: TakenPart[] | null, { opened }: Editing): { take?: TakenPart[] | null } {
  const done = finished(take);
  return JSON.stringify(done) === JSON.stringify(opened?.values.take ?? null) ? {} : { take: done };
}

function serviceIn(address: string): string {
  try {
    return new URL(address.replace(/[{}]/g, "")).host || "the service";
  } catch {
    return "the service";
  }
}

const withoutTake = (what: Props["what"]) => ("edit" in what ? { ...what.edit, changes: { ...what.edit.changes, take: undefined } } : what);

export function TryTool({ inputs, service, real, changes, what, choosing }: Props) {
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [wrong, setWrong] = useState<string[]>([]); // Inputs that aren't JSON
  const [trying, setTrying] = useState(false);
  const [result, setResult] = useState<{ called: Called; of: string; take: string } | null>(null);
  const [problem, setProblem] = useState<ApiError | null>(null);
  const busy = useRef(false); // Changes at once, so a second press does nothing
  const form = useRef<HTMLFormElement>(null);
  const id = useId();

  const now = JSON.stringify([inputs.map(({ name }) => typed[name] ?? ""), withoutTake(what)]);
  const takeNow = JSON.stringify(choosing?.take ?? null);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy.current) return;
    const { values, bad } = read(inputs, typed);
    setWrong(bad);
    if (bad.length) {
      [...form.current!.querySelectorAll<HTMLElement>("[data-input]")].find((each) => each.dataset.input === bad[0])?.focus();
      return;
    }
    busy.current = true;
    setTrying(true);
    setProblem(null);
    try {
      const called = await call<Called>("/api/tools/try", { ...what, inputs: values });
      setResult({ called, of: now, take: takeNow });
    } catch (error) {
      setProblem(asApiError(error));
      setResult(null);
    }
    busy.current = false;
    setTrying(false);
  };
  return (
    <section className="try-tool" aria-labelledby={`${id}-title`}>
      <h3 id={`${id}-title`}>Try it</h3>
      <form className="start" ref={form} onSubmit={submit}>
        {inputs.map((input) => (
          <InputField
            key={input.name} id={`${id}-${input.name}`} input={input} value={typed[input.name] ?? ""} wrong={wrong.includes(input.name)}
            onChange={(value) => setTyped({ ...typed, [input.name]: value })}
          />
        ))}
        <p id={`${id}-real`}>{real ? `This really uses ${real}.` : service === null ? "This runs it for real." : `This calls ${service} for real.`}{changes && " It may change something there."}</p>
        <button aria-disabled={trying || undefined} aria-describedby={`${id}-real`}>{trying ? "Trying…" : "Try it"}</button>
      </form>
      {problem && <div role="alert" className="notice bad"><p>{problem.message}</p><ProblemList problems={problem.problems} /></div>}
      <p role="status">{result && !trying && (result.called.failed ? `It didn't work. That took ${took(result.called)}.` : `It answered in ${took(result.called)}.`)}</p>
      {result && (
        <Happened {...result} isOld={result.of !== now} isOldTake={result.take !== takeNow} isPython={service === null} choosing={choosing} />
      )}
    </section>
  );
}

const took = ({ seconds }: Called) => (seconds < 0.05 ? "less than 0.1 seconds" : `${seconds.toFixed(1)} seconds`);

function Happened({ called: { answer, text, failed }, isOld, isOldTake, isPython, choosing }: {
  called: Called; isOld: boolean; isOldTake: boolean; isPython: boolean; choosing: Props["choosing"];
}) {
  return (
    <>
      {isOld && <p className="notice">From before your last change.</p>}
      {!isOld && isOldTake && <p className="notice">You have changed what it gives back. Try it again to see what the model reads now.</p>}
      <Region title={failed ? "What went wrong" : "What the model reads"}>
        <pre tabIndex={0}>{visible(text) || "Nothing."}</pre>
      </Region>
      {!isPython && answer !== null && (
        <Region title="The whole answer">
          {typeof answer === "object" ? <Answer answer={answer} choosing={choosing} /> : <pre tabIndex={0}>{visible(asText(answer)) || "It is empty."}</pre>}
        </Region>
      )}
    </>
  );
}

function Region({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return <section aria-labelledby={id} className="answered"><h4 id={id}>{title}</h4>{children}</section>;
}

/** Every part of an answer. It comes from a service, so it is only ever shown as text. */
function Answer({ answer, choosing }: { answer: unknown; choosing: Props["choosing"] }) {
  const [said, setSaid] = useState("");
  const parts = partsOf(answer);
  if (!parts.length) return <p>It is empty.</p>;
  const choose = (part: Part, name: string | null) => {
    const { take, onChange } = choosing!;
    if (name !== null) {
      onChange(remove(take, part));
      setSaid(`Removed ${name}`);
    } else {
      const next = add(take, part);
      onChange(next);
      setSaid(`Added ${chosenAs(next, part)}`);
    }
  };
  return (
    <>
      {choosing && <p className="quiet">Choose the parts that the model needs. Without any, it reads everything.</p>}
      <p role="status" className="said">{said}</p>
      <ul className="parts-found">
        {parts.map((part) => {
          const name = choosing ? chosenAs(choosing.take, part) : null;
          return (
            <li key={`${part.place}/${part.label}`} style={{ paddingLeft: `${Math.min(part.depth, 6) * 0.9}rem` }}>
              <span className="found"><strong>{visible(part.label)}</strong> {visible(part.value)}</span>
              {choosing && part.why && <span className="quiet">{part.why}</span>}
              {choosing && part.can && (
                <button type="button" className={name === null ? undefined : "chosen"} onClick={() => choose(part, name)}>
                  {name === null ? `Give back ${part.name}` : `Stop giving back ${name}`}
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </>
  );
}

// ── What is filled in ────────────────────────────────────────────────────────

function InputField({ id, input, value, wrong, onChange }: {
  id: string; input: ToolInput; value: string; wrong: boolean; onChange: (value: string) => void;
}) {
  const { name, kind, about, choices, optional } = input;
  const isJson = kind === null || (kind === "list" && !!input.each);
  const control = {
    id, "data-input": name, "aria-describedby": `${id}-notes`, "aria-invalid": wrong || undefined, required: !optional && kind !== "list", value, autoComplete: "off",
  };
  const change = ({ target }: { target: { value: string } }) => onChange(target.value);
  const options = kind === "yes or no" ? ["Yes", "No"] : choices;
  const example = input.each ? `[${JSON.stringify(Object.fromEntries(input.each.map((part) => [part.name, part.kind === "number" ? 1 : "…"])))}]` : undefined;
  return (
    <div>
      <label htmlFor={id}>{name}</label>
      {kind === "choice" || kind === "yes or no" ? (
        <select {...control} onChange={change}>
          <option value="">{optional ? "Left out" : "Choose"}</option>
          {options.map((option) => <option key={option} value={option}>{option}</option>)}
        </select>
      ) : isJson || kind === "list" ? <textarea {...control} rows={3} placeholder={example} spellCheck={!isJson} onChange={change} />
        : <input {...control} inputMode={kind === "number" ? "decimal" : undefined} onChange={change} />}
      <div id={`${id}-notes`} className="notes">
        {about && <p className="quiet">{about}</p>}
        {isJson && <p className={wrong ? "mistake" : "quiet"}>{wrong ? "This isn't JSON. " : ""}Write this as JSON.</p>}
        {kind === "list" && !isJson && <p className="quiet">One on each line.</p>}
        {optional && kind !== "choice" && kind !== "yes or no" && <p className="quiet">Can be left out.</p>}
      </div>
    </div>
  );
}

/** What was typed, as the tool is given it. Anything that isn't right is sent as it is, and the answer says what is wrong. */
function read(inputs: ToolInput[], typed: Record<string, string>) {
  const values: Record<string, unknown> = {};
  const bad: string[] = [];
  for (const { name, kind, each, optional } of inputs) {
    const text = typed[name] ?? "";
    if (!text.trim() && (optional || (kind !== "text" && kind !== "list"))) continue;
    if (kind === null || (kind === "list" && each)) {
      try {
        values[name] = JSON.parse(text || "[]");
      } catch {
        bad.push(name);
      }
    } else if (kind === "number") values[name] = Number.isFinite(Number(text)) ? Number(text) : text;
    else if (kind === "yes or no") values[name] = text === "Yes";
    else if (kind === "list") values[name] = text.split("\n").map((line) => line.trim()).filter(Boolean);
    else values[name] = text;
  }
  return { values, bad };
}
