import {
  BaseEdge, EdgeLabelRenderer, Handle, Position, ReactFlow, useReactFlow,
  type CoordinateExtent, type Edge, type EdgeProps, type Node, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/base.css";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type RefObject } from "react";
import type { Approval, Run, Step } from "./api";
import { fartherBack, marks } from "./flow";
import { BOX, layout, pathOf, type Point } from "./layout";

const EDGE = 6; // Room for the outline of a selected step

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

type LineEdge = Edge<{ points: Point[]; label: string; at: Point }, "line">;

function LineDrawing({ data }: EdgeProps<LineEdge>) {
  const { points, label, at } = data!;
  return (
    <>
      <BaseEdge path={pathOf(points)} />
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

const NODE_TYPES = { step: StepBox };
const EDGE_TYPES = { line: LineDrawing };

interface Props {
  steps: Step[];
  shown?: Record<string, Shown>;
  selected?: string;
  onSelect?: (id: string) => void;
}

export function Graph({ steps, shown, selected, onSelect }: Props) {
  const frame = useRef<HTMLDivElement>(null);
  // Polling brings an equal graph each time, and arranging it is the slow part
  const shape = JSON.stringify(steps);
  const { boxes, lines, width, height } = useMemo(() => layout(JSON.parse(shape)), [shape]);
  const nodes: StepNode[] = steps.map((step, index) => ({
    id: step.id, type: "step", position: boxes[index]!, ...BOX,
    data: { step, shown: shown?.[step.id], marks: marks(steps, step.id), selected: selected === step.id, onSelect },
  }));
  const edges: LineEdge[] = lines.map(({ from, to, carries, ...data }) => {
    const reached = shown?.[to]?.state ?? "waiting";
    return {
      id: JSON.stringify([from, to]), source: from, target: to, type: "line", data,
      className: `${reached === "skipped" ? "waiting" : reached} ${carries?.length === 0 ? "order" : ""}`,
    };
  });
  const place = (id: string) => boxes.find((box) => box.id === id)!;
  const farther = steps.flatMap(({ id }) => fartherBack(steps, id).map((from) => ({ from, to: id })))
    .filter(({ from, to }) => selected === from || selected === to);
  for (const { from, to } of farther) {
    const [start, end] = [place(from), place(to)];
    const points = [{ x: start.x + BOX.width, y: start.y + BOX.height / 2 }, { x: end.x, y: end.y + BOX.height / 2 }];
    edges.unshift({
      id: JSON.stringify([from, to, "farther"]), source: from, target: to, type: "line", className: "farther",
      data: { points, label: "", at: points[0]! },
    });
  }
  const [reach, setReach] = useState<CoordinateExtent>();
  const fitting = Math.min(height + 4 * EDGE, 420);
  const set = useRef("");
  useLayoutEffect(() => {
    const { style } = frame.current!;
    if (style.height !== set.current) return; // A person has chosen another
    style.height = set.current = `${fitting}px`;
  }, [fitting]);
  return (
    <div className="diagram">
      <div className="graph" ref={frame}>
        <ReactFlow
          nodes={nodes} edges={edges} nodeTypes={NODE_TYPES} edgeTypes={EDGE_TYPES}
          translateExtent={reach} minZoom={0.6} nodesDraggable={false} nodesConnectable={false} nodesFocusable={false} edgesFocusable={false}
          elementsSelectable={false} zoomOnScroll={false} preventScrolling={false} zoomOnDoubleClick={false}
        >
          <KeepInView frame={frame} width={width} height={height} onReach={setReach} />
        </ReactFlow>
      </div>
      <Key
        passes={lines.some(({ carries }) => carries?.length)} order={lines.some(({ carries }) => carries?.length === 0)}
        farther={farther.length > 0}
      />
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

/**
 * Keep the graph on the left, smaller if it is wide, but never too small to read.
 * It can be dragged only as far as there is more of it to see.
 */
function KeepInView({ frame, width, height, onReach }: {
  frame: RefObject<HTMLDivElement | null>; width: number; height: number; onReach: (reach: CoordinateExtent) => void;
}) {
  const { setViewport } = useReactFlow();
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      const space = entry!.contentRect;
      const zoom = Math.max(0.6, Math.min(1, (space.width - 2 * EDGE) / width, (space.height - 2 * EDGE) / height));
      const y = Math.max(EDGE, (space.height - height * zoom) / 2);
      const [left, top, margin] = [-EDGE / zoom, -y / zoom, EDGE / zoom];
      onReach([[left, top], [
        Math.max(left + space.width / zoom, width + margin), Math.max(top + space.height / zoom, height + margin),
      ]]);
      void setViewport({ x: EDGE, y, zoom });
    });
    observer.observe(frame.current!);
    return () => observer.disconnect();
  }, [setViewport, frame, width, height, onReach]);
  return null;
}
