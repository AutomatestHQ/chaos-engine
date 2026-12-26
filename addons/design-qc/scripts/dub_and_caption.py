#!/usr/bin/env python3
"""ASR bake-off, atempo=1.0 DP dubbing & bidi captions (#711; skill: chaos://chaos-cut/skills/meaning-first-dub-localization/SKILL.md)."""
from __future__ import annotations
import argparse, json, math, random, re, statistics
from pathlib import Path
from typing import Any
MIN_BREATH_GAP_S, ONSET_WINDOW_MS, ONSET_HOP_MS = 0.120, 15.0, 5.0
ATEMPO_INVARIANT, PINK_NOISE_DBFS, DUB_MASTER_LUFS, DUB_MASTER_TP_DB = 1.0, -58.0, -16.0, -1.5
_NEGATION_RE = re.compile(r"(?:\b(?:don't|do not|never|not|no|cannot|can't|won't)\b|(?<!\w)(?:لا|مش|لن|لم)(?!\w))", re.IGNORECASE)
_ARABIC_RE, _PRICE_RE = re.compile(r"[\u0600-\u06FF]"), re.compile(r"\$[\d,]+(?:\.\d{2})?\b")
def asr_bakeoff(candidates: list[dict[str, Any]], *, glossary: list[str], reference_words: list[str]) -> dict[str, Any]:
 prompt, scored, best = ", ".join(glossary), [], None
 ref_low = [r.strip().lower() for r in reference_words if r.strip()]
 for row in candidates:
  raw_words = list(row.get("words") or [])
  tokens = [str(w.get("word", "")).strip().lower() for w in raw_words if str(w.get("word", "")).strip()]
  dp = list(range(len(tokens) + 1))
  for i, r in enumerate(ref_low, 1):
   cur = [i] + [0] * len(tokens)
   for j, h in enumerate(tokens, 1): cur[j] = min(dp[j] + 1, cur[j - 1] + 1, dp[j - 1] + (r != h))
   dp = cur
  wer = round(dp[-1] / max(1, len(ref_low)), 4)
  auto_tr = any(c in prompt and c not in " ".join(tokens) for c in glossary if _ARABIC_RE.search(c))
  entry = {"engine": row["engine"], "wer": wer, "auto_translated": auto_tr, "words": raw_words}
  scored.append(entry)
  if best is None or (wer, auto_tr) < (best["wer"], best["auto_translated"]): best = entry
 raw_out = best["words"] if best else []
 return {"initial_prompt": prompt, "ranking": sorted(scored, key=lambda x: (x["auto_translated"], x["wer"])), "words_raw": raw_out, "words_source": [{**w, "source_cleaned": True} for w in raw_out], "words_timeline": []}
def snap_word_onsets(words: list[dict[str, Any]], stem_samples: list[float], *, sample_rate: int = 16000, max_shift_ms: float = 120.0) -> dict[str, Any]:
 win_n, hop_n = max(1, int(sample_rate * (ONSET_WINDOW_MS / 1000.0))), max(1, int(sample_rate * (ONSET_HOP_MS / 1000.0)))
 onsets: list[float] = []
 if len(stem_samples) >= win_n:
  en = [(idx / sample_rate, math.sqrt(sum(s * s for s in stem_samples[idx:idx + win_n]) / win_n)) for idx in range(0, len(stem_samples) - win_n + 1, hop_n)]
  thr = max(1e-4, max((e[1] for e in en), default=0.0) * 0.25)
  onsets = [en[k][0] for k in range(1, len(en)) if en[k][1] >= thr and en[k - 1][1] < thr]
 shifts, snapped, count = [], [], 0
 for w in words:
  st, end = float(w["start"]), float(w["end"])
  best_o = min(onsets, key=lambda o: abs(o - st)) if onsets else None
  if best_o is not None and abs(best_o - st) * 1000.0 <= max_shift_ms:
   d = best_o - st; shifts.append(abs(d) * 1000.0); count += 1
   snapped.append({**w, "start": round(best_o, 4), "end": round(max(best_o + 0.05, end + d), 4)})
  else:
   snapped.append(dict(w))
 ss = sorted(shifts)
 return {"words_timeline": snapped, "snapped": count, "total": len(words), "median_abs_shift_ms": round(statistics.median(ss), 2) if ss else 0.0, "p90_abs_shift_ms": round(ss[min(len(ss) - 1, int(0.9 * len(ss)))], 2) if ss else 0.0, "max_abs_shift_ms": round(max(ss), 2) if ss else 0.0}
def solve_dub_slots_dp(slots: list[dict[str, Any]], *, atempo: float = ATEMPO_INVARIANT) -> dict[str, Any]:
 if abs(atempo - ATEMPO_INVARIANT) > 1e-6:
  raise ValueError(f"time-stretching forbidden: atempo={atempo} must equal {ATEMPO_INVARIANT}")
 selected, slack = [], 0.0
 for idx, slot in enumerate(slots):
  budget = float(slot["max_duration_s"]) - (MIN_BREATH_GAP_S if idx < len(slots) - 1 else 0.0)
  fitting = [c for c in (slot.get("candidates") or []) if float(c["duration_s"]) <= budget]
  if not fitting: raise ValueError(f"slot {idx}: no natural-speed candidate fits budget={budget:.3f}s at atempo=1.0")
  best = min(fitting, key=lambda c: (int(c.get("rank", 9)), budget - float(c["duration_s"])))
  slack += budget - float(best["duration_s"]); selected.append({"slot": idx, "atempo": ATEMPO_INVARIANT, **best})
 return {"atempo": ATEMPO_INVARIANT, "total_slack_s": round(slack, 3), "master_lufs": DUB_MASTER_LUFS, "master_tp_db": DUB_MASTER_TP_DB, "pink_bed_dbfs": PINK_NOISE_DBFS, "selected": selected}
def synthesize_pink_room_bed(num_samples: int, *, seed: int = 711) -> list[float]:
 rng = random.Random(seed)  # nosec B311
 b0 = b1 = b2 = b3 = b4 = b5 = b6 = 0.0; raw: list[float] = []
 for _ in range(num_samples):
  w = rng.uniform(-1.0, 1.0)
  b0, b1, b2 = 0.99886 * b0 + w * 0.0555179, 0.99332 * b1 + w * 0.0750759, 0.96900 * b2 + w * 0.1538520
  b3, b4, b5 = 0.86650 * b3 + w * 0.3104856, 0.55000 * b4 + w * 0.5329522, -0.7616 * b5 - w * 0.0168980
  raw.append(b0 + b1 + b2 + b3 + b4 + b5 + b6 + w * 0.5362); b6 = w * 0.115926
 scale = (10 ** (PINK_NOISE_DBFS / 20.0)) / max(1e-9, math.sqrt(sum(x * x for x in raw) / max(1, len(raw))))
 return [x * scale for x in raw]
def wrap_bidi_isolates(text: str) -> str:
 return f"\u2067{text.replace('?', '؟')}\u2069" if _ARABIC_RE.search(text) else text
def post_trim_speech_gate(windows: list[dict[str, Any]], *, denylist: tuple[str, ...] = (), source_title: str = "", edited_title: str = "") -> dict[str, Any]:
 findings: list[str] = []
 for idx, win in enumerate(windows, 1):
  txt = str(win.get("text") or "")
  findings.extend(f"window {idx}: client/PII leak '{m}'" for m in denylist if m.strip() and m.casefold() in txt.casefold())
  if _PRICE_RE.search(txt): findings.append(f"window {idx}: disallowed price token in caption")
  if _ARABIC_RE.search(txt) and "?" in txt: findings.append(f"window {idx}: ASCII '?' inside Arabic text; use '؟' + U+2067..U+2069")
  if win.get("mid_word_splice"): findings.append(f"window {idx}: mid-word audio splice detected")
 if source_title and edited_title and bool(_NEGATION_RE.search(source_title)) != bool(_NEGATION_RE.search(edited_title)):
  findings.append("title-polarity-flip: negation polarity changed across trim/rewrite")
 return {"status": "FAIL" if findings else "PASS", "findings": findings}
def main(argv: list[str] | None = None) -> int:
 p = argparse.ArgumentParser(description=__doc__); sub = p.add_subparsers(dest="cmd", required=True)
 s1 = sub.add_parser("solve-slots"); s1.add_argument("--slots", type=Path, required=True); s1.add_argument("--atempo", type=float, default=ATEMPO_INVARIANT)
 s2 = sub.add_parser("post-gate"); s2.add_argument("--windows", type=Path, required=True); s2.add_argument("--deny", action="append", default=[])
 a = p.parse_args(argv)
 if a.cmd == "solve-slots":
  print(json.dumps(solve_dub_slots_dp(json.loads(a.slots.read_text(encoding="utf-8")), atempo=a.atempo), indent=2)); return 0
 res = post_trim_speech_gate(json.loads(a.windows.read_text(encoding="utf-8")), denylist=tuple(a.deny))
 print(json.dumps(res, indent=2)); return 2 if res["status"] == "FAIL" else 0
if __name__ == "__main__":
 raise SystemExit(main())
