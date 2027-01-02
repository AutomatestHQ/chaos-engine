import importlib.util
import sys
import unittest
from pathlib import Path

MOD_PATH = (
    Path(__file__).resolve().parents[1]
    / "harness/skills/local-runtimes/scripts/egyptian_voice_refinement_and_dialect_governor.py"
)
SPEC = importlib.util.spec_from_file_location("egyptian_voice_refinement_and_dialect_governor", MOD_PATH)
assert SPEC is not None and SPEC.loader is not None
mod = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = mod
SPEC.loader.exec_module(mod)


class TestEgyptianVoiceRefinementGovernor(unittest.TestCase):
    def test_dialect_preservation_and_arch1_route(self):
        d = mod.resolve_arabic_dialect_route("arz", "oddadmix/chatterbox-egyptian-v0", is_egyptian_pretrained_t3=True)
        self.assertTrue(d.preserved_dialect)
        self.assertEqual(d.effective_model_lang, "ar")
        with self.assertRaises(ValueError):
            mod.resolve_arabic_dialect_route("arz", "oddadmix/chatterbox-egyptian-v0", is_egyptian_pretrained_t3=False)
        d2 = mod.resolve_arabic_dialect_route("avl", "itshamdi404/Egy_Arabic_Qwen3-TTS-12Hz-1.7B-Base")
        self.assertEqual(d2.effective_model_lang, "avl")

    def test_firewalled_models_rejected(self):
        with self.assertRaises(ValueError):
            mod.resolve_arabic_dialect_route("arz", "k2-fsa/OmniVoice")
        res = mod.check_spdx_commercial_gate("oddadmix/tiny-voca-neural-egyptian-code-switching", ["espeak-ng-arz.tar.gz"])
        self.assertFalse(res["allowed"])
        self.assertIn("espeak-ng-arz.tar.gz", res["blocked_archives"])

    def test_commercial_allowlist_passes(self):
        res = mod.check_spdx_commercial_gate("silma-ai/silma-tts")
        self.assertTrue(res["allowed"])

    def test_spdx_rejects_bare_string_or_bytes_archives(self):
        for bad_archives in ("espeak-ng-arz.tar.gz", "gpl", b"gpl.tar.gz", bytearray(b"gpl")):
            with self.assertRaises(TypeError):
                mod.check_spdx_commercial_gate("silma-ai/silma-tts", bad_archives)  # type: ignore[arg-type]

    def test_arch1_tokenizer_bounds(self):
        ok = mod.evaluate_arch1_tokenizer_ids([0, 721, 2351])
        self.assertTrue(ok["valid"])
        self.assertEqual(ok["checkpoint_rows_preserved"], 2454)
        bad = mod.evaluate_arch1_tokenizer_ids([721, 2352, 2453])
        self.assertFalse(bad["valid"])
        self.assertEqual(bad["out_of_range"], [2352, 2453])
        with self.assertRaises(ValueError):
            mod.evaluate_arch1_tokenizer_ids([])
        for bad_ids in ([True], [721, False], [721, "bad"]):
            with self.assertRaises(ValueError):
                mod.evaluate_arch1_tokenizer_ids(bad_ids)  # type: ignore[arg-type]

    def test_vram_budget_hard_ceiling(self):
        self.assertTrue(mod.evaluate_vram_budget(2150, gradient_checkpointing=True, aux_models_on_cpu=True).allowed)
        self.assertFalse(mod.evaluate_vram_budget(2150, gradient_checkpointing=False, aux_models_on_cpu=True).allowed)
        self.assertFalse(mod.evaluate_vram_budget(5100, gradient_checkpointing=True, aux_models_on_cpu=True).allowed)
        v_gc = mod.evaluate_vram_budget(2150, gradient_checkpointing="false", aux_models_on_cpu=True)  # type: ignore[arg-type]
        self.assertFalse(v_gc.allowed)
        self.assertIs(v_gc.gradient_checkpointing, False)
        v_aux = mod.evaluate_vram_budget(2150, gradient_checkpointing=True, aux_models_on_cpu="false")  # type: ignore[arg-type]
        self.assertFalse(v_aux.allowed)
        self.assertIs(v_aux.evicted_aux_models, False)
        self.assertFalse(
            mod.evaluate_vram_budget(2150, gradient_checkpointing=1, aux_models_on_cpu=True).allowed  # type: ignore[arg-type]
        )
        for bad_mib in (True, False, -1):
            with self.assertRaises(ValueError):
                mod.evaluate_vram_budget(bad_mib, gradient_checkpointing=True, aux_models_on_cpu=True)
        for bad_ceil in (True, False, -100):
            with self.assertRaises(ValueError):
                mod.evaluate_vram_budget(1024, gradient_checkpointing=True, aux_models_on_cpu=True, ceiling_mib=bad_ceil)

    def test_log_scrub_schema_budget_and_residency(self):
        self.assertEqual(mod.scrub_home_paths("err at /home/alice/model.pt"), "err at $HOME/model.pt")
        self.assertEqual(mod.scrub_home_paths("err at /Users/alice/model.pt"), "err at $HOME/model.pt")
        self.assertEqual(mod.scrub_home_paths("err at /root/model.pt"), "err at $HOME/model.pt")
        self.assertEqual(mod.scrub_home_paths("err at /root"), "err at $HOME")
        self.assertEqual(mod.scrub_home_paths("err at /rootdir/model.pt"), "err at /rootdir/model.pt")
        self.assertEqual(mod.scrub_home_paths(r"err at C:\Users\alice\model.pt"), r"err at $HOME\model.pt")
        self.assertEqual(mod.scrub_home_paths("err at C:/Users/alice/model.pt"), "err at $HOME/model.pt")
        self.assertEqual(mod.scrub_home_paths(r"err at c:\users\alice\model.pt"), r"err at $HOME\model.pt")
        self.assertEqual(mod.scrub_home_paths(r"err at C:\Users\John Doe\model.pt"), r"err at $HOME\model.pt")
        self.assertEqual(mod.scrub_home_paths("err at C:/Users/John Doe/model.pt"), "err at $HOME/model.pt")
        self.assertEqual(
            mod.scrub_home_paths(r"err at C:\Users\alice failed with /tmp/out"),
            "err at $HOME failed with /tmp/out",
        )
        self.assertEqual(
            mod.scrub_home_paths(r"err at C:\Users\alice and C:\Users\bob\model.pt"),
            r"err at $HOME and $HOME\model.pt",
        )
        self.assertEqual(mod.scrub_home_paths(""), "")
        self.assertTrue(mod.enforce_mcp_schema_budget(0))
        self.assertTrue(mod.enforce_mcp_schema_budget(15000))
        self.assertTrue(mod.enforce_mcp_schema_budget(mod.MCP_SCHEMA_BUDGET_BYTES))
        self.assertFalse(mod.enforce_mcp_schema_budget(86000))
        self.assertFalse(mod.enforce_mcp_schema_budget(-1))
        self.assertFalse(mod.enforce_mcp_schema_budget(True))
        self.assertFalse(mod.enforce_mcp_schema_budget(False))
        self.assertTrue(mod.check_single_engine_residency({"t3": "cuda", "s3gen": "cpu"}, 18.0)["ok"])
        self.assertTrue(mod.check_single_engine_residency({"t3": " CUDA:0 ", "s3gen": "cpu"}, 120.0)["ok"])
        self.assertFalse(mod.check_single_engine_residency({"t3": "cuda", "s3gen": "cuda"}, 18.0)["ok"])
        indexed = mod.check_single_engine_residency({"t3": "cuda:0", "s3gen": "CUDA:1"}, 18.0)
        self.assertFalse(indexed["ok"])
        self.assertEqual(indexed["cuda_resident_count"], 2)
        self.assertTrue(mod.check_single_engine_residency({"t3": "cuda"}, 121.0)["watchdog_tripped"])
        self.assertFalse(mod.check_single_engine_residency({"t3": "cuda"}, 121.0)["ok"])
        for bad_elapsed in (float("nan"), float("inf"), float("-inf"), -0.1, True, False):
            res = mod.check_single_engine_residency({"t3": "cuda"}, bad_elapsed)  # type: ignore[arg-type]
            self.assertFalse(res["ok"], bad_elapsed)
            self.assertTrue(res["watchdog_tripped"], bad_elapsed)


if __name__ == "__main__":
    unittest.main()
