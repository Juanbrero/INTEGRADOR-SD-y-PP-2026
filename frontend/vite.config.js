import { env } from 'node:process'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { buildStickerArtManifest } from './stickerArtManifest.js'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  define: {
    __STICKER_ART__: JSON.stringify(buildStickerArtManifest()),
  },
  server: {
    proxy: {
      // Captura todo lo que empiece con /proxy-api
      '/proxy-api': {
        target: env.STICKERCHAIN_API_URL || 'http://127.0.0.1:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/proxy-api/, '') // Le quita el /proxy-api antes de mandarlo al backend
      }
    }
  }
})
