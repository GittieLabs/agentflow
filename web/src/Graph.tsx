import {
  BaseEdge, EdgeLabelRenderer, Handle, MiniMap, Position, ReactFlow, ReactFlowProvider, useReactFlow, useViewport,
  type Edge, type EdgeProps, type Node, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/base.css";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type RefObject } from "react";
import type { Approval, Run, Step } from "./api";
import { fartherBack, marks } from "./flow";
import type { Fill } from "./fill";
import { BOX, layout, pathOf, type Point } from "./layout";
import { fit, inView, move, reach, zoomBy, ZOOM } from "./view";

const EDGE = 6; // Room for the outline of a selected step
const NEAR = 24; // How wide a line is to press
const STEP = 40; // How far an arrow key moves the diagram

export type State = "waiting" | "running" | "held" | "completed" | "failed" | "cancelled" | "skipped";

const WORDS: Record<State, string> = {
  waiting: "Waiting",
  running: "Running",
  held: "Needs approval",
  completed: "Done",
  failed: "Failed",
  cancelled: "Stopped",
  skipped: "Not run",
};

export function stepState(run: Run, step: Step, approvals: Approval[], total?: number): { state: State; words: string } {
  const record = run.steps[step.id];
  let state: State = record?.status ?? (run.status === "running" ? "waiting" : "skipped");
  if (state === "running" && approvals.some((approval) => approval.node === step.id)) state = "held";
  let words = WORDS[state];
  if (record && step.repeats && total) {
    const busy = state === "running" || state === "held" ? 1 : 0;
    words += `, ${Math.min(record.iterations + busy, total)} of ${total}`;
  }
  return { state, words };
}

export interface Shown {
  state: State;
  words: string;
}

type StepNode = Node<{
  step: Step; shown?: Shown; marks: string[]; selected: boolean; onSelect?: (id: string) => void;
}, "step">;

const whatItDoes = ({ agent, handler }: Step) =>
  (agent ? `Agent: ${agent}` : handler ? `Python: ${handler}` : "Nothing chosen");

function StepBox({ data: { step, shown, marks: said, selected, onSelect } }: NodeProps<StepNode>) {
  const words = [step.id, shown?.words ?? whatItDoes(step), said.join(", ")];
  const look = `step ${shown?.state ?? ""} ${step.repeats ? "repeats" : ""}`;
  const content = (
    <>
      <span className="step-name">{words[0]}</span>
      <span className="step-words">{words[1]}</span>
      {words[2] && <span className="step-words">{words[2]}</span>}
    </>
  );
  const title = words.filter(Boolean).join("\n"); // Long names are cut short
  return (
    <>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      {onSelect ? (
        <button type="button" className={`${look} nodrag nopan`} title={title} aria-pressed={selected} onClick={() => onSelect(step.id)}>
          {content}
        </button>
      ) : <div className={look} title={title}>{content}</div>}
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </>
  );
}

type LineEdge = Edge<{ points: Point[]; label: string; at: Point; pressable: boolean }, "line">;

function LineDrawing({ data }: EdgeProps<LineEdge>) {
  const { points, label, at, pressable } = data!;
  return (
    <>
      <BaseEdge path={pathOf(points)} interactionWidth={pressable ? NEAR : 0} />
      {label && (
        <EdgeLabelRenderer>
          <span className="line-label" title={label} style={{ transform: `translate(-50%, -50%) translate(${at.x}px, ${at.y}px)` }}>
            {label}
          </span>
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
}

export const Graph = (props: Props) => <ReactFlowProvider><Diagram {...props} /></ReactFlowProvider>;

function Diagram({ steps, shown, selected, onSelect, selectedLine, onSelectLine, fill }: Props) {
  const frame = useRef<HTMLDivElement>(null);
  // Polling brings an equal graph each time, and arranging it is the slow part
  const shape = JSON.stringify(steps);
  const { boxes, lines, width, height } = useMemo(() => layout(JSON.parse(shape)), [shape]);
  const nodes: StepNode[] = steps.map((step, index) => ({
    id: step.id, type: "step", position: boxes[index]!, ...SIZED,
    data: { step, shown: shown?.[step.id], marks: marks(steps, step.id), selected: selected === step.id, onSelect },
  }));
  const pressable = !!onSelectLine;
  const chosen = (from: string, to: string) => (selectedLine?.[0] === from && selectedLine[1] === to ? "chosen" : "");
  const edges: LineEdge[] = lines.map(({ from, to, carries, ...data }) => {
    const reached = shown?.[to]?.state ?? "waiting";
    return {
      id: JSON.stringify([from, to]), source: from, target: to, type: "line", data: { ...data, pressable },
      className: `${chosen(from, to)} ${reached === "skipped" ? "waiting" : reached} ${carries?.length === 0 ? "order" : ""}`,
    };
  });
  const place = (id: string) => boxes.find((box) => box.id === id)!;
  const farther = steps.flatMap(({ id }) => fartherBack(steps, id).map((from) => ({ from, to: id })))
    .filter(({ from, to }) => selected === from || selected === to);
  for (const { from, to } of farther) {
    const [start, end] = [place(from), place(to)];
    const points = [{ x: start.x + BOX.width, y: start.y + BOX.height / 2 }, { x: end.x, y: end.y + BOX.height / 2 }];
    edges.unshift({
      id: JSON.stringify([from, to, "farther"]), source: from, target: to, type: "line", className: `farther ${chosen(from, to)}`,
      data: { points, label: "", at: points[0]!, pressable },
    });
  }
  const fitting = Math.min(height + 4 * EDGE, 420);
  const set = useRef("");
  useLayoutEffect(() => {
    const { style } = frame.current!;
    if (style.height !== set.current) return; // A person has chosen another
    style.height = set.current = `${fitting}px`;
  }, [fitting]);
  const look = useLooking(frame, { width, height });
  return (
    <div className="diagram">
      <div className="buttons small">
        <button type="button" onClick={() => look.zoom(1.25)}>Zoom in</button>
        <button type="button" onClick={() => look.zoom(0.8)}>Zoom out</button>
        <button type="button" onClick={look.showAll}>Show all</button>
        {fill && <button type="button" onClick={fill.toggle}>{fill.filled ? "Leave the full window" : "Fill the window"}</button>}
      </div>
      <div
        className="graph" ref={frame} role="group" aria-label="Diagram. The arrow keys move it." tabIndex={0}
        onKeyDown={(event) => {
          const by = ARROWS[event.key];
          if (!by || event.target !== event.currentTarget) return;
          event.preventDefault();
          look.move(...by);
        }}
      >
        {look.start && <ReactFlow
          nodes={nodes} edges={edges} nodeTypes={NODE_TYPES} edgeTypes={EDGE_TYPES} defaultViewport={look.start}
          onEdgeClick={(_, { source, target }) => onSelectLine?.(source, target)}
          translateExtent={look.extent} minZoom={ZOOM.least} maxZoom={ZOOM.most}
          nodesDraggable={false} nodesConnectable={false} nodesFocusable={false} edgesFocusable={false} disableKeyboardA11y
          elementsSelectable={false} zoomOnScroll={false} preventScrolling={false} zoomOnDoubleClick={false}
        />}
      </div>
      <div className="below">
        <Key
          passes={lines.some(({ carries }) => carries?.length)} order={lines.some(({ carries }) => carries?.length === 0)}
          farther={farther.length > 0}
        />
        {look.partly && <div className="map" aria-hidden="true"><MiniMap pannable position="bottom-right" /></div>}
      </div>
    </div>
  );
}

/** The same words as in the diagram, for a step in the list. */
export const Marks = ({ of }: { of: string[] }) => (of.length ? <> <span className="marks">{of.join(", ")}</span></> : null);

/** What the lines mean, for those that are there. */
function Key({ passes, order, farther }: { passes: boolean; order: boolean; farther: boolean }) {
  if (!passes && !order && !farther) return null;
  return (
    <ul className="key" aria-label="What the lines mean">
      {passes && <li className="passes">Passes its output, or the result named on it</li>}
      {order && <li className="order"><strong>then:</strong> Only sets the order</li>}
      {farther && <li className="farther">Also receives from further back</li>}
    </ul>
  );
}

const NO_SPACE = { width: 0, height: 0 };

/** Looking around a diagram: buttons above it, and a map when some of it is out of view. */
function useLooking(element: RefObject<HTMLElement | null>, size: { width: number; height: number }) {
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
  const show = useCallback((least: number) => {
    if (frame.width) void setViewport(fit({ width: wide, height: high }, frame, least));
  }, [setViewport, frame, wide, high]);
  // Too small to read is only for those who ask to see all of it
  useEffect(() => show(ZOOM.readable), [show]);
  return {
    start: measured && fit(size, frame, ZOOM.readable),
    extent: frame.width ? reach(view.zoom, size, frame) : undefined,
    partly: frame.width > 0 && !inView(view, size, frame),
    showAll: () => show(ZOOM.least),
    zoom: (times: number) => void setViewport(zoomBy(getViewport(), times, size, frame)),
    move: (right: number, down: number) => void setViewport(move(getViewport(), right, down, size, frame)),
  };
}

const ARROWS: Record<string, [number, number]> = {
  ArrowLeft: [STEP, 0], ArrowRight: [-STEP, 0], ArrowUp: [0, STEP], ArrowDown: [0, -STEP],
};
