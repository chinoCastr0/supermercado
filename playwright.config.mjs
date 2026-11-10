import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e", testMatch: "**/*.spec.mjs", fullyParallel: false, workers: 1,
  outputDir: "test-results/browser",
  timeout: 120000, expect: { timeout: 15000 }, retries: 0,
  reporter: [["list"], ["html", { open: "never" }]],
  use: { baseURL: "http://127.0.0.1:5199", trace: "retain-on-failure", screenshot: "only-on-failure" },
  webServer: [
    { command: "node e2e/start-api.mjs", url: "http://127.0.0.1:8019/health/live", reuseExistingServer: false, timeout: 90000 },
    { command: "npx vite --config e2e/vite.config.mjs", url: "http://127.0.0.1:5199", reuseExistingServer: false, timeout: 90000 },
  ],
});
