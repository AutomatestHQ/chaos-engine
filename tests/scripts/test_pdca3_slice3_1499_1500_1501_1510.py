from __future__ import annotations
import contextlib, io, json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
REPO = Path(__file__).resolve().parents[2]
for p in (REPO / "harness", REPO / "addons" / "design-qc" / "scripts", REPO / "installer"):
 sys.path.insert(0, str(p))
import caliber_v21_qc  # noqa: E402
from hooks import delegation_gate  # noqa: E402
from runtime import spawn_gate, upgrade_manifest  # noqa: E402
import bootstrap  # noqa: E402
def _wrap_html(body: str) -> str:
 return '<!doctype html><html lang="en"><body>' + body + "</body></html>"
class TestPdca3Slice3(unittest.TestCase):
 def test_1499_svg_xmlns_w3c_allowlist_and_bypass_rejections(self) -> None:
  # assert-justified: synthetic HTML/SVG fixtures validating W3C SVG xmlns allowlist and duplicate/standalone bypass rejections (#1499)
  with tempfile.TemporaryDirectory() as td:
   root = Path(td)
   good_html = root / "index.html"
   good_html.write_text(_wrap_html('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="32" height="32" viewBox="0 0 32 32"><rect width="32" height="32" fill="#0F172A"/></svg>'), encoding="utf-8")
   good_svg = root / "icon.svg"
   good_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="24" height="24" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8" fill="#005596"/></svg>', encoding="utf-8")
   bad_cases = {
    "evil.html": _wrap_html('<svg xmlns="http://evil.example/ns" width="32" height="32" viewBox="0 0 32 32"><rect width="32" height="32"/></svg>'),
    "proto_rel.html": _wrap_html('<svg xmlns="//evil.example/ns" width="32" height="32" viewBox="0 0 32 32"><rect width="32" height="32"/></svg>'),
    "urn.html": _wrap_html('<svg xmlns="urn:evil" width="32" height="32" viewBox="0 0 32 32"><rect width="32" height="32"/></svg>'),
    "evil_pfx.html": _wrap_html('<svg xmlns:foo="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32"><rect width="32" height="32"/></svg>'),
    "dup.html": _wrap_html('<svg xmlns="http://evil.example/ns" xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32"><rect width="32" height="32"/></svg>'),
    "pad.html": _wrap_html('<svg xmlns=" http://www.w3.org/2000/svg " width="32" height="32" viewBox="0 0 32 32"><rect width="32" height="32"/></svg>'),
    "evil_href.html": _wrap_html('<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32"><a xlink:href="http://evil.example/x"><rect width="32" height="32"/></a></svg>'),
    "evil_standalone.svg": '<svg xmlns="http://evil.example/ns" width="24" height="24" viewBox="0 0 24 24"><rect width="24" height="24"/></svg>',
    "evil_xlink.svg": '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://evil.example/xlink" width="24" height="24" viewBox="0 0 24 24"><rect width="24" height="24"/></svg>',
   }
   self.assertEqual([f for f in caliber_v21_qc.audit_caliber_v21(good_html)["hits"] if f["rule"] == "svg-unsafe-content"], [])
   self.assertEqual([f for f in caliber_v21_qc.audit_caliber_v21(good_svg)["hits"] if f["rule"] == "svg-unsafe-content"], [])
   for fname, content in bad_cases.items():
    fp = root / fname
    fp.write_text(content, encoding="utf-8")
    hits = caliber_v21_qc.audit_caliber_v21(fp)["hits"]
    self.assertTrue(any(f["rule"] == "svg-unsafe-content" for f in hits), f"expected svg-unsafe-content for {fname}: {hits}")
 def test_1500_readonly_boundary_scratch_exemption_and_help_epilog(self) -> None:
  self.assertIsNone(delegation_gate.classify("define_subagent", {"Name": "readonly-auditor", "EnableWriteTools": False, "Description": "Write audit report for patch"}, ()))
  self.assertEqual(delegation_gate.classify("invoke_subagent", {"TypeName": "adversarial-reviewer", "Role": "Adversarial Reviewer", "EnableWriteTools": False, "Prompt": "Run adversarial review on PR"}, ()), "review")
  self.assertEqual(delegation_gate.classify("define_subagent", {"Name": "writer-subagent", "EnableWriteTools": True, "Description": "Implement code edit"}, ()), "host-writer")
  self.assertEqual(delegation_gate.classify("define_subagent", {"Name": "conflict", "EnableWriteTools": True, "readOnly": True, "Description": "Edit code"}, ()), "host-writer")
  self.assertEqual(delegation_gate.classify("define_subagent", {"Name": "conflict2", "EnableWriteTools": True, "mode": "read-only", "Description": "Edit code"}, ()), "host-writer")
  self.assertEqual(delegation_gate.classify("define_subagent", {"Name": "conflict3", "mode": "read-only", "sandbox_mode": "workspace-write", "Description": "Edit code"}, ()), "host-writer")
  self.assertEqual(delegation_gate.classify("invoke_subagent", {"subagent_type": "worker", "readOnly": True, "Prompt": "Implement fix in file.py"}, ()), "host-writer")
  with tempfile.TemporaryDirectory() as td:
   home_dir = Path(td)
   scratch = home_dir / ".gemini" / "antigravity-cli" / "brain" / "sess-1" / "scratch" / "brief.md"
   scratch.parent.mkdir(parents=True)
   scratch.write_text("brief\n", encoding="utf-8")
   bashrc = home_dir / ".bashrc"
   bashrc.write_text("# rc\n", encoding="utf-8")
   esc_link = scratch.parent / "escape.md"
   esc_link.symlink_to(bashrc)
   with tempfile.TemporaryDirectory() as other_td:
    spoof = Path(other_td) / ".claude" / "scratch" / "evil.py"
    spoof.parent.mkdir(parents=True)
    spoof.write_text("x\n", encoding="utf-8")
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_USER_HOME": str(home_dir)}, clear=False):
     self.assertTrue(delegation_gate._is_agent_scratch_path(str(scratch)))
     self.assertIsNone(delegation_gate._product_edit_path(str(scratch), REPO))
     self.assertFalse(delegation_gate._is_agent_scratch_path(str(esc_link)))
     self.assertFalse(delegation_gate._is_agent_scratch_path(str(spoof)))
     self.assertFalse(delegation_gate._is_agent_scratch_path(str(REPO / "harness" / "runtime" / "spawn_gate.py")))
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
  load_only = {"cpu_c": 62.0, "gpu_c": 58.0, "loadavg_1m": 8.2, "mem_avail_gib": 20.0, "disk_free_gib": 80.0, "platform_profile": "balanced", "custom_fan_curve": True, "fan_rpm": 2600}
  hot = dict(load_only, cpu_c=86.0, gpu_c=82.0, loadavg_1m=2.0)
  unreadable = dict(load_only, cpu_c=None)
  with mock.patch.object(spawn_gate, "probe_sensors", return_value=load_only):
   with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    self.assertEqual(spawn_gate.main(["--for", "local"]), 2)
    self.assertEqual(spawn_gate.main(["--for=local", "--advisory-exit-zero"]), 0)
    self.assertEqual(spawn_gate.main(["--for=cloud"]), 0)
    self.assertEqual(spawn_gate.main(["--for", "invalid"]), 2)
  for bad_sensors in (hot, unreadable):
   with mock.patch.object(spawn_gate, "probe_sensors", return_value=bad_sensors):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
     self.assertEqual(spawn_gate.main(["--for", "cloud"]), 2)
     self.assertEqual(spawn_gate.main(["--for", "local", "--advisory-exit-zero"]), 2)
 def test_1510_release_meta_commit_binding_and_no_false_downgrade(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   root = Path(td)
   sha_a, sha_b = "a" * 40, "b" * 40
   (root / "RELEASE_META.json").write_text(json.dumps({"version": "2.20261231.11", "commit": sha_a}), encoding="utf-8")
   (root / "user-receipt.json").write_text(json.dumps({"commit": sha_a}), encoding="utf-8")
   (root / "VERSION").write_text("2.20261231.4\n", encoding="utf-8")
   self.assertEqual(upgrade_manifest._detect_installed_version(root), "2.20261231.11")
   ver, is_fallback = bootstrap.product_version_info(root)
   self.assertEqual(ver, "2.20261231.11")
   self.assertFalse(is_fallback)
   (root / "user-receipt.json").write_text(json.dumps({"commit": sha_b}), encoding="utf-8")
   self.assertEqual(upgrade_manifest._detect_installed_version(root), "2.20261231.4")
   self.assertEqual(bootstrap._release_meta_stamp(root), "")
   old_payload = root / "payload" / sha_b
   old_payload.mkdir(parents=True)
   (root / "user-receipt.json").write_text(json.dumps({"commit": sha_a}), encoding="utf-8")
   self.assertEqual(bootstrap._release_meta_stamp(old_payload), "")
   self.assertEqual(upgrade_manifest._detect_installed_version(old_payload), "")
   # Invalid CalVer date and project-overlay manifest.json commit mismatch fail closed
   self.assertFalse(upgrade_manifest._valid_calver_str("2.20261399.0"))
   self.assertFalse(upgrade_manifest._valid_calver_str("1.2.3"))
   ov = root / "overlay"
   ov.mkdir()
   (ov / "RELEASE_META.json").write_text(json.dumps({"version": "2.20261231.11", "commit": sha_a}), encoding="utf-8")
   (ov / "manifest.json").write_text(json.dumps({"source": {"commit": sha_b, "version": "2.20261231.12"}}), encoding="utf-8")
   self.assertEqual(upgrade_manifest._detect_installed_version(ov), "2.20261231.12")
   self.assertEqual(bootstrap._release_meta_stamp(ov), "")
   rep = bootstrap.InstallReporter(stream=io.StringIO())
   rep.note_version_transition("2.20261231.10", "2.20261231.4", new_is_fallback=True)
   self.assertEqual(rep.version_transition, "Update 2.20261231.10 -> 2.20261231.4 (embedded fallback, may lag)")
   rep.note_version_transition("2.20261231.10", "2.20261231.11", new_is_fallback=False)
   self.assertEqual(rep.version_transition, "Upgrade 2.20261231.10 -> 2.20261231.11")
if __name__ == "__main__":
 unittest.main()
