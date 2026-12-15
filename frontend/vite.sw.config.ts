import { resolve } from "node:path";
import { defineConfig } from "vite";

// The phone app's service worker: one classic script next to the app (built
// after it, into the same folder). Module service workers are not available
// in every browser Hubbub supports.
export default defineConfig({
  define: {
    __BUILD_ID__: JSON.stringify(Date.now().toString(36)),
  },
  build: {
    outDir: "../custom_components/hubbub/frontend/app",
    emptyOutDir: false,
    target: "es2022",
    sourcemap: false,
    copyPublicDir: false,
    lib: {
      entry: resolve(import.meta.dirname, "src/app/sw.ts"),
      formats: ["iife"],
      name: "hubbubServiceWorker",
      fileName: () => "sw.js",
    },
  },
});
