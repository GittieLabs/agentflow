import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "../src/agentflow/server/static",
    emptyOutDir: true,
    assetsInlineLimit: 0, // The page's security policy refuses inlined files
    chunkSizeWarningLimit: 700,
    license: { fileName: "THIRD_PARTY_LICENSES.md" },
  },
  server: { proxy: { "/api": "http://127.0.0.1:8400" } },
});
