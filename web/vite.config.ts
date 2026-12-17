import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Dev: Vite on :5173 proxies /api to the FastAPI viewer (same origin, so no CORS is needed).
// Build: web/dist, which `depgraph-viz` serves at /.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: { "/api": { target: "http://127.0.0.1:8765" } },
  },
  build: { outDir: "dist", sourcemap: false, chunkSizeWarningLimit: 1200 },
  test: { environment: "node", include: ["src/**/*.test.{ts,tsx}"] },
});
