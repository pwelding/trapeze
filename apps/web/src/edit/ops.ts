/** Pure helpers that turn editor gestures into edit operations. */
import type { BBox, Operation, TextRun } from "./types";

export const round2 = (n: number) => Math.round(n * 100) / 100;

/** QuadPoints for a box: top-left, top-right, bottom-left, bottom-right. */
export function quad([x0, y0, x1, y1]: BBox): number[] {
  return [x0, y1, x1, y1, x0, y0, x1, y0].map(round2);
}

function overlaps(a: BBox, b: BBox): boolean {
  return a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
}

/**
 * Highlight quads for a dragged box: the parts of text runs it touches (clipped left and
 * right to the drag, full line height), or the box itself over non-text areas.
 */
export function highlightQuads(box: BBox, runs: TextRun[]): number[][] {
  const hits = runs.filter((r) => overlaps(box, r.bbox));
  if (hits.length === 0) return [quad(box)];
  return hits.map((r) => {
    const multiLine = hits.length > 1;
    const x0 = multiLine ? r.bbox[0] : Math.max(r.bbox[0], box[0]);
    const x1 = multiLine ? r.bbox[2] : Math.min(r.bbox[2], box[2]);
    return quad([x0, r.bbox[1], x1, r.bbox[3]]);
  });
}

/** New page order after moving `pages` (1-based, any order) to sit before position `before`. */
export function moveOrder(count: number, pages: number[], before: number): number[] {
  const moving = [...new Set(pages)].sort((a, b) => a - b);
  const rest = Array.from({ length: count }, (_, i) => i + 1).filter((p) => !moving.includes(p));
  const insertAt = rest.filter((p) => p < before).length;
  return [...rest.slice(0, insertAt), ...moving, ...rest.slice(insertAt)];
}

export const isIdentity = (order: number[]) => order.every((p, i) => p === i + 1);

/** Where the current page ends up after a reorder. */
export function pageAfterReorder(order: number[], page: number): number {
  return order.indexOf(page) + 1;
}

/** Parse "1-3, 5, 7-8" into split ranges, checking them against the page count. */
export function parseRanges(text: string, count: number): string[] | string {
  const parts = text.split(",").map((p) => p.trim()).filter(Boolean);
  if (parts.length === 0) return "Enter at least one range, like 1-3, 4-6.";
  for (const p of parts) {
    const m = /^(\d+)\s*(?:-\s*(\d+))?$/.exec(p);
    if (!m) return `"${p}" is not a page or range.`;
    const lo = Number(m[1]);
    const hi = Number(m[2] ?? m[1]);
    if (lo < 1 || hi < lo || hi > count) return `"${p}" is outside pages 1 to ${count}.`;
  }
  return parts.map((p) => p.replace(/\s+/g, ""));
}

export function describe(op: Operation): string {
  switch (op.op) {
    case "rotate_pages":
      return op.pages.length > 1 ? `Rotate ${op.pages.length} pages` : `Rotate page ${op.pages[0]}`;
    case "delete_pages":
      return op.pages.length > 1 ? `Delete ${op.pages.length} pages` : `Delete page ${op.pages[0]}`;
    case "reorder_pages":
      return "Reorder pages";
    case "insert_pages":
      return op.source === "blank" ? "Insert blank page" : "Insert pages";
    case "extract_pages":
      return "Keep selected pages";
    case "merge":
      return "Append document";
    case "split":
      return "Split";
    case "add_text":
      return "Add text";
    case "add_image":
      return "Add image";
    case "add_shape":
      return `Add ${op.kind === "rect" ? "rectangle" : op.kind}`;
    case "add_highlight":
      return "Highlight";
    case "add_note":
      return "Add note";
    case "replace_text":
      return "Edit text";
    case "delete_object":
      return "Delete object";
    case "move_object":
      return "Move object";
    case "set_metadata":
      return "Document properties";
    case "watermark":
      return "Watermark";
    case "set_password":
      return "Password";
  }
}
