import { describe, expect, it } from "vitest";
import { checkImageFiles, formatBytes, sniffImage } from "./validation";

const file = (name: string, bytes: number[], pad = 0) =>
  new File([new Uint8Array([...bytes, ...new Array(pad).fill(0)])], name);

const PNG = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
const JPG = [0xff, 0xd8, 0xff, 0xe0];

describe("sniffImage", () => {
  it("recognises supported formats by content", () => {
    expect(sniffImage(new Uint8Array(PNG))).toBe("png");
    expect(sniffImage(new Uint8Array(JPG))).toBe("jpeg");
    expect(sniffImage(new Uint8Array([0x49, 0x49, 0x2a, 0x00]))).toBe("tiff");
    expect(sniffImage(new Uint8Array([0x4d, 0x4d, 0x00, 0x2a]))).toBe("tiff");
    expect(sniffImage(new TextEncoder().encode("%PDF-1.7"))).toBeNull();
  });
});

describe("checkImageFiles", () => {
  it("rejects files whose bytes do not match, whatever the extension", async () => {
    const res = await checkImageFiles([file("fake.png", [0x25, 0x50, 0x44, 0x46]), file("ok.jpg", JPG)]);
    expect(res.accepted.map((f) => f.name)).toEqual(["ok.jpg"]);
    expect(res.errors[0]).toMatch(/fake\.png is not/);
  });

  it("enforces the total size limit including already selected files", async () => {
    const existing = [file("a.png", PNG, 600)];
    const res = await checkImageFiles([file("b.png", PNG, 300), file("c.png", PNG, 600)], existing, 1300);
    expect(res.accepted.map((f) => f.name)).toEqual(["b.png"]);
    expect(res.errors[0]).toMatch(/c\.png would take the upload over/);
  });
});

it("formats sizes", () => {
  expect(formatBytes(512)).toBe("512 B");
  expect(formatBytes(2048)).toBe("2.0 KB");
  expect(formatBytes(5 * 1048576)).toBe("5.0 MB");
});
