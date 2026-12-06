import { ApiError, type Health, type PdfResult } from "./api";
import { documentBaseName } from "./filename";

export interface PanelElements {
  button: HTMLButtonElement;
  status: HTMLElement;
  warnings: HTMLUListElement;
  save: HTMLAnchorElement;
  edit: HTMLButtonElement;
}

export interface PanelDeps {
  health: () => Promise<Health>;
  documentUrl: () => string;
  readDocument: (maxBytes: number) => Promise<Uint8Array>;
  convert: (bytes: Uint8Array, filename: string) => Promise<PdfResult>;
  handOff: (pdf: Blob, filename: string) => Promise<string>;
  openUrl: (url: string) => void;
  createObjectURL?: (blob: Blob) => string;
  revokeObjectURL?: (url: string) => void;
}

export function findElements(root: Document): PanelElements {
  const get = <T extends HTMLElement>(id: string) => {
    const el = root.getElementById(id);
    if (!el) throw new Error(`Missing #${id}`);
    return el as T;
  };
  return {
    button: get<HTMLButtonElement>("convert"),
    status: get("status"),
    warnings: get<HTMLUListElement>("warnings"),
    save: get<HTMLAnchorElement>("save"),
    edit: get<HTMLButtonElement>("edit"),
  };
}

function messageFor(err: unknown): string {
  if (err instanceof ApiError || err instanceof Error) return err.message;
  return "Something went wrong";
}

export interface PanelActions {
  run: () => Promise<void>;
  openInEditor: () => Promise<void>;
}

/** Wire up the task pane. Returns the click handlers so tests can await them. */
export async function startPanel(el: PanelElements, deps: PanelDeps): Promise<PanelActions> {
  const createUrl = deps.createObjectURL ?? ((b: Blob) => URL.createObjectURL(b));
  const revokeUrl = deps.revokeObjectURL ?? ((u: string) => URL.revokeObjectURL(u));
  let currentUrl: string | null = null;
  let current: { blob: Blob; name: string; editorUrl?: string } | null = null;
  let maxBytes = 50 * 1024 * 1024;

  const setStatus = (text: string, isError = false) => {
    el.status.textContent = text;
    el.status.classList.toggle("error", isError);
  };

  const health = await deps.health();
  if (!health.ok) {
    setStatus("PDF Studio is not running on this computer. Start it, then reopen this panel.", true);
    return { run: async () => {}, openInEditor: async () => {} };
  }
  if (!health.officeConverter) {
    setStatus("PDF Studio is running but its document converter is not available.", true);
    return { run: async () => {}, openInEditor: async () => {} };
  }
  maxBytes = health.maxUploadBytes;
  setStatus("Ready.");
  el.button.disabled = false;

  const run = async () => {
    el.button.disabled = true;
    el.save.hidden = true;
    el.edit.hidden = true;
    current = null;
    el.warnings.hidden = true;
    el.warnings.replaceChildren();
    if (currentUrl) {
      revokeUrl(currentUrl);
      currentUrl = null;
    }
    try {
      setStatus("Reading the document…");
      const bytes = await deps.readDocument(maxBytes);
      const base = documentBaseName(deps.documentUrl());
      setStatus("Converting to PDF…");
      const result = await deps.convert(bytes, `${base}.docx`);
      currentUrl = createUrl(result.blob);
      el.save.href = currentUrl;
      el.save.download = `${base}.pdf`;
      el.save.textContent = `Save ${base}.pdf`;
      el.save.hidden = false;
      current = { blob: result.blob, name: `${base}.pdf` };
      el.edit.hidden = false;
      for (const w of result.warnings) {
        const li = el.warnings.ownerDocument.createElement("li");
        li.textContent = w; // server text is shown as text, never as HTML
        el.warnings.append(li);
      }
      el.warnings.hidden = result.warnings.length === 0;
      setStatus(result.warnings.length ? "Done, with notes below." : "Done.");
    } catch (err) {
      setStatus(messageFor(err), true);
    } finally {
      el.button.disabled = false;
    }
  };

  const openInEditor = async () => {
    if (!current) return;
    el.edit.disabled = true;
    try {
      if (!current.editorUrl) {
        setStatus("Opening in PDF Studio…");
        current.editorUrl = await deps.handOff(current.blob, current.name);
      }
      deps.openUrl(current.editorUrl);
      setStatus("Opened in PDF Studio in your browser.");
    } catch (err) {
      setStatus(messageFor(err), true);
    } finally {
      el.edit.disabled = false;
    }
  };

  el.button.addEventListener("click", () => void run());
  el.edit.addEventListener("click", () => void openInEditor());
  return { run, openInEditor };
}
