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

function userDataDir() {
  const env = process.env;
  if ((env.CHAOS_ENGINE_USER_DIR || "").trim()) {
    return env.CHAOS_ENGINE_USER_DIR.trim();
  }
  const home = (env.CHAOS_ENGINE_USER_HOME || "").trim() || os.homedir();
  if (process.platform === "win32") {
    const base = (env.LOCALAPPDATA || "").trim() || path.join(home, "AppData", "Local");
    return path.join(base, "chaos-engine");
  }
  if (process.platform === "darwin") {
    return path.join(home, "Library", "Application Support", "chaos-engine");
  }
  const xdg = (env.XDG_DATA_HOME || "").trim() || path.join(home, ".local", "share");
  return path.join(xdg, "chaos-engine");
}

function projectFromToolArgs(toolArgs) {
  for (let i = 0; i < toolArgs.length; i += 1) {
    const a = toolArgs[i];
    if (a === "--project" && i + 1 < toolArgs.length && toolArgs[i + 1].trim()) {
      return path.resolve(toolArgs[i + 1]);
    }
    if (a.startsWith("--project=") && a.slice("--project=".length).trim()) {
      return path.resolve(a.slice("--project=".length));
    }
  }
  const envProj = (process.env.CHAOS_ENGINE_PROJECT_DIR || "").trim();
  if (envProj && fs.existsSync(envProj)) return path.resolve(envProj);
  return process.cwd();
}

function resolveToolPy(startDir) {
  let cur = path.resolve(startDir);
  while (true) {
    const overlayTool = path.join(cur, ".chaos-engine", "tool.py");
    if (fs.existsSync(overlayTool)) return overlayTool;
    const parent = path.dirname(cur);
    if (parent === cur) break;
    cur = parent;
  }
  cur = path.resolve(startDir);
  while (true) {
    const srcTool = path.join(cur, "harness", "tool.py");
    if (fs.existsSync(srcTool)) return srcTool;
    const parent = path.dirname(cur);
    if (parent === cur) break;
    cur = parent;
  }
  const gitCommon = spawnSync("git", ["-C", startDir, "rev-parse", "--git-common-dir"], { encoding: "utf8" });
  if (gitCommon.status === 0 && (gitCommon.stdout || "").trim()) {
    const commonRaw = gitCommon.stdout.trim();
    const commonDir = path.isAbsolute(commonRaw) ? commonRaw : path.resolve(startDir, commonRaw);
    const mainRoot = path.dirname(commonDir);
    for (const rel of [[".chaos-engine", "tool.py"], ["harness", "tool.py"]]) {
      const cand = path.join(mainRoot, ...rel);
      if (fs.existsSync(cand)) return cand;
    }
  }
  const envTool = (process.env.CHAOS_ENGINE_TOOL_PY || "").trim();
  if (envTool && fs.existsSync(envTool)) return envTool;
  const envPayload = (process.env.CHAOS_ENGINE_USER_PAYLOAD || "").trim();
  if (envPayload) {
    const p = path.join(envPayload, "tool.py");
    if (fs.existsSync(p)) return p;
  }
  const udata = userDataDir();
  const currentTool = path.join(udata, "current", "tool.py");
  if (fs.existsSync(currentTool)) return currentTool;
  const receiptPath = path.join(udata, "user-receipt.json");
  if (fs.existsSync(receiptPath)) {
    try {
      const receipt = JSON.parse(fs.readFileSync(receiptPath, "utf8"));
      const commit = String((receipt && receipt.commit) || "").trim();
      if (commit) {
        const p = path.join(udata, "payload", commit, "tool.py");
        if (fs.existsSync(p)) return p;
      }
    } catch (_) {}
  }
  const repoTool = path.join(root, "..", "harness", "tool.py");
  if (fs.existsSync(repoTool)) return repoTool;
  return null;
}

const argv = process.argv.slice(2);
if (argv[0] === "tool") {
  const toolArgs = argv.slice(1);
  const toolPy = resolveToolPy(projectFromToolArgs(toolArgs));
  if (toolPy === null) {
    console.error("ChaosEngine tool.py not found in .chaos-engine/, git main root, or active user payload. fix-next: run chaos-engine install.");
    process.exit(1);
  }
  const py = findPython();
  if (py === null) {
    console.error("ChaosEngine requires Python 3.14 or newer. fix-next: install Python 3.14+ or rerun the ChaosEngine installer.");
    process.exit(1);
  }
  const res = spawnSync(py[0], [...py.slice(1), toolPy, ...toolArgs], { stdio: "inherit" });
  process.exit(res.status === null ? 1 : res.status);
}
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
    args.push("--repository", "AutomatestHQ/chaos-engine");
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
