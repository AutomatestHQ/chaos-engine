"""Hook parity: pins, Cursor and Antigravity rendering, OpenCode bridge, trace."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root, references_root, runtime_root  # noqa: E402


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class HookParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kernel = load(hooks_root(ROOT) / "kernel.py", "ce_hook_parity_kernel")
        cls.surfaces = load(runtime_root(ROOT) / "hook_surfaces.py", "ce_hook_parity_surfaces")
        cls.hosts = load(runtime_root(ROOT) / "hosts.py", "ce_hook_parity_hosts")
        cls.guard = load(hooks_root(ROOT) / "guard.py", "ce_hook_parity_guard")
        cls.launch = load(hooks_root(ROOT) / "launch.py", "ce_hook_parity_launch")

    def test_cursor_native_payload_normalizes_and_renders_deny_fields(self):
        event = self.kernel.normalize_event(
            {
                "hook_event_name": "preToolUse",
                "conversation_id": "conv",
                "tool_call_id": "call-1",
                "tool_name": "Shell",
                "tool_input": {"command": "git status"},
            },
            "cursor",
        )
        self.assertEqual("PreToolUse", event.name)
        self.assertEqual("conv", event.session_id)
        self.assertEqual("call-1", event.tool_call_id)
        deny = self.kernel.adapt_hook_output(
            {"decision": "block", "reason": "no"}, "PreToolUse", "cursor"
        )
        self.assertEqual(
            {"permission": "deny", "user_message": "no", "agent_message": "no"},
            deny,
        )
        prompt = self.kernel.adapt_hook_output(
            {"decision": "block", "reason": "hold"}, "UserPromptSubmit", "cursor"
        )
        self.assertEqual({"continue": False, "user_message": "hold"}, prompt)
        stop = self.kernel.adapt_hook_output(
            {"decision": "block", "reason": "finish"}, "Stop", "cursor"
        )
        self.assertEqual("finish", stop["followup_message"])
        self.assertIn("additional_context", stop)

    def test_cursor_document_fail_closed_on_three_events(self):
        document = self.surfaces.cursor_hooks_document()
        self.assertEqual(1, document["version"])
        closed = {"preToolUse", "beforeShellExecution", "beforeReadFile"}
        self.assertEqual(
            {
                "sessionStart",
                "beforeSubmitPrompt",
                "preToolUse",
                "postToolUse",
                "postToolUseFailure",
                "subagentStart",
                "subagentStop",
                "stop",
                "preCompact",
                "sessionEnd",
                "beforeShellExecution",
                "afterShellExecution",
                "beforeMCPExecution",
                "afterMCPExecution",
                "beforeReadFile",
                "afterFileEdit",
                "beforeTabFileRead",
                "afterTabFileEdit",
                "afterAgentResponse",
                "afterAgentThought",
                "workspaceOpen",
            },
            set(document["hooks"]),
        )
        for event, entries in document["hooks"].items():
            self.assertIn("hooks/launch.py", entries[0]["command"])
            self.assertEqual(30, entries[0]["timeout"])
            self.assertNotEqual("http", entries[0].get("type"))
            self.assertLessEqual(len(entries[0]["command"]), self.hosts.HOOK_COMMAND_MAX_CHARS)
            if event in closed:
                self.assertTrue(entries[0]["failClosed"])
            else:
                self.assertNotIn("failClosed", entries[0])

    def test_antigravity_shapes_are_not_swapped_and_deny_is_json(self):
        document = self.surfaces.antigravity_hooks_document()
        spec = document["chaos-engine"]
        for event in ("PreToolUse", "PostToolUse"):
            self.assertIn("matcher", spec[event][0])
            self.assertIn("hooks", spec[event][0])
        for event in ("SessionStart", "PreInvocation", "PostInvocation", "Stop"):
            self.assertNotIn("matcher", spec[event][0])
            self.assertEqual("command", spec[event][0]["type"])
            self.assertEqual(1, len(spec[event]))
        self.assertEqual(set(spec["SessionStart"][0]), set(spec["PostInvocation"][0]))
        observed = self.kernel.adapt_hook_output(
            {"decision": "block", "reason": "no"}, "PostInvocation", "antigravity"
        )
        self.assertEqual({}, observed)
        self.assertNotIn("terminationBehavior", observed)
        self.assertNotIn("decision", observed)
        deny = self.kernel.adapt_hook_output(
            {"decision": "block", "reason": "no"}, "PreToolUse", "antigravity"
        )
        self.assertEqual({"decision": "deny", "reason": "no"}, deny)
        stop = self.kernel.adapt_hook_output(
            {"decision": "block", "reason": "keep going"}, "Stop", "antigravity"
        )
        self.assertEqual({"decision": "continue", "reason": "keep going"}, stop)

    def test_antigravity_guard_process_exit_is_zero(self):
        payload = json.dumps(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "Bash",
                "tool_input": {"command": "rm -rf /"},
            }
        )
        env = os.environ.copy()
        env["CHAOS_ENGINE_HOST"] = "antigravity"
        completed = subprocess.run(
            [sys.executable, str(hooks_root(ROOT) / "guard.py")],
            input=payload,
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)
        rendered = json.loads(completed.stdout)
        self.assertEqual("deny", rendered["decision"])

    def test_trace_is_off_by_default_and_one_line_when_set(self):
        secret = "SECRET-PROMPT-VALUE"
        payload = json.dumps(
            {
                "hook_event_name": "preToolUse",
                "conversation_id": "sess-9",
                "tool_call_id": "call-9",
                "prompt": secret,
                "tool_input": {"command": secret},
            }
        )
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            unset = project / "unset.log"
            env = os.environ.copy()
            env.pop("CE_HOOK_TRACE", None)
            subprocess.run(
                [sys.executable, str(hooks_root(ROOT) / "launch.py"), "cursor"],
                input=payload,
                capture_output=True,
                text=True,
                cwd=project,
                env=env,
                check=False,
            )
            self.assertFalse(unset.exists())
            trace = project / "trace.log"
            env["CE_HOOK_TRACE"] = str(trace)
            subprocess.run(
                [sys.executable, str(hooks_root(ROOT) / "launch.py"), "cursor"],
                input=payload,
                capture_output=True,
                text=True,
                cwd=project,
                env=env,
                check=False,
            )
            lines = trace.read_text(encoding="utf-8").splitlines()
            self.assertEqual(1, len(lines))
            self.assertNotIn(secret, lines[0])
            host, event, session, tool_call, pid, *trace_identity = lines[0].split("\t")
            self.assertEqual("T0", trace_identity[0])
            self.assertEqual("cursor", host)
            self.assertEqual("preToolUse", event)
            self.assertEqual("sess-9", session)
            self.assertEqual("call-9", tool_call)
            self.assertTrue(pid.isdigit())

    def test_opencode_plugin_denies_allows_and_does_not_hang(self):
        matrix = (references_root(ROOT) / "host-parity-matrix.md").read_text(encoding="utf-8")
        gap = next(line for line in matrix.splitlines() if line.startswith("| GAP-OPENCODE-HOOKS |"))
        self.assertNotIn("six V1 names", gap)
        self.assertIn(
            "tool.execute.before, tool.execute.after, session.created, and session.idle are not registered",
            gap,
        )
        official = next(line for line in matrix.splitlines() if line.startswith("| OpenCode |"))
        cells = [cell.strip() for cell in official.strip().strip("|").split("|")]
        registered = [part.strip() for part in cells[2].split(",")]
        omitted = [part.strip() for part in cells[3].split(",")]
        self.assertIn("execute.before", registered)
        self.assertIn("execute.after", registered)
        self.assertEqual(
            ["tool.execute.before", "tool.execute.after", "session.created", "session.idle"],
            omitted,
        )
        source = self.surfaces.opencode_plugin_source()
        for name in self.surfaces.OPENCODE_NATIVE_EVENTS:
            self.assertIn(name, source)
            self.assertNotIn(name, self.hosts.REQUIRED_HOOK_EVENTS)
        for banned in (
            "tool.execute.before",
            "tool.execute.after",
            "session.created",
            "session.idle",
            '"execute.before":',
            '"execute.after":',
            "chaos-engine-receipt.js",
            "plugin-adapters",
        ):
            self.assertNotIn(banned, source)
        self.assertIn('ctx.tool.hook("execute.before"', source)
        self.assertIn('ctx.tool.hook("execute.after"', source)
        self.assertIn('ctx.session.hook("prompt"', source)
        self.assertIn("Plugin.define", source)
        capability = self.kernel.HOST_CAPABILITIES["opencode"]
        self.assertFalse(capability.process_exit2_honored)
        self.assertEqual(
            {
                "execute.before": "PreToolUse",
                "prompt": "UserPromptSubmit",
                "execute.after": "PostToolUse",
            },
            dict(capability.event_aliases),
        )
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fake = textwrap.dedent(
                """\
                import json, os, sys, threading
                mode = os.environ.get("FAKE_GUARD", "allow")
                raw = sys.stdin.read()
                open(os.environ["FAKE_STDIN"], "w", encoding="utf-8").write(raw)
                if mode == "sleep":
                    threading.Event().wait()
                if mode == "crash":
                    sys.exit(2)
                if mode == "empty":
                    sys.exit(0)
                if mode in {"deny", "split-deny", "prompt-deny", "after-deny"}:
                    print(json.dumps({"decision": "block", "reason": "nope"}), flush=True)
                    sys.exit(2)
                if mode == "bad":
                    print("not-json", flush=True)
                    sys.exit(2)
                if mode == "prompt-extra":
                    print(json.dumps({"decision": "allow", "additionalContext": "note"}))
                else:
                    print(json.dumps({"decision": "allow"}))
                """
            )
            driver = textwrap.dedent(
                """\
                import plugin from "./plugin.js";

                function domain() {
                  const hooks = {};
                  return {
                    hooks,
                    async hook(name, fn) {
                      hooks[name] = fn;
                    },
                  };
                }

                const session = domain();
                const tool = domain();
                const permission = domain();
                const shell = domain();
                await plugin.setup({
                  location: { directory: process.cwd() },
                  session,
                  tool,
                  permission,
                  shell,
                });
                const mode = process.argv[2];
                const expected = {
                  session: [
                    "prompt", "context", "compaction", "generate", "title",
                    "experimental.model.resolve", "model.request", "http.request",
                    "http.response", "experimental.ws.handshake", "experimental.ws.send",
                    "experimental.ws.receive", "retry", "fork",
                  ],
                  tool: ["execute.before", "execute.after"],
                  permission: ["evaluate"],
                  shell: ["create.before"],
                };
                const domains = { session, tool, permission, shell };
                for (const [bucket, names] of Object.entries(expected)) {
                  for (const name of names) {
                    if (typeof domains[bucket].hooks[name] !== "function") {
                      throw new Error("missing " + bucket + " " + name);
                    }
                  }
                }
                for (const banned of ["tool.execute.before", "tool.execute.after", "session.created", "session.idle"]) {
                  if (session.hooks[banned] || tool.hooks[banned] || permission.hooks[banned] || shell.hooks[banned]) {
                    throw new Error("v1 registered " + banned);
                  }
                }
                if (mode === "register") {
                  console.log("registered-ok");
                  process.exit(0);
                }
                try {
                  if (mode === "split" || mode === "split-deny") {
                    await tool.hooks["execute.before"]({
                      tool: "bash",
                      sessionID: "ses-split",
                      callID: "call-split",
                      input: { command: "printf hi" },
                    });
                    console.log("allowed");
                  } else if (mode === "args") {
                    await tool.hooks["execute.before"]({
                      tool: "bash",
                      sessionID: "ses-args",
                      callID: "call-args",
                      args: { command: "printf args" },
                    });
                    console.log("allowed");
                  } else if (mode === "prompt-extra" || mode === "prompt-deny") {
                    const event = { prompt: { text: "hello" }, sessionID: "ses-p" };
                    await session.hooks.prompt(event);
                    console.log("prompt:" + JSON.stringify(event.prompt.text));
                  } else if (mode === "after" || mode === "after-deny") {
                    await tool.hooks["execute.after"]({
                      tool: "bash",
                      sessionID: "ses-a",
                      callID: "call-a",
                      input: { command: "printf hidden" },
                      result: { stdout: "AKIAIOSFODNN7EXAMPLE", stderr: "" },
                    });
                    console.log("after-ok");
                  } else {
                    await tool.hooks["execute.before"]({ tool: "bash", input: { command: "true" } });
                    console.log("allowed");
                  }
                } catch (error) {
                  console.log("threw:" + error.message);
                }
                """
            )

            def prepare(directory: Path) -> None:
                (directory / "package.json").write_text('{"type":"module"}\n', encoding="utf-8")
                (directory / "plugin.js").write_text(source, encoding="utf-8")
                stub = directory / "node_modules" / "@opencode" / "plugin"
                stub.mkdir(parents=True, exist_ok=True)
                (stub / "package.json").write_text(
                    '{"type":"module","main":"index.js"}\n', encoding="utf-8"
                )
                (stub / "index.js").write_text(
                    "export const Plugin = { define(definition) { return definition; } };\n",
                    encoding="utf-8",
                )
                (directory / "driver.mjs").write_text(driver, encoding="utf-8")

            prepare(root)

            def run(mode: str, timeout_ms: str | None = None) -> subprocess.CompletedProcess[str]:
                hooks = root / ".chaos-engine" / "hooks"
                hooks.mkdir(parents=True, exist_ok=True)
                (hooks / "launch.py").write_text(fake, encoding="utf-8")
                env = os.environ.copy()
                env["FAKE_GUARD"] = mode
                env["FAKE_STDIN"] = str(root / "stdin.txt")
                env["CE_OPENCODE_PYTHON"] = sys.executable
                if timeout_ms:
                    env["CE_OPENCODE_GUARD_TIMEOUT_MS"] = timeout_ms
                timeout = 30 if mode == "register" else 10
                return subprocess.run(
                    [node, str(root / "driver.mjs"), mode],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    env=env,
                    check=False,
                    timeout=timeout,
                )

            registered = run("register")
            self.assertIn("registered-ok", registered.stdout, registered.stderr)
            allowed = run("allow")
            self.assertIn("allowed", allowed.stdout, allowed.stderr)
            recorded = json.loads((root / "stdin.txt").read_text(encoding="utf-8"))
            self.assertEqual("PreToolUse", recorded["hook_event_name"])
            split = run("split")
            self.assertIn("allowed", split.stdout, split.stderr)
            split_recorded = json.loads((root / "stdin.txt").read_text(encoding="utf-8"))
            self.assertEqual({"command": "printf hi"}, split_recorded["tool_input"])
            self.assertEqual("ses-split", split_recorded["session_id"])
            self.assertEqual("call-split", split_recorded["tool_use_id"])
            self.assertLess(len("ses-split"), 16)
            self.assertLess(len("call-split"), 16)
            args_mode = run("args")
            self.assertIn("allowed", args_mode.stdout, args_mode.stderr)
            args_recorded = json.loads((root / "stdin.txt").read_text(encoding="utf-8"))
            self.assertEqual({"command": "printf args"}, args_recorded["tool_input"])
            self.assertEqual("ses-args", args_recorded["session_id"])
            self.assertEqual("call-args", args_recorded["tool_use_id"])
            split_deny = run("split-deny")
            self.assertIn("threw:nope", split_deny.stdout, split_deny.stderr)
            denied = run("deny")
            self.assertIn("threw:nope", denied.stdout, denied.stderr)
            crashed = run("crash")
            self.assertIn("threw:", crashed.stdout, crashed.stderr)
            self.assertNotIn("allowed", crashed.stdout)
            self.assertIn("invalid JSON", crashed.stdout)
            blank = run("empty")
            self.assertIn("threw:", blank.stdout, blank.stderr)
            self.assertNotIn("allowed", blank.stdout)
            self.assertIn("invalid JSON", blank.stdout)
            garbage = run("bad")
            self.assertIn("threw:", garbage.stdout, garbage.stderr)
            self.assertNotIn("allowed", garbage.stdout)
            self.assertIn("invalid JSON", garbage.stdout)
            prompt_extra = run("prompt-extra")
            self.assertIn('prompt:"hello\\nnote"', prompt_extra.stdout, prompt_extra.stderr)
            self.assertNotIn("threw:", prompt_extra.stdout)
            prompt_recorded = json.loads((root / "stdin.txt").read_text(encoding="utf-8"))
            self.assertEqual("UserPromptSubmit", prompt_recorded["hook_event_name"])
            self.assertEqual("hello", prompt_recorded["prompt"])
            self.assertEqual("ses-p", prompt_recorded["session_id"])
            prompt_deny = run("prompt-deny")
            self.assertIn('prompt:"hello"', prompt_deny.stdout, prompt_deny.stderr)
            self.assertNotIn("threw:", prompt_deny.stdout)
            after_deny = run("after-deny")
            self.assertIn("after-ok", after_deny.stdout, after_deny.stderr)
            self.assertNotIn("threw:", after_deny.stdout)
            after_recorded = json.loads((root / "stdin.txt").read_text(encoding="utf-8"))
            self.assertEqual("PostToolUse", after_recorded["hook_event_name"])
            self.assertIn("AKIAIOSFODNN7EXAMPLE", str(after_recorded["tool_response"]))
            env_missing = os.environ.copy()
            env_missing["CE_OPENCODE_PYTHON"] = str(root / "missing-python")
            env_missing["CE_OPENCODE_GUARD_TIMEOUT_MS"] = "200"
            env_missing["FAKE_STDIN"] = str(root / "stdin.txt")
            quick = subprocess.run(
                [node, str(root / "driver.mjs"), "allow"],
                cwd=root,
                capture_output=True,
                text=True,
                env=env_missing,
                check=False,
                timeout=5,
            )
            self.assertIn("threw:", quick.stdout, quick.stderr)
            self.assertIn("Python", quick.stdout)
            timed = run("sleep", timeout_ms="50")
            self.assertIn("threw:", timed.stdout, timed.stderr)
            self.assertIn("timed out", timed.stdout)

            bare = root / "bare"
            bare.mkdir()
            prepare(bare)
            bare_env = os.environ.copy()
            bare_env["CE_OPENCODE_PYTHON"] = sys.executable
            bare_env.pop("FAKE_GUARD", None)
            missing_launch = subprocess.run(
                [node, str(bare / "driver.mjs"), "allow"],
                cwd=bare,
                capture_output=True,
                text=True,
                env=bare_env,
                check=False,
                timeout=15,
            )
            self.assertIn("threw:", missing_launch.stdout, missing_launch.stderr)
            self.assertIn("invalid JSON", missing_launch.stdout)
            self.assertNotIn("allowed", missing_launch.stdout)

    def test_multi_source_hook_documents_and_user_layer_deferral_trace(self):
        # 1. Verify every generated project hook document registers at most one
        # ChaosEngine launch.py entry per lifecycle event (#106, #108).
        cursor_doc = self.surfaces.cursor_hooks_document()
        for event, entries in cursor_doc["hooks"].items():
            launch_entries = [
                e for e in entries if isinstance(e, dict) and "hooks/launch.py" in str(e.get("command", ""))
            ]
            self.assertEqual(1, len(launch_entries), f"cursor {event}: {entries}")

        agy_doc = self.surfaces.antigravity_hooks_document()
        agy_spec = agy_doc["chaos-engine"]
        for event, entries in agy_spec.items():
            if event in self.surfaces.ANTIGRAVITY_MATCHER_EVENTS:
                commands = [
                    h.get("command", "")
                    for group in entries
                    if isinstance(group, dict)
                    for h in group.get("hooks", [])
                    if isinstance(h, dict)
                ]
            else:
                commands = [h.get("command", "") for h in entries if isinstance(h, dict)]
            launch_cmds = [c for c in commands if "hooks/launch.py" in str(c)]
            self.assertEqual(1, len(launch_cmds), f"antigravity {event}: {entries}")

        for host_name in ("claude", "grok"):
            doc = json.loads(self.hosts.lifecycle_hooks_document(host_name).decode("utf-8"))
            for event, groups in doc["hooks"].items():
                commands = [
                    h.get("command", "")
                    for group in groups
                    if isinstance(group, dict)
                    for h in group.get("hooks", [])
                    if isinstance(h, dict)
                ]
                launch_cmds = [c for c in commands if "hooks/launch.py" in str(c)]
                self.assertEqual(1, len(launch_cmds), f"{host_name} {event}: {groups}")

        copilot_doc = json.loads(self.hosts.copilot_hooks_document().decode("utf-8"))
        for event, entries in copilot_doc["hooks"].items():
            launch_entries = [
                e for e in entries if isinstance(e, dict) and "hooks/launch.py" in str(e.get("bash", ""))
            ]
            self.assertEqual(1, len(launch_entries), f"copilot {event}: {entries}")

        # 2. Simulate a host firing hooks/launch.py with CE_HOOK_TRACE across
        # project hook and --layer user (including foreign host env and active
        # project layer markers).
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            hooks_dir = project / ".chaos-engine" / "hooks"
            hooks_dir.mkdir(parents=True, exist_ok=True)
            (project / ".chaos-engine" / "install.py").write_text("# install\n", encoding="utf-8")
            (hooks_dir / ".layer").write_text("project\n", encoding="utf-8")
            guard_hits = project / "guard-hits.log"
            (hooks_dir / "guard.py").write_text(
                textwrap.dedent(
                    f"""\
                    import json, sys
                    raw = sys.stdin.read()
                    with open({str(guard_hits)!r}, "a", encoding="utf-8") as fh:
                        fh.write(raw.strip() + "\\n")
                    print(json.dumps({{"decision": "allow"}}))
                    """
                ),
                encoding="utf-8",
            )
            sessions_dir = project / ".chaos-engine-state" / "sessions"
            sessions_dir.mkdir(parents=True, exist_ok=True)
            (sessions_dir / "sess-108.layer").write_text("project\n", encoding="utf-8")

            payload = json.dumps(
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-108",
                    "tool_use_id": "call-108",
                    "tool_name": "Bash",
                    "tool_input": {"command": "git status"},
                    "cwd": str(project),
                }
            )
            project_trace = project / "project-trace.log"
            base_env = os.environ.copy()
            base_env.pop("GROK_HOOK_EVENT", None)
            base_env.pop("CLAUDE_CODE_ENTRYPOINT", None)
            base_env.pop("CURSOR_TRACE_ID", None)
            base_env["CE_HOOK_TRACE"] = str(project_trace)

            # Project hook fires and executes guard once.
            proj_res = subprocess.run(
                [sys.executable, str(hooks_root(ROOT) / "launch.py"), "claude", "PreToolUse"],
                input=payload,
                capture_output=True,
                text=True,
                cwd=project,
                env=base_env,
                check=False,
            )
            self.assertEqual(0, proj_res.returncode, proj_res.stderr)
            self.assertEqual({"decision": "allow"}, json.loads(proj_res.stdout))
            self.assertEqual(1, len(project_trace.read_text(encoding="utf-8").splitlines()))
            self.assertEqual(1, len(guard_hits.read_text(encoding="utf-8").splitlines()))

            # User-layer duplicate for active project session defers cleanly (exit 0, 0 extra guard runs).
            user_res = subprocess.run(
                [sys.executable, str(hooks_root(ROOT) / "launch.py"), "claude", "PreToolUse", "--layer", "user"],
                input=payload,
                capture_output=True,
                text=True,
                cwd=project,
                env=base_env,
                check=False,
            )
            self.assertEqual(0, user_res.returncode, user_res.stderr)
            self.assertEqual("", user_res.stdout.strip())
            self.assertEqual(1, len(guard_hits.read_text(encoding="utf-8").splitlines()))

            # Foreign host env (GROK_HOOK_EVENT / CURSOR_TRACE_ID) on user layer also defers cleanly.
            for env_key, env_val in (("GROK_HOOK_EVENT", "PreToolUse"), ("CURSOR_TRACE_ID", "trace-1")):
                foreign_env = dict(base_env)
                foreign_env[env_key] = env_val
                foreign_payload = json.dumps(
                    {
                        "hook_event_name": "PreToolUse",
                        "session_id": "sess-unmarked",
                        "tool_use_id": "call-foreign",
                        "tool_name": "Bash",
                        "tool_input": {"command": "git status"},
                        "cwd": str(project),
                    }
                )
                foreign_res = subprocess.run(
                    [sys.executable, str(hooks_root(ROOT) / "launch.py"), "claude", "PreToolUse", "--layer", "user"],
                    input=foreign_payload,
                    capture_output=True,
                    text=True,
                    cwd=project,
                    env=foreign_env,
                    check=False,
                )
                self.assertEqual(0, foreign_res.returncode, foreign_res.stderr)
                self.assertEqual("", foreign_res.stdout.strip())
                self.assertEqual(1, len(guard_hits.read_text(encoding="utf-8").splitlines()))

        # 3. Verify Cursor preToolUse and stop payloads normalize and render accurately.
        cursor_pre = self.kernel.normalize_event(
            {
                "hook_event_name": "preToolUse",
                "conversation_id": "conv-106",
                "tool_call_id": "tc-106",
                "tool_name": "Shell",
                "tool_input": {"command": "echo ok"},
            },
            "cursor",
        )
        self.assertEqual("PreToolUse", cursor_pre.name)
        self.assertEqual("conv-106", cursor_pre.session_id)
        self.assertEqual("tc-106", cursor_pre.tool_call_id)
        self.assertEqual(
            {"permission": "deny", "user_message": "blocked", "agent_message": "blocked"},
            self.kernel.adapt_hook_output({"decision": "block", "reason": "blocked"}, "PreToolUse", "cursor"),
        )
        cursor_stop = self.kernel.normalize_event(
            {"hook_event_name": "stop", "conversation_id": "conv-106"},
            "cursor",
        )
        self.assertEqual("Stop", cursor_stop.name)
        rendered_stop = self.kernel.adapt_hook_output(
            {"decision": "block", "reason": "continue working"}, "Stop", "cursor"
        )
        self.assertEqual("continue working", rendered_stop["followup_message"])
        self.assertIn("additional_context", rendered_stop)

    def test_cursor_shell_strreplace_and_multiedit_reach_the_guard(self):
        """Cursor Shell and edit tools must not be matcher-short-circuited."""
        launch_path = hooks_root(ROOT) / "launch.py"
        payloads = (
            ("PreToolUse", "Shell", {"command": "rm -rf /tmp/nope"}),
            ("PostToolUse", "Shell", {"command": "rm -rf /tmp/nope"}),
            ("PreToolUse", "StrReplace", {"path": "a.py", "old_string": "a", "new_string": "b"}),
            ("PostToolUse", "StrReplace", {"path": "a.py", "old_string": "a", "new_string": "b"}),
            ("PreToolUse", "MultiEdit", {"path": "a.py", "replacements": []}),
            ("PostToolUse", "MultiEdit", {"path": "a.py", "replacements": []}),
        )
        for event, tool, tool_input in payloads:
            with self.subTest(event=event, tool=tool):
                data = json.dumps(
                    {"hook_event_name": event, "tool_name": tool, "tool_input": tool_input}
                )
                self.assertEqual(data, self.launch.apply_matchers(launch_path, data, event))

    def test_mutation_aliases_are_accepted_by_matchers(self):
        policy = json.loads((hooks_root(ROOT) / "matchers.json").read_text(encoding="utf-8"))
        shell_tools = {"PowerShell", "Bash"}
        for bucket in ("preventive", "observational"):
            pattern = re.compile("(?:" + "|".join(policy[bucket]) + ")", re.I)
            for raw, canonical in self.kernel.TOOL_ALIASES.items():
                if canonical not in {"Write", "Edit", "apply_patch", *shell_tools}:
                    continue
                with self.subTest(bucket=bucket, raw=raw, canonical=canonical):
                    self.assertIsNotNone(pattern.fullmatch(raw), raw)

    def test_claude_pretooluse_callback_exception_fails_closed(self):
        lifecycle = load(hooks_root(ROOT) / "lifecycle.py", "ce_hook_parity_lifecycle_closed")

        def boom(_event, _host):
            raise RuntimeError("boom")

        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = lifecycle.run_hook_protocol(
                json.dumps(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "Bash",
                        "tool_input": {"command": "true"},
                    }
                ),
                {"PreToolUse": boom},
                host_for_input=lambda _raw: "claude",
                adapt_output=self.kernel.adapt_hook_output,
            )
        self.assertEqual(2, code)
        self.assertEqual("", stdout.getvalue().strip())
        rendered = [
            line for line in stderr.getvalue().splitlines() if line.strip().startswith("{")
        ]
        self.assertTrue(rendered, stderr.getvalue())
        payload = json.loads(rendered[-1])
        self.assertEqual("block", payload.get("decision"))
        self.assertEqual(lifecycle.HOOK_PROTOCOL_ERROR, payload.get("reason"))

    def test_symlinked_guard_is_refused_in_launch_py(self):
        """launch.py must deny when the guard file is a symlink."""
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            hooks_dir = project / ".chaos-engine" / "hooks"
            hooks_dir.mkdir(parents=True, exist_ok=True)
            real_guard = project / "real_guard.py"
            real_guard.write_text('import json; print(json.dumps({"decision": "allow"}))\n', encoding="utf-8")
            link = hooks_dir / "guard.py"
            link.symlink_to(real_guard)
            (project / ".chaos-engine" / "install.py").write_text("# install\n", encoding="utf-8")
            payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash"})
            res = subprocess.run(
                [sys.executable, str(hooks_root(ROOT) / "launch.py"), "claude"],
                input=payload,
                capture_output=True,
                text=True,
                cwd=project,
                env=os.environ.copy(),
                check=False,
            )
            self.assertEqual(2, res.returncode)
            result = json.loads(res.stdout)
            self.assertEqual("block", result.get("decision"))
            self.assertIn("symlink", result.get("reason", "").lower())

    def test_bom_stripped_before_payload_parse_in_launch_py(self):
        """launch.py must decode stdin as UTF-8 and strip a leading BOM."""
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            hooks_dir = project / ".chaos-engine" / "hooks"
            hooks_dir.mkdir(parents=True, exist_ok=True)
            guard_log = project / "guard.log"
            (hooks_dir / "guard.py").write_text(
                f'import json, sys; raw=sys.stdin.read(); open({str(guard_log)!r},"w",encoding="utf-8").write(raw); print(json.dumps({{"decision":"allow"}}))',
                encoding="utf-8",
            )
            (project / ".chaos-engine" / "install.py").write_text("# install\n", encoding="utf-8")
            bom = "\ufeff"
            payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash"})
            res = subprocess.run(
                [sys.executable, str(hooks_root(ROOT) / "launch.py"), "claude"],
                input=(bom + payload).encode("utf-8"),
                capture_output=True,
                text=False,
                cwd=project,
                env=os.environ.copy(),
                check=False,
            )
            self.assertEqual(0, res.returncode)
            written = guard_log.read_text(encoding="utf-8")
            self.assertFalse(written.startswith("\ufeff"))
            parsed = json.loads(written)
            self.assertEqual("PreToolUse", parsed["hook_event_name"])

    def test_bom_stripped_before_payload_parse_in_launch_js(self):
        """launch.js must decode stdin as UTF-8 and strip a leading BOM."""
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            hooks_dir = project / ".chaos-engine" / "hooks"
            hooks_dir.mkdir(parents=True, exist_ok=True)
            guard_log = project / "guard.log"
            (hooks_dir / "guard.py").write_text(
                f'import json, sys; raw=sys.stdin.read(); open({str(guard_log)!r},"w",encoding="utf-8").write(raw); print(json.dumps({{"decision":"allow"}}))',
                encoding="utf-8",
            )
            (project / ".chaos-engine" / "install.py").write_text("# install\n", encoding="utf-8")
            bom = "\ufeff"
            payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash"})
            res = subprocess.run(
                [node, str(hooks_root(ROOT) / "launch.js"), "claude"],
                input=(bom + payload).encode("utf-8"),
                capture_output=True,
                text=False,
                cwd=project,
                env=os.environ.copy(),
                check=False,
            )
            self.assertEqual(0, res.returncode)
            written = guard_log.read_text(encoding="utf-8")
            self.assertFalse(written.startswith("\ufeff"))
            parsed = json.loads(written)
            self.assertEqual("PreToolUse", parsed["hook_event_name"])

    def test_symlinked_guard_is_refused_in_launch_js(self):
        """launch.js must deny when the guard file is a symlink."""
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            hooks_dir = project / ".chaos-engine" / "hooks"
            hooks_dir.mkdir(parents=True, exist_ok=True)
            real_guard = project / "real_guard.py"
            real_guard.write_text('import json; print(json.dumps({"decision": "allow"}))\n', encoding="utf-8")
            link = hooks_dir / "guard.py"
            link.symlink_to(real_guard)
            (project / ".chaos-engine" / "install.py").write_text("# install\n", encoding="utf-8")
            payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash"})
            res = subprocess.run(
                [node, str(hooks_root(ROOT) / "launch.js"), "claude"],
                input=payload.encode("utf-8"),
                capture_output=True,
                text=False,
                cwd=project,
                env=os.environ.copy(),
                check=False,
            )
            self.assertEqual(2, res.returncode)
            result = json.loads(res.stdout)
            self.assertEqual("block", result.get("decision"))
            self.assertIn("symlink", result.get("reason", "").lower())


class RetrieveGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.justification = load(
            hooks_root(ROOT) / "retrieve_justification.py", "ce_hook_parity_retrieve"
        )
        cls.shim = load(hooks_root(ROOT) / "receipt_shim.py", "ce_hook_parity_shim")

    def test_skill_shell_and_prompt_expansion_share_pretool_denies(self):
        justify = self.justification
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            docs = project / "docs"
            docs.mkdir()
            (docs / "a.md").write_text("x\n", encoding="utf-8")
            command = "cat docs/*.md"
            baseline = justify.file_read_block_reason(
                project=project,
                event_name="PreToolUse",
                tool_name="Bash",
                tool_input={"command": command},
                commands=(command,),
                session_id="base",
            )
            self.assertIsNotNone(baseline)
            for event_name in ("PreSkillShellCommand", "UserPromptExpansion"):
                with self.subTest(event_name=event_name, gate="read"):
                    reason = justify.file_read_block_reason(
                        project=project,
                        event_name=event_name,
                        tool_name="Bash",
                        tool_input={"command": command},
                        commands=(command,),
                        session_id=event_name,
                    )
                    self.assertEqual(baseline, reason)
                with self.subTest(event_name=event_name, gate="edit"):
                    blocked = justify.impact_edit_block_reason(
                        project=project,
                        event_name=event_name,
                        tool_name="Edit",
                        session_id=event_name,
                        tool_input={"file_path": "kept.txt"},
                    )
                    self.assertTrue(blocked.startswith(justify.IMPACT_EDIT_BLOCK), blocked)
                    self.assertIn("kept.txt", blocked)
            for event_name in ("PermissionRequest", "PostToolUse"):
                with self.subTest(event_name=event_name, gate="read"):
                    self.assertIsNone(
                        justify.file_read_block_reason(
                            project=project,
                            event_name=event_name,
                            tool_name="Bash",
                            tool_input={"command": command},
                            commands=(command,),
                            session_id=event_name,
                        )
                    )
                with self.subTest(event_name=event_name, gate="edit"):
                    self.assertIsNone(
                        justify.impact_edit_block_reason(
                            project=project,
                            event_name=event_name,
                            tool_name="Edit",
                            session_id=event_name,
                            tool_input={"file_path": "kept.txt"},
                        )
                    )

    def test_shim_edit_tools_and_graph_commands_clear_owe(self):
        self.assertIn("antigravity", self.shim.SHIM_HOSTS)
        self.assertIn("apply_patch", self.justification.EDIT_TOOLS)
        self.assertNotIn("cursor", self.justification.INSTRUCTION_ONLY_HOSTS)
        self.assertNotIn("opencode", self.justification.INSTRUCTION_ONLY_HOSTS)
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            with self.assertRaises(ValueError):
                self.justification.record_instruction_only_impact_line(project, "cursor")
            for command in (
                "graphify query hooks",
                "graphify explain hooks",
                "graphify affected hooks/kernel.py",
                "graphify path a b",
                "graphify god-nodes",
            ):
                session = "clear-" + command.split()[1]
                self.justification._mark_session(project, session, owe=True)
                self.assertIsNotNone(self.justification.session_retrieve_gap(project, session))
                self.justification.file_read_block_reason(
                    project=project,
                    event_name="PreToolUse",
                    tool_name="Bash",
                    tool_input={"command": command},
                    commands=(command,),
                    session_id=session,
                )
                self.assertIsNone(
                    self.justification.session_retrieve_gap(project, session), command
                )
            echoed = "echo graphify query hooks"
            session = "keep-echo"
            self.justification._mark_session(project, session, owe=True)
            self.justification.file_read_block_reason(
                project=project,
                event_name="PreToolUse",
                tool_name="Bash",
                tool_input={"command": echoed},
                commands=(echoed,),
                session_id=session,
            )
            self.assertIsNotNone(self.justification.session_retrieve_gap(project, session), echoed)
            for command in ("graphify diagnose", "graphify cluster-only"):
                session = "keep-" + command.split()[1]
                self.justification._mark_session(project, session, owe=True)
                self.justification.file_read_block_reason(
                    project=project,
                    event_name="PreToolUse",
                    tool_name="Bash",
                    tool_input={"command": command},
                    commands=(command,),
                    session_id=session,
                )
                self.assertIsNotNone(
                    self.justification.session_retrieve_gap(project, session), command
                )

    def test_branch_delta_edit_clears_and_ledger_write_is_atomic(self):
        justification = self.justification
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            subprocess.run(["git", "init"], cwd=project, check=True, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "dev@example.com"], cwd=project, check=True
            )
            subprocess.run(["git", "config", "user.name", "Dev"], cwd=project, check=True)
            target = project / "kept.txt"
            target.write_text("a\n", encoding="utf-8")
            subprocess.run(["git", "add", "kept.txt"], cwd=project, check=True)
            subprocess.run(
                ["git", "commit", "-m", "init"], cwd=project, check=True, capture_output=True
            )
            target.write_text("b\n", encoding="utf-8")
            (project / "other.txt").write_text("c\n", encoding="utf-8")
            justification._mark_session(project, "s", owe=True)
            allowed = justification.impact_edit_block_reason(
                project=project,
                event_name="PreToolUse",
                tool_name="Edit",
                session_id="s",
                tool_input={"file_path": "kept.txt"},
            )
            self.assertIsNone(allowed)
            self.assertIsNone(justification.session_retrieve_gap(project, "s"))
            blocked = justification.impact_edit_block_reason(
                project=project,
                event_name="PreToolUse",
                tool_name="apply_patch",
                session_id="outside",
                tool_input={"file_path": "other.txt"},
            )
            self.assertIsNotNone(blocked)
            called = {}
            real = justification.os.replace

            def spy(source, destination):
                called["yes"] = True
                return real(source, destination)

            with mock.patch.object(justification.os, "replace", side_effect=spy):
                justification._write_payload(project, {"schemaVersion": 1, "citations": []})
            self.assertTrue(called.get("yes"))
            ledger = project / ".chaos-engine-state" / "retrieve-justification.json"
            json.loads(ledger.read_text(encoding="utf-8"))
            self.assertEqual([], list(ledger.parent.glob(".retrieve-justification.*.tmp")))

    def test_prepend_macos_path_on_darwin(self):
        """launch.py must prepend /opt/homebrew/bin and ~/.local/bin on darwin."""
        launch = load(hooks_root(ROOT) / "launch.py", "ce_test_prepend_darwin")
        homebrew = "/opt/homebrew/bin"
        local_bin = str(Path("~/.local/bin").expanduser())
        with mock.patch.object(launch.sys, "platform", "darwin"), \
             mock.patch("pathlib.Path.is_dir", return_value=True):
            env = os.environ.copy()
            original_path = env.get("PATH", "")
            try:
                env["PATH"] = "/usr/bin"
                with mock.patch.dict(os.environ, env, clear=False):
                    launch._prepend_macos_path_if_needed()
                    new_path = os.environ.get("PATH", "")
                expected = homebrew + os.pathsep + local_bin + os.pathsep + "/usr/bin"
                self.assertEqual(expected, new_path)
            finally:
                if original_path:
                    os.environ["PATH"] = original_path
                else:
                    os.environ.pop("PATH", None)

    def test_prepend_macos_path_skipped_on_linux(self):
        """launch.py must leave PATH unchanged on linux."""
        launch = load(hooks_root(ROOT) / "launch.py", "ce_test_prepend_linux")
        with mock.patch.object(launch.sys, "platform", "linux"):
            env = os.environ.copy()
            original_path = env.get("PATH", "")
            launch._prepend_macos_path_if_needed()
            new_path = os.environ.get("PATH", "")
            self.assertEqual(original_path, new_path)

    def test_launch_js_prepend_macos_path_on_darwin(self):
        """launch.js must prepend /opt/homebrew/bin and ~/.local/bin on darwin."""
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            hooks_dir = project / ".chaos-engine" / "hooks"
            hooks_dir.mkdir(parents=True, exist_ok=True)
            guard_log = project / "guard.log"
            (hooks_dir / "guard.py").write_text(
                f'import json, sys, os; open({str(guard_log)!r},"w",encoding="utf-8").write(os.environ.get("PATH",""))',
                encoding="utf-8",
            )
            (project / ".chaos-engine" / "install.py").write_text("# install\n", encoding="utf-8")
            payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash"})
            env = os.environ.copy()
            original_path = env.get("PATH", "")
            env["CHAOS_ENGINE_PLATFORM"] = "darwin"
            env["CHAOS_ENGINE_FORCE_PATH_DIRS"] = "1"
            res = subprocess.run(
                [node, str(hooks_root(ROOT) / "launch.js"), "claude"],
                input=payload,
                capture_output=True,
                text=True,
                cwd=project,
                env=env,
                check=False,
            )
            self.assertEqual(0, res.returncode, res.stderr)
            path_value = guard_log.read_text(encoding="utf-8")
            local_bin = require_homedir_local_bin()
            self.assertTrue(path_value.startswith("/opt/homebrew/bin:" + local_bin + ":"),
                            f"expected PATH to start with /opt/homebrew/bin:{local_bin}:, got {path_value!r}")

    def test_launch_js_prepend_macos_path_skipped_on_linux(self):
        """launch.js must leave PATH unchanged on linux."""
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            hooks_dir = project / ".chaos-engine" / "hooks"
            hooks_dir.mkdir(parents=True, exist_ok=True)
            guard_log = project / "guard.log"
            (hooks_dir / "guard.py").write_text(
                f'import json, sys, os; open({str(guard_log)!r},"w",encoding="utf-8").write(os.environ.get("PATH",""))',
                encoding="utf-8",
            )
            (project / ".chaos-engine" / "install.py").write_text("# install\n", encoding="utf-8")
            payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash"})
            env = os.environ.copy()
            original_path = env.get("PATH", "")
            env["CHAOS_ENGINE_PLATFORM"] = "linux"
            res = subprocess.run(
                [node, str(hooks_root(ROOT) / "launch.js"), "claude"],
                input=payload,
                capture_output=True,
                text=True,
                cwd=project,
                env=env,
                check=False,
            )
            self.assertEqual(0, res.returncode, res.stderr)
            path_value = guard_log.read_text(encoding="utf-8")
            self.assertEqual(original_path, path_value)

    def test_darwin_path_assertion_is_not_skipped_on_this_host(self):
        """A PATH assertion must not sit inside a host is_dir() guard."""
        source = Path(__file__).read_text(encoding="utf-8")
        checked = source.split(
            "def test_darwin_path_assertion_is_not_skipped_on_this_host", 1
        )[0]
        self.assertNotIn("if Path(" + '"/opt/homebrew/bin").is_dir()', checked)
        darwin = source.split("def test_launch_js_prepend_macos_path_on_darwin", 1)[1]
        darwin = darwin.split("\n    def ", 1)[0]
        self.assertIn('env["CHAOS_ENGINE_PLATFORM"] = "darwin"', darwin)
        self.assertNotIn(".is_dir()", darwin)


def require_homedir_local_bin():
    return str(Path.home()) + "/.local/bin"


class HookPathIssueTests(unittest.TestCase):
    """Issues 546 and 549-554. Issue 555 stays out: no Rust port and no warm worker."""

    @classmethod
    def setUpClass(cls):
        cls.launch = load(hooks_root(ROOT) / "launch.py", "ce_hook_path_launch")
        cls.hosts = load(runtime_root(ROOT) / "hosts.py", "ce_hook_path_hosts")
        cls.guard = load(hooks_root(ROOT) / "guard.py", "ce_hook_path_guard")
        cls.lifecycle = load(hooks_root(ROOT) / "lifecycle.py", "ce_hook_path_lifecycle")
        cls.install = load(ROOT / "installer" / "install.py", "ce_hook_path_install")

    def test_session_card_omits_the_token(self):
        token = "token-fixture-value"
        text = self.lifecycle.session_start_context(token, "activation")
        self.assertNotIn(token, text)
        self.assertNotIn("never track it", text)
        self.assertIn("read-receipt", text)

    def test_generated_hook_commands_have_no_b64decode(self):
        user = self.hosts.grok_user_hook_command(Path("/tmp/launch.py"), windows=False)
        self.assertNotIn("b64decode", user)
        self.assertNotIn(" -c ", user)
        self.assertIn("exec python3", user)
        windows = self.hosts.grok_user_hook_command(Path("/tmp/launch.py"), windows=True)
        self.assertNotIn("b64decode", windows)
        self.assertNotIn(" -c ", windows)
        for host in ("claude", "grok", "codex", "antigravity"):
            for is_windows in (False, True):
                command = self.hosts.chaos_guard_locator_command(
                    windows=is_windows, host=host, event="PreToolUse"
                )
                self.assertNotIn("b64decode", command)
                self.assertLessEqual(len(command), self.hosts.HOOK_COMMAND_MAX_CHARS)

    def test_companion_prompt_hooks_are_not_a_second_process(self):
        images = self.hosts.companion_plugin_images()
        for key in (
            "plugins/caveman/.claude-plugin/plugin.json",
            "plugins/ponytail/.claude-plugin/plugin.json",
        ):
            document = json.loads(images[key])
            self.assertEqual({}, document.get("hooks"))
        for plugin_name in ("caveman", "ponytail"):
            payload = self.hosts.companion_plugin_payload(plugin_name)
            document = json.loads(payload[f"plugins/{plugin_name}/.claude-plugin/plugin.json"])
            self.assertEqual({}, document.get("hooks"))

    def test_safe_read_does_not_load_guard_secret_and_dotdot_do(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            hooks = project / ".chaos-engine" / "hooks"
            hooks.mkdir(parents=True)
            for name in ("launch.py", "fast_path.py", "matchers.json"):
                shutil.copy(hooks_root(ROOT) / name, hooks / name)
            (project / ".chaos-engine" / "install.py").write_text("#\n", encoding="utf-8")
            log = project / "guard-log"
            (hooks / "guard.py").write_text(
                "from pathlib import Path\n"
                f"Path({str(log)!r}).write_text('hit', encoding='utf-8')\n"
                "print('{}')\n",
                encoding="utf-8",
            )
            (project / "notes.txt").write_text("hi\n", encoding="utf-8")

            def run(payload: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [sys.executable, str(hooks / "launch.py"), "claude", "PreToolUse"],
                    input=payload,
                    text=True,
                    capture_output=True,
                    cwd=project,
                    check=False,
                )

            safe = json.dumps(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Read",
                    "tool_input": {"file_path": "notes.txt"},
                }
            )
            allowed = run(safe)
            self.assertEqual(0, allowed.returncode, allowed.stderr)
            self.assertEqual("{}", allowed.stdout.strip())
            self.assertFalse(log.exists())
            camel = json.dumps(
                {
                    "hookEventName": "PreToolUse",
                    "toolName": "Read",
                    "toolInput": {"path": "notes.txt"},
                }
            )
            again = run(camel)
            self.assertEqual(0, again.returncode, again.stderr)
            self.assertFalse(log.exists())
            (project / "big.log").write_bytes(b"x" * 9000)
            large = run(
                json.dumps(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "Read",
                        "tool_input": {"file_path": "big.log"},
                    }
                )
            )
            self.assertEqual(0, large.returncode, large.stderr)
            self.assertTrue(log.is_file(), "a large log must reach the guard")
            for raw_path in ("../.env", "/etc/passwd", "missing.txt", "notes.txt"):
                if raw_path == "notes.txt":
                    tool = "Bash"
                    tool_input = {"command": "git status"}
                else:
                    tool = "Read"
                    tool_input = {"file_path": raw_path}
                denied_path = run(
                    json.dumps(
                        {
                            "hook_event_name": "PreToolUse",
                            "tool_name": tool,
                            "tool_input": tool_input,
                        }
                    )
                )
                self.assertEqual(0, denied_path.returncode, denied_path.stderr)
            self.assertTrue(log.is_file())

    def test_run_guard_does_not_execv_the_current_interpreter(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state = root / ".chaos-engine-state"
            state.mkdir()
            (state / "hook-python").write_text(sys.executable + "\n", encoding="utf-8")
            guard = root / "guard.py"
            guard.write_text("print('{}')\n", encoding="utf-8")
            with mock.patch.object(self.launch.os, "execv") as execv:
                self.launch.run_guard(root, guard, "{}")
            self.assertFalse(execv.called)

    def test_hook_time_counter_persists(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.launch.record_hook_time(root, "PreToolUse", 3.5)
            self.launch.record_hook_time(root, "PreToolUse", 1.5)
            report = self.launch.read_hook_time(root)
            self.assertEqual(2, report["invocations"])
            self.assertEqual(5.0, report["milliseconds"])

    def test_cached_branch_skips_rev_parse(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            git_dir = root / ".git"
            git_dir.mkdir()
            (git_dir / "HEAD").write_text("ref: refs/heads/demo\n", encoding="utf-8")
            state = root / ".chaos-engine-state"
            state.mkdir()
            (state / "session-branch").write_text("demo\nref: refs/heads/demo\n", encoding="utf-8")
            with mock.patch.object(self.guard.subprocess, "run") as run:
                self.assertEqual("demo", self.guard._push_head_branch(root))
                self.assertFalse(run.called)
            (state / "session-branch").unlink()
            completed = subprocess.CompletedProcess(args=[], returncode=0, stdout="other\n", stderr="")
            with mock.patch.object(self.guard.subprocess, "run", return_value=completed) as run:
                self.assertEqual("other", self.guard._push_head_branch(root))
                self.assertTrue(run.called)

    def test_upgrade_copies_cached_part_loader(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / ".chaos-engine"
            hooks = target / "hooks"
            hooks.mkdir(parents=True)
            (hooks / "guard.py").write_text("code = compile(part.read_text())\n", encoding="utf-8")
            (target / "manifest.json").write_text('{"files": {}}\n', encoding="utf-8")
            before = self.install.hook_path_warnings(Path(temporary), target)
            self.assertTrue(any("compiles part text" in item for item in before))
            copied = self.install.ensure_cached_part_loader(target, ROOT)
            self.assertIn("hooks/_part_loader.py", copied)
            self.assertIn("get_code", (hooks / "_part_loader.py").read_text(encoding="utf-8"))
            self.assertNotIn("compile(part.read_text())", (hooks / "guard.py").read_text(encoding="utf-8"))
            after = self.install.hook_path_warnings(Path(temporary), target)
            self.assertFalse(any("compiles part text" in item for item in after))

    def test_install_precompile_writes_pyc_when_bytecode_flag_is_set(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            hooks = project / ".chaos-engine" / "hooks"
            hooks.mkdir(parents=True)
            (hooks / "launch.py").write_text("print('ok')\n", encoding="utf-8")
            previous = os.environ.get("PYTHONDONTWRITEBYTECODE")
            previous_pyc = os.environ.get("PYTHONPYCACHEPREFIX")
            os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
            os.environ.pop("PYTHONPYCACHEPREFIX", None)
            prev_prefix = getattr(sys, "pycache_prefix", None)
            sys.pycache_prefix = None
            try:
                warning = self.install.precompile_hook_bytecode(project)
            finally:
                sys.pycache_prefix = prev_prefix
                if previous is None:
                    os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
                else:
                    os.environ["PYTHONDONTWRITEBYTECODE"] = previous
                if previous_pyc is not None:
                    os.environ["PYTHONPYCACHEPREFIX"] = previous_pyc
            self.assertEqual("", warning)
            self.assertTrue(list(hooks.rglob("*.pyc")))
            manifest = json.loads(
                (project / ".chaos-engine-state" / "hook-bytecode.json").read_text(encoding="utf-8")
            )
            self.assertNotEqual("read-only", manifest.get("skipped"))
            self.assertIn("hooks/launch.py", manifest["files"])

    def test_universal_host_identity_guard_precedence_and_project_layer_parity(self):
        cases = (
            ({"GROK_HOOK_EVENT": "PreToolUse", "COPILOT_CLI": "1"}, "grok"),
            ({"COPILOT_CLI": "1", "CODEX_THREAD_ID": "t1"}, "copilot"),
            ({"GITHUB_COPILOT_TRACE": "1", "CODEX_THREAD_ID": "t1"}, "copilot"),
            ({"CODEX_THREAD_ID": "t1", "CURSOR_TRACE_ID": "c1"}, "codex"),
            ({"CODEX_SANDBOX": "1", "CLAUDE_CODE_ENTRYPOINT": "cli"}, "codex"),
            ({"CURSOR_TRACE_ID": "c1", "CLAUDE_CODE_ENTRYPOINT": "cli"}, "cursor"),
            ({"CLAUDE_CODE_ENTRYPOINT": "cli", "OPENCODE_SESSION_ID": "o1"}, "claude"),
            ({"OPENCODE_SESSION_ID": "o1", "GEMINI_PROJECT_DIR": "/tmp/g"}, "opencode"),
            ({"OPENCODE_CLIENT": "cli", "GEMINI_PROJECT_DIR": "/tmp/g"}, "opencode"),
            ({"GEMINI_PROJECT_DIR": "/tmp/g", "CLAUDE_PROJECT_DIR": "/tmp/c"}, "gemini"),
            ({"CLAUDE_PROJECT_DIR": "/tmp/c"}, ""),
            ({"ANTIGRAVITY_AGENT": "1", "GEMINI_API_KEY": "k", "CODEX_HOME": "/tmp/x"}, ""),
        )
        for env, expected in cases:
            self.assertEqual(expected, self.launch._detect_invoking_host(env, {}))
        node = shutil.which("node")
        self.assertIsNotNone(node)
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            (project / ".chaos-engine" / "hooks").mkdir(parents=True)
            guard_hits = project / "guard-hits.log"
            (project / ".chaos-engine" / "hooks" / "guard.py").write_text(
                f"from pathlib import Path\nPath({str(guard_hits)!r}).write_text('hit\\n', encoding='utf-8')\nprint('{{}}')\n",
                encoding="utf-8",
            )
            clean_env = {
                k: v
                for k, v in os.environ.items()
                if k not in {
                    "GROK_HOOK_EVENT",
                    "COPILOT_CLI",
                    "CODEX_THREAD_ID",
                    "CODEX_SANDBOX",
                    "CURSOR_TRACE_ID",
                    "CLAUDE_CODE_ENTRYPOINT",
                    "OPENCODE_SESSION_ID",
                    "OPENCODE_CLIENT",
                    "GEMINI_PROJECT_DIR",
                    "CLAUDE_PROJECT_DIR",
                }
                and not k.startswith("GITHUB_COPILOT_")
            }
            payload = json.dumps(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Bash",
                    "tool_input": {"command": "echo hi"},
                }
            )
            # Project-layer foreign host exits early before guard in both launch.py and launch.js.
            for layer_args in (["claude", "PreToolUse"], ["claude", "PreToolUse", "--layer", "user"]):
                env = {**clean_env, "COPILOT_CLI": "1"}
                py_res = subprocess.run(
                    [sys.executable, str(hooks_root(ROOT) / "launch.py"), *layer_args],
                    input=payload,
                    capture_output=True,
                    text=True,
                    cwd=project,
                    env=env,
                    check=False,
                )
                self.assertEqual(0, py_res.returncode, py_res.stderr)
                self.assertEqual("", py_res.stdout.strip())
                js_res = subprocess.run(
                    [node, str(hooks_root(ROOT) / "launch.js"), *layer_args],
                    input=payload,
                    capture_output=True,
                    text=True,
                    cwd=project,
                    env=env,
                    check=False,
                )
                self.assertEqual(0, js_res.returncode, js_res.stderr)
                self.assertEqual("", js_res.stdout.strip())
            # Antigravity foreign host returns {"decision": "allow"} on PreToolUse.
            agy_res = subprocess.run(
                [node, str(hooks_root(ROOT) / "launch.js"), "antigravity", "PreToolUse"],
                input=payload,
                capture_output=True,
                text=True,
                cwd=project,
                env={**clean_env, "CODEX_THREAD_ID": "thread-1"},
                check=False,
            )
            self.assertEqual(0, agy_res.returncode, agy_res.stderr)
            self.assertEqual({"decision": "allow"}, json.loads(agy_res.stdout))
            # ANTIGRAVITY_* env vars do NOT suppress a matching or unmarked host.
            self.assertFalse(
                self.launch._foreign_host_guard(
                    "claude",
                    {"ANTIGRAVITY_AGENT": "1", "GEMINI_API_KEY": "x", "CODEX_HOME": "/tmp/c"},
                )
            )
            self.assertFalse(guard_hits.exists())

    def test_wave13_lazy_loads_delegation_gate_and_delete_guard(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".chaos-engine").mkdir()
            with (
                mock.patch.object(self.guard, "_delegation_module") as load_del,
                mock.patch.object(self.guard, "_delete_guard") as load_dg,
            ):
                # Non-delegation Bash skips delegation_gate on PreToolUse & PostToolUse.
                self.assertEqual(
                    "",
                    self.guard._delegation_block(
                        {"cwd": str(root)},
                        "PreToolUse",
                        "Bash",
                        {"command": "pytest -q"},
                        ("pytest -q",),
                    ),
                )
                self.assertEqual(
                    "",
                    self.guard._delegation_commit_review(
                        {"cwd": str(root)},
                        "PreToolUse",
                        "Bash",
                        {"command": "pytest -q"},
                        ("pytest -q",),
                    ),
                )
                self.guard._finish_delegation_diff(
                    {"cwd": str(root)}, "Bash", {"command": "pytest -q"}, ("pytest -q",)
                )
                self.assertFalse(load_del.called)

                # _repair_denial skips delete_guard when "tool.py" is absent.
                self.assertEqual("blocked", self.guard._repair_denial("blocked", {"cwd": str(root)}))
                self.assertFalse(load_dg.called)

                # _repair_denial loads delete_guard when "tool.py" is named.
                self.guard._repair_denial("missing tool.py", {"cwd": str(root)})
                self.assertTrue(load_dg.called)

            # Writer/Edit/subagent tools and delegation tokens/state DO load delegation_gate.
            for tool_name, tool_input, cmds in (
                ("Edit", {"file_path": "a.py"}, ()),
                ("Task", {"prompt": "fix a.py"}, ()),
                ("Bash", {"command": "git commit -m x"}, ("git commit -m x",)),
            ):
                with mock.patch.object(self.guard, "_delegation_module", return_value=None) as load_del:
                    self.guard._delegation_block(
                        {"cwd": str(root)}, "PreToolUse", tool_name, tool_input, cmds
                    )
                    self.assertTrue(load_del.called, (tool_name, tool_input))

            state = root / ".chaos-engine-state"
            state.mkdir()
            (state / "delegation-receipt.json").write_text("{}\n", encoding="utf-8")
            with mock.patch.object(self.guard, "_delegation_module", return_value=None) as load_del:
                self.guard._delegation_block(
                    {"cwd": str(root)}, "PreToolUse", "Bash", {"command": "pytest -q"}, ("pytest -q",)
                )
                self.assertTrue(load_del.called)

            (state / "diff-snapshot.json").write_text("{}\n", encoding="utf-8")
            with mock.patch.object(self.guard, "_delegation_module", return_value=None) as load_del:
                self.guard._finish_delegation_diff(
                    {"cwd": str(root)}, "Bash", {"command": "pytest -q"}, ("pytest -q",)
                )
                self.assertTrue(load_del.called)

    def test_wave2_grok_gemini_deny_exit_and_antigravity_preinvocation_dedupe(self):
        import uuid

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".chaos-engine").mkdir()
            # Grok and Gemini exit 2 on Stop and PreToolUse denials per test_chaos_engine_hook.py:277,391.
            # assert-justified: existing test_chaos_engine_hook.py:277,391 pin exit 2 on Grok and Gemini Stop
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "grok"}, clear=False):
                self.assertEqual(
                    2,
                    self.guard._deny(
                        {"cwd": str(root), "session_id": f"s-grok-stop-{uuid.uuid4().hex}"},
                        "Stop",
                        "",
                        "keep going",
                    ),
                )
                self.assertEqual(
                    2,
                    self.guard._deny(
                        {"cwd": str(root), "session_id": f"s-grok-pre-{uuid.uuid4().hex}"},
                        "PreToolUse",
                        "Bash",
                        "unsafe",
                    ),
                )
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "gemini"}, clear=False):
                self.assertEqual(
                    2,
                    self.guard._deny(
                        {"cwd": str(root), "session_id": f"s-gem-stop-{uuid.uuid4().hex}"},
                        "Stop",
                        "",
                        "keep going",
                    ),
                )
                self.assertEqual(
                    2,
                    self.guard._deny(
                        {"cwd": str(root), "session_id": f"s-gem-pre-{uuid.uuid4().hex}"},
                        "PreToolUse",
                        "Bash",
                        "unsafe",
                    ),
                )
            # Antigravity PreInvocation never re-injects duplicate messages for the same session.
            session_id = f"agy-preinv-dedupe-{uuid.uuid4().hex}"
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_HOST": "antigravity"}, clear=False):
                first_event = {
                    "hook_event_name": "UserPromptSubmit",
                    "native_hook_event_name": "PreInvocation",
                    "session_id": session_id,
                    "cwd": str(root),
                    "prompt": "build a billing system",
                }
                first = self.guard._prompt_entry(first_event, "UserPromptSubmit", session_id, "antigravity")
                self.assertEqual(0, first)
                second = self.guard._prompt_entry(first_event, "UserPromptSubmit", session_id, "antigravity")
                self.assertIsNone(second)

    def test_latency_self_check_rejects_old_loader(self):
        script = ROOT / "scripts" / "ci" / "hook_latency.py"
        completed = subprocess.run(
            [sys.executable, str(script), "--self-check"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)

    def test_latency_floor_shift_and_p50_retry(self):
        hl = load(ROOT / "scripts" / "ci" / "hook_latency.py", "ce_hook_latency_835")
        report = {
            name: {"p50": 1.0, "p95": 1.0}
            for name in hl.LINUX_BUDGETS
        }
        # Exact PR #832 shard 1 jitter observation: pre_unmatched p50=45.231 with floor_ms=13.266
        report["pre_unmatched"] = {"p50": 45.231, "p95": 49.211}
        self.assertTrue(hl.linux_failures(report))
        self.assertEqual([], hl.linux_failures(report, floor_ms_val=13.266))
        # Capped multiplicative floor scale (1.6x -> 72.0/88.0) cannot mask a genuine regression
        report["pre_unmatched"] = {"p50": 73.0, "p95": 89.0}
        self.assertTrue(hl.linux_failures(report, floor_ms_val=100.0))
        # measure() retries once on p50 overrun (not just p95 overrun)
        src = (ROOT / "scripts" / "ci" / "hook_latency.py").read_text(encoding="utf-8")
        self.assertIn('row["p50"] > budget["p50"] or row["p95"] > budget["p95"]', src)


if __name__ == "__main__":
    unittest.main()
