import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import tailwind from "@tailwindcss/vite";
export default defineConfig({
  resolve: {
    alias: {
      "monaco-editor/esm": fileURLToPath(
        new URL("./node_modules/monaco-editor/esm", import.meta.url),
      ),
    },
  },
  plugins: [tailwind()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: { "/api/": process.env.API_URL || "http://127.0.0.1:8000" },
  },
});
