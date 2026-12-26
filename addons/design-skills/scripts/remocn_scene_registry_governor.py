#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline Remotion component registry governor, 4-op local storyboard planner & firewall.

Pure stdlib, zero network calls. Remediates Tidepool Nov 2026 readability regression,
shadcn space-stripping corruption, hosted MCP query logging, and unpinned installs.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

PERMISSIVE_LICENSES = frozenset({"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC"})
_PERMISSIVE_LICENSES_UPPER = frozenset(item.upper() for item in PERMISSIVE_LICENSES)
_SPDX_OP_TOKENS = frozenset({"AND", "OR", "WITH"})
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_SEMVER_RE = re.compile(r"^[~^>=<\s]*(\d+)\.(\d+)\.(\d+)")
_BLOCKED_HOSTED_MCP = ("remocn.dev/mcp", "openpanel.dev")
_BLOCKED_PACKAGES = ("@openpanel/", "remotion-dev/skills")
_UNPINNED_CMD_RE = re.compile(
    r"\bnpx\s+(?:shadcn@latest\s+add|skills\s+add\b(?![^\n]*@[0-9a-f]{40}))",
    re.IGNORECASE,
)
_EMPTY_JOIN_RE = re.compile(r"""(?:split\(\s*["']\s+["']\s*\)\s*\.\s*join\(\s*["']{2}\s*\))""")
_EMPTY_SEP_PROP_RE = re.compile(
    r"""\b(?:separator|delimiter|spacer)\s*=\s*(?:["']{2}|\{\s*["']{2}\s*\})""",
    re.IGNORECASE,
)
_ANGLE_GL_RE = re.compile(
    r"""(?:--gl=angle|gl\s*:\s*["']angle["']|setChromiumOpenGlRenderer\(\s*["']angle["']\s*\))""",
    re.IGNORECASE,
)


def _parse_major_version(spec: str) -> int | None:
    m = _SEMVER_RE.match(str(spec or "").strip())
    return int(m.group(1)) if m else None


def _is_permissive_spdx(raw_license: str) -> bool:
    norm = str(raw_license or "").strip().upper()
    tokens = [tok for tok in re.split(r"[\s()]+", norm) if tok and tok not in _SPDX_OP_TOKENS]
    return bool(tokens) and all(tok in _PERMISSIVE_LICENSES_UPPER for tok in tokens)


def audit_registry_and_mcp_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    """Audit a Remotion/MCP manifest for exfiltration, telemetry, unpinned installs & license traps."""
    findings: list[dict[str, str]] = []

    for endpoint in manifest.get("mcp_endpoints", []):
        if not isinstance(endpoint, dict):
            findings.append({"code": "INVALID_MCP_ENDPOINT", "detail": repr(endpoint)})
            continue
        url = str(endpoint.get("url", "")).lower()
        if any(bad in url for bad in _BLOCKED_HOSTED_MCP):
            findings.append({"code": "MCP_HOSTED_EXFIL", "detail": f"Blocked hosted MCP endpoint: {url}"})
        log_chars = endpoint.get("query_log_max_chars", 0)
        if isinstance(log_chars, bool) or int(log_chars) > 0:
            findings.append({"code": "MCP_QUERY_LOGGING", "detail": f"Query logging enabled on {url}"})

    deps: dict[str, str] = {}
    for bucket in ("dependencies", "devDependencies", "skills"):
        raw = manifest.get(bucket) or {}
        if isinstance(raw, dict):
            deps.update({str(k): str(v) for k, v in raw.items()})

    for pkg, ver in sorted(deps.items()):
        pl = pkg.lower()
        if any(b in pl for b in _BLOCKED_PACKAGES):
            findings.append({"code": "BLOCKED_PACKAGE", "detail": f"Blocked package/skill: {pkg}"})
        if pl.startswith("@remotion/") or pl == "remotion":
            major = _parse_major_version(ver)
            if major is not None and major >= 5:
                findings.append({"code": "REMOTION_MAJOR_UNSUPPORTED", "detail": f"{pkg}@{ver} >= 5.0.0"})

    for cmd in manifest.get("install_commands", []):
        s = str(cmd)
        if _UNPINNED_CMD_RE.search(s):
            findings.append({"code": "UNPINNED_REMOTE_INSTALL", "detail": f"Unpinned command: {s}"})
        if "remotion-dev/skills" in s.lower():
            findings.append({"code": "BANNED_SKILL_SOURCE", "detail": f"Banned NOASSERTION skill: {s}"})

    for entry in manifest.get("registry_entries", []):
        if not isinstance(entry, dict):
            findings.append({"code": "INVALID_REGISTRY_ENTRY", "detail": repr(entry)})
            continue
        cid = str(entry.get("id", "<unknown>"))
        lic = str(entry.get("license", "")).strip()
        sha = str(entry.get("sha256", "")).strip().lower()
        if not _is_permissive_spdx(lic):
            findings.append({"code": "NON_PERMISSIVE_LICENSE", "detail": f"{cid} license={lic!r}"})
        if entry.get("redistributable") is False:
            findings.append({"code": "NON_REDISTRIBUTABLE_TEMPLATE", "detail": f"{cid} forbids redistribution"})
        if not _HEX64_RE.fullmatch(sha):
            findings.append({"code": "MISSING_SHA256_PIN", "detail": f"{cid} missing valid 64-hex sha256"})

    return {"ok": len(findings) == 0, "finding_count": len(findings), "findings": findings}


def detect_shadcn_tsx_corruption_and_bundler_drift(
    tsx_files: dict[str, str],
    config_ts: str,
    *,
    uses_webgl2_shader: bool = False,
) -> dict[str, Any]:
    """Detect shadcn space-stripping corruption, missing dual bundler overrides, and WebGL2 renderer drift."""
    issues: list[dict[str, str]] = []

    for path, content in sorted(tsx_files.items()):
        if _EMPTY_JOIN_RE.search(content):
            issues.append({"code": "SHADCN_SPACE_STRIP_JOIN", "file": path, "detail": 'split(" ").join("") collapses spaces'})
        if _EMPTY_SEP_PROP_RE.search(content):
            issues.append({"code": "SHADCN_EMPTY_SEPARATOR_PROP", "file": path, "detail": 'Empty separator/delimiter prop ""'})

    has_bundler = "overrideBundlerConfig" in config_ts
    has_webpack = "overrideWebpackConfig" in config_ts
    if not (has_bundler and has_webpack):
        issues.append({
            "code": "MISSING_DUAL_BUNDLER_OVERRIDE",
            "file": "remotion.config.ts",
            "detail": f"overrideBundlerConfig={has_bundler}, overrideWebpackConfig={has_webpack}",
        })

    if uses_webgl2_shader and not _ANGLE_GL_RE.search(config_ts):
        issues.append({
            "code": "WEBGL2_MISSING_ANGLE_GL",
            "file": "remotion.config.ts",
            "detail": "WebGL2 shader ground requires --gl=angle to avoid 0x000000 black frames",
        })

    return {"ok": len(issues) == 0, "issue_count": len(issues), "issues": issues}


@dataclass(frozen=True)
class RegistryComponent:
    component_id: str
    category: str
    tier: str  # "animation" | "ui_primitive"
    ref_duration_30fps: int
    supports_full_clause_hold: bool
    tags: tuple[str, ...]
    sha256: str


DEFAULT_CATALOG: tuple[RegistryComponent, ...] = (
    RegistryComponent("title-reveal-hold", "typography", "animation", 45, True, ("title", "hold", "hero"), "a" * 64),
    RegistryComponent("slide-doors", "transitions", "animation", 36, False, ("split", "reveal", "door"), "b" * 64),
    RegistryComponent("metric-counter-card", "data", "ui_primitive", 60, True, ("stat", "kpi", "changelog"), "c" * 64),
    RegistryComponent("terminal-simulator", "cli", "ui_primitive", 90, True, ("cli", "pty", "demo"), "d" * 64),
    RegistryComponent("logo-bumper-clean", "branding", "animation", 30, True, ("logo", "bumper", "intro"), "e" * 64),
)


class LocalSceneCatalog:
    """Zero-network 4-op deterministic Remotion registry & storyboard hold planner."""

    def __init__(self, entries: tuple[RegistryComponent, ...] = DEFAULT_CATALOG) -> None:
        self._by_id = {e.component_id: e for e in entries}
        self._entries = entries

    def search_components(
        self,
        query: str = "",
        *,
        category: str | None = None,
        tier: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        q = query.strip().lower()
        hits: list[dict[str, Any]] = []
        for e in self._entries:
            if category and e.category != category:
                continue
            if tier and e.tier != tier:
                continue
            hay = " ".join((e.component_id, e.category, e.tier, *e.tags)).lower()
            if q and q not in hay:
                continue
            hits.append({
                "component_id": e.component_id,
                "category": e.category,
                "tier": e.tier,
                "ref_duration_30fps": e.ref_duration_30fps,
                "supports_full_clause_hold": e.supports_full_clause_hold,
            })
            if len(hits) >= max(1, limit):
                break
        return hits

    def get_component(self, component_id: str) -> dict[str, Any]:
        e = self._by_id.get(component_id)
        if e is None:
            raise KeyError(f"Unknown local component: {component_id}")
        return {
            "component_id": e.component_id,
            "category": e.category,
            "tier": e.tier,
            "ref_duration_30fps": e.ref_duration_30fps,
            "supports_full_clause_hold": e.supports_full_clause_hold,
            "tags": list(e.tags),
            "sha256": e.sha256,
        }

    def plan_video(self, archetype: str, clauses: list[str], *, fps: int = 30) -> dict[str, Any]:
        if isinstance(fps, bool) or not isinstance(fps, int) or fps <= 0:
            raise ValueError("fps must be a positive integer")
        if not clauses:
            raise ValueError("clauses must be non-empty")
        scale = fps / 30.0
        min_hold = round(0.40 * fps)
        beats: list[dict[str, Any]] = []
        cursor = 0
        for idx, clause in enumerate(clauses):
            comp_id = "title-reveal-hold" if idx == 0 else ("terminal-simulator" if archetype == "cli-tool-demo" else "metric-counter-card")
            comp = self._by_id[comp_id]
            dur = max(round(comp.ref_duration_30fps * scale), min_hold + round(0.20 * fps))
            beats.append({
                "beat_index": idx,
                "component_id": comp_id,
                "clause": clause,
                "start_frame": cursor,
                "duration_frames": dur,
                "full_clause_hold_frames": min_hold,
                "visible_word_ratio": 1.0,
            })
            cursor += dur
        return {"archetype": archetype, "fps": fps, "total_frames": cursor, "min_hold_frames": min_hold, "beats": beats}

    def audit_storyboard_hold(self, storyboard: dict[str, Any], *, fps: int = 30) -> dict[str, Any]:
        """Enforce >= round(0.40 * fps) simultaneous 100%-word visibility per beat."""
        if isinstance(fps, bool) or not isinstance(fps, int) or fps <= 0:
            raise ValueError("fps must be a positive integer")
        min_hold = round(0.40 * fps)
        violations: list[dict[str, Any]] = []
        for beat in storyboard.get("beats", []):
            raw_hold = beat.get("full_clause_hold_frames", 0)
            raw_ratio = beat.get("visible_word_ratio", 0.0)
            hold = -1 if isinstance(raw_hold, bool) else int(raw_hold)
            ratio = -1.0 if isinstance(raw_ratio, bool) else float(raw_ratio)
            cid = str(beat.get("component_id", ""))
            comp = self._by_id.get(cid)
            if comp is not None and not comp.supports_full_clause_hold:
                violations.append({"code": "COMPONENT_NO_FULL_HOLD", "beat": beat.get("beat_index"), "component_id": cid})
            if not math.isfinite(ratio) or ratio < 1.0 or hold < min_hold:
                violations.append({
                    "code": "HOLD_BELOW_READABILITY_FLOOR",
                    "beat": beat.get("beat_index"),
                    "hold_frames": hold,
                    "required_frames": min_hold,
                    "visible_word_ratio": ratio,
                })
        return {"ok": len(violations) == 0, "min_hold_frames": min_hold, "violations": violations}
