import tempfile, unittest
from pathlib import Path
from runtime.cob_openbot import export_tenant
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
if __name__ == "__main__":
    unittest.main()
