import { download, expect, inspectPdf, pageText, renderPng, test } from "./kit";

const MARKDOWN = `# Quarterly notes

Plain paragraph with **bold** and *italic* words.

- First point
- Second point

| Item | Count |
| ---- | ----- |
| Pens | 12    |

Ελληνικά, Кириллица, 中文
`;

test("create blank pages and download them", async ({ page, request }) => {
  await page.goto("/create");
  await page.getByLabel("Size", { exact: true }).selectOption("Letter");
  await page.getByLabel("Number of pages").fill("3");
  await page.getByRole("button", { name: "Create PDF" }).click();
  const out = await download(page, () => page.getByRole("link", { name: /^Download / }).click());
  expect(out.data.subarray(0, 5).toString()).toBe("%PDF-");
  const info = await inspectPdf(request, out.data);
  expect(info.page_count).toBe(3);
  expect(Math.round(info.pages[0].width)).toBe(612);
  expect(await renderPng(request, out.data, 1, 0.5)).toMatchSnapshot("create-blank-letter.png");
});

test("create from Markdown with tables and several scripts", async ({ page, request }) => {
  await page.goto("/create");
  await page.locator("label", { hasText: "Plain text, Markdown or simple HTML" }).click();
  await page.getByLabel("Text", { exact: true }).fill(MARKDOWN);
  await page.getByRole("button", { name: "Create PDF" }).click();
  const out = await download(page, () => page.getByRole("link", { name: /^Download / }).click());
  const text = pageText(await inspectPdf(request, out.data));
  for (const needle of ["Quarterly notes", "Second point", "Pens", "Ελληνικά", "Кириллица", "中文"]) {
    expect(text).toContain(needle);
  }
  expect(await renderPng(request, out.data, 1, 0.75)).toMatchSnapshot("create-markdown.png");
});
