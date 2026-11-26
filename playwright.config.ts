import { defineConfig, devices } from "@playwright/test";

// End-to-end tests against the mock provider only (never a real provider).
// Each test starts its own bridge (fresh state dir, free port) - see tests/e2e/fixtures.ts.
export default defineConfig({
  testDir: "tests/e2e",
  outputDir: "test-results/e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"], ["html", { outputFolder: "test-results/e2e-report", open: "never" }]],
  use: {
    ...devices["Desktop Chrome"],
    viewport: { width: 1360, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: [
    {
      command: "node integrations/mock-provider/server.mjs",
      url: "http://127.0.0.1:4500/",
      reuseExistingServer: !process.env.CI,
      env: { MOCK_PORT: "4500" },
    },
    {
      command: "npm run preview -w apps/web",
      url: "http://127.0.0.1:4173/",
      reuseExistingServer: !process.env.CI,
    },
  ],
});
