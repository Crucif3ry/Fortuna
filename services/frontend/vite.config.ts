import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// En développement, /api et /auth sont redirigés vers les services lancés par docker compose (passerelle :8080)
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8080",
      "/auth": "http://localhost:8080",
    },
  },
});
