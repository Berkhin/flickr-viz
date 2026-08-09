import path from 'node:path'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Tailwind v4 is wired as a Vite plugin rather than through PostCSS: per the
// official "Using Vite" install guide there is no tailwind.config.js and no
// autoprefixer step — configuration is CSS-first, in src/styles/tailwind.css.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
    },
  },
  server: {
    // Pinned because the API whitelists exactly localhost:5173 and
    // 127.0.0.1:5173 (backend/app/core/config.py). Silently falling back to
    // 5174 when the port is taken would surface as an opaque CORS failure.
    port: 5173,
    strictPort: true,
  },
})
