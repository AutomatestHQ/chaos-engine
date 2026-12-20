"""The architect skill is one source every host page reaches (no per-host copies)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
sys.path.insert(0, str(ROOT / "scripts" / "ci"))

import harness_reachability as reach  # noqa: E402
from runtime.repo_layout import references_root  # noqa: E402

SKILL = "skills/architect/SKILL.md"

def _tracked(relative: str) -> str:
    if (ROOT / "harness" / relative).is_file():
        return f"harness/{relative}"
    return relative

CARDS = [
    f"skills/architect/references/{name}.md"
    for name in (
        "01-problem-framing-and-ddd",
        "02-architecture-styles",
        "03-distributed-systems",
        "04-data-and-storage",
        "05-api-and-contracts",
        "06-frontend-and-client",
        "07-quality-attributes",
        "08-security-by-design",
        "09-legacy-evolution",
        "10-adr-and-design-review",
    )
]
# Host pages in this tree are the published guides. Antigravity has no tool
# page; docs/guides/overview.md is the page that maps that id onto AGENTS.md.
HOST_CONTEXTS = {
    "claude": ["docs/guides/tools/claude.md"],
    "codex": ["docs/guides/tools/codex.md"],
    "grok": ["docs/guides/tools/grok.md"],
    "gemini": ["docs/guides/tools/gemini.md"],
    "cursor": ["docs/guides/tools/cursor.md"],
    "copilot": ["docs/guides/tools/copilot.md"],
    "opencode": ["docs/guides/tools/opencode.md"],
    "grok-bot": ["docs/guides/tools/grok-bot.md", (references_root(ROOT) / "bot-entry.md").relative_to(ROOT).as_posix(), ],
    "openbot": ["docs/guides/tools/openbot.md"],
    "antigravity": ["docs/guides/overview.md"],
}

class ArchitectParityTest(unittest.TestCase):
    def test_every_host_reaches_the_skill_and_every_card(self) -> None:
        data = json.loads((ROOT / "scripts/ci/agent_harness_parity.json").read_text(encoding="utf-8"))
        self.assertEqual(set(data["hosts"]), set(HOST_CONTEXTS))
        for host, contexts in HOST_CONTEXTS.items():
            reached: set[str] = set()
            for context in contexts:
                reached |= reach.link_walk(ROOT, context)[0]
            with self.subTest(host=host):
                self.assertEqual([], [path for path in [_tracked(SKILL), *map(_tracked, CARDS)] if path not in reached])

    def test_one_source_no_host_copies(self) -> None:
        copies = [path for path in ROOT.glob("**/architect/SKILL.md") if ".chaos-engine" not in path.parts and ".git" not in path.parts]
        self.assertEqual([ROOT / _tracked(SKILL)], copies)

    def test_parity_row_covers_every_host(self) -> None:
        data = json.loads((ROOT / "scripts/ci/agent_harness_parity.json").read_text(encoding="utf-8"))
        row = next(item for item in data["capabilities"] if item["id"] == "architect_skill")
        self.assertEqual({SKILL}, {path for host in data["hosts"] for path in row[host]})

    def test_skill_opens_with_both_retrieves(self) -> None:
        body = (ROOT / _tracked(SKILL)).read_text(encoding="utf-8").split("## Tier", 1)[0]
        self.assertIn("--store graphify", body)
        self.assertIn("--store mempalace", body)

if __name__ == "__main__":
    unittest.main()
