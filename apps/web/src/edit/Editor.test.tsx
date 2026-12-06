import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api";
import { ToastProvider } from "../Toasts";
import type { InspectResult, Operation, PageInfo } from "./types";

// pdf.js needs a real canvas; the tests only check what the editor asks the server to do.
vi.mock("./pdfjs", () => ({
  loadPdf: vi.fn(async () => ({ doc: { numPages: 3 }, destroy: async () => undefined })),
  renderPage: vi.fn(async () => null),
}));

const inspectPdf = vi.fn<(b: Blob, pw?: string) => Promise<InspectResult>>();
const applyOps = vi.fn<(b: Blob, ops: Operation[], att?: File[], pw?: string) => Promise<{ blob: Blob; warnings: string[]; type: string }>>();
const fetchHandoff = vi.fn<(id: string) => Promise<Blob>>();
vi.mock("./editApi", () => ({
  inspectPdf: (...a: Parameters<typeof inspectPdf>) => inspectPdf(...a),
  applyOps: (...a: Parameters<typeof applyOps>) => applyOps(...a),
  fetchHandoff: (...a: Parameters<typeof fetchHandoff>) => fetchHandoff(...a),
}));

import { EditWorkspace } from "./EditWorkspace";

function pageInfo(n: number): PageInfo {
  return {
    number: n,
    width: 612,
    height: 792,
    mediabox: [0, 0, 612, 792],
    rotation: 0,
    annotations: [],
    text_runs: [
      { id: `p${n}-o0-aaaaaaaa`, text: `Heading ${n}`, bbox: [72, 700, 300, 724], font: "LiberationSans", font_embedded: true, size: 24, color: "#000000" },
    ],
    images: [{ id: `p${n}-o1-bbbbbbbb`, bbox: [72, 400, 272, 500], pixel_width: 200, pixel_height: 100 }],
    other_objects: [],
  };
}

function doc(pages = 3, extra: Partial<InspectResult> = {}): InspectResult {
  return {
    page_count: pages,
    encryption: { encrypted: false },
    editable: true,
    metadata: { title: "Fixture" },
    bookmarks: 0,
    form_fields: [],
    pages: Array.from({ length: pages }, (_, i) => pageInfo(i + 1)),
    warnings: [],
    ...extra,
  };
}

const pdfFile = () => new File(["%PDF-1.7\n..."], "report.pdf", { type: "application/pdf" });
const okApply = (warnings: string[] = []) => ({ blob: new Blob(["%PDF-1.7 edited"]), warnings, type: "application/pdf" });

async function openEditor(info = doc()) {
  inspectPdf.mockResolvedValue(info);
  const user = userEvent.setup();
  render(
    <ToastProvider>
      <EditWorkspace />
    </ToastProvider>,
  );
  await user.upload(screen.getByLabelText("Choose PDF file"), pdfFile());
  await screen.findByRole("toolbar", { name: "Editing tools" });
  return user;
}

describe("Edit workspace", () => {
  beforeEach(() => {
    inspectPdf.mockReset();
    applyOps.mockReset();
    fetchHandoff.mockReset();
    URL.createObjectURL = vi.fn(() => "blob:fake");
    URL.revokeObjectURL = vi.fn();
  });
  afterEach(() => {
    window.history.replaceState(null, "", "/");
    vi.useRealTimers();
  });

  it("rejects files that are not PDFs", async () => {
    const user = userEvent.setup();
    render(
      <ToastProvider>
        <EditWorkspace />
      </ToastProvider>,
    );
    await user.upload(screen.getByLabelText("Choose PDF file"), new File(["PK\x03\x04"], "x.pdf"));
    expect(await screen.findByText("x.pdf is not a PDF.")).toBeTruthy();
    expect(inspectPdf).not.toHaveBeenCalled();
  });

  it("opens a PDF with thumbnails, text runs and objects", async () => {
    await openEditor();
    expect(within(screen.getByRole("listbox", { name: "Pages" })).getAllByRole("option")).toHaveLength(3);
    expect(screen.getByRole("button", { name: "Text: Heading 1" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Image" })).toBeTruthy();
    expect(screen.getByText("Page 1 of 3")).toBeTruthy();
  });

  it("asks for a password, then works on an unprotected copy", async () => {
    inspectPdf
      .mockRejectedValueOnce(new ApiError(422, "password_required", "encrypted"))
      .mockResolvedValueOnce(doc(1, { encryption: { encrypted: true, opened_with: "user" } }))
      .mockResolvedValueOnce(doc(1));
    applyOps.mockResolvedValue(okApply());
    const user = userEvent.setup();
    render(
      <ToastProvider>
        <EditWorkspace />
      </ToastProvider>,
    );
    await user.upload(screen.getByLabelText("Choose PDF file"), pdfFile());
    await user.type(await screen.findByLabelText("Password"), "secret");
    await user.click(screen.getByRole("button", { name: "Open" }));
    await screen.findByRole("toolbar", { name: "Editing tools" });
    expect(applyOps).toHaveBeenCalledWith(expect.any(Blob), [{ op: "set_metadata" }], [], "secret");
    expect(screen.getAllByText(/Password protection is removed while you edit/).length).toBeGreaterThan(0);
  });

  it("asks for the owner password when changes are not permitted", async () => {
    inspectPdf.mockResolvedValue(doc(1, { editable: false }));
    const user = userEvent.setup();
    render(
      <ToastProvider>
        <EditWorkspace />
      </ToastProvider>,
    );
    await user.upload(screen.getByLabelText("Choose PDF file"), pdfFile());
    expect(await screen.findByLabelText("Permissions (owner) password")).toBeTruthy();
  });

  it("opens a hand-off link from the Word add-in", async () => {
    window.history.replaceState(null, "", "/edit?doc=abcdefgh12345678");
    fetchHandoff.mockResolvedValue(new Blob(["%PDF-1.7"]));
    inspectPdf.mockResolvedValue(doc(2));
    render(
      <ToastProvider>
        <EditWorkspace />
      </ToastProvider>,
    );
    await screen.findByRole("toolbar", { name: "Editing tools" });
    expect(fetchHandoff).toHaveBeenCalledWith("abcdefgh12345678");
  });

  it("rotates, deletes and reorders pages from the organizer", async () => {
    const user = await openEditor();
    applyOps.mockResolvedValue(okApply());
    await user.click(within(screen.getByRole("listbox", { name: "Pages" })).getAllByRole("option")[1]);
    await user.click(screen.getByRole("button", { name: "Rotate selected pages right" }));
    await waitFor(() => expect(applyOps).toHaveBeenLastCalledWith(expect.any(Blob), [{ op: "rotate_pages", pages: [2], degrees: 90 }], []));

    await user.click(screen.getByRole("button", { name: "Move selected pages earlier" }));
    await waitFor(() => expect(applyOps).toHaveBeenLastCalledWith(expect.any(Blob), [{ op: "reorder_pages", order: [2, 1, 3] }], []));

    // Keyboard: Alt+Down moves the selected page later; Delete removes it.
    const list = screen.getByRole("listbox", { name: "Pages" });
    list.focus();
    await user.keyboard("{Alt>}{ArrowDown}{/Alt}");
    await waitFor(() => expect(applyOps).toHaveBeenCalledTimes(3));
    await user.keyboard("{Delete}");
    await waitFor(() => expect(applyOps.mock.calls.at(-1)?.[1][0].op).toBe("delete_pages"));
  });

  it("refuses to delete every page", async () => {
    const user = await openEditor(doc(1));
    await user.click(screen.getByRole("button", { name: "Delete selected pages" }));
    expect(await screen.findByText("A document needs at least one page.")).toBeTruthy();
    expect(applyOps).not.toHaveBeenCalled();
  });

  it("replaces a text run from the properties panel", async () => {
    const user = await openEditor();
    applyOps.mockResolvedValue(okApply(["Page 1: the original font lacks some of the characters"]));
    await user.click(screen.getByRole("button", { name: "Text: Heading 1" }));
    const field = screen.getByLabelText("Replace with");
    await user.clear(field);
    await user.type(field, "New heading");
    await user.selectOptions(screen.getByLabelText("Font"), "Noto Serif");
    await user.click(screen.getByRole("button", { name: "Replace" }));
    await waitFor(() =>
      expect(applyOps).toHaveBeenCalledWith(
        expect.any(Blob),
        [{ op: "replace_text", page: 1, object_id: "p1-o0-aaaaaaaa", new_text: "New heading", font: "Noto Serif" }],
        [],
      ),
    );
    expect(await screen.findAllByText(/lacks some of the characters/)).not.toHaveLength(0);
  });

  it("undoes and redoes without asking the server again", async () => {
    const user = await openEditor();
    inspectPdf.mockResolvedValue(doc(2));
    applyOps.mockResolvedValue(okApply());
    await user.click(screen.getByRole("button", { name: "Delete selected pages" }));
    await screen.findByText("Page 1 of 2");
    const calls = applyOps.mock.calls.length;
    await user.keyboard("{Control>}z{/Control}");
    expect(await screen.findByText("Page 1 of 3")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Redo Delete page 1" })).toBeTruthy();
    await user.keyboard("{Control>}{Shift>}z{/Shift}{/Control}");
    expect(await screen.findByText("Page 1 of 2")).toBeTruthy();
    expect(applyOps.mock.calls.length).toBe(calls);
  });

  it("nudges a selected object with the arrow keys as one move", async () => {
    const user = await openEditor();
    applyOps.mockResolvedValue(okApply());
    await user.click(screen.getByRole("button", { name: "Image" }));
    vi.useFakeTimers({ shouldAdvanceTime: true });
    fireEvent.keyDown(window, { key: "ArrowRight", shiftKey: true });
    fireEvent.keyDown(window, { key: "ArrowRight", shiftKey: true });
    fireEvent.keyDown(window, { key: "ArrowUp" });
    await act(async () => {
      vi.advanceTimersByTime(800);
    });
    await waitFor(() =>
      expect(applyOps).toHaveBeenCalledWith(
        expect.any(Blob),
        [{ op: "move_object", page: 1, object_id: "p1-o1-bbbbbbbb", dx: 20, dy: 1 }],
        [],
      ),
    );
  });

  it("deletes the selected object with the Delete key", async () => {
    const user = await openEditor();
    applyOps.mockResolvedValue(okApply());
    await user.click(screen.getByRole("button", { name: "Image" }));
    await user.keyboard("{Delete}");
    await waitFor(() =>
      expect(applyOps).toHaveBeenCalledWith(expect.any(Blob), [{ op: "delete_object", page: 1, object_id: "p1-o1-bbbbbbbb" }], []),
    );
  });

  it("adds text at an exact position from the keyboard", async () => {
    const user = await openEditor();
    applyOps.mockResolvedValue(okApply());
    await user.click(screen.getByRole("radio", { name: "Text" }));
    await user.click(screen.getByText("Place at exact position"));
    await user.type(screen.getByLabelText("Text to add"), "Approved");
    await user.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() =>
      expect(applyOps).toHaveBeenCalledWith(
        expect.any(Blob),
        [{ op: "add_text", page: 1, x: 72, y: 720, text: "Approved", font: "Noto Sans", size: 14, color: "#1d2433" }],
        [],
      ),
    );
  });

  it("switches tools with single-key shortcuts", async () => {
    const user = await openEditor();
    await user.keyboard("r");
    expect(screen.getByRole("radio", { name: "Box" }).getAttribute("aria-checked")).toBe("true");
    await user.keyboard("{Escape}");
    expect(screen.getByRole("radio", { name: "Select" }).getAttribute("aria-checked")).toBe("true");
  });

  it("saves metadata and adds a watermark", async () => {
    const user = await openEditor();
    applyOps.mockResolvedValue(okApply());
    await user.click(screen.getByText("Document properties"));
    await user.type(screen.getByLabelText("Author"), "Ana");
    await user.click(screen.getByRole("button", { name: "Save properties" }));
    await waitFor(() =>
      expect(applyOps).toHaveBeenLastCalledWith(
        expect.any(Blob),
        [{ op: "set_metadata", title: "Fixture", author: "Ana", subject: "", keywords: "" }],
        [],
      ),
    );
    await user.click(screen.getByText("Watermark"));
    await user.click(screen.getByRole("button", { name: "Add watermark" }));
    await waitFor(() =>
      expect(applyOps).toHaveBeenLastCalledWith(expect.any(Blob), [{ op: "watermark", text: "DRAFT", opacity: 0.25, rotation: 45 }], []),
    );
  });

  it("downloads a password-protected copy without changing the working copy", async () => {
    const user = await openEditor();
    applyOps.mockResolvedValue(okApply());
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    await user.click(screen.getByRole("button", { name: "Download with password…" }));
    await user.type(screen.getByLabelText("Password to open"), "open-me");
    await user.type(screen.getByLabelText("Password to change permissions"), "admin");
    await user.click(screen.getByRole("button", { name: "Download protected copy" }));
    await waitFor(() => expect(click).toHaveBeenCalled());
    const ops = applyOps.mock.calls.at(-1)![1];
    expect(ops[0]).toMatchObject({ op: "set_password", user: "open-me", owner: "admin" });
    expect((ops[0] as { permissions: string[] }).permissions).toContain("print");
    expect((ops[0] as { permissions: string[] }).permissions).not.toContain("modify");
    expect(screen.getByRole("button", { name: "Undo" }).hasAttribute("disabled")).toBe(true);
  });

  it("shows server errors and keeps the document", async () => {
    const user = await openEditor();
    applyOps.mockRejectedValue(new ApiError(409, "stale_object_id", "Object no longer matches the page"));
    await user.click(screen.getByRole("button", { name: "Image" }));
    await user.keyboard("{Delete}");
    expect(await screen.findByText("Object no longer matches the page")).toBeTruthy();
    expect(screen.getByText("Page 1 of 3")).toBeTruthy();
  });
});
