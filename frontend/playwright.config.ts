import { defineConfig, devices } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

/**
 * Browser end-to-end tests: real React app + real FastAPI backend + real
 * PostgreSQL + Firebase Auth emulator. Gmail and Gemini are faked inside the
 * E2E backend (backend/tests/e2e_server.py), so no credits are used and no
 * email is sent.
 *
 * Requires a disposable PostgreSQL database whose name ends in "_e2e"
 * (E2E_DATABASE_URL). See README "Testing".
 */
const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const backendDir = path.join(repoRoot, "backend");
const python =
  process.env.E2E_PYTHON ||
  (process.platform === "win32"
    ? path.join(backendDir, ".venv", "Scripts", "python.exe")
    : path.join(backendDir, ".venv", "bin", "python"));

const FRONTEND = "http://127.0.0.1:5174";
const BACKEND = "http://127.0.0.1:8001";
const EMULATOR = "127.0.0.1:9099";
const PROJECT = "demo-talentorbit";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 120_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? [["github"], ["html", { open: "never" }]] : [["list"]],
  use: {
    baseURL: FRONTEND,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `npx firebase emulators:start --only auth --project ${PROJECT} --config ../firebase.json`,
      url: `http://${EMULATOR}/`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    {
      command: `"${python}" -m tests.e2e_server --port 8001`,
      cwd: backendDir,
      url: `${BACKEND}/health`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        DATABASE_URL:
          process.env.E2E_DATABASE_URL ||
          "postgresql+psycopg://e2e:e2e@127.0.0.1:55434/talentorbit_e2e",
        FIREBASE_AUTH_EMULATOR_HOST: EMULATOR,
        FIREBASE_PROJECT_ID: PROJECT,
        FRONTEND_URL: FRONTEND,
        // Override anything a developer's root .env might provide.
        GEMINI_API_KEY: "e2e-fake-key",
        GOOGLE_CLIENT_ID: "e2e-client",
        GOOGLE_CLIENT_SECRET: "e2e-secret",
        GOOGLE_TOKEN_ENCRYPTION_KEY: "",
        OAUTH_STATE_SECRET: "e2e-state-secret",
        PUBLIC_RATE_LIMIT_PER_MINUTE: "1000",
      },
    },
    {
      command: "npx vite --host 127.0.0.1 --port 5174 --strictPort",
      url: FRONTEND,
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        VITE_API_BASE_URL: BACKEND,
        VITE_FIREBASE_API_KEY: "demo-api-key",
        VITE_FIREBASE_AUTH_DOMAIN: `${PROJECT}.firebaseapp.com`,
        VITE_FIREBASE_PROJECT_ID: PROJECT,
        VITE_FIREBASE_APP_ID: "demo-app-id",
        VITE_FIREBASE_AUTH_EMULATOR_HOST: EMULATOR,
      },
    },
  ],
});
