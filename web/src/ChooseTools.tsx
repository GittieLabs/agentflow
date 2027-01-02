/** What a server has, and which of its tools agents can use. */
import { useId, useState, type ReactNode } from "react";
import type { ChosenTool, SeenTool, ToolInput } from "./api";
import { ProblemList } from "./App";
import type { Editing } from "./edit";
import { mistakesIn, Notes } from "./Field";
import { matches } from "./find";
import type { Looking } from "./look";
import { At } from "./Returns";
import { visible } from "./text";
import { Needed } from "./ToolView";

const MANY = 20; // More than this can be searched
const ACCOUNT = "If it only lets you sign in with an account, AgentFlow can't use it yet.";

/** A tool that was seen, one that was chosen, or both. */
interface Row {
  tool: string;
  title: string;
  about: string | null;
  seen?: SeenTool;
  chosen?: ChosenTool;
  /** What was chosen before this edit. */
  was?: ChosenTool;
}

interface Props {
  editing: Editing;
  looking: Looking;
  /** What has to be there before looking. */
  missing: string;
}

export function ChooseTools({ editing, looking, missing }: Props) {
  const [typed, setTyped] = useState("");
  const before = (editing.opened!.values.tools ?? []) as ChosenTool[];
  const chosen = (editing.values.tools ?? []) as ChosenTool[];
  const locked = editing.opened!.locked.tools;
  const rows = rowsOf(before, chosen, looking.looked?.found.tools ?? []);
  const many = rows.length > MANY;
  const query = many ? typed.trim() : "";
  const shown = rows.filter(({ tool, title, about }) => matches(query, title, tool, about ?? ""));
  const keys = (editing.values.keys ?? []) as unknown[];

  /** Put the tools in the order of the file, with new ones after them. */
  const set = (next: ChosenTool[]) => editing.set({ tools: [
    ...before.flatMap(({ name }) => next.find(({ was }) => was === name) ?? []), ...next.filter(({ was }) => was === null),
  ] });
  const change = (row: Row, to: ChosenTool | null) => {
    const others = chosen.filter((each) => each !== row.chosen);
    set(to === null ? others : row.chosen ? chosen.map((each) => (each === row.chosen ? to : each)) : [...others, to]);
  };
  const shownBeside = new Set(shown.flatMap(({ chosen: each }) => (each ? [chosen.indexOf(each)] : []))
    .flatMap((at) => ["", ".name"].map((end) => `tools.${at}${end}`)));
  const others = mistakesIn(editing, "tools").filter(({ setting }) => !shownBeside.has(setting ?? ""));
  return (
    <div className="field">
      <fieldset className="returns choose-tools" aria-describedby="notes-tools">
        <legend>Its tools</legend>
        <p className="quiet">Agents can use only the ones you choose. Each asks a person before it is used, until you turn that off on its own page.</p>
        <LookButton looking={looking} missing={missing} of={JSON.stringify([String(editing.values.address ?? ""), keys])} hasKey={keys.length > 0} />
        {many && (
          <div className="find">
            <label htmlFor="find-tool">Find a tool</label>
            <input id="find-tool" type="search" autoComplete="off" value={typed} onChange={({ target }) => setTyped(target.value)} />
          </div>
        )}
        {many && <p role="status" className="quiet">{chosen.length} of {rows.length} chosen{query && (shown.length ? `, ${shown.length} found` : `. Nothing matches “${query}”`)}</p>}
        <Notes id="notes-tools" locked={locked} problems={others} />
        {shown.length > 0 && (
          <ul className="choices">
            {shown.map((row) => (
              <Tool
                key={row.was?.name ?? row.tool} editing={editing} row={row} at={row.chosen ? chosen.indexOf(row.chosen) : -1} locked={!!locked}
                isGone={!!row.was && !!looking.looked && !looking.looked.found.problem && !row.seen} onChange={(to) => change(row, to)}
              />
            ))}
          </ul>
        )}
      </fieldset>
    </div>
  );
}

function rowsOf(before: ChosenTool[], chosen: ChosenTool[], seen: SeenTool[]): Row[] {
  const old = before.map((was): Row => {
    const now = chosen.find((each) => each.was === was.name);
    const found = seen.find(({ tool }) => tool === was.tool);
    return { tool: was.tool, title: was.label, about: found?.about ?? null, was, chosen: now, seen: found };
  });
  const known = new Set(before.map(({ tool }) => tool));
  const fresh = seen.filter(({ tool }) => !known.has(tool)).map((each): Row => (
    { tool: each.tool, title: each.title, about: each.about, seen: each, chosen: chosen.find(({ was, tool }) => was === null && tool === each.tool) }));
  // Ticked before this page was loaded, or since then gone from the server
  const kept = chosen.filter(({ was, tool }) => was === null && !seen.some((each) => each.tool === tool))
    .map((each): Row => ({ tool: each.tool, title: each.label, about: each.about, chosen: each }));
  return [...old, ...kept, ...fresh];
}

const newRow = ({ tool, name, title, about, form }: SeenTool): ChosenTool => ({ tool, was: null, name, label: title, about, inputs: form });

// ── Looking ──────────────────────────────────────────────────────────────────

/** Connects, and says what came of it. */
export function LookButton({ looking, missing = "", of, hasKey, first = "Look at its tools" }: {
  looking: Looking; missing?: string; of: string; hasKey: boolean; first?: string;
}) {
  const { looked, problem, busy, look } = looking;
  const id = useId();
  const changed = looked && looked.of !== of ? (addressIn(looked.of) === addressIn(of) ? "key" : "address") : null;
  const count = looked?.found.tools.length ?? 0;
  const wrong = looked?.found.problem;
  return (
    <div className="look">
      <button type="button" disabled={!!missing} aria-disabled={busy || undefined} aria-describedby={id} onClick={() => void look()}>
        {busy ? "Looking…" : looked ? "Look again" : first}
      </button>
      <p id={id} className="quiet">{missing}</p>
      <p role="status">
        {!busy && changed ? `Look again, as the ${changed} has changed.` : !busy && looked && !wrong && !problem && `It has ${count || "no"} ${count === 1 ? "tool" : "tools"}.`}
      </p>
      {!busy && problem && <div role="alert" className="notice bad"><p>{problem.message}</p><ProblemList problems={problem.problems} /></div>}
      {!busy && !problem && wrong && (
        <div role="alert" className="notice bad">
          <p>{visible(wrong)}</p>
          {/^.* answered 40[13]\b/.test(wrong) && <p>{hasKey ? "It didn't accept the key." : "It needs a key."} {ACCOUNT}</p>}
        </div>
      )}
    </div>
  );
}

const addressIn = (of: string) => (JSON.parse(of) as [string, unknown])[0];

// ── A tool ───────────────────────────────────────────────────────────────────

function Tool({ editing, row, at, locked, isGone, onChange }: {
  editing: Editing; row: Row; at: number; locked: boolean; isGone: boolean; onChange: (to: ChosenTool | null) => void;
}) {
  const { tool, title, about, seen, chosen, was } = row;
  const id = useId();
  const path = `tools.${at}`;
  const unusable = seen?.state === "unusable";
  const isNew = !!chosen && chosen.was === null;
  const accepted = !!chosen?.was && chosen.about !== null;
  const problems = chosen ? mistakesIn(editing, "tools").filter(({ setting }) => setting === path) : [];
  return (
    <li>
      <label className="tick">
        <input
          type="checkbox" checked={!!chosen} disabled={locked || (unusable && !chosen)} aria-describedby={id}
          onChange={() => onChange(chosen ? null : was ?? (seen ? newRow(seen) : null))}
        />
        <span><strong>{visible(title)}</strong> <code>{visible(tool)}</code></span>
      </label>
      <div id={id} className="about">
        {unusable && <p>This can't be used, as what it needs isn't described in a way that AgentFlow can read.</p>}
        {isGone && <p>The server no longer has this.</p>}
        {seen?.state !== "changed" && about?.trim() && <p className="lines">{visible(about)}</p>}
        {seen && <Claims says={seen.says} warning={seen.warning} />}
        {isNew && (
          <At editing={editing} path={`${path}.name`} label="Agents know it as">
            {(control) => <input {...control} autoComplete="off" spellCheck={false} value={chosen.name} onChange={({ target }) => onChange({ ...chosen, name: target.value.trim() })} />}
          </At>
        )}
        <Notes id={`notes-${path}`} problems={isNew ? problems.filter(({ setting }) => setting !== path) : problems} />
      </div>
      {seen?.state === "changed" ? (
        <Changed seen={seen}>
          {chosen && (
            <button
              type="button" aria-label={`${accepted ? "Don't accept" : "Accept"} this change to ${title}`}
              onClick={() => onChange(accepted ? was! : { ...chosen, about: seen.about, inputs: seen.form })}
            >
              {accepted ? "Don't accept this change" : "Accept this change"}
            </button>
          )}
        </Changed>
      ) : seen && !unusable && <Inputs inputs={seen.inputs} />}
    </li>
  );
}

/** What a server says about a tool itself, which nobody has checked. */
export function Claims({ says, warning }: Pick<SeenTool, "says" | "warning">) {
  return (
    <>
      {says.map((each) => <p key={each} className="quiet">The server says it {each}.</p>)}
      {warning && <p>{warning}</p>}
    </>
  );
}

function Inputs({ inputs }: { inputs: ToolInput[] }) {
  if (!inputs.length) return <p className="quiet about">It needs nothing.</p>;
  return (
    <details className="about">
      <summary>What it needs</summary>
      <ul>{inputs.map((input, index) => <Needed key={index} input={input} />)}</ul>
    </details>
  );
}

/** What a server said before, and what it says now. */
export function Changed({ seen, children }: { seen: SeenTool; children?: ReactNode }) {
  return (
    <div className="about changed">
      <p><strong>{seen.before ? "The server has changed this. Agents can't use it until someone accepts the change." : "The file of this tool has a mistake. Accepting what the server says now corrects it."}</strong></p>
      <div className="before-after">
        {seen.before && <Words title="You accepted" about={seen.before.about} inputs={seen.before.inputs} />}
        <Words title="It says now" about={seen.about} inputs={seen.inputs} />
      </div>
      {children}
    </div>
  );
}

function Words({ title, about, inputs }: { title: string; about: string; inputs: ToolInput[] }) {
  return (
    <section>
      <h4>{title}</h4>
      <p className="lines">{visible(about).trim() || "It doesn't say what it does."}</p>
      {inputs.length ? <ul aria-label="What it needs">{inputs.map((input, index) => <Needed key={index} input={input} />)}</ul> : <p className="quiet">It needs nothing.</p>}
    </section>
  );
}

