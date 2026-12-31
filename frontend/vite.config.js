import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // `npm run dev`: forward session API + WebSockets to the gateway (docker compose)
  server: {
    proxy: {
      '/api': { target: process.env.GATEWAY_URL || 'http://localhost:8080', ws: true, changeOrigin: true }
    }
  },
})
