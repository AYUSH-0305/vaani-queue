import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

const api = process.env.VAANI_API ?? 'http://127.0.0.1:18000'

export default defineConfig({
  base: '/console/',
  plugins: [react()],
  server: {
    proxy: Object.fromEntries(['/jobs', '/system', '/mock'].map((path) => [path, api])),
  },
  test: { include: ['src/**/*.test.{ts,tsx}'] },
})
