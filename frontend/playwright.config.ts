import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  use: { baseURL: 'http://127.0.0.1:5174' },
  webServer: {
    command: 'npm run dev -- --port 5174 --bypass-lock',
    url: 'http://127.0.0.1:5174',
    reuseExistingServer: false,
  },
})
