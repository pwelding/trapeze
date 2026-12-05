import { useEffect, useRef, useState, type DragEvent, type FormEvent } from "react";
import { ApiError, postForPdf, type PdfResult } from "../api";
import { formatBytes, MAX_UPLOAD_MB } from "../create/validation";
import { useToasts } from "../toastContext";
import { checkOfficeFile, OFFICE_EXTENSIONS } from "./officeFiles";

type Phase = "idle" | "uploading" | "converting";

export function ConvertWorkspace() {
  const { notify } = useToasts();
  const [file, setFile] = useState<File | null>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [progress, setProgress] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [result, setResult] = useState<(PdfResult & { url: string }) | null>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => () => {
    if (result) URL.revokeObjectURL(result.url);
  }, [result]);

  const choose = async (picked: File | undefined) => {
    if (!picked) return;
    const problem = await checkOfficeFile(picked, MAX_UPLOAD_MB * 1048576);
    if (problem) {
      notify("error", problem);
      return;
    }
    setFile(picked);
    setResult(null);
  };

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragging(false);
    if (e.dataTransfer.files.length > 1) notify("info", "Only the first file was used.");
    void choose(e.dataTransfer.files[0]);
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!file) {
      notify("error", "Choose a document first.");
      return;
    }
    const form = new FormData();
    form.append("file", file, file.name);
    setPhase("uploading");
    setProgress(0);
    try {
      const pdf = await postForPdf("/pdf/convert/office", form, (f) => {
        setProgress(f);
        if (f >= 1) setPhase("converting");
      });
      setResult({ ...pdf, url: URL.createObjectURL(pdf.blob) });
    } catch (err) {
      notify("error", err instanceof ApiError ? err.message : "Something went wrong.");
    } finally {
      setPhase("idle");
    }
  };

  const busy = phase !== "idle";
  return (
    <div className="create">
      <form onSubmit={submit} aria-label="Convert a document" className="create-form">
        {/* Drag-and-drop is a pointer shortcut; the "Choose a document" button is the keyboard path. */}
        {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
        <div
          role="group"
          aria-label="Document drop area"
          className={`dropzone ${dragging ? "dropzone-over" : ""}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
        >
          <p>Drop a document here, or</p>
          <button type="button" onClick={() => input.current?.click()}>
            Choose a document
          </button>
          <input
            ref={input}
            type="file"
            hidden
            accept={OFFICE_EXTENSIONS.map((e) => "." + e).join(",")}
            aria-label="Choose document file"
            onChange={(e) => {
              void choose(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
          <p className="muted">
            Word, Writer, RTF, text, Excel, Calc, PowerPoint or Impress files, up to {MAX_UPLOAD_MB} MB.
            Macros are never run.
          </p>
        </div>
        {file && (
          <p aria-label="Selected document">
            <strong>{file.name}</strong> <span className="muted">({formatBytes(file.size)})</span>
          </p>
        )}
        <div className="actions">
          <button type="submit" className="primary" disabled={busy || !file}>
            {busy ? "Converting…" : "Convert to PDF"}
          </button>
          {phase === "uploading" && <progress max={1} value={progress} aria-label="Upload progress" />}
          {phase === "converting" && (
            <span role="status" className="muted">
              Converting… large documents can take up to a minute.
            </span>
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
