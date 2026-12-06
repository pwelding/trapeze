/** pdf.js loading, kept in one module so tests can replace it. */
import type { PDFDocumentProxy } from "pdfjs-dist";

let ready: Promise<typeof import("pdfjs-dist")> | null = null;

function lib() {
  ready ??= (async () => {
    const pdfjs = await import("pdfjs-dist");
    const worker = await import("pdfjs-dist/build/pdf.worker.min.mjs?url");
    pdfjs.GlobalWorkerOptions.workerSrc = worker.default;
    return pdfjs;
  })();
  return ready;
}

export interface LoadedPdf {
  doc: PDFDocumentProxy;
  destroy: () => Promise<void>;
}

export async function loadPdf(blob: Blob): Promise<LoadedPdf> {
  const pdfjs = await lib();
  const task = pdfjs.getDocument({ data: new Uint8Array(await blob.arrayBuffer()) });
  const doc = await task.promise;
  return { doc, destroy: () => task.destroy() };
}

/** Draw one page into a canvas at `scale` CSS px per point, sharp on high-DPI screens. */
export async function renderPage(
  doc: PDFDocumentProxy,
  pageNumber: number,
  canvas: HTMLCanvasElement,
  scale: number,
  signal?: AbortSignal,
): Promise<{ view: [number, number, number, number]; rotation: number } | null> {
  const page = await doc.getPage(pageNumber);
  if (signal?.aborted) return null;
  const ratio = window.devicePixelRatio || 1;
  const viewport = page.getViewport({ scale: scale * ratio });
  canvas.width = Math.floor(viewport.width);
  canvas.height = Math.floor(viewport.height);
  canvas.style.width = `${viewport.width / ratio}px`;
  canvas.style.height = `${viewport.height / ratio}px`;
  const task = page.render({ canvas, viewport });
  signal?.addEventListener("abort", () => task.cancel(), { once: true });
  try {
    await task.promise;
  } catch (err) {
    if ((err as { name?: string }).name === "RenderingCancelledException") return null;
    throw err;
  }
  return { view: page.view as [number, number, number, number], rotation: page.rotate };
}
