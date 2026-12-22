"""Zero-pickle GEPA JSON proposer: Pareto frontier over quality, privacy, cost."""
from __future__ import annotations
import json
from pathlib import Path

def propose(candidates: list[dict], dest: Path) -> dict:
    clean = [c for c in candidates if int(c.get("privacy_leak_score", 1)) == 0]
    frontier = []
    for cand in clean:
        dominated = False
        for other in clean:
            if other is cand:
                continue
            better_or_eq = (
                float(other["quality"]) >= float(cand["quality"])
                and int(other["token_cost"]) <= int(cand["token_cost"])
            )
            strictly = float(other["quality"]) > float(cand["quality"]) or int(other["token_cost"]) < int(cand["token_cost"])
            if better_or_eq and strictly:
                dominated = True
                break
        if not dominated:
            frontier.append(cand)
    payload = {"frontier": frontier, "rejected_privacy": len(candidates) - len(clean)}
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return payload
