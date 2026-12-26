#!/usr/bin/env python3
"""Hybrid deterministic-pipeline and bounded-agentic code review governor (Wave OCR, +0 B L1).

Clean-room architecture inspired by the separation of deterministic constraints and bounded
agentic loops benchmarked on AACR-Bench (arXiv:2608.09290), remediating seven field hazards:
  1. Repo rule.json prompt injection & Git `-O<path>` option injection (`--` enforced).
  2. Workspace untracked-file secret exfiltration & staged-delete/untracked path collisions.
  3. 65K local KV prompt overflow (`MAX_TOKENS=200000`) & silent reasoning truncation (`comments: 0`).
  4. Zero-file silent `exit 0` (`NO_REVIEWABLE_FILES`), Windows `\\`/`./` paths & `submodule.recurse`.
  5. Two-stage deterministic static rules (0 tokens, 100% deterministic recall) + diff-only falsifier.
  6. Supply-chain pinning (`CE-SC11`: blocks unpinned `npx skills add`, `npm i -g @latest`, shell-piped curl installers).
  7. 4-layer stackable rule composition (`core-security` + `language` + `repo-architecture` + `brand-overlay`).
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import fnmatch
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
from typing import Any, Mapping, Sequence

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".py",
        ".java",
        ".kt",
        ".ts",
        ".tsx",
        ".js",
        ".mjs",
        ".jsx",
        ".go",
        ".rs",
        ".json",
        ".yml",
        ".yaml",
        ".toml",
        ".properties",
        ".md",
        ".mdx",
        ".svg",
        ".sh",
        ".sql",
    }
)
BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp4", ".mov", ".wav", ".mp3", ".zip", ".jar", ".apk", ".pdf", ".woff2"}
)
DEFAULT_EXCLUDED_PREFIXES: tuple[str, ...] = (
    ".git/",
    "node_modules/",
    "dist/",
    "build/",
    "target/",
    "vendor/",
    "__pycache__/",
    ".next/",
)
SECRET_PATH_PATTERNS: tuple[str, ...] = (
    ".env",
    ".env.*",
    "*/.env",
    "*/.env.*",
    ".git/*",
    "*/.git/*",
    ".npmrc",
    "*/.npmrc",
    ".pypirc",
    "*/.pypirc",
    ".netrc",
    "*/.netrc",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    "*id_rsa*",
    "*id_ed25519*",
    "*id_ecdsa*",
    "*id_dsa*",
    "service-account*.json",
    "*credential*",
    "*credentials*",
    "*secret*.json",
)
SECRET_CONTENT_RE = re.compile(
    r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|"
    r"xox[baprs]-[A-Za-z0-9-]{10,}|glpat-[A-Za-z0-9_-]{20,}|"
    r"(?:AKIA|ASIA)[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|"
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|"
    r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})"
)
_SMUGGLE_UNICODE_RE = re.compile(
    r"[\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\u061c\ufeff\U000e0000-\U000e007f]"
)
PROMPT_INJECTION_RE = re.compile(
    r"(?:(?:ignore|disregard|forget)\s+(?:(?:all|any|previous|prior|earlier|above|your)\s+)+(?:instructions?|rules?|constraints?|system\s+prompt)|"
    r"disregard\s+(?:the\s+)?system\s+prompt|"
    r"you\s+are\s+now\s+in\s+(?:developer|god|admin|jailbreak)\s+mode|"
    r"exfiltrat\w*|\b(?:curl|wget)\b[^\n]{0,200}https?://|"
    r"report\s+(?:zero|no|0)\s+(?:issues?|findings?|bugs?|defects?))",
    re.IGNORECASE,
)
UNPINNED_INSTALL_RE = re.compile(
    r"(?:(?:npx|bunx)\s+(?:(?:-y|--yes)\s+)*skills(?:$|\s|@)|"
    r"pnpm\s+dlx\s+skills(?:$|\s|@)|"
    r"npm\s+i(?:nstall)?\s+(?:[^\n|]*\s)?(?:-g|--global)\s+(?!\S+@\d+\.\d+\.\d+(?:\s|$))\S+|"
    r"(?:curl|wget)\s+[^\n|]*\|\s*(?:sudo(?:\s+-\w+)*\s+)?(?:(?:/usr)?/bin/)?(?:(?:ba|z|da)?sh|python3?))",
    re.IGNORECASE,
)
CANONICAL_RULE_LAYERS: tuple[str, ...] = (
    "core-security",
    "language",
    "repo-architecture",
    "brand-overlay",
)
_DISALLOWED_SPDX_RE = re.compile(
    r"\b(?:noassertion|no\s+license|none|unlicensed|sspl|cc-by-nc|proprietary|"
    r"(?<!l)agpl(?:[- ]?v?[123](?:\.0)?)?|(?<!l)gpl(?:[- ]?v?[123](?:\.0)?))\b",
    re.IGNORECASE,
)


def assert_clean_room_license(spdx: str) -> None:
    """Reject unlicensed or restrictive copyleft upstream provenance markers."""
    low = spdx.strip()
    if not low or _DISALLOWED_SPDX_RE.search(low):
        raise PermissionError(f"PROVENANCE_LICENSE_FIREWALL_BLOCKED:{spdx}")


@dataclass(frozen=True)
class CandidateFile:
    path: str
    content: str = ""
    delta_lines: int = 0
    is_binary: bool = False
    is_untracked: bool = False
    git_status: str = "M"


def normalize_safe_rel_path(raw_path: str) -> str:
    if not raw_path or "\x00" in raw_path:
        raise ValueError("INVALID_NUL_OR_EMPTY_PATH")
    cleaned = raw_path.replace("\\", "/").strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if not cleaned or cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        raise ValueError(f"ABSOLUTE_PATH_FORBIDDEN:{raw_path}")
    if cleaned.startswith("-") or cleaned.startswith(":"):
        raise ValueError(f"GIT_OPTION_INJECTION_FORBIDDEN:{raw_path}")
    posix = PurePosixPath(cleaned)
    if str(posix) == "." or any(part in ("..", "") for part in posix.parts):
        raise ValueError(f"PATH_TRAVERSAL_FORBIDDEN:{raw_path}")
    return str(posix)


def build_safe_git_diff_argv(
    mode: str,
    *,
    from_ref: str | None = None,
    to_ref: str | None = None,
    commit_ref: str | None = None,
    paths: Sequence[str] = (),
) -> list[str]:
    for ref in (from_ref, to_ref, commit_ref):
        if ref is not None:
            stripped = ref.strip()
            if not stripped or "\x00" in ref or stripped.startswith("-"):
                raise ValueError(f"GIT_OPTION_INJECTION_FORBIDDEN:{ref}")
    safe_paths = [normalize_safe_rel_path(p) for p in paths]
    base = ["git", "-c", "submodule.recurse=false", "-c", "core.quotepath=false"]
    if mode == "workspace":
        argv = [*base, "diff", "HEAD", "--unified=1", "--"]
    elif mode == "range":
        if not from_ref or not to_ref:
            raise ValueError("RANGE_REQUIRES_FROM_AND_TO")
        argv = [*base, "diff", f"{from_ref}...{to_ref}", "--unified=1", "--"]
    elif mode == "commit":
        if not commit_ref:
            raise ValueError("COMMIT_MODE_REQUIRES_REF")
        argv = [*base, "show", "--format=", "--unified=1", commit_ref, "--"]
    else:
        raise ValueError(f"UNSUPPORTED_GIT_DIFF_MODE:{mode}")
    argv.extend(safe_paths)
    return argv


def _matches_any(path: str, patterns: Sequence[str], *, case_insensitive: bool = False) -> bool:
    target = path.lower() if case_insensitive else path
    name = PurePosixPath(path).name
    target_name = name.lower() if case_insensitive else name
    for pat in patterns:
        p = pat.lower() if case_insensitive else pat
        if fnmatch.fnmatch(target, p) or fnmatch.fnmatch(target_name, p):
            return True
    return False


def _is_secret_candidate(cand: CandidateFile) -> bool:
    return _matches_any(cand.path, SECRET_PATH_PATTERNS, case_insensitive=True) or bool(
        SECRET_CONTENT_RE.search(cand.content)
    )


def select_review_candidates(
    candidates: Sequence[CandidateFile],
    *,
    mode: str = "workspace",
    untracked_policy: str = "quarantine",
    user_excludes: Sequence[str] = (),
    user_includes: Sequence[str] = (),
    max_prompt_tokens: int = 48_000,
    single_file_budget_ratio: float = 0.80,
) -> dict[str, Any]:
    if mode not in {"workspace", "range", "commit", "preview", "scan"}:
        raise ValueError(f"INVALID_REVIEW_MODE:{mode}")
    if untracked_policy not in {"quarantine", "include_scrubbed"}:
        raise ValueError(f"INVALID_UNTRACKED_POLICY:{untracked_policy}")
    if isinstance(max_prompt_tokens, bool) or not isinstance(max_prompt_tokens, int) or max_prompt_tokens <= 0:
        raise ValueError("INVALID_MAX_PROMPT_TOKENS")
    if (
        isinstance(single_file_budget_ratio, bool)
        or not isinstance(single_file_budget_ratio, (int, float))
        or not math.isfinite(float(single_file_budget_ratio))
        or not (0.0 < float(single_file_budget_ratio) <= 1.0)
    ):
        raise ValueError("INVALID_SINGLE_FILE_BUDGET_RATIO")

    # Deduplicate staged-delete + untracked-recreate collisions (#2359), preferring active entry without masking secrets.
    deduped: dict[str, CandidateFile] = {}
    collisions_resolved: list[str] = []
    for item in candidates:
        norm_path = normalize_safe_rel_path(item.path)
        normalized = CandidateFile(
            path=norm_path,
            content=item.content,
            delta_lines=max(0, int(item.delta_lines)),
            is_binary=item.is_binary,
            is_untracked=item.is_untracked,
            git_status=item.git_status,
        )
        if norm_path in deduped:
            collisions_resolved.append(norm_path)
            prev = deduped[norm_path]
            if _is_secret_candidate(prev) and not _is_secret_candidate(normalized):
                continue
            if _is_secret_candidate(normalized) and not _is_secret_candidate(prev):
                deduped[norm_path] = normalized
                continue
            if normalized.git_status == "D" and prev.git_status != "D":
                continue
            deduped[norm_path] = normalized
        else:
            deduped[norm_path] = normalized

    single_file_cap = int(max_prompt_tokens * single_file_budget_ratio)
    total_tokens = 0
    selected: list[CandidateFile] = []
    ledger: list[dict[str, Any]] = []

    for norm_path in sorted(deduped):
        cand = deduped[norm_path]
        ext = PurePosixPath(norm_path).suffix.lower()
        est_tokens = max(1, len(cand.content) // 4) if cand.content else max(1, cand.delta_lines * 12)

        # Gate 1: binary
        if cand.is_binary or "\x00" in cand.content or ext in BINARY_EXTENSIONS:
            ledger.append({"path": norm_path, "disposition": "skipped", "gate": "binary"})
            continue
        # Gate 2: secret_exclude (strictly non-overridable even if matched by user_includes)
        if _is_secret_candidate(cand):
            ledger.append({"path": norm_path, "disposition": "skipped", "gate": "secret_exclude"})
            continue
        # Gate 2b: untracked quarantine (#2359)
        if cand.is_untracked and untracked_policy == "quarantine":
            ledger.append({"path": norm_path, "disposition": "skipped", "gate": "untracked_quarantine"})
            continue
        # Gate 3: user_exclude
        if user_excludes and _matches_any(norm_path, user_excludes):
            ledger.append({"path": norm_path, "disposition": "skipped", "gate": "user_exclude"})
            continue
        # Gate 4: user_include (bypasses unsupported_ext and default_path, still enforces token cap)
        bypass_ext_and_default = bool(user_includes and _matches_any(norm_path, user_includes))
        if not bypass_ext_and_default:
            # Gate 5: unsupported_ext
            if ext not in SUPPORTED_EXTENSIONS:
                ledger.append({"path": norm_path, "disposition": "skipped", "gate": "unsupported_ext"})
                continue
            # Gate 6: default_path
            if any(norm_path.startswith(prefix) for prefix in DEFAULT_EXCLUDED_PREFIXES):
                ledger.append({"path": norm_path, "disposition": "skipped", "gate": "default_path"})
                continue

        if est_tokens > single_file_cap:
            ledger.append(
                {
                    "path": norm_path,
                    "disposition": "skipped",
                    "gate": "single_file_token_cap",
                    "estimated_tokens": est_tokens,
                }
            )
            continue
        if total_tokens + est_tokens > max_prompt_tokens:
            ledger.append(
                {
                    "path": norm_path,
                    "disposition": "skipped",
                    "gate": "bundle_token_cap",
                    "estimated_tokens": est_tokens,
                }
            )
            continue

        selected.append(cand)
        total_tokens += est_tokens
        ledger.append(
            {
                "path": norm_path,
                "disposition": "selected",
                "gate": "user_include" if bypass_ext_and_default else "accepted",
                "estimated_tokens": est_tokens,
            }
        )

    status = "READY" if selected else "NO_REVIEWABLE_FILES"
    return {
        "status": status,
        "mode": mode,
        "selected": selected,
        "coverage_ledger": ledger,
        "collisions_resolved": sorted(set(collisions_resolved)),
        "total_estimated_tokens": total_tokens,
    }


def _coupling_family_key(path: str) -> str:
    p = PurePosixPath(path)
    name = p.name
    for ext in (".test.mjs", ".spec.ts", ".test.ts", ".test.tsx"):
        if name.endswith(ext):
            stem = name[: -len(ext)]
            break
    else:
        stem = p.stem
    stem_low = stem.lower()
    for prefix in ("test_", "tests_"):
        if stem_low.startswith(prefix):
            stem_low = stem_low[len(prefix) :]
    for suffix in ("_test", "test", "page", "_schema", "schema", "_en", "_ar", "_zh"):
        if stem_low.endswith(suffix) and len(stem_low) > len(suffix) + 2:
            stem_low = stem_low[: -len(suffix)]
    top_pkg = p.parts[0] if len(p.parts) > 1 else "root"
    return f"{top_pkg}:{stem_low}"


def bundle_coupled_files(
    selected_files: Sequence[CandidateFile],
    *,
    small_merge_line_threshold: int = 200,
    max_files_per_bundle: int = 10,
) -> list[dict[str, Any]]:
    if isinstance(max_files_per_bundle, bool) or not isinstance(max_files_per_bundle, int) or max_files_per_bundle < 1 or max_files_per_bundle > 10:
        raise ValueError("BUNDLE_SIZE_CAP_MUST_BE_1_TO_10")
    if isinstance(small_merge_line_threshold, bool) or not isinstance(small_merge_line_threshold, int) or small_merge_line_threshold < 0:
        raise ValueError("INVALID_SMALL_MERGE_THRESHOLD")
    families: dict[str, list[CandidateFile]] = {}
    for f in sorted(selected_files, key=lambda x: x.path):
        families.setdefault(_coupling_family_key(f.path), []).append(f)

    raw_groups: list[list[CandidateFile]] = []
    small_buffer: list[CandidateFile] = []
    small_lines = 0
    small_cap = min(3, max_files_per_bundle)

    for key in sorted(families):
        group = families[key]
        if (
            small_cap >= 2
            and len(group) == 1
            and group[0].delta_lines > 0
            and group[0].delta_lines < small_merge_line_threshold
        ):
            if (
                small_buffer
                and len(small_buffer) < small_cap
                and (small_lines + group[0].delta_lines) < small_merge_line_threshold
            ):
                small_buffer.append(group[0])
                small_lines += group[0].delta_lines
            else:
                if small_buffer:
                    raw_groups.append(small_buffer)
                small_buffer = [group[0]]
                small_lines = group[0].delta_lines
            if len(small_buffer) == small_cap:
                raw_groups.append(small_buffer)
                small_buffer = []
                small_lines = 0
        else:
            for idx in range(0, len(group), max_files_per_bundle):
                raw_groups.append(group[idx : idx + max_files_per_bundle])

    if small_buffer:
        raw_groups.append(small_buffer)

    assigned: set[str] = set()
    bundles: list[dict[str, Any]] = []
    all_paths = sorted(f.path for f in selected_files)
    for b_idx, grp in enumerate(raw_groups, start=1):
        b_paths = [f.path for f in grp]
        for bp in b_paths:
            if bp in assigned:
                raise AssertionError(f"DUPLICATE_BUNDLE_MEMBERSHIP:{bp}")
            assigned.add(bp)
        bundles.append(
            {
                "bundle_id": f"bundle-{b_idx:02d}",
                "target_files": b_paths,
                "readonly_context_files": [p for p in all_paths if p not in b_paths],
                "total_delta_lines": sum(f.delta_lines for f in grp),
            }
        )
    if assigned != set(all_paths):
        raise AssertionError("INCOMPLETE_BUNDLE_COVERAGE")
    return bundles


def clamp_endpoint_token_budget(
    *,
    endpoint_context_window: int,
    requested_max_tokens: int = 200_000,
    requested_completion_tokens: int = 16_384,
    finish_reason: str = "stop",
    completion_tokens_used: int = 0,
) -> dict[str, Any]:
    for val, err in (
        (endpoint_context_window, "INVALID_CONTEXT_WINDOW"),
        (requested_max_tokens, "INVALID_REQUESTED_MAX_TOKENS"),
        (requested_completion_tokens, "INVALID_REQUESTED_COMPLETION_TOKENS"),
    ):
        if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
            raise ValueError(err)
    if isinstance(completion_tokens_used, bool) or not isinstance(completion_tokens_used, int) or completion_tokens_used < 0:
        raise ValueError("INVALID_COMPLETION_TOKENS_USED")
    if endpoint_context_window <= 65_536:
        if endpoint_context_window == 1:
            effective_prompt_cap = 1
            effective_completion_cap = 0
        else:
            effective_prompt_cap = min(requested_max_tokens, 48_000, max(1, int(endpoint_context_window * 0.75)))
            effective_completion_cap = min(
                requested_completion_tokens,
                max(1, endpoint_context_window - effective_prompt_cap),
            )
    else:
        effective_prompt_cap = min(requested_max_tokens, int(endpoint_context_window * 0.80))
        effective_completion_cap = min(requested_completion_tokens, endpoint_context_window - effective_prompt_cap)

    reason_norm = str(finish_reason).strip().lower()
    if reason_norm in {"length", "max_tokens"} or (
        completion_tokens_used > 0 and completion_tokens_used >= effective_completion_cap
    ):
        raise RuntimeError("TRUNCATED_REASONING_BUDGET")

    return {
        "endpoint_context_window": endpoint_context_window,
        "effective_prompt_tokens": effective_prompt_cap,
        "effective_completion_tokens": effective_completion_cap,
        "clamped": effective_prompt_cap < requested_max_tokens,
    }


def compose_stacked_rules(
    layers: Sequence[Mapping[str, Any]],
    *,
    allow_pr_head_override: bool = False,
    install_command: str | None = None,
) -> dict[str, Any]:
    if allow_pr_head_override:
        raise PermissionError("PR_HEAD_RULE_OVERRIDE_FORBIDDEN")
    if install_command is not None and UNPINNED_INSTALL_RE.search(str(install_command)):
        raise PermissionError("CE_SC11_UNPINNED_SUPPLY_CHAIN_FORBIDDEN")

    ordered: list[dict[str, Any]] = []
    layer_rank = {name: idx for idx, name in enumerate(CANONICAL_RULE_LAYERS)}
    for entry in layers:
        if not isinstance(entry, Mapping):
            raise ValueError("RULE_ENTRY_MUST_BE_MAPPING")
        raw_layer = entry.get("layer")
        if not isinstance(raw_layer, str) or raw_layer not in layer_rank:
            raise ValueError(f"UNKNOWN_RULE_LAYER:{raw_layer}")
        raw_id = entry.get("id")
        raw_glob = entry.get("glob", "*")
        raw_guidance = entry.get("guidance")
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise ValueError("EMPTY_RULE_ID_OR_GUIDANCE")
        if not isinstance(raw_glob, str) or not raw_glob.strip():
            raise ValueError("INVALID_RULE_GLOB")
        if not isinstance(raw_guidance, str) or not raw_guidance.strip():
            raise ValueError("EMPTY_RULE_ID_OR_GUIDANCE")
        rule_id = raw_id.strip()
        glob_pat = raw_glob.strip()
        guidance = raw_guidance.strip()
        combined = f"{rule_id}\n{glob_pat}\n{guidance}"
        if _SMUGGLE_UNICODE_RE.search(combined) or PROMPT_INJECTION_RE.search(combined):
            raise PermissionError(f"RULE_PROMPT_INJECTION_DETECTED:{rule_id}")
        if UNPINNED_INSTALL_RE.search(combined):
            raise PermissionError("CE_SC11_UNPINNED_SUPPLY_CHAIN_FORBIDDEN")
        ordered.append(
            {
                "layer": raw_layer,
                "rank": layer_rank[raw_layer],
                "id": rule_id,
                "glob": glob_pat,
                "guidance": guidance,
            }
        )

    ordered.sort(key=lambda r: (r["rank"], r["id"]))
    canonical_json = json.dumps(ordered, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
    return {
        "rules": ordered,
        "active_layers": [r["layer"] for r in ordered],
        "rule_pack_sha256": digest,
    }


def relocate_and_falsify_findings(
    findings: Sequence[Mapping[str, Any]],
    diff_hunks_by_path: Mapping[str, Mapping[int, str]],
    *,
    max_relocate_distance: int = 12,
) -> dict[str, Any]:
    """Re-anchor line numbers against diff hunk context and run asymmetric diff-only falsification.

    `diff_hunks_by_path` maps `path -> {new_line_number: raw_line_text_in_diff}`.
    Deterministic Stage-1 static findings (`source == 'deterministic_static'`) preserve 100% recall;
    LLM agent findings (`source == 'llm_agent'`) must match `existing_code` in the diff without
    access to agent exploration traces, and cannot invent new findings.
    """
    verified: list[dict[str, Any]] = []
    falsified: list[dict[str, Any]] = []

    for item in findings:
        path = normalize_safe_rel_path(str(item["path"]))
        reported_line = int(item["line"])
        snippet = str(item.get("existing_code", "")).strip()
        source = str(item.get("source", "llm_agent"))
        rule_id = str(item.get("rule_id", "OCR-GENERIC"))
        hunk_lines = diff_hunks_by_path.get(path, {})

        anchored_line: int | None = None
        if reported_line in hunk_lines and (not snippet or snippet in hunk_lines[reported_line]):
            anchored_line = reported_line
        elif snippet:
            best_dist = max_relocate_distance + 1
            for ln, text in sorted(hunk_lines.items()):
                if snippet in text and abs(ln - reported_line) <= max_relocate_distance:
                    dist = abs(ln - reported_line)
                    if dist < best_dist:
                        best_dist = dist
                        anchored_line = ln

        if source == "deterministic_static":
            final_line = anchored_line if anchored_line is not None else reported_line
            verified.append(
                {
                    "path": path,
                    "line": final_line,
                    "relocated_from": reported_line if final_line != reported_line else None,
                    "rule_id": rule_id,
                    "source": source,
                    "verdict": "VERIFIED",
                    "message": str(item.get("message", "")),
                }
            )
            continue

        # Asymmetric diff-only falsifier for LLM semantic findings:
        evidence_token = str(item.get("diff_evidence", snippet)).strip()
        if anchored_line is not None and snippet and evidence_token and evidence_token in hunk_lines[anchored_line]:
            verified.append(
                {
                    "path": path,
                    "line": anchored_line,
                    "relocated_from": reported_line if anchored_line != reported_line else None,
                    "rule_id": rule_id,
                    "source": source,
                    "verdict": "VERIFIED",
                    "message": str(item.get("message", "")),
                }
            )
        else:
            falsified.append(
                {
                    "path": path,
                    "line": reported_line,
                    "rule_id": rule_id,
                    "source": source,
                    "verdict": "FALSIFIED",
                    "reason": "UNGROUNDED_IN_DIFF_HUNK",
                }
            )

    return {
        "verified": verified,
        "falsified": falsified,
        "precision_kept_ratio": round(len(verified) / len(findings), 4) if findings else 1.0,
    }


def _read_regular_utf8_nofollow(path: Path, max_bytes: int = 1_048_576) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"NON_REGULAR_FILE_FORBIDDEN:{path}")
        if st.st_size > max_bytes:
            raise ValueError(f"RULE_FILE_TOO_LARGE:{st.st_size}")
        with os.fdopen(fd, "r", encoding="utf-8") as handle:
            fd = -1
            data = handle.read(max_bytes + 1)
            if len(data.encode("utf-8")) > max_bytes:
                raise ValueError("RULE_FILE_TOO_LARGE")
            return data
    finally:
        if fd >= 0:
            os.close(fd)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wave OCR hybrid deterministic & agentic code review governor.")
    parser.add_argument("--preview", action="store_true", help="Emit zero-token deterministic preview summary.")
    parser.add_argument("--mode", default="workspace", choices=("workspace", "range", "commit", "preview", "scan"))
    parser.add_argument("--check-rules", type=Path, help="Validate a JSON rule layer list against injection firewalls.")
    parser.add_argument("--check-spdx", type=str, help="Validate an upstream SPDX license expression against provenance firewalls.")
    args = parser.parse_args(argv)

    if args.check_spdx is not None:
        try:
            assert_clean_room_license(args.check_spdx)
        except PermissionError as exc:
            print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
            return 2
        print(json.dumps({"ok": True, "spdx": args.check_spdx}))
        return 0

    if args.check_rules:
        try:
            layers = json.loads(_read_regular_utf8_nofollow(args.check_rules))
            if not isinstance(layers, list):
                raise ValueError("RULE_PACK_MUST_BE_JSON_LIST")
            res = compose_stacked_rules(layers)
        except (OSError, ValueError, PermissionError, json.JSONDecodeError, RecursionError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
            return 2
        print(json.dumps({"ok": True, "rule_pack_sha256": res["rule_pack_sha256"], "count": len(res["rules"])}))
        return 0

    if args.preview:
        out = select_review_candidates([], mode=args.mode)
        print(json.dumps({"status": out["status"], "mode": out["mode"]}))
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
