import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The frontend calls /api/... and Vite passes it to the Python server,
// so there is no CORS problem while developing.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        // The Python server. Set VITE_API_TARGET if you run it on another port.
        target: process.env.VITE_API_TARGET || 'http://localhost:8000',
        changeOrigin: true,
      },
    },
    // To test the camera scanner on a real phone, start a tunnel
    // (for example: cloudflared tunnel --url http://localhost:5173)
    // and add the tunnel host here.
    allowedHosts: ['localhost', '127.0.0.1'],
  },
})
