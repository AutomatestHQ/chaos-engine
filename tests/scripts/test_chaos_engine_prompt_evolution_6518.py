"""#6518: accept prompt or skill text only after a passing harness eval report."""
from __future__ import annotations
from tests.support import _TD, load_path_nr as load, references_root, runtime_root, _rt, _wt
import contextlib
import io
import json
import pathlib
import unittest
ROOT = pathlib.Path(__file__).resolve().parents[2]
def suite_report(*, task_passed: bool, suite_passed: bool, required: float) -> dict:
    missed = required - required
    held = required if suite_passed and task_passed else missed
    task_score = required if task_passed else missed
    return {
        "passed": suite_passed and task_passed,
        "pass_at_k": held,
        "threshold_pass_at_k": required,
        "results": [{"id": "reg-prompt-evolution-6518", "module": "tests.scripts.test_chaos_engine_prompt_evolution_6518", "passed": task_passed, "pass_at_k": task_score, }],
    }
class PromptEvolutionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load(runtime_root(ROOT) / "prompt_evolve.py", "ce_prompt_6518")
        suite = load(ROOT / "scripts/ci/chaos_engine_harness_eval_suite.py", "ce_suite_6518")
        cls.required = float(suite.load_manifest()["thresholds"]["pass_at_k"])
    def _project(self, tmp: str) -> pathlib.Path:
        project = pathlib.Path(tmp)
        (project / ".chaos-engine").mkdir()
        _wt(project / ".chaos-engine" / "install.py", "# probe\n")
        return project
    def _cli(self, argv: list[str]):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = self.mod.main(argv)
        self.assertEqual(code, 0)
        return json.loads(buffer.getvalue())
    def test_reference_and_permanent_rule(self):
        refs = references_root(ROOT)
        text = _rt(refs / "harness-learn.md")
        self.assertIn("2507.19457", text)
        self.assertIn("reg-prompt-evolution-6518", text)
        permanent = _rt(refs / "permanent-rules.md")
        self.assertIn("harness-learn.md#prompt-and-skill-evolution-eval-scored", permanent)
    def test_accept_requires_a_passing_suite_report(self):
        with _TD() as tmp:
            project = self._project(tmp)
            base = ["--project", str(project)]
            manifest = str(ROOT / "evals/harness-suite/manifest.json")
            proposed = self._cli(["propose", "--kind", "skill", "--name", "shorter-gate", "--text", "Register a new harness test before pushing", *base, ])
            candidate_id = proposed["id"]
            with self.assertRaises(ValueError):
                self.mod.accept_candidate(candidate_id, project=project, eval_manifest=pathlib.Path(manifest))
            failed = pathlib.Path(tmp) / "failed.json"
            _wt(failed, json.dumps(suite_report(task_passed=False, suite_passed=False, required=self.required)))
            with self.assertRaises(ValueError):
                self.mod.main(["score", "--id", candidate_id, "--report", str(failed), "--eval-manifest", manifest, *base])
            passed = pathlib.Path(tmp) / "passed.json"
            _wt(passed, json.dumps(suite_report(task_passed=True, suite_passed=True, required=self.required)))
            scored = self._cli(["score", "--id", candidate_id, "--report", str(passed), "--eval-manifest", manifest, *base])
            self.assertTrue(scored["score"]["passed"])
            accepted = self._cli(["accept", "--id", candidate_id, "--eval-manifest", manifest, *base])
            body = _rt(pathlib.Path(accepted["path"]))
            self.assertIn("Register a new harness test", body)
            self.assertTrue(accepted["path"].endswith(f"accepted/{candidate_id}.md"))
            report = self._cli(["summary", *base])
            self.assertEqual(report["acceptedCount"], 1)
            self.assertTrue(report["evalGateOpen"])
    def test_closed_gate_and_private_text_are_refused(self):
        with _TD() as tmp:
            project = self._project(tmp)
            closed = pathlib.Path(tmp) / "closed.json"
            _wt(closed, '{"tasks": []}\n')
            with self.assertRaises(ValueError):
                self.mod.propose("note", "x", "text", project=project)
            with self.assertRaises(ValueError):
                self.mod.propose("prompt", "x", "api_key=abcdefghijklmnop", project=project)
            item = self.mod.propose("prompt", "keep", "Prefer the suite score", project=project)
            with self.assertRaises(ValueError):
                self.mod.score_candidate(item["id"], closed, project=project, eval_manifest=closed, )
