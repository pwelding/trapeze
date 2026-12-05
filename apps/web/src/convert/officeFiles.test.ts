import { describe, expect, it } from "vitest";
import { checkOfficeFile, extensionOf, looksLike } from "./officeFiles";

const ZIP = [0x50, 0x4b, 0x03, 0x04];
const OLE = [0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1];

describe("office file checks", () => {
  it("reads extensions case-insensitively", () => {
    expect(extensionOf("Report.DOCX")).toBe("docx");
    expect(extensionOf("noext")).toBe("");
  });

  it("matches magic bytes to the extension", () => {
    expect(looksLike("docx", new Uint8Array(ZIP))).toBe(true);
    expect(looksLike("doc", new Uint8Array(OLE))).toBe(true);
    expect(looksLike("doc", new Uint8Array(ZIP))).toBe(false);
    expect(looksLike("rtf", new TextEncoder().encode("{\\rtf1"))).toBe(true);
    expect(looksLike("txt", new Uint8Array([104, 0, 105]))).toBe(false);
  });

  it("explains what is wrong", async () => {
    expect(await checkOfficeFile(new File(["x"], "a.pdf"), 100)).toMatch(/choose a/);
    expect(await checkOfficeFile(new File([new Uint8Array(ZIP)], "a.docx"), 2)).toMatch(/larger than/);
    expect(await checkOfficeFile(new File(["hello"], "a.docx"), 100)).toMatch(/does not look like/);
    expect(await checkOfficeFile(new File([new Uint8Array(ZIP)], "a.docx"), 100)).toBeNull();
  });
});
