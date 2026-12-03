import { defineConfig } from "vite";

// GitHub Pages liefert die Seite unter /<repo-name>/ aus.
// maplibre-gl: Worker wird in main.ts explizit als ES-Modul gebündelt (setWorkerUrl).
export default defineConfig(({ command, isPreview }) => ({
  base: command === "build" || isPreview ? "/TrainMaxxing/" : "/",
  optimizeDeps: { exclude: ["maplibre-gl"] },
  worker: { format: "es" },
}));
