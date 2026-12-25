"""Tests for clean-room hardened icm_workspace_engine."""
from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MOD_PATH = ROOT / "harness/skills/explore/scripts/icm_workspace_engine.py"


def _load():
    spec = importlib.util.spec_from_file_location("icm_workspace_engine", MOD_PATH)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


M = _load()


class IcmWorkspaceEngineTests(unittest.TestCase):
    def test_stage_contract_and_cold_walk(self):
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            (r / "AGENTS.md").write_text("# Router\n[stage](stages/01/CONTEXT.md)\n", encoding="utf-8")
            s = r / "stages/01"
            s.mkdir(parents=True)
            (s / "in.md").write_text("hello", encoding="utf-8")
            (s / "CONTEXT.md").write_text(
                "## Inputs\n- Working: `in.md`\n- Do NOT load: `secret.md`\n- `working_notes.md`\n"
                "## Write Scope\n- `stages/01/out/`\n## Outputs\n- `out.md`\n## Check\npass\n",
                encoding="utf-8",
            )
            res = M.verify_stage_contract(s, r)
            self.assertTrue(res["ok"], res)
            self.assertIn("working_notes.md", res["do_not_load"])
            self.assertTrue(M.audit_links_and_inputs(r)["ok"])
            self.assertTrue(M.run_cold_walk_test(r, max_hops=2)["ok"])
            self.assertEqual(len(M.check_write_scope_overlaps({"a": ["x/y"], "b": ["x/y/z"]})), 1)
            self.assertEqual(len(M.check_write_scope_overlaps({"a": ["/"], "b": ["stages/01"]})), 1)
            self.assertEqual(len(M.check_write_scope_overlaps({"a": ["./x"], "b": ["x/sub"]})), 1)
            (s / "CONTEXT.md").write_text(
                "## Non-inputs\n- `nope`\n## Inputs\n- Working: `../outside.md`\n"
                "## Write Scope\n- ` C:/foo`\n## Outputs\n- `out.md`\n## Checklists\n- item\n",
                encoding="utf-8",
            )
            bad = M.verify_stage_contract(s, r)
            self.assertFalse(bad["ok"])
            self.assertTrue(any("write_scope escapes root" in e for e in bad["errors"]))
            self.assertTrue(any("input rejected" in e for e in bad["errors"]))
            self.assertTrue(any("missing required section: check" in e for e in bad["errors"]))

    def test_symlink_escape_ancestor_and_fail_closed_cli(self):
        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as ext:
            r, e = Path(td), Path(ext)
            secret = e / "outside.md"
            secret.write_text("SECRET", encoding="utf-8")
            os.symlink(secret, r / "leak.md")
            os.symlink(e, r / "extdir")
            (r / "index.md").write_text(
                "[x](leak.md)\n[y](extdir/outside.md)\n[z](extdir/../index.md)\n"
                "````\n[fake](nope.md)\n````\n`[code](nope2.md)`\n```foo`bar\n[live](leak.md)\n",
                encoding="utf-8",
            )
            res = M.audit_links_and_inputs(r)
            self.assertFalse(res["ok"])
            self.assertEqual(len(res["broken"]), 4)
            self.assertEqual(M.main(["links", str(r / "missing")]), 2)
            self.assertEqual(M.main(["--bad-flag"]), 2)
            self.assertEqual(M.main(["--help"]), 0)

    def test_offline_html_escapes_xss_and_no_cdn(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "viz.html"
            M.export_offline_graph_html({"nodes": ["<script>alert(1)</script>"], "edges": []}, out)
            body = out.read_text(encoding="utf-8")
            self.assertNotIn("cdn.jsdelivr.net", body)
            self.assertNotIn("<script>alert(1)</script>", body)
            self.assertIn("&lt;script&gt;", body)
            link = Path(td) / "viz_link.html"
            os.symlink(out, link)
            with self.assertRaises(PermissionError):
                M.export_offline_graph_html({"nodes": ["a"], "edges": []}, link)
            with tempfile.TemporaryDirectory() as ext:
                sub = Path(ext) / "sub"
                sub.mkdir()
                sym_parent = Path(td) / "sym_parent"
                os.symlink(ext, sym_parent)
                with self.assertRaises(PermissionError):
                    M.export_offline_graph_html({"nodes": ["a"], "edges": []}, sym_parent / "sub" / "viz.html")

    def test_paged_index_and_gitignore(self):
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            (r / ".gitignore").write_text("ignored.md\ndocs/drafts/\n/top.md\n!docs/drafts/keep.md\n", encoding="utf-8")
            (r / "ignored.md").write_text("[dead](nope.md)\n", encoding="utf-8")
            (r / "top.md").write_text("[dead](nope.md)\n", encoding="utf-8")
            (r / "sub").mkdir()
            (r / "sub/top.md").write_text("# kept\n", encoding="utf-8")
            (r / "_index_guide.md").write_text("# guide\n", encoding="utf-8")
            for i in range(12):
                (r / f"note_{i:02d}_long_name.md").write_text("# h\n", encoding="utf-8")
            res = M.audit_links_and_inputs(r)
            self.assertTrue(res["ok"], res)
            self.assertIn("sub/top.md", res["nodes"])
            self.assertNotIn("top.md", res["nodes"])
            pages = M.build_paged_index(r, r, max_tokens_per_page=40)
            self.assertGreater(len(pages), 1)
            self.assertIn("_index_guide.md", "".join(p.read_text(encoding="utf-8") for p in pages))

    def test_unicode_arabic_quotes_negation_and_keepout(self):
        src = {
            "en": "We don't allow unallowed merges in production.",
            "ar": "نحن ولا نسمح بدمج غير موثق في الإنتاج.",
        }
        self.assertFalse(M.verify_source_quotes([{"source": "en", "text": "allow", "range": "12:30-11:00"}], src)["ok"])
        self.assertFalse(M.verify_source_quotes([{"source": "en", "text": "allow", "range": "12:99-13:00"}], src)["ok"])
        self.assertFalse(M.verify_source_quotes([{"source": "en", "text": "..."}], src)["ok"])
        self.assertFalse(M.verify_source_quotes([{"source": "en", "text": "We ... allow merges"}], src)["ok"])
        self.assertFalse(M.verify_source_quotes([{"source": "en", "text": "allowed"}], src)["ok"])
        self.assertFalse(M.verify_source_quotes([{"source": "ar", "text": "نحن ... نسمح بدمج غير موثق"}], src)["ok"])
        self.assertTrue(M.verify_source_quotes([{"source": "ar", "text": "نَحْنُ وَلَا نَسْمَحُ بدمج"}], src)["ok"])
        self.assertFalse(M.verify_source_quotes([{"source": "en", "text": "production"}], src, keep_out=["production"])["ok"])
        self.assertFalse(M.verify_source_quotes([{"source": "ar", "text": "في الإنتاج"}], src, keep_out=["الإنتاج"])["ok"])

    def test_system_map_restructure_and_branch_walker(self):
        smap = M.classify_system_map({"a", "b"}, {"a": {"c"}}, {"repo2": {"a"}})
        self.assertEqual(smap["live"], ["a"])
        self.assertEqual(smap["leftover"], ["b"])
        self.assertEqual(smap["ghost"], ["c"])
        self.assertEqual(smap["cross_repo_referrers"], {"repo2": ["a"]})
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            self.assertEqual(M.plan_restructure(r, backup_confirmed=False)["status"], "backup_required")
            (r / "a").mkdir()
            (r / "b").mkdir()
            (r / "my_output").mkdir()
            (r / "my_output/note.md").write_text("hi", encoding="utf-8")
            (r / "a/check.md").write_text("pass\n", encoding="utf-8")
            (r / "b/check.md").write_text("fail: missing input\n", encoding="utf-8")
            plan = M.plan_restructure(r, backup_confirmed=True)
            self.assertTrue(plan["ok"])
            role_map = {act["path"]: act["role"] for act in plan["actions"]}
            self.assertEqual(role_map["my_output/note.md"], "Catalog")
            self.assertFalse(M.walk_stage_branches(r, "does_not_exist", {})["ok"])
            walk = M.walk_stage_branches(r, "a", {"a": {"pass": "b"}})
            self.assertFalse(walk["ok"])
            self.assertEqual(walk["terminal"], "b")
            cyc = M.walk_stage_branches(r, "a", {"a": {"pass": "./a"}})
            self.assertFalse(cyc["ok"])
            self.assertIn("cycle", cyc["error"])
            self.assertFalse(M.walk_stage_branches(r, "../outside", {})["ok"])


if __name__ == "__main__":
    unittest.main()
