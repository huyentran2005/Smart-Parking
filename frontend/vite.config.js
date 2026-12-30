import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'PARKING_')
  const target = env.PARKING_API_TARGET || 'http://127.0.0.1:8080'
  const proxy = { '/api/v1/live': { target, ws: true }, '/api': target, '/healthz': target }

  return {
    plugins: [react()],
    server: { host: '127.0.0.1', port: 5174, strictPort: true, proxy },
    preview: { host: '127.0.0.1', port: 4174, strictPort: true, proxy },
  }
})
