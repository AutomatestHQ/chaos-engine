#!/usr/bin/env python3
"""Portable multi-agent orchestration & manifest preflight validators (#860).

Pure Python 3 stdlib only (zero external dependencies, zero L1 token growth):
1. Subagent taint-lattice firewall (Scout vs. pure-compute builder).
2. Pre-dispatch workspace disk-quota circuit breaker.
3. Hermetic clean-room consumer handoff preflight.
4. Positive-only manifest key linting and structured value scanning.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Callable, Sequence

TAINT_LEVELS: dict[str, int] = {
    "PURE_COMPUTE": 0,
    "PRIVATE_WORKSPACE": 1,
    "UNTRUSTED_WEB": 2,
}

_HANDOFF_EXTENSIONS = frozenset({".json", ".yaml", ".yml", ".md", ".py", ".ts", ".tsx"})
_EPHEMERAL_TOKENS = (
    "watermarked_img_",
    "/working_dir/",
    "/mnt/data/",
    "blob:",
    "file:///tmp/",
)
_DATA_CODE_TMP_TOKEN = "/tmp/"
_MD_TMP_URI_RE = re.compile(r"(?:file:///tmp/|\(/tmp/|['\"]/tmp/)")
_NEGATIVE_KEY_RE = re.compile(r"^(?:forbidden|banned|disallowed)_", re.IGNORECASE)
_YAML_KEY_RE = re.compile(r"^\s*(?:-\s*)?([A-Za-z0-9_.-]+)\s*:\s*(.*)$")
_ASSET_KEYS = frozenset({"path", "file", "asset", "bgm", "sfx", "src", "image", "video", "audio"})
_ASSET_EXT_RE = re.compile(
    r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+\.(?:svg|png|jpg|jpeg|webp|mp4|mp3|wav|json|ttf|woff2?))$",
    re.IGNORECASE,
)


def parse_taint(value: int | str) -> int:
    """Resolve taint name or integer level monotonically."""
    if isinstance(value, bool):
        raise ValueError(f"invalid taint level: {value}")
    if isinstance(value, int):
        if value in TAINT_LEVELS.values():
            return value
        raise ValueError(f"invalid taint level: {value}")
    raw = str(value).strip().upper()
    if raw in TAINT_LEVELS:
        return TAINT_LEVELS[raw]
    if raw.isdigit() and int(raw) in TAINT_LEVELS.values():
        return int(raw)
    raise ValueError(f"unknown taint level: {value!r}")


def validate_subagent_steering(parent_taint: int | str, worker_taint: int | str) -> dict[str, Any]:
    """Reject steering a less-tainted worker from a more-tainted orchestrator."""
    parent_lvl = parse_taint(parent_taint)
    worker_lvl = parse_taint(worker_taint)
    ok = parent_lvl <= worker_lvl
    remediation = (
        ""
        if ok
        else (
            "taint-lattice violation: isolate web/untrusted retrieval inside read-only "
            "Scout subagents returning structured summaries, and spawn a fresh "
            "zero-attachment PURE_COMPUTE builder instead of steering an existing worker."
        )
    )
    return {
        "ok": ok,
        "parent_taint": parent_lvl,
        "worker_taint": worker_lvl,
        "remediation": remediation,
    }


def check_workspace_headroom(
    workspace_dir: str | Path,
    min_free_mib: int = 512,
    *,
    disk_usage_fn: Callable[[str | os.PathLike[str]], Any] = shutil.disk_usage,
    shm_dir: Path | None = None,
) -> dict[str, Any]:
    """Fail closed when free workspace disk headroom falls below *min_free_mib*."""
    target = Path(workspace_dir)
    probe = target if target.exists() else target.parent
    usage = disk_usage_fn(probe)
    free_mib = round(usage.free / (1024 * 1024), 2)
    ok = free_mib >= float(min_free_mib)
    scratch_dir = ""
    if not ok:
        run_id = uuid.uuid4().hex[:12]
        shm = shm_dir if shm_dir is not None else Path("/dev/shm")
        if os.name != "nt" and shm.is_dir():
            try:
                shm_free_mib = disk_usage_fn(shm).free / (1024 * 1024)
                if shm_free_mib >= 1024:
                    scratch_dir = f"{shm.as_posix()}/{run_id}"
            except OSError:
                pass
        if not scratch_dir:
            scratch_dir = str(Path(tempfile.gettempdir()) / run_id)
    return {
        "ok": ok,
        "workspace": str(target),
        "free_mib": free_mib,
        "min_free_mib": int(min_free_mib),
        "scratch_dir": scratch_dir,
        "reject_binary_file_references": not ok,
    }


def _collect_builder_provides(pack_dir: Path) -> set[str]:
    provided: set[str] = set()
    for py_path in sorted(pack_dir.rglob("*.py")):
        if not py_path.is_file():
            continue
        try:
            tree = ast.parse(py_path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id == "PROVIDES":
                        try:
                            val = ast.literal_eval(node.value)
                        except (ValueError, TypeError):
                            val = None
                        if isinstance(val, (list, tuple, set, frozenset)):
                            provided.update(str(x).strip().lstrip("./") for x in val if str(x).strip())
    return provided


def _collect_pull_manifest_assets(data: Any) -> set[str]:
    covered: set[str] = set()
    if isinstance(data, dict):
        sha = str(data.get("sha256") or "").strip()
        rel = str(data.get("path") or data.get("target") or data.get("dest") or "").strip().lstrip("./")
        if sha and rel:
            covered.add(rel)
        for v in data.values():
            covered.update(_collect_pull_manifest_assets(v))
    elif isinstance(data, list):
        for item in data:
            covered.update(_collect_pull_manifest_assets(item))
    return covered


def _extract_referenced_assets(data: Any, key_hint: str = "") -> set[str]:
    refs: set[str] = set()
    if isinstance(data, dict):
        is_pull = bool(str(data.get("sha256") or "").strip())
        if not is_pull:
            for k, v in data.items():
                refs.update(_extract_referenced_assets(v, str(k).casefold()))
    elif isinstance(data, list):
        for item in data:
            refs.update(_extract_referenced_assets(item, key_hint))
    elif isinstance(data, str):
        val = data.strip()
        if not val or "://" in val or val.startswith(("/", "~", "data:")):
            return refs
        clean = val.lstrip("./")
        if key_hint in _ASSET_KEYS and ("/" in clean or "." in clean):
            if _ASSET_EXT_RE.match(clean) or "/" in clean:
                refs.add(clean)
        elif _ASSET_EXT_RE.match(clean):
            refs.add(clean)
    return refs


def verify_hermetic_handoff(pack_dir: str | Path) -> list[str]:
    """Fail when *pack_dir* leaks session-ephemeral paths or references missing assets."""
    root = Path(pack_dir)
    if not root.is_dir():
        return [f"hermetic-handoff: missing pack directory {root}"]
    findings: list[str] = []
    provides = _collect_builder_provides(root)
    pull_covered: set[str] = set()
    referenced: list[tuple[str, str]] = []

    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.casefold() not in _HANDOFF_EXTENSIONS:
            continue
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        suffix = path.suffix.casefold()
        for token in _EPHEMERAL_TOKENS:
            for lineno, line in enumerate(text.splitlines(), 1):
                if token in line:
                    findings.append(f"{rel}:{lineno}: ephemeral-token:{token}")
        for lineno, line in enumerate(text.splitlines(), 1):
            if suffix == ".md":
                if _MD_TMP_URI_RE.search(line):
                    findings.append(f"{rel}:{lineno}: ephemeral-token:/tmp/")
            elif _DATA_CODE_TMP_TOKEN in line:
                findings.append(f"{rel}:{lineno}: ephemeral-token:/tmp/")
        if path.suffix.casefold() == ".json":
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                findings.append(f"{rel}: invalid JSON: {exc}")
                continue
            pull_covered.update(_collect_pull_manifest_assets(parsed))
            for ref in sorted(_extract_referenced_assets(parsed)):
                referenced.append((rel, ref))

    for src_rel, asset_rel in referenced:
        norm = asset_rel.lstrip("./")
        if (root / norm).is_file() or norm in pull_covered or norm in provides:
            continue
        findings.append(f"{src_rel}: missing-handoff-asset:{norm}")
    return findings


def _negative_keys_in_data(data: Any, prefix: str = "") -> list[str]:
    hits: list[str] = []
    if isinstance(data, dict):
        for k, v in data.items():
            key_str = str(k)
            loc = f"{prefix}.{key_str}" if prefix else key_str
            if _NEGATIVE_KEY_RE.match(key_str):
                hits.append(loc)
            hits.extend(_negative_keys_in_data(v, loc))
    elif isinstance(data, list):
        for idx, item in enumerate(data):
            hits.extend(_negative_keys_in_data(item, f"{prefix}[{idx}]"))
    return hits


def scan_manifest_values(
    data: Any,
    disallowed_tokens: Sequence[str],
    *,
    path: str = "",
) -> list[dict[str, str]]:
    """Return structured JSON-path findings for *disallowed_tokens* in leaf string values."""
    findings: list[dict[str, str]] = []
    needles = [(tok, tok.casefold()) for tok in disallowed_tokens if tok]
    if not needles:
        return findings
    if isinstance(data, dict):
        for k, v in data.items():
            loc = f"{path}.{k}" if path else str(k)
            findings.extend(scan_manifest_values(v, disallowed_tokens, path=loc))
    elif isinstance(data, list):
        for idx, item in enumerate(data):
            findings.extend(scan_manifest_values(item, disallowed_tokens, path=f"{path}[{idx}]"))
    elif isinstance(data, str):
        folded = data.casefold()
        for raw, low in needles:
            if low in folded:
                findings.append({"path": path or "$", "token": raw, "value": data})
    return findings


def check_positive_manifests(target_dir: str | Path) -> list[str]:
    """Fail when JSON/YAML data manifests embed negative policy keys (forbidden_*/banned_*/disallowed_*)."""
    root = Path(target_dir)
    if not root.is_dir():
        return [f"positive-manifests: missing directory {root}"]
    findings: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        suffix = path.suffix.casefold()
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        if suffix == ".json":
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                findings.append(f"{rel}: invalid JSON: {exc}")
                continue
            for key_path in _negative_keys_in_data(parsed):
                findings.append(f"{rel}: negative-manifest-key:{key_path}")
        elif suffix in {".yaml", ".yml"}:
            for lineno, line in enumerate(text.splitlines(), 1):
                if line.lstrip().startswith("#"):
                    continue
                match = _YAML_KEY_RE.match(line)
                if match and _NEGATIVE_KEY_RE.match(match.group(1)):
                    findings.append(f"{rel}:{lineno}: negative-manifest-key:{match.group(1)}")
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Orchestration & manifest preflight validators")
    parser.add_argument("--check-steering-taint", action="store_true")
    parser.add_argument("--parent-taint", default="PURE_COMPUTE")
    parser.add_argument("--worker-taint", default="PURE_COMPUTE")
    parser.add_argument("--check-workspace-headroom", type=Path, default=None)
    parser.add_argument("--min-free-mib", type=int, default=512)
    parser.add_argument("--verify-hermetic-handoff", type=Path, default=None)
    parser.add_argument("--check-positive-manifests", type=Path, default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    results: dict[str, Any] = {}
    exit_code = 0

    if args.check_steering_taint:
        res = validate_subagent_steering(args.parent_taint, args.worker_taint)
        results["steering_taint"] = res
        if not res["ok"]:
            exit_code = 2

    if args.check_workspace_headroom is not None:
        res = check_workspace_headroom(args.check_workspace_headroom, min_free_mib=args.min_free_mib)
        results["workspace_headroom"] = res
        if not res["ok"]:
            exit_code = 2

    if args.verify_hermetic_handoff is not None:
        hits = verify_hermetic_handoff(args.verify_hermetic_handoff)
        results["hermetic_handoff"] = {"ok": not hits, "findings": hits}
        if hits:
            exit_code = 2

    if args.check_positive_manifests is not None:
        hits = check_positive_manifests(args.check_positive_manifests)
        results["positive_manifests"] = {"ok": not hits, "findings": hits}
        if hits:
            exit_code = 2

    if not results:
        parser.print_help()
        return 0

    if args.json:
        print(json.dumps(results, sort_keys=True, indent=2))
    else:
        for key, payload in results.items():
            ok = payload.get("ok")
            print(f"{key}: {'PASS' if ok else 'FAIL'}")
            for finding in payload.get("findings") or []:
                print(f"  - {finding}", file=sys.stderr)
            if payload.get("remediation"):
                print(f"  - {payload['remediation']}", file=sys.stderr)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
