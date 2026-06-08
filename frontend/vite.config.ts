import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// During dev, /api/* is proxied to the FastAPI backend with the /api prefix
// stripped, so axios (baseURL "/api") hits the backend's root routes
// (/auth/login, /me, ...) without CORS.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
});
