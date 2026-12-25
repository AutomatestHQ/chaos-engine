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
from urllib.parse import urlparse

_LICENSE_FILE_RE = re.compile(r"^(?:LICENSE|COPYING)(?:\.[A-Za-z0-9._-]+)?$", re.IGNORECASE)
_PERMISSIVE_GRANT_RE = re.compile(
    r"(?:redistribution\s+and\s+use\s+in\s+source\s+and\s+binary\s+forms"
    r"|permission\s+is\s+hereby\s+granted,\s+free\s+of\s+charge"
    r"|apache\s+license,\s+version\s+2\.0)",
    re.IGNORECASE,
)
_ALL_RIGHTS_RESERVED_RE = re.compile(r"\ball\s+rights\s+reserved\b", re.IGNORECASE)
_RESTRICTED_CLAUSES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("COMPETITOR_USE_FORBIDDEN", re.compile(r"\bnon[-\s]?anthropic\b", re.IGNORECASE)),
    ("HOST_EXCLUSIVE_LOCK", re.compile(r"\bsolely\s+with\s+claude\b", re.IGNORECASE)),
    (
        "COPYLEFT_AGPL",
        re.compile(r"(?:\bAGPL(?:[- ]?(?:v?\d+(?:\.\d+)?))?\b|\bGNU\s+Affero\s+General\s+Public\s+License\b)", re.IGNORECASE),
    ),
    (
        "COPYLEFT_GPL",
        re.compile(
            r"(?:(?<![A-Za-z])L?GPL(?:[- ]?(?:v?\d+(?:\.\d+)?))?\b|\bGNU\s+(?:Lesser\s+|Library\s+)?General\s+Public\s+License\b)",
            re.IGNORECASE,
        ),
    ),
    ("NON_COMMERCIAL_CC", re.compile(r"\bCC[-\s]?BY[-\s]?NC\b", re.IGNORECASE)),
)
_UNPINNED_LAUNCHER_RE = re.compile(r"(?:@latest\b|git\+https?://)", re.IGNORECASE)
_ENV_INTERP_RE = re.compile(r"^\$\{[A-Z][A-Z0-9_]*\}(?:/.*)?$")
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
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
    if not base.is_dir():
        return {
            "ok": False,
            "has_root_license": False,
            "scanned_license_files": [],
            "violations": [{"code": "ROOT_NOT_FOUND", "clause": "MISSING_SCAN_ROOT", "path": str(root)}],
        }
    root_license = _find_dir_license(base)
    violations: list[dict[str, str]] = []
    scanned_files: list[str] = []

    for path in sorted(p for p in base.rglob("*") if p.is_file() and not p.is_symlink() and _LICENSE_FILE_RE.match(p.name)):
        rel = path.relative_to(base).as_posix()
        scanned_files.append(rel)
        text = path.read_text(encoding="utf-8", errors="replace")[:131_072]
        if _ALL_RIGHTS_RESERVED_RE.search(text) and not _PERMISSIVE_GRANT_RE.search(text):
            violations.append(
                {
                    "code": "SUBTREE_PROPRIETARY_OR_RESTRICTED",
                    "clause": "PROPRIETARY_ALL_RIGHTS_RESERVED",
                    "path": rel,
                }
            )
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
        if not scanned_files:
            violations.append(
                {
                    "code": "ORPHAN_SKILL_UNLICENSED",
                    "clause": "MISSING_ROOT_AND_SUBTREE_LICENSE",
                    "path": ".",
                }
            )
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
    ref = str(mod_ref or "").strip()
    if not ref or ref.startswith(("/", "\\")) or Path(ref).is_absolute():
        return False
    root_res = plugin_root.resolve()
    cand = (root_res / ref).resolve()
    return cand.is_relative_to(root_res)


def _is_safe_https_url(raw: str) -> bool:
    u = str(raw or "").strip()
    if not u:
        return False
    parsed = urlparse(u)
    return parsed.scheme == "https" and bool(parsed.hostname) and parsed.username is None and parsed.password is None


def _load_json_dict(path: Path, rel: str, violations: list[dict[str, str]]) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        violations.append({"code": "MANIFEST_INVALID_JSON", "path": rel, "detail": str(exc)})
        return None
    if not isinstance(data, dict):
        violations.append({"code": "MANIFEST_ROOT_NOT_OBJECT", "path": rel, "detail": type(data).__name__})
        return None
    return data


def audit_plugin_manifest_tree(
    root: Path,
    *,
    allow_remote_http_hosts: frozenset[str] = frozenset(),
    allow_programmatic_hook_modules: bool = False,
) -> dict[str, Any]:
    """Audit .claude-plugin/{plugin,marketplace}.json, hooks/hooks.json, and .mcp.json."""
    base = root.resolve()
    counts = {"marketplace": 0, "plugin": 0, "hooks": 0, "mcp": 0}
    if not base.is_dir():
        return {
            "ok": False,
            "manifest_counts": counts,
            "violations": [{"code": "ROOT_NOT_FOUND", "path": str(root), "detail": "root directory missing"}],
        }
    violations: list[dict[str, str]] = []
    allowed_hosts = frozenset(h.lower() for h in allow_remote_http_hosts)

    for mp in sorted(base.rglob("marketplace.json")):
        counts["marketplace"] += 1
        rel = mp.relative_to(base).as_posix()
        data = _load_json_dict(mp, rel, violations)
        if data is None:
            continue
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
                elif kind == "command":
                    violations.append(
                        {
                            "code": "MARKETPLACE_COMMAND_SOURCE_QUARANTINED",
                            "path": rel,
                            "detail": str(entry.get("name") or idx),
                        }
                    )
                elif kind == "path":
                    sp = src.get("path")
                    if not isinstance(sp, str) or not _check_safe_rel_module(base, sp):
                        violations.append({"code": "MARKETPLACE_SOURCE_TRAVERSAL", "path": rel, "detail": str(sp)})
                elif kind == "url":
                    su = src.get("url")
                    if not isinstance(su, str) or not _is_safe_https_url(su):
                        violations.append({"code": "MARKETPLACE_UNSAFE_SOURCE_URL", "path": rel, "detail": str(su)})
                elif kind == "git-subdir":
                    su, sp = src.get("url"), src.get("path")
                    if not isinstance(su, str) or not _is_safe_https_url(su):
                        violations.append({"code": "MARKETPLACE_UNSAFE_SOURCE_URL", "path": rel, "detail": str(su)})
                    if not isinstance(sp, str) or not _check_safe_rel_module(base, sp):
                        violations.append({"code": "MARKETPLACE_SOURCE_TRAVERSAL", "path": rel, "detail": str(sp)})

    for pj in sorted(base.rglob("plugin.json")):
        counts["plugin"] += 1
        rel = pj.relative_to(base).as_posix()
        pdata = _load_json_dict(pj, rel, violations)
        if pdata is None:
            continue
        if not str(pdata.get("name") or "").strip():
            violations.append({"code": "PLUGIN_NAME_MISSING", "path": rel, "detail": "name"})

    for hj in sorted(base.rglob("hooks.json")):
        counts["hooks"] += 1
        rel = hj.relative_to(base).as_posix()
        hdata = _load_json_dict(hj, rel, violations)
        if hdata is None:
            continue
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
        mdata = _load_json_dict(mj, rel, violations)
        if mdata is None:
            continue
        servers = mdata.get("mcpServers") if isinstance(mdata.get("mcpServers"), dict) else mdata
        if not isinstance(servers, dict):
            continue
        for srv_name, cfg in servers.items():
            if not isinstance(cfg, dict):
                continue
            raw_args = cfg.get("args")
            if raw_args is None:
                arg_tokens: list[str] = []
            elif isinstance(raw_args, list):
                arg_tokens = [str(a) for a in raw_args]
            else:
                violations.append(
                    {"code": "MCP_INVALID_ARGS_TYPE", "path": rel, "detail": f"{srv_name}:{type(raw_args).__name__}"}
                )
                arg_tokens = [str(raw_args)]
            cmd_tokens = [str(cfg.get("command") or "")] + arg_tokens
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
                if not _ENV_INTERP_RE.match(u):
                    parsed = urlparse(u)
                    host = (parsed.hostname or "").lower()
                    valid_scheme = parsed.scheme in {"http", "https"}
                    has_creds = parsed.username is not None or parsed.password is not None
                    if not valid_scheme or has_creds or not host or (host not in _LOOPBACK_HOSTS and host not in allowed_hosts):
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
