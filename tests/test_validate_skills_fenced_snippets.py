"""#1170 fenced-snippet syntax gate and LICENSE placeholder check."""
import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "ci"))
import validate_skills as vs
F = "`" * 3
class FencedSnippetTests(unittest.TestCase):
    def test_duplicated_terminator_ts(self):
        out = vs.snippet_findings(f"x\n{F}ts\nsession.send(build(msg);\n);\n{F}\n", "a.md")
        self.assertEqual(out, ["snippet:a.md:2:ts:duplicated ');' terminator"])
        self.assertEqual(vs.snippet_findings(f"{F}js\nfoo(() => {{\n  bar(\")\");\n}});\n// )\n{F}\n", "a.md"), [])
        self.assertIn("unbalanced", vs.snippet_findings(f"{F}typescript\nfoo(1;\n{F}\n", "a.md")[0])
    def test_python_and_json(self):
        self.assertEqual(vs.snippet_findings(f"{F}python\ndef f(:\n  pass\n{F}\n", "b.md")[0][:20], "snippet:b.md:1:pytho")
        self.assertEqual(vs.snippet_findings(f"{F}python\ndef f(x):\n    ...\n{F}\n  {F}python\n  x = 1\n  {F}\n", "b.md"), [])
        self.assertIn(":json:", vs.snippet_findings(f"{F}json\n{{\"a\": 1,}}\n{F}\n", "b.md")[0])
        self.assertEqual(vs.snippet_findings(f"{F}json\n{{\"a\": [1]}}\n{F}\n{F}bash\n(((\n{F}\n", "b.md"), [])
    def test_license_placeholder_and_tree(self):
        self.assertEqual(len(vs.license_placeholder_findings("MIT License\nCopyright (c) [yyyy] [name of copyright owner]\n", "LICENSE")), 2)
        self.assertEqual(vs.license_placeholder_findings("Apache\nAPPENDIX: How to apply\nCopyright [yyyy] [name of copyright owner]\n", "LICENSE"), [])
        with tempfile.TemporaryDirectory() as t:
            r = Path(t); (r / "harness/skills/x").mkdir(parents=True)
            (r / "harness/skills/x/SKILL.md").write_text(f"{F}ts\na(b();\n);\n{F}\n", encoding="utf-8")
            (r / "harness/skills/x/LICENSE").write_text("Copyright [yyyy]\n", encoding="utf-8")
            self.assertEqual(len(vs.check_fenced_snippets(r)), 2)
        self.assertEqual(vs.check_fenced_snippets(ROOT), [])
if __name__ == "__main__":
    unittest.main()
