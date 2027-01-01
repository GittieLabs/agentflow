import type { ReactNode } from "react";
import type { Problem } from "./api";
import type { Editing } from "./edit";

/** The mistakes in one field. */
export function mistakesIn({ opened, preview }: Editing, field: string): Problem[] {
  const file = preview?.files[0]?.file ?? opened?.file;
  return (preview?.problems ?? opened?.problems ?? []).filter((problem) => {
    const setting = problem.setting?.split(".")[0];
    return (problem.file === null || problem.file === file)
      && (setting === "requireApproval" ? "require_approval" : setting) === field;
  });
}

interface Props {
  editing: Editing;
  field: string;
  hint?: ReactNode;
  children: ReactNode;
}

export const fieldId = (field: string) => `field-${field}`;
const notesId = (field: string) => `notes-${field}`;

/** What ties a control to its label, and to the notes below it. */
export function controlFor(editing: Editing, field: string) {
  return {
    id: fieldId(field),
    "aria-describedby": notesId(field),
    "aria-invalid": mistakesIn(editing, field).some(({ severity }) => severity === "error") || undefined,
  };
}

/** A control, with anything there is to say about it below. */
export function Field({ editing, field, hint, children }: Props) {
  const locked = editing.opened?.locked[field];
  return (
    <div className="field">
      {children}
      <div id={notesId(field)} className="notes">
        {hint && <p className="quiet">{hint}</p>}
        {locked && <p className="quiet">{locked}</p>}
        {mistakesIn(editing, field).map((problem, index) => (
          <p key={index} className={problem.severity === "error" ? "mistake" : "quiet"}>
            <span>{problem.message}</span> {problem.fix}
          </p>
        ))}
      </div>
    </div>
  );
}

interface TextProps {
  editing: Editing;
  field: string;
  label: string;
  hint?: ReactNode;
  placeholder?: string;
  list?: string;
}

/** A line of text. Clearing it goes back to the default. */
export function TextField({ editing, field, label, hint, placeholder, list }: TextProps) {
  const value = editing.values[field];
  return (
    <Field editing={editing} field={field} hint={hint}>
      <label htmlFor={fieldId(field)}>{label}</label>
      <input
        {...controlFor(editing, field)} autoComplete="off" placeholder={placeholder} list={list}
        value={value == null ? "" : String(value)} disabled={field in (editing.opened?.locked ?? {})}
        onChange={({ target }) => editing.set({ [field]: target.value || (field === "name" ? "" : null) })}
      />
    </Field>
  );
}
