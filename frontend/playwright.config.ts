import { defineConfig } from "@playwright/test";

// Smoke test for the browser flow. Start the backend first (see README), then run `npm run e2e`.
// The frontend dev server is started automatically if it isn't already running.
// To use an installed Chrome instead of Playwright's own browser, set PW_CHROME_PATH.
export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  retries: 0,
  reporter: "list",
  use: {
    baseURL: "http://localhost:3000",
    viewport: { width: 1440, height: 900 },
    launchOptions: process.env.PW_CHROME_PATH ? { executablePath: process.env.PW_CHROME_PATH } : {},
  },
  webServer: {
    command: "npm run dev",
    url: "http://localhost:3000",
    reuseExistingServer: true,
    timeout: 120_000,
  },
});
