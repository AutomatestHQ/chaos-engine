"""Regression checks for issue #844 harness solidification."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class HarnessSolidificationTests(unittest.TestCase):
    def test_ten_host_parity_symmetry(self) -> None:
        agb = json.loads((ROOT / "scripts/ci/agent_guidance_budget.json").read_text(encoding="utf-8"))
        par = json.loads((ROOT / "scripts/ci/agent_harness_parity.json").read_text(encoding="utf-8"))
        idx = json.loads((ROOT / "harness/manifests/harness-index.json").read_text(encoding="utf-8"))

        globs_hosts = set(agb["host_skill_metadata_globs"].keys())
        mandated_hosts = set(agb["mandated_chain"]["hosts"])
        parity_hosts = set(par["hosts"])
        index_hosts = set(idx["hosts"])

        self.assertEqual(len(globs_hosts), 10)
        self.assertEqual(globs_hosts, mandated_hosts)
        self.assertEqual(globs_hosts, parity_hosts)
        self.assertEqual(globs_hosts, index_hosts)

        explore_hosts = (ROOT / "docs/guides/explore-hosts.md").read_text(encoding="utf-8")
        self.assertIn("| openbot | no |", explore_hosts)

        intake_cap = next(c for c in par["capabilities"] if c["id"] == "user_prompt_architect_intake")
        for hook_host in idx["hookHosts"]:
            self.assertEqual(intake_cap[hook_host], ["harness/runtime/architect_intake.py"], hook_host)

        # Runtime closed sets match the 10-host installer list (#844).
        guard = _load("test_solid_guard", ROOT / "harness/hooks/guard.py")
        boot03 = (ROOT / "installer/bootstrap_parts/03.py").read_text(encoding="utf-8")
        m_ids = re.search(r"INSTALL_HOST_IDS\s*=\s*\((.*?)\)", boot03, re.S)
        self.assertIsNotNone(m_ids)
        installer_hosts = set(re.findall(r'"([a-z-]+)"', m_ids.group(1)))
        self.assertIn("openbot", installer_hosts)
        self.assertTrue(installer_hosts <= set(guard._INSTALL_HOST_IDS), installer_hosts - set(guard._INSTALL_HOST_IDS))

        shim = _load("test_solid_shim", ROOT / "harness/hooks/receipt_shim.py")
        self.assertEqual({"grok-bot", "openbot"}, set(shim.INSTRUCTION_ONLY))

    def test_route_table_covers_every_harness_routes_skill(self) -> None:
        harness_idx = _load("test_solid_harness_index", ROOT / "harness/runtime/harness_index.py")
        self.assertEqual([], harness_idx.route_surface_findings(ROOT / "harness"))

        router = (ROOT / "harness/skills/chaos-engine/SKILL.md").read_text(encoding="utf-8")
        route_table = (ROOT / "harness/skills/chaos-engine/route-table.md").read_text(encoding="utf-8")

        m = re.search(r"<!-- HARNESS-ROUTES:START -->(.*?)<!-- HARNESS-ROUTES:END -->", router, re.S)
        self.assertIsNotNone(m)
        routed_skills = re.findall(r"\.\./([a-z0-9-]+)/SKILL\.md", m.group(1))
        self.assertIn("explore", routed_skills)
        self.assertIn("brain-retrieval", routed_skills)
        for skill in routed_skills:
            self.assertIn(f"../{skill}/SKILL.md", route_table, f"Missing route row for {skill}")

        # Negative check: dropping a route-table row fails harness_index.route_surface_findings.
        with tempfile.TemporaryDirectory() as tmp:
            hcopy = Path(tmp) / "harness"
            (hcopy / "skills/chaos-engine").mkdir(parents=True)
            (hcopy / "references").mkdir(parents=True)
            shutil.copy2(ROOT / "harness/skills/chaos-engine/SKILL.md", hcopy / "skills/chaos-engine/SKILL.md")
            broken_rt = "\n".join(
                line for line in route_table.splitlines() if "../explore/SKILL.md" not in line
            ) + "\n"
            (hcopy / "skills/chaos-engine/route-table.md").write_text(broken_rt, encoding="utf-8")
            findings = harness_idx.route_surface_findings(hcopy)
            self.assertTrue(findings, "Expected route_surface_findings to flag missing explore route")

    def test_active_references_reachable_and_explore_has_no_escape_links(self) -> None:
        reach = _load("test_solid_reach", ROOT / "scripts/ci/harness_reachability.py")
        reached, broken = reach.link_walk(ROOT, "harness/skills/chaos-engine/SKILL.md")
        self.assertEqual(broken, [], f"Broken markdown links: {broken}")

        for expected in (
            "harness/companions/micro-worker.md",
            "harness/references/box-durability.md",
            "harness/references/preserved-decisions.md",
            "harness/references/rules-source.md",
            "harness/references/stage-gates.md",
            "harness/references/visual-plans.md",
        ):
            self.assertIn(expected, reached, f"{expected} unreachable from chaos-engine/SKILL.md")

        explore_text = (ROOT / "harness/skills/explore/SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("../../../docs/guides/", explore_text)
        route_table_text = (ROOT / "harness/skills/chaos-engine/route-table.md").read_text(encoding="utf-8")
        self.assertNotIn("../../../docs/guides/", route_table_text)

    def test_incident_rca_matches_two_strike_law(self) -> None:
        rca = (ROOT / "harness/skills/incident-rca/SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("3 failed fixes", rca)
        self.assertIn("Two-Strike: 2 failed hotfixes", rca)

    def test_skill_listing_budget_and_session_start_tightened(self) -> None:
        vag = _load("test_solid_vag", ROOT / "scripts/ci/validate_agent_guidance.py")
        agb = json.loads((ROOT / "scripts/ci/agent_guidance_budget.json").read_text(encoding="utf-8"))
        for host, globs in agb["host_skill_metadata_globs"].items():
            chars = vag.skill_listing_chars(ROOT, globs)
            self.assertLessEqual(chars, 3265, f"Listing budget grew back on {host}: {chars}")

        always = json.loads((ROOT / "harness/manifests/always-loaded-budget.json").read_text(encoding="utf-8"))
        self.assertLessEqual(always["bytes"], 8825)

        if str(ROOT / "harness") not in sys.path:
            sys.path.insert(0, str(ROOT / "harness"))
        lifecycle = _load("test_solid_lifecycle", ROOT / "harness/hooks/lifecycle.py")
        ctx = lifecycle.session_start_context("harness", "plugin", project=ROOT)
        self.assertGreater(len(ctx), 0)
        self.assertLessEqual(len(ctx.encode("utf-8")), lifecycle.SESSION_START_MAX_BYTES)

        # Boundary: invalid non-existent glob returns 0 chars cleanly.
        self.assertEqual(vag.skill_listing_chars(ROOT, ["harness/skills/does-not-exist-*/SKILL.md"]), 0)

    def test_domain_skills_route_to_valid_brain_cli_subcommands(self) -> None:
        valid_brain_cmds = {"map", "kg-query", "kg-add", "tunnel", "explain"}
        brain_src = (ROOT / "harness/runtime/brain_bridge.py").read_text(encoding="utf-8")
        for cmd in valid_brain_cmds:
            self.assertIn(f'command == "{cmd}"', brain_src)

        expected_tokens = {
            "architect/SKILL.md": ("--store graphify", "--store mempalace", "memory query"),
            "explore/references/codebase-onboarding.md": ("brain explain", "--store mempalace", "memory query"),
            "incident-rca/SKILL.md": ("--store mempalace", "graphify affected|path", "memory query"),
            "engineering-craft/SKILL.md": ("brain explain", "graphify query|affected", "memory query"),
            "security-audit/SKILL.md": ("graphify path|explain", "memory query"),
            "product-discovery/SKILL.md": ("memory query", "--store mempalace"),
            "work-item/SKILL.md": ("--store mempalace", "memory query"),
            "token-and-context-efficiency/SKILL.md": ("brain explain", "--store mempalace", "memory query"),
            "self-improve/SKILL.md": ("memory save --stdin", "brain kg-add|tunnel", "Graphify"),
        }
        for skill_rel, tokens in expected_tokens.items():
            body = (ROOT / "harness" / "skills" / skill_rel).read_text(encoding="utf-8")
            for tok in tokens:
                self.assertIn(tok, body, f"{skill_rel} missing Brain token {tok!r}")
            # Validate every cited `tool.py brain <subcmd>` against brain_bridge.py commands.
            for match in re.finditer(r"tool\.py brain ([a-z|-]+)", body):
                for subcmd in match.group(1).split("|"):
                    self.assertIn(subcmd, valid_brain_cmds, f"{skill_rel} cites invalid brain subcmd {subcmd!r}")


if __name__ == "__main__":
    unittest.main()
