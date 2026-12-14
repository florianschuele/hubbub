import { defineConfig } from "vite";

// The HA panel: one ES module served by the integration from /hubbub_static/.
export default defineConfig({
  build: {
    outDir: "../custom_components/hubbub/frontend",
    emptyOutDir: false, // the app build lives in frontend/app next to it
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
    // calendar tests assume a device in Berlin (with daylight saving time)
    env: { TZ: "Europe/Berlin" },
  },
});
