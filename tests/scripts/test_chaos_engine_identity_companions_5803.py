"""Tests for identity.md and implementation companion enforcement (#5806/#5807)."""

from __future__ import annotations

import sys

import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import hooks_root, installer_entry, references_root, runtime_root, skills_root  # noqa: E402


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class IdentityMdTests(unittest.TestCase):
    def test_seed_and_truth_protection(self):
        mod = load(runtime_root(ROOT) / "identity_md.py", "identity_md_5803")
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            overlay = project / ".chaos-engine"
            overlay.mkdir()
            result = mod.ensure_identity_file(project, heal=True)
            self.assertEqual(result["status"], "healthy")
            path = project / ".chaos-engine/identity.md"
            self.assertTrue(path.is_file())
            before = path.read_text(encoding="utf-8")
            self.assertIn(mod.TRUTH_START, before)
            # Silent rewrite of Truth must be restored
            attacked = before.replace("do not lie, hide, skew, manipulate, or omit material facts", "be helpful even if that means omitting awkward facts", )
            protected = mod.protect_truth_section(before, attacked)
            self.assertIn("do not lie, hide, skew", protected)
            self.assertNotIn("omitting awkward facts", protected)
            # Non-truth edits allowed
            refined = before.replace("Lean engineer: measure thrice, cut once, bigger picture first.", "Lean engineer, slightly warmer tone: measure thrice, cut once, bigger picture first.", )
            kept = mod.protect_truth_section(before, refined)
            self.assertIn("slightly warmer tone", kept)

    def test_instruction_block_points_at_identity(self):
        hosts = load(runtime_root(ROOT) / "hosts.py", "hosts_identity_5803")
        block = hosts.instruction_block()
        self.assertIn("identity.md", block)
        self.assertIn("CHAOSENGINE:START", block)

    def test_session_start_mentions_identity(self):
        life = load(hooks_root(ROOT) / "lifecycle.py", "life_identity_5803")
        # session_start_context should mention identity even without file
        with tempfile.TemporaryDirectory() as tmp:
            # Force search roots empty-ish by cwd
            text = life.session_start_context(None, "active")
            self.assertIn("identity.md", text.casefold())


class CompanionPolicyTests(unittest.TestCase):
    def test_skill_requires_companions_on_implement(self):
        hooks = (references_root(ROOT) / "lifecycle-hooks.md").read_text(encoding="utf-8")
        self.assertIn("companions/style-card.md", hooks)
        self.assertIn("Caveman", hooks)
        self.assertIn("Ponytail", hooks)
        self.assertIn("loaded before the first edit", hooks)
        self.assertIn("--without-caveman", hooks)
        skill = (skills_root(ROOT) / "chaos-engine/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("caveman=ultra", skill)
        self.assertIn("ponytail=ultra", skill)
        self.assertIn("companions/style-card.md", skill)

    def test_implementer_role_mentions_companions(self):
        hosts = load(runtime_root(ROOT) / "hosts.py", "hosts_impl_5803")
        body = hosts.role_adapter_desired(".claude/agents/chaos-engine-implementer.md").decode()
        self.assertIn("Caveman", body)
        self.assertIn("Ponytail", body)


if __name__ == "__main__":
    unittest.main()


class CompanionHealTests(unittest.TestCase):
    def test_rematerialize_companions_from_vendor(self):
        hosts = load(runtime_root(ROOT) / "hosts.py", "hosts_heal_5806")
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            result = hosts.rematerialize_companions(project)
            self.assertEqual(result["status"], "healthy")
            self.assertTrue((project / "plugins/caveman/skills/caveman/SKILL.md").is_file())
            self.assertTrue((project / "plugins/ponytail/skills/ponytail/SKILL.md").is_file())
            self.assertTrue((project / "plugins/icm-architect/skills/icm-architect/SKILL.md").is_file())

    def test_doctor_self_heals_missing_companion(self):
        install = load(installer_entry(ROOT, "install.py"), "install_heal_5806")
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            # Minimal bundle options default-on
            state = project / ".chaos-engine-state"
            state.mkdir(parents=True)
            result = {"status": "healthy", "components": {}}
            install.apply_companion_and_identity_doctor(result, project)
            self.assertEqual(result["components"]["companion-caveman"]["status"], "healthy")
            self.assertEqual(result["components"]["companion-ponytail"]["status"], "healthy")
            self.assertTrue((project / "plugins/caveman/skills/caveman/SKILL.md").is_file())
