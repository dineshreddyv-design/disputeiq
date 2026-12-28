import { defineConfig, devices } from "@playwright/test";

// Starts a test-only API on port 8001 with a fresh throwaway database (data/e2e.db, see
// tests/e2e_server.py), and the web app unless it is already running (e.g. after .\scripts\up.ps1).
// The tests send the web app's API calls to port 8001 (e2e/fixtures.ts), so filing disputes in a
// test never changes the demo database.
const isWindows = process.platform === "win32";
// Relative to the repo root, which is the API server's working folder (cwd below).
const python = isWindows ? ".venv\\Scripts\\python.exe" : ".venv/bin/python";

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  // The dev server builds each page the first time it is opened, which can take several seconds.
  expect: { timeout: 15_000 },
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: "http://localhost:3000",
    trace: "retain-on-failure",
  },
  projects: [{ name: "mobile-chromium", use: { ...devices["Pixel 7"] } }],
  webServer: [
    {
      command: `${python} -m tests.e2e_server`,
      cwd: "../..",
      url: "http://127.0.0.1:8001/health",
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: "npm run dev",
      url: "http://localhost:3000/app/transactions",
      reuseExistingServer: true,
      timeout: 180_000,
    },
  ],
});
