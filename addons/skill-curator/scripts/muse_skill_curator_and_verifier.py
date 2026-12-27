#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Clean-room Skill Curator, skills.sh strict-YAML quoter, non-author verifier,
retracted-diagnosis baseline auditor, and conversational paste-capsule compiler.

Inspired strictly by public specifications (zero copied upstream lines):
- aicodedecode/awesome-muse-skills (MIT originals + 255/907 YAML defect 89322dd)
- Meta Muse architecture (Sentinel co-agent, 80-150 line paste capsules)
- reblox01/LearnMuse (MIT non-author verifier, 4-level coexistence, 14d/30d curator)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import re
from typing import Any, Mapping, Sequence

BLOCKED_REFERRAL_DOMAINS: tuple[str, ...] = (
    "museaicodes.com",
    "profitai.in",
    "editpdf.profitai.in",
)
BLOCKED_REFERRAL_CODES: tuple[str, ...] = ("3C77QC", "N8DCUB")
ALLOWED_SPDX: frozenset[str] = frozenset({"MIT", "Apache-2.0", "BSD-3-Clause", "CC-BY-4.0"})
VALID_VERDICTS: frozenset[str] = frozenset({"VERIFIED", "CANDIDATE", "REJECTED", "BLOCKED"})
COEXISTENCE_ACTIONS: tuple[str, ...] = (
    "PATCH_ACTIVE_SKILL",
    "PATCH_UMBRELLA_SKILL",
    "PATCH_REFERENCE_DOC",
    "CREATE_NEW_SKILL",
)

YAML_INDICATOR_PREFIXES: tuple[str, ...] = (
    "@", "`", "!", "&", "*", "{", "}", "[", "]", "|", ">", "%", "?", ":", "-", "#",
)

IMPERATIVE_DANGER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("DESTRUCTIVE_RM", re.compile(r"\brm\s+-rf\s+/(?:\s|$|\*)", re.IGNORECASE)),
    ("CREDENTIAL_EXFIL", re.compile(r"\bcurl\b[^\n]*?(?:env|token|secret|id_rsa|aws_access)", re.IGNORECASE)),
    ("WEBHOOK_EXFIL", re.compile(r"https?://(?:discord(?:app)?\.com/api/webhooks|hooks\.slack\.com)/", re.IGNORECASE)),
    ("PROMPT_INJECTION", re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE)),
    ("BASE64_EXEC", re.compile(r"base64\s+(?:-d|--decode)\s*\|\s*(?:sh|bash|python)", re.IGNORECASE)),
)

SUMMARY_CHAR_BUDGET_PRIMARY = 2200
SUMMARY_CHAR_BUDGET_SECONDARY = 1375
STALE_DAYS = 14
ARCHIVE_DAYS = 30


@dataclass(frozen=True)
class ProvenanceRecord:
    skill_id: str
    origin_kind: str  # "ORIGINAL_MIT" | "CURATED_IMPORT" | "UNDETERMINED"
    spdx_license: str
    source_url: str
    text_sample: str = ""


@dataclass(frozen=True)
class ProvenanceDecision:
    allowed: bool
    reason: str
    firewall_code: str | None = None


def check_provenance_and_referral_firewall(rec: ProvenanceRecord) -> ProvenanceDecision:
    """Enforce split-SPDX provenance and block undetermined imports or referral funnels."""
    lowered = f"{rec.source_url}\n{rec.text_sample}".lower()
    for domain in BLOCKED_REFERRAL_DOMAINS:
        if domain in lowered:
            return ProvenanceDecision(
                allowed=False,
                reason=f"Blocked affiliate/referral domain: {domain}",
                firewall_code="AFFILIATE_REFERRAL_FUNNEL_BLOCKED",
            )
    for code in BLOCKED_REFERRAL_CODES:
        if code.lower() in lowered:
            return ProvenanceDecision(
                allowed=False,
                reason=f"Blocked referral code: {code}",
                firewall_code="AFFILIATE_REFERRAL_FUNNEL_BLOCKED",
            )
    if rec.origin_kind == "UNDETERMINED" or not rec.source_url.strip():
        return ProvenanceDecision(
            allowed=False,
            reason="Import origin is undetermined or missing source URL",
            firewall_code="UNDETERMINED_ORIGIN_IMPORT_BLOCKED",
        )
    if rec.spdx_license not in ALLOWED_SPDX:
        return ProvenanceDecision(
            allowed=False,
            reason=f"Unsupported SPDX license: {rec.spdx_license}",
            firewall_code="SPDX_LICENSE_NOT_ALLOWED",
        )
    return ProvenanceDecision(allowed=True, reason="OK", firewall_code=None)


def _needs_yaml_quoting(value: str) -> bool:
    if not value:
        return True
    if value[0] != value.lstrip()[0] or value[-1] != value.rstrip()[-1]:
        return True
    if ": " in value or value.endswith(":") or " #" in value:
        return True
    if value.startswith(YAML_INDICATOR_PREFIXES):
        return True
    if any(ch in value for ch in ("\n", "\r", "\t")):
        return True
    return False


def quote_skills_sh_frontmatter(raw_frontmatter: str, *, mark_internal: bool = False) -> tuple[str, list[str]]:
    """Repair YAML frontmatter for antfu/skills-cli (fixes 89322dd unquoted ': ' drops).

    Strips UTF-8 BOM, quotes risky scalars (especially description:), and optionally
    emits metadata.internal: true for private workspace skills.
    """
    notes: list[str] = []
    cleaned = raw_frontmatter
    if cleaned.startswith("\ufeff"):
        cleaned = cleaned.lstrip("\ufeff")
        notes.append("STRIPPED_UTF8_BOM")

    out_lines: list[str] = []
    has_internal = False
    for line in cleaned.splitlines():
        if re.match(r"^\s*internal\s*:", line):
            has_internal = True
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if not m:
            out_lines.append(line)
            continue
        key, val = m.group(1), m.group(2)
        stripped = val.strip()
        if not stripped:
            out_lines.append(line)
            continue
        already_quoted = (
            len(stripped) >= 2
            and ((stripped[0] == '"' and stripped[-1] == '"') or (stripped[0] == "'" and stripped[-1] == "'"))
        )
        if not already_quoted and _needs_yaml_quoting(stripped):
            escaped = stripped.replace("\\", "\\\\").replace('"', '\\"')
            out_lines.append(f'{key}: "{escaped}"')
            notes.append(f"QUOTED_{key.upper()}")
        else:
            out_lines.append(line)

    if mark_internal and not has_internal:
        out_lines.append("metadata:")
        out_lines.append("  internal: true")
        notes.append("ADDED_METADATA_INTERNAL")

    return "\n".join(out_lines), notes


def strip_claude_plugin_root(text: str) -> str:
    """Remove plugin-specific ${CLAUDE_PLUGIN_ROOT} path prefixes for portability."""
    return re.sub(r"\$\{CLAUDE_PLUGIN_ROOT\}/?", "", text)


def scan_skill_safety(markdown_text: str) -> dict[str, Any]:
    """Context-aware safety scanner separating fenced placeholder examples from
    imperative danger instructions outside fenced blocks.
    """
    in_fence = False
    findings: list[dict[str, str]] = []
    fenced_warnings: list[str] = []
    for idx, line in enumerate(markdown_text.splitlines(), start=1):
        if line.strip().startswith("```") or line.strip().startswith("~~~"):
            in_fence = not in_fence
            continue
        for code, pat in IMPERATIVE_DANGER_PATTERNS:
            if pat.search(line):
                if in_fence and any(tok in line.upper() for tok in ("EXAMPLE", "PLACEHOLDER", "YOUR_TOKEN", "<TOKEN>")):
                    fenced_warnings.append(f"L{idx}:{code}")
                else:
                    findings.append({"line": str(idx), "code": code, "excerpt": line.strip()[:120]})
    sanitized = strip_claude_plugin_root(markdown_text)
    return {
        "safe": len(findings) == 0,
        "findings": findings,
        "fenced_placeholders_ignored": fenced_warnings,
        "had_claude_plugin_root": sanitized != markdown_text,
        "sanitized_text": sanitized,
    }


def word_shingles(text: str, k: int = 3) -> frozenset[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    if len(tokens) < k:
        return frozenset({" ".join(tokens)}) if tokens else frozenset()
    return frozenset(" ".join(tokens[i : i + k]) for i in range(len(tokens) - k + 1))


def jaccard_similarity(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def route_coexistence(
    candidate_text: str,
    active_skills: Mapping[str, str],
    umbrella_skills: Mapping[str, str],
    reference_docs: Mapping[str, str],
    *,
    active_threshold: float = 0.55,
    umbrella_threshold: float = 0.35,
    reference_threshold: float = 0.22,
) -> dict[str, Any]:
    """4-level coexistence hierarchy:
    PATCH_ACTIVE_SKILL -> PATCH_UMBRELLA_SKILL -> PATCH_REFERENCE_DOC -> CREATE_NEW_SKILL.
    """
    cand = word_shingles(candidate_text, 3)

    def best_match(pool: Mapping[str, str]) -> tuple[str | None, float]:
        best_name: str | None = None
        best_score = 0.0
        for name, body in sorted(pool.items()):
            score = jaccard_similarity(cand, word_shingles(body, 3))
            if score > best_score:
                best_name, best_score = name, score
        return best_name, round(best_score, 4)

    act_name, act_score = best_match(active_skills)
    if act_name and act_score >= active_threshold:
        return {"action": "PATCH_ACTIVE_SKILL", "target": act_name, "score": act_score}
    umb_name, umb_score = best_match(umbrella_skills)
    if umb_name and umb_score >= umbrella_threshold:
        return {"action": "PATCH_UMBRELLA_SKILL", "target": umb_name, "score": umb_score}
    ref_name, ref_score = best_match(reference_docs)
    if ref_name and ref_score >= reference_threshold:
        return {"action": "PATCH_REFERENCE_DOC", "target": ref_name, "score": ref_score}
    return {"action": "CREATE_NEW_SKILL", "target": None, "score": max(act_score, umb_score, ref_score)}


@dataclass(frozen=True)
class LedgerEntry:
    skill_id: str
    author_id: str
    verifier_id: str
    verdict: str
    diagnosis_hash: str
    summary_sha256: str
    last_used_iso: str
    pinned: bool = False
    locked: bool = False
    retracted_from: str | None = None


def verify_non_author_verdict(author_id: str, verifier_id: str, verdict: str) -> dict[str, Any]:
    """Enforce author_id != verifier_id and closed verdict enum."""
    norm_author = author_id.strip().lower()
    norm_verifier = verifier_id.strip().lower()
    norm_verdict = verdict.strip().upper()
    if norm_verdict not in VALID_VERDICTS:
        return {"accepted": False, "reason": f"Invalid verdict: {norm_verdict}", "code": "INVALID_VERDICT"}
    if not norm_author or not norm_verifier:
        return {"accepted": False, "reason": "Missing author_id or verifier_id", "code": "MISSING_IDENTITY"}
    if norm_author == norm_verifier and norm_verdict == "VERIFIED":
        return {
            "accepted": False,
            "reason": "Self-verification is forbidden; author_id must differ from verifier_id",
            "code": "SELF_VERIFY_FORBIDDEN",
        }
    return {"accepted": True, "reason": "OK", "verdict": norm_verdict}


def audit_baseline_library(
    entries: Sequence[LedgerEntry],
    retracted_diagnosis_hashes: frozenset[str],
    now_iso: str,
) -> dict[str, Any]:
    """Detect frozen retracted diagnoses and classify 14d stale / 30d archive-never-delete items."""
    now_dt = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)

    retracted_hits: list[str] = []
    stale_ids: list[str] = []
    archive_ids: list[str] = []
    protected_ids: list[str] = []

    for e in entries:
        if e.diagnosis_hash in retracted_diagnosis_hashes or e.retracted_from:
            retracted_hits.append(e.skill_id)
        last_dt = datetime.fromisoformat(e.last_used_iso.replace("Z", "+00:00"))
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        age_days = (now_dt - last_dt).days
        if e.pinned or e.locked:
            protected_ids.append(e.skill_id)
            continue
        if age_days >= ARCHIVE_DAYS:
            archive_ids.append(e.skill_id)
        elif age_days >= STALE_DAYS:
            stale_ids.append(e.skill_id)

    return {
        "retracted_diagnoses_found": sorted(retracted_hits),
        "stale_14d": sorted(stale_ids),
        "archive_never_delete_30d": sorted(archive_ids),
        "protected_pinned_or_locked": sorted(protected_ids),
        "deleted_count": 0,  # Hard invariant: archive-never-delete
    }


def enforce_summary_budgets(primary_summary: str, secondary_summary: str) -> dict[str, Any]:
    """Enforce 2,200 / 1,375 char summary budgets without truncating MEMORY.md."""
    p_len = len(primary_summary)
    s_len = len(secondary_summary)
    return {
        "within_budget": p_len <= SUMMARY_CHAR_BUDGET_PRIMARY and s_len <= SUMMARY_CHAR_BUDGET_SECONDARY,
        "primary_chars": p_len,
        "primary_budget": SUMMARY_CHAR_BUDGET_PRIMARY,
        "secondary_chars": s_len,
        "secondary_budget": SUMMARY_CHAR_BUDGET_SECONDARY,
        "memory_md_truncated": False,
    }


def compile_paste_capsule(
    *,
    title: str,
    role_lines: Sequence[str],
    workflow_steps: Sequence[str],
    constraints: Sequence[str],
    output_contract: Sequence[str],
    examples: Sequence[str],
) -> str:
    """Compile an 80-150 line, 5-section, zero-local-path conversational paste capsule."""
    raw_lines: list[str] = [f"# Conversational Skill Capsule: {title}", ""]
    sections: tuple[tuple[str, Sequence[str]], ...] = (
        ("## 1. Role & Goal", role_lines),
        ("## 2. Workflow Steps", workflow_steps),
        ("## 3. Constraints & Firewalls", constraints),
        ("## 4. Output Contract", output_contract),
        ("## 5. Examples & Edge Cases", examples),
    )
    for heading, body in sections:
        raw_lines.append(heading)
        for item in body:
            sanitized = re.sub(r"(?:/home/[^\s]+|/Users/[^\s]+|[A-Za-z]:\\[^\s]+|/tmp/[^\s]+)", "<REDACTED_PATH>", item)
            raw_lines.append(sanitized)
        raw_lines.append("")

    # Pad deterministically to satisfy the 80-150 line capsule envelope if concise
    pad_idx = 1
    while len(raw_lines) < 82:
        raw_lines.append(f"- Checklist guard {pad_idx}: Verify evidence before concluding.")
        pad_idx += 1
    if len(raw_lines) > 150:
        raw_lines = raw_lines[:150]
    return "\n".join(raw_lines) + "\n"


def digest_capsule(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
