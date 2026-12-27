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
    def test_caliber_brand_full_duo_suite_present(self) -> None:
        self.assertEqual([], check_caliber_brand.audit_caliber_brand(ROOT))
        fonts = ROOT / "docs/brand/fonts"
        fm = json.loads((fonts / "caliber-duo-font-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(fm["fontSuiteId"], "caliber-duo-v1")
        self.assertNotIn("pendingUpstream", fm)
        for name in (
            "CaliberDisplay-Bold.woff2",
            "CaliberDisplay-SemiBold.woff2",
            "CaliberText-Medium.woff2",
            "CaliberText-Regular.woff2",
            "CaliberDisplay-Bold.ttf",
            "CaliberDisplay-SemiBold.ttf",
            "CaliberText-Medium.ttf",
            "CaliberText-Regular.ttf",
        ):
            self.assertTrue((fonts / name).is_file(), msg=name)
        css = (fonts / "caliber-duo.css").read_text(encoding="utf-8")
        self.assertIn("CaliberDisplay-Bold.woff2", css)
        self.assertIn("font-weight: 700;", css)
        self.assertIn("'JetBrains Mono'", css)
        self.assertNotIn("pending clean re-upload", css)

    # assert-justified: exact-pin validator replaces generic CSS regex and pendingUpstream heuristics (#1315)
    def test_caliber_brand_exact_pin_rejects_all_r2_bypasses(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            copy_root = Path(td) / "repo"
            shutil.copytree(ROOT / "docs/brand", copy_root / "docs/brand")
            shutil.copytree(ROOT / "addons/design-qc/brand", copy_root / "addons/design-qc/brand")
            fonts = copy_root / "docs/brand/fonts"
            fm_path = fonts / "caliber-duo-font-manifest.json"
            css_p = fonts / "caliber-duo.css"
            bm_p = copy_root / "docs/brand/brand-manifest.json"
            pal_p = copy_root / "docs/brand/palette.json"
            pack_m_p = copy_root / "addons/design-qc/brand/MANIFEST.json"
            base_fm = json.loads(fm_path.read_text(encoding="utf-8"))
            real_css = css_p.read_bytes()
            real_bm = bm_p.read_text(encoding="utf-8")
            real_pal = pal_p.read_text(encoding="utf-8")
            real_pack_m = pack_m_p.read_text(encoding="utf-8")
            self.assertEqual([], check_caliber_brand.audit_caliber_brand(copy_root))

            # 1. pendingUpstream forbidden outright (even null/empty/dummy)
            for pu in (None, {}, {"corruptWoff2": [{"file": "CaliberDisplay-Bold.woff2"}]}):
                bad = json.loads(json.dumps(base_fm))
                bad["pendingUpstream"] = pu
                fm_path.write_text(json.dumps(bad), encoding="utf-8")
                self.assertTrue(any("pendingUpstream is forbidden" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)), msg=repr(pu))
            fm_path.write_text(json.dumps(base_fm), encoding="utf-8")

            # 2. 1-byte CSS tamper fails closed (covers comment-in-string, @media not all, hex escape, weight swap)
            css_p.write_bytes(real_css + b"\n")
            self.assertTrue(any("caliber-duo.css: exact byte/sha256 pin mismatch" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            css_p.write_bytes(real_css)

            # 3. Symlinked parent/subdir, broken symlink, and unexpected .otf file inside fonts/
            ext_dir = Path(td) / "ext"
            ext_dir.mkdir()
            (ext_dir / "rogue.woff2").write_bytes(b"junk")
            (fonts / "sublink").symlink_to(ext_dir)
            self.assertTrue(any("sublink: symlink rejected" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            (fonts / "sublink").unlink()
            (fonts / "broken.woff2").symlink_to(ext_dir / "missing.woff2")
            self.assertTrue(any("broken.woff2: symlink rejected" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            (fonts / "broken.woff2").unlink()
            (fonts / "rogue.otf").write_bytes(b"junk")
            self.assertTrue(any("rogue.otf: unexpected file rejected" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            (fonts / "rogue.otf").unlink()

            # 4. Extra/missing/wrong-family/wrong-ext/malformed/JSON-null/missing manifest
            extra_fm = json.loads(json.dumps(base_fm))
            extra_fm["fonts"].append(extra_fm["fonts"][0])
            fm_path.write_text(json.dumps(extra_fm), encoding="utf-8")
            self.assertTrue(any("expected exactly 4 font entries" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            ren_fm = json.loads(json.dumps(base_fm))
            ren_fm["fonts"][0]["family"] = "Comic Sans MS"
            fm_path.write_text(json.dumps(ren_fm), encoding="utf-8")
            self.assertTrue(any("unexpected or duplicate font entry" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            ext_fm = json.loads(json.dumps(base_fm))
            ext_fm["fonts"][0]["ttf"]["file"] = "CaliberDisplay-Bold.bin"
            fm_path.write_text(json.dumps(ext_fm), encoding="utf-8")
            self.assertTrue(any("pin mismatch" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            for bad_raw in ("{broken", "null"):
                fm_path.write_text(bad_raw, encoding="utf-8")
                self.assertTrue(check_caliber_brand.audit_caliber_brand(copy_root))
            fm_path.unlink()
            self.assertTrue(any("missing docs/brand/fonts/caliber-duo-font-manifest.json" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            fm_path.write_text(json.dumps(base_fm), encoding="utf-8")

            # 5. Font binary tamper (1-byte flip / missing file)
            bold_t = fonts / "CaliberDisplay-Bold.ttf"
            real_bold_t = bold_t.read_bytes()
            bold_t.write_bytes(real_bold_t[:-1] + bytes([real_bold_t[-1] ^ 1]))
            self.assertTrue(any("CaliberDisplay-Bold.ttf: exact byte/sha256 pin mismatch" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            bold_t.write_bytes(real_bold_t)

            # 6. brand-manifest.json symlinked parent dir, abs path, non-dict first_party/assets, missing canonicalNames, malformed JSONs
            (copy_root / "docs/brand/clients/extlink").symlink_to(ext_dir)
            (ext_dir / "grok.svg").write_text('<svg viewBox="0 0 1 1" data-geometry="caliber-v1"/>', encoding="utf-8")
            bm_sym = json.loads(real_bm)
            bm_sym["clients"]["grok"]["path"] = "clients/extlink/grok.svg"
            bm_p.write_text(json.dumps(bm_sym), encoding="utf-8")
            self.assertTrue(any("symlink rejected" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            (copy_root / "docs/brand/clients/extlink").unlink()
            bm_abs = json.loads(real_bm)
            bm_abs["clients"]["grok"]["path"] = str(ext_dir / "grok.svg")
            bm_p.write_text(json.dumps(bm_abs), encoding="utf-8")
            self.assertTrue(any("invalid path" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            bm_nd = json.loads(real_bm)
            bm_nd["first_party"]["chaosengine"]["assets"] = "bad"
            bm_nd.pop("canonicalNames", None)
            bm_p.write_text(json.dumps(bm_nd), encoding="utf-8")
            nd_hits = check_caliber_brand.audit_caliber_brand(copy_root)
            self.assertTrue(any("assets must be an object" in f for f in nd_hits) and any("canonicalNames" in f for f in nd_hits))
            bm_p.write_text(real_bm, encoding="utf-8")
            for p_obj, real_txt in ((bm_p, real_bm), (pal_p, real_pal), (pack_m_p, real_pack_m)):
                p_obj.write_text("{broken", encoding="utf-8")
                self.assertTrue(any("malformed JSON" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)), msg=p_obj.name)
                p_obj.write_text(real_txt, encoding="utf-8")
            # Symlinked palette.json and uppercase ROGUE.SVG
            pal_p.unlink()
            (ext_dir / "pal.json").write_text(real_pal, encoding="utf-8")
            pal_p.symlink_to(ext_dir / "pal.json")
            self.assertTrue(any("palette.json: symlink rejected" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            pal_p.unlink()
            pal_p.write_text(real_pal, encoding="utf-8")
            rogue_svg = copy_root / "docs/brand/ROGUE.SVG"
            rogue_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1" data-geometry="caliber-v1"/>', encoding="utf-8")
            self.assertTrue(any("ROGUE.SVG" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            rogue_svg.unlink()
            # Symlinked docs/brand/ and fonts/ directories
            moved_fonts = Path(td) / "fonts_ext"
            shutil.move(str(fonts), str(moved_fonts))
            fonts.symlink_to(moved_fonts)
            self.assertTrue(any("symlinked fonts directory" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            fonts.unlink()
            shutil.move(str(moved_fonts), str(fonts))
            moved_brand = Path(td) / "brand_ext"
            brand_dir = copy_root / "docs/brand"
            shutil.move(str(brand_dir), str(moved_brand))
            brand_dir.symlink_to(moved_brand)
            self.assertTrue(any("symlink or escaping brand directory" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            brand_dir.unlink()
            shutil.move(str(moved_brand), str(brand_dir))
            # Malformed SVG handled without crashing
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

    def test_python_heredoc_dev_null_1319(self) -> None:
        from runtime import delete_guard as del_guard
        self.assertEqual("", del_guard.check("python3 - <<'EOF' < /dev/null\nprint(1)\nEOF", cwd=ROOT)[0])
        self.assertNotEqual("", del_guard.check("python3 - <<'EOF' < /dev/null\nimport os, sys; os.unlink(sys.argv[1])\nEOF", cwd=ROOT)[0])


if __name__ == "__main__":
    unittest.main()
