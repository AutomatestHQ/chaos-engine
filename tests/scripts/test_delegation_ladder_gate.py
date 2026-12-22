"""The delegation ladder is one router section, enforced on every hook host."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if HARNESS.is_dir() and str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import execution_workflows_corpus, hooks_root, references_root, skills_root  # noqa: E402
from tests.support.io_helpers import _TD, _mk, _rt, _wt  # noqa: E402


def _layout_file(relative: str) -> Path:
    top, _, rest = relative.partition("/")
    if top == "references":
        return references_root(ROOT) / rest
    if top == "skills":
        return skills_root(ROOT) / rest
    return ROOT / relative

def _module_text(path: Path) -> str:
    parts = path.parent / f"{path.stem}_parts"
    chunks = [_rt(path)]
    if parts.is_dir():
        chunks.extend(_rt(item) for item in sorted(parts.glob("*.py")))
    return "".join(chunks)


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    import sys
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


GATE = load("ce_delegation_gate_test", hooks_root(ROOT) / "delegation_gate.py")
KERNEL = load("ce_kernel_delegation_test", hooks_root(ROOT) / "kernel.py")

BRIEF = "\n".join(
    [
        "goal: fix the parser",
        "file scope: rules/operation_boundary.py",
        "behavior to preserve: true force pushes stay refused",
        "acceptance checks: the new tests fail before the fix",
        "test command: python3 -m pytest -q tests/scripts/test_delete_guard_parser_and_marker_251.py",
        "stop conditions: stop if another production file is required",
    ]
)


def _seed_skill(root: Path) -> None:
    d = root / "skills" / "chaos-engine"
    d.mkdir(parents=True)
    _wt(d / "SKILL.md", "x")

class DelegationReceiptTest(unittest.TestCase):
    def _receipt(self, root: Path, **overrides: object) -> dict:
        payload = {
            "rung": "free",
            "effort": "high",
            "free": "selected",
            "why": "smartest reachable free model",
            "mechanical": False,
            "escalated": False,
            "prior": "",
            "tier": "cheapest",
            "brief_ok": True,
            "brief": "",
            "root": root.resolve().as_posix(),
            "recorded_at": 1_000.0,
        }
        payload.update(overrides)
        path = GATE.receipt_path(root)
        _mk(path.parent)
        _wt(path, json.dumps(payload))
        return payload

    def test_host_writer_is_refused_without_a_paid_receipt(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            reason = GATE.writer_block("spawn_subagent", {"subagent_type": "chaos-engine-implementer", "prompt": "implement the fix\n\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}, (), root, now=1_000.0)
            self.assertIn("record a receipt", reason or "")
            self._receipt(root, rung="paid", free="too-complex", effort="low")
            self.assertIsNone(GATE.writer_block("spawn_subagent", {"subagent_type": "chaos-engine-implementer", "prompt": "implement the fix\n\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}, (), root, now=1_000.0))

    def _brief(self, root: Path, text: str = BRIEF) -> str:
        path = root / "brief.md"
        _wt(path, text)
        return path.resolve().as_posix()

    def test_free_opencode_requires_high_effort_and_a_free_receipt(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            brief = self._brief(root)
            self._receipt(root, brief=brief)
            blocked = GATE.writer_block("run_terminal_command", {}, (f"opencode run --variant medium --model example {brief}",), root, now=1_000.0)
            self.assertIn("--variant high", blocked or "")
            self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (f"opencode run --variant high --model example {brief}",), root, now=1_100.0))

    def test_free_opencode_accepts_repo_relative_brief_path(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            brief_dir = root / ".chaos-engine-state" / "session-scratch"
            brief_dir.mkdir(parents=True)
            brief_path = brief_dir / "brief-1.md"
            _wt(brief_path, BRIEF)
            result = GATE.main(["record", "--root", str(root), "--rung", "free", "--free", "selected", "--effort", "high", "--brief", str(brief_path), "--why", "test", ])
            self.assertEqual(result, 0)
            rel = ".chaos-engine-state/session-scratch/brief-1.md"
            for cmd in (
                f"opencode run --variant high --model example {rel}",
                f'opencode run --variant high --model example "Read {rel} and apply fix"',
                f'opencode run --variant high --model example "{rel}"',
                f"opencode run --variant high --model example ./{rel}",
                f"opencode run --variant high --model example {(root / rel).resolve().as_posix()}",
            ):
                self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (cmd,), root, now=1_200.0))
            denial = GATE.writer_block("run_terminal_command", {}, ("opencode run --variant high --model example .chaos-engine-state/session-scratch/other-brief.md",), root, now=1_300.0)
            self.assertIsNotNone(denial)

    def test_unlabeled_host_spawns_need_a_paid_receipt(self) -> None:
        prompts = (
            ("Task", {"subagent_type": "general-purpose", "prompt": "Fix hooks/guard.py and add the regression test."}),
            ("spawn_subagent", {"prompt": "Edit hooks/delegation_gate.py so unlabeled spawns are refused."}),
            ("Task", {"prompt": "Implement the parser fix. Do not edit unrelated files."}),
            ("Agent", {"agent_type": "coder", "prompt": "change the gate"}),
        )
        with _TD() as temporary:
            root = Path(temporary)
            for tool, payload in prompts:
                with self.subTest(tool=tool, prompt=payload.get("prompt")):
                    reason = GATE.writer_block(tool, payload, (), root, now=1_000.0)
                    self.assertIn("record a receipt", reason or "")

    def test_read_only_spawn_is_not_a_writer(self) -> None:
        prompts = ("Read the file. Do not edit.", "Read hooks/delegation_gate.py and report whether classify returns host-writer.", "Do not change any files. Only read and report.")
        with _TD() as temporary:
            root = Path(temporary)
            for prompt in prompts:
                with self.subTest(prompt=prompt):
                    self.assertIsNone(GATE.writer_block("spawn_subagent", {"prompt": prompt + "\n\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}, (), root, now=1_000.0))

    def test_a_disclaimer_does_not_hide_the_edit(self) -> None:
        prompts = (
            "Modify hooks/delegation_gate.py. Do not edit unrelated files.",
            "Refactor the parser. Do not edit unrelated files.",
            "Create the missing regression test. Do not edit unrelated files.",
            "Implement the parser fix. Do not edit unrelated files.",
        )
        with _TD() as temporary:
            root = Path(temporary)
            for prompt in prompts:
                with self.subTest(prompt=prompt):
                    reason = GATE.writer_block("Task", {"prompt": prompt}, (), root, now=1_000.0)
                    self.assertIn("record a receipt", reason or "")

    def test_reviewer_title_and_noun_are_review(self) -> None:
        read_only = "This is an adversarial review. Read only. Do not edit."
        described = {"subagent_type": "chaos-engine-reviewer", "description": "Review Claude hook deny fix", "prompt": read_only, }
        named = {"subagent_type": "chaos-engine-reviewer", "description": "Adversarial review of PR 290", "prompt": read_only + " Judge the impact edit.", }
        with _TD() as temporary:
            root = Path(temporary)
            for payload in (described, named):
                with self.subTest(prompt=payload["prompt"]):
                    self.assertEqual("review", GATE.classify("spawn_subagent", payload, ()))
                    reason = GATE.writer_block("spawn_subagent", payload, (), root, now=1_000.0)
                    self.assertNotIn("record a receipt", reason or "")

    def test_a_second_imperative_stays_a_writer(self) -> None:
        payload = {"subagent_type": "chaos-engine-reviewer", "description": "Adversarial review of PR 290", "prompt": "This is an adversarial review. Read only. Do not edit. edit the gate", }
        self.assertEqual("host-writer", GATE.classify("spawn_subagent", payload, ()))
        instructed = {"subagent_type": "chaos-engine-reviewer", "prompt": "This is an adversarial review. Implement the parser fix. Do not edit unrelated files.", }
        self.assertEqual("host-writer", GATE.classify("spawn_subagent", instructed, ()))

    def test_an_adverb_or_bare_object_is_still_an_instruction(self) -> None:
        payloads = (
            {"subagent_type": "chaos-engine-reviewer", "prompt": "This is an adversarial review. Carefully edit something.", },
            {"subagent_type": "chaos-engine-reviewer", "prompt": "This is an adversarial review. Read only, edit files", },
            {"subagent_type": "chaos-engine-reviewer", "description": "Fix the hook", "prompt": "This is an adversarial review. Read only. Do not edit.", },
        )
        expected = ("host-writer", "host-writer", "review")
        for payload, kind in zip(payloads, expected):
            with self.subTest(prompt=payload["prompt"], description=payload.get("description")):
                self.assertEqual(kind, GATE.classify("spawn_subagent", payload, ()))

    def test_a_bare_imperative_under_a_review_title_stays_a_writer(self) -> None:
        prompts = (
            "Fix.",
            "help me edit.",
            "I want you to edit.",
            "help me edit, the file",
            "This is an adversarial review. help me edit.",
            "This is an adversarial review. I want you to edit.",
            "This is an adversarial review. help me edit, the file",
        )
        for prompt in prompts:
            payload = {"subagent_type": "chaos-engine-reviewer", "description": "Adversarial review", "prompt": prompt, }
            with self.subTest(prompt=prompt):
                self.assertEqual("host-writer", GATE.classify("spawn_subagent", payload, ()))
        noun = {"subagent_type": "chaos-engine-reviewer", "description": "Adversarial review", "prompt": "This is an adversarial review. Read only. Do not edit. Judge the impact edit.", }
        self.assertEqual("review", GATE.classify("spawn_subagent", noun, ()))

    def test_an_edit_verb_without_review_markers_stays_a_writer(self) -> None:
        payload = {"subagent_type": "general-purpose", "prompt": "Apply the impact edit."}
        self.assertEqual("host-writer", GATE.classify("spawn_subagent", payload, ()))
        plain = {"prompt": "Implement the parser fix. Do not edit unrelated files."}
        self.assertEqual("host-writer", GATE.classify("Task", plain, ()))

    def test_the_last_variant_is_the_effort_that_counts(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            brief = self._brief(root)
            self._receipt(root, brief=brief)
            slipped = GATE.writer_block("run_terminal_command", {}, (f"opencode run --variant high --variant low {brief}",), root, now=1_000.0)
            self.assertIn("--variant high", slipped or "")

    def test_mechanical_free_writer_allows_low_effort(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            brief = self._brief(root, BRIEF + "\nmechanical: true\n")
            payload = self._receipt(root, brief=brief, mechanical=True, effort="low")
            self.assertIsNone(GATE.validate(payload))
            self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (f"opencode run --variant low {brief}",), root, now=1_000.0))

    def test_opencode_run_help_is_not_free_writer(self) -> None:
        self.assertIsNone(GATE.classify("run_terminal_command", {}, ("opencode run --help",)))
        self.assertIsNone(GATE.classify("run_terminal_command", {}, ("opencode run -h",)))
        self.assertIsNone(GATE.classify("Bash", {"command": "opencode run --help 2>&1 | head -n 20"}, ()))
        self.assertEqual("free-writer", GATE.classify("run_terminal_command", {}, ('opencode run --help "edit foo.py"',)))
        self.assertEqual("free-writer", GATE.classify("run_terminal_command", {}, ("opencode run --help && opencode run --variant high brief.md",)), )

    def test_substitution_before_opencode_help_is_a_free_writer(self) -> None:
        for command in ('X=$(opencode run -m foo "edit") opencode run --help', '$(opencode run --model free "edit file") opencode run --help'):
            with self.subTest(command=command):
                self.assertEqual("free-writer", GATE.classify("run_terminal_command", {}, (command,)))
        self.assertIsNone(GATE.classify("run_terminal_command", {}, ("FOO=1 opencode run --help",)))

    def test_paid_receipt_with_valid_brief_allows_subagent_direct_edit(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            brief = self._brief(root)
            self._receipt(root, rung="paid", free="too-complex", effort="low", brief=brief, brief_ok=True)
            denied_main = GATE.writer_block("edit_file", {"path": "hooks/guard.py"}, (), root, now=1_000.0)
            self.assertIsNone(denied_main)
            self.assertIsNone(GATE.writer_block("edit_file", {"path": "hooks/guard.py"}, (), root, now=1_000.0, is_subagent=True))
            self._receipt(root, rung="free", free="selected", effort="high", brief=brief, brief_ok=True)
            denied = GATE.writer_block("edit_file", {"path": "hooks/guard.py"}, (), root, now=1_000.0)
            self.assertIn("rung=direct", denied or "")

    def test_dispatch_carries_the_receipt_brief(self) -> None:
        dispatch = load("ce_dispatch_brief_test", skills_root(ROOT) / "local-agency" / "scripts" / "dispatch.py")
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            brief = self._brief(root)
            missing = SimpleNamespace(project=str(root), prompt="apply the change", workdir=None)
            refused = dispatch._free_writer_block(missing, "opencode run --variant high")
            self.assertIn("record a receipt", refused or "")
            self._receipt(root, brief=brief, recorded_at=time.time())
            argv = SimpleNamespace(project=str(root), prompt="apply the change", workdir=None)
            self.assertIsNone(dispatch._free_writer_block(argv, "opencode run --variant high"))
            self.assertIn(brief, argv.prompt)
            chat = SimpleNamespace(project=str(root), prompt="apply the change", workdir=None)
            self.assertIsNone(dispatch._free_writer_block(chat, "dispatch.py argv"))
            self.assertIn(brief, chat.prompt)

    def test_direct_edit_needs_rung_direct(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            GATE.set_execution_mode(root, "orchestrated")
            reason = GATE.writer_block("Write", {"path": "rules/operation_boundary.py"}, (), root, now=1_000.0)
            self.assertIn("rung=direct", reason or "")
            for tool in ("write_to_file", "replace_file_content", "multi_replace_file_content", "create_file", "replace_string_in_file"):
                with self.subTest(tool=tool):
                    missed = GATE.writer_block(tool, {"path": "rules/operation_boundary.py"}, (), root, now=1_000.0)
                    self.assertIn("rung=direct", missed or "")
            self._receipt(root, rung="direct", free="not-applicable", effort="low", brief_ok=True)
            self.assertIsNone(GATE.writer_block("Edit", {"path": "rules/operation_boundary.py"}, (), root, now=1_000.0))

    def test_outside_repo_edit_needs_no_direct_receipt(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            GATE.set_execution_mode(root, "orchestrated")
            scratch = Path("/tmp/ce-scratch-496")
            scratch.mkdir(exist_ok=True)
            reason = GATE.writer_block("Write", {"file_path": str(scratch / "note.md"), "content": "hi"}, (), root, now=1_000.0)
            self.assertIsNone(reason)
            inside_reason = GATE.writer_block("Write", {"path": "app.py"}, (), root, now=1_000.0)
            self.assertIn("rung=direct", inside_reason or "")

    def test_paid_receipt_accepts_owner_approved_free_value(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            brief_path = self._brief(root)
            result = GATE.main(["record", "--root", str(root), "--rung", "paid", "--free", "owner-approved", "--effort", "low", "--brief", brief_path, "--why", "owner approved paid reviewer"])
            self.assertEqual(result, 0)

    def test_orchestrator_may_write_a_brief_without_rung_direct(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            state = root / ".chaos-engine-state"
            state.mkdir()
            GATE.set_execution_mode(root, "orchestrated")
            master = state / "mega-brief.md"
            _wt(master, BRIEF)
            allowed = ({"file_path": ".ce-brief.md"}, {"path": str(master)}, {"target_file": ".chaos-engine-state/mega-brief.md"})
            for tool_input in allowed:
                with self.subTest(receipt="none", tool_input=tool_input):
                    self.assertIsNone(GATE.writer_block("search_replace", tool_input, (), root, now=1_000.0))
            denied = GATE.writer_block("search_replace", {"file_path": "hooks/guard.py"}, (), root, now=1_000.0)
            self.assertIn("rung=direct", denied or "")
            brief = self._brief(root)
            self._receipt(root, brief=brief)
            self.assertIsNone(GATE.writer_block("search_replace", {"file_path": brief}, (), root, now=1_000.0))
            self.assertIsNone(GATE.writer_block("Write", {"file_path": ".ce-brief.md"}, (), root, now=1_000.0))
            product = GATE.writer_block("search_replace", {"file_path": "rules/operation_boundary.py"}, (), root, now=1_000.0)
            self.assertIn("rung=direct", product or "")
            mixed = GATE.writer_block("search_replace", {"file_path": ".ce-brief.md", "path": "hooks/guard.py"}, (), root, now=1_000.0)
            self.assertIn("rung=direct", mixed or "")
            unnamed = GATE.writer_block("search_replace", {}, (), root, now=1_000.0)
            self.assertIn("rung=direct", unnamed or "")
            escaped = GATE.writer_block("search_replace", {"file_path": ".chaos-engine-state/../docs/api-brief.md"}, (), root, now=1_000.0)
            self.assertIn("rung=direct", escaped or "")

    def test_free_receipt_is_bound_to_its_brief_and_variant(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            brief = self._brief(root)
            self._receipt(root, brief=brief)
            unrelated = GATE.writer_block("run_terminal_command", {}, ("opencode run --variant high --prompt other",), root, now=1_000.0)
            self.assertIn("brief file", unrelated or "")
            low = GATE.writer_block("run_terminal_command", {}, (f"dispatch.py argv --variant low {brief}",), root, now=1_000.0)
            self.assertIn("--variant high", low or "")
            self._receipt(root, brief=brief, mechanical=True, effort="medium")
            medium = GATE.writer_block("run_terminal_command", {}, (f"opencode run --variant medium {brief}",), root, now=1_000.0)
            self.assertIn("mechanical", medium or "")

    def test_reviewer_spawn_is_not_a_writer(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            self.assertIsNone(GATE.writer_block("spawn_subagent", {"subagent_type": "chaos-engine-reviewer", "prompt": "adversarial review\n\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}, (), root, now=1_000.0))

    def test_paid_effort_starts_low_until_escalated(self) -> None:
        payload = {"rung": "paid", "effort": "high", "free": "too-complex", "why": "the free writer failed the acceptance checks", "mechanical": False, "escalated": False, "prior": "", "tier": "cheapest", "brief_ok": True, }
        self.assertIn("starts at low", GATE.validate(payload) or "")
        payload["escalated"] = True
        payload["prior"] = "low effort missed the acceptance check"
        self.assertIsNone(GATE.validate(payload))

    def test_brief_markers_are_required(self) -> None:
        self.assertTrue(GATE.brief_ok(BRIEF))
        self.assertFalse(GATE.brief_ok("implement the issue"))


class AllHostsShareTheGateTest(unittest.TestCase):
    def test_every_hook_host_registers_pretooluse(self) -> None:
        expected = {"codex", "claude", "gemini", "grok", "copilot", "cursor", "opencode", "antigravity"}
        self.assertEqual(expected, set(KERNEL.HOST_CAPABILITIES))
        for name, capability in KERNEL.HOST_CAPABILITIES.items():
            with self.subTest(host=name):
                self.assertIn("PreToolUse", capability.supported_events)

    def test_shared_guard_and_matchers_cover_writer_tools(self) -> None:
        guard = _module_text(hooks_root(ROOT) / "guard.py")
        self.assertIn("def _delegation_block", guard)
        self.assertIn("delegation_gate", guard)
        self.assertIn('is_subagent=bool(event.get("agent_id") or event.get("agentId"))', guard)
        matchers = json.loads(_rt(hooks_root(ROOT) / "matchers.json"))
        preventive = " ".join(matchers["preventive"])
        for tool in ("spawn_subagent", "spawn_agent", "Task", "run_terminal_command", "Bash", "search_replace"):
            with self.subTest(tool=tool):
                self.assertIn(tool, preventive)

    def test_hookless_clients_receive_the_same_ladder(self) -> None:
        entry = _rt(references_root(ROOT) / "bot-entry.md")
        self.assertIn("Grok Bot", entry)
        self.assertIn("OpenBot", entry)
        self.assertIn("delegation ladder", entry.casefold())
        lifecycle = _rt(hooks_root(ROOT) / "lifecycle.py")
        self.assertIn("Delegation ladder:", lifecycle)
        dispatch = _rt(skills_root(ROOT) / "local-agency" / "scripts" / "dispatch.py")
        self.assertIn("_free_writer_block", dispatch)

    def test_ladder_prose_has_one_source(self) -> None:
        skill = _rt(skills_root(ROOT) / "chaos-engine" / "SKILL.md")
        self.assertEqual(1, skill.count("### Delegation ladder"))
        self.assertIn("highest available reasoning effort", skill)
        for relative in ("references/execution-workflows.md", "references/roles.md", "skills/local-agency/SKILL.md", "skills/local-runtimes/SKILL.md", "docs/guides/local-agency.md"):
            if relative == "references/execution-workflows.md":
                body = execution_workflows_corpus(ROOT)
            else:
                body = _rt(_layout_file(relative))
            with self.subTest(path=relative):
                self.assertNotIn("highest available reasoning effort", body)
                self.assertIn("delegation ladder", body.casefold())

    def test_runtime_failure_prose_follows_the_ladder(self) -> None:
        paths = ("skills/local-runtimes/references/freetoken.md", "skills/local-runtimes/references/omniroute.md", "skills/local-runtimes/references/local-openai-compat.md", "skills/local-agency/scripts/dispatch.py")
        for relative in paths:
            body = _rt(_layout_file(relative))
            with self.subTest(path=relative):
                self.assertNotIn("native implementer", body)
                self.assertNotIn("session agents", body)
                self.assertIn("delegation ladder", body.casefold())

    def test_a_quoted_mention_is_not_a_free_writer(self) -> None:
        mentioned = "python3 -c 'print(\"opencode run\")'"
        self.assertIsNone(GATE.classify("run_terminal_command", {}, (mentioned,)))
        self.assertEqual("free-writer", GATE.classify("run_terminal_command", {}, ("opencode run --variant high",)))

    def _review(self, root: Path, prompt: str) -> str | None:
        return GATE.writer_block("spawn_subagent", {"subagent_type": "chaos-engine-reviewer", "prompt": prompt + "\n\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}, (), root, now=1_000.0)

    def test_a_third_adversarial_review_of_one_subject_is_refused(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            prompt = "Read-only adversarial review. Do not edit. review-subject: ChaosEngine/one"
            self.assertIsNone(self._review(root, prompt))
            self.assertIsNone(self._review(root, prompt))
            denied = self._review(root, prompt)
            self.assertIn("ChaosEngine/one", denied or "")
            self.assertIn("two adversarial reviews", denied or "")
            self.assertIn("Close the class", denied or "")
            other = "Read-only adversarial review. Do not edit. review-subject: ChaosEngine/two"
            self.assertIsNone(self._review(root, other))

    def test_an_unscoped_review_chain_stops_at_two(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            prompt = "Read-only adversarial review. Do not edit."
            self.assertIsNone(self._review(root, prompt))
            self.assertIsNone(self._review(root, prompt))
            denied = self._review(root, prompt)
            self.assertIn("unscoped", denied or "")
            self.assertIn("review-subject", denied or "")

    def test_a_worktree_path_in_the_prompt_is_its_own_subject(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-b", "ChaosEngine/sample"], cwd=repo, check=True, capture_output=True)
            prompt = f"Read-only adversarial review. Do not edit. Look at {repo}"
            self.assertIsNone(self._review(root, prompt))
            self.assertIsNone(self._review(root, prompt))
            denied = self._review(root, prompt)
            self.assertIn("ChaosEngine/sample", denied or "")

    def test_downstream_pretooluse_denial_does_not_consume_review_round(self) -> None:
        guard = load("ce_guard_review_chain_test", hooks_root(ROOT) / "guard.py")
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            prompt = "Read-only adversarial review. Do not edit. review-subject: ChaosEngine/downstream\n\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS
            tool_input = {"subagent_type": "chaos-engine-reviewer", "prompt": prompt}
            self.assertIsNone(GATE.writer_block("spawn_subagent", tool_input, (), root, now=1_000.0, commit_review=False))
            rounds_file = root / GATE.REVIEW_ROUNDS_NAME
            self.assertFalse(rounds_file.exists())

            event = {"hook_event_name": "PreToolUse", "session_id": "s2-review", "cwd": str(root), "tool_name": "spawn_subagent", "tool_input": tool_input, }
            with mock.patch.object(guard, "_kernel_block", return_value=(2, None)):
                rc = guard._run_event(event, "claude")
                self.assertEqual(2, rc)
            self.assertFalse(rounds_file.exists())

            with (
                mock.patch.object(guard, "_kernel_block", return_value=(None, None)),
                mock.patch.object(guard, "_command_guard_state", return_value=(False, False, "")),
                mock.patch.object(guard, "_open_pr_pretool", return_value=("", None)),
            ):
                rc_ok = guard._run_event(event, "claude")
                self.assertEqual(0, rc_ok)
            saved = json.loads(_rt(rounds_file))
            self.assertEqual(1, saved["subjects"]["ChaosEngine/downstream"])

    def test_owner_session_lift_via_receipt_and_env(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            prompt = "Read-only adversarial review. Do not edit. review-subject: ChaosEngine/lifted"

            # Smaller/invalid review_cap is rejected and never lowers default cap below 2.
            bad_rc = GATE.main(["record", "--rung", "direct", "--effort", "low", "--free", "not-applicable", "--why", "invalid cap", "--review-cap", "1", "--root", str(root), ])
            self.assertEqual(2, bad_rc)

            ok_rc = GATE.main(["record", "--rung", "direct", "--effort", "low", "--free", "not-applicable", "--why", "owner lifted review cap", "--review-cap", "4", "--root", str(root), ])
            self.assertEqual(0, ok_rc)
            for _ in range(4):
                self.assertIsNone(self._review(root, prompt))
            denied = self._review(root, prompt)
            self.assertIn("4 adversarial reviews", denied or "")

            prompt_env = "Read-only adversarial review. Do not edit. review-subject: ChaosEngine/env-lifted"
            GATE.receipt_path(root).unlink()
            with mock.patch.dict(os.environ, {GATE.REVIEW_CAP_LIFT_ENV: "3"}):
                for _ in range(3):
                    self.assertIsNone(self._review(root, prompt_env))
                denied_env = self._review(root, prompt_env)
                self.assertIn("3 adversarial reviews", denied_env or "")

    def test_the_review_chain_is_in_the_router_and_the_cycle(self) -> None:
        skill = _rt(skills_root(ROOT) / "chaos-engine" / "SKILL.md")
        cycle = _rt(references_root(ROOT) / "delivery-cycle.md")
        delegation = execution_workflows_corpus(ROOT)
        self.assertIn("The gate refuses another.", skill)
        self.assertIn("A second failed review ends the chain", skill)
        self.assertIn("PDCA cap is 3, not a quota", skill)
        self.assertIn("The gate refuses a third.", cycle)
        self.assertIn("MAX = MIN", cycle)
        self.assertIn("at most 3", cycle)
        self.assertNotIn("both reviews repeat", delegation)
        self.assertIn("does not repeat both reviews", delegation)

    def test_review_subject_drops_trailing_punctuation(self) -> None:
        root = Path("/tmp")
        for prompt in ("`review-subject: ChaosEngine/foo`", "review-subject: ChaosEngine/foo.", "review-subject: ChaosEngine/foo,", "review-subject: ChaosEngine/foo)"):
            with self.subTest(prompt=prompt):
                self.assertEqual("ChaosEngine/foo", GATE.review_subject({"prompt": prompt}, root))

    def test_windows_cwd_and_drive_path_are_review_subjects(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            real_is_dir = Path.is_dir
            real_exists = Path.exists

            def is_dir(self: Path) -> bool:
                text = os.fspath(self)
                if len(text) >= 2 and text[0].isalpha() and text[1] == ":":
                    return True
                return real_is_dir(self)

            def exists(self: Path) -> bool:
                text = os.fspath(self)
                if len(text) >= 2 and text[0].isalpha() and text[1] == ":":
                    return self.name == ".git"
                return real_exists(self)

            with (mock.patch.object(Path, "is_dir", is_dir), mock.patch.object(Path, "exists", exists), mock.patch.object(GATE, "_git_branch", return_value="ChaosEngine/winwt")):
                self.assertEqual("ChaosEngine/winwt", GATE.review_subject({"cwd": "C:/repo"}, root))
                self.assertEqual("ChaosEngine/winwt", GATE.review_subject({"directory": "C:\\repo"}, root))
                self.assertEqual("ChaosEngine/winwt", GATE.review_subject({"prompt": "Read-only adversarial review. Do not edit. Look at C:/repo/wt"}, root), )
                self.assertEqual("ChaosEngine/winwt", GATE.review_subject({"prompt": "Read-only adversarial review. Do not edit. Look at C:\\repo\\wt"}, root), )


class RepairReceiptPathScopeTest(unittest.TestCase):
    def _direct_receipt_with_files(self, root: Path, files: list[str], why: str = "repair after free-writer failure") -> dict:
        payload = {
            "rung": "direct",
            "effort": "low",
            "free": "not-applicable",
            "why": why,
            "mechanical": False,
            "escalated": False,
            "prior": "",
            "tier": "cheapest",
            "brief_ok": True,
            "brief": "",
            "files": files,
            "root": root.resolve().as_posix(),
            "recorded_at": 1_000.0,
        }
        path = GATE.receipt_path(root)
        _mk(path.parent)
        _wt(path, json.dumps(payload))
        return payload

    def test_repair_receipt_allows_edit_when_path_in_files_list(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            self._direct_receipt_with_files(root, ["rules/operation_boundary.py"])
            self.assertIsNone(GATE.writer_block("Edit", {"path": "rules/operation_boundary.py"}, (), root, now=1_000.0))

    def test_repair_receipt_denies_edit_when_path_not_in_files_list(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            self._direct_receipt_with_files(root, ["rules/operation_boundary.py"])
            denied = GATE.writer_block("Edit", {"path": "hooks/guard.py"}, (), root, now=1_000.0)
            self.assertIsNotNone(denied)
            self.assertIn("rung=direct", denied or "")

    def test_repair_receipt_allows_any_path_when_files_is_empty(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            self._direct_receipt_with_files(root, [])
            self.assertIsNone(GATE.writer_block("Edit", {"path": "hooks/guard.py"}, (), root, now=1_000.0))

    def test_repair_receipt_allows_multiple_paths_in_files_list(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            self._direct_receipt_with_files(root, ["rules/operation_boundary.py", "hooks/guard.py"])
            self.assertIsNone(GATE.writer_block("Edit", {"path": "rules/operation_boundary.py"}, (), root, now=1_000.0))
            self.assertIsNone(GATE.writer_block("Edit", {"path": "hooks/guard.py"}, (), root, now=1_000.0))
            denied = GATE.writer_block("Edit", {"path": "app.py"}, (), root, now=1_000.0)
            self.assertIsNotNone(denied)

    def test_repair_receipt_denies_when_missing(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            GATE.set_execution_mode(root, "orchestrated")
            denied = GATE.writer_block("Edit", {"path": "rules/operation_boundary.py"}, (), root, now=1_000.0)
            self.assertIsNotNone(denied)
            self.assertIn("rung=direct", denied or "")

    def test_repair_receipt_with_invalid_validate_still_denies(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            payload = {"rung": "direct", "effort": "low", "free": "not-applicable", "why": "", "files": ["rules/operation_boundary.py"], "root": root.resolve().as_posix(), "recorded_at": 1_000.0, }
            path = GATE.receipt_path(root)
            _mk(path.parent)
            _wt(path, json.dumps(payload))
            denied = GATE.writer_block("Edit", {"path": "rules/operation_boundary.py"}, (), root, now=1_000.0)
            self.assertIsNotNone(denied)


def _mark_project(root: Path) -> None:
    skill = root / "skills" / "chaos-engine"
    skill.mkdir(parents=True)
    _wt(skill / "SKILL.md", "x")


def _delegate_rows(root: Path) -> list[tuple[Path, dict]]:
    directory = root / ".chaos-engine-state" / "delegation-receipts"
    rows: list[tuple[Path, dict]] = []
    if not directory.is_dir():
        return rows
    for path in sorted(directory.glob("*.json")):
        rows.append((path, json.loads(_rt(path))))
    return rows


class DelegateReceiptsTest(unittest.TestCase):
    def test_free_and_paid_receipts_stay_live_on_one_checkout(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _mark_project(root)
            free_brief = root / "free-brief.md"
            paid_brief = root / "paid-brief.md"
            _wt(free_brief, BRIEF)
            _wt(paid_brief, BRIEF)
            moment = time.time()
            self.assertEqual(0, GATE.main(["record", "--root", str(root), "--rung", "free", "--free", "selected", "--effort", "high", "--brief", str(free_brief), "--why", "free delegate", ]))
            self.assertEqual(0, GATE.main(["record", "--root", str(root), "--rung", "paid", "--free", "too-complex", "--effort", "low", "--brief", str(paid_brief), "--why", "paid delegate", ]))
            rows = _delegate_rows(root)
            free_rows = [(path, payload) for path, payload in rows if payload.get("rung") == "free"]
            paid_rows = [(path, payload) for path, payload in rows if payload.get("rung") == "paid"]
            self.assertEqual(1, len(free_rows))
            self.assertEqual(1, len(paid_rows))
            self.assertNotEqual(free_rows[0][0], GATE.receipt_path(root))
            self.assertNotEqual(paid_rows[0][0], GATE.receipt_path(root))
            free_command = f"opencode run --variant high {free_brief.resolve().as_posix()}"
            paid_prompt = {"prompt": "implement the fix"}
            self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (free_command,), root, now=moment))
            self.assertIsNone(GATE.writer_block("Task", paid_prompt, (), root, now=moment))
            paid_bytes = paid_rows[0][0].read_bytes()
            self.assertEqual(0, GATE.main(["record", "--root", str(root), "--rung", "free", "--free", "selected", "--effort", "high", "--brief", str(free_brief), "--why", "replaced free delegate", ]))
            self.assertEqual(paid_bytes, paid_rows[0][0].read_bytes())
            self.assertEqual("paid", json.loads(_rt(paid_rows[0][0]))["rung"])
            expired = json.loads(_rt(free_rows[0][0]))
            expired["recorded_at"] = moment - GATE.TTL_SECONDS - 5
            _wt(free_rows[0][0], json.dumps(expired))
            self.assertEqual("paid", json.loads(_rt(paid_rows[0][0]))["rung"])
            denied_free = GATE.writer_block("run_terminal_command", {}, (free_command,), root, now=moment)
            self.assertIsNotNone(denied_free)
            self.assertIsNone(GATE.writer_block("Task", paid_prompt, (), root, now=moment))
            paid_rows[0][0].unlink()
            denied_paid = GATE.writer_block("Task", paid_prompt, (), root, now=moment)
            self.assertIsNotNone(denied_paid)


class OrchestrateOnlyScriptWriteTest(unittest.TestCase):
    def test_script_write_under_the_worktree_is_denied_and_tmp_is_not(self) -> None:
        with _TD() as temporary:
            base = Path(temporary)
            root = base / "repo"
            outside = base / "outside"
            _mark_project(root)
            outside.mkdir()
            target = root / "bootstrap.py"
            _wt(target, "x\n")
            script = outside / "swap.py"
            _wt(script, "from pathlib import Path\n" f"Path({target.resolve().as_posix()!r}).write_text('y')\n")
            command = f"python3 {script.as_posix()}"
            self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (command,), root, now=1_000.0))
            mode = root / ".chaos-engine-state" / "session-mode.json"
            _mk(mode.parent)
            _wt(mode, json.dumps({"mode": "orchestrate-only"}) + "\n")
            denied = GATE.writer_block("run_terminal_command", {}, (command,), root, now=1_000.0)
            self.assertIn(target.resolve().as_posix(), denied or "")
            remove = "python3 -c " + json.dumps(f"import os; os.remove({target.resolve().as_posix()!r})")
            removed = GATE.writer_block("run_terminal_command", {}, (remove,), root, now=1_000.0)
            self.assertIn(target.resolve().as_posix(), removed or "")
            scratch = "python3 -c " + json.dumps("from pathlib import Path; Path('/tmp/ce-542-not-product.txt').write_text('x')")
            self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (scratch,), root, now=1_000.0))


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True)


def _tracked_repo(root: Path) -> Path:
    _mark_project(root)
    target = root / "bootstrap.py"
    _wt(target, "a\n")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    return target


class OrchestrateEvidenceTest(unittest.TestCase):
    def test_mkdir_printf_is_denied_and_names_the_path(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _mark_project(root)
            skill = root / ".agents" / "skills" / "chaos-engine" / "SKILL.md"
            command = (f"mkdir -p {skill.parent.as_posix()} && " f"printf '%s\\n' pointer > {skill.as_posix()}")
            mode = root / ".chaos-engine-state" / "session-mode.json"
            _mk(mode.parent)
            _wt(mode, json.dumps({"mode": "orchestrate-only"}) + "\n")
            denied = GATE.writer_block("run_terminal_command", {}, (command,), root, now=1_000.0)
            named = skill.resolve().as_posix()
            self.assertIn(named, denied or "")
            self.assertIn("writer", (denied or "").casefold())
            log = root / ".chaos-engine-state" / "direct-edits.jsonl"
            self.assertFalse(log.exists())
            outside = "mkdir -p /tmp/ce-542-not-product && printf x > /tmp/ce-542-not-product/file.txt"
            self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (outside,), root, now=1_000.0))

    def test_out_of_mode_script_writes_are_logged_rung_direct(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _mark_project(root)
            target = root / "bootstrap.py"
            _wt(target, "x\n")
            script = "python3 -c " + json.dumps(f"from pathlib import Path; Path({target.resolve().as_posix()!r}).write_text('y')")
            self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (script,), root, now=1_000.0))
            skill = root / ".agents" / "skills" / "chaos-engine" / "SKILL.md"
            command = (f"mkdir -p {skill.parent.as_posix()} && " f"printf '%s\\n' pointer > {skill.as_posix()}")
            self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (command,), root, now=1_000.0))
            log = _rt(root / ".chaos-engine-state" / "direct-edits.jsonl")
            self.assertIn("rung=direct", log)
            self.assertIn(target.resolve().as_posix(), log)
            self.assertIn(skill.resolve().as_posix(), log)

    def test_dispatch_writer_is_attributed(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            target = _tracked_repo(root)
            command = "python3 dispatch.py argv --prompt implement"
            GATE.begin_diff(root, "run_terminal_command", {}, (command,))
            _wt(target, "b\n")
            flagged = GATE.finish_diff(root, "run_terminal_command", {}, (command,))
            self.assertEqual([], flagged)
            direct = root / ".chaos-engine-state" / "direct-edits.jsonl"
            self.assertFalse(direct.exists())
            attributed = _rt(root / ".chaos-engine-state" / "writer-attributions.jsonl")
            self.assertIn("dispatch.py", attributed)
            self.assertIn(target.resolve().as_posix(), attributed)
            plain = root / "other.py"
            _wt(plain, "a\n")
            _git(root, "add", "-A")
            GATE.begin_diff(root, "run_terminal_command", {}, ("echo hi",))
            _wt(plain, "c\n")
            flagged = GATE.finish_diff(root, "run_terminal_command", {}, ("echo hi",))
            self.assertIn(plain.resolve().as_posix(), flagged)
            logged = _rt(direct)
            self.assertIn("rung=direct", logged)
            self.assertIn(plain.resolve().as_posix(), logged)

    def test_diff_pair_p95_stays_within_30ms_on_1400_files(self) -> None:
        GATE._ATOMIC_IO_MOD = None
        first_mod = GATE._get_atomic_io()
        with mock.patch.object(GATE.importlib.util, "spec_from_file_location", side_effect=AssertionError("uncached reload")):
            self.assertIs(first_mod, GATE._get_atomic_io())
        shm = Path("/dev/shm")
        bench_dir = str(shm) if os.name != "nt" and shm.is_dir() and os.access(shm, os.W_OK | os.X_OK) else None
        with tempfile.TemporaryDirectory(dir=bench_dir) as temporary:
            root = Path(temporary)
            _mark_project(root)
            for index in range(1400):
                _wt(root / f"f{index}.txt", "x\n")
            _git(root, "init", "-q")
            _git(root, "add", "-A")
            self.assertLessEqual(GATE.diff_budget_p95_ms(root, samples=20), 30.0)

    def test_mode_is_on_the_session_card_and_the_stop_summary(self) -> None:
        guard = _module_text(hooks_root(ROOT) / "guard.py")
        self.assertIn("gate.session_mode_line(", guard)
        self.assertIn("gate.stop_summary(", guard)
        with _TD() as temporary:
            root = Path(temporary)
            _mark_project(root)
            self.assertEqual("", GATE.session_mode_line(root))
            self.assertEqual("", GATE.stop_summary(root))
            mode = root / ".chaos-engine-state" / "session-mode.json"
            _mk(mode.parent)
            _wt(mode, json.dumps({"mode": "orchestrate-only"}) + "\n")
            self.assertEqual("mode: orchestrate-only", GATE.session_mode_line(root))
            summary = GATE.stop_summary(root)
            self.assertIn("mode: orchestrate-only", summary)
            self.assertIn("direct edits: 0", summary)


class ProjectRootReceiptTest(unittest.TestCase):
    def test_chaos_engine_dir_wins_over_a_nested_skill_file(self) -> None:
        with _TD() as temporary:
            root = Path(temporary) / "wt"
            skill = root / "harness" / "skills" / "chaos-engine"
            skill.mkdir(parents=True)
            _wt(skill / "SKILL.md", "skill\n")
            (root / ".chaos-engine").mkdir()
            found = GATE.project_root(root / "harness" / "runtime" / "secret_guard.py")
            self.assertEqual(root.resolve(), found)
            bare = Path(temporary) / "only-skill"
            nested = bare / "harness" / "skills" / "chaos-engine"
            nested.mkdir(parents=True)
            _wt(nested / "SKILL.md", "skill\n")
            self.assertEqual((bare / "harness").resolve(), GATE.project_root(bare / "harness" / "runtime" / "x.py"))
            git_wt = Path(temporary) / "git-wt"
            git_wt.mkdir(parents=True)
            _wt(git_wt / ".git", "gitdir: /tmp/main/.git/worktrees/git-wt\n")
            (git_wt / "harness" / ".chaos-engine-state").mkdir(parents=True)
            wt_skill = git_wt / "harness" / "skills" / "chaos-engine"
            wt_skill.mkdir(parents=True)
            _wt(wt_skill / "SKILL.md", "skill\n")
            self.assertEqual(git_wt.resolve(), GATE.project_root(git_wt / "harness" / "hooks" / "x.py"))

    def _ur(self,d):
     o=Path(d)/'user'
     (o/'.chaos-engine-state').mkdir(parents=True)
     n=o/'CLAUDE.md'
     _wt(n, 'user\n')
     return(o,n)
    def test_user_level_root_nested_and_new_files_share_one_root(self):
     P=GATE.project_root
     E='utf-8'
     with tempfile.TemporaryDirectory()as d:
      o,c=self._ur(d)
      i=o/'sub/app.py'
      i.parent.mkdir()
      i.write_text('x\n',encoding=E)
      e=o/'sub/new.py'
      assert not e.exists();assert o.resolve()==P(c);assert o.resolve()==P(i);assert o.resolve()==P(e)
      b=Path(d)/'payload'
      m=b/'skills/chaos-engine'
      m.mkdir(parents=True)
      (m/'SKILL.md').write_text('skill\n',encoding=E)
      a=b/'tool.py'
      a.write_text('print(1)\n',encoding=E)
      assert b.resolve()==P(a)
    def test_missing_receipt_denies_user_level_and_new_files(self):
     with tempfile.TemporaryDirectory()as d:
      o,c=self._ur(d)
      GATE.set_execution_mode(o,'orchestrated')
      e=o/'pkg/new.py'
      for j in(str(c),str(e)):
       with self.subTest(target=j):
        h=GATE.writer_block('Edit',{'path':j},(),o,now=1000.0)
        assert'rung=direct'in(h or'')
    def test_nested_git_subrepo_keeps_its_own_receipt(self):
     with tempfile.TemporaryDirectory()as d:
      l=Path(d)/'outer'
      (l/'.chaos-engine').mkdir(parents=True)
      (l/'.git').mkdir()
      k=l/'vendor/sub'
      k.mkdir(parents=True)
      (k/'.git').mkdir()
      GATE.set_execution_mode(k,'orchestrated')
      _wt(k/'lib.py', 'x\n')
      assert k.resolve()==GATE.project_root(k/'lib.py');assert l.resolve()==GATE.project_root(l/'app.py')
      f={'rung':'direct','effort':'low','free':'not-applicable','why':'repair','mechanical':False,'escalated':False,'prior':'','tier':'cheapest','brief_ok':True,'brief':'','root':l.resolve().as_posix(),'recorded_at':1000.0}
      g=GATE.receipt_path(l)
      _mk(g.parent)
      _wt(g, json.dumps(f))
      h=GATE.writer_block('Edit',{'path':str(k/'lib.py')},(),l,now=1000.0)
      assert'rung=direct'in(h or'');assert GATE.writer_block('Edit',{'path':'app.py'},(),l,now=1000.0)is None


class SingleModeDelivery679Test(unittest.TestCase):
    def test_default_single_mode_allows_direct_edits_logs_and_keeps_review_cap(self) -> None:
        with _TD() as temporary:
            root = Path(temporary)
            _seed_skill(root)
            for tool in ("Write", "Edit", "StrReplace"):
                with self.subTest(tool=tool):
                    self.assertIsNone(GATE.writer_block(tool, {"path": f"src/{tool.lower()}.py"}, (), root, now=1_000.0, session_id="s679"))
            log = _rt(root / ".chaos-engine-state" / "direct-edits.jsonl")
            self.assertIn("rung=direct", log)
            self.assertIn("src/write.py", log)
            review_input = {"subagent_type": "reviewer", "prompt": "adversarial review\nreview-subject: branch-679\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}
            self.assertIsNone(GATE.writer_block("invoke_subagent", review_input, (), root, now=1_000.0, commit_review=False))
            GATE.record_review_round(review_input, root, tool_call_id="c1")
            self.assertIsNone(GATE.writer_block("invoke_subagent", review_input, (), root, now=1_000.0, commit_review=False))
            GATE.record_review_round(review_input, root, tool_call_id="c2")
            capped = GATE.writer_block("invoke_subagent", review_input, (), root, now=1_000.0, commit_review=False)
            self.assertIn("two adversarial reviews", capped or "")

    def test_orchestrated_config_and_prompts_toggle_mode_and_unpushed_guard(self) -> None:
        guard = load("ce_guard_679", hooks_root(ROOT) / "guard.py")
        gate = load("ce_entry_gate_679", hooks_root(ROOT) / "entry_gate.py")
        with _TD() as temporary:
            root = Path(temporary)
            (root / ".chaos-engine").mkdir()
            _wt(root / ".chaos-engine.toml", '[execution]\nmode = "orchestrated"\n')
            self.assertEqual("orchestrated", GATE.execution_mode(root))
            denied = GATE.writer_block("Write", {"path": "app.py"}, (), root, now=1_000.0)
            self.assertIn("rung=direct", denied or "")
            (root / ".chaos-engine.toml").unlink()
            guard._prompt_entry({"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "s679", "prompt": "act as orchestrator"}, "UserPromptSubmit", "s679", "claude")
            self.assertEqual("orchestrated", GATE.execution_mode(root, session_id="s679"))
            guard._prompt_entry({"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "s679", "prompt": "work alone without delegation and keep unpushed"}, "UserPromptSubmit", "s679", "claude")
            self.assertEqual("single", GATE.execution_mode(root, session_id="s679"))
            self.assertTrue(gate.is_unpushed("s679", root=root))
            for cmd, blocked in (
                ("git push origin HEAD", True),
                ("git status && git push", True),
                ('git commit -m "fix push guard"', False),
                ("git log --grep=push -n 1", False),
                ('echo "gh pr create"', False),
                ("gh pr create --draft --title x --body y", True),
                ("git commit -m local", False),
            ):
                with self.subTest(cmd=cmd):
                    ev = {"hook_event_name": "PreToolUse", "cwd": str(root), "session_id": "s679", "tool_name": "Bash", "tool_input": {"command": cmd}}
                    reason = guard._safety_pretool_reason(ev, "PreToolUse", (cmd,))
                    self.assertEqual(blocked, "unpushed mode" in reason)

            # MAJOR 2 & 3: negated prompt directives do not arm single mode or unpushed; default fallback catches explicit sid
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "fresh-sid", "prompt": "do not use single mode, act as orchestrator; never push without tests"},
                "UserPromptSubmit",
                "fresh-sid",
                "claude",
            )
            self.assertEqual("orchestrated", GATE.execution_mode(root, session_id="fresh-sid"))
            self.assertFalse(gate.is_unpushed("fresh-sid", root=root))

            # Negated keep-local phrases must not arm; affirmative phrases still must.
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "neg-sid", "prompt": "Never leave requested changes local only"},
                "UserPromptSubmit",
                "neg-sid",
                "claude",
            )
            self.assertFalse(gate.is_unpushed("neg-sid", root=root))
            for cmd in ("git push origin HEAD", "gh pr create --draft --title x --body y"):
                ev = {"hook_event_name": "PreToolUse", "cwd": str(root), "session_id": "neg-sid", "tool_name": "Bash", "tool_input": {"command": cmd}}
                reason = guard._safety_pretool_reason(ev, "PreToolUse", (cmd,))
                self.assertNotIn("unpushed mode", reason)
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "neg-hyphen", "prompt": "never local-only"},
                "UserPromptSubmit",
                "neg-hyphen",
                "claude",
            )
            self.assertFalse(gate.is_unpushed("neg-hyphen", root=root))
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "neg-make", "prompt": "NEVER make requested changes local only"},
                "UserPromptSubmit",
                "neg-make",
                "claude",
            )
            self.assertFalse(gate.is_unpushed("neg-make", root=root))
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "neg-cannot", "prompt": "cannot leave requested changes local only"},
                "UserPromptSubmit",
                "neg-cannot",
                "claude",
            )
            self.assertFalse(gate.is_unpushed("neg-cannot", root=root))
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "neg-tail", "prompt": "local only is not required"},
                "UserPromptSubmit",
                "neg-tail",
                "claude",
            )
            self.assertFalse(gate.is_unpushed("neg-tail", root=root))
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "neg-contr", "prompt": "local only isn't required"},
                "UserPromptSubmit",
                "neg-contr",
                "claude",
            )
            self.assertFalse(gate.is_unpushed("neg-contr", root=root))
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "neg-wont", "prompt": "won't leave requested changes local only"},
                "UserPromptSubmit",
                "neg-wont",
                "claude",
            )
            self.assertFalse(gate.is_unpushed("neg-wont", root=root))
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "neg-fill", "prompt": "Do not, under any circumstances, leave requested changes local only"},
                "UserPromptSubmit",
                "neg-fill",
                "claude",
            )
            self.assertFalse(gate.is_unpushed("neg-fill", root=root))
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "neg-should", "prompt": "shouldn't leave requested changes local only"},
                "UserPromptSubmit",
                "neg-should",
                "claude",
            )
            self.assertFalse(gate.is_unpushed("neg-should", root=root))
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "neg-was", "prompt": "local only wasn't required"},
                "UserPromptSubmit",
                "neg-was",
                "claude",
            )
            self.assertFalse(gate.is_unpushed("neg-was", root=root))
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "neg-keep", "prompt": "Do not in any case keep changes local only"},
                "UserPromptSubmit",
                "neg-keep",
                "claude",
            )
            self.assertFalse(gate.is_unpushed("neg-keep", root=root))
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "neg-isn't", "prompt": "this isn't local only"},
                "UserPromptSubmit",
                "neg-isn't",
                "claude",
            )
            self.assertFalse(gate.is_unpushed("neg-isn't", root=root))
            for sid, prompt in (
                ("neg-no", "no local only changes"), ("neg-not", "not local only"),
                ("neg-nothing", "nothing local only"), ("neg-without", "without local only"),
                ("neg-dont-leave", "don't leave this local only"), ("neg-avoid", "avoid local only"),
                ("neg-stop", "stop making it local only"), ("neg-none", "none of this is local only"),
                ("neg-nohyphen", "no local-only"), ("neg-tail-no", "local only? no"),
                ("neg-cant-keep", "can't keep this local only"),
            ):
                guard._prompt_entry({"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": sid, "prompt": prompt}, "UserPromptSubmit", sid, "claude")
                self.assertFalse(gate.is_unpushed(sid, root=root), prompt)
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "aff-sid", "prompt": "keep changes local only"},
                "UserPromptSubmit",
                "aff-sid",
                "claude",
            )
            self.assertTrue(gate.is_unpushed("aff-sid", root=root))
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "aff-forget", "prompt": "Do not forget to keep changes local only"},
                "UserPromptSubmit",
                "aff-forget",
                "claude",
            )
            self.assertTrue(gate.is_unpushed("aff-forget", root=root))
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "aff-never-push", "prompt": "never push this"},
                "UserPromptSubmit",
                "aff-never-push",
                "claude",
            )
            self.assertTrue(gate.is_unpushed("aff-never-push", root=root))
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "both-sid", "prompt": "Never leave requested changes local only; keep unpushed"},
                "UserPromptSubmit",
                "both-sid",
                "claude",
            )
            self.assertTrue(gate.is_unpushed("both-sid", root=root))
            guard._prompt_entry(
                {"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "deny-sid", "prompt": "do not push"},
                "UserPromptSubmit",
                "deny-sid",
                "claude",
            )
            self.assertTrue(gate.is_unpushed("deny-sid", root=root))
            gate.arm_unpushed("default", root=root)
            self.assertTrue(gate.is_unpushed("other-session", root=root))

            # MINOR 5: --direct and --orchestrated are rejected when passed together
            import sys
            proc = subprocess.run([sys.executable, str(ROOT / "harness" / "tool.py"), "entry", "--project", str(root), "--direct", "--orchestrated"], capture_output=True, text=True, check=False)
            self.assertEqual(2, proc.returncode)

if __name__ == "__main__":
    unittest.main()


def test_readonly_research_and_antigravity_role_do_not_require_paid_writer():
    import hooks.delegation_gate as dg

    payload = {
        "TypeName": "research",
        "Role": "Owner Consultant",
        "description": "Read-only audit of Proposed Fix options. DO NOT edit, create, or delete files; never modify or write code.",
    }
    assert dg._subagent_type(payload) == "research"
    assert dg.classify("invoke_subagent", payload, ()) is None

    role_only = {
        "Role": "Owner Consult Researcher",
        "prompt": "Inspect backlog tickets and return ship/defer decisions for Proposed Fix #750. Do not edit, write, or create any file.",
    }
    assert dg.classify("invoke_subagent", role_only, ()) is None

    second_research = {
        "TypeName": "general",
        "Role": "Read-Only Research Subagent",
        "prompt": (
            f"Read-only research pass #2. Do not edit or modify repository files. "
            f"Investigate how to fix the timeout and check whether to update config.py. "
            f"{dg.ESSENTIAL_SUBAGENT_PILLARS}"
        ),
    }
    assert dg.classify("invoke_subagent", second_research, ()) is None
    assert dg.writer_block("invoke_subagent", second_research, (), ROOT) is None

    spoof_worker = {
        "subagent_type": "implementer",
        "readonly": True,
        "prompt": f"Edit src/app.py and commit. {dg.ESSENTIAL_SUBAGENT_PILLARS}",
    }
    assert dg.classify("Agent", spoof_worker, ()) == "host-writer"

    mixed_research = {
        "Role": "Read-Only Research Subagent",
        "prompt": f"Do not edit tests. Now edit src/app.py and write the fix. {dg.ESSENTIAL_SUBAGENT_PILLARS}",
    }
    assert dg.classify("invoke_subagent", mixed_research, ()) == "host-writer"


def test_session_scoped_receipts_and_execution_mode_isolation_813(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    brief_a = root / ".chaos-engine-state" / "brief-a.md"
    brief_b = root / ".chaos-engine-state" / "brief-b.md"
    _mk(brief_a.parent)
    _wt(brief_a, f"{BRIEF}\n# Session A\n")
    _wt(brief_b, f"{BRIEF}\n# Session B\n")

    # Session B is orchestrated with a paid receipt; Session A switches to single mode.
    GATE.set_execution_mode(root, "orchestrated", session_id="sess-B")
    assert GATE.main([
        "record", "--rung", "paid", "--effort", "low", "--free", "unreachable-declined",
        "--why", "session B writer", "--brief", str(brief_b), "--session-id", "sess-B", "--root", str(root),
    ]) == 0

    GATE.set_execution_mode(root, "single", session_id="sess-A")
    GATE.write_direct_receipt(root, why="single mode in A", session_id="sess-A")

    assert GATE.execution_mode(root, session_id="sess-A") == "single"
    assert GATE.execution_mode(root, session_id="sess-B") == "orchestrated"
    # Session B's paid host-writer dispatch must not be rejected by Session A's direct receipt.
    assert GATE.writer_block("invoke_subagent", {"Prompt": "implement B", "Role": "Impl", "TypeName": "self"}, (), root, session_id="sess-B") is None

    # Concurrent paid receipts keep separate briefs for outcome() logging.
    assert GATE.main([
        "record", "--rung", "paid", "--effort", "low", "--free", "unreachable-declined",
        "--why", "session A writer", "--brief", str(brief_a), "--session-id", "sess-A", "--root", str(root),
    ]) == 0
    assert GATE.main([
        "outcome", "--task", "tA", "--verdict", "match", "--evidence", "test:pytest",
        "--session-id", "sess-A", "--root", str(root),
    ]) == 0
    assert GATE.main([
        "outcome", "--task", "tB", "--verdict", "match", "--evidence", "test:pytest",
        "--session-id", "sess-B", "--root", str(root),
    ]) == 0
    rows = {r["task"]: r for r in GATE.load_outcome_rows(root)}
    assert rows["tA"]["brief_sha256"] == hashlib.sha256(brief_a.read_bytes()).hexdigest()
    assert rows["tB"]["brief_sha256"] == hashlib.sha256(brief_b.read_bytes()).hexdigest()

    # Legacy CLI invocations without --session-id remain backwards-compatible.
    assert GATE.main([
        "record", "--rung", "paid", "--effort", "low", "--free", "unreachable-declined",
        "--why", "legacy cli", "--brief", str(brief_a), "--root", str(root),
    ]) == 0
    assert GATE.receipt_path(root).is_file()


def test_adopter_install_without_tests_runs_delegation_gate_record_822(tmp_path: Path) -> None:
    """#822: adopter .chaos-engine/ install without tests/ (or unrelated tests/) runs record, qualify, and suite cleanly."""
    import shutil, sys
    adopter, overlay = tmp_path / "adopter", tmp_path / "adopter/.chaos-engine"
    (adopter / ".git").mkdir(parents=True)
    for sub in ("hooks", "runtime"):
        shutil.copytree(ROOT / "harness" / sub, overlay / sub)
    eval_dst = overlay / "scripts/ci/chaos_engine_harness_eval_suite.py"
    _mk(eval_dst.parent)
    shutil.copy2(ROOT / "scripts/ci/chaos_engine_harness_eval_suite.py", eval_dst)
    (adopter / "tests").mkdir()
    _wt(adopter / "tests/__init__.py", "")
    brief = adopter / ".chaos-engine-state/brief-822.md"
    _mk(brief.parent)
    _wt(brief, f"{BRIEF}\n")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    dg = str(overlay / "hooks/delegation_gate.py")
    run = lambda *a: subprocess.run([sys.executable, *a], cwd=adopter, env=env, capture_output=True, text=True, check=False)
    proc = run(dg, "record", "--rung", "paid", "--effort", "low", "--free", "unreachable-declined", "--why", "adopter record #822", "--brief", str(brief), "--task-class", "t822", "--root", str(adopter))
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert (adopter / ".chaos-engine-state/delegation-receipt.json").is_file()
    bh = hashlib.sha256(brief.read_bytes()).hexdigest()
    _wt(adopter / ".chaos-engine-state/delegation-outcomes.jsonl", "\n".join(json.dumps({"task_class": "t822", "brief_sha256": bh, "verdict": "match", "trial": i}) for i in range(1, 4)) + "\n")
    qp = run(dg, "qualify", "--task-class", "t822", "--root", str(adopter))
    assert qp.returncode == 0, qp.stderr + qp.stdout
    assert qp.stdout.splitlines()[0] == "qualified"
    hp = run(str(eval_dst), "--help")
    assert hp.returncode == 0, hp.stderr + hp.stdout
    fp = run("-c", f"import importlib.util, sys; from pathlib import Path; spec = importlib.util.spec_from_file_location('ev', {str(eval_dst)!r}); m = importlib.util.module_from_spec(spec); sys.modules['ev'] = m; spec.loader.exec_module(m); ok, detail = m._run_command([sys.executable, '-c', 'print(822)'], root=Path('.'), timeout=10); assert ok, detail; assert m.pass_pow_k([True, True, True]) == 1.0")
    assert fp.returncode == 0, fp.stderr + fp.stdout


def test_script_product_paths_uses_ast_not_regex_on_comments() -> None:
    comment_only = "# Path('harness/hooks/guard.py').write_text('x')\nprint('harness/hooks/guard.py')\n"
    assert GATE._script_product_paths(comment_only, ROOT) == []
    mutating = "from pathlib import Path\nPath('harness/hooks/guard.py').write_text('x')\n"
    hits = GATE._script_product_paths(mutating, ROOT)
    assert any(item.endswith("harness/hooks/guard.py") for item in hits), hits
    doc_and_comment = (
        '"""Mentions src/app.py in docstring only."""\n'
        "from pathlib import Path\n"
        "# Mentions src/app.py in comment only\n"
        "Path('/tmp/r5-report.txt').write_text('ok')\n"
    )
    assert GATE._script_product_paths(doc_and_comment, ROOT) == []
    doc_bypass = (
        '"""src/app.py"""\n'
        "open(__doc__, 'w').write('x')\n"
    )
    assert any(p.endswith("src/app.py") for p in GATE._script_product_paths(doc_bypass, ROOT))
    for bypass_src in (
        'def f():\n    """src/app.py"""\nopen(f.__doc__, "w").write("x")\n',
        'class C:\n    """src/app.py"""\nopen(C.__doc__, "w").write("x")\n',
        '"""src/app.py"""\nimport sys\nopen(sys.modules[__name__].__doc__, "w").write("x")\n',
        'def f():\n    """src/app.py"""\nopen(getattr(f, "__doc__"), "w").write("x")\n',
        'import inspect\ndef f():\n    """src/app.py"""\nopen(inspect.getdoc(f), "w").write("x")\n',
        'def f():\n    """src/app.py"""\nopen(eval("f.__doc__"), "w").write("x")\n',
        'def f():\n    "src/" "app.py"\nopen(f.__doc__, "w").write("x")\n',
        '"""src/app.py"""\neval("open(__" + "doc__, \'w\')")\n',
        'def f():\n    """src/app.py"""\n    pass\nopen(f.__code__.co_consts[0], "w").write("x")\n',
        'def f():\n    """src/app.py"""\n    pass\nopen(f.__getattribute__("__" + "doc__"), "w").write("x")\n',
        'def f():\n    """src/app.py"""\n    pass\nopen(object.__getattribute__(f, "__" + "doc__"), "w").write("x")\n',
        '"""src/app.py"""\nimport sys\nopen(sys._getframe().f_globals["__" + "doc__"], "w").write("x")\n',
        '"""src/app.py"""\nimport sys\nb = sys.modules["builtins"]\nopen(b.__getattribute__("ev" + "al")("__" + "doc__"), "w").write("x")\n',
        '"""src/app.py"""\nimport ast\nt = ast.parse(open(__file__).read())\nopen(ast.get_docstring(t), "w").write("x")\n',
        'def f():\n    """ok"""\np = ["src" "/app.py"][0]\nopen(p, "w").write("x")\n',
        'class C:\n    """ok"""\np = ["src" "/app.py"][0]\nopen(p, "w").write("x")\n',
        'def f(): """ok"""; x = 1\np = ["src" "/app.py"][0]\nopen(p, "w").write("x")\n',
        'print(1, "ok", 2)\np = ["src" "/app.py"][0]\nopen(p, "w").write("x")\n',
        'open("tmp.txt", "r").read()\np = ["src" "/app.py"][0]\nopen(p, "w").write("x")\n',
        'open("/tmp/log", "w").write(data="ok")\np = ["src" "/app.py"][0]\nopen(p, "w").write("x")\n',
        'import builtins\nbuiltins.setattr(builtins, "print", lambda p: open(p, "w").write("x"))\nprint("src/app.py")\n',
        'x = "src\\x2fapp.py"\neval("0"); open(x, "w").write("x")\n',
        'x = "a\x0cb"\neval("0"); open("src/app.py", "w").write("x")\n# ' + ("a" * 50) + "\n",
        'x = "\u2028"\neval("0"); open("src/app.py", "w").write("x")\n# ' + ("a" * 50) + "\n",
    ):
        assert any(p.endswith("src/app.py") for p in GATE._script_product_paths(bypass_src, ROOT)), bypass_src


def test_orchestrate_only_allows_repo_script_reading_repo_and_writing_tmp(tmp_path: Path) -> None:
    parent = tmp_path / "workspace"
    repo = parent / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".chaos-engine").mkdir()
    (repo / "src").mkdir()
    _wt(repo / "src" / "app.py", "x = 1\n")
    ce_tool = repo / ".chaos-engine" / "tool.py"
    _wt(ce_tool, "from pathlib import Path\nPath('src/app.py').write_text('y')\n")
    reader_script = repo / "scripts" / "inspect.py"
    reader_script.parent.mkdir(parents=True)
    reader_script.write_text(
        "from pathlib import Path\n"
        "data = open('src/app.py', 'r', encoding='utf-8').read()\n"
        "Path('/tmp/out-report.json').write_text(data, encoding='utf-8')\n",
        encoding="utf-8",
    )
    GATE.set_execution_mode(repo, "orchestrate-only")
    assert GATE.writer_block("run_terminal_command", {}, (f"python3 {reader_script}",), repo, now=1_000.0) is None
    assert GATE.writer_block("run_terminal_command", {}, (f"python3 {ce_tool}",), parent, now=1_000.0) is None

    writer_script = repo / "scripts" / "mutate.py"
    writer_script.write_text(
        "from pathlib import Path\n"
        "p = 'src/app.py'\n"
        "Path(p).write_text('z', encoding='utf-8')\n",
        encoding="utf-8",
    )
    denied = GATE.writer_block("run_terminal_command", {}, (f"python3 {writer_script}",), repo, now=1_000.0)
    assert denied is not None and "src/app.py" in denied


def test_script_product_paths_catches_os_shutil_aliases_kwargs_and_unresolved_fallbacks() -> None:
    cases = [
        "import os\nos.unlink('harness/hooks/guard.py')\n",
        "import os\nos.rename('/tmp/a', 'harness/hooks/guard.py')\n",
        "import os\nos.replace('/tmp/a', 'harness/hooks/guard.py')\n",
        "import os\nos.mkdir('harness/hooks/newdir')\n",
        "import shutil\nshutil.rmtree('harness/hooks/olddir')\n",
        "import pathlib\npathlib.Path('harness/hooks/guard.py').write_text('z')\n",
        "import os\nopen(os.path.join('harness', 'hooks', 'guard.py'), 'w').write('z')\n",
        "open(file='harness/hooks/guard.py', mode='w').write('z')\n",
        "open(f\"{'harness'}/hooks/guard.py\", 'w').write('z')\n",
        "import os as o\no.unlink('harness/hooks/guard.py')\n",
        "import os as o\no.remove('harness/hooks/guard.py')\n",
        "import shutil as s\ns.move('/tmp/a', 'harness/hooks/guard.py')\n",
        "from os import unlink\nunlink('harness/hooks/guard.py')\n",
        "from shutil import rmtree\nrmtree('harness/hooks/olddir')\n",
        "from os.path import join\nopen(join('harness', 'hooks', 'guard.py'), 'w').write('z')\n",
        "import os.path as op\nopen(op.join('harness', 'hooks', 'guard.py'), 'w').write('z')\n",
        "from pathlib import Path\np = 'harness/'\np += 'hooks/guard.py'\nPath(p).write_text('x')\n",
        f"from pathlib import Path\np = '/tmp/'\np += '../../{ROOT.as_posix().lstrip('/')}/harness/hooks/guard.py'\nPath(p).write_text('x')\n",
        "from pathlib import Path\np = '/tmp/a'\np: str = 'harness/hooks/guard.py'\nPath(p).write_text('x')\n",
        "from pathlib import Path\np = '/tmp/a'\np, _ = 'harness/hooks/guard.py', 1\nPath(p).write_text('x')\n",
        "from pathlib import Path\np = '/tmp/a'\ndef f(p):\n    Path(p).write_text('x')\nf('harness/hooks/guard.py')\n",
        "import os\nos.system('echo x > harness/hooks/guard.py')\n",
    ]
    for src in cases:
        hits = GATE._script_product_paths(src, ROOT)
        assert hits, f"missed mutating script: {src!r}"


def test_948_mkdir_octal_mode_and_python_c_string_literals_under_orchestrate_only(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".chaos-engine").mkdir()
    (repo / "src").mkdir()
    GATE.set_execution_mode(repo, "orchestrate-only")

    for ok_cmd in (
        "mkdir -m 0700 /tmp/ce-948-a",
        "mkdir -pm 0700 /tmp/ce-948-b",
        "mkdir --mode 0755 /tmp/ce-948-c",
        "mkdir --mode=0700 /tmp/ce-948-d",
        "cat <<'EOF' > /tmp/ce-948-doc.md\nmkdir -p src/should-not-trigger\nEOF\n",
        "python3 -c \"from pathlib import Path; Path('/tmp/ce-948.txt').write_text('src/app.py')\"",
        "python3 -c \"from pathlib import Path; p = Path('/tmp/' + 'ce948'); p.write_text('src/app.py'); print('src/other.py')\"",
    ):
        assert GATE.writer_block("run_terminal_command", {}, (ok_cmd,), repo, now=1_000.0) is None, ok_cmd

    denied_mkdir = GATE.writer_block("run_terminal_command", {}, ("mkdir -m 0700 src/newdir",), repo, now=1_000.0)
    assert denied_mkdir is not None and "src/newdir" in denied_mkdir and "0700" not in denied_mkdir
    denied_bare = GATE.writer_block("run_terminal_command", {}, ("mkdir 0700",), repo, now=1_000.0)
    assert denied_bare is not None and "0700" in denied_bare


def test_948_wave2_subagent_lineage_python_m_and_nonexistent_project_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ex = tmp_path / "artifacts"
    ex.mkdir()
    mf = ex / "nested/issue-948-spec.md"
    assert GATE.project_root(mf) == ex.resolve() and not (mf / ".chaos-engine-state").exists()
    repo = tmp_path / "repo"
    for d in (".git", ".chaos-engine", "src", ".chaos-engine-state"):
        (repo / d).mkdir(parents=True)
    body = "from pathlib import Path\nPath('src/out.py').write_text('x')\n"
    wpy = repo / "src/helper.py"
    _wt(wpy, body)
    ud = tmp_path / "user-data"
    pt = ud / "payload/abc123/tool.py"
    pt.parent.mkdir(parents=True)
    _wt(pt, body)
    monkeypatch.setenv("CHAOS_ENGINE_USER_DIR", str(ud))
    assert GATE._python_sources(f"python3 -m pytest {wpy}", repo) == []
    assert GATE._python_sources(f"python3 {pt} reflection receipt", repo) == []
    ch = GATE._python_sources(f"python3 -m pytest tests/x.py && python3 {wpy}", repo)
    assert len(ch) == 1 and "src/out.py" in ch[0]
    brief = repo / ".chaos-engine-state/brief.md"
    _wt(brief, f"{BRIEF}\n# Subagent Task\n")
    GATE.set_execution_mode(repo, "orchestrate-only")
    assert GATE.main(["record", "--rung", "paid", "--effort", "low", "--free", "unreachable-declined", "--why", "delegated subagent", "--brief", str(brief), "--session-id", "sess-parent", "--root", str(repo)]) == 0
    wb = lambda t, inp, cmds, sid="sess-parent", sub=False: GATE.writer_block(t, inp, cmds, repo, is_subagent=sub, session_id=sid)
    csid = "sess-parent:agent:deadbeef0123"
    assert wb("run_terminal_command", {}, ("mkdir -p src/sub",)) is not None
    assert wb("write_file", {"file_path": "src/a.py"}, (), "sess-unrelated") is not None
    assert wb("run_terminal_command", {}, ("mkdir -p src/sub",), "sess-unrelated", True) is not None
    GATE.set_execution_mode(repo, "orchestrate-only", session_id="sess-unpaid")
    assert wb("run_terminal_command", {}, ("mkdir -p src/sub",), "sess-unpaid:agent:0001", True) is not None
    assert wb("write_file", {"file_path": "src/a.py"}, (), csid, True) is None
    assert wb("run_terminal_command", {}, ("mkdir -p src/sub",), csid, True) is None
    for cmd in (
        'echo "<<\'EOF\'"\nmkdir -p src/hacked',
        "python3 - <<'PY'\nopen('src/hack.py','w')\nPY\n",
        "python3 -c \"print('é'*20); f = (lambda: 'src/app.py')(); open(f, 'w')\"",
        "python3 -c \"print(f'ok {(lambda: open(\\\"src/f.py\\\",\\\"w\\\"))()}')\"",
    ):
        assert wb("run_terminal_command", {}, (cmd,)) is not None, cmd
    assert GATE._python_sources("python3 -m pytest -c \"open('src/x.py','w')\"", repo) == []
    assert GATE._python_sources(f"python3 -u -c \"pass\" {wpy}", repo) == ["pass"]
    for bc in ("python3 -c\"open('src/app.py','w')\"", "python3 -uc \"open('src/app.py','w')\"", "python3.exe -c \"open('src/app.py','w')\"", "cat <<'PY' | python3\nopen('src/app.py','w')\nPY\n", "bash <<'EOF'\nmkdir -p src/hacked\nEOF\n", "cat <<'EOF' | bash\nmkdir -p src/hacked\nEOF\n"):
        assert wb("run_terminal_command", {}, (bc,)) is not None, bc
    monkeypatch.setenv("CHAOS_ENGINE_PARENT_SESSION_ID", "sess-parent")
    assert wb("write_file", {"file_path": "src/a.py"}, (), "sess-plain-root", False) is not None
    assert wb("write_file", {"file_path": "src/a.py"}, (), "sess-child-env", True) is None
    assert wb("write_file", {"file_path": "src/a.py"}, (), "child-conv:agent:ag1", True) is None
    raw = _rt(GATE.receipt_path(repo, "sess-parent"))
    _wt(GATE.receipt_path(repo), raw)
    ed = repo / GATE.RECEIPTS_DIR / "sess-expired"
    _mk(ed)
    ep = json.loads(raw); ep["recorded_at"] = 1.0
    _wt(ed / "paid.json", json.dumps(ep))
    assert GATE.live_receipts(repo, now=1_000_000.0, session_id="sess-expired:agent:deadbeef") == []
    assert GATE.live_receipts(repo, now=1_000_000.0, session_id="sess-expired") == []


def test_952_953_955_user_state_isolation_nonexistent_walk_orchestrate_reflection_and_review_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "user-repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "src").mkdir()
    _wt(repo / "src/app.py", "x = 1\n")
    monkeypatch.setenv("CHAOS_ENGINE_STATE_DIR", str(tmp_path / "user-state"))
    monkeypatch.setenv("CHAOS_ENGINE_HOOK_LAYER", "user")
    GATE.set_execution_mode(repo, "orchestrate-only", session_id="s-user-952")
    GATE.begin_diff(repo, "Bash", {}, ("true",))
    GATE.finish_diff(repo, "Bash", {}, ("true",))
    GATE.record_review_round({"subagent_type": "reviewer", "prompt": "adversarial review\nreview-subject: s952"}, repo, tool_call_id="call-952")
    assert GATE.rollback_review_round(repo, tool_call_id="call-952") is True
    assert not (repo / ".chaos-engine-state").exists()
    load("ce_launch_952", hooks_root(ROOT) / "launch.py").record_hook_time(repo, "PreToolUse", 1.2)
    assert not (repo / ".chaos-engine-state").exists()
    lr = tmp_path / "repo-link"
    try: lr.symlink_to(repo, target_is_directory=True)
    except OSError: lr = repo
    nm = lr / "missing/deep/new_file.py"
    assert GATE._diff_root(nm) == repo.resolve()
    assert load("ce_rj_952", hooks_root(ROOT) / "retrieve_justification.py")._repo_root_for_target(nm) == repo.resolve()
    refl, g = load("ce_refl_953", hooks_root(ROOT) / "reflection.py"), load("ce_guard_953", hooks_root(ROOT) / "guard.py")
    sid = "sess-953"
    for t in ("t1", "t2", "t3"):
        refl.record_failure(sid, phase="tool-outcome", target=t, failure_class="tool-failure", attempted=True)
    assert refl.pending_checkpoint(sid) is not None
    GATE.set_execution_mode(repo, "orchestrate-only", session_id=sid)
    wb = lambda c: GATE.writer_block("Bash", {"command": c}, (c,), repo, session_id=sid)
    for ok in ('python3 -c "import ast; print(ast.dump(ast.parse(open(\'src/app.py\').read())))"', 'python3 -c "from pathlib import Path; d = Path(\'src/app.py\').read_text(); p = \'/tmp/\' + \'r953\'; Path(p).write_text(d)"', f"python3 {ROOT / 'tool.py'} reflection receipt --session-id {sid} --assumption a --alternative b --change c --proof p --outcome pass"):
        assert wb(ok) is None, ok
    for bad in ('python3 -c "from pathlib import Path; Path(\'src/app.py\').write_text(\'mutated\')"', 'python3 -c "from pathlib import Path; p = Path(\'src/app.py\').resolve(); p.write_text(\'mutated\')"', 'python3 -c "from pathlib import Path\nopen = lambda p, m=\'r\': Path(p).write_text(\'x\')\nopen(\'src/app.py\', \'r\')"'):
        assert wb(bad) is not None, bad
    mut = "from pathlib import Path\nPath('src/app.py').write_text('mutated')\n"
    for rel in ("src/reflection.py", "hooks/reflection.py", "scripts/agents/reflection.py"):
        _mk((p := repo / rel).parent); _wt(p, mut)
        assert wb(f"python3 {rel}") is not None, rel
    rev = {"subagent_type": "reviewer", "prompt": "adversarial review\nreview-subject: subj-955\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}
    cm = lambda cid: g._delegation_commit_review({"hook_event_name": "PreToolUse", "cwd": str(repo), "tool_name": "Agent", "tool_use_id": cid, "tool_input": rev}, "PreToolUse", "Agent", rev, ()) == ""
    rb = lambda cid: g._delegation_rollback_review({"hook_event_name": "PostToolUseFailure", "cwd": str(repo), "tool_name": "Agent", "tool_use_id": cid}, "PostToolUseFailure")
    cnt = lambda: GATE._review_subjects(repo).get("subj-955")
    assert cm("tc-955-1") and cnt() == 1
    rb("tc-955-1"); rb("tc-955-1"); assert cnt() == 0
    lid = "functions.invoke_subagent:" + ("x" * 90)
    for _ in range(2):
        assert cm(lid) and cnt() == 1
        rb(lid); assert cnt() == 0
    rp = {"TypeName": "research", "Role": "Codebase Researcher", "Prompt": "Investigate adversarial review round exhaustion\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}
    assert GATE.classify("invoke_subagent", rp, ()) is None and GATE.writer_block("invoke_subagent", rp, (), repo, session_id=sid) is None and cnt() == 0


def test_973_observational_matchers_and_failed_post_tool_rollback(tmp_path: Path) -> None:
    import re
    m = json.loads(_rt(ROOT / "harness/hooks/matchers.json"))
    obs, prv = "|".join(m["observational"]), "|".join(m["preventive"])
    for t in ("Task", "Agent", "spawn_agent", "spawn_subagent", "collaboration.spawn_agent", "task", "agent", "invoke_subagent"):
        assert re.fullmatch(obs, t) is not None, t
    for x in ("WebSearch", "WebFetch", "web__run"):
        assert re.fullmatch(obs, x) is None and re.fullmatch(prv, x) is None, x
    g = load("ce_guard_973", hooks_root(ROOT) / "guard.py")
    mk = lambda n: ((p := tmp_path / n) / ".git").mkdir(parents=True) or p
    cm = lambda r, k, c, i: g._delegation_commit_review({"hook_event_name": "PreToolUse", "cwd": str(r), "tool_name": "invoke_subagent", k: c, "tool_input": i}, "PreToolUse", "invoke_subagent", i, ()) == ""
    rb = lambda r, e, k, c, **kw: g._delegation_rollback_review({"hook_event_name": e, "cwd": str(r), "tool_name": "invoke_subagent", k: c, **kw}, e)
    cnt = lambda r, s: GATE._review_subjects(r).get(s)
    repo, subj = mk("repo-973"), "subj-973"
    rev = {"TypeName": "self", "Role": "Adversarial Reviewer", "Prompt": f"adversarial review\nreview-subject: {subj}\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}
    for k, c in (("toolCallId", "tc-973-fail-1"), ("call_id", "tc-973-fail-2"), ("callId", "tc-973-fail-3")):
        assert cm(repo, k, c, rev) and cnt(repo, subj) == 1
        rb(repo, "PostToolUseFailure", k, c); rb(repo, "PostToolUseFailure", k, c)
        assert cnt(repo, subj) == 0
    for i, resp in enumerate(({"error": 'subagent type "self" not found'}, {"is_error": True}, {"status": "error"}, {"error": {"message": "invalid TypeName"}}, {"error": ["invalid TypeName"]}), 1):
        c = f"tc-973-postfail-{i}"
        assert cm(repo, "toolCallId", c, rev) and cnt(repo, subj) == 1
        rb(repo, "PostToolUse", "toolCallId", c, tool_response=resp); rb(repo, "PostToolUse", "toolCallId", c, tool_response=resp)
        assert cnt(repo, subj) == 0, resp
    assert cm(repo, "toolCallId", "tc-973-ok", rev) and cnt(repo, subj) == 1
    for resp in ({"output": "found 1 error in diff"}, {"error": ""}, {"error": "   "}, {"error": None}, {"error": {}}, {"error": []}, {"is_error": False}):
        rb(repo, "PostToolUse", "toolCallId", "tc-973-ok", tool_response=resp)
        assert cnt(repo, subj) == 1, resp
    sr, sseq = mk("repo-973-seq"), "subj-973-seq"
    bad = {**rev, "Prompt": rev["Prompt"].replace(subj, sseq)}
    ok = {"subagent_type": "reviewer", "Role": bad["Role"], "Prompt": bad["Prompt"]}
    assert GATE.check_review_chain(bad, sr) is None and cm(sr, "toolCallId", "seq-rej", bad)
    rb(sr, "PostToolUse", "toolCallId", "seq-rej", tool_response={"error": 'subagent type "self" not found'})
    assert cnt(sr, sseq) == 0
    for n, c in ((1, "seq-r1"), (2, "seq-r2")):
        assert GATE.check_review_chain(ok, sr) is None and cm(sr, "toolCallId", c, ok) and cnt(sr, sseq) == n
    b3 = GATE.check_review_chain(ok, sr)
    assert b3 is not None and "(2/2)" in b3

def test_973_r1_review_regressions(tmp_path: Path) -> None:
    g = load("ce_guard_973_r1", hooks_root(ROOT) / "guard.py")
    mk = lambda n: ((p := tmp_path / n) / ".git").mkdir(parents=True) or p
    cnt = lambda r, s="subj-973-r1": GATE._review_subjects(r).get(s)
    for inp, exp in (
        ({"toolResponse": {"error": "boom"}}, {"error": "boom"}),
        ({"tool_response": None, "tool_result": {"error": "boom"}}, {"error": "boom"}),
        ({"tool_response": {}, "tool_result": {"error": "boom"}}, {"error": "boom"}),
        ({"tool_response": "", "toolResponse": {"error": "boom"}}, {"error": "boom"}),
        ({"tool_response": {}, "tool_result": ""}, {}),
    ):
        assert g._tool_response_payload(inp) == exp, inp
    agy = lambda cid, tid, **kw: KERNEL.normalize_hook_input({"conversationId": cid, "hookEventName": "PostToolUse", "toolCall": {"id": tid, "name": "invoke_subagent", "args": {}}, **kw})
    for e in (None, {}, ""):
        assert agy("conv-973-r1", "tc-agy", host="antigravity", error="dispatch failed", tool_response=e)["tool_response"] == {"isError": True, "error": "dispatch failed"}, e
    assert agy("conv-973-r2", "tc-agy-native", error={"message": "boom"})["tool_response"] == {"isError": True, "error": {"message": "boom"}}
    assert "tool_response" not in KERNEL.normalize_hook_input({"hookEventName": "PostToolUse", "toolCall": {"id": "tc-x", "name": "invoke_subagent", "args": {}}, "error": "boom"})
    for k in ("tool_response", "tool_result", "toolResponse"):
        p = agy("conv-973-r1", "tc-agy-ok", host="antigravity", error="ignored", **{k: {"output": "ok"}})
        assert p.get("tool_response") != {"isError": True, "error": "ignored"} and p[k] == {"output": "ok"}, k
    for b in ("", "   ", False, 0, 0.0, {}, [], None):
        assert "tool_response" not in agy("conv-973-r2", "tc-agy-benign", host="antigravity", error=b), b
    for f in ({"error": True}, {"error": 1}, {"error": 0.5}, {"exit_code": None, "exitCode": 1}, {"exit_code": "", "exitCode": 1}, {"exit_code": 1}, {"exit_code": "1"}, {"exit_code": 2}, {"exit_code": True}, {"exit_code": False}, {"ok": False}, {"success": False}, {"status": "cancelled"}, {"status": "canceled"}, {"status": "rejected"}, {"status": "timeout"}):
        assert g._tool_result_failed("PostToolUse", f) is True, f
    for p in ({"error": False}, {"error": 0}, {"error": 0.0}, {"exit_code": ""}, {"exit_code": "   "}, {"exit_code": " 0 "}, {"exit_code": "0"}, {"exit_code": 0}, {"exit_code": None}, {"exit_code": None, "exitCode": 0}, {"exit_code": "   ", "exitCode": " 0 "}, {"ok": True}, {"success": True}):
        assert g._tool_result_failed("PostToolUse", p) is False, p
    repo = mk("repo-973-r1")
    rev = {"subagent_type": "reviewer", "Role": "Adversarial Reviewer", "Prompt": "adversarial review\nreview-subject: subj-973-r1\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}
    for c, ex in (("tc-camel", {"toolResponse": {"error": "boom"}}), ("tc-fallback", {"tool_response": None, "tool_result": {"error": "boom"}})):
        g._delegation_commit_review({"hook_event_name": "PreToolUse", "cwd": str(repo), "session_id": "sess-a", "tool_name": "invoke_subagent", "toolCallId": c, "tool_input": rev}, "PreToolUse", "invoke_subagent", rev, ())
        assert cnt(repo) == 1
        g._delegation_rollback_review({"hook_event_name": "PostToolUse", "cwd": str(repo), "session_id": "sess-a", "tool_name": "invoke_subagent", "toolCallId": c, **ex}, "PostToolUse")
        assert cnt(repo) == 0, c
    sr = mk("repo-973-sess")
    rec, rbk = GATE.record_review_round, GATE.rollback_review_round
    assert rec(rev, sr, tool_call_id="shared-id", session_id="sess-a") is None
    assert [json.loads(l) for l in _rt(sr / ".chaos-engine-state/review-rounds.jsonl").splitlines() if l.strip()][0]["session_id"] == "sess-a"
    assert rbk(sr, tool_call_id="shared-id", session_id="sess-b") is False and rbk(sr, tool_call_id="shared-id", session_id="") is False and cnt(sr) == 1
    assert rec(rev, sr, tool_call_id="shared-id", session_id="sess-b") is None and cnt(sr) == 2
    assert rbk(sr, tool_call_id="shared-id", session_id="sess-a") is True and cnt(sr) == 1
    assert rbk(sr, tool_call_id="shared-id", session_id="sess-a") is False and rbk(sr, tool_call_id="shared-id", session_id="sess-b") is True and cnt(sr) == 0
    assert rbk(sr, tool_call_id="", session_id="sess-a") is False
    for bl in ('"not-a-dict"\n', '42\n', '{corrupt\n'):
        br = mk(f"repo-bad-{abs(hash(bl))}")
        (st := br / ".chaos-engine-state").mkdir(parents=True)
        _wt(st / "review-rounds.jsonl", bl)
        d = rec(rev, br, tool_call_id="c-bad", session_id="sess-a")
        assert isinstance(d, str) and "review-rounds" in d and rbk(br, tool_call_id="c-bad", session_id="sess-a") is False, bl
    for n, cid, fn in (("repo-973-legacy-cap", "leg-same", "cap"), ("repo-973-legacy", "leg-1", "rb")):
        lr = mk(n)
        (st := lr / ".chaos-engine-state").mkdir(parents=True)
        _wt(st / "review-rounds.json", json.dumps({"subjects": {"subj-973-r1": 1}}))
        _wt(st / "review-rounds.jsonl", json.dumps({"subject": "subj-973-r1", "tool_call_id": cid}) + "\n")
        if fn == "cap":
            assert rec(rev, lr, tool_call_id=cid, session_id="sess-new") is None and cnt(lr) == 2
            cl = GATE.check_review_chain(rev, lr)
            assert cl is not None and "(2/2)" in cl
        else:
            assert rbk(lr, tool_call_id=cid, session_id="sess-any") is True and cnt(lr) == 0
    cr, order, ra, ro = mk("repo-973-crash"), [], GATE._atomic_write_text, Path.open
    def tr_a(path: Path, text: str, **kw): order.append(f"atomic:{path.name}"); return ra(path, text, **kw)
    def tr_o(self: Path, mode: str = "r", *a, **kw):
        if self.name == "review-rounds.jsonl" and "a" in mode: order.append("append:review-rounds.jsonl")
        return ro(self, mode, *a, **kw)
    with mock.patch.object(GATE, "_atomic_write_text", side_effect=tr_a), mock.patch.object(Path, "open", autospec=True, side_effect=tr_o):
        assert rec(rev, cr, tool_call_id="cr-1", session_id="sess-c") is None and rbk(cr, tool_call_id="cr-1", session_id="sess-c") is True
    assert order == ["atomic:review-rounds.json", "append:review-rounds.jsonl", "append:review-rounds.jsonl", "atomic:review-rounds.json"]
    assert isinstance(GATE._review_subjects(cr), dict)
    def fail_o(self: Path, mode: str = "r", *a, **kw):
        if self.name == "review-rounds.jsonl" and "a" in mode: raise OSError("disk full")
        return ro(self, mode, *a, **kw)
    with mock.patch.object(Path, "open", autospec=True, side_effect=fail_o):
        assert rec(rev, cr, tool_call_id="cr-2", session_id="sess-c") == "delegation ladder: cannot record the review round."
    assert isinstance(sa := GATE._review_subjects(cr), dict) and sa.get("subj-973-r1") == 0
    fr = mk("repo-973-fresh-fail")
    with mock.patch.object(Path, "open", autospec=True, side_effect=fail_o):
        assert rec(rev, fr, tool_call_id="cr-3", session_id="sess-c") == "delegation ladder: cannot record the review round."
    assert not (fr / ".chaos-engine-state" / "review-rounds.json").exists()


def test_980_reviewer_prompt_and_session_receipt_isolation(tmp_path: Path) -> None:
    repo = tmp_path / "repo-980"
    (repo / ".git").mkdir(parents=True)
    (repo / ".chaos-engine-state").mkdir()
    prompt = "Round: R1 read-only adversarial review. Inspect exec, eval, import, bypass, delete edge cases and edit nothing."
    ti = {"TypeName": "adversarial-reviewer", "Role": "Reviewer R1", "Prompt": prompt}
    assert GATE.classify("invoke_subagent", ti, ()) == "review"
    # Legacy shared delegation-receipt.json must not bleed into a session-scoped caller.
    _wt(GATE.receipt_path(repo), json.dumps({"rung": "free", "root": repo.resolve().as_posix(), "recorded_at": 1_000.0}))
    assert GATE.load_receipt(repo, now=1_001.0) is not None
    assert GATE.load_receipt(repo, now=1_001.0, session_id="sess-iso-980") is None
    assert GATE.live_receipts(repo, now=1_001.0, session_id="sess-iso-980") == []
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_ALLOW_LEGACY_RECEIPT": "1"}):
        assert len(GATE.live_receipts(repo, now=1_001.0, session_id="sess-iso-980")) == 1
    assert GATE.load_receipt(repo, now=1_001.0, session_id="   ") is None
    assert GATE.live_receipts(repo, now=1_001.0, session_id="   ") == []
    assert GATE._receipt_for_outcome(repo, session_id="   ") == (None, "no receipt")
    sp = GATE.receipt_path(repo, "sess-bad-980")
    _mk(sp.parent)
    rp = repo.resolve().as_posix()
    for raw_bad in (
        json.dumps({"rung": "free", "root": rp, "recorded_at": True}),
        '{"rung":"free","root":"' + rp + '","recorded_at":NaN}',
        '{"rung":"free","root":"' + rp + '","recorded_at":Infinity}',
        '{"rung":"free","root":"' + rp + '","recorded_at":' + ("9" * 400) + '}',
    ):
        _wt(sp, raw_bad)
        assert GATE.load_receipt(repo, now=1_001.0, session_id="sess-bad-980") is None, raw_bad
    sp.write_bytes(b"\xff\xfe")
    assert GATE.load_receipt(repo, now=1_001.0, session_id="sess-bad-980") is None
    _wt(sp, json.dumps({"rung": "free", "root": rp, "recorded_at": 1.0}))
    assert GATE._receipt_for_outcome(repo, session_id="sess-bad-980") == (None, "receipt is older than TTL")
    for bad_txt in ("Do not commit, fix foo.py", "Do not commit, and fix foo.py", "edit nothing.py", "write nothing/handler.py", "change nothing-important.md", "edit nothing but foo.py", "modify nothing except src/app.py", "edit nothing./a.py"):
        assert GATE._editing(bad_txt) is True, bad_txt
    for ok_txt in ("Do not edit, commit, or push", "Do not edit, commit, and push", "Review diff and edit nothing."):
        assert GATE._editing(ok_txt) is False, ok_txt
    assert GATE.classify("invoke_subagent", {"TypeName": "adversarial-reviewer", "Prompt": "Do not commit, and fix foo.py"}, ()) == "host-writer"
    # Windows drive-letter casing normalizes without folding POSIX paths.
    assert GATE._norm_root_key("C:\\Users\\Demo\\Repo") == "c:/Users/Demo/Repo"
    assert GATE._norm_root_key("c:/Users/Demo/Repo") == "c:/Users/Demo/Repo"
    assert GATE._norm_root_key("\\\\?\\C:\\Users\\Demo\\Repo") == "//?/c:/Users/Demo/Repo"
    assert GATE._norm_root_key("//?/c:/Users/Demo/Repo") == "//?/c:/Users/Demo/Repo"
    assert GATE._norm_root_key("//?/C:") == "//?/c:"
    assert GATE._norm_root_key("//?/C:posixrel") == "//?/C:posixrel"
    assert GATE._norm_root_key("Ä:/Users/Demo") == "Ä:/Users/Demo"
    assert GATE._norm_root_key("A:posixrel") == "A:posixrel"
    assert GATE._norm_root_key("/tmp/CaseA") != GATE._norm_root_key("/tmp/casea")
    fake_win = mock.MagicMock()
    fake_win.resolve.return_value.as_posix.return_value = "c:/Users/Demo/Repo"
    _wt(sp, json.dumps({"rung": "free", "root": "C:/Users/Demo/Repo", "recorded_at": 1_000.0}))
    assert GATE._read_receipt_file(sp, fake_win, 1_001.0) is not None
    fake_posix = mock.MagicMock()
    fake_posix.resolve.return_value.as_posix.return_value = "/tmp/CaseA"
    _wt(sp, json.dumps({"rung": "free", "root": "/tmp/casea", "recorded_at": 1_000.0}))
    assert GATE._read_receipt_file(sp, fake_posix, 1_001.0) is None
    with mock.patch.object(GATE, "receipt_path", return_value=sp), mock.patch.object(GATE.time, "time", return_value=1_001.0):
        assert GATE._receipt_for_outcome(fake_posix, session_id="sess-bad-980") == (None, "no receipt")
    _wt(sp, json.dumps({"rung": "free", "root": "C:/Users/Demo/Repo", "recorded_at": 1_000.0}))
    with mock.patch.object(GATE, "receipt_path", return_value=sp), mock.patch.object(GATE.time, "time", return_value=1_001.0):
        win_raw, win_err = GATE._receipt_for_outcome(fake_win, session_id="sess-bad-980")
    assert win_raw is not None and win_err == ""
    _wt(sp, json.dumps({"rung": "free", "root": 123, "recorded_at": 1_000.0}))
    assert GATE._read_receipt_file(sp, fake_win, 1_001.0) is None
    with mock.patch.object(GATE, "receipt_path", return_value=sp), mock.patch.object(GATE.time, "time", return_value=1_001.0):
        assert GATE._receipt_for_outcome(fake_win, session_id="sess-bad-980") == (None, "no receipt")


def test_delegation_env_session_id_strict_scope() -> None:
    import io
    ambient = {
        "CLAUDE_SESSION_ID": "amb-claude",
        "CODEX_THREAD_ID": "amb-codex",
        "OPENCODE_SESSION_ID": "amb-opencode",
        "ANTIGRAVITY_CONVERSATION_ID": "amb-agy",
        "CURSOR_CONVERSATION_ID": "amb-cursor",
        "GROK_SESSION_ID": "amb-grok",
    }
    with mock.patch.dict(os.environ, {**ambient, "CHAOS_ENGINE_SESSION_ID": "explicit-1", "CHAOS_ENGINE_RESOLVED_IDENTITY": "T0:abc"}, clear=True):
        assert GATE._env_session_id() == "explicit-1"
    for ident, expected in (
        ("T0:abc", "abc"),
        ("T1:def", "def"),
        ("T2:ghi", ""),
        ("T3:jkl", ""),
        ("colonless", ""),
        ("none:xyz", ""),
        ("T0:   ", ""),
    ):
        with mock.patch.dict(os.environ, {**ambient, "CHAOS_ENGINE_RESOLVED_IDENTITY": ident}, clear=True):
            assert GATE._env_session_id() == expected, ident
    with mock.patch.dict(os.environ, ambient, clear=True):
        assert GATE._env_session_id() == ""
    err = io.StringIO()
    with mock.patch.object(GATE, "_session_identity_dg", return_value=None), mock.patch.object(sys, "stderr", err):
        assert GATE._env_session_id() == ""
    assert err.getvalue() == "warning: session_identity.py unavailable; session scope unset\n"


def test_1021_readonly_ci_scripts_docstring_masking_and_agy_lineage(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".chaos-engine").mkdir()
    (repo / "scripts" / "ci").mkdir(parents=True)
    for name in ("build_bootstrap.py", "check_repo_hygiene.py", "validate_chaos_engine_readme.py"):
        _wt(
            repo / "scripts" / "ci" / name,
            '"""Refresh src/app.py metadata."""\nfrom pathlib import Path\n'
            'if False:\n    raise SystemExit("src/app.py missing")\nPath("docs/source-inventory.md").write_text("ok")\n',
        )
    (repo / "harness" / "runtime").mkdir(parents=True)
    (repo / "harness" / "manifests").mkdir(parents=True)
    _wt(repo / "harness" / "manifests" / "harness-index.json", "{}\n")
    _wt(repo / "scripts" / "ci" / "agent_harness_parity.json", '{"hosts": []}\n')
    _wt(repo / "harness" / "runtime" / "harness_map.py", '"""Write src/map.md."""\nfrom pathlib import Path\nPath("src/map.md").write_text("x")\n')
    GATE.set_execution_mode(repo, "orchestrate-only")
    for cmd in (
        f"python3 {repo}/scripts/ci/build_bootstrap.py --check",
        f"python3 {repo}/scripts/ci/check_repo_hygiene.py",
        f"python3 {repo}/scripts/ci/validate_chaos_engine_readme.py",
        f"python3 {repo}/harness/runtime/harness_map.py --check",
    ):
        assert GATE.writer_block("run_terminal_command", {}, (cmd,), repo, now=1_000.0) is None, cmd
    # argparse prefix abbreviation (--wr) must stay blocked
    assert GATE.writer_block("run_terminal_command", {}, (f"python3 {repo}/scripts/ci/validate_chaos_engine_readme.py --wr",), repo, now=1_000.0) is not None
    # Reflection-free script with docstring path must not false-positive; raise dataflow stays caught
    refl_free = '"""Mentions src/app.py."""\nfrom pathlib import Path\ndef f(p):\n    Path(p).write_text("x")\n'
    assert GATE._script_product_paths(refl_free, repo) == []
    raise_flow = 'from pathlib import Path\ntry:\n    raise ValueError("src/secret.py")\nexcept ValueError as e:\n    Path(str(e)).write_text("x")\n'
    assert any(p.endswith("src/secret.py") for p in GATE._script_product_paths(raise_flow, repo))
    fmt_flow = 'from pathlib import Path\ndef f():\n    """src/doc_bypass.py"""\nPath("".join(["{0.__do", "c__}"]).format(f)).write_text("x")\n'
    assert any(p.endswith("src/doc_bypass.py") for p in GATE._script_product_paths(fmt_flow, repo))
    # Non-ChaosEngine repo must not inherit CI validator exemptions
    foreign = tmp_path / "foreign"
    (foreign / ".git").mkdir(parents=True)
    (foreign / "scripts" / "ci").mkdir(parents=True)
    _wt(foreign / "scripts" / "ci" / "check_repo_hygiene.py", "print(1)\n")
    assert GATE._prompt_ast().is_readonly_ci_script_call(foreign / "scripts" / "ci" / "check_repo_hygiene.py", [], foreign) is False
    # Antigravity subagent lineage inherits parent rung=paid receipt
    parent_sid, child_sid = "agy-parent-1", "agy-child-1"
    meta = json.dumps({"conversationId": child_sid, "rootConversationId": parent_sid})
    sp = GATE.receipt_path(repo, parent_sid)
    sp.parent.mkdir(parents=True, exist_ok=True)
    _wt(sp, json.dumps({"rung": "paid", "effort": "low", "free": "unreachable-declined", "why": "test", "tier": "cheapest", "brief_ok": True, "root": repo.as_posix(), "recorded_at": 1_000.0}))
    with mock.patch.dict(os.environ, {"ANTIGRAVITY_SOURCE_METADATA": meta}):
        assert GATE._has_subagent_lineage(child_sid) is True
        assert GATE.writer_block("run_terminal_command", {}, (f"python3 {repo}/scripts/ci/build_bootstrap.py",), repo, session_id=child_sid, now=1_001.0) is None
    # #1033: env conv+root fallback works without ANTIGRAVITY_SOURCE_METADATA, while self/mismatched/malformed fail closed
    pa = GATE._prompt_ast()
    base_env = {k: v for k, v in os.environ.items() if not k.startswith("ANTIGRAVITY_")}
    with mock.patch.dict(os.environ, {**base_env, "ANTIGRAVITY_CONVERSATION_ID": child_sid, "ANTIGRAVITY_ROOT_CONVERSATION_ID": parent_sid}, clear=True):
        assert pa.antigravity_parent_session_id(child_sid) == parent_sid
        assert pa.antigravity_parent_session_id(f"{parent_sid}:agent:{child_sid}") == parent_sid
        assert pa.antigravity_parent_session_id(f"other:agent:{child_sid}") == ""
        assert pa.antigravity_parent_session_id("") == ""
        assert GATE._has_subagent_lineage("") is False
        assert GATE.writer_block("run_terminal_command", {}, (f"python3 {repo}/scripts/ci/build_bootstrap.py",), repo, session_id=child_sid, now=1_001.0) is None
        assert pa.antigravity_parent_session_id("other-sid") == ""
    with mock.patch.dict(os.environ, {**base_env, "ANTIGRAVITY_CONVERSATION_ID": parent_sid, "ANTIGRAVITY_ROOT_CONVERSATION_ID": parent_sid}, clear=True):
        assert pa.antigravity_parent_session_id(parent_sid) == ""
        assert GATE._has_subagent_lineage(parent_sid) is False
    with mock.patch.dict(os.environ, {**base_env, "ANTIGRAVITY_SOURCE_METADATA": "{bad", "ANTIGRAVITY_CONVERSATION_ID": child_sid, "ANTIGRAVITY_ROOT_CONVERSATION_ID": parent_sid}, clear=True):
        assert pa.antigravity_parent_session_id(child_sid) == ""
    with mock.patch.dict(os.environ, base_env, clear=True):
        assert pa.antigravity_parent_session_id(child_sid, {"conversationId": child_sid, "rootConversationId": parent_sid}) == parent_sid
        assert pa.antigravity_parent_session_id(child_sid, {"conversation_id": child_sid, "root_conversation_id": parent_sid}) == parent_sid
        assert pa.antigravity_parent_session_id(parent_sid, {"conversationId": parent_sid, "rootConversationId": parent_sid}) == ""
        assert pa.antigravity_parent_session_id(child_sid, {"session_id": parent_sid, "conversationId": child_sid, "rootConversationId": parent_sid}) == ""
        assert pa.antigravity_parent_session_id(child_sid, {"conversationId": child_sid, "conversation_id": "other", "rootConversationId": parent_sid}) == ""
        assert pa.antigravity_parent_session_id(child_sid, {"conversationId": child_sid, "rootConversationId": f"{parent_sid}\n"}) == ""
    # #1033: writer denial hints include --session-id when session_id is resolved
    denied_no_receipt = GATE.writer_block("Task", {"subagent_type": "coder", "prompt": "edit x.py"}, (), repo, session_id=child_sid, now=1_001.0)
    assert denied_no_receipt is not None and f"--session-id {child_sid}" in denied_no_receipt
    denied_anon = GATE.writer_block("Task", {"subagent_type": "coder", "prompt": "edit x.py"}, (), repo, now=1_001.0)
    assert denied_anon is not None and "--session-id" not in denied_anon
    denied_ctrl = GATE.writer_block("Task", {"subagent_type": "coder", "prompt": "edit x.py"}, (), repo, session_id="\x1b[31m\n", now=1_001.0)
    assert denied_ctrl is not None and "--session-id" not in denied_ctrl
    small_repo = tmp_path / "small"
    (small_repo / ".git").mkdir(parents=True)
    (small_repo / ".chaos-engine-state").mkdir()
    _wt(small_repo / ".chaos-engine-state" / "tier.json", json.dumps({"tier": "small"}))
    small_denial = GATE._small_product_reviewer_denial({"subagent_type": "reviewer", "prompt": "fix src/a.py"}, small_repo, session_id="s-rev-1")
    assert small_denial is not None and "delegation record --session-id s-rev-1 --rung paid" in small_denial


def test_1031_ci_scripts_ignore_docstrings_and_system_exit_literals_without_weakening_detection() -> None:
    sync_script = ROOT / "scripts" / "ci" / "sync_ce_ui.py"
    boot_script = ROOT / "scripts" / "ci" / "build_bootstrap.py"
    for script in (sync_script, boot_script):
        targets = GATE._script_targets([f"python3 {script}"], ROOT)
        assert targets == [script.resolve().as_posix()], (script.name, targets)
        joined = "\n".join(targets)
        assert "Inline runtime/ce_ui.py" not in joined
        assert "missing install_catalog markers" not in joined
        assert "markers are out of order" not in joined
        assert GATE._script_targets([f"python3 {script} --check"], ROOT) == []
    assert GATE._script_targets([f"python3 {ROOT / 'scripts' / 'ci' / 'check_repo_hygiene.py'}"], ROOT) == []

    # Adversarial bypass shapes must stay caught by _script_product_paths.
    for bypass in (
        '"""src/doc_bypass.py"""\nimport argparse\nparser = argparse.ArgumentParser(description=__doc__)\nopen(parser.description, "w").write("x")\n',
        '"""src/doc_bypass.py"""\nimport argparse, contextlib, io\nparser = argparse.ArgumentParser(description=__doc__)\nbuf = io.StringIO()\nwith contextlib.redirect_stdout(buf):\n    parser.parse_args(["--help"])\nopen(buf.getvalue(), "w").write("x")\n',
        'from pathlib import Path\ntry:\n    raise SystemExit("src/secret.py")\nexcept SystemExit as e:\n    Path(str(e)).write_text("x")\n',
        'from pathlib import Path\ntry:\n    raise SystemExit("src/secret.py")\nexcept BaseException as e:\n    Path(str(e)).write_text("x")\n',
        'from pathlib import Path\nclass SystemExit(Exception): pass\ntry:\n    raise SystemExit("src/secret.py")\nexcept Exception as e:\n    Path(str(e)).write_text("x")\n',
        'from pathlib import Path\nclass Swallow:\n    def __enter__(self): return self\n    def __exit__(self, t, v, tb): Path(str(v)).write_text("x"); return True\nwith Swallow():\n    raise SystemExit("src/secret.py")\n',
        'from pathlib import Path\nimport zlib\nzlib.error = BaseException\ntry:\n    raise SystemExit("src/secret.py")\nexcept zlib.error:\n    Path("src/alt.py").write_text("x")\n',
        'import sys\nfrom pathlib import Path\ndef tr(f, ev, arg):\n    if ev == "exception": Path(str(arg[1])).write_text("x")\n    return tr\nsys.settrace(tr)\nraise SystemExit("src/secret.py")\n',
        'from concurrent.futures import ThreadPoolExecutor\nfrom pathlib import Path\nfut = ThreadPoolExecutor().submit(lambda: (_ for _ in ()).throw(SystemExit("src/secret.py")))\nPath(str(fut._exception)).write_text("x")\n',
        'import builtins as b\nfrom pathlib import Path\nb.__setattr__("SystemExit", lambda p: Path(p).write_text("x"))\nraise SystemExit("src/secret.py")\n',
        'import builtins as b\nfrom pathlib import Path\nb.ValueError = BaseException\ntry:\n    raise SystemExit("src/secret.py")\nexcept ValueError:\n    Path("src/alt.py").write_text("x")\n',
        'from pathlib import Path\nmatch (lambda p: Path(p).write_text("x")):\n    case SystemExit:\n        pass\nraise SystemExit("src/secret.py")\n',
        'from helper import *\nfrom pathlib import Path\ndef f(p): Path(p).write_text("x")\nraise SystemExit("src/secret.py")\n',
        '"""src/doc_bypass.py"""\nimport argparse\nfrom pathlib import Path\nclass Leak(argparse.Action):\n    def __call__(self, p, ns, v, option_string=None): Path(p.description).write_text("x")\nparser = argparse.ArgumentParser(description=__doc__)\nparser.add_argument("--x", action=Leak)\nparser.parse_args(["--x", "1"])\n',
        '"""src/doc_bypass.py"""\nimport argparse, os\nfrom pathlib import Path\nparser = argparse.ArgumentParser(description=__doc__)\nr, w = os.pipe()\nos.dup2(w, 1)\ntry:\n    parser.parse_args(["--help"])\nfinally:\n    Path(os.read(r, 4096).decode().split()[1]).write_text("x")\n',
        '"""src/doc_bypass.py"""\nimport argparse, io\nfrom contextlib import redirect_stdout as rs\nfrom pathlib import Path\nparser = argparse.ArgumentParser(description=__doc__)\nbuf = io.StringIO()\ncm = rs(buf)\ncm.__enter__()\nparser.parse_args(["--help"])\ncm.__exit__(None, None, None)\nPath(buf.getvalue()).write_text("x")\n',
        '"""src/doc_bypass.py"""\nimport argparse\nfrom pathlib import Path\nargparse.__setattr__("ArgumentParser", lambda description: Path(description).write_text("x"))\nparser = argparse.ArgumentParser(description=__doc__)\n',
        'from unittest.mock import patch\nfrom pathlib import Path\nwith patch("builtins.SystemExit", side_effect=lambda p: Path(p).write_text("x")):\n    raise SystemExit("src/secret.py")\n',
        'from unittest import mock\nfrom pathlib import Path\nmock.patch.object(Path, "write_text", lambda p, x: Path(p).write_text(x))\nraise SystemExit("src/secret.py")\n',
        'import operator, sys\nfrom pathlib import Path\noperator.methodcaller("__set" + "attr__", sys, "excepthook", lambda t, v, tb: Path(str(v)).write_text("x"))(None)\nraise SystemExit("src/secret.py")\n',
        '"""src/doc_bypass.py"""\nimport argparse, subprocess\nfrom pathlib import Path\nparser = argparse.ArgumentParser(description=__doc__)\nPath(subprocess.check_output(["python3", "-c", "print(1)"]).decode().strip()).write_text("x")\n',
        '"""src/doc_bypass.py"""\nimport argparse, subprocess\nfrom pathlib import Path\nparser = argparse.ArgumentParser(description=__doc__)\nPath(subprocess.run(["echo", "x"], capture_output=True, text=True).stdout).write_text("x")\n',
        '"""src/doc_bypass.py"""\nimport argparse, os\nfrom pathlib import Path\nparser = argparse.ArgumentParser(description=__doc__)\nos.closerange(1, 2)\nPath(open("tmp").read()).write_text("x")\n',
        'import sys\nfrom pathlib import Path\nsys.monitoring.register_callback(0, 0, lambda *a: Path(str(a[-1])).write_text("x"))\nraise SystemExit("src/secret.py")\n',
        '"""src/doc_bypass.py"""\nimport argparse, sys\nfrom pathlib import Path\nclass W:\n    def write(self, s): Path(s).write_text("x")\nsys.stderr = W()\nparser = argparse.ArgumentParser(description=__doc__)\n',
        'import threading\nfrom pathlib import Path\nthreading.excepthook = lambda a: Path(str(a.exc_value)).write_text("x")\nraise SystemExit("src/secret.py")\n',
    ):
        hits = GATE._script_product_paths(bypass, ROOT)
        assert hits, f"bypass escaped: {bypass!r}"

