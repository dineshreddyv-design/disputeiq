import { defineConfig, devices } from "@playwright/test";

// Starts the API (reads the seeded SQLite DB) and the web app, unless they are already running
// (for example after .\scripts\up.ps1). Run .\scripts\seed.ps1 first; .\scripts\test.ps1 does.
const isWindows = process.platform === "win32";
// Relative to the repo root, which is the API server's working folder (cwd below).
const python = isWindows ? ".venv\\Scripts\\python.exe" : ".venv/bin/python";

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: "http://localhost:3000",
    trace: "retain-on-failure",
  },
  projects: [{ name: "mobile-chromium", use: { ...devices["Pixel 7"] } }],
  webServer: [
    {
      command: `${python} -m uvicorn services.api.main:app --port 8000`,
      cwd: "../..",
      url: "http://localhost:8000/health",
      reuseExistingServer: true,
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
