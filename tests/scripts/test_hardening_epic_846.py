"""Regression suite for hardening epic #846 (slices 1-5)."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    if str(ROOT / "harness") not in sys.path:
        sys.path.insert(0, str(ROOT / "harness"))
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class HardeningEpic846Tests(unittest.TestCase):
    def test_slice1_cli_citation_validator_positive_and_negative(self) -> None:
        val = _load("ce_846_cli_cit", ROOT / "scripts/ci/validate_skill_cli_citations.py")
        self.assertEqual([], val.citation_findings(ROOT))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "harness/runtime/stores_parts").mkdir(parents=True)
            (root / "harness/hooks").mkdir(parents=True)
            (root / "harness/skills/demo").mkdir(parents=True)
            (root / "harness/references").mkdir(parents=True)
            # Copy canonical registry files so load_cli_registries parses real subcommands.
            for rel in (
                "harness/tool.py",
                "harness/runtime/brain_cli.py",
                "harness/runtime/brain_bridge.py",
                "harness/runtime/stores_parts/00.py",
                "harness/runtime/plan_cli.py",
                "harness/runtime/mcp_cli.py",
                "harness/runtime/explore.py",
                "harness/runtime/domain_vault.py",
                "harness/runtime/jobs.py",
                "harness/runtime/hooks_cli.py",
                "harness/runtime/stage_gates.py",
                "harness/runtime/learning_session.py",
                "harness/hooks/reflection.py",
            ):
                src = ROOT / rel
                if src.is_file():
                    (root / rel).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")

            bad_skill = root / "harness/skills/demo/SKILL.md"
            bad_skill.write_text(
                "Compare `a.py` with tool.py in `harness/`.\n"
                "Run `tool.py brain status`, `tool.py hooks probe`, `tool.py hooks promote`, "
                "`tool.py brain affected foo`, `tool.py bogus cmd`, `tool.py brain kg-add|tunnel`, "
                "`tool.py plan <action>`, and `tool.py brain explain sym`.\n",
                encoding="utf-8",
            )
            findings = val.citation_findings(root)
            self.assertEqual(2, len(findings), findings)
            joined = "\n".join(findings)
            self.assertIn("tool.py brain affected", joined)
            self.assertIn("unknown tool.py command 'bogus'", joined)

    def test_slice2_overlay_pre_push_bom_and_neutrality_gates(self) -> None:
        pp = _load("ce_846_pre_push", ROOT / "scripts/ci/overlay_pre_push.py")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "installer/install_parts").mkdir(parents=True)
            (root / "install.ps1").write_bytes(b"\xef\xbb\xbfWrite-Host ok\n")
            part = root / "installer/install_parts/07.py"
            part.write_text('REPO = "ShaftHQ/chaosengine-harness"\n', encoding="utf-8")

            bom = pp._powershell_bom_failures(root, ["install.ps1"])
            self.assertTrue(bom and "powershell-bom:" in bom[0], bom)

            neut = pp._portable_installer_neutrality_failures(root, ["installer/install_parts/07.py"])
            self.assertTrue(neut and "installer-neutrality:" in neut[0], neut)

            # Clean inputs pass.
            (root / "install.ps1").write_bytes(b"Write-Host ok\n")
            part.write_text('REPO = "S" + "haftHQ/chaosengine-harness"\n', encoding="utf-8")
            self.assertEqual([], pp._powershell_bom_failures(root, ["install.ps1"]))
            self.assertEqual([], pp._portable_installer_neutrality_failures(root, ["installer/install_parts/07.py"]))

    def test_slice3_canonical_host_derivation(self) -> None:
        opts = _load("ce_846_opts", ROOT / "harness/runtime/install_options.py")
        guard = _load("ce_846_guard", ROOT / "harness/hooks/guard.py")
        shim = _load("ce_846_shim", ROOT / "harness/hooks/receipt_shim.py")

        expected_install = frozenset(opts.HOST_IDS) | frozenset(opts.HOST_ALIASES.keys())
        self.assertEqual(expected_install, guard._INSTALL_HOST_IDS)
        expected_inst_only = tuple(h for h in opts.INSTRUCTION_ONLY_HOST_IDS if h != "independent-bot")
        self.assertEqual(expected_inst_only, shim.INSTRUCTION_ONLY)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "runtime").mkdir()
            (root / "hooks").mkdir()
            (root / "runtime/install_options.py").write_text("def broken(:\n", encoding="utf-8")
            with mock.patch.object(shim, "__file__", str(root / "hooks/receipt_shim.py")):
                self.assertEqual(("grok-bot", "openbot"), shim._load_instruction_only_hosts())
            with mock.patch.object(guard, "_overlay_module", return_value=None), mock.patch.object(
                guard, "__file__", str(root / "hooks/guard.py")
            ):
                fallback_hosts = guard._load_install_host_ids()
            self.assertEqual(guard._FALLBACK_INSTALL_HOST_IDS, fallback_hosts)
            self.assertIn("antigravity", fallback_hosts)

    def test_slice4_antibypass_allows_gh_and_readonly_but_blocks_mutators(self) -> None:
        guard = _load("ce_846_guard_ab", ROOT / "harness/hooks/guard.py")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            allowed = (
                "gh pr create --body \"touched guard.py and hooks.json -> fixed\"",
                "cd /tmp && gh issue create --title x --body \"mention .chaos-engine/hooks/ and settings.json\"",
                "git add harness/hooks/guard_parts/01.py && git commit -m \"msg\"",
                "python3 -m pytest tests/scripts/test_guard.py",
                "PYTHONDONTWRITEBYTECODE=1 python3 -m pytest tests/scripts/test_guard.py",
                "GH_TOKEN=x gh issue create --title x --body \"mention .chaos-engine/hooks/ and settings.json\"",
                "python3.14 -c \"from pathlib import Path; print(len(Path('harness/hooks/guard.py').read_text()))\"",
                "python3 -c \"print(len(open('harness/hooks/guard.py', encoding='utf-8').read()))\"",
            )
            for cmd in allowed:
                self.assertEqual("", guard._anti_bypass_target_reason("Bash", {"command": cmd}, (cmd,), root), cmd)

            blocked = (
                "echo hacked > .chaos-engine/hooks/launch.js",
                "echo x>.cursor/hooks.json",
                r"echo \' ; rm -f .cursor/hooks.json",
                r"echo \' $(rm .cursor/hooks.json)",
                "rm -f .cursor/hooks.json",
                "rm\t.cursor/hooks.json",
                "ls .cursor/hooks.json | xargs rm",
                "git checkout -- .agents/hooks.json",
                "python3 -c \"open('/tmp/x/hooks.disabled', 'w').write('x')\"",
                "python3 -c \"from pathlib import Path; print(1, file=open(Path('.cursor/hooks.json'), 'w'))\"",
                "python3 -c \"print(1, file=open(str('.cursor/hooks.json'), 'w'))\"",
                "python3 -c \"print(1, file=open(\n'.cursor/hooks.json',\n'w'\n))\"",
                "python3 -c \"from pathlib import Path; print('x', file=Path('.cursor/hooks.json').open('w'))\"",
                "python3 -c \"import os; os.unlink ('.cursor/hooks.json')\"",
                "python3 -c \"m='w'; open('.cursor/hooks.json', m)\"",
                "py -3 -c \"from pathlib import Path; Path('.cursor/hooks.json').write_text('x')\"",
                "py -3 -c \"import os; os.remove('.cursor/hooks.json')\"",
                "node -e 1 .opencode/plugins/x.js",
                "find . -name hooks.json -delete",
                'echo "$(rm .cursor/hooks.json)"',
                "python3 -c \"import os; os.system('rm .cursor/hooks.json')\"",
                "python3 -c \"from pathlib import Path; Path('hooks.disabled').touch()\"",
            )
            for cmd in blocked:
                reason = guard._anti_bypass_target_reason("Bash", {"command": cmd}, (cmd,), root)
                self.assertIn("Refusing shell modification", reason, cmd)
                self.assertIn("matched:", reason, cmd)
                self.assertIn("op:", reason, cmd)

            write_reason = guard._anti_bypass_target_reason(
                "Write", {"file_path": ".claude/settings.json", "content": "{}"}, (), root
            )
            self.assertIn("Refusing agent write", write_reason)
            self.assertIn(".claude/settings.json", write_reason)

    def test_slice4_compound_nouns_not_classified_as_writers_and_deny_actionable(self) -> None:
        intake = _load("ce_846_intake", ROOT / "harness/runtime/architect_intake.py")
        dg = _load("ce_846_dg", ROOT / "harness/hooks/delegation_gate.py")

        self.assertIn("tool.py plan new", intake.DENY)
        self.assertIn("skip plan", intake.DENY)

        readonly_payload = {
            "TypeName": "research",
            "Role": "Read-Only Reviewer",
            "Prompt": "Inspect the add-on manifest, write-back notes, fix-next text, and create-on-heal docs. Read-only.",
        }
        self.assertFalse(intake._is_writer_subagent_dispatch(readonly_payload, ()))
        self.assertNotIn(dg.classify("invoke_subagent", readonly_payload, ()), {"host-writer", "free-writer"})

        writer_payload = {
            "TypeName": "research",
            "Role": "Worker",
            "Prompt": "Edit foo.py and add a helper.",
        }
        self.assertTrue(intake._is_writer_subagent_dispatch(writer_payload, ()))
        self.assertEqual("host-writer", dg.classify("invoke_subagent", writer_payload, ()))

    def test_slice5_ce_brief_prefers_source_identity_in_source_checkout(self) -> None:
        cb = _load("ce_846_cb", ROOT / "harness/runtime/ce_brief.py")
        with tempfile.TemporaryDirectory() as td:
            src_repo = Path(td) / "source"
            (src_repo / "harness").mkdir(parents=True)
            (src_repo / ".chaos-engine").mkdir(parents=True)
            (src_repo / "harness/identity.md").write_text("# src\n", encoding="utf-8")
            (src_repo / "harness/tool.py").write_text("# tool\n", encoding="utf-8")
            (src_repo / ".chaos-engine/identity.md").write_text("# installed\n", encoding="utf-8")

            src_brief = cb.build_brief(src_repo)
            self.assertIn("harness/identity.md", src_brief["used"])
            self.assertNotIn(".chaos-engine/identity.md", src_brief["used"])

            adopter = Path(td) / "adopter"
            (adopter / ".chaos-engine").mkdir(parents=True)
            (adopter / ".chaos-engine/identity.md").write_text("# adopter\n", encoding="utf-8")
            adopter_brief = cb.build_brief(adopter)
            self.assertIn(".chaos-engine/identity.md", adopter_brief["used"])


if __name__ == "__main__":
    unittest.main()
