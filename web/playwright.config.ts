import { defineConfig, devices } from "@playwright/test";

const port = 3193;
const baseURL = `http://localhost:${port}`;

export default defineConfig({
  testDir: "./tests/e2e",
  use: { baseURL },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `npm run dev -- --port ${port}`,
    url: `${baseURL}/en`,
    env: { TOUCHLINE_DATA_DIR: "tests/fixtures/exports" },
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
