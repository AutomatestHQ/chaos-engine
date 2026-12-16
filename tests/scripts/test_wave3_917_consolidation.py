"""Consolidation & conformance gate regression tests for Wave 3 (#917)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestWave3Consolidation917(unittest.TestCase):
    def test_req1_thin_copilot_pointer_single_testing_rule_and_legacy_strip(self) -> None:
        if str(ROOT / "harness") not in sys.path:
            sys.path.insert(0, str(ROOT / "harness"))
        from runtime import hosts as hosts_02
        rules_source = _load("ce_917_rules_source", "harness/runtime/rules_source.py")

        copilot = hosts_02.copilot_instruction_block()
        agents = hosts_02.agents_md_block()
        self.assertLessEqual(len(copilot.splitlines()), 10)
        self.assertIn("../AGENTS.md", copilot)
        self.assertNotIn("## Testing", copilot)
        self.assertNotIn("SKILL.md", copilot)

        self.assertLessEqual(len(agents.splitlines()), 100)
        self.assertLess(len(agents.encode("utf-8")), 4096)
        self.assertEqual(1, agents.count("## Testing"))
        self.assertIn("test-design.md", agents)
        self.assertIn(".claude/rules/testing.md", agents)

        legacy_copilot = (
            "<!-- CHAOSENGINE:START -->\n"
            "Read `.chaos-engine/skills/chaos-engine/SKILL.md` and `../.chaos-engine/tool.py`.\n"
            "## Testing\n- long duplicated rule body\n"
            "<!-- CHAOSENGINE:END -->\n"
        )
        merged_copilot = hosts_02.merge_instruction(
            legacy_copilot.encode("utf-8"),
            copilot,
            relative=".github/copilot-instructions.md",
        ).decode("utf-8")
        self.assertEqual(copilot, merged_copilot)

        self.assertEqual([], rules_source.policy_drift())
        vag = _load("ce_917_vag_req1", "scripts/ci/validate_agent_guidance.py")
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            (proj / ".github").mkdir(parents=True)
            (proj / "AGENTS.md").write_text(agents, encoding="utf-8")
            (proj / ".github/copilot-instructions.md").write_text(copilot, encoding="utf-8")
            self.assertEqual([], vag.cross_host_duplication_findings(proj))
            (proj / ".github/copilot-instructions.md").write_text(
                copilot + "\nBefore every task, follow the canonical ChaosEngine skill.\n",
                encoding="utf-8",
            )
            self.assertTrue(vag.cross_host_duplication_findings(proj))

    def test_req2_ten_host_standardization_install_docs_and_llms_check(self) -> None:
        phrase = "8 hook-integrated hosts + 2 instruction-only bots = 10 supported host targets"
        for rel in (
            "README.md",
            "harness/skills/chaos-engine/SKILL.md",
            "harness/references/host-parity-matrix.md",
            "llms.txt",
        ):
            self.assertIn(phrase, (ROOT / rel).read_text(encoding="utf-8"), rel)
        for rel in ("install.ps1", "harness/references/roles.md", "CONTRIBUTING.md"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("INSTALL.md", text, rel)
            self.assertIn("docs/install.md", text, rel)

        gen_ref = _load("ce_917_gen_ref", "scripts/docs/gen_reference.py")
        self.assertEqual([], gen_ref.validate_llms_txt(ROOT))
        with tempfile.TemporaryDirectory() as td:
            fx = Path(td)
            (fx / "VERSION").write_text((ROOT / "VERSION").read_text(encoding="utf-8"), encoding="utf-8")
            (fx / "llms.txt").write_text("# stale\n", encoding="utf-8")
            self.assertTrue(gen_ref.validate_llms_txt(fx))

    def test_req3_orchestrated_relocation_and_always_loaded_budget(self) -> None:
        budget = json.loads((ROOT / "harness/manifests/always-loaded-budget.json").read_text(encoding="utf-8"))
        self.assertLessEqual(budget["bytes"], 7200)

        skill_text = (ROOT / "harness/skills/chaos-engine/SKILL.md").read_text(encoding="utf-8")
        for relocated in (
            "epic-skips-free",
            "epic-no-second-free",
            "follows-adv-or-ci-report",
            "quota miss stays at `high`",
            "Do not read `.chaos-engine/hooks/*.py`",
            "HARNESS-ROUTES",
        ):
            self.assertNotIn(relocated, skill_text)
        for pillar in ("caveman=ultra", "ponytail=ultra", "radio silence", "ChaosBrain", "Sticky task tracker"):
            self.assertIn(pillar, skill_text)

    def test_req4_req5_disposition_stubs_and_brain_cli_unification(self) -> None:
        for rel in (
            "harness/references/level-1-catalog.md",
            "harness/references/catalog.md",
            "harness/references/harness-map.md",
            "harness/references/router-contract.md",
            "harness/references/zero-llm-catalog.md",
            "harness/skills/chaos-engine/route-table.md",
        ):
            raw = (ROOT / rel).read_bytes()
            self.assertLessEqual(len(raw), 600, rel)
        self.assertLessEqual(len((ROOT / "harness/tool.py").read_text(encoding="utf-8").splitlines()), 1700)

        cat = subprocess.run(
            [sys.executable, str(ROOT / "harness/tool.py"), "brain", "catalog", "--family", "delivery"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, cat.returncode, cat.stderr)
        self.assertIn("| name | kind |", cat.stdout)

        alias = subprocess.run(
            [sys.executable, str(ROOT / "harness/tool.py"), "catalog", "--family", "delivery"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, alias.returncode, alias.stderr)
        self.assertEqual(cat.stdout, alias.stdout)

    def test_req6_path_agnostic_cli_forwarding_and_state_path(self) -> None:
        cli_mod = _load("ce_917_installer_cli", "installer/cli.py")
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "proj"
            (proj / ".chaos-engine").mkdir(parents=True)
            local_tool = proj / ".chaos-engine" / "tool.py"
            local_tool.write_text("# local\n", encoding="utf-8")
            resolved = cli_mod.resolve_tool_py(proj)
            self.assertEqual(local_tool.resolve(), resolved)

        res = subprocess.run(
            [sys.executable, "-m", "installer.cli", "tool", "state-path"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, res.returncode, res.stderr)
        self.assertIn(".chaos-engine-state", res.stdout)

    def test_req7_review_floor_and_phase5_ci_gates(self) -> None:
        for rel in (
            "harness/references/design-review-video-checklist.md",
            "harness/references/iterative-flow.md",
            "addons/design-skills/references/craft/web-design.md",
        ):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("delivery-cycle.md", text, rel)

        vag = _load("ce_917_vag", "scripts/ci/validate_agent_guidance.py")
        vs = _load("ce_917_vs", "scripts/ci/validate_skills.py")
        self.assertEqual([], vag.root_and_host_entry_cap_findings(ROOT))
        self.assertEqual([], vag.cross_host_duplication_findings(ROOT))
        self.assertEqual([], vs.check_agentskills_frontmatter_and_body(ROOT))
        self.assertEqual([], vs.check_portable_skill_path_hygiene(ROOT))

        with tempfile.TemporaryDirectory() as td:
            fx = Path(td)
            (fx / "harness/skills/bad-skill").mkdir(parents=True)
            (fx / "harness/identity.md").write_text("# id\n", encoding="utf-8")
            (fx / "harness/skills/bad-skill/SKILL.md").write_text(
                "---\nname: [invalid: yaml\n---\nRun python3 .chaos-engine/tool.py check\n",
                encoding="utf-8",
            )
            bad = vs.check_agentskills_frontmatter_and_body(fx) + vs.check_portable_skill_path_hygiene(fx)
            self.assertTrue(any("yaml" in m.lower() or "portability" in m.lower() or "tool.py" in m for m in bad), bad)
