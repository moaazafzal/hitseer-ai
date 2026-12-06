import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// `vite build --mode static` makes the online version (Docs/CLOUD.md) in dist-static; dist stays the full app.
export default defineConfig(({ mode }) => ({
  plugins: [react(), tailwindcss()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8710" } },
  build: { outDir: mode === "static" ? "dist-static" : "dist", emptyOutDir: true, chunkSizeWarningLimit: 1500 },
}));
