/** Places for a diagram's steps, lines and labels. */
import dagre from "@dagrejs/dagre";
import type { Step } from "./api";
import { inFull, lines, OUTPUT, type Line } from "./flow";

export const BOX = { width: 200, height: 76 };
/** Room on a line for the button that adds a step there. */
export const PLUS = 42;
const BELOW = 26; // Room for the button under the lowest step
const LABEL = { letter: 8, widest: 120, rule: 170, height: 22, outcome: 106 }; // The last is for "(not chosen)", under a rule

export interface Point {
  x: number;
  y: number;
}

export interface Placed extends Line {
  points: Point[];
  label: string;
  /** The middle of its label. */
  at: Point;
  /** Where a step can be added. */
  plus?: Point;
}

export interface Layout {
  boxes: (Point & { id: string })[];
  lines: Placed[];
  width: number;
  height: number;
}

/** What to write on a line. Most only pass an output, so those say nothing, and the key explains them. */
export function labelOf({ carries, flaws, label }: Line): string {
  if (label !== undefined) return label;
  if (!carries) return "";
  if (!carries.length) return "then";
  return carries.length === 1 && carries[0] === OUTPUT ? "" : carries.map((name) => inFull(name, flaws)).join(", ");
}

const wide = (label: string, isRule = false) => (label ? Math.min(isRule ? LABEL.rule : LABEL.widest, label.length * LABEL.letter + 10) : 0);

/** Arrange steps in columns, left to right, with lines that go round them and room for labels, and for adding steps. */
export function layout(steps: Step[], adding = false, outcomes = false): Layout {
  const graph = new dagre.graphlib.Graph()
    .setGraph({ rankdir: "LR", nodesep: adding ? 32 : 24, edgesep: 24, ranksep: 64 })
    .setDefaultEdgeLabel(() => ({}));
  for (const { id } of steps) graph.setNode(id, { ...BOX });
  const found = lines(steps).map((line) => ({ ...line, label: labelOf(line), room: wide(labelOf(line), line.label !== undefined), isRule: line.label !== undefined }));
  for (const { from, to, label, room, isRule } of found) {
    graph.setEdge(from, to, {
      width: Math.max(room, isRule && outcomes ? LABEL.outcome : 0) + (adding ? PLUS : 0), labelpos: "c",
      height: adding ? PLUS : label ? LABEL.height * (isRule && outcomes ? 2 : 1) : 0,
    });
  }
  dagre.layout(graph);
  const { width = BOX.width, height = BOX.height } = graph.graph();
  return {
    width, height: height + (adding ? BELOW : 0),
    boxes: steps.map(({ id }) => {
      const { x, y } = graph.node(id);
      return { id, x: x - BOX.width / 2, y: y - BOX.height / 2 };
    }),
    lines: found.map(({ room, ...line }) => {
      const [start, end, edge] = [graph.node(line.from), graph.node(line.to), graph.edge(line.from, line.to)];
      return {
        ...line, at: { x: (edge.x ?? start.x) - (adding ? PLUS / 2 : 0), y: edge.y ?? start.y },
        ...(adding && { plus: { x: (edge.x ?? start.x) + room / 2, y: edge.y ?? start.y } }),
        points: [
          { x: start.x + BOX.width / 2, y: start.y }, ...edge.points.slice(1, -1), { x: end.x - BOX.width / 2, y: end.y },
        ],
      };
    }),
  };
}

/** Curves through some points, each with its start, two handles and end. They leave and arrive level. */
export const bends = (points: Point[]): [Point, Point, Point, Point][] => points.slice(1).map((end, index) => {
  const start = points[index]!;
  const middle = (start.x + end.x) / 2;
  return [start, { x: middle, y: start.y }, { x: middle, y: end.y }, end];
});

export const pathOf = (points: Point[]) => `M${points[0]!.x},${points[0]!.y}`
  + bends(points).map(([, one, two, end]) => `C${one.x},${one.y} ${two.x},${two.y} ${end.x},${end.y}`).join("");
