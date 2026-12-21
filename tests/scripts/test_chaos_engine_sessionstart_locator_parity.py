"""SessionStart identity, locators, and progressive disclosure parity (#5580)."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import (  # noqa: E402
    harness_root,
    hooks_root,
    references_root,
    runtime_root,
    skills_root,
    vendor_root,
)
MATRIX = references_root(ROOT) / "host-parity-matrix.md"

def load_module(name: str, relative: str):
    if relative.startswith("hooks/"):
        path = hooks_root(ROOT) / relative.split("/", 1)[1]
    elif relative.startswith("runtime/"):
        path = runtime_root(ROOT) / relative.split("/", 1)[1]
    else:
        path = ROOT / relative
    if not path.is_file() and "/" not in relative:
        nested = runtime_root(ROOT) / relative
        if nested.is_file():
            path = nested
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {relative}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module

def unwrap_context(payload: dict) -> str:
    if "additionalContext" in payload:
        return str(payload["additionalContext"])
    if "additional_context" in payload:
        return str(payload["additional_context"])
    specific = payload.get("hookSpecificOutput")
    if isinstance(specific, dict) and "additionalContext" in specific:
        return str(specific["additionalContext"])
    steps = payload.get("injectSteps")
    if isinstance(steps, list) and steps:
        first = steps[0]
        if isinstance(first, dict) and isinstance(first.get("systemMessage"), dict):
            text = first["systemMessage"].get("systemMessage")
            if isinstance(text, str):
                return text
    message = payload.get("systemMessage")
    if isinstance(message, str):
        return message
    raise AssertionError(f"no additionalContext in {payload!r}")

class SessionStartLocatorParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kernel = load_module("ce_kernel_ss", "hooks/kernel.py")
        cls.lifecycle = load_module("ce_lifecycle_ss", "hooks/lifecycle.py")
        cls.caveman = (vendor_root(ROOT) / "caveman/skills/caveman/SKILL.md").read_text(encoding="utf-8")
        cls.ponytail = (vendor_root(ROOT) / "ponytail/skills/ponytail/SKILL.md").read_text(encoding="utf-8")

    def test_builder_stays_under_byte_budget_and_omits_skill_bodies(self):
        context = self.lifecycle.session_start_context("token-fixture", "activation")
        encoded = context.encode("utf-8")
        self.assertLessEqual(len(encoded), self.lifecycle.SESSION_START_MAX_BYTES)
        # Soft token smoke (~4 chars/token): keep well under a 1k-token dump.
        self.assertLessEqual(len(encoded) // 4, 512)
        self.assertNotIn(self.caveman, context)
        self.assertNotIn(self.ponytail, context)
        for name in ("style-card",):
            # Monorepo checkouts prefix the harness directory. A standalone
            # checkout locates the same card from the repository root.
            self.assertTrue(f"chaos-engine/companions/{name}.md" in context or f"`companions/{name}.md`" in context, context, )
        self.assertIn("caveman=ultra; ponytail=ultra", context)

    def test_session_start_omits_a_stopped_companion(self):
        previous = Path.cwd()
        with tempfile.TemporaryDirectory() as temporary:
            os.chdir(temporary)
            try:
                self.lifecycle.record_companion_opt_out("stop-session", "please stop caveman")
                context = self.lifecycle.session_start_context("token-fixture", "activation", session_id="stop-session")
                self.assertNotIn("caveman-ultra.md", context)
                self.assertIn("style-card.md", context)
                self.assertNotIn(self.caveman, context)
                self.lifecycle.record_companion_opt_out("stop-session", "normal mode")
                both = self.lifecycle.session_start_context("token-fixture", "activation", session_id="stop-session")
                self.assertNotIn("caveman-ultra.md", both)
                self.assertNotIn("style-card.md", both)
            finally:
                os.chdir(previous)

    def test_every_host_adapts_identical_locator_context(self):
        token = "parity-session-token"
        activation = "ChaosEngine activation"
        base_context = self.lifecycle.session_start_context(token, activation)

        def session_callback(_event, _host):
            print(json.dumps({"additionalContext": base_context}))
            return 0

        contexts: dict[str, str] = {}
        for host in sorted(self.kernel.HOST_CAPABILITIES):
            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = self.lifecycle.run_hook_protocol(
                    json.dumps({"hook_event_name": "SessionStart", "session_id": "ss-parity", }),
                    {"SessionStart": session_callback},
                    normalize=self.kernel.normalize_hook_input,
                    host_for_input=lambda _raw, selected=host: selected,
                    adapt_output=self.kernel.adapt_hook_output,
                )
            self.assertEqual(0, code)
            rendered = stdout.getvalue().strip()
            self.assertTrue(rendered, msg=f"empty SessionStart payload host={host}")
            payload = json.loads(rendered.splitlines()[-1])
            context = unwrap_context(payload)
            encoded = json.dumps(payload).encode("utf-8")
            self.assertLessEqual(len(encoded), self.lifecycle.SESSION_START_MAX_BYTES, msg=f"host={host} over budget", )
            self.assertNotIn(self.caveman, context)
            self.assertNotIn(self.ponytail, context)
            contexts[host] = context

        # Progressive disclosure contract: every host gets the same locators.
        unique = set(contexts.values())
        self.assertEqual(1, len(unique), msg=contexts)

    def test_grok_unfinished_tasks_and_drift_stay_within_the_byte_budget(self):
        context = self.lifecycle.session_start_context("parity-session-token", "ChaosEngine activation")
        drift = ("Reflection controller drift: `.chaos-engine/hooks/reflection.py` and " "`chaos-engine/hooks/reflection.py` differ.")
        unfinished = "\n".join(f"- unfinished task {index:02d}: Resume at: keep the payload inside the budget" for index in range(40))
        crowded = f"{context}\n\n{drift}\n\nUnfinished tasks:\n{unfinished}"
        doubled = {"additionalContext": crowded, "systemMessage": crowded}
        self.assertGreater(len(json.dumps(doubled).encode("utf-8")), self.lifecycle.SESSION_START_MAX_BYTES, )

        def callback(_event, _host):
            print(json.dumps({"additionalContext": crowded}))
            return 0

        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code = self.lifecycle.run_hook_protocol(
                json.dumps({"hook_event_name": "SessionStart", "session_id": "grok-budget"}),
                {"SessionStart": callback},
                normalize=self.kernel.normalize_hook_input,
                host_for_input=lambda _raw: "grok",
                adapt_output=self.kernel.adapt_hook_output,
            )
        self.assertEqual(0, code)
        payload = json.loads(stdout.getvalue().strip().splitlines()[-1])
        encoded = json.dumps(payload).encode("utf-8")
        self.assertLessEqual(len(encoded), self.lifecycle.SESSION_START_MAX_BYTES)
        rendered = str(payload.get("systemMessage") or "")
        self.assertNotIn("additionalContext", payload)
        if "Speak unabridged truth" not in rendered:
            self.assertIn("Identity: `", rendered)
            self.assertIn("identity.md", rendered)

    def test_subagent_start_uses_the_session_start_channel(self):
        def callback(event, _host):
            self.assertEqual("SessionStart", event["hook_event_name"])
            print(json.dumps({"additionalContext": "caveman=ultra; ponytail=ultra"}))
            return 0

        cases = (("grok", "SubagentStart"), ("claude", "SubagentStart"), ("codex", "SubagentStart"), ("gemini", "SubagentStart"), ("copilot", "subagentStart"), )
        for host, native in cases:
            stdout = io.StringIO()
            previous = os.environ.get("CHAOS_ENGINE_HOST")
            os.environ["CHAOS_ENGINE_HOST"] = host
            try:
                with redirect_stdout(stdout):
                    code = self.lifecycle.run_hook_protocol(
                        json.dumps({"hook_event_name": native, "session_id": f"sub-{host}"}),
                        {"SessionStart": callback},
                        normalize=self.kernel.normalize_hook_input,
                        host_for_input=lambda _raw, selected=host: selected,
                        adapt_output=self.kernel.adapt_hook_output,
                    )
            finally:
                if previous is None:
                    os.environ.pop("CHAOS_ENGINE_HOST", None)
                else:
                    os.environ["CHAOS_ENGINE_HOST"] = previous
            self.assertEqual(0, code, host)
            payload = json.loads(stdout.getvalue().strip().splitlines()[-1])
            context = unwrap_context(payload)
            self.assertIn("caveman=ultra; ponytail=ultra", context)
            if host == "grok":
                self.assertEqual(payload["systemMessage"], context)

    def test_guard_injects_entry_for_a_grok_subagent_and_once_for_prompt_hosts(self):
        guard = hooks_root(ROOT) / "guard.py"
        before = {path.relative_to(ROOT) for path in (ROOT / ".grok").rglob("*") if path.is_file()} if (ROOT / ".grok").exists() else set()

        def run(host, payload, work: Path):
            env = dict(os.environ)
            env["CHAOS_ENGINE_HOST"] = host
            env["CHAOS_ENGINE_PROTECTED_CHECKOUTS"] = str(ROOT)
            body = dict(payload)
            body["cwd"] = str(work)
            return subprocess.run([sys.executable, str(guard)], input=json.dumps(body), text=True, capture_output=True, env=env, cwd=work, check=False, )

        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            grok = run("grok", {"hook_event_name": "SubagentStart", "session_id": f"entry-probe-grok-{uuid.uuid4().hex}", "agent_id": "delegate", }, work)
            self.assertEqual(0, grok.returncode, grok.stderr)
            grok_payload = json.loads(grok.stdout)
            self.assertIn("caveman=ultra", grok_payload["systemMessage"])
            self.assertIn("ponytail=ultra", grok_payload["systemMessage"])

            for host, event in (("gemini", "BeforeAgent"), ("copilot", "userPromptSubmitted")):
                payload = {"hook_event_name": event, "session_id": f"entry-probe-{host}-{uuid.uuid4().hex}", "prompt": "go", }
                first = run(host, payload, work)
                second = run(host, payload, work)
                self.assertEqual(0, first.returncode, first.stderr)
                self.assertIn("caveman=ultra", unwrap_context(json.loads(first.stdout)))
                self.assertNotIn("caveman=ultra", second.stdout)
        after = {path.relative_to(ROOT) for path in (ROOT / ".grok").rglob("*") if path.is_file()} if (ROOT / ".grok").exists() else set()
        self.assertEqual(before, after)

    def test_matrix_sessionstart_row_is_green(self):
        text = MATRIX.read_text(encoding="utf-8")
        self.assertIn("| SessionStart identity and locators / progressive disclosure | A | A | A | A | A |", text, )
        self.assertNotIn("SessionStart locator-only", text)
        self.assertNotIn("locator-only SessionStart", text)
        self.assertIn("https://developers.openai.com/codex/hooks", text)
        self.assertIn('source: "compact"', text)
        self.assertIn("test_chaos_engine_sessionstart_locator_parity.py", text)
        self.assertIn("SESSION_START_MAX_BYTES", text)

if __name__ == "__main__":
    unittest.main()
