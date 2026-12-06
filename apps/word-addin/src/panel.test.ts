import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "./api";
import { findElements, startPanel, type PanelDeps } from "./panel";

beforeEach(() => {
  document.body.innerHTML = `
    <button id="convert" disabled></button><p id="status"></p>
    <ul id="warnings" hidden></ul><a id="save" hidden></a><button id="edit" hidden></button>`;
});

const healthy = async () => ({ ok: true, officeConverter: true, maxUploadBytes: 1234 });

function deps(over: Partial<PanelDeps> = {}): PanelDeps {
  return {
    health: healthy,
    documentUrl: () => "C:\\Docs\\Budget 2027.docx",
    readDocument: vi.fn(async () => new Uint8Array([1, 2, 3])),
    convert: vi.fn(async () => ({ blob: new Blob(["%PDF"]), warnings: [] })),
    handOff: vi.fn(async () => "http://localhost:8080/edit?doc=abc123"),
    openUrl: vi.fn(),
    createObjectURL: () => "blob:pdf-1",
    revokeObjectURL: vi.fn(),
    ...over,
  };
}

describe("task pane", () => {
  it("stays disabled and explains when PDF Studio is not running", async () => {
    const el = findElements(document);
    await startPanel(el, deps({ health: async () => ({ ok: false, officeConverter: false, maxUploadBytes: 0 }) }));
    expect(el.button.disabled).toBe(true);
    expect(el.status.textContent).toMatch(/not running/);
    expect(el.status.classList.contains("error")).toBe(true);
  });

  it("converts the document and offers the PDF under the document's name", async () => {
    const el = findElements(document);
    const d = deps();
    const { run } = await startPanel(el, d);
    expect(el.button.disabled).toBe(false);
    await run();
    expect(d.readDocument).toHaveBeenCalledWith(1234);
    expect(d.convert).toHaveBeenCalledWith(new Uint8Array([1, 2, 3]), "Budget 2027.docx");
    expect(el.save.hidden).toBe(false);
    expect(el.save.getAttribute("href")).toBe("blob:pdf-1");
    expect(el.save.download).toBe("Budget 2027.pdf");
    expect(el.status.textContent).toBe("Done.");
  });

  it("shows server warnings as plain text", async () => {
    const el = findElements(document);
    const { run } = await startPanel(
      el,
      deps({ convert: async () => ({ blob: new Blob(["%PDF"]), warnings: ["<img src=x onerror=alert(1)>"] }) }),
    );
    await run();
    expect(el.warnings.hidden).toBe(false);
    expect(el.warnings.querySelector("img")).toBeNull();
    expect(el.warnings.textContent).toBe("<img src=x onerror=alert(1)>");
  });

  it("shows the API's error and re-enables the button", async () => {
    const el = findElements(document);
    const { run } = await startPanel(
      el,
      deps({
        convert: async () => {
          throw new ApiError(400, "password_protected", "This document is password protected");
        },
      }),
    );
    await run();
    expect(el.status.textContent).toBe("This document is password protected");
    expect(el.save.hidden).toBe(true);
    expect(el.button.disabled).toBe(false);
  });

  it("releases the previous PDF when converting again", async () => {
    const el = findElements(document);
    const d = deps();
    const { run } = await startPanel(el, d);
    await run();
    await run();
    expect(d.revokeObjectURL).toHaveBeenCalledWith("blob:pdf-1");
  });

  it("hands the PDF to the editor once and opens it in the browser", async () => {
    const el = findElements(document);
    const d = deps();
    const { run, openInEditor } = await startPanel(el, d);
    expect(el.edit.hidden).toBe(true);
    await run();
    expect(el.edit.hidden).toBe(false);
    await openInEditor();
    await openInEditor();
    expect(d.handOff).toHaveBeenCalledOnce();
    expect(d.handOff).toHaveBeenCalledWith(expect.any(Blob), "Budget 2027.pdf");
    expect(d.openUrl).toHaveBeenCalledTimes(2);
    expect(d.openUrl).toHaveBeenCalledWith("http://localhost:8080/edit?doc=abc123");
  });

  it("shows a hand-off error and keeps the edit button usable", async () => {
    const el = findElements(document);
    const d = deps({
      handOff: async () => {
        throw new ApiError(413, "payload_too_large", "The PDF is too large");
      },
    });
    const { run, openInEditor } = await startPanel(el, d);
    await run();
    await openInEditor();
    expect(el.status.textContent).toBe("The PDF is too large");
    expect(el.edit.disabled).toBe(false);
    expect(d.openUrl).not.toHaveBeenCalled();
  });
});
