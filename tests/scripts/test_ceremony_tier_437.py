"""Ceremony tier, compact small entry, guards, memory template, and the small reviewer."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root, rules_root, runtime_root, skills_root, tool_entry  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TIER = _load("ce_ceremony_tier_437", runtime_root(ROOT) / "ceremony_tier.py")
TOOL = _load("ce_tool_437", tool_entry(ROOT))
GATE = _load("ce_delegation_gate_437", hooks_root(ROOT) / "delegation_gate.py")
PRE_DONE = _load("ce_pre_done_437", runtime_root(ROOT) / "pre_done_review.py")
DELETE = _load("ce_delete_guard_437", runtime_root(ROOT) / "delete_guard.py")
SECRET = _load("ce_secret_guard_437", runtime_root(ROOT) / "secret_guard.py")
ETHICS = _load("ce_ethics_437", rules_root(ROOT) / "ethics_check.py")
MEMORY = _load("ce_memory_save_437", runtime_root(ROOT) / "memory_save.py")


def _quiet_env() -> dict[str, str]:
    env = os.environ.copy()
    env["CHAOS_ENGINE_STORE_REFRESH"] = "0"
    env["CHAOS_ENGINE_TEST_REPO_GUARD"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


class CeremonyTierTest(unittest.TestCase):
    def test_three_fixtures_per_tier_and_high_risk_wins_over_size(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            empty = root / "empty"
            empty.mkdir()
            near = root / "near"
            near.mkdir()
            (near / "app.py").write_text("\n".join(f"value = {i}" for i in range(20)), encoding="utf-8")
            planned = root / "planned"
            planned.mkdir()
            (planned / "app.py").write_text("\n".join(f"value = {i}" for i in range(100)), encoding="utf-8")
            large = root / "large"
            (large / "src").mkdir(parents=True)
            (large / "src" / "app.py").write_text("\n".join(f"value = {i}" for i in range(2100)), encoding="utf-8", )
            small = (TIER.classify_task("build me a calculator", root=empty), TIER.classify_task("make a todo app", root=near), TIER.classify_task("Add a clear button. Keep the layout.", root=planned, planned_files=2, planned_lines=40, ), )
            normal = (
                TIER.classify_task("update the parser", root=large, planned_files=10, planned_lines=800),
                TIER.classify_task("build me a calculator", root=large),
                TIER.classify_task("Build a notes tool. It stores text locally and opens on a desktop window.", root=empty, ),
            )
            high = (
                TIER.classify_task("build me a calculator", root=empty, paths=["src/payments/charge.py"]),
                TIER.classify_task("add login", root=empty, paths=["src/auth/login.py"]),
                TIER.classify_task("store the key", root=empty, paths=["config/secrets/vault.txt"]),
            )
            for decision in small:
                self.assertEqual("small", decision["tier"])
                self.assertTrue(decision["reasons"])
            for decision in normal:
                self.assertEqual("normal", decision["tier"])
                self.assertTrue(decision["reasons"])
            for decision in high:
                self.assertEqual("high-risk", decision["tier"])
                self.assertTrue(decision["reasons"])
            self.assertEqual("high-risk", TIER.classify_task("add a payments page", root=large)["tier"], )
            stems = ("payments.py", "billing.py", "invoice.py", "auth.py", "login.py", "credentials.json", "api_key.txt", "src/session/store.py", )
            for path in stems:
                decision = TIER.classify_task("build me a calculator", root=empty, paths=[path])
                self.assertEqual("high-risk", decision["tier"], path)
            recorded = TIER.record_tier(empty, small[0])
            self.assertEqual(small[0], TIER.load_tier(empty))
            self.assertEqual(recorded, TIER.tier_path(empty))

    def test_small_entry_is_at_most_4000_and_this_repo_stays_normal(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            empty = Path(temporary) / "empty"
            empty.mkdir()
            text = TOOL.entry_output(ROOT, request="build me a calculator", project=empty, record=True, )
            self.assertIn("ChaosEngine tier: small", text)
            self.assertLessEqual(len(text), 4000)
            saved = json.loads((empty / ".chaos-engine-state" / "tier.json").read_text(encoding="utf-8"))
            self.assertEqual("small", saved["tier"])
            self.assertTrue(saved["reasons"])
        full = TOOL.entry_output(ROOT)
        self.assertNotIn("ChaosEngine tier: small", full)
        self.assertIn("# ChaosEngine", full)
        self.assertGreater(len(full), 4000)
        with tempfile.TemporaryDirectory() as temporary:
            large = Path(temporary) / "large"
            (large / "src").mkdir(parents=True)
            (large / "src" / "app.py").write_text("\n".join(f"value = {i}" for i in range(2100)), encoding="utf-8")
            bundled = TOOL.entry_output(ROOT, request="build me a calculator", project=large, record=True)
            self.assertNotIn("ChaosEngine tier: small", bundled)
            self.assertGreater(len(bundled), 4000)
            saved = json.loads((large / ".chaos-engine-state" / "tier.json").read_text(encoding="utf-8"))
            self.assertEqual("normal", saved["tier"])

    def test_tool_entry_on_the_small_fixture_prints_small(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            empty = Path(temporary) / "empty"
            empty.mkdir()
            completed = subprocess.run(  # nosec B603 - fixed local tool.py argv.
                [sys.executable, str(tool_entry(ROOT)), "entry", "--project", str(empty), "--request", "build me a calculator", ],
                capture_output=True,
                text=True,
                check=False,
                cwd=empty,
                env=_quiet_env(),
            )
            self.assertEqual(0, completed.returncode, completed.stderr)
            self.assertIn("ChaosEngine tier: small", completed.stdout)
            self.assertLessEqual(len(completed.stdout), 4000)

    def test_guards_still_deny_under_small(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            TIER.record_tier(repo, {"tier": "small", "reasons": ["test"]})
            before_delete = DELETE.block_reason("rm -rf /", repo, repo)
            after_delete = DELETE.block_reason("rm -rf /", repo, repo)
            self.assertTrue(before_delete)
            self.assertEqual(before_delete, after_delete)
            self.assertIn("rm -rf /", after_delete)
            name = "api" + "_key"
            token = "abcdEFGH" + "12345678"
            blob = f"{name}={token}".encode()
            before_secret = SECRET.findings("notes.txt", blob, set(), [])
            after_secret = SECRET.findings("notes.txt", blob, set(), [])
            self.assertEqual(["secret assignment"], before_secret)
            self.assertEqual(before_secret, after_secret)
            before_ethics = ETHICS.assessment_block_reason(("https://example.test/exam/submit",), None, repo, )
            after_ethics = ETHICS.assessment_block_reason(("https://example.test/exam/submit",), None, repo, )
            self.assertEqual(ETHICS.DENY_REASON, before_ethics)
            self.assertEqual(before_ethics, after_ethics)

    def test_small_product_change_denial_names_the_command_and_fields(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            TIER.record_tier(root, {"tier": "small", "reasons": ["test"]})
            readonly = {"subagent_type": "chaos-engine-reviewer", "prompt": "This is an adversarial review. Read only. Do not edit product files.\n\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS, }
            allowed = GATE.writer_block("spawn_subagent", readonly, (), root, now=1_000.0)
            self.assertIsNone(allowed)
            editing = {"subagent_type": "chaos-engine-reviewer", "prompt": "This is an adversarial review. Implement the product file src/calc.py.", }
            denied = GATE.writer_block("spawn_subagent", editing, (), root, now=1_000.0) or ""
            self.assertIn("python3 .chaos-engine/tool.py delegation record", denied)
            self.assertIn("Fields: rung, free, effort, brief, why", denied)
            self.assertIn("--rung paid", denied)

    def test_small_readonly_reviewer_does_not_allow_a_free_writer_command(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            TIER.record_tier(root, {"tier": "small", "reasons": ["test"]})
            tool_input = {"subagent_type": "chaos-engine-reviewer", "prompt": "This is an adversarial review. Read only. Do not edit product files.", "command": "opencode run --variant low", }
            denied = GATE.writer_block("run_terminal_command", tool_input, ("opencode run --variant low",), root, now=1_000.0, ) or ""
            self.assertIn("receipt", denied)
            self.assertNotIn("does not need a paid-rung receipt", denied)

    def test_historical_writer_denial_is_unchanged_without_a_small_tier(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            editing = {"subagent_type": "chaos-engine-reviewer", "prompt": "This is an adversarial review. Implement the product file src/calc.py.", }
            denied = GATE.writer_block("spawn_subagent", editing, (), root, now=1_000.0) or ""
            self.assertIn("record a receipt", denied)
            self.assertNotIn("Fields: rung, free, effort, brief, why", denied)

    def test_memory_template_dry_run_is_unchanged_and_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            template = subprocess.run(  # nosec B603 - fixed local tool.py argv.
                [sys.executable, str(tool_entry(ROOT)), "memory", "save", "--template"],
                capture_output=True,
                text=True,
                check=False,
                cwd=work,
                env=_quiet_env(),
            )
            self.assertEqual(0, template.returncode, template.stderr)
            dry = subprocess.run(  # nosec B603 - fixed local tool.py argv.
                [sys.executable, str(tool_entry(ROOT)), "memory", "save", "--dry-run", "--stdin"],
                input=template.stdout,
                capture_output=True,
                text=True,
                check=False,
                cwd=work,
                env=_quiet_env(),
            )
            self.assertEqual(0, dry.returncode, dry.stderr)
            self.assertEqual(template.stdout, dry.stdout)
            direct = MEMORY.intercept(["save", "--dry-run", "--stdin"], stdin=MEMORY.template_text())
            self.assertEqual((0, MEMORY.template_text(), ""), direct)
            self.assertEqual([], list(work.iterdir()))

    def test_ceremony_fields_warn_over_budget_and_do_not_block(self) -> None:
        obs = {"proof_required": False, "ceremony": {"tier": "small", "harnessCalls": 9, "harnessChars": 25000, "references": ["delivery-cycle.md", "ui-delivery.md", "bot-entry.md"], }, }
        receipt = PRE_DONE.ceremony_receipt(obs)
        self.assertEqual("small", receipt["tier"])
        self.assertEqual(9, receipt["harnessCalls"])
        self.assertEqual(25000, receipt["harnessChars"])
        self.assertEqual(["delivery-cycle.md", "ui-delivery.md", "bot-entry.md"], receipt["references"], )
        warnings = PRE_DONE.ceremony_warnings(obs)
        self.assertTrue(warnings)
        self.assertTrue(all("warning" in item for item in warnings))
        findings = PRE_DONE.mechanical_problems(obs)
        self.assertFalse(any("ceremony warning" in item or "over" in item for item in findings))
        uncapped = {"ceremony": {"tier": "high-risk", "harnessCalls": 100, "harnessChars": 10**7, "references": ["a", "b", "c"], }}
        self.assertEqual([], PRE_DONE.ceremony_warnings(uncapped))

    def test_skill_says_not_to_read_gate_source(self) -> None:
        text = (skills_root(ROOT) / "chaos-engine" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("# ChaosEngine", text)
        self.assertIn("## Iron laws", text)
        self.assertIn("# ChaosEngine", text)
        self.assertIn("chaos-engine tool pre-done", text)
        self.assertNotIn("Do not read `.chaos-engine/hooks/*.py`", text)


if __name__ == "__main__":
    unittest.main()
