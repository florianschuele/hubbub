/**
 * The Hof's site plan: a plot's outline and where its areas lie, drawn
 * from numbers. Everything is in metres, x to the east and y to the south
 * of wherever the household put its origin, so north is up. There is no
 * picture: a plan is a handful of shapes, small enough to sync like any
 * record and to come with a Hof file.
 */

import type { HofArea, HofPlot } from "./types";

export type Point = [number, number];
export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}
export interface Circle {
  cx: number;
  cy: number;
  radius: number;
}
export interface Polygon {
  points: Point[];
}
export type HofShape = Rect | Circle | Polygon;

export const isRect = (shape: HofShape): shape is Rect => "w" in shape;
export const isCircle = (shape: HofShape): shape is Circle => "radius" in shape;
export const isPolygon = (shape: HofShape): shape is Polygon => "points" in shape;

/** The shape of an area if it has a usable one (what is stored is checked by the server, but may be older). */
export function shapeOf(area: Pick<HofArea, "shape">): HofShape | undefined {
  const shape = area.shape as HofShape | null | undefined;
  if (!shape || typeof shape !== "object") return undefined;
  if (isRect(shape)) return shape.w > 0 && shape.h > 0 ? shape : undefined;
  if (isCircle(shape)) return shape.radius > 0 ? shape : undefined;
  return Array.isArray(shape.points) && shape.points.length >= 3 ? shape : undefined;
}

export function outlineOf(plot: Pick<HofPlot, "outline">): Point[] | undefined {
  const outline = plot.outline as Point[] | null | undefined;
  return Array.isArray(outline) && outline.length >= 3 ? outline : undefined;
}

/** The corners that enclose a shape. */
function extent(shape: HofShape): Point[] {
  if (isRect(shape)) return [[shape.x, shape.y], [shape.x + shape.w, shape.y + shape.h]];
  if (isCircle(shape)) return [[shape.cx - shape.radius, shape.cy - shape.radius], [shape.cx + shape.radius, shape.cy + shape.radius]];
  return shape.points;
}

/** The rectangle everything drawn on a plot fits in, or undefined if nothing is drawn. */
export function boundsOf(plot: Pick<HofPlot, "outline">, areas: Pick<HofArea, "shape">[]): Rect | undefined {
  const points: Point[] = [...(outlineOf(plot) ?? [])];
  for (const area of areas) {
    const shape = shapeOf(area);
    if (shape) points.push(...extent(shape));
  }
  if (!points.length) return undefined;
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  const [x, y] = [Math.min(...xs), Math.min(...ys)];
  return { x, y, w: Math.max(...xs) - x || 1, h: Math.max(...ys) - y || 1 };
}

/** Whether a plot has a plan worth drawing: an outline, or at least one area with a place. */
export const hasPlan = (plot: Pick<HofPlot, "outline">, areas: Pick<HofArea, "shape">[]) =>
  boundsOf(plot, areas) !== undefined;

/** The middle of a shape, for its label. */
export function centerOf(shape: HofShape): Point {
  if (isRect(shape)) return [shape.x + shape.w / 2, shape.y + shape.h / 2];
  if (isCircle(shape)) return [shape.cx, shape.cy];
  const xs = shape.points.map((p) => p[0]);
  const ys = shape.points.map((p) => p[1]);
  return [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2];
}

/** How much room a shape has, for the size of its label: [width, height]. */
export function roomOf(shape: HofShape): Point {
  if (isRect(shape)) return [shape.w, shape.h];
  if (isCircle(shape)) return [shape.radius * 2, shape.radius * 2];
  const xs = shape.points.map((p) => p[0]);
  const ys = shape.points.map((p) => p[1]);
  return [Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)];
}

/** "1.5,2 6.5,2 …" for an SVG polygon. */
export const pointsAttr = (points: Point[]) => points.map(([x, y]) => `${x},${y}`).join(" ");

/** A plot that is a plain rectangle: its outline from a width and a length. */
export const rectOutline = (width: number, length: number): Point[] => [[0, 0], [width, 0], [width, length], [0, length]];

/** The width and length of an outline that is a plain rectangle at the origin, else undefined. */
export function rectOf(outline: Point[] | undefined): { width: number; length: number } | undefined {
  if (!outline || outline.length !== 4) return undefined;
  const [a, b, c, d] = outline;
  const plain = a[0] === 0 && a[1] === 0 && b[1] === 0 && c[0] === b[0] && d[0] === 0 && d[1] === c[1];
  return plain && b[0] > 0 && c[1] > 0 ? { width: b[0], length: c[1] } : undefined;
}

/** What fits into a bed on a small plan: its number ("Beet 12" is "12"), else its first letters. */
export function shortLabel(name: string): string {
  const number = name.match(/(\d+)\s*$/);
  return number ? number[1] : name.trim().slice(0, 2);
}

/** A shape moved by so many metres east and south (dragged on the plan). */
export function moved(shape: HofShape, dx: number, dy: number): HofShape {
  const round = (value: number) => Math.round(value * 100) / 100;
  if (isRect(shape)) return { ...shape, x: round(shape.x + dx), y: round(shape.y + dy) };
  if (isCircle(shape)) return { ...shape, cx: round(shape.cx + dx), cy: round(shape.cy + dy) };
  return { points: shape.points.map(([x, y]): Point => [round(x + dx), round(y + dy)]) };
}

/** A distance snapped to the plan's grid (a quarter of a metre). */
export const snap = (metres: number, grid = 0.25) => Math.round(metres / grid) * grid;
