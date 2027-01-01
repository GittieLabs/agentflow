/** Which part of a diagram is in its frame. It never leaves the frame, whatever the zoom. */

export interface View {
  x: number;
  y: number;
  zoom: number;
}

interface Point {
  x: number;
  y: number;
}

interface Size {
  width: number;
  height: number;
}

export const ZOOM = { least: 0.2, most: 2, readable: 0.6 };
const EDGE = 6; // Room for the outline of a selected step

/** How far the diagram can go in one direction: from, to. They are the same if all of it fits. */
function limits(size: number, frame: number, zoom: number, where: "start" | "middle"): [number, number] {
  const spare = frame - size * zoom;
  if (spare < 2 * EDGE) return [spare - EDGE, EDGE];
  return where === "start" ? [EDGE, EDGE] : [spare / 2, spare / 2];
}

const between = (value: number, [least, most]: [number, number]) => Math.min(most, Math.max(least, value));

/** As near to where it was as the frame allows. */
export const inside = ({ x, y, zoom }: View, size: Size, frame: Size): View => ({
  x: between(x, limits(size.width, frame.width, zoom, "start")), y: between(y, limits(size.height, frame.height, zoom, "middle")), zoom,
});

/** All of it, unless that would be smaller than `least`. Then it is the start. */
export function fit(size: Size, frame: Size, least: number): View {
  const zoom = Math.max(least, Math.min(1, (frame.width - 2 * EDGE) / size.width, (frame.height - 2 * EDGE) / size.height));
  return inside({ x: EDGE, y: EDGE, zoom }, size, frame);
}

export const move = ({ x, y, zoom }: View, right: number, down: number, size: Size, frame: Size) =>
  inside({ x: x + right, y: y + down, zoom }, size, frame);

/** Move as little as is needed to see all of one step. */
export function bringIn(view: View, step: Point & Size, size: Size, frame: Size): View {
  const into = (at: number, start: number, length: number, room: number) => {
    const [from, to] = [at + start * view.zoom, at + (start + length) * view.zoom];
    return from < EDGE ? at + EDGE - from : to > room - EDGE ? at - Math.min(to - room + EDGE, from - EDGE) : at;
  };
  return inside({
    x: into(view.x, step.x, step.width, frame.width), y: into(view.y, step.y, step.height, frame.height), zoom: view.zoom,
  }, size, frame);
}

/** Keep a step where it is on the screen when it gets another place in the diagram. */
export const hold = ({ x, y, zoom }: View, was: Point, now: Point, size: Size, frame: Size): View =>
  inside({ x: x + (was.x - now.x) * zoom, y: y + (was.y - now.y) * zoom, zoom }, size, frame);

/** Zoom around the middle of the frame. */
export function zoomBy(view: View, times: number, size: Size, frame: Size): View {
  const zoom = between(view.zoom * times, [ZOOM.least, ZOOM.most]);
  const keep = (at: number, length: number) => length / 2 - ((length / 2 - at) / view.zoom) * zoom;
  return inside({ x: keep(view.x, frame.width), y: keep(view.y, frame.height), zoom }, size, frame);
}

/** The same limits, as the diagram library takes them: two corners. */
export function reach(zoom: number, size: Size, frame: Size): [[number, number], [number, number]] {
  const [left, right] = limits(size.width, frame.width, zoom, "start");
  const [top, bottom] = limits(size.height, frame.height, zoom, "middle");
  return [[-right / zoom, -bottom / zoom], [(frame.width - left) / zoom, (frame.height - top) / zoom]];
}

export const inView = ({ x, y, zoom }: View, size: Size, frame: Size) =>
  x >= 0 && y >= 0 && x + size.width * zoom <= frame.width && y + size.height * zoom <= frame.height;
