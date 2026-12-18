"""The delegation ladder is one router section, enforced on every hook host."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import execution_workflows_corpus, hooks_root, references_root, skills_root  # noqa: E402


def _layout_file(relative: str) -> Path:
    top, _, rest = relative.partition("/")
    if top == "references":
        return references_root(ROOT) / rest
    if top == "skills":
        return skills_root(ROOT) / rest
    return ROOT / relative

def _module_text(path: Path) -> str:
    parts = path.parent / f"{path.stem}_parts"
    chunks = [path.read_text(encoding="utf-8")]
    if parts.is_dir():
        chunks.extend(item.read_text(encoding="utf-8") for item in sorted(parts.glob("*.py")))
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
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
        return payload

    def test_host_writer_is_refused_without_a_paid_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            reason = GATE.writer_block("spawn_subagent", {"subagent_type": "chaos-engine-implementer", "prompt": "implement the fix\n\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}, (), root, now=1_000.0, )
            self.assertIn("record a receipt", reason or "")
            self._receipt(root, rung="paid", free="too-complex", effort="low")
            self.assertIsNone(GATE.writer_block("spawn_subagent", {"subagent_type": "chaos-engine-implementer", "prompt": "implement the fix\n\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}, (), root, now=1_000.0, ))

    def _brief(self, root: Path, text: str = BRIEF) -> str:
        path = root / "brief.md"
        path.write_text(text, encoding="utf-8")
        return path.resolve().as_posix()

    def test_free_opencode_requires_high_effort_and_a_free_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            brief = self._brief(root)
            self._receipt(root, brief=brief)
            blocked = GATE.writer_block("run_terminal_command", {}, (f"opencode run --variant medium --model example {brief}",), root, now=1_000.0, )
            self.assertIn("--variant high", blocked or "")
            self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (f"opencode run --variant high --model example {brief}",), root, now=1_100.0, ))

    def test_free_opencode_accepts_repo_relative_brief_path(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            brief_dir = root / ".chaos-engine-state" / "session-scratch"
            brief_dir.mkdir(parents=True)
            brief_path = brief_dir / "brief-1.md"
            brief_path.write_text(BRIEF, encoding="utf-8")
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
                self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (cmd,), root, now=1_200.0, ))
            denial = GATE.writer_block("run_terminal_command", {}, ("opencode run --variant high --model example .chaos-engine-state/session-scratch/other-brief.md",), root, now=1_300.0, )
            self.assertIsNotNone(denial)

    def test_unlabeled_host_spawns_need_a_paid_receipt(self) -> None:
        prompts = (
            ("Task", {"subagent_type": "general-purpose", "prompt": "Fix hooks/guard.py and add the regression test."}),
            ("spawn_subagent", {"prompt": "Edit hooks/delegation_gate.py so unlabeled spawns are refused."}),
            ("Task", {"prompt": "Implement the parser fix. Do not edit unrelated files."}),
            ("Agent", {"agent_type": "coder", "prompt": "change the gate"}),
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for tool, payload in prompts:
                with self.subTest(tool=tool, prompt=payload.get("prompt")):
                    reason = GATE.writer_block(tool, payload, (), root, now=1_000.0)
                    self.assertIn("record a receipt", reason or "")

    def test_read_only_spawn_is_not_a_writer(self) -> None:
        prompts = ("Read the file. Do not edit.", "Read hooks/delegation_gate.py and report whether classify returns host-writer.", "Do not change any files. Only read and report.", )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for prompt in prompts:
                with self.subTest(prompt=prompt):
                    self.assertIsNone(GATE.writer_block("spawn_subagent", {"prompt": prompt + "\n\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}, (), root, now=1_000.0, ))

    def test_a_disclaimer_does_not_hide_the_edit(self) -> None:
        prompts = (
            "Modify hooks/delegation_gate.py. Do not edit unrelated files.",
            "Refactor the parser. Do not edit unrelated files.",
            "Create the missing regression test. Do not edit unrelated files.",
            "Implement the parser fix. Do not edit unrelated files.",
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for prompt in prompts:
                with self.subTest(prompt=prompt):
                    reason = GATE.writer_block("Task", {"prompt": prompt}, (), root, now=1_000.0)
                    self.assertIn("record a receipt", reason or "")

    def test_reviewer_title_and_noun_are_review(self) -> None:
        read_only = "This is an adversarial review. Read only. Do not edit."
        described = {"subagent_type": "chaos-engine-reviewer", "description": "Review Claude hook deny fix", "prompt": read_only, }
        named = {"subagent_type": "chaos-engine-reviewer", "description": "Adversarial review of PR 290", "prompt": read_only + " Judge the impact edit.", }
        with tempfile.TemporaryDirectory() as temporary:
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
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            brief = self._brief(root)
            self._receipt(root, brief=brief)
            slipped = GATE.writer_block("run_terminal_command", {}, (f"opencode run --variant high --variant low {brief}",), root, now=1_000.0, )
            self.assertIn("--variant high", slipped or "")

    def test_mechanical_free_writer_allows_low_effort(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            brief = self._brief(root, BRIEF + "\nmechanical: true\n")
            payload = self._receipt(root, brief=brief, mechanical=True, effort="low")
            self.assertIsNone(GATE.validate(payload))
            self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (f"opencode run --variant low {brief}",), root, now=1_000.0, ))

    def test_opencode_run_help_is_not_free_writer(self) -> None:
        self.assertIsNone(GATE.classify("run_terminal_command", {}, ("opencode run --help",)))
        self.assertIsNone(GATE.classify("run_terminal_command", {}, ("opencode run -h",)))
        self.assertIsNone(GATE.classify("Bash", {"command": "opencode run --help 2>&1 | head -n 20"}, ()))
        self.assertEqual("free-writer", GATE.classify("run_terminal_command", {}, ('opencode run --help "edit foo.py"',)), )
        self.assertEqual("free-writer", GATE.classify("run_terminal_command", {}, ("opencode run --help && opencode run --variant high brief.md",), ), )

    def test_substitution_before_opencode_help_is_a_free_writer(self) -> None:
        for command in ('X=$(opencode run -m foo "edit") opencode run --help', '$(opencode run --model free "edit file") opencode run --help', ):
            with self.subTest(command=command):
                self.assertEqual("free-writer", GATE.classify("run_terminal_command", {}, (command,)), )
        self.assertIsNone(GATE.classify("run_terminal_command", {}, ("FOO=1 opencode run --help",)), )

    def test_paid_receipt_with_valid_brief_allows_subagent_direct_edit(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            brief = self._brief(root)
            self._receipt(root, rung="paid", free="too-complex", effort="low", brief=brief, brief_ok=True)
            denied_main = GATE.writer_block("edit_file", {"path": "hooks/guard.py"}, (), root, now=1_000.0)
            self.assertIsNone(denied_main)
            self.assertIsNone(GATE.writer_block("edit_file", {"path": "hooks/guard.py"}, (), root, now=1_000.0, is_subagent=True, ))
            self._receipt(root, rung="free", free="selected", effort="high", brief=brief, brief_ok=True)
            denied = GATE.writer_block("edit_file", {"path": "hooks/guard.py"}, (), root, now=1_000.0)
            self.assertIn("rung=direct", denied or "")

    def test_dispatch_carries_the_receipt_brief(self) -> None:
        dispatch = load("ce_dispatch_brief_test", skills_root(ROOT) / "local-agency" / "scripts" / "dispatch.py", )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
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
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            GATE.set_execution_mode(root, "orchestrated")
            reason = GATE.writer_block("Write", {"path": "rules/operation_boundary.py"}, (), root, now=1_000.0)
            self.assertIn("rung=direct", reason or "")
            for tool in ("write_to_file", "replace_file_content", "multi_replace_file_content", "create_file", "replace_string_in_file", ):
                with self.subTest(tool=tool):
                    missed = GATE.writer_block(tool, {"path": "rules/operation_boundary.py"}, (), root, now=1_000.0)
                    self.assertIn("rung=direct", missed or "")
            self._receipt(root, rung="direct", free="not-applicable", effort="low", brief_ok=True)
            self.assertIsNone(GATE.writer_block("Edit", {"path": "rules/operation_boundary.py"}, (), root, now=1_000.0))

    def test_outside_repo_edit_needs_no_direct_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            GATE.set_execution_mode(root, "orchestrated")
            scratch = Path("/tmp/ce-scratch-496")
            scratch.mkdir(exist_ok=True)
            reason = GATE.writer_block("Write", {"file_path": str(scratch / "note.md"), "content": "hi"}, (), root, now=1_000.0)
            self.assertIsNone(reason)
            inside_reason = GATE.writer_block("Write", {"path": "app.py"}, (), root, now=1_000.0)
            self.assertIn("rung=direct", inside_reason or "")

    def test_paid_receipt_accepts_owner_approved_free_value(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            brief_path = self._brief(root)
            result = GATE.main(["record", "--root", str(root), "--rung", "paid", "--free", "owner-approved", "--effort", "low", "--brief", brief_path, "--why", "owner approved paid reviewer"])
            self.assertEqual(result, 0)

    def test_orchestrator_may_write_a_brief_without_rung_direct(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            state = root / ".chaos-engine-state"
            state.mkdir()
            GATE.set_execution_mode(root, "orchestrated")
            master = state / "mega-brief.md"
            master.write_text(BRIEF, encoding="utf-8")
            allowed = ({"file_path": ".ce-brief.md"}, {"path": str(master)}, {"target_file": ".chaos-engine-state/mega-brief.md"}, )
            for tool_input in allowed:
                with self.subTest(receipt="none", tool_input=tool_input):
                    self.assertIsNone(GATE.writer_block("search_replace", tool_input, (), root, now=1_000.0))
            denied = GATE.writer_block("search_replace", {"file_path": "hooks/guard.py"}, (), root, now=1_000.0)
            self.assertIn("rung=direct", denied or "")
            brief = self._brief(root)
            self._receipt(root, brief=brief)
            self.assertIsNone(GATE.writer_block("search_replace", {"file_path": brief}, (), root, now=1_000.0))
            self.assertIsNone(GATE.writer_block("Write", {"file_path": ".ce-brief.md"}, (), root, now=1_000.0))
            product = GATE.writer_block("search_replace", {"file_path": "rules/operation_boundary.py"}, (), root, now=1_000.0, )
            self.assertIn("rung=direct", product or "")
            mixed = GATE.writer_block("search_replace", {"file_path": ".ce-brief.md", "path": "hooks/guard.py"}, (), root, now=1_000.0, )
            self.assertIn("rung=direct", mixed or "")
            unnamed = GATE.writer_block("search_replace", {}, (), root, now=1_000.0)
            self.assertIn("rung=direct", unnamed or "")
            escaped = GATE.writer_block("search_replace", {"file_path": ".chaos-engine-state/../docs/api-brief.md"}, (), root, now=1_000.0, )
            self.assertIn("rung=direct", escaped or "")

    def test_free_receipt_is_bound_to_its_brief_and_variant(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            brief = self._brief(root)
            self._receipt(root, brief=brief)
            unrelated = GATE.writer_block("run_terminal_command", {}, ("opencode run --variant high --prompt other",), root, now=1_000.0, )
            self.assertIn("brief file", unrelated or "")
            low = GATE.writer_block("run_terminal_command", {}, (f"dispatch.py argv --variant low {brief}",), root, now=1_000.0, )
            self.assertIn("--variant high", low or "")
            self._receipt(root, brief=brief, mechanical=True, effort="medium")
            medium = GATE.writer_block("run_terminal_command", {}, (f"opencode run --variant medium {brief}",), root, now=1_000.0, )
            self.assertIn("mechanical", medium or "")

    def test_reviewer_spawn_is_not_a_writer(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertIsNone(GATE.writer_block("spawn_subagent", {"subagent_type": "chaos-engine-reviewer", "prompt": "adversarial review\n\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}, (), root, now=1_000.0, ))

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
        self.assertIn('is_subagent=bool(event.get("agent_id") or event.get("agentId"))', guard, )
        matchers = json.loads((hooks_root(ROOT) / "matchers.json").read_text(encoding="utf-8"))
        preventive = " ".join(matchers["preventive"])
        for tool in ("spawn_subagent", "spawn_agent", "Task", "run_terminal_command", "Bash", "search_replace"):
            with self.subTest(tool=tool):
                self.assertIn(tool, preventive)

    def test_hookless_clients_receive_the_same_ladder(self) -> None:
        entry = (references_root(ROOT) / "bot-entry.md").read_text(encoding="utf-8")
        self.assertIn("Grok Bot", entry)
        self.assertIn("OpenBot", entry)
        self.assertIn("delegation ladder", entry.casefold())
        lifecycle = (hooks_root(ROOT) / "lifecycle.py").read_text(encoding="utf-8")
        self.assertIn("Delegation ladder:", lifecycle)
        dispatch = (skills_root(ROOT) / "local-agency" / "scripts" / "dispatch.py").read_text(encoding="utf-8")
        self.assertIn("_free_writer_block", dispatch)

    def test_ladder_prose_has_one_source(self) -> None:
        skill = (skills_root(ROOT) / "chaos-engine" / "SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(1, skill.count("### Delegation ladder"))
        self.assertIn("highest available reasoning effort", skill)
        for relative in ("references/execution-workflows.md", "references/roles.md", "skills/local-agency/SKILL.md", "skills/local-runtimes/SKILL.md", "docs/guides/local-agency.md", ):
            if relative == "references/execution-workflows.md":
                body = execution_workflows_corpus(ROOT)
            else:
                body = _layout_file(relative).read_text(encoding="utf-8")
            with self.subTest(path=relative):
                self.assertNotIn("highest available reasoning effort", body)
                self.assertIn("delegation ladder", body.casefold())

    def test_runtime_failure_prose_follows_the_ladder(self) -> None:
        paths = ("skills/local-runtimes/references/freetoken.md", "skills/local-runtimes/references/omniroute.md", "skills/local-runtimes/references/local-openai-compat.md", "skills/local-agency/scripts/dispatch.py", )
        for relative in paths:
            body = _layout_file(relative).read_text(encoding="utf-8")
            with self.subTest(path=relative):
                self.assertNotIn("native implementer", body)
                self.assertNotIn("session agents", body)
                self.assertIn("delegation ladder", body.casefold())

    def test_a_quoted_mention_is_not_a_free_writer(self) -> None:
        mentioned = "python3 -c 'print(\"opencode run\")'"
        self.assertIsNone(GATE.classify("run_terminal_command", {}, (mentioned,)))
        self.assertEqual("free-writer", GATE.classify("run_terminal_command", {}, ("opencode run --variant high",)), )

    def _review(self, root: Path, prompt: str) -> str | None:
        return GATE.writer_block("spawn_subagent", {"subagent_type": "chaos-engine-reviewer", "prompt": prompt + "\n\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}, (), root, now=1_000.0, )

    def test_a_third_adversarial_review_of_one_subject_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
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
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            prompt = "Read-only adversarial review. Do not edit."
            self.assertIsNone(self._review(root, prompt))
            self.assertIsNone(self._review(root, prompt))
            denied = self._review(root, prompt)
            self.assertIn("unscoped", denied or "")
            self.assertIn("review-subject", denied or "")

    def test_a_worktree_path_in_the_prompt_is_its_own_subject(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-b", "ChaosEngine/sample"], cwd=repo, check=True, capture_output=True, )
            prompt = f"Read-only adversarial review. Do not edit. Look at {repo}"
            self.assertIsNone(self._review(root, prompt))
            self.assertIsNone(self._review(root, prompt))
            denied = self._review(root, prompt)
            self.assertIn("ChaosEngine/sample", denied or "")

    def test_the_review_chain_is_in_the_router_and_the_cycle(self) -> None:
        skill = (skills_root(ROOT) / "chaos-engine" / "SKILL.md").read_text(encoding="utf-8")
        cycle = (references_root(ROOT) / "delivery-cycle.md").read_text(encoding="utf-8")
        delegation = execution_workflows_corpus(ROOT)
        self.assertIn("The gate refuses another.", skill)
        self.assertIn("A second failed review ends the chain", skill)
        self.assertIn("PDCA cap is 3, not a quota", skill)
        self.assertIn("The gate refuses a third.", cycle)
        self.assertIn("MAX = MIN", cycle)
        self.assertIn("at most 3", cycle)
        self.assertNotIn("both reviews repeat", delegation)
        self.assertIn("does not repeat both reviews", delegation)


    def _review(self, root: Path, prompt: str) -> str | None:
        return GATE.writer_block("spawn_subagent", {"subagent_type": "chaos-engine-reviewer", "prompt": prompt + "\n\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}, (), root, now=1_000.0, )

    def test_a_third_adversarial_review_of_one_subject_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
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
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            prompt = "Read-only adversarial review. Do not edit."
            self.assertIsNone(self._review(root, prompt))
            self.assertIsNone(self._review(root, prompt))
            denied = self._review(root, prompt)
            self.assertIn("unscoped", denied or "")
            self.assertIn("review-subject", denied or "")

    def test_a_worktree_path_in_the_prompt_is_its_own_subject(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repo = root / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-b", "ChaosEngine/sample"], cwd=repo, check=True, capture_output=True, )
            prompt = f"Read-only adversarial review. Do not edit. Look at {repo}"
            self.assertIsNone(self._review(root, prompt))
            self.assertIsNone(self._review(root, prompt))
            denied = self._review(root, prompt)
            self.assertIn("ChaosEngine/sample", denied or "")

    def test_downstream_pretooluse_denial_does_not_consume_review_round(self) -> None:
        guard = load("ce_guard_review_chain_test", hooks_root(ROOT) / "guard.py")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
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
            saved = json.loads(rounds_file.read_text(encoding="utf-8"))
            self.assertEqual(1, saved["subjects"]["ChaosEngine/downstream"])

    def test_owner_session_lift_via_receipt_and_env(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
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
        skill = (skills_root(ROOT) / "chaos-engine" / "SKILL.md").read_text(encoding="utf-8")
        cycle = (references_root(ROOT) / "delivery-cycle.md").read_text(encoding="utf-8")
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
        for prompt in ("`review-subject: ChaosEngine/foo`", "review-subject: ChaosEngine/foo.", "review-subject: ChaosEngine/foo,", "review-subject: ChaosEngine/foo)", ):
            with self.subTest(prompt=prompt):
                self.assertEqual("ChaosEngine/foo", GATE.review_subject({"prompt": prompt}, root), )

    def test_windows_cwd_and_drive_path_are_review_subjects(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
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

            with (mock.patch.object(Path, "is_dir", is_dir), mock.patch.object(Path, "exists", exists), mock.patch.object(GATE, "_git_branch", return_value="ChaosEngine/winwt"), ):
                self.assertEqual("ChaosEngine/winwt", GATE.review_subject({"cwd": "C:/repo"}, root), )
                self.assertEqual("ChaosEngine/winwt", GATE.review_subject({"directory": "C:\\repo"}, root), )
                self.assertEqual("ChaosEngine/winwt", GATE.review_subject({"prompt": "Read-only adversarial review. Do not edit. Look at C:/repo/wt"}, root, ), )
                self.assertEqual("ChaosEngine/winwt", GATE.review_subject({"prompt": "Read-only adversarial review. Do not edit. Look at C:\\repo\\wt"}, root, ), )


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
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
        return payload

    def test_repair_receipt_allows_edit_when_path_in_files_list(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            self._direct_receipt_with_files(root, ["rules/operation_boundary.py"])
            self.assertIsNone(GATE.writer_block("Edit", {"path": "rules/operation_boundary.py"}, (), root, now=1_000.0))

    def test_repair_receipt_denies_edit_when_path_not_in_files_list(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            self._direct_receipt_with_files(root, ["rules/operation_boundary.py"])
            denied = GATE.writer_block("Edit", {"path": "hooks/guard.py"}, (), root, now=1_000.0)
            self.assertIsNotNone(denied)
            self.assertIn("rung=direct", denied or "")

    def test_repair_receipt_allows_any_path_when_files_is_empty(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            self._direct_receipt_with_files(root, [])
            self.assertIsNone(GATE.writer_block("Edit", {"path": "hooks/guard.py"}, (), root, now=1_000.0))

    def test_repair_receipt_allows_multiple_paths_in_files_list(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            self._direct_receipt_with_files(root, ["rules/operation_boundary.py", "hooks/guard.py"])
            self.assertIsNone(GATE.writer_block("Edit", {"path": "rules/operation_boundary.py"}, (), root, now=1_000.0))
            self.assertIsNone(GATE.writer_block("Edit", {"path": "hooks/guard.py"}, (), root, now=1_000.0))
            denied = GATE.writer_block("Edit", {"path": "app.py"}, (), root, now=1_000.0)
            self.assertIsNotNone(denied)

    def test_repair_receipt_denies_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            GATE.set_execution_mode(root, "orchestrated")
            denied = GATE.writer_block("Edit", {"path": "rules/operation_boundary.py"}, (), root, now=1_000.0)
            self.assertIsNotNone(denied)
            self.assertIn("rung=direct", denied or "")

    def test_repair_receipt_with_invalid_validate_still_denies(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            payload = {"rung": "direct", "effort": "low", "free": "not-applicable", "why": "", "files": ["rules/operation_boundary.py"], "root": root.resolve().as_posix(), "recorded_at": 1_000.0, }
            path = GATE.receipt_path(root)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload), encoding="utf-8")
            denied = GATE.writer_block("Edit", {"path": "rules/operation_boundary.py"}, (), root, now=1_000.0)
            self.assertIsNotNone(denied)


def _mark_project(root: Path) -> None:
    skill = root / "skills" / "chaos-engine"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("x", encoding="utf-8")


def _delegate_rows(root: Path) -> list[tuple[Path, dict]]:
    directory = root / ".chaos-engine-state" / "delegation-receipts"
    rows: list[tuple[Path, dict]] = []
    if not directory.is_dir():
        return rows
    for path in sorted(directory.glob("*.json")):
        rows.append((path, json.loads(path.read_text(encoding="utf-8"))))
    return rows


class DelegateReceiptsTest(unittest.TestCase):
    def test_free_and_paid_receipts_stay_live_on_one_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _mark_project(root)
            free_brief = root / "free-brief.md"
            paid_brief = root / "paid-brief.md"
            free_brief.write_text(BRIEF, encoding="utf-8")
            paid_brief.write_text(BRIEF, encoding="utf-8")
            moment = time.time()
            self.assertEqual(0, GATE.main(["record", "--root", str(root), "--rung", "free", "--free", "selected", "--effort", "high", "--brief", str(free_brief), "--why", "free delegate", ]), )
            self.assertEqual(0, GATE.main(["record", "--root", str(root), "--rung", "paid", "--free", "too-complex", "--effort", "low", "--brief", str(paid_brief), "--why", "paid delegate", ]), )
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
            self.assertEqual(0, GATE.main(["record", "--root", str(root), "--rung", "free", "--free", "selected", "--effort", "high", "--brief", str(free_brief), "--why", "replaced free delegate", ]), )
            self.assertEqual(paid_bytes, paid_rows[0][0].read_bytes())
            self.assertEqual("paid", json.loads(paid_rows[0][0].read_text(encoding="utf-8"))["rung"])
            expired = json.loads(free_rows[0][0].read_text(encoding="utf-8"))
            expired["recorded_at"] = moment - GATE.TTL_SECONDS - 5
            free_rows[0][0].write_text(json.dumps(expired), encoding="utf-8")
            self.assertEqual("paid", json.loads(paid_rows[0][0].read_text(encoding="utf-8"))["rung"])
            denied_free = GATE.writer_block("run_terminal_command", {}, (free_command,), root, now=moment)
            self.assertIsNotNone(denied_free)
            self.assertIsNone(GATE.writer_block("Task", paid_prompt, (), root, now=moment))
            paid_rows[0][0].unlink()
            denied_paid = GATE.writer_block("Task", paid_prompt, (), root, now=moment)
            self.assertIsNotNone(denied_paid)


class OrchestrateOnlyScriptWriteTest(unittest.TestCase):
    def test_script_write_under_the_worktree_is_denied_and_tmp_is_not(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "repo"
            outside = base / "outside"
            _mark_project(root)
            outside.mkdir()
            target = root / "bootstrap.py"
            target.write_text("x\n", encoding="utf-8")
            script = outside / "swap.py"
            script.write_text("from pathlib import Path\n" f"Path({target.resolve().as_posix()!r}).write_text('y')\n", encoding="utf-8", )
            command = f"python3 {script.as_posix()}"
            self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (command,), root, now=1_000.0))
            mode = root / ".chaos-engine-state" / "session-mode.json"
            mode.parent.mkdir(parents=True, exist_ok=True)
            mode.write_text(json.dumps({"mode": "orchestrate-only"}) + "\n", encoding="utf-8")
            denied = GATE.writer_block("run_terminal_command", {}, (command,), root, now=1_000.0)
            self.assertIn(target.resolve().as_posix(), denied or "")
            remove = "python3 -c " + json.dumps(f"import os; os.remove({target.resolve().as_posix()!r})")
            removed = GATE.writer_block("run_terminal_command", {}, (remove,), root, now=1_000.0)
            self.assertIn(target.resolve().as_posix(), removed or "")
            scratch = "python3 -c " + json.dumps("from pathlib import Path; Path('/tmp/ce-542-not-product.txt').write_text('x')")
            self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (scratch,), root, now=1_000.0))


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True, )


def _tracked_repo(root: Path) -> Path:
    _mark_project(root)
    target = root / "bootstrap.py"
    target.write_text("a\n", encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    return target


class OrchestrateEvidenceTest(unittest.TestCase):
    def test_mkdir_printf_is_denied_and_names_the_path(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _mark_project(root)
            skill = root / ".agents" / "skills" / "chaos-engine" / "SKILL.md"
            command = (f"mkdir -p {skill.parent.as_posix()} && " f"printf '%s\\n' pointer > {skill.as_posix()}")
            mode = root / ".chaos-engine-state" / "session-mode.json"
            mode.parent.mkdir(parents=True, exist_ok=True)
            mode.write_text(json.dumps({"mode": "orchestrate-only"}) + "\n", encoding="utf-8")
            denied = GATE.writer_block("run_terminal_command", {}, (command,), root, now=1_000.0)
            named = skill.resolve().as_posix()
            self.assertIn(named, denied or "")
            self.assertIn("writer", (denied or "").casefold())
            log = root / ".chaos-engine-state" / "direct-edits.jsonl"
            self.assertFalse(log.exists())
            outside = "mkdir -p /tmp/ce-542-not-product && printf x > /tmp/ce-542-not-product/file.txt"
            self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (outside,), root, now=1_000.0))

    def test_out_of_mode_script_writes_are_logged_rung_direct(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _mark_project(root)
            target = root / "bootstrap.py"
            target.write_text("x\n", encoding="utf-8")
            script = "python3 -c " + json.dumps(f"from pathlib import Path; Path({target.resolve().as_posix()!r}).write_text('y')")
            self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (script,), root, now=1_000.0))
            skill = root / ".agents" / "skills" / "chaos-engine" / "SKILL.md"
            command = (f"mkdir -p {skill.parent.as_posix()} && " f"printf '%s\\n' pointer > {skill.as_posix()}")
            self.assertIsNone(GATE.writer_block("run_terminal_command", {}, (command,), root, now=1_000.0))
            log = (root / ".chaos-engine-state" / "direct-edits.jsonl").read_text(encoding="utf-8")
            self.assertIn("rung=direct", log)
            self.assertIn(target.resolve().as_posix(), log)
            self.assertIn(skill.resolve().as_posix(), log)

    def test_dispatch_writer_is_attributed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = _tracked_repo(root)
            command = "python3 dispatch.py argv --prompt implement"
            GATE.begin_diff(root, "run_terminal_command", {}, (command,))
            target.write_text("b\n", encoding="utf-8")
            flagged = GATE.finish_diff(root, "run_terminal_command", {}, (command,))
            self.assertEqual([], flagged)
            direct = root / ".chaos-engine-state" / "direct-edits.jsonl"
            self.assertFalse(direct.exists())
            attributed = (root / ".chaos-engine-state" / "writer-attributions.jsonl").read_text(encoding="utf-8")
            self.assertIn("dispatch.py", attributed)
            self.assertIn(target.resolve().as_posix(), attributed)
            plain = root / "other.py"
            plain.write_text("a\n", encoding="utf-8")
            _git(root, "add", "-A")
            GATE.begin_diff(root, "run_terminal_command", {}, ("echo hi",))
            plain.write_text("c\n", encoding="utf-8")
            flagged = GATE.finish_diff(root, "run_terminal_command", {}, ("echo hi",))
            self.assertIn(plain.resolve().as_posix(), flagged)
            logged = direct.read_text(encoding="utf-8")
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
                (root / f"f{index}.txt").write_text("x\n", encoding="utf-8")
            _git(root, "init", "-q")
            _git(root, "add", "-A")
            self.assertLessEqual(GATE.diff_budget_p95_ms(root, samples=20), 30.0)

    def test_mode_is_on_the_session_card_and_the_stop_summary(self) -> None:
        guard = _module_text(hooks_root(ROOT) / "guard.py")
        self.assertIn("gate.session_mode_line(", guard)
        self.assertIn("gate.stop_summary(", guard)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _mark_project(root)
            self.assertEqual("", GATE.session_mode_line(root))
            self.assertEqual("", GATE.stop_summary(root))
            mode = root / ".chaos-engine-state" / "session-mode.json"
            mode.parent.mkdir(parents=True, exist_ok=True)
            mode.write_text(json.dumps({"mode": "orchestrate-only"}) + "\n", encoding="utf-8")
            self.assertEqual("mode: orchestrate-only", GATE.session_mode_line(root))
            summary = GATE.stop_summary(root)
            self.assertIn("mode: orchestrate-only", summary)
            self.assertIn("direct edits: 0", summary)


class ProjectRootReceiptTest(unittest.TestCase):
    def test_chaos_engine_dir_wins_over_a_nested_skill_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "wt"
            skill = root / "harness" / "skills" / "chaos-engine"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("skill\n", encoding="utf-8")
            (root / ".chaos-engine").mkdir()
            found = GATE.project_root(root / "harness" / "runtime" / "secret_guard.py")
            self.assertEqual(root.resolve(), found)
            bare = Path(temporary) / "only-skill"
            nested = bare / "harness" / "skills" / "chaos-engine"
            nested.mkdir(parents=True)
            (nested / "SKILL.md").write_text("skill\n", encoding="utf-8")
            self.assertEqual((bare / "harness").resolve(), GATE.project_root(bare / "harness" / "runtime" / "x.py"), )
            git_wt = Path(temporary) / "git-wt"
            git_wt.mkdir(parents=True)
            (git_wt / ".git").write_text("gitdir: /tmp/main/.git/worktrees/git-wt\n", encoding="utf-8")
            (git_wt / "harness" / ".chaos-engine-state").mkdir(parents=True)
            wt_skill = git_wt / "harness" / "skills" / "chaos-engine"
            wt_skill.mkdir(parents=True)
            (wt_skill / "SKILL.md").write_text("skill\n", encoding="utf-8")
            self.assertEqual(git_wt.resolve(), GATE.project_root(git_wt / "harness" / "hooks" / "x.py"))

    def _ur(self,d):
     o=Path(d)/'user'
     (o/'.chaos-engine-state').mkdir(parents=True)
     n=o/'CLAUDE.md'
     n.write_text('user\n',encoding='utf-8')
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
      (k/'lib.py').write_text('x\n',encoding='utf-8')
      assert k.resolve()==GATE.project_root(k/'lib.py');assert l.resolve()==GATE.project_root(l/'app.py')
      f={'rung':'direct','effort':'low','free':'not-applicable','why':'repair','mechanical':False,'escalated':False,'prior':'','tier':'cheapest','brief_ok':True,'brief':'','root':l.resolve().as_posix(),'recorded_at':1000.0}
      g=GATE.receipt_path(l)
      g.parent.mkdir(parents=True,exist_ok=True)
      g.write_text(json.dumps(f),encoding='utf-8')
      h=GATE.writer_block('Edit',{'path':str(k/'lib.py')},(),l,now=1000.0)
      assert'rung=direct'in(h or'');assert GATE.writer_block('Edit',{'path':'app.py'},(),l,now=1000.0)is None


class SingleModeDelivery679Test(unittest.TestCase):
    def test_default_single_mode_allows_direct_edits_logs_and_keeps_review_cap(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
            for tool in ("Write", "Edit", "StrReplace"):
                with self.subTest(tool=tool):
                    self.assertIsNone(GATE.writer_block(tool, {"path": f"src/{tool.lower()}.py"}, (), root, now=1_000.0, session_id="s679"))
            log = (root / ".chaos-engine-state" / "direct-edits.jsonl").read_text(encoding="utf-8")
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
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".chaos-engine").mkdir()
            (root / ".chaos-engine.toml").write_text('[execution]\nmode = "orchestrated"\n', encoding="utf-8")
            self.assertEqual("orchestrated", GATE.execution_mode(root))
            denied = GATE.writer_block("Write", {"path": "app.py"}, (), root, now=1_000.0)
            self.assertIn("rung=direct", denied or "")
            (root / ".chaos-engine.toml").unlink()
            guard._prompt_entry({"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "s679", "prompt": "act as orchestrator"}, "UserPromptSubmit", "s679", "claude", )
            self.assertEqual("orchestrated", GATE.execution_mode(root, session_id="s679"))
            guard._prompt_entry({"hook_event_name": "UserPromptSubmit", "cwd": str(root), "session_id": "s679", "prompt": "work alone without delegation and keep unpushed"}, "UserPromptSubmit", "s679", "claude", )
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
            gate.arm_unpushed("default", root=root)
            self.assertTrue(gate.is_unpushed("other-session", root=root))

            # MINOR 5: --direct and --orchestrated are rejected when passed together
            import sys
            proc = subprocess.run([sys.executable, str(ROOT / "harness" / "tool.py"), "entry", "--project", str(root), "--direct", "--orchestrated"], capture_output=True, text=True, check=False, )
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
    brief_a.parent.mkdir(parents=True, exist_ok=True)
    brief_a.write_text(f"{BRIEF}\n# Session A\n", encoding="utf-8")
    brief_b.write_text(f"{BRIEF}\n# Session B\n", encoding="utf-8")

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
    import shutil
    import sys

    adopter = tmp_path / "adopter"
    overlay = adopter / ".chaos-engine"
    (adopter / ".git").mkdir(parents=True)
    for sub in ("hooks", "runtime"):
        shutil.copytree(ROOT / "harness" / sub, overlay / sub)
    eval_src = ROOT / "scripts" / "ci" / "chaos_engine_harness_eval_suite.py"
    eval_dst = overlay / "scripts" / "ci" / "chaos_engine_harness_eval_suite.py"
    eval_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(eval_src, eval_dst)
    # Seed an unrelated adopter tests/ package (without tests.support.fast_harness) too.
    (adopter / "tests").mkdir()
    (adopter / "tests" / "__init__.py").write_text("", encoding="utf-8")

    brief = adopter / ".chaos-engine-state" / "brief-822.md"
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text(f"{BRIEF}\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    dg_script = str(overlay / "hooks" / "delegation_gate.py")

    # 1) record WITH --task-class triggers qualify_report -> _eval_suite() -> chaos_engine_harness_eval_suite.py.
    proc = subprocess.run(
        [
            sys.executable,
            dg_script,
            "record",
            "--rung",
            "paid",
            "--effort",
            "low",
            "--free",
            "unreachable-declined",
            "--why",
            "adopter record #822",
            "--brief",
            str(brief),
            "--task-class",
            "t822",
            "--root",
            str(adopter),
        ],
        cwd=adopter,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert (adopter / ".chaos-engine-state" / "delegation-receipt.json").is_file()

    # 2) qualify WITH --task-class across >= 3 outcome rows exercises non-empty pass_pow_k & flakiness.
    brief_hash = hashlib.sha256(brief.read_bytes()).hexdigest()
    ledger = adopter / ".chaos-engine-state" / "delegation-outcomes.jsonl"
    ledger.write_text(
        "\n".join(
            json.dumps({"task_class": "t822", "brief_sha256": brief_hash, "verdict": "match", "trial": i})
            for i in range(1, 4)
        )
        + "\n",
        encoding="utf-8",
    )
    qualify_proc = subprocess.run(
        [sys.executable, dg_script, "qualify", "--task-class", "t822", "--root", str(adopter)],
        cwd=adopter,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert qualify_proc.returncode == 0, qualify_proc.stderr + qualify_proc.stdout
    assert qualify_proc.stdout.splitlines()[0] == "qualified"

    # 3) Direct execution of chaos_engine_harness_eval_suite.py (--help + _run_command fallback without tests.support).
    help_proc = subprocess.run(
        [sys.executable, str(eval_dst), "--help"],
        cwd=adopter,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_proc.returncode == 0, help_proc.stderr + help_proc.stdout
    fallback_proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import importlib.util, sys; from pathlib import Path; "
                f"spec = importlib.util.spec_from_file_location('ev', {str(eval_dst)!r}); "
                "m = importlib.util.module_from_spec(spec); sys.modules['ev'] = m; spec.loader.exec_module(m); "
                "ok, detail = m._run_command([sys.executable, '-c', 'print(822)'], root=Path('.'), timeout=10); "
                "assert ok, detail; assert m.pass_pow_k([True, True, True]) == 1.0"
            ),
        ],
        cwd=adopter,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert fallback_proc.returncode == 0, fallback_proc.stderr + fallback_proc.stdout


def test_script_product_paths_uses_ast_not_regex_on_comments() -> None:
    comment_only = "# Path('harness/hooks/guard.py').write_text('x')\nprint('harness/hooks/guard.py')\n"
    assert GATE._script_product_paths(comment_only, ROOT) == []
    mutating = "from pathlib import Path\nPath('harness/hooks/guard.py').write_text('x')\n"
    hits = GATE._script_product_paths(mutating, ROOT)
    assert any(item.endswith("harness/hooks/guard.py") for item in hits), hits


def test_orchestrate_only_allows_repo_script_reading_repo_and_writing_tmp(tmp_path: Path) -> None:
    parent = tmp_path / "workspace"
    repo = parent / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".chaos-engine").mkdir()
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    ce_tool = repo / ".chaos-engine" / "tool.py"
    ce_tool.write_text("from pathlib import Path\nPath('src/app.py').write_text('y')\n", encoding="utf-8")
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


def test_948_wave2_subagent_lineage_python_m_and_nonexistent_project_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. project_root walks up past non-existent target files.
    existing_dir = tmp_path / "artifacts"
    existing_dir.mkdir()
    missing_file = existing_dir / "nested" / "issue-948-spec.md"
    assert GATE.project_root(missing_file) == existing_dir.resolve()
    assert not (missing_file / ".chaos-engine-state").exists()

    # 2. _python_sources ignores `-m module` positional argv and user payload tool.py,
    #    while still checking chained python commands.
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".chaos-engine").mkdir()
    (repo / "src").mkdir()
    writer_py = repo / "src" / "helper.py"
    writer_py.write_text("from pathlib import Path\nPath('src/out.py').write_text('x')\n", encoding="utf-8")
    user_dir = tmp_path / "user-data"
    payload_tool = user_dir / "payload" / "abc123" / "tool.py"
    payload_tool.parent.mkdir(parents=True)
    payload_tool.write_text("from pathlib import Path\nPath('src/out.py').write_text('x')\n", encoding="utf-8")
    monkeypatch.setenv("CHAOS_ENGINE_USER_DIR", str(user_dir))

    assert GATE._python_sources(f"python3 -m pytest {writer_py}", repo) == []
    assert GATE._python_sources(f"python3 {payload_tool} reflection receipt", repo) == []
    chained = GATE._python_sources(f"python3 -m pytest tests/x.py && python3 {writer_py}", repo)
    assert len(chained) == 1 and "src/out.py" in chained[0]

    # 3. Subagent (:agent: lineage) inherits parent paid receipt for direct edits & shell scripts.
    brief = repo / ".chaos-engine-state" / "brief.md"
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text(f"{BRIEF}\n# Subagent Task\n", encoding="utf-8")
    GATE.set_execution_mode(repo, "orchestrate-only")
    assert GATE.main([
        "record", "--rung", "paid", "--effort", "low", "--free", "unreachable-declined",
        "--why", "delegated subagent", "--brief", str(brief), "--session-id", "sess-parent", "--root", str(repo),
    ]) == 0

    child_sid = "sess-parent:agent:deadbeef0123"
    # Main orchestrator is still blocked from direct script writes in orchestrate-only.
    assert GATE.writer_block(
        "run_terminal_command", {}, ("mkdir -p src/sub",), repo, session_id="sess-parent"
    ) is not None
    # Unrelated root session cannot inherit sess-parent's paid receipt.
    assert GATE.writer_block(
        "write_file", {"file_path": "src/a.py"}, (), repo, session_id="sess-unrelated"
    ) is not None
    assert GATE.writer_block(
        "run_terminal_command", {}, ("mkdir -p src/sub",), repo, is_subagent=True, session_id="sess-unrelated"
    ) is not None
    # Child of unpaid parent also stays blocked.
    GATE.set_execution_mode(repo, "orchestrate-only", session_id="sess-unpaid")
    assert GATE.writer_block(
        "run_terminal_command", {}, ("mkdir -p src/sub",), repo, is_subagent=True, session_id="sess-unpaid:agent:0001"
    ) is not None
    # Delegated subagent passes both direct edit and shell script write.
    assert GATE.writer_block(
        "write_file", {"file_path": "src/a.py"}, (), repo, is_subagent=True, session_id=child_sid
    ) is None
    assert GATE.writer_block(
        "run_terminal_command", {}, ("mkdir -p src/sub",), repo, is_subagent=True, session_id=child_sid
    ) is None

    # R1 regressions:
    # (a) Quoted "<<'EOF'" must not strip subsequent statements; python - <<'PY' writes are caught.
    assert GATE.writer_block(
        "run_terminal_command", {}, ('echo "<<\'EOF\'"\nmkdir -p src/hacked',), repo, session_id="sess-parent"
    ) is not None
    assert GATE.writer_block(
        "run_terminal_command", {}, ("python3 - <<'PY'\nopen('src/hack.py','w')\nPY\n",), repo, session_id="sess-parent"
    ) is not None
    # (b) UTF-8 multi-byte chars in print() & f-string {expr} must not hide src/ target writes.
    assert GATE.writer_block(
        "run_terminal_command",
        {},
        ("python3 -c \"print('é'*20); f = (lambda: 'src/app.py')(); open(f, 'w')\"",),
        repo,
        session_id="sess-parent",
    ) is not None
    assert GATE.writer_block(
        "run_terminal_command",
        {},
        ("python3 -c \"print(f'ok {(lambda: open(\\\"src/f.py\\\",\\\"w\\\"))()}')\"",),
        repo,
        session_id="sess-parent",
    ) is not None
    # (c) -m <mod> ignores trailing -c flags; -c stops trailing script reading; attached -c/-uc/piped PY/shell heredocs caught.
    assert GATE._python_sources("python3 -m pytest -c \"open('src/x.py','w')\"", repo) == []
    assert GATE._python_sources(f"python3 -u -c \"pass\" {writer_py}", repo) == ["pass"]
    for bypass_cmd in (
        "python3 -c\"open('src/app.py','w')\"",
        "python3 -uc \"open('src/app.py','w')\"",
        "python3.exe -c \"open('src/app.py','w')\"",
        "cat <<'PY' | python3\nopen('src/app.py','w')\nPY\n",
        "bash <<'EOF'\nmkdir -p src/hacked\nEOF\n",
        "cat <<'EOF' | bash\nmkdir -p src/hacked\nEOF\n",
    ):
        assert GATE.writer_block("run_terminal_command", {}, (bypass_cmd,), repo, session_id="sess-parent") is not None, bypass_cmd
    # (d) Bare CHAOS_ENGINE_PARENT_SESSION_ID does not leak to non-subagent root sessions; <child>:agent:<ag> still inherits env parent.
    monkeypatch.setenv("CHAOS_ENGINE_PARENT_SESSION_ID", "sess-parent")
    assert GATE.writer_block(
        "write_file", {"file_path": "src/a.py"}, (), repo, is_subagent=False, session_id="sess-plain-root"
    ) is not None
    assert GATE.writer_block(
        "write_file", {"file_path": "src/a.py"}, (), repo, is_subagent=True, session_id="sess-child-env"
    ) is None
    assert GATE.writer_block(
        "write_file", {"file_path": "src/a.py"}, (), repo, is_subagent=True, session_id="child-conv:agent:ag1"
    ) is None
    # (e) Expired session-scoped receipt must NOT revive from parent or legacy root receipt.
    GATE.receipt_path(repo).write_text(
        GATE.receipt_path(repo, "sess-parent").read_text(encoding="utf-8"), encoding="utf-8"
    )
    expired_dir = repo / GATE.RECEIPTS_DIR / "sess-expired"
    expired_dir.mkdir(parents=True, exist_ok=True)
    expired_payload = json.loads(GATE.receipt_path(repo, "sess-parent").read_text(encoding="utf-8"))
    expired_payload["recorded_at"] = 1.0
    (expired_dir / "paid.json").write_text(json.dumps(expired_payload), encoding="utf-8")
    assert GATE.live_receipts(repo, now=1_000_000.0, session_id="sess-expired:agent:deadbeef") == []
    assert GATE.live_receipts(repo, now=1_000_000.0, session_id="sess-expired") == []


def test_952_953_955_user_state_isolation_nonexistent_walk_orchestrate_reflection_and_review_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # #952: user-scoped workspace writes zero .chaos-engine-state/ inside repo worktree.
    user_state = tmp_path / "user-state"
    repo = tmp_path / "user-repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setenv("CHAOS_ENGINE_STATE_DIR", str(user_state))
    monkeypatch.setenv("CHAOS_ENGINE_HOOK_LAYER", "user")

    GATE.set_execution_mode(repo, "orchestrate-only", session_id="s-user-952")
    GATE.begin_diff(repo, "Bash", {}, ("true",))
    GATE.finish_diff(repo, "Bash", {}, ("true",))
    GATE.record_review_round(
        {"subagent_type": "reviewer", "prompt": "adversarial review\nreview-subject: s952"},
        repo,
        tool_call_id="call-952",
    )
    assert GATE.rollback_review_round(repo, tool_call_id="call-952") is True
    assert not (repo / ".chaos-engine-state").exists()

    launch_spec = importlib.util.spec_from_file_location("ce_launch_952", ROOT / "harness/hooks/launch.py")
    assert launch_spec and launch_spec.loader
    launch_mod = importlib.util.module_from_spec(launch_spec)
    launch_spec.loader.exec_module(launch_mod)
    launch_mod.record_hook_time(repo, "PreToolUse", 1.2)
    assert not (repo / ".chaos-engine-state").exists()

    # #952: _diff_root and _repo_root_for_target walk non-existent nested targets via symlinked parent.
    link_repo = tmp_path / "repo-link"
    try:
        link_repo.symlink_to(repo, target_is_directory=True)
    except OSError:
        link_repo = repo
    nested_missing = link_repo / "missing" / "deep" / "new_file.py"
    assert GATE._diff_root(nested_missing) == repo.resolve()
    rj_spec = importlib.util.spec_from_file_location("ce_rj_952", ROOT / "harness/hooks/retrieve_justification.py")
    assert rj_spec and rj_spec.loader
    rj_mod = importlib.util.module_from_spec(rj_spec)
    rj_spec.loader.exec_module(rj_mod)
    assert rj_mod._repo_root_for_target(nested_missing) == repo.resolve()

    # #953: orchestrate-only + active third-fix reflection checkpoint allows readonly python CLIs & receipt cmds.
    refl_spec = importlib.util.spec_from_file_location("ce_refl_953", ROOT / "harness/hooks/reflection.py")
    assert refl_spec and refl_spec.loader
    refl_mod = importlib.util.module_from_spec(refl_spec)
    refl_spec.loader.exec_module(refl_mod)
    guard_spec = importlib.util.spec_from_file_location("ce_guard_953", ROOT / "harness/hooks/guard.py")
    assert guard_spec and guard_spec.loader
    guard_mod = importlib.util.module_from_spec(guard_spec)
    guard_spec.loader.exec_module(guard_mod)

    sid = "sess-953"
    for target in ("t1", "t2", "t3"):
        refl_mod.record_failure(sid, phase="tool-outcome", target=target, failure_class="tool-failure", attempted=True)
    assert refl_mod.pending_checkpoint(sid) is not None
    GATE.set_execution_mode(repo, "orchestrate-only", session_id=sid)

    ro_ast_cmd = 'python3 -c "import ast; print(ast.dump(ast.parse(open(\'src/app.py\').read())))"'
    ro_tmp_cmd = 'python3 -c "from pathlib import Path; d = Path(\'src/app.py\').read_text(); p = \'/tmp/\' + \'r953\'; Path(p).write_text(d)"'
    receipt_cmd = f"python3 {ROOT / 'tool.py'} reflection receipt --session-id {sid} --assumption a --alternative b --change c --proof p --outcome pass"
    for ok_cmd in (ro_ast_cmd, ro_tmp_cmd, receipt_cmd):
        assert GATE.writer_block("Bash", {"command": ok_cmd}, (ok_cmd,), repo, session_id=sid) is None, ok_cmd
    mut_cmd = 'python3 -c "from pathlib import Path; Path(\'src/app.py\').write_text(\'mutated\')"'
    assert GATE.writer_block("Bash", {"command": mut_cmd}, (mut_cmd,), repo, session_id=sid) is not None
    # R1 regressions (#953): Path-returning methods like .resolve() must not mask .write_text(); fake basename reflection.py must not bypass.
    resolve_mut_cmd = 'python3 -c "from pathlib import Path; p = Path(\'src/app.py\').resolve(); p.write_text(\'mutated\')"'
    assert GATE.writer_block("Bash", {"command": resolve_mut_cmd}, (resolve_mut_cmd,), repo, session_id=sid) is not None
    fake_refl = repo / "src" / "reflection.py"
    fake_refl.write_text("from pathlib import Path\nPath('src/app.py').write_text('mutated')\n", encoding="utf-8")
    assert GATE.writer_block("Bash", {"command": "python3 src/reflection.py"}, ("python3 src/reflection.py",), repo, session_id=sid) is not None
    # R2 regressions (#953): hooks/reflection.py, scripts/agents/reflection.py, and shadowed open() must not bypass.
    (repo / "hooks").mkdir(exist_ok=True)
    (repo / "hooks" / "reflection.py").write_text("from pathlib import Path\nPath('src/app.py').write_text('mutated')\n", encoding="utf-8")
    assert GATE.writer_block("Bash", {"command": "python3 hooks/reflection.py"}, ("python3 hooks/reflection.py",), repo, session_id=sid) is not None
    (repo / "scripts" / "agents").mkdir(parents=True, exist_ok=True)
    (repo / "scripts" / "agents" / "reflection.py").write_text("from pathlib import Path\nPath('src/app.py').write_text('mutated')\n", encoding="utf-8")
    assert GATE.writer_block("Bash", {"command": "python3 scripts/agents/reflection.py"}, ("python3 scripts/agents/reflection.py",), repo, session_id=sid) is not None
    shadowed_open_cmd = 'python3 -c "from pathlib import Path\nopen = lambda p, m=\'r\': Path(p).write_text(\'x\')\nopen(\'src/app.py\', \'r\')"'
    assert GATE.writer_block("Bash", {"command": shadowed_open_cmd}, (shadowed_open_cmd,), repo, session_id=sid) is not None

    # #955: PostToolUseFailure rolls back review-rounds idempotently by tool_call_id; explicit research is not review.
    rev_in = {"subagent_type": "reviewer", "prompt": "adversarial review\nreview-subject: subj-955\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}
    assert guard_mod._delegation_commit_review({"hook_event_name": "PreToolUse", "cwd": str(repo), "tool_name": "Agent", "tool_use_id": "tc-955-1", "tool_input": rev_in}, "PreToolUse", "Agent", rev_in, ()) == ""
    assert GATE._review_subjects(repo).get("subj-955") == 1
    guard_mod._delegation_rollback_review({"hook_event_name": "PostToolUseFailure", "cwd": str(repo), "tool_name": "Agent", "tool_use_id": "tc-955-1"}, "PostToolUseFailure")
    guard_mod._delegation_rollback_review({"hook_event_name": "PostToolUseFailure", "cwd": str(repo), "tool_name": "Agent", "tool_use_id": "tc-955-1"}, "PostToolUseFailure")
    assert GATE._review_subjects(repo).get("subj-955") == 0
    # R1 regressions (#955): long/punctuated call IDs match across commit & rollback, and reused call_ids after rollback still record.
    long_id = "functions.invoke_subagent:" + ("x" * 90)
    assert guard_mod._delegation_commit_review({"hook_event_name": "PreToolUse", "cwd": str(repo), "tool_name": "Agent", "tool_use_id": long_id, "tool_input": rev_in}, "PreToolUse", "Agent", rev_in, ()) == ""
    assert GATE._review_subjects(repo).get("subj-955") == 1
    guard_mod._delegation_rollback_review({"hook_event_name": "PostToolUseFailure", "cwd": str(repo), "tool_name": "Agent", "tool_use_id": long_id}, "PostToolUseFailure")
    assert GATE._review_subjects(repo).get("subj-955") == 0
    assert guard_mod._delegation_commit_review({"hook_event_name": "PreToolUse", "cwd": str(repo), "tool_name": "Agent", "tool_use_id": long_id, "tool_input": rev_in}, "PreToolUse", "Agent", rev_in, ()) == ""
    assert GATE._review_subjects(repo).get("subj-955") == 1
    guard_mod._delegation_rollback_review({"hook_event_name": "PostToolUseFailure", "cwd": str(repo), "tool_name": "Agent", "tool_use_id": long_id}, "PostToolUseFailure")
    assert GATE._review_subjects(repo).get("subj-955") == 0

    research_payload = {"TypeName": "research", "Role": "Codebase Researcher", "Prompt": "Investigate adversarial review round exhaustion\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}
    assert GATE.classify("invoke_subagent", research_payload, ()) is None
    assert GATE.writer_block("invoke_subagent", research_payload, (), repo, session_id=sid) is None
    assert GATE._review_subjects(repo).get("subj-955") == 0


def test_973_observational_matchers_and_failed_post_tool_rollback(tmp_path: Path) -> None:
    import re

    matchers = json.loads((ROOT / "harness/hooks/matchers.json").read_text(encoding="utf-8"))
    obs_pattern = "|".join(matchers["observational"])
    for tool in (
        "Task",
        "Agent",
        "spawn_agent",
        "spawn_subagent",
        "collaboration.spawn_agent",
        "task",
        "agent",
        "invoke_subagent",
    ):
        assert re.fullmatch(obs_pattern, tool) is not None, tool
    for excluded in ("WebSearch", "WebFetch", "web__run"):
        assert re.fullmatch(obs_pattern, excluded) is None, excluded
        assert re.fullmatch("|".join(matchers["preventive"]), excluded) is None, excluded

    guard_spec = importlib.util.spec_from_file_location("ce_guard_973", ROOT / "harness/hooks/guard.py")
    assert guard_spec and guard_spec.loader
    guard_mod = importlib.util.module_from_spec(guard_spec)
    guard_spec.loader.exec_module(guard_mod)

    repo = tmp_path / "repo-973"
    (repo / ".git").mkdir(parents=True)
    rev_in = {
        "TypeName": "self",
        "Role": "Adversarial Reviewer",
        "Prompt": "adversarial review\nreview-subject: subj-973\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS,
    }

    def commit(call_key: str, call_id: str) -> None:
        ev = {
            "hook_event_name": "PreToolUse",
            "cwd": str(repo),
            "tool_name": "invoke_subagent",
            call_key: call_id,
            "tool_input": rev_in,
        }
        assert guard_mod._delegation_commit_review(ev, "PreToolUse", "invoke_subagent", rev_in, ()) == ""

    # PostToolUseFailure rolls back via toolCallId, call_id, and callId.
    for call_key, call_id in (
        ("toolCallId", "tc-973-fail-1"),
        ("call_id", "tc-973-fail-2"),
        ("callId", "tc-973-fail-3"),
    ):
        commit(call_key, call_id)
        assert GATE._review_subjects(repo).get("subj-973") == 1
        ev = {
            "hook_event_name": "PostToolUseFailure",
            "cwd": str(repo),
            "tool_name": "invoke_subagent",
            call_key: call_id,
        }
        guard_mod._delegation_rollback_review(ev, "PostToolUseFailure")
        guard_mod._delegation_rollback_review(ev, "PostToolUseFailure")
        assert GATE._review_subjects(repo).get("subj-973") == 0

    # PostToolUse with structured failure rolls back idempotently.
    for idx, response in enumerate((
        {"error": 'subagent type "self" not found'},
        {"is_error": True},
        {"status": "error"},
        {"error": {"message": "invalid TypeName"}},
        {"error": ["invalid TypeName"]},
    ), start=1):
        call_id = f"tc-973-postfail-{idx}"
        commit("toolCallId", call_id)
        assert GATE._review_subjects(repo).get("subj-973") == 1
        ev = {
            "hook_event_name": "PostToolUse",
            "cwd": str(repo),
            "tool_name": "invoke_subagent",
            "toolCallId": call_id,
            "tool_response": response,
        }
        guard_mod._delegation_rollback_review(ev, "PostToolUse")
        guard_mod._delegation_rollback_review(ev, "PostToolUse")
        assert GATE._review_subjects(repo).get("subj-973") == 0, response

    # Successful PostToolUse responses (including text mentioning "error") must not roll back.
    commit("toolCallId", "tc-973-ok")
    assert GATE._review_subjects(repo).get("subj-973") == 1
    for response in (
        {"output": "found 1 error in diff"},
        {"error": ""},
        {"error": "   "},
        {"error": None},
        {"error": {}},
        {"error": []},
        {"is_error": False},
    ):
        ev = {
            "hook_event_name": "PostToolUse",
            "cwd": str(repo),
            "tool_name": "invoke_subagent",
            "toolCallId": "tc-973-ok",
            "tool_response": response,
        }
        guard_mod._delegation_rollback_review(ev, "PostToolUse")
        assert GATE._review_subjects(repo).get("subj-973") == 1, response

    # Rejected-then-valid sequential spawns: rejected R1 leaves 0, valid R1 & R2 pass, R3 blocks (2/2).
    seq_repo = tmp_path / "repo-973-seq"
    (seq_repo / ".git").mkdir(parents=True)
    bad_rev = {
        "TypeName": "self",
        "Role": "Adversarial Reviewer",
        "Prompt": "adversarial review\nreview-subject: subj-973-seq\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS,
    }
    valid_rev = {
        "subagent_type": "reviewer",
        "Role": "Adversarial Reviewer",
        "Prompt": "adversarial review\nreview-subject: subj-973-seq\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS,
    }
    assert GATE.check_review_chain(bad_rev, seq_repo) is None
    assert guard_mod._delegation_commit_review(
        {"hook_event_name": "PreToolUse", "cwd": str(seq_repo), "tool_name": "invoke_subagent", "toolCallId": "seq-rej", "tool_input": bad_rev},
        "PreToolUse",
        "invoke_subagent",
        bad_rev,
        (),
    ) == ""
    guard_mod._delegation_rollback_review(
        {
            "hook_event_name": "PostToolUse",
            "cwd": str(seq_repo),
            "tool_name": "invoke_subagent",
            "toolCallId": "seq-rej",
            "tool_response": {"error": 'subagent type "self" not found'},
        },
        "PostToolUse",
    )
    assert GATE._review_subjects(seq_repo).get("subj-973-seq") == 0

    assert GATE.check_review_chain(valid_rev, seq_repo) is None
    assert guard_mod._delegation_commit_review(
        {"hook_event_name": "PreToolUse", "cwd": str(seq_repo), "tool_name": "invoke_subagent", "toolCallId": "seq-r1", "tool_input": valid_rev},
        "PreToolUse",
        "invoke_subagent",
        valid_rev,
        (),
    ) == ""
    assert GATE._review_subjects(seq_repo).get("subj-973-seq") == 1

    assert GATE.check_review_chain(valid_rev, seq_repo) is None
    assert guard_mod._delegation_commit_review(
        {"hook_event_name": "PreToolUse", "cwd": str(seq_repo), "tool_name": "invoke_subagent", "toolCallId": "seq-r2", "tool_input": valid_rev},
        "PreToolUse",
        "invoke_subagent",
        valid_rev,
        (),
    ) == ""
    assert GATE._review_subjects(seq_repo).get("subj-973-seq") == 2

    blocked_r3 = GATE.check_review_chain(valid_rev, seq_repo)
    assert blocked_r3 is not None and "(2/2)" in blocked_r3


def test_973_r1_review_regressions(tmp_path: Path) -> None:
    guard_spec = importlib.util.spec_from_file_location("ce_guard_973_r1", ROOT / "harness/hooks/guard.py")
    assert guard_spec and guard_spec.loader
    guard_mod = importlib.util.module_from_spec(guard_spec)
    guard_spec.loader.exec_module(guard_mod)

    # _tool_response_payload supports toolResponse camelCase and skips None, {}, and "".
    assert guard_mod._tool_response_payload({"toolResponse": {"error": "boom"}}) == {"error": "boom"}
    assert guard_mod._tool_response_payload(
        {"tool_response": None, "tool_result": {"error": "boom"}}
    ) == {"error": "boom"}
    assert guard_mod._tool_response_payload(
        {"tool_response": {}, "tool_result": {"error": "boom"}}
    ) == {"error": "boom"}
    assert guard_mod._tool_response_payload(
        {"tool_response": "", "toolResponse": {"error": "boom"}}
    ) == {"error": "boom"}
    assert guard_mod._tool_response_payload({"tool_response": {}, "tool_result": ""}) == {}

    # Antigravity normalize_hook_input preserves top-level error only when all response keys are empty.
    for empty_resp in (None, {}, ""):
        raw = {
            "host": "antigravity",
            "conversationId": "conv-973-r1",
            "hookEventName": "PostToolUse",
            "toolCall": {"id": "tc-agy", "name": "invoke_subagent", "args": {}},
            "error": "dispatch failed",
            "tool_response": empty_resp,
        }
        normalized = KERNEL.normalize_hook_input(raw)
        assert normalized["tool_response"] == {"isError": True, "error": "dispatch failed"}, empty_resp
    # Native Antigravity payload without explicit host field still projects genuine errors.
    native_agy = KERNEL.normalize_hook_input({
        "conversationId": "conv-973-r2",
        "hookEventName": "PostToolUse",
        "toolCall": {"id": "tc-agy-native", "name": "invoke_subagent", "args": {}},
        "error": {"message": "boom"},
    })
    assert native_agy["tool_response"] == {"isError": True, "error": {"message": "boom"}}
    # Missing conversationId or toolCall with unknown host does not project.
    no_agy_marker = KERNEL.normalize_hook_input({
        "hookEventName": "PostToolUse",
        "toolCall": {"id": "tc-x", "name": "invoke_subagent", "args": {}},
        "error": "boom",
    })
    assert "tool_response" not in no_agy_marker
    # Existing tool_response / tool_result / toolResponse is never shadowed by top-level error.
    for resp_key in ("tool_response", "tool_result", "toolResponse"):
        preserved = KERNEL.normalize_hook_input({
            "host": "antigravity",
            "conversationId": "conv-973-r1",
            "hookEventName": "PostToolUse",
            "toolCall": {"id": "tc-agy-ok", "name": "invoke_subagent", "args": {}},
            "error": "ignored",
            resp_key: {"output": "ok"},
        })
        assert preserved.get("tool_response") != {"isError": True, "error": "ignored"}, resp_key
        assert preserved[resp_key] == {"output": "ok"}, resp_key
    # Empty/whitespace/zero/false/empty-container errors are ignored.
    for benign_err in ("", "   ", False, 0, 0.0, {}, [], None):
        ignored = KERNEL.normalize_hook_input({
            "host": "antigravity",
            "conversationId": "conv-973-r2",
            "hookEventName": "PostToolUse",
            "toolCall": {"id": "tc-agy-benign", "name": "invoke_subagent", "args": {}},
            "error": benign_err,
        })
        assert "tool_response" not in ignored, benign_err

    # _tool_result_failed matrix.
    for failing in (
        {"error": True},
        {"error": 1},
        {"error": 0.5},
        {"exit_code": None, "exitCode": 1},
        {"exit_code": "", "exitCode": 1},
        {"exit_code": 1},
        {"exit_code": "1"},
        {"exit_code": 2},
        {"exit_code": True},
        {"exit_code": False},
        {"ok": False},
        {"success": False},
        {"status": "cancelled"},
        {"status": "canceled"},
        {"status": "rejected"},
        {"status": "timeout"},
    ):
        assert guard_mod._tool_result_failed("PostToolUse", failing) is True, failing
    for passing in (
        {"error": False},
        {"error": 0},
        {"error": 0.0},
        {"exit_code": ""},
        {"exit_code": "   "},
        {"exit_code": " 0 "},
        {"exit_code": "0"},
        {"exit_code": 0},
        {"exit_code": None},
        {"exit_code": None, "exitCode": 0},
        {"exit_code": "   ", "exitCode": " 0 "},
        {"ok": True},
        {"success": True},
    ):
        assert guard_mod._tool_result_failed("PostToolUse", passing) is False, passing

    # Rollback honors toolResponse and skips None tool_response -> tool_result.
    repo = tmp_path / "repo-973-r1"
    (repo / ".git").mkdir(parents=True)
    rev_in = {
        "subagent_type": "reviewer",
        "Role": "Adversarial Reviewer",
        "Prompt": "adversarial review\nreview-subject: subj-973-r1\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS,
    }
    for call_id, extra in (
        ("tc-camel", {"toolResponse": {"error": "boom"}}),
        ("tc-fallback", {"tool_response": None, "tool_result": {"error": "boom"}}),
    ):
        guard_mod._delegation_commit_review(
            {"hook_event_name": "PreToolUse", "cwd": str(repo), "session_id": "sess-a", "tool_name": "invoke_subagent", "toolCallId": call_id, "tool_input": rev_in},
            "PreToolUse",
            "invoke_subagent",
            rev_in,
            (),
        )
        assert GATE._review_subjects(repo).get("subj-973-r1") == 1
        guard_mod._delegation_rollback_review(
            {"hook_event_name": "PostToolUse", "cwd": str(repo), "session_id": "sess-a", "tool_name": "invoke_subagent", "toolCallId": call_id, **extra},
            "PostToolUse",
        )
        assert GATE._review_subjects(repo).get("subj-973-r1") == 0, call_id

    # Cross-session isolation on identical call_id.
    sess_repo = tmp_path / "repo-973-sess"
    (sess_repo / ".git").mkdir(parents=True)
    assert GATE.record_review_round(rev_in, sess_repo, tool_call_id="shared-id", session_id="sess-a") is None
    log_rows = [json.loads(line) for line in (sess_repo / ".chaos-engine-state/review-rounds.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    assert log_rows[0]["session_id"] == "sess-a"
    assert GATE.rollback_review_round(sess_repo, tool_call_id="shared-id", session_id="sess-b") is False
    assert GATE.rollback_review_round(sess_repo, tool_call_id="shared-id", session_id="") is False
    assert GATE._review_subjects(sess_repo).get("subj-973-r1") == 1
    assert GATE.record_review_round(rev_in, sess_repo, tool_call_id="shared-id", session_id="sess-b") is None
    assert GATE._review_subjects(sess_repo).get("subj-973-r1") == 2
    assert GATE.rollback_review_round(sess_repo, tool_call_id="shared-id", session_id="sess-a") is True
    assert GATE._review_subjects(sess_repo).get("subj-973-r1") == 1
    assert GATE.rollback_review_round(sess_repo, tool_call_id="shared-id", session_id="sess-a") is False
    assert GATE.rollback_review_round(sess_repo, tool_call_id="shared-id", session_id="sess-b") is True
    assert GATE._review_subjects(sess_repo).get("subj-973-r1") == 0
    # Empty tool_call_id is refused.
    assert GATE.rollback_review_round(sess_repo, tool_call_id="", session_id="sess-a") is False

    # Non-dict and corrupt JSONL lines fail closed with no AttributeError.
    for bad_line in ('"not-a-dict"\n', '42\n', '{corrupt\n'):
        bad_repo = tmp_path / f"repo-bad-{abs(hash(bad_line))}"
        state = bad_repo / ".chaos-engine-state"
        (bad_repo / ".git").mkdir(parents=True)
        state.mkdir(parents=True)
        (state / "review-rounds.jsonl").write_text(bad_line, encoding="utf-8")
        denial = GATE.record_review_round(rev_in, bad_repo, tool_call_id="c-bad", session_id="sess-a")
        assert isinstance(denial, str) and "review-rounds" in denial, bad_line
        assert GATE.rollback_review_round(bad_repo, tool_call_id="c-bad", session_id="sess-a") is False

    # Legacy row without session_id cannot be reused by a new session to bypass the 2-review cap.
    legacy_cap_repo = tmp_path / "repo-973-legacy-cap"
    lcstate = legacy_cap_repo / ".chaos-engine-state"
    (legacy_cap_repo / ".git").mkdir(parents=True)
    lcstate.mkdir(parents=True)
    (lcstate / "review-rounds.json").write_text(json.dumps({"subjects": {"subj-973-r1": 1}}), encoding="utf-8")
    (lcstate / "review-rounds.jsonl").write_text(
        json.dumps({"subject": "subj-973-r1", "tool_call_id": "leg-same"}) + "\n",
        encoding="utf-8",
    )
    assert GATE.record_review_round(rev_in, legacy_cap_repo, tool_call_id="leg-same", session_id="sess-new") is None
    assert GATE._review_subjects(legacy_cap_repo).get("subj-973-r1") == 2
    capped_leg = GATE.check_review_chain(rev_in, legacy_cap_repo)
    assert capped_leg is not None and "(2/2)" in capped_leg

    # Legacy row without session_id still rolls back cleanly.
    legacy_repo = tmp_path / "repo-973-legacy"
    lstate = legacy_repo / ".chaos-engine-state"
    (legacy_repo / ".git").mkdir(parents=True)
    lstate.mkdir(parents=True)
    (lstate / "review-rounds.json").write_text(json.dumps({"subjects": {"subj-973-r1": 1}}), encoding="utf-8")
    (lstate / "review-rounds.jsonl").write_text(
        json.dumps({"subject": "subj-973-r1", "tool_call_id": "leg-1"}) + "\n",
        encoding="utf-8",
    )
    assert GATE.rollback_review_round(legacy_repo, tool_call_id="leg-1", session_id="sess-any") is True
    assert GATE._review_subjects(legacy_repo).get("subj-973-r1") == 0

    # Crash-window ordering: JSON written before JSONL on record, JSONL before JSON on rollback.
    crash_repo = tmp_path / "repo-973-crash"
    (crash_repo / ".git").mkdir(parents=True)
    order: list[str] = []
    real_atomic = GATE._atomic_write_text
    real_open = Path.open

    def track_atomic(path: Path, text: str, **kwargs):
        order.append(f"atomic:{path.name}")
        return real_atomic(path, text, **kwargs)

    def track_open(self: Path, mode: str = "r", *args, **kwargs):
        if self.name == "review-rounds.jsonl" and "a" in mode:
            order.append("append:review-rounds.jsonl")
        return real_open(self, mode, *args, **kwargs)

    with mock.patch.object(GATE, "_atomic_write_text", side_effect=track_atomic), mock.patch.object(
        Path, "open", autospec=True, side_effect=track_open
    ):
        assert GATE.record_review_round(rev_in, crash_repo, tool_call_id="cr-1", session_id="sess-c") is None
        assert GATE.rollback_review_round(crash_repo, tool_call_id="cr-1", session_id="sess-c") is True
    assert order == [
        "atomic:review-rounds.json",
        "append:review-rounds.jsonl",
        "append:review-rounds.jsonl",
        "atomic:review-rounds.json",
    ]
    assert isinstance(GATE._review_subjects(crash_repo), dict)

    # Catchable JSONL append OSError restores prior review-rounds.json (no phantom round burned).
    def fail_append(self: Path, mode: str = "r", *args, **kwargs):
        if self.name == "review-rounds.jsonl" and "a" in mode:
            raise OSError("disk full")
        return real_open(self, mode, *args, **kwargs)

    with mock.patch.object(Path, "open", autospec=True, side_effect=fail_append):
        err = GATE.record_review_round(rev_in, crash_repo, tool_call_id="cr-2", session_id="sess-c")
    assert err == "delegation ladder: cannot record the review round."
    subjects_after = GATE._review_subjects(crash_repo)
    assert isinstance(subjects_after, dict) and subjects_after.get("subj-973-r1") == 0

    # When review-rounds.json did not previously exist, failed append unlinks it.
    fresh_repo = tmp_path / "repo-973-fresh-fail"
    (fresh_repo / ".git").mkdir(parents=True)
    with mock.patch.object(Path, "open", autospec=True, side_effect=fail_append):
        err = GATE.record_review_round(rev_in, fresh_repo, tool_call_id="cr-3", session_id="sess-c")
    assert err == "delegation ladder: cannot record the review round."
    assert not (fresh_repo / ".chaos-engine-state" / "review-rounds.json").exists()




