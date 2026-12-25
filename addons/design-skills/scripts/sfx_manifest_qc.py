#!/usr/bin/env python3
"""Clean-room perceptual sync-point & voiceover-pocket SFX manifest validator (stdlib only)."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
import wave
from pathlib import Path
from typing import Any

SCHEMA_ID = "ce-sfx-manifest/v1"
VALID_MEETS = frozenset({"instant", "action-start", "move-peak", "arrival", "release"})
VALID_SAMPLE_RATES = frozenset({48000})
VALID_SAMPLE_WIDTHS = frozenset({2, 3})  # 16/24-bit PCM
EPS = 1e-3

_NOTE_PC = {
    "C": 0, "C#": 1, "DB": 1, "D": 2, "D#": 3, "EB": 3, "E": 4, "FB": 4, "E#": 5,
    "F": 5, "F#": 6, "GB": 6, "G": 7, "G#": 8, "AB": 8, "A": 9, "A#": 10, "BB": 10,
    "B": 11, "CB": 11, "B#": 0,
}
_SCALE_PCS = {
    "major": frozenset({0, 2, 4, 5, 7, 9, 11}),
    "minor": frozenset({0, 2, 3, 5, 7, 8, 10}),
    "pentatonic": frozenset({0, 2, 4, 7, 9}),
    "minor pentatonic": frozenset({0, 3, 5, 7, 10}),
}
_MODE_ALIASES = {
    "major": "major",
    "maj": "major",
    "minor": "minor",
    "min": "minor",
    "pentatonic": "pentatonic",
    "major pentatonic": "pentatonic",
    "maj pentatonic": "pentatonic",
    "minor pentatonic": "minor pentatonic",
    "min pentatonic": "minor pentatonic",
}
_BANNED_CUE_LICENSE_RE = re.compile(r"\b(?:CC[-\s]?BY[-\s]?NC|PROPRIETARY|NOASSERTION|ALL\s+RIGHTS\s+RESERVED)\b", re.IGNORECASE)


def compute_cue_start_s(
    visual_s: float, sync_at_s: float, playback_rate: float = 1.0,
    meets: str = "instant", first_transient_s: float = 0.0,
) -> float:
    """Compute timeline start time so ``sync.at`` lands on ``visual_s``."""
    if meets not in VALID_MEETS:
        raise ValueError(f"Invalid sync.meets '{meets}'")
    if playback_rate <= 0:
        raise ValueError(f"playback_rate must be > 0, got {playback_rate}")
    return visual_s - (sync_at_s / playback_rate) + first_transient_s


def _parse_key(s: str) -> tuple[int, str] | None:
    s = s.strip()
    if not s or s.lower() == "untuned":
        return None
    parts = s.split()
    root = parts[0]
    mode = "major"
    if len(parts) == 1 and root.endswith("m") and len(root) > 1:
        root, mode = root[:-1], "minor"
    elif len(parts) >= 2:
        rest = " ".join(p.lower() for p in parts[1:])
        mode = _MODE_ALIASES.get(rest, "")
        if not mode:
            return None
    pc = _NOTE_PC.get(root.upper())
    return (pc, mode) if pc is not None else None


def is_key_compatible(tuning: str, bgm_key: str) -> bool:
    if not tuning or tuning.strip().lower() == "untuned":
        return True
    p_s, p_b = _parse_key(tuning), _parse_key(bgm_key)
    if p_s is None or p_b is None:
        return False
    return {(p_s[0] + p) % 12 for p in _SCALE_PCS[p_s[1]]}.issubset(
        {(p_b[0] + p) % 12 for p in _SCALE_PCS[p_b[1]]}
    )


def _decode_pcm(raw: bytes, sw: int) -> list[float]:
    if sw == 2:
        n = len(raw) // 2
        return [v / 32768.0 for v in struct.unpack(f"<{n}h", raw[: n * 2])] if n else []
    if sw == 3:
        out: list[float] = []
        for i in range(0, len(raw) - 2, 3):
            v = raw[i] | (raw[i + 1] << 8) | (raw[i + 2] << 16)
            out.append((v - 0x1000000 if v & 0x800000 else v) / 8388608.0)
        return out
    raise ValueError(f"Unsupported sample width: {sw}")


def inspect_wav(wav_path: Path) -> dict[str, Any]:
    data = wav_path.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    with wave.open(str(wav_path), "rb") as wf:
        sr, nch, sw, nframes = wf.getframerate(), wf.getnchannels(), wf.getsampwidth(), wf.getnframes()
        raw = wf.readframes(nframes)
    samples = _decode_pcm(raw, sw) if sw in VALID_SAMPLE_WIDTHS else []
    peak = max((abs(s) for s in samples), default=0.0)
    peak_dbfs = 20.0 * math.log10(peak) if peak > 1e-12 else -120.0
    corr = 1.0
    if nch == 2 and len(samples) >= 2:
        left, right = samples[0::2], samples[1::2]
        m = min(len(left), len(right))
        left, right = left[:m], right[:m]
        denom = math.sqrt(sum(x * x for x in left) * sum(y * y for y in right))
        corr = (sum(x * y for x, y in zip(left, right)) / denom) if denom > 1e-18 else 1.0
    return {
        "path": str(wav_path), "sample_rate": sr, "channels": nch, "sample_width": sw,
        "duration_s": round(nframes / sr, 6) if sr > 0 else 0.0,
        "peak_dbfs": round(peak_dbfs, 3), "stereo_correlation": round(corr, 4), "sha256": sha256,
    }


def validate_manifest(
    manifest: dict[str, Any], *, wav_root: Path | None = None, bgm_key: str | None = None,
    speech_segments: list[tuple[float, float]] | None = None, max_hits_per_10s: int = 6,
    min_same_id_gap_s: float = 0.5, max_peak_dbfs: float = -1.0, min_stereo_corr: float = 0.0,
) -> dict[str, Any]:
    errors: list[str] = []
    if manifest.get("schema") != SCHEMA_ID:
        errors.append(f"schema must be '{SCHEMA_ID}', got {manifest.get('schema')!r}")
    cues = manifest.get("cues")
    if not isinstance(cues, list):
        return {"schema": SCHEMA_ID, "status": "fail", "cue_count": 0, "errors": errors + ["cues must be a list"], "wav_reports": []}

    placed: list[tuple[float, str]] = []
    last_by_id: dict[str, float] = {}
    wav_reports: list[dict[str, Any]] = []
    pts_keys = ("audible_start", "onset", "peak", "body_end", "audible_end")

    for i, cue in enumerate(cues):
        cid = str(cue.get("id", f"cue_{i}"))
        dur = cue.get("duration_s")
        if not isinstance(dur, (int, float)) or dur <= 0:
            errors.append(f"[{cid}] invalid duration_s: {dur!r}")
            continue
        t = cue.get("timing")
        pts = [t.get(k) for k in pts_keys] if isinstance(t, dict) else [None]
        if any(not isinstance(v, (int, float)) for v in pts):
            errors.append(f"[{cid}] timing requires numeric {list(pts_keys)}")
            continue
        a0, onset, peak, b1, a1 = (float(v) for v in pts)
        if not (-EPS <= a0 <= onset + EPS and onset <= peak + EPS and peak <= b1 + EPS and b1 <= a1 + EPS and a1 <= dur + EPS):
            errors.append(f"[{cid}] non-monotonic 5-point timing: {a0},{onset},{peak},{b1},{a1} (dur={dur})")
            continue
        sync = cue.get("sync") or {}
        sync_at, meets = sync.get("at"), sync.get("meets")
        if not isinstance(sync_at, (int, float)) or not (0.0 <= float(sync_at) <= dur + EPS):
            errors.append(f"[{cid}] sync.at ({sync_at!r}) outside [0, {dur}]")
            continue
        if meets not in VALID_MEETS:
            errors.append(f"[{cid}] invalid sync.meets '{meets}'")
            continue
        prev_pt = -EPS
        for pi, part in enumerate(cue.get("parts") or []):
            pt = part.get("at") if isinstance(part, dict) else None
            if not isinstance(pt, (int, float)) or float(pt) < prev_pt or float(pt) > dur + EPS:
                errors.append(f"[{cid}] parts[{pi}].at={pt!r} out of order")
            else:
                prev_pt = float(pt)
        rate_raw = cue.get("playback_rate", 1.0)
        if isinstance(rate_raw, bool) or not isinstance(rate_raw, (int, float)) or float(rate_raw) <= 0:
            errors.append(f"[{cid}] invalid playback_rate: {rate_raw!r}")
            continue
        rate = float(rate_raw)
        rb = (cue.get("adapt") or {}).get("rate")
        if isinstance(rb, list) and len(rb) == 2 and not (float(rb[0]) - EPS <= rate <= float(rb[1]) + EPS):
            errors.append(f"[{cid}] playback_rate {rate} outside adapt.rate {rb}")
        cue_lic = str(cue.get("license") or cue.get("spdx") or "").strip()
        if cue_lic and _BANNED_CUE_LICENSE_RE.search(cue_lic):
            errors.append(f"[{cid}] disallowed cue license/SPDX: {cue_lic!r}")
        tuning = str(cue.get("tuning", "untuned"))
        if tuning.strip().lower() != "untuned" and abs(rate - 1.0) > 0.01 and not cue.get("pitch_preserved"):
            errors.append(f"[{cid}] pitched SFX ({tuning}) uncompensated varispeed rate={rate}")
        if bgm_key and not is_key_compatible(tuning, bgm_key) and cue.get("transpose_semitones") is None:
            errors.append(f"[{cid}] tuning '{tuning}' incompatible with bgm_key '{bgm_key}'")

        start_s = compute_cue_start_s(float(cue.get("visual_s", 0.0)), float(sync_at), rate, meets, float(cue.get("first_transient_s", 0.0)))
        placed.append((start_s, cid))

        if speech_segments and any(max(start_s + onset / rate, s0) < min(start_s + b1 / rate, s1) for s0, s1 in speech_segments):
            duck = cue.get("under_voiceover_db")
            if not isinstance(duck, (int, float)) or not (-12.0 <= float(duck) <= -1.0):
                errors.append(f"[{cid}] speech overlap requires under_voiceover_db in [-12,-1], got {duck!r}")
            sub_db, shelf = cue.get("sub_bass_db"), cue.get("low_shelf_duck_db")
            if isinstance(sub_db, (int, float)) and float(sub_db) > -18.0 and (not isinstance(shelf, (int, float)) or float(shelf) > -3.0):
                errors.append(f"[{cid}] sub_bass_db={sub_db} requires low_shelf_duck_db <= -3.0, got {shelf!r}")

        if wav_root is not None and cue.get("file"):
            rel_file = str(cue["file"]).strip()
            root_res = wav_root.resolve()
            if not rel_file or rel_file.startswith(("/", "\\")) or Path(rel_file).is_absolute():
                errors.append(f"[{cid}] unsafe WAV path: {rel_file}")
                continue
            wp = (root_res / rel_file).resolve()
            if not wp.is_relative_to(root_res):
                errors.append(f"[{cid}] WAV path escapes wav_root: {rel_file}")
                continue
            if not wp.is_file():
                errors.append(f"[{cid}] missing WAV: {wp}")
            else:
                try:
                    info = inspect_wav(wp)
                except (wave.Error, OSError, ValueError) as exc:
                    errors.append(f"[{cid}] unreadable WAV {rel_file}: {exc}")
                    continue
                wav_reports.append({"id": cid, **info})
                if info["sample_rate"] not in VALID_SAMPLE_RATES:
                    errors.append(f"[{cid}] sample_rate {info['sample_rate']} != 48000")
                if info["sample_width"] not in VALID_SAMPLE_WIDTHS:
                    errors.append(f"[{cid}] sample_width {info['sample_width']} not 16/24-bit")
                if cue.get("sha256") and info["sha256"].lower() != str(cue["sha256"]).lower():
                    errors.append(f"[{cid}] SHA-256 mismatch")
                if info["peak_dbfs"] > max_peak_dbfs:
                    errors.append(f"[{cid}] peak {info['peak_dbfs']} dBFS > {max_peak_dbfs}")
                if info["stereo_correlation"] < min_stereo_corr:
                    errors.append(f"[{cid}] stereo correlation {info['stereo_correlation']} < {min_stereo_corr}")

    placed.sort()
    for start_s, cid in placed:
        if cid in last_by_id and (start_s - last_by_id[cid]) < min_same_id_gap_s:
            errors.append(f"[{cid}] same-ID gap {start_s - last_by_id[cid]:.3f}s < {min_same_id_gap_s}s")
        last_by_id[cid] = start_s
    left = 0
    for right in range(len(placed)):
        while placed[right][0] - placed[left][0] > 10.0:
            left += 1
        if right - left + 1 > max_hits_per_10s:
            errors.append(f"hit density {right - left + 1} > max_hits_per_10s={max_hits_per_10s} at t={placed[right][0]:.2f}s")
            break
    return {"schema": SCHEMA_ID, "status": "fail" if errors else "pass", "cue_count": len(cues), "errors": errors, "wav_reports": wav_reports}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate ce-sfx-manifest/v1 manifests.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate")
    v.add_argument("manifest", type=Path)
    v.add_argument("--wav-root", type=Path, default=None)
    v.add_argument("--bgm-key", type=str, default=None)
    v.add_argument("--speech-segments", type=Path, default=None)
    args = ap.parse_args(argv)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    segs = None
    if args.speech_segments:
        raw = json.loads(args.speech_segments.read_text(encoding="utf-8"))
        segs = [(float(r[0]), float(r[1])) for r in (raw.get("segments", raw) if isinstance(raw, dict) else raw)]
    rep = validate_manifest(manifest, wav_root=args.wav_root, bgm_key=args.bgm_key, speech_segments=segs)
    print(json.dumps(rep, indent=2))
    return 0 if rep["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
