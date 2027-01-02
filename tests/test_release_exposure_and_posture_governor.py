import struct
import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "addons" / "release-shield" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import release_exposure_and_posture_governor as g


class TestReleaseExposureAndPostureGovernor(unittest.TestCase):
    def test_baseline_classifications(self):
        c = g.classify_artifact_prefix
        self.assertEqual(c("A", b"\xca\xfe\xba\xbe\0\0\0A"), "jvm-class")
        self.assertEqual(c("f", b"\xca\xfe\xba\xbe\0\0\0\2"), "macho-fat")
        self.assertEqual(c("a", b"MZBSJB"), "pe-clr")
        self.assertEqual(c("a.apk", b"PK\3\4"), "apk")
        self.assertEqual(c("m", struct.pack("<Q", 8) + b'{"'), "safetensors")

    def test_additional_classifications_and_bytes_like(self):
        c = g.classify_artifact_prefix
        self.assertEqual(c("types.D.TS", b"anything"), "dts-bypass")
        self.assertEqual(c("bin.exe", bytearray(b"MZplain")), "pe-native")
        self.assertEqual(c("c.dex", memoryview(b"dex\n035\0")), "dex")
        self.assertEqual(c("m.wasm", bytearray(b"\0asm\1\0\0\0")), "wasm")
        self.assertEqual(c("u.sqlite", b"SQLite format 3\0extra"), "sqlite")
        self.assertEqual(c("l.gguf", b"GGUF\3\0\0\0"), "gguf")
        self.assertEqual(c("z.zip", b"PK\3\4abc"), "zip")
        self.assertEqual(c("user.db", b"random"), "excluded")
        self.assertEqual(c("x.bin", b"unknown"), "unknown")
        self.assertEqual(c("short.bin", b"\xca\xfe\xba\xbe\0"), "unknown")

        # 4096 B prefix cap: BSJB beyond byte 4096 should not classify as pe-clr
        late_bsjb = b"MZ" + (b"\0" * 4094) + b"BSJB"
        self.assertEqual(c("late.exe", memoryview(late_bsjb)), "pe-native")

    def test_exposure_traversal_and_blocked(self):
        res = g.audit_release_exposure(["../a.map", ".env"])
        self.assertFalse(res["ok"])
        self.assertEqual(res["traversal"], 1)
        self.assertEqual(res["blocked"], 2)

        abs_unix = g.audit_release_exposure(["/etc/passwd"])
        self.assertFalse(abs_unix["ok"])
        self.assertEqual(abs_unix["traversal"], 1)

        abs_win_slash = g.audit_release_exposure([r"\windows\system32"])
        self.assertFalse(abs_win_slash["ok"])
        self.assertEqual(abs_win_slash["traversal"], 1)

        win_drive = g.audit_release_exposure(["C:/secret/key.txt", "D:\\data"])
        self.assertFalse(win_drive["ok"])
        self.assertEqual(win_drive["traversal"], 2)

        nul = g.audit_release_exposure(["ok.js\x00.txt"])
        self.assertFalse(nul["ok"])
        self.assertEqual(nul["traversal"], 1)

        allowed_map = g.audit_release_exposure(["app.js.map"], inline_map_hits=2, allow_public_maps=True)
        self.assertTrue(allowed_map["ok"])
        self.assertEqual(allowed_map["blocked"], 0)
        self.assertEqual(allowed_map["inline"], 2)

        inline_blocked = g.audit_release_exposure(["app.js"], inline_map_hits=1, allow_public_maps=False)
        self.assertFalse(inline_blocked["ok"])

        self.assertFalse(g.audit_release_exposure(["cert.PEM", "app.KEYSTORE"])["ok"])
        self.assertTrue(g.audit_release_exposure(["assets/app.js"])["ok"])

    def test_exposure_rejects_invalid_inline_map_hits(self):
        for bad in (True, False, -1, 1.5, "1"):
            with self.assertRaises(ValueError):
                g.audit_release_exposure([], inline_map_hits=bad)

    def test_debug_posture_case_and_quotes(self):
        self.assertFalse(g.audit_debug_posture(["--inspect"])["ok"])
        self.assertFalse(g.audit_debug_posture(["--INSPECT-BRK=9229"])["ok"])
        self.assertFalse(g.audit_debug_posture(["--Remote-Debugging-Port=9222"])["ok"])
        self.assertFalse(g.audit_debug_posture(["electron_run_as_node=1"])["ok"])
        self.assertFalse(g.audit_debug_posture(["GET-TASK-ALLOW"])["ok"])
        self.assertFalse(g.audit_debug_posture(["android:debuggable=true"])["ok"])
        self.assertFalse(g.audit_debug_posture(['android:debuggable="true"'])["ok"])
        self.assertFalse(g.audit_debug_posture(["ANDROID:DEBUGGABLE='TRUE'"])["ok"])
        self.assertTrue(g.audit_debug_posture(['android:debuggable="false"', "--production"])["ok"])
        self.assertTrue(g.audit_debug_posture(['android:debuggable="trueish"'])["ok"])

    def test_register_external_artifact(self):
        key = g.register_external_artifact(b"a")
        self.assertTrue(key.startswith("1/"))
        self.assertEqual(len(key.split("/")[1]), 64)
        self.assertEqual(g.register_external_artifact(bytearray(b"a")), key)
        self.assertEqual(g.register_external_artifact(memoryview(b"a")), key)


if __name__ == "__main__":
    unittest.main()
