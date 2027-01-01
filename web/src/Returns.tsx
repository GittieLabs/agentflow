/** What an agent gives back: text, or named results. Its rows of kinds are used for what a tool needs, too. */
import { useState, type ReactNode } from "react";
import type { Problem, ResultConfig, ResultKind, ResultPart, ResultValues } from "./api";
import type { Editing } from "./edit";
import { fieldId, mistakesIn, Notes } from "./Field";
import { moved, useListFocus } from "./focus";

export const KINDS: Record<ResultKind, string> = {
  text: "Text", choice: "One of a list", "yes or no": "Yes or no", number: "Number", list: "List",
};

/** A result as the form has it, with the parts it had before each item became text. */
export type Draft = ResultValues & { spare?: ResultPart[] };

const NEW_PART: ResultPart = { name: "", kind: "text", about: "", choices: [], optional: false };
export const NEW: Draft = { ...NEW_PART, each: null, was: null };

const fitPart = <Part extends ResultPart>(part: Part): Part => ({ ...part, choices: part.kind === "choice" ? part.choices : [] });
/** Only what belongs to each one's kind. The form keeps the rest, in case the kind is changed back. */
const fit = <Row extends Draft>(drafts: Row[]) => drafts.map(({ spare: _, ...row }) => (
  { ...fitPart(row), each: row.kind === "list" && row.each ? row.each.map(fitPart) : null }));

export const replaced = <Item,>(list: Item[], at: number, item: Item) => list.map((each, index) => (index === at ? item : each));

/** The rows of a field, with what its file can't keep. */
export function useRows<Row extends Draft>(editing: Editing, field: string, fresh: Row) {
  const given = (editing.values[field] ?? []) as Row[];
  const [kept, setKept] = useState<Row[]>([]);
  // What the form kept is used only while it is of these rows, and not of others from a newer file
  const rows = JSON.stringify(fit(kept)) === JSON.stringify(given) ? kept : given;
  const { list, otherwise, changed } = useListFocus<HTMLUListElement, HTMLInputElement>();
  const set = (next: Row[]) => {
    setKept(next);
    editing.set({ [field]: fit(next) });
  };
  const add = (to: Row[], row: Row = fresh) => {
    set([...to, row]);
    changed("added", to.length);
  };
  return { rows, set, add, list, otherwise, changed };
}

interface RowsProps<Row extends Draft> {
  editing: Editing;
  field: string;
  /** What one of them is called, such as "result". */
  one: string;
  kept: ReturnType<typeof useRows<Row>>;
  locked: boolean;
  /** What else there is to choose about one. */
  extra?: (row: Row, change: (row: Row) => void, path: string) => ReactNode;
}

/** Rows that each have a name, a kind and what it is. */
export function Rows<Row extends Draft>({ editing, field, one, kept: { rows, set, add, list, changed }, locked, extra }: RowsProps<Row>) {
  return (
    <>
      {rows.length > 0 && (
        <ul className="choices" ref={list}>
          {rows.map((row, index) => {
            const called = row.name || `${one} ${index + 1}`;
            const change = (next: Row) => set(replaced(rows, index, next));
            return (
              <Result
                key={index} path={`${field}.${index}`} {...{ editing, row, called, locked }}
                onChange={(next) => change(next as Row)} extra={extra?.(row, change, `${field}.${index}`)}
                buttons={!locked && (
                  <Buttons
                    called={called} at={index} of={rows.length}
                    onMove={(by) => {
                      set(moved(rows, index, index + by));
                      changed(by < 0 ? "up" : "down", index + by);
                    }}
                    onRemove={() => {
                      set(rows.filter((_, each) => each !== index));
                      changed("removed", index);
                    }}
                  />
                )}
              />
            );
          })}
        </ul>
      )}
      {!locked && <button type="button" onClick={() => add(rows)}>Add {/^[aeiou]/.test(one) ? "an" : "a"} {one}</button>}
    </>
  );
}

export function Returns({ editing }: { editing: Editing }) {
  const kept = useRows(editing, "returns", NEW);
  const [before, setBefore] = useState<Draft[]>([]); // Before the agent was made to give back text
  const { rows, set, add, otherwise } = kept;
  const locked = editing.opened?.locked.returns;
  const name = () => {
    if (rows.length) return;
    if (before.length) set(before);
    else add([]);
  };
  const several = rows.length > 1;
  const notes = "notes-returns";
  return (
    <div className="field">
      <fieldset aria-describedby={notes} className="returns">
        <legend>Gives back</legend>
        {(!locked || rows.length > 0) && (
          <div>
            <label className="tick">
              <input
                type="radio" name="returns" ref={otherwise} checked={!rows.length} disabled={!!locked}
                onChange={() => {
                  setBefore(rows);
                  set([]);
                }}
              />
              Text, as it writes it
            </label>
            <label className="tick">
              <input type="radio" name="returns" checked={rows.length > 0} disabled={!!locked} onChange={name} />
              Named results
            </label>
          </div>
        )}
        {rows.length > 0 && <p className="quiet">Later steps of a workflow can use each of these by itself.</p>}
        {several && <p className="quiet">The model makes them in this order, so put reasons before a decision.</p>}
        {rows.length > 0 && <Rows editing={editing} field="returns" one="result" kept={kept} locked={!!locked} />}
        <Notes id={notes} locked={locked} problems={mistakesIn(editing, "returns").filter((problem) => !isBeside(problem, rows))} />
      </fieldset>
    </div>
  );
}

/** Whether a mistake is shown at one of the controls. */
export function isBeside({ setting }: Problem, rows: Draft[]): boolean {
  const [, row, field, part, partField] = setting?.split(".") ?? [];
  const at = rows[Number(row)];
  const holds = (found: ResultPart | undefined, name: string | undefined) => !!found && (
    ["name", "kind", "about"].includes(name!) || (name === "choices" && found.kind === "choice"));
  if (field !== "each") return holds(at, field);
  return at?.kind === "list" && (part === undefined || holds(at.each?.[Number(part)], partField));
}

interface ButtonsProps {
  called: string;
  at: number;
  of: number;
  onMove: (by: number) => void;
  onRemove: () => void;
}

export function Buttons({ called, at, of, onMove, onRemove }: ButtonsProps) {
  return (
    <span className="move">
      {of > 1 && (
        <>
          <button type="button" aria-label={`Move ${called} up`} disabled={at === 0} onClick={() => onMove(-1)}>↑</button>
          <button type="button" aria-label={`Move ${called} down`} disabled={at === of - 1} onClick={() => onMove(1)}>↓</button>
        </>
      )}
      <button type="button" className="remove" aria-label={`Remove ${called}`} onClick={onRemove}>Remove</button>
    </span>
  );
}

interface RowProps<Row> {
  editing: Editing;
  /** Where it is, as mistakes have it. */
  path: string;
  /** Its name, or its place while it has none. */
  called: string;
  row: Row;
  locked: boolean;
  buttons: ReactNode;
  onChange: (row: Row) => void;
}

function Result({ editing, path, called, row, locked, onChange, buttons, extra }: RowProps<Draft> & { extra?: ReactNode }) {
  const { list, otherwise, changed } = useListFocus<HTMLUListElement, HTMLSelectElement>();
  const parts = row.each ?? [];
  const set = (next: ResultPart[]) => onChange({ ...row, each: next.length ? next : null });
  const add = () => {
    set([...parts, NEW_PART]);
    changed("added", parts.length);
  };
  const choose = (several: boolean) => {
    if (!several) onChange({ ...row, each: null, spare: parts });
    // The focus stays, as the choice can be made by typing, and the rest of it would go elsewhere
    else onChange({ ...row, each: row.spare?.length ? row.spare : [NEW_PART] });
  };
  return (
    <Row {...{ editing, path, called, row, locked, onChange, buttons }} kinds={Object.keys(KINDS) as ResultKind[]}>
      {row.kind === "list" && (
        <>
          <At {...{ editing }} path={`${path}.each`} label="Each item is">
            {(control) => (
              <select {...control} ref={otherwise} value={parts.length ? "parts" : "text"} disabled={locked} onChange={({ target }) => choose(target.value === "parts")}>
                <option value="text">Text</option>
                <option value="parts">Several named parts</option>
              </select>
            )}
          </At>
          {parts.length > 0 && (
            <ul className="parts" ref={list}>
              {parts.map((part, index) => {
                const partCalled = `${part.name || `part ${index + 1}`} in ${called}`;
                return (
                  <Row
                    key={index} {...{ editing, locked }} path={`${path}.each.${index}`} called={partCalled} row={part}
                    kinds={(Object.keys(KINDS) as ResultKind[]).filter((kind) => kind !== "list")}
                    onChange={(next) => set(replaced(parts, index, next))}
                    buttons={!locked && (
                      <Buttons
                        called={partCalled} at={index} of={parts.length}
                        onMove={(by) => {
                          set(moved(parts, index, index + by));
                          changed(by < 0 ? "up" : "down", index + by);
                        }}
                        onRemove={() => {
                          set(parts.filter((_, each) => each !== index));
                          changed("removed", index);
                        }}
                      />
                    )}
                  />
                );
              })}
            </ul>
          )}
          {parts.length > 0 && !locked && <button type="button" aria-label={`Add a part to ${called}`} onClick={add}>Add a part</button>}
        </>
      )}
      {extra}
    </Row>
  );
}

/** What a result and a part have in common. */
function Row<Part extends ResultPart>({ editing, path, called, row, locked, onChange, buttons, kinds, children }: RowProps<Part> & {
  kinds: ResultKind[];
  children?: ReactNode;
}) {
  return (
    <li>
      <div role="group" aria-label={called} className="result">
        <div className="above">
          <At {...{ editing }} path={`${path}.name`} label="Name">
            {(control) => (
              <input {...control} autoComplete="off" value={row.name} disabled={locked} onChange={({ target }) => onChange({ ...row, name: target.value })} />
            )}
          </At>
          <At {...{ editing }} path={`${path}.kind`} label="Kind">
            {(control) => (
              <select {...control} value={row.kind} disabled={locked} onChange={({ target }) => onChange({ ...row, kind: target.value as ResultKind })}>
                {kinds.map((kind) => <option key={kind} value={kind}>{KINDS[kind]}</option>)}
              </select>
            )}
          </At>
          {buttons}
        </div>
        {row.kind === "choice" && (
          <At {...{ editing }} path={`${path}.choices`} label="Choices, one on each line">
            {(control) => <ChoiceLines control={control} choices={row.choices} locked={locked} onChange={(choices) => onChange({ ...row, choices })} />}
          </At>
        )}
        <At {...{ editing }} path={`${path}.about`} label="What it is">
          {(control) => (
            <input {...control} autoComplete="off" value={row.about} disabled={locked} onChange={({ target }) => onChange({ ...row, about: target.value })} />
          )}
        </At>
        <label className="tick">
          <input type="checkbox" checked={row.optional} disabled={locked} onChange={() => onChange({ ...row, optional: !row.optional })} />
          Can be left out
        </label>
        {children}
      </div>
    </li>
  );
}

const toChoices = (typed: string) => typed.split("\n").map((line) => line.trim()).filter(Boolean);

function ChoiceLines({ control, choices, locked, onChange }: {
  control: Control; choices: string[]; locked: boolean; onChange: (choices: string[]) => void;
}) {
  const [typed, setTyped] = useState(""); // As it was typed, since a new line has nothing on it yet
  const same = JSON.stringify(toChoices(typed)) === JSON.stringify(choices);
  return (
    <textarea
      {...control} rows={3} value={same ? typed : choices.join("\n")} disabled={locked}
      onChange={({ target }) => {
        setTyped(target.value);
        onChange(toChoices(target.value));
      }}
    />
  );
}

interface Control {
  id: string;
  "aria-describedby": string;
  "aria-invalid": true | undefined;
}

/** A control with its label, and the mistakes at its place. */
export function At({ editing, path, label, instead, children }: {
  editing: Editing;
  path: string;
  label: string;
  /** What is wrong that only the page knows, which comes first. */
  instead?: Problem;
  children: (control: Control) => ReactNode;
}) {
  const field = path.split(".")[0]!;
  // What is wrong with all of a row is at its name
  const isHere = (setting: string | null) => setting === path || (field !== "returns" && `${setting}.name` === path);
  const problems = instead ? [instead] : mistakesIn(editing, field).filter(({ setting }) => isHere(setting));
  const notes = `notes-${path}`;
  const wrong = problems.some(({ severity }) => severity === "error") || undefined;
  return (
    <div className="field">
      <label htmlFor={fieldId(path)}>{label}</label>
      {children({ id: fieldId(path), "aria-describedby": notes, "aria-invalid": wrong })}
      <Notes id={notes} problems={problems} />
    </div>
  );
}

export const inShort = ({ kind, optional }: { kind: ResultKind | null; optional: boolean }) => `${kind ? KINDS[kind] : "Another type"}${optional ? ", can be left out" : ""}`;

/** The same, where nothing can be changed. */
export function GivesBack({ results }: { results: ResultConfig[] }) {
  return (
    <ul aria-label="Gives back">
      {results.map((result) => (
        <li key={result.name}>
          <strong>{result.name}</strong> {inShort(result)}
          {result.about && <p className="lines">{result.about}</p>}
          {result.choices.length > 0 && <p className="quiet">{result.choices.join(", ")}</p>}
          {result.each && (
            <p className="quiet">Each item has: {result.each.map((part) => `${part.name} (${inShort(part)})`).join(", ")}</p>
          )}
        </li>
      ))}
    </ul>
  );
}
