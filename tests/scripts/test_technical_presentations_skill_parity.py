"""The technical-presentations skill is one on-demand source every host page reaches."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, references_root, skills_root  # noqa: E402
ensure_import_path(ROOT)
sys.path.insert(0, str(ROOT / "scripts" / "ci"))

import harness_reachability as reach  # noqa: E402

BASE = "skills/technical-presentations"
SKILL = f"{BASE}/SKILL.md"
CARDS = [f"{BASE}/references/{name}.md" for name in ("plan", "slide", "technical", "teach", "review", "sources")]
ROUTER = skills_root(ROOT) / "chaos-engine/SKILL.md"
HOST_CONTEXTS = {
    "claude": ["docs/guides/tools/claude.md"],
    "codex": ["docs/guides/tools/codex.md"],
    "grok": ["docs/guides/tools/grok.md"],
    "gemini": ["docs/guides/tools/gemini.md"],
    "cursor": ["docs/guides/tools/cursor.md"],
    "copilot": ["docs/guides/tools/copilot.md"],
    "opencode": ["docs/guides/tools/opencode.md"],
    "grok-bot": ["docs/guides/tools/grok-bot.md", "references/bot-entry.md"],
    "openbot": ["docs/guides/tools/openbot.md"],
    "antigravity": ["docs/guides/overview.md"],
}



def _reached(path: str) -> str:
    parts = Path(path).parts
    if parts and parts[0] == "skills":
        return skills_root(ROOT).joinpath(*parts[1:]).relative_to(ROOT).as_posix()
    if parts and parts[0] == "references":
        return references_root(ROOT).joinpath(*parts[1:]).relative_to(ROOT).as_posix()
    return path


def _text(path: str) -> str:
    parts = Path(path).parts
    if parts and parts[0] == "skills":
        return (skills_root(ROOT).joinpath(*parts[1:])).read_text(encoding="utf-8")
    if parts and parts[0] == "references":
        return (references_root(ROOT).joinpath(*parts[1:])).read_text(encoding="utf-8")
    return (ROOT / path).read_text(encoding="utf-8")


class TechnicalPresentationsParityTest(unittest.TestCase):
    def test_every_host_reaches_the_skill_and_every_card(self) -> None:
        data = json.loads(_text("scripts/ci/agent_harness_parity.json"))
        self.assertEqual(set(data["hosts"]), set(HOST_CONTEXTS))
        for host, contexts in HOST_CONTEXTS.items():
            reached: set[str] = set()
            for context in contexts:
                reached |= reach.link_walk(ROOT, context)[0]
            with self.subTest(host=host):
                expected = [_reached(path) for path in [SKILL, *CARDS]]
                self.assertEqual([], [path for path in expected if path not in reached])

    def test_one_source_no_host_copies(self) -> None:
        copies = [path for path in ROOT.glob("**/technical-presentations/SKILL.md") if ".chaos-engine" not in path.parts and ".git" not in path.parts]
        self.assertEqual([skills_root(ROOT) / "technical-presentations" / "SKILL.md"], copies)

    def test_parity_row_covers_every_host(self) -> None:
        data = json.loads(_text("scripts/ci/agent_harness_parity.json"))
        row = next(item for item in data["capabilities"] if item["id"] == "technical_presentations_skill")
        self.assertEqual({SKILL}, {path for host in data["hosts"] for path in row[host]})

    def test_on_demand_only_never_in_the_always_loaded_router(self) -> None:
        self.assertNotIn("technical-presentations", ROUTER.read_text(encoding="utf-8"))
        entries = json.loads((ROOT / "harness/manifests/harness-index.json").read_text(encoding="utf-8"))["entries"]
        row = next(e for e in entries if e["name"] == "technical-presentations")
        self.assertEqual("on-demand", row["family"])
        self.assertEqual("skills/technical-presentations/SKILL.md", row["path"])

    def test_skill_opens_with_both_retrieves(self) -> None:
        body = _text(SKILL).split("## Card index", 1)[0]
        self.assertIn("--store graphify", body)
        self.assertIn("--store mempalace", body)

    def test_hard_rule_never_removes_existing_slide_content(self) -> None:
        rules = _text(SKILL).split("## Hard rules", 1)[1].split("\n## ", 1)[0].casefold()
        self.assertIn("never remove", rules)
        self.assertIn("skip slide", rules)
        self.assertIn("speaker notes", rules)
        self.assertIn("never modify the owner's source files", rules)
        self.assertIn("new file", rules)

    def test_editable_output_rule_and_gotchas(self) -> None:
        rules = _text(SKILL).split("## Hard rules", 1)[1].split("\n## ", 1)[0].casefold()
        self.assertIn("native charts", rules)
        self.assertIn("baked into an image", rules)
        gotchas = _text(f"{BASE}/references/review.md").split("## 15 Gotchas", 1)[1]
        for phrase in ('show="0"', "PDF export", "U+2B91", "Roboto Slab", "Lato", "file id"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, gotchas)

    def test_brand_neutral_with_a_palette_hook(self) -> None:
        self.assertIn("brand palette file if present", _text(SKILL))
        for path in [SKILL, *CARDS]:
            with self.subTest(path=path):
                text = _text(path)
                self.assertNotRegex(text, r"#[0-9A-Fa-f]{6}\b")
                self.assertNotIn("automatest", text.casefold())


if __name__ == "__main__":
    unittest.main()
