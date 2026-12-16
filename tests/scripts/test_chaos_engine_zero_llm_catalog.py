"""Zero-LLM catalog + doctor --fix-next-only (#5582)."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import ensure_import_path, installer_entry, references_root  # noqa: E402
ensure_import_path(ROOT)
CATALOG = references_root(ROOT) / "zero-llm-catalog.md"


def load_install():
    path = installer_entry(ROOT, "install.py")
    spec = importlib.util.spec_from_file_location("ce_install_zero_llm", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class ZeroLlmCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.install = load_install()

    def test_catalog_lists_doctor_and_fix_next_only(self):
        text = CATALOG.read_text(encoding="utf-8")
        self.assertIn("--fix-next-only", text)
        self.assertIn("doctor --project", text)
        self.assertIn("zero-llm", text.casefold())
        self.assertIn("repair --project", text)
        self.assertIn("heal-route.md", text)
        self.assertIn("harness-learn.md", text)
        self.assertIn("tool.py catalog", text)
        self.assertLessEqual(len(text.encode("utf-8")), 600)
        harness_learn = (references_root(ROOT) / "harness-learn.md").read_text(encoding="utf-8")
        self.assertIn("silent_verify.py", harness_learn)
        self.assertIn("significance.py", harness_learn)
        self.assertIn("skill_compress_audit.py", harness_learn)
        retrieve_first = (references_root(ROOT) / "retrieve-first.md").read_text(encoding="utf-8")
        self.assertIn("heuristics --top", retrieve_first)

    def test_format_fix_next_only_emits_component_lines(self):
        document = {"components": {"core": {"status": "recovery-required", "taskImpact": "required", "code": "CE_CORE_MISSING", }, "memory": {"status": "healthy", "taskImpact": "advisory"}, }}
        rendered = self.install.format_fix_next_only(document)
        self.assertIn("core:", rendered)
        self.assertNotIn("memory:", rendered)
        self.assertNotIn("ChaosEngine doctor:", rendered)

    def test_fix_next_only_rejects_json_combo(self):
        args = self.install.parser().parse_args(["doctor", "--project", ".", "--json", "--fix-next-only"])
        with self.assertRaises(ValueError):
            self.install.validate_install_options(args)


if __name__ == "__main__":
    unittest.main()
