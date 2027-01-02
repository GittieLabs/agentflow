/** An edit that hasn't been saved. It is kept for the tab, so that loading the page again doesn't lose it. */
import { useCallback, useEffect, useRef, useState } from "react";
import {
  asApiError, call, type ApiError, type ChosenTool, type Edit, type Editable, type EditKind, type EditStart, type Preview, type Project, type ResultValues, type Rule, type SeenTool, type StepChanges, type StepValues, type Values,
} from "./api";

import { allOf, findAt } from "./find";
import { rebaseList, rebaseRules } from "./rules";
import { goBack, goForward, isEqual, NONE, record, whatChanged, type History } from "./history";
import { applyChanges, converted, FIRST_STEP, rebase, type EditedStep } from "./steps";

const PREFIX = "edit:";
const CHECK_AFTER = 400; // Milliseconds since the last key press

/** The steps as they were in the file that the changes were made to are needed to move them to a newer one. */
type Kept = { hash: string | null; changes: Values; base?: StepValues[]; /** The tools that a server had. */ had?: string[]; /** The rules there were. */ rules?: Rule[]; /** The other lists there were. */ lists?: Values };

function readKept(address: string): Kept | null {
  try {
    const kept = JSON.parse(sessionStorage.getItem(PREFIX + address) ?? "null") as Kept | null;
    const steps = kept?.changes.steps as StepChanges | undefined;
    if (!kept || !steps) return kept;
    const { changed, added } = steps;
    const now = {
      ...steps, ...(added && { added: added.map(converted) }),
      ...(changed && { changed: Object.fromEntries(Object.entries(changed).map(([id, values]) => [id, converted(values)])) }),
    };
    return { ...kept, changes: { ...kept.changes, steps: now }, ...(kept.base && { base: kept.base.map(converted) }) };
  } catch {
    return null;
  }
}

/** Where the changes to something are kept: by its file, as its address changes when another takes or gives up its name. */
export function keptAt(project: Project, kind: EditKind, address: string): string {
  const file = kind === "text" || kind === "router" ? null : findAt<{ name: string; file: string }>(allOf(project, kind), address)?.file;
  const [byFile, byAddress] = [file ?? address, address].map((each) => `#/edit/${kind}/${encodeURIComponent(each)}`) as [string, string];
  return !hasUnsaved(byFile) && hasUnsaved(byAddress) ? byAddress : byFile; // Where versions before 0.21.0 kept them
}

/** Keep changes for an edit that is opened next. */
function keep(address: string, hash: string | null, changes: Values, had: string[]) {
  try {
    sessionStorage.setItem(PREFIX + address, JSON.stringify({ hash, changes, had }));
  } catch {
    // There is no room, so it starts without them
  }
}

/** Whether something has unsaved changes in this tab. */
export const hasUnsaved = (address: string) => readKept(address) !== null;

const isUnset = (value: unknown) => value == null || value === "" || (Array.isArray(value) && !value.length);
const isSame = (one: unknown, other: unknown) =>
  JSON.stringify(one) === JSON.stringify(other) || (isUnset(one) && isUnset(other));

/** One change back, or forward again. */
export interface Turn {
  did: string;
  /** The step that changes. */
  step: string | null;
  /** What there is after it. */
  steps: EditedStep[];
  run: () => void;
}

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
  /** What happened when changes were moved to a newer file. */
  notes: string[];
  reapply: () => Promise<void>;
  discard: () => Promise<void>;
  /** Only for workflows. */
  undo: Turn | null;
  redo: Turn | null;
  save: () => Promise<string | null>;
}

const stepsIn = ({ values }: Editable) => values.steps as StepValues[] | undefined;

const toolsIn = ({ kind, values }: Editable) => (kind === "server" ? (values.tools ?? []) as ChosenTool[] : undefined);

const rulesIn = ({ kind, values }: Editable) => (kind === "domain" || kind === "router" ? (values.rules ?? []) as Rule[] : undefined);

/** Lists that others can add to as well. What is chosen from a server, and rules, are moved in their own way. */
const LISTS = ["members", "context_files", "tools"];
const listsIn = ({ kind, values }: Editable): Values => (
  Object.fromEntries(LISTS.filter((name) => Array.isArray(values[name]) && !(kind === "server" && name === "tools")).map((name) => [name, values[name]])));

/** Move what was chosen from a server to a newer file, which others may have chosen from too. */
function rebaseTools(rows: ChosenTool[], had: string[], now: ChosenTool[]): ChosenTool[] {
  const known = now.flatMap((each) => {
    const mine = rows.find(({ was }) => was === each.name);
    return mine ? [{ ...each, about: mine.about, inputs: mine.inputs }] : had.includes(each.name) ? [] : [each];
  });
  return [...known, ...rows.filter(({ was, tool }) => was === null && !now.some((each) => each.tool === tool))];
}

/** Add what a server says now about one of its tools to the edit of that server, and to what it already changes. */
export async function acceptInEdit(project: Project, address: string, seen: SeenTool) {
  const at = keptAt(project, "server", address);
  const opened = await call<Editable>("/api/edit/open", { kind: "server", start: { source: "file", name: address } });
  const [now, tools] = [readKept(at), toolsIn(opened)!];
  const rows = ((now?.changes.tools ?? tools) as ChosenTool[])
    .map((row) => (row.was === seen.name ? { ...row, about: seen.about, inputs: seen.form } : row));
  keep(at, now ? now.hash : opened.hash, { ...now?.changes, tools: rows }, now?.had ?? tools.map(({ name }) => name));
}

/** What something new starts with. */
const fresh = (kind: EditKind, start: EditStart): Values =>
  (kind === "workflow" && start.source === "new" ? { steps: FIRST_STEP } : {});

/** Start or continue an edit. Give the component a key, so that each one starts afresh. */
export function useEdit(kind: EditKind, start: EditStart, address: string): Editing {
  const [opened, setOpened] = useState<Editable | null>(null);
  const [kept, setKept] = useState<Kept & { history: History }>(() => (
    { ...(readKept(address) ?? { hash: null, changes: fresh(kind, start) }), history: NONE }));
  const [result, setResult] = useState<{ of: string; preview: Preview } | null>(null);
  const [conflict, setConflict] = useState(false);
  const [problem, setProblem] = useState<ApiError | null>(null);
  const [notes, setNotes] = useState<string[]>([]);
  const first = useRef({ kind, start }); // They never change, but are made again for each drawing
  const atStart = useRef(kept);
  const saving = useRef(false);

  const open = useCallback(async (changes: Values | null, from?: StepValues[], had: string[] = [], rules: Rule[] = [], lists: Values = {}) => {
    try {
      const found = await call<Editable>("/api/edit/open", first.current).catch((error) => {
        if (asApiError(error).status !== 409 || first.current.kind !== "router" || first.current.start.source !== "new") throw error;
        first.current = { kind: "router", start: { source: "file", name: "router" } }; // There is only one, and someone made it
        return call<Editable>("/api/edit/open", first.current);
      });
      // Until a person chooses, their steps are shown in the file that they changed, not in a newer one
      const older = changes ? undefined : atStart.current;
      const behind = older?.base && older.hash !== found.hash;
      setOpened(behind ? { ...found, values: { ...found.values, steps: older.base } } : found);
      const base = stepsIn(found);
      const moved = changes?.steps && from && base ? rebase(from, changes.steps as StepChanges, base) : null;
      if (moved) {
        const { steps: _, ...others } = changes!;
        changes = moved.changes ? { ...others, steps: moved.changes } : others;
      }
      const tools = toolsIn(found);
      if (tools && changes?.tools) changes = { ...changes, tools: rebaseTools(changes.tools as ChosenTool[], had, tools) };
      const ruled = rulesIn(found);
      if (ruled && changes?.rules) {
        const { rules: mine, ...others } = changes;
        const moved = rebaseRules(mine as Rule[], rules, ruled);
        changes = isSame(moved, ruled) ? others : { ...others, rules: moved };
      }
      const listed = listsIn(found);
      for (const name of Object.keys(listed)) {
        if (!changes?.[name]) continue;
        const { [name]: mine, ...others } = changes;
        const moved = rebaseList(mine as unknown[], lists[name] as unknown[] | undefined, listed[name] as unknown[]);
        changes = isSame(moved, listed[name]) ? others : { ...others, [name]: moved };
      }
      const names = tools?.map(({ name }) => name);
      for (const field of ["returns", "inputs"]) {
        if (!changes?.[field]) continue;
        // One that isn't in this file any more is a new one here
        const names = ((found.values[field] ?? []) as ResultValues[]).map(({ name }) => name);
        const rows = (changes[field] as ResultValues[]).map((row) => (row.was !== null && !names.includes(row.was) ? { ...row, was: null } : row));
        changes = { ...changes, [field]: rows };
      }
      setNotes(moved?.notes ?? []);
      // Changes continue from the file they were made to, unless told to move to this one
      setKept((now) => (
        changes ? { hash: found.hash, changes, base, had: names, rules: ruled, lists: listed, history: NONE }
          : Object.keys(now.changes).length ? { base, had: names, rules: ruled, lists: listed, ...now } : { hash: found.hash, changes: {}, base, had: names, rules: ruled, lists: listed, history: NONE }
      ));
      setConflict(!!behind);
      setProblem(null);
    } catch (error) {
      setProblem(asApiError(error));
      if (changes && !Object.keys(changes).length) setOpened(null); // There is nothing left to show
    }
  }, []);
  useEffect(() => void open(null), [open]);

  const { changes, hash, base, had, rules, lists, history } = kept;
  const dirty = JSON.stringify(changes) !== JSON.stringify(fresh(first.current.kind, first.current.start));
  useEffect(() => {
    try {
      if (dirty) sessionStorage.setItem(PREFIX + address, JSON.stringify({ hash, changes, base, had, rules, lists }));
      else sessionStorage.removeItem(PREFIX + address);
    } catch {
      // There is no room. The tab still has it
    }
  }, [address, base, changes, dirty, had, hash, lists, rules]);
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

  /** Everything that the form would show with these changes. */
  const full = (changes: Values): Values => ({
    ...opened?.values, ...changes,
    steps: applyChanges((opened && stepsIn(opened)) ?? [], (changes.steps ?? null) as StepChanges | null),
  });
  const set = (next: Values) => setKept((now) => {
    const merged = { ...now.changes, ...next };
    const different = Object.entries(merged).filter(([name, value]) => (
      name === "steps" ? value !== null : !isSame(value, opened?.values[name]))); // Steps are already only what changed
    const changes: Values = Object.fromEntries(different);
    if (kind !== "workflow") return { ...now, changes };
    const [was, is] = [full(now.changes), full(changes)];
    return {
      ...now, changes,
      history: isEqual(was, is) ? now.history : record(now.history, now.changes, changes, whatChanged(was, is).typing),
    };
  });
  const turn = (to: Values | undefined, go: typeof goBack, back: boolean): Turn | null => {
    if (!to || !opened || conflict) return null;
    const [there, here] = [full(to), full(changes)];
    return {
      did: (back ? whatChanged(there, here) : whatChanged(here, there)).did, step: whatChanged(here, there).step,
      steps: there.steps as EditedStep[],
      run: () => setKept((now) => {
        if (!now.history[back ? "past" : "future"].length) return now; // Pressed twice
        return { ...now, ...go(now.history, now.changes) };
      }),
    };
  };
  const discard = async () => {
    const nothing = fresh(first.current.kind, first.current.start);
    setKept({ hash: opened?.hash ?? null, changes: nothing, base: opened ? stepsIn(opened) : undefined, had, rules, lists, history: NONE }); // Even if the file can't be opened any more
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
    notes, reapply: () => open(changes, base, had, rules, lists), discard, save,
    undo: turn(history.past.at(-1)?.changes, goBack, true), redo: turn(history.future[0]?.changes, goForward, false),
  };
}
