"""Tests for #879 + #893 cross-OS shell and PowerShell portability lint."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ci" / "validate_skill_os_portability.py"


def _load():
    spec = importlib.util.spec_from_file_location("ce_os_portability", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ce_os_portability"] = mod
    spec.loader.exec_module(mod)
    return mod


class SkillOsPortabilityTests(unittest.TestCase):
    def test_flags_unguarded_gnu_ps7_and_hardcoded_tmp(self) -> None:
        mod = _load()
        bad_md = "\n".join([
            "# Demo",
            "```bash",
            "find . | xargs -r rm",
            "setsid -f ./svc",
            "DIR=$(mktemp -d -p /tmp)",
            "readlink -f ./target",
            "ps --sort=-%mem -C java",
            "ps -eo pid --sort=-%mem",
            "ps -o pid= -C java",
            "free -g",
            "ip route show",
            "getent hosts localhost",
            'export MSYS2_ARG_CONV_EXCL="*"',
            "sed -i 's/a/b/' config.txt",
            "sed -i.bak 's/x/y/' other.txt",
            "cat /tmp/out.log",
            "```",
            "```powershell",
            "$stream = $resp.GetResponseStream()",
            "```",
        ])
        findings = mod.scan_text("harness/skills/demo/SKILL.md", bad_md)
        codes = {item["code"] for item in findings}
        for expected in (
            "OS-GNU-XARGS",
            "OS-GNU-SETSID",
            "OS-GNU-MKTEMP",
            "OS-GNU-READLINK",
            "OS-GNU-PS",
            "OS-GNU-FREE",
            "OS-GNU-IP-ROUTE",
            "OS-GNU-GETENT",
            "OS-MSYS-GLOBAL-EXCL",
            "OS-GNU-SED-INPLACE",
            "OS-POSIX-TMP",
            "OS-PS7-WEB-RESPONSE",
        ):
            self.assertIn(expected, codes)
        ps_hits = [f for f in findings if f["code"] == "OS-GNU-PS"]
        self.assertEqual(3, len(ps_hits), ps_hits)

    def test_allows_guarded_os_checks_exempt_fences_and_portable_alternatives(self) -> None:
        mod = _load()
        good_md = "\n".join([
            "# Portable",
            "```bash",
            'if [ "$(uname -s)" = "Darwin" ]; then',
            "  route -n get default",
            "else",
            "  ip route show",
            "fi",
            "python -c 'from pathlib import Path; print(Path(\".\").resolve())'",
            "```",
            "```bash linux-only",
            "find . | xargs -r echo",
            "cat /tmp/local.log",
            "```",
        ])
        self.assertEqual([], mod.scan_text("harness/skills/demo/SKILL.md", good_md))

    def test_strict_python3_mode_and_cli_exit_codes(self) -> None:
        mod = _load()
        hits = mod.scan_text("harness/skills/demo/SKILL.md", "```bash\npython3 tool.py status\n```", strict_python3=True)
        self.assertEqual(["OS-PYTHON3-CMD"], [h["code"] for h in hits])
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            skill = root / "harness" / "skills" / "demo" / "SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("```bash\nreadlink -f foo\n```\n", encoding="utf-8")
            self.assertEqual(1, mod.main(["--check", "--root", str(root)]))
            self.assertEqual(2, mod.main(["--root", str(root)]))

    def test_live_repository_passes_portability_check(self) -> None:
        mod = _load()
        self.assertEqual([], mod.scan_repo(ROOT))
        self.assertEqual(0, mod.main(["--check"]))

    def test_inline_backticks_ignored_and_bash_suffix_scanned(self) -> None:
        mod = _load()
        inline_only = "Use ```` ```bash ```` notation carefully.\nsed -i 's/a/b/' file.txt\n"
        self.assertEqual([], mod.scan_text("harness/skills/demo/SKILL.md", inline_only))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sh = root / "harness" / "skills" / "demo" / "run.bash"
            sh.parent.mkdir(parents=True)
            sh.write_text("#!/usr/bin/env bash\nsed -i.bak 's/a/b/' file.txt\n", encoding="utf-8")
            hits = mod.scan_repo(root, paths=["harness/skills/demo"])
            self.assertEqual(["OS-GNU-SED-INPLACE"], [h["code"] for h in hits])

    def test_portable_skill_90_file_budget_gate_and_live_design_skills(self) -> None:
        mod = _load()
        live_hits = mod.check_skill_file_budget(ROOT)
        self.assertEqual([], live_hits)
        self.assertLessEqual(mod.MAX_PORTABLE_SKILL_FILES, 90)
        design_pkg = ROOT / "addons" / "design-skills"
        non_script = [
            f
            for f in design_pkg.rglob("*")
            if f.is_file()
            and not f.is_symlink()
            and not f.relative_to(design_pkg).as_posix().startswith("scripts/")
            and f.relative_to(design_pkg).as_posix() not in mod._BUDGET_EXCLUDE_NAMES
        ]
        self.assertLessEqual(len(non_script), 85, f"design-skills non-script files={len(non_script)}")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            over = root / "addons" / "too-many"
            (over / "refs").mkdir(parents=True)
            (over / "SKILL.md").write_text("# over\n", encoding="utf-8")
            for idx in range(mod.MAX_PORTABLE_SKILL_FILES):
                (over / "refs" / f"f{idx}.md").write_text("ok\n", encoding="utf-8")
            hits = mod.check_skill_file_budget(root)
            self.assertEqual(["OS-SKILL-FILE-BUDGET"], [h["code"] for h in hits])

    def test_945_and_946_portable_skill_contracts(self) -> None:
        mobile = (ROOT / "harness" / "skills" / "test-engineering" / "references" / "mobile-testing.md").read_text(encoding="utf-8")
        bg_ctl = (ROOT / "harness" / "skills" / "test-engineering" / "references" / "android-background-control.md").read_text(encoding="utf-8")
        self.assertIn("Route 0", mobile)
        self.assertIn("android-background-control.md", mobile)
        for needle in ("CHAOS_IDLE_BG_TIMEOUT_S=90", "stop_bg_on_complete", "max_nodes", "DONE_task-"):
            self.assertIn(needle, bg_ctl)
        for forbidden in ("@gmail.com", "/home/mohab", "/media/mohab"):
            self.assertNotIn(forbidden, bg_ctl)
        work_ref = (ROOT / "harness" / "skills" / "work-item" / "references" / "backlog-grooming-and-direct-filing.md").read_text(encoding="utf-8")
        self.assertIn("HTTPSConnection", work_ref)
        self.assertIn("allow_squash_merge", work_ref)
        cache_ref = (ROOT / "harness" / "skills" / "token-and-context-efficiency" / "references" / "cache-and-compaction.md").read_text(encoding="utf-8")
        self.assertIn("CONVERSATION_STATUS_BLOCKED", cache_ref)
        self.assertIn("128x192", cache_ref)
        sec_ref = (ROOT / "harness" / "skills" / "security-audit" / "references" / "review-auth-and-agents.md").read_text(encoding="utf-8")
        self.assertIn("x-goog-user-project", sec_ref)
        self.assertIn("/api/llm-proxy", sec_ref)
        web_pat = (ROOT / "addons" / "design-skills" / "references" / "web-craft" / "web-patterns.md").read_text(encoding="utf-8")
        self.assertIn("CLS = 0.000", web_pat)
        gha_ref = (ROOT / "harness" / "skills" / "ci-cd" / "references" / "github-actions-workflows.md").read_text(encoding="utf-8")
        self.assertIn("a11y-nightly.yml", gha_ref)


if __name__ == "__main__":
    unittest.main()
