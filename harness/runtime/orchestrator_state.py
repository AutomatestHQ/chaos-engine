"""Live orchestrator status outside the transcript (#576)."""
from __future__ import annotations
import json
from pathlib import Path
def _path(root: Path) -> Path:
    return Path(root) / ".chaos-engine-state" / "orchestrator.json"
def save(
    root: Path,
    *,
    pull_requests: list[int],
    shas: list[str],
    open_slices: list[str],
    review1: list[str] | None = None,
    ci: list[str] | None = None,
    ci_analyst: list[str] | None = None,
) -> dict[str, list]:
    payload = {
        "pull_requests": [int(number) for number in pull_requests],
        "shas": [str(sha) for sha in shas],
        "open_slices": [str(name) for name in open_slices],
        "review1": [str(r) for r in (review1 or [])],
        "ci": [str(c) for c in (ci or [])],
        "ci_analyst": [str(a) for a in (ci_analyst or [])],
    }
    path = _path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload
def load(root: Path) -> dict[str, list]:
    path = _path(root)
    if not path.is_file():
        return {"pull_requests": [], "shas": [], "open_slices": [], "review1": [], "ci": [], "ci_analyst": []}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("orchestrator state must be an object")
    return {
        "pull_requests": [int(number) for number in raw.get("pull_requests") or []],
        "shas": [str(sha) for sha in raw.get("shas") or []],
        "open_slices": [str(name) for name in raw.get("open_slices") or []],
        "review1": [str(r) for r in raw.get("review1") or []],
        "ci": [str(c) for c in raw.get("ci") or []],
        "ci_analyst": [str(a) for a in raw.get("ci_analyst") or []],
    }
def head_ci_status_path(root: Path) -> Path:
    return Path(root) / ".chaos-engine-state" / "ci-head-status.json"
def default_ci_analyst_report(sha: str) -> str:
    short = str(sha or "").strip()[:12] or "head"
    return f".chaos-engine-state/ci-analyst-{short}.md"
def record_head_ci_status(
    root: Path,
    *,
    sha: str,
    status: str,
    red_checks: list[str] | tuple[str, ...] = (),
    report_path: str | None = None,
) -> dict[str, object]:
    """Persist watched-head CI status for the red-head analyst edit gate (#653/#665)."""
    normalized = str(status or "").strip().casefold()
    clean_sha = str(sha or "").strip()
    report = str(report_path or "").strip() or default_ci_analyst_report(clean_sha)
    payload: dict[str, object] = {
        "sha": clean_sha,
        "status": normalized if normalized in {"red", "green", "pending", "merged"} else "pending",
        "red_checks": [str(item) for item in red_checks if str(item).strip()],
        "analyst_report": report,
    }
    path = head_ci_status_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload
def load_head_ci_status(root: Path) -> dict[str, object]:
    path = head_ci_status_path(root)
    if not path.is_file():
        return {"sha": "", "status": "pending", "red_checks": [], "analyst_report": ""}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"sha": "", "status": "pending", "red_checks": [], "analyst_report": ""}
    if not isinstance(raw, dict):
        return {"sha": "", "status": "pending", "red_checks": [], "analyst_report": ""}
    return {
        "sha": str(raw.get("sha") or ""),
        "status": str(raw.get("status") or "pending").casefold(),
        "red_checks": [str(item) for item in raw.get("red_checks") or [] if str(item).strip()],
        "analyst_report": str(raw.get("analyst_report") or ""),
    }
