/// <reference types="vitest/config" />
import { defineConfig } from "vite";

// The task pane is a plain TypeScript page. In Docker, nginx serves the build over HTTPS
// on https://localhost:3443 and proxies /api to the PDF Studio API (same origin, no CORS).
// `vite preview` (used by the end-to-end tests) proxies /api the same way.
const apiTarget = process.env.PDFSTUDIO_API_URL ?? "http://localhost:8000";

export default defineConfig({
  preview: {
    port: 4174,
    proxy: { "/api": apiTarget },
  },
  build: {
    rollupOptions: { input: { taskpane: "taskpane.html" } },
  },
  test: {
    environment: "jsdom",
  },
});
