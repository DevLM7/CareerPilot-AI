import { defineConfig, devices } from '@playwright/test';

const port = Number(process.env.CAREERPILOT_FRONTEND_TEST_PORT ?? 5176);
export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  use: {
    ...devices['Desktop Chrome'],
    baseURL: `http://127.0.0.1:${port}`,
    launchOptions: process.env.CAREERPILOT_TEST_BROWSER ? { executablePath: process.env.CAREERPILOT_TEST_BROWSER } : {},
  },
  webServer: {
    command: `node node_modules/vite/bin/vite.js --port ${port}`,
    url: `http://127.0.0.1:${port}`,
    reuseExistingServer: !process.env.CI,
    timeout: 30000,
  },
});
