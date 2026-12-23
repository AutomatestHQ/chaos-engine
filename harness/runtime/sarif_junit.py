#!/usr/bin/env python3
"""Pure-stdlib SARIF 2.1.0 and JUnit XML finding emitters.

SPDX-License-Identifier: MIT
Zero external dependencies. Cross-OS safe POSIX URI normalization.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any
import xml.etree.ElementTree as ET

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
_LEVEL_MAP = {
    "p0": "error",
    "p1": "error",
    "critical": "error",
    "high": "error",
    "error": "error",
    "p2": "warning",
    "medium": "warning",
    "warn": "warning",
    "warning": "warning",
    "p3": "note",
    "low": "note",
    "info": "note",
    "note": "note",
    "none": "none",
}


def _norm_level(raw: Any) -> str:
    return _LEVEL_MAP.get(str(raw or "warning").strip().lower(), "warning")


def _pos_int(raw: Any) -> int | None:
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return None
    return val if val >= 1 else None


def emit_sarif(
    findings: Iterable[Mapping[str, Any]],
    tool_name: str = "chaos-engine",
    version: str = "0.1.0",
) -> dict[str, Any]:
    """Emit a deterministic SARIF 2.1.0 report dict from generic finding mappings."""
    rules: list[dict[str, Any]] = []
    seen_rules: set[str] = set()
    results: list[dict[str, Any]] = []
    for item in findings:
        rule_id = str(item.get("rule_id") or item.get("id") or "CE-RULE")
        level = _norm_level(item.get("level") or item.get("severity"))
        message = str(item.get("message") or "")
        if rule_id not in seen_rules:
            seen_rules.add(rule_id)
            rule: dict[str, Any] = {"id": rule_id, "shortDescription": {"text": message or rule_id}}
            help_text = item.get("help") or item.get("description")
            if help_text:
                rule["fullDescription"] = {"text": str(help_text)}
            rules.append(rule)
        result: dict[str, Any] = {"ruleId": rule_id, "level": level, "message": {"text": message}}
        raw_path = item.get("path") or item.get("file") or item.get("uri")
        if raw_path:
            uri = str(raw_path).replace("\\", "/")
            phys: dict[str, Any] = {"artifactLocation": {"uri": uri}}
            line = _pos_int(item.get("line") if "line" in item else item.get("start_line"))
            if line is not None:
                region: dict[str, Any] = {"startLine": line}
                col = _pos_int(item.get("column") if "column" in item else item.get("start_column"))
                if col is not None:
                    region["startColumn"] = col
                phys["region"] = region
            result["locations"] = [{"physicalLocation": phys}]
        fps = item.get("partial_fingerprints")
        if isinstance(fps, Mapping) and fps:
            result["partialFingerprints"] = {str(k): str(v) for k, v in fps.items()}
        elif item.get("fingerprint"):
            result["partialFingerprints"] = {"primary": str(item["fingerprint"])}
        results.append(result)
    return {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {"driver": {"name": tool_name, "version": version, "rules": rules}},
                "results": results,
            }
        ],
    }


def emit_junit_xml(
    findings: Iterable[Mapping[str, Any]],
    suite_name: str = "chaos-engine",
) -> str:
    """Emit XML-escaped JUnit report text where error-level findings become failures."""
    items = list(findings)
    failures = 0
    suite = ET.Element("testsuite", name=suite_name, tests=str(len(items)))
    for item in items:
        rule_id = str(item.get("rule_id") or item.get("id") or "CE-RULE")
        loc = str(item.get("path") or item.get("file") or item.get("uri") or "").replace("\\", "/")
        case = ET.SubElement(suite, "testcase", classname=loc or suite_name, name=rule_id)
        if _norm_level(item.get("level") or item.get("severity")) == "error":
            failures += 1
            node = ET.SubElement(case, "failure", type=rule_id, message=str(item.get("message") or ""))
            node.text = f"{loc}:{item.get('line', '')} {item.get('message', '')}".strip()
    suite.set("failures", str(failures))
    return ET.tostring(suite, encoding="unicode")
