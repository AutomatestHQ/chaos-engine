#!/usr/bin/env python3
"""Verify 40-char SHA workflow pins, signed HEAD commit, and SBOM/SLSA presence (#1301)."""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "harness") not in sys.path:
    sys.path.insert(0, str(ROOT / "harness"))
from runtime import corp_client  # noqa: E402
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Pre-merge corporate repo-posture verifier")
    ap.add_argument("--repo", type=Path, default=ROOT)
    ap.add_argument("--require-sbom-slsa", action="store_true")
    ap.add_argument("--require-signed-commit", action="store_true")
    ns = ap.parse_args(argv)
    rep = corp_client.verify_repo_posture(
        ns.repo, require_sbom_slsa=ns.require_sbom_slsa, require_signed_commit=ns.require_signed_commit,
    )
    print(json.dumps(rep, sort_keys=True))
    return 0 if rep["ok"] else 1
if __name__ == "__main__":
    raise SystemExit(main())
