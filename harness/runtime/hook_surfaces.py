"""Cursor, OpenCode, and Antigravity hook documents.

Adapters normalize and render. Policy stays in the guard and in
``runtime/gate_fail_closed.py``. Every command calls ``hooks/launch.py``.
"""

from __future__ import annotations

import json
import os
import platform
from pathlib import Path

CURSOR_HOOKS = ".cursor/hooks.json"
OPENCODE_PLUGIN = ".opencode/plugins/chaos-engine/index.js"
OPENCODE_SKILL_MIRROR = ".opencode/skills/chaos-engine/SKILL.md"
_OPENCODE_LEGACY_PLUGIN = ".opencode/plugins/chaos-engine-receipt.js"
ANTIGRAVITY_HOOKS = ".agents/hooks.json"
CLAUDE_HOOKS = ".claude/settings.json"
CODEX_HOOKS = ".codex/hooks.json"
COPILOT_HOOKS = ".github/hooks/chaos-engine.json"
GEMINI_HOOKS = ".gemini/settings.json"
GROK_HOOKS = ".grok/hooks/lifecycle.json"

# Canonical 8 hook hosts, same order as worktree_overlay.HOOK_HOSTS.
# grok-bot is instruction-only and is not a surface here.
HOOK_SURFACE_HOSTS = (
    "claude",
    "codex",
    "copilot",
    "gemini",
    "grok",
    "opencode",
    "cursor",
    "antigravity",
)
HOOK_SURFACE_PATHS = {
    "claude": CLAUDE_HOOKS,
    "codex": CODEX_HOOKS,
    "copilot": COPILOT_HOOKS,
    "gemini": GEMINI_HOOKS,
    "grok": GROK_HOOKS,
    "opencode": OPENCODE_PLUGIN,
    "cursor": CURSOR_HOOKS,
    "antigravity": ANTIGRAVITY_HOOKS,
}

# #106 event table. Names are Cursor's native camelCase.
CURSOR_EVENTS = (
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
)

# Current server hook names. V1 keys are not in this tuple. Order matches the pin.
_OPENCODE_SESSION_OBSERVE = (
    "context",
    "compaction",
    "generate",
    "title",
    "experimental.model.resolve",
    "model.request",
    "http.request",
    "http.response",
    "experimental.ws.handshake",
    "experimental.ws.send",
    "experimental.ws.receive",
    "retry",
    "fork",
)
OPENCODE_NATIVE_EVENTS = (
    "prompt",
    *_OPENCODE_SESSION_OBSERVE,
    "evaluate",
    "create.before",
    "execute.before",
    "execute.after",
)

ANTIGRAVITY_HOOK_NAME = "chaos-engine"
ANTIGRAVITY_MATCHER_EVENTS = ("PreToolUse", "PostToolUse")
# PostInvocation observes. It does not deny and does not spawn a subagent.
ANTIGRAVITY_FLAT_EVENTS = ("SessionStart", "PreInvocation", "PostInvocation", "Stop")
ANTIGRAVITY_EVENTS = (*ANTIGRAVITY_MATCHER_EVENTS, *ANTIGRAVITY_FLAT_EVENTS)

_OWNED_MARKERS = ("hooks/launch.py", "receipt_shim.py")
_OPENCODE_MARKERS = (
    "// ChaosEngine guard bridge",
    "// ChaosEngine research-receipt shim",
)


def _fail_closed(event: str) -> bool:
    from runtime.gate_fail_closed import hook_event_fail_closed

    return hook_event_fail_closed(event)


def _locator(host: str, event: str | None = None) -> str:
    from runtime.hosts import chaos_guard_locator_command

    return chaos_guard_locator_command(
        windows=os.name == "nt", host=host, event=event
    )


def generated_platform() -> str:
    return platform.system().casefold()


def cursor_hooks_document() -> dict[str, object]:
    """Version-1 Cursor hooks. failClosed on preToolUse, beforeShellExecution, and beforeReadFile."""
    hooks: dict[str, list[dict[str, object]]] = {}
    for event in CURSOR_EVENTS:
        entry: dict[str, object] = {
            "command": _locator("cursor", event),
            "timeout": 30,
        }
        if _fail_closed(event):
            entry["failClosed"] = True
        hooks[event] = [entry]
    return {
        "version": 1,
        "hooks": hooks,
        "chaosEngineGeneratedOn": generated_platform(),
    }


def _owned_command(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    command = entry.get("command")
    if not isinstance(command, str):
        return False
    return any(marker in command for marker in _OWNED_MARKERS)


def merge_cursor_hooks(existing: dict[str, object] | None) -> dict[str, object]:
    """Keep foreign hooks. Replace shim and guard entries. Migrate a shim-only file."""
    document = dict(existing) if isinstance(existing, dict) else {}
    desired = cursor_hooks_document()
    hooks = document.get("hooks")
    hooks = dict(hooks) if isinstance(hooks, dict) else {}
    for event, entries in list(hooks.items()):
        if not isinstance(entries, list):
            continue
        kept = [entry for entry in entries if not _owned_command(entry)]
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    for event, entries in desired["hooks"].items():  # type: ignore[index]
        hooks.setdefault(event, [])
        current = hooks[event]
        if not isinstance(current, list):
            current = []
            hooks[event] = current
        for entry in entries:
            if entry not in current:
                current.append(entry)
    document["version"] = 1
    document["hooks"] = hooks
    document["chaosEngineGeneratedOn"] = desired["chaosEngineGeneratedOn"]
    return document


def cursor_platform_finding(document: dict[str, object], machine: str | None = None) -> str | None:
    """Doctor: a hooks file generated on another OS is not this machine's command."""
    recorded = str(document.get("chaosEngineGeneratedOn") or "")
    current = (machine or generated_platform()).casefold()
    if recorded and recorded != current:
        return (
            f"cursor hooks were generated on {recorded}; this machine is {current}"
        )
    return None


def opencode_plugin_source() -> str:
    """Plain JS directory plugin. No build and no npm. Current server hooks only."""
    fail_closed = "true" if _fail_closed("PreToolUse") else "false"
    session_observe = ", ".join(json.dumps(name) for name in _OPENCODE_SESSION_OBSERVE)
    template = """// ChaosEngine guard bridge. Generated; rerun the installer instead of editing.
// execute.before throws when the guard denies. The prompt hook can change admitted text.
// Other current hooks only observe. No npm build.
import { Plugin } from '@opencode/plugin';
import { spawn } from 'node:child_process';

const FAIL_CLOSED_PRE_TOOL = @@FAIL@@;
const DEFAULT_TIMEOUT_MS = 30000;
const SESSION_OBSERVE = [@@OBSERVE@@];

function timeoutMs() {
  const raw = Number(process.env.CE_OPENCODE_GUARD_TIMEOUT_MS || DEFAULT_TIMEOUT_MS);
  if (!Number.isFinite(raw) || raw < 1) return DEFAULT_TIMEOUT_MS;
  return Math.min(raw, DEFAULT_TIMEOUT_MS);
}

function pythonCandidates() {
  const forced = process.env.CE_OPENCODE_PYTHON;
  if (forced) return [forced];
  return process.platform === 'win32' ? ['py', 'python'] : ['python3', 'python'];
}

function runGuard(directory, payload) {
  const candidates = pythonCandidates();
  const failClosed = FAIL_CLOSED_PRE_TOOL && payload.hook_event_name === 'PreToolUse';
  return new Promise((resolve, reject) => {
    let index = 0;
    const attempt = () => {
      if (index >= candidates.length) {
        const error = new Error('ChaosEngine guard unavailable: Python 3.14+ is missing');
        if (failClosed) reject(error);
        else resolve({ decision: 'allow' });
        return;
      }
      const command = candidates[index++];
      const args = command === 'py'
        ? ['-3', '.chaos-engine/hooks/launch.py', 'opencode']
        : ['.chaos-engine/hooks/launch.py', 'opencode'];
      let child;
      try {
        child = spawn(command, args, { cwd: directory, stdio: ['pipe', 'pipe', 'pipe'] });
      } catch (error) {
        attempt();
        return;
      }
      let out = '';
      let settled = false;
      const timer = setTimeout(() => {
        if (settled) return;
        settled = true;
        child.kill();
        if (failClosed) reject(new Error('ChaosEngine guard timed out'));
        else resolve({ decision: 'allow' });
      }, timeoutMs());
      child.stdout.on('data', (chunk) => { out += chunk; });
      child.on('error', () => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        attempt();
      });
      child.on('close', (code, signal) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        const text = String(out || '').trim();
        let parsed = null;
        if (text) {
          try {
            parsed = JSON.parse(text);
          } catch (error) {
            parsed = null;
          }
        }
        const denied = Boolean(parsed && typeof parsed === 'object' && (
          parsed.decision === 'block' || parsed.decision === 'deny' || parsed.permission === 'deny'
        ));
        const crashed = code !== 0 || Boolean(signal) || !text || !parsed || typeof parsed !== 'object';
        if (failClosed && crashed && !denied) {
          reject(new Error(
            !text || !parsed || typeof parsed !== 'object'
              ? 'ChaosEngine guard returned invalid JSON'
              : 'ChaosEngine guard exited ' + String(code == null ? signal : code)
          ));
          return;
        }
        if (!parsed || typeof parsed !== 'object') {
          resolve({ decision: 'allow' });
          return;
        }
        resolve(parsed);
      });
      child.stdin.on('error', () => {});
      try {
        child.stdin.write(JSON.stringify(payload));
        child.stdin.end();
      } catch (error) {
        // The error event retries the next interpreter.
      }
    };
    attempt();
  });
}

function nonEmptyObj(value) {
  return value && typeof value === 'object' && !Array.isArray(value) && Object.keys(value).length > 0 ? value : null;
}

function payloadFor(eventName, event) {
  const source = event || {};
  const promptValue = source.prompt;
  const promptText = promptValue && typeof promptValue === 'object'
    ? String(promptValue.text || '')
    : (typeof promptValue === 'string' ? promptValue : '');
  const toolInput = nonEmptyObj(source.input) || nonEmptyObj(source.args) || nonEmptyObj(source.tool_input) || {};
  const payload = {
    hook_event_name: eventName,
    tool_name: source.tool || source.name || '',
    tool_input: toolInput,
    session_id: source.sessionID || source.sessionId || source.session_id || '',
    tool_use_id: source.callID || source.tool_use_id || source.id || '',
  };
  if (promptText) payload.prompt = promptText;
  if (source.user_aborted) payload.user_aborted = true;
  if (source.compaction_pending) payload.compaction_pending = true;
  if (eventName === 'PostToolUse' || eventName === 'PostToolUseFailure') {
    let carried = null;
    if (source.result && typeof source.result === 'object') carried = source.result;
    else if (source.output && typeof source.output === 'object') carried = source.output;
    else if (source.stdout != null || source.stderr != null) {
      const asText = (value) => (
        value == null ? '' : (typeof value === 'string' ? value : JSON.stringify(value))
      );
      carried = {
        stdout: asText(source.stdout),
        stderr: asText(source.stderr),
        output: asText(source.output),
      };
    }
    if (carried) payload.tool_response = carried;
  }
  return payload;
}

function denied(result) {
  return Boolean(result && (
    result.decision === 'block' || result.decision === 'deny' || result.permission === 'deny'
  ));
}

async function guard(directory, event) {
  const result = await runGuard(directory, payloadFor('PreToolUse', event));
  if (denied(result)) {
    throw new Error(result.reason || result.user_message || 'Blocked by ChaosEngine.');
  }
}

function afterEvent(event) {
  if (event && (event.status === 'error' || event.error)) return 'PostToolUseFailure';
  return 'PostToolUse';
}

async function observe(directory, eventName, event) {
  try {
    await runGuard(directory, payloadFor(eventName, event));
  } catch (error) {
    // Observe hooks do not deny.
  }
}

async function onPrompt(directory, event) {
  let result = null;
  try {
    result = await runGuard(directory, payloadFor('UserPromptSubmit', event));
  } catch (error) {
    return;
  }
  const extra = result && typeof result.additionalContext === 'string' ? result.additionalContext : '';
  if (!extra || !event || !event.prompt || typeof event.prompt !== 'object') return;
  const current = typeof event.prompt.text === 'string' ? event.prompt.text : '';
  event.prompt.text = current ? current + '\\n' + extra : extra;
}

async function onCompaction(directory, event, tracker) {
  const sid = String((event && (event.sessionID || event.sessionId || event.session_id)) || '');
  if (tracker && sid) tracker.compacting.add(sid);
  let result = null;
  try {
    result = await runGuard(directory, payloadFor('PreCompact', event));
  } catch (error) {
    return;
  } finally {
    if (tracker && sid) tracker.compacting.delete(sid);
  }
  const replacement = result && (
    typeof result.compactionResult === 'string'
      ? result.compactionResult
      : (typeof result.additionalContext === 'string' ? result.additionalContext : '')
  );
  if (replacement && event && typeof event === 'object') {
    event.result = replacement;
  }
}

async function shellGuard(directory, event) {
  const source = event || {};
  const inp = nonEmptyObj(source.input);
  const args = nonEmptyObj(source.args);
  const cmd = source.command || source.cmd || (inp && (inp.command || inp.cmd)) || (args && (args.command || args.cmd)) || '';
  if (cmd) {
    await guard(directory, {
      ...source,
      tool: source.tool || source.name || 'bash',
      input: inp || args || { command: cmd },
    });
    return;
  }
  await observe(directory, "create.before", event);
}

const DEFAULT_IDLE_COOLDOWN_MS = 5000;
const IDLE_EVENT_NAME = 'session' + '.idle';

function idleCooldownMs() {
  const raw = process.env.CE_OPENCODE_IDLE_COOLDOWN_MS;
  if (raw == null || raw === '') return DEFAULT_IDLE_COOLDOWN_MS;
  const parsed = Number(raw);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : DEFAULT_IDLE_COOLDOWN_MS;
}

function createIdleTracker() {
  return {
    lastPromptAt: new Map(),
    consecutiveIdle: new Map(),
    aborted: new Set(),
    compacting: new Set(),
    inFlight: new Set(),
  };
}

async function onSessionEvent(directory, ctx, incoming, tracker) {
  const source = (incoming && incoming.event && typeof incoming.event === 'object')
    ? incoming.event
    : (incoming || {});
  const evType = String(source.type || '');
  const props = (source.properties && typeof source.properties === 'object')
    ? source.properties
    : source;
  const sid = String(props.sessionID || props.sessionId || props.session_id || source.sessionID || '');
  if (!sid) return;
  if (evType === 'session.compacting' || props.compacting === true) {
    tracker.compacting.add(sid);
    return;
  }
  if (evType === 'session.compacted') {
    tracker.compacting.delete(sid);
    return;
  }
  const errName = props.error && typeof props.error === 'object' ? String(props.error.name || '') : '';
  if (
    evType === 'session.aborted' ||
    evType === 'user.aborted' ||
    evType === 'message.aborted' ||
    (evType === 'session.error' && errName === 'MessageAbortedError') ||
    props.aborted === true ||
    props.reason === 'user_aborted'
  ) {
    tracker.aborted.add(sid);
    return;
  }
  const isIdle = evType === IDLE_EVENT_NAME || (
    evType === 'session.status' && props.status && props.status.type === 'idle'
  );
  if (!isIdle) return;
  if (tracker.aborted.has(sid) || tracker.compacting.has(sid)) return;
  const agentName = String(props.agent || source.agent || '').toLowerCase();
  if (agentName === 'compaction' || agentName === 'title') return;
  if (tracker.inFlight.has(sid)) return;
  const streak = tracker.consecutiveIdle.get(sid) || 0;
  const baseMs = idleCooldownMs();
  const waitMs = baseMs * Math.pow(2, Math.min(streak, 2));
  const prevAt = tracker.lastPromptAt.get(sid);
  if (typeof prevAt === 'number' && (Date.now() - prevAt) < waitMs) return;

  tracker.inFlight.add(sid);
  try {
    const dir = String(props.directory || directory);
    const result = await runGuard(dir, payloadFor('Stop', {
      sessionID: sid,
      user_aborted: tracker.aborted.has(sid),
      compaction_pending: tracker.compacting.has(sid),
    }));
    if (denied(result) && result.reason && ctx && ctx.session && typeof ctx.session.prompt === 'function') {
      tracker.lastPromptAt.set(sid, Date.now());
      tracker.consecutiveIdle.set(sid, streak + 1);
      await ctx.session.prompt({ sessionID: sid, text: String(result.reason) });
    }
  } catch (error) {
    // Never throw from background idle subscriber.
  } finally {
    tracker.inFlight.delete(sid);
  }
}

export default Plugin.define({
  id: 'chaos-engine',
  async setup(ctx) {
    const directory = (ctx && ctx.location && ctx.location.directory) || process.cwd();
    const tracker = createIdleTracker();
    await ctx.tool.hook("execute.before", (event) => guard(directory, event));
    await ctx.tool.hook("execute.after", (event) => observe(directory, afterEvent(event), event));
    await ctx.session.hook("prompt", (event) => {
      const sid = String((event && (event.sessionID || event.sessionId || event.session_id)) || '');
      if (sid) {
        tracker.consecutiveIdle.set(sid, 0);
        tracker.aborted.delete(sid);
      }
      return onPrompt(directory, event);
    });
    await ctx.session.hook("compaction", (event) => onCompaction(directory, event, tracker));
    for (const name of SESSION_OBSERVE) {
      if (name === "compaction") continue;
      await ctx.session.hook(name, (event) => observe(directory, name, event));
    }
    await ctx.permission.hook("evaluate", (event) => observe(directory, "evaluate", event));
    await ctx.shell.hook("create.before", (event) => shellGuard(directory, event));
    if (ctx && ctx.event && typeof ctx.event.subscribe === 'function') {
      await ctx.event.subscribe((ev) => onSessionEvent(directory, ctx, ev, tracker));
    }
  },
});
"""
    return template.replace("@@FAIL@@", fail_closed).replace("@@OBSERVE@@", session_observe)


def _joined_matchers() -> tuple[str, str]:
    """Read hooks/matchers.json directly. hosts.py already imports this module."""
    path = Path(__file__).resolve().parents[1] / "hooks" / "matchers.json"
    policy = json.loads(path.read_text(encoding="utf-8"))
    return "|".join(policy["preventive"]), "|".join(policy["observational"])


def antigravity_hooks_document() -> dict[str, object]:
    """Named hook object for Antigravity (.agents/hooks.json).

    Top-level keys are hook names. Matcher groups wrap tool events; the other
    events are flat handler arrays (swapping shapes drops flat events).
    PostInvocation is one flat observe command, same locator shape as SessionStart.
    """
    preventive, observational = _joined_matchers()
    matchers = {"PreToolUse": preventive, "PostToolUse": observational}
    spec: dict[str, object] = {}
    for event in ANTIGRAVITY_MATCHER_EVENTS:
        spec[event] = [{
            "matcher": matchers[event],
            "hooks": [{
                "type": "command",
                "command": _locator("antigravity", event),
            }],
        }]
    for event in ANTIGRAVITY_FLAT_EVENTS:
        spec[event] = [{
            "type": "command",
            "command": _locator("antigravity", event),
        }]
    return {ANTIGRAVITY_HOOK_NAME: spec}


def antigravity_hook_events(document: dict[str, object]) -> set[str]:
    """Return event names registered inside the named Antigravity hook spec."""
    spec = document.get(ANTIGRAVITY_HOOK_NAME)
    if isinstance(spec, dict):
        return {str(key) for key in spec if key in ANTIGRAVITY_EVENTS}
    return {str(key) for key in document if key in ANTIGRAVITY_EVENTS}


def _antigravity_owned(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    if _owned_command(entry):
        return True
    hooks = entry.get("hooks")
    if isinstance(hooks, list) and hooks and all(_owned_command(item) for item in hooks):
        return True
    return False


def antigravity_hooks_findings(
    document: object, *, require_chaos_engine: bool = True
) -> list[str]:
    """Doctor checks for .agents/hooks.json named-hook schema and shapes."""
    if not isinstance(document, dict):
        return ["antigravity hooks document is not a JSON object"]
    findings: list[str] = []
    has_legacy = False
    for event in ANTIGRAVITY_EVENTS:
        legacy = document.get(event)
        if isinstance(legacy, list) and any(_antigravity_owned(item) for item in legacy):
            has_legacy = True
            findings.append(
                f"antigravity hooks use legacy top-level event key {event}; "
                "must be nested under a named hook object (rerun installer)"
            )
            break
    spec = document.get(ANTIGRAVITY_HOOK_NAME)
    if spec is None and not require_chaos_engine and not has_legacy:
        return findings
    if not isinstance(spec, dict):
        findings.append(
            f"antigravity hooks missing named '{ANTIGRAVITY_HOOK_NAME}' hook object"
        )
        return findings
    for event in ANTIGRAVITY_MATCHER_EVENTS:
        groups = spec.get(event)
        if not isinstance(groups, list) or not groups:
            findings.append(f"antigravity hook '{ANTIGRAVITY_HOOK_NAME}' missing {event} matcher group")
            continue
        if any(
            not isinstance(group, dict)
            or "matcher" not in group
            or not isinstance(group.get("hooks"), list)
            for group in groups
        ):
            findings.append(f"antigravity hook '{ANTIGRAVITY_HOOK_NAME}' {event} must use matcher+hooks")
        elif not any(_antigravity_owned(group) for group in groups):
            findings.append(f"antigravity hook '{ANTIGRAVITY_HOOK_NAME}' {event} does not call hooks/launch.py")
    for event in ANTIGRAVITY_FLAT_EVENTS:
        handlers = spec.get(event)
        if not isinstance(handlers, list) or not handlers:
            findings.append(f"antigravity hook '{ANTIGRAVITY_HOOK_NAME}' missing {event} handler list")
            continue
        if any(
            not isinstance(handler, dict) or "matcher" in handler or "hooks" in handler
            for handler in handlers
        ):
            findings.append(f"antigravity hook '{ANTIGRAVITY_HOOK_NAME}' {event} must be a flat handler list")
        elif not any(_antigravity_owned(handler) for handler in handlers):
            findings.append(f"antigravity hook '{ANTIGRAVITY_HOOK_NAME}' {event} does not call hooks/launch.py")
    return findings


def merge_antigravity_hooks(existing: dict[str, object] | None) -> dict[str, object]:
    """Keep foreign named hooks, migrate legacy top-level entries, write chaos-engine hook."""
    document = dict(existing) if isinstance(existing, dict) else {}
    # Migrate/strip legacy flat top-level ChaosEngine event arrays.
    for event in ANTIGRAVITY_EVENTS:
        legacy = document.get(event)
        if not isinstance(legacy, list):
            continue
        kept = [entry for entry in legacy if not _antigravity_owned(entry)]
        if kept:
            document[event] = kept
        else:
            del document[event]
    desired_spec = antigravity_hooks_document()[ANTIGRAVITY_HOOK_NAME]
    assert isinstance(desired_spec, dict)
    current_spec = document.get(ANTIGRAVITY_HOOK_NAME)
    merged_spec = dict(current_spec) if isinstance(current_spec, dict) else {}
    for event, groups in desired_spec.items():
        current = merged_spec.get(event)
        if not isinstance(current, list):
            merged_spec[event] = groups
            continue
        kept = [entry for entry in current if not _antigravity_owned(entry)]
        for entry in groups:
            if entry not in kept:
                kept.append(entry)
        merged_spec[event] = kept
    document[ANTIGRAVITY_HOOK_NAME] = merged_spec
    return document


def _write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.tmp-{os.getpid()}")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def install_cursor(project: Path) -> Path:
    target = project / CURSOR_HOOKS
    try:
        existing = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        existing = {}
    if not isinstance(existing, dict):
        existing = {}
    _write_json(target, merge_cursor_hooks(existing))
    return target


def _drop_owned_js(path: Path) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    if not text.startswith(_OPENCODE_MARKERS):
        return False
    path.unlink()
    return True


def install_opencode(project: Path, *, mirror_skills: bool | None = None) -> Path:
    target = project / OPENCODE_PLUGIN
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f"{target.name}.tmp-{os.getpid()}")
    temporary.write_text(opencode_plugin_source(), encoding="utf-8")
    temporary.replace(target)
    _drop_owned_js(project / _OPENCODE_LEGACY_PLUGIN)
    should_mirror = (os.name == "nt") if mirror_skills is None else bool(mirror_skills)
    if should_mirror:
        from runtime.hosts import INSTALLED_TREE, skill_adapter_bytes

        mirror = project / OPENCODE_SKILL_MIRROR
        mirror.parent.mkdir(parents=True, exist_ok=True)
        tmp_skill = mirror.with_name(f"{mirror.name}.tmp-{os.getpid()}")
        tmp_skill.write_bytes(skill_adapter_bytes(INSTALLED_TREE, profile=None))
        tmp_skill.replace(mirror)
    return target


def install_antigravity(project: Path) -> Path:
    target = project / ANTIGRAVITY_HOOKS
    try:
        existing = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        existing = {}
    if not isinstance(existing, dict):
        existing = {}
    _write_json(target, merge_antigravity_hooks(existing))
    return target


def uninstall_cursor(project: Path) -> bool:
    target = project / CURSOR_HOOKS
    try:
        document = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    hooks = document.get("hooks") if isinstance(document, dict) else None
    if not isinstance(hooks, dict):
        return False
    changed = False
    for event, entries in list(hooks.items()):
        if not isinstance(entries, list):
            continue
        kept = [entry for entry in entries if not _owned_command(entry)]
        if len(kept) != len(entries):
            changed = True
            if kept:
                hooks[event] = kept
            else:
                del hooks[event]
    if not changed:
        return False
    if not hooks and set(document) <= {"version", "hooks", "chaosEngineGeneratedOn"}:
        target.unlink()
    else:
        document.pop("chaosEngineGeneratedOn", None)
        _write_json(target, document)
    return True


def uninstall_opencode(project: Path) -> bool:
    removed = _drop_owned_js(project / OPENCODE_PLUGIN)
    removed = _drop_owned_js(project / _OPENCODE_LEGACY_PLUGIN) or removed
    mirror = project / OPENCODE_SKILL_MIRROR
    if mirror.is_file() and not mirror.is_symlink():
        mirror.unlink()
        removed = True
    directory = (project / OPENCODE_PLUGIN).parent
    try:
        directory.rmdir()
    except OSError:
        pass
    return removed


PROVIDER_SPECS_2026: dict[str, dict[str, object]] = {
    "claude": {
        "hook_surface": CLAUDE_HOOKS,
        "hook_output": "hookSpecificOutput",
        "rules_pattern": ".claude/rules/*.md",
        "rules_frontmatter_key": "paths",
    },
    "codex": {
        "hook_surface": CODEX_HOOKS,
        "min_version": "0.176.0",
        "skill_naming": "verb-domain",
        "skill_manifest": "agents/openai.yaml",
    },
    "cursor": {
        "hook_surface": CURSOR_HOOKS,
        "fail_closed": True,
        "rules_pattern": ".cursor/rules/*.mdc",
        "rules_frontmatter_key": "globs",
    },
    "gemini": {
        "hook_surface": GEMINI_HOOKS,
        "stdout_policy": "silent-json",
        "consolidated_export_host": "gemini-consolidated",
        "max_skill_packages": 22,
    },
    "copilot": {
        "hook_surface": COPILOT_HOOKS,
        "os_split_keys": ("bash", "powershell"),
        "session_end_max_ms": 1000,
        "rules_pattern": ".github/instructions/*.instructions.md",
    },
    "opencode": {
        "hook_surface": OPENCODE_PLUGIN,
        "plugin_format": "esm-js",
        "windows_skill_mirror": OPENCODE_SKILL_MIRROR,
    },
    "grok": {
        "hook_surface": GROK_HOOKS,
        "fail_closed": True,
        "rules_pattern": ".grok/rules/*.md",
        "rules_frontmatter_key": "paths",
    },
    "antigravity": {
        "hook_surface": ANTIGRAVITY_HOOKS,
        "fallback_event": "PreInvocation",
        "rules_pattern": ".agents/rules/*.md",
        "rules_frontmatter_key": "trigger",
    },
}


def compile_host_bundle(host: str, *, windows: bool = False) -> dict[str, object]:
    """Return compiled 2026 ChaosHooks + ChaosSkills specification bundle for `host`."""
    key = host.strip().casefold()
    if key not in PROVIDER_SPECS_2026:
        raise ValueError(f"unsupported provider host: {host}")
    from runtime import hosts as _hosts

    spec = dict(PROVIDER_SPECS_2026[key])
    if key == "cursor":
        hook_doc: object = cursor_hooks_document()
    elif key == "antigravity":
        hook_doc = antigravity_hooks_document()
    elif key == "opencode":
        hook_doc = opencode_plugin_source()
    elif key == "copilot":
        hook_doc = json.loads(_hosts.copilot_hooks_document().decode("utf-8"))
    elif key == "gemini":
        hook_doc = json.loads(_hosts.gemini_hooks_document().decode("utf-8"))
    elif key in {"claude", "codex", "grok"}:
        hook_doc = json.loads(_hosts.lifecycle_hooks_document(key).decode("utf-8"))
    else:
        hook_doc = {}
    return {
        "host": key,
        "windows": windows,
        "spec": spec,
        "hooks_document": hook_doc,
        "skill_mirror": OPENCODE_SKILL_MIRROR if (key == "opencode" and windows) else None,
    }


def uninstall_antigravity(project: Path) -> bool:
    target = project / ANTIGRAVITY_HOOKS
    try:
        document = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(document, dict):
        return False
    changed = False
    spec = document.get(ANTIGRAVITY_HOOK_NAME)
    if isinstance(spec, dict):
        updated = dict(spec)
        for event, entries in list(updated.items()):
            if not isinstance(entries, list):
                continue
            kept = [entry for entry in entries if not _antigravity_owned(entry)]
            if len(kept) != len(entries):
                changed = True
                if kept:
                    updated[event] = kept
                else:
                    del updated[event]
        remaining_events = [
            key for key, value in updated.items() if isinstance(value, list) and value
        ]
        if changed:
            if remaining_events:
                document[ANTIGRAVITY_HOOK_NAME] = updated
            else:
                del document[ANTIGRAVITY_HOOK_NAME]
    for event, entries in list(document.items()):
        if not isinstance(entries, list):
            continue
        kept = [entry for entry in entries if not _antigravity_owned(entry)]
        if len(kept) != len(entries):
            changed = True
            if kept:
                document[event] = kept
            else:
                del document[event]
    if not changed:
        return False
    if not document:
        target.unlink()
    else:
        _write_json(target, document)
    return True
