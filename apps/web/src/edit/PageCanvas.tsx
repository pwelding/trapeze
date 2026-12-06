import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { highlightQuads, round2 } from "./ops";
import { renderPage } from "./pdfjs";
import type { Selection, Tool, ToolSettings } from "./tools";
import type { BBox, Operation, PageInfo } from "./types";
import { boxToScreen, deltaToPdf, dragToBox, size, toPdf, transform, type View } from "./viewport";

interface Props {
  doc: PDFDocumentProxy | null;
  page: PageInfo;
  scale: number;
  tool: Tool;
  settings: ToolSettings;
  selection: Selection;
  nudge: { id: string; dx: number; dy: number } | null;
  busy: boolean;
  onSelect: (s: Selection) => void;
  onCommit: (ops: Operation[], attachments?: File[]) => Promise<boolean>;
  onImageRequest: (box: BBox, isClick: boolean) => void;
}

type Drag =
  | { mode: "draw"; start: [number, number]; now: [number, number] }
  | { mode: "move"; id: string; start: [number, number]; now: [number, number] };

interface Draft {
  kind: "text" | "note";
  page: number;
  x: number; // PDF space
  y: number;
  left: number; // screen space
  top: number;
  text: string;
}

const CLICK_PX = 4;
/** Paths that cover most of the page (backgrounds, frames) are not offered for selection. */
const MAX_PATH_SHARE = 0.6;

export function PageCanvas(props: Props) {
  const { doc, page, scale, tool, settings, selection, nudge, busy, onSelect, onCommit, onImageRequest } = props;
  const canvas = useRef<HTMLCanvasElement>(null);
  const overlay = useRef<HTMLDivElement>(null);
  const [rendered, setRendered] = useState<{ box: BBox; rotation: number } | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [rawDraft, setDraft] = useState<Draft | null>(null);
  // A draft belongs to the page and tool it was started with.
  const draft = rawDraft && rawDraft.page === page.number && rawDraft.kind === tool ? rawDraft : null;

  const view: View = {
    box: rendered?.box ?? page.mediabox,
    rotation: rendered?.rotation ?? page.rotation,
    scale,
  };
  const m = transform(view);
  const dims = size(view);

  useEffect(() => {
    if (!doc || !canvas.current) return;
    const abort = new AbortController();
    renderPage(doc, page.number, canvas.current, scale, abort.signal)
      .then((r) => {
        if (r && !abort.signal.aborted) setRendered({ box: r.view, rotation: r.rotation });
      })
      .catch(() => undefined);
    return () => abort.abort();
  }, [doc, page.number, scale]);

  const objects = useMemo(() => {
    const area = (b: BBox) => (b[2] - b[0]) * (b[3] - b[1]);
    const pageArea = page.width * page.height;
    return [
      ...page.other_objects
        .filter((o) => o.type !== "path" || area(o.bbox) < pageArea * MAX_PATH_SHARE)
        .map((o) => ({ id: o.id, kind: "object" as const, bbox: o.bbox, label: o.type === "form" ? "Added item" : "Drawing" })),
      ...page.images.map((o) => ({ id: o.id, kind: "image" as const, bbox: o.bbox, label: "Image" })),
      ...page.text_runs.map((r) => ({ id: r.id, kind: "run" as const, bbox: r.bbox, label: `Text: ${r.text}` })),
    ];
  }, [page]);

  const local = (e: PointerEvent): [number, number] => {
    const r = overlay.current!.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  };

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (busy || e.button !== 0 || draft) return;
    const point = local(e);
    const hit = (e.target as HTMLElement).closest<HTMLElement>("[data-obj]");
    if (tool === "select") {
      if (!hit) {
        onSelect(null);
        return;
      }
      const id = hit.dataset.obj!;
      onSelect({ kind: hit.dataset.kind as "run" | "image" | "object", id });
      setDrag({ mode: "move", id, start: point, now: point });
    } else if (tool === "text" || tool === "note") {
      e.preventDefault();
      const [x, y] = toPdf(m, ...point);
      setDraft({ kind: tool, page: page.number, x: round2(x), y: round2(y), left: point[0], top: point[1], text: "" });
      return;
    } else {
      setDrag({ mode: "draw", start: point, now: point });
    }
    overlay.current?.setPointerCapture?.(e.pointerId);
  };

  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    if (drag) setDrag({ ...drag, now: local(e) });
  };

  const onPointerUp = async (e: PointerEvent<HTMLDivElement>) => {
    if (!drag) return;
    const end = local(e);
    setDrag(null);
    const moved = Math.hypot(end[0] - drag.start[0], end[1] - drag.start[1]) > CLICK_PX;
    if (drag.mode === "move") {
      if (!moved) return;
      const [dx, dy] = deltaToPdf(m, end[0] - drag.start[0], end[1] - drag.start[1]);
      await onCommit([{ op: "move_object", page: page.number, object_id: drag.id, dx: round2(dx), dy: round2(dy) }]);
      return;
    }
    const box = dragToBox(m, drag.start, end).map(round2) as BBox;
    if (tool === "image") {
      onImageRequest(box, !moved);
      return;
    }
    if (!moved) return;
    if (tool === "highlight") {
      await onCommit([
        { op: "add_highlight", page: page.number, quads: highlightQuads(box, page.text_runs), color: settings.marker },
      ]);
    } else if (tool === "line") {
      const [x0, y0] = toPdf(m, ...drag.start);
      const [x1, y1] = toPdf(m, ...end);
      await onCommit([
        {
          op: "add_shape",
          page: page.number,
          kind: "line",
          x: round2(x0),
          y: round2(y0),
          w: round2(x1 - x0),
          h: round2(y1 - y0),
          stroke: settings.stroke,
          width: settings.lineWidth,
        },
      ]);
    } else if (tool === "rect" || tool === "ellipse") {
      await onCommit([
        {
          op: "add_shape",
          page: page.number,
          kind: tool,
          x: box[0],
          y: box[1],
          w: round2(box[2] - box[0]),
          h: round2(box[3] - box[1]),
          stroke: settings.stroke,
          fill: settings.noFill ? null : settings.fill,
          width: settings.lineWidth,
        },
      ]);
    }
  };

  const commitDraft = async () => {
    if (!draft) return;
    const text = draft.text.trim() ? draft.text : "";
    if (!text) {
      setDraft(null);
      return;
    }
    // The click marks the top-left of the first line; add_text takes the baseline. Work it out
    // on screen so it is right on rotated pages too, and turn the text to read upright.
    const [bx, by] = toPdf(m, draft.left, draft.top + settings.size * 0.8 * scale);
    const [nx, ny] = toPdf(m, draft.left, draft.top + 20 * scale);
    const op: Operation =
      draft.kind === "text"
        ? {
            op: "add_text",
            page: page.number,
            x: round2(bx),
            y: round2(by),
            text,
            font: settings.font,
            size: settings.size,
            color: settings.color,
            ...(view.rotation ? { rotation: view.rotation } : {}),
          }
        : { op: "add_note", page: page.number, x: round2(Math.min(nx, draft.x)), y: round2(Math.min(ny, draft.y)), text };
    if (await onCommit([op])) setDraft(null);
  };

  const onDraftKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      setDraft(null);
    } else if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void commitDraft();
    }
  };

  const drawBox =
    drag?.mode === "draw" ? boxToScreen(m, dragToBox(m, drag.start, drag.now)) : null;

  return (
    <div className="page-stage" style={{ width: dims.width, height: dims.height }}>
      <div role="img" aria-label={`Page ${page.number}`}>
        <canvas ref={canvas} className="page-canvas" />
      </div>
      {/* Pointer gestures are shortcuts: every action here also has a keyboard path in the
          properties panel or through the object buttons. */}
      <div
        ref={overlay}
        className={`page-overlay tool-${tool}`}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={(e) => void onPointerUp(e)}
      >
        {objects.map((o) => {
          const r = boxToScreen(m, o.bbox);
          const selected = selection?.id === o.id;
          const moving = drag?.mode === "move" && drag.id === o.id ? drag : null;
          const offset = moving
            ? [moving.now[0] - moving.start[0], moving.now[1] - moving.start[1]]
            : nudge?.id === o.id
              ? (() => {
                  const [sx, sy] = [m[0] * nudge.dx + m[2] * nudge.dy, m[1] * nudge.dx + m[3] * nudge.dy];
                  return [sx, sy];
                })()
              : [0, 0];
          return (
            <button
              key={o.id}
              type="button"
              data-obj={o.id}
              data-kind={o.kind}
              className={`obj obj-${o.kind} ${selected ? "obj-selected" : ""}`}
              aria-label={o.label}
              aria-pressed={selected}
              tabIndex={tool === "select" ? 0 : -1}
              style={{
                left: r.left - 1,
                top: r.top - 1,
                width: Math.max(r.width + 2, 6),
                height: Math.max(r.height + 2, 6),
                transform: `translate(${offset[0]}px, ${offset[1]}px)`,
              }}
              onClick={() => onSelect({ kind: o.kind, id: o.id })}
            />
          );
        })}
        {drawBox && (
          <div
            className={`draw-box draw-${tool}`}
            style={{ left: drawBox.left, top: drawBox.top, width: drawBox.width, height: drawBox.height }}
          />
        )}
        {draft && (
          <div className="draft" style={{ left: draft.left, top: draft.top }}>
            <textarea
              // Focus follows the click that opened the editor.
              // eslint-disable-next-line jsx-a11y/no-autofocus
              autoFocus
              aria-label={draft.kind === "text" ? "New text" : "Note text"}
              value={draft.text}
              rows={draft.kind === "text" ? 1 : 3}
              style={
                draft.kind === "text"
                  ? { fontSize: settings.size * scale, color: settings.color, fontFamily: `"${settings.font}"` }
                  : undefined
              }
              onChange={(e) => setDraft({ ...draft, text: e.target.value })}
              onKeyDown={onDraftKey}
              onPointerDown={(e) => e.stopPropagation()}
            />
            <div className="draft-actions">
              <button type="button" className="primary" onClick={() => void commitDraft()} disabled={busy}>
                Add
              </button>
              <button type="button" onClick={() => setDraft(null)}>
                Cancel
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
