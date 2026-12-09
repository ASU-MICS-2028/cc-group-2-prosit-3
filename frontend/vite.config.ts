import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

// Host names the dev server answers to besides localhost and IP addresses, comma-separated
// (e.g. the AWS server's public DNS name). Vite refuses unknown host names by default.
const allowedHosts = (process.env.ALLOWED_HOSTS ?? '').split(',').map((h) => h.trim()).filter(Boolean)

// https://vite.dev/config/
export default defineConfig({
  plugins: [vue()],
  server: {
    // the live view imports ../shared/registry.json (the same sensor list the backend uses)
    fs: { allow: ['..'] },
    allowedHosts,
    // /api/... goes to the FastAPI backend (in docker-compose the service is called "api")
    proxy: { '/api': { target: process.env.API_TARGET ?? 'http://localhost:8000', changeOrigin: true } },
  },
  preview: {
    allowedHosts,
    proxy: { '/api': { target: process.env.API_TARGET ?? 'http://localhost:8000', changeOrigin: true } },
  },
})
