"""Always-loaded entry bytes match the recorded budget."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import manifest_path, references_root, tool_entry  # noqa: E402

class EntryCoverageTest(unittest.TestCase):
    def test_entry_full_matches_always_loaded_budget(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ("mempalace", "graphify", "registry", "tasks", "home"):
                (root / name).mkdir()
            env = os.environ.copy()
            env["CHAOS_ENGINE_MEMPALACE"] = str(root / "mempalace")
            env["CHAOS_ENGINE_GRAPHIFY_OUT"] = str(root / "graphify")
            env["CHAOS_ENGINE_STORE_REGISTRY"] = str(root / "registry")
            env["CHAOS_ENGINE_TASKS_DIR"] = str(root / "tasks")
            env["HOME"] = str(root / "home")
            env["USERPROFILE"] = str(root / "home")
            completed = subprocess.run([sys.executable, str(tool_entry(ROOT)), "entry", "--full"], cwd=ROOT, env=env, capture_output=True, check=False, )
        self.assertEqual(0, completed.returncode, completed.stderr.decode("utf-8", "replace"))
        stdout = completed.stdout
        self.assertTrue(stdout)
        self.assertIn(b"## Truth", stdout)
        bot = (references_root(ROOT) / "bot-entry.md").read_bytes()
        agents = (ROOT / "AGENTS.md").read_bytes()
        budget = json.loads((manifest_path(ROOT, "always-loaded-budget.json")).read_text(encoding="utf-8"))
        # The budget field is UTF-8 bytes. Character len() is short where the bundle is not ASCII.
        measured = len(stdout) + len(bot) + len(agents)
        self.assertEqual(budget["bytes"], measured)

if __name__ == "__main__":
    unittest.main()
