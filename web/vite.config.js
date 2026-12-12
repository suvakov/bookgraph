import { defineConfig } from "vite";

// base "./" keeps every asset/data URL relative, so dist/ works on GitHub Pages or from any folder.
export default defineConfig({
  base: "./",
  build: { outDir: "dist", chunkSizeWarningLimit: 1200 },
});
