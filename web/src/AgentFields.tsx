import { useState } from "react";
import type { Choices, Values } from "./api";
import type { Editing } from "./edit";
import { Field, fieldId, controlFor, TextField } from "./Field";
import { moved, useListFocus } from "./focus";
import { addressOf } from "./Manage";
import { Markdown } from "./Markdown";
import { Returns } from "./Returns";
import { asText } from "./text";

const asList = (value: unknown) => (Array.isArray(value) ? value.map(String) : []);
const without = (list: string[], name: string) => list.filter((each) => each !== name);

export function AgentFields({ editing, choices }: { editing: Editing; choices: Choices }) {
  return (
    <>
      <TextField editing={editing} field="name" label="Name" />
      <TextField editing={editing} field="description" label="Description" hint="Shown where people choose what to run. In a domain, a model reads it too." />
      <Body editing={editing} label="Instructions" hint="What the model is told to do. Write {{topic}} to ask for a value when it runs." />
      <Returns editing={editing} />
      <Model editing={editing} choices={choices} />
      <Tools editing={editing} choices={choices} />
      <SharedText editing={editing} choices={choices} />
      <fieldset>
        <legend>Limits</legend>
        <div className="limits">
          <Limit editing={editing} choices={choices} field="max_tokens" label="Longest reply, in tokens" />
          <Limit editing={editing} choices={choices} field="max_tool_rounds" label="Rounds of tool use" />
          <Limit editing={editing} choices={choices} field="max_total_tokens" label="Total tokens" />
          <Limit editing={editing} choices={choices} field="max_seconds" label="Time, in seconds" />
        </div>
      </fieldset>
      <OtherSettings values={editing.opened!.others} />
    </>
  );
}

/** Settings that have no field. */
export function OtherSettings({ values }: { values: Values }) {
  const others = Object.entries(values);
  if (!others.length) return null;
  return (
    <section aria-label="Other settings">
      <h3>Other settings</h3>
      <p className="quiet">These are kept as they are. To change them, edit the file.</p>
      <dl>
        {others.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{asText(value)}</dd></div>)}
      </dl>
    </section>
  );
}

/** A large text box, with a formatted preview. */
export function Body({ editing, label, hint }: { editing: Editing; label: string; hint?: string }) {
  const [formatted, setFormatted] = useState(false);
  const text = String(editing.values.body ?? "");
  return (
    <Field editing={editing} field="body" hint={hint}>
      <div className="above">
        <label htmlFor={fieldId("body")}>{label}</label>
        <button type="button" className="plain" onClick={() => setFormatted(!formatted)}>
          {formatted ? "Edit the text" : "Show formatted"}
        </button>
      </div>
      {formatted
        ? <div className="formatted">{text.trim() ? <Markdown text={text} /> : <p className="quiet">There is no text yet.</p>}</div>
        : (
          <textarea
            {...controlFor(editing, "body")} rows={14} value={text} readOnly={"body" in editing.opened!.locked}
            onChange={({ target }) => editing.set({ body: target.value })}
          />
        )}
    </Field>
  );
}

function Model({ editing, choices }: { editing: Editing; choices: Choices }) {
  const { defaults, providers, models } = choices;
  const chosen = String(editing.values.provider ?? "");
  const used = chosen || String(defaults.provider ?? "");
  const unusable = providers.filter(({ why_not }) => why_not);
  const known = providers.some(({ name }) => name === chosen) || !chosen;
  const isDefault = used === defaults.provider && defaults.model;
  return (
    <fieldset>
      <legend>Model</legend>
      <Field
        editing={editing} field="provider"
        hint={unusable.length > 0 && (
          <details>
            <summary>Why some can't be chosen</summary>
            {unusable.map(({ name, why_not }) => <p key={name}>{why_not}</p>)}
          </details>
        )}
      >
        <label htmlFor={fieldId("provider")}>Provider</label>
        <select
          {...controlFor(editing, "provider")} value={chosen} disabled={"provider" in editing.opened!.locked}
          onChange={({ target }) => editing.set({ provider: target.value || null })}
        >
          <option value="">{defaults.provider ? `Project default (${defaults.provider})` : "Choose a provider"}</option>
          {!known && <option value={chosen}>{chosen}</option>}
          {providers.map(({ name, why_not }) => (
            <option key={name} value={name} disabled={why_not !== null && name !== chosen}>{name}</option>
          ))}
        </select>
      </Field>
      <TextField
        editing={editing} field="model" label="Model name" list="models"
        placeholder={isDefault ? `${defaults.model} (default)` : "Such as the name in the provider's documentation"}
      />
      <datalist id="models">{(models[used] ?? []).map((name) => <option key={name} value={name} />)}</datalist>
    </fieldset>
  );
}

function Tools({ editing, choices }: { editing: Editing; choices: Choices }) {
  const chosen = asList(editing.values.tools);
  const asking = asList(editing.values.require_approval);
  const known = new Set(choices.tools.map(({ name }) => name));
  const missing = [...new Set([...chosen, ...asking])].filter((name) => !known.has(name))
    .map((name) => ({ name, label: name, description: "This tool doesn't exist.", kind: null, always_asks: false }));
  const tools = [...choices.tools, ...missing];
  const locked = "tools" in editing.opened!.locked || "require_approval" in editing.opened!.locked;
  return (
    <Field editing={editing} field="require_approval">
      <Field editing={editing} field="tools">
        <fieldset aria-describedby="notes-tools notes-require_approval">
          <legend>Tools</legend>
          {!tools.length && <p>This project has no tools yet. Make one under “New tool”.</p>}
          <ul className="choices">
            {tools.map(({ name, label, description, kind, always_asks }) => {
              const used = chosen.includes(name);
              const asks = always_asks || asking.includes(name);
              return (
                <li key={name}>
                  <label>
                    <input
                      type="checkbox" checked={used} disabled={locked} aria-label={label}
                      onChange={() => editing.set(used
                        ? { tools: without(chosen, name), require_approval: without(asking, name) }
                        : { tools: [...chosen, name] })}
                    />
                    <span><strong>{label}</strong>{description && <span className="lines">{description}</span>}</span>
                  </label>
                  {kind && <a className="about-tool" href={addressOf("tool", name)} aria-label={`About ${label}`}>About this tool</a>}
                  {(used || asking.includes(name)) && (
                    <label className="ask">
                      <input
                        type="checkbox" checked={asks} disabled={locked || always_asks}
                        aria-label={`Ask before using ${label}`}
                        onChange={() => editing.set({ require_approval: asks ? without(asking, name) : [...asking, name] })}
                      />
                      <span>
                        Ask a person before each use
                        {always_asks && (
                          <span className="quiet">. {kind === "web" || kind === "server" ? "This is set on the tool, so it can't be turned off here." : "This is set in the tool's code, so it can't be turned off."}</span>
                        )}
                      </span>
                    </label>
                  )}
                </li>
              );
            })}
          </ul>
        </fieldset>
      </Field>
    </Field>
  );
}

export function SharedText({ editing, choices, about = "Added after the instructions, in this order." }: { editing: Editing; choices: Choices; about?: string }) {
  const chosen = asList(editing.values.context_files);
  const { list, changed } = useListFocus<HTMLUListElement>();
  const label = (name: string) => choices.texts.find((text) => text.name === name)?.label ?? name;
  const unused = choices.texts.filter(({ name }) => !chosen.includes(name));
  const locked = "context_files" in editing.opened!.locked;

  const move = (from: number, by: number) => {
    editing.set({ context_files: moved(chosen, from, from + by) });
    changed(by < 0 ? "up" : "down", from + by);
  };
  return (
    <Field editing={editing} field="context_files">
      <fieldset aria-describedby="notes-context_files">
        <legend>Shared text</legend>
        <p className="quiet">{about}</p>
        {!chosen.length && !unused.length && <p>There is no shared text yet.</p>}
        <ul className="choices" ref={list}>
          {[...chosen, ...unused.map(({ name }) => name)].map((name) => {
            const place = chosen.indexOf(name);
            return (
              <li key={name} className="ordered">
                <label>
                  <input
                    type="checkbox" checked={place >= 0} disabled={locked} aria-label={label(name)}
                    onChange={() => editing.set({
                      context_files: place >= 0 ? without(chosen, name) : [...chosen, name] })}
                  />
                  <strong>{label(name)}</strong>
                </label>
                {place >= 0 && chosen.length > 1 && !locked && (
                  <span className="move">
                    <button type="button" aria-label={`Move ${label(name)} up`} disabled={place === 0} onClick={() => move(place, -1)}>↑</button>
                    <button
                      type="button" aria-label={`Move ${label(name)} down`} disabled={place === chosen.length - 1}
                      onClick={() => move(place, 1)}
                    >↓</button>
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      </fieldset>
    </Field>
  );
}

/** Anything but a number is sent as it is, and the answer says what is wrong with it. */
export function toLimit(typed: string): number | string | null {
  const text = typed.trim();
  return !text ? null : /^\d{1,15}(\.\d+)?$/.test(text) ? Number(text) : text;
}

function Limit({ editing, choices, field, label }: { editing: Editing; choices: Choices; field: string; label: string }) {
  const value = editing.values[field] ?? null;
  const [typed, setTyped] = useState(""); // As it was typed, since "1.0" is the same number as "1"
  const normal = choices.defaults[field];
  return (
    <Field editing={editing} field={field}>
      <label htmlFor={fieldId(field)}>{label}</label>
      <input
        {...controlFor(editing, field)} inputMode="numeric" autoComplete="off" value={toLimit(typed) === value ? typed : String(value ?? "")}
        placeholder={normal == null ? "No limit" : `${Number(normal).toLocaleString("en-US")} (default)`}
        disabled={field in editing.opened!.locked}
        onChange={({ target }) => {
          setTyped(target.value);
          editing.set({ [field]: toLimit(target.value) });
        }}
      />
    </Field>
  );
}
