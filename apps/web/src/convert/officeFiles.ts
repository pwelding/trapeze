export const OFFICE_EXTENSIONS = ["docx", "doc", "odt", "rtf", "txt", "xlsx", "ods", "pptx", "odp"] as const;
export type OfficeExtension = (typeof OFFICE_EXTENSIONS)[number];

const ZIP = ["docx", "xlsx", "pptx", "odt", "ods", "odp"];

export function extensionOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot < 0 ? "" : name.slice(dot + 1).toLowerCase();
}

/** Quick client-side check that a file's first bytes fit its extension; the server checks fully. */
export function looksLike(ext: string, head: Uint8Array): boolean {
  const starts = (...bytes: number[]) => bytes.every((b, i) => head[i] === b);
  if (ZIP.includes(ext)) return starts(0x50, 0x4b, 0x03, 0x04);
  if (ext === "doc") return starts(0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1);
  if (ext === "rtf") return starts(0x7b, 0x5c, 0x72, 0x74, 0x66);
  if (ext === "txt") return !head.includes(0);
  return false;
}

export async function checkOfficeFile(file: File, maxBytes: number): Promise<string | null> {
  const ext = extensionOf(file.name);
  if (!(OFFICE_EXTENSIONS as readonly string[]).includes(ext)) {
    return `${file.name}: choose a ${OFFICE_EXTENSIONS.map((e) => "." + e).join(", ")} file.`;
  }
  if (file.size > maxBytes) return `${file.name} is larger than ${Math.round(maxBytes / 1048576)} MB.`;
  const slice = file.slice(0, 8);
  const buf = typeof slice.arrayBuffer === "function" ? await slice.arrayBuffer() : await new Response(slice).arrayBuffer();
  if (!looksLike(ext, new Uint8Array(buf))) return `${file.name} does not look like a .${ext} file.`;
  return null;
}
