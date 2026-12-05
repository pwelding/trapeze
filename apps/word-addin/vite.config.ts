/// <reference types="vitest/config" />
import { defineConfig } from "vite";

// The task pane is a plain TypeScript page. In Docker, nginx serves the build over HTTPS
// on https://localhost:3443 and proxies /api to the PDF Studio API (same origin, no CORS).
export default defineConfig({
  build: {
    rollupOptions: { input: { taskpane: "taskpane.html" } },
  },
  test: {
    environment: "jsdom",
  },
});
