"""Regression tests for Wave-1 B2: CAL-FONT (#1315), RSI (#1319), relayed-delete hint (#1308)."""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT / "scripts" / "ci"))

import check_caliber_brand  # noqa: E402
from hooks import delegation_gate as dg  # noqa: E402
from hooks import guard as ce_guard  # noqa: E402
from rules import operation_boundary as ob  # noqa: E402
from rules.operation_boundary_pkg import policy as ob_policy  # noqa: E402


class TestWave1B2(unittest.TestCase):
    def test_caliber_brand_and_pending_upstream_bold_omitted(self) -> None:
        self.assertEqual([], check_caliber_brand.audit_caliber_brand(ROOT))
        fm = json.loads((ROOT / "docs/brand/fonts/caliber-duo-font-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(fm["fontSuiteId"], "caliber-duo-v1")
        self.assertFalse((ROOT / "docs/brand/fonts/CaliberDisplay-Bold.woff2").exists())
        self.assertTrue((ROOT / "docs/brand/fonts/CaliberDisplay-SemiBold.woff2").is_file())
        self.assertTrue((ROOT / "docs/brand/fonts/CaliberText-Medium.woff2").is_file())
        self.assertTrue((ROOT / "docs/brand/fonts/CaliberText-Regular.woff2").is_file())

    def test_caliber_brand_rejects_traversal_symlink_bad_woff2_and_malformed_svg(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            copy_root = Path(td) / "repo"
            shutil.copytree(ROOT / "docs/brand", copy_root / "docs/brand")
            fonts = copy_root / "docs/brand/fonts"
            fm_path = fonts / "caliber-duo-font-manifest.json"
            base_fm = json.loads(fm_path.read_text(encoding="utf-8"))
            def _set_sb(doc: dict, fname: str, size: int | None = None, sha: str | None = None) -> None:
                entry = next(f for f in doc["fonts"] if "SemiBold" in str((f.get("woff2") or {}).get("file", "")))
                entry["woff2"]["file"] = fname
                if size is not None: entry["woff2"]["bytes"] = size
                if sha is not None: entry["woff2"]["sha256"] = sha
            # 1. Path traversal, absolute, and backslash paths
            for bad_path in ("../escape.woff2", "/etc/passwd", "sub\\font.woff2"):
                bad = json.loads(json.dumps(base_fm))
                _set_sb(bad, bad_path)
                fm_path.write_text(json.dumps(bad), encoding="utf-8")
                self.assertTrue(any("invalid font path" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)), msg=bad_path)
            # 2. Symlink replacing valid font & symlinked subdir escape
            fm_path.write_text(json.dumps(base_fm), encoding="utf-8")
            sb = fonts / "CaliberDisplay-SemiBold.woff2"
            real_sb = sb.read_bytes()
            sb.unlink()
            sb.symlink_to(fonts / "CaliberText-Regular.woff2")
            self.assertTrue(any("symlink font asset" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            sb.unlink()
            sb.write_bytes(real_sb)
            ext_dir = Path(td) / "ext"
            ext_dir.mkdir()
            (ext_dir / "x.woff2").write_bytes(real_sb)
            (fonts / "sub").symlink_to(ext_dir)
            bad_sub = json.loads(json.dumps(base_fm))
            _set_sb(bad_sub, "sub/x.woff2")
            fm_path.write_text(json.dumps(bad_sub), encoding="utf-8")
            self.assertTrue(any("symlink font asset" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            (fonts / "sub").unlink()
            # 3. Broken symlink at pending Bold font + ./ normalization
            fm_path.write_text(json.dumps(base_fm), encoding="utf-8")
            bold = fonts / "CaliberDisplay-Bold.woff2"
            bold.symlink_to(fonts / "does-not-exist.woff2")
            self.assertTrue(any("symlink font asset" in f or "pendingUpstream" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            bold.unlink()
            dot_bold = json.loads(json.dumps(base_fm))
            dot_bold["pendingUpstream"]["corruptWoff2"][0]["file"] = " ./CaliberDisplay-Bold.woff2 "
            dot_bold["fonts"][0]["woff2"]["file"] = "./CaliberDisplay-Bold.woff2"
            bold.write_bytes(b"corrupt")
            fm_path.write_text(json.dumps(dot_bold), encoding="utf-8")
            self.assertTrue(any("pendingUpstream" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            bold.unlink()
            # 4. Invalid WOFF2 payloads: len < 12, len == 44, bad magic, hdr_len != len(raw)
            for payload in (b"wOF2", b"wOF2" + b"\x00" * 40, b"NOPE" + b"\x00" * 44, b"wOF2\x00\x00\x00\x00\x00\x00\x00\x10" + b"\x00" * 36):
                bad_w = json.loads(json.dumps(base_fm))
                _set_sb(bad_w, "CaliberDisplay-SemiBold.woff2", len(payload), hashlib.sha256(payload).hexdigest())
                sb.write_bytes(payload)
                fm_path.write_text(json.dumps(bad_w), encoding="utf-8")
                self.assertTrue(any("invalid woff2 magic" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)), msg=str(len(payload)))
            sb.write_bytes(real_sb)
            fm_path.write_text(json.dumps(base_fm), encoding="utf-8")
            # 5. Malformed and non-UTF-8 SVG handled without crashing
            svg_p = copy_root / "docs/brand/chaos-engine-lockup-light.svg"
            svg_p.write_text("<svg broken", encoding="utf-8")
            self.assertTrue(any("malformed SVG" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            svg_p.write_bytes(b"\xff\xfe<svg/>")
            self.assertTrue(any("malformed SVG" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))

    def test_delivery_brief_meta_mention_vs_worker_adversarial_review(self) -> None:
        # Strict artifact-prep phrasing WITHOUT verdict demand -> NOT 'review'
        lead = {
            "subagent_type": "implementer",
            "description": "Delivery Lead PR B1",
            "prompt": "Prepare packet for 2x sequential adversarial review. review-subject: ws-b1.",
        }
        self.assertNotEqual(dg.classify("Agent", lead, ()), "review")
        # All 6 R2 PoCs + worker/mixed briefs MUST classify as 'review'
        for brief in (
            {"subagent_type": "worker", "prompt": "Perform an adversarial review of PR #1343 and return VERDICT."},
            {"subagent_type": "micro-worker", "prompt": "Run adversarial review on diff and report findings."},
            {"subagent_type": "general", "prompt": "Role: Worker\nDo an adversarial review of PR #1343."},
            {"subagent_type": "worker", "prompt": "Prepare packet for adversarial review; also run adversarial review now and emit VERDICT."},
            {"subagent_type": "general", "prompt": "Provide an adversarial review of this PR."},
            {"subagent_type": "general", "prompt": "Send an adversarial review of this PR."},
            {"subagent_type": "general", "prompt": "Include an adversarial review of this PR."},
            {"subagent_type": "general", "prompt": "Attach an adversarial review of this PR."},
            {"subagent_type": "general", "prompt": "Run adversarial review once done."},
            {"subagent_type": "general", "prompt": "Analyze diff for adversarial review."},
            {"subagent_type": "general", "prompt": "Prepare the checklist\nDo an adversarial review of PR #1343."},
            {"subagent_type": "general", "prompt": "Prepare: adversarial review of PR #1343."},
            {"subagent_type": "general", "readonly": True, "prompt": "Provide an adversarial review of PR #1343."},
        ):
            self.assertEqual(dg.classify("Agent", brief, ()), "review", msg=str(brief))

    def test_relayed_delete_hint_reexported_and_wired_in_guard(self) -> None:
        self.assertTrue(callable(ob.relayed_delete_hint))
        cmd_sub = 'python3 harness/tool.py delete-check --code ABCDEF --command "rm -rf -- $(cat list.txt)"'
        self.assertEqual(ob.relayed_delete_hint(cmd_sub), ob_policy.relayed_delete_hint(cmd_sub))
        self.assertEqual(ob_policy.relayed_delete_block(cmd_sub), "relayed-delete-code")
        self.assertIn("substitution", ob.relayed_delete_hint(cmd_sub))
        cmd_wrap = 'if true; then python3 harness/tool.py delete-check --code ABCDEF --command "rm -f a"; fi'
        self.assertEqual(ob_policy.relayed_delete_block(cmd_wrap), "relayed-delete-code")
        self.assertIn("lead its statement", ob.relayed_delete_hint(cmd_wrap))
        cmd_combo = 'python3 harness/tool.py delete-check --code ABCDEF --command "rm -f a"; python3 harness/tool.py cleanup --delete-code ABCDEF'
        self.assertEqual(ob_policy.relayed_delete_block(cmd_combo), "relayed-delete-code")
        self.assertIn("only `tool.py delete-check", ob.relayed_delete_hint(cmd_combo))
        cmd_note = 'python3 harness/tool.py cleanup --delete-code ABCDEF --note delete-check'
        self.assertEqual(ob_policy.relayed_delete_block(cmd_note), "relayed-delete-code")
        self.assertIn("only `tool.py delete-check", ob.relayed_delete_hint(cmd_note))
        cmd_env = 'env FOO=1 python3 harness/tool.py delete-check --code ABCDEF --command "rm -f a"'
        self.assertEqual(ob_policy.relayed_delete_block(cmd_env), "relayed-delete-code")
        self.assertIn("wrapper prefix", ob.relayed_delete_hint(cmd_env))
        cmd_var = 'FOO=1 python3 harness/tool.py delete-check --code ABCDEF --command "rm -f a"'
        self.assertIsNone(ob_policy.relayed_delete_block(cmd_var))
        reason = ce_guard._operation_boundary_block((cmd_wrap,), ROOT)
        self.assertIn("operation boundary: relayed-delete-code:", reason)
        self.assertIn("lead its statement", reason)


if __name__ == "__main__":
    unittest.main()
