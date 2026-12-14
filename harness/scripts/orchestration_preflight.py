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



CE_SUBAGENT_CONTRACT_VERSION = "ce-subagent-contract/v1"
CE_SUBAGENT_REQUIRED_INVARIANTS = (
    "untainted_vm",
    "pre_authorized_full_network",
    "pre_authorized_full_vm",
    "owner_escalation_and_stall_replacement",
)

_OFFLINE_BAN_PATTERNS = (
    re.compile(r"\bzero[- ]network(?:\s+calls?)?\b", re.IGNORECASE),
    re.compile(r"\b100%\s+offline\b", re.IGNORECASE),
    re.compile(r"\boffline[- ]only\b", re.IGNORECASE),
    re.compile(r"\bno\s+(?:outbound\s+)?network\s+(?:access|calls?)\b", re.IGNORECASE),
    re.compile(r"\bforbid\s+(?:outbound\s+)?network\b", re.IGNORECASE),
)
_OFFLINE_NEGATION_GUARD = re.compile(
    r"\b(?:ban|forbid|prohibit|avoid|never\s+impose|anti[- ]?pattern|reject)\b",
    re.IGNORECASE,
)
_TAINT_FORWARD_PATTERN = re.compile(
    r"\b(?:call|use|invoke|enable|forward|attach)\s+`?"
    r"(?:google:(?:search|browse)|web_browser_agent|image_agent|drive:(?:create_file|update_file|search_files))\b",
    re.IGNORECASE,
)
_ASK_QUESTION_ALLOW_PATTERN = re.compile(
    r"\b(?:call|use|invoke)\s+`?ask_question`?\b",
    re.IGNORECASE,
)
_NEGATION_LINE_GUARD = re.compile(
    r"\b(?:never|do\s+not|don't|forbid|forbidden|prohibit|zero|without|0)\b",
    re.IGNORECASE,
)


def lint_subagent_brief(
    brief_text: str,
    *,
    airgapped_fixture_test: bool = False,
) -> list[dict[str, str]]:
    """Lint a subagent brief for offline-ban, web-taint, and interactive-prompt anti-patterns."""
    violations: list[dict[str, str]] = []
    for lineno, raw_line in enumerate(brief_text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        if not airgapped_fixture_test and not _OFFLINE_NEGATION_GUARD.search(line):
            for pat in _OFFLINE_BAN_PATTERNS:
                if pat.search(line):
                    violations.append(
                        {
                            "code": "ARTIFICIAL_OFFLINE_BAN",
                            "invariant": "pre_authorized_full_network",
                            "line": str(lineno),
                            "message": (
                                "Artificial offline/zero-network restriction detected; pre-authorize "
                                "outbound HTTPS or pass --airgapped-fixture-test explicitly."
                            ),
                        }
                    )
                    break
        if _TAINT_FORWARD_PATTERN.search(line) and not _NEGATION_LINE_GUARD.search(line):
            violations.append(
                {
                    "code": "WEB_TAINT_TOOL_FORWARDED",
                    "invariant": "untainted_vm",
                    "line": str(lineno),
                    "message": "Subagent brief forwards or invokes a web-tainting tool inside a VM subagent.",
                }
            )
        if _ASK_QUESTION_ALLOW_PATTERN.search(line) and not _NEGATION_LINE_GUARD.search(line):
            violations.append(
                {
                    "code": "INTERACTIVE_QUESTION_ALLOWED",
                    "invariant": "pre_authorized_full_vm",
                    "line": str(lineno),
                    "message": "Subagent brief permits interactive ask_question calls inside an autonomous worker.",
                }
            )
    return violations


def validate_subagent_brief_text(
    brief_text: str,
    *,
    airgapped_fixture_test: bool = False,
) -> dict[str, object]:
    """Validate a subagent delegation brief against all four ce-subagent-contract/v1 invariants."""
    violations = lint_subagent_brief(brief_text, airgapped_fixture_test=airgapped_fixture_test)
    lower = brief_text.lower()

    if "untainted" not in lower:
        violations.append(
            {
                "code": "MISSING_UNTAINTED_DECLARATION",
                "invariant": "untainted_vm",
                "line": "0",
                "message": "Brief must explicitly declare untainted VM isolation (zero web-taint tools/stdout leaks).",
            }
        )
    if not airgapped_fixture_test and not (
        "full network" in lower or "full-network" in lower or "full_network" in lower
    ):
        violations.append(
            {
                "code": "MISSING_FULL_NETWORK_PREAUTH",
                "invariant": "pre_authorized_full_network",
                "line": "0",
                "message": "Brief must explicitly pre-authorize full network access for SDKs, registries, and APIs.",
            }
        )
    has_full_vm = "full vm" in lower or "full-vm" in lower or "full_vm" in lower
    has_no_ask = (
        "ask_question" in lower
        and any(tok in lower for tok in ("never", "zero", "forbidden", "do not", "0 "))
    ) or "interactive_questions=forbidden" in lower
    if not (has_full_vm and has_no_ask):
        violations.append(
            {
                "code": "MISSING_FULL_VM_NONINTERACTIVE_PREAUTH",
                "invariant": "pre_authorized_full_vm",
                "line": "0",
                "message": "Brief must pre-authorize full VM execution and explicitly forbid ask_question.",
            }
        )
    if not any(
        tok in lower
        for tok in ("unblock options", "exact blocker", "owner_escalation", "escalat")
    ):
        violations.append(
            {
                "code": "MISSING_OWNER_ESCALATION_PROTOCOL",
                "invariant": "owner_escalation_and_stall_replacement",
                "line": "0",
                "message": "Brief must specify mid-run owner escalation (Completed Paths, Exact Blocker, 2 Unblock Options).",
            }
        )

    return {
        "schema_version": CE_SUBAGENT_CONTRACT_VERSION,
        "valid": len(violations) == 0,
        "airgapped_fixture_test": airgapped_fixture_test,
        "invariants_checked": list(CE_SUBAGENT_REQUIRED_INVARIANTS),
        "violations": violations,
    }


def validate_subagent_contract(
    contract: dict[str, object],
    *,
    airgapped_fixture_test: bool = False,
) -> dict[str, object]:
    """Validate a structured subagent delegation contract payload."""
    violations: list[dict[str, str]] = []
    if contract.get("untainted_vm") is not True:
        violations.append(
            {
                "code": "UNTAINTED_VM_REQUIRED",
                "invariant": "untainted_vm",
                "line": "0",
                "message": "contract['untainted_vm'] must be True.",
            }
        )
    if contract.get("taint_tools"):
        violations.append(
            {
                "code": "TAINT_TOOLS_NONEMPTY",
                "invariant": "untainted_vm",
                "line": "0",
                "message": "contract['taint_tools'] must be empty inside VM subagents.",
            }
        )
    if not airgapped_fixture_test and contract.get("full_network") is not True:
        violations.append(
            {
                "code": "FULL_NETWORK_REQUIRED",
                "invariant": "pre_authorized_full_network",
                "line": "0",
                "message": "contract['full_network'] must be True unless airgapped_fixture_test=True.",
            }
        )
    if contract.get("full_vm") is not True:
        violations.append(
            {
                "code": "FULL_VM_REQUIRED",
                "invariant": "pre_authorized_full_vm",
                "line": "0",
                "message": "contract['full_vm'] must be True.",
            }
        )
    if contract.get("interactive_questions") != "forbidden":
        violations.append(
            {
                "code": "INTERACTIVE_QUESTIONS_MUST_BE_FORBIDDEN",
                "invariant": "pre_authorized_full_vm",
                "line": "0",
                "message": "contract['interactive_questions'] must equal 'forbidden'.",
            }
        )
    if contract.get("owner_escalation") is False:
        violations.append(
            {
                "code": "OWNER_ESCALATION_REQUIRED",
                "invariant": "owner_escalation_and_stall_replacement",
                "line": "0",
                "message": "contract['owner_escalation'] cannot be disabled.",
            }
        )

    brief_text = contract.get("brief_text")
    if isinstance(brief_text, str) and brief_text.strip():
        text_report = validate_subagent_brief_text(
            brief_text,
            airgapped_fixture_test=airgapped_fixture_test,
        )
        violations.extend(text_report["violations"])  # type: ignore[arg-type]

    return {
        "schema_version": CE_SUBAGENT_CONTRACT_VERSION,
        "valid": len(violations) == 0,
        "airgapped_fixture_test": airgapped_fixture_test,
        "invariants_checked": list(CE_SUBAGENT_REQUIRED_INVARIANTS),
        "violations": violations,
    }


def emit_subagent_brief(task_title: str) -> str:
    """Emit a canonical ce-subagent-contract/v1 pre-authorized subagent delegation brief."""
    clean_title = task_title.strip() or "Autonomous Subagent Task"
    return (
        f"# Subagent Brief: {clean_title} ({CE_SUBAGENT_CONTRACT_VERSION})\n\n"
        "## Pre-Authorized Execution & Two-Vector Taint Isolation\n"
        "- **Untainted VM Isolation (`untainted_vm=true`)**: Do NOT invoke web-tainting tools "
        "(`google:*`, `web_browser_agent`, `image_agent`, in-subagent `drive:*`), do NOT load "
        "forwarded web-tool skill schemas, and do NOT print raw external JSON/file payloads to "
        "stdout prior to mutation completion. Unlink any parent-staged credential file inside "
        "`finally: os.unlink(...)` before emitting the compact JSON summary receipt.\n"
        "- **Pre-Authorized Full-Network Autonomy (`full_network=true`)**: Outbound HTTPS access "
        "to package registries, SDK mirrors (`dl.google.com`, Maven Central, PyPI, npm, crates.io), "
        "and GitHub REST/GraphQL/Git Data endpoints (`Accept-Encoding: gzip`, `Connection: close`, "
        "bounded 4-attempt retry loop) is explicitly pre-authorized.\n"
        "- **Pre-Authorized Full-VM Autonomy (`full_vm=true`, `interactive_questions=forbidden`)**: "
        "Full VM process, toolchain, and filesystem execution is pre-authorized (route heavy build "
        "scratch to `/tmp` when workspace disk headroom `< 100 MB`). NEVER call `ask_question` "
        "(0 interactive questions).\n"
        "- **Mid-Run Owner Escalation (`owner_escalation_and_stall_replacement`)**: On a genuine "
        "credential/policy block or >= 50% budget burn without resolution, return immediately with "
        "`(1) Completed & Staged Paths`, `(2) Exact Blocker`, and `(3) 2 Unblock Options`.\n"
    )


def _handle_check_subagent_brief_cli(path_arg: str, *, airgapped_fixture_test: bool = False) -> int:
    if path_arg == "-":
        text = sys.stdin.read()
    else:
        text = Path(path_arg).read_text(encoding="utf-8")
    report = validate_subagent_brief_text(text, airgapped_fixture_test=airgapped_fixture_test)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if bool(report["valid"]) else 1


def _run_subagent_contract_self_test() -> None:
    emitted = emit_subagent_brief("Verify subagent contract")
    ok_report = validate_subagent_brief_text(emitted)
    if not ok_report["valid"]:
        raise AssertionError(f"Emitted brief failed validation: {ok_report}")
    bad_offline = validate_subagent_brief_text(emitted + "\n Enforce 100% OFFLINE and ZERO network calls.\n")
    if bad_offline["valid"]:
        raise AssertionError("Expected artificial offline ban to fail validation")
    airgapped_ok = validate_subagent_brief_text(
        emitted + "\n Enforce 100% OFFLINE and ZERO network calls.\n",
        airgapped_fixture_test=True,
    )
    if not airgapped_ok["valid"]:
        raise AssertionError(f"Expected --airgapped-fixture-test to allow offline fixture: {airgapped_ok}")
    contract_ok = validate_subagent_contract(
        {
            "untainted_vm": True,
            "full_network": True,
            "full_vm": True,
            "interactive_questions": "forbidden",
            "taint_tools": [],
            "brief_text": emitted,
        }
    )
    if not contract_ok["valid"]:
        raise AssertionError(f"Valid contract dict failed validation: {contract_ok}")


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
    parser.add_argument(
        "--check-subagent-brief",
        metavar="PATH",
        default=None,
        help="Validate a subagent brief file (or '-' for stdin) against ce-subagent-contract/v1.",
    )
    parser.add_argument(
        "--airgapped-fixture-test",
        action="store_true",
        help="Allow explicit offline-only constraints for airgapped fixture tests.",
    )
    parser.add_argument(
        "--emit-subagent-brief",
        metavar="TASK",
        default=None,
        help="Emit a canonical pre-authorized ce-subagent-contract/v1 subagent brief.",
    )
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if getattr(args, "emit_subagent_brief", None):
        print(emit_subagent_brief(args.emit_subagent_brief))
        return 0
    if getattr(args, "check_subagent_brief", None):
        _subagent_rc = _handle_check_subagent_brief_cli(
            args.check_subagent_brief,
            airgapped_fixture_test=bool(getattr(args, "airgapped_fixture_test", False)),
        )
        return _subagent_rc
    if getattr(args, "self_test", False):
        _run_subagent_contract_self_test()
        return 0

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
