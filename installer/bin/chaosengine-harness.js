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
  "heal",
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

function walkPythonExe(rootDir, exeNames, add, maxDepth = 8) {
  const visited = new Set();
  const matches = new Map(exeNames.map((name) => [name, []]));
  function walk(dir, depth) {
    if (depth > maxDepth) return;
    let real;
    try {
      const lst = fs.lstatSync(dir);
      if (depth > 0 && lst.isSymbolicLink()) return;
      if (depth === 0 ? !fs.statSync(dir).isDirectory() : !lst.isDirectory()) return;
      real = fs.realpathSync(dir);
    } catch (_) {
      return;
    }
    if (visited.has(real)) return;
    visited.add(real);
    let entries;
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch (_) {
      return;
    }
    entries.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
    for (const ent of entries) {
      const full = path.join(dir, ent.name);
      let isDir = ent.isDirectory();
      let isFile = ent.isFile();
      let isSym = ent.isSymbolicLink();
      if (!isDir && !isFile && !isSym) {
        try {
          const lst = fs.lstatSync(full);
          isDir = lst.isDirectory();
          isFile = lst.isFile();
          isSym = lst.isSymbolicLink();
        } catch (_) {
          continue;
        }
      }
      if (isDir && !isSym) {
        walk(full, depth + 1);
      } else if ((isFile || isSym) && matches.has(ent.name)) {
        matches.get(ent.name).push(full);
      }
    }
  }
  walk(rootDir, 0);
  for (const exe of exeNames) {
    for (const hit of matches.get(exe).sort()) add(hit);
  }
}

function expandHome(raw) {
  const val = (raw || "").trim();
  if (!val) return "";
  if (val === "~") return os.homedir();
  if (val.startsWith("~/") || (process.platform === "win32" && val.startsWith("~\\"))) {
    return path.join(os.homedir(), val.slice(2));
  }
  return val;
}

function isFileSafe(p) {
  try {
    return fs.statSync(p).isFile();
  } catch (_) {
    return false;
  }
}

function isDirSafe(p) {
  try {
    return fs.statSync(p).isDirectory();
  } catch (_) {
    return false;
  }
}

function isValidCommitName(commit) {
  return /^[A-Za-z0-9._-]+$/.test(commit) && commit !== "." && commit !== ".." && !commit.endsWith(".");
}

function isContainedRegularFile(cand, realBase) {
  try {
    const lst = fs.lstatSync(cand);
    if (lst.isSymbolicLink() || !lst.isFile()) return false;
    const prefix = realBase.endsWith(path.sep) ? realBase : realBase + path.sep;
    const realCand = fs.realpathSync(cand);
    const normCand = process.platform === "win32" ? realCand.toLowerCase() : realCand;
    const normPref = process.platform === "win32" ? prefix.toLowerCase() : prefix;
    return normCand.startsWith(normPref) && fs.statSync(cand).isFile();
  } catch (_) {
    return false;
  }
}

function managedPythons() {
  const found = [];
  const seen = new Set();
  const add = (cand) => {
    if (!cand || seen.has(cand)) return;
    if (isFileSafe(cand)) {
      seen.add(cand);
      found.push([cand]);
    }
  };
  const env = process.env;
  const home = expandHome(env.CHAOS_ENGINE_USER_HOME) || os.homedir();
  const xdgS = (env.XDG_STATE_HOME || "").trim(), xdgD = (env.XDG_DATA_HOME || "").trim(), local = (env.LOCALAPPDATA || "").trim();
  const ptrs = [
    path.join(process.cwd(), ".chaos-engine-state", "hook-python"),
    path.join(xdgS || path.join(home, ".local", "state"), "chaos-engine", "hook-python"),
    path.join(home, ".local", "state", "chaos-engine", "hook-python"),
    env.CHAOS_ENGINE_STATE_DIR ? path.join(env.CHAOS_ENGINE_STATE_DIR, "hook-python") : "",
    local ? path.join(local, "chaos-engine", "state", "hook-python") : "",
    process.platform === "darwin" ? path.join(home, "Library", "Application Support", "chaos-engine", "state", "hook-python") : "",
  ].filter(Boolean);
  for (const p of ptrs) {
    try {
      const lst = fs.lstatSync(p);
      if (!lst.isSymbolicLink() && lst.isFile()) {
        add(fs.readFileSync(p, "utf8").trim());
      }
    } catch (_) {}
  }
  const sh = xdgD || path.join(home, ".local", "share");
  const bdirs = [path.join(sh, "chaos-engine", "bin")];
  const roots = [path.join(sh, "chaos-engine", "python")];
  const uvPy = (env.UV_PYTHON_INSTALL_DIR || "").trim();
  if (uvPy) roots.unshift(uvPy);
  if (local) {
    bdirs.push(path.join(local, "chaos-engine", "bin"), path.join(local, "ce", "bin"));
    roots.push(path.join(local, "chaos-engine", "python"), path.join(local, "ce", "py"));
  }
  for (const d of bdirs) {
    for (const exe of ["python3", "python", "python.exe"]) add(path.join(d, exe));
  }
  for (const rt of roots) {
    walkPythonExe(rt, ["python.exe", "python3", "python"], add);
  }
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
  const home = expandHome(env.CHAOS_ENGINE_USER_HOME) || os.homedir();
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
  if (envProj && isDirSafe(envProj)) return path.resolve(envProj);
  return process.cwd();
}

function resolveToolPy(startDir) {
  let cur = path.resolve(startDir);
  while (true) {
    const overlayTool = path.join(cur, ".chaos-engine", "tool.py");
    if (isFileSafe(overlayTool)) return overlayTool;
    const parent = path.dirname(cur);
    if (parent === cur) break;
    cur = parent;
  }
  cur = path.resolve(startDir);
  while (true) {
    const srcTool = path.join(cur, "harness", "tool.py");
    if (isFileSafe(srcTool)) return srcTool;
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
      if (isFileSafe(cand)) return cand;
    }
  }
  const envTool = (process.env.CHAOS_ENGINE_TOOL_PY || "").trim();
  if (envTool && isFileSafe(envTool)) return envTool;
  const envPayload = (process.env.CHAOS_ENGINE_USER_PAYLOAD || "").trim();
  if (envPayload) {
    const p = path.join(envPayload, "tool.py");
    if (isFileSafe(p)) return p;
  }
  const udata = userDataDir();
  const currentTool = path.join(udata, "current", "tool.py");
  if (isFileSafe(currentTool)) return currentTool;
  const payloadDir = path.join(udata, "payload");
  const receiptPath = path.join(udata, "user-receipt.json");
  if (isFileSafe(receiptPath)) {
    try {
      const receipt = JSON.parse(fs.readFileSync(receiptPath, "utf8"));
      const rawCommit = receipt && typeof receipt === "object" && !Array.isArray(receipt) ? receipt.commit : null;
      if (typeof rawCommit === "string") {
        const commit = rawCommit.trim();
        if (isValidCommitName(commit)) {
          const realBase = fs.realpathSync(payloadDir);
          const commitDir = path.join(payloadDir, commit);
          const lst = fs.lstatSync(commitDir);
          if (!lst.isSymbolicLink() && lst.isDirectory()) {
            const p = path.join(commitDir, "tool.py");
            if (isContainedRegularFile(p, realBase)) return p;
          }
        }
      }
    } catch (_) {}
  }
  if (isDirSafe(payloadDir)) {
    const ranked = [];
    try {
      const realBase = fs.realpathSync(payloadDir);
      for (const ent of fs.readdirSync(payloadDir, { withFileTypes: true })) {
        if (ent.isSymbolicLink()) continue;
        const dir = path.join(payloadDir, ent.name);
        const toolPath = path.join(dir, "tool.py");
        try {
          const lst = fs.lstatSync(dir);
          if (lst.isSymbolicLink() || !lst.isDirectory()) continue;
          if (isContainedRegularFile(toolPath, realBase)) {
            ranked.push([lst.mtimeMs, toolPath]);
          }
        } catch (_) {}
      }
    } catch (_) {}
    if (ranked.length > 0) {
      ranked.sort((a, b) => b[0] - a[0]);
      return ranked[0][1];
    }
  }
  const repoTool = path.join(root, "..", "harness", "tool.py");
  if (isFileSafe(repoTool)) return repoTool;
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
