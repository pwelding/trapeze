import { expect, fixture, test } from "./kit";

const addinURL = process.env.E2E_ADDIN_URL ?? "http://localhost:4174";
const DOCX = fixture("office/simple.docx");

/**
 * A stand-in for Microsoft's office.js, enough for the task pane: it reports Word, hands over
 * the test document in slices like Word does, and records the address the panel opens.
 */
function officeStub(docx: Buffer): string {
  return `
    window.__opened = [];
    const bytes = Uint8Array.from(atob(${JSON.stringify(docx.toString("base64"))}), (c) => c.charCodeAt(0));
    const SLICE = 4096;
    window.Office = {
      HostType: { Word: "Word" },
      AsyncResultStatus: { Succeeded: "succeeded", Failed: "failed" },
      FileType: { Compressed: "compressed" },
      onReady(cb) { setTimeout(() => cb({ host: "Word", platform: "PC" }), 0); return Promise.resolve(); },
      context: {
        requirements: { isSetSupported: () => true },
        ui: { openBrowserWindow: (url) => window.__opened.push(url) },
        document: {
          url: "C:\\\\Users\\\\me\\\\Documents\\\\Quarterly report.docx",
          getFileAsync(_type, _opts, cb) {
            const count = Math.ceil(bytes.length / SLICE);
            cb({ status: "succeeded", value: {
              size: bytes.length,
              sliceCount: count,
              getSliceAsync(i, done) { done({ status: "succeeded", value: { data: bytes.subarray(i * SLICE, (i + 1) * SLICE) } }); },
              closeAsync(done) { done && done({ status: "succeeded" }); },
            } });
          },
        },
      },
    };`;
}

test("hand-off link opens the document in the editor", async ({ page, request }) => {
  const res = await request.post("/api/v1/documents", {
    multipart: { file: { name: "x.pdf", mimeType: "application/pdf", buffer: fixture("pdf/multipage.pdf") } },
  });
  expect(res.status()).toBe(201);
  const { edit_path } = await res.json();
  await page.goto(edit_path);
  await expect(page.getByRole("listbox", { name: "Pages" }).getByRole("option")).not.toHaveCount(0);
  await expect(page.getByText(/^Page 1 of \d+$/)).toBeVisible();
});

test("Word panel converts the document and opens it in PDF Studio", async ({ page }) => {
  test.setTimeout(120_000);
  await page.route("https://appsforoffice.microsoft.com/**", (route) =>
    route.fulfill({ contentType: "application/javascript", body: officeStub(DOCX) }),
  );
  await page.goto(`${addinURL}/taskpane.html`);
  const convert = page.getByRole("button", { name: "Convert to PDF" });
  await expect(convert).toBeEnabled();
  await convert.click();
  const edit = page.getByRole("button", { name: "Open in PDF Studio to edit" });
  await expect(edit).toBeVisible({ timeout: 90_000 });
  await expect(page.getByRole("link", { name: "Save Quarterly report.pdf" })).toBeVisible();
  await edit.click();
  await expect.poll(() => page.evaluate(() => (window as unknown as { __opened: string[] }).__opened.length)).toBe(1);
  const opened = await page.evaluate(() => (window as unknown as { __opened: string[] }).__opened[0]);
  expect(opened).toMatch(/^http:\/\/localhost:8080\/edit\?doc=[A-Za-z0-9_-]+$/);

  // The panel always opens the app on :8080; follow the same path on the app under test.
  const path = new URL(opened).pathname + new URL(opened).search;
  await page.goto(path);
  await expect(page.getByText(/^Page 1 of \d+$/)).toBeVisible();
});
