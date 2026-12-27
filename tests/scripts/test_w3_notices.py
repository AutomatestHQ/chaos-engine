"""Wave 3 notices gate (#1108)."""
from tests.support import ROOT
import sys, unittest
from scripts.ci.check_notices import main  # noqa: E402
class W3NoticesTest(unittest.TestCase):
    def test_tree_and_required_rows(self):
        self.assertEqual(0, main(["--root", str(ROOT)]))
        text = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        section = text.split("## Clean-Room Wave 1–3 Study References", 1)[1]
        names = [ln.split("**", 2)[1] for ln in section.splitlines() if ln.startswith("- **")]
        self.assertEqual(names, sorted(names, key=str.lower))
        for needle in ("DeskDive", "agentic-eda", "fast-anything", "web-agent-testers", "Aperant"):
            self.assertIn(needle, section)
if __name__ == "__main__":
    unittest.main()
