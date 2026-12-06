import { describe, expect, it } from "vitest";
import * as H from "./history";
import { highlightQuads, moveOrder, pageAfterReorder, parseRanges, quad } from "./ops";
import type { InspectResult, TextRun } from "./types";
import { boxToScreen, deltaToPdf, dragToBox, size, toPdf, toScreen, transform } from "./viewport";
import { editedName } from "./download";
import { handoffId } from "./handoff";

const info = { page_count: 1 } as InspectResult;
const v = (label: string): H.Version => ({ blob: new Blob([label]), info, label, warnings: [] });

describe("history", () => {
  it("undoes, redoes and drops redo steps on a new edit", () => {
    let h = H.push(H.emptyHistory, v("Open"));
    h = H.push(h, v("Rotate"));
    h = H.push(h, v("Delete"));
    expect(H.undoLabel(h)).toBe("Delete");
    h = H.undo(h);
    expect(H.current(h)?.label).toBe("Rotate");
    expect(H.redoLabel(h)).toBe("Delete");
    h = H.push(h, v("Text"));
    expect(H.canRedo(h)).toBe(false);
    expect(h.versions.map((x) => x.label)).toEqual(["Open", "Rotate", "Text"]);
    h = H.undo(H.undo(H.undo(h)));
    expect(H.current(h)?.label).toBe("Open");
    expect(H.canUndo(h)).toBe(false);
  });

  it("caps the number of versions", () => {
    let h = H.emptyHistory;
    for (let i = 0; i < H.MAX_VERSIONS + 5; i++) h = H.push(h, v(String(i)));
    expect(h.versions).toHaveLength(H.MAX_VERSIONS);
    expect(H.current(h)?.label).toBe(String(H.MAX_VERSIONS + 4));
  });
});

describe("viewport", () => {
  const box: [number, number, number, number] = [0, 0, 600, 800];

  it("matches pdf.js for an unrotated page", () => {
    const m = transform({ box, rotation: 0, scale: 1 });
    expect(m).toEqual([1, 0, 0, -1, 0, 800]);
    expect(toScreen(m, 0, 0)).toEqual([0, 800]);
    expect(size({ box, rotation: 0, scale: 2 })).toEqual({ width: 1200, height: 1600 });
  });

  it("matches pdf.js for rotated pages", () => {
    expect(transform({ box, rotation: 90, scale: 1 })).toEqual([0, 1, 1, 0, 0, 0]);
    expect(transform({ box, rotation: 180, scale: 1 })).toEqual([-1, 0, 0, 1, 600, 0]);
    expect(transform({ box, rotation: 270, scale: 1 })).toEqual([0, -1, -1, 0, 800, 600]);
    expect(size({ box, rotation: 90, scale: 1 })).toEqual({ width: 800, height: 600 });
  });

  it("handles a view box that does not start at the origin", () => {
    // Values taken from pdf.js getViewport() for the same boxes and rotations.
    expect(transform({ box: [100, 50, 700, 850], rotation: 90, scale: 1 })).toEqual([0, 1, 1, 0, -50, -100]);
    expect(transform({ box: [100, 50, 700, 850], rotation: 270, scale: 1 })).toEqual([0, -1, -1, 0, 850, 700]);
    const m = transform({ box: [100, 50, 700, 850], rotation: 0, scale: 1 });
    expect(toScreen(m, 100, 850)).toEqual([0, 0]);
    expect(toScreen(m, 700, 50)).toEqual([600, 800]);
  });

  it("round-trips points, boxes and drags", () => {
    for (const rotation of [0, 90, 180, 270]) {
      const m = transform({ box, rotation, scale: 1.5 });
      const [sx, sy] = toScreen(m, 123, 456);
      const [x, y] = toPdf(m, sx, sy);
      expect(x).toBeCloseTo(123);
      expect(y).toBeCloseTo(456);
      const r = boxToScreen(m, [10, 20, 110, 70]);
      const back = dragToBox(m, [r.left, r.top], [r.left + r.width, r.top + r.height]);
      back.forEach((n, i) => expect(n).toBeCloseTo([10, 20, 110, 70][i]));
    }
    const m = transform({ box, rotation: 0, scale: 2 });
    const [dx, dy] = deltaToPdf(m, 20, 10);
    expect(dx).toBeCloseTo(10);
    expect(dy).toBeCloseTo(-5);
  });
});

describe("ops", () => {
  const run = (text: string, bbox: [number, number, number, number]): TextRun => ({
    id: text, text, bbox, font: "F", font_embedded: true, size: 12, color: "#000000",
  });

  it("builds highlight quads from the text under a drag", () => {
    const runs = [run("a", [72, 700, 300, 712]), run("b", [72, 680, 250, 692])];
    expect(highlightQuads([100, 705, 200, 710], runs)).toEqual([quad([100, 700, 200, 712])]);
    expect(highlightQuads([80, 685, 120, 710], runs)).toEqual([quad([72, 700, 300, 712]), quad([72, 680, 250, 692])]);
    expect(highlightQuads([400, 100, 450, 150], runs)).toEqual([[400, 150, 450, 150, 400, 100, 450, 100]]);
  });

  it("computes page moves", () => {
    expect(moveOrder(5, [4], 2)).toEqual([1, 4, 2, 3, 5]);
    expect(moveOrder(5, [1, 2], 6)).toEqual([3, 4, 5, 1, 2]);
    expect(moveOrder(3, [2], 2)).toEqual([1, 2, 3]);
    expect(pageAfterReorder([3, 1, 2], 1)).toBe(2);
  });

  it("parses split ranges", () => {
    expect(parseRanges("1-2, 3 , 4 - 5", 5)).toEqual(["1-2", "3", "4-5"]);
    expect(parseRanges("1-9", 5)).toMatch(/outside/);
    expect(parseRanges("x", 5)).toMatch(/not a page/);
    expect(parseRanges(" ", 5)).toMatch(/at least one/);
  });
});

describe("misc", () => {
  it("names downloads and reads hand-off links", () => {
    expect(editedName("report.final.pdf")).toBe("report.final-edited.pdf");
    expect(editedName("x.pdf", "split", "zip")).toBe("x-split.zip");
    expect(handoffId("?doc=AbC_123-xyzXYZ0987")).toBe("AbC_123-xyzXYZ0987");
    expect(handoffId("?doc=../../etc")).toBeNull();
    expect(handoffId("")).toBeNull();
  });
});
