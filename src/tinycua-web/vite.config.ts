/// <reference types="vitest/config" />
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// Backend for the dev server's /api proxy; override with TINYCUA_API_URL.
const apiUrl = process.env.TINYCUA_API_URL || 'http://127.0.0.1:48765'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy: { '/api': apiUrl } },
  test: { environment: 'jsdom', setupFiles: ['./src/test-setup.ts'] },
})
