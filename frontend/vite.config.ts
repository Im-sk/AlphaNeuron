import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": {
        // Use IPv4 loopback so this matches `uvicorn --host 127.0.0.1` and avoids
        // localhost → ::1 mismatches when nothing listens on IPv6.
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
});
