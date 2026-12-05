import { describe, expect, it } from "vitest";
import { documentBaseName } from "./filename";

describe("documentBaseName", () => {
  it("takes the file name from a Windows path", () => {
    expect(documentBaseName("C:\\Users\\paul\\Documents\\Quarterly Report.docx")).toBe("Quarterly Report");
  });
  it("takes the file name from a OneDrive URL and decodes it", () => {
    expect(documentBaseName("https://d.docs.live.net/abc/Documents/My%20Letter.docx?web=1")).toBe("My Letter");
  });
  it("falls back for a new unsaved document", () => {
    expect(documentBaseName("")).toBe("document");
    expect(documentBaseName(undefined)).toBe("document");
  });
  it("removes characters that are unsafe in file names", () => {
    expect(documentBaseName('C:\\x\\a<b>:"c|?.docx')).toBe("a_b_c");
    expect(documentBaseName("/tmp/..%2F..%2Fetc.docx")).toBe("etc");
  });
  it("keeps non-Latin letters and caps the length", () => {
    expect(documentBaseName("C:\\报告.docx")).toBe("报告");
    expect(documentBaseName(`${"x".repeat(300)}.docx`)).toHaveLength(100);
  });
});
