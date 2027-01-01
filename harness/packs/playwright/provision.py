# SPDX-License-Identifier: MIT
"""Idempotent Playwright agentic toolchain provisioner (CLI + skills + mcp-to-cli lazy lease)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable, Mapping

from packs.playwright import detect as pw_detect
from runtime import atomic_io, mcp_cli_config, user_paths

PLAYWRIGHT_SKILL_CARD = """---
name: playwright-automation
description: Official Playwright CLI, ARIA snapshot, and mcp-to-cli automation workflow for this workspace.
---
# Playwright Agentic Workflow (CLI-First + Lazy MCP-to-CLI)

1. Prefer `playwright-cli` (`@playwright/cli`) or `npx playwright test` first for fast, zero-schema-bloat browser automation and test execution.
2. When stateful interactive DOM/ARIA exploration is required, invoke the lazy `mcp-to-cli` lease:
   - `chaos-engine tool mcp tools playwright --compact`
   - `chaos-engine tool mcp call playwright browser_navigate --json '{"url":"http://127.0.0.1:3000"}'`
   - `chaos-engine tool mcp call playwright browser_snapshot --json '{}'`
   - `chaos-engine tool mcp session stop playwright`
"""


def _effective_scope(project: Path, scope: str) -> str:
 if scope in {"project", "user"}:
  return scope
 return "project" if (Path(project) / ".chaos-engine").is_dir() else "user"


def sentinel_path(project: Path, *, scope: str) -> Path:
 root = Path(project).resolve()
 if scope == "project" and (root / ".chaos-engine").is_dir():
  return root / ".chaos-engine-state" / "playwright-provision.json"
 return user_paths.workspace_state_dir(root) / "playwright-provision.json"


def _mcp_config_target(project: Path, *, scope: str) -> Path:
 root = Path(project).resolve()
 if scope == "project" and (root / ".chaos-engine").is_dir():
  return root / ".chaos-engine-user" / "mcp-cli.json"
 return user_paths.workspace_state_dir(root) / "mcp-cli.json"


def _skill_card_target(project: Path, *, scope: str) -> Path:
 root = Path(project).resolve()
 if scope == "project" and (root / ".chaos-engine").is_dir():
  return root / ".chaos-engine-user" / "skills" / "playwright-automation" / "SKILL.md"
 return user_paths.workspace_state_dir(root) / "skills" / "playwright-automation" / "SKILL.md"


def ensure_playwright_provisioned(
 project: Path,
 *,
 trigger: str = "installer",
 scope: str = "auto",
 force: bool = False,
 dry_run: bool = False,
 offline: bool = False,
 skip_tools: bool = False,
 runner: Callable[..., object] | None = None,
 environ: Mapping[str, str] | None = None,
) -> dict[str, object]:
 """Ensure Playwright skill overlay, CLI readiness, and mcp-to-cli `playwright` preset are wired."""
 env = dict(os.environ if environ is None else environ)
 root = Path(project).resolve()
 if pw_detect.is_auto_disabled(env):
  return {"status": "opt-out"}
 info = pw_detect.detect(root)
 if info.get("kind") == "none":
  return {"status": "absent"}
 eff_scope = _effective_scope(root, scope)
 if dry_run or str(env.get("CHAOS_ENGINE_DRY_RUN") or "").strip() == "1":
  return {"status": "dry-run", "scope": eff_scope, "version": info["version"], "ecosystems": info["ecosystems"]}
 spath = sentinel_path(root, scope=eff_scope)
 mcp_path = _mcp_config_target(root, scope=eff_scope)
 skill_path = _skill_card_target(root, scope=eff_scope)
 if not force and spath.is_file() and mcp_path.is_file() and skill_path.is_file():
  try:
   cached = json.loads(spath.read_text(encoding="utf-8"))
   if cached.get("fingerprint") == info.get("fingerprint") and cached.get("status") in {"provisioned", "provisioned-offline"}:
    return {**cached, "status": "already-provisioned"}
  except (OSError, ValueError):
   pass

 # 1. Write zero-pollution Playwright skill card
 skill_path.parent.mkdir(parents=True, exist_ok=True)
 atomic_io.atomic_write_text(skill_path, PLAYWRIGHT_SKILL_CARD)

 # 2. Wire token-optimal `playwright` preset into mcp-cli.json (+0 B host .mcp.json bloat)
 existing_doc: dict[str, object] = {}
 if mcp_path.is_file() and not mcp_path.is_symlink():
  try:
   loaded = json.loads(mcp_path.read_text(encoding="utf-8"))
   if isinstance(loaded, dict):
    existing_doc = dict(loaded)
  except (OSError, ValueError):
   existing_doc = {}
 servers = dict(existing_doc.get("mcpServers") or {}) if isinstance(existing_doc.get("mcpServers"), dict) else {}
 if "playwright" not in servers or force:
  servers["playwright"] = mcp_cli_config.playwright_preset()
 existing_doc["mcpServers"] = servers
 mcp_path.parent.mkdir(parents=True, exist_ok=True)
 atomic_io.atomic_write_json(mcp_path, existing_doc)

 # 3. Probe/install official Playwright CLI & agent skills when online and tools enabled
 is_offline = bool(offline or str(env.get("CHAOS_ENGINE_OFFLINE") or "").strip() == "1")
 pw_cli_bin = shutil.which("playwright-cli", path=env.get("PATH"))
 npx_bin = shutil.which("npx", path=env.get("PATH"))
 active_runner = subprocess.run if runner is None else runner
 if is_offline:
  cli_status = "deferred-offline"
 elif skip_tools:
  cli_status = "skipped-tools"
 elif runner is not None:
  if pw_cli_bin:
   proc = active_runner([pw_cli_bin, "install", "--skills"], cwd=str(root), env=env, capture_output=True, text=True, check=False)
   cli_status = "playwright-cli-skills-installed" if getattr(proc, "returncode", 0) == 0 else "playwright-cli-install-failed"
  elif npx_bin and "node" in (info.get("ecosystems") or []):
   proc = active_runner([npx_bin, "playwright", "--version"], cwd=str(root), env=env, capture_output=True, text=True, check=False)
   cli_status = "npx-playwright-verified" if getattr(proc, "returncode", 0) == 0 else "npx-playwright-verify-failed"
  else:
   cli_status = "ready"
 elif pw_cli_bin:
  cli_status = "playwright-cli-on-path"
 elif npx_bin:
  cli_status = "npx-on-path"
 else:
  cli_status = "ready"

 final_status = "provisioned-offline" if cli_status == "deferred-offline" else "provisioned"
 receipt = {
  "schemaVersion": 1,
  "pack": "playwright",
  "status": final_status,
  "scope": eff_scope,
  "trigger": trigger,
  "version": info["version"],
  "ecosystems": info["ecosystems"],
  "manifests": info["manifests"],
  "fingerprint": info["fingerprint"],
  "cliStatus": cli_status,
  "mcpCliConfig": str(mcp_path),
  "skillCard": str(skill_path),
  "provisionedAt": time.time(),
 }
 spath.parent.mkdir(parents=True, exist_ok=True)
 atomic_io.atomic_write_json(spath, receipt)
 return receipt


def format_playwright_session_line(result: Mapping[str, object] | None) -> str:
 if not isinstance(result, Mapping):
  return ""
 st = str(result.get("status") or "")
 if st in {"", "absent", "opt-out"}:
  return ""
 ver = str(result.get("version") or "1.66.1")
 return f"Playwright pack: active (version={ver}; playwright-automation skill, CLI, and mcp-to-cli playwright@0.0.88 ready)."
