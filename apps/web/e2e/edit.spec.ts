import { download, expect, fixture, inspectPdf, pageText, renderPng, test } from "./kit";
import type { Page } from "@playwright/test";

async function openSimple(page: Page) {
  await page.goto("/edit");
  await page.getByLabel("Choose PDF file").setInputFiles({
    name: "simple.pdf",
    mimeType: "application/pdf",
    buffer: fixture("pdf/simple.pdf"),
  });
  await expect(page.getByText("Page 1 of 1")).toBeVisible();
  await expect(page.getByRole("button", { name: "Text: Hello PDF Studio" })).toBeVisible();
}

test("edit text, add text, rotate, undo and redo, then download", async ({ page, request }) => {
  await openSimple(page);

  await page.getByRole("button", { name: "Text: Hello PDF Studio" }).click();
  await page.getByLabel("Replace with").fill("Hello edited world");
  await page.getByRole("button", { name: "Replace", exact: true }).click();
  await expect(page.getByRole("button", { name: "Text: Hello edited world" })).toBeVisible();

  await page.getByRole("radio", { name: "Text" }).check();
  await page.getByText("Place at exact position").click();
  await page.getByLabel("Text to add").fill("Approved");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("button", { name: /^Undo / })).toBeEnabled();

  const pages = page.getByRole("listbox", { name: "Pages" });
  await pages.getByRole("option").first().click();
  await page.getByRole("button", { name: "Rotate selected pages right" }).click();
  await expect(page.getByRole("button", { name: /^Undo Rotate/ })).toBeVisible();

  // Undo the rotation, then redo it.
  await page.keyboard.press("Control+z");
  await expect(page.getByRole("button", { name: /^Redo Rotate/ })).toBeVisible();
  await page.keyboard.press("Control+Shift+z");
  await expect(page.getByRole("button", { name: /^Undo Rotate/ })).toBeVisible();

  const out = await download(page, () => page.getByRole("button", { name: "Download", exact: true }).click());
  expect(out.name).toMatch(/\.pdf$/);
  const info = await inspectPdf(request, out.data);
  expect(info.pages[0].rotation).toBe(90);
  const text = pageText(info);
  expect(text).toContain("Hello edited world");
  expect(text).not.toContain("Hello PDF Studio");
  // Added text is drawn as a stamped form object, not an editable text run.
  expect(info.pages[0].other_objects.some((o) => o.type === "form")).toBe(true);
  expect(await renderPng(request, out.data, 1, 0.75)).toMatchSnapshot("edit-result.png");
});

test("encrypted PDF asks for its password", async ({ page }) => {
  await page.goto("/edit");
  await page.getByLabel("Choose PDF file").setInputFiles({
    name: "encrypted.pdf",
    mimeType: "application/pdf",
    buffer: fixture("pdf/encrypted.pdf"),
  });
  const form = page.getByRole("form", { name: "Unlock document" });
  await form.getByLabel(/password/i).first().fill("fixture-password");
  await form.getByRole("button", { name: "Open" }).click();
  await expect(page.getByText("Page 1 of 1")).toBeVisible();
  await expect(page.getByRole("button", { name: "Text: Hello PDF Studio" })).toBeVisible();
});

test("drawing a box with the mouse adds it to the page", async ({ page, request }) => {
  await openSimple(page);
  await page.getByRole("radio", { name: "Box" }).check();
  // The page stage has the page's on-screen size; draw a box from 40%/30% to 70%/45% of it.
  const overlay = page.locator(".page-overlay");
  await overlay.scrollIntoViewIfNeeded();
  const stage = (await overlay.boundingBox())!;
  const at = (fx: number, fy: number) => [stage.x + stage.width * fx, stage.y + stage.height * fy] as const;
  await page.mouse.move(...at(0.4, 0.3));
  await page.mouse.down();
  await page.mouse.move(...at(0.7, 0.45), { steps: 5 });
  await page.mouse.up();
  await expect(page.getByRole("button", { name: /^Undo / })).toBeEnabled();
  await expect(page.getByRole("button", { name: /^Undo / })).toHaveAccessibleName("Undo Add rectangle");
  const out = await download(page, () => page.getByRole("button", { name: "Download", exact: true }).click());
  expect(await renderPng(request, out.data, 1, 0.75)).toMatchSnapshot("edit-box.png");
});
