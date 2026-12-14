import { defineConfig } from "vite";

// Lovelace cards: a tiny loader that HA loads on every page, and the cards
// themselves, loaded by the loader when a card is shown.
export default defineConfig({
  build: {
    outDir: "../custom_components/hubbub/frontend",
    emptyOutDir: false,
    target: "es2022",
    sourcemap: false,
    lib: {
      entry: { "hubbub-cards-loader": "src/cards/loader.ts", "hubbub-cards": "src/cards/main.ts" },
      formats: ["es"],
      fileName: (_format, name) => `${name}.js`,
    },
  },
});
