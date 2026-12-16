"""Harness eval suite: schema, pass@k report, and PR-gate wiring (#6519)."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
import unittest.mock
from contextlib import redirect_stdout
from pathlib import Path

import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))  # noqa: E402,E702 - self-locating under python3 -I (#7197)
from scripts.ci.chaos_engine_harness_eval_suite import (evaluate_suite, evaluate_task, flakiness, load_manifest, pass_at_k, pass_pow_k, summarize_usage, validate_manifest, _run_command, _run_pytest, main, )

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import references_root  # noqa: E402
DOC = references_root(ROOT) / "harness-learn.md"
MANIFEST = ROOT / "evals/harness-suite/manifest.json"
CATALOG = references_root(ROOT) / "zero-llm-catalog.md"


class HarnessEvalSuiteTests(unittest.TestCase):
    def test_manifest_schema_and_coverage(self):
        document = load_manifest(MANIFEST)
        defects = validate_manifest(document)
        self.assertEqual([], defects, msg=defects)
        self.assertEqual(1, document["schema_version"])
        self.assertGreaterEqual(len(document["tasks"]), 20)
        sets = {row["set"] for row in document["tasks"]}
        self.assertEqual({"capability", "regression"}, sets)
        areas = {row["area"] for row in document["tasks"]}
        self.assertLessEqual({"installer", "doctor", "entry", "hooks", "retrieve"}, areas)
        regression_issues = {row["source_issue"] for row in document["tasks"] if row["set"] == "regression"}
        self.assertGreaterEqual(len(regression_issues), 12)

    def test_pass_at_k_helper(self):
        self.assertEqual(1.0, pass_at_k([True]))
        self.assertEqual(0.0, pass_at_k([False]))
        self.assertEqual(1.0, pass_at_k([False, True]))
        self.assertEqual(0.0, pass_at_k([]))

    def test_pass_pow_k_and_flakiness(self):
        self.assertEqual(1.0, pass_pow_k([True]))
        self.assertEqual(0.0, pass_pow_k([False]))
        self.assertEqual(1.0, pass_pow_k([True, True, True]))
        self.assertEqual(0.0, pass_pow_k([True, False, True]))
        self.assertEqual(0.0, pass_pow_k([False, False, False]))
        self.assertEqual(0.0, pass_pow_k([]))
        self.assertEqual(0.0, flakiness([True]))
        self.assertEqual(0.0, flakiness([False, False, False]))
        self.assertEqual(1.0, flakiness([True, False, True]))
        self.assertEqual(1.0, pass_at_k([True, False, True]))

    def test_null_cost_is_unknown_and_not_summed(self):
        mixed = summarize_usage([{"cost_usd": None}, {"cost_usd": 2.5}])
        self.assertEqual("cost: unknown (1 of 2 trials unmeasured)", mixed)
        self.assertNotIn("2.5", mixed)
        self.assertEqual("cost: 3.500000", summarize_usage([{"cost_usd": 1.5}, {"cost_usd": 2}]), )
        self.assertEqual("cost: unknown (2 of 2 trials unmeasured)", summarize_usage([{"cost_usd": None}, {"cost_usd": None}]), )

    def test_k3_mixed_reports_pass_pow_and_flakiness(self):
        document = load_manifest(MANIFEST)
        tiny = {
            **document,
            "thresholds": {
                "pass_at_k": 1.0,  # nosec B105 - suite threshold, not a credential.
                "default_k": 1,
                "min_tasks": 1,
                "min_capability": 0,
                "min_regression": 1,
            },
            "tasks": [{"id": "reg-mixed", "set": "regression", "area": "doctor", "source_issue": 1, "k": 3, "runner": "unittest", "module": "tests.scripts.test_chaos_engine_ce_brief_eval_fixtures", }],
        }
        outcomes = [(True, "ok"), (False, "no"), (True, "ok")]
        with unittest.mock.patch("scripts.ci.chaos_engine_harness_eval_suite._run_unittest", side_effect=outcomes, ):
            report = evaluate_suite(tiny, root=ROOT)
        row = report["results"][0]
        self.assertEqual(1.0, row["pass_at_k"])
        self.assertEqual(0.0, row["pass_pow_k"])
        self.assertEqual(1.0, row["flakiness"])
        self.assertEqual(1.0, report["pass_at_k"])
        self.assertEqual(0.0, report["pass_pow_k"])
        self.assertEqual(1.0, report["flakiness"])
        self.assertIn("unknown", report["cost"])
        self.assertIsNone(row["attempts"][0]["usage"]["cost_usd"])
        self.assertIsInstance(row["attempts"][0]["usage"]["wall_s"], float)

    def test_k3_all_pass_and_all_fail(self):
        self.assertEqual((1.0, 1.0, 0.0), (pass_at_k([True, True, True]), pass_pow_k([True, True, True]), flakiness([True, True, True])))
        task = {"id": "reg-all-fail", "set": "regression", "area": "doctor", "source_issue": 1, "k": 3, "runner": "unittest", "module": "tests.scripts.does_not_run", }
        with unittest.mock.patch("scripts.ci.chaos_engine_harness_eval_suite._run_unittest", return_value=(False, "no"), ):
            row = evaluate_task(task, root=ROOT, default_k=1, timeout=5)
        self.assertEqual(0.0, row["pass_at_k"])
        self.assertEqual(0.0, row["pass_pow_k"])
        self.assertEqual(0.0, row["flakiness"])
        self.assertFalse(row["passed"])

    def test_timeout_is_a_failed_attempt_and_json_still_prints(self):
        document = {
            "schema_version": 1,
            "package": "chaos-engine",
            "thresholds": {
                "pass_at_k": 1.0,  # nosec B105 - suite threshold, not a credential.
                "default_k": 1,
                "min_tasks": 1,
                "min_capability": 0,
                "min_regression": 1,
            },
            "tasks": [{"id": "reg-timeout", "set": "regression", "area": "doctor", "source_issue": 1, "k": 1, "runner": "unittest", "module": "tests.scripts.does_not_run", }],
        }

        def hang(module, *, root, timeout):
            return _run_command([sys.executable, "-c", "import time; time.sleep(30)"], root=root, timeout=1, )

        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "manifest.json"
            manifest.write_text(json.dumps(document), encoding="utf-8")
            stdout = io.StringIO()
            with unittest.mock.patch("scripts.ci.chaos_engine_harness_eval_suite._run_unittest", side_effect=hang, ):
                with redirect_stdout(stdout):
                    code = main(["--json", "--manifest", str(manifest), "--timeout", "8"])
        self.assertEqual(1, code)
        text = stdout.getvalue()
        self.assertNotIn("Traceback", text)
        report = json.loads(text)
        self.assertIn("pass_pow_k", report)
        self.assertIn("flakiness", report)
        self.assertEqual(0.0, report["pass_at_k"])
        self.assertEqual(0.0, report["pass_pow_k"])
        self.assertEqual(0.0, report["flakiness"])
        self.assertFalse(report["passed"])
        self.assertIn("unknown", report["cost"])
        self.assertNotIn("cost: 0", report["cost"])
        attempt = report["results"][0]["attempts"][0]
        self.assertFalse(attempt["passed"])
        self.assertEqual(1, len(report["results"][0]["attempts"]))
        self.assertIsNone(attempt["usage"]["cost_usd"])
        self.assertGreaterEqual(attempt["usage"]["wall_s"], 0.5)

    def test_documented_runner_and_gate(self):
        text = DOC.read_text(encoding="utf-8")
        self.assertIn("scripts/ci/chaos_engine_harness_eval_suite.py", text)
        self.assertIn("pass@k", text)
        self.assertIn("capability", text)
        self.assertIn("regression", text)
        self.assertIn("harness-eval-suite-contract", text)
        catalog = CATALOG.read_text(encoding="utf-8")
        self.assertIn("tool.py catalog", catalog)
        self.assertIn("harness-learn.md", catalog)
        workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        step = workflow.split("- name: Harness eval suite", 1)[1].split("- name:", 1)[0]
        self.assertIn("chaos_engine_harness_eval_suite.py --json", step)
        self.assertNotIn("set +e", step)
        self.assertNotIn("-gt 1", step)

    def test_runner_executes_a_live_module(self):
        document = load_manifest(MANIFEST)
        task = next(row for row in document["tasks"] if row["id"] == "cap-ce-brief-fixtures")
        tiny = {
            **document,
            "thresholds": {
                "pass_at_k": 1.0,  # nosec B105 - suite threshold, not a credential.
                "default_k": 1,
                "min_tasks": 1,
                "min_capability": 1,
                "min_regression": 0,
            },
            "tasks": [task],
        }
        report = evaluate_suite(tiny, root=ROOT, timeout=90)
        self.assertEqual([], report["defects"], msg=report["defects"])
        self.assertTrue(report["passed"], msg=json.dumps(report["results"], indent=2)[:4000])
        self.assertEqual(1.0, report["pass_at_k"])
        self.assertEqual(1.0, report["pass_pow_k"])
        self.assertEqual(0.0, report["flakiness"])
        self.assertEqual(1.0, report["case_pass_rate"])
        usage = report["results"][0]["attempts"][0]["usage"]
        self.assertIsNone(usage["input_tokens"])
        self.assertIsNone(usage["output_tokens"])
        self.assertIsNone(usage["cost_usd"])
        self.assertGreaterEqual(usage["wall_s"], 0.0)
        self.assertIn("unknown", report["cost"])

    def test_pytest_runner_executes_a_live_module(self):
        ok, output = _run_pytest("tests.scripts.test_chaos_engine_ce_brief_eval_fixtures", root=ROOT, timeout=90, )
        self.assertTrue(ok, msg=output[-2000:])

    def test_validate_rejects_empty_corpus(self):
        document = {
            "schema_version": 1,
            "package": "chaos-engine",
            "thresholds": {
                "pass_at_k": 1.0,  # nosec B105 - suite threshold, not a credential.
                "default_k": 1,
                "min_tasks": 20,
                "min_capability": 6,
                "min_regression": 12,
            },
            "tasks": [],
        }
        defects = validate_manifest(document)
        self.assertTrue(any("tasks" in item for item in defects))

    def test_evaluate_suite_reports_failure(self):
        document = load_manifest(MANIFEST)
        tiny = {
            **document,
            "thresholds": {
                "pass_at_k": 1.0,  # nosec B105 - suite threshold, not a credential.
                "default_k": 1,
                "min_tasks": 1,
                "min_capability": 0,
                "min_regression": 1,
            },
            "tasks": [{"id": "reg-fake", "set": "regression", "area": "doctor", "source_issue": 1, "k": 1, "runner": "unittest", "module": "tests.scripts.does_not_exist_module", }],
        }
        with unittest.mock.patch("scripts.ci.chaos_engine_harness_eval_suite._run_unittest", return_value=(False, "boom"), ):
            report = evaluate_suite(tiny, root=ROOT)
        self.assertFalse(report["passed"])
        self.assertEqual(0.0, report["pass_at_k"])

    def test_worker_env_strips_ambient_vars_and_isolates_tmpdir(self):
        import os

        probe_code = (
            "import json, os, tempfile; "
            "print(json.dumps({"
            "'ag': os.environ.get('ANTIGRAVITY_CONVERSATION_ID'), "
            "'ag2': os.environ.get('ANTIGRAVITY_AGENT'), "
            "'graph': os.environ.get('CHAOS_ENGINE_GRAPHIFY_OUT'), "
            "'palace': os.environ.get('CHAOS_ENGINE_MEMPALACE'), "
            "'tmux': os.environ.get('TMUX'), "
            "'pane': os.environ.get('TMUX_PANE'), "
            "'tmpdir': os.environ.get('TMPDIR'), "
            "'tempdir': tempfile.gettempdir()"
            "}))"
        )
        dirty = {
            "ANTIGRAVITY_CONVERSATION_ID": "conv-794",
            "ANTIGRAVITY_AGENT": "1",
            "CHAOS_ENGINE_GRAPHIFY_OUT": "/tmp/dirty-graph",
            "CHAOS_ENGINE_MEMPALACE": "/tmp/dirty-palace",
            "CHAOS_ENGINE_SESSION_ID": "sess-794",
            "CODEX_THREAD_ID": "codex-794",
            "OPENCODE_SESSION_ID": "opencode-794",
            "TMUX": "/tmp/tmux-1000/default,1,0",
            "TMUX_PANE": "%794",
            "TMPDIR": "/tmp",
        }
        with unittest.mock.patch.dict(os.environ, dirty, clear=False):
            ok1, out1 = _run_command([sys.executable, "-c", probe_code], root=ROOT, timeout=30)
            ok2, out2 = _run_command([sys.executable, "-c", probe_code], root=ROOT, timeout=30)
        self.assertTrue(ok1, msg=out1)
        self.assertTrue(ok2, msg=out2)
        data1 = json.loads(out1)
        data2 = json.loads(out2)
        for data in (data1, data2):
            self.assertIsNone(data["ag"])
            self.assertIsNone(data["ag2"])
            self.assertIsNone(data["graph"])
            self.assertIsNone(data["palace"])
            self.assertIsNone(data["tmux"])
            self.assertIsNone(data["pane"])
            self.assertNotEqual("/tmp", data["tmpdir"])
            self.assertEqual(data["tmpdir"], data["tempdir"])
        self.assertNotEqual(data1["tmpdir"], data2["tmpdir"])

    def test_fast_temp_noexec_fallback_and_forced_worker_env_isolation(self):
        import os
        import tempfile
        import types
        from tests.support.fast_harness import fast_temp_base, isolated_worker_env, select_fast_temp_and_pycache

        noexec_flag = getattr(os, "ST_NOEXEC", 8)
        fake_stat = types.SimpleNamespace(f_flag=noexec_flag)
        with tempfile.TemporaryDirectory() as td:
            temp_root = Path(td)
            dirty_parent = {
                "PATH": os.environ.get("PATH", "/usr/bin"),
                "CHAOS_ENGINE_STORE_REFRESH": "1",
                "CHAOS_ENGINE_PROTECTED_GROK_HOME": "/tmp/parent-grok",
                "CHAOS_ENGINE_PROTECTED_GROK_HOME_LOG": "/tmp/parent.log",
                "CHAOS_ENGINE_CONFIG_HOME": "/tmp/host-cfg",
                "CHAOS_ENGINE_STATE_DIR": "/tmp/host-state",
                "XDG_STATE_HOME": "/tmp/host-xdg",
            }
            worker_env = isolated_worker_env(dirty_parent, temp_root=temp_root, grok_home=temp_root / "gh")
            self.assertEqual("0", worker_env["CHAOS_ENGINE_STORE_REFRESH"])
            self.assertEqual(str(temp_root / "gh"), worker_env["CHAOS_ENGINE_PROTECTED_GROK_HOME"])
            self.assertEqual(str(temp_root / "grok-home.tripwire.log"), worker_env["CHAOS_ENGINE_PROTECTED_GROK_HOME_LOG"])
            for stripped in ("CHAOS_ENGINE_CONFIG_HOME", "CHAOS_ENGINE_STATE_DIR", "XDG_STATE_HOME"):
                self.assertNotIn(stripped, worker_env)

            with (
                unittest.mock.patch.object(os, "ST_NOEXEC", noexec_flag, create=True),
                unittest.mock.patch("os.statvfs", return_value=fake_stat),
                unittest.mock.patch.dict(os.environ, {"TMPDIR": "/dev/shm/ce-pytest-1", "TEMP": "/dev/shm/ce-pytest-1", "TMP": "/dev/shm/ce-pytest-1"}),
            ):
                prev = tempfile.tempdir
                tempfile.tempdir = "/dev/shm/ce-pytest-1"
                try:
                    env_sel = select_fast_temp_and_pycache(create=False)
                    base_sel = fast_temp_base(create=False)
                finally:
                    tempfile.tempdir = prev
                self.assertFalse(env_sel["TMPDIR"].startswith("/dev/shm"))
                self.assertFalse(base_sel.startswith("/dev/shm"))

    def test_worker_env_isolates_home_xdg_and_localappdata_and_cleans_up(self):
        import os
        from scripts.ci.chaos_engine_harness_eval_suite import _stdlib_isolated_worker_env

        keys = (
            "HOME",
            "USERPROFILE",
            "XDG_CONFIG_HOME",
            "XDG_DATA_HOME",
            "XDG_STATE_HOME",
            "XDG_CACHE_HOME",
            "LOCALAPPDATA",
        )
        probe_code = (
            "import json, os; "
            f"keys = {list(keys)!r}; "
            "print(json.dumps({k: os.environ.get(k) for k in keys}))"
        )
        dirty = {
            "HOME": "/tmp/parent-real-home",
            "USERPROFILE": "/tmp/parent-real-home",
            "XDG_CONFIG_HOME": "/tmp/parent-xdg-config",
            "XDG_DATA_HOME": "/tmp/parent-xdg-data",
            "XDG_STATE_HOME": "/tmp/parent-xdg-state",
            "XDG_CACHE_HOME": "/tmp/parent-xdg-cache",
            "LOCALAPPDATA": "/tmp/parent-localappdata",
        }
        with unittest.mock.patch.dict(os.environ, dirty, clear=False):
            ok1, out1 = _run_command([sys.executable, "-c", probe_code], root=ROOT, timeout=30)
            ok2, out2 = _run_command([sys.executable, "-c", probe_code], root=ROOT, timeout=30)
        self.assertTrue(ok1, msg=out1)
        self.assertTrue(ok2, msg=out2)
        d1 = json.loads(out1)
        d2 = json.loads(out2)
        for key in keys:
            self.assertTrue(d1[key])
            self.assertTrue(d2[key])
            self.assertNotEqual(dirty[key], d1[key])
            self.assertNotEqual(dirty[key], d2[key])
            self.assertNotEqual(d1[key], d2[key])
            self.assertFalse(Path(d1[key]).exists(), f"leaked worker dir for {key}: {d1[key]}")
            self.assertFalse(Path(d2[key]).exists(), f"leaked worker dir for {key}: {d2[key]}")

        with tempfile.TemporaryDirectory() as td:
            tr = Path(td)
            stdlib_env = _stdlib_isolated_worker_env(dirty, temp_root=tr, grok_home=tr / "gh")
            for key in keys:
                self.assertNotEqual(dirty[key], stdlib_env[key])
                self.assertTrue(Path(stdlib_env[key]).is_dir())
            self.assertEqual(str(tr / "home"), stdlib_env["HOME"])
            self.assertEqual(str(tr / "home"), stdlib_env["USERPROFILE"])


if __name__ == "__main__":
    unittest.main()
