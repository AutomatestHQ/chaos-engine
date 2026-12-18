"""Corrupt or foreign review-round state cannot silently reset the gate (#367)."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
_TD = tempfile.TemporaryDirectory
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import execution_workflows_corpus, hooks_root, references_root, runtime_root  # noqa: E402
AUDIT = references_root(ROOT) / "execution-workflows.md"  # router path


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


GATE = load("ce_state_file_audit_367", hooks_root(ROOT) / "delegation_gate.py")
GUARD = load("ce_state_file_audit_367_guard", hooks_root(ROOT) / "guard.py")
PHASE = load("ce_state_file_audit_367_phase", runtime_root(ROOT) / "phase_ledger.py")
RETRIEVE = load("ce_state_file_audit_367_retrieve", hooks_root(ROOT) / "retrieve_justification.py")

RECOVERY = "Remove the corrupt file so the harness can write a fresh one."
OPEN_PR = ".chaos-engine-state/open-pull-request.json"
PHASE_LEDGER = ".chaos-engine-state/phase-ledger.json"
RETRIEVE_LEDGER = ".chaos-engine-state/retrieve-justification.json"

PROMPT = "Read-only adversarial review. Do not edit. review-subject: ChaosEngine/audit"


def _project(root: Path) -> None:
    skill = root / "skills" / "chaos-engine"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("x", encoding="utf-8")


def _deny(root: Path) -> str:
    denied = GATE.check_review_chain({"subagent_type": "chaos-engine-reviewer", "prompt": PROMPT}, root, now=1_000.0)
    if not denied:
        raise AssertionError("gate passed")
    return denied


class StateFileAudit367(unittest.TestCase):
    def test_audit_lists_each_counter_gate_the_test_calls(self) -> None:
        text = execution_workflows_corpus(ROOT)
        self.assertIn(GATE.REVIEW_ROUNDS_NAME, text)
        self.assertIn(GATE.REVIEW_ROUNDS_LOG, text)
        self.assertIn("Counter gate.", text)

    def test_invalid_json_names_the_file_and_the_recovery_step(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _project(root)
            path = root / GATE.REVIEW_ROUNDS_NAME
            path.parent.mkdir(parents=True)
            path.write_text("{", encoding="utf-8")
            denied = _deny(root)
            self.assertIn(GATE.REVIEW_ROUNDS_NAME, denied)
            self.assertIn(GATE.REVIEW_ROUNDS_LOG, denied)
            self.assertIn("Do not lower a count.", denied)

    def test_unknown_field_does_not_drop_the_count(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _project(root)
            path = root / GATE.REVIEW_ROUNDS_NAME
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"subjects": {"ChaosEngine/audit": 2}, "foreign": "not a harness field", }), encoding="utf-8")
            denied = _deny(root)
            self.assertIn("ChaosEngine/audit", denied)
            self.assertIn("two adversarial reviews", denied)

    def test_a_lowered_counter_is_denied_against_the_append_only_log(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _project(root)
            tool_input = {"subagent_type": "chaos-engine-reviewer", "prompt": PROMPT}
            self.assertIsNone(GATE.record_review_round(tool_input, root))
            self.assertIsNone(GATE.record_review_round(tool_input, root))
            path = root / GATE.REVIEW_ROUNDS_NAME
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["subjects"]["ChaosEngine/audit"] = 0
            path.write_text(json.dumps(payload), encoding="utf-8")
            denied = _deny(root)
            self.assertIn(GATE.REVIEW_ROUNDS_NAME, denied)
            self.assertIn("lowered", denied)
            self.assertIn(GATE.REVIEW_ROUNDS_LOG, denied)

    def test_same_tool_call_id_increments_review_round_only_once(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _project(root)
            tool_input = {"subagent_type": "chaos-engine-reviewer", "prompt": PROMPT}
            event_1 = {"tool_use_id": "call-1", "cwd": str(root)}
            event_2 = {"tool_use_id": "call-1", "cwd": str(root)}
            commands = ()
            self.assertEqual("", GUARD._delegation_commit_review(event_1, "PreToolUse", "Agent", tool_input, commands))
            self.assertEqual("", GUARD._delegation_commit_review(event_2, "PreToolUse", "Agent", tool_input, commands))
            path = root / GATE.REVIEW_ROUNDS_NAME
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["subjects"]["ChaosEngine/audit"], 1)
            self.assertIsNone(GATE.check_review_chain(tool_input, root))
            event_3 = {"tool_use_id": "call-2", "cwd": str(root)}
            self.assertEqual("", GUARD._delegation_commit_review(event_3, "PreToolUse", "Agent", tool_input, commands))
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["subjects"]["ChaosEngine/audit"], 2)
            denied = GATE.check_review_chain(tool_input, root)
            self.assertIsNotNone(denied)
            self.assertIn("two adversarial reviews", denied)

    def test_a_missing_counter_file_does_not_pass_when_the_log_has_rounds(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _project(root)
            log = root / GATE.REVIEW_ROUNDS_LOG
            log.parent.mkdir(parents=True)
            line = json.dumps({"subject": "ChaosEngine/audit"}) + "\n"
            log.write_text(line + line, encoding="utf-8")
            denied = _deny(root)
            self.assertIn("lowered", denied)
            self.assertIn(GATE.REVIEW_ROUNDS_NAME, denied)

    def test_an_unknown_field_on_the_log_still_counts(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _project(root)
            log = root / GATE.REVIEW_ROUNDS_LOG
            log.parent.mkdir(parents=True)
            line = json.dumps({"subject": "ChaosEngine/audit", "foreign": True}) + "\n"
            log.write_text(line + line, encoding="utf-8")
            denied = _deny(root)
            self.assertIn(GATE.REVIEW_ROUNDS_NAME, denied)

    def test_a_shortened_log_does_not_lower_a_higher_counter(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _project(root)
            state = root / ".chaos-engine-state"
            state.mkdir(parents=True)
            (state / "review-rounds.json").write_text(json.dumps({"subjects": {"ChaosEngine/audit": 2}}), encoding="utf-8")
            (state / "review-rounds.jsonl").write_text("", encoding="utf-8")
            denied = _deny(root)
            self.assertIn("two adversarial reviews", denied)

    def test_a_corrupt_log_line_denies(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _project(root)
            log = root / GATE.REVIEW_ROUNDS_LOG
            log.parent.mkdir(parents=True)
            log.write_text('{"subject":"ChaosEngine/audit"}\nnot-json\n', encoding="utf-8")
            denied = _deny(root)
            self.assertIn(GATE.REVIEW_ROUNDS_LOG, denied)
            self.assertIn(GATE.REVIEW_ROUNDS_NAME, denied)


def _marked_checkout(root: Path) -> None:
    marker = root / "chaos-engine"
    marker.mkdir(parents=True)
    (marker / "install.py").write_text("# stub\n", encoding="utf-8")


def _assert_corrupt_denial(test: unittest.TestCase, denied: str, name: str) -> None:
    test.assertTrue(denied)
    test.assertIn(name, denied)
    test.assertIn(RECOVERY, denied)


class CorruptStateFailsClosed(unittest.TestCase):
    def test_audit_rows_no_longer_skip_corrupt_content(self) -> None:
        text = execution_workflows_corpus(ROOT)
        self.assertNotIn("stop demand does not run", text)
        self.assertNotIn("returns `{}`", text)
        self.assertNotIn("returns an empty ledger", text)
        self.assertIn(RECOVERY[0].lower() + RECOVERY[1:], text)

    def test_open_pull_request_invalid_json_and_non_object_deny(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            path = root / OPEN_PR
            path.parent.mkdir(parents=True)
            path.write_text("{", encoding="utf-8")
            denied = GUARD._open_pull_request_reason("s", {"cwd": str(root)})
            _assert_corrupt_denial(self, denied, OPEN_PR)
            path.write_text("[]", encoding="utf-8")
            denied = GUARD._open_pull_request_reason("s", {"cwd": str(root)})
            _assert_corrupt_denial(self, denied, OPEN_PR)
            path.unlink()
            self.assertEqual("", GUARD._open_pull_request_reason("s", {"cwd": str(root)}))

    def test_open_pull_request_unknown_field_still_demands(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            path = root / OPEN_PR
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"active": True, "state": "open", "pullRequest": 7, "foreign": "ignored", }), encoding="utf-8")
            denied = GUARD._open_pull_request_reason("s", {"cwd": str(root)})
            self.assertIn("pull request is open", denied)
            self.assertNotIn(RECOVERY, denied)

    def test_phase_ledger_invalid_json_and_non_object_deny_mutation(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _marked_checkout(root)
            path = root / PHASE_LEDGER
            path.parent.mkdir(parents=True)
            previous = Path.cwd()
            try:
                os.chdir(root)
                path.write_text("{", encoding="utf-8")
                denied = GUARD._research_before_mutation_reason("PreToolUse", True, "s")
                _assert_corrupt_denial(self, denied or "", PHASE_LEDGER)
                path.write_text("[]", encoding="utf-8")
                denied = GUARD._research_before_mutation_reason("PreToolUse", True, "s")
                _assert_corrupt_denial(self, denied or "", PHASE_LEDGER)
                path.write_text(json.dumps({"sessions": []}), encoding="utf-8")
                denied = GUARD._research_before_mutation_reason("PreToolUse", True, "s")
                _assert_corrupt_denial(self, denied or "", PHASE_LEDGER)
                self.assertIn(PHASE_LEDGER, PHASE.corrupt_reason(root) or "")
                self.assertIsNone(GUARD._research_before_mutation_reason("PreToolUse", False, "s"))
                path.unlink()
                self.assertIsNone(PHASE.corrupt_reason(root))
            finally:
                os.chdir(previous)

    def test_phase_ledger_unknown_field_keeps_public_contract_triage(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _marked_checkout(root)
            PHASE.record_phase("s", "triage", triage="public-contract", project=root)
            path = root / PHASE_LEDGER
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["foreign"] = "ignored"
            path.write_text(json.dumps(payload), encoding="utf-8")
            previous = Path.cwd()
            try:
                os.chdir(root)
                denied = GUARD._research_before_mutation_reason("PreToolUse", True, "s")
            finally:
                os.chdir(previous)
            self.assertIn("Research receipt required", denied or "")
            self.assertNotIn(RECOVERY, denied or "")

    def test_retrieve_ledger_invalid_json_and_non_object_deny(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            path = root / RETRIEVE_LEDGER
            path.parent.mkdir(parents=True)
            path.write_text("{", encoding="utf-8")
            denied = RETRIEVE.session_retrieve_gap(root, "s")
            _assert_corrupt_denial(self, denied or "", RETRIEVE_LEDGER)
            path.write_text("[]", encoding="utf-8")
            denied = RETRIEVE.session_retrieve_gap(root, "s")
            _assert_corrupt_denial(self, denied or "", RETRIEVE_LEDGER)
            RETRIEVE.note_retrieve_demanded(root, "s")
            self.assertEqual("[]", path.read_text(encoding="utf-8"))
            path.unlink()
            self.assertIsNone(RETRIEVE.session_retrieve_gap(root, "s"))

    def test_retrieve_ledger_unknown_field_keeps_the_debt(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            path = root / RETRIEVE_LEDGER
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"foreign": True, "sessions": {"s": {"retrieveOwed": True, "retrieved": False, "updated": time.time(), }}, }), encoding="utf-8")
            self.assertEqual(RETRIEVE.RETRIEVE_COMMAND, RETRIEVE.session_retrieve_gap(root, "s"))
