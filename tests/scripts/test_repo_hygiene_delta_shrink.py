"""Unit tests for scripts/ci/hygiene_shrink.py (#1070)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_CI = _REPO / "scripts" / "ci"
if str(_CI) not in sys.path:
    sys.path.insert(0, str(_CI))

import hygiene_shrink as hs  # noqa: E402


def _write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _init_git(root: Path) -> None:
    for args in (
        ["init", "-q"],
        ["config", "user.email", "t@example.invalid"],
        ["config", "user.name", "t"],
        ["add", "."],
        ["commit", "-q", "--no-gpg-sign", "-m", "init"],
    ):
        subprocess.run(["git", "-C", str(root), *args], check=True)


class TestHygieneShrink(unittest.TestCase):
    def test_delta_shrink_table(self) -> None:
        cases = [
            ("all_green", 16, set(), 1, 16, 0),
            ("one_bad", 16, {"c7"}, 9, 15, 1),
            ("budget_cap", 8, {"c0", "c1"}, 2, 0, 8),
        ]
        for name, n, bad, max_probes, want_acc, want_rej in cases:
            with self.subTest(name=name):
                cands = [hs.Candidate(f"c{i}", "unused_private", f"f{i}.py", 10, "delete_file") for i in range(n)]
                cap = 2 if name == "budget_cap" else 40
                acc, rej, runs = hs.delta_shrink(cands, lambda b, bad=bad: not any(c.id in bad for c in b), max_runs=cap)
                self.assertEqual(len(acc), want_acc)
                self.assertEqual(len(rej), want_rej)
                self.assertLessEqual(runs, max_probes)
                if name == "one_bad":
                    self.assertEqual(rej[0]["id"], "c7")
                    self.assertEqual(rej[0]["reason"], "check_failed")
                if name == "budget_cap":
                    self.assertTrue(any(r["reason"] == "budget_exhausted" for r in rej))

    def test_harvest_and_safety_guards(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root, "harness/runtime/dead_mod.py", "def orphan():\n    return 1\n")
            _write(root, "harness/runtime/live_mod.py", "def ok():\n    return 2\n")
            _write(root, "harness/hooks/guard_parts/00.py", "def _keep_part():\n    return 3\n")
            _write(root, "pkg/__init__.py", "import os\n")
            _write(root, "pkg/dyn.py", "import os\n_x = 1\ndef f(s):\n    return eval(s)\n")
            _write(
                root,
                "pkg/sample.py",
                "from __future__ import annotations\n"
                "import os, sys\n"
                "import json  # noqa: F401\n"
                "from pkg.other import _cross\n"
                "_DEAD_CONST = 42\n"
                "def _dead_fn():\n    return 0\n"
                "def _dyn_fn():\n    return 1\n"
                "def use():\n    return (os.sep, _cross(), '_dyn_fn')\n"
                'RAW = """\n\n\nkeep\n"""\n\n\n\n'
                "# old trailing note\n",
            )
            _write(root, "pkg/other.py", "def _cross():\n    return 9\n")
            _write(root, "harness/tool.py", "from runtime.live_mod import ok\nprint(ok())\n")
            pad = "x = '" + ("a" * 3200) + "'\n"
            _write(
                root,
                "tests/scripts/test_heavy.py",
                "import unittest\n"
                f"{pad}"
                "def _dup_a():\n    return 1 + 2\n"
                "def _dup_b():\n    return 1 + 2\n"
                "def _has_assert():\n    assert len([1]) == 1\n"
                "class T(unittest.TestCase):\n"
                "    def test_one(self):\n        self.assertEqual(_dup_a(), _dup_b())\n",
            )
            cands = hs.harvest_candidates(root)
            by_path = {(c.path, c.kind, c.reason) for c in cands}
            self.assertIn(("harness/runtime/dead_mod.py", "dead_module", "dead_modules"), by_path)
            self.assertFalse(any(c.path == "harness/runtime/live_mod.py" for c in cands))
            self.assertFalse(any(c.path.startswith("harness/hooks/") for c in cands))
            self.assertFalse(any(c.path in {"pkg/__init__.py", "pkg/dyn.py", "pkg/other.py"} for c in cands))
            self.assertTrue(any(c.path == "pkg/sample.py" and c.kind == "unused_import" and "sys" in c.reason for c in cands))
            self.assertTrue(any(c.path == "pkg/sample.py" and c.kind == "unused_private" and "_DEAD_CONST" in c.reason for c in cands))
            self.assertTrue(any(c.path == "pkg/sample.py" and c.kind == "unused_private" and "_dead_fn" in c.reason for c in cands))
            self.assertFalse(any("_dyn_fn" in c.reason for c in cands))
            self.assertTrue(any(c.path == "pkg/sample.py" and c.kind == "trailing_comment" for c in cands))
            self.assertTrue(any(c.path == "tests/scripts/test_heavy.py" and c.kind == "dup_test_helper" and "_dup_b" in c.reason for c in cands))
            self.assertFalse(any("_has_assert" in c.reason for c in cands))

    def test_validate_edits_protects_tests_and_assertions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = "def test_a():\n    assert 1 == 1\n    assert 2 == 2\n"
            _write(root, "tests/test_a.py", src)
            bad_del = hs.Candidate("d1", "dead_module", "tests/test_a.py", 40, "delete_file")
            bad_cut = hs.Candidate("e1", "dup_test_helper", "tests/test_a.py", 15, "edit_lines", 3, 3, "")
            valid, rej = hs.validate_edits(root, [bad_del, bad_cut])
            self.assertEqual(valid, [])
            self.assertEqual({r["reason"] for r in rej}, {"refuse_delete_test", "test_invariant_violation"})

    def _seed_repo(self, root: Path) -> tuple[Path, Path]:
        _write(root, "harness/runtime/dead_ok.py", "X = 1\n")
        _write(root, "harness/runtime/dead_req.py", "Y = 2\n")
        _write(root, "app.py", "import os\n\n\n\nprint('hi')\n")
        _write(root, "tests/test_smoke.py", "import unittest\nclass S(unittest.TestCase):\n    def test_ok(self):\n        self.assertEqual(1 + 1, 2)\n")
        _init_git(root)
        return root.parent / "out.json", root.parent / "out.patch"

    def test_run_shrink_baseline_fail_and_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "repo"
            root.mkdir()
            rep, pat = self._seed_repo(root)
            code, r_fail = hs.run_shrink(root, check_cmd=f"{sys.executable} -c 'raise SystemExit(1)'", report_path=rep)
            self.assertEqual(code, 1)
            self.assertFalse(r_fail["baseline_ok"])
            self.assertTrue((root / "harness/runtime/dead_ok.py").is_file())
            code, r_dry = hs.run_shrink(root, dry_run=True, report_path=rep, patch_path=pat)
            self.assertEqual(code, 0)
            self.assertEqual(r_dry["deleted_assertions"], 0)
            self.assertGreater(r_dry["bytes_saved"], 0)
            self.assertEqual(r_dry["bytes_saved"], sum(c["bytes_saved"] for c in r_dry["accepted_cuts"]))
            self.assertEqual(r_dry["bytes_before"] - r_dry["bytes_after"], r_dry["bytes_saved"])
            self.assertTrue((root / "harness/runtime/dead_ok.py").is_file())
            self.assertTrue((root / "app.py").is_file())
            self.assertIn("+++ b/app.py", pat.read_text(encoding="utf-8"))
            self.assertNotIn("--- a/app.py\n+++ /dev/null", pat.read_text(encoding="utf-8"))

    def test_run_shrink_verify_and_apply(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "repo"
            root.mkdir()
            rep, pat = self._seed_repo(root)
            chk = f"{sys.executable} -c \"import pathlib,sys; sys.exit(0 if pathlib.Path('harness/runtime/dead_req.py').exists() else 1)\""
            code, r_ver = hs.run_shrink(root, check_cmd=chk, report_path=rep, patch_path=pat)
            self.assertEqual(code, 0)
            self.assertTrue((root / "harness/runtime/dead_ok.py").is_file())
            self.assertIn("dead_ok.py", pat.read_text(encoding="utf-8"))
            self.assertTrue(any(c["path"] == "harness/runtime/dead_ok.py" for c in r_ver["accepted_cuts"]))
            self.assertTrue(any(c["path"] == "harness/runtime/dead_req.py" for c in r_ver["rejected_cuts"]))
            code, r_app = hs.run_shrink(root, apply=True, check_cmd=chk, report_path=rep)
            self.assertEqual(code, 0)
            self.assertTrue(r_app["applied"])
            self.assertFalse((root / "harness/runtime/dead_ok.py").exists())
            self.assertTrue((root / "harness/runtime/dead_req.py").exists())
            self.assertIn("new_size_cap_slack", json.loads(rep.read_text(encoding="utf-8")))

    def test_r1_safety_guards_dirty_symlink_semicolon_crlf(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "repo"
            root.mkdir()
            rep, _pat = self._seed_repo(root)
            _write(root, "semi.py", "import os; x = 1\nprint(x)\n")
            _write(root, "eol.py", "import sys\r\nprint(1)\r\n")
            outside = Path(td) / "outside.txt"
            outside.write_text("KEEP", encoding="utf-8")
            with self.assertRaises(ValueError):
                hs._write_map(root, {"../outside.txt": "NO"})
            link = root / "lnk.py"
            try:
                link.symlink_to(outside)
            except OSError:
                link = None
            if link is not None:
                with self.assertRaises(ValueError):
                    hs._write_map(root, {"lnk.py": "NO"})
                self.assertEqual(outside.read_text(encoding="utf-8"), "KEEP")
            code, r_dirty = hs.run_shrink(root, apply=True, report_path=rep)
            self.assertEqual(code, 2)
            self.assertEqual(r_dirty["rejected_cuts"][0]["reason"], "dirty_working_tree")
            cands = hs.harvest_candidates(root)
            self.assertFalse(any(c.path == "semi.py" and c.kind == "unused_import" for c in cands))
            eol_raw = hs._read(root / "eol.py")
            self.assertIn("\r\n", eol_raw or "")
            subprocess.run(["git", "-C", str(root), "add", "eol.py", "semi.py"], check=True)
            eol_cands = [c for c in hs.harvest_candidates(root) if c.path == "eol.py"]
            self.assertTrue(eol_cands)
            self.assertIn("\r\n", hs._materialize(root, eol_cands).get("eol.py", "") or "")
            with self.assertRaises(ValueError):
                hs._safe_target(root, "C:rel.py")
            with self.assertRaises(ValueError):
                hs._safe_target(root, "")


if __name__ == "__main__":
    unittest.main()
