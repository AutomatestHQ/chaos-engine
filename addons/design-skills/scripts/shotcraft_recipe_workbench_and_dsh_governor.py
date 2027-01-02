"""ADR-VSC-CE-001: Deterministic Shotcraft recipe DSL validator, non-destructive
shot_overrides.json speed-ramp solver, SPDX/supply-chain firewall, and DeepSeek
Harness (.dsh) host capability & token-budget governor.

Pure Python 3.11+ stdlib. Zero external dependencies.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence
import unicodedata

TEN_SHOTCRAFT_CATEGORIES: frozenset[str] = frozenset({
    "Opening & Brand",
    "Camera",
    "Transitions",
    "Typography",
    "UI Entrance",
    "Interaction",
    "Data",
    "Light & Emphasis",
    "Rhythm",
    "Outro",
})

FORBIDDEN_NONDETERMINISTIC_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Math.random", re.compile(r"\bMath\.random\s*\(")),
    ("Date.now", re.compile(r"\bDate\.now\s*\(")),
    ("requestAnimationFrame", re.compile(r"\brequestAnimationFrame\s*\(")),
    ("css_keyframes", re.compile(r"@keyframes\b")),
)

BLOCKED_LICENSES: frozenset[str] = frozenset({
    "POLYFORM-NONCOMMERCIAL-1.0.0",
    "POLYFORM-NC-1.0.0",
    "NOASSERTION",
    "CC-BY-NC-4.0",
    "CC-BY-NC-3.0",
    "CC-BY-NC-SA-4.0",
    "UNLICENSED",
})

BLOCKED_SUPPLY_CHAIN_TOKENS: tuple[str, ...] = (
    "mcp.hiapi.sh",
    "hiapi.sh",
    "dsh-plugin.org",
    "npx skills add",
    "video-talkcraft",
    "remotion-dev/skills",
    "honor ai dy09",
    "firecrawl",
    "willow voice",
)

L1_ALWAYS_LOADED_BUDGET_BYTES = 9500
BASELINE_L1_BYTES = 7083
WIN_STORE_STUB_EXIT_CODE = 9009
WIN_STORE_PATH_MARKER = "microsoft/windowsapps/python"
_MAX_SAMPLES_PER_SEGMENT = 10_000
_MAX_SEGMENTS = 10_000
_MAX_TOTAL_SAMPLES = 200_000
_SPDX_EXPR_SPLIT_RE = re.compile(r"\s+(?:AND|OR|WITH)\s+|[()]", re.IGNORECASE)


def _strip_invisible(text: str) -> str:
    nfkc = unicodedata.normalize("NFKC", text)
    return "".join(ch for ch in nfkc if unicodedata.category(ch) not in {"Cf", "Mn"})


def _strip_scan_noise(text: str) -> str:
    nfkc = unicodedata.normalize("NFKC", text)
    return "".join(
        ch for ch in nfkc
        if unicodedata.category(ch) not in {"Cf", "Mn"}
        and (unicodedata.category(ch) != "Cc" or ch in "\t\n\r")
    )


def _has_control_chars(text: str) -> bool:
    return any(unicodedata.category(ch) == "Cc" for ch in text)


def _has_nonws_ctrl(text: str) -> bool:
    return any(unicodedata.category(ch) == "Cc" and ch not in "\t\n\r" for ch in text)


def _is_strict_int(val: object) -> bool:
    return type(val) is int


def _is_strict_num(val: object) -> bool:
    return type(val) in (int, float) and math.isfinite(float(val))


@dataclass(frozen=True)
class BezierCurve:
    x1: float
    y1: float
    x2: float
    y2: float

    def validate_product_register(self) -> list[str]:
        issues: list[str] = []
        vals = (self.x1, self.y1, self.x2, self.y2)
        if not all(_is_strict_num(v) for v in vals):
            return ["bezier control values must be finite numbers"]
        if not (0.0 <= self.x1 <= 1.0 and 0.0 <= self.x2 <= 1.0):
            issues.append("bezier control x values must lie within [0, 1]")
        if self.y1 > 1.0 or self.y2 > 1.0:
            issues.append("product register forbids overshoot bounce (y > 1.0)")
        if self.y1 < 0.0 or self.y2 < 0.0:
            issues.append("product register forbids anticipation dip (y < 0.0)")
        return issues


def clamp_progress_t(frame: int, f_in: int, f_dur: int) -> float:
    """Compute deterministic normalized shot progress t in [0.0, 1.0]."""
    if not (_is_strict_int(frame) and _is_strict_int(f_in) and _is_strict_int(f_dur)):
        raise ValueError("frame, f_in, and f_dur must be strict integers")
    denom = max(1, f_dur - 1)
    raw = (frame - f_in) / float(denom)
    if raw < 0.0:
        return 0.0
    if raw > 1.0:
        return 1.0
    return raw


def validate_shot_recipe(recipe: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a single deterministic Shotcraft recipe card contract."""
    errors: list[str] = []
    recipe_id = str(recipe.get("id", "")).strip()
    if not recipe_id:
        errors.append("missing recipe id")

    category = str(recipe.get("category", "")).strip()
    if category not in TEN_SHOTCRAFT_CATEGORIES:
        errors.append(f"invalid category: {category!r}")

    raw_f_in = recipe.get("f_in", 0)
    raw_f_dur = recipe.get("f_dur", 0)
    if not _is_strict_int(raw_f_in) or not _is_strict_int(raw_f_dur) or raw_f_in < 0 or raw_f_dur < 1:
        errors.append("invalid frame bounds: f_in >= 0 and f_dur >= 1 required")
        f_in, f_dur = 0, 1
    else:
        f_in, f_dur = raw_f_in, raw_f_dur

    raw_src = str(recipe.get("source_code", ""))
    if _has_nonws_ctrl(raw_src):
        errors.append("forbidden control character in source_code")
    source_code = _strip_scan_noise(raw_src)
    for label, pat in FORBIDDEN_NONDETERMINISTIC_PATTERNS:
        if pat.search(source_code):
            errors.append(f"forbidden non-deterministic construct: {label}")

    raw_enter = recipe.get("enter_ms", 200.0)
    raw_exit = recipe.get("exit_ms", 150.0)
    if not (_is_strict_num(raw_enter) and _is_strict_num(raw_exit)):
        errors.append("enter_ms and exit_ms must be finite numbers")
    else:
        enter_ms = float(raw_enter)
        exit_ms = float(raw_exit)
        if enter_ms <= 0.0 or exit_ms <= 0.0:
            errors.append("enter_ms and exit_ms must be > 0")
        elif exit_ms > 0.75 * enter_ms + 1e-9:
            errors.append(
                f"asymmetric exit violation: exit_ms ({exit_ms}) > 0.75 * enter_ms ({0.75 * enter_ms:.2f})"
            )

    bezier_raw = recipe.get("bezier")
    if bezier_raw is not None:
        if isinstance(bezier_raw, (str, bytes)) or not isinstance(bezier_raw, Sequence) or len(bezier_raw) != 4:
            errors.append("bezier must be a 4-tuple (x1, y1, x2, y2)")
        elif not all(_is_strict_num(v) for v in bezier_raw):
            errors.append("bezier control values must be finite numbers")
        else:
            curve = BezierCurve(*(float(v) for v in bezier_raw))
            errors.extend(curve.validate_product_register())

    return {
        "ok": len(errors) == 0,
        "recipe_id": recipe_id,
        "category": category,
        "errors": errors,
        "t_start": clamp_progress_t(f_in, f_in, max(1, f_dur)),
        "t_end": clamp_progress_t(f_in + max(1, f_dur) - 1, f_in, max(1, f_dur)),
    }


def solve_speed_ramp_overrides(
    segments: Sequence[Mapping[str, Any]],
    samples_per_segment: int = 16,
) -> dict[str, Any]:
    """Solve non-destructive shot_overrides.json piecewise monotonic speed-ramp re-timing.

    Computes tau(u) = integral_0^u s(xi) dxi / integral_0^1 s(xi) dxi with s(xi) in [0.25, 4.00].
    Strictly enforces Delta tau > 0 and guarantees zero .tsx source mutation.
    """
    if not segments:
        return {"ok": False, "errors": ["segments list cannot be empty"], "tau_curve": []}
    if len(segments) > _MAX_SEGMENTS:
        return {"ok": False, "errors": [f"segments length exceeds cap ({_MAX_SEGMENTS})"], "tau_curve": []}
    if not _is_strict_int(samples_per_segment) or samples_per_segment < 2 or samples_per_segment > _MAX_SAMPLES_PER_SEGMENT:
        return {"ok": False, "errors": [f"samples_per_segment must be an int in [2, {_MAX_SAMPLES_PER_SEGMENT}]"], "tau_curve": []}
    if len(segments) * samples_per_segment > _MAX_TOTAL_SAMPLES:
        return {"ok": False, "errors": [f"total samples exceed cap ({_MAX_TOTAL_SAMPLES})"], "tau_curve": []}

    errors: list[str] = []
    speeds: list[float] = []
    for idx, seg in enumerate(segments):
        if not isinstance(seg, Mapping):
            errors.append(f"segment {idx} must be a mapping")
            continue
        if seg.get("mutate_tsx", False):
            errors.append(f"segment {idx} attempted .tsx mutation; use shot_overrides.json only")
        raw_speed = seg.get("speed", 1.0)
        if not _is_strict_num(raw_speed):
            errors.append(f"segment {idx} speed {raw_speed!r} out of allowed bounds [0.25, 4.00]")
            continue
        speed = float(raw_speed)
        if speed < 0.25 or speed > 4.00:
            errors.append(f"segment {idx} speed {speed} out of allowed bounds [0.25, 4.00]")
        speeds.append(speed)

    if errors:
        return {"ok": False, "errors": errors, "tau_curve": []}

    raw_samples: list[float] = [0.0]
    cumulative = 0.0
    for speed in speeds:
        step = speed / float(samples_per_segment)
        for _ in range(samples_per_segment):
            cumulative += step
            raw_samples.append(cumulative)

    total = raw_samples[-1]
    tau_curve = [val / total for val in raw_samples]
    monotonic = all(tau_curve[i + 1] > tau_curve[i] for i in range(len(tau_curve) - 1))
    if not monotonic:
        return {"ok": False, "errors": ["tau curve is not strictly monotonic"], "tau_curve": []}

    return {
        "ok": True,
        "errors": [],
        "source_tsx_mutated": False,
        "total_weighted_duration": round(total, 6),
        "tau_start": tau_curve[0],
        "tau_end": tau_curve[-1],
        "monotonic": monotonic,
        "tau_curve": tau_curve,
    }


def evaluate_spdx_and_supply_chain_firewall(artifact: Mapping[str, Any]) -> dict[str, Any]:
    """Fail-closed SPDX & supply-chain firewall for Shotcraft/DSH/Remotion inputs."""
    violations: list[str] = []
    raw_spdx = str(artifact.get("spdx_license", ""))
    if _has_control_chars(raw_spdx):
        violations.append("blocked_license:CONTROL_CHAR")
    spdx = _strip_invisible(raw_spdx).strip().upper()
    if not spdx:
        violations.append("blocked_license:MISSING")
    else:
        tokens = [t.strip() for t in _SPDX_EXPR_SPLIT_RE.split(spdx) if t.strip()]
        if not tokens:
            violations.append("blocked_license:MISSING")
        for tok in tokens:
            if tok in BLOCKED_LICENSES or "LICENSEREF-" in tok or tok.startswith("DOCUMENTREF-"):
                violations.append(f"blocked_license:{tok}")

    corpus_parts = [
        str(artifact.get("name", "")),
        str(artifact.get("source_url", "")),
        str(artifact.get("install_cmd", "")),
        str(artifact.get("attribution", "")),
    ]
    raw_corpus = " ".join(corpus_parts)
    if _has_nonws_ctrl(raw_corpus):
        violations.append("blocked_supply_chain:control_char")
    corpus = _strip_scan_noise(raw_corpus).lower()
    for token in BLOCKED_SUPPLY_CHAIN_TOKENS:
        if token in corpus:
            violations.append(f"blocked_supply_chain:{token}")

    if artifact.get("unpinned_git_head", False):
        violations.append("blocked_unpinned_git_head")

    return {
        "allowed": len(violations) == 0,
        "spdx_license": spdx,
        "violations": violations,
    }


def audit_dsh_host_package(
    manifest: Mapping[str, Any],
    python_executable_path: str,
    exit_code_probe: int = 0,
    isolated_venv: bool = True,
    added_l1_bytes: int = 0,
) -> dict[str, Any]:
    """DeepSeek Harness (.dsh) host doctor enforcing isolation, L1 budget, and stub safety."""
    issues: list[str] = []

    if not _is_strict_int(exit_code_probe):
        issues.append("invalid_exit_code_probe")
    if not isinstance(isolated_venv, bool):
        issues.append("invalid_isolated_venv_flag")
    if not _is_strict_int(added_l1_bytes):
        issues.append("invalid_added_l1_bytes")
        added_l1_bytes = L1_ALWAYS_LOADED_BUDGET_BYTES + 1

    if not isinstance(python_executable_path, str) or _has_control_chars(python_executable_path) or any(unicodedata.category(ch) in {"Cf", "Mn"} for ch in python_executable_path):
        issues.append("invalid_python_executable_path")
    elif exit_code_probe == WIN_STORE_STUB_EXIT_CODE or WIN_STORE_PATH_MARKER in _strip_scan_noise(python_executable_path).lower().replace("\\", "/"):
        issues.append("windows_store_python_alias_detected")

    if isolated_venv is not True:
        issues.append("unisolated_pip_install_forbidden")

    if added_l1_bytes < 0:
        issues.append("negative_l1_byte_delta")
    projected_l1 = BASELINE_L1_BYTES + added_l1_bytes
    if added_l1_bytes > 0:
        issues.append(f"dsh_adapter_must_add_zero_l1_bytes:delta={added_l1_bytes}")
    if projected_l1 > L1_ALWAYS_LOADED_BUDGET_BYTES:
        issues.append(f"l1_budget_exceeded:{projected_l1}>{L1_ALWAYS_LOADED_BUDGET_BYTES}")

    if manifest.get("schema") != "dsh-package-v1":
        issues.append("invalid_dsh_package_schema")
    if manifest.get("apply_ctx_scoped") is not True:
        issues.append("missing_cordis_apply_ctx_boundary")

    commit_sha = str(manifest.get("pinned_commit_sha", "")).strip()
    if _has_control_chars(commit_sha) or not re.fullmatch(r"[0-9a-f]{40}", commit_sha):
        issues.append("unpinned_dsh_commit_sha")

    return {
        "healthy": len(issues) == 0,
        "projected_l1_bytes": projected_l1,
        "budget_l1_bytes": L1_ALWAYS_LOADED_BUDGET_BYTES,
        "issues": issues,
    }


def serialize_canonical_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))
