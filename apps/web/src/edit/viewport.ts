/**
 * Page space <-> screen space, matching pdf.js PageViewport for a page's view box and rotation,
 * so overlays line up with what pdf.js draws. PDF space has its origin bottom-left; screen
 * space top-left, in CSS pixels.
 */
import type { BBox } from "./types";

export type Matrix = [number, number, number, number, number, number];

/** CSS pixels per PDF point at 100% zoom (a point is 1/72 in, a CSS pixel 1/96 in). */
export const PX_PER_PT = 96 / 72;

export interface View {
  box: BBox; // pdf.js page.view (crop box)
  rotation: number; // 0, 90, 180, 270 (page /Rotate)
  scale: number; // CSS px per point
}

export function transform({ box, rotation, scale }: View): Matrix {
  const [x0, y0, x1, y1] = box;
  const cx = (x0 + x1) / 2;
  const cy = (y0 + y1) / 2;
  let [a, b, c, d] = [1, 0, 0, -1];
  switch (((rotation % 360) + 360) % 360) {
    case 90:
      [a, b, c, d] = [0, 1, 1, 0];
      break;
    case 180:
      [a, b, c, d] = [-1, 0, 0, 1];
      break;
    case 270:
      [a, b, c, d] = [0, -1, -1, 0];
      break;
  }
  const offX = a === 0 ? Math.abs(cy - y0) * scale : Math.abs(cx - x0) * scale;
  const offY = a === 0 ? Math.abs(cx - x0) * scale : Math.abs(cy - y0) * scale;
  return [
    a * scale,
    b * scale,
    c * scale,
    d * scale,
    offX - a * scale * cx - c * scale * cy,
    offY - b * scale * cx - d * scale * cy,
  ];
}

export function size(view: View): { width: number; height: number } {
  const [x0, y0, x1, y1] = view.box;
  const w = (x1 - x0) * view.scale;
  const h = (y1 - y0) * view.scale;
  return view.rotation % 180 === 0 ? { width: w, height: h } : { width: h, height: w };
}

export function toScreen(m: Matrix, x: number, y: number): [number, number] {
  return [m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]];
}

export function toPdf(m: Matrix, sx: number, sy: number): [number, number] {
  const det = m[0] * m[3] - m[1] * m[2];
  const x = (m[3] * (sx - m[4]) - m[2] * (sy - m[5])) / det;
  const y = (-m[1] * (sx - m[4]) + m[0] * (sy - m[5])) / det;
  return [x, y];
}

/** A PDF-space box as a screen rectangle {left, top, width, height}. */
export function boxToScreen(m: Matrix, [x0, y0, x1, y1]: BBox) {
  const [ax, ay] = toScreen(m, x0, y0);
  const [bx, by] = toScreen(m, x1, y1);
  return {
    left: Math.min(ax, bx),
    top: Math.min(ay, by),
    width: Math.abs(bx - ax),
    height: Math.abs(by - ay),
  };
}

/** Two screen points (a drag) as a normalised PDF-space box. */
export function dragToBox(m: Matrix, a: [number, number], b: [number, number]): BBox {
  const [x0, y0] = toPdf(m, a[0], a[1]);
  const [x1, y1] = toPdf(m, b[0], b[1]);
  return [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)];
}

/** A screen-space offset as a PDF-space offset (for moving objects). */
export function deltaToPdf(m: Matrix, dx: number, dy: number): [number, number] {
  const [ox, oy] = toPdf(m, 0, 0);
  const [px, py] = toPdf(m, dx, dy);
  return [px - ox, py - oy];
}


