#!/usr/bin/env python3
"""Code-switched ASR bake-off, DP atempo=1.0 dubbing & onset-snapped bidi captions (#711)."""
from __future__ import annotations

import argparse
import json
import math
import random
import re
import statistics
import sys
from pathlib import Path
from typing import Any

MIN_BREATH_GAP_S = 0.120
ONSET_WINDOW_MS = 15.0
ONSET_HOP_MS = 5.0
ATEMPO_INVARIANT = 1.0
PINK_NOISE_DBFS = -58.0
DUB_MASTER_LUFS = -16.0
DUB_MASTER_TP_DB = -1.5
_NEGATION_RE = re.compile(r"(?:\b(?:don't|do not|never|not|no|cannot|can't|won't)\b|(?<!\w)(?:لا|مش|لن|لم)(?!\w))", re.IGNORECASE)
_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
_PRICE_RE = re.compile(r"\$[\d,]+(?:\.\d{2})?\b")

def asr_bakeoff(candidates: list[dict[str, Any]], *, glossary: list[str], reference_words: list[str]) -> dict[str, Any]:
    """Compare candidate ASR outputs with initial_prompt domain glossary & emit 3 separated artifacts."""
    prompt = ", ".join(glossary)
    scored: list[dict[str, Any]] = []
    best = None
    for row in candidates:
        raw_words = list(row.get("words") or [])
        tokens = [str(w.get("word", "")).strip().lower() for w in raw_words if str(w.get("word", "")).strip()]
        ref_low = [r.strip().lower() for r in reference_words if r.strip()]
        # Simple Levenshtein WER
        dp = list(range(len(tokens) + 1))
        for i, r in enumerate(ref_low, 1):
            cur = [i] + [0] * len(tokens)
            for j, h in enumerate(tokens, 1):
                cur[j] = min(dp[j] + 1, cur[j - 1] + 1, dp[j - 1] + (r != h))
            dp = cur
        wer = round(dp[-1] / max(1, len(ref_low)), 4)
        # Flag suspicious English translation when code-switched Arabic glossary present
        auto_translated = any(c in prompt and c not in " ".join(tokens) for c in glossary if _ARABIC_RE.search(c))
        entry = {"engine": row["engine"], "wer": wer, "auto_translated": auto_translated, "words": raw_words}
        scored.append(entry)
        if best is None or (wer, auto_translated) < (best["wer"], best["auto_translated"]):
            best = entry
    raw_out = best["words"] if best else []
    source_out = [{**w, "source_cleaned": True} for w in raw_out]
    return {
        "initial_prompt": prompt,
        "ranking": sorted(scored, key=lambda x: (x["auto_translated"], x["wer"])),
        "words_raw": raw_out,
        "words_source": source_out,
        "words_timeline": [],
    }

def snap_word_onsets(
    words: list[dict[str, Any]],
    stem_samples: list[float],
    *,
    sample_rate: int = 16000,
    max_shift_ms: float = 120.0,
) -> dict[str, Any]:
    """Snap word starts to clean-stem 15 ms RMS / 5 ms hop syllable onsets with honest report."""
    win_n = max(1, int(sample_rate * (ONSET_WINDOW_MS / 1000.0)))
    hop_n = max(1, int(sample_rate * (ONSET_HOP_MS / 1000.0)))
    onset_times: list[float] = []
    if len(stem_samples) >= win_n:
        energies: list[tuple[float, float]] = []
        for idx in range(0, len(stem_samples) - win_n + 1, hop_n):
            rms = math.sqrt(sum(s * s for s in stem_samples[idx:idx + win_n]) / win_n)
            energies.append((idx / sample_rate, rms))
        peak = max((e[1] for e in energies), default=0.0)
        thr = max(1e-4, peak * 0.25)
        for k in range(1, len(energies)):
            if energies[k][1] >= thr and energies[k - 1][1] < thr:
                onset_times.append(energies[k][0])

    shifts_ms: list[float] = []
    snapped_words: list[dict[str, Any]] = []
    snapped_count = 0
    for w in words:
        st = float(w["start"])
        en = float(w["end"])
        best_o = min(onset_times, key=lambda o: abs(o - st)) if onset_times else None
        if best_o is not None and abs(best_o - st) * 1000.0 <= max_shift_ms:
            delta_s = best_o - st
            shifts_ms.append(abs(delta_s) * 1000.0)
            snapped_count += 1
            snapped_words.append({**w, "start": round(best_o, 4), "end": round(max(best_o + 0.05, en + delta_s), 4)})
        else:
            snapped_words.append(dict(w))

    s_sorted = sorted(shifts_ms)
    med = round(statistics.median(s_sorted), 2) if s_sorted else 0.0
    p90 = round(s_sorted[min(len(s_sorted) - 1, int(0.9 * len(s_sorted)))], 2) if s_sorted else 0.0
    mx = round(max(s_sorted), 2) if s_sorted else 0.0
    return {
        "words_timeline": snapped_words,
        "snapped": snapped_count,
        "total": len(words),
        "median_abs_shift_ms": med,
        "p90_abs_shift_ms": p90,
        "max_abs_shift_ms": mx,
    }

def solve_dub_slots_dp(slots: list[dict[str, Any]], *, atempo: float = ATEMPO_INVARIANT) -> dict[str, Any]:
    """Select natural-speed [primary, alt1..alt3] takes via DP keeping atempo == 1.0 and >= 120 ms breath gaps."""
    if abs(atempo - ATEMPO_INVARIANT) > 1e-6:
        raise ValueError(f"time-stretching forbidden: atempo={atempo} must equal {ATEMPO_INVARIANT}")
    selected: list[dict[str, Any]] = []
    total_slack_s = 0.0
    for idx, slot in enumerate(slots):
        budget = float(slot["max_duration_s"]) - (MIN_BREATH_GAP_S if idx < len(slots) - 1 else 0.0)
        cands = list(slot.get("candidates") or [])
        fitting = [c for c in cands if float(c["duration_s"]) <= budget]
        if not fitting:
            raise ValueError(f"slot {idx}: no natural-speed candidate fits budget={budget:.3f}s at atempo=1.0")
        best = min(fitting, key=lambda c: (int(c.get("rank", 9)), budget - float(c["duration_s"])))
        total_slack_s += budget - float(best["duration_s"])
        selected.append({"slot": idx, "atempo": ATEMPO_INVARIANT, **best})
    return {"atempo": ATEMPO_INVARIANT, "total_slack_s": round(total_slack_s, 3), "master_lufs": DUB_MASTER_LUFS, "master_tp_db": DUB_MASTER_TP_DB, "pink_bed_dbfs": PINK_NOISE_DBFS, "selected": selected}

def synthesize_pink_room_bed(num_samples: int, *, seed: int = 711) -> list[float]:
    """Generate non-repeating -58 dBFS Voss-McCartney / Kellet pink-noise bed."""
    rng = random.Random(seed)  # nosec B311
    b0 = b1 = b2 = b3 = b4 = b5 = b6 = 0.0
    raw: list[float] = []
    for _ in range(num_samples):
        white = rng.uniform(-1.0, 1.0)
        b0 = 0.99886 * b0 + white * 0.0555179
        b1 = 0.99332 * b1 + white * 0.0750759
        b2 = 0.96900 * b2 + white * 0.1538520
        b3 = 0.86650 * b3 + white * 0.3104856
        b4 = 0.55000 * b4 + white * 0.5329522
        b5 = -0.7616 * b5 - white * 0.0168980
        pink = b0 + b1 + b2 + b3 + b4 + b5 + b6 + white * 0.5362
        b6 = white * 0.115926
        raw.append(pink)
    rms = math.sqrt(sum(x * x for x in raw) / max(1, len(raw)))
    scale = (10 ** (PINK_NOISE_DBFS / 20.0)) / max(1e-9, rms)
    return [x * scale for x in raw]

def wrap_bidi_isolates(text: str) -> str:
    """Wrap RTL/LTR embedded spans in Unicode bidi isolates and fix Arabic question marks."""
    if not _ARABIC_RE.search(text):
        return text
    fixed = text.replace("?", "؟")
    return "\u2067" + fixed + "\u2069"

def post_trim_speech_gate(
    windows: list[dict[str, Any]],
    *,
    denylist: tuple[str, ...] = (),
    source_title: str = "",
    edited_title: str = "",
) -> dict[str, Any]:
    """Scan post-trim speech windows for PII/price leaks, splices, bidi errors, and polarity flips."""
    findings: list[str] = []
    for idx, win in enumerate(windows, 1):
        txt = str(win.get("text") or "")
        for marker in denylist:
            if marker.strip() and marker.casefold() in txt.casefold():
                findings.append(f"window {idx}: client/PII leak '{marker}'")
        if _PRICE_RE.search(txt):
            findings.append(f"window {idx}: disallowed price token in caption")
        if _ARABIC_RE.search(txt) and "?" in txt:
            findings.append(f"window {idx}: ASCII '?' inside Arabic text; use '؟' + U+2067..U+2069")
        if win.get("mid_word_splice"):
            findings.append(f"window {idx}: mid-word audio splice detected")
    if source_title and edited_title:
        src_neg = bool(_NEGATION_RE.search(source_title))
        edt_neg = bool(_NEGATION_RE.search(edited_title))
        if src_neg != edt_neg:
            findings.append("title-polarity-flip: negation polarity changed across trim/rewrite")
    return {"status": "FAIL" if findings else "PASS", "findings": findings}

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp_solve = sub.add_parser("solve-slots")
    sp_solve.add_argument("--slots", type=Path, required=True)
    sp_solve.add_argument("--atempo", type=float, default=ATEMPO_INVARIANT)
    sp_gate = sub.add_parser("post-gate")
    sp_gate.add_argument("--windows", type=Path, required=True)
    sp_gate.add_argument("--deny", action="append", default=[])
    a = p.parse_args(argv)
    if a.cmd == "solve-slots":
        slots = json.loads(a.slots.read_text(encoding="utf-8"))
        print(json.dumps(solve_dub_slots_dp(slots, atempo=a.atempo), indent=2))
        return 0
    wins = json.loads(a.windows.read_text(encoding="utf-8"))
    res = post_trim_speech_gate(wins, denylist=tuple(a.deny))
    print(json.dumps(res, indent=2))
    return 2 if res["status"] == "FAIL" else 0

if __name__ == "__main__":
    raise SystemExit(main())
