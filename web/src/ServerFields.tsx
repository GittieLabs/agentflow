/** The form for an MCP server. */
import { splitAddress } from "./address";
import { useState } from "react";
import { ChooseTools } from "./ChooseTools";
import type { Editing } from "./edit";
import { controlFor, Field, fieldId } from "./Field";
import { useLook } from "./look";
import { AddressField, type Key, Keys, Names, NEW_KEY } from "./ToolFields";

const FIRST_KEY: Key = { variable: "", place: "header", name: "Authorization", before: "Bearer " };
export const SETTINGS_FILE = "agentflow.yaml";

export function ServerFields({ editing, isNew }: { editing: Editing; isNew: boolean }) {
  const { values, edit, opened } = editing;
  const [moved, setMoved] = useState(false); // Whether a pasted address had a key
  const isProgram = opened!.file === SETTINGS_FILE;
  const address = String(values.address ?? "");
  const keys = (values.keys ?? []) as Key[];
  const { tools: _, ...changes } = edit.changes; // What was chosen makes no difference to what is there
  const looking = useLook({ edit: { ...edit, changes } }, JSON.stringify([address, keys]));
  const missing = isProgram ? "" : !address.trim() ? "Write its address first." : !values.name ? "Say what it's called first." : "";

  const settle = (text: string) => {
    const found = splitAddress(text);
    const rest = [
      new URLSearchParams(found.always).toString(), ...found.inputs.map(([name, input]) => `${encodeURIComponent(name)}={${input}}`),
    ].filter(Boolean).join("&");
    const added = [...new Set(found.keys)].filter((name) => !keys.some((key) => key.place === "query" && key.name === name));
    setMoved(added.length > 0);
    editing.set({
      address: `${found.address}${rest && `?${rest}`}`,
      ...(added.length > 0 && !opened!.locked.keys && { keys: [...keys, ...added.map((name): Key => ({ ...NEW_KEY, place: "query", name }))] }),
    });
  };
  return (
    <>
      {isProgram ? <p>{opened!.locked.address}</p> : (
        <>
          <Names editing={editing} isNew={isNew} name="Short name" hint="Letters without accents, numbers, - and _. The names of its tools start with it." />
          <AddressField editing={editing} address={address} hint="From the server's documentation. It often ends in /mcp." onSettle={settle} />
          <Keys editing={editing} moved={moved} fresh={FIRST_KEY} what="server" />
        </>
      )}
      <ChooseTools editing={editing} looking={looking} missing={missing} />
      {!isProgram && (
        <Field editing={editing} field="body" hint="For people. The model doesn't read them.">
          <label htmlFor={fieldId("body")}>Notes</label>
          <textarea {...controlFor(editing, "body")} rows={2} value={String(values.body ?? "")} onChange={({ target }) => editing.set({ body: target.value })} />
        </Field>
      )}
    </>
  );
}
