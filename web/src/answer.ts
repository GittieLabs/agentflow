/** The parts of a service's answer, and choosing which of them a tool gives back. */
import type { TakenPart } from "./api";

const ITEMS = 20; // Of each list
const NAMES = 200; // Of each group of parts
const MOST = 1000; // In all
const LONGEST = 80;

export interface Part {
  /** Where it is, as in current.temp_c. */
  place: string;
  /** What it's called there. */
  label: string;
  /** What it could be called here. */
  name: string;
  /** In short. */
  value: string;
  depth: number;
  can: boolean;
  /** Why it can't be chosen, or what to know first. */
  why?: string;
  /** Where its list is, and where it is in each item. */
  list?: { from: string; name: string; at: string };
}

const isGroup = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);

const counted = (count: number, one: string) => (count === 0 ? (one === "item" ? "An empty list" : "No parts") : `${count} ${one}${count === 1 ? "" : "s"}`);

function inShort(value: unknown, inItem: boolean): string {
  if (value === null || value === undefined || value === "") return "Empty";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  const text = Array.isArray(value) && !inItem ? counted(value.length, "item")
    : isGroup(value) ? counted(Object.keys(value).length, "part") : typeof value === "string" ? value : JSON.stringify(value);
  return text.length > LONGEST ? `${text.slice(0, LONGEST)}…` : text;
}

/** A name that can be used, as close to this one as possible. */
const usable = (name: string) => name.normalize("NFD").replace(/\p{M}/gu, "").replace(/[^A-Za-z0-9_-]+/g, "-")
  .replace(/^[-_]+|[-_]+$/g, "").slice(0, 60) || "part";

const join = (place: string, name: string) => (place ? `${place}.${name}` : name);

const has = (item: unknown, at: string) => {
  let value = item;
  for (const name of at.split(".")) {
    if (!isGroup(value) || !Object.hasOwn(value, name)) return false;
    value = value[name];
  }
  return true;
};

/** Everything in an answer, each after what it is in. */
export function partsOf(answer: unknown): Part[] {
  const parts: Part[] = [];
  const more = (left: number, place: string, depth: number) => {
    if (left > 0) parts.push({ place: join(place, "…"), label: `${left.toLocaleString("en-US")} more`, name: "", value: "", depth, can: false });
  };

  const group = (value: Record<string, unknown>, place: string, depth: number, item?: Inside) => {
    const names = Object.keys(value);
    for (const name of names.slice(0, NAMES)) {
      if (parts.length >= MOST) return;
      one(value[name], name, join(place, name), depth, item && { ...item, at: join(item.at, name) });
    }
    more(names.length - NAMES, place, depth);
  };
  const one = (value: unknown, name: string, place: string, depth: number, item?: Inside) => {
    const why = name === "" ? "It can't be chosen, because it has no name."
      : name.includes(".") ? "It can't be chosen, because its name has a dot in it." : undefined;
    const part: Part = { place, label: name || "No name", name: usable(name), value: inShort(value, !!item), depth, can: !why, ...(why && { why }) };
    if (item && !why) {
      part.list = { from: item.from, name: item.name, at: item.at };
      if (item.seen.has(item.at)) part.can = false; // Choosing it in the first item is choosing it in all
      else if (!item.items.every((each) => has(each, item.at))) part.why = "It isn't in every item, and the tool fails when it is missing.";
      item.seen.add(item.at);
    }
    parts.push(part);
    if (why) return;
    if (isGroup(value)) group(value, place, depth + 1, item);
    else if (Array.isArray(value) && !item) list(value, place, usable(name), depth + 1);
  };
  const list = (items: unknown[], place: string, name: string, depth: number) => {
    const seen = new Set<string>();
    items.slice(0, ITEMS).forEach((value, index) => {
      if (parts.length >= MOST) return;
      const at = join(place === "." ? "" : place, String(index));
      const nested = Array.isArray(value);
      parts.push({
        place: at, label: `Item ${index + 1}`, name: "", value: isGroup(value) ? "" : inShort(value, true), depth, can: false,
        ...(nested && { why: "It can't be chosen, because it is a list in a list." }),
      });
      if (isGroup(value)) group(value, at, depth + 1, { from: place, name, at: "", items: items.filter(isGroup), seen });
    });
    more(items.length - ITEMS, place, depth);
  };

  if (isGroup(answer)) group(answer, "", 0);
  else if (Array.isArray(answer)) {
    parts.push({ place: ".", label: "The list", name: "items", value: counted(answer.length, "item"), depth: 0, can: true });
    list(answer, ".", "items", 1);
  }
  return parts;
}

/** What an item of a list needs to say about its parts. */
interface Inside {
  from: string;
  name: string;
  at: string;
  items: unknown[];
  seen: Set<string>;
}

// ── Choosing ─────────────────────────────────────────────────────────────────

type Rows = TakenPart[] | null;

const ofList = (rows: Rows, { list }: Part) => (list ? rows?.find(({ from, each }) => from === list.from && each) : undefined);

/** What a part is given back as, or null if it isn't. */
export function chosenAs(rows: Rows, part: Part): string | null {
  const found = part.list ? ofList(rows, part)?.each!.find(({ from }) => from === part.list!.at)
    : rows?.find(({ from, each }) => from === part.place && !each);
  return found ? found.name || part.name : null;
}

function unused(name: string, rows: { name: string }[]): string {
  const taken = new Set(rows.map((row) => row.name));
  let free = name;
  for (let number = 2; taken.has(free); number++) free = `${name.slice(0, 56)}-${number}`;
  return free;
}

/** The same rows with one more part. */
export function add(rows: Rows, part: Part): TakenPart[] {
  const kept = (rows ?? []).filter(({ name, from, each }) => name || from || each) // One that nobody has typed in is in the way
    .map((row) => (row.name ? row : { ...row, name: usable(row.from.split(".").at(-1)!) })); // It only needed no name while it was alone
  const { list } = part;
  if (!list) return [...kept, { name: unused(part.name, kept), from: part.place, each: null }];
  const holder = ofList(kept, part);
  if (!holder) return [...kept, { name: unused(list.name, kept), from: list.from, each: [{ name: part.name, from: list.at }] }];
  const filled = holder.each!.filter(({ name, from }) => name || from);
  return kept.map((row) => (row === holder ? { ...row, each: [...filled, { name: unused(part.name, filled), from: list.at }] } : row));
}

/** The same rows without a part. Null for the whole answer, if nothing is left. */
export function remove(rows: Rows, part: Part): Rows {
  const holder = ofList(rows, part);
  const left = (rows ?? []).flatMap((row) => {
    if (!part.list) return row.from === part.place && !row.each ? [] : [row];
    if (row !== holder) return [row];
    const each = row.each!.filter(({ from }) => from !== part.list!.at);
    return each.length ? [{ ...row, each }] : [];
  });
  return left.length ? left : null;
}

/** Only the rows that say enough to be used. */
export function finished(rows: Rows): Rows {
  const done = (rows ?? []).flatMap((row) => {
    const each = row.each?.filter(({ name, from }) => name && from) ?? null;
    return row.from && (row.name || rows!.length === 1) && (!each || (row.name && each.length)) ? [{ ...row, each }] : [];
  });
  return done.length ? done : null;
}
