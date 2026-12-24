import importlib.util
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "harness") not in sys.path:
    sys.path.insert(0, str(ROOT / "harness"))

from runtime import headless_review, review_packet, supply_chain


def _load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    prev = sys.modules.get(name)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        if prev is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = prev
        raise
    return mod


VERIFY = _load_mod("ce_test_sec_verify", ROOT / "harness/skills/security-audit/verify.py")
POSTURE = _load_mod("ce_test_e2e_posture", ROOT / "addons/secure-by-design/scripts/verify_e2e_security_posture.py")


class SecurityAuditCouncilTests(unittest.TestCase):
    def test_legacy_classify_and_scan_posture_preserved(self) -> None:
        self.assertEqual(VERIFY.classify(False, False, True), "stop")
        self.assertEqual(VERIFY.classify(True, True, True), "unconfirmed")
        self.assertEqual(VERIFY.classify(True, False, False), "unconfirmed")
        self.assertEqual(VERIFY.classify(True, False, True), "confirmed")
        self.assertEqual(VERIFY.scan_posture(True, True, True), "authorized")
        self.assertEqual(VERIFY.scan_posture(True, False, False), "design-only")

    def test_cwe_floors_and_fingerprint(self) -> None:
        self.assertEqual(VERIFY.apply_cwe_floor("CWE-78", "low"), "critical")
        self.assertEqual(VERIFY.apply_cwe_floor("CWE-078", "low"), "critical")
        self.assertEqual(POSTURE._FallbackVerify.apply_cwe_floor("CWE-078", "low"), "critical")
        self.assertEqual(VERIFY.apply_cwe_floor("cwe-89", "medium"), "high")
        self.assertEqual(VERIFY.apply_cwe_floor("CWE-9999", "medium"), "medium")
        fp1 = VERIFY.finding_fingerprint("app/auth.py", "cwe-78", "os.system(  x )")
        fp2 = VERIFY.finding_fingerprint("app/auth.py", "CWE-78", "os.system( x )")
        self.assertEqual(len(fp1), 12)
        self.assertEqual(fp1, fp2)

    def test_dual_oracle_catches_tautology(self) -> None:
        self.assertEqual(
            VERIFY.verify_dual_oracle(trigger_passed=True, trigger_marker_seen=True, control_passed=False, control_marker_seen=False),
            "confirmed",
        )
        self.assertEqual(
            VERIFY.verify_dual_oracle(trigger_passed=True, trigger_marker_seen=True, control_passed=True, control_marker_seen=False),
            "tautology",
        )
        self.assertEqual(
            VERIFY.verify_dual_oracle(trigger_passed=True, trigger_marker_seen=True, control_passed=False, control_marker_seen=True),
            "tautology",
        )
        self.assertEqual(
            VERIFY.verify_dual_oracle(trigger_passed=True, trigger_marker_seen=False, control_passed=False, control_marker_seen=False),
            "unconfirmed",
        )

    def test_judge_council_unanimity_independence_and_floor(self) -> None:
        base = dict(
            repo_owned=True,
            snapshot_sha="abc1234",
            evidence_in_snapshot=True,
            finder_id="agent-a",
            advocate_verdict="validated",
            advocate_severity="medium",
            skeptic_id="agent-b",
            skeptic_verdict="validated",
            skeptic_severity="medium",
            judge_severity="medium",
            cwe="CWE-78",
        )
        res = VERIFY.judge_council(**base)
        self.assertEqual(res, {"status": "confirmed", "severity": "critical"})
        self.assertEqual(VERIFY.judge_council(**{**base, "repo_owned": False})["status"], "stop")
        self.assertEqual(VERIFY.judge_council(**{**base, "skeptic_id": "agent-a"})["status"], "unconfirmed")
        self.assertEqual(VERIFY.judge_council(**{**base, "skeptic_id": "AGENT-A"})["status"], "unconfirmed")
        self.assertEqual(POSTURE._FallbackVerify.judge_council(**base), {"status": "confirmed", "severity": "critical"})
        self.assertEqual(POSTURE._FallbackVerify.judge_council(**{**base, "skeptic_id": "AGENT-A"})["status"], "unconfirmed")
        self.assertEqual(VERIFY.judge_council(**{**base, "skeptic_severity": "high"})["status"], "unconfirmed")
        self.assertEqual(VERIFY.judge_council(**{**base, "evidence_in_snapshot": False})["status"], "unconfirmed")

    def test_toctou_safe_read_and_priority_batching(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ok_file = root / "guard.py"
            ok_file.write_text("def ok():\n    return 1\n", encoding="utf-8")
            self.assertIn("return 1", review_packet.read_snapshot_file_toctou_safe(ok_file))
            env_file = root / ".env"
            env_file.write_text("SECRET=1\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                review_packet.read_snapshot_file_toctou_safe(env_file)
            link = root / "link.py"
            link.symlink_to(ok_file)
            with self.assertRaises(ValueError):
                review_packet.read_snapshot_file_toctou_safe(link)
            bin_file = root / "bin.dat"
            bin_file.write_bytes(b"\x00\x01\x02\x03\x04\x05" * 10)
            with self.assertRaises(ValueError):
                review_packet.read_snapshot_file_toctou_safe(bin_file)

        self.assertEqual(review_packet.classify_audit_priority_tier("pyproject.toml"), 0)
        self.assertEqual(review_packet.classify_audit_priority_tier("harness/hooks/guard.py"), 1)
        self.assertEqual(review_packet.classify_audit_priority_tier("harness/runtime/foo.py"), 2)
        self.assertEqual(review_packet.classify_audit_priority_tier("tests/test_x.py"), 3)
        segs = [
            {"rel_path": "tests/t.py", "start_line": 1, "content": "x" * 10},
            {"rel_path": "pyproject.toml", "start_line": 1, "content": "y" * 10},
            {"rel_path": "harness/hooks/g.py", "start_line": 1, "content": "z" * 10},
        ]
        batches = review_packet.pack_audit_batches(segs, max_chars=25, max_segments=2)
        self.assertEqual(len(batches), 2)
        self.assertEqual([s["rel_path"] for s in batches[0]], ["pyproject.toml", "harness/hooks/g.py"])

    def test_hermetic_subreviewer_and_supply_chain_helpers(self) -> None:
        self.assertEqual(
            headless_review.hermetic_subreviewer_cli_args("claude"),
            ["--setting-sources", "", "--tools", "", "--strict-mcp-config"],
        )
        self.assertEqual(
            headless_review.hermetic_subreviewer_cli_args("codex"),
            ["--ephemeral", "--sandbox", "read-only"],
        )
        gaps = supply_chain.verify_installer_updater_signature_parity(True, False, True, True, image_digests={})
        self.assertIn("installer_missing_signature_parity_with_updater", gaps)
        self.assertIn("empty_image_digests_map", gaps)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good_tar = root / "ok.tar.gz"
            with tarfile.open(good_tar, "w:gz") as tf:
                info = tarfile.TarInfo("pkg/tool.py")
                data = b"print('ok')\n"
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
            out = supply_chain.safe_extract_named_tar_members(good_tar, {"tool.py"}, root / "out")
            self.assertIn("tool.py", out)
            self.assertEqual(out["tool.py"].read_bytes(), data)

            bad_tar = root / "bad.tar.gz"
            with tarfile.open(bad_tar, "w:gz") as tf:
                info = tarfile.TarInfo("../evil.py")
                info.size = 1
                tf.addfile(info, io.BytesIO(b"x"))
            with self.assertRaises(ValueError):
                supply_chain.safe_extract_named_tar_members(bad_tar, {"evil.py"}, root / "out2")

            dup_tar = root / "dup.tar.gz"
            with tarfile.open(dup_tar, "w:gz") as tf:
                for p in ("a/tool.py", "b/tool.py"):
                    info = tarfile.TarInfo(p)
                    info.size = 1
                    tf.addfile(info, io.BytesIO(b"x"))
            with self.assertRaises(ValueError):
                supply_chain.safe_extract_named_tar_members(dup_tar, {"tool.py"}, root / "out3")

    def test_posture_sarif_emits_cwe_floor_and_dual_oracle(self) -> None:
        report = {
            "findings": [{
                "rule_id": "CE-TEST-1",
                "severity": "medium",
                "cwe": "CWE-78",
                "location": "app.py:1",
                "message": "Shell injection",
                "classification": "confirmed",
                "dual_oracle": {
                    "trigger_passed": True,
                    "trigger_marker_seen": True,
                    "control_passed": False,
                    "control_marker_seen": False,
                },
            }]
        }
        sarif = json.loads(POSTURE.format_sarif(report))
        self.assertEqual(sarif["version"], "2.1.0")
        props = sarif["runs"][0]["results"][0]["properties"]
        self.assertEqual(props["cweSeverityFloor"], "critical")
        self.assertEqual(props["dualOracleStatus"], "confirmed")


if __name__ == "__main__":
    unittest.main()
