#!/usr/bin/env python3
"""Stdlib-only deterministic scorer for JevEval explicit-question specs (#855 WS-6)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def score_answers(spec: dict[str, Any], answers: dict[str, Any]) -> dict[str, Any]:
    """Deterministically score binary question responses with evidence and critical gates."""
    questions = spec.get("questions")
    if not isinstance(questions, list) or not questions:
        raise ValueError("spec.questions must be a non-empty list")
    threshold = float(spec.get("pass_threshold", 0.75))
    if not (0.0 <= threshold <= 1.0):
        raise ValueError("pass_threshold must be between 0.0 and 1.0")

    total_weight = 0.0
    earned_weight = 0.0
    critical_failures: list[str] = []
    results: list[dict[str, Any]] = []

    for item in questions:
        qid = str(item.get("id") or "").strip()
        if not qid:
            raise ValueError("question id is required")
        weight = float(item.get("weight", 1))
        if weight <= 0:
            raise ValueError(f"question {qid} weight must be positive")
        critical = bool(item.get("critical", False))
        evidence_required = bool(item.get("evidence_required", False))

        raw = answers.get(qid)
        if isinstance(raw, bool):
            ans_bool = raw
            evidence = ""
        elif isinstance(raw, dict):
            ans_bool = raw.get("answer") is True
            evidence = str(raw.get("evidence") or "").strip()
        else:
            ans_bool = False
            evidence = ""

        missing_evidence = ans_bool and evidence_required and not evidence
        ok = ans_bool and not missing_evidence
        total_weight += weight
        if ok:
            earned_weight += weight
        elif critical:
            critical_failures.append(qid)

        results.append({
            "id": qid,
            "passed": ok,
            "weight": weight,
            "critical": critical,
            "missing_evidence": missing_evidence,
        })

    score = round(earned_weight / total_weight, 4) if total_weight > 0 else 0.0
    passed = score >= threshold and not critical_failures
    return {
        "score": score,
        "threshold": threshold,
        "earned_weight": earned_weight,
        "total_weight": total_weight,
        "critical_failures": critical_failures,
        "passed": passed,
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--answers", type=Path, required=True)
    args = parser.parse_args(argv)
    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    answers = json.loads(args.answers.read_text(encoding="utf-8"))
    report = score_answers(spec, answers)
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
