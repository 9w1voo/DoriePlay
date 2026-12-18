import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// base './' so the built page works from any folder of GitHub Pages; 8790 is free of the OAuth ports (8888, 8890).
export default defineConfig({
  base: './',
  plugins: [react()],
  server: { host: '127.0.0.1', port: 8790, strictPort: true },
})
