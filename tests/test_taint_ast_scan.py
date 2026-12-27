import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[1]))  # noqa: E402,E702
from tests.support import _TD, _wt  # noqa: E402
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "harness") not in sys.path:
    sys.path.insert(0, str(ROOT / "harness"))

from tools import taint_ast_scan


class TaintAstScanTests(unittest.TestCase):
    def test_self_comparison_metavariable_detection(self) -> None:
        src = "def f(x):\n    if x == x:\n        return 1\n    if 1 == 1:\n        return 2\n"
        hits = taint_ast_scan.scan_python_source(src, "sample.py")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].rule_id, "CE-AST-SELF-CMP")
        self.assertEqual(hits[0].cwe, "CWE-570")

    def test_intra_function_taint_and_sanitizer_clears_taint(self) -> None:
        bad = "import os\ndef run():\n    u = input()\n    cmd = 'echo ' + u\n    os.system(cmd)\n"
        hits = taint_ast_scan.scan_python_source(bad, "bad.py")
        self.assertTrue(any(h.rule_id == "CE-TAINT-002" and h.cwe == "CWE-78" for h in hits))

        safe = "import os, shlex\ndef run():\n    u = input()\n    u = shlex.quote(u)\n    os.system(u)\n"
        self.assertEqual(taint_ast_scan.scan_python_source(safe, "safe.py"), [])

        guarded = "import os\ndef safe_wrapper():\n    u = input()\n    os.system(u)\n"
        self.assertEqual(
            taint_ast_scan.scan_python_source(guarded, "guarded.py", not_inside=frozenset({"safe_wrapper"})),
            [],
        )

    def test_sequential_order_scope_isolation_kwargs_and_direct_source(self) -> None:
        # Sanitizer AFTER sink must still flag the sink
        after = "import os, shlex\ndef f():\n    u = input()\n    os.system(u)\n    u = shlex.quote(u)\n"
        self.assertEqual(len(taint_ast_scan.scan_python_source(after, "after.py")), 1)

        # Nested scope isolation: outer taint must not bleed into inner, and inner sink reported once
        nested = (
            "import os\n"
            "def outer():\n"
            "    u = input()\n"
            "    def inner(u):\n"
            "        os.system(u)\n"
            "    def inner_bad():\n"
            "        v = input()\n"
            "        os.system(v)\n"
        )
        nhits = taint_ast_scan.scan_python_source(nested, "nested.py")
        self.assertEqual(len(nhits), 1)
        self.assertEqual(nhits[0].line, 8)

        # Safe literal overwrite clears taint
        overwritten = "import os\ndef f():\n    u = input()\n    u = 'echo hi'\n    os.system(u)\n"
        self.assertEqual(taint_ast_scan.scan_python_source(overwritten, "ow.py"), [])

        # Keyword arg sink + direct source call in sink
        kw_src = "import subprocess\ndef f():\n    u = input()\n    subprocess.run(args=u, shell=True)\n"
        self.assertEqual(len(taint_ast_scan.scan_python_source(kw_src, "kw.py")), 1)

        direct = "import os\ndef f():\n    os.system(input())\n"
        self.assertEqual(len(taint_ast_scan.scan_python_source(direct, "direct.py")), 1)

    def test_opengrep_rejects_proprietary_semgrep_rules_and_cloud_tokens(self) -> None:
        with _TD() as tmp:
            rdir = Path(tmp) / "rules"
            rdir.mkdir()
            _wt(rdir / "LICENSE", "Semgrep Rules License v1.0\n")
            res = taint_ast_scan.run_opengrep_subprocess(Path(tmp), rdir, env={})
            self.assertFalse(res["ok"])
            self.assertTrue(res["blocked"])
            self.assertTrue(any("PROPRIETARY_SEMGREP_RULES" in r for r in res["reasons"]))

            clean_dir = Path(tmp) / "mit-rules"
            clean_dir.mkdir()
            _wt(clean_dir / "rule.yaml", "# MIT\nrules: []\n")
            res_tok = taint_ast_scan.run_opengrep_subprocess(Path(tmp), clean_dir, env={"SEMGREP_APP_TOKEN": "tok"})
            self.assertFalse(res_tok["ok"])
            self.assertIn("DENY_SEMGREP_CLOUD_TOKEN", res_tok["reasons"])


if __name__ == "__main__":
    unittest.main()
