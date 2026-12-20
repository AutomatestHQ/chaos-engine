"""Labels for one design-loop round. Pure. Does not change round caps."""

from __future__ import annotations

import statistics
import sys
from pathlib import Path

_BASE = Path(__file__).resolve().parents[3]
for _rt in (_BASE / "runtime", _BASE / "harness" / "runtime"):
    if _rt.is_dir() and str(_rt) not in sys.path:
        sys.path.insert(0, str(_rt))

import honesty

_FAIL = frozenset({"failed", "fail"})


def _measured(checks: object) -> list[dict]:
    if not isinstance(checks, list):
        return []
    kept: list[dict] = []
    for check in checks:
        if not isinstance(check, dict):
            continue
        if check.get("ran") is True and check.get("howObtained") in honesty.MEASURED:
            kept.append(check)
    return kept


def _verdict_contradicts(row: dict) -> bool:
    """A review line that disagrees with a measured check stays unverified.

    ``model-only`` is not in the measured set, so it leaves the mechanical
    label alone. "looks fine to me" is not a measurement.
    """
    verdict = " ".join(str(row.get("verdict") or "").split()).casefold()
    if not verdict or verdict == "looks fine to me":
        return False
    verdict_pass = verdict in honesty.PASS_STATUS
    groups: dict[str, list[dict]] = {}
    for check in _measured(row.get("checks")):
        groups.setdefault(str(check.get("id") or ""), []).append(check)
    for group in groups.values():
        status = str(group[-1].get("status") or "").strip().casefold()
        check_pass = status in honesty.PASS_STATUS
        check_fail = status in _FAIL
        if verdict_pass and check_fail:
            return True
        if not verdict_pass and check_pass:
            return True
    return False


def _numbers(row: dict) -> tuple[bool, bool]:
    before = row.get("actionable_before")
    after = row.get("actionable_after")
    if isinstance(before, bool) or isinstance(after, bool):
        return False, False
    if not isinstance(before, (int, float)) or not isinstance(after, (int, float)):
        return False, False
    return after < before, before == after


def label_round(row: dict, previous: dict | None = None) -> str:
    """rejected, unverified, improved, cycle, or unchecked."""
    if not isinstance(row, dict) or not str(row.get("tool") or "").strip():
        return "unchecked"
    if isinstance(previous, dict) and row.get("artifact_sha256") == previous.get("artifact_sha256"):
        return "cycle"
    if _verdict_contradicts(row):
        return "unverified"
    mechanical = row.get("mechanical_pass") is True
    viewed = row.get("viewed") is not False
    down, equal = _numbers(row)
    if row.get("round") == 1 and previous is None:
        if mechanical and viewed:
            return "improved"
        if not mechanical:
            return "rejected"
        return "unverified"
    if not mechanical and down:
        return "rejected"
    if mechanical and equal:
        return "unverified"
    if mechanical and down and viewed:
        return "improved"
    return "unverified"


def compute_calibration_offset(owner_score: float, raw_critic_median: float) -> float:
 return round(float(owner_score) - float(raw_critic_median), 3)
def aggregate_critics(critics: list[dict], *, audio_axes: tuple[str, ...] = ("sound",), spread_limit: float = 10.0, calibration_offset: float = 0.0, target_bar: float | None = None) -> dict:
 if len(critics) < 2: raise ValueError("need >= 2 zero-context critics")
 axes, norm = set(), []
 for c in critics:
  if c.get("saw_self_score") or c.get("saw_builder_narrative"): raise ValueError("zero-context critic violation")
  sc = dict(c.get("scores") or {})
  if c.get("vision_only"):
   for ax in audio_axes: sc[ax] = "not reviewed"
  axes.update(sc); norm.append(sc)
 raw, cal, sp, tb = {}, {}, {}, []
 for ax in sorted(axes):
  vs = [float(s[ax]) for s in norm if ax in s and isinstance(s[ax], (int, float)) and not isinstance(s[ax], bool)]
  if not vs: raw[ax] = cal[ax] = "not reviewed"; continue
  m, d = float(statistics.median(vs)), float(max(vs) - min(vs))
  raw[ax], cal[ax], sp[ax] = round(m, 3), round(m + float(calibration_offset), 3), round(d, 3)
  if d > spread_limit: tb.append(ax)
 rev = [v for v in cal.values() if isinstance(v, float)]
 return {"raw_medians": raw, "calibrated_medians": cal, "calibration_offset": float(calibration_offset), "spreads": sp, "needs_tiebreaker": bool(tb), "tiebreaker_axes": tb, "stop_gate_pass": None if target_bar is None else (bool(rev) and all(v >= target_bar for v in rev) and not any(ax in audio_axes and cal.get(ax) == "not reviewed" for ax in axes))}
def tag_claim_basis(claim: dict) -> str:
 return "measured" if isinstance(claim, dict) and claim.get("ran") is True and (claim.get("howObtained") in honesty.MEASURED or (bool(claim.get("evidence_cmd")) and claim.get("exit_code") is not None)) else "eyeballed"
def select_best_round(rounds: list[dict]) -> dict:
 if not rounds: raise ValueError("rounds list is empty")
 rk = lambda r: (int(int(r.get("hard_ban_hits") or 0) == 0), int(r.get("mechanical_pass") is True), float(r.get("calibrated_score", r.get("score", 0.0))), -int(r.get("round") or 0))
 b, lt = max(rounds, key=rk), rounds[-1]
 return {"best_round": int(b.get("round") or 0), "best_round_commit": str(b.get("commit") or ""), "best_score": float(b.get("calibrated_score", b.get("score", 0.0))), "latest_round": int(lt.get("round") or 0), "revert_required": rk(lt)[:3] < rk(b)[:3]}
def compact_resume_state(brief_path: str, rounds: list[dict]) -> dict:
 return {"brief_path": brief_path, "last_rounds": list(rounds[-2:]), "best": select_best_round(rounds) if rounds else None}
