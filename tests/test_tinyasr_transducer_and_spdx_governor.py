"""Unit tests for tinyasr_transducer_and_spdx_governor."""
from __future__ import annotations
import pathlib, sys, unittest

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent.parent / "addons" / "voice-asr-skills" / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))
import tinyasr_transducer_and_spdx_governor as mod  # noqa: E402

VALID_SHA = "a" * 40
Q = "all=4g64,join=8,dec=8,embed=8"

class TestTinyAsrTransducerAndSpdxGovernor(unittest.TestCase):
 def test_spdx_rejects_unpinned_ref(self) -> None:
  res = mod.check_tinyasr_spdx_and_firewall("dkaraush/tinyasr", "main")
  self.assertFalse(res["allowed"])
  self.assertEqual(res["reason_code"], "UNPINNED_MUTABLE_REF_BLOCKED")

 def test_spdx_blocks_gpl_mirrors_and_pre_relicense_snapshots(self) -> None:
  for repo in ("aminghaseminia/telegram-offline-asr-tinyasr", "ampl0/tinyasr"):
   res = mod.check_tinyasr_spdx_and_firewall(repo, VALID_SHA)
   self.assertFalse(res["allowed"])
   self.assertEqual(res["reason_code"], "PRE_RELICENSE_GPL_SNAPSHOT_BLOCKED")
  res_pre = mod.check_tinyasr_spdx_and_firewall("dkaraush/tinyasr", VALID_SHA, path_hint="snapshots/pre-ded454f/model.tzf")
  self.assertFalse(res_pre["allowed"])
  self.assertEqual(res_pre["reason_code"], "PRE_RELICENSE_GPL_SNAPSHOT_BLOCKED")

 def test_spdx_blocks_orphaned_license_exception(self) -> None:
  res = mod.check_tinyasr_spdx_and_firewall("dkaraush/tinyasr", VALID_SHA, path_hint="LICENSE-EXCEPTION.md")
  self.assertFalse(res["allowed"])
  self.assertEqual(res["reason_code"], "ORPHANED_GPL_EXCEPTION_FILE_BLOCKED")
  res_win = mod.check_tinyasr_spdx_and_firewall("TelegramMessenger/TinyASR", VALID_SHA, path_hint="docs\\LICENSE-EXCEPTION.md")
  self.assertFalse(res_win["allowed"])
  self.assertEqual(res_win["reason_code"], "ORPHANED_GPL_EXCEPTION_FILE_BLOCKED")

 def test_spdx_allows_apache_repos_and_uzbek_notice(self) -> None:
  for repo in ("dkaraush/tinyasr", "TelegramMessenger/TinyASR", "litert-community/TinyASR"):
   res = mod.check_tinyasr_spdx_and_firewall(repo, VALID_SHA)
   self.assertTrue(res["allowed"])
   self.assertEqual(res["license"], "Apache-2.0")
   self.assertIn("Apache-2.0 (TinyASR)", res["notices"])
   self.assertIn("MIT (Silero VAD)", res["notices"])
   self.assertIn("CC-BY-3.0 (YODAS v3 / ESPnet)", res["notices"])
  res_uz = mod.check_tinyasr_spdx_and_firewall("TelegramMessenger/TinyASR", VALID_SHA, path_hint="packs/uz.tzf.gz")
  self.assertTrue(res_uz["allowed"])
  self.assertIn("kotib.ai (Uzbek pack)", res_uz["notices"])
  res_fuzzy = mod.check_tinyasr_spdx_and_firewall("TelegramMessenger/TinyASR", VALID_SHA, path_hint="packs/fuzzy.tzf.gz")
  self.assertTrue(res_fuzzy["allowed"])
  self.assertNotIn("kotib.ai (Uzbek pack)", res_fuzzy["notices"])

 def test_validate_tzf_magic_and_quant_spec(self) -> None:
  res2 = mod.validate_tzf_pack_header_and_quant_spec(b"TZF2", Q, 4, 2.2)
  self.assertTrue(res2["valid"])
  self.assertEqual(res2["architecture"], "Zipformer v9a TDT/LSTM")
  res7 = mod.validate_tzf_pack_header_and_quant_spec(b"TZF7", Q, 8, 3.5)
  self.assertTrue(res7["valid"])
  self.assertEqual(res7["architecture"], "Zapformer v10 c6")
  bad_magic = mod.validate_tzf_pack_header_and_quant_spec(b"TZF1", Q, 4, 2.2)
  self.assertFalse(bad_magic["valid"])
  self.assertEqual(bad_magic["reason_code"], "UNSUPPORTED_TZF_MAGIC")
  bad_quant = mod.validate_tzf_pack_header_and_quant_spec(b"TZF2", "all=8,join=8,dec=8,embed=8", 4, 2.2)
  self.assertFalse(bad_quant["valid"])
  self.assertEqual(bad_quant["reason_code"], "INVALID_QUANT_SPEC")

 def test_validate_tzf_beam_and_bias_bounds(self) -> None:
  bad_beam = mod.validate_tzf_pack_header_and_quant_spec(b"TZF2", Q, 16, 2.2)
  self.assertFalse(bad_beam["valid"])
  self.assertEqual(bad_beam["reason_code"], "BEAM_SIZE_OUT_OF_RANGE")
  bad_bias_high = mod.validate_tzf_pack_header_and_quant_spec(b"TZF2", Q, 4, 5.0)
  self.assertFalse(bad_bias_high["valid"])
  self.assertEqual(bad_bias_high["reason_code"], "BIAS_SCORE_HALLUCINATION_RISK")
  bad_bias_mid = mod.validate_tzf_pack_header_and_quant_spec(b"TZF2", Q, 4, 3.6)
  self.assertFalse(bad_bias_mid["valid"])
  self.assertEqual(bad_bias_mid["reason_code"], "BIAS_SCORE_OUT_OF_RANGE")
  for non_finite in (float("nan"), float("inf"), float("-inf")):
   bad_nf = mod.validate_tzf_pack_header_and_quant_spec(b"TZF2", Q, 4, non_finite)
   self.assertFalse(bad_nf["valid"])
   self.assertEqual(bad_nf["reason_code"], "INVALID_BIAS_SCORE")

 def test_trailing_silence_and_eou_normalization(self) -> None:
  open_res = mod.plan_trailing_silence_and_eou_normalization(16000, 3200, "hello world...", 0.3, bounded_clip=True)
  self.assertEqual(open_res["pad_samples_needed"], 9600)
  self.assertEqual(open_res["total_trailing_zero_samples"], 12800)
  self.assertEqual(open_res["eou_state"], "OPEN_TURN")
  self.assertTrue(open_res["stripped_synthetic_ellipsis"])
  self.assertEqual(open_res["normalized_transcript"], "hello world")
  committed_res = mod.plan_trailing_silence_and_eou_normalization(16000, 14000, "done...", 0.85, bounded_clip=True)
  self.assertEqual(committed_res["pad_samples_needed"], 0)
  self.assertEqual(committed_res["eou_state"], "COMMITTED_TURN")
  self.assertFalse(committed_res["stripped_synthetic_ellipsis"])
  self.assertEqual(committed_res["normalized_transcript"], "done...")
  fallback_res = mod.plan_trailing_silence_and_eou_normalization(16000, 0, "waiting...", None, bounded_clip=True)
  self.assertEqual(fallback_res["eou_state"], "SILENCE_1600MS_FALLBACK")
  self.assertFalse(fallback_res["stripped_synthetic_ellipsis"])
  with self.assertRaises(ValueError):
   mod.plan_trailing_silence_and_eou_normalization(44100, 0, "x", 0.5)
  with self.assertRaises(ValueError):
   mod.plan_trailing_silence_and_eou_normalization(16000, 0, "x", float("nan"))
  with self.assertRaises(ValueError):
   mod.plan_trailing_silence_and_eou_normalization(16000, 0, "x", 1.5)

 def test_route_dual_pass_hybrid_asr(self) -> None:
  hybrid = mod.route_dual_pass_hybrid_asr("ar-EG", code_switch_ratio=0.18, snr_db=22.0, current_vram_mib=2500)
  self.assertEqual(hybrid["mode"], "HYBRID_TINYASR_STAGE0_PLUS_WHISPER_SPANS")
  self.assertFalse(hybrid["requires_upstream_dereverb"])
  vram_cap = mod.route_dual_pass_hybrid_asr("ar-EG", code_switch_ratio=0.25, snr_db=12.0, current_vram_mib=3500)
  self.assertEqual(vram_cap["mode"], "TINYASR_CPU_ONLY")
  self.assertTrue(vram_cap["requires_upstream_dereverb"])
  mono = mod.route_dual_pass_hybrid_asr("ar-EG", code_switch_ratio=0.02, snr_db=25.0, current_vram_mib=1000)
  self.assertEqual(mono["mode"], "TINYASR_CPU_ONLY")
  failover = mod.route_dual_pass_hybrid_asr("en", code_switch_ratio=0.30, snr_db=20.0, current_vram_mib=0, cloud_cpu_failover=True)
  self.assertEqual(failover["mode"], "TINYASR_CPU_ONLY")
  nan_guard = mod.route_dual_pass_hybrid_asr("ar-EG", code_switch_ratio=float("nan"), snr_db=float("nan"), current_vram_mib=1000)
  self.assertEqual(nan_guard["mode"], "TINYASR_CPU_ONLY")
  self.assertTrue(nan_guard["requires_upstream_dereverb"])

if __name__ == "__main__":
 unittest.main()
