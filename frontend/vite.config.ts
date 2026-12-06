import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [vue()],
  // the live view imports ../shared/registry.json (the same sensor list the backend uses)
  server: { fs: { allow: ['..'] } },
})
