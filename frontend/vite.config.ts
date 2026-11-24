import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const API = process.env.EAOS_API_URL ?? 'http://127.0.0.1:8000';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    host: '127.0.0.1', // dev server is not exposed to the network (see docs: Vite 5 dev-server advisories)
    proxy: {
      '/api': { target: API, ws: true, changeOrigin: true },
      '/health': { target: API, changeOrigin: true },
    },
  },
});
