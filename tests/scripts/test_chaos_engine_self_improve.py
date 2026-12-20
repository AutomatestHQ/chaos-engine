"""Standalone self-improve skill — activation + learning.py wrap (#5613)."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import (  # noqa: E402
    execution_workflows_corpus,
    hooks_root,
    runtime_root,
    references_root,
    skills_root,
)


def _layout_file(relative: str) -> Path:
    top, _, rest = relative.partition("/")
    if top == "references":
        return references_root(ROOT) / rest
    if top == "skills":
        return skills_root(ROOT) / rest
    return ROOT / relative


def _layout_text(relative: str) -> str:
    if relative == "references/execution-workflows.md":
        return execution_workflows_corpus(ROOT)
    return _layout_file(relative).read_text(encoding="utf-8")

def _module_text(path: Path) -> str:
    parts = path.parent / f"{path.stem}_parts"
    chunks = [path.read_text(encoding="utf-8")]
    if parts.is_dir():
        chunks.extend(item.read_text(encoding="utf-8") for item in sorted(parts.glob("*.py")))
    return "".join(chunks)


SKILL = skills_root(ROOT) / "self-improve/SKILL.md"
RESEARCH = skills_root(ROOT) / "self-improve/references/research-adopt-reject.md"
TAXONOMY = skills_root(ROOT) / "self-improve/references/observation-taxonomy.md"
ACTIVATION = skills_root(ROOT) / "self-improve/references/activation.md"
UPSTREAM = skills_root(ROOT) / "self-improve/UPSTREAM.md"
LICENSE = skills_root(ROOT) / "self-improve/LICENSE"
NOTICES = ROOT / "THIRD_PARTY_NOTICES.md"
LEARNING = runtime_root(ROOT) / "learning.py"


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class SelfImproveSkillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lifecycle = load(hooks_root(ROOT) / "lifecycle.py", "ce_lifecycle_si")
        cls.learning = load(LEARNING, "ce_learning_si")

    def test_retrospective_files_actionable_items_remotely(self):
        skill = SKILL.read_text(encoding="utf-8")
        activation = ACTIVATION.read_text(encoding="utf-8")
        checkpoints = (references_root(ROOT) / "harness-learn.md").read_text(encoding="utf-8")
        owner = (references_root(ROOT) / "process-owner-scrum-master.md").read_text(encoding="utf-8")
        for text in (skill, activation, checkpoints, owner):
            flat = " ".join(text.split())
            self.assertIn("configured upstream", flat)
            self.assertIn("project that uses ChaosEngine", flat)
            self.assertIn("nothing actionable", flat)
        self.assertIn("CHAOS_ENGINE_UPSTREAM_REPO", skill)
        self.assertNotIn("next action: one change, or nothing durable", skill)

    def test_skill_surface_and_attribution(self):
        for path in (SKILL, RESEARCH, TAXONOMY, ACTIVATION, UPSTREAM, LICENSE):
            self.assertTrue(path.is_file(), path)
        skill = SKILL.read_text(encoding="utf-8")
        self.assertIn("name: self-improve", skill)
        self.assertIn("dual track", skill.casefold())
        self.assertIn("learning.py", skill)
        self.assertNotIn("shaft", skill.casefold())
        research = RESEARCH.read_text(encoding="utf-8")
        self.assertIn("Adopted", research)
        self.assertIn("Rejected", research)
        notices = NOTICES.read_text(encoding="utf-8")
        self.assertIn("Task Observer", notices)
        self.assertIn("CC BY 4.0", notices)
        self.assertIn("Eoghan Henn", notices)

    def test_session_start_locator_is_cheap(self):
        context = self.lifecycle.session_start_context(None, "activation")
        self.assertNotIn("self-improve", context.casefold())
        self.assertLessEqual(len(context.encode("utf-8")), self.lifecycle.SESSION_START_MAX_BYTES, )
        # Always-on must not dump observation taxonomy bodies.
        self.assertNotIn("siblings_checked", context)

    def test_learning_queue_harness_and_product_candidates(self):
        harness = {
            "category": "tooling",
            "title": "Graphify doctor fix-next gap",
            "lesson": "Operators needed one repair command after a store probe failed",
            "proposedChange": "Document repair --component graphify in doctor fix-next",
            "benefit": "Faster store repair on adopter hosts",
            "estimatedTokens": 100,
        }
        product = {
            "category": "guidance",
            "title": "Clarify empty-state copy",
            "lesson": "Users misread an empty dashboard as an error",
            "proposedChange": "Add empty-state guidance in the product UI",
            "benefit": "Fewer false support tickets",
            "estimatedTokens": 80,
        }
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary)
            with self.assertRaisesRegex(ValueError, "GitHub issues only"):
                self.learning.queue_learning(state, harness, "Owner/ExampleRepo", track="harness")
            with self.assertRaisesRegex(ValueError, "GitHub issues only"):
                self.learning.queue_learning(state, harness, "Owner/ExampleRepo")
            self.assertFalse((state / "queue.json").exists())
            second = self.learning.queue_learning(state, product, "Owner/ExampleRepo", track="product")
            self.assertEqual("queued", second["status"])
            document = self.learning.queue_document(state)
            self.assertEqual(1, len(document["items"]))
            raw = (state / "queue.json").read_text(encoding="utf-8")
            self.assertNotIn("/home/", raw)
            self.assertNotIn("password", raw.casefold())

    def test_router_skill_points_at_self_improve(self):
        import json
        from runtime import harness_index
        from runtime.repo_layout import manifest_path
        router = (skills_root(ROOT) / "chaos-engine/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("chaos-engine tool brain catalog", router)
        self.assertIn("learning session after every final delivery", router.casefold())
        catalog = harness_index.render_brain_catalog(json.loads(manifest_path(ROOT, "harness-index.json").read_text(encoding="utf-8")))
        self.assertIn("skills/self-improve/SKILL.md", catalog)

    def test_activation_forbids_ce_untouched_skip(self):
        activation = ACTIVATION.read_text(encoding="utf-8")
        self.assertIn("learning session after every final delivery", activation.casefold())
        self.assertIn("harness parity", activation.casefold())
        self.assertIn("hooks own", activation.casefold())
        self.assertIn("learning session", activation.casefold())
        router = (skills_root(ROOT) / "chaos-engine/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("learning session after every final delivery", router.casefold())
        self.assertNotIn("only on trigger", router.casefold())
        decisions = (references_root(ROOT) / "preserved-decisions.md").read_text(encoding="utf-8")
        self.assertIn("never local queues", decisions.casefold())
        life = (references_root(ROOT) / "lifecycle-hooks.md").read_text(encoding="utf-8")
        self.assertIn("gh pr merge", life)
        self.assertIn("learning session after every final delivery", life.casefold())

    def test_portable_guard_marks_pr_merge_as_confirmed_delivery(self):
        guard = load(hooks_root(ROOT) / "guard.py", "ce_guard_si_delivery")
        self.assertTrue(guard.confirmed_delivery_command("gh pr merge 123 --merge"))
        self.assertFalse(guard.confirmed_delivery_command("gh pr merge 123 --merge --auto"))
        self.assertFalse(guard.confirmed_delivery_command("gh pr merge 123 --auto --merge"))
        self.assertTrue(guard.confirmed_delivery_command("gh pr merge 123 --merge --auto=false"))
        self.assertTrue(guard.confirmed_delivery_command("py -3 scripts/agents/chaos_engine_cli.py delivery-status " "--manifest m --receipt-out r"))
        self.assertFalse(guard.confirmed_delivery_command("git push origin HEAD"))
        self.assertFalse(guard.confirmed_delivery_command("gh pr create --title x --body y"))
        source = _module_text(hooks_root(ROOT) / "guard.py")
        self.assertIn("Learning Session after every final delivery", source)
        self.assertNotIn("learning_triggered", source)
        self.assertIn("confirmed_delivery_command", source)
        self.assertIn("Do not write them to a local queue or into chat.", source)
        self.assertNotIn("harness queued N", source)


    def test_learning_session_runs_after_every_final_delivery(self):  # #6739
        ce = ROOT
        homes = ("references/delivery-cycle.md", "references/permanent-rules.md",
                 "references/bot-entry.md", "references/work-github-playbook.md",
                 "references/lifecycle-hooks.md", "references/hook-trigger-map.md",
                 "references/execution-workflows.md", "skills/chaos-engine/SKILL.md",
                 "skills/self-improve/SKILL.md", "skills/self-improve/references/activation.md",
                 "addons/design-skills/references/pipelines/runbook.md")
        for home in homes:
            text = " ".join(_layout_text(home).split())
            with self.subTest(home=home):
                self.assertIn("Learning Session after every final delivery", text)
                self.assertNotIn("only when a trigger fired", text)
                self.assertNotIn("only on trigger", text)
        cycle = " ".join((references_root(ROOT) / "delivery-cycle.md").read_text(encoding="utf-8").split())
        for rule in ("the owner approves a deliverable", "a publish (release, deploy, upload) completes",
                     "the final pull request of a task merges", "without the owner asking",
                     "File one spec issue", "Open ONE pull request", "`skip-release-notes`",
                     "MERGE method", "babysit it to merged", "never starts another Learning Session"):
            with self.subTest(rule=rule):
                self.assertIn(rule, cycle)


def test_awaiting_approval_non_empty_draft_no_errors():
    """A ## Enhancements block whose only bullet is awaiting approval: plus a draft returns no errors."""
    _PATH = runtime_root(ROOT) / "enhancement_disposition.py"
    _spec = importlib.util.spec_from_file_location("enhancement_disposition", _PATH)
    _mod = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    enhancement_errors = _mod.enhancement_errors
    note = f"# Retrospective\n\n## Enhancements\n\n- awaiting approval: initial notes"
    assert enhancement_errors(note) == []


def test_awaiting_approval_empty_draft_error_names_draft():
    """awaiting approval: with an empty draft returns an error that names the draft."""
    _PATH = runtime_root(ROOT) / "enhancement_disposition.py"
    _spec = importlib.util.spec_from_file_location("enhancement_disposition", _PATH)
    _mod = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    enhancement_errors = _mod.enhancement_errors
    note = f"# Retrospective\n\n## Enhancements\n\n- awaiting approval:"
    errs = enhancement_errors(note)
    assert len(errs) == 1
    assert "draft" in errs[0]


def test_nothing_actionable_with_draft_bullet_error():
    """nothing actionable together with that draft bullet returns an error."""
    _PATH = runtime_root(ROOT) / "enhancement_disposition.py"
    _spec = importlib.util.spec_from_file_location("enhancement_disposition", _PATH)
    _mod = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    enhancement_errors = _mod.enhancement_errors
    note = f"# Retrospective\n\n## Enhancements\n\nnothing actionable\n- awaiting approval: draft"
    errs = enhancement_errors(note)
    assert len(errs) >= 1
    assert "nothing actionable" in errs[-1]


def test_nothing_actionable_inside_awaiting_approval_draft_no_errors():
    """A ## Enhancements block whose only bullet is awaiting approval: say nothing actionable in the draft returns no errors."""
    _PATH = runtime_root(ROOT) / "enhancement_disposition.py"
    _spec = importlib.util.spec_from_file_location("enhancement_disposition", _PATH)
    _mod = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    enhancement_errors = _mod.enhancement_errors
    note = f"# Retrospective\n\n## Enhancements\n\n- awaiting approval: say nothing actionable in the draft"
    assert enhancement_errors(note) == []


def test_tracked_without_url_error():
    """tracked: without a GitHub URL returns an error."""
    _PATH = runtime_root(ROOT) / "enhancement_disposition.py"
    _spec = importlib.util.spec_from_file_location("enhancement_disposition", _PATH)
    _mod = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    enhancement_errors = _mod.enhancement_errors
    note = f"# Retrospective\n\n## Enhancements\n\n- tracked: memory leak in parser"
    errs = enhancement_errors(note)
    assert len(errs) == 1
    assert "URL" in errs[0] or "url" in errs[0]


def test_enhancements_nested_evidence_pack_and_wrapped_prefixes():
    """Nested ## Evidence pack and markdown-wrapped prefixes pass Stop-hook acceptance on first attempt."""
    disp = load(runtime_root(ROOT) / "enhancement_disposition.py", "ce_disp_772")
    guard = load(hooks_root(ROOT) / "guard.py", "ce_guard_772")
    note = (
        "what happened: fixed hook parser\n"
        "why it happened: nested heading sliced block\n"
        "continue doing: add boundary tests\n"
        "stop doing: truncate on Evidence pack\n"
        "start doing: test wrapped prefixes\n"
        "next action: await approval\n\n"
        "### Enhancements:\n\n"
        "- `shipped:` https://github.com/ShaftHQ/chaos-engine/pull/770\n"
        "- **tracked**: https://github.com/ShaftHQ/chaos-engine/issues/772\n"
        "- **rejected:** noisy duplicate alert\n\n"
        "## Evidence pack\n\n"
        "| Field | Value |\n| --- | --- |\n| Date | 2026-12-10 |\n\n"
        "- `awaiting approval`: add follow-up guard rule\n"
    )
    assert disp.enhancement_errors(note) == []
    assert guard._terminal_note_accepted(note) is True
    assert guard._learning_paid_by_note({"last_assistant_message": note}) is True
    confirm_note = note.replace("awaiting approval", "awaiting confirmation")
    assert disp.enhancement_errors(confirm_note) == []
    assert guard._terminal_note_accepted(confirm_note) is True
    assert guard._learning_paid_by_note({"last_assistant_message": confirm_note}) is True


class TestSelfImproveYieldAndExposure(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_yield_stats_exactness_and_empty_arms(self) -> None:
        from runtime import yield_stats
        empty = yield_stats.evaluate_yield(0, 0, 0, 10)
        self.assertEqual(empty["status"], "unavailable")
        self.assertEqual(empty["tier"], "INSUFFICIENT_DATA")
        self.assertIsNone(empty["recall"])
        self.assertIsNone(empty["ppvAtPi0"])
        self.assertIsNone(yield_stats.fisher_exact_two_sided(0, 5, 0, 5))

        good = yield_stats.evaluate_yield(8, 0, 1, 10, distinct_failed_tasks=3)
        self.assertEqual(good["status"], "available")
        self.assertEqual(good["tier"], "GOOD")
        self.assertLess(good["fisherP"], 0.05)
        self.assertGreater(good["oddsRatio"], 10.0)
        self.assertGreater(good["ppvAtPi0"], 0.7)
        lo, hi = good["recallCi"]
        self.assertTrue(0.0 <= lo <= good["recall"] <= hi <= 1.0)
        self.assertEqual(yield_stats.evaluate_yield(8, 0, 1, 10, distinct_failed_tasks=1)["tier"], "INSUFFICIENT_DATA")
        p_big = yield_stats.fisher_exact_two_sided(510, 0, 0, 510)
        assert p_big is not None and p_big < 1e-304
        self.assertIsNone(yield_stats.fisher_exact_two_sided(10**400, 0, 0, 1))
        self.assertEqual(yield_stats.haldane_anscombe_or(10**200, 10**200, 10**200, 10**200), 1.0)
        for bad_args in ((-1, 0, 1, 1), (True, 0, 1, 1), (float("nan"), 0, 1, 1), (float("inf"), 0, 1, 1)):
            with self.assertRaises(ValueError):
                yield_stats.evaluate_yield(*bad_args)
        with self.assertRaises(ValueError):
            yield_stats.evaluate_yield(0, 0, 0, 0, pi0=2.0)
        with self.assertRaises(ValueError):
            yield_stats.wilson_interval(2, 1)

    def test_claim_hash_and_anti_proxy_lint(self) -> None:
        from runtime import yield_stats
        h1 = yield_stats.compute_claim_hash("Fail when exit code is non-zero (e.g. exit 2).")
        h2 = yield_stats.compute_claim_hash("Fail when exit code is non-zero.")
        self.assertEqual(h1, h2)
        self.assertEqual(yield_stats.compute_claim_hash("Fail when exit code is non-zero (e.g. foo(bar) baz)."), h2)
        self.assertEqual(h2, yield_stats.compute_claim_hash("Fail when exit code is non-zero often because."))
        self.assertNotEqual(yield_stats.compute_claim_hash("Reject empty."), yield_stats.compute_claim_hash("Reject sometimes if empty."))
        self.assertIn("proxy-only-predicate", yield_stats.lint_heuristic_predicate("Reject responses based only on character length."))
        self.assertEqual(yield_stats.lint_heuristic_predicate("Reject when exit code is non-zero."), [])
        self.assertIn("parenthetical-example", yield_stats.lint_heuristic_predicate("Fail on bad header (e.g. missing token)."))
        self.assertIn("frequency-hedging", yield_stats.lint_heuristic_predicate("Usually when retries fail, reset client."))
        nested = "Reject bad input (e.g. foo(bar))."
        self.assertNotEqual(yield_stats.compute_claim_hash(nested), yield_stats.compute_claim_hash(nested + " EXTRA"))
        self.assertEqual(yield_stats.compute_claim_hash(nested), yield_stats.compute_claim_hash("Reject bad input."))
        self.assertIn("parenthetical-example", yield_stats.lint_heuristic_predicate(nested))
        unbalanced = "Reject bad input (e.g. foo(bar)."
        self.assertNotEqual(yield_stats.compute_claim_hash(unbalanced), yield_stats.compute_claim_hash("Reject bad input."))
        self.assertNotIn("parenthetical-example", yield_stats.lint_heuristic_predicate(unbalanced))

    def test_exposure_overflow_and_dedupe_pinning(self) -> None:
        from runtime import heuristics
        item = heuristics.add_heuristic("Check exit code on every build step.", source="learning-session", origin="owner", project=self.project, task_key="dev-pin")
        heuristics.add_heuristic("Check exit code on every build step.", source="learning-session", origin="owner", project=self.project, task_key="dev-dup")
        self.assertEqual(heuristics.record_feedback(item["id"], "helpful", project=self.project, task_key="dev-dup")["freshConfirmations"], 0)
        for idx in range(heuristics.MAX_EXPOSED_KEYS + 2):
            heuristics.record_feedback(item["id"], "harmful", project=self.project, task_key=f"junk-{idx}")
        heuristics.apply_delta(item["id"], text="Check exit code and stderr on every build step.", project=self.project)
        ov_after = heuristics.record_feedback(item["id"], "helpful", project=self.project, task_key="dev-pin")
        self.assertEqual(ov_after["freshConfirmations"], 0)
        self.assertTrue(ov_after["revalidationRequired"])

    def test_exposure_gate_claim_invalidation_and_draft_pr_eligibility(self) -> None:
        from runtime import draft_skill_pr, heuristics, insight_extract
        item = heuristics.add_heuristic("Check exit code before marking step passed.", source="learning-session", origin="owner", project=self.project, task_key="dev-task-1")
        self.assertIn("claimHash", item)
        self.assertEqual(item["freshConfirmations"], 0)
        self.assertEqual(len(item["exposedTaskKeys"]), 1)
        q_item = heuristics.add_heuristic("Web tip to verify stderr schema before retry.", source="web", origin="web", project=self.project, task_key="dev-task-w")
        heuristics.record_feedback(q_item["id"], "helpful", project=self.project, task_key="heldout-w")
        self.assertEqual(heuristics.record_feedback(item["id"], "helpful", project=self.project, task_key="dev-task-1")["freshConfirmations"], 0)
        st0 = draft_skill_pr.provenance_promotion_status(self.project)
        self.assertEqual((st0["promotable"], st0["awaitingRevalidation"]), (0, 1))
        self.assertEqual(heuristics.record_feedback(item["id"], "helpful", project=self.project, task_key="heldout-task-2")["freshConfirmations"], 1)
        self.assertEqual(draft_skill_pr.provenance_promotion_status(self.project)["promotable"], 1)
        mutated = heuristics.apply_delta(item["id"], text="Check both exit code and stderr schema before marking passed.", project=self.project)
        self.assertTrue(mutated["revalidationRequired"])
        self.assertEqual(mutated["freshConfirmations"], 0)
        self.assertEqual(len(mutated["epochHistory"]), 1)
        st2 = draft_skill_pr.provenance_promotion_status(self.project)
        self.assertEqual((st2["promotable"], st2["awaitingRevalidation"]), (0, 1))
        re_old = heuristics.record_feedback(item["id"], "helpful", project=self.project, task_key="heldout-task-2")
        self.assertTrue(re_old["revalidationRequired"])
        self.assertEqual(re_old["freshConfirmations"], 0)
        doc = heuristics.load_index(self.project)
        for it in doc["items"]:
            if it["id"] == item["id"]:
                it["revalidationRequired"] = False
                it["freshConfirmations"] = True
        heuristics.save_index(doc, self.project)
        self.assertEqual(draft_skill_pr.provenance_promotion_status(self.project)["promotable"], 0)
        ins = insight_extract.record_success_chunk("Verify schema hash on disk before commit.", project=self.project)
        self.assertIn("claimHash", ins)
        edited = insight_extract.apply_operator("EDIT", insight_id=ins["id"], text="Verify exit code and schema hash before commit.", project=self.project)
        assert edited is not None and edited["claimHash"] != ins["claimHash"]

    def test_meta_optimize_and_learn_traces_yield_summary_wiring(self) -> None:
        import json
        from runtime import heuristics, learn_traces_mrv, meta_optimize
        (self.project / "harness").mkdir()
        (self.project / "harness" / "tool.py").write_text("# stub\n", encoding="utf-8")
        heuristics.add_heuristic("Validate schema before commit.", source="learning-session", origin="owner", project=self.project, task_key="dev-1")
        ys = meta_optimize.review(self.project)["yieldSummary"]
        self.assertEqual(ys["status"], "unavailable")
        self.assertIsNone(ys["recall"])
        self.assertEqual((ys["claimStamped"], ys["awaitingRevalidation"]), (1, 1))
        run_dir = self.project / "lt-run"
        verify_dir = run_dir / "verify"
        verify_dir.mkdir(parents=True)
        (run_dir / "manifest.json").write_text(json.dumps({"sessions_kept": 2}), encoding="utf-8")
        (verify_dir / "verdict.json").write_text(json.dumps({"kept": [], "sessionsCited": ["s1", "s2"], "confusion": {"tp": 8, "fp": -5, "fn": 1, "tn": 10, "distinctFailedTasks": 3}}), encoding="utf-8")
        bad_doc = learn_traces_mrv.finalize(run_dir)
        self.assertEqual(bad_doc["yieldSummary"]["status"], "unavailable")
        self.assertTrue(bad_doc["yieldSummary"]["confusionInvalid"])
        (verify_dir / "verdict.json").write_text(json.dumps({"kept": [], "sessionsCited": ["s1", "s2"], "confusion": {"tp": 8, "fp": 0, "fn": 1, "tn": 10, "distinctFailedTasks": 3}}), encoding="utf-8")
        self.assertEqual(learn_traces_mrv.finalize(run_dir)["yieldSummary"]["tier"], "GOOD")


if __name__ == "__main__":
    unittest.main()
