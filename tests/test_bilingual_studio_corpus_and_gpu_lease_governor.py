"""Unit tests for bilingual studio corpus, tombstoned voice registry, and ROG GPU lease governor."""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path
import sys
import unittest

_SCRIPT_PATH = (
    Path(__file__).resolve().parents[1]
    / "harness"
    / "skills"
    / "local-runtimes"
    / "scripts"
    / "bilingual_studio_corpus_and_gpu_lease_governor.py"
)
_SPEC = importlib.util.spec_from_file_location("bilingual_studio_corpus_and_gpu_lease_governor", _SCRIPT_PATH)
assert _SPEC and _SPEC.loader
gov = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = gov
_SPEC.loader.exec_module(gov)


class BilingualStudioCorpusAndGpuLeaseGovernorTests(unittest.TestCase):
    def test_tombstoned_variants_fail_closed(self) -> None:
        for banned in (
            "vsr_v10_qwen_zeroshot_icl",
            "vsr_v10_clause_spliced_chatterbox_voicep",
            "vsr_v9_youtube_panel_lora",
            "vsr_v9_arabic_translit_english",
            "VSR-V10-QWEN-ZEROSHOT-ICL",
            "vsr_v10_\u200bqwen_zeroshot_icl",
            "\uff36\uff33\uff32_v10_qwen_zeroshot_icl",
            "vsr__v10_qwen_zeroshot_icl",
            "vsr.v10.qwen.zeroshot.icl",
            "vsr_v10_qwen_zeroshot_icl.",
            "vsr_v10_qwen_zeroshot_icl.tar.gz",
            "vsr_v10_qwen_zeroshot_icl.wav.bak",
            "vsr_v10_qwen_zeroshot_icl:latest",
            "vsr_v10_qwen_zeroshot_icl@v1",
            "vsr_v10_qwen_zeroshot_icl?cache=1",
            "vsr_v10_qwen_zeroshot_icl#frag",
            "presets/vsr_v10_qwen_zeroshot_icl",
            "sha256:2bec751e0000",
            "sha256: 2bec:751e:0000",
            "0x2bec751e0000",
            "2bec751e.tar.gz",
            "2bec751e_take1.wav",
            "2bec751e" + "0" * 57,
            "33941281deadbeef",
            "bd76713a11223344",
        ):
            with self.assertRaises(gov.TombstonedVoiceVariantError, msg=banned):
                gov.resolve_bilingual_production_voice(banned)
            with self.assertRaises(gov.TombstonedVoiceVariantError, msg=f"approved:{banned}"):
                gov.resolve_bilingual_production_voice(banned, owner_ear_approved_lora_id=banned)

    def test_tombstoned_owner_approved_lora_id_still_fails_closed(self) -> None:
        with self.assertRaises(gov.TombstonedVoiceVariantError):
            gov.resolve_bilingual_production_voice(
                "vsr_v10_qwen_zeroshot_icl",
                owner_ear_approved_lora_id="vsr_v10_qwen_zeroshot_icl",
            )
        with self.assertRaises(gov.TombstonedVoiceVariantError):
            gov.resolve_bilingual_production_voice(
                "candidate_az_lora_epoch09",
                owner_ear_approved_lora_id="vsr-v9-youtube-panel-lora",
            )
        with self.assertRaises(TypeError):
            gov.TOMBSTONED_VOICE_VARIANTS["custom"] = "mutate"  # type: ignore[index]

    def test_unapproved_arabic_clone_routes_to_real_voice_or_voice_p_fallback(self) -> None:
        d1 = gov.resolve_bilingual_production_voice("candidate_az_lora_epoch09")
        self.assertFalse(d1.uses_arabic_tts_clone)
        self.assertEqual(d1.selected_mode, "real_presenter_studio_voice")

        d2 = gov.resolve_bilingual_production_voice(
            "candidate_az_lora_epoch09",
            fallback_mode="locked_english_voice_p_with_bilingual_captions",
        )
        self.assertEqual(d2.selected_mode, "locked_english_voice_p_with_bilingual_captions")

        with self.assertRaises(ValueError):
            gov.resolve_bilingual_production_voice(
                "candidate_az_lora_epoch09",
                fallback_mode="unsupported_mode",
            )
        with self.assertRaises(ValueError):
            gov.resolve_bilingual_production_voice(
                "candidate_az_lora_epoch09",
                fallback_mode="real_presenter_\u200bstudio_voice",
            )

    def test_owner_ear_approved_lora_unlocks_bilingual_clone(self) -> None:
        d = gov.resolve_bilingual_production_voice(
            "presenter_az_tier1_qwen3_epoch10",
            owner_ear_approved_lora_id="presenter_az_tier1_qwen3_epoch10",
        )
        self.assertTrue(d.uses_arabic_tts_clone)
        self.assertEqual(d.selected_mode, "presenter_az_tier1_qwen3_epoch10")

    def test_gpu_lease_enforces_approval_tmux_vram_rollback_and_session_id(self) -> None:
        valid = gov.WorkstationGpuSessionLease(
            owner_gpu_approved=True,
            backend="tmux",
            estimated_peak_vram_mib=3950,
            resident_service="llama-server:18080",
            rollback_doc_written=True,
            post_restore_hook_armed=True,
            session_id="sess-" + "20270102-vsr-az-train1",
        )
        gov.validate_workstation_gpu_training_lease(valid)

        invalid_overrides = (
            {"owner_gpu_approved": False},
            {"owner_gpu_approved": 1},
            {"backend": "pty"},
            {"backend": "t\u200bmux"},
            {"backend": "tmux\n"},
            {"estimated_peak_vram_mib": 0},
            {"estimated_peak_vram_mib": 4900},
            {"estimated_peak_vram_mib": True},
            {"rollback_doc_written": False},
            {"post_restore_hook_armed": False},
            {"resident_service": "   "},
            {"resident_service": "llama-server:18080\n"},
            {"resident_service": "llama-server\x1b[31m:18080"},
            {"resident_service": "llama-server\t18080"},
            {"session_id": "default"},
            {"session_id": "sess-.hidden"},
            {"session_id": "sess-../../etc"},
            {"session_id": "sess-\u200b20270102"},
        )
        for override in invalid_overrides:
            with self.assertRaises(gov.WorkstationGpuLeaseError, msg=str(override)):
                gov.validate_workstation_gpu_training_lease(
                    gov.WorkstationGpuSessionLease(**{**valid.__dict__, **override})
                )

    def test_tmux_argv_budget_and_cpu_whisper_flags(self) -> None:
        used = gov.validate_tmux_inline_command_and_cpu_asr(
            ["/usr/bin/python3", "-c", "print('ok')"],
            whisper_temperature=0.0,
            whisper_beam_size=1,
        )
        self.assertLessEqual(used, gov.MAX_TMUX_INLINE_ARGV_BYTES)

        with self.assertRaises(TypeError):
            gov.validate_tmux_inline_command_and_cpu_asr("/usr/bin/python3 -c 'print(1)'")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            gov.validate_tmux_inline_command_and_cpu_asr(b"python3")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            gov.validate_tmux_inline_command_and_cpu_asr([])
        with self.assertRaises(ValueError):
            gov.validate_tmux_inline_command_and_cpu_asr(["/usr/bin/python3", "-c", "A" * 1600])
        with self.assertRaises(ValueError):
            gov.validate_tmux_inline_command_and_cpu_asr(["a"] * 1500)
        with self.assertRaises(ValueError):
            gov.validate_tmux_inline_command_and_cpu_asr(["/usr/bin/python3", "a\x00b"])
        with self.assertRaises(ValueError):
            gov.validate_tmux_inline_command_and_cpu_asr(["   "])
        with self.assertRaises(ValueError):
            gov.validate_tmux_inline_command_and_cpu_asr(["/usr/bin/python3", "a\nb"])
        with self.assertRaises(ValueError):
            gov.validate_tmux_inline_command_and_cpu_asr(
                ["/usr/bin/python3", "-c", "print(1)"],
                whisper_temperature=0.4,
            )
        with self.assertRaises(ValueError):
            gov.validate_tmux_inline_command_and_cpu_asr(
                ["/usr/bin/python3", "-c", "print(1)"],
                whisper_temperature=math.nan,
            )
        with self.assertRaises(ValueError):
            gov.validate_tmux_inline_command_and_cpu_asr(
                ["/usr/bin/python3", "-c", "print(1)"],
                whisper_temperature=False,  # type: ignore[arg-type]
            )
        with self.assertRaises(ValueError):
            gov.validate_tmux_inline_command_and_cpu_asr(
                ["/usr/bin/python3", "-c", "print(1)"],
                whisper_beam_size=True,  # type: ignore[arg-type]
            )
        with self.assertRaises(ValueError):
            gov.validate_tmux_inline_command_and_cpu_asr(
                ["/usr/bin/python3", "-c", "print(1)"],
                whisper_beam_size=1.5,  # type: ignore[arg-type]
            )


if __name__ == "__main__":
    unittest.main()
