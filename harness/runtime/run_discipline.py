"""Cross-run defect attempts, budget elapsed reports, opt-in scheduler guard (#1123)."""
from __future__ import annotations
import json, os, time
from pathlib import Path
WARN_AT = 3
def _ledger(root: Path) -> Path:
  return Path(root) / ".chaos-engine-run" / "defect-attempts.json"
def record_attempt(root: Path, defect: str) -> dict:
  path = _ledger(root)
  path.parent.mkdir(parents=True, exist_ok=True)
  data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
  n = int(data.get(defect, 0)) + 1
  data[defect] = n
  path.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
  warn = n >= WARN_AT
  blocked = unattended_guard(os.environ.get("CHAOS_ENGINE_INITIATOR_KIND", "person"), os.environ.get("CHAOS_ENGINE_WATCHED", "1") not in {"0", "false", "no"}, hour_runs=0, day_runs=0, steps=n, handoff_depth=0, handoffs=0)
  return {"defect": defect, "attempts": n, "warn": warn, "unattended": blocked, "message": f"warn: defect {defect} attempt {n}" if warn else ""}
def budget_report(started: float, budget_s: float, now: float | None = None) -> dict:
  elapsed = (time.time() if now is None else now) - started
  return {"elapsed_s": round(elapsed, 3), "budget_s": budget_s, "remaining_s": round(budget_s - elapsed, 3)}
def scheduler_flag(command: str, *, enabled: bool, scheduler: str = "") -> dict:
  if not enabled:
    return {"flagged": False, "unchanged": True}
  import re
  sched = str(scheduler or "").strip() or "gpusched"
  segs = [s.strip() for s in re.split(r"(?:&&|\|\||[;\n|&])", str(command or "")) if s.strip() and not s.lstrip().startswith("#")]
  inside = bool(segs) and all((t := s.split()[0]) == sched or t.endswith("/" + sched) for s in segs)
  return {"flagged": not inside, "command": command, "scheduler": sched}
def guard_enabled() -> bool:
  return os.environ.get("CHAOS_ENGINE_REQUIRE_SCHEDULER", "").strip() in {"1", "true", "yes"}
def unattended_guard(initiator_kind, watched, **caps):
  from runtime.cob_openbot import unattended_block
  return unattended_block(initiator_kind, watched, **caps)
