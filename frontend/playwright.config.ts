import { defineConfig } from "@playwright/test";

const port = 3187;
const baseURL = `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: "list",
  use: {
    baseURL,
    browserName: "chromium",
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium-desktop",
      use: {
        viewport: { width: 1440, height: 900 },
      },
    },
    {
      name: "chromium-mobile",
      use: {
        viewport: { width: 390, height: 844 },
        isMobile: true,
        hasTouch: true,
      },
    },
  ],
  webServer: {
    command: "node scripts/e2e-server.js",
    url: baseURL,
    reuseExistingServer: false,
    timeout: 600_000,
    env: {
      NEXT_PUBLIC_API_URL: "http://127.0.0.1:8001",
      NEXT_TELEMETRY_DISABLED: "1",
      WHATSAPP_INITIAL_AUTO_REPLY_ENABLED: "false",
      WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED: "false",
      E2E_PORT: String(port),
    },
  },
});
