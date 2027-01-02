/** The form for a tool that calls a web service, or that was chosen from a server. */
import { useRef, useState, type ReactNode } from "react";
import type { Problem, TakenPart } from "./api";
import { isVariable, namesIn, splitAddress, toolName, typedFrom, valueFrom } from "./address";
import { toLimit } from "./AgentFields";
import type { Editing } from "./edit";
import { controlFor, Field, fieldId, mistakesIn, Notes, TextField } from "./Field";
import { useListFocus } from "./focus";
import { addressOf } from "./Manage";
import { At, type Draft, isBeside, NEW, replaced, Rows, useRows } from "./Returns";
import { visible } from "./text";
import { isFromServer } from "./TryTool";

const METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"];
const hasMessage = (method: string) => !["GET", "DELETE"].includes(method);

type Input = Draft & { to: string | null; sent_as: string | null };
interface Always { place: "query" | "header" | "body"; name: string; value: string | number | boolean }
export interface Key { variable: string; place: "header" | "query"; name: string; before: string }

const NEW_INPUT: Input = { ...NEW, to: null, sent_as: null };
export const NEW_KEY: Key = { variable: "", place: "header", name: "", before: "" };
const NEW_PART: TakenPart = { name: "", from: "", each: null };

export function ToolFields(props: { editing: Editing; isNew: boolean }) {
  return isFromServer(props.editing) ? <ServerToolFields editing={props.editing} /> : <WebToolFields {...props} />;
}

/** What people choose about a tool from a server. The rest are the server's words. */
function ServerToolFields({ editing }: { editing: Editing }) {
  const { values, opened } = editing;
  const server = String(opened!.others.server ?? "");
  return (
    <>
      <Names editing={editing} isNew={false} />
      <div className="field">
        <p>From <a href={addressOf("server", server)}>{server}</a>, where it is called <code>{visible(String(opened!.others.tool ?? ""))}</code>.</p>
        <p className="lines asked">{visible(String(values.body ?? "")).trim() || "The server doesn't say what it does."}</p>
        <Notes id="notes-body" hint="These are the server's words, so they can't be changed here." problems={["body", "server", "tool", "schema"].flatMap((field) => mistakesIn(editing, field))} />
      </div>
      <Take editing={editing} />
      <Approval editing={editing} />
      <More title="More" open={mistakesIn(editing, "seconds").length > 0}><Seconds editing={editing} /></More>
    </>
  );
}

function Approval({ editing }: { editing: Editing }) {
  return (
    <Field editing={editing} field="approval" hint="A person then allows or denies each use, whichever agent it is for. Turning this off is also for every agent.">
      <label className="tick">
        <input {...controlFor(editing, "approval")} type="checkbox" checked={editing.values.approval !== false} onChange={({ target }) => editing.set({ approval: target.checked })} />
        Ask before each use
      </label>
    </Field>
  );
}

function WebToolFields({ editing, isNew }: { editing: Editing; isNew: boolean }) {
  const { values } = editing;
  const method = String(values.method ?? "GET");
  const address = String(values.address ?? "");
  const inputs = useRows(editing, "inputs", NEW_INPUT);
  const [moved, setMoved] = useState<"key" | "lost" | null>(null); // What a pasted address had
  const locked = editing.opened?.locked ?? {};

  const settle = (text: string) => {
    const found = splitAddress(text);
    editing.set({ address: found.address });
    if (!found.always.length && !found.keys.length && !found.inputs.length) return;
    if (locked.always || locked.keys || locked.inputs) return setMoved("lost");
    setMoved(found.keys.length ? "key" : null);
    const always = [...(values.always ?? []) as Always[]];
    for (const [name, value] of found.always) {
      const at = always.findIndex((row) => row.place === "query" && row.name === name);
      always.splice(at < 0 ? always.length : at, 1, { place: "query", name, value });
    }
    const keys = (values.keys ?? []) as Key[];
    const added = [...new Set(found.keys)].filter((name) => !keys.some((key) => key.place === "query" && key.name === name));
    editing.set({ always, keys: [...keys, ...added.map((name): Key => ({ ...NEW_KEY, place: "query", name }))] });
    const taken = new Set([...namesIn(found.address), ...inputs.rows.map(({ name }) => name)]);
    const more = found.inputs.map(([there, input]): Input => {
      const name = taken.has(input) ? there : input;
      taken.add(name);
      return { ...NEW_INPUT, name, to: "query", sent_as: there === name ? null : there };
    });
    if (more.length) inputs.set([...inputs.rows, ...more]);
  };

  return (
    <>
      <Names editing={editing} isNew={isNew} />
      <Field editing={editing} field="body" hint="The model reads this to decide when to use it.">
        <label htmlFor={fieldId("body")}>What it does</label>
        <textarea {...controlFor(editing, "body")} rows={3} value={String(values.body ?? "")} onChange={({ target }) => editing.set({ body: target.value })} />
      </Field>
      <div className="field">
        <div className="address">
          <Field editing={editing} field="method">
            <label htmlFor={fieldId("method")}>Method</label>
            <select {...controlFor(editing, "method")} value={method} onChange={({ target }) => editing.set({ method: target.value })}>
              {[...new Set([...METHODS, method])].map((each) => <option key={each}>{each}</option>)}
            </select>
          </Field>
          <AddressField editing={editing} address={address} hint="From the service's documentation. Write {city} where an input goes." onSettle={settle} />
        </div>
        {!locked.inputs && namesIn(address).filter((name) => !inputs.rows.some((row) => row.name === name)).map((name) => (
          <button key={name} type="button" onClick={() => inputs.add(inputs.rows, { ...NEW_INPUT, name })}>Add {name} as an input</button>
        ))}
        <p role="status" className="quiet">{moved === "lost" && "What came after the ? wasn't kept, because those settings have to be changed in the file."}</p>
      </div>
      <Needs {...{ editing, method, address }} kept={inputs} />
      <AlwaysSent editing={editing} method={method} />
      <Keys editing={editing} moved={moved === "key"} />
      <Take editing={editing} />
      <Approval editing={editing} />
      <More title="More" open={mistakesIn(editing, "seconds").length + mistakesIn(editing, "send").length > 0}>
        <Seconds editing={editing} />
        {(hasMessage(method) || values.send === "form") && (
          <Field editing={editing} field="send">
            <label htmlFor={fieldId("send")}>Send as</label>
            <select {...controlFor(editing, "send")} value={String(values.send ?? "json")} onChange={({ target }) => editing.set({ send: target.value })}>
              <option value="json">JSON</option>
              <option value="form">A form</option>
            </select>
          </Field>
        )}
      </More>
    </>
  );
}

/** What can stay closed, unless something in it needs attention. */
function More({ title, open, children }: { title: string; open: boolean; children: ReactNode }) {
  const [chosen, setChosen] = useState(open);
  return (
    <details open={open || chosen} onToggle={({ currentTarget }) => setChosen(currentTarget.open)}>
      <summary>{title}</summary>
      <div className="more">{children}</div>
    </details>
  );
}

export function Names({ editing, isNew, name: called = "Agents know it as", hint = "Letters without accents, numbers, - and _." }: {
  editing: Editing; isNew: boolean; name?: string; hint?: string;
}) {
  const label = String(editing.values.label ?? "");
  const name = String(editing.values.name ?? "");
  const follows = isNew && (!name || name === toolName(label));
  return (
    <>
      <Field editing={editing} field="label">
        <label htmlFor={fieldId("label")}>What it's called</label>
        <input
          {...controlFor(editing, "label")} autoComplete="off" value={label}
          onChange={({ target }) => editing.set({ label: target.value || null, ...(follows && { name: toolName(target.value) }) })}
        />
      </Field>
      <TextField editing={editing} field="name" label={called} hint={hint} />
    </>
  );
}

/** An address, which is taken apart once all of it is there. */
export function AddressField({ editing, address, hint, onSettle }: { editing: Editing; address: string; hint: string; onSettle: (text: string) => void }) {
  // What comes after a ? could have a key in it, so it stays here until it is taken apart
  const [typed, setTyped] = useState<string | null>(null);
  const pasted = useRef(false);
  const settle = (text: string) => {
    setTyped(null);
    onSettle(text);
  };
  const change = (text: string) => {
    if (!text.includes("?")) {
      setTyped(null);
      editing.set({ address: text || null });
    } else if (pasted.current) settle(text);
    else {
      setTyped(text);
      editing.set({ address: text.slice(0, text.indexOf("?")) });
    }
    pasted.current = false;
  };
  return (
    <Field editing={editing} field="address" hint={hint}>
      <label htmlFor={fieldId("address")}>Address</label>
      <input
        {...controlFor(editing, "address")} type="text" inputMode="url" autoComplete="off" spellCheck={false} placeholder="https://"
        value={typed ?? address} disabled={"address" in (editing.opened?.locked ?? {})}
        onPaste={() => { pasted.current = true; }} onChange={({ target }) => change(target.value)}
        onBlur={() => typed !== null && settle(typed)}
      />
    </Field>
  );
}

// ── What it needs ────────────────────────────────────────────────────────────

const INPUT_PLACES = { query: "after the ?", body: "in the message sent", address: "in the address" };

function Needs({ editing, method, address, kept }: {
  editing: Editing; method: string; address: string; kept: ReturnType<typeof useRows<Input>>;
}) {
  const locked = editing.opened?.locked.inputs;
  const inAddress = namesIn(address);
  const extra = (row: Input, change: (row: Input) => void, path: string) => {
    const usual = hasMessage(method) ? "body" : "query";
    const to = row.to ?? usual;
    const there = inAddress.includes(row.name);
    const fixed = there || (!hasMessage(method) && to === "query");
    const why = (part: string) => mistakesIn(editing, "inputs").filter(({ setting }) => setting === `${path}.${part}`);
    return (
      <>
        {fixed ? (
          <div>
            <p className="quiet">{there ? "Goes in the address" : "Goes after the ?"}</p>
            <Notes id={`notes-${path}.to`} problems={why("to")} />
          </div>
        ) : (
          <At editing={editing} path={`${path}.to`} label="Goes">
            {(control) => (
              <select {...control} value={to} disabled={!!locked} onChange={({ target }) => change({ ...row, to: target.value === usual ? null : target.value })}>
                {Object.entries(INPUT_PLACES).filter(([place]) => place === to || place === "query" || (place === "body" && hasMessage(method)))
                  .map(([place, words]) => <option key={place} value={place}>{words}</option>)}
              </select>
            )}
          </At>
        )}
        {(!there || row.sent_as) && (
          <More title="If the service calls it something else" open={!!row.sent_as || why("sent_as").length > 0}>
            <At editing={editing} path={`${path}.sent_as`} label="Name at the service">
              {(control) => (
                <input {...control} autoComplete="off" value={row.sent_as ?? ""} placeholder={row.name} disabled={!!locked}
                  onChange={({ target }) => change({ ...row, sent_as: target.value || null })} />
              )}
            </At>
          </More>
        )}
      </>
    );
  };
  const isShown = (problem: Problem) => isBeside(problem, kept.rows)
    || kept.rows.some((_, index) => ["", ".to", ".sent_as"].some((end) => problem.setting === `inputs.${index}${end}`));
  return (
    <Group editing={editing} field="inputs" title="What it needs" about="The model fills these in each time." isShown={isShown}>
      <Rows editing={editing} field="inputs" one="input" kept={kept} locked={!!locked} extra={extra} />
    </Group>
  );
}

/** Rows of a field, and below them what is wrong but has no control of its own. */
function Group({ editing, field, title, about, isShown, children }: {
  editing: Editing; field: string; title: string; about?: string; isShown: (problem: Problem) => boolean; children: ReactNode;
}) {
  const notes = `notes-${field}`;
  return (
    <div className="field">
      <fieldset aria-describedby={notes} className="returns">
        <legend>{title}</legend>
        {about && <p className="quiet">{about}</p>}
        {children}
        <Notes id={notes} locked={editing.opened?.locked[field]} problems={mistakesIn(editing, field).filter((problem) => !isShown(problem))} />
      </fieldset>
    </div>
  );
}

/** Whether a mistake is at one of these parts of a row, or at the row itself. */
const isAt = ({ setting }: Problem, field: string, rows: unknown[], parts: string[]) => {
  const [first, row, part, ...rest] = setting?.split(".") ?? [];
  return first === field && rows[Number(row)] !== undefined && row !== undefined && !rest.length && (part === undefined || parts.includes(part));
};

/** A list of small rows, each with a Remove button. */
function useSmallRows<Row>(editing: Editing, field: string, fresh: Row) {
  const rows = (editing.values[field] ?? []) as Row[];
  const { list, otherwise, changed } = useListFocus<HTMLUListElement, HTMLButtonElement>();
  const set = (next: Row[]) => editing.set({ [field]: next });
  return {
    rows, set, list, otherwise,
    change: (at: number, row: Row) => set(replaced(rows, at, row)),
    add: () => {
      set([...rows, fresh]);
      changed("added", rows.length);
    },
    remove: (at: number) => {
      set(rows.filter((_, each) => each !== at));
      changed("removed", at);
    },
  };
}

function Small({ called, locked, onRemove, children }: { called: string; locked: boolean; onRemove: () => void; children: ReactNode }) {
  return (
    <li>
      <div role="group" aria-label={called} className="result">
        <div className="above">
          {children}
          {!locked && <span className="move"><button type="button" className="remove" aria-label={`Remove ${called}`} onClick={onRemove}>Remove</button></span>}
        </div>
      </div>
    </li>
  );
}

// ── What is always sent, and keys ────────────────────────────────────────────

const PLACES = { query: "after the ?", header: "as a header", body: "in the message sent" };

function AlwaysSent({ editing, method }: { editing: Editing; method: string }) {
  const { rows, change, add, remove, list, otherwise } = useSmallRows<Always>(editing, "always", { place: "query", name: "", value: "" });
  const locked = !!editing.opened?.locked.always;
  const isJson = editing.values.send !== "form";
  const read = (place: Always["place"], typed: string) => (place === "body" && isJson ? valueFrom(typed) : typed);
  const typed = ({ place, value }: Always) => (place === "body" && isJson ? typedFrom(value) : String(value));
  return (
    <Group editing={editing} field="always" title="Always send" about="The same each time, without asking the model." isShown={(problem) => isAt(problem, "always", rows, ["name", "value", "place"])}>
      {rows.length > 0 && (
        <ul className="choices" ref={list}>
          {rows.map((row, index) => {
            const path = `always.${index}`;
            return (
              <Small key={index} called={row.name || `value ${index + 1}`} locked={locked} onRemove={() => remove(index)}>
                <At editing={editing} path={`${path}.name`} label="Name">
                  {(control) => <input {...control} autoComplete="off" value={row.name} disabled={locked} onChange={({ target }) => change(index, { ...row, name: target.value })} />}
                </At>
                <div className="field">
                  <At editing={editing} path={`${path}.value`} label="Value">
                    {(control) => <input {...control} autoComplete="off" value={typed(row)} disabled={locked} onChange={({ target }) => change(index, { ...row, value: read(row.place, target.value) })} />}
                  </At>
                  {row.place === "body" && typeof row.value !== "string" && (
                    <p className="quiet">This is sent as {typeof row.value === "number" ? "a number" : "yes or no"}. To send it as text, write "{String(row.value)}", with the quotes.</p>
                  )}
                </div>
                <At editing={editing} path={`${path}.place`} label="Goes">
                  {(control) => (
                    <select {...control} value={row.place} disabled={locked} onChange={({ target }) => {
                      const place = target.value as Always["place"];
                      change(index, { ...row, place, value: read(place, String(row.value)) });
                    }}>
                      {Object.entries(PLACES).filter(([place]) => place !== "body" || hasMessage(method) || row.place === "body")
                        .map(([place, words]) => <option key={place} value={place}>{words}</option>)}
                    </select>
                  )}
                </At>
              </Small>
            );
          })}
        </ul>
      )}
      {!locked && <button type="button" ref={otherwise} onClick={add}>Add something to send</button>}
    </Group>
  );
}

const NOT_A_VARIABLE: Problem = {
  severity: "error", message: "Write a variable's name, such as WEATHER_API_KEY, and not the key itself.", file: null, setting: null,
  fix: "The key goes in the file .env, which only this computer has.",
};

export function Keys({ editing, moved, fresh = NEW_KEY, what = "service" }: {
  editing: Editing; moved: boolean; fresh?: Key; what?: "service" | "server";
}) {
  const { rows, change, add, remove, list, otherwise } = useSmallRows<Key>(editing, "keys", fresh);
  // It could be the key itself, so it isn't sent or kept
  const [refused, setRefused] = useState<Record<number, string>>({});
  const locked = !!editing.opened?.locked.keys;
  return (
    <Group
      editing={editing} field="keys" title="Key" isShown={(problem) => isAt(problem, "keys", rows, ["variable", "name", "place", "before"])}
      about={`If the ${what} needs one. Put the key in .env, and only its variable's name here.`}
    >
      <p role="status">{moved && rows.some(({ variable }) => !variable) && "The key in this address wasn't kept. Put it in .env, and its variable's name here."}</p>
      <datalist id="key-headers"><option value="Authorization" /><option value="X-Api-Key" /></datalist>
      {rows.length > 0 && (
        <ul className="choices" ref={list}>
          {rows.map((row, index) => {
            const path = `keys.${index}`;
            const wrong = row.variable ? undefined : refused[index];
            return (
              <Small
                key={index} called={row.variable || `key ${index + 1}`} locked={locked}
                onRemove={() => {
                  setRefused({});
                  remove(index);
                }}
              >
                <At editing={editing} path={`${path}.variable`} label="Variable" instead={wrong ? NOT_A_VARIABLE : undefined}>
                  {(control) => (
                    <input
                      {...control} autoComplete="off" spellCheck={false} value={wrong ?? row.variable} disabled={locked}
                      onChange={({ target }) => {
                        const typed = target.value.trim();
                        const good = !typed || isVariable(typed);
                        setRefused({ ...refused, [index]: good ? "" : typed });
                        change(index, { ...row, variable: good ? typed : "" });
                      }}
                    />
                  )}
                </At>
                <At editing={editing} path={`${path}.place`} label="Goes">
                  {(control) => (
                    <select {...control} value={row.place} disabled={locked} onChange={({ target }) => {
                      const place = target.value as Key["place"];
                      change(index, { ...row, place, before: place === "query" ? "" : row.before });
                    }}>
                      <option value="header">as a header</option>
                      <option value="query">after the ?</option>
                    </select>
                  )}
                </At>
                <At editing={editing} path={`${path}.name`} label="Its name there">
                  {(control) => (
                    <input
                      {...control} autoComplete="off" list={row.place === "header" ? "key-headers" : undefined} value={row.name} disabled={locked}
                      onChange={({ target: { value: name } }) => change(index, {
                        ...row, name, before: row.place === "header" && name.toLowerCase() === "authorization" && !row.before ? "Bearer " : row.before })}
                    />
                  )}
                </At>
                {(row.place === "header" || row.before) && (
                  <At editing={editing} path={`${path}.before`} label="Text before it">
                    {(control) => <input {...control} autoComplete="off" value={row.before} disabled={locked} onChange={({ target }) => change(index, { ...row, before: target.value })} />}
                  </At>
                )}
              </Small>
            );
          })}
        </ul>
      )}
      {!locked && <button type="button" ref={otherwise} onClick={add}>Add a key</button>}
    </Group>
  );
}

// ── What it gives back ───────────────────────────────────────────────────────

type Taking = TakenPart & { spare?: TakenPart["each"] };

function Take({ editing }: { editing: Editing }) {
  const given = (editing.values.take ?? []) as TakenPart[];
  const [before, setBefore] = useState<TakenPart[]>([]); // Before the whole answer was chosen
  const [spare, setSpare] = useState<Record<number, TakenPart["each"]>>({}); // The parts of items, before all of each was
  const { list, otherwise, changed } = useListFocus<HTMLUListElement, HTMLInputElement>();
  const locked = editing.opened?.locked.take;
  const set = (next: Taking[]) => editing.set({ take: next.length ? next : null });
  const add = (to: TakenPart[]) => {
    set([...to, NEW_PART]);
    changed("added", to.length);
  };
  const isShown = (problem: Problem) => {
    const [, row, part, ...rest] = problem.setting?.split(".") ?? [];
    const each = given[Number(row)]?.each;
    return isAt(problem, "take", given, ["name", "from", "each"])
      || (part === "each" && !!each && isAt({ ...problem, setting: ["each", ...rest].join(".") }, "each", each, ["name", "from"]));
  };
  return (
    <Group editing={editing} field="take" title="Gives back" isShown={isShown}>
      {!locked && (
        <div>
          <label className="tick">
            <input type="radio" name="take" ref={otherwise} checked={!given.length} onChange={() => {
              setBefore(given);
              set([]);
            }} />
            The whole answer
          </label>
          <label className="tick">
            <input type="radio" name="take" checked={given.length > 0} onChange={() => (before.length ? set(before) : add([]))} />
            Parts of it
          </label>
        </div>
      )}
      {given.length > 0 && <p className="quiet">The model reads only these. If one isn't in an answer, the tool fails and says which.</p>}
      {given.length > 0 && (
        <ul className="choices" ref={list}>
          {given.map((row, index) => {
            const called = row.name || `part ${index + 1}`;
            const path = `take.${index}`;
            const change = (next: TakenPart) => set(replaced(given, index, next));
            return (
              <Small key={index} called={called} locked={false} onRemove={() => {
                setSpare({});
                set(given.filter((_, each) => each !== index));
                changed("removed", index);
              }}>
                <Place editing={editing} path={path} row={row} where="Where it is in the answer" onChange={(next) => change({ ...row, ...next })} />
                <At editing={editing} path={`${path}.each`} label="Take">
                  {(control) => (
                    <select {...control} value={row.each ? "parts" : "all"} onChange={({ target }) => {
                      if (target.value === "parts") return change({ ...row, each: spare[index] ?? [{ name: "", from: "" }] });
                      setSpare({ ...spare, [index]: row.each });
                      change({ ...row, each: null });
                    }}>
                      <option value="all">all of it</option>
                      <option value="parts">parts of each item in a list</option>
                    </select>
                  )}
                </At>
                {row.each && <Each editing={editing} path={`${path}.each`} called={called} parts={row.each} onChange={(each) => change({ ...row, each })} />}
              </Small>
            );
          })}
        </ul>
      )}
      {given.length > 0 && <button type="button" onClick={() => add(given)}>Add a part</button>}
    </Group>
  );
}

function Place({ editing, path, row, where, onChange }: {
  editing: Editing; path: string; row: { name: string; from: string }; where: string; onChange: (changes: { name?: string; from?: string }) => void;
}) {
  return (
    <>
      <At editing={editing} path={`${path}.name`} label="Name">
        {(control) => <input {...control} autoComplete="off" value={row.name} onChange={({ target }) => onChange({ name: target.value })} />}
      </At>
      <At editing={editing} path={`${path}.from`} label={where}>
        {(control) => <input {...control} autoComplete="off" spellCheck={false} value={row.from} onChange={({ target }) => onChange({ from: target.value })} />}
      </At>
    </>
  );
}

/** The parts of each item in a list. */
function Each({ editing, path, called, parts, onChange }: {
  editing: Editing; path: string; called: string; parts: NonNullable<TakenPart["each"]>; onChange: (parts: NonNullable<TakenPart["each"]> | null) => void;
}) {
  const { list, changed } = useListFocus<HTMLUListElement>();
  return (
    <div className="each">
      <ul className="parts" ref={list}>
        {parts.map((part, index) => (
          <Small key={index} called={`${part.name || `part ${index + 1}`} in ${called}`} locked={false} onRemove={() => {
            const left = parts.filter((_, each) => each !== index);
            onChange(left.length ? left : null);
            changed("removed", index);
          }}>
            <Place editing={editing} path={`${path}.${index}`} row={part} where="Where it is in an item" onChange={(next) => onChange(replaced(parts, index, { ...part, ...next }))} />
          </Small>
        ))}
      </ul>
      <button type="button" aria-label={`Add a part to ${called}`} onClick={() => {
        onChange([...parts, { name: "", from: "" }]);
        changed("added", parts.length);
      }}>Add a part</button>
    </div>
  );
}

function Seconds({ editing }: { editing: Editing }) {
  const value = editing.values.seconds ?? null;
  const [typed, setTyped] = useState(""); // As it was typed, since "1.0" is the same number as "1"
  return (
    <Field editing={editing} field="seconds">
      <label htmlFor={fieldId("seconds")}>Time limit, in seconds</label>
      <input
        {...controlFor(editing, "seconds")} inputMode="numeric" autoComplete="off" placeholder="30 (default)"
        value={toLimit(typed) === value ? typed : String(value ?? "")}
        onChange={({ target }) => {
          setTyped(target.value);
          editing.set({ seconds: toLimit(target.value) });
        }}
      />
    </Field>
  );
}
