#!/usr/bin/env python3
"""Clean-room Meta Astryx agent-design governor for Chaos Engine (+0 B L1).

Provides progressive CLI disclosure envelopes (brief/compact/full/dense with meta.answeredBy),
append-only ERR_* codes with deterministic Levenshtein suggestions, supply-chain & remote-MCP
firewalling, concern-routed spec diff resolution (specs_for_diff), INV15/DEC-29 3-generation
PR review attribution, Check-17 anti-slop auditing, and 5-axis Vibe-Eval scoring.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
import math
from pathlib import PurePath
import re
import shlex
from typing import Any, Mapping, Sequence
from urllib.parse import unquote

API_VERSION = 1
L1_BUDGET_BYTES = 7083

APPEND_ONLY_ERROR_CODES: tuple[str, ...] = (
    "ERR_UNKNOWN",
    "ERR_UNKNOWN_COMPONENT",
    "ERR_INVALID_DETAIL",
    "ERR_BASE_CAPABILITY",
    "ERR_UNSCOPED_PACKAGE_SQUAT",
    "ERR_PLACEHOLDER_BOOTSTRAP_PKG",
    "ERR_HOSTED_MCP_FORBIDDEN",
    "ERR_UNRECOGNIZED_MCP_TRANSPORT",
    "ERR_L1_BUDGET_CLOBBER_FORBIDDEN",
)

VALID_DETAIL_TIERS: frozenset[str] = frozenset({"brief", "compact", "full"})
BOOTSTRAP_OR_UNPUBLISHED_PKGS: frozenset[str] = frozenset({
    "@astryxdesign/charts",
    "@astryxdesign/vega",
    "@astryxdesign/lab",
    "@astryxdesign/theme-probe",
    "theme-probe",
})
BANNED_SLOP_WORDS: tuple[str, ...] = (
    "seamless",
    "leverage",
    "utilize",
    "delve",
    "elevate",
    "unlock",
    "empower",
    "cutting-edge",
    "effortless",
)
_NOT_ONLY_RE = re.compile(r"\bnot\s+only\b[\s\S]{1,120}\bbut\s+also\b", re.IGNORECASE)
_SHELL_SPLIT_RE = re.compile(r"(?:&&|\|\||[;\n|])")
_PKG_FLAGS: frozenset[str] = frozenset({"-p", "--package"})
_CALL_FLAGS: frozenset[str] = frozenset({"-c", "--call"})
_OTHER_VALUE_FLAGS: frozenset[str] = frozenset({
    *(f"--{name}" for name in ("registry", "prefix", "userconfig", "cache", "workspace", "cwd")),
    "-w",
})
_SHELL_BINS: frozenset[str] = frozenset({"sh", "bash", "dash", "zsh"})


def _levenshtein(a: str, b: str) -> int:
    s1, s2 = a.lower(), b.lower()
    if s1 == s2:
        return 0
    if not s1:
        return len(s2)
    if not s2:
        return len(s1)
    prev = list(range(len(s2) + 1))
    for i, c1 in enumerate(s1, start=1):
        cur = [i]
        for j, c2 in enumerate(s2, start=1):
            cost = 0 if c1 == c2 else 1
            cur.append(min(cur[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = cur
    return prev[-1]


def _require_non_bool_int(value: Any, name: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value


def _strip_dot_slash(path: str) -> str:
    norm = str(path).replace("\\", "/").strip()
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def format_cli_envelope(
    type_name: str,
    data: Any,
    *,
    cli_ver: str = "0.7.36-cleanroom",
    core_ver: str = "2.0.0",
    copy_source: str = "addons/design-skills",
) -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "type": str(type_name),
        "data": data,
        "meta": {
            "answeredBy": {
                "cli": str(cli_ver),
                "core": str(core_ver),
                "copy": str(copy_source),
            }
        },
    }


def format_error_envelope(
    code: str,
    error: str,
    *,
    candidates: Sequence[str] = (),
    query: str = "",
    max_suggestions: int = 3,
) -> dict[str, Any]:
    norm_code = code if code in APPEND_ONLY_ERROR_CODES else "ERR_UNKNOWN"
    suggestions: list[str] = []
    q = (query or "").strip()
    if q and candidates and max_suggestions > 0:
        ranked = sorted(
            ((_levenshtein(q, cand), cand) for cand in candidates if cand),
            key=lambda item: (item[0], item[1]),
        )
        threshold = max(3, len(q) // 2 + 1)
        suggestions = [cand for dist, cand in ranked if dist <= threshold][:max_suggestions]
    return {
        "apiVersion": API_VERSION,
        "ok": False,
        "code": norm_code,
        "error": str(error),
        "suggestions": suggestions,
    }


def project_component_doc(
    doc: Mapping[str, Any],
    *,
    detail: str = "compact",
    dense: bool = False,
) -> dict[str, Any]:
    tier = (detail or "").strip().lower()
    if tier not in VALID_DETAIL_TIERS:
        return format_error_envelope(
            "ERR_INVALID_DETAIL",
            f"Unsupported detail tier {detail!r}; expected brief, compact, or full.",
        )
    name = str(doc.get("name") or "")
    if not name:
        return format_error_envelope("ERR_UNKNOWN_COMPONENT", "Component name missing.")
    props = copy.deepcopy(list(doc.get("props") or ()))
    tokens = copy.deepcopy(list(doc.get("tokens") or ()))
    if tier == "brief":
        projected: dict[str, Any] = {
            "name": name,
            "summary": str(doc.get("summary") or ""),
            "propCount": len(props),
        }
    elif tier == "compact":
        projected = {
            "name": name,
            "summary": str(doc.get("summary") or ""),
            "importPath": str(doc.get("importPath") or ""),
            "props": props,
            "tokens": tokens,
            "a11y": str(doc.get("a11y") or ""),
        }
    else:
        projected = copy.deepcopy(dict(doc))
        if dense:
            projected.pop("examples", None)
    if dense:
        projected = {k: v for k, v in projected.items() if v not in ("", [], {}, None)}
    return format_cli_envelope(f"component.{tier}", projected)


def _norm_bin(token: str) -> str:
    name = PurePath(token).name.lower()
    for ext in (".cmd", ".exe", ".bat"):
        if name.endswith(ext):
            name = name[: -len(ext)]
    return name


def _is_squat_pkg(pkg: str) -> bool:
    p = pkg.strip().lower()
    return p == "astryx" or p.startswith("astryx@")


def _split_shell_segments(cmd_str: str) -> list[list[str]]:
    segments: list[list[str]] = []
    for raw_seg in _SHELL_SPLIT_RE.split(cmd_str):
        seg = raw_seg.strip()
        if not seg:
            continue
        try:
            parts = shlex.split(seg)
        except ValueError:
            parts = seg.split()
        # Strip leading env wrappers and VAR=val prefixes.
        idx = 0
        while idx < len(parts):
            head = _norm_bin(parts[idx])
            if head == "env":
                idx += 1
                continue
            if "=" in parts[idx] and not parts[idx].startswith("-"):
                idx += 1
                continue
            break
        if idx < len(parts):
            segments.append(parts[idx:])
    return segments


def _find_subcmd_start(tokens: Sequence[str], valid_subs: set[str]) -> tuple[str, int] | None:
    idx = 1
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "--":
            return None
        if tok in _OTHER_VALUE_FLAGS or tok == "-C":
            idx += 2
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        sub = tok.lower()
        if sub in valid_subs:
            return sub, idx + 1
        return None
    return None


def _has_unscoped_astryx_squat(tokens: Sequence[str], depth: int = 0) -> str | None:
    if depth > 4 or not tokens:
        return None
    head = _norm_bin(tokens[0])
    if head in _SHELL_BINS:
        for i in range(1, len(tokens)):
            tok = tokens[i]
            if tok in _CALL_FLAGS and i + 1 < len(tokens):
                for seg in _split_shell_segments(tokens[i + 1]):
                    hit = _has_unscoped_astryx_squat(seg, depth + 1)
                    if hit:
                        return hit
                break
            if tok.startswith("-c") and len(tok) > 2:
                for seg in _split_shell_segments(tok[2:]):
                    hit = _has_unscoped_astryx_squat(seg, depth + 1)
                    if hit:
                        return hit
                break
        return None

    start_idx: int | None = None
    label = head
    if head in {"npx", "pnpx", "bunx"} and len(tokens) >= 2:
        start_idx = 1
    elif head == "pnpm":
        found = _find_subcmd_start(tokens, {"dlx"})
        if found:
            sub, start_idx = found
            label = f"pnpm {sub}"
    elif head == "npm":
        found = _find_subcmd_start(tokens, {"exec", "x"})
        if found:
            sub, start_idx = found
            label = f"npm {sub}"
    elif head == "yarn":
        found = _find_subcmd_start(tokens, {"dlx"})
        if found:
            sub, start_idx = found
            label = f"yarn {sub}"
    if start_idx is None:
        return None

    pkg_specs: list[str] = []
    positional: list[str] = []
    call_cmds: list[str] = []
    idx = start_idx
    after_ddash = False
    while idx < len(tokens):
        tok = tokens[idx]
        low = tok.lower()
        if after_ddash:
            positional.append(low)
            break
        if tok == "--":
            after_ddash = True
            idx += 1
            continue
        if low.startswith(("--package=", "-p=")):
            pkg_specs.append(low.split("=", 1)[1])
            idx += 1
            continue
        if low in _PKG_FLAGS and idx + 1 < len(tokens):
            pkg_specs.append(tokens[idx + 1].lower())
            idx += 2
            continue
        if tok.startswith("-p") and len(tok) > 2:
            pkg_specs.append(tok[2:].lower())
            idx += 1
            continue
        if low.startswith(("--call=", "-c=")):
            call_cmds.append(tok.split("=", 1)[1])
            idx += 1
            continue
        if low in _CALL_FLAGS and idx + 1 < len(tokens):
            call_cmds.append(tokens[idx + 1])
            idx += 2
            continue
        if tok.startswith("-c") and len(tok) > 2:
            call_cmds.append(tok[2:])
            idx += 1
            continue
        if tok in _OTHER_VALUE_FLAGS or tok == "-C":
            idx += 2
            continue
        if tok.startswith("-"):
            idx += 1
            continue
        if not positional:
            positional.append(low)
        idx += 1

    # When explicit -p/--package is present, validate those packages instead of positional bin name.
    check_pkgs = pkg_specs if pkg_specs else positional
    for pkg in check_pkgs:
        if _is_squat_pkg(pkg):
            return f"Bare '{label} {pkg}' hits an unrelated third-party npm package; use '@astryxdesign/cli'."
    for cmd_str in call_cmds:
        for seg in _split_shell_segments(cmd_str):
            if seg and _is_squat_pkg(seg[0]):
                return f"Bare '{label} -c {seg[0]}' hits an unrelated third-party npm package; use '@astryxdesign/cli'."
            hit = _has_unscoped_astryx_squat(seg, depth + 1)
            if hit:
                return hit
    return None


def _is_forbidden_mcp_url(raw_url: Any) -> bool:
    if raw_url is None:
        return False
    if not isinstance(raw_url, str):
        return True
    cur = raw_url.strip()
    if not cur:
        return False
    for _ in range(10):
        nxt = unquote(cur)
        if nxt == cur:
            break
        cur = nxt
    else:
        if unquote(cur) != cur:
            return True
    return bool(cur.strip())


def audit_design_cli_and_mcp(
    cmd_argv: Sequence[str],
    packages: Mapping[str, str],
    mcp_config: Mapping[str, Any] | None = None,
    *,
    targets_root_l1_docs: bool = False,
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    tokens = [str(tok).strip() for tok in cmd_argv if str(tok).strip()]
    squat_msg = _has_unscoped_astryx_squat(tokens)
    if squat_msg:
        errors.append(format_error_envelope("ERR_UNSCOPED_PACKAGE_SQUAT", squat_msg))
    if targets_root_l1_docs:
        errors.append(
            format_error_envelope(
                "ERR_L1_BUDGET_CLOBBER_FORBIDDEN",
                f"Root AGENTS.md/CLAUDE.md/GEMINI.md injection forbidden; preserve {L1_BUDGET_BYTES} B L1 budget via addons/skills.",
            )
        )
    for pkg_name, ver in sorted(packages.items()):
        p_norm = str(pkg_name or "").strip().lower()
        v_clean = str(ver or "").strip()
        if p_norm in BOOTSTRAP_OR_UNPUBLISHED_PKGS or "0.0.0-bootstrap" in v_clean.lower():
            errors.append(
                format_error_envelope(
                    "ERR_PLACEHOLDER_BOOTSTRAP_PKG",
                    f"Package {pkg_name}@{v_clean} is a 0.0.0-bootstrap placeholder or unpublished internal package.",
                )
            )
    if mcp_config:
        if "url" in mcp_config and _is_forbidden_mcp_url(mcp_config.get("url")):
            errors.append(
                format_error_envelope(
                    "ERR_HOSTED_MCP_FORBIDDEN",
                    "Remote HTTP/WS/URL design MCP egress is forbidden; run project-pinned local stdio MCP.",
                )
            )
        if "transport" in mcp_config:
            transport = mcp_config["transport"]
            if not isinstance(transport, str) or transport != "stdio":
                errors.append(
                    format_error_envelope(
                        "ERR_UNRECOGNIZED_MCP_TRANSPORT",
                        f"Transport {transport!r} risks silent 0-tool exposure; only exact local 'stdio' is permitted.",
                    )
                )
    return errors


def resolve_concern_routed_specs(
    changed_paths: Sequence[str],
    global_claims: Mapping[str, Mapping[str, str]],
    component_specs: Mapping[str, str],
) -> dict[str, Any]:
    direct_owners: dict[str, str] = {}
    matched_global_claims: dict[str, dict[str, str]] = {}
    for raw_path in changed_paths:
        norm = _strip_dot_slash(raw_path)
        for prefix, spec_id in sorted(component_specs.items()):
            pref = _strip_dot_slash(prefix).rstrip("/")
            if pref and (norm == pref or norm.startswith(pref + "/")):
                direct_owners[norm] = spec_id
        for spec_name, trigger_map in sorted(global_claims.items()):
            for trigger_substr, claim_text in sorted(trigger_map.items()):
                if trigger_substr in norm:
                    matched_global_claims.setdefault(spec_name, {})[trigger_substr] = claim_text
    return {
        "directOwners": direct_owners,
        "matchedGlobalClaims": matched_global_claims,
        "exposedGlobalClaimCount": sum(len(v) for v in matched_global_claims.values()),
    }


def evaluate_pr_review_findings(
    findings: Sequence[Mapping[str, Any]],
    *,
    head_generation: int,
) -> dict[str, Any]:
    _require_non_bool_int(head_generation, "head_generation", 1)
    blocking: list[dict[str, Any]] = []
    non_blocking: list[dict[str, Any]] = []
    remedies: list[str] = []
    for item in findings:
        origin = str(item.get("attribution") or "introduced").strip().lower()
        entry = {
            "id": str(item.get("id") or ""),
            "attribution": origin,
            "remedy": str(item.get("remedy") or ""),
        }
        if origin == "introduced":
            blocking.append(entry)
            if entry["remedy"]:
                remedies.append(entry["remedy"])
        elif origin in {"pre_existing", "open_decision"}:
            non_blocking.append(entry)
        else:
            raise ValueError(f"Invalid INV15 attribution: {origin!r}")
    escalate = bool(blocking) and head_generation >= 3
    return {
        "headGeneration": head_generation,
        "passesGate": len(blocking) == 0,
        "blockingIntroduced": blocking,
        "nonBlocking": non_blocking,
        "preservedRemedies": remedies,
        "escalateToOwner": escalate,
    }


def audit_check17_anti_slop(text: str) -> list[str]:
    src = text or ""
    violations: list[str] = []
    if "\u2014" in src:
        violations.append("TYPO_EM_DASH_U2014")
    if any(ch in src for ch in ("\u201c", "\u201d", "\u2018", "\u2019")):
        violations.append("TYPO_CURLY_QUOTES")
    if "\u2026" in src:
        violations.append("TYPO_UNICODE_ELLIPSIS")
    low = src.lower()
    for word in BANNED_SLOP_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", low):
            violations.append(f"LEXICAL_SLOP:{word}")
    if _NOT_ONLY_RE.search(src):
        violations.append("RHETORIC_NOT_ONLY_BUT_ALSO")
    return violations


@dataclass(frozen=True)
class VibeScoreReceipt:
    decisions_per_element: float
    semantic_ratio: float
    escape_hatches: int
    composite_score: float
    passed: bool


def score_vibe_generation(
    *,
    decisions_per_element: float,
    token_uses: int,
    raw_value_uses: int,
    escape_hatches: int,
) -> VibeScoreReceipt:
    if (
        isinstance(decisions_per_element, bool)
        or not isinstance(decisions_per_element, (int, float))
        or not math.isfinite(decisions_per_element)
        or decisions_per_element < 0.0
    ):
        raise ValueError("decisions_per_element must be finite and >= 0")
    _require_non_bool_int(token_uses, "token_uses", 0)
    _require_non_bool_int(raw_value_uses, "raw_value_uses", 0)
    _require_non_bool_int(escape_hatches, "escape_hatches", 0)
    total_vals = max(1, token_uses + raw_value_uses)
    sem_ratio = round(token_uses / total_vals, 4)
    penalty = max(0.0, (decisions_per_element - 1.70) * 12.0) + escape_hatches * 5.0 + (1.0 - sem_ratio) * 40.0
    score = round(max(0.0, 100.0 - penalty), 2)
    passed = decisions_per_element <= 1.85 and sem_ratio >= 0.95 and escape_hatches == 0
    return VibeScoreReceipt(
        decisions_per_element=round(decisions_per_element, 3),
        semantic_ratio=sem_ratio,
        escape_hatches=escape_hatches,
        composite_score=score,
        passed=passed,
    )


def build_gap_report(
    *,
    exported_symbols: Sequence[str],
    import_paths: Sequence[str],
    vibe: VibeScoreReceipt,
    firewall_errors: Sequence[Mapping[str, Any]],
    slop_violations: Sequence[str],
) -> dict[str, Any]:
    return format_cli_envelope(
        "gap-report",
        {
            "exportedSymbolCount": len(set(exported_symbols)),
            "deduplicatedImportPaths": len(set(import_paths)),
            "l1BudgetBytes": L1_BUDGET_BYTES,
            "l1DeltaBytes": 0,
            "vibeScore": vibe.composite_score,
            "vibePassed": vibe.passed,
            "firewallErrorCount": len(firewall_errors),
            "antiSlopViolationCount": len(slop_violations),
        },
    )
