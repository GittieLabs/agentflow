/** Letting part of the page fill the window. It isn't moved, so nothing typed in it is lost. */
import { useEffect, useRef, useState, type RefObject } from "react";

export interface Fill {
  filled: boolean;
  toggle: () => void;
}

export function useFill(target: RefObject<HTMLElement | null>): Fill {
  const [filled, setFilled] = useState(false);
  const opener = useRef<Element | null>(null);

  useEffect(() => {
    const element = target.current;
    if (!filled || !element) return;
    // Everything else is hidden, so the keyboard shouldn't reach it either
    const hidden: Element[] = [];
    for (let each: Element | null = element; each && each !== document.body; each = each.parentElement) {
      for (const other of each.parentElement?.children ?? []) {
        if (other !== each && !other.hasAttribute("inert")) hidden.push(other);
      }
    }
    hidden.forEach((each) => each.setAttribute("inert", ""));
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
      element.classList.remove("filled");
      hidden.forEach((each) => each.removeAttribute("inert"));
    };
  }, [filled, target]);

  const toggle = () => {
    opener.current = document.activeElement;
    setFilled(!filled);
  };
  return { filled, toggle };
}
