"""Wave B (#5621/#5622): triage→budget, zero-LLM/Heal/Level-1, GAP-EXIT2 UX."""
from __future__ import annotations
import importlib.util
import sys
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root, references_root, skills_root  # noqa: E402
LIFECYCLE = hooks_root(ROOT) / "lifecycle.py"
ZERO = references_root(ROOT) / "zero-llm-catalog.md"
TOKEN = references_root(ROOT) / "token-budget-modes.md"
LEVEL1 = references_root(ROOT) / "level-1-catalog.md"
HEAL = references_root(ROOT) / "heal-route.md"
SKILL = skills_root(ROOT) / "chaos-engine/SKILL.md"
MATRIX = references_root(ROOT) / "host-parity-matrix.md"
def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module
class WaveBRouterCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lifecycle = load(LIFECYCLE, "ce_lifecycle_wave_b")
    def test_triage_maps_to_token_budget_defaults(self):
        self.assertEqual("ultra-lean", self.lifecycle.triage_token_budget("one-file"))
        self.assertEqual("balanced", self.lifecycle.triage_token_budget("module"))
        self.assertEqual("balanced", self.lifecycle.triage_token_budget("one-module"))
        self.assertEqual("deep", self.lifecycle.triage_token_budget("public-contract"))
        self.assertEqual("deep", self.lifecycle.triage_token_budget("hard-to-reverse"))
        self.assertEqual("balanced", self.lifecycle.triage_token_budget("unknown-triage"))
        text = TOKEN.read_text(encoding="utf-8")
        self.assertIn("Triage", text)
        self.assertIn("ultra-lean", text)
        self.assertIn("public contract", text.casefold())
    def test_zero_llm_catalog_lists_repair_and_heal(self):
        text = ZERO.read_text(encoding="utf-8")
        self.assertIn("repair --project . --component", text)
        self.assertIn("heal-route.md", text)
        self.assertIn("tool.py catalog", text)
    def test_level1_catalog_is_sorted_and_lean(self):
        import json
        from runtime import harness_index as hi
        text = LEVEL1.read_text(encoding="utf-8")
        self.assertIn("Level-1", text)
        self.assertIn("harness-index.json", text)
        self.assertLessEqual(len(text.encode("utf-8")), 600)
        payload = json.loads((ROOT / "harness/manifests/harness-index.json").read_text(encoding="utf-8"))
        catalog = hi.render_brain_catalog(payload)
        self.assertIn("heal-route.md", catalog)
        for line in catalog.splitlines():
            if line.startswith("|") and "When" not in line and "---" not in line:
                cells = [c.strip() for c in line.strip("|").split("|")]
                if len(cells) >= 4 and cells[0] not in {"Name", ""}:
                    self.assertLessEqual(len(cells[3]), 180, msg=cells[0])
    def test_heal_route_is_file_path_reachable(self):
        import json
        from runtime import harness_index as hi
        self.assertTrue(HEAL.is_file())
        text = HEAL.read_text(encoding="utf-8")
        self.assertIn("repair --project", text)
        self.assertIn("marketplace plugin is absent", text.casefold())
        route = (skills_root(ROOT) / "chaos-engine/route-table.md").read_text(encoding="utf-8")
        self.assertIn("harness-index.json", route)
        payload = json.loads((ROOT / "harness/manifests/harness-index.json").read_text(encoding="utf-8"))
        catalog = hi.render_brain_catalog(payload)
        self.assertIn("heal-route.md", catalog)
        self.assertIn("brain catalog", SKILL.read_text(encoding="utf-8"))
    def test_self_install_card_has_os_one_liners(self):
        import json
        from runtime import harness_index as hi
        card = references_root(ROOT) / "self-install.md"
        self.assertTrue(card.is_file())
        text = card.read_text(encoding="utf-8")
        self.assertIn('curl -fsSL "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.sh" | bash', text)
        self.assertIn('irm "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1" | iex', text)
        self.assertIn("--scope project", text)
        self.assertIn("-Scope project", text)
        self.assertNotIn("INSTALL.md", text)
        heal = HEAL.read_text(encoding="utf-8")
        self.assertIn("self-install.md", heal)
        payload = json.loads((ROOT / "harness/manifests/harness-index.json").read_text(encoding="utf-8"))
        catalog = hi.render_brain_catalog(payload)
        self.assertIn("self-install.md", catalog)
        for rel in (
            "harness/tool.py",
            "harness/runtime/dependencies_parts/00.py",
            "harness/runtime/dependencies_parts/03.py",
            "harness/runtime/installer_ux/errors.py",
            "installer/install_parts/05.py",
        ):
            runtime = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("INSTALL.md", runtime, rel)
            self.assertIn("self-install.md", runtime, rel)
    def test_gap_exit2_checklist_present(self):
        text = MATRIX.read_text(encoding="utf-8")
        self.assertIn("GAP-EXIT2 compensating UX checklist", text)
        self.assertIn("Do **not** pretend", text)
        self.assertIn("test_chaos_engine_exit2_fidelity", text)
    def test_session_start_includes_locators_under_budget(self):
        context = self.lifecycle.session_start_context("tok", "activation")
        encoded = context.encode("utf-8")
        self.assertLessEqual(len(encoded), self.lifecycle.SESSION_START_MAX_BYTES)
        import json
        from runtime import harness_index as hi
        payload = json.loads((ROOT / "harness/manifests/harness-index.json").read_text(encoding="utf-8"))
        catalog = hi.render_brain_catalog(payload)
        for locator in ("zero-llm-catalog.md", "level-1-catalog.md", "heal-route.md"):
            self.assertNotIn(locator, context.casefold())
            self.assertIn(locator, catalog)
        self.assertNotIn(LEVEL1.read_text(encoding="utf-8")[:80], context)
if __name__ == "__main__":
    unittest.main()
