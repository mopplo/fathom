import { defineConfig } from "vite";
import preact from "@preact/preset-vite";

export default defineConfig({
  plugins: [preact()],
  root: "app",
  publicDir: "public",
  build: {
    outDir: "../dist",
    emptyOutDir: true,
  },
  server: {
    proxy: {
      "/api/": "http://127.0.0.1:8787",
      "/fills": "http://127.0.0.1:8787",
      "/telegram": "http://127.0.0.1:8787",
    },
  },
});
