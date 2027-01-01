import { describe, expect, it } from "vitest";
import { bringIn, fit, hold, inView, move, reach, zoomBy, type View } from "./view";

const FRAME = { width: 800, height: 400 };
const SMALL = { width: 400, height: 100 };
const WIDE = { width: 2000, height: 300 };

describe("looking at a diagram", () => {
  it("starts on the left, in the middle, and never too small to read", () => {
    expect(fit(SMALL, FRAME, 0.6)).toEqual({ x: 6, y: 150, zoom: 1 });
    expect(fit(WIDE, FRAME, 0.6)).toEqual({ x: 6, y: 110, zoom: 0.6 });
  });
  it("can show all of it", () => {
    const view = fit(WIDE, FRAME, 0.2);
    expect(view.zoom).toBeCloseTo(788 / 2000);
    expect(inView(view, WIDE, FRAME)).toBe(true);
    expect(inView(fit(WIDE, FRAME, 0.6), WIDE, FRAME)).toBe(false);
  });
  it("moves only as far as there is more to see", () => {
    const view = fit(WIDE, FRAME, 0.6);
    expect(move(view, -40, -40, WIDE, FRAME)).toEqual({ ...view, x: -34 });
    expect(move(view, -9999, 0, WIDE, FRAME).x).toBe(800 - 6 - 1200);
    expect(move(view, 9999, 0, WIDE, FRAME)).toEqual(view);
    expect(move(fit(SMALL, FRAME, 0.6), 50, 50, SMALL, FRAME)).toEqual(fit(SMALL, FRAME, 0.6));
  });
  it("zooms around the middle, from 0.2 to 2, without leaving it", () => {
    const closer = zoomBy(fit(WIDE, FRAME, 0.6), 1.25, WIDE, FRAME);
    expect(closer.zoom).toBeCloseTo(0.75);
    expect((400 - closer.x) / closer.zoom).toBeCloseTo((400 - 6) / 0.6);
    let view: View = closer;
    for (let n = 0; n < 20; n++) view = zoomBy(view, 1.25, WIDE, FRAME);
    expect(view.zoom).toBe(2);
    for (let n = 0; n < 20; n++) view = zoomBy(view, 0.8, WIDE, FRAME);
    expect(view.zoom).toBe(0.2);
    expect(view.x).toBe(6);
  });
  it("keeps a step where it is when it moves in the diagram, as far as the edges allow", () => {
    const view = { x: -300, y: -200, zoom: 2 };
    const size = { width: 2000, height: 600 };
    expect(hold(view, { x: 200, y: 150 }, { x: 450, y: 170 }, size, FRAME)).toEqual({ x: -800, y: -240, zoom: 2 });
    expect(hold(view, { x: 200, y: 150 }, { x: 0, y: 150 }, size, FRAME)).toEqual({ x: 6, y: -200, zoom: 2 });
  });
  it("gives the library the same limits", () => {
    const view = fit(WIDE, FRAME, 0.6);
    const [[left, top], [right, bottom]] = reach(0.6, WIDE, FRAME);
    expect([-left * 0.6, -top * 0.6]).toEqual([view.x, view.y].map((n) => expect.closeTo(n)));
    expect(right * 0.6).toBeCloseTo(1206);
    expect((bottom - top) * 0.6).toBeCloseTo(400);
  });
});

it("moves only as far as a step needs to be seen", () => {
  const view = { x: 6, y: 50, zoom: 1 };
  const step = (x: number) => ({ x, y: 0, width: 200, height: 76 });
  expect(bringIn(view, step(300), WIDE, FRAME)).toEqual(view); // It is in view already
  const later = bringIn(view, step(1000), WIDE, FRAME);
  expect(later.x + 1200).toBe(FRAME.width - 6);
  expect(bringIn(later, step(300), WIDE, FRAME).x + 300).toBe(6);
});
