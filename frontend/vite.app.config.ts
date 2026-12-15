import { resolve } from "node:path";
import { defineConfig, type Plugin } from "vite";

// Also served by Home Assistant itself (/hubbub-app/), where no response
// headers can be set: the policy goes into the page. It matches
// hosting/_headers, plus 'self' for an app that talks to its own Home
// Assistant (frame-ancestors only works as a header).
const CSP = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "connect-src 'self' https: http://localhost:* http://127.0.0.1:*",
  "manifest-src 'self'",
  "worker-src 'self'",
  "base-uri 'none'",
  "form-action 'none'",
  "object-src 'none'",
].join("; ");

const contentSecurityPolicy = (): Plugin => ({
  name: "hubbub-csp",
  apply: "build", // the dev server needs inline scripts and websockets
  transformIndexHtml: () => [
    { tag: "meta", attrs: { "http-equiv": "Content-Security-Policy", content: CSP }, injectTo: "head-prepend" },
  ],
});

// The phone app (PWA). The same build is deployed to hubbub.schuele-embedded.de and
// shipped inside the integration for /hubbub-app/, so all URLs are relative.
export default defineConfig({
  root: "app",
  base: "./",
  publicDir: "public",
  plugins: [contentSecurityPolicy()],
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
      },
      output: {
        entryFileNames: "assets/[name]-[hash].js",
      },
    },
  },
});
