import { useEffect, useRef, useState, type DragEvent, type KeyboardEvent } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { renderPage } from "./pdfjs";

const THUMB_SCALE = 0.18;

function Thumb({ doc, number }: { doc: PDFDocumentProxy | null; number: number }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [visible, setVisible] = useState(typeof IntersectionObserver === "undefined");

  useEffect(() => {
    if (visible || !canvas.current) return;
    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) setVisible(true);
    });
    io.observe(canvas.current);
    return () => io.disconnect();
  }, [visible]);

  useEffect(() => {
    if (!doc || !visible || !canvas.current) return;
    const abort = new AbortController();
    renderPage(doc, number, canvas.current, THUMB_SCALE, abort.signal).catch(() => undefined);
    return () => abort.abort();
  }, [doc, number, visible]);

  return <canvas ref={canvas} className="thumb-canvas" aria-hidden="true" />;
}

interface Props {
  doc: PDFDocumentProxy | null;
  count: number;
  current: number;
  selected: number[];
  onSelect: (pages: number[], current: number) => void;
  onMove: (pages: number[], before: number) => void;
  onDelete: () => void;
}

/**
 * Page organizer. A listbox: arrows move between pages, Space or click selects, Ctrl/Cmd-click
 * or Shift-click extends the selection, Alt+arrows move the selected pages, Delete removes them.
 * Pages can also be dragged to a new place.
 */
export function Thumbnails({ doc, count, current, selected, onSelect, onMove, onDelete }: Props) {
  const refs = useRef<(HTMLDivElement | null)[]>([]);
  const [dropBefore, setDropBefore] = useState<number | null>(null);

  const choose = (n: number, e: { ctrlKey: boolean; metaKey: boolean; shiftKey: boolean }) => {
    if (e.ctrlKey || e.metaKey) {
      const next = selected.includes(n) ? selected.filter((p) => p !== n) : [...selected, n];
      onSelect(next.length ? next : [n], n);
    } else if (e.shiftKey) {
      const [a, b] = [Math.min(current, n), Math.max(current, n)];
      onSelect(Array.from({ length: b - a + 1 }, (_, i) => a + i), n);
    } else {
      onSelect([n], n);
    }
  };

  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = e.key === "ArrowDown" || e.key === "ArrowRight" ? 1 : e.key === "ArrowUp" || e.key === "ArrowLeft" ? -1 : 0;
    if (step && e.altKey) {
      e.preventDefault();
      const pages = [...selected].sort((a, b) => a - b);
      const before = step < 0 ? pages[0] - 1 : pages[pages.length - 1] + 2;
      if (before >= 1 && before <= count + 1) onMove(pages, before);
      return;
    }
    if (step) {
      e.preventDefault();
      const n = Math.min(count, Math.max(1, current + step));
      if (e.shiftKey) choose(n, { ctrlKey: false, metaKey: false, shiftKey: true });
      else onSelect([n], n);
      refs.current[n - 1]?.scrollIntoView?.({ block: "nearest" });
    } else if (e.key === "Home" || e.key === "End") {
      e.preventDefault();
      const n = e.key === "Home" ? 1 : count;
      onSelect([n], n);
    } else if (e.key === "Delete" || e.key === "Backspace") {
      e.preventDefault();
      onDelete();
    } else if (e.key === "a" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      onSelect(Array.from({ length: count }, (_, i) => i + 1), current);
    }
  };

  const onDragStart = (e: DragEvent<HTMLDivElement>, n: number) => {
    if (!selected.includes(n)) onSelect([n], n);
    e.dataTransfer.setData("text/x-pdfstudio-pages", JSON.stringify(selected.includes(n) ? selected : [n]));
    e.dataTransfer.effectAllowed = "move";
  };

  const onDragOver = (e: DragEvent<HTMLDivElement>, n: number) => {
    if (!e.dataTransfer.types.includes("text/x-pdfstudio-pages")) return;
    e.preventDefault();
    const r = e.currentTarget.getBoundingClientRect();
    setDropBefore(e.clientY > r.top + r.height / 2 ? n + 1 : n);
  };

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    const raw = e.dataTransfer.getData("text/x-pdfstudio-pages");
    if (raw && dropBefore !== null) onMove(JSON.parse(raw) as number[], dropBefore);
    setDropBefore(null);
  };

  return (
    <div
      className="thumbs"
      role="listbox"
      aria-label="Pages"
      aria-multiselectable="true"
      aria-activedescendant={`thumb-${current}`}
      tabIndex={0}
      onKeyDown={onKey}
    >
      {Array.from({ length: count }, (_, i) => i + 1).map((n) => (
        <div
          key={n}
          id={`thumb-${n}`}
          ref={(el) => {
            refs.current[n - 1] = el;
          }}
          role="option"
          tabIndex={-1}
          aria-selected={selected.includes(n)}
          aria-current={n === current ? "page" : undefined}
          className={[
            "thumb",
            selected.includes(n) ? "thumb-selected" : "",
            n === current ? "thumb-current" : "",
            dropBefore === n ? "drop-before" : "",
            dropBefore === n + 1 && n === count ? "drop-after" : "",
          ].join(" ")}
          draggable
          onClick={(e) => choose(n, e)}
          onKeyDown={() => undefined}
          onDragStart={(e) => onDragStart(e, n)}
          onDragOver={(e) => onDragOver(e, n)}
          onDragLeave={() => setDropBefore(null)}
          onDrop={onDrop}
        >
          <Thumb doc={doc} number={n} />
          <span className="thumb-label">{n}</span>
        </div>
      ))}
    </div>
  );
}
