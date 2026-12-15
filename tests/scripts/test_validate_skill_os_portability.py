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
            "free -g",
            "ip route show",
            "sed -i 's/a/b/' config.txt",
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
            "OS-GNU-SED-INPLACE",
            "OS-POSIX-TMP",
            "OS-PS7-WEB-RESPONSE",
        ):
            self.assertIn(expected, codes)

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


if __name__ == "__main__":
    unittest.main()
