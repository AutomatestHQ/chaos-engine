from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "harness"))
sys.path.insert(0, str(REPO / "addons" / "design-qc" / "scripts"))
sys.path.insert(0, str(REPO / "installer"))

import caliber_v21_qc  # noqa: E402
from hooks import delegation_gate  # noqa: E402
from runtime import spawn_gate, upgrade_manifest  # noqa: E402
import bootstrap  # noqa: E402


class TestPdca3Slice3(unittest.TestCase):
    def test_1499_svg_xmlns_w3c_allowlist_and_evil_namespace_rejection(self) -> None:
        # assert-justified: synthetic HTML/SVG fixture validating W3C SVG xmlns allowlist (#1499)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            good_html = root / "index.html"
            good_html.write_text(
                '<!doctype html><html lang="en"><body>'
                '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                'width="32" height="32" viewBox="0 0 32 32"><rect width="32" height="32" fill="#0F172A"/></svg>'
                "</body></html>",
                encoding="utf-8",
            )
            good_svg = root / "icon.svg"
            good_svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                'width="24" height="24" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8" fill="#0284C7"/></svg>',
                encoding="utf-8",
            )
            bad_html = root / "evil.html"
            bad_html.write_text(
                '<!doctype html><html lang="en"><body>'
                '<svg xmlns="http://evil.example/ns" width="32" height="32" viewBox="0 0 32 32">'
                '<rect width="32" height="32" fill="#0F172A"/></svg>'
                "</body></html>",
                encoding="utf-8",
            )
            bad_href = root / "evil_href.html"
            bad_href.write_text(
                '<!doctype html><html lang="en"><body>'
                '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">'
                '<a href="http://evil.example/x"><rect width="32" height="32"/></a></svg>'
                "</body></html>",
                encoding="utf-8",
            )
            good_hits = caliber_v21_qc.audit_caliber_v21(good_html)["hits"]
            self.assertEqual([f for f in good_hits if f["rule"] == "svg-unsafe-content"], [])
            svg_hits = caliber_v21_qc.audit_caliber_v21(good_svg)["hits"]
            self.assertEqual([f for f in svg_hits if f["rule"] == "svg-unsafe-content"], [])
            bad_hits = caliber_v21_qc.audit_caliber_v21(bad_html)["hits"]
            self.assertTrue(any(f["rule"] == "svg-unsafe-content" for f in bad_hits))
            href_hits = caliber_v21_qc.audit_caliber_v21(bad_href)["hits"]
            self.assertTrue(any(f["rule"] == "svg-unsafe-content" for f in href_hits))

    def test_1500_readonly_boundary_scratch_exemption_and_help_epilog(self) -> None:
        self.assertIsNone(
            delegation_gate.classify(
                "define_subagent",
                {"Name": "readonly-auditor", "EnableWriteTools": False, "Description": "Write audit report for patch"},
                (),
            )
        )
        self.assertEqual(
            delegation_gate.classify(
                "invoke_subagent",
                {"TypeName": "adversarial-reviewer", "Role": "Adversarial Reviewer", "EnableWriteTools": False, "Prompt": "Run adversarial review on PR"},
                (),
            ),
            "review",
        )
        self.assertEqual(
            delegation_gate.classify(
                "define_subagent",
                {"Name": "writer-subagent", "EnableWriteTools": True, "Description": "Implement code edit"},
                (),
            ),
            "host-writer",
        )
        with tempfile.TemporaryDirectory() as td:
            home_dir = Path(td)
            scratch = home_dir / ".gemini" / "antigravity-cli" / "brain" / "sess-1" / "scratch" / "brief.md"
            self.assertTrue(delegation_gate._is_agent_scratch_path(str(scratch)))
            self.assertIsNone(delegation_gate._product_edit_path(str(scratch), REPO))
            repo_file = REPO / "harness" / "runtime" / "spawn_gate.py"
            self.assertFalse(delegation_gate._is_agent_scratch_path(str(repo_file)))
            self.assertEqual(delegation_gate._product_edit_path(str(repo_file), REPO), repo_file.resolve().as_posix())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            with self.assertRaises(SystemExit) as cm:
                delegation_gate.main(["record", "--help"])
        self.assertEqual(cm.exception.code, 0)
        help_text = " ".join(buf.getvalue().split())
        self.assertIn("--rung paid", help_text)
        self.assertIn("--free unreachable-declined", help_text)
        self.assertNotIn("--rule ", help_text)

    def test_1501_spawn_gate_for_cloud_and_advisory_exit_zero(self) -> None:
        load_only_sensors = {
            "cpu_c": 62.0,
            "gpu_c": 58.0,
            "loadavg_1m": 8.2,
            "mem_avail_gib": 20.0,
            "disk_free_gib": 80.0,
            "platform_profile": "balanced",
            "custom_fan_curve": True,
            "fan_rpm": 2600,
        }
        hot_sensors = dict(load_only_sensors, cpu_c=86.0, gpu_c=82.0, loadavg_1m=2.0)
        with mock.patch.object(spawn_gate, "probe_sensors", return_value=load_only_sensors):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(spawn_gate.main(["--for", "local"]), 2)
                self.assertEqual(spawn_gate.main(["--for", "local", "--advisory-exit-zero"]), 0)
                self.assertEqual(spawn_gate.main(["--for", "cloud"]), 0)
                self.assertEqual(spawn_gate.main(["--for", "invalid"]), 2)
        with mock.patch.object(spawn_gate, "probe_sensors", return_value=hot_sensors):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(spawn_gate.main(["--for", "cloud"]), 2)
                self.assertEqual(spawn_gate.main(["--for", "local", "--advisory-exit-zero"]), 2)

    def test_1510_release_meta_version_precedence_and_no_false_downgrade(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "RELEASE_META.json").write_text(
                json.dumps({"version": "2.20261231.11", "ref": "v2.20261231.11"}),
                encoding="utf-8",
            )
            (root / "VERSION").write_text("2.20261231.4\n", encoding="utf-8")
            self.assertEqual(upgrade_manifest._detect_installed_version(root), "2.20261231.11")
            ver, is_fallback = bootstrap.product_version_info(root)
            self.assertEqual(ver, "2.20261231.11")
            self.assertFalse(is_fallback)
            rep = bootstrap.InstallReporter(stream=io.StringIO())
            rep.note_version_transition("2.20261231.10", "2.20261231.4", new_is_fallback=True)
            self.assertIn("embedded fallback", rep.version_transition)
            self.assertNotIn("Downgrade", rep.version_transition)
            rep.note_version_transition("2.20261231.10", "2.20261231.11", new_is_fallback=False)
            self.assertEqual(rep.version_transition, "Upgrade 2.20261231.10 -> 2.20261231.11")


if __name__ == "__main__":
    unittest.main()
