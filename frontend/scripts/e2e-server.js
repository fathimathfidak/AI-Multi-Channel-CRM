const { spawn, spawnSync } = require("node:child_process");
const path = require("node:path");

const frontendDirectory = path.resolve(__dirname, "..");
const nextCli = path.join(
  frontendDirectory,
  "node_modules",
  "next",
  "dist",
  "bin",
  "next",
);
const env = {
  ...process.env,
  NEXT_PUBLIC_API_URL: "http://127.0.0.1:8001",
  NEXT_TELEMETRY_DISABLED: "1",
  WHATSAPP_INITIAL_AUTO_REPLY_ENABLED: "false",
  WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED: "false",
};
const port = process.env.E2E_PORT ?? "3187";

const build = spawnSync(process.execPath, [nextCli, "build"], {
  cwd: frontendDirectory,
  env,
  stdio: "inherit",
});

if (build.error) throw build.error;
if (build.status !== 0) process.exit(build.status ?? 1);

const server = spawn(
  process.execPath,
  [nextCli, "start", "-H", "127.0.0.1", "-p", port],
  { cwd: frontendDirectory, env, stdio: "inherit" },
);

server.on("error", (error) => {
  console.error("Could not start the local Playwright frontend server.", error);
  process.exitCode = 1;
});
server.on("exit", (code) => {
  process.exitCode = code ?? 1;
});

for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => {
    if (!server.killed) server.kill(signal);
  });
}
