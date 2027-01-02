import { defineConfig } from "@playwright/test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const PORT = 8455;
// Read by the tests too, which change files in the project
process.env.E2E_FOLDER ??= mkdtempSync(join(tmpdir(), "agentflow-e2e-"));
// A second project, with long lists and a repository
process.env.E2E_LARGE ??= mkdtempSync(join(tmpdir(), "agentflow-e2e-large-"));
// A third, with domains
process.env.E2E_SHOP ??= mkdtempSync(join(tmpdir(), "agentflow-e2e-shop-"));
// A fourth, in which tests make domains themselves
process.env.E2E_EMPTY ??= mkdtempSync(join(tmpdir(), "agentflow-e2e-empty-"));
const serve = (port: number, options = "") => ({
  command: `${process.env.E2E_PYTHON ?? "../.venv/bin/python"} e2e/server.py --port ${port}${options}`,
  url: `http://127.0.0.1:${port}/`,
  env: { E2E_FOLDER: process.env.E2E_FOLDER!, E2E_LARGE: process.env.E2E_LARGE!, E2E_SHOP: process.env.E2E_SHOP!, E2E_EMPTY: process.env.E2E_EMPTY! },
});

export default defineConfig({
  testDir: "e2e",
  timeout: 20_000,
  fullyParallel: true,
  workers: 4,
  forbidOnly: Boolean(process.env.CI),
  use: { baseURL: `http://127.0.0.1:${PORT}`, channel: process.env.E2E_CHANNEL, trace: "retain-on-failure" },
  webServer: [serve(PORT), serve(PORT + 1, " --large"), serve(PORT + 2, " --shop"), serve(PORT + 3, " --empty")],
});
