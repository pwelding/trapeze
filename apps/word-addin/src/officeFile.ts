/**
 * Read the open Word document as .docx bytes with the Office File API (getFileAsync).
 * Word hands the file over in slices of up to 4 MB; they are joined here.
 */

export const SLICE_SIZE = 4 * 1024 * 1024;

interface AsyncResultLike<T> {
  status: Office.AsyncResultStatus | "succeeded" | "failed";
  value: T;
  error?: { message: string };
}

export interface SliceLike {
  data: ArrayLike<number>;
}

export interface FileLike {
  size: number;
  sliceCount: number;
  getSliceAsync(index: number, callback: (result: AsyncResultLike<SliceLike>) => void): void;
  closeAsync(callback?: (result: AsyncResultLike<void>) => void): void;
}

export interface DocumentLike {
  getFileAsync(
    fileType: Office.FileType | "compressed",
    options: { sliceSize: number },
    callback: (result: AsyncResultLike<FileLike>) => void,
  ): void;
}

export class DocumentTooLargeError extends Error {
  constructor(readonly size: number, readonly limit: number) {
    super(`This document is ${mb(size)} MB. PDF Studio accepts up to ${mb(limit)} MB.`);
  }
}

const mb = (bytes: number) => (bytes / (1024 * 1024)).toFixed(1).replace(/\.0$/, "");

function settle<T>(result: AsyncResultLike<T>, what: string): T {
  if (result.status !== "succeeded") {
    throw new Error(`Word could not ${what}: ${result.error?.message ?? "unknown error"}`);
  }
  return result.value;
}

function getFile(doc: DocumentLike): Promise<FileLike> {
  return new Promise((resolve, reject) => {
    doc.getFileAsync("compressed", { sliceSize: SLICE_SIZE }, (r) => {
      try {
        resolve(settle(r, "share the document"));
      } catch (err) {
        reject(err);
      }
    });
  });
}

function getSlice(file: FileLike, index: number): Promise<SliceLike> {
  return new Promise((resolve, reject) => {
    file.getSliceAsync(index, (r) => {
      try {
        resolve(settle(r, "read part of the document"));
      } catch (err) {
        reject(err);
      }
    });
  });
}

export async function readDocumentBytes(doc: DocumentLike, maxBytes: number): Promise<Uint8Array> {
  const file = await getFile(doc);
  try {
    if (file.size > maxBytes) throw new DocumentTooLargeError(file.size, maxBytes);
    const out = new Uint8Array(file.size);
    let offset = 0;
    for (let i = 0; i < file.sliceCount; i++) {
      const { data } = await getSlice(file, i);
      if (offset + data.length > out.length) throw new Error("Word returned more data than expected");
      out.set(data, offset);
      offset += data.length;
    }
    if (offset !== out.length) throw new Error("Word returned an incomplete document");
    return out;
  } finally {
    // Word allows only a couple of open File objects per document, so always release it.
    file.closeAsync();
  }
}
