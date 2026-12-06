/** Shared end-to-end helpers: a console guard, downloads, and server-side checks of output. */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test as base, expect, type APIRequestContext, type Download, type Page } from "@playwright/test";

export const FIXTURES = fileURLToPath(new URL("../../../tests/fixtures/", import.meta.url));
export const fixture = (path: string) => readFileSync(FIXTURES + path);

/**
 * Every page fails its test on a console error, an uncaught exception, a pdf.js warning
 * (spec: "no stderr warnings from pdf.js") or a Content-Security-Policy violation.
 */
export const test = base.extend<{ problems: string[] }>({
  problems: [
    async ({ page }, use) => {
    const problems: string[] = [];
    page.on("pageerror", (err) => problems.push(`pageerror: ${err.message}`));
    page.on("console", (msg) => {
      const text = msg.text();
      // An API refusal the UI is expected to show (for example "needs a password") is not a fault.
      if (/status of 4\d\d/.test(text) && msg.location().url.includes("/api/")) return;
      if (msg.type() === "error" || /^Warning:/.test(text) || /Content.Security.Policy/i.test(text)) {
        problems.push(`${msg.type()}: ${text}`);
      }
    });
    await use(problems);
    expect(problems, "browser console problems").toEqual([]);
    },
    { auto: true },
  ],
});
export { expect };

export async function bytesOf(download: Download): Promise<Buffer> {
  return readFileSync(await download.path());
}

export async function download(page: Page, action: () => Promise<unknown>): Promise<{ name: string; data: Buffer }> {
  const [dl] = await Promise.all([page.waitForEvent("download"), action()]);
  return { name: dl.suggestedFilename(), data: await bytesOf(dl) };
}

/** Render a page of a PDF with the API (PDFium) for screenshot comparison. */
export async function renderPng(request: APIRequestContext, pdf: Buffer, page = 1, scale = 1): Promise<Buffer> {
  const res = await request.post("/api/v1/pdf/edit/render", {
    multipart: {
      file: { name: "out.pdf", mimeType: "application/pdf", buffer: pdf },
      page: String(page),
      scale: String(scale),
    },
  });
  expect(res.status(), await res.text().catch(() => "")).toBe(200);
  return res.body();
}

export interface Inspection {
  page_count: number;
  pages: {
    width: number;
    height: number;
    rotation: number;
    text_runs: { text: string }[];
    other_objects: { type: string }[];
  }[];
  metadata: Record<string, string | null>;
}

export async function inspectPdf(request: APIRequestContext, pdf: Buffer): Promise<Inspection> {
  const res = await request.post("/api/v1/pdf/edit/inspect", {
    multipart: { file: { name: "out.pdf", mimeType: "application/pdf", buffer: pdf } },
  });
  expect(res.status()).toBe(200);
  return res.json();
}

export function pageText(info: Inspection): string {
  return info.pages.map((p) => p.text_runs.map((r) => r.text).join(" ")).join("\n");
}
