import tempfile, unittest
from pathlib import Path
from runtime.cob_openbot import export_tenant
from runtime import skill_sync
ROOT = Path(__file__).resolve().parents[2]
class T(unittest.TestCase):
    def test_export_narrows_and_rejects_dead_field(self):
        with tempfile.TemporaryDirectory() as td:
            out = export_tenant(Path(td), [{"id": "ci-cd", "skill_tools": ["read"]}])
            self.assertEqual("copilotkit-openbot", out["host"])
            text = (Path(td) / "skills.yaml").read_text(encoding="utf-8")
            self.assertIn("pure_narrowing", text)
            self.assertNotIn("{", text)
            agents = (Path(td) / "agents.yaml").read_text(encoding="utf-8")
            self.assertIn("channels.allowed_groups", agents)
            self.assertNotIn("{", agents)
    def test_live_export_reads_skill_permissions(self):
        with tempfile.TemporaryDirectory() as td:
            rc = skill_sync.main(["--export-copilotkit-openbot", td, "--root", str(ROOT)])
            self.assertEqual(0, rc)
            text = (Path(td) / "skills.yaml").read_text(encoding="utf-8")
            self.assertIn("skill_tools:", text)
            self.assertIn("- id: work-item\n  narrows: true\n  skill_tools:\n  - read\n  - write", text)
            self.assertRegex(text, r"skill_tools:\n  - ")
if __name__ == "__main__":
    unittest.main()
