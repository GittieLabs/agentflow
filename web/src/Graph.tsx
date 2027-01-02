import {
  BaseEdge, EdgeLabelRenderer, Handle, MiniMap, Position, ReactFlow, ReactFlowProvider, useReactFlow, useViewport,
  type Edge, type EdgeProps, type Node, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/base.css";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode, type RefObject } from "react";
import type { Approval, Run, Step } from "./api";
import { useDrawing, type Drawing, type Pulling } from "./drawing";
import { fartherBack, marks } from "./flow";
import type { Fill } from "./fill";
import { BOX, layout, pathOf, type Layout, type Point } from "./layout";
import { inWords } from "./steps";
import { bringIn, fit, hold, inside, inView, move, reach, zoomBy, ZOOM, type View } from "./view";

const EDGE = 6; // Room for the outline of a selected step
const SHOWN_FROM = 0.59; // The zoom below which there is no room for what is pressed to add and connect
const NEAR = 24; // How wide a line is to press
const STEP = 40; // How far an arrow key moves the diagram

export type State = "waiting" | "running" | "held" | "completed" | "failed" | "cancelled" | "skipped" | "not_chosen";

const WORDS: Record<State, string> = {
  waiting: "Waiting",
  running: "Running",
  held: "Needs approval",
  completed: "Done",
  failed: "Failed",
  cancelled: "Stopped",
  skipped: "Not run",
  not_chosen: "Not chosen",
};

export function stepState(run: Run, step: Step, approvals: Approval[], total?: number): Shown {
  const record = run.steps[step.id];
  let state: State = record?.status ?? (run.status === "running" ? "waiting" : "skipped");
  if (state === "running" && approvals.some((approval) => approval.node === step.id)) state = "held";
  let words = WORDS[state];
  if (record?.chose) return { state, words: tookIn(record.chose.paths), to: record.chose.to };
  if (record && step.repeats && total) {
    const busy = state === "running" || state === "held" ? 1 : 0;
    words += `, ${Math.min(record.iterations + busy, total)} of ${total}`;
  }
  return { state, words };
}

/** What a choice took, in a few words. */
export const tookIn = (paths: string[]) => `Took ${inWords(paths.length ? paths : ["otherwise"])}`;

export interface Shown {
  state: State;
  words: string;
  /** Where a choice led to, once it has been made. */
  to?: string[];
}

/** Whether a line is known not to be on the path that a run took. */
const isLeft = (shown: Record<string, Shown> | undefined, from: string, to: string) => {
  const source = shown?.[from];
  return source?.state === "not_chosen" || shown?.[to]?.state === "not_chosen" || (!!source?.to && !source.to.includes(to));
};

type StepNode = Node<{
  step: Step; shown?: Shown; marks: string[]; selected: boolean; onSelect?: (id: string) => void;
  /** While editing. */
  pulling?: Pulling; canStart: boolean; faded: boolean; onAdd?: () => void;
}, "step">;

const whatItDoes = ({ agent, handler, choice }: Step) =>
  (choice ? "Choice" : agent ? `Agent: ${agent}` : handler ? `Python: ${handler}` : "Nothing chosen");

function StepBox({ data: { step, shown, marks: said, selected, onSelect, pulling, canStart, faded, onAdd } }: NodeProps<StepNode>) {
  const words = step.title !== undefined ? [step.title, shown?.words ?? step.note, shown ? step.note : ""] : step.choice
    ? [step.id, whatItDoes(step), [shown?.words, ...said].filter(Boolean).join(", ")] : [step.id, shown?.words ?? whatItDoes(step), said.join(", ")];
  const look = `step ${shown?.state ?? ""} ${step.repeats ? "repeats" : ""} ${step.choice ? "chooses" : ""} ${faded ? "faded" : ""}`;
  const from = pulling?.from ?? null;
  const content = (
    <>
      <span className="step-name">{step.choice && <Fork />}{words[0]}</span>
      <span className="step-words">{words[1]}</span>
      {words[2] && <span className="step-words">{words[2]}</span>}
    </>
  );
  const title = words.filter(Boolean).join("\n"); // Long names are cut short
  return (
    <>
      <Handle
        type="target" position={Position.Left} isConnectable={!!pulling} isConnectableStart={false}
        className={from !== null && from !== step.id ? "goal" : ""} onClick={() => pulling?.pressStep(step.id)}
      />
      {onSelect ? (
        <button type="button" className={`${look} nodrag nopan`} title={title} aria-pressed={step.title === undefined ? selected : undefined} onClick={() => onSelect(step.id)}>
          {content}
        </button>
      ) : <div className={look} title={title}>{content}</div>}
      {canStart && (from === null || from === step.id) ? (
        // Not for the keyboard, which has “Then” in the step's form
        <Handle
          type="source" position={Position.Right} className="dot" aria-hidden="true"
          onPointerDownCapture={pulling!.touchDot} onClick={() => pulling!.pressDot(step.id)}
          title={`Drag to the step that comes after ${step.id}, or press this and then that step`}
        />
      ) : <Handle type="source" position={Position.Right} isConnectable={false} />}
      {canStart && from === null && <Plus title={`Add ${step.next.length ? "another" : "a"} step after ${step.id}`} className="after" onAdd={onAdd!} />}
    </>
  );
}

/** One line that becomes two. */
const Fork = () => (
  <svg className="fork" aria-hidden="true" width="18" height="14" viewBox="0 0 18 14" fill="none" stroke="currentColor" strokeWidth="2.5">
    <path d="M0 7h5M5 7c4 0 4-5 8-5h4M5 7c4 0 4 5 8 5h4" />
  </svg>
);

/** Not for the keyboard, which has “Add after” in the list. */
const Plus = ({ title, className = "", style, onAdd }: { title: string; className?: string; style?: CSSProperties; onAdd: () => void }) => (
  <button type="button" className={`plus nodrag nopan ${className}`} style={style} title={title} aria-hidden="true" tabIndex={-1}
    onClick={(event) => { event.stopPropagation(); onAdd(); }} // Otherwise the line under it is pressed too
  >
    <span>+</span>
  </button>
);

type LineEdge = Edge<{ points: Point[]; label: string; at: Point; flaws?: object; plus?: Point; pressable: boolean; taken?: boolean; left?: boolean; onAdd?: () => void }, "line">;

function LineDrawing({ data, source, target }: EdgeProps<LineEdge>) {
  const { points, label, at, flaws, plus, pressable, taken, left, onAdd } = data!;
  const outcome = taken && left ? "(not chosen)" : "";
  return (
    <>
      <BaseEdge path={pathOf(points)} interactionWidth={pressable ? NEAR : 0} />
      {label && (
        <EdgeLabelRenderer>
          <span className={`line-label ${flaws ? "bad" : ""} ${taken ? "taken" : ""}`} title={`${label} ${outcome}`.trim()} style={{ transform: `translate(-50%, -50%) translate(${at.x}px, ${at.y}px)` }}>
            {label}{outcome && <> <span>{outcome}</span></>}
          </span>
        </EdgeLabelRenderer>
      )}
      {plus && onAdd && (
        <EdgeLabelRenderer>
          <Plus
            title={`Add a step between ${source} and ${target}`} onAdd={onAdd}
            style={{ transform: `translate(-50%, -50%) translate(${plus.x}px, ${plus.y}px)` }}
          />
        </EdgeLabelRenderer>
      )}
    </>
  );
}

// Every size is known. Otherwise each update would take the lines away until the steps had been measured again
const SIZED = {
  ...BOX, measured: BOX, handles: ([["target", Position.Left, 0], ["source", Position.Right, BOX.width]] as const)
    .map(([type, position, x]) => ({ type, position, x, y: BOX.height / 2, width: 1, height: 1 })),
};
const NODE_TYPES = { step: StepBox };
const EDGE_TYPES = { line: LineDrawing };

interface Props {
  steps: Step[];
  shown?: Record<string, Shown>;
  selected?: string;
  onSelect?: (id: string) => void;
  /** For the lines of a run, which can be pressed. Everything they say can also be reached from a step. */
  onSelectLine?: (from: string, to: string) => void;
  selectedLine?: readonly [string, string] | null;
  /** Whether it can fill the window, and does. */
  fill?: Fill;
  /** The step that a person chose, which is brought into view. */
  chosenStep?: string;
  /** Changes each time that step has to be brought into view again. */
  again?: number;
  /** While editing: the step to keep where it is when others move. */
  held?: string;
  /** The line that was just added. */
  fresh?: readonly [string, string];
  /** What the last change did. */
  said?: string;
  /** For connecting steps. */
  drawing?: Drawing;
  /** More buttons, beside those for looking around. */
  buttons?: ReactNode;
}

export const Graph = (props: Props) => <ReactFlowProvider><Diagram {...props} /></ReactFlowProvider>;

function Diagram({ steps, shown, selected, onSelect, selectedLine, onSelectLine, fill, chosenStep, again = 0, held, fresh, said, drawing, buttons }: Props) {
  const frame = useRef<HTMLDivElement>(null);
  const adding = !!drawing;
  const outcomes = !!shown;
  // Polling brings an equal graph each time, and arranging it is the slow part
  const shape = JSON.stringify(steps);
  const { boxes, lines, width, height } = useMemo(() => layout(JSON.parse(shape), adding, outcomes), [shape, adding, outcomes]);
  const moved = useRef(() => {});
  const pulling = useDrawing(drawing, steps, frame, () => moved.current());
  const stop = () => {
    if (pulling.from === null) return;
    pulling.cancel();
    drawing!.onSay("");
  };
  const nodes: StepNode[] = steps.map((step, index) => ({
    id: step.id, type: "step", position: boxes[index]!, ...SIZED,
    data: { step, shown: shown?.[step.id], marks: step.title === undefined ? marks(steps, step.id) : [], selected: selected === step.id,
      onSelect: onSelect && ((id) => { stop(); onSelect(id); }),
      pulling: drawing && pulling, canStart: !!drawing?.canStart(step.id),
      onAdd: () => drawing!.onAdd({ after: step.id, branch: step.next.length > 0 }),
      faded: pulling.from !== null && pulling.from !== step.id && !!drawing?.whyNot(pulling.from, step.id),
    },
  }));
  const pressable = !!onSelectLine;
  const isChoice = (id: string) => !!steps.find((step) => step.id === id)!.choice;
  const chosen = (from: string, to: string) => (selectedLine?.[0] === from && selectedLine[1] === to ? "chosen" : "");
  const edges: LineEdge[] = lines.map(({ from, to, carries, ...data }) => {
    const reached = shown?.[to]?.state ?? "waiting";
    const taken = isChoice(from);
    const left = isLeft(shown, from, to);
    return {
      id: JSON.stringify([from, to]), source: from, target: to, type: "line",
      data: { ...data, pressable, taken, left, ...(drawing?.canStart(from) && { onAdd: () => drawing.onAdd({ after: from, before: to }) }) },
      className: `${chosen(from, to)} ${fresh?.[0] === from && fresh[1] === to ? "new" : ""} ${left ? "left" : reached === "skipped" ? "waiting" : reached} ${taken ? "taken" : carries?.length === 0 ? "order" : ""}`,
    };
  });
  const place = (id: string) => boxes.find((box) => box.id === id)!;
  const farther = steps.flatMap(({ id }) => fartherBack(steps, id).map((from) => ({ from, to: id })))
    .filter(({ from, to }) => selected === from || selected === to);
  for (const { from, to } of farther) {
    const [start, end] = [place(from), place(to)];
    const points = [{ x: start.x + BOX.width, y: start.y + BOX.height / 2 }, { x: end.x, y: end.y + BOX.height / 2 }];
    edges.unshift({
      id: JSON.stringify([from, to, "farther"]), source: from, target: to, type: "line", // While editing, what it passes is changed in the step's form
      className: `farther ${isLeft(shown, from, to) ? "left" : ""} ${drawing ? "still" : ""} ${chosen(from, to)}`,
      data: { points, label: "", at: points[0]!, pressable: pressable && !drawing },
    });
  }
  const fitting = Math.min(height + 4 * EDGE, 420);
  const set = useRef("");
  useLayoutEffect(() => {
    const { style } = frame.current!;
    if (style.height !== set.current) return; // A person has chosen another
    style.height = set.current = `${fitting}px`;
  }, [fitting]);
  const chosenIndex = steps.findIndex(({ id }) => id === chosenStep);
  const look = useLooking(frame, { width, height }, {
    boxes, held,
    filled: !!fill?.filled, step: boxes[chosenIndex],
    which: chosenIndex < 0 ? "" : `${chosenIndex} of ${steps.length}, ${again}`, // Not its name, which can be typed
  });
  // What is pressed stays the same size on the screen
  useLayoutEffect(() => frame.current!.style.setProperty("--unzoom", String(1 / look.scale)));
  moved.current = look.moved;
  const connecting = pulling.from !== null;
  return (
    <div className="diagram">
      <div className="buttons small">
        <button type="button" onClick={() => look.zoom(1.25)}>Zoom in</button>
        <button type="button" onClick={() => look.zoom(0.8)}>Zoom out</button>
        <button type="button" onClick={look.showAll}>Show all</button>
        {fill && <button type="button" onClick={fill.toggle}>{fill.filled ? "Leave the full window" : "Fill the window"}</button>}
        {buttons}
      </div>
      <div
        className={`graph ${connecting ? "connecting" : ""} ${look.scale < SHOWN_FROM ? "small" : ""}`}
        ref={frame} role="group" aria-label="Diagram. The arrow keys move it." tabIndex={0}
        onKeyDown={(event) => {
          if (drawing && !event.repeat && (event.key === "Delete" || event.key === "Backspace")) {
            event.preventDefault();
            drawing.onDelete();
          }
          const by = ARROWS[event.key];
          if (!by || event.target !== event.currentTarget) return;
          event.preventDefault();
          look.move(...by);
        }}
      >
        {look.start && <ReactFlow
          nodes={nodes} edges={edges} nodeTypes={NODE_TYPES} edgeTypes={EDGE_TYPES} defaultViewport={look.start}
          onEdgeClick={(_, { source, target }) => (connecting ? pulling.cancel() : (onSelectLine?.(source, target), drawing && frame.current!.focus({ preventScroll: true })))}
          onPaneClick={stop}
          onConnectStart={pulling.onConnectStart} onConnectEnd={pulling.onConnectEnd} isValidConnection={pulling.isValidConnection}
          connectOnClick={false} connectionRadius={0} connectionDragThreshold={8} // A hand is never quite still
          onMove={(event) => event && look.moved()} translateExtent={look.extent} minZoom={ZOOM.least} maxZoom={ZOOM.most}
          nodesDraggable={false} nodesConnectable={!!drawing} nodesFocusable={false} edgesFocusable={false} disableKeyboardA11y
          elementsSelectable={false} zoomOnScroll={false} preventScrolling={false} zoomOnDoubleClick={false}
        />}
      </div>
      {said !== undefined && <p className="said" role="status">{said}</p>}
      <div className="below">
        <Key
          passes={lines.some(({ carries }) => carries?.length)} order={lines.some(({ from, carries }) => carries?.length === 0 && !isChoice(from))}
          taken={lines.some(({ from }) => isChoice(from))}
          farther={farther.length > 0} left={lines.some(({ from, to }) => isLeft(shown, from, to))}
        />
        {look.partly && <div className="map" aria-hidden="true" onPointerDown={look.moved}><MiniMap pannable position="bottom-right" /></div>}
      </div>
    </div>
  );
}

/** The same words as in the diagram, for a step in the list. */
export const Marks = ({ of }: { of: string[] }) => (of.length ? <> <span className="marks">{of.join(", ")}</span></> : null);

/** What the lines mean, for those that are there. */
function Key({ passes, order, taken, farther, left }: Record<"passes" | "order" | "taken" | "farther" | "left", boolean>) {
  if (!passes && !order && !taken && !farther && !left) return null;
  return (
    <ul className="key" aria-label="What the lines mean">
      {passes && <li className="passes">Passes its output, or the result named on it</li>}
      {order && <li className="order"><strong>then:</strong> Only sets the order</li>}
      {taken && <li className="taken">Taken when what is written on it fits</li>}
      {left && <li className="left">Not on the chosen path</li>}
      {farther && <li className="farther">Also receives from further back</li>}
    </ul>
  );
}

const NO_SPACE = { width: 0, height: 0 };

/** Looking around a diagram: buttons above it, and a map when some of it is out of view. */
function useLooking(
  element: RefObject<HTMLElement | null>, size: { width: number; height: number },
  { boxes, held, filled, step, which }: {
    boxes: Layout["boxes"]; held?: string; filled: boolean; step?: Point; which: string;
  },
) {
  const { setViewport, getViewport } = useReactFlow();
  const [measured, setFrame] = useState<{ width: number; height: number }>();
  const frame = measured ?? NO_SPACE;
  // Before anything is drawn, so that it is in its place from the start
  useLayoutEffect(() => setFrame({ width: element.current!.clientWidth, height: element.current!.clientHeight }), [element]);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry!.contentRect;
      setFrame({ width, height });
    });
    observer.observe(element.current!);
    return () => observer.disconnect();
  }, [element]);
  const view = useViewport();
  const { width: wide, height: high } = size;
  /** The smallest zoom at which to show all of it, or null once a person has chosen what to look at. */
  const least = useRef<number | null>(ZOOM.readable); // Smaller than that is only for those who ask to see all of it
  const before = useRef({ filled, which, boxes });
  const latest = useRef({ step, held });
  latest.current = { step, held };
  useEffect(() => {
    if (!frame.width) return;
    const all = { width: wide, height: high };
    if (before.current.filled !== filled) least.current = ZOOM.readable;
    const [was, now] = [before.current.boxes, boxes].map((some) => some.find(({ id }) => id === latest.current.held));
    const changed = before.current.boxes !== boxes && latest.current.held !== undefined;
    if (changed) least.current = null; // What someone is working on shouldn't change its size
    let next = changed && was && now ? hold(getViewport(), was, now, all, frame) : least.current === null ? inside(getViewport(), all, frame) : fit(all, frame, least.current);
    if (before.current.which !== which && latest.current.step) {
      const seen = bringIn(next, { ...latest.current.step, ...BOX }, all, frame);
      if (seen.x !== next.x || seen.y !== next.y) least.current = null;
      next = seen;
    }
    before.current = { filled, which, boxes };
    void setViewport(next);
  }, [setViewport, getViewport, frame, wide, high, filled, which, boxes]);
  const theirs = (next: View) => {
    least.current = null;
    void setViewport(next);
  };
  return {
    start: measured && fit(size, frame, ZOOM.readable),
    extent: frame.width ? reach(view.zoom, size, frame) : undefined,
    scale: view.zoom,
    partly: frame.width > 0 && !inView(view, size, frame),
    showAll: () => {
      least.current = ZOOM.least;
      void setViewport(fit(size, frame, ZOOM.least));
    },
    zoom: (times: number) => theirs(zoomBy(getViewport(), times, size, frame)),
    move: (right: number, down: number) => theirs(move(getViewport(), right, down, size, frame)),
    moved: () => {
      least.current = null;
    },
  };
}

const ARROWS: Record<string, [number, number]> = {
  ArrowLeft: [STEP, 0], ArrowRight: [-STEP, 0], ArrowUp: [0, STEP], ArrowDown: [0, -STEP],
};
