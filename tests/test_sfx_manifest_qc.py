"""Unit tests for addons/design-skills/scripts/sfx_manifest_qc.py (ce-sfx-manifest/v1)."""
from __future__ import annotations

import hashlib
import importlib.util
import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts" / "sfx_manifest_qc.py"
_SPEC = importlib.util.spec_from_file_location("sfx_manifest_qc", _SCRIPT)
assert _SPEC and _SPEC.loader
sfx_qc = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(sfx_qc)


def _write_wav(path: Path, samples_lr: list[tuple[float, float]] | list[float], sr: int = 48000, sw: int = 2) -> str:
    stereo = isinstance(samples_lr[0], tuple)
    nch = 2 if stereo else 1
    buf = bytearray()
    for s in samples_lr:
        vals = s if stereo else (s,)
        for v in vals:
            clamped = max(-1.0, min(0.999969, v))
            if sw == 2:
                buf.extend(struct.pack("<h", int(round(clamped * 32767))))
            else:
                iv = int(round(clamped * 8388607))
                if iv < 0:
                    iv += 0x1000000
                buf.extend(bytes((iv & 0xFF, (iv >> 8) & 0xFF, (iv >> 16) & 0xFF)))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(nch)
        wf.setsampwidth(sw)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _base_cue(**overrides):
    cue = {
        "id": "whoosh_soft_01",
        "duration_s": 0.80,
        "timing": {
            "audible_start": 0.02,
            "onset": 0.12,
            "peak": 0.34,
            "body_end": 0.62,
            "audible_end": 0.78,
        },
        "sync": {"at": 0.28, "meets": "move-peak"},
        "tuning": "untuned",
        "playback_rate": 1.0,
        "adapt": {"rate": [0.75, 1.35]},
        "visual_s": 5.0,
        "first_transient_s": 0.0,
        "under_voiceover_db": -5.0,
        "sub_bass_db": -24.0,
    }
    cue.update(overrides)
    return cue


class TestSfxManifestQc(unittest.TestCase):
    def test_valid_manifest_passes(self) -> None:
        res = sfx_qc.validate_manifest(
            {"schema": "ce-sfx-manifest/v1", "cues": [_base_cue()]},
            speech_segments=[(4.8, 5.6)],
        )
        self.assertEqual(res["status"], "pass", res["errors"])

    def test_placement_formula_rate_compensated(self) -> None:
        start = sfx_qc.compute_cue_start_s(10.0, 0.40, playback_rate=2.0, meets="move-peak", first_transient_s=0.03)
        self.assertAlmostEqual(start, 9.83, places=6)

    def test_non_monotonic_timing_fails(self) -> None:
        bad = _base_cue(timing={"audible_start": 0.2, "onset": 0.1, "peak": 0.3, "body_end": 0.5, "audible_end": 0.7})
        res = sfx_qc.validate_manifest({"schema": "ce-sfx-manifest/v1", "cues": [bad]})
        self.assertEqual(res["status"], "fail")
        self.assertTrue(any("non-monotonic" in e for e in res["errors"]))

    def test_pitched_varispeed_rejected_without_pitch_preserve(self) -> None:
        bad = _base_cue(tuning="C major pentatonic", playback_rate=1.15, pitch_preserved=False)
        res = sfx_qc.validate_manifest({"schema": "ce-sfx-manifest/v1", "cues": [bad]})
        self.assertEqual(res["status"], "fail")
        self.assertTrue(any("uncompensated varispeed" in e for e in res["errors"]))

    def test_bgm_key_compatibility(self) -> None:
        self.assertTrue(sfx_qc.is_key_compatible("C major pentatonic", "C major"))
        self.assertFalse(sfx_qc.is_key_compatible("F# major", "C major"))

    def test_sub_bass_masking_requires_low_shelf_duck(self) -> None:
        bad = _base_cue(sub_bass_db=-12.0, low_shelf_duck_db=-1.0)
        res = sfx_qc.validate_manifest(
            {"schema": "ce-sfx-manifest/v1", "cues": [bad]},
            speech_segments=[(4.8, 5.6)],
        )
        self.assertEqual(res["status"], "fail")
        self.assertTrue(any("low_shelf_duck_db" in e for e in res["errors"]))

    def test_wav_sha_and_antiphase_stereo_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            wav_p = Path(td) / "anti.wav"
            samples = [(0.4 * math.sin(2 * math.pi * 440 * i / 48000), -0.4 * math.sin(2 * math.pi * 440 * i / 48000)) for i in range(4800)]
            sha = _write_wav(wav_p, samples, sr=48000, sw=3)
            cue = _base_cue(file="anti.wav", sha256=sha)
            res = sfx_qc.validate_manifest({"schema": "ce-sfx-manifest/v1", "cues": [cue]}, wav_root=Path(td))
            self.assertEqual(res["status"], "fail")
            self.assertTrue(any("stereo correlation" in e for e in res["errors"]))

    def test_wav_path_escape_corrupt_wav_and_p2_guards(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wav_dir = root / "sfx"
            wav_dir.mkdir()
            outside = root / "outside.wav"
            _write_wav(outside, [0.1, 0.2], sr=48000, sw=2)
            corrupt = wav_dir / "bad.wav"
            corrupt.write_bytes(b"NOT_A_RIFF_WAV_FILE")

            res_abs = sfx_qc.validate_manifest({"schema": "ce-sfx-manifest/v1", "cues": [_base_cue(file=str(outside))]}, wav_root=wav_dir)
            self.assertEqual(res_abs["status"], "fail")
            self.assertTrue(any("unsafe WAV path" in e for e in res_abs["errors"]))

            res_esc = sfx_qc.validate_manifest({"schema": "ce-sfx-manifest/v1", "cues": [_base_cue(file="../outside.wav")]}, wav_root=wav_dir)
            self.assertEqual(res_esc["status"], "fail")
            self.assertTrue(any("escapes wav_root" in e for e in res_esc["errors"]))

            res_corrupt = sfx_qc.validate_manifest({"schema": "ce-sfx-manifest/v1", "cues": [_base_cue(file="bad.wav")]}, wav_root=wav_dir)
            self.assertEqual(res_corrupt["status"], "fail")
            self.assertTrue(any("unreadable WAV" in e for e in res_corrupt["errors"]))

            # Out-of-order same-ID cues must still trigger same-ID gap failure
            c_late = _base_cue(visual_s=5.2)
            c_early = _base_cue(visual_s=5.0)
            res_gap = sfx_qc.validate_manifest({"schema": "ce-sfx-manifest/v1", "cues": [c_late, c_early]})
            self.assertEqual(res_gap["status"], "fail")
            self.assertTrue(any("same-ID gap" in e for e in res_gap["errors"]))

            # Non-positive playback_rate returns status=fail without raising
            res_rate = sfx_qc.validate_manifest({"schema": "ce-sfx-manifest/v1", "cues": [_base_cue(playback_rate=0.0)]})
            self.assertEqual(res_rate["status"], "fail")
            self.assertTrue(any("invalid playback_rate" in e for e in res_rate["errors"]))

            # Unknown key mode rejected; disallowed cue license rejected
            self.assertFalse(sfx_qc.is_key_compatible("C dorian", "C major"))
            res_lic = sfx_qc.validate_manifest({"schema": "ce-sfx-manifest/v1", "cues": [_base_cue(license="CC-BY-NC-4.0")]})
            self.assertEqual(res_lic["status"], "fail")
            self.assertTrue(any("disallowed cue license" in e for e in res_lic["errors"]))


if __name__ == "__main__":
    unittest.main()
