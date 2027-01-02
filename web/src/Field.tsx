import type { ReactNode } from "react";
import type { Problem } from "./api";
import type { Editing } from "./edit";

/** What is wrong with the thing being edited, but not with others. */
export function ownProblems({ kind, opened, preview }: Editing): Problem[] {
  if (kind === "server") {
    // Those of its tools are in other files, and say which row they are about
    const own = opened?.file ?? preview?.files.find(({ file }) => file.endsWith(".server.md"))?.file;
    return (preview?.problems ?? opened?.problems ?? []).filter(({ file, setting }) => file === null || file === own || setting?.startsWith("tools."));
  }
  const file = preview?.files[0]?.file ?? opened?.file;
  return (preview?.problems ?? opened?.problems ?? []).filter((problem) => problem.file === null || problem.file === file);
}

/** The mistakes in one field. */
export function mistakesIn(editing: Editing, field: string): Problem[] {
  return ownProblems(editing).filter((problem) => {
    const setting = problem.setting?.split(".")[0];
    return (setting === "requireApproval" ? "require_approval" : setting) === field;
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
  return (
    <div className="field">
      {children}
      <Notes id={notesId(field)} hint={hint} locked={editing.opened?.locked[field]} problems={mistakesIn(editing, field)} />
    </div>
  );
}

interface NotesProps {
  id: string;
  hint?: ReactNode;
  /** Why it can't be changed. */
  locked?: string;
  problems: Pick<Problem, "severity" | "message" | "fix">[];
}

/** What there is to say about a control. */
export function Notes({ id, hint, locked, problems }: NotesProps) {
  return (
    <div id={id} className="notes">
      {hint && <p className="quiet">{hint}</p>}
      {locked && <p className="quiet">{locked}</p>}
      {problems.map((problem, index) => (
        <p key={index} className={problem.severity === "error" ? "mistake" : "quiet"}>
          <span>{problem.message}</span> {problem.fix}
        </p>
      ))}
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
