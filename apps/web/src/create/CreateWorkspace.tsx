import { useEffect, useRef, useState, type DragEvent, type FormEvent } from "react";
import { ApiError, postForPdf, type PdfResult } from "../api";
import { useToasts } from "../toastContext";
import { PageSizeFields } from "./PageSizeFields";
import { DEFAULT_PAGE, pageFields, type PageSizeValue } from "./pageSize";
import { ACCEPTED_IMAGE_EXTENSIONS, checkImageFiles, formatBytes, MAX_UPLOAD_MB } from "./validation";

type Mode = "blank" | "text" | "images";
const MODES: { id: Mode; label: string; hint: string }[] = [
  { id: "blank", label: "Blank pages", hint: "Empty pages at a chosen size" },
  { id: "text", label: "Text", hint: "Plain text, Markdown or simple HTML" },
  { id: "images", label: "Images", hint: "JPEG, PNG or TIFF, one page per image" },
];
const FONTS = ["Noto Sans", "Noto Serif", "Liberation Sans", "Liberation Serif", "Liberation Mono"];

export function CreateWorkspace() {
  const { notify } = useToasts();
  const [mode, setMode] = useState<Mode>("blank");
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [result, setResult] = useState<(PdfResult & { url: string }) | null>(null);

  // blank
  const [blankPage, setBlankPage] = useState<PageSizeValue>(DEFAULT_PAGE);
  const [pages, setPages] = useState(1);
  // text
  const [textPage, setTextPage] = useState<PageSizeValue>(DEFAULT_PAGE);
  const [format, setFormat] = useState<"plain" | "markdown" | "html">("markdown");
  const [content, setContent] = useState("");
  const [font, setFont] = useState(FONTS[0]);
  const [margins, setMargins] = useState(20);
  // images
  const [files, setFiles] = useState<File[]>([]);
  const [fit, setFit] = useState<"fit" | "fill" | "original">("fit");
  const [imagePageSize, setImagePageSize] = useState<"image" | "A4" | "Letter" | "Legal">("image");
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => () => {
    if (result) URL.revokeObjectURL(result.url);
  }, [result]);

  const addFiles = async (incoming: File[]) => {
    const { accepted, errors } = await checkImageFiles(incoming, files);
    errors.forEach((e) => notify("error", e));
    if (accepted.length) setFiles((current) => [...current, ...accepted]);
  };

  const move = (index: number, delta: number) =>
    setFiles((current) => {
      const next = [...current];
      const [item] = next.splice(index, 1);
      next.splice(index + delta, 0, item);
      return next;
    });

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragging(false);
    void addFiles(Array.from(e.dataTransfer.files));
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    let request: Promise<PdfResult>;
    if (mode === "blank") {
      request = postForPdf("/pdf/create/blank", { ...pageFields(blankPage), pages });
    } else if (mode === "text") {
      if (!content.trim()) {
        notify("error", "Enter some text first.");
        return;
      }
      request = postForPdf("/pdf/create/from-text", {
        ...pageFields(textPage),
        format,
        content,
        font,
        margins_mm: margins,
      });
    } else {
      if (!files.length) {
        notify("error", "Add at least one image.");
        return;
      }
      const form = new FormData();
      files.forEach((f) => form.append("files", f, f.name));
      form.append("fit", fit);
      form.append("page_size", imagePageSize);
      request = postForPdf("/pdf/create/from-images", form, setProgress);
    }
    setBusy(true);
    setProgress(mode === "images" ? 0 : null);
    try {
      const pdf = await request;
      setResult({ ...pdf, url: URL.createObjectURL(pdf.blob) });
    } catch (err) {
      notify("error", err instanceof ApiError ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
      setProgress(null);
    }
  };

  return (
    <div className="create">
      <div role="radiogroup" aria-label="Start from" className="mode-picker">
        {MODES.map((m) => (
          <label key={m.id} className={`mode ${mode === m.id ? "mode-on" : ""}`}>
            <input
              type="radio"
              name="create-mode"
              value={m.id}
              checked={mode === m.id}
              onChange={() => setMode(m.id)}
            />
            <span className="mode-label">{m.label}</span>
            <span className="mode-hint">{m.hint}</span>
          </label>
        ))}
      </div>

      <form onSubmit={submit} aria-label={`Create from ${mode}`} className="create-form">
        {mode === "blank" && (
          <>
            <PageSizeFields idPrefix="blank" value={blankPage} onChange={setBlankPage} />
            <fieldset className="fields">
              <legend>Pages</legend>
              <label htmlFor="blank-pages">Number of pages</label>
              <input
                id="blank-pages"
                type="number"
                min={1}
                max={500}
                required
                value={pages}
                onChange={(e) => setPages(Number(e.target.value))}
              />
            </fieldset>
          </>
        )}

        {mode === "text" && (
          <>
            <fieldset className="fields">
              <legend>Content</legend>
              <label htmlFor="text-format">Format</label>
              <select
                id="text-format"
                value={format}
                onChange={(e) => setFormat(e.target.value as typeof format)}
              >
                <option value="markdown">Markdown</option>
                <option value="plain">Plain text</option>
                <option value="html">HTML (basic tags only)</option>
              </select>
              <label htmlFor="text-content" className="wide">
                Text
              </label>
              <textarea
                id="text-content"
                className="wide"
                rows={14}
                value={content}
                onChange={(e) => setContent(e.target.value)}
                placeholder={format === "markdown" ? "# Title\n\nWrite here…" : "Write here…"}
              />
            </fieldset>
            <fieldset className="fields">
              <legend>Style</legend>
              <label htmlFor="text-font">Font</label>
              <select id="text-font" value={font} onChange={(e) => setFont(e.target.value)}>
                {FONTS.map((f) => (
                  <option key={f}>{f}</option>
                ))}
              </select>
              <label htmlFor="text-margins">Margins (mm)</label>
              <input
                id="text-margins"
                type="number"
                min={0}
                max={100}
                value={margins}
                onChange={(e) => setMargins(Number(e.target.value))}
              />
            </fieldset>
            <PageSizeFields idPrefix="text" value={textPage} onChange={setTextPage} />
          </>
        )}

        {mode === "images" && (
          <>
            {/* Drag-and-drop is a pointer shortcut; the "Choose files" button is the keyboard path. */}
            {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
            <div
              role="group"
              aria-label="Image drop area"
              className={`dropzone ${dragging ? "dropzone-over" : ""}`}
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
            >
              <p>Drop images here, or</p>
              <button type="button" onClick={() => fileInput.current?.click()}>
                Choose files
              </button>
              <input
                ref={fileInput}
                type="file"
                multiple
                hidden
                accept={ACCEPTED_IMAGE_EXTENSIONS.join(",")}
                aria-label="Choose image files"
                onChange={(e) => {
                  void addFiles(Array.from(e.target.files ?? []));
                  e.target.value = "";
                }}
              />
              <p className="muted">JPEG, PNG or TIFF, up to {MAX_UPLOAD_MB} MB in total.</p>
            </div>
            {files.length > 0 && (
              <ol className="file-list" aria-label="Selected images">
                {files.map((f, i) => (
                  <li key={`${f.name}-${i}`}>
                    <span>
                      {f.name} <span className="muted">({formatBytes(f.size)})</span>
                    </span>
                    <span className="row-actions">
                      <button type="button" aria-label={`Move ${f.name} up`} disabled={i === 0} onClick={() => move(i, -1)}>
                        ↑
                      </button>
                      <button
                        type="button"
                        aria-label={`Move ${f.name} down`}
                        disabled={i === files.length - 1}
                        onClick={() => move(i, 1)}
                      >
                        ↓
                      </button>
                      <button
                        type="button"
                        aria-label={`Remove ${f.name}`}
                        onClick={() => setFiles((cur) => cur.filter((_, j) => j !== i))}
                      >
                        ×
                      </button>
                    </span>
                  </li>
                ))}
              </ol>
            )}
            <fieldset className="fields">
              <legend>Layout</legend>
              <label htmlFor="img-size">Page size</label>
              <select
                id="img-size"
                value={imagePageSize}
                onChange={(e) => setImagePageSize(e.target.value as typeof imagePageSize)}
              >
                <option value="image">Same as each image</option>
                <option value="A4">A4</option>
                <option value="Letter">Letter</option>
                <option value="Legal">Legal</option>
              </select>
              <label htmlFor="img-fit">Placement</label>
              <select
                id="img-fit"
                value={fit}
                disabled={imagePageSize === "image"}
                onChange={(e) => setFit(e.target.value as typeof fit)}
              >
                <option value="fit">Fit inside page</option>
                <option value="fill">Fill page (crop edges)</option>
                <option value="original">Original size</option>
              </select>
            </fieldset>
          </>
        )}

        <div className="actions">
          <button type="submit" className="primary" disabled={busy}>
            {busy ? "Creating…" : "Create PDF"}
          </button>
          {progress !== null && (
            <progress max={1} value={progress} aria-label="Upload progress" />
          )}
        </div>
      </form>

      {result && (
        <section className="result" aria-label="Result">
          <a href={result.url} download={result.filename} className="download">
            Download {result.filename} ({formatBytes(result.blob.size)})
          </a>
          {result.warnings.length > 0 && (
            <div className="warnings">
              <h2>Notes</h2>
              <ul>
                {result.warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
