import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const backend = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "/auth": backend,
      "/tickets": backend,
      "/tutors": backend,
      "/intern": backend,
      "/interns": backend,
      "/users": backend,
      "/notifications": backend,
      "/reports": backend,
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
