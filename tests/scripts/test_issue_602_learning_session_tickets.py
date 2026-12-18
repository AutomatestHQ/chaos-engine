"""#602: stop/start drafts and evidence packs on harness issue bodies."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_fixtures():
    path = Path(__file__).with_name("stop_close_fixtures.py")
    spec = importlib.util.spec_from_file_location("stop_close_fixtures_602", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load(name: str):
    path = ROOT / "harness" / "runtime" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"ce_{name}_602", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FIELDS = {
    "Date": "2026-12-06",
    "Tip SHA": "8e99a3ca1b198c27c39d920600987aea5c541658",
    "PR/issue URLs": "https://github.com/ShaftHQ/chaos-engine/pull/598",
    "CI run/job URLs": "https://github.com/ShaftHQ/chaos-engine/actions/runs/47625501459",
    "Representative log excerpt": "Harness job failed on the required check",
    "Checkpoint": "checkpoints/mega-open-progress.md",
}


class Issue602TicketsTest(unittest.TestCase):
    def setUp(self):
        self.pack = _load("ticket_evidence")

    def test_missing_pack_fails_closed(self):
        errors = self.pack.pack_errors("## Summary\n\nno pack\n")
        self.assertTrue(errors)
        with self.assertRaises(ValueError):
            self.pack.harness_issue_body("bug", {"Date": "2026-12-06"})

    def test_waiver_and_complete_pack(self):
        waived = self.pack.harness_issue_body("bug", {}, waiver=True)
        self.assertEqual([], self.pack.pack_errors(waived))
        body = self.pack.harness_issue_body("bug open", FIELDS)
        self.assertIn("## Evidence pack", body)
        self.assertEqual([], self.pack.pack_errors(body))
        for name in ("Tip SHA", "PR/issue URLs", "CI run/job URLs", "Representative log excerpt", ):
            self.assertIn(name, body)

    def test_stop_start_become_awaiting_approval_drafts(self):
        note = (
            "what happened: the note was chat only\n"
            "stop doing\n"
            "- leave stop lines only in chat\n"
            "- nothing actionable\n"
            "start doing\n"
            "- file novel start lines as enhancement drafts\n"
            "- already tracked: https://github.com/ShaftHQ/chaos-engine/issues/417\n"
            "next action: one change\n"
        )
        drafts = self.pack.stop_start_drafts(note, FIELDS)
        fixtures = _load_fixtures()
        self.assertEqual(2, len(drafts))
        self.assertTrue(all(fixtures.paid_disposition(row["disposition"]) for row in drafts))
        self.assertFalse(fixtures.paid_disposition(fixtures.NOTHING_ACTIONABLE))
        self.assertTrue(all("## Evidence pack" in row["body"] for row in drafts))
        self.assertTrue(all("## Skill embed" in row["body"] for row in drafts))

    def test_procedure_names_the_default(self):
        text = (ROOT / "harness/skills/self-improve/references/session-procedure.md").read_text(encoding="utf-8")
        self.assertIn("awaiting approval:", text)
        self.assertIn("ticket_evidence.py", text)
        skill = (ROOT / "harness/skills/self-improve/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Evidence pack", skill)
        work = (ROOT / "harness/skills/work-item/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Evidence pack", work)

    def test_474_org_hub_consent_matrix_for_learning_session(self):
        import json
        import os
        import tempfile
        from unittest import mock
        import runtime.org_lessons as org_lessons
        from runtime import learning_session

        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            (tmp_path / ".chaos-engine-user").mkdir()
            notes = [{"track": "project", "lesson": "A verified project-track insight about testing discipline.", "instruction": "x"}]
            self.assertEqual([], org_lessons.draft_from_learning_session(tmp_path, notes, consent_path=tmp_path / "none.json"))
            consent = tmp_path / "org-hub-consent.json"
            consent.write_text(json.dumps({"decision": "deny"}), encoding="utf-8")
            self.assertEqual([], org_lessons.draft_from_learning_session(tmp_path, notes, consent_path=consent))
            consent.write_text(json.dumps({"decision": "allow"}), encoding="utf-8")
            created = org_lessons.draft_from_learning_session(tmp_path, notes, consent_path=consent, max_drafts=3)
            self.assertTrue(1 <= len(created) <= 3)
            self.assertTrue(list((tmp_path / ".chaos-engine-state" / "org-hub" / "outbox").glob("*.md")))
            self.assertFalse((tmp_path / ".chaos-engine-state" / "org-hub" / "cache").exists())
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_USER_HOME": str(tmp_path / "home"), "CHAOS_ENGINE_CONFIG_HOME": str(tmp_path / "home" / ".config")}):
                prev = Path.cwd()
                os.chdir(tmp_path)
                try:
                    receipt = learning_session.finalize("s", disposition="issues-first", extract_heuristics=False)
                finally:
                    os.chdir(prev)
            self.assertIs(False, receipt["draftPrs"])

    def test_finalize_stage_only_never_mutates_brain_or_creates_gh_issue(self):
        import os
        import tempfile
        from unittest import mock
        from runtime import learning_session, retro_triage

        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            (proj / ".chaos-engine").mkdir()
            note = (
                "What happened: subagent lacked schema validation.\n"
                "Why: parser gate premise missed validation.\n"
                "Keep: validate inputs early.\n"
                "Stop: mutate ChaosBrain without owner confirmation.\n"
                "Start: stage findings via retro triage.\n"
                "Next action: confirm.\n"
                "## Enhancements\n"
                "- awaiting confirmation: add schema validation gate\n"
            )
            env = {"CHAOS_ENGINE_STATE_DIR": str(proj / "state"), "CHAOS_ENGINE_OFFLINE": "1", "CHAOS_ENGINE_CONSENT_PATH": str(proj / "consent.json")}
            with mock.patch.dict(os.environ, env, clear=False), mock.patch("subprocess.run") as sp_run:
                prev = Path.cwd()
                os.chdir(proj)
                try:
                    receipt = learning_session.finalize("sess-stage", disposition="issues-first", extract_heuristics=False, apply_upstream=True, note=note, stage_only=True)
                finally:
                    os.chdir(prev)
            self.assertIn("stagedTriage", receipt)
            self.assertGreaterEqual(receipt["stagedTriage"]["count"], 3)
            self.assertFalse((proj / ".memory" / "events.jsonl").exists())
            self.assertFalse((proj / ".chaos-engine-state" / "retro" / "behavioral-memories.json").exists())
            gh_creates = [c for c in sp_run.call_args_list if c.args and "gh" in str(c.args[0]) and "create" in c.args[0]]
            self.assertEqual([], gh_creates)
            batch = retro_triage.load_triage_batch(proj)
            self.assertGreaterEqual(batch["counts"]["pending"], 3)
