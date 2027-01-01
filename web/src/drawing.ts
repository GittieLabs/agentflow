/** Connecting steps in the diagram: drag from one's dot to another, or press the dot and then the other step. */
import type { Connection, OnConnectEnd, OnConnectStart } from "@xyflow/react";
import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import type { Place } from "./steps";

export interface Drawing {
  /** Why a line can't go from one step to another, or nothing. */
  whyNot: (from: string, to: string) => string;
  canStart: (from: string) => boolean;
  onConnect: (from: string, to: string) => void;
  onAdd: (place: Place) => void;
  onSay: (words: string) => void;
  /** Delete the chosen step or line. */
  onDelete: () => void;
}

export interface Pulling {
  /** The step that a line is being drawn from. */
  from: string | null;
  /** A finger or button goes down on a dot. */
  touchDot: () => void;
  pressDot: (id: string) => void;
  pressStep: (id: string) => void;
  cancel: () => void;
  onConnectStart: OnConnectStart;
  onConnectEnd: OnConnectEnd;
  isValidConnection: (line: Connection | { source: string; target: string }) => boolean;
}

/** `onStart` is called when a line starts, before the diagram moves for it. */
export function useDrawing(drawing: Drawing | undefined, steps: { id: string }[], frame: RefObject<HTMLElement | null>, onStart: () => void): Pulling {
  const [pulled, setFrom] = useState<string | null>(null);
  const from = steps.some(({ id }) => id === pulled) ? pulled : null; // It can be undone meanwhile
  // The library can't be told to stop, so what it says after that is ignored
  const now = useRef({ from: null as string | null, dragged: false });
  const start = (id: string | null) => {
    now.current.from = id;
    setFrom(id);
    if (id !== null) onStart();
  };
  const cancel = useCallback(() => {
    now.current.from = null;
    setFrom(null);
  }, []);
  const finish = (to: string) => {
    const { from } = now.current;
    cancel();
    if (from === null || from === to) return;
    const why = drawing!.whyNot(from, to);
    if (why) drawing!.onSay(why);
    else drawing!.onConnect(from, to);
  };

  useEffect(() => {
    if (from === null) return;
    const key = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault(); // So that it doesn't leave the full window too
      cancel();
      drawing?.onSay("");
    };
    const second = (event: TouchEvent) => event.touches.length > 1 && cancel();
    document.addEventListener("keydown", key, true);
    document.addEventListener("touchstart", second, true);
    document.addEventListener("touchcancel", cancel, true);
    addEventListener("blur", cancel);
    return () => {
      document.removeEventListener("keydown", key, true);
      document.removeEventListener("touchstart", second, true);
      document.removeEventListener("touchcancel", cancel, true);
      removeEventListener("blur", cancel);
    };
  }, [from, cancel, drawing]);

  return {
    from, cancel,
    touchDot: () => { now.current.dragged = false; },
    pressDot: (id) => {
      if (now.current.dragged) return; // Let go where it began, which also counts as a press
      if (now.current.from !== null) {
        finish(id);
        return;
      }
      start(id);
      drawing!.onSay(`Press the step that comes after ${id}. To stop, press an empty place.`);
    },
    pressStep: finish,
    onConnectStart: (_, { nodeId }) => start(nodeId),
    onConnectEnd: (event) => {
      now.current.dragged = true;
      const from = now.current.from;
      if (from === null) return;
      const { clientX: x, clientY: y } = "changedTouches" in event ? event.changedTouches[0]! : event;
      const { left, right, top, bottom } = frame.current!.getBoundingClientRect();
      const on = document.elementFromPoint(x, y)?.closest<HTMLElement>(".react-flow__node")?.dataset.id;
      if (on !== undefined) finish(on);
      else {
        cancel();
        if (x > left && x < right && y > top && y < bottom) {
          drawing!.onAdd({ after: from, branch: true });
        }
      }
    },
    isValidConnection: ({ source, target }) => !drawing?.whyNot(source, target),
  };
}
