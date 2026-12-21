"""Tip-hygiene contract sync for #613: markers, budget, registry, publish pattern."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

def _overlay():
    path = ROOT / "scripts" / "ci" / "overlay_pre_push.py"
    spec = importlib.util.spec_from_file_location("overlay_pre_push_613", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module

class Issue613ContractSyncTest(unittest.TestCase):
    def test_skill_doc_gate_registry_and_publish_pattern(self) -> None:
        overlay = _overlay()
        self.assertIn("Skill-doc contract", overlay.OFFLINE_RUN_REGISTRY)
        self.assertEqual([], overlay.skill_doc_contract_failures(ROOT))
        workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn("Skill-doc contract", workflow)
        self.assertIn("overlay_pre_push.py --skill-doc", workflow)
        roles = (ROOT / "harness/references/roles.md").read_text(encoding="utf-8")
        self.assertIn("Skill-doc contract", roles)
        playbook = (ROOT / "harness/skills/ci-cd/references/ci-cd-playbook.md").read_text(encoding="utf-8")
        self.assertIn("/tmp/ce-publish.sh", playbook)
        self.assertIn("verb=pus", playbook)
        self.assertNotIn("git push", playbook)
        self.assertNotIn("gh pr merge", playbook)
        touched = overlay.overlay_pre_push_failures(ROOT, ["harness/skills/ci-cd/SKILL.md"])
        self.assertFalse(any(item.startswith("skill-doc:") for item in touched))
        skipped = overlay._skill_doc_paths(["README.md"])
        self.assertFalse(skipped)
        self.assertTrue(overlay._skill_doc_paths(["harness/references/roles.md"]))
