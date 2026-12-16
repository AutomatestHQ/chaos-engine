#!/usr/bin/env node
"use strict";

const { spawnSync } = require("child_process");
const fs = require("fs");
const path = require("path");

const root = path.join(__dirname, "..");
const installPy = fs.realpathSync(path.join(root, "install.py"));
const bootstrapPy = fs.realpathSync(path.join(root, "bootstrap.py"));
// __dirname is installer/bin; sibling install.py and bootstrap.py live in installer/.
const commands = new Set([
  "install",
  "status",
  "doctor",
  "rollback",
  "uninstall",
  "repair",
  "addons",
  "init",
  "upgrade",
  "bundle",
  "cache",
  "explain",
  "verify",
  "restore-edits",
]);

const os = require("os");

function pythonOk(command, prefix) {
  const probe = spawnSync(
    command,
    [...prefix, "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 14) else 1)"],
    { encoding: "utf8" },
  );
  return probe.status === 0;
}

function managedPythons() {
  const found = [];
  const home = os.homedir(), env = process.env;
  const xdgS = (env.XDG_STATE_HOME || "").trim(), xdgD = (env.XDG_DATA_HOME || "").trim(), local = (env.LOCALAPPDATA || "").trim();
  const ptrs = [
    env.CHAOS_ENGINE_STATE_DIR ? path.join(env.CHAOS_ENGINE_STATE_DIR, "hook-python") : "",
    path.join(process.cwd(), ".chaos-engine-state", "hook-python"),
    path.join(xdgS || path.join(home, ".local", "state"), "chaos-engine", "hook-python"),
    path.join(home, ".local", "state", "chaos-engine", "hook-python"),
    local ? path.join(local, "chaos-engine", "state", "hook-python") : "",
    process.platform === "darwin" ? path.join(home, "Library", "Application Support", "chaos-engine", "state", "hook-python") : "",
  ].filter(Boolean);
  for (const p of ptrs) {
    try { const r = fs.readFileSync(p, "utf8").trim(); if (r && fs.existsSync(r)) found.push([r]); } catch (_) {}
  }
  const dirs = [path.join(xdgD || path.join(home, ".local", "share"), "chaos-engine", "bin"), ...(local ? [path.join(local, "chaos-engine", "bin")] : [])];
  for (const d of dirs) for (const exe of ["python3", "python", "python.exe"]) { const c = path.join(d, exe); if (fs.existsSync(c)) found.push([c]); }
  if (local) { const s = path.join(local, "chaos-engine", "python", "signed-3.14", "tools", "python.exe"); if (fs.existsSync(s)) found.push([s]); }
  return found;
}

function findPython() {
  for (const cand of managedPythons()) {
    if (pythonOk(cand[0], [])) return cand;
  }
  if (pythonOk("python3", [])) return ["python3"];
  if (pythonOk("python", [])) return ["python"];
  if (pythonOk("py", ["-3"])) return ["py", "-3"];
  return null;
}

const argv = process.argv.slice(2);
const envMigrate = ["1", "true", "yes"].includes(String(process.env.CHAOS_ENGINE_MIGRATE_TO_USER || "").trim().toLowerCase());
const isMigrate = argv.includes("--migrate-to-user") || (envMigrate && (argv.length === 0 || argv[0] === "install" || argv[0].startsWith("-")));
const useInstaller = !isMigrate && argv.length > 0 && commands.has(argv[0]);
const target = useInstaller ? installPy : bootstrapPy;
let args = argv.slice();
if (!useInstaller) {
  if (args.length > 0 && args[0] === "install") {
    args = args.slice(1);
  }
  if (isMigrate && !args.includes("--migrate-to-user")) {
    args.push("--migrate-to-user");
  }
  if (!args.includes("--repository") && !args.some((a) => a.startsWith("--repository="))) {
    args.push("--repository", "ShaftHQ/chaos-engine");
  }
  if (!args.includes("--project") && !args.some((a) => a.startsWith("--project="))) {
    args.push("--project", process.cwd());
  }
}
const python = findPython();
if (python === null) {
  console.error(
    "ChaosEngine requires Python 3.14 or newer. fix-next: install Python 3.14+ or rerun the ChaosEngine installer.",
  );
  process.exit(1);
}
const result = spawnSync(python[0], [...python.slice(1), target, ...args], {
  stdio: "inherit",
});
process.exit(result.status === null ? 1 : result.status);
