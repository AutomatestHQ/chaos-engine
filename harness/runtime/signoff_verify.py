#!/usr/bin/env python3
"""SHA-256 artifact-bound adversarial signoff verification (`tool.py signoff-verify`, #712)."""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any
def compute_artifact_digests(artifacts: list[Path]) -> tuple[dict[str, str], str]:
    """Compute SHA-256 digests per artifact plus one deterministic bundle digest."""
    per_file: dict[str, str] = {}
    for p in artifacts:
        if not p.is_file():
            raise FileNotFoundError(f"missing artifact: {p}")
        per_file[p.as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    canonical = "\n".join(f"{k}:{per_file[k]}" for k in sorted(per_file))
    bundle = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return per_file, bundle
def verify_signoff(artifacts: list[Path], receipt_path: Path) -> tuple[int, dict[str, Any]]:
    """Verify reviewer PASS receipts match exact current SHA-256 bytes of every delivered artifact."""
    if not artifacts:
        return 2, {"status": "FAIL", "error": "at least one --artifact path is required"}
    if not receipt_path.is_file():
        return 2, {"status": "FAIL", "error": f"missing signoff receipt: {receipt_path}"}
    try:
        current, bundle = compute_artifact_digests(artifacts)
    except FileNotFoundError as exc:
        return 2, {"status": "FAIL", "error": str(exc)}
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return 2, {"status": "FAIL", "error": f"invalid signoff receipt JSON: {exc}"}
    if not isinstance(receipt, dict):
        return 2, {"status": "FAIL", "error": "signoff receipt must be a JSON object"}
    errors: list[str] = []
    author = str(receipt.get("author") or "").strip().casefold()
    reviewers = receipt.get("reviewers") or []
    if not isinstance(reviewers, list) or not reviewers:
        errors.append("receipt must list at least one independent reviewer verdict")
    else:
        for idx, rev in enumerate(reviewers, 1):
            if not isinstance(rev, dict):
                errors.append(f"reviewer entry #{idx} must be an object")
                continue
            r_name = str(rev.get("reviewer") or "").strip()
            verdict = str(rev.get("status") or "").strip().upper()
            if not r_name:
                errors.append(f"reviewer entry #{idx} missing reviewer id")
            elif author and r_name.casefold() == author:
                errors.append(f"self-review forbidden: author {r_name} cannot sign off own artifact")
            if verdict != "PASS":
                errors.append(f"reviewer {r_name or idx} did not PASS (status={verdict!r})")
    rec_artifacts = receipt.get("artifacts")
    rec_bundle = str(receipt.get("bundle_sha256") or "")
    if not isinstance(rec_artifacts, dict) or not rec_artifacts:
        errors.append("receipt missing artifacts SHA-256 map")
    else:
        matched_all = True
        for path_str, expected_sha in current.items():
            matched = rec_artifacts.get(path_str)
            if not matched and len(current) == 1:
                matched = rec_artifacts.get(Path(path_str).name)
            if not matched:
                matched_all = False
                errors.append(f"artifact not covered by signoff receipt: {path_str}")
            elif str(matched).lower() != expected_sha.lower():
                errors.append(f"SHA-256 mismatch (tampered after review): {path_str}")
        if rec_bundle and matched_all and rec_bundle.lower() != bundle.lower():
            errors.append("bundle_sha256 mismatch")
    code = 2 if errors else 0
    return code, {
        "status": "FAIL" if errors else "PASS",
        "errors": errors,
        "bundle_sha256": bundle,
        "artifacts": current,
    }
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="tool.py signoff-verify", description=__doc__)
    p.add_argument("--artifact", type=Path, action="append", required=True)
    p.add_argument("--receipt", type=Path, required=True)
    p.add_argument("--write-template", action="store_true", help="Write baseline SHA-256 artifact map into receipt for testing/workflows")
    p.add_argument("--reviewer", action="append", default=["reviewer-1"])
    p.add_argument("--author", default="writer")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if a.write_template:
        per_file, bundle = compute_artifact_digests(a.artifact)
        doc = {
            "author": a.author,
            "reviewers": [{"reviewer": r, "status": "PASS"} for r in a.reviewer],
            "artifacts": per_file,
            "bundle_sha256": bundle,
        }
        a.receipt.parent.mkdir(parents=True, exist_ok=True)
        a.receipt.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(doc, indent=2))
        return 0
    code, res = verify_signoff(a.artifact, a.receipt)
    print(json.dumps(res, indent=2))
    return code
if __name__ == "__main__":
    raise SystemExit(main())
