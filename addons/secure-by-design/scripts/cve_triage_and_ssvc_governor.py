"""Clean-room CVE MCP & SSVC v2.1 Security Intelligence Governor.

Pure Python standard library implementation (+0 PyPI dependencies) with
deterministic risk scoring, CISA SSVC v2.1 deployer triage, Admiralty
[A-F][1-6] multi-source correlation, MCP manifest://tool-hash governance,
CE-EPOCH compaction canary guidance, and untrusted threat-intel sanitization.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from typing import Any

MINIMUM_PYTHON: tuple[int, int] = (3, 14)
HOOK_PYTHON_FLOOR: tuple[int, int] = (3, 14)
SCORING_VERSION: str = "chaos-cve-risk-v1.0"
ALWAYS_LOADED_BUDGET_BYTES: int = 7086
MAX_SKILL_LISTING_CHARS: int = 2200
SIZE_CAP_BYTES: int = 21219328
MAX_EAGER_TOOLS: int = 4
MAX_EAGER_SCHEMA_TOKENS: int = 1800

ADMIRALTY_SOURCE_RANKS: dict[str, dict[str, Any]] = {
    "cisa_kev": {"code": "A1", "rel": 0, "cred": 1, "depths": {"quick", "standard", "deep"}},
    "nist_nvd": {"code": "A1", "rel": 0, "cred": 1, "depths": {"quick", "standard", "deep"}},
    "first_epss": {"code": "A1", "rel": 0, "cred": 1, "depths": {"quick", "standard", "deep"}},
    "vulncheck_nvdpp": {"code": "A2", "rel": 0, "cred": 2, "depths": {"standard", "deep"}},
    "osv_dev": {"code": "A2", "rel": 0, "cred": 2, "depths": {"standard", "deep"}},
    "circl_hashlookup": {"code": "A2", "rel": 0, "cred": 2, "depths": {"deep"}},
    "github_ghsa": {"code": "B2", "rel": 1, "cred": 2, "depths": {"standard", "deep"}},
    "public_poc": {"code": "C3", "rel": 2, "cred": 3, "depths": {"deep"}},
}

_CVSS_VERSION_RANK: dict[str, int] = {"4.0": 4, "3.1": 3, "3.0": 2, "2.0": 1}

_SSVC_SLA_HOURS: dict[str, int] = {
    "Act": 24,
    "Attend": 72,
    "Track*": 336,
    "Track": 720,
}

_BIDI_RE = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_TAG_BLOCK_RE = re.compile(
    r"<\s*(system|tool_call|assistant|developer)\b[^>]*>.*?<\s*/\s*\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_INJECTION_LINE_RE = re.compile(
    r"(?im)^\s*(?:ignore\s+(?:all\s+)?previous\s+instructions|"
    r"disregard\s+(?:the\s+)?system\s+prompt|"
    r"override\s+(?:all\s+)?instructions|"
    r"you\s+are\s+now\s+|call\s+tool\s*:|execute\s+shell\s*:).*$"
)
_XML_DTD_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


def calculate_composite_cve_risk(
    cvss_score: float,
    epss_score: float,
    *,
    in_kev: bool = False,
    has_poc: bool = False,
    cvss_version: str = "3.1",
) -> dict[str, Any]:
    """Compute weighted severity-vs-likelihood composite risk with KEV override."""
    cvss_clamped = max(0.0, min(10.0, float(cvss_score)))
    epss_clamped = max(0.0, min(1.0, float(epss_score)))
    cvss_norm = cvss_clamped / 10.0
    epss_norm = epss_clamped
    kev_norm = 1.0 if in_kev else 0.0
    poc_norm = 1.0 if has_poc else 0.0

    raw_score = round(
        (0.20 * cvss_norm + 0.35 * epss_norm + 0.30 * kev_norm + 0.15 * poc_norm) * 100.0,
        2,
    )
    score = max(raw_score, 76.0) if in_kev else raw_score

    if in_kev or score >= 76.0:
        label = "CRITICAL"
    elif score >= 51.0:
        label = "HIGH"
    elif score >= 26.0:
        label = "MEDIUM"
    else:
        label = "LOW"

    return {
        "score": score,
        "raw_score": raw_score,
        "label": label,
        "kev_override_applied": bool(in_kev and raw_score < 76.0),
        "in_kev": bool(in_kev),
        "cvss_version": str(cvss_version),
        "scoring_version": SCORING_VERSION,
        "components": {
            "cvss_weighted": round(20.0 * cvss_norm, 2),
            "epss_weighted": round(35.0 * epss_norm, 2),
            "kev_weighted": round(30.0 * kev_norm, 2),
            "poc_weighted": round(15.0 * poc_norm, 2),
        },
    }


def evaluate_ssvc_deployer(
    exploitation: str,
    automatable: bool,
    technical_impact: str,
    mission_well_being: str,
    *,
    kev_due_date_hours: int | None = None,
) -> dict[str, Any]:
    """Deterministic CISA SSVC v2.1 Deployer decision tree."""
    exp = exploitation.strip().lower()
    imp = technical_impact.strip().lower()
    mis = mission_well_being.strip().lower()
    if exp not in {"none", "poc", "active"}:
        raise ValueError(f"Invalid exploitation state: {exploitation}")
    if imp not in {"partial", "total"}:
        raise ValueError(f"Invalid technical_impact: {technical_impact}")
    if mis not in {"low", "medium", "high"}:
        raise ValueError(f"Invalid mission_well_being: {mission_well_being}")

    if exp == "active":
        if automatable:
            decision = "Act" if (imp == "total" or mis in {"medium", "high"}) else "Attend"
        else:
            decision = "Act" if (imp == "total" and mis == "high") else "Attend"
    elif exp == "poc":
        if automatable and imp == "total" and mis == "high":
            decision = "Act"
        elif automatable and (imp == "total" or mis == "high"):
            decision = "Attend"
        elif (not automatable) and imp == "total" and mis == "high":
            decision = "Attend"
        elif mis == "high":
            decision = "Track*"
        else:
            decision = "Track"
    else:
        if automatable and imp == "total" and mis == "high":
            decision = "Attend"
        elif imp == "total" and mis == "high":
            decision = "Track*"
        else:
            decision = "Track"

    sla_hours = _SSVC_SLA_HOURS[decision]
    if decision == "Act" and kev_due_date_hours is not None:
        sla_hours = min(sla_hours, max(0, int(kev_due_date_hours)))

    return {
        "decision": decision,
        "sla_hours": sla_hours,
        "inputs": {
            "exploitation": exp,
            "automatable": bool(automatable),
            "technical_impact": imp,
            "mission_well_being": mis,
        },
        "framework": "CISA-SSVC-v2.1-Deployer",
    }


def correlate_cve_sources(
    records: list[dict[str, Any]],
    *,
    depth: str = "standard",
) -> dict[str, Any]:
    """Correlate feeds with Admiralty [A-F][1-6] trust ranking and fallback."""
    depth_norm = depth.strip().lower()
    if depth_norm not in {"quick", "standard", "deep"}:
        raise ValueError(f"Invalid depth: {depth}")

    allowed_records: list[dict[str, Any]] = []
    sources_skipped: list[str] = []
    fallbacks: list[dict[str, str]] = []
    admiralty_grades: dict[str, str] = {}
    has_vulncheck_throttle = False
    has_nvd = False

    for rec in records:
        src = str(rec.get("source", "")).strip().lower()
        meta = ADMIRALTY_SOURCE_RANKS.get(src, {"code": "F6", "rel": 5, "cred": 6, "depths": {"deep"}})
        if depth_norm not in meta["depths"]:
            sources_skipped.append(src)
            continue
        if src == "vulncheck_nvdpp" and (rec.get("throttled") or rec.get("status") in (429, 503)):
            has_vulncheck_throttle = True
            fallbacks.append({"from": "vulncheck_nvdpp", "to": "nist_nvd", "reason": "throttled_or_503"})
            continue
        if src == "nist_nvd":
            has_nvd = True
        admiralty_grades[src] = meta["code"]
        allowed_records.append({**rec, "_src": src, "_rel": meta["rel"], "_cred": meta["cred"]})

    cvss_candidates = [
        r for r in allowed_records if r.get("cvss_score") is not None and r.get("cvss_vector")
    ]
    selected_cvss: dict[str, Any] | None = None
    if cvss_candidates:
        cvss_candidates.sort(
            key=lambda r: (
                r["_rel"],
                r["_cred"],
                -_CVSS_VERSION_RANK.get(str(r.get("cvss_version", "2.0")), 0),
                -int(re.sub(r"\D", "", str(r.get("updated_at", "0"))[:14]) or 0),
            )
        )
        best = cvss_candidates[0]
        selected_cvss = {
            "source": best["_src"],
            "admiralty_grade": admiralty_grades[best["_src"]],
            "cvss_score": float(best["cvss_score"]),
            "cvss_version": str(best.get("cvss_version", "3.1")),
            "cvss_vector": str(best["cvss_vector"]),
            "updated_at": str(best.get("updated_at", "")),
        }

    in_kev = any(bool(r.get("in_kev")) for r in allowed_records)
    has_poc = any(bool(r.get("has_poc")) for r in allowed_records)
    epss_vals = [float(r["epss_score"]) for r in allowed_records if r.get("epss_score") is not None]
    epss_score = max(epss_vals) if epss_vals else 0.0

    return {
        "depth": depth_norm,
        "selected_cvss": selected_cvss,
        "in_kev": in_kev,
        "has_poc": has_poc,
        "epss_score": epss_score,
        "admiralty_grades": admiralty_grades,
        "sources_used": sorted(admiralty_grades.keys()),
        "sources_skipped": sorted(set(sources_skipped)),
        "fallbacks": fallbacks,
        "nvd_fallback_satisfied": (not has_vulncheck_throttle) or has_nvd,
    }


def _norm_license(val: str | None) -> str:
    if not val:
        return ""
    return re.sub(r"[^a-z0-9]+", "", val.lower())


def audit_mcp_security_surface(
    tools: list[dict[str, Any]],
    *,
    capabilities: Any = None,
    license_spdx: str | None = None,
    readme_badge_license: str | None = None,
    epoch_seed: str = "chaos-cve-wave",
) -> dict[str, Any]:
    """Audit MCP tool annotations, sampling risk, schema token bloat, and SPDX drift."""
    canonical_entries: list[dict[str, Any]] = []
    findings: list[dict[str, str]] = []
    missing_annotations: list[str] = []

    for tool in sorted(tools, key=lambda t: str(t.get("name", ""))):
        name = str(tool.get("name", ""))
        annotations = tool.get("annotations") if isinstance(tool.get("annotations"), dict) else {}
        if not (
            isinstance(annotations.get("readOnlyHint"), bool)
            and isinstance(annotations.get("destructiveHint"), bool)
        ):
            missing_annotations.append(name)
        canonical_entries.append(
            {
                "name": name,
                "description": str(tool.get("description", "")),
                "inputSchema": tool.get("inputSchema", {}),
                "annotations": annotations,
            }
        )

    canonical_json = json.dumps(canonical_entries, sort_keys=True, separators=(",", ":"))
    tool_hash = f"manifest://sha256:{hashlib.sha256(canonical_json.encode('utf-8')).hexdigest()}"
    estimated_schema_tokens = math.ceil(len(canonical_json) / 4) if canonical_entries else 0
    ce_epoch_canary = f"CE-EPOCH-{hashlib.sha256(epoch_seed.encode('utf-8')).hexdigest()[:8]}"

    if missing_annotations:
        findings.append(
            {
                "rule_id": "MISSING_MCP_RISK_ANNOTATIONS",
                "level": "error",
                "message": f"Tools missing boolean readOnlyHint/destructiveHint: {', '.join(missing_annotations)}",
            }
        )

    caps_lower = json.dumps(capabilities or {}, sort_keys=True).lower()
    if "sampling" in caps_lower:
        findings.append(
            {
                "rule_id": "MCP_SAMPLING_HANDLER_FORBIDDEN",
                "level": "error",
                "message": "MCP sampling capability is forbidden (Unit 42 prompt-injection vector).",
            }
        )

    if len(canonical_entries) > MAX_EAGER_TOOLS or estimated_schema_tokens > MAX_EAGER_SCHEMA_TOKENS:
        findings.append(
            {
                "rule_id": "EAGER_TOOL_SCHEMA_BLOAT",
                "level": "warning",
                "message": (
                    f"{len(canonical_entries)} eager tools (~{estimated_schema_tokens} tokens) exceed "
                    f"4-tool / {MAX_EAGER_SCHEMA_TOKENS}-token ceiling; route via 4-tool lazy gateway "
                    f"with {ce_epoch_canary}."
                ),
            }
        )

    if license_spdx and readme_badge_license:
        if _norm_license(license_spdx) != _norm_license(readme_badge_license):
            findings.append(
                {
                    "rule_id": "LICENSE_BADGE_MISMATCH",
                    "level": "warning",
                    "message": (
                        f"SPDX LICENSE ({license_spdx}) disagrees with README badge ({readme_badge_license})."
                    ),
                }
            )

    return {
        "tool_hash": tool_hash,
        "tool_count": len(canonical_entries),
        "estimated_schema_tokens": estimated_schema_tokens,
        "ce_epoch_canary": ce_epoch_canary,
        "recommended_gateway_mode": (
            "lazy_4_tool_gateway"
            if len(canonical_entries) > MAX_EAGER_TOOLS or estimated_schema_tokens > MAX_EAGER_SCHEMA_TOKENS
            else "direct"
        ),
        "findings": findings,
        "compliant": len(findings) == 0,
    }


def sanitize_untrusted_intel_text(text: str) -> dict[str, Any]:
    """Strip bidi overrides, ANSI escapes, and indirect prompt-injection blocks."""
    redactions: list[str] = []
    cleaned = text

    if _BIDI_RE.search(cleaned):
        cleaned = _BIDI_RE.sub("", cleaned)
        redactions.append("bidi_override")
    if _ANSI_RE.search(cleaned):
        cleaned = _ANSI_RE.sub("", cleaned)
        redactions.append("ansi_escape")
    if _TAG_BLOCK_RE.search(cleaned):
        cleaned = _TAG_BLOCK_RE.sub("[REDACTED_CONTROL_BLOCK]", cleaned)
        redactions.append("control_tag_block")
    if _INJECTION_LINE_RE.search(cleaned):
        cleaned = _INJECTION_LINE_RE.sub("[REDACTED_INJECTION_DIRECTIVE]", cleaned)
        redactions.append("prompt_injection_directive")

    return {
        "sanitized_text": cleaned.strip(),
        "redactions": redactions,
        "was_modified": bool(redactions),
    }


def assert_safe_xml_payload(xml_text: str) -> None:
    """Fail closed on XML DTD / external entity declarations (XXE guard)."""
    if _XML_DTD_RE.search(xml_text):
        raise ValueError("XXE_ENTITY_FORBIDDEN: DTD or ENTITY declaration rejected.")


def build_sarif_report(
    findings: list[dict[str, str]],
    *,
    tool_name: str = "chaos-cve-governor",
) -> dict[str, Any]:
    """Emit a compact SARIF 2.1.0 report."""
    rules_seen: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []
    for item in findings:
        rid = str(item.get("rule_id", "GENERIC_FINDING"))
        lvl = str(item.get("level", "warning"))
        msg = str(item.get("message", ""))
        rules_seen.setdefault(
            rid,
            {"id": rid, "shortDescription": {"text": rid.replace("_", " ").title()}},
        )
        results.append(
            {
                "ruleId": rid,
                "level": lvl,
                "message": {"text": msg},
                "locations": [{"physicalLocation": {"artifactLocation": {"uri": "mcp://manifest"}}}],
            }
        )
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": tool_name,
                        "version": SCORING_VERSION,
                        "rules": list(rules_seen.values()),
                    }
                },
                "results": results,
            }
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ChaosEngine CVE & SSVC v2.1 Governor")
    parser.add_argument("--input", help="Path to JSON payload containing tools/records/cve fields.")
    parser.add_argument("--json", action="store_true", help="Emit compact JSON receipt.")
    parser.add_argument("--sarif", action="store_true", help="Emit SARIF 2.1.0 report.")
    args = parser.parse_args(argv)

    payload: dict[str, Any] = {}
    if args.input:
        with open(args.input, "r", encoding="utf-8") as fh:
            payload = json.load(fh)

    audit = audit_mcp_security_surface(
        payload.get("tools", []),
        capabilities=payload.get("capabilities"),
        license_spdx=payload.get("license_spdx"),
        readme_badge_license=payload.get("readme_badge_license"),
    )
    risk = calculate_composite_cve_risk(
        payload.get("cvss_score", 0.0),
        payload.get("epss_score", 0.0),
        in_kev=bool(payload.get("in_kev", False)),
        has_poc=bool(payload.get("has_poc", False)),
    )
    ssvc = evaluate_ssvc_deployer(
        payload.get("exploitation", "none"),
        bool(payload.get("automatable", False)),
        payload.get("technical_impact", "partial"),
        payload.get("mission_well_being", "low"),
        kev_due_date_hours=payload.get("kev_due_date_hours"),
    )
    receipt = {"risk": risk, "ssvc": ssvc, "mcp_audit": audit}
    out = build_sarif_report(audit["findings"]) if args.sarif else receipt
    sys.stdout.write(json.dumps(out, sort_keys=True, separators=(",", ":")) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
