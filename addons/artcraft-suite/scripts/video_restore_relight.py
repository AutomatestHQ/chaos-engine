#!/usr/bin/env python3
"""Thin delegator for presenter plate cleanup via chaos://chaos-cut."""
from __future__ import annotations
import json, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
SKILL_URI = "chaos://chaos-cut/skills/presenter-plate-cleanup/SKILL.md"
TARGET_URI = "chaos://chaos-cut/shared/scripts/restore_and_relight_presenter.py"
def _resolve_uri(uri: str, repo_root: Path | None = None) -> dict[str, object]:
    for _cand in (ROOT / "harness", ROOT):
        if (_cand / "runtime").is_dir() and str(_cand) not in sys.path:
            sys.path.insert(0, str(_cand))
    from runtime import skill_overlay  # noqa: PLC0415
    resolver = getattr(skill_overlay, "resolve_chaos_uri", None)
    if callable(resolver):
        return resolver(uri, repo_root=repo_root or ROOT, include_siblings=True)
    return {"status": "OPTIONAL_ABSENT", "uri": uri, "repo_id": "chaos-cut", "path": None, "reason": "resolve-chaos-uri-unavailable"}
def resolve_delegate(repo_root: Path | None = None) -> dict[str, object]:
    return _resolve_uri(TARGET_URI, repo_root=repo_root)
def main(argv: list[str] | None = None) -> int:
    res = resolve_delegate()
    status, target = str(res.get("status", "BROKEN")), res.get("path")
    if status != "RESOLVED" or not target:
        print(json.dumps({"status": status, "uri": TARGET_URI, "skill_uri": SKILL_URI, "reason": res.get("reason", "repo-not-mounted"), "hint": "Clone/mount AutomatestHQ/chaos-cut beside chaos-engine to run presenter plate cleanup."}, indent=2), file=sys.stderr)
        return 2
    args = list(sys.argv[1:] if argv is None else argv)
    return subprocess.run([sys.executable, str(target), *args], check=False).returncode
if __name__ == "__main__":
    raise SystemExit(main())
