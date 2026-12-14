import { resolve } from "node:path";
import { defineConfig } from "vite";

// The phone app (PWA). The same build is deployed to hubbub.schuele-embedded.de and
// shipped inside the integration for /hubbub-app/, so all URLs are relative.
export default defineConfig({
  root: "app",
  base: "./",
  publicDir: "public",
  define: {
    __BUILD_ID__: JSON.stringify(Date.now().toString(36)),
  },
  build: {
    outDir: "../../custom_components/hubbub/frontend/app",
    emptyOutDir: true,
    target: "es2022",
    sourcemap: false,
    modulePreload: { polyfill: false },
    rollupOptions: {
      input: {
        index: resolve(import.meta.dirname, "app/index.html"),
        sw: resolve(import.meta.dirname, "src/app/sw.ts"),
      },
      output: {
        entryFileNames: (chunk) => (chunk.name === "sw" ? "sw.js" : "assets/[name]-[hash].js"),
      },
    },
  },
});
