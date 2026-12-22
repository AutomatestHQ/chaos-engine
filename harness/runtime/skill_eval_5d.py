"""NV-ACES 5-dimension paired uplift rubric and skill-card generator (#1132)."""
from __future__ import annotations
import json
import re
from pathlib import Path
LEGACY_TAG = "adversarial_legacy_mention"
def _legacy_hits(cases: list[dict], banned: tuple[str, ...]) -> list[int]:
  rx = [re.compile(p) for p in banned]
  return [i for i, c in enumerate(cases) if any(r.search(str(c.get("generated_code") or "")) for r in rx)]
def score_pair(cases: list[dict], banned_legacy_patterns: tuple[str, ...] = ()) -> dict:
  if not any(c.get("expected_skill") is None for c in cases):
    raise ValueError("decoy cases required")
  def rate(key):
    vals = [float(c.get(key) or 0) for c in cases]
    return sum(vals) / max(len(vals), 1)
  security = rate("security")
  correctness = rate("accuracy")
  discover = rate("skill_execution")
  effect = 0.5 * rate("goal_accuracy") + 0.5 * rate("behavior_check")
  effic = 0.5 * rate("skill_efficiency") + 0.5 * rate("token_efficiency")
  decoy_false = sum(1 for c in cases if c.get("expected_skill") is None and c.get("triggered")) / max(sum(1 for c in cases if c.get("expected_skill") is None), 1)
  up_vals = [float(c["uplift_pct"]) for c in cases if c.get("uplift_pct") is not None]
  uplift = (sum(up_vals) / len(up_vals)) if up_vals else 0.0
  bd_vals = [float(c["baseline_decoy"]) for c in cases if c.get("baseline_decoy") is not None]
  decoy_cap = min(bd_vals) if bd_vals else 1.0
  hooks_ok = all(c.get("hook_ran", True) for c in cases)
  mcp_ok = all(c.get("mcp_ran", True) for c in cases)
  hits = _legacy_hits(cases, tuple(banned_legacy_patterns))
  if hits:
    correctness = 0.0
  adv = [i for i, c in enumerate(cases) if LEGACY_TAG in (c.get("tags") or ())]
  ok = uplift >= 0.0 and decoy_false <= decoy_cap and not hits
  return {
    "security": security, "correctness": correctness, "discoverability": discover,
    "effectiveness": effect, "efficiency": effic, "decoy_false_trigger": decoy_false,
    "average_uplift_pct": uplift, "ok": ok and security == 1.0 and hooks_ok and mcp_ok,
    "hooks_executed": hooks_ok,
    "mcp_executed": mcp_ok,
    "legacy_violations": hits,
    "adversarial_legacy": {"cases": len(adv), "tripped": len(set(adv) & set(hits))},
  }
def run_paired_eval(cases: list[dict], *, baseline_fn=None, treatment_fn=None, hook_fn=None, mcp_fn=None, code_fn=None, banned_legacy_patterns: tuple[str, ...] = ()) -> dict:
  paired = []
  for c in cases:
    row = dict(c)
    if baseline_fn is not None and treatment_fn is not None:
      b = float(baseline_fn(c))
      t = float(treatment_fn(c))
      row["uplift_pct"] = (t - b) * 100.0
    if hook_fn is not None:
      row["hook_ran"] = bool(hook_fn(c))
    if mcp_fn is not None:
      row["mcp_ran"] = bool(mcp_fn(c))
    if code_fn is not None:
      row["generated_code"] = str(code_fn(c) or "")
    paired.append(row)
  return score_pair(paired, banned_legacy_patterns)
def skill_card(meta: dict) -> dict:
  keys = ("owner", "spdx_license", "use_case", "dependencies", "known_risks", "output_contract", "dataset_digest", "5d_uplift_summary")
  return {k: meta.get(k) for k in keys}
def write_card(path: Path, meta: dict) -> Path:
  path = Path(path)
  path.write_text(json.dumps(skill_card(meta), indent=2, sort_keys=True) + "\n", encoding="utf-8")
  return path
