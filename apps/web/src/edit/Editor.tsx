import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "../api";
import { sniffImage } from "../create/validation";
import { useToasts } from "../toastContext";
import { saveBlob, editedName, looksLikePdf } from "./download";
import { applyOps, inspectPdf } from "./editApi";
import * as H from "./history";
import { describe, isIdentity, moveOrder, pageAfterReorder, parseRanges, round2 } from "./ops";
import { PageCanvas } from "./PageCanvas";
import { loadPdf, type LoadedPdf } from "./pdfjs";
import { Properties } from "./Properties";
import { Thumbnails } from "./Thumbnails";
import { DEFAULT_SETTINGS, TOOLS, type Selection, type Tool, type ToolSettings } from "./tools";
import type { BBox, Operation, Permission } from "./types";
import { PX_PER_PT } from "./viewport";

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3, 4];
const NUDGE_COMMIT_MS = 700;

/** Next zoom step up or down from the current effective zoom. */
function stepZoom(current: number, dir: 1 | -1): number {
  if (dir > 0) {
    const i = ZOOMS.findIndex((z) => z > current + 0.01);
    return i === -1 ? ZOOMS.length - 1 : i;
  }
  const below = ZOOMS.map((z, i) => [z, i] as const).filter(([z]) => z < current - 0.01);
  return below.length ? below[below.length - 1][1] : 0;
}

interface Props {
  initial: H.Version;
  name: string;
  onClose: () => void;
}

/** Where an image goes. `y` is its top edge for a click, its bottom edge otherwise. */
type PendingImage = { x: number; y: number; width: number | null; height: number | null; anchor: "top" | "bottom" };

const isTyping = (t: EventTarget | null) =>
  t instanceof HTMLElement && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName));

async function imageSize(file: File): Promise<{ w: number; h: number } | null> {
  if (typeof createImageBitmap !== "function") return null;
  try {
    const bmp = await createImageBitmap(file);
    const out = { w: bmp.width, h: bmp.height };
    bmp.close();
    return out;
  } catch {
    return null;
  }
}

export function Editor({ initial, name, onClose }: Props) {
  const { notify } = useToasts();
  const [history, setHistory] = useState<H.History>(() => H.push(H.emptyHistory, initial));
  const [loaded, setLoaded] = useState<LoadedPdf | null>(null);
  const [pageNo, setPageNo] = useState(1);
  const [selectedPages, setSelectedPages] = useState<number[]>([1]);
  // An index into ZOOMS, or "fit" to fit the page width to the available space.
  const [zoom, setZoom] = useState<number | "fit">("fit");
  const [areaWidth, setAreaWidth] = useState(800);
  const scrollRef = useRef<HTMLDivElement>(null);
  const [tool, setTool] = useState<Tool>("select");
  const [settings, setSettings] = useState<ToolSettings>(DEFAULT_SETTINGS);
  const [selection, setSelection] = useState<Selection>(null);
  const [busy, setBusy] = useState(false);
  const [nudge, setNudge] = useState<{ id: string; dx: number; dy: number } | null>(null);
  const [panel, setPanel] = useState<null | "split" | "protect">(null);
  const pendingImage = useRef<PendingImage | null>(null);
  const imageInput = useRef<HTMLInputElement>(null);
  const pdfInput = useRef<HTMLInputElement>(null);
  const pdfAction = useRef<"insert" | "append">("insert");
  const nudgeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const nudgeRef = useRef<{ id: string; dx: number; dy: number } | null>(null);
  const scaleRef = useRef(PX_PER_PT);

  const version = H.current(history)!;
  const info = version.info;
  const pageCount = info.page_count;
  const page = info.pages[Math.min(pageNo, pageCount) - 1];

  // Load the current version into pdf.js; drop the previous one.
  useEffect(() => {
    let cancelled = false;
    let mine: LoadedPdf | null = null;
    loadPdf(version.blob)
      .then((l) => {
        if (cancelled) void l.destroy();
        else {
          mine = l;
          setLoaded(l);
        }
      })
      .catch(() => !cancelled && notify("error", "This PDF could not be displayed."));
    return () => {
      cancelled = true;
      if (mine) void mine.destroy();
    };
  }, [version.blob, notify]);

  const goTo = useCallback(
    (n: number, keepSelection = false) => {
      const p = Math.min(Math.max(1, n), pageCount);
      setPageNo(p);
      if (!keepSelection) setSelectedPages([p]);
      setSelection(null);
    },
    [pageCount],
  );

  /** Apply operations on the server, inspect the result, and make it the new current version. */
  const commit = useCallback(
    async (ops: Operation[], attachments: File[] = [], after?: { page?: number; pages?: number[] }) => {
      if (busy) return false;
      setBusy(true);
      try {
        const res = await applyOps(version.blob, ops, attachments);
        const nextInfo = await inspectPdf(res.blob);
        setHistory((h) => H.push(h, { blob: res.blob, info: nextInfo, label: describe(ops[0]), warnings: res.warnings }));
        for (const w of res.warnings) notify("info", w);
        const target = Math.min(after?.page ?? pageNo, nextInfo.page_count);
        setPageNo(target);
        setSelectedPages(after?.pages?.filter((p) => p <= nextInfo.page_count) ?? [target]);
        // Keep the selection when the object survived the edit with the same id (a move does).
        setSelection((sel) => {
          const pg = nextInfo.pages[target - 1];
          const ids = pg ? [...pg.text_runs, ...pg.images, ...pg.other_objects].map((o) => o.id) : [];
          return sel && ids.includes(sel.id) ? sel : null;
        });
        return true;
      } catch (err) {
        notify("error", err instanceof ApiError ? err.message : "The change could not be made.");
        return false;
      } finally {
        setBusy(false);
      }
    },
    [busy, version.blob, pageNo, notify],
  );

  const step = useCallback(
    (dir: "undo" | "redo") => {
      const next = dir === "undo" ? H.undo(history) : H.redo(history);
      if (next === history) return;
      const count = H.current(next)!.info.page_count;
      setHistory(next);
      setPageNo((p) => Math.min(p, count));
      setSelectedPages((sel) => {
        const kept = sel.filter((p) => p <= count);
        return kept.length ? kept : [Math.min(pageNo, count)];
      });
      setSelection(null);
    },
    [history, pageNo],
  );

  // ---- page organizer actions ---------------------------------------------------------------
  const targets = selectedPages.length ? [...selectedPages].sort((a, b) => a - b) : [pageNo];
  const rotate = (degrees: 90 | 270) => commit([{ op: "rotate_pages", pages: targets, degrees }], [], { pages: targets });
  const deletePages = () => {
    if (targets.length >= pageCount) {
      notify("error", "A document needs at least one page.");
      return;
    }
    void commit([{ op: "delete_pages", pages: targets }], [], { page: Math.min(targets[0], pageCount - targets.length) });
  };
  const movePages = (pages: number[], before: number) => {
    const order = moveOrder(pageCount, pages, before);
    if (isIdentity(order)) return;
    const moved = pages.map((p) => pageAfterReorder(order, p));
    void commit([{ op: "reorder_pages", order }], [], { page: pageAfterReorder(order, pageNo), pages: moved });
  };
  const insertBlank = () => void commit([{ op: "insert_pages", at: pageNo + 1, source: "blank" }], [], { page: pageNo + 1 });

  const pickPdf = (action: "insert" | "append") => {
    pdfAction.current = action;
    pdfInput.current?.click();
  };
  const onPdfChosen = async (file: File | undefined) => {
    if (!file) return;
    if (!(await looksLikePdf(file))) {
      notify("error", `${file.name} is not a PDF.`);
      return;
    }
    if (pdfAction.current === "insert") {
      await commit([{ op: "insert_pages", at: pageNo + 1, source: 0 }], [file], { page: pageNo + 1 });
    } else {
      await commit([{ op: "merge", files: [0] }], [file], { page: pageCount + 1 });
    }
  };

  const downloadSelected = async () => {
    setBusy(true);
    try {
      const res = await applyOps(version.blob, [{ op: "extract_pages", pages: targets }]);
      saveBlob(res.blob, editedName(name, targets.length === 1 ? `page-${targets[0]}` : "pages"));
    } catch (err) {
      notify("error", err instanceof ApiError ? err.message : "Could not extract the pages.");
    } finally {
      setBusy(false);
    }
  };

  // ---- images ---------------------------------------------------------------------------------
  const requestImage = (spot: PendingImage) => {
    pendingImage.current = spot;
    imageInput.current?.click();
  };
  const onImageChosen = async (file: File | undefined) => {
    const spot = pendingImage.current;
    pendingImage.current = null;
    if (!file || !spot) return;
    const head = new Uint8Array(await file.slice(0, 8).arrayBuffer());
    if (!sniffImage(head)) {
      notify("error", `${file.name} is not a JPEG, PNG or TIFF image.`);
      return;
    }
    let { width, height } = spot;
    if (width === null || height === null) {
      const natural = await imageSize(file);
      width = width ?? 200;
      height = round2(natural ? (width * natural.h) / natural.w : width * 0.75);
    }
    const y = spot.anchor === "top" ? spot.y - height : spot.y;
    await commit([{ op: "add_image", page: pageNo, x: spot.x, y: round2(y), width, height, image: 0 }], [file]);
  };

  // ---- keyboard -------------------------------------------------------------------------------
  const flushNudge = useCallback(() => {
    if (nudgeTimer.current) clearTimeout(nudgeTimer.current);
    nudgeTimer.current = null;
    const n = nudgeRef.current;
    nudgeRef.current = null;
    if (n && (n.dx || n.dy)) {
      void commit([{ op: "move_object", page: pageNo, object_id: n.id, dx: round2(n.dx), dy: round2(n.dy) }]).finally(() => setNudge(null));
    } else {
      setNudge(null);
    }
  }, [commit, pageNo]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      if (mod && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (!busy) step(e.shiftKey ? "redo" : "undo");
        return;
      }
      if (mod && e.key.toLowerCase() === "y") {
        e.preventDefault();
        if (!busy) step("redo");
        return;
      }
      if (mod && (e.key === "=" || e.key === "+")) {
        e.preventDefault();
        setZoom(stepZoom(scaleRef.current / PX_PER_PT, 1));
        return;
      }
      if (mod && e.key === "-") {
        e.preventDefault();
        setZoom(stepZoom(scaleRef.current / PX_PER_PT, -1));
        return;
      }
      if (mod && e.key === "0") {
        e.preventDefault();
        setZoom("fit");
        return;
      }
      if (isTyping(e.target) || mod || e.altKey) return;
      const inThumbs = e.target instanceof HTMLElement && e.target.closest(".thumbs");
      if (inThumbs) return; // the organizer handles its own keys
      if (e.key === "Escape") {
        setSelection(null);
        setTool("select");
      } else if ((e.key === "Delete" || e.key === "Backspace") && selection && !busy) {
        e.preventDefault();
        void commit([{ op: "delete_object", page: pageNo, object_id: selection.id }]);
      } else if (selection && e.key.startsWith("Arrow")) {
        e.preventDefault();
        const d = e.shiftKey ? 10 : 1;
        const [dx, dy] = { ArrowLeft: [-d, 0], ArrowRight: [d, 0], ArrowUp: [0, d], ArrowDown: [0, -d] }[e.key] ?? [0, 0];
        const n = nudgeRef.current?.id === selection.id ? nudgeRef.current : { id: selection.id, dx: 0, dy: 0 };
        nudgeRef.current = { id: n.id, dx: n.dx + dx, dy: n.dy + dy };
        setNudge(nudgeRef.current);
        if (nudgeTimer.current) clearTimeout(nudgeTimer.current);
        nudgeTimer.current = setTimeout(flushNudge, NUDGE_COMMIT_MS);
      } else if (e.key === "PageDown") {
        e.preventDefault();
        goTo(pageNo + 1);
      } else if (e.key === "PageUp") {
        e.preventDefault();
        goTo(pageNo - 1);
      } else {
        const t = TOOLS.find((x) => x.key === e.key.toLowerCase());
        if (t && !e.shiftKey) {
          setTool(t.id);
          setSelection(null);
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, selection, pageNo, commit, step, goTo, flushNudge]);

  useEffect(() => () => {
    if (nudgeTimer.current) clearTimeout(nudgeTimer.current);
  }, []);

  // ---- downloads ------------------------------------------------------------------------------
  const [split, setSplit] = useState("");
  const [protect, setProtect] = useState({ user: "", owner: "", print: true, copy: true, modify: false });

  const doSplit = async (e: FormEvent) => {
    e.preventDefault();
    const ranges = parseRanges(split, pageCount);
    if (typeof ranges === "string") {
      notify("error", ranges);
      return;
    }
    setBusy(true);
    try {
      const res = await applyOps(version.blob, [{ op: "split", ranges }]);
      saveBlob(res.blob, editedName(name, "split", "zip"));
      setPanel(null);
    } catch (err) {
      notify("error", err instanceof ApiError ? err.message : "Could not split the document.");
    } finally {
      setBusy(false);
    }
  };

  const doProtect = async (e: FormEvent) => {
    e.preventDefault();
    if (!protect.user && !protect.owner) {
      notify("error", "Enter a password to open the file, a password for permissions, or both.");
      return;
    }
    const permissions: Permission[] = ["accessibility", "fill_forms", "annotate"];
    if (protect.print) permissions.push("print", "print_high_quality");
    if (protect.copy) permissions.push("copy");
    if (protect.modify) permissions.push("modify", "assemble");
    const op: Operation = { op: "set_password", ...(protect.user ? { user: protect.user } : {}), ...(protect.owner ? { owner: protect.owner } : {}) };
    if (protect.owner) op.permissions = permissions;
    setBusy(true);
    try {
      const res = await applyOps(version.blob, [op]);
      saveBlob(res.blob, editedName(name, "protected"));
      setPanel(null);
    } catch (err) {
      notify("error", err instanceof ApiError ? err.message : "Could not protect the document.");
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    const el = scrollRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([entry]) => setAreaWidth(entry.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const pageWidthPt = page ? (page.rotation % 180 === 0 ? page.width : page.height) : 612;
  const fitScale = Math.max(0.2, Math.min(4 * PX_PER_PT, (areaWidth - 24) / pageWidthPt));
  const scale = zoom === "fit" ? fitScale : ZOOMS[zoom] * PX_PER_PT;
  const percent = Math.round((scale / PX_PER_PT) * 100);
  useEffect(() => {
    scaleRef.current = scale;
  }, [scale]);
  const undoLabel = H.undoLabel(history);
  const redoLabel = H.redoLabel(history);

  return (
    <div className="editor" aria-busy={busy}>
      <div className="editor-bar" role="toolbar" aria-label="Editing tools">
        <div className="tool-group" role="radiogroup" aria-label="Tool">
          {TOOLS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="radio"
              aria-checked={tool === t.id}
              title={`${t.hint} (${t.key.toUpperCase()})`}
              className={tool === t.id ? "tool-on" : ""}
              onClick={() => {
                setTool(t.id);
                setSelection(null);
              }}
            >
              {t.label}
            </button>
          ))}
        </div>
        <div className="tool-group">
          <button type="button" onClick={() => step("undo")} disabled={busy || !undoLabel} title="Undo (Ctrl+Z)" aria-label={undoLabel ? `Undo ${undoLabel}` : "Undo"}>
            Undo
          </button>
          <button type="button" onClick={() => step("redo")} disabled={busy || !redoLabel} title="Redo (Ctrl+Shift+Z)" aria-label={redoLabel ? `Redo ${redoLabel}` : "Redo"}>
            Redo
          </button>
        </div>
        <div className="tool-group" aria-label="Zoom">
          <button type="button" aria-label="Zoom out" title="Zoom out (Ctrl+−)" onClick={() => setZoom(stepZoom(scale / PX_PER_PT, -1))}>
            −
          </button>
          <output aria-live="polite" aria-label="Zoom level">{percent}%</output>
          <button type="button" aria-label="Zoom in" title="Zoom in (Ctrl++)" onClick={() => setZoom(stepZoom(scale / PX_PER_PT, 1))}>
            +
          </button>
          <button type="button" aria-pressed={zoom === "fit"} title="Fit width (Ctrl+0)" onClick={() => setZoom("fit")}>
            Fit
          </button>
        </div>
        <div className="tool-group end">
          {busy && <span role="status" className="muted">Working…</span>}
          <button type="button" className="primary" onClick={() => saveBlob(version.blob, editedName(name))} disabled={busy}>
            Download
          </button>
          <button type="button" aria-expanded={panel === "protect"} onClick={() => setPanel(panel === "protect" ? null : "protect")}>
            Download with password…
          </button>
          <button type="button" onClick={onClose}>
            Close
          </button>
        </div>
      </div>

      {panel === "protect" && (
        <form className="editor-drawer" aria-label="Download with password" onSubmit={doProtect}>
          <label>
            Password to open <input type="password" autoComplete="new-password" value={protect.user} onChange={(e) => setProtect({ ...protect, user: e.target.value })} />
          </label>
          <label>
            Password to change permissions <input type="password" autoComplete="new-password" value={protect.owner} onChange={(e) => setProtect({ ...protect, owner: e.target.value })} />
          </label>
          <fieldset disabled={!protect.owner}>
            <legend>Without that password, allow:</legend>
            <label><input type="checkbox" checked={protect.print} onChange={(e) => setProtect({ ...protect, print: e.target.checked })} /> printing</label>
            <label><input type="checkbox" checked={protect.copy} onChange={(e) => setProtect({ ...protect, copy: e.target.checked })} /> copying text</label>
            <label><input type="checkbox" checked={protect.modify} onChange={(e) => setProtect({ ...protect, modify: e.target.checked })} /> changes</label>
          </fieldset>
          <button type="submit" className="primary" disabled={busy}>Download protected copy</button>
        </form>
      )}

      <div className="editor-body">
        <nav className="organizer" aria-label="Page organizer">
          <div className="organizer-actions">
            <button type="button" onClick={() => void rotate(270)} disabled={busy} aria-label="Rotate selected pages left">⟲</button>
            <button type="button" onClick={() => void rotate(90)} disabled={busy} aria-label="Rotate selected pages right">⟳</button>
            <button type="button" onClick={() => movePages(targets, targets[0] - 1)} disabled={busy || targets[0] === 1} aria-label="Move selected pages earlier">↑</button>
            <button type="button" onClick={() => movePages(targets, targets[targets.length - 1] + 2)} disabled={busy || targets[targets.length - 1] === pageCount} aria-label="Move selected pages later">↓</button>
            <button type="button" onClick={deletePages} disabled={busy} aria-label="Delete selected pages">Delete</button>
          </div>
          <Thumbnails
            doc={loaded?.doc ?? null}
            count={pageCount}
            current={pageNo}
            selected={selectedPages}
            onSelect={(pages, cur) => {
              setSelectedPages(pages);
              setPageNo(cur);
              setSelection(null);
            }}
            onMove={movePages}
            onDelete={deletePages}
          />
          <details className="organizer-more">
            <summary>More page actions</summary>
            <button type="button" onClick={insertBlank} disabled={busy}>Insert blank page after</button>
            <button type="button" onClick={() => pickPdf("insert")} disabled={busy}>Insert PDF after this page…</button>
            <button type="button" onClick={() => pickPdf("append")} disabled={busy}>Append a PDF…</button>
            <button type="button" onClick={() => void downloadSelected()} disabled={busy}>Download selected pages</button>
            <button type="button" aria-expanded={panel === "split"} onClick={() => setPanel(panel === "split" ? null : "split")}>Split into files…</button>
            {panel === "split" && (
              <form onSubmit={doSplit} aria-label="Split into files">
                <label>
                  Page ranges <input value={split} placeholder="1-3, 4-6" onChange={(e) => setSplit(e.target.value)} />
                </label>
                <button type="submit" disabled={busy}>Download ZIP</button>
              </form>
            )}
          </details>
        </nav>

        <section className="canvas-area" aria-label={`Page ${pageNo} of ${pageCount}`}>
          <div className="page-nav">
            <button type="button" onClick={() => goTo(pageNo - 1)} disabled={pageNo <= 1} aria-label="Previous page">‹</button>
            <span>
              Page {pageNo} of {pageCount}
            </span>
            <button type="button" onClick={() => goTo(pageNo + 1)} disabled={pageNo >= pageCount} aria-label="Next page">›</button>
          </div>
          <div className="canvas-scroll" ref={scrollRef}>
            {page && (
              <PageCanvas
                doc={loaded?.doc ?? null}
                page={page}
                scale={scale}
                tool={tool}
                settings={settings}
                selection={selection}
                nudge={nudge}
                busy={busy}
                onSelect={setSelection}
                onCommit={(ops, att) => commit(ops, att)}
                onImageRequest={(box: BBox, isClick) =>
                  requestImage(
                    isClick
                      ? { x: box[0], y: box[3], width: null, height: null, anchor: "top" }
                      : { x: box[0], y: box[1], width: round2(box[2] - box[0]), height: round2(box[3] - box[1]), anchor: "bottom" },
                  )
                }
              />
            )}
          </div>
        </section>

        {page && (
          <Properties
            info={info}
            page={page}
            tool={tool}
            settings={settings}
            selection={selection}
            warnings={version.warnings}
            busy={busy}
            onSettings={setSettings}
            onCommit={(ops, att) => commit(ops, att)}
            onSelect={setSelection}
            onAddImage={(x, y, w) => requestImage({ x, y, width: w, height: null, anchor: "bottom" })}
          />
        )}
      </div>

      <input ref={imageInput} type="file" hidden accept=".jpg,.jpeg,.png,.tif,.tiff" aria-label="Choose image to place"
        onChange={(e) => { void onImageChosen(e.target.files?.[0]); e.target.value = ""; }} />
      <input ref={pdfInput} type="file" hidden accept=".pdf,application/pdf" aria-label="Choose PDF to add"
        onChange={(e) => { void onPdfChosen(e.target.files?.[0]); e.target.value = ""; }} />
    </div>
  );
}
