/** Letting part of the page fill the window. It isn't moved, so nothing typed in it is lost. */
import { useEffect, useRef, useState, type RefObject } from "react";

export interface Fill {
  filled: boolean;
  toggle: () => void;
  /** Bring the chosen step beside the diagram into view, after choosing it in the diagram. */
  bring: () => void;
}

/** `interrupted` is when something elsewhere on the page has to be seen. */
export function useFill(target: RefObject<HTMLElement | null>, interrupted = false): Fill {
  const [filled, setFilled] = useState(false);
  const [brought, setBrought] = useState(0);
  const opener = useRef<Element | null>(null);

  useEffect(() => {
    if (interrupted) setFilled(false);
  }, [interrupted]);

  useEffect(() => {
    const element = target.current;
    if (!filled || !element) return;
    // Everything else is hidden, so the keyboard shouldn't reach it either
    const hidden = new Set<Element>();
    const around: Element[] = [];
    for (let each: Element = element; each !== document.body && each.parentElement; each = each.parentElement) around.push(each);
    const hide = () => {
      for (const each of around) {
        for (const other of each.parentElement?.children ?? []) {
          if (other === each || other.hasAttribute("inert")) continue;
          hidden.add(other);
          other.setAttribute("inert", "");
        }
      }
    };
    hide();
    const later = new MutationObserver(hide);
    around.forEach((each) => later.observe(each.parentElement!, { childList: true }));
    element.classList.add("filled");
    const leave = (event: KeyboardEvent) => {
      // Escape also closes a list of choices
      if (event.key !== "Escape" || event.defaultPrevented || event.target instanceof HTMLSelectElement) return;
      setFilled(false);
      (opener.current as HTMLElement | null)?.focus();
    };
    document.addEventListener("keydown", leave);
    return () => {
      document.removeEventListener("keydown", leave);
      later.disconnect();
      element.classList.remove("filled");
      hidden.forEach((each) => each.removeAttribute("inert"));
    };
  }, [filled, target]);

  // Otherwise it is below the list of steps, where choosing one would seem to do nothing
  useEffect(() => {
    if (filled) target.current?.querySelector(".detail")?.scrollIntoView?.({ block: "start" });
  }, [filled, brought, target]);

  const toggle = () => {
    opener.current = document.activeElement;
    setFilled(!filled);
  };
  return { filled, toggle, bring: () => setBrought((count) => count + 1) };
}
