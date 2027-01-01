import { describe, expect, it } from "vitest";
import type { Step } from "./api";
import { BOX, bends, labelOf, layout, PLUS, type Layout, type Placed, type Point } from "./layout";

type To = [string, (string | null)[]]; // null carries its output
/** Steps from what each leads to, and what it passes there. */
function steps(all: Record<string, To[]>): Step[] {
  return Object.entries(all).map(([id, next]) => ({
    id, agent: "writer", handler: null, repeats: false, next: next.map(([to]) => to), when: "ready", repeats_for: null,
    inputs: Object.entries(all).flatMap(([step, to]) => to.filter(([name]) => name === id)
      .flatMap(([, carried]) => carried.map((artifact, index) => ({ name: `${step} ${index}`, step, artifact })))),
  }));
}
const out: (string | null)[] = [null];
const BRANCH = steps({ a: [["b", out], ["c", []]], b: [["d", ["a result with a long name"]]], c: [["d", out]], d: [] });
const SKIPS_A_STEP = steps({ a: [["b", out], ["d", []]], b: [["c", ["items"]]], c: [["d", out]], d: [] });
const TWELVE = steps(Object.fromEntries(Array.from({ length: 12 }, (_, n) => [
  `s${n + 1}`, [2 * n + 2, 2 * n + 3].filter((k) => k <= 12).map((k): To => [`s${k}`, k % 3 ? out : []]),
])));
const MANY_JOIN = steps({ a: ["b", "c", "d", "e"].map((to): To => [to, ["part"]]), b: [["f", ["one"]]], c: [["f", ["two"]]], d: [["f", []]], e: [["f", out]], f: [] });

/** The boxes that a line goes behind, other than its own two. */
function crossed(line: Placed, { boxes }: Layout): string[] {
  const inside = (x: number, y: number, box: Layout["boxes"][number]) =>
    x > box.x + 1 && x < box.x + BOX.width - 1 && y > box.y + 1 && y < box.y + BOX.height - 1;
  const spots = bends(line.points).flatMap(([p, q, r, s]) => Array.from({ length: 21 }, (_, n) => {
    const t = n / 20;
    const at = (axis: "x" | "y") => (1 - t) ** 3 * p[axis] + 3 * (1 - t) ** 2 * t * q[axis] + 3 * (1 - t) * t * t * r[axis] + t ** 3 * s[axis];
    return [at("x"), at("y")] as const;
  }));
  return boxes.filter((box) => box.id !== line.from && box.id !== line.to && spots.some(([x, y]) => inside(x, y, box))).map(({ id }) => id);
}
const overlapping = ({ lines }: Layout) => lines.filter(({ label }) => label).filter((one, index, all) => all.slice(index + 1)
  .some((other) => Math.abs(one.at.x - other.at.x) < 40 && Math.abs(one.at.y - other.at.y) < 18));

describe("layout", () => {
  it.each(Object.entries({ BRANCH, SKIPS_A_STEP, TWELVE, MANY_JOIN }))("keeps lines off boxes, and labels apart: %s", (_, given) => {
    const made = layout(given);
    expect(made.lines.flatMap((line) => crossed(line, made))).toEqual([]);
    expect(overlapping(made)).toEqual([]);
    for (const { x, y } of made.boxes) expect([x >= 0, y >= 0, x + BOX.width <= made.width, y + BOX.height <= made.height]).not.toContain(false);
  });
  it.each(Object.entries({ BRANCH, SKIPS_A_STEP, TWELVE, MANY_JOIN }))("has room to add a step on every line: %s", (_, given) => {
    const made = layout(given, true);
    const far = (one: Point, other: Point, width: number, height: number) =>
      Math.abs(one.x - other.x) >= width || Math.abs(one.y - other.y) >= height;
    for (const [index, { plus, label, at }] of made.lines.entries()) {
      expect(plus).toBeDefined();
      for (const box of made.boxes) expect(far(plus!, { x: box.x + BOX.width / 2, y: box.y + BOX.height / 2 }, (BOX.width + PLUS) / 2, (BOX.height + PLUS) / 2)).toBe(true);
      for (const other of made.lines.slice(index + 1)) expect(far(plus!, other.plus!, PLUS, PLUS)).toBe(true);
      for (const other of made.lines.filter((each) => each.label)) expect(far(plus!, other.at, PLUS / 2 + 12, PLUS / 2 + 11)).toBe(true);
      if (label) expect(plus!.x - at.x).toBeGreaterThanOrEqual(PLUS / 2 + (Math.min(120, label.length * 8 + 10)) / 2);
    }
    expect(made.lines.flatMap((line) => crossed(line, made))).toEqual([]);
    expect(layout(given).lines.every(({ plus }) => plus === undefined)).toBe(true);
  });
  it("labels only what isn't a plain output", () => {
    const labels = (carries: string[] | null) => labelOf({ from: "a", to: "b", carries });
    expect([["output"], ["items"], ["output", "facts"], [], null].map(labels)).toEqual(["", "items", "output, facts", "then", ""]);
  });
  it("copes with steps that go round in a loop, or lead to themselves", () => {
    expect(layout(steps({ a: [["b", out]], b: [["a", out], ["b", []]] })).lines).toHaveLength(3);
  });
});
