import { download, expect, fixture, inspectPdf, pageText, test } from "./kit";

// LibreOffice output differs a little between LibreOffice versions, so conversions are checked
// by page count and text rather than by pixels (DECISIONS D40).
test("convert a Word document to PDF", async ({ page, request }) => {
  test.setTimeout(120_000);
  await page.goto("/convert");
  await page.getByLabel("Choose document file").setInputFiles({
    name: "tables-images.docx",
    mimeType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    buffer: fixture("office/tables-images.docx"),
  });
  await page.getByRole("button", { name: "Convert to PDF" }).click();
  const link = page.getByRole("link", { name: /^Download / });
  await expect(link).toBeVisible({ timeout: 90_000 });
  const out = await download(page, () => link.click());
  expect(out.data.subarray(0, 5).toString()).toBe("%PDF-");
  const expected = JSON.parse(fixture("office/expected.json").toString()) as { pages: Record<string, number> };
  const info = await inspectPdf(request, out.data);
  expect(info.page_count).toBe(expected.pages["tables-images.docx"]);
  expect(pageText(info).length).toBeGreaterThan(20);
});

test("a file that is not an office document is refused", async ({ page }) => {
  await page.goto("/convert");
  await page.getByLabel("Choose document file").setInputFiles({
    name: "fake.docx",
    mimeType: "application/octet-stream",
    buffer: Buffer.from("this is not a document"),
  });
  await expect(page.getByRole("alert")).toBeVisible();
});
