import { defineConfig } from "@playwright/test";

// Drives the end-to-end stack (make e2e): the dashboard on 8013, the fake
// Telegram on 8081. The scenarios share one database and run in order.
const SIGNED_IN = "test-results/.signed-in.json";

export default defineConfig({
  testDir: "e2e",
  workers: 1,
  timeout: 90_000,
  expect: { timeout: 30_000 },
  reporter: "list",
  use: { baseURL: process.env.E2E_URL ?? "http://127.0.0.1:8013" },
  // Signs in once, at the login page as a person does; the scenarios start from that browser's cookies.
  projects: [
    { name: "login", testMatch: "login.setup.ts" },
    { name: "scenarios", testMatch: "**/*.e2e.ts", dependencies: ["login"], use: { storageState: SIGNED_IN } },
  ],
});
