export const MAX_UPLOAD_MB = 50;
export const ACCEPTED_IMAGE_EXTENSIONS = [".jpg", ".jpeg", ".png", ".tif", ".tiff"];

export type ImageKind = "jpeg" | "png" | "tiff";

/** Identify an image by its first bytes (the server checks again; this gives early feedback). */
export function sniffImage(head: Uint8Array): ImageKind | null {
  const starts = (...bytes: number[]) => bytes.every((b, i) => head[i] === b);
  if (starts(0xff, 0xd8, 0xff)) return "jpeg";
  if (starts(0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a)) return "png";
  if (starts(0x49, 0x49, 0x2a, 0x00) || starts(0x4d, 0x4d, 0x00, 0x2a)) return "tiff";
  return null;
}

async function readHead(file: File): Promise<Uint8Array> {
  const slice = file.slice(0, 8);
  const buffer =
    typeof slice.arrayBuffer === "function"
      ? await slice.arrayBuffer()
      : await new Response(slice).arrayBuffer();
  return new Uint8Array(buffer);
}

export interface ImageCheck {
  accepted: File[];
  errors: string[];
}

export async function checkImageFiles(
  incoming: File[],
  alreadySelected: File[] = [],
  maxBytes = MAX_UPLOAD_MB * 1024 * 1024,
): Promise<ImageCheck> {
  const accepted: File[] = [];
  const errors: string[] = [];
  let total = alreadySelected.reduce((sum, f) => sum + f.size, 0);
  for (const file of incoming) {
    const kind = sniffImage(await readHead(file));
    if (!kind) {
      errors.push(`${file.name} is not a JPEG, PNG or TIFF image.`);
      continue;
    }
    if (total + file.size > maxBytes) {
      errors.push(`${file.name} would take the upload over ${Math.round(maxBytes / 1048576)} MB.`);
      continue;
    }
    total += file.size;
    accepted.push(file);
  }
  return { accepted, errors };
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1048576) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1048576).toFixed(1)} MB`;
}
