"""NV-ACES 5-dimension paired uplift rubric and skill-card generator (#1132)."""
from __future__ import annotations
import json
from pathlib import Path


def score_pair(cases: list[dict]) -> dict:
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
    uplift = float(cases[0].get("uplift_pct") or 0) if cases else 0.0
    if "uplift_pct" in (cases[0] if cases else {}):
        uplift = sum(float(c.get("uplift_pct") or 0) for c in cases) / len(cases)
    ok = uplift >= 0.0 and decoy_false <= float(cases[0].get("baseline_decoy") or 1)
    return {
        "security": security, "correctness": correctness, "discoverability": discover,
        "effectiveness": effect, "efficiency": effic, "decoy_false_trigger": decoy_false,
        "average_uplift_pct": uplift, "ok": ok and security == 1.0,
        "hooks_executed": all(c.get("hook_ran", True) for c in cases),
        "mcp_executed": all(c.get("mcp_ran", True) for c in cases),
    }


def skill_card(meta: dict) -> dict:
    keys = ("owner", "spdx_license", "use_case", "dependencies", "known_risks", "output_contract", "dataset_digest", "5d_uplift_summary")
    return {k: meta.get(k) for k in keys}


def write_card(path: Path, meta: dict) -> Path:
    path = Path(path)
    path.write_text(json.dumps(skill_card(meta), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
