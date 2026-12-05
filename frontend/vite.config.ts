import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [vue()],
  server: {
    // the live view imports ../shared/registry.json (the same sensor list the backend uses)
    fs: { allow: ['..'] },
    // /api/... goes to the FastAPI backend (in docker-compose the service is called "api")
    proxy: { '/api': { target: process.env.API_TARGET ?? 'http://localhost:8000', changeOrigin: true } },
  },
  preview: {
    proxy: { '/api': { target: process.env.API_TARGET ?? 'http://localhost:8000', changeOrigin: true } },
  },
})
