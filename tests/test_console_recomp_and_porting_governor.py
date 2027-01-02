# SPDX-License-Identifier: MIT
"""Unit tests for console_recomp_and_porting_governor."""

from __future__ import annotations

import importlib.util
import pathlib
import struct
import sys
import unittest
import zlib

_MOD_PATH = (
    pathlib.Path(__file__).resolve().parents[1]
    / "addons"
    / "design-skills"
    / "scripts"
    / "console_recomp_and_porting_governor.py"
)
_SPEC = importlib.util.spec_from_file_location("console_recomp_and_porting_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
gov = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = gov
_SPEC.loader.exec_module(gov)


class TestConsoleRecompGovernor(unittest.TestCase):
    def test_registry_has_csk01_to_csk12(self) -> None:
        self.assertEqual(set(gov.CSK_REGISTRY.keys()), {f"CSK{i:02d}" for i in range(1, 13)})

    def test_dual_crc_ignores_trailing_bytes(self) -> None:
        data = struct.pack("<II", 0x11223344, 0x55667788) + b"\xAA\xBB"
        res = gov.compute_dual_crc(data)
        self.assertEqual(res["crc32_std_int"], zlib.crc32(data) & 0xFFFFFFFF)
        self.assertEqual(res["crc_pnach_int"], 0x11223344 ^ 0x55667788)
        self.assertEqual(res["trailing_bytes_ignored"], 2)
        self.assertEqual(len(res["sha256"]), 64)

    def test_parse_system_cnf_valid_and_rejections(self) -> None:
        ok_cnf = "BOOT2 = cdrom0:\\SLUS_203.12;1\nVER = 1.00\nVMODE = NTSC\n"
        parsed = gov.parse_ps2_system_cnf(ok_cnf)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["serial"], "SLUS-20312")
        self.assertEqual(parsed["region"], "NTSC-U")

        ps1_cnf = "BOOT = cdrom:\\SLUS_001.23;1\n"
        ps1_res = gov.parse_ps2_system_cnf(ps1_cnf)
        self.assertFalse(ps1_res["ok"])
        self.assertIn("ps1_boot_only_rejected", ps1_res["errors"])

        trav_cnf = "BOOT2 = cdrom0:\\..\\SLES_500.01;1\n"
        trav_res = gov.parse_ps2_system_cnf(trav_cnf)
        self.assertFalse(trav_res["ok"])
        self.assertIn("cwe22_parent_traversal", trav_res["errors"])

        ctrl_cnf = "BOOT2 = cdrom0:\\SLUS_203.12\x07;1\n"
        self.assertIn("cwe22_control_char", gov.parse_ps2_system_cnf(ctrl_cnf)["errors"])

        colon_cnf = "BOOT2 = cdrom0:\\C:\\SLUS_203.12;1\n"
        self.assertIn("cwe22_drive_colon", gov.parse_ps2_system_cnf(colon_cnf)["errors"])
        self.assertIn("invalid_cdrom_device_prefix", gov.parse_ps2_system_cnf("BOOT2 = /etc/SLUS_203.12;1\n")["errors"])
        dup_cnf = "BOOT2 = cdrom0:\\..\\SLES_500.01;1\nBOOT2 = cdrom0:\\SLUS_203.12;1\n"
        self.assertIn("duplicate_boot2_rejected", gov.parse_ps2_system_cnf(dup_cnf)["errors"])
        for bad_cnf in ("BOOT2 = cdrom0:\\SLUS_200.62;1\x0b../../evil\n", "BOOT2 = cdrom0:\\SLUS_200.62;1\x1f\n", "BOOT2 = \x1fcdrom0:\\SLUS_200.62;1\n"):
            self.assertIn("cwe22_control_char", gov.parse_ps2_system_cnf(bad_cnf)["errors"], repr(bad_cnf))

    def test_validate_mips_elf32_header(self) -> None:
        ehdr = bytearray(52 + 32 + 16)
        ehdr[0:4] = b"\x7fELF"
        ehdr[4] = 1  # ELF32
        ehdr[5] = 1  # LE
        struct.pack_into("<HHIIIIIHHH", ehdr, 16, 0xFF80, 8, 1, 0x1000, 52, 0, 0, 52, 32, 1)
        struct.pack_into("<IIIIII", ehdr, 52, 1, 84, 0x1000, 0x1000, 16, 32)
        res = gov.validate_mips_elf32_header(bytes(ehdr))
        self.assertTrue(res["ok"])
        self.assertTrue(res["is_irx"])
        self.assertEqual(res["pt_load_count"], 1)

        bad_seg = bytearray(ehdr)
        struct.pack_into("<IIIIII", bad_seg, 52, 1, 84, 0x1000, 0x1000, 64, 32)
        res_bad = gov.validate_mips_elf32_header(bytes(bad_seg))
        self.assertFalse(res_bad["ok"])
        self.assertIn("pt_load_0_offset_overflow", res_bad["errors"])
        self.assertIn("pt_load_0_memsz_lt_filesz", res_bad["errors"])

    def test_spdx_and_full_sample_asset_firewall(self) -> None:
        deep_payload = b"A" * (300 * 1024) + b"TIM2"
        res_deep = gov.evaluate_spdx_and_asset_firewall(
            "MIT", "clean_room", [{"name": "notes.bin.txt", "content": deep_payload}]
        )
        self.assertFalse(res_deep["allowed"])
        self.assertGreater(res_deep["bytes_scanned"], 300 * 1024)
        self.assertIn("blocked_magic:TIM2:notes.bin.txt", res_deep["reasons"])

        res_gpl_bad = gov.evaluate_spdx_and_asset_firewall("GPL-3.0", "in_process", [])
        self.assertFalse(res_gpl_bad["allowed"])

        res_dual_bad = gov.evaluate_spdx_and_asset_firewall("MIT AND GPL-3.0", "in_process", [])
        self.assertFalse(res_dual_bad["allowed"])

        res_lref_bad = gov.evaluate_spdx_and_asset_firewall("MIT OR LicenseRef-Custom", "clean_room", [])
        self.assertFalse(res_lref_bad["allowed"])

        res_gpl_ok = gov.evaluate_spdx_and_asset_firewall("AGPL-3.0", "external_process_or_stream", [])
        self.assertTrue(res_gpl_ok["allowed"])

    def test_triage_logs_and_override(self) -> None:
        logs = [
            "pad input poll ok",
            "undefined reference to foo",
            "fatal: unrecoverable trap",
        ]
        bad_cpp = '#include "Runtime.h"\nRuntime::OverrideFunction(0x1);'
        res_bad = gov.triage_recomp_logs_and_override(logs, bad_cpp, strikes=3, canary_epoch="BAD")
        self.assertEqual(res_bad["action"], "ESCALATE_ARCHITECT")
        self.assertFalse(res_bad["canary_ok"])
        self.assertEqual(res_bad["top_issue"]["tier"], "fatal")
        self.assertIn("hallucinated_runtime_header", res_bad["override_errors"])
        self.assertIn("hallucinated_override_function", res_bad["override_errors"])
        self.assertIn("missing_ps2_register_game_override", res_bad["override_errors"])
        self.assertIn("missing_whole_archive_link_flag", res_bad["override_errors"])

        good_cpp = "// link with --whole-archive\nPS2_REGISTER_GAME_OVERRIDE(demo_override);\n"
        res_good = gov.triage_recomp_logs_and_override(logs, good_cpp, strikes=1, canary_epoch="CE-EPOCH-2027-01")
        self.assertTrue(res_good["ok"])
        self.assertEqual(res_good["action"], "CONTINUE")

        with self.assertRaises(ValueError):
            gov.triage_recomp_logs_and_override(logs, good_cpp, strikes=True, canary_epoch="CE-EPOCH-2027-01")  # type: ignore[arg-type]
        self.assertFalse(gov.evaluate_spdx_and_asset_firewall("MIT", "clean_room", [{"name": "game.iso ", "content": b"ok"}])["allowed"])
        self.assertFalse(gov.evaluate_spdx_and_asset_firewall("MIT", "clean_room", [{"name": "ok.txt", "content": 123}])["allowed"])
        ctrl_ov = gov.triage_recomp_logs_and_override(logs, '#include "Run\x07time.h"\n// --whole-archive\nPS2_REGISTER_GAME_OVERRIDE(x);', strikes=0, canary_epoch="CE-EPOCH-2027-01")
        self.assertFalse(ctrl_ov["ok"])
        self.assertIn("hallucinated_runtime_header", ctrl_ov["override_errors"])


if __name__ == "__main__":
    unittest.main()
