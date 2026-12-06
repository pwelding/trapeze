import { ApiError, type Health, type PdfResult } from "./api";
import { documentBaseName } from "./filename";

export interface PanelElements {
  button: HTMLButtonElement;
  status: HTMLElement;
  warnings: HTMLUListElement;
  save: HTMLAnchorElement;
}

export interface PanelDeps {
  health: () => Promise<Health>;
  documentUrl: () => string;
  readDocument: (maxBytes: number) => Promise<Uint8Array>;
  convert: (bytes: Uint8Array, filename: string) => Promise<PdfResult>;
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
  };
}

function messageFor(err: unknown): string {
  if (err instanceof ApiError || err instanceof Error) return err.message;
  return "Something went wrong";
}

/** Wire up the task pane. Returns the click handler so tests can await a full conversion. */
export async function startPanel(el: PanelElements, deps: PanelDeps): Promise<() => Promise<void>> {
  const createUrl = deps.createObjectURL ?? ((b: Blob) => URL.createObjectURL(b));
  const revokeUrl = deps.revokeObjectURL ?? ((u: string) => URL.revokeObjectURL(u));
  let currentUrl: string | null = null;
  let maxBytes = 50 * 1024 * 1024;

  const setStatus = (text: string, isError = false) => {
    el.status.textContent = text;
    el.status.classList.toggle("error", isError);
  };

  const health = await deps.health();
  if (!health.ok) {
    setStatus("PDF Studio is not running on this computer. Start it, then reopen this panel.", true);
    return async () => {};
  }
  if (!health.officeConverter) {
    setStatus("PDF Studio is running but its document converter is not available.", true);
    return async () => {};
  }
  maxBytes = health.maxUploadBytes;
  setStatus("Ready.");
  el.button.disabled = false;

  const run = async () => {
    el.button.disabled = true;
    el.save.hidden = true;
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
  el.button.addEventListener("click", () => void run());
  return run;
}
