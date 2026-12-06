import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests (spec testing.e2e, DECISIONS D16/D40).
 *
 * Local run (`npm run e2e`): starts the API (uv), then `vite preview` of the web app and of
 * the Word add-in task pane, both proxying /api. Needs qpdf, LibreOffice and the fonts the
 * API tests need. In CI the docker job points the tests at the running containers instead:
 * E2E_WEB_URL=http://localhost:8080 E2E_ADDIN_URL=https://localhost:3443.
 */
const external = Boolean(process.env.E2E_WEB_URL);
const webURL = process.env.E2E_WEB_URL ?? "http://localhost:4173";
const addinURL = process.env.E2E_ADDIN_URL ?? "http://localhost:4174";
// The build sandbox has a Chromium that does not match this Playwright version.
const executablePath = process.env.E2E_CHROMIUM_PATH || undefined;

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./e2e-results",
  snapshotPathTemplate: "{testDir}/__snapshots__/{arg}{ext}",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  reporter: process.env.CI ? [["list"], ["html", { open: "never", outputFolder: "e2e-report" }]] : "list",
  expect: {
    toMatchSnapshot: { maxDiffPixelRatio: 0.01, threshold: 0.2 },
  },
  use: {
    baseURL: webURL,
    trace: "off",
    ignoreHTTPSErrors: true, // the add-in's local certificate is not trusted on the CI runner
    acceptDownloads: true,
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"], viewport: { width: 1400, height: 1000 }, launchOptions: { executablePath } },
    },
  ],
  metadata: { addinURL },
  webServer: external
    ? undefined
    : [
        {
          command: "uv run uvicorn pdfstudio.main:app --port 8000",
          cwd: "../api",
          url: "http://localhost:8000/api/v1/health",
          reuseExistingServer: true,
          timeout: 120_000,
        },
        {
          command: "npm run build && npx vite preview --port 4173 --strictPort",
          url: webURL,
          reuseExistingServer: true,
          timeout: 180_000,
        },
        {
          command: "npm run build && npx vite preview --port 4174 --strictPort",
          cwd: "../word-addin",
          url: `${addinURL}/taskpane.html`,
          reuseExistingServer: true,
          timeout: 180_000,
        },
      ],
});
