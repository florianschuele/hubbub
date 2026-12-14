import { defineConfig } from "vite";

// The HA panel is one ES module served by the integration from /hubbub_static/.
export default defineConfig({
  build: {
    outDir: "../custom_components/hubbub/frontend",
    emptyOutDir: true,
    target: "es2022",
    sourcemap: false,
    lib: {
      entry: "src/panel/main.ts",
      formats: ["es"],
      fileName: () => "hubbub-panel.js",
    },
  },
  test: {
    include: ["test/**/*.test.ts"],
  },
});
