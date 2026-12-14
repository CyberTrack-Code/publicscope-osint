import { defineConfig } from "@playwright/test";
import { randomBytes } from "node:crypto";
import { existsSync } from "node:fs";
import path from "node:path";

// Playwright enables color for subprocesses. Avoid passing the contradictory inherited setting.
delete process.env.NO_COLOR;
const providerEnvironment = { OPENAI_API_KEY: "", OPENROUTER_API_KEY: "", TAVILY_API_KEY: "" };
const token = randomBytes(32).toString("hex");
const venvPython = process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";
const python = existsSync(venvPython) ? `"${path.resolve(venvPython)}"` : "python";
const replayRuntime = process.env.PUBLICSCOPE_E2E_RUNTIME ?? path.resolve(".runtime", `e2e-${token.slice(0, 12)}`);
process.env.PUBLICSCOPE_E2E_RUNTIME = replayRuntime;

export default defineConfig({
  testDir: "tests/e2e",
  fullyParallel: true,
  workers: 1,
  use: { baseURL: "http://127.0.0.1:4319", browserName: "chromium", trace: "retain-on-failure" },
  webServer: [
    {
      command: `${python} tests/e2e/replay_worker.py`,
      wait: { stderr: /Uvicorn running on http:\/\/127\.0\.0\.1:4320/ },
      env: {
        PUBLICSCOPE_WORKER_TOKEN: token,
        PUBLICSCOPE_RUNTIME: replayRuntime,
        ...providerEnvironment,
      },
    },
    {
      command: "npm run start", url: "http://127.0.0.1:4319/",
      env: { ...providerEnvironment, PUBLICSCOPE_WORKER_TOKEN: token, NEXT_TELEMETRY_DISABLED: "1" },
    },
  ],
});
