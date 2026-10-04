import { defineConfig } from "@playwright/test";

// Smoke test against the safe demo backend (sample data, every credential blanked, scheduler
// off) and a Vite dev server proxying to it. Ports differ from the dev defaults so it can run
// alongside them.
const BACKEND_PORT = 8765;
const FRONTEND_PORT = 5199;

export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  workers: 1, // the tests share one demo database
  retries: 0,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: `http://localhost:${String(FRONTEND_PORT)}`,
    // An installed browser ("msedge", "chrome"), or Playwright's own Chromium when unset
    // (`pnpm exec playwright install chromium` once).
    channel: process.env.PLAYWRIGHT_CHANNEL,
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: `uv run --project ../backend python -m jobfinder.demo --db e2e/.data/e2e.db --reset --port ${String(BACKEND_PORT)}`,
      url: `http://127.0.0.1:${String(BACKEND_PORT)}/health`,
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: `pnpm exec vite --port ${String(FRONTEND_PORT)} --strictPort`,
      url: `http://localhost:${String(FRONTEND_PORT)}`,
      env: { BACKEND_URL: `http://127.0.0.1:${String(BACKEND_PORT)}` },
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
});
