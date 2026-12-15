"""Regression tests for #862 (--project on tool.py & destructive-hook scoping) and #870-#872."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


from hooks import guard as GUARD
LAYOUT = _load("ce_layout_mega_test", HARNESS / "runtime" / "repo_layout.py")
HYG = _load("ce_hyg_mega_862_test", ROOT / "scripts" / "ci" / "check_repo_hygiene.py")


class Mega862And870To872Tests(unittest.TestCase):
    def test_862_tool_leading_project_flag_valid_and_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "target-proj"
            proj.mkdir()
            (proj / "VERSION").write_text("9.9.9\n", encoding="utf-8")

            proj_eq, rem_eq = LAYOUT.extract_leading_project([f"--project={proj}", "entry"])
            self.assertEqual(proj.resolve(), proj_eq)
            self.assertEqual(["entry"], rem_eq)

            with self.assertRaises(ValueError):
                LAYOUT.extract_leading_project(["--project"])
            with self.assertRaises(ValueError):
                LAYOUT.extract_leading_project(["--project="])

            good = subprocess.run(
                [sys.executable, str(HARNESS / "tool.py"), "--project", str(proj), "ce-version", "read"],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, good.returncode, good.stderr)

            good_eq = subprocess.run(
                [sys.executable, str(HARNESS / "tool.py"), f"--project={proj}", "ce-version", "read"],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, good_eq.returncode, good_eq.stderr)

            missing = Path(td) / "does-not-exist"
            bad = subprocess.run(
                [sys.executable, str(HARNESS / "tool.py"), "--project", str(missing), "ce-version", "read"],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(2, bad.returncode)
            self.assertIn("not found", bad.stderr)

            no_sub = subprocess.run(
                [sys.executable, str(HARNESS / "tool.py"), "--project", str(proj)],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(2, no_sub.returncode)

    def test_862_destructive_hook_allows_quoted_and_heredoc_literals(self) -> None:
        safe_commands = (
            'git grep -n "git reset --hard"',
            'git grep -n "foo | git reset --hard HEAD"',
            'python3 -c \'s = "rm -rf /"; print("git reset --hard")\'',
            "python3 - <<'EOF'\nfixture = {'text': 'rm -rf /', 'doc': 'git reset --hard'}\nprint(json.dumps(fixture))\nEOF",
            "cat <<'EOF' > notes.md\nrm -rf /\ngit reset --hard HEAD\nEOF",
            'echo "Remove-Item -Recurse C:\\\\"',
        )
        for cmd in safe_commands:
            with self.subTest(cmd=cmd):
                self.assertFalse(GUARD._command_is_destructive(cmd), cmd)
                self.assertFalse(GUARD.catastrophic_posix(cmd), cmd)

    def test_862_destructive_hook_still_blocks_real_destructive_commands(self) -> None:
        dangerous = (
            "git reset --hard HEAD",
            "git -C some-repo reset --hard",
            "true | git reset --hard HEAD",
            "true & git reset --hard HEAD",
            "(git reset --hard HEAD)",
            "rm -rf /",
            "true | rm -rf /",
            "true & rm -rf /",
            "bash <<'EOF'\nrm -rf /\nEOF",
            "cat <<EOF | bash\nrm -rf /\nEOF",
            "cat <<EOF|bash\nrm -rf /\nEOF",
            "Remove-Item -Recurse C:\\",
            "echo ok | Remove-Item -Recurse C:\\",
        )
        for cmd in dangerous:
            with self.subTest(cmd=cmd):
                self.assertTrue(GUARD._command_is_destructive(cmd), cmd)

        py_exec = "import subprocess\nsubprocess.run(['rm', '-rf', '/'])"
        cmds, hidden = GUARD._python_process_commands(py_exec)
        self.assertTrue(any(GUARD._command_is_destructive(c) for c in cmds) or bool(hidden))
        py_data = "import json\nfixture = {'text': 'rm -rf /', 'doc': 'git reset --hard'}\nprint(json.dumps(fixture))"
        data_cmds, data_hidden = GUARD._python_process_commands(py_data)
        self.assertEqual((), data_cmds)
        self.assertEqual("", data_hidden)

    def test_870_871_872_skill_refs_markdown_fragments_and_gitignore_guard(self) -> None:
        expected_pairs = (
            ("ci-cd", "references/local-ci-scheduler-hub.md"),
            ("docs-hygiene", "references/drift-guards-and-ratchets.md"),
        )
        paths_to_check = [ROOT / "docs" / "architecture" / "subagent-delegation-contract.md"]
        for skill, rel_ref in expected_pairs:
            skill_md = HARNESS / "skills" / skill / "SKILL.md"
            ref_md = HARNESS / "skills" / skill / rel_ref
            self.assertTrue(ref_md.is_file(), f"missing {ref_md}")
            self.assertIn(rel_ref, skill_md.read_text(encoding="utf-8"))
            paths_to_check.append(ref_md)

        mobile_md = HARNESS / "skills" / "test-engineering" / "references" / "mobile-testing.md"
        appium_md = HARNESS / "skills" / "test-engineering" / "references" / "appium-resilience-and-locators.md"
        self.assertTrue(appium_md.is_file(), f"missing {appium_md}")
        self.assertIn("appium-resilience-and-locators.md", mobile_md.read_text(encoding="utf-8"))
        self.assertIn("references/mobile-testing.md", (HARNESS / "skills" / "test-engineering" / "SKILL.md").read_text(encoding="utf-8"))
        paths_to_check.append(appium_md)

        self.assertEqual([], HYG.markdown_fragment_failures(ROOT, paths=tuple(paths_to_check)))
        self.assertEqual([], HYG.gitignore_duplicate_failures(ROOT))

        with tempfile.TemporaryDirectory() as td:
            fx = Path(td)
            (fx / ".gitignore").write_text(".venv/\nbuild/\n.venv/\n", encoding="utf-8")
            self.assertEqual(1, len(HYG.gitignore_duplicate_failures(fx)))

            (fx / "target.md").write_text("# Real Heading\nline 2\n", encoding="utf-8")
            (fx / "source.md").write_text(
                "[ok](target.md#real-heading)\n[bad-anchor](target.md#nope)\n[bad-line](target.md#L99)\n",
                encoding="utf-8",
            )
            errs = HYG.markdown_fragment_failures(fx, paths=(fx / "source.md",))
            self.assertEqual(2, len(errs), errs)


if __name__ == "__main__":
    unittest.main()
