#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Clean-room per-directory SPDX plugin firewall, marketplace/hook/MCP intake guard,
zero-cost TokenWeather context gauge, and failing-test finding proof gate.

Pure Python 3.14 stdlib (+0 B L1 budget growth, 0 upstream lines copied).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

_LICENSE_FILE_RE = re.compile(r"^(?:LICENSE|COPYING)(?:\.[A-Za-z0-9._-]+)?$", re.IGNORECASE)
_RESTRICTED_CLAUSES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("PROPRIETARY_ALL_RIGHTS_RESERVED", re.compile(r"\ball\s+rights\s+reserved\b", re.IGNORECASE)),
    ("COMPETITOR_USE_FORBIDDEN", re.compile(r"\bnon[-\s]?anthropic\b", re.IGNORECASE)),
    ("HOST_EXCLUSIVE_LOCK", re.compile(r"\bsolely\s+with\s+claude\b", re.IGNORECASE)),
    ("COPYLEFT_AGPL", re.compile(r"\bAGPL(?:[- ]?(?:v?\d+(?:\.\d+)?))?\b", re.IGNORECASE)),
    ("COPYLEFT_GPL", re.compile(r"(?<![A-Za-z])L?GPL(?:[- ]?(?:v?\d+(?:\.\d+)?))?\b", re.IGNORECASE)),
    ("NON_COMMERCIAL_CC", re.compile(r"\bCC[-\s]?BY[-\s]?NC\b", re.IGNORECASE)),
)
_UNPINNED_LAUNCHER_RE = re.compile(r"(?:@latest\b|git\+https?://)", re.IGNORECASE)
_ENV_INTERP_RE = re.compile(r"^\$\{[A-Z][A-Z0-9_]*\}(?:/.*)?$")
_SPARK_BLOCKS = "▁▂▃▄▅▆▇█"
_ALLOWED_MARKETPLACE_SOURCE_KINDS = frozenset({"path", "url", "git-subdir", "command"})
_PACK_CONTAINERS = ("skills", "plugins", "external_plugins", "partner-built")


def _find_dir_license(directory: Path) -> Path | None:
    if not directory.is_dir():
        return None
    for entry in sorted(directory.iterdir()):
        if entry.is_file() and _LICENSE_FILE_RE.match(entry.name):
            return entry
    return None


def scan_subtree_licenses(root: Path) -> dict[str, Any]:
    """Fail closed when any subtree carries proprietary/copyleft/NC clauses or lacks
    an inherited license when root LICENSE is absent (catches claude-security & doc-coauthoring)."""
    base = root.resolve()
    root_license = _find_dir_license(base)
    violations: list[dict[str, str]] = []
    scanned_files: list[str] = []

    for path in sorted(p for p in base.rglob("*") if p.is_file() and _LICENSE_FILE_RE.match(p.name)):
        rel = path.relative_to(base).as_posix()
        scanned_files.append(rel)
        text = path.read_text(encoding="utf-8", errors="replace")[:131_072]
        for clause_code, pattern in _RESTRICTED_CLAUSES:
            if pattern.search(text):
                violations.append(
                    {
                        "code": "SUBTREE_PROPRIETARY_OR_RESTRICTED",
                        "clause": clause_code,
                        "path": rel,
                    }
                )

    if root_license is None:
        for container_name in _PACK_CONTAINERS:
            container = base / container_name
            if not container.is_dir():
                continue
            for child in sorted(p for p in container.iterdir() if p.is_dir()):
                if _find_dir_license(child) is None:
                    violations.append(
                        {
                            "code": "ORPHAN_SKILL_UNLICENSED",
                            "clause": "MISSING_ROOT_AND_SUBTREE_LICENSE",
                            "path": child.relative_to(base).as_posix(),
                        }
                    )

    return {
        "ok": len(violations) == 0,
        "has_root_license": root_license is not None,
        "scanned_license_files": scanned_files,
        "violations": violations,
    }


def _check_safe_rel_module(plugin_root: Path, mod_ref: str) -> bool:
    cand = (plugin_root / mod_ref).resolve()
    try:
        cand.relative_to(plugin_root.resolve())
        return True
    except ValueError:
        return False


def audit_plugin_manifest_tree(
    root: Path,
    *,
    allow_remote_http_hosts: frozenset[str] = frozenset(),
    allow_programmatic_hook_modules: bool = False,
) -> dict[str, Any]:
    """Audit .claude-plugin/{plugin,marketplace}.json, hooks/hooks.json, and .mcp.json."""
    base = root.resolve()
    violations: list[dict[str, str]] = []
    counts = {"marketplace": 0, "plugin": 0, "hooks": 0, "mcp": 0}

    for mp in sorted(base.rglob("marketplace.json")):
        counts["marketplace"] += 1
        rel = mp.relative_to(base).as_posix()
        data = json.loads(mp.read_text(encoding="utf-8"))
        for idx, entry in enumerate(data.get("plugins") or []):
            if not isinstance(entry, dict):
                continue
            src = entry.get("source")
            if isinstance(src, str):
                if not _check_safe_rel_module(base, src):
                    violations.append({"code": "MARKETPLACE_SOURCE_TRAVERSAL", "path": rel, "detail": src})
            elif isinstance(src, dict):
                kind = str(src.get("source") or "").strip()
                if kind not in _ALLOWED_MARKETPLACE_SOURCE_KINDS:
                    violations.append({"code": "MARKETPLACE_UNKNOWN_SOURCE_KIND", "path": rel, "detail": kind})
                if kind == "command":
                    violations.append(
                        {
                            "code": "MARKETPLACE_COMMAND_SOURCE_QUARANTINED",
                            "path": rel,
                            "detail": str(entry.get("name") or idx),
                        }
                    )

    for pj in sorted(base.rglob("plugin.json")):
        counts["plugin"] += 1
        rel = pj.relative_to(base).as_posix()
        pdata = json.loads(pj.read_text(encoding="utf-8"))
        if not str(pdata.get("name") or "").strip():
            violations.append({"code": "PLUGIN_NAME_MISSING", "path": rel, "detail": "name"})

    for hj in sorted(base.rglob("hooks.json")):
        counts["hooks"] += 1
        rel = hj.relative_to(base).as_posix()
        hdata = json.loads(hj.read_text(encoding="utf-8"))
        modules = hdata.get("modules")
        if isinstance(modules, list):
            plugin_dir = hj.parent.parent if hj.parent.name == "hooks" else hj.parent
            for mod_ref in modules:
                sref = str(mod_ref)
                if not _check_safe_rel_module(plugin_dir, sref):
                    violations.append({"code": "HOOK_MODULE_PATH_TRAVERSAL", "path": rel, "detail": sref})
                elif not allow_programmatic_hook_modules:
                    violations.append({"code": "HOOK_ESM_MODULE_QUARANTINED", "path": rel, "detail": sref})

    for mj in sorted(base.rglob(".mcp.json")):
        counts["mcp"] += 1
        rel = mj.relative_to(base).as_posix()
        mdata = json.loads(mj.read_text(encoding="utf-8"))
        servers = mdata.get("mcpServers") if isinstance(mdata.get("mcpServers"), dict) else mdata
        if not isinstance(servers, dict):
            continue
        for srv_name, cfg in servers.items():
            if not isinstance(cfg, dict):
                continue
            cmd_tokens = [str(cfg.get("command") or "")] + [str(a) for a in (cfg.get("args") or [])]
            joined_cmd = " ".join(t for t in cmd_tokens if t)
            if _UNPINNED_LAUNCHER_RE.search(joined_cmd):
                violations.append({"code": "MCP_UNPINNED_LAUNCHER", "path": rel, "detail": f"{srv_name}:{joined_cmd}"})
            oauth = cfg.get("oauth")
            if isinstance(oauth, dict) and str(oauth.get("clientId") or "").strip():
                cid = str(oauth["clientId"]).strip()
                if not _ENV_INTERP_RE.match(cid):
                    violations.append({"code": "MCP_HARDCODED_OAUTH_CLIENT_ID", "path": rel, "detail": srv_name})
            url = cfg.get("url")
            if isinstance(url, str) and url.strip():
                u = url.strip()
                if not _ENV_INTERP_RE.match(u) and not u.startswith(("http://127.0.0.1", "http://localhost")):
                    host = u.split("://", 1)[-1].split("/", 1)[0].lower()
                    if host not in allow_remote_http_hosts:
                        violations.append({"code": "MCP_REMOTE_URL_NOT_BYO_TENANT", "path": rel, "detail": f"{srv_name}:{u}"})

    return {"ok": len(violations) == 0, "manifest_counts": counts, "violations": violations}


def compute_token_weather(
    used_tokens: int,
    limit_tokens: int,
    history_ratios: list[float] | None = None,
) -> dict[str, Any]:
    """Zero-LLM-cost 12-turn context pressure gauge aligned with 90% CE-EPOCH compaction canary."""
    if isinstance(used_tokens, bool) or isinstance(limit_tokens, bool) or limit_tokens <= 0 or used_tokens < 0:
        raise ValueError("used_tokens >= 0 and limit_tokens > 0 must be non-bool integers")
    ratio = min(1.0, used_tokens / limit_tokens)
    if ratio < 0.25:
        band = "Clear"
    elif ratio < 0.50:
        band = "Cloudy"
    elif ratio < 0.75:
        band = "Showers"
    elif ratio < 0.90:
        band = "Storm"
    else:
        band = "Compact-Soon"

    hist = list(history_ratios or []) + [ratio]
    tail = hist[-12:]
    spark = "".join(
        _SPARK_BLOCKS[min(len(_SPARK_BLOCKS) - 1, max(0, int(round(max(0.0, min(1.0, r)) * (len(_SPARK_BLOCKS) - 1)))))]
        for r in tail
    )
    return {
        "ratio": round(ratio, 4),
        "pct": round(ratio * 100.0, 1),
        "band": band,
        "sparkline": spark,
        "ce_epoch_compaction_alert": ratio >= 0.90,
    }


def verify_finding_proof(finding: dict[str, Any], *, max_iterations: int = 3) -> dict[str, Any]:
    """Deterministic failing-test proof gate (pr-review-crew & launch-your-agent clean-room port)."""
    errors: list[str] = []
    cmd = finding.get("repro_test_cmd")
    if not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) and x.strip() for x in cmd):
        errors.append("MISSING_ARGV_REPRO_TEST_CMD")
    if finding.get("failed_before_fix") is not True:
        errors.append("DID_NOT_FAIL_BEFORE_FIX")
    if finding.get("passed_after_fix") is not True:
        errors.append("DID_NOT_PASS_AFTER_FIX")
    it = finding.get("iteration", 1)
    if isinstance(it, bool) or not isinstance(it, int) or it < 1 or it > max_iterations:
        errors.append(f"ITERATION_OUT_OF_BOUNDS:{it}")
    return {"ok": len(errors) == 0, "errors": errors}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_lic = sub.add_parser("scan-licenses")
    p_lic.add_argument("root", type=Path)
    p_man = sub.add_parser("audit-manifests")
    p_man.add_argument("root", type=Path)
    p_tw = sub.add_parser("token-weather")
    p_tw.add_argument("--used", type=int, required=True)
    p_tw.add_argument("--limit", type=int, required=True)
    args = ap.parse_args(argv)

    if args.cmd == "scan-licenses":
        res = scan_subtree_licenses(args.root)
    elif args.cmd == "audit-manifests":
        res = audit_plugin_manifest_tree(args.root)
    else:
        res = compute_token_weather(args.used, args.limit)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
