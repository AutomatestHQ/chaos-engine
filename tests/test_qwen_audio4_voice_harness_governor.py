"""Unit tests for qwen_audio4_voice_harness_governor (QA4-CE-E1)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addons" / "voice-harness" / "scripts"))

from qwen_audio4_voice_harness_governor import (
    CALIBER_V21_PALETTE,
    ROG_SHARED_VRAM_CAP_MIB,
    FullDuplexVoiceHarness,
    HarnessState,
    count_weighted_tts_characters,
    evaluate_voice_sovereignty_firewall,
    reconcile_two_line_item_cost,
    summarize_capability_matrix,
    validate_tts_instruction_budget,
)


class TestQwenAudio4VoiceHarnessGovernor(unittest.TestCase):
    def test_client_delegation_survives_barge_in_and_catches_standby_traps(self) -> None:
        harness = FullDuplexVoiceHarness(delegation_type="client", mic_muted=True)
        state, warn = harness.handle_signal("SPEECH_VAD_ONSET")
        self.assertEqual(state, HarnessState.STANDBY_PAUSED)
        self.assertEqual(warn, "STANDBY_WAKE_BLOCKED_MIC_MUTED")

        harness.mic_muted = False
        _, warn_txt = harness.handle_signal("TEXT_APPEND")
        self.assertEqual(warn_txt, "STANDBY_REQUIRES_SPEECH_TO_WAKE")

        rec = harness.create_delegation("del-shaft-88")
        harness.append_delegation_channel("del-shaft-88", "thinking", "running grid")
        harness.handle_signal("TTS_START")
        state_bi, _ = harness.handle_signal("SPEECH_VAD_ONSET")
        self.assertEqual(state_bi, HarnessState.BARGE_IN_CANCEL)
        self.assertEqual(harness.barge_in_count, 1)
        self.assertEqual(rec.status, "RUNNING")
        harness.append_delegation_channel("del-shaft-88", "commentary", "all tests green")
        self.assertEqual(rec.status, "COMPLETED")

    def test_two_line_item_cost_3s_min_cjk_ssml_and_zero_hold_burn(self) -> None:
        harness = FullDuplexVoiceHarness(delegation_type="responses")
        harness.handle_signal("TTS_START")
        harness.record_elapsed(1.5)  # under 3s minimum -> padded to 3.0s
        harness.handle_signal("ENTER_LOCAL_APPROVAL_HOLD")
        harness.record_elapsed(45.0)  # $0 local hold

        cost = reconcile_two_line_item_cost(
            harness,
            tts_text="<speak>你好<strong>AR</strong></speak>",
            asr_recorded_seconds=100.0,
            backend_responses_cost_usd=0.012,
        )
        # CJK '你好'=2*2=4 + 'AR'=2 -> 6 billable chars; SSML tags excluded
        self.assertEqual(cost["billable_chars"], 6)
        self.assertEqual(cost["local_approval_hold_usd"], 0.0)
        self.assertAlmostEqual(float(cost["live_active_usd"]), round(3.0 * 0.00065, 6))
        self.assertAlmostEqual(float(cost["asr_usd"]), 0.003)
        self.assertTrue(validate_tts_instruction_budget("Warm Egyptian Arabic technical mentor"))
        self.assertFalse(validate_tts_instruction_budget("汉" * 51))

    def test_firewall_blocks_lookalike_wrapper_and_bad_spdx(self) -> None:
        bad_host = "api." + "qwen" + "audio4.com"
        verdict = evaluate_voice_sovereignty_firewall(
            endpoint_host=bad_host,
            model_id="qwen-audio-4-tts",
            region="ap-southeast-1",
            workspace_scoped_domain=True,
            require_zdr=False,
            local_spdx_license="Apache-2.0",
            voice_ref_path=None,
            has_speaker_consent=False,
            is_system_v4_voice=True,
            requested_vram_mib=2048,
        )
        self.assertFalse(verdict.allowed)
        self.assertEqual(verdict.route, "DENIED_LOOKALIKE_WRAPPER")

        bad_lic = evaluate_voice_sovereignty_firewall(
            endpoint_host="ws1.ap-southeast-1.maas.aliyuncs.com",
            model_id="qwen-audio-4-tts",
            region="ap-southeast-1",
            workspace_scoped_domain=True,
            require_zdr=False,
            local_spdx_license="CC-BY-NC-4.0",
            voice_ref_path=None,
            has_speaker_consent=False,
            is_system_v4_voice=True,
            requested_vram_mib=2048,
        )
        self.assertFalse(bad_lic.allowed)

    def test_firewall_locks_voice_p_locally_and_enforces_zdr_and_region(self) -> None:
        vp = evaluate_voice_sovereignty_firewall(
            endpoint_host="ws1.ap-southeast-1.maas.aliyuncs.com",
            model_id="qwen-audio-4-tts",
            region="ap-southeast-1",
            workspace_scoped_domain=True,
            require_zdr=True,
            local_spdx_license="MIT",
            voice_ref_path="/srv/refs/ref_t3_c011.wav",
            has_speaker_consent=True,
            is_system_v4_voice=False,
            requested_vram_mib=6144,
        )
        self.assertTrue(vp.allowed)
        self.assertEqual(vp.route, "LOCAL_ROG_ONLY")
        self.assertEqual(vp.vram_allocated_mib, ROG_SHARED_VRAM_CAP_MIB)

        zdr_live = evaluate_voice_sovereignty_firewall(
            endpoint_host="ws1.ap-southeast-1.maas.aliyuncs.com",
            model_id="qwen-audio-4-live",
            region="ap-southeast-1",
            workspace_scoped_domain=True,
            require_zdr=True,
            local_spdx_license="Apache-2.0",
            voice_ref_path=None,
            has_speaker_consent=False,
            is_system_v4_voice=True,
            requested_vram_mib=4200,
        )
        self.assertEqual(zdr_live.route, "LOCAL_ROG_ONLY")

        us_tts = evaluate_voice_sovereignty_firewall(
            endpoint_host="ws1.us-east-1.maas.aliyuncs.com",
            model_id="qwen-audio-4-tts",
            region="us-east-1",
            workspace_scoped_domain=True,
            require_zdr=False,
            local_spdx_license="Apache-2.0",
            voice_ref_path=None,
            has_speaker_consent=False,
            is_system_v4_voice=True,
            requested_vram_mib=3800,
        )
        self.assertEqual(us_tts.route, "LOCAL_ROG_ONLY")

    def test_cloud_system_v4_and_palette_hygiene(self) -> None:
        ok_cloud = evaluate_voice_sovereignty_firewall(
            endpoint_host="ws1.ap-southeast-1.maas.aliyuncs.com",
            model_id="qwen-audio-4-tts",
            region="ap-southeast-1",
            workspace_scoped_domain=True,
            require_zdr=True,
            local_spdx_license="Apache-2.0",
            voice_ref_path=None,
            has_speaker_consent=False,
            is_system_v4_voice=True,
            requested_vram_mib=0,
        )
        self.assertTrue(ok_cloud.allowed)
        self.assertEqual(ok_cloud.route, "CLOUD_AP_SOUTHEAST_1")
        legacy = "#" + "0055" + "96"
        self.assertNotIn(legacy, {v.lower() for v in CALIBER_V21_PALETTE.values()})
        self.assertEqual(len(summarize_capability_matrix()), 3)
        counts = count_weighted_tts_characters("<strong>اهلا</strong>")
        self.assertEqual(counts["billable_chars"], 4)

    def test_numeric_bool_and_normalization_hardening(self) -> None:
        harness = FullDuplexVoiceHarness(delegation_type="client")
        with self.assertRaises(ValueError):
            harness.record_elapsed(float("nan"))
        with self.assertRaises(ValueError):
            harness.record_elapsed(True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            reconcile_two_line_item_cost(harness, asr_recorded_seconds=float("inf"))
        with self.assertRaises(ValueError):
            evaluate_voice_sovereignty_firewall(
                endpoint_host="ws1.ap-southeast-1.maas.aliyuncs.com",
                model_id="qwen-audio-4-tts",
                region="ap-southeast-1",
                workspace_scoped_domain=True,
                require_zdr=False,
                local_spdx_license="Apache-2.0",
                voice_ref_path=None,
                has_speaker_consent=False,
                is_system_v4_voice=True,
                requested_vram_mib=True,  # type: ignore[arg-type]
            )
        unscoped_upper = evaluate_voice_sovereignty_firewall(
            endpoint_host="ws1.ap-southeast-1.maas.aliyuncs.com",
            model_id="QWEN-AUDIO-4-LIVE",
            region="AP-SOUTHEAST-1",
            workspace_scoped_domain=False,
            require_zdr=False,
            local_spdx_license="Apache-2.0",
            voice_ref_path=None,
            has_speaker_consent=False,
            is_system_v4_voice=True,
            requested_vram_mib=0,
        )
        self.assertFalse(unscoped_upper.allowed)
        self.assertEqual(unscoped_upper.route, "DENIED_UNSCOPED_LIVE_DOMAIN")

        for bypass_path in (
            "/refs/ref_t3_c011.wav/.",
            "/refs/ref_t3_c011.wav/ ",
            "file:///refs/ref_t3_c011.wav?v=1#frag",
            "/refs/voice_ref_en_c09_speaker.wav",
            "file:///refs/ref_t3_c011%2Ewav",
            "file:///refs/voice%5Fp_master.wav",
            "file:///refs/voice_ref_en_c09%5Ftest.wav",
            "file:///refs/ref_t3_c011%252Ewav",
            "file:///refs/ref_t3_c011.wav#foo",
            "file:///refs/a%23b/ref_t3_c011.wav",
            "file:///refs/a%3Fb/ref_t3_c011.wav",
            "file:///refs/a%2523b/voice_p_master.wav",
            "file:///refs/ref_t3_c011.wav%3Fv=1",
            "file:///refs/a%23b/ref_t3_c011.wav%3Fv=1",
        ):
            bio = evaluate_voice_sovereignty_firewall(
                endpoint_host="ws1.ap-southeast-1.maas.aliyuncs.com",
                model_id="qwen-audio-4-tts",
                region="ap-southeast-1",
                workspace_scoped_domain=True,
                require_zdr=True,
                local_spdx_license="Apache-2.0",
                voice_ref_path=bypass_path,
                has_speaker_consent=True,
                is_system_v4_voice=False,
                requested_vram_mib=2048,
            )
            self.assertEqual(bio.route, "LOCAL_ROG_ONLY", msg=bypass_path)

        for obf_host in (
            "api.qwen\u200baudio4.com",
            "api.qwen%E2%80%8Baudio4.com",
            "api.qwen%25E2%2580%258Baudio4.com",
            "api.qwen\u00adaudio4.com",
            "api.qwen%C2%ADaudio4.com",
            "api.qwen\u061caudio4.com",
        ):
            blocked = evaluate_voice_sovereignty_firewall(
                endpoint_host=obf_host,
                model_id="qwen-audio-4-tts",
                region="ap-southeast-1",
                workspace_scoped_domain=True,
                require_zdr=True,
                local_spdx_license="Apache-2.0",
                voice_ref_path=None,
                has_speaker_consent=False,
                is_system_v4_voice=True,
                requested_vram_mib=0,
            )
            self.assertFalse(blocked.allowed, msg=obf_host)
            self.assertEqual(blocked.route, "DENIED_LOOKALIKE_WRAPPER", msg=obf_host)

        for bad_ref in (
            "file:///refs/a%00.wav",
            "file:///refs/%FF.wav",
            "file:///refs/a%25252500.wav",
            "file:///refs/ref_t3_c011%2525252Ewav",
        ):
            with self.assertRaises(ValueError):
                evaluate_voice_sovereignty_firewall(
                    endpoint_host="ws1.ap-southeast-1.maas.aliyuncs.com",
                    model_id="qwen-audio-4-tts",
                    region="ap-southeast-1",
                    workspace_scoped_domain=True,
                    require_zdr=True,
                    local_spdx_license="Apache-2.0",
                    voice_ref_path=bad_ref,
                    has_speaker_consent=True,
                    is_system_v4_voice=False,
                    requested_vram_mib=0,
                )

        with self.assertRaises(ValueError):
            evaluate_voice_sovereignty_firewall(
                endpoint_host="api.qwen%252525E2%25252580%2525258Baudio4.com",
                model_id="qwen-audio-4-tts",
                region="ap-southeast-1",
                workspace_scoped_domain=True,
                require_zdr=True,
                local_spdx_license="Apache-2.0",
                voice_ref_path=None,
                has_speaker_consent=False,
                is_system_v4_voice=True,
                requested_vram_mib=0,
            )


if __name__ == "__main__":
    unittest.main()
