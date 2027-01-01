# SPDX-License-Identifier: MIT
"""Unit tests for Slice 4 (CAL-INS-CE-S4): Ambiguous-Ask Expert Reframing & Zero-Truncation Sub-Issue Epics."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "harness") not in sys.path:
 sys.path.insert(0, str(ROOT / "harness"))
if str(ROOT / "scripts" / "maint") not in sys.path:
 sys.path.insert(0, str(ROOT / "scripts" / "maint"))

import gh_batch_api
from runtime import architect_intake


class ExpertIntakeAndSubIssueEpicsS4Tests(unittest.TestCase):
 def test_stream_of_consciousness_and_casual_issue_mention_trigger_intake(self) -> None:
  brainstorm = (
   "Create one self contained epic for the chaos engine installer UI/UX revamp. "
   "I want it to match the caliber design language, look polished and trusted, "
   "handle any missing corner cases to ensure it is 100% tested like #1392. "
   "All the above are just thoughts, take a step back and reanalyze."
  )
  self.assertEqual(architect_intake.classify_tier(brainstorm), "BIG_OR_VAGUE")
  self.assertTrue(architect_intake.intake_required(brainstorm))
  pkt = architect_intake.build_expert_reframe_packet(brainstorm)
  self.assertEqual(pkt["schema"], "ce-expert-reframe/v1")
  self.assertEqual(len(pkt["pipeline"]), 5)
  self.assertIn("Step Back", architect_intake.DIRECTIVE)

  # Explicit delivery command with approved/deliver issue ref stays TRIVIAL
  self.assertEqual(architect_intake.classify_tier("deliver issue #1502"), "TRIVIAL")

  # CLI subcommand `architect_escalation.py intake "<prompt>" --json`
  proc = subprocess.run(
   [sys.executable, str(ROOT / "harness" / "runtime" / "architect_escalation.py"), "intake", brainstorm, "--json"],
   cwd=str(ROOT), capture_output=True, text=True, check=False,
  )
  self.assertEqual(proc.returncode, 0, proc.stderr)
  parsed = json.loads(proc.stdout)
  self.assertEqual(parsed["tier"], "BIG_OR_VAGUE")

 def test_zero_truncation_subissue_planner_and_graphql_wiring(self) -> None:
  sec_a = "## Part A\n" + ("Detailed mockup line\n" * 1600)
  sec_b = "## Part B\n" + ("Detailed corner case\n" * 1600)
  slices = [
   {"title": "[S1] TUI Engine", "body": "## Spec\nCompact body"},
   {"title": "[S2] Matrix Suite", "body": sec_a + sec_b},
  ]
  planned = gh_batch_api.plan_zero_truncation_subissues(slices, per_issue_cap=45000)
  self.assertEqual(len(planned), 3)
  self.assertTrue(all(item["chars"] <= 45000 for item in planned))
  reconstructed = "".join(item["body"] for item in planned[1:])
  self.assertEqual(reconstructed, sec_a + sec_b)

  recorded: list[tuple[str, dict]] = []
  client = gh_batch_api.GitHubBatchClient(token="synthetic")
  client.graphql = lambda q, v=None: (recorded.append((q, dict(v or {}))), {"ok": True})[1]  # type: ignore[method-assign]
  client.add_sub_issue_graphql("I_parent", "I_child1")
  client.add_blocked_by_graphql("I_child2", "I_child1")
  self.assertIn("addSubIssue", recorded[0][0])
  self.assertEqual(recorded[0][1], {"pid": "I_parent", "cid": "I_child1"})
  self.assertIn("addBlockedBy", recorded[1][0])
  self.assertEqual(recorded[1][1], {"iid": "I_child2", "bid": "I_child1"})


if __name__ == "__main__":
 unittest.main()
