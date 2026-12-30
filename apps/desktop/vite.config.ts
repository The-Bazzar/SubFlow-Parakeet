import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

// Modern Chromium / WebView2 renders .woff2 natively; drop legacy .woff fallbacks from @fontsource (~12 MB saved).
function stripLegacyWoffFallback(): Plugin {
  return {
    name: "strip-legacy-woff-fallback",
    enforce: "pre",
    transform(code, id) {
      if (!id.includes("@fontsource") || !id.endsWith(".css")) return null;
      const next = code.replace(/,\s*url\([^)]+\.woff\)\s*format\(['"]woff['"]\)/g, "");
      return next === code ? null : { code: next, map: null };
    },
  };
}

export default defineConfig({
  base: "./",
  plugins: [stripLegacyWoffFallback(), react(), tailwindcss()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  server: {
    host: "127.0.0.1",
    port: 5174,
    strictPort: true,
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    target: "chrome130",
    sourcemap: false,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes("node_modules")) return;
          if (id.includes("@codemirror") || id.includes("@lezer") || id.includes("/codemirror/")) {
            return "vendor-codemirror";
          }
          if (
            id.includes("react-markdown") ||
            id.includes("remark-") ||
            id.includes("micromark") ||
            id.includes("mdast") ||
            id.includes("hast") ||
            id.includes("unist") ||
            id.includes("unified")
          ) {
            return "vendor-markdown";
          }
          if (id.includes("framer-motion")) return "vendor-motion";
          if (id.includes("@radix-ui") || id.includes("cmdk") || id.includes("sonner")) {
            return "vendor-radix";
          }
          if (id.includes("lucide-react")) return "vendor-icons";
          if (id.includes("react-dom") || id.includes("/react/") || id.includes("scheduler") || id.includes("zustand")) {
            return "vendor-react";
          }
        },
      },
    },
  },
});
