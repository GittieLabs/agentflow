import dagre from "@dagrejs/dagre";
import { Handle, Position, ReactFlow, useReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/base.css";
import { useEffect, useMemo } from "react";
import type { Approval, Run, Step } from "./api";

const WIDTH = 180;
const HEIGHT = 64;

export type State = "waiting" | "running" | "held" | "completed" | "failed" | "cancelled" | "skipped";

/** Place steps in columns, left to right. */
export function arrange(steps: Step[]): { id: string; x: number; y: number }[] {
  const graph = new dagre.graphlib.Graph()
    .setGraph({ rankdir: "LR", nodesep: 24, ranksep: 64 })
    .setDefaultEdgeLabel(() => ({}));
  const known = new Set(steps.map((step) => step.id));
  for (const { id } of steps) graph.setNode(id, { width: WIDTH, height: HEIGHT });
  for (const { id, next } of steps) {
    for (const following of next) if (known.has(following)) graph.setEdge(id, following);
  }
  dagre.layout(graph);
  return steps.map(({ id }) => {
    const { x, y } = graph.node(id);
    return { id, x: x - WIDTH / 2, y: y - HEIGHT / 2 };
  });
}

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
    words += `, ${Math.min(record.iterations.length + busy, total)} of ${total}`;
  }
  return { state, words };
}

export interface Shown {
  state: State;
  words: string;
}

type StepNode = Node<{ step: Step; shown?: Shown; selected: boolean; onSelect?: (id: string) => void }, "step">;

function StepBox({ data: { step, shown, selected, onSelect } }: NodeProps<StepNode>) {
  const content = (
    <>
      <span className="step-name">{step.id}</span>
      <span className="step-words">{shown?.words ?? (step.repeats ? "Repeats" : step.agent ?? step.handler)}</span>
    </>
  );
  return (
    <>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      {onSelect ? (
        <button className={`step ${shown?.state ?? ""} nodrag nopan`} aria-pressed={selected} onClick={() => onSelect(step.id)}>
          {content}
        </button>
      ) : <div className="step">{content}</div>}
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </>
  );
}

const NODE_TYPES = { step: StepBox };

interface Props {
  steps: Step[];
  shown?: Record<string, Shown>;
  selected?: string;
  onSelect?: (id: string) => void;
}

export function Graph({ steps, shown, selected, onSelect }: Props) {
  // Polling brings an equal graph each time, and arranging it is the slow part
  const shape = JSON.stringify(steps);
  const places = useMemo(() => arrange(JSON.parse(shape)), [shape]);
  const nodes: StepNode[] = steps.map((step, index) => ({
    id: step.id, type: "step", position: places[index]!, width: WIDTH, height: HEIGHT,
    data: { step, shown: shown?.[step.id], selected: selected === step.id, onSelect },
  }));
  const edges: Edge[] = steps.flatMap((step) => step.next.map((following) => {
    const reached = shown?.[following]?.state ?? "waiting";
    return {
      id: `${step.id} ${following}`, source: step.id, target: following, type: "smoothstep",
      className: reached === "skipped" ? "waiting" : reached,
    };
  }));
  const rows = Math.max(...places.map(({ y }) => y)) - Math.min(...places.map(({ y }) => y)) + HEIGHT;
  return (
    <div className="graph" style={{ height: Math.min(Math.max(rows + 48, 130), 420) }}>
      <ReactFlow
        nodes={nodes} edges={edges} nodeTypes={NODE_TYPES} fitView fitViewOptions={{ maxZoom: 1, padding: 0.08 }}
        minZoom={0.2} nodesDraggable={false} nodesConnectable={false} nodesFocusable={false} edgesFocusable={false}
        elementsSelectable={false} zoomOnScroll={false} preventScrolling={false} zoomOnDoubleClick={false}
      >
        <KeepInView shape={shape} />
      </ReactFlow>
    </div>
  );
}

/** Fit the graph again when it, or the window, changes. */
function KeepInView({ shape }: { shape: string }) {
  const { fitView } = useReactFlow();
  useEffect(() => {
    const fit = () => void fitView({ maxZoom: 1, padding: 0.08 });
    fit();
    addEventListener("resize", fit);
    return () => removeEventListener("resize", fit);
  }, [fitView, shape]);
  return null;
}
