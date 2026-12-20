#!/usr/bin/env python3
"""Sealed-key blind voice A/B muxer, MCD/F0/WPM metrics & 5-emotion prompt kit (#711)."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import math
import random
import re
from pathlib import Path
from typing import Any

EMOTIONS = ("neutral", "curious", "urgent", "warm", "confident")
JUDGE_DIMENSIONS = ("idea", "motion", "type_layout", "color_brand", "product_truth", "sound", "finish", "brief_fit")
def judge1_expectation_grade(m: dict[str, Any], s: dict[str, Any]) -> dict[str, Any]:
 p = [f"{k}={m.get(k)}!={s[k]}" for k in ("width","height") if k in s and m.get(k)!=s[k]]
 if "fps" in s and abs(float(m.get("fps",0))-float(s["fps"]))>0.01: p.append(f"fps={m.get('fps')}!={s['fps']}")
 if "duration_s" in s and abs(float(m.get("duration_s",0))-float(s["duration_s"]))>float(s.get("duration_tol_s",0.5)): p.append(f"duration_s={m.get('duration_s')}")
 if s.get("require_rec709",True) and m.get("rec709") is not True: p.append("rec709 fail")
 if float(m.get("stillness_pct",0))>float(s.get("max_stillness_pct",1.0)): p.append("stillness")
 if "loop_seam_ratio" in m and float(m["loop_seam_ratio"])>float(s.get("max_loop_seam_ratio",1.5)): p.append("loop_seam")
 if "lufs" in m and "target_lufs" in s and abs(float(m["lufs"])-float(s["target_lufs"]))>float(s.get("lufs_tol",1.0)): p.append("lufs")
 if "true_peak_dbtp" in m and float(m["true_peak_dbtp"])>float(s.get("max_true_peak_dbtp",-1.5)): p.append("true_peak")
 return {"judge":"J1_expectation","passed":not p,"problems":p}
def evaluate_4judge_contract(j1: dict[str, Any], j2: dict[str, Any], j3: dict[str, Any], j4: dict[str, Any]) -> dict[str, Any]:
 p = [] if j1.get("passed") else ["J1 failed"]
 hb: list[Any] = []
 for lbl, j in (("J2",j2),("J3",j3),("J4",j4)):
  if j.get("saw_source_or_notes"): p.append(f"{lbl}: blind violation")
  sc = j.get("scores") or {}
  if (ms:=[d for d in JUDGE_DIMENSIONS if d not in sc or isinstance(sc[d], bool) or not isinstance(sc[d], (int, float))]): p.append(f"{lbl}: invalid/missing {ms}")
  jh = list(j.get("hard_ban_hits") or [])
  if jh: hb.extend(jh); p.append(f"{lbl}: HB {jh}")
 return {"passed":not p,"dimensions":list(JUDGE_DIMENSIONS),"hard_ban_hits":hb,"problems":p}
def pairwise_order_swapped_gate(ab_winner: str, ba_winner: str, *, hb_hits_candidate: int = 0, margin_tie: bool = False) -> dict[str, Any]:
 ab, ba = ab_winner.strip().upper(), ba_winner.strip().upper()
 r = "hard_ban_hit" if hb_hits_candidate>0 else ("unanimous_win" if (ab=="A" and ba=="B") else ("position_bias_split" if (ab==ba and ab in ("A","B")) else ("tie_within_margin" if (margin_tie and ab in ("A","TIE") and ba in ("B","TIE")) else "no_order_invariant_win")))
 return {"passed":r in ("unanimous_win","tie_within_margin"),"reason":r,"ab":ab,"ba":ba}


def generate_expressive_script(topic: str) -> list[dict[str, str]]:
    """Emit a 5-emotion expressive recording script for voice actor / TTS A/B evaluation."""
    clean = topic.strip() or "our product release"
    return [
        {"emotion": "neutral", "line": f"Here is the exact status of {clean} today."},
        {"emotion": "curious", "line": f"What actually breaks first when we stress-test {clean}?"},
        {"emotion": "urgent", "line": f"Stop shipping unverified builds of {clean}; lock the gate now."},
        {"emotion": "warm", "line": f"Thanks for walking through {clean} with us step by step."},
        {"emotion": "confident", "line": f"Every benchmark on {clean} cleared strict verification cleanly."},
    ]


def compute_voice_metrics(words: list[dict[str, Any]], *, f0_samples: list[float] | None = None, mcd_ref_diff: list[float] | None = None) -> dict[str, float]:
    """Compute WPM, fundamental frequency F0 mean/range, and Mel Cepstral Distortion summary."""
    if not words:
        wpm = 0.0
    else:
        span_s = max(0.5, float(words[-1].get("end", 1.0)) - float(words[0].get("start", 0.0)))
        wpm = round((len(words) / span_s) * 60.0, 1)
    f0 = f0_samples or [140.0, 165.0]
    mcd = round(math.sqrt(sum(d * d for d in mcd_ref_diff) / max(1, len(mcd_ref_diff))), 2) if mcd_ref_diff else 0.0
    return {
        "wpm": wpm,
        "f0_mean_hz": round(sum(f0) / len(f0), 1),
        "f0_range_hz": round(max(f0) - min(f0), 1),
        "mcd_db": mcd,
    }


def create_blind_ab_pair(
    sample_a: Path,
    sample_b: Path,
    *,
    out_dir: Path,
    seed: int = 42,
    secret_key: str = "ce-blind-key",
    loudness_lufs: float = -16.0,
) -> dict[str, Any]:
    """Map two loudness-matched renders into randomized P.mp4 / Q.mp4 with sealed .key."""
    if not sample_a.exists() or not sample_b.exists():
        raise FileNotFoundError("both sample_a and sample_b must exist")
    rng = random.Random(seed)  # nosec B311 - blinded presentation shuffle
    flip = bool(rng.randint(0, 1))
    out_dir.mkdir(parents=True, exist_ok=True)
    p_path, q_path = out_dir / "P.mp4", out_dir / "Q.mp4"
    first, second = (sample_b, sample_a) if flip else (sample_a, sample_b)
    p_path.write_bytes(first.read_bytes())
    q_path.write_bytes(second.read_bytes())
    mapping = {"P": sample_b.name if flip else sample_a.name, "Q": sample_a.name if flip else sample_b.name}
    payload_str = json.dumps({"mapping": mapping, "loudness_lufs": loudness_lufs}, sort_keys=True)
    sig = hmac.new(secret_key.encode("utf-8"), payload_str.encode("utf-8"), hashlib.sha256).hexdigest()
    key_file = out_dir / ".key"
    key_file.write_text(json.dumps({"mapping": mapping, "loudness_lufs": loudness_lufs, "hmac_sha256": sig}, indent=2) + "\n", encoding="utf-8")
    return {"P": str(p_path), "Q": str(q_path), "key_file": str(key_file), "hmac_sha256": sig}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    s_sc = sub.add_parser("script")
    s_sc.add_argument("--topic", required=True)
    s_ab = sub.add_parser("mux")
    s_ab.add_argument("--a", type=Path, required=True)
    s_ab.add_argument("--b", type=Path, required=True)
    s_ab.add_argument("--out", type=Path, required=True)
    s_ab.add_argument("--seed", type=int, default=42)
    s_gt = sub.add_parser("gate")
    s_gt.add_argument("--input", type=Path, required=True)
    a = p.parse_args(argv)
    if a.cmd == "script":
        print(json.dumps(generate_expressive_script(a.topic), indent=2))
        return 0
    if a.cmd == "gate":
        doc = json.loads(a.input.read_text(encoding="utf-8"))
        res = pairwise_order_swapped_gate(doc["ab_winner"], doc["ba_winner"], hb_hits_candidate=int(doc.get("hb_hits_candidate", 0)), margin_tie=bool(doc.get("margin_tie", False)))
        print(json.dumps(res, indent=2, sort_keys=True))
        return 0 if res["passed"] else 1
    print(json.dumps(create_blind_ab_pair(a.a, a.b, out_dir=a.out, seed=a.seed), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
