/** Save a blob through a temporary link (the browser's normal download). */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

/** "report.pdf" -> "report-edited.pdf" (or another suffix/extension). */
export function editedName(name: string, suffix = "edited", ext = "pdf"): string {
  const base = name.replace(/\.[^.]+$/, "") || "document";
  return `${base}-${suffix}.${ext}`;
}

/** True if the file starts with the PDF header (the server checks again). */
export async function looksLikePdf(file: Blob): Promise<boolean> {
  const slice = file.slice(0, 1024);
  const buf =
    typeof slice.arrayBuffer === "function" ? await slice.arrayBuffer() : await new Response(slice).arrayBuffer();
  return new TextDecoder("latin1").decode(buf).includes("%PDF-");
}
