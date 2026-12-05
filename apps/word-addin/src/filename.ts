const MAX_BASE_LENGTH = 100;

/**
 * Base name (no extension) for the open document, from its path or URL.
 * Word returns "" for a new, unsaved document. Only safe characters are kept, because the
 * name ends up in an upload filename and a download attribute.
 */
export function documentBaseName(url: string | null | undefined): string {
  let last = (url ?? "").split(/[?#]/)[0].split(/[\\/]/).pop() ?? "";
  try {
    last = decodeURIComponent(last);
  } catch {
    // Not percent-encoded; keep as is.
  }
  const base = last.replace(/\.[A-Za-z0-9]{1,5}$/, "");
  const safe = base
    .normalize("NFC")
    .replace(/[^\p{L}\p{N} ._()-]+/gu, "_")
    .replace(/^[.\s_]+|[.\s_]+$/g, "")
    .slice(0, MAX_BASE_LENGTH)
    .trim();
  return safe || "document";
}
