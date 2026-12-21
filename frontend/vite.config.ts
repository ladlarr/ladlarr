import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The built UI is served by the Python app from backend/ladlarr/static.
export default defineConfig({
  plugins: [react()],
  build: { outDir: "../backend/ladlarr/static", emptyOutDir: true, assetsDir: "assets" },
  server: {
    proxy: { "/api": "http://127.0.0.1:5252", "/ping": "http://127.0.0.1:5252" },
  },
});
