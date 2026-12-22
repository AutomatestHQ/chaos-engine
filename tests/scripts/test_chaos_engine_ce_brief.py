"""P0 ce_brief locator-only builder (#6067)."""
from __future__ import annotations
import importlib.util
import sys
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402
def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(spec.name, None)
        raise
    return module
class CeBriefTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load(runtime_root(ROOT) / "ce_brief.py", "ce_brief_p0")
    def test_under_budget_includes_skill_locator(self):
        brief = self.mod.build_brief(project=ROOT, max_bytes=4096)
        self.assertEqual(brief["schemaVersion"], 1)
        self.assertFalse(brief["truncated"])
        self.assertIn("chaos-engine/skills/chaos-engine/SKILL.md", brief["text"])
        self.assertIn("level-1-catalog.md", brief["text"])
        self.assertIn("zero-llm-catalog.md", brief["text"])
        self.assertIn(".chaos-engine-state/wake-pack.md", brief["text"])
        self.assertGreaterEqual(len(brief["used"]), 3)
        self.assertEqual(brief["bytes"], len(brief["text"].encode("utf-8")))
    def test_truncate_utf8_bytes(self):
        brief = self.mod.build_brief(project=ROOT, max_bytes=32)
        self.assertTrue(brief["truncated"])
        self.assertLessEqual(brief["bytes"], 32)
        self.assertLessEqual(len(brief["text"].encode("utf-8")), 32)
    def test_max_bytes_clamped(self):
        brief = self.mod.build_brief(project=ROOT, max_bytes=99999)
        self.assertLessEqual(brief["bytes"], 6144)
    def test_brief_text_is_locator_only_paths(self):
        """#6072: brief text is path locators, not skill-body prose."""
        brief = self.mod.build_brief(project=ROOT, max_bytes=4096)
        lines = [ln.strip() for ln in brief["text"].splitlines() if ln.strip()]
        self.assertGreaterEqual(len(lines), 3)
        for line in lines:
            self.assertFalse(line.startswith("#"), f"markdown heading leaked: {line!r}")
            self.assertNotIn("```", line)
            self.assertTrue("/" in line or line.endswith(".md") or line.endswith(".py"), f"non-locator line: {line!r}", )
        blob = brief["text"].lower()
        for banned in ("never regress", "hard rails", "api_key", "bearer ", "ghp_", "sk-"):
            self.assertNotIn(banned, blob)
    def test_brief_contains_no_secret_material(self):
        """#6072: no-secret — brief must not embed tokens/credentials."""
        brief = self.mod.build_brief(project=ROOT, max_bytes=6144)
        blob = brief["text"]
        for needle in ("BEGIN PRIVATE", "AKIA", "xoxb-", "password=", "Authorization:"):
            self.assertNotIn(needle, blob)
        for item in brief["used"] + brief["skipped"]:
            self.assertIsInstance(item, str)
            self.assertNotRegex(item, r"(?i)(token|secret|password|api[_-]?key)\s*=")
    def test_doctor_ce_brief_healthy_and_catalogs_documented(self):
        from runtime.repo_layout import references_root
        payload = self.mod.doctor_ce_brief(ROOT)
        self.assertEqual(payload["schemaVersion"], 1)
        self.assertEqual(payload["status"], "healthy")
        self.assertTrue(payload["dispatchBrief"])
        self.assertGreaterEqual(payload["locatorCount"], 3)
        self.assertIn("sampleBytes", payload)
        blob = str(payload).lower()
        for banned in ("token", "password", "api_key", "bearer"):
            self.assertNotIn(banned, blob)
        from runtime.repo_layout import skills_root
        brief_doc = (skills_root(ROOT) / "local-agency/references/brief-and-preflight.md").read_text(encoding="utf-8")
        coach_doc = (skills_root(ROOT) / "local-agency/references/coach-loop.md").read_text(encoding="utf-8")
        self.assertIn("ce_brief.py", brief_doc)
        self.assertIn("dispatch.py", brief_doc)
        self.assertIn("ce_brief.py", coach_doc)
        for cat in ("level-1-catalog.md", "zero-llm-catalog.md"):
            text = (references_root(ROOT) / cat).read_text(encoding="utf-8")  # router-index
            self.assertIn("tool.py catalog", text)

class CeBriefEvalFixturesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import json as _json
        cls.mod = load(runtime_root(ROOT) / "ce_brief.py", "ce_brief_eval")
        cls.document = _json.loads((ROOT / "evals/ce-brief-unit-fixtures.json").read_text(encoding="utf-8"))
    def test_fixture_document_thresholds_not_weakened(self):
        self.assertEqual(self.document.get("schema_version"), 1)
        self.assertEqual(self.document.get("package"), "chaos-engine")
        self.assertEqual(self.document["thresholds"]["case_pass_rate"], 1.0)
        self.assertGreaterEqual(len(self.document["fixtures"]), 3)
    def test_all_ce_brief_fixtures_pass(self):
        failures: list[str] = []
        for fixture in self.document["fixtures"]:
            expect, fid = fixture["expect"], fixture["id"]
            if fid == "ce-brief-under-budget-locators":
                brief = self.mod.build_brief(project=ROOT, max_bytes=expect["max_bytes"])
                if brief["truncated"] != expect["truncated"]:
                    failures.append(f"{fid}: truncated={brief['truncated']}")
                failures += [f"{fid}: missing {n}" for n in expect["must_include"] if n not in brief["text"]]
                blob = brief["text"].lower()
                failures += [f"{fid}: banned {b!r}" for b in expect["must_not_include"] if b.lower() in blob]
                if brief["bytes"] > expect["max_bytes"]:
                    failures.append(f"{fid}: bytes {brief['bytes']} > {expect['max_bytes']}")
            elif fid == "ce-brief-utf8-truncate":
                brief = self.mod.build_brief(project=ROOT, max_bytes=expect["max_bytes"])
                if not brief["truncated"] or brief["bytes"] > expect["max_bytes"]:
                    failures.append(f"{fid}: truncate check failed")
            elif fid == "ce-brief-clamp-absolute-max":
                if self.mod.build_brief(project=ROOT, max_bytes=99999)["bytes"] > expect["max_bytes_cap"]:
                    failures.append(f"{fid}: clamp failed")
            else:
                failures.append(f"unknown fixture id {fid}")
        self.assertEqual(failures, [], msg="; ".join(failures))
if __name__ == "__main__":
    unittest.main()
