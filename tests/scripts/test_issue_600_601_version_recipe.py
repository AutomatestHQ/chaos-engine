"""#600 doc-split first push and #601 VERSION bump recipe."""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECIPE = ("python3 scripts/ci/ce_version.py sync  # repo-only\n" "python3 scripts/ci/build_bootstrap.py  # repo-only\n" "python3 scripts/docs/gen_reference.py --check  # repo-only\n" "python3 scripts/ci/ce_version.py check  # repo-only\n")
HARNESS = "python -m pytest -q -p no:cacheprovider -n auto tests"
ROLES = ROOT / "harness/references/roles.md"
SKILL = ROOT / "harness/skills/ci-cd/SKILL.md"
PLAYBOOK = ROOT / "harness/skills/ci-cd/references/ci-cd-playbook.md"
KANBAN = ROOT / "harness/skills/kanban/SKILL.md"

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module

def doc_split_receipt_present(text: str) -> bool:
    """A doc-split checklist names the local Harness command and its exit code."""
    return HARNESS in text and "exit code" in text and "Installer-contract green" in text

class VersionRecipe600601Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load("ce_version_600", ROOT / "scripts/ci/ce_version.py")
        cls.overlay = _load("overlay_pre_push_600", ROOT / "scripts/ci/overlay_pre_push.py")

    def test_recipe_order_names_gen_reference_check(self) -> None:
        roles = ROLES.read_text(encoding="utf-8")
        playbook = PLAYBOOK.read_text(encoding="utf-8")
        self.assertIn(RECIPE, roles)
        self.assertIn("gen_reference.py --check", roles)
        self.assertLess(roles.index("ce_version.py sync"), roles.index("build_bootstrap.py"))
        self.assertLess(roles.index("build_bootstrap.py"), roles.index("gen_reference.py --check"))
        self.assertLess(roles.index("gen_reference.py --check"), roles.index("ce_version.py check"))
        self.assertIn("gen_reference.py --check", playbook)
        self.assertIn("ce_version.py check", playbook)

    def test_embed_mismatch_fails_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "VERSION").write_text("1.20260101.0\n", encoding="utf-8")
            (root / "bootstrap.py").write_text('_EMBEDDED_VERSION = "1.20260101.1"\n', encoding="utf-8", )
            with self.assertRaises(ValueError) as raised:
                self.mod.check_tree(root)
            self.assertIn("_EMBEDDED_VERSION", str(raised.exception))
            self.assertNotEqual(0, self.mod.main(["check", "--root", str(root)]))
            (root / "bootstrap.py").write_text('_EMBEDDED_VERSION = "1.20260101.0"\n', encoding="utf-8", )
            self.assertEqual("1.20260101.0", self.mod.check_tree(root))
            self.assertEqual(0, self.mod.main(["check", "--root", str(root)]))

    def test_pre_push_embed_gate_fails_on_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script_dir = root / "scripts" / "ci"
            script_dir.mkdir(parents=True)
            (root / "VERSION").write_text("1.20260101.0\n", encoding="utf-8")
            (script_dir / "ce_version.py").write_text("def check_tree(root):\n" "    raise ValueError(\"_EMBEDDED_VERSION '1.20260101.1' != VERSION '1.20260101.0'\")\n", encoding="utf-8", )
            failures = self.overlay.ce_version_embed_failures(root, ["VERSION"])
            self.assertEqual(1, len(failures))
            self.assertIn("ce-version-embed", failures[0])
            self.assertEqual([], self.overlay.ce_version_embed_failures(root, ["README.md"]))

    def test_doc_split_checklist_requires_harness_receipt(self) -> None:
        skill = SKILL.read_text(encoding="utf-8")
        playbook = PLAYBOOK.read_text(encoding="utf-8")
        kanban = KANBAN.read_text(encoding="utf-8")
        for text in (skill, playbook, kanban):
            self.assertTrue(doc_split_receipt_present(text))
            self.assertIn("mass-fail", text)
            self.assertIn("workflow-pin", text)
        omitted = "First push after a topic-split. Installer-contract green is enough."
        self.assertFalse(doc_split_receipt_present(omitted))
        self.assertIn("blocking: unverifiable", skill)
        self.assertIn("does not waive", playbook)
