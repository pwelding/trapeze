import { useState, type FormEvent, type ReactNode } from "react";
import { round2 } from "./ops";
import type { Selection, Tool, ToolSettings } from "./tools";
import { OPEN_FONTS, type InspectResult, type OpenFont, type Operation, type PageInfo } from "./types";

interface Props {
  info: InspectResult;
  page: PageInfo;
  tool: Tool;
  settings: ToolSettings;
  selection: Selection;
  warnings: string[];
  busy: boolean;
  onSettings: (s: ToolSettings) => void;
  onCommit: (ops: Operation[], attachments?: File[]) => Promise<boolean>;
  onSelect: (s: Selection) => void;
  onAddImage: (x: number, y: number, width: number | null) => void;
}

function Field({ label, children }: { label: string; children: (id: string) => ReactNode }) {
  const id = `prop-${label.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
  return (
    <>
      <label htmlFor={id}>{label}</label>
      {children(id)}
    </>
  );
}

function Num(props: { label: string; value: number; onChange: (n: number) => void; min?: number; max?: number; step?: number }) {
  return (
    <Field label={props.label}>
      {(id) => (
        <input
          id={id}
          type="number"
          value={Number.isFinite(props.value) ? props.value : ""}
          min={props.min}
          max={props.max}
          step={props.step ?? "any"}
          onChange={(e) => props.onChange(e.target.valueAsNumber)}
        />
      )}
    </Field>
  );
}

function Color(props: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <Field label={props.label}>
      {(id) => <input id={id} type="color" value={props.value} onChange={(e) => props.onChange(e.target.value)} />}
    </Field>
  );
}

function FontPicker(props: { label: string; value: string; onChange: (v: string) => void; keep?: boolean }) {
  return (
    <Field label={props.label}>
      {(id) => (
        <select id={id} value={props.value} onChange={(e) => props.onChange(e.target.value)}>
          {props.keep && <option value="">Keep original</option>}
          {OPEN_FONTS.map((f) => (
            <option key={f}>{f}</option>
          ))}
        </select>
      )}
    </Field>
  );
}

function TextRunPanel({ page, id, busy, onCommit, onSelect }: { page: PageInfo; id: string; busy: boolean } & Pick<Props, "onCommit" | "onSelect">) {
  const run = page.text_runs.find((r) => r.id === id);
  const [text, setText] = useState(run?.text ?? "");
  const [font, setFont] = useState("");
  const [size, setSize] = useState(run?.size ?? 12);
  if (!run) return null;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const op: Operation = { op: "replace_text", page: page.number, object_id: run.id, new_text: text };
    if (font) op.font = font as OpenFont;
    if (size !== run.size && Number.isFinite(size)) op.size = size;
    if (await onCommit([op])) onSelect(null);
  };
  return (
    <form onSubmit={submit} className="prop-section" aria-label="Edit text">
      <h2>Text</h2>
      <p className="muted small">
        {run.font || "Unnamed font"} {run.font_embedded ? "" : "(not embedded)"} · {run.size} pt
      </p>
      <Field label="Replace with">
        {(fid) => (
          <textarea id={fid} rows={3} value={text} onChange={(e) => setText(e.target.value)} />
        )}
      </Field>
      <div className="prop-grid">
        <FontPicker label="Font" value={font} onChange={setFont} keep />
        <Num label="Size (pt)" value={size} onChange={setSize} min={1} max={1000} />
      </div>
      <p className="muted small">One line at a time; paragraphs do not reflow.</p>
      <div className="actions">
        <button type="submit" className="primary" disabled={busy}>
          Replace
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void onCommit([{ op: "delete_object", page: page.number, object_id: run.id }]).then((ok) => ok && onSelect(null))}
        >
          Delete
        </button>
      </div>
    </form>
  );
}

function ObjectPanel({ page, sel, busy, onCommit, onSelect }: { page: PageInfo; sel: NonNullable<Selection>; busy: boolean } & Pick<Props, "onCommit" | "onSelect">) {
  const [dx, setDx] = useState(0);
  const [dy, setDy] = useState(0);
  const image = page.images.find((i) => i.id === sel.id);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!dx && !dy) return;
    if (await onCommit([{ op: "move_object", page: page.number, object_id: sel.id, dx, dy }])) {
      setDx(0);
      setDy(0);
    }
  };
  return (
    <form onSubmit={submit} className="prop-section" aria-label="Selected object">
      <h2>{image ? "Image" : "Object"}</h2>
      {image && (
        <p className="muted small">
          {image.pixel_width} × {image.pixel_height} px
        </p>
      )}
      <p className="muted small">Drag it, or use the arrow keys (Shift for bigger steps).</p>
      <div className="prop-grid">
        <Num label="Move right (pt)" value={dx} onChange={setDx} />
        <Num label="Move up (pt)" value={dy} onChange={setDy} />
      </div>
      <div className="actions">
        <button type="submit" disabled={busy || (!dx && !dy)}>
          Move
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void onCommit([{ op: "delete_object", page: page.number, object_id: sel.id }]).then((ok) => ok && onSelect(null))}
        >
          Delete
        </button>
      </div>
    </form>
  );
}

/** Settings for the active tool, plus a keyboard way to place things at exact coordinates. */
function ToolPanel({ page, tool, settings, busy, onSettings, onCommit, onAddImage }: Pick<Props, "page" | "tool" | "settings" | "busy" | "onSettings" | "onCommit" | "onAddImage">) {
  const set = (patch: Partial<ToolSettings>) => onSettings({ ...settings, ...patch });
  const [x, setX] = useState(72);
  const [y, setY] = useState(round2(page.mediabox[3] - 72));
  const [w, setW] = useState(150);
  const [h, setH] = useState(80);
  const [text, setText] = useState("");

  if (tool === "select") {
    return (
      <div className="prop-section">
        <h2>Select</h2>
        <p className="muted small">
          Click text to change it, or click an image or added item to move or delete it. Tab reaches each item too.
        </p>
      </div>
    );
  }
  const place = async (e: FormEvent) => {
    e.preventDefault();
    const pg = page.number;
    let op: Operation | null = null;
    if (tool === "text" && text.trim()) {
      op = { op: "add_text", page: pg, x, y, text, font: settings.font, size: settings.size, color: settings.color };
    } else if (tool === "note" && text.trim()) {
      op = { op: "add_note", page: pg, x, y, text };
    } else if (tool === "rect" || tool === "ellipse" || tool === "line") {
      op = {
        op: "add_shape", page: pg, kind: tool, x, y, w, h, stroke: settings.stroke,
        fill: tool === "line" || settings.noFill ? null : settings.fill, width: settings.lineWidth,
      };
    } else if (tool === "highlight") {
      op = { op: "add_highlight", page: pg, quads: [[x, y + h, x + w, y + h, x, y, x + w, y]], color: settings.marker };
    } else if (tool === "image") {
      onAddImage(x, y, w);
      return;
    }
    if (op && (await onCommit([op]))) setText("");
  };
  return (
    <form onSubmit={place} className="prop-section" aria-label="Tool settings">
      <h2>{{ text: "Text", image: "Image", rect: "Box", ellipse: "Oval", line: "Line", highlight: "Marker", note: "Note" }[tool]}</h2>
      <div className="prop-grid">
        {tool === "text" && (
          <>
            <FontPicker label="Font" value={settings.font} onChange={(v) => set({ font: v as OpenFont })} />
            <Num label="Size (pt)" value={settings.size} onChange={(n) => set({ size: n })} min={1} max={400} />
            <Color label="Colour" value={settings.color} onChange={(v) => set({ color: v })} />
          </>
        )}
        {(tool === "rect" || tool === "ellipse" || tool === "line") && (
          <>
            <Color label="Outline" value={settings.stroke} onChange={(v) => set({ stroke: v })} />
            <Num label="Line width (pt)" value={settings.lineWidth} onChange={(n) => set({ lineWidth: n })} min={0} max={50} />
            {tool !== "line" && (
              <>
                <Color label="Fill" value={settings.fill} onChange={(v) => set({ fill: v, noFill: false })} />
                <Field label="No fill">
                  {(id) => <input id={id} type="checkbox" checked={settings.noFill} onChange={(e) => set({ noFill: e.target.checked })} />}
                </Field>
              </>
            )}
          </>
        )}
        {tool === "highlight" && <Color label="Marker colour" value={settings.marker} onChange={(v) => set({ marker: v })} />}
      </div>
      <details className="place-exact">
        <summary>Place at exact position</summary>
        <div className="prop-grid">
          <Num label="X (pt from left)" value={x} onChange={setX} />
          <Num label="Y (pt from bottom)" value={y} onChange={setY} />
          {tool !== "text" && tool !== "note" && (
            <>
              <Num label={tool === "line" ? "Run across (pt)" : "Width (pt)"} value={w} onChange={setW} />
              {tool !== "image" && <Num label={tool === "line" ? "Rise (pt)" : "Height (pt)"} value={h} onChange={setH} />}
            </>
          )}
        </div>
        {(tool === "text" || tool === "note") && (
          <Field label={tool === "text" ? "Text to add" : "Note text"}>
            {(id) => <textarea id={id} rows={2} value={text} onChange={(e) => setText(e.target.value)} />}
          </Field>
        )}
        <button type="submit" disabled={busy}>
          {tool === "image" ? "Choose image…" : "Add"}
        </button>
      </details>
    </form>
  );
}

function DocumentPanel({ info, page, busy, onCommit }: Pick<Props, "info" | "page" | "busy" | "onCommit">) {
  const [meta, setMeta] = useState({
    title: info.metadata.title ?? "",
    author: info.metadata.author ?? "",
    subject: info.metadata.subject ?? "",
    keywords: info.metadata.keywords ?? "",
  });
  const [mark, setMark] = useState({ text: "DRAFT", opacity: 25, rotation: 45, scope: "all" });

  const saveMeta = (e: FormEvent) => {
    e.preventDefault();
    void onCommit([{ op: "set_metadata", ...meta }]);
  };
  const addMark = (e: FormEvent) => {
    e.preventDefault();
    if (!mark.text.trim()) return;
    void onCommit([
      {
        op: "watermark",
        text: mark.text,
        opacity: mark.opacity / 100,
        rotation: mark.rotation,
        ...(mark.scope === "page" ? { pages: [page.number] } : {}),
      },
    ]);
  };
  return (
    <>
      <details className="prop-section">
        <summary>Document properties</summary>
        <form onSubmit={saveMeta} aria-label="Document properties" className="prop-grid">
          {(["title", "author", "subject", "keywords"] as const).map((k) => (
            <Field key={k} label={k[0].toUpperCase() + k.slice(1)}>
              {(id) => <input id={id} value={meta[k]} onChange={(e) => setMeta({ ...meta, [k]: e.target.value })} />}
            </Field>
          ))}
          <button type="submit" className="wide" disabled={busy}>
            Save properties
          </button>
        </form>
      </details>
      <details className="prop-section">
        <summary>Watermark</summary>
        <form onSubmit={addMark} aria-label="Watermark" className="prop-grid">
          <Field label="Watermark text">
            {(id) => <input id={id} value={mark.text} maxLength={200} onChange={(e) => setMark({ ...mark, text: e.target.value })} />}
          </Field>
          <Num label="Opacity (%)" value={mark.opacity} min={5} max={100} onChange={(n) => setMark({ ...mark, opacity: n })} />
          <Num label="Angle (°)" value={mark.rotation} min={-180} max={180} onChange={(n) => setMark({ ...mark, rotation: n })} />
          <Field label="Pages">
            {(id) => (
              <select id={id} value={mark.scope} onChange={(e) => setMark({ ...mark, scope: e.target.value })}>
                <option value="all">All pages</option>
                <option value="page">This page only</option>
              </select>
            )}
          </Field>
          <button type="submit" className="wide" disabled={busy}>
            Add watermark
          </button>
        </form>
      </details>
    </>
  );
}

export function Properties(props: Props) {
  const { selection, page, warnings } = props;
  return (
    <aside className="props" aria-label="Properties">
      {selection?.kind === "run" ? (
        <TextRunPanel key={selection.id} page={page} id={selection.id} busy={props.busy} onCommit={props.onCommit} onSelect={props.onSelect} />
      ) : selection ? (
        <ObjectPanel key={selection.id} page={page} sel={selection} busy={props.busy} onCommit={props.onCommit} onSelect={props.onSelect} />
      ) : (
        <ToolPanel {...props} />
      )}
      <DocumentPanel key={JSON.stringify(props.info.metadata)} info={props.info} page={page} busy={props.busy} onCommit={props.onCommit} />
      {warnings.length > 0 && (
        <div className="prop-section warnings" aria-label="Notes about the last change">
          <h2>Notes</h2>
          <ul>
            {warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      )}
    </aside>
  );
}
