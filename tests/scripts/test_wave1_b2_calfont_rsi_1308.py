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
            # 3. pendingUpstream fixture rejects committed broken symlink & ./ normalization
            pending_fm = json.loads(json.dumps(base_fm))
            pending_fm["pendingUpstream"] = {"corruptWoff2": [{"file": "CaliberDisplay-Bold.woff2"}]}
            fm_path.write_text(json.dumps(pending_fm), encoding="utf-8")
            bold = fonts / "CaliberDisplay-Bold.woff2"
            real_bold = bold.read_bytes()
            bold.unlink()
            bold.symlink_to(fonts / "does-not-exist.woff2")
            self.assertTrue(any("symlink font asset" in f or "pendingUpstream" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            bold.unlink()
            dot_bold = json.loads(json.dumps(pending_fm))
            dot_bold["pendingUpstream"]["corruptWoff2"][0]["file"] = "./CaliberDisplay-Bold.woff2"
            dot_bold["fonts"][0]["woff2"]["file"] = "./CaliberDisplay-Bold.woff2"
            bold.write_bytes(b"corrupt")
            fm_path.write_text(json.dumps(dot_bold), encoding="utf-8")
            self.assertTrue(any("pendingUpstream" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            bold.unlink()
            bold.write_bytes(real_bold)
            # Whitespace-padded, trailing slash, and embedded NUL rejected cleanly
            for ws_name in (" CaliberDisplay-Bold.woff2 ", "CaliberDisplay-Bold.woff2/", "CaliberDisplay-Bold.woff2\x00.txt"):
                ws_fm = json.loads(json.dumps(base_fm))
                ws_fm["fonts"][0]["woff2"]["file"] = ws_name
                fm_path.write_text(json.dumps(ws_fm), encoding="utf-8")
                self.assertTrue(any("invalid font path" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)), msg=repr(ws_name))
            # 4. Invalid WOFF2 payloads: len < 12, len == 44, bad magic, hdr_len != len(raw)
            for payload in (b"wOF2", b"wOF2" + b"\x00" * 40, b"NOPE" + b"\x00" * 44, b"wOF2\x00\x00\x00\x00\x00\x00\x00\x10" + b"\x00" * 36):
                bad_w = json.loads(json.dumps(base_fm))
                _set_sb(bad_w, "CaliberDisplay-SemiBold.woff2", len(payload), hashlib.sha256(payload).hexdigest())
                sb.write_bytes(payload)
                fm_path.write_text(json.dumps(bad_w), encoding="utf-8")
                self.assertTrue(any("invalid woff2 magic" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)), msg=str(len(payload)))
            sb.write_bytes(real_sb)
            # 5. TTF master bad magic, truncated/header-overlap/pairwise-overlap/dup-tag/zero-len/non-ASCII table dir
            ttf_p = fonts / "CaliberDisplay-Bold.ttf"
            real_ttf = ttf_p.read_bytes()
            import struct as _st
            hdr_overlap_ttf = b"\x00\x01\x00\x00\x00\x01\x00\x00\x00\x00\x00\x00head\x00\x00\x00\x00" + _st.pack(">II", 0, 12)
            pair_overlap_ttf = b"\x00\x01\x00\x00\x00\x02\x00\x00\x00\x00\x00\x00head\x00\x00\x00\x00" + _st.pack(">II", 44, 20) + b"hhea\x00\x00\x00\x00" + _st.pack(">II", 50, 20) + b"\x00" * 26
            dup_tag_ttf = b"\x00\x01\x00\x00\x00\x02\x00\x00\x00\x00\x00\x00head\x00\x00\x00\x00" + _st.pack(">II", 44, 10) + b"head\x00\x00\x00\x00" + _st.pack(">II", 54, 10) + b"\x00" * 20
            zero_ttf = b"\x00\x01\x00\x00\x00\x01\x00\x00\x00\x00\x00\x00head\x00\x00\x00\x00" + _st.pack(">II", 28, 0)
            nonascii_ttf = b"\x00\x01\x00\x00\x00\x01\x00\x00\x00\x00\x00\x00\x01\x02\x03\x04\x00\x00\x00\x00" + _st.pack(">II", 28, 4) + b"\x00" * 4
            for label, bad_ttf in (
                ("magic", b"NOPE" + b"\x00" * 16),
                ("trunc", b"\x00\x01\x00\x00\x00\x10\x00\x00\x00\x00\x00\x00"),
                ("hdr_overlap", hdr_overlap_ttf),
                ("pair_overlap", pair_overlap_ttf),
                ("dup_tag", dup_tag_ttf),
                ("zero_len", zero_ttf),
                ("nonascii", nonascii_ttf),
            ):
                bad_tfm = json.loads(json.dumps(base_fm))
                bad_tfm["fonts"][0]["ttf"]["bytes"] = len(bad_ttf)
                bad_tfm["fonts"][0]["ttf"]["sha256"] = hashlib.sha256(bad_ttf).hexdigest()
                ttf_p.write_bytes(bad_ttf)
                fm_path.write_text(json.dumps(bad_tfm), encoding="utf-8")
                self.assertTrue(any("invalid ttf magic header or table directory" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)), msg=label)
            ttf_p.write_bytes(real_ttf)
            sz_tfm = json.loads(json.dumps(base_fm))
            sz_tfm["fonts"][0]["ttf"]["bytes"] += 1
            fm_path.write_text(json.dumps(sz_tfm), encoding="utf-8")
            self.assertTrue(any("size/sha256 mismatch" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            # Hardlinked identical-bytes TTF alias & unlisted rogue font rejected
            ttf_reg = fonts / "CaliberText-Regular.ttf"
            ttf_p.unlink()
            ttf_p.write_bytes(ttf_reg.read_bytes())
            copy_t = json.loads(json.dumps(base_fm))
            copy_t["fonts"][0]["ttf"]["bytes"] = ttf_reg.stat().st_size
            copy_t["fonts"][0]["ttf"]["sha256"] = hashlib.sha256(ttf_reg.read_bytes()).hexdigest()
            fm_path.write_text(json.dumps(copy_t), encoding="utf-8")
            self.assertTrue(any("duplicate/aliased font asset content" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            ttf_p.unlink()
            ttf_p.write_bytes(real_ttf)
            fm_path.write_text(json.dumps(base_fm), encoding="utf-8")
            rogue = fonts / "rogue.woff2"
            rogue.write_bytes(b"junk")
            self.assertTrue(any("unlisted font asset" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            rogue.unlink()
            # Missing woff2/ttf, populated-fonts dummy pendingUpstream, null/empty pendingUpstream, >1 pending
            no_assets = json.loads(json.dumps(base_fm))
            no_assets["fonts"][0].pop("woff2")
            no_assets["fonts"][0].pop("ttf")
            fm_path.write_text(json.dumps(no_assets), encoding="utf-8")
            hits = check_caliber_brand.audit_caliber_brand(copy_root)
            self.assertTrue(any("missing woff2" in f for f in hits) and any("missing ttf" in f for f in hits))
            for bad_pu_val in (None, {}, {"corruptWoff2": []}, {"corruptWoff2": None}):
                pu_doc = json.loads(json.dumps(base_fm))
                pu_doc["pendingUpstream"] = bad_pu_val
                fm_path.write_text(json.dumps(pu_doc), encoding="utf-8")
                self.assertTrue(any("pendingUpstream" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)), msg=repr(bad_pu_val))
            dummy_p = json.loads(json.dumps(base_fm))
            dummy_p["pendingUpstream"] = {"corruptWoff2": [{"file": "nonexistent-dummy.woff2"}, "bad"]}
            dummy_p["fonts"][3].pop("ttf")
            fm_path.write_text(json.dumps(dummy_p), encoding="utf-8")
            dp_hits = check_caliber_brand.audit_caliber_brand(copy_root)
            self.assertTrue(any("undeclared font" in f for f in dp_hits))
            self.assertTrue(any("invalid pendingUpstream.corruptWoff2 item" in f for f in dp_hits))
            self.assertTrue(any("missing ttf master" in f for f in dp_hits))
            # >1 pending weight blocked (e.g. 3 of 4)
            all_p = json.loads(json.dumps(base_fm))
            all_p["pendingUpstream"] = {"corruptWoff2": [{"file": f["woff2"]["file"]} for f in all_p["fonts"][:3]]}
            moved_dir = Path(td) / "saved_woff"
            moved_dir.mkdir()
            for f_entry in all_p["fonts"][:3]:
                wf = fonts / f_entry["woff2"]["file"]
                shutil.move(str(wf), str(moved_dir / wf.name))
            fm_path.write_text(json.dumps(all_p), encoding="utf-8")
            ap_hits = check_caliber_brand.audit_caliber_brand(copy_root)
            self.assertTrue(any("cannot exempt more than 1 weight" in f for f in ap_hits))
            self.assertTrue(any("references pending woff2" in f for f in ap_hits))
            for wf in moved_dir.iterdir():
                shutil.move(str(wf), str(fonts / wf.name))
            bool_w = json.loads(json.dumps(base_fm))
            bool_w["fonts"][0]["weight"] = True
            fm_path.write_text(json.dumps(bool_w), encoding="utf-8")
            self.assertTrue(any("invalid family/weight" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            dup_w = json.loads(json.dumps(base_fm))
            dup_w["fonts"].append(json.loads(json.dumps(dup_w["fonts"][3])))
            fm_path.write_text(json.dumps(dup_w), encoding="utf-8")
            self.assertTrue(any("duplicate font weight" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            alias_t = json.loads(json.dumps(base_fm))
            alias_t["fonts"][0]["ttf"] = json.loads(json.dumps(alias_t["fonts"][3]["ttf"]))
            fm_path.write_text(json.dumps(alias_t), encoding="utf-8")
            self.assertTrue(any("duplicate ttf file" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            # Malformed JSON, JSON null, non-dict pendingUpstream, missing manifest handled cleanly
            fm_path.write_text("{broken", encoding="utf-8")
            self.assertTrue(any("malformed JSON" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            fm_path.write_text("null", encoding="utf-8")
            self.assertTrue(any("root must be a JSON object" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            bad_pu = json.loads(json.dumps(base_fm))
            bad_pu["pendingUpstream"] = ["bad"]
            fm_path.write_text(json.dumps(bad_pu), encoding="utf-8")
            self.assertTrue(any("pendingUpstream must be an object" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            fm_path.unlink()
            self.assertTrue(any("missing docs/brand/fonts/caliber-duo-font-manifest.json" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            missing_w = json.loads(json.dumps(base_fm))
            missing_w["fonts"] = [f for f in missing_w["fonts"] if f.get("weight") != 700]
            fm_path.write_text(json.dumps(missing_w), encoding="utf-8")
            self.assertTrue(any("missing required weights" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            fm_path.write_text(json.dumps(base_fm), encoding="utf-8")
            # CSS comment-only spoof, swapped weights, case-varied stale comment, invalid UTF-8
            css_p = fonts / "caliber-duo.css"
            real_css = css_p.read_text(encoding="utf-8")
            css_p.write_text("/* Pending Clean Re-Upload */\n:root { --caliber-font-mono: 'Comic Sans MS'; }", encoding="utf-8")
            css_hits = check_caliber_brand.audit_caliber_brand(copy_root)
            self.assertTrue(any("caliber-duo.css" in f for f in css_hits) and any("stale pendingUpstream" in f for f in css_hits))
            css_p.write_text("/* 'JetBrains Mono' font-weight: 400; font-weight: 500; font-weight: 600; font-weight: 700; CaliberDisplay-Bold.woff2 */", encoding="utf-8")
            self.assertTrue(any("missing @font-face" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            swapped = real_css.replace("font-weight: 700;", "TEMP_W").replace("font-weight: 400;", "font-weight: 700;").replace("TEMP_W", "font-weight: 400;")
            css_p.write_text(swapped, encoding="utf-8")
            self.assertTrue(any("missing @font-face" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            css_p.write_bytes(b"\xff\xfe" + real_css.encode("utf-8"))
            self.assertTrue(any("invalid UTF-8" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            css_p.write_text(real_css, encoding="utf-8")
            # Malformed brand-manifest.json, non-dict first_party, missing canonicalNames, symlinked brand-manifest.json
            bm_p = copy_root / "docs/brand/brand-manifest.json"
            real_bm = bm_p.read_text(encoding="utf-8")
            bm_p.write_text("{broken", encoding="utf-8")
            self.assertTrue(any("brand-manifest.json: unreadable or malformed JSON" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            bm_p.write_text(json.dumps({"first_party": "bad", "clients": "bad"}), encoding="utf-8")
            bm_hits = check_caliber_brand.audit_caliber_brand(copy_root)
            self.assertTrue(any("first_party must be an object" in f for f in bm_hits) and any("missing or invalid canonicalNames" in f for f in bm_hits))
            bm_p.unlink()
            bm_ext = Path(td) / "bm_ext.json"
            bm_ext.write_text(real_bm, encoding="utf-8")
            bm_p.symlink_to(bm_ext)
            self.assertTrue(any("symlink manifest rejected" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            bm_p.unlink()
            bm_p.write_text(real_bm, encoding="utf-8")
            # Symlinked fonts/ and symlinked docs/brand/ directories rejected
            moved_fonts = Path(td) / "fonts_ext"
            shutil.move(str(fonts), str(moved_fonts))
            fonts.symlink_to(moved_fonts)
            self.assertTrue(any("symlink or escaping fonts directory" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            fonts.unlink()
            shutil.move(str(moved_fonts), str(fonts))
            moved_brand = Path(td) / "brand_ext"
            brand_dir = copy_root / "docs/brand"
            shutil.move(str(brand_dir), str(moved_brand))
            brand_dir.symlink_to(moved_brand)
            self.assertTrue(any("symlink or escaping brand directory" in f for f in check_caliber_brand.audit_caliber_brand(copy_root)))
            brand_dir.unlink()
            shutil.move(str(moved_brand), str(brand_dir))
            # 6. Malformed and non-UTF-8 SVG handled without crashing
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
