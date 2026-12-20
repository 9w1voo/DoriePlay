import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// 8790 is free of the OAuth ports (8888, 8890). licenses.md lists the licences of the bundled libraries.
export default defineConfig({
  base: './',
  plugins: [react()],
  build: { license: { fileName: 'licenses.md' }, rollupOptions: { input: ['index.html', 'privacy.html', 'mac.html', 'windows.html'] } },
  server: { host: '127.0.0.1', port: 8790, strictPort: true },
})
