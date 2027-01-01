/** An edit that hasn't been saved. It is kept for the tab, so that loading the page again doesn't lose it. */
import { useCallback, useEffect, useRef, useState } from "react";
import {
  asApiError, call, type ApiError, type Edit, type Editable, type EditKind, type EditStart, type Preview, type Values,
} from "./api";

import { FIRST_STEP } from "./steps";

const PREFIX = "edit:";
const CHECK_AFTER = 400; // Milliseconds since the last key press

type Kept = { hash: string | null; changes: Values };

function readKept(address: string): Kept | null {
  try {
    return JSON.parse(sessionStorage.getItem(PREFIX + address) ?? "null");
  } catch {
    return null;
  }
}

/** Whether something has unsaved changes in this tab. */
export const hasUnsaved = (address: string) => readKept(address) !== null;

const isUnset = (value: unknown) => value == null || value === "" || (Array.isArray(value) && !value.length);
const isSame = (one: unknown, other: unknown) =>
  JSON.stringify(one) === JSON.stringify(other) || (isUnset(one) && isUnset(other));

export interface Editing {
  kind: EditKind;
  opened: Editable | null;
  /** What the form shows: the file's values, with the changes. */
  values: Values;
  edit: Edit;
  dirty: boolean;
  set: (changes: Values) => void;
  preview: Preview | null;
  /** Whether the preview is of the form as it is now. */
  checked: boolean;
  /** Whether the file has changed since editing began. */
  conflict: boolean;
  problem: ApiError | null;
  reapply: () => Promise<void>;
  discard: () => Promise<void>;
  save: () => Promise<string | null>;
}

/** What something new starts with. */
const fresh = (kind: EditKind, start: EditStart): Values =>
  (kind === "workflow" && start.source === "new" ? { steps: FIRST_STEP } : {});

/** Start or continue an edit. Give the component a key, so that each one starts afresh. */
export function useEdit(kind: EditKind, start: EditStart, address: string): Editing {
  const [opened, setOpened] = useState<Editable | null>(null);
  const [kept, setKept] = useState<Kept>(() => readKept(address) ?? { hash: null, changes: fresh(kind, start) });
  const [result, setResult] = useState<{ of: string; preview: Preview } | null>(null);
  const [conflict, setConflict] = useState(false);
  const [problem, setProblem] = useState<ApiError | null>(null);
  const first = useRef({ kind, start }); // They never change, but are made again for each drawing
  const saving = useRef(false);

  const open = useCallback(async (changes: Values | null) => {
    try {
      const found = await call<Editable>("/api/edit/open", first.current);
      setOpened(found);
      // Changes continue from the file they were made to, unless told to move to this one
      setKept((now) => (
        changes ? { hash: found.hash, changes }
          : Object.keys(now.changes).length ? now : { hash: found.hash, changes: {} }
      ));
      setConflict(false);
      setProblem(null);
    } catch (error) {
      setProblem(asApiError(error));
      if (changes && !Object.keys(changes).length) setOpened(null); // There is nothing left to show
    }
  }, []);
  useEffect(() => void open(null), [open]);

  const { changes, hash } = kept;
  const dirty = JSON.stringify(changes) !== JSON.stringify(fresh(first.current.kind, first.current.start));
  useEffect(() => {
    try {
      if (dirty) sessionStorage.setItem(PREFIX + address, JSON.stringify({ hash, changes }));
      else sessionStorage.removeItem(PREFIX + address);
    } catch {
      // There is no room. The tab still has it
    }
  }, [address, changes, dirty, hash]);
  useEffect(() => {
    if (!dirty) return;
    const ask = (event: BeforeUnloadEvent) => event.preventDefault();
    addEventListener("beforeunload", ask);
    return () => removeEventListener("beforeunload", ask);
  }, [dirty]);

  const edit: Edit = { ...first.current, hash, changes };
  const key = JSON.stringify(edit);
  // An earlier version can be restored whatever is in it
  const usable = opened !== null && (opened.unreadable === null || first.current.start.source === "version") && !conflict;
  useEffect(() => {
    if (!usable) return;
    let stopped = false;
    const timer = setTimeout(async () => {
      try {
        const preview = await call<Preview>("/api/edit/preview", JSON.parse(key));
        if (stopped) return;
        setResult({ of: key, preview });
        setProblem(null);
      } catch (error) {
        if (stopped) return;
        const found = asApiError(error);
        if (found.status === 409) setConflict(true);
        else setProblem(found);
      }
    }, CHECK_AFTER);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [key, usable]);

  const set = (next: Values) => setKept((now) => {
    const merged = { ...now.changes, ...next };
    const different = Object.entries(merged).filter(([name, value]) => (
      name === "steps" ? value !== null : !isSame(value, opened?.values[name]))); // Steps are already only what changed
    return { ...now, changes: Object.fromEntries(different) };
  });
  const discard = async () => {
    const nothing = fresh(first.current.kind, first.current.start);
    setKept({ hash: opened?.hash ?? null, changes: nothing }); // Even if the file can't be opened any more
    await open(nothing);
  };
  const save = async () => {
    if (saving.current) return null; // Pressed twice
    saving.current = true;
    try {
      const { name } = await call<{ name: string }>("/api/edit/save", edit);
      sessionStorage.removeItem(PREFIX + address);
      return name;
    } catch (error) {
      saving.current = false;
      const found = asApiError(error);
      if (found.status === 409) setConflict(true);
      else setProblem(found);
      return null;
    }
  };
  return {
    kind, opened, values: { ...opened?.values, ...changes }, edit, dirty, set,
    preview: result?.preview ?? null, checked: result?.of === key && !conflict, conflict, problem,
    reapply: () => open(changes), discard, save,
  };
}
