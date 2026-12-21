"""Issue 463: the edit gate reads the edited file's project-root receipt."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import execution_workflows_corpus, ensure_import_path, hooks_root, references_root  # noqa: E402
ensure_import_path(ROOT)
RECEIPT = ".chaos-engine-state/delegation-receipt.json"
DOC = ("The edit gate reads `.chaos-engine-state/delegation-receipt.json` under the " "edited file's project root (the directory `record --root` wrote). " "The session workspace receipt is not sufficient on its own.")
BRIEF = "\n".join(
    [
        "goal: allow the worktree receipt",
        "file scope: hooks/delegation_gate.py",
        "preserve: an edit is allowed only for that file's project root",
        "acceptance: the worktree edit is allowed when that receipt is direct",
        "test command: pytest -q tests/scripts/test_issue_463_receipt_root.py",
        "stop: stop if another production file is required",
    ]
)

def load_gate():
    spec = importlib.util.spec_from_file_location("ce_delegation_gate_issue_463", hooks_root(ROOT) / "delegation_gate.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("hooks/delegation_gate.py could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

GATE = load_gate()

def mark_project(path: Path) -> None:
    skill = path / "skills" / "chaos-engine"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("x", encoding="utf-8")

def write_brief(path: Path) -> Path:
    brief = path / "brief.md"
    brief.write_text(BRIEF, encoding="utf-8")
    return brief

def record(root: Path, rung: str, brief: Path | None = None) -> None:
    argv = ["record", "--root", str(root), "--rung", rung, "--effort", "high" if rung == "free" else "low", "--free", "selected" if rung == "free" else "not-applicable", "--why", "issue 463 receipt root", ]
    if brief is not None:
        argv.extend(["--brief", str(brief)])
    if GATE.main(argv) != 0:
        raise AssertionError(f"record failed for {root} rung={rung}")

def edit(cwd: Path, target: Path) -> str | None:
    return GATE.writer_block("search_replace", {"file_path": str(target)}, (), cwd, )

class ReceiptRootIssue463Tests(unittest.TestCase):
    def test_worktree_direct_receipt_allows_edit_when_session_is_free(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            session = base / "session"
            worktree = base / "worktree"
            mark_project(session)
            mark_project(worktree)
            record(session, "free", write_brief(session))
            record(worktree, "direct")
            session_payload = json.loads((session / RECEIPT).read_text(encoding="utf-8"))
            worktree_payload = json.loads((worktree / RECEIPT).read_text(encoding="utf-8"))
            self.assertEqual(session_payload["rung"], "free")
            self.assertEqual(worktree_payload["rung"], "direct")
            self.assertEqual(session_payload["root"], session.resolve().as_posix())
            self.assertEqual(worktree_payload["root"], worktree.resolve().as_posix())
            target = worktree / "hooks" / "delegation_gate.py"
            self.assertIsNone(edit(session, target))

    def test_same_edit_denied_when_neither_receipt_is_direct(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            session = base / "session"
            worktree = base / "worktree"
            mark_project(session)
            mark_project(worktree)
            record(session, "free", write_brief(session))
            record(worktree, "free", write_brief(worktree))
            target = worktree / "hooks" / "delegation_gate.py"
            denied = edit(session, target)
            self.assertIn("rung=direct", denied or "")

    def test_direct_receipt_does_not_cross_project_roots(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            session = base / "session"
            worktree = base / "worktree"
            other = base / "other"
            mark_project(session)
            mark_project(worktree)
            mark_project(other)
            GATE.set_execution_mode(other, "orchestrated")
            record(session, "free", write_brief(session))
            record(worktree, "direct")
            session_target = session / "hooks" / "guard.py"
            other_target = other / "hooks" / "guard.py"
            self.assertIn("rung=direct", edit(session, session_target) or "")
            self.assertIn("rung=direct", edit(worktree, session_target) or "")
            self.assertIn("rung=direct", edit(worktree, other_target) or "")
            self.assertIsNone(edit(worktree, worktree / "hooks" / "delegation_gate.py"))

    def test_delegation_doc_names_the_edited_file_receipt(self) -> None:
        text = execution_workflows_corpus(ROOT)
        self.assertIn(DOC, text)

    def test_411_published_record_commands_name_root_worktree(self) -> None:
        from runtime.repo_layout import references_root, skills_root

        omission = "Omitting `--root` writes the receipt for the process cwd"
        def each_rung_names_root(line: str) -> bool:
            sites, start = [], 0
            while (at := line.find("--rung ", start)) >= 0:
                sites.append(at)
                start = at + 7
            return bool(sites) and all("--root <worktree>" in line[max(0, a - 40):a] for a in sites)

        for path in (references_root(ROOT) / "execution-workflows.md", ROOT / "docs/guides/local-agency.md", skills_root(ROOT) / "local-agency/SKILL.md"):
            text = execution_workflows_corpus(ROOT) if path.name == "execution-workflows.md" else path.read_text(encoding="utf-8")
            hits = [line for line in text.splitlines() if "--rung " in line]
            self.assertGreaterEqual(sum(line.count("--rung ") for line in hits), 2, path.name)
            for line in hits:
                self.assertTrue(each_rung_names_root(line), line)
            self.assertIn(omission, text)
        published = next(line for line in execution_workflows_corpus(ROOT).splitlines() if "--rung paid" in line)
        self.assertTrue(each_rung_names_root(published))
        self.assertFalse(each_rung_names_root(published.replace("--root <worktree> ", "", 1)))
        self.assertFalse(each_rung_names_root("no rung flag here"))

if __name__ == "__main__":
    unittest.main()
