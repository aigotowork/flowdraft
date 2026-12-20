import path from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "src"),
    },
  },
  build: {
    outDir: path.resolve(__dirname, "../src/flowdraft/static"),
    emptyOutDir: true,
    sourcemap: false,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes("node_modules")) return undefined;
          if (/node_modules\/(react|react-dom|scheduler)\//.test(id)) {
            return "vendor-react";
          }
          if (id.includes("node_modules/@radix-ui/") || id.includes("node_modules/@floating-ui/")) {
            return "vendor-radix";
          }
          if (id.includes("node_modules/lucide-react/")) {
            return "vendor-icons";
          }
          if (
            /node_modules\/(react-markdown|remark-|rehype-|micromark|mdast-|hast-|unist-|unified|vfile|property-information|comma-separated-tokens|space-separated-tokens|decode-named-character-reference|character-entities|ccount|markdown-table|longest-streak|zwitch|trim-lines|bail|trough|devlop|html-url-attributes|is-plain-obj|escape-string-regexp)/.test(
              id,
            )
          ) {
            return "vendor-markdown";
          }
          if (id.includes("node_modules/@xyflow/") || id.includes("node_modules/d3-")) {
            return "vendor-xyflow";
          }
          if (/node_modules\/(zustand|sonner|clsx|tailwind-merge)\//.test(id)) {
            return "vendor-ui-utils";
          }
          return undefined;
        },
      },
    },
  },
  server: {
    host: "0.0.0.0",
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8767",
      "/files": "http://127.0.0.1:8767",
    },
  },
});
