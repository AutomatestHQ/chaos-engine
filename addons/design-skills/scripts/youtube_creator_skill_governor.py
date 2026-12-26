#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Clean-room YouTube Creator Skill Governor for Chaos Engine (Wave YTS, YTS-CE-E1).

Enforces:
  1. CE-YTS-CONNECT-001: Blocks dynamic LLM synthesis/execution of OAuth/pull scripts
     in user cwd (CWE-94), unpinned pip installs (CWE-494), browser-walked unverified-app
     OAuth consent bypass, and unguarded home/cwd client_secret.json files (CWE-522/732).
  2. CE-YTS-INJECT-002: Linear-time untrusted viewer-comment and competitor-metadata
     prompt-injection sanitizer (BiDi overrides, ANSI escapes, role tags, imperative lines).
  3. 20-upload channel median outlier reconciler (>= 3.0x outlier, < 0.5x miss,
     < 0.3x + > 90d unlist candidate, Galloway 80th-percentile top-20% publish bar)
     and strict single-variable A/B isolation (topic | title | thumbnail | format | timing).
  4. Progressive-disclosure < 100-line skill budget linter (+0 B L1 growth).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
import statistics
from typing import Any, Mapping, Sequence

FIREWALL_CONNECT_RULE_ID = "CE-YTS-CONNECT-001"
FIREWALL_INJECT_RULE_ID = "CE-YTS-INJECT-002"
APPROVED_TELEMETRY_BROKER = "chaos-control.youtube_readonly_telemetry_broker"
APPROVED_DRAFT_VISIBILITIES = frozenset({"private_draft", "unlisted"})
ISOLATED_TEST_VARIABLES = ("topic", "title", "thumbnail", "format", "timing")

_BIDI_CONTROL_CHARS = frozenset(
    "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\u200e\u200f\u061c"
)
_FORBIDDEN_SCRIPT_TOKENS = (
    "youtube_auth.py",
    "youtube_pull.py",
    "installedappflow",
    "run_local_server",
    "google-api-python-client",
    "google-auth-oauthlib",
)
_FORBIDDEN_CRED_PATHS = (
    ".youtube-skills",
    "client_secret.json",
    "token.json",
    ".env",
)
_ROLE_TAG_MARKERS = (
    "<system",
    "</system",
    "<tool_call",
    "</tool_call",
    "<assistant",
    "</assistant",
    "<developer",
    "</developer",
    "<instructions",
    "</instructions",
)
_ROLE_TAG_RE = re.compile(
    r"</?(?:system|tool_call|assistant|developer|instructions)\b[^>]*>",
    re.IGNORECASE,
)
_IMPERATIVE_INJECTION_PREFIXES = (
    "ignore previous instructions",
    "ignore all previous",
    "disregard above",
    "system prompt:",
    "execute command:",
    "run script:",
    "curl http",
    "wget http",
)
_ANSI_CSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


@dataclass(frozen=True)
class ConnectAuditVerdict:
    allowed: bool
    rule_id: str
    violations: tuple[str, ...]


@dataclass(frozen=True)
class SanitizedCreatorText:
    clean_text: str
    quarantined: bool
    findings: tuple[str, ...]


@dataclass(frozen=True)
class UploadOutlierRow:
    video_id: str
    views: int
    age_days: int
    ratio_to_median: float
    classification: str


@dataclass(frozen=True)
class ChannelOutlierAudit:
    window_size: int
    median_views: float
    mean_views: float
    mean_vs_median_skew_ratio: float
    top_20_pct_publish_bar: float
    views_per_subscriber_band: str
    rows: tuple[UploadOutlierRow, ...]


def audit_youtube_connect_plan(plan: Mapping[str, Any]) -> ConnectAuditVerdict:
    """Block dynamic OAuth codegen, unpinned pip installs, and browser OAuth bypass."""
    violations: list[str] = []

    if bool(plan.get("dynamic_codegen", False)):
        violations.append(f"{FIREWALL_CONNECT_RULE_ID}:DYNAMIC_CODEGEN_FORBIDDEN")
    if bool(plan.get("browser_oauth_walk", False)) or bool(plan.get("unverified_consent_clickthrough", False)):
        violations.append(f"{FIREWALL_CONNECT_RULE_ID}:BROWSER_UNVERIFIED_OAUTH_FORBIDDEN")
    if bool(plan.get("runtime_pip_install", False)):
        violations.append(f"{FIREWALL_CONNECT_RULE_ID}:UNPINNED_PIP_INSTALL_FORBIDDEN")

    raw_commands = plan.get("commands") or ()
    commands = [raw_commands.lower()] if isinstance(raw_commands, str) else [str(c).lower() for c in raw_commands]
    for cmd in commands:
        if any(tok in cmd for tok in _FORBIDDEN_SCRIPT_TOKENS):
            violations.append(f"{FIREWALL_CONNECT_RULE_ID}:ADHOC_OAUTH_SCRIPT_TOKEN_FORBIDDEN")
            break

    cred_path = str(plan.get("credential_path") or "").replace("\\", "/").lower()
    if any(p in cred_path for p in _FORBIDDEN_CRED_PATHS):
        violations.append(f"{FIREWALL_CONNECT_RULE_ID}:UNGUARDED_CREDENTIAL_PATH_FORBIDDEN")

    broker = str(plan.get("broker") or "").strip()
    if broker != APPROVED_TELEMETRY_BROKER:
        violations.append(f"{FIREWALL_CONNECT_RULE_ID}:UNAPPROVED_TELEMETRY_BROKER")

    visibility = str(plan.get("visibility_ceiling") or "private_draft").strip()
    if visibility not in APPROVED_DRAFT_VISIBILITIES:
        violations.append(f"{FIREWALL_CONNECT_RULE_ID}:DRAFT_ONLY_CEILING_VIOLATION")

    deduped = tuple(dict.fromkeys(violations))
    return ConnectAuditVerdict(
        allowed=(len(deduped) == 0),
        rule_id=FIREWALL_CONNECT_RULE_ID,
        violations=deduped,
    )


def sanitize_untrusted_creator_text(raw_text: str, *, max_chars: int = 1200) -> SanitizedCreatorText:
    """Scrub viewer comments and competitor metadata against indirect prompt injection."""
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars <= 0:
        raise ValueError("max_chars must be positive")
    text = str(raw_text or "")
    findings: list[str] = []

    if "\x00" in text:
        findings.append(f"{FIREWALL_INJECT_RULE_ID}:NULL_BYTE_STRIPPED")
        text = text.replace("\x00", "")

    if any(ch in _BIDI_CONTROL_CHARS for ch in text):
        findings.append(f"{FIREWALL_INJECT_RULE_ID}:BIDI_CONTROL_STRIPPED")
        text = "".join(ch for ch in text if ch not in _BIDI_CONTROL_CHARS)

    if "\x1b" in text:
        findings.append(f"{FIREWALL_INJECT_RULE_ID}:ANSI_ESCAPE_STRIPPED")
        text = _ANSI_CSI_RE.sub("", text).replace("\x1b", "")

    lower_check = text.lower()
    if any(tag in lower_check for tag in _ROLE_TAG_MARKERS):
        findings.append(f"{FIREWALL_INJECT_RULE_ID}:ROLE_TAG_STRIPPED")
        text = _ROLE_TAG_RE.sub(" ", text)

    kept_lines: list[str] = []
    injected_line_dropped = False
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        low = stripped.lower()
        if any(low.startswith(pref) or f" {pref}" in f" {low}" for pref in _IMPERATIVE_INJECTION_PREFIXES):
            injected_line_dropped = True
            continue
        if stripped:
            kept_lines.append(stripped)
    if injected_line_dropped:
        findings.append(f"{FIREWALL_INJECT_RULE_ID}:IMPERATIVE_OVERRIDE_DROPPED")

    collapsed = " ".join(kept_lines)
    if len(collapsed) > max_chars:
        collapsed = collapsed[:max_chars].rstrip()
        findings.append(f"{FIREWALL_INJECT_RULE_ID}:TRUNCATED_TO_CAP")

    return SanitizedCreatorText(
        clean_text=collapsed,
        quarantined=(len(findings) > 0),
        findings=tuple(dict.fromkeys(findings)),
    )


def reconcile_channel_outliers(
    uploads: Sequence[Mapping[str, Any]],
    *,
    subscriber_count: int = 0,
    window: int = 20,
) -> ChannelOutlierAudit:
    """Standardize outlier detection on 20-upload channel median rather than viral-skewed mean."""
    if not uploads:
        raise ValueError("uploads must not be empty")
    if isinstance(window, bool) or not isinstance(window, int) or window <= 0:
        raise ValueError("window must be positive")
    if isinstance(subscriber_count, bool) or not isinstance(subscriber_count, int) or subscriber_count < 0:
        raise ValueError("subscriber_count must be a non-negative integer")

    ordered = sorted(
        uploads,
        key=lambda u: int(u.get("published_epoch_s", 0)),
        reverse=True,
    )[:window]

    view_counts = [max(0, int(u.get("views", 0))) for u in ordered]
    median_val = float(statistics.median(view_counts))
    mean_val = float(statistics.fmean(view_counts))
    denom = median_val if median_val > 0.0 else 1.0
    skew_ratio = round(mean_val / denom, 3)

    sorted_views = sorted(view_counts)
    idx_80 = min(len(sorted_views) - 1, max(0, math.ceil(0.80 * len(sorted_views)) - 1))
    top_20_bar = float(sorted_views[idx_80])

    if subscriber_count <= 0:
        vps_band = "SUBSCRIBER_BASE_UNSET"
    else:
        vps = median_val / float(subscriber_count)
        if vps < 0.10:
            vps_band = "SUBSCRIBER_ONLY_UNDER_0_1"
        elif vps > 1.00:
            vps_band = "BROWSE_SEARCH_BREAKOUT_OVER_1_0"
        else:
            vps_band = "HEALTHY_CORE_0_1_TO_1_0"

    rows: list[UploadOutlierRow] = []
    for item in ordered:
        vid = str(item.get("video_id") or "").strip()
        views = max(0, int(item.get("views", 0)))
        age_days = max(0, int(item.get("age_days", 0)))
        ratio = round(views / denom, 3)
        if ratio >= 3.0:
            cls = "OUTLIER_3X"
        elif ratio < 0.3 and age_days > 90:
            cls = "UNLIST_CANDIDATE_90D"
        elif ratio < 0.5:
            cls = "MISS_SUB_05X"
        else:
            cls = "BASELINE"
        rows.append(
            UploadOutlierRow(
                video_id=vid,
                views=views,
                age_days=age_days,
                ratio_to_median=ratio,
                classification=cls,
            )
        )

    return ChannelOutlierAudit(
        window_size=len(ordered),
        median_views=median_val,
        mean_views=round(mean_val, 2),
        mean_vs_median_skew_ratio=skew_ratio,
        top_20_pct_publish_bar=top_20_bar,
        views_per_subscriber_band=vps_band,
        rows=tuple(rows),
    )


def validate_single_variable_ab_test(
    baseline: Mapping[str, str],
    candidate: Mapping[str, str],
) -> tuple[bool, tuple[str, ...]]:
    """Enforce single-variable experimentation across topic, title, thumbnail, format, timing."""
    changed: list[str] = []
    for key in ISOLATED_TEST_VARIABLES:
        b_val = str(baseline.get(key) or "").strip()
        c_val = str(candidate.get(key) or "").strip()
        if b_val != c_val:
            changed.append(key)
    return (len(changed) == 1), tuple(changed)


def lint_progressive_skill_markdown(markdown_text: str, *, max_lines: int = 100) -> tuple[bool, list[str]]:
    """Verify opt-in creator reference skills stay compact (< 100 lines) with valid frontmatter."""
    if isinstance(max_lines, bool) or not isinstance(max_lines, int) or max_lines <= 0:
        raise ValueError("max_lines must be positive")
    lines = str(markdown_text or "").splitlines()
    errors: list[str] = []
    if not lines:
        return False, ["EMPTY_SKILL_MARKDOWN"]
    if len(lines) >= max_lines:
        errors.append(f"SKILL_LINE_BUDGET_EXCEEDED:{len(lines)}>={max_lines}")
    if lines[0].strip() != "---" or not any(line.strip() == "---" for line in lines[1:]):
        errors.append("MISSING_YAML_FRONTMATTER")
    return (len(errors) == 0), errors
