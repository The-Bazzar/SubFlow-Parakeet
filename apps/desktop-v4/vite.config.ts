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
  },
});
