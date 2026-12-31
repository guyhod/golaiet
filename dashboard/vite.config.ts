import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The build is served from its own nginx container (see Dockerfile), which
// proxies /api to Django. In dev, Vite serves the app on 5174 and proxies /api
// and the admin site, which holds the login, to the Django dev server on 8003.
// changeOrigin off: Django compares the address in the browser with the one it is asked under, and refuses a login otherwise.
const DJANGO = { target: "http://127.0.0.1:8003", changeOrigin: false };

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5174,
    proxy: { "/api": DJANGO, "/admin": DJANGO, "/static": DJANGO },
  },
});
