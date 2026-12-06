import { useCallback, useEffect, useRef, useState, type DragEvent, type FormEvent } from "react";
import { ApiError } from "../api";
import { formatBytes, MAX_UPLOAD_MB } from "../create/validation";
import { useToasts } from "../toastContext";
import { looksLikePdf } from "./download";
import { applyOps, fetchHandoff, inspectPdf } from "./editApi";
import { Editor } from "./Editor";
import { handoffId } from "./handoff";
import type { Version } from "./history";

type Phase =
  | { kind: "idle" }
  | { kind: "loading"; what: string }
  | { kind: "password"; blob: Blob; name: string; reason: "open" | "owner"; wrong: boolean }
  | { kind: "editing"; version: Version; name: string; key: number };

let openCount = 0;

export function EditWorkspace() {
  const { notify } = useToasts();
  const [phase, setPhase] = useState<Phase>(() =>
    handoffId() ? { kind: "loading", what: "the shared document" } : { kind: "idle" },
  );
  const [dragging, setDragging] = useState(false);
  const [password, setPassword] = useState("");
  const input = useRef<HTMLInputElement>(null);

  /**
   * Inspect the file and get an editable working copy. A password-protected file is opened
   * with its password and re-saved without protection (the editor works on that copy; the
   * download menu can protect the result again).
   */
  const open = useCallback(
    async (blob: Blob, name: string, pw?: string) => {
      setPhase({ kind: "loading", what: name });
      try {
        let info = await inspectPdf(blob, pw);
        if (!info.editable) {
          setPhase({ kind: "password", blob, name, reason: "owner", wrong: Boolean(pw) });
          return;
        }
        let working = blob;
        const warnings = [...info.warnings];
        if (info.encryption.encrypted) {
          const res = await applyOps(blob, [{ op: "set_metadata" }], [], pw);
          working = res.blob;
          info = await inspectPdf(working);
          warnings.push(
            "Password protection is removed while you edit. Use “Download with password…” to protect the result.",
          );
        }
        for (const w of warnings) notify("info", w);
        setPassword("");
        setPhase({ kind: "editing", version: { blob: working, info, label: "Open", warnings }, name, key: ++openCount });
      } catch (err) {
        if (err instanceof ApiError && (err.code === "password_required" || err.code === "invalid_password")) {
          setPhase({ kind: "password", blob, name, reason: "open", wrong: err.code === "invalid_password" });
          return;
        }
        notify("error", err instanceof ApiError ? err.message : "The PDF could not be opened.");
        setPhase({ kind: "idle" });
      }
    },
    [notify],
  );

  // Open a hand-off link once on arrival.
  useEffect(() => {
    const id = handoffId();
    if (!id) return;
    let cancelled = false;
    fetchHandoff(id)
      .then((blob) => {
        if (!cancelled) void open(blob, "document.pdf");
      })
      .catch((err) => {
        if (cancelled) return;
        notify("error", err instanceof ApiError && err.status === 404 ? "That link has expired. Open the file again." : "The shared document could not be loaded.");
        setPhase({ kind: "idle" });
      });
    return () => {
      cancelled = true;
    };
  }, [open, notify]);

  const choose = async (file: File | undefined) => {
    if (!file) return;
    if (file.size > MAX_UPLOAD_MB * 1048576) {
      notify("error", `${file.name} is larger than ${MAX_UPLOAD_MB} MB.`);
      return;
    }
    if (!(await looksLikePdf(file))) {
      notify("error", `${file.name} is not a PDF.`);
      return;
    }
    await open(file, file.name);
  };

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragging(false);
    if (e.dataTransfer.files.length > 1) notify("info", "Only the first file was opened.");
    void choose(e.dataTransfer.files[0]);
  };

  if (phase.kind === "editing") {
    return (
      <Editor
        key={phase.key}
        initial={phase.version}
        name={phase.name}
        onClose={() => {
          if (window.location.search) window.history.replaceState(null, "", window.location.pathname);
          setPhase({ kind: "idle" });
        }}
      />
    );
  }

  if (phase.kind === "password") {
    const submit = (e: FormEvent) => {
      e.preventDefault();
      void open(phase.blob, phase.name, password);
    };
    return (
      <form className="create-form password-form" aria-label="Unlock document" onSubmit={submit}>
        <p>
          {phase.reason === "open"
            ? `${phase.name} is password-protected.`
            : `${phase.name} does not allow changes without its permissions password.`}
        </p>
        <label>
          {phase.reason === "open" ? "Password" : "Permissions (owner) password"}{" "}
          <input
            type="password"
            autoComplete="off"
            value={password}
            aria-invalid={phase.wrong}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {phase.wrong && <p role="alert" className="error-text">That password is not correct.</p>}
        <div className="actions">
          <button type="submit" className="primary" disabled={!password}>
            Open
          </button>
          <button type="button" onClick={() => setPhase({ kind: "idle" })}>
            Cancel
          </button>
        </div>
      </form>
    );
  }

  return (
    <div className="create">
      {/* Drag-and-drop is a pointer shortcut; the "Choose a PDF" button is the keyboard path. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
      <div
        role="group"
        aria-label="PDF drop area"
        className={`dropzone ${dragging ? "dropzone-over" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
      >
        <p>Drop a PDF here, or</p>
        <button type="button" onClick={() => input.current?.click()} disabled={phase.kind === "loading"}>
          Choose a PDF
        </button>
        <input
          ref={input}
          type="file"
          hidden
          accept=".pdf,application/pdf"
          aria-label="Choose PDF file"
          onChange={(e) => {
            void choose(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
        <p className="muted">Up to {formatBytes(MAX_UPLOAD_MB * 1048576)}. Your file is never changed; edits make a new copy.</p>
      </div>
      {phase.kind === "loading" && (
        <p role="status" className="muted">
          Opening {phase.what}…
        </p>
      )}
    </div>
  );
}
