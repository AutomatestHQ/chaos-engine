# SPDX-License-Identifier: MIT
"""Read-only Playwright multi-ecosystem detector (Node, Python, Maven/Gradle, .NET; monorepo-safe)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tomllib
from pathlib import Path
from typing import Mapping

CONFIG_NAMES: tuple[str, ...] = (
 "playwright.config.ts",
 "playwright.config.js",
 "playwright.config.mjs",
 "playwright.config.cjs",
 "playwright.ct.config.ts",
)
_NODE_PACKAGES = frozenset({"@playwright/test", "playwright", "playwright-core", "@playwright/experimental-ct-react"})
_PY_PACKAGES = frozenset({"playwright", "pytest-playwright"})
_SKIP_DIRS = frozenset({".git", "node_modules", ".venv", "venv", "target", "build", "dist", ".chaos-engine", ".chaos-engine-state", ".chaos-engine-user"})


def _walk_candidates(root: Path, *, max_depth: int = 3, max_files: int = 50) -> list[Path]:
 found: list[Path] = []
 root = Path(root).resolve()
 def _visit(cur: Path, depth: int) -> None:
  if len(found) >= max_files or depth > max_depth:
   return
  try:
   entries = sorted(cur.iterdir(), key=lambda p: p.name)
  except OSError:
   return
  for entry in entries:
   if len(found) >= max_files or entry.is_symlink():
    continue
   if entry.is_dir():
    if entry.name not in _SKIP_DIRS:
     _visit(entry, depth + 1)
   elif entry.is_file():
    if entry.name in (*CONFIG_NAMES, "package.json", "pyproject.toml", "pom.xml", "build.gradle", "build.gradle.kts") or entry.name.endswith(".csproj") or (entry.name.startswith("requirements") and entry.name.endswith(".txt")):
     found.append(entry)
 _visit(root, 0)
 return found


def detect(project: Path) -> dict[str, object]:
 """Detect Playwright bindings across Node, Python, JVM, and .NET without mutating disk."""
 root = Path(project).resolve()
 if not root.is_dir():
  return {"kind": "none", "ecosystems": [], "version": "", "manifests": []}
 ecosystems: list[str] = []
 manifests: list[str] = []
 versions: list[str] = []
 digests: list[str] = []
 for path in _walk_candidates(root):
  rel = path.relative_to(root).as_posix()
  try:
   raw = path.read_bytes()
  except OSError:
   continue
  text = raw.decode("utf-8", errors="replace")
  hit = False
  if path.name in CONFIG_NAMES:
   hit = True
   if "node" not in ecosystems:
    ecosystems.append("node")
  elif path.name == "package.json":
   try:
    pkg = json.loads(text)
   except ValueError:
    pkg = {}
   if isinstance(pkg, dict):
    for sec in ("dependencies", "devDependencies", "peerDependencies"):
     block = pkg.get(sec)
     if isinstance(block, dict):
      for k, v in block.items():
       if k in _NODE_PACKAGES:
        hit = True
        if "node" not in ecosystems:
         ecosystems.append("node")
        if isinstance(v, str) and v.strip():
         versions.append(v.strip().lstrip("^~="))
  elif path.name == "pyproject.toml":
   try:
    doc = tomllib.loads(text)
   except ValueError:
    doc = {}
   blob = json.dumps(doc).casefold()
   if any(pk in blob for pk in _PY_PACKAGES):
    hit = True
    if "python" not in ecosystems:
     ecosystems.append("python")
  elif path.name.startswith("requirements") and path.name.endswith(".txt"):
   for ln in text.splitlines():
    stem = re.split(r"[=<>!~\[@\s]", ln.strip(), maxsplit=1)[0].casefold()
    if stem in _PY_PACKAGES:
     hit = True
     if "python" not in ecosystems:
      ecosystems.append("python")
  elif path.name in {"pom.xml", "build.gradle", "build.gradle.kts"}:
   if "com.microsoft.playwright" in text:
    hit = True
    if "jvm" not in ecosystems:
     ecosystems.append("jvm")
  elif path.name.endswith(".csproj"):
   if "Microsoft.Playwright" in text:
    hit = True
    if "dotnet" not in ecosystems:
     ecosystems.append("dotnet")
  if hit:
   manifests.append(rel)
   digests.append(f"{rel}:{hashlib.sha256(raw).hexdigest()[:16]}")
 if not manifests:
  return {"kind": "none", "ecosystems": [], "version": "", "manifests": []}
 fp = hashlib.sha256("|".join(digests).encode("utf-8")).hexdigest()
 return {
  "kind": "playwright-project",
  "ecosystems": ecosystems,
  "version": versions[0] if versions else "1.66.1",
  "manifests": manifests,
  "fingerprint": fp,
 }


def is_auto_disabled(environ: Mapping[str, str] | None = None) -> bool:
 env = os.environ if environ is None else environ
 return str(env.get("CHAOS_ENGINE_NO_AUTO_ADDONS") or "").strip() == "1" or str(env.get("CHAOS_ENGINE_PLAYWRIGHT_AUTO_TOOLS") or "1").strip() == "0"
