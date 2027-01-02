import { useEffect, useRef, useState } from "react";

type Did = "up" | "down" | "removed" | "added";

/**
 * Keeps the focus where a person left it after they change a list.
 *
 * Each item has its buttons in something with the class "move": up, down, and last, if there is one, Remove.
 */
export function useListFocus<List extends HTMLElement, Otherwise extends HTMLElement = HTMLElement>() {
  const list = useRef<List>(null);
  /** Gets the focus when nothing is left in the list. */
  const otherwise = useRef<Otherwise>(null);
  const [last, setLast] = useState<{ did: Did; at: number } | null>(null);
  useEffect(() => {
    if (!last) return;
    const items = list.current?.children ?? [];
    const item = items[Math.min(last.at, items.length - 1)];
    const buttons = [...(item?.querySelector(".move")?.querySelectorAll("button") ?? [])];
    const [up, down] = buttons;
    const wanted = last.did === "up" ? up : last.did === "down" ? down : buttons.at(-1);
    // A button that can't be pressed any more would lose the focus
    const usable = wanted?.disabled ? (wanted === up ? down : up) : wanted;
    (item ? (last.did === "added" ? item.querySelector<HTMLElement>("input, select") : usable) : otherwise.current)?.focus();
    setLast(null);
  }, [last]);
  /** Say what was done, and where that item is now. */
  return { list, otherwise, changed: (did: Did, at: number) => setLast({ did, at }) };
}

/** The same list with one item in another place. */
export function moved<Item>(list: Item[], from: number, to: number): Item[] {
  const next = [...list];
  next.splice(to, 0, ...next.splice(from, 1));
  return next;
}
