"""Unit tests for ovsvoice_persona_and_runtime_governor ([OVS-CE-E1])."""

from __future__ import annotations

import hashlib
import io
import json
import struct
import sys
import unittest
from unittest import mock
import zipfile
from pathlib import Path

_SCRIPTS_DIR = (
    Path(__file__).resolve().parents[1]
    / "harness"
    / "skills"
    / "local-runtimes"
    / "scripts"
)
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import ovsvoice_persona_and_runtime_governor as ovs  # noqa: E402
from ovsvoice_persona_and_runtime_governor import (  # noqa: E402
    evaluate_triple_stack_voice_license,
    inspect_and_enforce_ovsvoice_bundle,
    plan_offline_zero_hang_engine_load,
    sanitize_voice_log_and_proxy_env,
)


def _make_pcm_wav(duration_s: float = 3.5, sample_rate: int = 16000) -> bytes:
    num_samples = int(duration_s * sample_rate)
    # Deterministic 31-bit LCG PCM bytes so valid audio has ~1.0x zip ratio.
    state = 0x12345678
    pcm_buf = bytearray(num_samples * 2)
    for i in range(len(pcm_buf)):
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        pcm_buf[i] = (state >> 16) & 0xFF
    pcm = bytes(pcm_buf)
    byte_rate = sample_rate * 2
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(pcm),
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        sample_rate,
        byte_rate,
        2,
        16,
        b"data",
        len(pcm),
    )
    return header + pcm


def _make_bundle(
    *,
    manifest: object | None = None,
    consent: object | None = None,
    wav_bytes: bytes | None = None,
    extra_entries: dict[str, bytes] | None = None,
    symlink_name: str | None = None,
    raw_entries: list[tuple[str, bytes]] | None = None,
) -> bytes:
    audio = _make_pcm_wav(3.5) if wav_bytes is None else wav_bytes
    sha = hashlib.sha256(audio).hexdigest()
    man = manifest if manifest is not None else {
        "app_spdx": "Apache-2.0",
        "weights_spdx": "Apache-2.0",
        "tokenizer_spdx": "MIT",
        "include_raw_clip": True,
    }
    con = consent if consent is not None else {
        "statement_text": "I authorize local own-voice cloning for this profile.",
        "consent_audio": "consent.wav",
        "consent_audio_sha256": sha,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if raw_entries is not None:
            for k, v in raw_entries:
                zf.writestr(k, v)
        else:
            zf.writestr("manifest.json", json.dumps(man))
            zf.writestr("consent.json", json.dumps(con))
            zf.writestr("consent.wav", audio)
        if extra_entries:
            for k, v in extra_entries.items():
                zf.writestr(k, v)
        if symlink_name:
            zi = zipfile.ZipInfo(symlink_name)
            zi.external_attr = (0o120777 << 16)
            zf.writestr(zi, b"../outside")
    return buf.getvalue()


class TestOvsVoiceGovernor(unittest.TestCase):
    def test_triple_stack_license_blocks_agpl_ccbync_fish_and_higgs_traps(self) -> None:
        r_agpl = evaluate_triple_stack_voice_license("AGPL-3.0-only", "Apache-2.0", "MIT")
        self.assertFalse(r_agpl.allowed)
        self.assertEqual(r_agpl.status_code, 403)
        self.assertIn("BLOCKED_APP_AGPL_COPYLEFT", r_agpl.reason_codes)

        r_nc = evaluate_triple_stack_voice_license("Apache-2.0", "CC-BY-NC-4.0", "MIT", commercial_use=True)
        self.assertFalse(r_nc.allowed)
        self.assertIn("BLOCKED_WEIGHTS_NON_COMMERCIAL_CC_BY_NC", r_nc.reason_codes)

        r_fish = evaluate_triple_stack_voice_license("MIT", "Fish-Audio-Community", "MIT", commercial_use=True)
        self.assertFalse(r_fish.allowed)
        self.assertIn("BLOCKED_WEIGHTS_FISH_AUDIO_COMMUNITY", r_fish.reason_codes)

        r_higgs = evaluate_triple_stack_voice_license(
            "Apache-2.0",
            "Apache-2.0",
            "Higgs-Audio-2-Community",
            annual_active_users=150_000,
            competitive_llm_training=True,
            has_boson_llama3_attribution=False,
        )
        self.assertFalse(r_higgs.allowed)
        self.assertIn("BLOCKED_TOKENIZER_HIGGS_MAU_EXCEEDED", r_higgs.reason_codes)
        self.assertIn("BLOCKED_TOKENIZER_HIGGS_COMPETITIVE_TRAINING", r_higgs.reason_codes)
        self.assertIn("BLOCKED_TOKENIZER_HIGGS_MISSING_ATTRIBUTION", r_higgs.reason_codes)

        r_missing = evaluate_triple_stack_voice_license("", "GPL-3.0", "MIT")
        self.assertFalse(r_missing.allowed)
        self.assertIn("MISSING_APP_SPDX", r_missing.reason_codes)
        self.assertIn("UNVERIFIED_WEIGHTS_SPDX_FOR_COMMERCIAL", r_missing.reason_codes)

        with self.assertRaises(ValueError):
            evaluate_triple_stack_voice_license("MIT", "MIT", "MIT", annual_active_users=-1)
        with self.assertRaises(ValueError):
            evaluate_triple_stack_voice_license("MIT", "MIT", "MIT", annual_active_users=True)  # type: ignore[arg-type]

    def test_triple_stack_license_clears_apache_mit_and_higgs_under_cap(self) -> None:
        ok = evaluate_triple_stack_voice_license("Apache-2.0", "Apache-2.0", "MIT")
        self.assertTrue(ok.allowed)
        self.assertEqual(ok.status_code, 200)

        higgs_ok = evaluate_triple_stack_voice_license(
            "Apache-2.0",
            "Apache-2.0",
            "Higgs-Audio-2-Community",
            annual_active_users=10_000,
            competitive_llm_training=False,
            has_boson_llama3_attribution=True,
        )
        self.assertTrue(higgs_ok.allowed)

        nc_noncomm = evaluate_triple_stack_voice_license(
            "Apache-2.0", "CC-BY-NC-4.0", "MIT", commercial_use=False
        )
        self.assertTrue(nc_noncomm.allowed)

    def test_ovsvoice_bundle_security_traversal_symlink_dup_and_zip_bomb(self) -> None:
        self.assertIn("INVALID_ZIP_ARCHIVE", inspect_and_enforce_ovsvoice_bundle(b"not-a-zip").reason_codes)

        trav = _make_bundle(extra_entries={"../evil.txt": b"boom"})
        r_trav = inspect_and_enforce_ovsvoice_bundle(trav)
        self.assertFalse(r_trav.allowed)
        self.assertIn("PATH_TRAVERSAL_BLOCKED", r_trav.reason_codes)

        bs_trav = _make_bundle(extra_entries={"..\\evil.txt": b"boom"})
        self.assertIn("PATH_TRAVERSAL_BLOCKED", inspect_and_enforce_ovsvoice_bundle(bs_trav).reason_codes)

        abs_entry = _make_bundle(extra_entries={"/etc/hosts": b"boom"})
        self.assertIn("ABSOLUTE_ARCHIVE_PATH_BLOCKED", inspect_and_enforce_ovsvoice_bundle(abs_entry).reason_codes)

        sym = _make_bundle(symlink_name="link.wav")
        r_sym = inspect_and_enforce_ovsvoice_bundle(sym)
        self.assertFalse(r_sym.allowed)
        self.assertIn("SYMLINK_ENTRY_BLOCKED", r_sym.reason_codes)

        dup = _make_bundle(extra_entries={"./manifest.json": b"{}"})
        self.assertIn("DUPLICATE_ARCHIVE_ENTRY", inspect_and_enforce_ovsvoice_bundle(dup).reason_codes)

        bomb = _make_bundle(extra_entries={"zeros.bin": b"\x00" * 200_000})
        r_bomb = inspect_and_enforce_ovsvoice_bundle(bomb)
        self.assertFalse(r_bomb.allowed)
        self.assertIn("COMPRESSION_BOMB_5011", r_bomb.reason_codes)

        too_many = _make_bundle(extra_entries={f"f{i}.txt": b"x" for i in range(35)})
        r_many = inspect_and_enforce_ovsvoice_bundle(too_many)
        self.assertFalse(r_many.allowed)
        self.assertEqual(r_many.status_code, 413)
        self.assertIn("TOO_MANY_ARCHIVE_ENTRIES_5011", r_many.reason_codes)

        non_dict = _make_bundle(manifest=["not", "a", "dict"])
        r_nd = inspect_and_enforce_ovsvoice_bundle(non_dict)
        self.assertFalse(r_nd.allowed)
        self.assertEqual(r_nd.status_code, 400)
        self.assertIn("MALFORMED_BUNDLE_JSON", r_nd.reason_codes)

        with mock.patch.object(ovs, "MAX_OVSVOICE_TOTAL_BYTES", 1024):
            r_big = inspect_and_enforce_ovsvoice_bundle(_make_bundle())
            self.assertFalse(r_big.allowed)
            self.assertEqual(r_big.status_code, 413)
            self.assertIn("ARCHIVE_TOTAL_SIZE_EXCEEDED_5011", r_big.reason_codes)

    def test_ovsvoice_bundle_consent_watermark_409_and_spdx(self) -> None:
        r_no_man = inspect_and_enforce_ovsvoice_bundle(_make_bundle(raw_entries=[("x.txt", b"hi")]))
        self.assertIn("MISSING_MANIFEST_JSON", r_no_man.reason_codes)

        r_no_con = inspect_and_enforce_ovsvoice_bundle(
            _make_bundle(raw_entries=[("manifest.json", b"{}")])
        )
        self.assertEqual(r_no_con.status_code, 403)
        self.assertIn("MISSING_CONSENT_JSON", r_no_con.reason_codes)

        r_missing_app = inspect_and_enforce_ovsvoice_bundle(
            _make_bundle(
                manifest={
                    "weights_spdx": "Apache-2.0",
                    "tokenizer_spdx": "MIT",
                    "include_raw_clip": True,
                }
            )
        )
        self.assertFalse(r_missing_app.allowed)
        self.assertEqual(r_missing_app.status_code, 403)
        self.assertIn("MISSING_APP_SPDX", r_missing_app.reason_codes)

        short_wav = _make_pcm_wav(1.5)
        r_short = inspect_and_enforce_ovsvoice_bundle(_make_bundle(wav_bytes=short_wav))
        self.assertFalse(r_short.allowed)
        self.assertIn("CONSENT_AUDIO_TOO_SHORT", r_short.reason_codes)

        r_bad_sha = inspect_and_enforce_ovsvoice_bundle(
            _make_bundle(
                consent={
                    "statement_text": "I authorize local own-voice cloning.",
                    "consent_audio": "consent.wav",
                    "consent_audio_sha256": "0" * 64,
                }
            )
        )
        self.assertFalse(r_bad_sha.allowed)
        self.assertIn("CONSENT_AUDIO_SHA256_MISMATCH", r_bad_sha.reason_codes)

        preview_no_wm = _make_bundle(
            manifest={
                "app_spdx": "Apache-2.0",
                "weights_spdx": "Apache-2.0",
                "tokenizer_spdx": "MIT",
                "include_raw_clip": False,
            }
        )
        r_wm = inspect_and_enforce_ovsvoice_bundle(preview_no_wm)
        self.assertFalse(r_wm.allowed)
        self.assertEqual(r_wm.status_code, 409)
        self.assertIn("PREVIEW_WATERMARK_REQUIRED", r_wm.reason_codes)

        preview_wm_ok = _make_bundle(
            manifest={
                "app_spdx": "Apache-2.0",
                "weights_spdx": "Apache-2.0",
                "tokenizer_spdx": "MIT",
                "include_raw_clip": False,
                "audioseal_watermark_proof": "audioseal-v1:abc123",
            }
        )
        r_ok = inspect_and_enforce_ovsvoice_bundle(preview_wm_ok)
        self.assertTrue(r_ok.allowed)
        self.assertEqual(r_ok.status_code, 200)

    def test_offline_zero_hang_load_deadline_and_vram_arbitration(self) -> None:
        r_unk = plan_offline_zero_hang_engine_load("unknown-tts", cache_manifest_present=True)
        self.assertFalse(r_unk.allowed)
        self.assertEqual(r_unk.reason_code, "UNSUPPORTED_ENGINE_ID")

        r_dead = plan_offline_zero_hang_engine_load(
            "kokoro-82m", cache_manifest_present=True, deadline_remaining_ms=0
        )
        self.assertFalse(r_dead.allowed)
        self.assertEqual(r_dead.reason_code, "DEADLINE_EXPIRED_PRE_LOAD_4987")

        r_miss = plan_offline_zero_hang_engine_load(
            "omnivoice", cache_manifest_present=False
        )
        self.assertFalse(r_miss.allowed)
        self.assertEqual(r_miss.reason_code, "OFFLINE_CACHE_MANIFEST_MISSING_5008")
        self.assertEqual(r_miss.env_overrides["HF_HUB_OFFLINE"], "1")
        self.assertEqual(r_miss.remote_probe_ms, 0)

        r_quant = plan_offline_zero_hang_engine_load(
            "kokoro-82m", cache_manifest_present=True, quant="FP64"
        )
        self.assertFalse(r_quant.allowed)
        self.assertEqual(r_quant.reason_code, "UNSUPPORTED_QUANTIZATION")

        r_cap = plan_offline_zero_hang_engine_load(
            "qwen3-tts-lora",
            cache_manifest_present=True,
            quant="BF16",
            backend="cuda",
            estimated_vram_mib=7_000,
            resident_llm_active=True,
            ace_music_requested=True,
        )
        self.assertTrue(r_cap.allowed)
        self.assertEqual(r_cap.quant, "Q4_K_M")
        self.assertLessEqual(r_cap.allocated_vram_mib, 4_740)
        self.assertFalse(r_cap.ace_music_enabled)

        r_cpu = plan_offline_zero_hang_engine_load(
            "qwen3-tts-lora",
            cache_manifest_present=True,
            quant="Q8_0",
            backend="vulkan",
            estimated_vram_mib=6_000,
            resident_llm_active=True,
            ace_music_requested=True,
        )
        self.assertTrue(r_cpu.allowed)
        self.assertEqual(r_cpu.backend, "cpu")
        self.assertEqual(r_cpu.allocated_vram_mib, 0)
        self.assertFalse(r_cpu.ace_music_enabled)

        with self.assertRaises(ValueError):
            plan_offline_zero_hang_engine_load("kokoro-82m", cache_manifest_present=True, estimated_vram_mib=True)  # type: ignore[arg-type]

    def test_sanitize_voice_log_and_proxy_env(self) -> None:
        synthetic_cred = "sk" + "-" + "0123456789abcdef"
        raw_msg = f"Synthesizing 'secret spoken prompt' with {synthetic_cred}"
        cleaned, env = sanitize_voice_log_and_proxy_env(
            raw_msg,
            secrets_or_prompts=("secret spoken prompt",),
            existing_env={"NO_PROXY": "internal.local,LOCALHOST"},
        )
        self.assertNotIn("secret spoken prompt", cleaned)
        self.assertNotIn(synthetic_cred, cleaned)
        self.assertIn("[REDACTED_VOICE_TEXT]", cleaned)
        self.assertIn("[REDACTED_CREDENTIAL]", cleaned)
        entries = env["NO_PROXY"].split(",")
        self.assertIn("127.0.0.1", entries)
        self.assertIn("internal.local", entries)
        self.assertEqual(sum(1 for e in entries if e.lower() == "localhost"), 1)
        self.assertEqual(env["NO_PROXY"], env["no_proxy"])


if __name__ == "__main__":
    unittest.main()
