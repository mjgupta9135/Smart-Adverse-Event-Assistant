import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    port: 8000,
    allowedHosts: true,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8001",
        changeOrigin: true,
      },
      "/_firebase": {
        target: "https://identitytoolkit.googleapis.com",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/_firebase/, ""),
      },
    },
  },
});
