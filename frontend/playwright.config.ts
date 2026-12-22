import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: 'e2e',
  timeout: 180_000,
  workers: 1,
  reporter: 'list',
  use: { baseURL: process.env.VAANI_API ?? 'http://127.0.0.1:18000' },
})
