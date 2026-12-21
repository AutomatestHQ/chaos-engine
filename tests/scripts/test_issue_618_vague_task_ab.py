"""Issue #618: vague-task pilot rig is reproducible from the tree."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / "evals" / "experiments" / "vague-task-ab"

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

class VagueTaskAbTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.analyze = _load("vague_task_analyze", EXP / "analyze.py")
        cls.run_arm = _load("vague_task_run_arm", EXP / "run_arm.py")

    def test_manifest_matches_hidden_suite(self):
        hashes = self.analyze.manifest_hashes(EXP)
        self.assertEqual(hashes["recorded"], hashes["live"])
        self.assertEqual(len(hashes["live"]), 2)
        raw = (EXP / "hidden" / "acceptance_cases.json").read_bytes()
        flipped = raw[:10] + bytes([raw[10] ^ 1]) + raw[11:]
        import hashlib

        self.assertNotEqual(hashlib.sha256(flipped).hexdigest(), hashes["live"]["hidden/acceptance_cases.json"])

    def test_dry_run_csv_matches_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "results.csv"
            proc = subprocess.run([sys.executable, str(EXP / "analyze.py"), "--dry-run", "--output", str(dest)], cwd=EXP, check=False, capture_output=True, text=True, )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with dest.open(encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual({row["arm"] for row in rows}, {"A", "B"})
            schema = self.analyze.load_schema()
            for raw in rows:
                errors = self.analyze.validate_row(self.analyze.row_from_csv(raw), schema)
                self.assertEqual(errors, [])

    def test_validator_rejects_missing_metric(self):
        row = self.analyze.session_to_row(EXP / "fixtures" / "arm-a.jsonl")
        del row["acceptance_score"]
        self.assertTrue(any("missing" in err for err in self.analyze.validate_row(row)))

    def test_validator_rejects_non_numeric_tokens(self):
        row = self.analyze.session_to_row(EXP / "fixtures" / "arm-a.jsonl")
        row["total_tokens"] = "many"
        self.assertTrue(any("total_tokens" in err for err in self.analyze.validate_row(row)))

    def test_validator_rejects_incomplete_without_lower_bound(self):
        row = self.analyze.session_to_row(EXP / "fixtures" / "arm-b.jsonl")
        row["usage_is_incomplete"] = True
        row["usage_lower_bound"] = False
        errors = self.analyze.validate_row(row)
        self.assertIn("usage_is_incomplete without lower bound", errors)

    def test_run_arm_dry_run_caps_match_protocol(self):
        proc = subprocess.run([sys.executable, str(EXP / "run_arm.py"), "--arm", "A", "--dry-run"], cwd=EXP, check=False, capture_output=True, text=True, )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = proc.stdout
        self.assertIn("command: ", text)
        self.assertIn("home: ", text)
        protocol = (EXP / "PROTOCOL.md").read_text(encoding="utf-8")
        expected = self.run_arm.caps_from_protocol(protocol)
        printed = self.run_arm.caps_from_protocol(text)
        self.assertEqual(printed, expected)
        command = next(line for line in text.splitlines() if line.startswith("command: "))
        self.assertIn(f"timeout {expected['timeout']}", command)
        self.assertIn(f"--max-turns {expected['max_turns']}", command)
        self.assertIn(f"--background-wait-timeout {expected['background_wait_timeout']}", command)

    def test_no_machine_local_workspace_paths(self):
        offenders = []
        for path in sorted(EXP.rglob("*")):
            if not path.is_file():
                continue
            if b"/workspace/" in path.read_bytes():
                offenders.append(path.relative_to(EXP).as_posix())
        self.assertEqual(offenders, [])

    def test_experiment_report_template_names_durable_evidence(self):
        template = ROOT / ".github" / "ISSUE_TEMPLATE" / "experiment_report.yml"
        text = template.read_text(encoding="utf-8")
        self.assertIn("Evidence is a committed path, a release asset, or an issue attachment, never an absolute path on a developer's machine.", text, )

if __name__ == "__main__":
    unittest.main()
