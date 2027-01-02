import importlib.util
import os
import sys
import tempfile
import unittest

MOD_PATH = os.path.join(os.path.dirname(__file__), "..", "addons", "design-skills", "scripts", "chaos_microgen_governor.py")
spec = importlib.util.spec_from_file_location("chaos_microgen_governor", MOD_PATH)
mod = importlib.util.module_from_spec(spec)
sys.modules["chaos_microgen_governor"] = mod
spec.loader.exec_module(mod)


class TestChaosMicroGenGovernor(unittest.TestCase):
    def test_cmg1_roundtrip_and_nofollow(self):
        data = mod.encode_cmg1(b"ast-grammar-v1", arch_id=2, family_count=4)
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "sample.cmg1")
            with open(p, "wb") as f:
                f.write(data)
            hdr, payload = mod.load_cmg1_nofollow(p)
            self.assertEqual(hdr.arch_id, 2)
            self.assertEqual(payload, b"ast-grammar-v1")
            link = os.path.join(td, "link.cmg1")
            os.symlink(p, link)
            with self.assertRaises(OSError):
                mod.load_cmg1_nofollow(link)

    def test_embedding_impossibility(self):
        res = mod.embedding_impossibility_bytes(200_019, 64, 1.58)
        self.assertFalse(res["fits_in_1mib"])
        self.assertGreater(res["embedding_bytes"], mod.MAX_CARTRIDGE_BYTES)

    def test_entropy_gate_abstain_and_accept(self):
        self.assertEqual(mod.entropy_gate([5.0, 0.0, 0.0, 0.0])["exit_code"], 0)
        ab = mod.entropy_gate([0.1, 0.1, 0.1, 0.1], tau_bits=1.50)
        self.assertEqual(ab["decision"], "CMG_ABSTAIN")
        self.assertEqual(ab["exit_code"], 75)

    def test_copy_ast_and_firewall(self):
        out = mod.transduce_copy_ast("export const @name = '@val';", {"@name": "step1", "@val": "ok"})
        self.assertEqual(out, "export const step1 = 'ok';")
        self.assertGreater(mod.estimate_o200k_tokens(out), 0)
        bad = mod.check_cleanroom_firewall("GPL-3.0", "scify_demo", 8000, uses_pickle=True)
        self.assertFalse(bad["ok"])
        self.assertGreaterEqual(len(bad["reasons"]), 4)
        good = mod.check_cleanroom_firewall("MIT", "chaos_microgen", 4000, uses_pickle=False)
        self.assertTrue(good["ok"])
        self.assertEqual(good["l1_budget_delta_bytes"], 0)
        self.assertTrue(mod.median_of_3_gate([1.2, 1.0, 1.5])["ok"])

    def test_hardening_nan_bool_and_single_pass_copy_ast(self):
        with self.assertRaises(ValueError):
            mod.entropy_gate([float("nan"), 1.0])
        with self.assertRaises(ValueError):
            mod.entropy_gate([1.0, 2.0], tau_bits=float("nan"))
        self.assertEqual(mod.entropy_gate([])["decision"], "CMG_ABSTAIN")
        out = mod.transduce_copy_ast("@name + @name_long", {"@name": "@name_long", "@name_long": "ok"})
        self.assertEqual(out, "@name_long + ok")
        with self.assertRaises(ValueError):
            mod.median_of_3_gate([float("nan"), 1.0, 2.0])
        with self.assertRaises(ValueError):
            mod.embedding_impossibility_bytes(0, 64, 1.58)
        bad_vram = mod.check_cleanroom_firewall("MIT", "chaos_microgen", -1)
        self.assertFalse(bad_vram["ok"])
        self.assertEqual(mod.estimate_o200k_tokens("   \n\t   "), 0)
        self.assertEqual(mod.estimate_o200k_tokens("a b c"), 3)
        self.assertEqual(mod.shannon_entropy_bits([0.0]), 0.0)
        self.assertFalse(str(mod.shannon_entropy_bits([0.0])).startswith("-"))
        self.assertFalse(mod.check_cleanroom_firewall("MIT", "sci-fy_demo", 2048)["ok"])


if __name__ == "__main__":
    unittest.main()
