"""Issue 645 wave 1: epic briefs skip the free rung; post-report fixers are tier high."""
from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, hooks_root, runtime_root  # noqa: E402

ensure_import_path(ROOT)
sys.path.insert(0, str(runtime_root(ROOT)))

import model_routing as mr  # noqa: E402


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


GATE = load("ce_delegation_gate_645", hooks_root(ROOT) / "delegation_gate.py")

BRIEF = "\n".join(
    [
        "goal: fix the parser",
        "file scope: rules/operation_boundary.py",
        "behavior to preserve: true force pushes stay refused",
        "acceptance checks: the new tests fail before the fix",
        "test command: python3 -m pytest -q tests/scripts/test_issue_645_routing.py",
        "stop conditions: stop if another production file is required",
    ]
)


def _record(root: Path, brief: Path, *extra: str) -> tuple[int, str]:
    err = io.StringIO()
    with redirect_stderr(err):
        code = GATE.main(["record", "--root", str(root), "--why", "issue 645", "--brief", str(brief), *extra, ])
    return code, err.getvalue()


class TestIssue645Routing(unittest.TestCase):
    def test_complexity_epic_line_skips_free(self) -> None:
        text = "goal\ncomplexity: epic\n"
        self.assertEqual(mr.classify_brief_complexity(text), "epic")
        decision = mr.free_rung_decision("epic")
        self.assertFalse(decision["allowed"])
        self.assertEqual(decision["skip_reason"], "epic-skips-free")
        self.assertEqual(decision["free"], "too-complex")

    def test_high_complexity_line_is_epic(self) -> None:
        self.assertEqual(mr.classify_brief_complexity("complexity: high-complexity\n"), "epic")
        self.assertEqual(mr.classify_brief_complexity("complexity: high complexity\n"), "epic")

    def test_two_contract_paths_are_epic_without_a_mark(self) -> None:
        text = "touch harness/hooks/a.py and scripts/ci/b.py"
        self.assertEqual(mr.classify_brief_complexity(text), "epic")
        self.assertEqual(mr.classify_brief_complexity("no mark", paths=("harness/hooks/a.py", "scripts/ci/b.py")), "epic", )

    def test_one_contract_path_is_scoped_and_free_is_allowed(self) -> None:
        text = "touch harness/hooks/a.py only"
        self.assertEqual(mr.classify_brief_complexity(text), "scoped")
        decision = mr.free_rung_decision(mr.classify_brief_complexity(text))
        self.assertTrue(decision["allowed"])
        self.assertEqual(decision["free"], "selected")

    def test_mechanical_with_one_path_allows_free(self) -> None:
        text = "mechanical edit of rules/operation_boundary.py"
        self.assertEqual(mr.classify_brief_complexity(text), "mechanical")
        self.assertTrue(mr.free_rung_decision("mechanical")["allowed"])

    def test_prose_epic_is_not_a_mark(self) -> None:
        text = "This epic change stays inside one module."
        self.assertNotEqual(mr.classify_brief_complexity(text), "epic")

    def test_stalled_epic_uses_no_second_free(self) -> None:
        decision = mr.free_rung_decision("epic", stalled_once=True)
        self.assertEqual(decision["skip_reason"], "epic-no-second-free")
        self.assertEqual(decision["free"], "too-complex")
        self.assertFalse(decision["allowed"])

    def test_stalled_scoped_still_allows_free(self) -> None:
        decision = mr.free_rung_decision("scoped", stalled_once=True)
        self.assertTrue(decision["allowed"])
        self.assertEqual(decision["free"], "selected")
        self.assertEqual(decision["skip_reason"], "")

    def test_post_report_fixer_is_high(self) -> None:
        self.assertEqual(mr.choose_post_report_fixer_tier(), {"tier": "high", "reason": "follows-adv-or-ci-report"}, )

    def test_reviewer_tier_stays_high(self) -> None:
        self.assertEqual(mr.reviewer_or_ci_tier(quota_miss=True), "high")
        self.assertEqual(mr.reviewer_or_ci_tier(quota_miss=False), "high")

    def test_choose_writer_tier_default_is_unchanged(self) -> None:
        self.assertEqual(mr.choose_writer_tier(), {"tier": "low", "reason": "initial-low"})
        self.assertEqual(set(mr.WRITER_TIER_REASONS), {"initial-low", "escalated-after-fail", "complex-scope"}, )
        self.assertNotIn("follows-adv-or-ci-report", mr.WRITER_TIER_REASONS)

    def test_free_record_of_epic_brief_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".git").write_text("gitdir: none\n", encoding="utf-8")
            brief = root / "brief.md"
            brief.write_text(BRIEF + "\ncomplexity: epic\n", encoding="utf-8")
            code, err = _record(root, brief, "--rung", "free", "--effort", "high", "--free", "selected")
            self.assertEqual(code, 2)
            self.assertIn("epic-skips-free", err)

    def test_paid_epic_receipt_keeps_skip_reason(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".git").write_text("gitdir: none\n", encoding="utf-8")
            brief = root / "brief.md"
            brief.write_text(BRIEF + "\ncomplexity: epic\n", encoding="utf-8")
            code, err = _record(root, brief, "--rung", "paid", "--effort", "low", "--free", "too-complex", "--tier", "cheapest", )
            self.assertEqual(code, 0, err)
            receipt = json.loads(GATE.receipt_path(root).read_text(encoding="utf-8"))
            self.assertEqual(receipt["skip_reason"], "epic-skips-free")
            self.assertEqual(receipt["free"], "too-complex")

    def test_follows_report_overwrites_writer_tier(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".git").write_text("gitdir: none\n", encoding="utf-8")
            brief = root / "brief.md"
            brief.write_text(BRIEF, encoding="utf-8")
            code, err = _record(root, brief, "--rung", "paid", "--effort", "low", "--free", "too-complex", "--tier", "cheapest", "--follows-report", "--writer-tier", "low", )
            self.assertEqual(code, 0, err)
            receipt = json.loads(GATE.receipt_path(root).read_text(encoding="utf-8"))
            self.assertEqual(receipt["writer_tier"], "high")
            self.assertEqual(receipt["escalation_reason"], "follows-adv-or-ci-report")
            self.assertTrue(receipt["follows_report"])
            self.assertEqual(receipt["effort"], "low")
            self.assertIsNone(GATE.audit_writer_tier(receipt, {"model": "grok-4.7-high"}))
            forged = dict(receipt)
            forged["follows_report"] = False
            denied = GATE.audit_writer_tier(forged, {"model": "grok-4.7-high"})
            self.assertIsNotNone(denied)
            self.assertIn("unnecessary top-tier", denied or "")
            xhigh = GATE.audit_writer_tier(receipt, {"model": "grok-4.7-xhigh"})
            self.assertIsNotNone(xhigh)

    def test_validate_rejects_low_writer_tier_on_follows_report(self) -> None:
        problem = GATE.validate({"rung": "paid", "effort": "low", "free": "too-complex", "why": "fixer", "brief_ok": True, "tier": "cheapest", "follows_report": True, "writer_tier": "low", "escalation_reason": "follows-adv-or-ci-report", })
        self.assertIsNotNone(problem)
        self.assertIn("writer_tier", problem or "")

    def test_validate_rejects_forged_post_report_reason(self) -> None:
        problem = GATE.validate({"rung": "paid", "effort": "low", "free": "too-complex", "why": "fixer", "brief_ok": True, "tier": "cheapest", "writer_tier": "high", "escalation_reason": "follows-adv-or-ci-report", })
        self.assertIsNotNone(problem)
        self.assertIn("escalation_reason", problem or "")

    def test_policy_copies_name_epic_skip_and_post_report_fixer(self) -> None:
        paragraph_tokens = ("epic-skips-free", "epic-no-second-free", "follows-adv-or-ci-report", "quota miss stays at `high`")
        files = (
            ROOT / "harness/references/delivery-cycle.md",
            ROOT / "harness/runtime/model_routing.py",
            ROOT / "harness/references/workflows/02-delegation.md",
            ROOT / "harness/references/preserved-decisions.md",
            ROOT / "harness/references/roles.md",
        )
        for path in files:
            text = path.read_text(encoding="utf-8")
            for token in paragraph_tokens:
                self.assertIn(token, text, path.name)
        skill_text = (ROOT / "harness/skills/chaos-engine/SKILL.md").read_text(encoding="utf-8")
        for token in paragraph_tokens:
            self.assertNotIn(token, skill_text)
        self.assertIn("lowest viable tier", skill_text)
        self.assertIn("### Delegation ladder", skill_text)
        self.assertEqual(skill_text.count("lowest viable tier"), 1)
        self.assertEqual(skill_text.count("### Delegation ladder"), 1)
        roles = (ROOT / "harness/references/roles.md").read_text(encoding="utf-8")
        for token in ("initial-low", "escalated-after-fail", "complex-scope", "never `xhigh`"):
            self.assertIn(token, roles)
        routing = (ROOT / "harness/runtime/model_routing.py").read_text(encoding="utf-8")
        self.assertIn("adversarial", routing)
        self.assertNotIn("advisory or CI report", routing)
        workflow = (ROOT / "harness/references/workflows/02-delegation.md").read_text(encoding="utf-8")
        self.assertIn("epic or high-complexity stall does not try another free model", workflow)
        self.assertIn("non-epic stall may still try another reachable free model", workflow)

    def test_normal_free_brief_still_records(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".git").write_text("gitdir: none\n", encoding="utf-8")
            brief = root / "brief.md"
            brief.write_text(BRIEF, encoding="utf-8")
            code, err = _record(root, brief, "--rung", "free", "--effort", "high", "--free", "selected")
            self.assertEqual(code, 0, err)


if __name__ == "__main__":
    unittest.main()
