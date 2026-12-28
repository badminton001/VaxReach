import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end smoke tests.
 *
 * - `replay` (no backend, no key; suitable for CI): the browser's calls to /api/... are
 *   answered from recorded responses in e2e/fixtures, including a recorded SSE stream
 *   of a real P-003 run. Run with `npm run test:e2e`.
 * - `live` (manual; needs the backend running with real keys): the same flow against
 *   the real backend. Run with `E2E_LIVE=1 npm run test:e2e:live`.
 *
 * Both start the production build on port 3100 (`next build` first). Set PW_CHANNEL to
 * use an installed browser instead of Playwright's own (e.g. PW_CHANNEL=msedge on
 * Windows, so no browser download is needed); in CI run `npx playwright install chromium`.
 */
const channel = process.env.PW_CHANNEL || undefined;
const port = Number(process.env.E2E_PORT || 3100);

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: `http://localhost:${port}`,
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "replay",
      testMatch: /(replay|sse)\.spec\.ts/,
      // The P-003 flow clicks every citation and takes about 20 s on a quiet machine, so the
      // 30 s default is too tight for a busy one.
      timeout: 60_000,
      use: { ...devices["Desktop Chrome"], channel },
    },
    {
      name: "live",
      testMatch: /live\.spec\.ts/,
      timeout: 240_000,
      use: { ...devices["Desktop Chrome"], channel },
    },
  ],
  webServer: {
    command: "npm run start",
    url: `http://localhost:${port}/model`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
    env: {
      PORT: String(port),
      HOSTNAME: "127.0.0.1",
      BACKEND_URL: process.env.E2E_BACKEND_URL || "http://127.0.0.1:8000",
      NEXT_TELEMETRY_DISABLED: "1",
    },
  },
});
