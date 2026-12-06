import react from "@vitejs/plugin-react";
import { readFileSync } from "node:fs";
import { configDefaults, defineConfig } from "vitest/config";

/** The security headers from nginx.conf, so `vite preview` behaves like the container. */
function nginxHeaders(): Record<string, string> {
  const conf = readFileSync(new URL("./nginx.conf", import.meta.url), "utf8");
  const headers: Record<string, string> = {};
  for (const m of conf.matchAll(/^\s*add_header\s+(\S+)\s+"([^"]*)"\s+always;/gm)) {
    headers[m[1]] = m[2];
  }
  return headers;
}

// The dev server proxies /api to the backend so the browser sees a single origin.
const apiTarget = process.env.PDFSTUDIO_API_URL ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: { "/api": apiTarget },
  },
  preview: {
    port: 4173,
    proxy: { "/api": apiTarget },
    headers: nginxHeaders(),
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
    css: false,
    exclude: [...configDefaults.exclude, "e2e/**"],
  },
});
