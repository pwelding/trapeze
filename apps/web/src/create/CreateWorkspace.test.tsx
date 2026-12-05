import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, type PdfResult } from "../api";
import { ToastProvider } from "../Toasts";
import { CreateWorkspace } from "./CreateWorkspace";

const postForPdf = vi.fn<(path: string, body: unknown, onProgress?: (n: number) => void) => Promise<PdfResult>>();
vi.mock("../api", async (orig) => ({ ...(await orig<typeof import("../api")>()), postForPdf: (...a: Parameters<typeof postForPdf>) => postForPdf(...a) }));

const ok = (warnings: string[] = []): PdfResult => ({
  blob: new Blob(["%PDF-1.7"], { type: "application/pdf" }),
  warnings,
  filename: "out.pdf",
});

const renderIt = () =>
  render(
    <ToastProvider>
      <CreateWorkspace />
    </ToastProvider>,
  );

describe("CreateWorkspace", () => {
  beforeEach(() => {
    postForPdf.mockReset();
    URL.createObjectURL = vi.fn(() => "blob:fake");
    URL.revokeObjectURL = vi.fn();
  });
  afterEach(() => vi.restoreAllMocks());

  it("creates blank pages with a custom size", async () => {
    const user = userEvent.setup();
    postForPdf.mockResolvedValue(ok());
    renderIt();
    await user.selectOptions(screen.getByLabelText("Size"), "custom");
    await user.clear(screen.getByLabelText("Width (mm)"));
    await user.type(screen.getByLabelText("Width (mm)"), "100");
    await user.clear(screen.getByLabelText("Number of pages"));
    await user.type(screen.getByLabelText("Number of pages"), "3");
    await user.click(screen.getByRole("button", { name: "Create PDF" }));
    expect(postForPdf).toHaveBeenCalledWith("/pdf/create/blank", {
      page_size: "custom",
      orientation: "portrait",
      width_mm: 100,
      height_mm: 297,
      pages: 3,
    });
    const link = await screen.findByRole("link", { name: /Download out\.pdf/ });
    expect(link.getAttribute("href")).toBe("blob:fake");
  });

  it("sends text with format and font, and shows server warnings", async () => {
    const user = userEvent.setup();
    postForPdf.mockResolvedValue(ok(["2 character(s) have no glyph"]));
    renderIt();
    await user.click(screen.getByRole("radio", { name: /Text/ }));
    await user.type(screen.getByLabelText("Text"), "# Hello");
    await user.selectOptions(screen.getByLabelText("Font"), "Noto Serif");
    await user.click(screen.getByRole("button", { name: "Create PDF" }));
    expect(postForPdf.mock.calls[0][0]).toBe("/pdf/create/from-text");
    expect(postForPdf.mock.calls[0][1]).toMatchObject({ format: "markdown", content: "# Hello", font: "Noto Serif", page_size: "A4" });
    expect(await screen.findByText("2 character(s) have no glyph")).toBeTruthy();
  });

  it("validates image files and uploads them in the chosen order", async () => {
    const user = userEvent.setup();
    postForPdf.mockResolvedValue(ok());
    renderIt();
    await user.click(screen.getByRole("radio", { name: /Images/ }));
    const png = new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])], "a.png");
    const jpg = new File([new Uint8Array([0xff, 0xd8, 0xff, 0xe0])], "b.jpg");
    const bad = new File(["hello"], "c.png");
    await user.upload(screen.getByLabelText("Choose image files"), [png, jpg, bad]);
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toMatch(/c\.png is not/);
    await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(2));
    await user.click(screen.getByRole("button", { name: "Move b.jpg up" }));
    await user.click(screen.getByRole("button", { name: "Create PDF" }));
    const [path, form] = postForPdf.mock.calls[0];
    expect(path).toBe("/pdf/create/from-images");
    expect((form as FormData).getAll("files").map((f) => (f as File).name)).toEqual(["b.jpg", "a.png"]);
    expect((form as FormData).get("page_size")).toBe("image");
  });

  it("shows API errors as a toast", async () => {
    const user = userEvent.setup();
    postForPdf.mockRejectedValue(new ApiError(422, "too_many_pages", "Output would exceed 500 pages"));
    renderIt();
    await user.click(screen.getByRole("button", { name: "Create PDF" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/exceed 500 pages/);
  });

  it("asks for text before submitting an empty document", async () => {
    const user = userEvent.setup();
    renderIt();
    await user.click(screen.getByRole("radio", { name: /Text/ }));
    await user.click(screen.getByRole("button", { name: "Create PDF" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/Enter some text/);
    expect(postForPdf).not.toHaveBeenCalled();
  });
});
