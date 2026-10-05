/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development Vite serves the UI and proxies API calls to the FastAPI dev server
// (`just serve`). In production the backend serves the built `dist/` itself.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // SSE (/api/events, /api/runs/:id/events) passes through the same proxy; no buffering is applied.
      "/api": { target: "http://localhost:1234", changeOrigin: false },
      "/alive": "http://localhost:1234",
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
    globals: true,
  },
});
