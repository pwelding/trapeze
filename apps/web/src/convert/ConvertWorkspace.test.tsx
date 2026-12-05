import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, type PdfResult } from "../api";
import { ToastProvider } from "../Toasts";
import { ConvertWorkspace } from "./ConvertWorkspace";

const postForPdf = vi.fn<(path: string, body: unknown, onProgress?: (n: number) => void) => Promise<PdfResult>>();
vi.mock("../api", async (orig) => ({
  ...(await orig<typeof import("../api")>()),
  postForPdf: (...a: Parameters<typeof postForPdf>) => postForPdf(...a),
}));

const docx = () => new File([new Uint8Array([0x50, 0x4b, 0x03, 0x04, 0, 0, 0, 0])], "report.docx");
const renderIt = () =>
  render(
    <ToastProvider>
      <ConvertWorkspace />
    </ToastProvider>,
  );

describe("ConvertWorkspace", () => {
  beforeEach(() => {
    postForPdf.mockReset();
    URL.createObjectURL = vi.fn(() => "blob:pdf");
    URL.revokeObjectURL = vi.fn();
  });

  it("uploads the chosen document and offers the PDF with notes", async () => {
    const user = userEvent.setup();
    postForPdf.mockImplementation(async (_p, _b, onProgress) => {
      onProgress?.(1);
      return { blob: new Blob(["%PDF"]), warnings: ["Font 'Calibri' is not installed"], filename: "converted.pdf" };
    });
    renderIt();
    expect(screen.getByRole("button", { name: "Convert to PDF" }).hasAttribute("disabled")).toBe(true);
    await user.upload(screen.getByLabelText("Choose document file"), docx());
    expect(screen.getByLabelText("Selected document").textContent).toMatch(/report\.docx/);
    await user.click(screen.getByRole("button", { name: "Convert to PDF" }));
    const [path, form] = postForPdf.mock.calls[0];
    expect(path).toBe("/pdf/convert/office");
    expect(((form as FormData).get("file") as File).name).toBe("report.docx");
    expect((await screen.findByRole("link", { name: /Download converted\.pdf/ })).getAttribute("href")).toBe("blob:pdf");
    expect(screen.getByText("Font 'Calibri' is not installed")).toBeTruthy();
  });

  it("rejects files that are not office documents before uploading", async () => {
    const user = userEvent.setup({ applyAccept: false });
    renderIt();
    await user.upload(screen.getByLabelText("Choose document file"), new File(["hi"], "fake.docx"));
    expect((await screen.findByRole("alert")).textContent).toMatch(/does not look like a \.docx/);
    expect(screen.queryByLabelText("Selected document")).toBeNull();
  });

  it("shows server errors such as password protection", async () => {
    const user = userEvent.setup();
    postForPdf.mockRejectedValue(new ApiError(422, "password_protected", "The document is password-protected"));
    renderIt();
    await user.upload(screen.getByLabelText("Choose document file"), docx());
    await user.click(screen.getByRole("button", { name: "Convert to PDF" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/password-protected/);
  });
});
