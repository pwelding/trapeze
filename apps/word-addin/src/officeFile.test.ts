import { describe, expect, it, vi } from "vitest";
import { DocumentTooLargeError, readDocumentBytes, type DocumentLike, type FileLike } from "./officeFile";

function fakeDoc(slices: number[][], opts: { failSlice?: number; size?: number } = {}) {
  const close = vi.fn();
  const file: FileLike = {
    size: opts.size ?? slices.reduce((n, s) => n + s.length, 0),
    sliceCount: slices.length,
    getSliceAsync: (i, cb) =>
      i === opts.failSlice
        ? cb({ status: "failed", value: { data: [] }, error: { message: "boom" } })
        : cb({ status: "succeeded", value: { data: slices[i] } }),
    closeAsync: close,
  };
  const getFileAsync = vi.fn((_t, _o, cb) => cb({ status: "succeeded", value: file }));
  return { doc: { getFileAsync } as unknown as DocumentLike, close, getFileAsync };
}

describe("readDocumentBytes", () => {
  it("joins every slice in order and asks for the compressed (.docx) format", async () => {
    const { doc, close, getFileAsync } = fakeDoc([[80, 75], [3, 4], [9]]);
    const bytes = await readDocumentBytes(doc, 1000);
    expect(Array.from(bytes)).toEqual([80, 75, 3, 4, 9]);
    expect(getFileAsync.mock.calls[0][0]).toBe("compressed");
    expect(close).toHaveBeenCalledOnce();
  });

  it("refuses a document over the limit without reading it, and still closes the file", async () => {
    const { doc, close } = fakeDoc([[1, 2, 3]], { size: 60 * 1024 * 1024 });
    await expect(readDocumentBytes(doc, 50 * 1024 * 1024)).rejects.toBeInstanceOf(DocumentTooLargeError);
    expect(close).toHaveBeenCalledOnce();
  });

  it("reports a failed slice and closes the file", async () => {
    const { doc, close } = fakeDoc([[1], [2]], { failSlice: 1 });
    await expect(readDocumentBytes(doc, 1000)).rejects.toThrow(/boom/);
    expect(close).toHaveBeenCalledOnce();
  });

  it("rejects when Word returns fewer bytes than it announced", async () => {
    const { doc } = fakeDoc([[1, 2]], { size: 5 });
    await expect(readDocumentBytes(doc, 1000)).rejects.toThrow(/incomplete/);
  });

  it("reports when Word will not share the document", async () => {
    const doc = {
      getFileAsync: (_t: unknown, _o: unknown, cb: (r: unknown) => void) =>
        cb({ status: "failed", value: null, error: { message: "denied" } }),
    } as unknown as DocumentLike;
    await expect(readDocumentBytes(doc, 1000)).rejects.toThrow(/share the document: denied/);
  });
});

describe("with a real fixture", () => {
  it("passes a .docx through Word's slices and the upload form byte for byte", async () => {
    const { readFileSync } = await import("node:fs");
    const { convertDocx } = await import("./api");
    const fixture = `${process.cwd()}/../../tests/fixtures/office/tables-images.docx`;
    const original = new Uint8Array(readFileSync(fixture));
    const slices: number[][] = [];
    for (let i = 0; i < original.length; i += 10_000) slices.push(Array.from(original.subarray(i, i + 10_000)));
    const { doc } = fakeDoc(slices);
    const bytes = await readDocumentBytes(doc, 50 * 1024 * 1024);
    let uploaded: Uint8Array | null = null;
    const fetchImpl = vi.fn(async (_url: string, init?: RequestInit) => {
      const file = (init?.body as FormData).get("file") as Blob;
      uploaded = new Uint8Array(await file.arrayBuffer());
      return new Response("%PDF-1.7", { status: 200, headers: { "Content-Type": "application/pdf" } });
    });
    await convertDocx(bytes, "tables-images.docx", { fetchImpl: fetchImpl as unknown as typeof fetch });
    expect(uploaded).toEqual(original);
    expect(original.length).toBeGreaterThan(10_000);
  });
});
