"""Regression checks for issue #844 harness solidification."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import ROOT, _TD, load_mod as _load, _rt, _wt  # noqa: E402
import json
import re
import sys
import unittest
from pathlib import Path
class HarnessSolidificationTests(unittest.TestCase):
 def test_ten_host_parity_symmetry(self) -> None:
  agb = json.loads(_rt(ROOT / "scripts/ci/agent_guidance_budget.json"))
  par = json.loads(_rt(ROOT / "scripts/ci/agent_harness_parity.json"))
  idx = json.loads(_rt(ROOT / "harness/manifests/harness-index.json"))
  globs_hosts = set(agb["host_skill_metadata_globs"].keys())
  mandated_hosts = set(agb["mandated_chain"]["hosts"])
  parity_hosts = set(par["hosts"])
  index_hosts = set(idx["hosts"])
  self.assertEqual(len(globs_hosts), 10)
  self.assertEqual(globs_hosts, mandated_hosts)
  self.assertEqual(globs_hosts, parity_hosts)
  self.assertEqual(globs_hosts, index_hosts)
  explore_hosts = _rt(ROOT / "docs/guides/explore-hosts.md")
  self.assertIn("| openbot | no |", explore_hosts)
  intake_cap = next(c for c in par["capabilities"] if c["id"] == "user_prompt_architect_intake")
  for hook_host in idx["hookHosts"]:
   self.assertEqual(intake_cap[hook_host], ["harness/runtime/architect_intake.py"], hook_host)
  guard = _load("test_solid_guard", ROOT / "harness/hooks/guard.py")
  boot03 = _rt(ROOT / "installer/bootstrap_parts/03.py")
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
  router = _rt(ROOT / "harness/skills/chaos-engine/SKILL.md")
  route_table = _rt(ROOT / "harness/skills/chaos-engine/route-table.md")
  self.assertNotIn("HARNESS-ROUTES", router)
  self.assertIn("brain skill", router)
  self.assertIn("brain catalog", router)
  self.assertIn("harness-index.json", route_table)
  self.assertLessEqual(len(route_table.encode("utf-8")), 600)
  with _TD() as tmp:
   hcopy = Path(tmp) / "harness"
   (hcopy / "skills/chaos-engine").mkdir(parents=True)
   (hcopy / "references").mkdir(parents=True)
   (hcopy / "skills/chaos-engine/SKILL.md").write_text(
    router + "\n<!-- HARNESS-ROUTES:START --><!-- HARNESS-ROUTES:END -->\n",
    encoding="utf-8",
   )
   _wt(hcopy / "skills/chaos-engine/route-table.md", route_table)
   findings = harness_idx.route_surface_findings(hcopy)
   self.assertTrue(findings, "Expected route_surface_findings to flag static HARNESS-ROUTES regression")
 def test_active_references_reachable_and_explore_has_no_escape_links(self) -> None:
  reach = _load("test_solid_reach", ROOT / "scripts/ci/harness_reachability.py")
  reached, broken = reach.link_walk(ROOT, "harness/skills/chaos-engine/SKILL.md")
  self.assertEqual(broken, [], f"Broken markdown links: {broken}")
  from runtime import harness_map as _hm
  tracked = {f"harness/{rel}" for _, rel in _hm.mapped_files(ROOT / "harness")}
  for expected in (
   "harness/companions/micro-worker.md",
   "harness/references/box-durability.md",
   "harness/references/preserved-decisions.md",
   "harness/references/rules-source.md",
   "harness/references/stage-gates.md",
   "harness/references/visual-plans.md",
  ):
   self.assertTrue((ROOT / expected).is_file(), expected)
   self.assertIn(expected, tracked, f"{expected} missing from harness_map.entries")
  explore_text = _rt(ROOT / "harness/skills/explore/SKILL.md")
  self.assertNotIn("../../../docs/guides/", explore_text)
  route_table_text = _rt(ROOT / "harness/skills/chaos-engine/route-table.md")
  self.assertNotIn("../../../docs/guides/", route_table_text)
 def test_incident_rca_matches_two_strike_law(self) -> None:
  rca = _rt(ROOT / "harness/skills/incident-rca/SKILL.md")
  self.assertNotIn("3 failed fixes", rca)
  self.assertIn("Two-Strike: 2 failed hotfixes", rca)
 def test_skill_listing_budget_and_session_start_tightened(self) -> None:
  vag = _load("test_solid_vag", ROOT / "scripts/ci/validate_agent_guidance.py")
  agb = json.loads(_rt(ROOT / "scripts/ci/agent_guidance_budget.json"))
  for host, globs in agb["host_skill_metadata_globs"].items():
   chars = vag.skill_listing_chars(ROOT, globs)
   self.assertLessEqual(chars, 3265, f"Listing budget grew back on {host}: {chars}")
  always = json.loads(_rt(ROOT / "harness/manifests/always-loaded-budget.json"))
  self.assertLessEqual(always["bytes"], 8825)
  if str(ROOT / "harness") not in sys.path:
   sys.path.insert(0, str(ROOT / "harness"))
  lifecycle = _load("test_solid_lifecycle", ROOT / "harness/hooks/lifecycle.py")
  ctx = lifecycle.session_start_context("harness", "plugin", project=ROOT)
  self.assertGreater(len(ctx), 0)
  self.assertLessEqual(len(ctx.encode("utf-8")), lifecycle.SESSION_START_MAX_BYTES)
  self.assertEqual(vag.skill_listing_chars(ROOT, ["harness/skills/does-not-exist-*/SKILL.md"]), 0)
 def test_domain_skills_route_to_valid_brain_cli_subcommands(self) -> None:
  valid_brain_cmds = {"map", "kg-query", "kg-add", "tunnel", "explain"}
  brain_src = _rt(ROOT / "harness/runtime/brain_bridge.py")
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
   body = _rt(ROOT / "harness" / "skills" / skill_rel)
   for tok in tokens:
    self.assertIn(tok, body, f"{skill_rel} missing Brain token {tok!r}")
   for match in re.finditer(r"tool\.py brain ([a-z|-]+)", body):
    for subcmd in match.group(1).split("|"):
     self.assertIn(subcmd, valid_brain_cmds, f"{skill_rel} cites invalid brain subcmd {subcmd!r}")
if __name__ == "__main__":
 unittest.main()
