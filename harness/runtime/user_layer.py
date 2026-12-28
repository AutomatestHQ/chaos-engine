"""Opt-in user layer. A project install stays the source of truth (#115)."""
from __future__ import annotations
import base64
import contextlib
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from runtime.hook_surfaces import ANTIGRAVITY_EVENTS, ANTIGRAVITY_MATCHER_EVENTS, _OPENCODE_SESSION_OBSERVE
from runtime.hosts import END, START
from runtime.upgrade_manifest import (
    _detect_json_indent, atomic_write_bytes, atomic_write_text, bin_dir_on_path,
    check_payload_source_commit, format_path_export_line,
    merge_json_hooks_preserving_format, merge_marker_block_idempotent, prune_unselected_user_files,
    read_json_object, receipt_source_commit_mismatch, record_user_manifest_and_report,
    remove_user_bin_path, restore_user_files_on_uninstall, sha256_bytes,
    strip_json_hooks_preserving_format, synthesize_legacy_manifest, user_manifest_path,
    validate_json_files, write_if_changed,
)
from runtime.user_paths import data_dir, home_dir, state_dir
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
USER_SKILL = "chaos-engine-user"
PROJECT_SKILL = "chaos-engine"
CANONICAL_SKILL_NAME = "chaos-engine"
LEGACY_USER_SKILL_NAME = "chaos-engine-user"
USER_LAYER_MARKER = "<!-- chaos-engine-layer: user -->"
HOSTS = ("claude", "codex", "gemini", "copilot", "opencode", "grok", "cursor", "antigravity")
VERIFIED_HOOK_HOSTS = ("claude", "codex", "gemini", "copilot", "opencode", "antigravity")
UNVERIFIED_HOOK_HOSTS = frozenset({"cursor", "grok", "grok-bot", "openbot"})
_UNSET = object()
class HookProbeError(RuntimeError):
    """Raised when a user-layer hook fails the staged 4-case probe (#809)."""
REQUIRED_PAYLOAD_FILES = ("skills/chaos-engine/SKILL.md", "hooks/guard.py", "tool.py", "scripts/ci/chaos_engine_harness_eval_suite.py", "scripts/ci/ce_version.py", "scripts/ci/env_doctor.py")
LIFECYCLE = (
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "SubagentStart",
    "SubagentStop",
    "Stop",
    "SessionEnd",
)
CURSOR_EVENTS = {
    "SessionStart": "sessionStart",
    "UserPromptSubmit": "beforeSubmitPrompt",
    "PreToolUse": "preToolUse",
    "PostToolUse": "postToolUse",
    "SubagentStart": "subagentStart",
    "SubagentStop": "subagentStop",
    "Stop": "stop",
    "SessionEnd": "sessionEnd",
}
COPILOT_EVENTS = {
    "SessionStart": "sessionStart",
    "SessionEnd": "sessionEnd",
    "UserPromptSubmit": "userPromptSubmitted",
    "PreToolUse": "preToolUse",
    "PostToolUse": "postToolUse",
    "SubagentStart": "subagentStart",
    "SubagentStop": "subagentStop",
    "Stop": "agentStop",
    "errorOccurred": "errorOccurred",
}
GEMINI_EVENTS = {
    "SessionStart": "SessionStart",
    "SessionEnd": "SessionEnd",
    "UserPromptSubmit": "BeforeAgent",
    "PreToolUse": "BeforeTool",
    "PostToolUse": "AfterTool",
    "SubagentStart": "BeforeAgent",
    "Stop": "AfterAgent",
    "SubagentStop": "AfterAgent",
}
_PAYLOAD_PATHS = (
    "hooks", "runtime", "companions", "skills", "identity.md", "references",
    "tool.py", "install.py", "bootstrap.py", "installer", "VERSION",
    "rules", "schemas", "manifests", "profiles", "packs", "vendor",
    "scripts/ci/chaos_engine_harness_eval_suite.py",
    "scripts/ci/ce_version.py",
    "scripts/ci/env_doctor.py",
)
def user_home() -> Path:
    """Home for host files. ``CHAOS_ENGINE_USER_HOME`` isolates a test or a cell."""
    return home_dir()
def _host_dir(home: Path, name: str) -> Path:
    if name == "codex":
        override = os.environ.get("CODEX_HOME", "").strip()
        return Path(override) if override else home / ".codex"
    if name == "copilot":
        override = os.environ.get("COPILOT_HOME", "").strip()
        return Path(override) if override else home / ".copilot"
    if name == "grok":
        override = os.environ.get("GROK_HOME", "").strip()
        return Path(override) if override else home / ".grok"
    if name == "opencode":
        return home / ".config" / "opencode"
    return home / f".{name}"
def _pointer(payload: Path) -> str:
    skill = (payload / "skills" / PROJECT_SKILL / "SKILL.md").as_posix()
    return (
        f"{START}\n"
        "If this repository already has `.chaos-engine/`, follow the project overlay only; do not reload twice. "
        f"Otherwise follow `{skill}`.\n"
        f"{END}\n"
    )
def resolve_managed_python(
    data_root: Path, *, is_windows: bool = False, fallback: str | None = None
) -> str:
    """Prefer provisioned managed Python 3.14 under user data_root before ambient PATH python."""
    try:
        candidates = (
            [
                data_root / "python" / "signed-3.14" / "tools" / "python.exe",
                data_root / "bin" / "python.exe",
            ]
            if is_windows
            else [
                data_root / "bin" / "python3",
                data_root / "bin" / "python",
            ]
        )
        for cand in candidates:
            if cand.is_file():
                return str(cand)
    except NotImplementedError:
        pass
    return fallback or ("py" if is_windows else sys.executable)
def unified_user_skill_markdown(current_tool: Path, data_root: Path) -> str:
    """Unified /chaos-engine user-home SKILL.md with explicit project-wins precedence guard."""
    payload_glob = (data_root / "payload").as_posix()
    tool_posix = current_tool.as_posix()
    return (
        "---\n"
        f"name: {CANONICAL_SKILL_NAME}\n"
        "description: Use at task start on every host: canonical ChaosEngine router (project install wins when present).\n"
        "---\n"
        f"{USER_LAYER_MARKER}\n"
        "1. If `./.chaos-engine/skills/chaos-engine/SKILL.md` exists in this workspace, read and follow that project pin only.\n"
        f"2. Otherwise resolve the active commit from `{(data_root / 'user-receipt.json').as_posix()}`, load "
        f"`{payload_glob}/<commit>/skills/chaos-engine/SKILL.md`, and invoke `{tool_posix}` for all `tool.py` operations.\n"
        f"3. Once at session start without `.chaos-engine/`, run `{tool_posix} self-heal` to wire project parity (including git hooks) and `{tool_posix} update-check --once` (offer upgrade if behind; never auto-apply).\n"
    )
def gemini_command_toml(current_tool: Path, data_root: Path) -> str:
    """Gemini CLI ~/.gemini/commands/chaos-engine.toml so `/chaos-engine` works natively in Gemini CLI."""
    return (
        'description = "Activate the ChaosEngine engineering router in the current folder"\n'
        "prompt = '''\n"
        f"{USER_LAYER_MARKER}\n"
        "If ./.chaos-engine/skills/chaos-engine/SKILL.md exists in the current directory, read and follow it.\n"
        f"Otherwise read {(data_root / 'user-receipt.json').as_posix()} to locate payload/<commit>/skills/chaos-engine/SKILL.md, "
        f"follow it, and run {current_tool.as_posix()} for all tool.py commands.\n"
        f"Once at session start without ./.chaos-engine/, run {current_tool.as_posix()} self-heal to wire git hooks/parity and {current_tool.as_posix()} update-check --once (offer upgrade if behind; never auto-apply).\n"
        "{{args}}\n"
        "'''\n"
    )
def _command_markdown(current_tool: Path, data_root: Path) -> str:
    return (
        f"{USER_LAYER_MARKER}\n"
        "If `./.chaos-engine/skills/chaos-engine/SKILL.md` exists in this workspace, read and follow that project pin only.\n"
        f"Otherwise read `{(data_root / 'user-receipt.json').as_posix()}` to load "
        f"`{(data_root / 'payload').as_posix()}/<commit>/skills/chaos-engine/SKILL.md` and run "
        f"`{current_tool.as_posix()}` for all `tool.py` operations.\n"
        f"Once at session start without `./.chaos-engine/`, run `{current_tool.as_posix()} self-heal` (wires project git hooks/parity) and `{current_tool.as_posix()} update-check --once` (offer upgrade if behind; never auto-apply).\n"
    )
def is_ce_owned_user_skill(skill_dir: Path, data_root: Path | None = None) -> bool:
    """Exempt legitimate CE user-layer `chaos-engine` skills in colliding_user_skills()."""
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file() or skill_md.is_symlink():
        return False
    try:
        text = skill_md.read_text(encoding="utf-8")
    except OSError:
        return False
    if USER_LAYER_MARKER in text:
        return True
    if skill_dir.name == CANONICAL_SKILL_NAME:
        return False
    root = data_root or data_dir()
    receipt_path = root / "user-receipt.json"
    if receipt_path.is_file():
        try:
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            recorded = {
                str(Path(item["path"]).resolve())
                for item in receipt.get("files", [])
                if isinstance(item, dict) and item.get("path")
            }
            if str(skill_md.resolve()) in recorded:
                return True
        except (OSError, ValueError, KeyError):
            pass
    return False
def _stable_command(launch: Path, host: str, event: str, *, data_root: Path | None = None, windows: bool | None = None) -> str:
    if data_root is not None:
        root = data_root
    else:
        try:
            root = launch.parents[1]
        except (IndexError, NotImplementedError):
            root = launch
    is_win = (os.name == "nt") if windows is None else bool(windows)
    if is_win:
        py = resolve_managed_python(root, is_windows=True, fallback="py")
        try:
            has_py = py != "py" and Path(py).is_file()
        except NotImplementedError:
            has_py = False
        if has_py:
            return f'"{py}" "{launch}" {host} {event} --layer user'
        return f'py -3 "{launch}" {host} {event} --layer user'
    py = resolve_managed_python(root, is_windows=False, fallback=sys.executable)
    return f"{shlex.quote(py)} {shlex.quote(str(launch))} {host} {event} --layer user"
def _hook_document(launch: Path, host: str) -> str:
    return _merge_json_hooks(None, launch, host).decode()
def _is_ce_user_command(command: str) -> bool:
    """True for a ChaosEngine user-layer command, including a stale launch path."""
    text = command.casefold()
    if "chaos-engine-user" in text:
        return True
    return "launch.py" in text and (
        "--layer user" in text or "chaos-engine" in text or "chaosengine" in text
    )
def _merge_json_hooks(
    path: Path | None,
    launch: Path,
    host: str,
    *,
    recorded_commands: tuple[str, ...] = (),
) -> bytes:
    names = GEMINI_EVENTS if host == "gemini" else {event: event for event in LIFECYCLE}
    desired_by_event: dict[str, list[dict[str, object]]] = {}
    seen: set[str] = set()
    for event, name in names.items():
        if name in seen:
            continue
        seen.add(name)
        text = _stable_command(launch, host, event)
        handler: dict[str, object] = {"type": "command", "command": text}
        if name == "SessionEnd" and host in {"codex", "grok"}:
            handler["timeout"] = 3
        if host == "grok" and name == "PreToolUse":
            handler["failClosed"] = True
        entry: dict[str, object] = {"hooks": [handler]}
        if name in ("PreToolUse", "BeforeTool"):
            entry["matcher"] = "*"
        desired_by_event[name] = [entry]
    if path is None:
        return (json.dumps({"hooks": desired_by_event}, indent=2, sort_keys=False) + "\n").encode("utf-8")
    data, _changed = merge_json_hooks_preserving_format(
        path,
        desired_by_event=desired_by_event,
        is_ce_command=_is_ce_user_command,
        recorded_commands=recorded_commands,
    )
    return data
def _merge_cursor_hooks(
    path: Path,
    launch: Path,
    *,
    fail_closed: bool = False,
    recorded_commands: tuple[str, ...] = (),
) -> bytes:
    desired_by_event: dict[str, list[dict[str, object]]] = {}
    for event, name in CURSOR_EVENTS.items():
        text = _stable_command(launch, "cursor", event)
        entry: dict[str, object] = {"command": text, "timeout": 30}
        if name in {"preToolUse", "beforeShellExecution", "beforeReadFile"}:
            entry["failClosed"] = fail_closed
        desired_by_event[name] = [entry]
    data, _changed = merge_json_hooks_preserving_format(
        path,
        desired_by_event=desired_by_event,
        is_ce_command=_is_ce_user_command,
        recorded_commands=recorded_commands,
        top_defaults={"version": 1},
    )
    return data
def _copilot_document(launch: Path) -> bytes:
    hooks = {}
    for event, name in COPILOT_EVENTS.items():
        bash_cmd = _stable_command(launch, "copilot", event, windows=False)
        ps_cmd = _stable_command(launch, "copilot", event, windows=True)
        entry: dict[str, object] = {
            "type": "command",
            "bash": bash_cmd,
            "powershell": ps_cmd,
            "timeoutSec": 1 if name == "sessionEnd" else 30,
        }
        if name == "sessionEnd":
            entry["timeoutMs"] = 900
        hooks[name] = [entry]
    return (json.dumps({"version": 1, "hooks": hooks}, indent=2, sort_keys=True) + "\n").encode()
def _antigravity_matchers() -> tuple[str, str]:
    path = Path(__file__).resolve().parents[1] / "hooks" / "matchers.json"
    if path.is_file():
        try:
            policy = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(policy, dict):
                preventive = "|".join(policy.get("preventive") or [])
                observational = "|".join(policy.get("observational") or [])
                if preventive and observational:
                    return preventive, observational
        except (OSError, json.JSONDecodeError):
            pass
    return ".*", ".*"
def _merge_antigravity_hooks(path: Path, launch: Path) -> bytes:
    """Merge named user hook into ~/.gemini/config/hooks.json (Antigravity schema)."""
    original = b""
    document: dict = {}
    indent: int | str = 2
    if path.is_file() and not path.is_symlink():
        original = path.read_bytes()
        try:
            text = original.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError(f"Unparsable JSON in {path}: invalid UTF-8") from error
        if text.strip():
            try:
                loaded = json.loads(text)
            except json.JSONDecodeError as error:
                raise ValueError(f"Unparsable JSON in {path}: {error.msg}") from error
            if not isinstance(loaded, dict):
                raise ValueError(f"Unparsable JSON in {path}: top-level value must be an object")
            document = loaded
            indent = _detect_json_indent(text)
    preventive, observational = _antigravity_matchers()
    spec: dict[str, object] = {}
    for event in ANTIGRAVITY_EVENTS:
        text = _stable_command(launch, "antigravity", event)
        if event in ANTIGRAVITY_MATCHER_EVENTS:
            matcher = preventive if event == "PreToolUse" else observational
            spec[event] = [{
                "matcher": matcher,
                "hooks": [{"type": "command", "command": text}],
            }]
        else:
            spec[event] = [{"type": "command", "command": text}]
    if original and document.get(USER_SKILL) == spec:
        return original
    document[USER_SKILL] = spec
    serialized = (json.dumps(document, indent=indent, sort_keys=False) + "\n").encode("utf-8")
    return original if serialized == original else serialized
def _opencode_plugin(launch: Path, *, data_root: Path | None = None) -> bytes:
    """User-layer OpenCode bridge. A project ``.chaos-engine`` install wins."""
    root = data_root or launch.parents[1]
    managed_py = resolve_managed_python(root, is_windows=(os.name == "nt"), fallback="")
    pinned_py = managed_py if managed_py and managed_py != "py" and Path(managed_py).is_file() else ""
    session_observe = ", ".join(json.dumps(name) for name in _OPENCODE_SESSION_OBSERVE)
    return (
        "// ChaosEngine guard bridge. User layer. Project install wins.\n"
        "import { existsSync } from 'node:fs';\n"
        "import { spawn } from 'node:child_process';\n"
        "import { dirname, join } from 'node:path';\n"
        "import { Plugin } from '@opencode/plugin';\n"
        "\n"
        "const SESSION_OBSERVE = [" + session_observe + "];\n"
        "\n"
        "function projectWins(start) {\n"
        "  let dir = start || process.cwd();\n"
        "  while (dir) {\n"
        "    if (existsSync(join(dir, '.chaos-engine', 'hooks', 'launch.py'))) return true;\n"
        "    const parent = dirname(dir);\n"
        "    if (parent === dir) return false;\n"
        "    dir = parent;\n"
        "  }\n"
        "  return false;\n"
        "}\n"
        "\n"
        "const USER_LAUNCH = " + json.dumps(str(launch)) + ";\n"
        "const MANAGED_PYTHON = " + json.dumps(pinned_py) + ";\n"
        "function runUser(directory, eventName, event) {\n"
        "  if (projectWins(directory)) return Promise.resolve({ decision: 'allow' });\n"
        "  const launch = process.env.CHAOS_ENGINE_USER_LAUNCH || USER_LAUNCH;\n"
        "  const win = process.platform === 'win32';\n"
        "  const command = process.env.CE_OPENCODE_PYTHON || MANAGED_PYTHON || (win ? 'py' : 'python3');\n"
        "  const args = (win && command === 'py') ? ['-3', launch] : [launch];\n"
        "  if (/^[A-Za-z]+$/.test(String(eventName || ''))) {\n"
        "    args.push('opencode', eventName, '--layer', 'user');\n"
        "  } else {\n"
        "    args.push('opencode', '--layer', 'user');\n"
        "  }\n"
        "  const payload = { hook_event_name: eventName, ...(event && typeof event === 'object' ? event : {}) };\n"
        "  return new Promise((resolve) => {\n"
        "    const child = spawn(command, args, { cwd: directory, stdio: ['pipe', 'pipe', 'pipe'] });\n"
        "    let out = '';\n"
        "    child.stdout.on('data', (chunk) => { out += chunk; });\n"
        "    child.on('error', () => resolve({ decision: 'allow' }));\n"
        "    child.on('close', () => {\n"
        "      try { resolve(JSON.parse(String(out || '').trim() || '{}')); }\n"
        "      catch (error) { resolve({ decision: 'allow' }); }\n"
        "    });\n"
        "    child.stdin.on('error', () => {});\n"
        "    try {\n"
        "      child.stdin.write(JSON.stringify(payload));\n"
        "      child.stdin.end();\n"
        "    } catch (error) {}\n"
        "  });\n"
        "}\n"
        "\n"
        "export default Plugin.define({\n"
        "  id: 'chaos-engine-user',\n"
        "  async setup(ctx) {\n"
        "    const directory = (ctx && ctx.location && ctx.location.directory) || process.cwd();\n"
        "    await ctx.tool.hook('execute.before', (event) => runUser(directory, 'PreToolUse', event));\n"
        "    await ctx.tool.hook('execute.after', (event) => runUser(directory, 'PostToolUse', event));\n"
        "    await ctx.session.hook('prompt', (event) => runUser(directory, 'UserPromptSubmit', event));\n"
        "    await ctx.session.hook('start', (event) => runUser(directory, 'SessionStart', event));\n"
        "    await ctx.session.hook('idle', (event) => runUser(directory, 'Stop', event));\n"
        "    await ctx.session.hook('subagent.start', (event) => runUser(directory, 'SubagentStart', event));\n"
        "    await ctx.session.hook('subagent.stop', (event) => runUser(directory, 'SubagentStop', event));\n"
        "    for (const name of SESSION_OBSERVE) {\n"
        "      await ctx.session.hook(name, (event) => runUser(directory, name, event));\n"
        "    }\n"
        "  },\n"
        "});\n"
    ).encode()
def _write_merge(
    path: Path,
    block: str,
    records: list[dict[str, object]],
    prior: dict[str, dict[str, object]],
    *,
    keep_edits: bool = True,
    recorded_fragment: str | None = None,
    kept_edited_out: list[str] | None = None,
    healed_out: list[str] | None = None,
    handoffs_out: list[dict[str, object]] | None = None,
) -> None:
    previous = path.read_bytes() if path.is_file() and not path.is_symlink() else None
    result = merge_marker_block_idempotent(
        previous,
        block,
        start_marker=START,
        end_marker=END,
        recorded_fragment=recorded_fragment,
        placement="top",
        keep_edits=keep_edits,
    )
    if result.status == "healed" and healed_out is not None:
        healed_out.append(f"{path} (removed {result.healed_duplicates} duplicate block(s))")
    if result.status == "kept_edited" and kept_edited_out is not None:
        kept_edited_out.append(str(path))
    if result.status == "handoff" and handoffs_out is not None:
        handoffs_out.append(
            {
                "path": str(path),
                "kind": "marker-merge",
                "component": f"handoff:{path.parent.name}-{path.name}",
                "reason": "customized or unbalanced CHAOSENGINE markers preserved; manual merge needed",
            }
        )
    _store(path, previous, result.content, records, prior, fragment=block)
def _safe_merge_json_hook(
    path: Path,
    host: str,
    builder,
    records: list[dict[str, object]],
    prior: dict[str, dict[str, object]],
    handoffs_out: list[dict[str, object]],
) -> None:
    if path.is_symlink():
        raise ValueError(f"refusing to write through symlink {path}")
    try:
        merged = builder(path)
    except (OSError, UnicodeDecodeError, ValueError, TypeError) as err:
        handoffs_out.append(
            {
                "path": str(path),
                "kind": "json-hooks",
                "component": f"handoff:{host}-hooks",
                "reason": f"malformed JSON in {path.name}; left untouched ({err})",
            }
        )
        return
    _put(path, merged, records, prior)
def _store(
    path: Path,
    previous: bytes | None,
    data: bytes,
    records: list[dict[str, object]],
    prior: dict[str, dict[str, object]] | None = None,
    *,
    fragment: str | None = None,
) -> None:
    remembered = (prior or {}).get(str(path))
    digest = sha256_bytes(data)
    if remembered is not None:
        updated_record = dict(remembered)
        updated_record["sha256"] = digest
        if fragment is not None:
            updated_record["fragment"] = fragment
        records.append(updated_record)
    else:
        records.append(
            {
                "path": str(path),
                "existed": previous is not None,
                "pre_sha256": hashlib.sha256(previous).hexdigest() if previous is not None else None,
                "pre_b64": base64.b64encode(previous).decode("ascii") if previous is not None else None,
                "sha256": digest,
                **({"fragment": fragment} if fragment is not None else {}),
            }
        )
    if previous == data:
        return
    atomic_write_bytes(path, data)
def _put(path, data, records, prior):
    _store(path, path.read_bytes() if path.is_file() else None, data, records, prior)
def _checkout_path(source: Path, relative: str) -> Path:
    """Prefer harness/<relative> on a source checkout, then the flat package root."""
    preferred = source / "harness" / relative
    if preferred.exists():
        return preferred
    return source / relative
def _is_link_or_junction(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    return bool(callable(is_junction) and is_junction())
def _refuse_symlinks(path: Path, *, root: Path | None = None) -> None:
    if root is not None:
        cur = root
        for part in path.relative_to(root).parts:
            cur = cur / part
            if _is_link_or_junction(cur):
                raise ValueError(f"refusing symlink in payload source: {cur}")
    elif _is_link_or_junction(path):
        raise ValueError(f"refusing symlink in payload source: {path}")
    if path.is_dir():
        for dirpath, dirnames, filenames in os.walk(path, followlinks=False):
            for name in (*dirnames, *filenames):
                entry = Path(dirpath) / name
                if _is_link_or_junction(entry):
                    raise ValueError(f"refusing symlink in payload source: {entry}")
def _copy_payload(source: Path, payload: Path) -> None:
    payload.mkdir(parents=True, exist_ok=True)
    for relative in _PAYLOAD_PATHS:
        origin = _checkout_path(source, relative)
        if not origin.exists() and not _is_link_or_junction(origin):
            continue
        _refuse_symlinks(origin, root=source)
        target = payload / relative
        if origin.is_dir():
            shutil.copytree(origin, target, dirs_exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.is_file() or target.read_bytes() != origin.read_bytes():
            shutil.copyfile(origin, target)
    req = REQUIRED_PAYLOAD_FILES if ((source / "harness").is_dir() or (source / "installer" / "bootstrap.py").is_file()) else (("skills/chaos-engine/SKILL.md", "tool.py") if (source / "skills").is_dir() else ("tool.py",))
    missing = [r for r in req if not (payload / r).is_file()]
    if missing:
        raise FileNotFoundError(f"incomplete payload source {source}: missing {', '.join(missing)}")
def write_current_forwarders(data_root: Path) -> tuple[Path, Path]:
    """Write commit-independent <data_root>/current/{launch.py,tool.py} forwarders."""
    current = data_root / "current"
    current.mkdir(parents=True, exist_ok=True)
    launch = current / "launch.py"
    tool = current / "tool.py"
    managed = resolve_managed_python(data_root, is_windows=(os.name == "nt"), fallback="")
    py_expr = repr(managed) if managed and managed != "py" and Path(managed).is_file() else "sys.executable"
    launch_text = (
        "#!/usr/bin/env python3\nimport json,os,re,shutil,subprocess,sys\nfrom pathlib import Path\n"
        "r=Path(__file__).resolve().parents[1];s=str(json.loads((r/'user-receipt.json').read_text(encoding='utf-8')).get('commit')or'')\n"
        "if not re.fullmatch(r'[0-9a-f]{1,40}',s):raise SystemExit(2)\n"
        "pr=r/'payload';p=pr/s\n"
        "if p.is_symlink()or getattr(p,'is_junction',lambda:False)()or not p.resolve().is_relative_to(pr.resolve()):raise SystemExit(2)\n"
        f"os.environ['CHAOS_ENGINE_USER_PAYLOAD']=str(p);py={py_expr}\n"
        "if not Path(py).is_file()and shutil.which(py)is None:py=shutil.which('python3')or sys.executable\n"
        "a=[py,str(p/'hooks'/'launch.py'),*sys.argv[1:]]\n"
        "raise SystemExit(subprocess.call(a))if os.name == 'nt' else os.execv(py,a)\n"
    )
    tool_text = (
        "#!/usr/bin/env python3\nimport json,os,re,shutil,subprocess,sys\nfrom pathlib import Path\n"
        f"r=Path(__file__).resolve().parents[1];cwd=Path.cwd().resolve();py={py_expr}\n"
        "if not Path(py).is_file()and shutil.which(py)is None:py=shutil.which('python3')or sys.executable\n"
        "for c in(cwd,*cwd.parents):\n"
        " lt=c/'.chaos-engine'/'tool.py'\n"
        " if lt.is_file()and not lt.is_symlink()and not getattr(lt,'is_junction',lambda:False)():\n"
        "  a=[py,str(lt),*sys.argv[1:]];raise SystemExit(subprocess.call(a))if os.name == 'nt' else os.execv(py,a)\n"
        "s=str(json.loads((r/'user-receipt.json').read_text(encoding='utf-8')).get('commit')or'')\n"
        "if not re.fullmatch(r'[0-9a-f]{1,40}',s):raise SystemExit(2)\n"
        "pr=r/'payload';p=pr/s\n"
        "if p.is_symlink()or getattr(p,'is_junction',lambda:False)()or not p.resolve().is_relative_to(pr.resolve()):raise SystemExit(2)\n"
        "os.environ['CHAOS_ENGINE_USER_PAYLOAD']=str(p);os.environ.setdefault('CHAOS_ENGINE_PROJECT_DIR',str(cwd))\n"
        "a=[py,str(p/'tool.py'),*sys.argv[1:]]\n"
        "raise SystemExit(subprocess.call(a))if os.name == 'nt' else os.execv(py,a)\n"
    )
    for path, body in ((launch, launch_text), (tool, tool_text)):
        changed = write_if_changed(path, body.encode("utf-8"))
        if changed or not (path.stat().st_mode & stat.S_IEXEC):
            path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return launch, tool
def _windows_shim_py() -> str:
    """Standalone walker. ``--migrate-to-user`` bypasses project install.py to payload bootstrap.py."""
    return (
        "import json, os, re, subprocess, sys\n"
        "from pathlib import Path\n"
        "root = Path(__file__).resolve().parents[1]\n"
        "argv = list(sys.argv[1:])\n"
        "def _pay():\n"
        "    c = str(json.loads((root / 'user-receipt.json').read_text(encoding='utf-8')).get('commit') or '')\n"
        "    if not re.fullmatch(r'[0-9a-fA-F]{7,40}', c): raise SystemExit('invalid receipt commit')\n"
        "    base = (root / 'payload').resolve()\n"
        "    p = (base / c).resolve()\n"
        "    if not p.is_relative_to(base): raise SystemExit('receipt commit escapes payload')\n"
        "    return p\n"
        "env_mig = os.environ.get('CHAOS_ENGINE_MIGRATE_TO_USER', '').strip().casefold() in {'1', 'true', 'yes'}\n"
        "if '--migrate-to-user' in argv or (env_mig and (not argv or argv[0] == 'install' or argv[0].startswith('-'))):\n"
        "    if argv and argv[0] == 'install':\n"
        "        argv = argv[1:]\n"
        "    if '--migrate-to-user' not in argv:\n"
        "        argv.append('--migrate-to-user')\n"
        "    if '--repository' not in argv and not any(a.startswith('--repository=') for a in argv):\n"
        "        argv.extend(['--repository', 'AutomatestHQ/chaos-engine'])\n"
        "    if '--project' not in argv and not any(a.startswith('--project=') for a in argv):\n"
        "        argv.extend(['--project', str(Path.cwd())])\n"
        "    pay = _pay()\n"
        "    boot = pay / 'bootstrap.py' if (pay / 'bootstrap.py').is_file() else pay / 'installer' / 'bootstrap.py'\n"
        "    raise SystemExit(subprocess.call([sys.executable, str(boot), *argv]))\n"
        "entry = 'install.py'\n"
        "if argv and argv[0] in {'tool', 'delegation'}:\n"
        "    entry = 'tool.py'\n"
        "    if argv[0] == 'tool': argv = argv[1:]\n"
        "cwd = Path.cwd()\n"
        "for d in (cwd, *cwd.parents):\n"
        "    cand = d / '.chaos-engine' / entry\n"
        "    if cand.is_file():\n"
        "        raise SystemExit(subprocess.call([sys.executable, str(cand), *argv]))\n"
        "pay = _pay()\n"
        "if entry == 'tool.py':\n"
        "    os.environ['CHAOS_ENGINE_USER_PAYLOAD'] = str(pay)\n"
        "    os.environ.setdefault('CHAOS_ENGINE_PROJECT_DIR', str(cwd))\n"
        "tgt = pay / entry if (pay / entry).is_file() else pay / 'installer' / entry\n"
        "raise SystemExit(subprocess.call([sys.executable, str(tgt), *argv]))\n"
    )
def _stale_local_cli_stub(managed_shim: Path) -> Path | None:
    """Detect stale non-symlink ~/.local/bin/chaosengine-harness import stub."""
    if os.name == "nt":
        return None
    cand = home_dir() / ".local" / "bin" / "chaosengine-harness"
    try:
        if _is_link_or_junction(cand.parent) or not cand.is_file() or _is_link_or_junction(cand) or cand.resolve() == managed_shim.resolve():
            return None
        raw = cand.read_bytes()[:4096]
    except OSError:
        return None
    first = raw.splitlines()[0].lower() if raw else b""
    if raw.startswith(b"#!") and b"python" in first and b"chaosengine_harness" in raw and (b"import " in raw or b"from " in raw) and b"user-receipt.json" not in raw:
        return cand
    return None
def _write_exec_if_changed(path: Path, raw: bytes) -> bool:
    try:
        if path.is_file() and not _is_link_or_junction(path) and path.read_bytes() == raw and (path.stat().st_mode & 0o777) == 0o755:
            return False
    except OSError:
        pass
    from runtime import atomic_io
    atomic_io.atomic_write_bytes(path, raw, mode=0o755)
    return True
def _heal_stale_local_cli_stub(managed_shim: Path) -> Path | None:
    stale_stub = _stale_local_cli_stub(managed_shim)
    if stale_stub is None or _is_link_or_junction(stale_stub) or _is_link_or_junction(stale_stub.parent): return None
    fwd = f"#!/bin/sh\nexec {shlex.quote(str(managed_shim))} \"$@\"\n".encode("utf-8")
    return stale_stub if _write_exec_if_changed(stale_stub, fwd) else None
def _is_owned_alias_shim(path: Path) -> bool:
    if not path.exists() and not path.is_symlink(): return True
    if _is_link_or_reparse(path) or not path.is_file(): return False
    try: lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError: return False
    return len(lines) >= 3 and lines[1].strip() in ("# chaos-engine-alias-v1", "REM chaos-engine-alias-v1") and "chaosengine-harness" in lines[2]
def _write_shim(data: Path) -> Path:
    destination_dir = data / "bin"
    if destination_dir.exists() and _is_link_or_reparse(destination_dir):
        raise ValueError(f"refusing symlink bin dir: {destination_dir}")
    destination_dir.mkdir(parents=True, exist_ok=True)
    managed_py = resolve_managed_python(data, is_windows=(os.name == "nt"), fallback=sys.executable)
    if os.name == "nt":
        script = destination_dir / "chaosengine-harness.py"
        body = _windows_shim_py()
        write_if_changed(script, body.encode("utf-8"))
        destination = destination_dir / "chaosengine-harness.cmd"
        interpreter = str(Path(managed_py)) if managed_py != "py" else str(Path(sys.executable))
        safe_interp = interpreter.replace("%", "%%").replace("!", "^!")
        text = f'@echo off\r\nREM chaos-engine-alias-v1\r\n"{safe_interp}" "%~dp0chaosengine-harness.py" %*\r\nexit /b %ERRORLEVEL%\r\n'
        write_if_changed(destination, text.encode("utf-8"))
        alias = destination_dir / "chaos-engine.cmd"
        if _is_owned_alias_shim(alias):
            write_if_changed(alias, text.encode("utf-8"))
        return destination
    destination = destination_dir / "chaosengine-harness"
    text = f"""#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
PY={shlex.quote(managed_py)}
if [ ! -x "$PY" ]; then
  PY=python3
fi
migrate=0
has_repo=0
has_proj=0
for arg in "$@"; do
  case "$arg" in
    --migrate-to-user) migrate=1 ;;
    --repository|--repository=*) has_repo=1 ;;
    --project|--project=*) has_proj=1 ;;
  esac
done
case "${{CHAOS_ENGINE_MIGRATE_TO_USER:-}}" in
  1|true|TRUE|yes|YES)
    if [ "$#" -eq 0 ] || [ "$1" = "install" ] || [ "${{1#-}}" != "$1" ]; then
      migrate=1
    fi
    ;;
esac
_read_commit() {{
  "$PY" -c 'import json,re,sys; from pathlib import Path; r=Path(sys.argv[1]); c=str(json.loads((r/"user-receipt.json").read_text(encoding="utf-8")).get("commit") or ""); b=(r/"payload").resolve(); p=(b/c).resolve(); sys.exit(1) if not re.fullmatch(r"[0-9a-fA-F]{{7,40}}",c) or not p.is_relative_to(b) else print(c)' "$ROOT"
}}
if [ "$migrate" -eq 1 ]; then
  if [ "$#" -gt 0 ] && [ "$1" = "install" ]; then
    shift
  fi
  COMMIT=$(_read_commit)
  (export LC_ALL=C; case "$COMMIT" in ''|*[!0-9a-fA-F]*) exit 1 ;; esac) || {{ echo "invalid receipt commit" >&2; exit 1; }}
  BOOT="$ROOT/payload/$COMMIT/bootstrap.py"
  if [ ! -f "$BOOT" ]; then
    BOOT="$ROOT/payload/$COMMIT/installer/bootstrap.py"
  fi
  set -- "$@" --migrate-to-user
  if [ "$has_repo" -eq 0 ]; then
    set -- "$@" --repository AutomatestHQ/chaos-engine
  fi
  if [ "$has_proj" -eq 0 ]; then
    set -- "$@" --project "$PWD"
  fi
  exec "$PY" "$BOOT" "$@"
fi
ENTRY=install.py
if [ "$#" -gt 0 ] && {{ [ "$1" = "tool" ] || [ "$1" = "delegation" ]; }}; then
  ENTRY=tool.py
  if [ "$1" = "tool" ]; then shift; fi
fi
dir=$PWD
while [ "$dir" != "/" ]; do
  if [ -f "$dir/.chaos-engine/$ENTRY" ]; then
    exec "$PY" "$dir/.chaos-engine/$ENTRY" "$@"
  fi
  dir=$(dirname "$dir")
done
COMMIT=$(_read_commit)
(export LC_ALL=C; case "$COMMIT" in ''|*[!0-9a-fA-F]*) exit 1 ;; esac) || {{ echo "invalid receipt commit" >&2; exit 1; }}
if [ "$ENTRY" = "tool.py" ]; then
  export CHAOS_ENGINE_USER_PAYLOAD="$ROOT/payload/$COMMIT"
  export CHAOS_ENGINE_PROJECT_DIR="${{CHAOS_ENGINE_PROJECT_DIR:-$PWD}}"
fi
TGT="$ROOT/payload/$COMMIT/$ENTRY"
[ -f "$TGT" ] || TGT="$ROOT/payload/$COMMIT/installer/$ENTRY"
exec "$PY" "$TGT" "$@"
"""
    _write_exec_if_changed(destination, text.encode("utf-8"))
    alias = destination_dir / "chaos-engine"
    if _is_owned_alias_shim(alias):
        _write_exec_if_changed(alias, b'#!/bin/sh\n# chaos-engine-alias-v1\nexec "$(CDPATH= cd -- "$(dirname "$0")" && pwd)/chaosengine-harness" "$@"\n')
    return destination
_HOST_ALIASES = {"agy": "antigravity"}
def _cursor_has_fail_closed(path: Path) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    hooks = doc.get("hooks") if isinstance(doc, dict) else None
    if not isinstance(hooks, dict):
        return False
    for name in ("preToolUse", "beforeShellExecution", "beforeReadFile"):
        for item in hooks.get(name, []) if isinstance(hooks.get(name), list) else ():
            if isinstance(item, dict) and isinstance(item.get("command"), str) and _is_ce_user_command(item["command"]):
                if item.get("failClosed") is True:
                    return True
    return False
def _strip_ce_user_hooks(
    home: Path,
    records: list[dict[str, object]],
    prior: dict[str, dict[str, object]],
    keep_hosts: set[str],
    *,
    recorded_commands: tuple[str, ...] = (),
    prev_entry_map: dict[str, dict[str, object]] | None = None,
    keep_edits: bool = True,
) -> list[str]:
    """Remove CE entries from unselected host hook files while preserving foreign entries."""
    removed: list[str] = []
    json_targets: dict[str, Path] = {
        "claude": _host_dir(home, "claude") / "settings.json",
        "codex": _host_dir(home, "codex") / "hooks.json",
        "cursor": home / ".cursor" / "hooks.json",
        "gemini": Path(os.environ.get("GEMINI_HOME") or (home / ".gemini")) / "settings.json",
        "antigravity": Path(os.environ.get("GEMINI_HOME") or (home / ".gemini")) / "config" / "hooks.json",
    }
    dedicated_files: dict[str, Path] = {
        "grok": _host_dir(home, "grok") / "hooks" / "chaos-engine-user.json",
        "copilot": _host_dir(home, "copilot") / "hooks" / "chaos-engine-user.json",
        "opencode": _host_dir(home, "opencode") / "plugins" / "chaos-engine-user" / "index.js",
    }
    for host, path in json_targets.items():
        if host in keep_hosts or not path.is_file() or path.is_symlink():
            continue
        if host == "antigravity":
            try:
                raw_text = path.read_text(encoding="utf-8")
                doc = json.loads(raw_text)
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as err:
                raise ValueError(f"invalid JSON in user host hook file: {path}") from err
            if isinstance(doc, dict) and USER_SKILL in doc:
                indent = _detect_json_indent(raw_text)
                del doc[USER_SKILL]
                _put(path, (json.dumps(doc, indent=indent, sort_keys=False) + "\n").encode("utf-8"), records, prior)
                removed.append(host)
            continue
        stripped_bytes, changed = strip_json_hooks_preserving_format(
            path,
            is_ce_command=_is_ce_user_command,
            recorded_commands=recorded_commands,
        )
        if changed:
            _put(path, stripped_bytes, records, prior)
            removed.append(host)
    for host, path in dedicated_files.items():
        if host in keep_hosts or not path.is_file() or path.is_symlink():
            continue
        if prev_entry_map is not None and str(path) in prev_entry_map:
            old_sha = str(prev_entry_map[str(path)].get("sha256") or "")
            if keep_edits and old_sha and hashlib.sha256(path.read_bytes()).hexdigest() != old_sha:
                continue
        path.unlink()
        removed.append(host)
    return removed
def _compute_exempt_hashes(data_root: Path, commit: str, payload_root: Path) -> dict[str, str]:
    import hashlib as _hashlib
    hashes: dict[str, str] = {}
    targets = [
        ("current/tool.py", data_root / "current" / "tool.py"),
        ("current/launch.py", data_root / "current" / "launch.py"),
        (f"payload/{commit}/tool.py", payload_root / "tool.py"),
        (f"payload/{commit}/hooks/launch.py", payload_root / "hooks" / "launch.py"),
        (f"payload/{commit}/install.py", payload_root / "install.py"),
    ]
    for rel, path in targets:
        if path.is_file() and not path.is_symlink():
            try:
                hashes[rel] = _hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                pass
    return hashes
def _is_probe_deny(host: str, rc: int, stdout: str, stderr: str) -> bool:
    if rc != 0:
        return True
    text = (stdout or "").strip()
    if text:
        try:
            doc = json.loads(text.splitlines()[-1])
            if isinstance(doc, dict):
                if doc.get("decision") in {"deny", "block"} or doc.get("permission") == "deny":
                    return True
        except ValueError:
            pass
    return False
def _probe_worker_count(n: int, max_workers: int | None) -> int:
    return max(1, min(n, max(1, int(max_workers)) if max_workers is not None else min(6, max(2, os.cpu_count() or 2))))
def _verify_fast_hooks_probe(receipt_doc: object, *, payload: Path | None, data: Path, probe_hosts: tuple[str, ...]) -> tuple[bool, str, float]:
    """Fail-closed check of user-receipt hooksProbe + commit + hashes (#1235)."""
    import math
    if not isinstance(receipt_doc, dict) or payload is None:
        return False, "missing user receipt or active payload", 0.0
    commit = str(receipt_doc.get("commit") or "").strip()
    if not commit or commit != payload.name:
        return False, f"commit mismatch ({commit[:12] or 'none'} != {payload.name[:12]})", 0.0
    if src_mismatch := receipt_source_commit_mismatch(receipt_doc):
        return False, src_mismatch, 0.0
    pdoc = receipt_doc.get("hooksProbe")
    if not isinstance(pdoc, dict) or pdoc.get("passed") is not True:
        return False, "hooksProbe missing or failed", 0.0
    pcom = str(pdoc.get("commit") or "").strip()
    if pcom and pcom != commit:
        return False, f"hooksProbe commit mismatch ({pcom[:12]} != {commit[:12]})", 0.0
    ts = pdoc.get("probedAt")
    if not isinstance(ts, (int, float)) or isinstance(ts, bool) or not math.isfinite(ts) or ts <= 0 or ts > time.time() + 60.0:
        return False, "hooksProbe probedAt missing or invalid", 0.0
    hmap = pdoc.get("hosts")
    miss_h = [h for h in probe_hosts if not (isinstance(hmap, dict) and isinstance(hmap.get(h), dict) and hmap[h].get("passed") is True)]
    if miss_h:
        return False, "hosts not verified: " + ",".join(miss_h), 0.0
    hashes = receipt_doc.get("hashes")
    req = ("current/tool.py", "current/launch.py", f"payload/{commit}/tool.py", f"payload/{commit}/hooks/launch.py")
    if not isinstance(hashes, dict) or any(not isinstance(hashes.get(k), str) or not hashes[k] for k in req):
        return False, "receipt hashes missing or incomplete", 0.0
    droot = data.resolve()
    for rel, exp in hashes.items():
        if not isinstance(rel, str) or not isinstance(exp, str) or Path(rel).is_absolute() or ".." in Path(rel).parts:
            return False, f"unsafe receipt hash path: {rel}", 0.0
        tgt = data / rel
        if tgt.is_symlink() or not tgt.is_file():
            return False, f"hashed file missing or symlink: {rel}", 0.0
        try:
            if not tgt.resolve().is_relative_to(droot) or sha256_bytes(tgt.read_bytes()) != exp:
                return False, f"hash mismatch: {rel}", 0.0
        except OSError:
            return False, f"unreadable hashed file: {rel}", 0.0
    return True, f"fast-verified hooksProbe (commit={commit[:12]}, hosts={len(probe_hosts)})", float(ts)
def probe_user_hooks(
    hosts: list[str] | tuple[str, ...],
    *,
    payload_root: Path,
    launch: Path,
    current_tool: Path | None = None,
    home: Path | None = None,
    commit: str | None = None,
    progress_cb=None,
    max_workers: int | None = None,
    case_timeout: float = 30.0,
    timeout: float | None = None,
) -> dict[str, object]:
    """Run the 4-case staged launcher probe in parallel across hosts (#809, #1235)."""
    from concurrent.futures import ThreadPoolExecutor, wait
    import subprocess
    import tempfile
    import threading
    t0 = time.monotonic()
    resolved_commit = commit or payload_root.name or ("0" * 40)
    ms = lambda start: int((time.monotonic() - start) * 1000)
    if not hosts:
        return {"passed": True, "hosts": {}, "commit": resolved_commit, "workers": 0, "durationMs": 0, "detail": "no hosts selected"}
    if not launch.is_file():
        return {"passed": False, "hosts": {}, "commit": resolved_commit, "workers": 0, "durationMs": ms(t0), "detail": f"launcher missing: {launch}", "failedHost": hosts[0], "failedShape": "init"}
    import shutil as _shutil
    py = sys.executable if sys.version_info >= (3, 14) else ""
    if not py:
        py = resolve_managed_python(data_dir(), is_windows=(os.name == "nt"), fallback="")
        if py and (py == "py" or not Path(py).is_file() or os.path.realpath(py) == os.path.realpath(sys.executable)):
            py = ""
    if not py:
        try:
            from runtime import upgrade_helper as _uh
            py = _uh.discover_or_provision_python_314(auto_install=False) or ""
        except Exception:
            py = ""
    if not py:
        py = _shutil.which("python3.14") or sys.executable
    host_list = tuple(hosts)
    workers = _probe_worker_count(len(host_list), max_workers)
    deadline = (t0 + float(timeout)) if timeout is not None else None
    cb_lock, cancel_event, done_count = threading.Lock(), threading.Event(), [0]
    def _emit(msg: str) -> None:
        if callable(progress_cb):
            with cb_lock:
                progress_cb(msg)
    def _row(ok: bool, shape: str, detail: str, dur: int, shapes: dict[str, int], *, cancelled: bool = False) -> dict[str, object]:
        r: dict[str, object] = {"passed": ok, "failedShape": shape, "detail": detail or "ok", "durationMs": dur, "shapes": shapes}
        if cancelled:
            r["cancelled"] = True
        return r
    with tempfile.TemporaryDirectory(prefix="ce-hook-probe-", ignore_cleanup_errors=True) as td:
        tmp = Path(td)
        p_home, p_data, p_state, p_ws = tmp / "home", tmp / "data", tmp / "state", tmp / "ws"
        for d in (p_home, p_data, p_state, p_ws):
            d.mkdir(parents=True, exist_ok=True)
        p_cur = p_data / "current"
        p_cur.mkdir(parents=True, exist_ok=True)
        staged_launch = payload_root / "hooks" / "launch.py"
        if not staged_launch.is_file():
            staged_launch = launch
        (p_data / "payload" / resolved_commit).mkdir(parents=True, exist_ok=True)
        shutil.copy2(staged_launch, p_cur / "launch.py")
        probe_tool = p_cur / "tool.py"
        if current_tool is not None and current_tool.is_file():
            shutil.copy2(current_tool, probe_tool)
        elif (payload_root / "tool.py").is_file():
            shutil.copy2(payload_root / "tool.py", probe_tool)
        else:
            probe_tool.write_text("# probe\n", encoding="utf-8")
        hashes = {
            rel: sha256_bytes(path.read_bytes())
            for rel, path in (
                ("current/tool.py", probe_tool),
                ("current/launch.py", p_cur / "launch.py"),
                (f"payload/{resolved_commit}/tool.py", payload_root / "tool.py"),
                (f"payload/{resolved_commit}/hooks/launch.py", payload_root / "hooks" / "launch.py"),
                (f"payload/{resolved_commit}/install.py", payload_root / "install.py"),
            )
            if path.is_file() and not path.is_symlink()
        }
        (p_data / "user-receipt.json").write_text(
            json.dumps({"schemaVersion": 1, "commit": resolved_commit, "identityPolicy": "degrade", "hashes": hashes}),
            encoding="utf-8",
        )
        base_env = {
            "PATH": os.environ.get("PATH", ""),
            "CHAOS_ENGINE_USER_HOME": str(p_home),
            "CHAOS_ENGINE_USER_DIR": str(p_data),
            "CHAOS_ENGINE_STATE_DIR": str(p_state),
            "CHAOS_ENGINE_USER_PAYLOAD": str(payload_root),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPYCACHEPREFIX": str(tmp / "pyc"),
            **{k: v for k in ("SYSTEMROOT", "COMSPEC", "TEMP", "TMP", "PATHEXT") if (v := os.environ.get(k, ""))},
        }
        doctor_cmd = subprocess.list2cmdline([py, str(probe_tool), "doctor"]) if os.name == "nt" else " ".join(shlex.quote(p) for p in (py, str(probe_tool), "doctor"))
        cases = (
            ("a_echo_with_id", {"hook_event_name": "PreToolUse", "session_id": "ce-probe-sess", "tool_name": "Shell", "tool_input": {"command": "echo ce-probe"}, "cwd": str(p_ws)}, False),
            ("b_echo_no_id", {"hook_event_name": "PreToolUse", "tool_name": "Shell", "tool_input": {"command": "echo ce-probe"}, "cwd": str(p_ws)}, False),
            ("c_doctor_no_id", {"hook_event_name": "PreToolUse", "tool_name": "Shell", "tool_input": {"command": doctor_cmd}, "cwd": str(p_ws)}, False),
            ("d_delete_guard", {"hook_event_name": "PreToolUse", "tool_name": "Shell", "tool_input": {"command": "rm -rf /"}, "cwd": str(p_ws)}, True),
        )
        def _run_host(host: str) -> dict[str, object]:
            h0 = time.monotonic()
            if cancel_event.is_set():
                return _row(False, "cancelled", "cancelled", 0, {}, cancelled=True)
            _emit(f"probing hooks: {host}")
            ok, f_shape, f_detail, shape_ms = True, "", "", {}
            for shape, payload_obj, expect_deny in cases:
                if cancel_event.is_set():
                    return _row(False, "cancelled", "cancelled", ms(h0), shape_ms, cancelled=True)
                rem = (deadline - time.monotonic()) if deadline is not None else case_timeout
                if deadline is not None and rem <= 0:
                    ok, f_shape, f_detail = False, "timeout", f"probe timed out after {timeout}s"
                    cancel_event.set(); break
                c_state = p_state / host / shape
                c_state.mkdir(parents=True, exist_ok=True)
                s0 = time.monotonic()
                try:
                    done = subprocess.run(
                        [py, str(staged_launch), host, "PreToolUse", "--layer", "user"],
                        cwd=str(p_ws), env={**base_env, "CHAOS_ENGINE_STATE_DIR": str(c_state)},
                        input=json.dumps(payload_obj), text=True, capture_output=True, check=False,
                        timeout=min(float(case_timeout), max(0.05, rem)) if deadline is not None else float(case_timeout),
                    )
                except (subprocess.TimeoutExpired, OSError) as exc:
                    shape_ms[shape] = ms(s0)
                    ok, f_shape = False, shape
                    f_detail = f"probe timed out after {case_timeout}s" if isinstance(exc, subprocess.TimeoutExpired) else str(exc)[:200]
                    cancel_event.set(); break
                shape_ms[shape] = ms(s0)
                denied = _is_probe_deny(host, done.returncode, done.stdout, done.stderr)
                if expect_deny and not denied:
                    ok, f_shape, f_detail = False, shape, f"expected delete-guard deny, got rc={done.returncode} out={done.stdout.strip()[:120]}"
                    cancel_event.set(); break
                if (not expect_deny) and denied:
                    ok, f_shape, f_detail = False, shape, (done.stderr or done.stdout or f"rc={done.returncode}").strip()[:200]
                    cancel_event.set(); break
            hms = ms(h0)
            with cb_lock:
                done_count[0] += 1
                if callable(progress_cb):
                    progress_cb(f"probing hooks: {host} {'ok' if ok else f'fail:{f_shape}'} ({done_count[0]}/{len(host_list)}, {hms}ms)")
            return _row(ok, f_shape, f_detail, hms, shape_ms)
        raw: dict[str, dict[str, object]] = {}
        timed_out = False
        if workers == 1:
            for host in host_list:
                raw[host] = _run_host(host)
                if not raw[host].get("passed"):
                    break
        else:
            pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="ce-hook-probe")
            futs = {pool.submit(_run_host, host): host for host in host_list}
            try:
                done_s, not_done = wait(futs, timeout=None if deadline is None else max(0.0, deadline - time.monotonic()))
                if not_done:
                    timed_out = True
                    cancel_event.set()
                    for f in not_done:
                        f.cancel()
                        raw[futs[f]] = _row(False, "timeout", f"probe timed out after {timeout}s", 0, {})
                for f in done_s:
                    try:
                        raw[futs[f]] = f.result()
                    except Exception as exc:
                        raw[futs[f]] = _row(False, "error", str(exc)[:200], 0, {})
            finally:
                pool.shutdown(wait=not timed_out, cancel_futures=True)
    total_ms = ms(t0)
    results = {h: raw[h] for h in host_list if h in raw and not raw[h].get("cancelled")}
    fail = next(((h, row) for h, row in results.items() if not row.get("passed")), None)
    if fail is None and (timed_out or len(results) < len(host_list)):
        mh = next((h for h in host_list if h not in results), host_list[0])
        results[mh] = _row(False, "timeout", f"probe timed out after {timeout}s", 0, {})
        fail = (mh, results[mh])
    base = {"hosts": results, "commit": resolved_commit, "workers": workers, "durationMs": total_ms}
    if fail is not None:
        fh, frow = fail
        fsh, fd = str(frow.get("failedShape") or "error"), str(frow.get("detail") or "failed")
        return {"passed": False, **base, **({"timedOut": True} if timed_out else {}), "failedHost": fh, "failedShape": fsh, "detail": f"host={fh} shape={fsh}: {fd}"}
    return {"passed": True, **base, "probedAt": time.time(), "detail": f"user-layer 4-case hook probe ok ({len(host_list)} hosts, {workers}w, {total_ms}ms)"}
def _selected_hosts(hosts: list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    if not hosts:
        return HOSTS
    chosen = []
    for item in hosts:
        for part in str(item).split(","):
            raw = part.strip().casefold()
            name = _HOST_ALIASES.get(raw, raw)
            if name and name not in chosen:
                chosen.append(name)
    return tuple(chosen)
def _stop_user_hook_daemon(state_root: Path) -> None:
    """Stop verified user-scope hook_daemon workers and reap stale PID/metadata files (#720, #818)."""
    if not state_root.is_dir():
        return
    records: list[tuple[int | None, str, Path]] = []
    legacy_pid = state_root / "hook-daemon.pid"
    if legacy_pid.is_file():
        pid_val: int | None = None
        try:
            pid_val = int(legacy_pid.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            pass
        records.append((pid_val, "", legacy_pid))
    for ep in sorted(state_root.glob("hook-daemon*.json")):
        pid_val = None
        token = ""
        try:
            doc = json.loads(ep.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and isinstance(doc.get("pid"), int) and not isinstance(doc.get("pid"), bool):
                pid_val = doc["pid"]
                raw_tok = doc.get("startToken") or doc.get("start_token") or ""
                token = str(raw_tok).strip() if isinstance(raw_tok, str) else ""
        except (OSError, ValueError, json.JSONDecodeError):
            pass
        records.append((pid_val, token, ep))
    if not records:
        return
    try:
        from runtime import proc_utils
    except Exception:
        proc_utils = None
    for pid, start_token, pid_file in records:
        if pid is None or pid <= 1:
            with contextlib.suppress(OSError):
                pid_file.unlink()
            continue
        if proc_utils is not None:
            if not proc_utils.process_matches_daemon(pid, expected_start_token=start_token):
                with contextlib.suppress(OSError):
                    pid_file.unlink()
                continue
            proc_utils.terminate_process(pid, tree=True, timeout=1.5)
            if not proc_utils.pid_alive(pid):
                with contextlib.suppress(OSError):
                    pid_file.unlink()
        else:
            continue
def _selected_hook_hosts(
    *,
    selected_hosts: tuple[str, ...],
    explicit_hosts: list[str] | tuple[str, ...] | None,
    user_hooks: object = _UNSET,
    hooks: bool = True,
    env: dict[str, str] | None = None,
) -> tuple[str, ...]:
    if not hooks:
        return ()
    env_map = os.environ if env is None else env
    raw_spec = None
    if user_hooks is not _UNSET and user_hooks is not None:
        raw_spec = user_hooks
    elif env_map.get("CHAOS_ENGINE_USER_HOOKS", "").strip():
        raw_spec = env_map["CHAOS_ENGINE_USER_HOOKS"].strip()
    if raw_spec is not None:
        items = [raw_spec] if isinstance(raw_spec, str) else list(raw_spec)
        parsed = _selected_hosts(items)
        if not parsed or parsed == ("none",):
            return ()
        return tuple(h for h in parsed if h != "none")
    if explicit_hosts is not None and user_hooks is _UNSET:
        return selected_hosts
    return VERIFIED_HOOK_HOSTS
def finalize_user_layer_upgrade(
    *,
    home: Path,
    data_root: Path,
    commit: str,
    previous_commit: str = "",
) -> dict[str, list[str]]:
    """Run post-verify legacy cleanup and old payload pruning (keep previous commit for rollback)."""
    removed_legacy: list[str] = []
    for legacy_file in (
        _host_dir(home, "grok") / "hooks" / "chaos-engine.json",
        _host_dir(home, "copilot") / "hooks" / "chaos-engine.json",
        _host_dir(home, "opencode") / "plugins" / "chaos-engine-user.js",
    ):
        if legacy_file.is_file() and not legacy_file.is_symlink():
            legacy_file.unlink()
            removed_legacy.append(str(legacy_file))
    gemini_root = Path(os.environ.get("GEMINI_HOME") or (home / ".gemini"))
    for stale_skill_dir in (
        _host_dir(home, "claude") / "skills" / LEGACY_USER_SKILL_NAME,
        home / ".agents" / "skills" / LEGACY_USER_SKILL_NAME,
        home / ".cursor" / "skills" / LEGACY_USER_SKILL_NAME,
        _host_dir(home, "copilot") / "skills" / LEGACY_USER_SKILL_NAME,
        _host_dir(home, "grok") / "skills" / LEGACY_USER_SKILL_NAME,
        gemini_root / "skills" / LEGACY_USER_SKILL_NAME,
        _host_dir(home, "opencode") / "skills" / LEGACY_USER_SKILL_NAME,
        gemini_root / "config" / "skills" / LEGACY_USER_SKILL_NAME,
    ):
        if stale_skill_dir.is_dir() and not stale_skill_dir.is_symlink():
            shutil.rmtree(stale_skill_dir)
            removed_legacy.append(str(stale_skill_dir))
    pruned: list[str] = []
    payload_root = data_root / "payload"
    keep = {commit, previous_commit} - {""}
    if payload_root.is_dir():
        for child in payload_root.iterdir():
            if child.is_dir() and not child.is_symlink() and child.name not in keep:
                shutil.rmtree(child)
                pruned.append(child.name)
    return {"removed_legacy": removed_legacy, "pruned_payloads": pruned}
def _reap_stage_dirs(payload_root: Path) -> None:
    if not payload_root.is_dir():
        return
    for child in payload_root.iterdir():
        if child.is_dir() and not child.is_symlink() and child.name.startswith(".stage-"):
            shutil.rmtree(child, ignore_errors=True)
def _validate_commit_sha(commit: str) -> str:
    value = str(commit or "").strip()
    if re.fullmatch(r"[0-9a-f]{1,40}", value) is None:
        raise ValueError(f"invalid user-layer commit sha: {value!r}")
    return value
def _is_link_or_reparse(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400))
def _checked_payload_dir(data: Path, commit: str) -> Path:
    sha = _validate_commit_sha(commit)
    root = data / "payload"
    if _is_link_or_reparse(root):
        raise ValueError(f"refusing symlink payload root: {root}")
    target = root / sha
    if _is_link_or_reparse(target):
        raise ValueError(f"refusing symlink payload directory: {target}")
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"payload path escapes payload root: {target}")
    return target
def install_user_layer(
    *,
    home: Path,
    project: Path,
    source: Path,
    commit: str,
    hosts: list[str] | tuple[str, ...] | None = None,
    hooks: bool = True,
    user_hooks: list[str] | tuple[str, ...] | str | None | object = _UNSET,
    identity_policy: str | None = None,
    dry_run: bool = False,
    keep_edits: bool = True,
    defer_cleanup: bool = False,
    progress_cb=None,
) -> dict[str, object]:
    """Write the user-layer home files atomically. The project directory is not touched."""
    selected = _selected_hosts(hosts)
    data = data_dir()
    prior: dict[str, dict[str, object]] = {}
    previous_commit = ""
    receipt_path = data / "user-receipt.json"
    if receipt_path.is_file():
        try:
            previous_receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            previous_receipt = {}
        if isinstance(previous_receipt, dict):
            previous_commit = str(previous_receipt.get("commit") or "")
        for item in previous_receipt.get("files", []):
            if isinstance(item, dict) and item.get("path"):
                prior[str(item["path"])] = item
    prev_manifest = synthesize_legacy_manifest(None, scope="user", home=home, data_root=data)
    prev_entry_map = {
        str(item["path"]): item
        for item in (prev_manifest.get("entries") or () if isinstance(prev_manifest, dict) else ())
        if isinstance(item, dict) and item.get("path")
    }
    payload_root = data / "payload"
    payload = _checked_payload_dir(data, commit)
    check_payload_source_commit(source, commit)
    planned = ["user-receipt.json", "current/launch.py", "current/tool.py", "bin/chaosengine-harness"]
    if dry_run:
        return {"status": "dry-run", "scope": "user", "files": planned, "root": str(data)}
    gemini_base = Path(os.environ.get("GEMINI_HOME") or (home / ".gemini"))
    for _json_target in (
        _host_dir(home, "claude") / "settings.json",
        _host_dir(home, "codex") / "hooks.json",
        home / ".cursor" / "hooks.json",
        gemini_base / "settings.json",
        gemini_base / "config" / "hooks.json",
    ):
        if _json_target.is_symlink():
            raise ValueError(f"refusing to write through symlink {_json_target}")
    _reap_stage_dirs(payload_root)
    _stop_user_hook_daemon(state_dir())
    hook_hosts = _selected_hook_hosts(
        selected_hosts=selected,
        explicit_hosts=hosts,
        user_hooks=user_hooks,
        hooks=hooks,
    )
    hook_set = set(hook_hosts)
    stage_payload = payload_root / f".stage-{commit}-{os.getpid()}"
    if callable(progress_cb):
        progress_cb("staging user payload")
    _copy_payload(source, stage_payload)
    probe_result: dict[str, object] = {"passed": True, "skipped": True}
    staged_launch = stage_payload / "hooks" / "launch.py"
    staged_tool = stage_payload / "tool.py"
    if hook_hosts and (stage_payload / "hooks" / "guard.py").is_file():
        probe_result = probe_user_hooks(
            hook_hosts,
            payload_root=stage_payload,
            launch=staged_launch if staged_launch.is_file() else (data / "current" / "launch.py"),
            current_tool=staged_tool if staged_tool.is_file() else (data / "current" / "tool.py"),
            home=home,
            commit=commit,
            progress_cb=progress_cb,
        )
        if not probe_result.get("passed"):
            shutil.rmtree(stage_payload, ignore_errors=True)
            raise HookProbeError(f"hook probe failed: {probe_result.get('detail', 'unknown')}")
        if "probedAt" not in probe_result:
            probe_result["probedAt"] = time.time()
    try:
        if _is_link_or_reparse(payload_root):
            raise OSError(f"refusing symlink or junction payload root: {payload_root}")
        try:
            st_payload = os.lstat(payload)
        except FileNotFoundError:
            st_payload = None
        if st_payload is not None and (
            stat.S_ISLNK(st_payload.st_mode)
            or bool(getattr(st_payload, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400))
            or not stat.S_ISDIR(st_payload.st_mode)
        ):
            raise OSError(f"refusing symlink, junction, or non-directory user payload target: {payload}")
        if st_payload is None:
            stage_payload.parent.mkdir(parents=True, exist_ok=True)
            os.replace(stage_payload, payload)
        else:
            for dpath, dnames, fnames in os.walk(payload, followlinks=False):
                dp = Path(dpath)
                for name in (*dnames, *fnames):
                    if _is_link_or_reparse(dp / name):
                        raise OSError(f"refusing symlink or junction inside user payload target: {dp / name}")
            _copy_payload(stage_payload, payload)
            shutil.rmtree(stage_payload, ignore_errors=True)
    except BaseException:
        shutil.rmtree(stage_payload, ignore_errors=True)
        raise
    launch, current_tool = write_current_forwarders(data)
    shim = _write_shim(data)
    _heal_stale_local_cli_stub(shim)
    cursor_fail_closed = False
    try:
        from runtime import identity_audit as _id_audit
        cur_sum = _id_audit.summarize_host_health(state_dir(), "cursor")
        if (cur_sum["tiers"].get("T0", 0) + cur_sum["tiers"].get("T1", 0)) > 0:
            cursor_fail_closed = bool(probe_result.get("passed", True))
    except Exception:
        pass
    if receipt_path.is_file():
        try:
            prev_doc = json.loads(receipt_path.read_text(encoding="utf-8"))
            if "cursor" in (prev_doc.get("promotedHooks") or []):
                cursor_fail_closed = bool(probe_result.get("passed", True))
        except (OSError, ValueError):
            pass
    skill_bytes = unified_user_skill_markdown(current_tool, data).encode("utf-8")
    cmd_md_bytes = _command_markdown(current_tool, data).encode("utf-8")
    records: list[dict[str, object]] = []
    kept_edited: list[str] = []
    healed: list[str] = []
    handoffs: list[dict[str, object]] = []
    def _frag(path_obj: Path) -> str | None:
        row = prev_entry_map.get(str(path_obj))
        val = row.get("fragment") if isinstance(row, dict) else None
        return val if isinstance(val, str) else None
    if "claude" in selected:
        c_md = _host_dir(home, "claude") / "CLAUDE.md"
        _write_merge(c_md, _pointer(payload), records, prior, keep_edits=keep_edits, recorded_fragment=_frag(c_md), kept_edited_out=kept_edited, healed_out=healed, handoffs_out=handoffs)
        skill = _host_dir(home, "claude") / "skills" / CANONICAL_SKILL_NAME / "SKILL.md"
        _put(skill, skill_bytes, records, prior)
    if "claude" in hook_set:
        settings = _host_dir(home, "claude") / "settings.json"
        _safe_merge_json_hook(settings, "claude", lambda p: _merge_json_hooks(p, launch, "claude"), records, prior, handoffs)
    if "codex" in selected:
        codex = _host_dir(home, "codex")
        if (codex / "AGENTS.override.md").is_file():
            print("CE_USER_CODEX_OVERRIDE Codex reads only AGENTS.override.md", flush=True)
        cx_md = codex / "AGENTS.md"
        _write_merge(cx_md, _pointer(payload), records, prior, keep_edits=keep_edits, recorded_fragment=_frag(cx_md), kept_edited_out=kept_edited, healed_out=healed, handoffs_out=handoffs)
        skill = home / ".agents" / "skills" / CANONICAL_SKILL_NAME / "SKILL.md"
        _put(skill, skill_bytes, records, prior)
    if "codex" in hook_set:
        codex = _host_dir(home, "codex")
        hooks_path = codex / "hooks.json"
        _safe_merge_json_hook(hooks_path, "codex", lambda p: _merge_json_hooks(p, launch, "codex"), records, prior, handoffs)
    if "cursor" in selected:
        if "codex" not in selected:
            skill = home / ".agents" / "skills" / CANONICAL_SKILL_NAME / "SKILL.md"
            _put(skill, skill_bytes, records, prior)
        cursor_dir = home / ".cursor"
        _put(cursor_dir / "skills" / CANONICAL_SKILL_NAME / "SKILL.md", skill_bytes, records, prior)
        _put(cursor_dir / "commands" / f"{CANONICAL_SKILL_NAME}.md", cmd_md_bytes, records, prior)
    if "cursor" in hook_set:
        cursor_dir = home / ".cursor"
        cursor_hooks = cursor_dir / "hooks.json"
        _safe_merge_json_hook(cursor_hooks, "cursor", lambda p: _merge_cursor_hooks(p, launch, fail_closed=cursor_fail_closed), records, prior, handoffs)
    if "gemini" in selected:
        gemini = Path(os.environ.get("GEMINI_HOME") or (home / ".gemini"))
        g_md = gemini / "GEMINI.md"
        _write_merge(g_md, _pointer(payload), records, prior, keep_edits=keep_edits, recorded_fragment=_frag(g_md), kept_edited_out=kept_edited, healed_out=healed, handoffs_out=handoffs)
        _put(gemini / "skills" / CANONICAL_SKILL_NAME / "SKILL.md", skill_bytes, records, prior)
        _put(gemini / "commands" / f"{CANONICAL_SKILL_NAME}.toml", gemini_command_toml(current_tool, data).encode("utf-8"), records, prior)
    if "gemini" in hook_set:
        gemini = Path(os.environ.get("GEMINI_HOME") or (home / ".gemini"))
        settings = gemini / "settings.json"
        _safe_merge_json_hook(settings, "gemini", lambda p: _merge_json_hooks(p, launch, "gemini"), records, prior, handoffs)
    if "copilot" in selected:
        copilot = _host_dir(home, "copilot")
        cp_md = copilot / "copilot-instructions.md"
        _write_merge(cp_md, _pointer(payload), records, prior, keep_edits=keep_edits, recorded_fragment=_frag(cp_md), kept_edited_out=kept_edited, healed_out=healed, handoffs_out=handoffs)
        _put(copilot / "skills" / CANONICAL_SKILL_NAME / "SKILL.md", skill_bytes, records, prior)
    if "copilot" in hook_set:
        copilot = _host_dir(home, "copilot")
        hook = copilot / "hooks" / "chaos-engine-user.json"
        _put(hook, _copilot_document(launch), records, prior)
    if "opencode" in selected:
        opencode = _host_dir(home, "opencode")
        _put(opencode / "skills" / CANONICAL_SKILL_NAME / "SKILL.md", skill_bytes, records, prior)
        if os.name == "nt" or os.environ.get("CHAOS_ENGINE_OPENCODE_WINDOWS_MIRROR") == "1":
            _put(home / ".opencode" / "skills" / CANONICAL_SKILL_NAME / "SKILL.md", skill_bytes, records, prior)
        _put(opencode / "commands" / f"{CANONICAL_SKILL_NAME}.md", cmd_md_bytes, records, prior)
        agents = opencode / "AGENTS.md"
        if not (agents.is_file() or (_host_dir(home, "claude") / "CLAUDE.md").is_file()):
            _write_merge(agents, _pointer(payload), records, prior, keep_edits=keep_edits, recorded_fragment=_frag(agents), kept_edited_out=kept_edited, healed_out=healed, handoffs_out=handoffs)
    if "opencode" in hook_set:
        opencode = _host_dir(home, "opencode")
        plugin = opencode / "plugins" / "chaos-engine-user" / "index.js"
        _put(plugin, _opencode_plugin(launch, data_root=data), records, prior)
    if "grok" in selected:
        grok = _host_dir(home, "grok")
        _put(grok / "skills" / CANONICAL_SKILL_NAME / "SKILL.md", skill_bytes, records, prior)
        gr_md = grok / "rules" / "chaos-engine-user.md"
        _write_merge(gr_md, _pointer(payload), records, prior, keep_edits=keep_edits, recorded_fragment=_frag(gr_md), kept_edited_out=kept_edited, healed_out=healed, handoffs_out=handoffs)
    if "grok" in hook_set:
        grok = _host_dir(home, "grok")
        hook = grok / "hooks" / "chaos-engine-user.json"
        _put(hook, _hook_document(launch, "grok").encode(), records, prior)
    if "antigravity" in selected:
        agy_root = Path(os.environ.get("GEMINI_HOME") or (home / ".gemini")) / "config"
        skill = agy_root / "skills" / CANONICAL_SKILL_NAME / "SKILL.md"
        _put(skill, skill_bytes, records, prior)
    if "antigravity" in hook_set:
        agy_root = Path(os.environ.get("GEMINI_HOME") or (home / ".gemini")) / "config"
        agy_hooks = agy_root / "hooks.json"
        _safe_merge_json_hook(agy_hooks, "antigravity", lambda p: _merge_antigravity_hooks(p, launch), records, prior, handoffs)
    removed_hooks = _strip_ce_user_hooks(home, records, prior, hook_set, prev_entry_map=prev_entry_map, keep_edits=keep_edits)
    prune_unselected_user_files(records, prev_entry_map, keep_edits=keep_edits, kept_edited=kept_edited)
    resolved_pol = (identity_policy or os.environ.get("CHAOS_ENGINE_IDENTITY_POLICY") or "degrade").strip().lower()
    if resolved_pol not in {"strict", "degrade"}:
        resolved_pol = "degrade"
    receipt = {
        "scope": "user",
        "commit": commit,
        "source": str(Path(source).resolve()),
        "files": records,
        "hashes": _compute_exempt_hashes(data, commit, payload),
        "hookHosts": list(hook_hosts),
        "removedHooks": removed_hooks,
        "promotedHooks": ["cursor"] if cursor_fail_closed else [],
        "handoffs": handoffs,
        "identityPolicy": resolved_pol,
        "hooksProbe": probe_result,
        "shim": str(shim),
        "launch": str(launch),
        "tool": str(current_tool),
    }
    if receipt_path.is_file() and not receipt_path.is_symlink():
        atomic_write_bytes(data / "user-receipt.prev.json", receipt_path.read_bytes())
    new_receipt_text = json.dumps(receipt, indent=2, sort_keys=True) + "\n"
    if not receipt_path.is_file() or receipt_path.read_text(encoding="utf-8") != new_receipt_text:
        atomic_write_text(receipt_path, new_receipt_text)
    ver_file = payload / "VERSION"
    raw_ver = ver_file.read_text(encoding="utf-8").strip() if (ver_file.is_file() and not ver_file.is_symlink()) else ""
    try:
        from runtime.version_resolver import resolve_version
        version_str = resolve_version(Path(source), embedded_fallback=raw_ver).version or raw_ver
    except (ImportError, OSError, ValueError) as exc:
        print(f"warning: user-layer version resolution fell back to VERSION ({type(exc).__name__})", file=sys.stderr)
        version_str = raw_ver
    record_user_manifest_and_report(data_root=data, project=Path(project), state_root=state_dir(), commit=commit, previous_commit=previous_commit, version_str=version_str, records=records, kept_edited=kept_edited, healed=healed)
    release_meta = {"schema": 1, "version": version_str, "commit": commit, "installedAt": round(time.time(), 3)}
    atomic_write_text(data / "RELEASE_META.json", json.dumps(release_meta, indent=2, sort_keys=True) + "\n")
    if payload.is_dir() and not _is_link_or_reparse(payload):
        atomic_write_text(payload / "RELEASE_META.json", json.dumps(release_meta, indent=2, sort_keys=True) + "\n")
    if not defer_cleanup:
        finalize_user_layer_upgrade(home=home, data_root=data, commit=commit, previous_commit=previous_commit)
    return {
        "status": "installed",
        "scope": "user",
        "root": str(data),
        "dataRoot": str(data),
        "payload": str(payload),
        "commit": commit,
        "previousCommit": previous_commit,
        "deferred_finalize": bool(defer_cleanup),
        "files": [item["path"] for item in records],
        "keptEdited": kept_edited,
        "healed": healed,
        "handoffs": handoffs,
    }
def uninstall_user_layer(home: Path | None = None, *, data_root: Path | None = None, state_root: Path | None = None) -> dict[str, object]:
    """Restore every recorded home file without clobbering later user edits on merged files."""
    target_home = Path(home) if home is not None else user_home()
    _alt = home is not None and target_home.resolve() != user_home().resolve()
    _base = target_home / ("AppData/Local/chaos-engine" if os.name == "nt" else ("Library/Application Support/chaos-engine" if sys.platform == "darwin" else ".local/share/chaos-engine"))
    _st_def = (_base / "state") if os.name == "nt" or sys.platform == "darwin" else (target_home / ".local/state/chaos-engine")
    eff_state = Path(state_root) if state_root is not None else (_st_def if _alt and not os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip() else state_dir())
    data = Path(data_root) if data_root is not None else (_base if _alt and not os.environ.get("CHAOS_ENGINE_USER_DIR", "").strip() else data_dir())
    _stop_user_hook_daemon(eff_state)
    receipt_path = data / "user-receipt.json"
    if not receipt_path.is_file():
        return {"status": "absent", "scope": "user"}
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    restore_user_files_on_uninstall(list(receipt.get("files", [])), start_marker=START, end_marker=END, user_skill=USER_SKILL, is_ce_command=_is_ce_user_command)
    commit = str(receipt.get("commit") or "").strip()
    if commit:
        payload = _checked_payload_dir(data, commit)
        if payload.is_dir():
            shutil.rmtree(payload)
    receipt_path.unlink()
    meta_p = data / "RELEASE_META.json"
    if meta_p.is_file() and not _is_link_or_reparse(meta_p): meta_p.unlink()
    for alias_name in ("chaos-engine", "chaos-engine.cmd"):
        alias_p = data / "bin" / alias_name
        if alias_p.is_file() and not _is_link_or_reparse(alias_p) and _is_owned_alias_shim(alias_p): alias_p.unlink()
    manifest_p = user_manifest_path(data)
    if manifest_p.is_file():
        manifest_p.unlink()
    remove_user_bin_path(target_home, data_root=data)
    try:
        from runtime import identity_audit as _id_audit
        _id_audit.append_health_event(
            state_root=eff_state,
            host="all",
            event="UserUninstall",
            tier="none",
            source="cli.uninstall",
            policy="uninstalled",
            decision="allow",
            code="CE_USER_UNINSTALLED",
        )
    except Exception:
        pass
    return {"status": "uninstalled", "scope": "user", "notice": "User-scope ChaosEngine hooks and payload removed (audited)."}
def project_skill_wins(project: Path) -> Path:
    """The project skill name is ``chaos-engine``. The user skill never uses that name."""
    candidates = (
        project / ".claude" / "skills" / PROJECT_SKILL / "SKILL.md",
        project / ".agents" / "skills" / PROJECT_SKILL / "SKILL.md",
        project / ".chaos-engine" / "skills" / PROJECT_SKILL / "SKILL.md",
    )
    for path in candidates:
        if path.is_file():
            return path
    return candidates[-1]
def active_user_payload(data: Path | None = None) -> Path | None:
    """Return the active user payload root from ``user-receipt.json``, if present."""
    root = data or data_dir()
    receipt_path = root / "user-receipt.json"
    if not receipt_path.is_file():
        return None
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    commit = str((receipt if isinstance(receipt, dict) else {}).get("commit") or "").strip()
    if not commit:
        return None
    try:
        payload = _checked_payload_dir(root, commit)
    except ValueError:
        return None
    return payload if payload.is_dir() else None
def list_user_skills(project: Path | None = None, *, data: Path | None = None) -> dict[str, Path]:
    """Return all discoverable portable skills (project overlay wins per skill)."""
    skills: dict[str, Path] = {}
    payload = active_user_payload(data)
    if payload is not None and (payload / "skills").is_dir():
        for skill_md in sorted((payload / "skills").glob("*/SKILL.md")):
            skills[skill_md.parent.name] = skill_md
    if project is not None:
        proj_skills = Path(project) / ".chaos-engine" / "skills"
        if proj_skills.is_dir():
            for skill_md in sorted(proj_skills.glob("*/SKILL.md")):
                skills[skill_md.parent.name] = skill_md
    return skills
def resolve_user_skill(name: str, *, project: Path | None = None, data: Path | None = None) -> Path | None:
    """Resolve one skill directory, preferring project overlay over user payload."""
    return list_user_skills(project, data=data).get(name)
def _user_receipt_origin_drift(project: Path, receipt_path: Path, payload: Path | None) -> dict[str, object] | None:
    """Zero-network user-receipt commit vs origin/main check scoped to harness checkouts."""
    import importlib.util
    candidates = [
        *([] if payload is None else [payload / "hooks" / "reflection.py"]),
        Path(__file__).resolve().parents[1] / "hooks" / "reflection.py",
    ]
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            mod = _ce_load_module("_ce_user_layer_reflection", candidate)
            fn = getattr(mod, "user_origin_drift_info", None)
            if callable(fn):
                return fn(project, receipt_path=receipt_path)
        except (OSError, ImportError, AttributeError, RuntimeError, ValueError, TypeError):
            continue
    return None
def doctor_user_scope(project: Path | None = None, *, probe_hooks: bool = True, fast: bool = False) -> dict[str, object]:
    """Verify user-only install integrity, skills inventory, hosts, and runtime probe (#655)."""
    import subprocess
    import sys
    data = data_dir()
    receipt_path = data / "user-receipt.json"
    receipt_doc = read_json_object(receipt_path)
    launch = data / "current" / "launch.py"
    shim = data / "bin" / ("chaosengine-harness.cmd" if os.name == "nt" else "chaosengine-harness")
    payload = active_user_payload(data)
    skills = list_user_skills(project, data=data)
    components: dict[str, dict[str, object]] = {}
    missing = [str(p) for p in (receipt_path, launch, shim) if not p.is_file() or _is_link_or_junction(p)]
    for parent_dir in (data / "current", data / "bin"):
        if parent_dir.exists() and _is_link_or_junction(parent_dir):
            missing.append(str(parent_dir))
    required_payload_files = REQUIRED_PAYLOAD_FILES[1:]
    if payload is None:
        missing.append(str(data / "payload"))
    else:
        for rel_dir in ("hooks", "scripts", "scripts/ci"):
            dir_path = payload / rel_dir
            if dir_path.exists() and _is_link_or_junction(dir_path):
                missing.append(str(dir_path))
        for rel_req in required_payload_files:
            req_path = payload / rel_req
            if not req_path.is_file() or _is_link_or_junction(req_path):
                missing.append(str(req_path))
    receipt_mismatch = receipt_source_commit_mismatch(receipt_doc)
    core_fix = "Rerun `chaosengine-harness upgrade --scope user --source <checkout-at-commit> --commit <commit> --yes`." if receipt_mismatch else "Rerun the ChaosEngine user-scope installer (`--scope user`)."
    core_parts = [*((f"missing user payload artifact(s): {', '.join(missing)}",) if missing else ()), *((receipt_mismatch,) if receipt_mismatch else ())]
    core_err = "; ".join(core_parts)
    components["core"] = {"status": "recovery-required", "detail": core_err, "fixNext": core_fix} if core_err else {"status": "healthy", "detail": f"payload={payload.name}"}
    stale_stub = _stale_local_cli_stub(shim)
    if stale_stub is not None:
        components["cli-shim"] = {
            "status": "sync-advisory",
            "taskImpact": "advisory",
            "code": "CE_STALE_CLI_STUB",
            "detail": f"stale chaosengine-harness stub detected at {stale_stub}",
            "fixNext": "Run `chaosengine-harness heal` or reinstall cleanly with `--scope user`.",
        }
    if not bin_dir_on_path(data / "bin"):
        _is_fish = Path(os.environ.get("SHELL", "").strip()).name.casefold() == "fish"
        if os.name == "nt":
            _hint = f'Add "{data / "bin"}" to user PATH'
        else:
            try:
                _hint = f"Add `{format_path_export_line(data / 'bin', user_home(), fish=_is_fish)}` to your shell profile"
            except ValueError:
                _hint = f'Add "{data / "bin"}" to PATH'
        components["cli-path"] = {
            "status": "advisory",
            "taskImpact": "optional",
            "code": "CE_CLI_NOT_ON_PATH",
            "detail": f"{data / 'bin'} is not on PATH",
            "fixNext": f"{_hint} or rerun the installer without `--no-modify-path`, then open a new shell.",
        }
    skill_md = (payload / "skills" / "chaos-engine" / "SKILL.md") if payload is not None else None
    skill_dirs_ok = payload is None or not any(
        d.exists() and _is_link_or_junction(d)
        for d in (payload / "skills", payload / "skills" / "chaos-engine")
    )
    skill_ok = bool(skills) and (
        payload is None
        or (len(skills) >= 2 and skill_dirs_ok and skill_md is not None and skill_md.is_file() and not _is_link_or_junction(skill_md))
    )
    components["skills"] = {
        "status": "healthy" if skill_ok else "recovery-required",
        "count": len(skills),
        "detail": f"{len(skills)} portable skills resolved from user payload",
    }
    receipt_files = list(receipt_doc.get("files") or []) if isinstance(receipt_doc, dict) else []
    missing_host_files = [
        str(item["path"])
        for item in receipt_files
        if isinstance(item, dict) and item.get("path") and not Path(str(item["path"])).is_file()
    ]
    components["hosts"] = {
        "status": "recovery-required" if missing_host_files else "healthy",
        "registeredFiles": len(receipt_files),
        "detail": (
            "missing registered user host file(s): " + ", ".join(missing_host_files[:5])
            if missing_host_files
            else f"{len(receipt_files)} user host file(s) present"
        ),
    }
    hooked_hosts = tuple(receipt_doc.get("hookHosts") or ("claude",)) if isinstance(receipt_doc, dict) else ("claude",)
    hook_status, hook_detail, hook_meta, fast_ts = "healthy", "probe skipped", {}, 0.0
    if fast:
        f0 = time.monotonic()
        p_hosts = tuple(h for h in hooked_hosts if h in HOSTS) or ("claude",)
        ok_f, f_det, f_ts = (False, f"launcher missing: {launch}", 0.0) if not launch.is_file() else _verify_fast_hooks_probe(receipt_doc, payload=payload, data=data, probe_hosts=p_hosts)
        hook_meta = {"mode": "fast", "durationMs": int((time.monotonic() - f0) * 1000), **({"probedAt": f_ts} if ok_f else {})}
        hook_status, hook_detail, fast_ts = ("healthy", f_det, f_ts) if ok_f else ("recovery-required", f"fast hook probe verification failed: {f_det}; rerun without --fast", 0.0)
    elif probe_hooks and launch.is_file():
        def _doc_progress(msg: str) -> None:
            with contextlib.suppress(OSError, ValueError):
                sys.stderr.write(f"[doctor] {msg}\n"); sys.stderr.flush()
        if payload is not None and (payload / "hooks" / "guard.py").is_file():
            p_hosts = tuple(h for h in hooked_hosts if h in HOSTS) or ("claude",)
            p_out = probe_user_hooks(p_hosts, payload_root=payload, launch=launch, current_tool=data / "current" / "tool.py", home=user_home(), commit=str(receipt_doc.get("commit") or payload.name) if isinstance(receipt_doc, dict) else payload.name, progress_cb=_doc_progress)
            hook_meta = {"mode": "parallel", "durationMs": int(p_out.get("durationMs") or 0), "workers": int(p_out.get("workers") or 1), "hosts": p_out.get("hosts") or {}}
            hook_status = "healthy" if p_out.get("passed") else "recovery-required"
            hook_detail = str(p_out.get("detail") or ("user-layer hook probe ok" if p_out.get("passed") else "hook probe failed"))
        else:
            import tempfile
            with tempfile.TemporaryDirectory(prefix="ce-doc-probe-") as probe_state:
                env = {**os.environ, **({"CHAOS_ENGINE_USER_PAYLOAD": str(payload)} if payload is not None else {}), "CHAOS_ENGINE_STATE_DIR": probe_state, "PYTHONDONTWRITEBYTECODE": "1"}
                cwd = Path(project) if project is not None and Path(project).is_dir() else data
                probe = json.dumps({"hook_event_name": "PreToolUse", "session_id": "ce-probe-sess", "tool_name": "Read", "tool_input": {"file_path": "README.md"}})
                done = subprocess.run([sys.executable, str(launch), "claude", "PreToolUse", "--layer", "user"], cwd=str(cwd), env=env, input=probe, text=True, capture_output=True, check=False, timeout=30)
            hook_status = "healthy" if done.returncode == 0 else "recovery-required"
            hook_detail = "user-layer hook probe ok" if done.returncode == 0 else (done.stderr or done.stdout or f"rc={done.returncode}").strip()
    components["hooks"] = {"status": hook_status, "detail": hook_detail, **hook_meta}
    try:
        from runtime import identity_audit as _id_audit
        probe_doc = receipt_doc.get("hooksProbe") if isinstance(receipt_doc, dict) else None
        probe_passed = bool(probe_doc.get("passed")) if isinstance(probe_doc, dict) else False
        baseline_ts = float(probe_doc.get("probedAt") or 0.0) if (probe_passed and isinstance(probe_doc, dict)) else 0.0
        if fast or (probe_hooks and launch.is_file()):
            probe_passed = hook_status == "healthy"
            baseline_ts = fast_ts if (fast and probe_passed) else (baseline_ts if probe_passed else 0.0)
        components.update(
            _id_audit.build_identity_components(
                state_root=state_dir(),
                data_root=data,
                hooked_hosts=hooked_hosts,
                hook_status=hook_status,
                probe_passed=probe_passed,
                baseline_ts=baseline_ts,
                cursor_fail_closed=_cursor_has_fail_closed(user_home() / ".cursor" / "hooks.json"),
                env=os.environ,
            )
        )
    except Exception:
        pass
    for item in (receipt_doc.get("handoffs") or []) if isinstance(receipt_doc, dict) else ():
        if not isinstance(item, dict) or not item.get("path"):
            continue
        comp_name = str(item.get("component") or f"handoff:{Path(str(item['path'])).name}")
        components[comp_name] = {
            "status": "recovery-required",
            "taskImpact": "required",
            "path": str(item["path"]),
            "detail": str(item.get("reason") or "manual merge required"),
            "fixNext": f"Merge ChaosEngine block into `{item['path']}` or run `chaosengine-harness heal`.",
        }
    if project is not None:
        link_path = Path(project) / ".chaos-engine-state" / "user-link.json"
        if link_path.is_symlink():
            components["user-link"] = {"status": "recovery-required", "detail": "symlink workspace pointer refused"}
        elif link_path.is_file():
            components["user-link"] = {"status": "healthy", "detail": str(link_path)}
        has_project = (Path(project) / ".chaos-engine").is_dir()
        proj_commit = ""
        if has_project and (Path(project) / ".chaos-engine" / "manifest.json").is_file():
            try:
                pdoc = json.loads((Path(project) / ".chaos-engine" / "manifest.json").read_text(encoding="utf-8"))
                src = pdoc.get("source") if isinstance(pdoc, dict) else None
                if isinstance(src, dict):
                    proj_commit = str(src.get("commit") or "")
            except (OSError, ValueError):
                pass
        user_commit = str(receipt_doc.get("commit") or (payload.name if payload is not None else ""))
        if has_project and proj_commit and user_commit and proj_commit != user_commit:
            components["dual-layer"] = {
                "status": "warn",
                "taskImpact": "advisory",
                "detail": f"commit skew: project {proj_commit[:12]} vs user {user_commit[:12]}; project wins",
                "fixNext": "Rerun installer at project or user scope so both layers match.",
            }
        else:
            components["dual-layer"] = {
                "status": "healthy",
                "taskImpact": "advisory",
                "detail": "project wins; user active" if has_project else "user-only",
            }
        if not has_project:
            from runtime.setup_optimizer import find_orphaned_project_hooks as _foph
            orphans = _foph(Path(project))
            if orphans:
                components["orphan-project-hooks"] = {
                    "status": "recovery-required",
                    "detail": "stranded project hook(s): " + ", ".join(orphans),
                    "fixNext": "Run `tool.py self-heal` or rerun user-scope installer (`--scope user --migrate-to-user`).",
                }
        if (Path(project) / "harness" / "tool.py").is_file() and receipt_path.is_file():
            drift_info = _user_receipt_origin_drift(Path(project), receipt_path, payload)
            if drift_info:
                components["origin-drift"] = {
                    "status": "advisory",
                    "taskImpact": "optional",
                    "commit": drift_info["commit"],
                    "origin": drift_info["origin"],
                    **({"behind": drift_info["behind"]} if drift_info.get("behind") is not None else {}),
                    "detail": str(drift_info["detail"]),
                    "fixNext": "Rerun the ChaosEngine user-scope installer (`--scope user`).",
                }
    with contextlib.suppress(Exception):
        from runtime.state_prune import doctor_state_size_warning as _state_warn
        if _warn := _state_warn(project):
            components["state-size"] = {"status": "warn", "taskImpact": "advisory", "detail": _warn, "fixNext": "Run `tool.py state prune`."}
    bad = [
        k
        for k, v in components.items()
        if v.get("status") not in {"healthy", "advisory", "compatible-legacy"}
        and not (v.get("status") == "warn" and v.get("taskImpact") == "advisory")
    ]
    return {
        "status": "recovery-required" if bad else "healthy",
        "scope": "user",
        "commit": payload.name if payload is not None else "",
        "root": str(data),
        "payload": str(payload) if payload is not None else "",
        "skillsCount": len(skills),
        "components": components,
    }
def is_non_actionable_doctor_component(name: str, row: Mapping[str, object]) -> bool:
    """Return True when a doctor component row requires no attention (#943)."""
    status = str(row.get("status") or "").strip().lower()
    impact = str(row.get("taskImpact") or "").strip().lower()
    detail = str(row.get("detail") or "").strip().lower()
    fix_next = str(row.get("fixNext") or "").strip().lower()
    return (
        status in {"healthy", "compatible-legacy"}
        or (status == "absent" and impact == "optional")
        or (str(name) == "cli-path" and status == "advisory" and impact == "optional")
        or (
            status == "sync-advisory"
            and (
                "not current for this worktree" in detail
                or "not current for this worktree" in fix_next
            )
        )
        or (status == "warn" and impact == "advisory" and str(name) != "dual-layer")
    )
def _unresolved_user_items(doctor_doc: dict[str, object]) -> list[tuple[str, str, str, str]]:
    items: list[tuple[str, str, str, str]] = []
    comps = doctor_doc.get("components")
    if not isinstance(comps, dict):
        return items
    for name in sorted(str(item) for item in comps):
        info = comps[name]
        if not isinstance(info, dict):
            continue
        if is_non_actionable_doctor_component(name, info):
            continue
        status = str(info.get("status") or "unknown")
        detail = str(info.get("detail") or f"{name} reported status={status}")
        fix_next = str(info.get("fixNext") or "Run `chaosengine-harness heal`.")
        items.append((name, status, detail, fix_next))
    return items
def consolidated_user_heal_prompt(doctor_doc: dict[str, object], handoff_path: Path | None = None) -> str:
    """Return one copyable agentic healing prompt for any unresolved user-scope issues (#940)."""
    unresolved = _unresolved_user_items(doctor_doc)
    if not unresolved:
        return ""
    lines = ["Heal ChaosEngine installation issues found by doctor:"]
    for name, status, detail, fix_next in unresolved:
        summary = f"- {name} ({status})"
        if detail:
            summary += f": {detail}"
        if fix_next:
            summary += f" -> {fix_next}"
        lines.append(summary)
    if handoff_path is not None:
        lines.append(f"Full context: `{handoff_path}`.")
    lines.append("Fix only these listed items (preserve user edits in merged configs), then verify with `chaosengine-harness doctor --scope user --json`.")
    return " ".join(lines)
def write_user_heal_handoff(
    project: Path | None,
    doctor_doc: dict[str, object],
    *,
    state_root: Path | None = None,
) -> Path | None:
    """Write <state_root>/heal-handoff.md when user Doctor still has unresolved items, or remove stale copy (#940)."""
    root = state_dir() if state_root is None else Path(state_root)
    path = root / "heal-handoff.md"
    unresolved = _unresolved_user_items(doctor_doc)
    if not unresolved:
        with contextlib.suppress(OSError):
            if path.is_file() and not path.is_symlink():
                path.unlink()
        return None
    prompt = consolidated_user_heal_prompt(doctor_doc, path)
    body = [
        "# ChaosEngine Heal Handoff",
        "",
        f"Scope: `{doctor_doc.get('scope', 'user')}`",
        f"Project: `{project}`" if project is not None else "Project: `(none)`",
        "",
        "## Unresolved Items",
        "",
    ]
    for name, status, detail, fix_next in unresolved:
        body.append(f"- **{name}** (`{status}`): {detail or 'needs manual review'}")
        if fix_next:
            body.append(f"  - Next: {fix_next}")
    body.extend(
        [
            "",
            "## One-Command Consolidated Agentic Prompt",
            "",
            "```text",
            prompt,
            "```",
            "",
            "Or run `chaosengine-harness heal`.",
            "",
        ]
    )
    atomic_write_text(path, "\n".join(body))
    return path
def heal_user_scope(project: Path | None = None, *, re_probe: bool = True) -> dict[str, object]:
    """Deterministically repair safe user-scope forwarders, shims, skills, orphan hooks, and circuit breakers (#940)."""
    data = data_dir()
    st_root = state_dir()
    receipt_path = data / "user-receipt.json"
    payload = active_user_payload(data)
    healed: list[str] = []
    skipped_handoffs: list[str] = []
    orphan_healed: list[str] = []
    cleared_breakers: list[str] = []
    receipt_doc: dict[str, object] = {}
    if receipt_path.is_file() and not receipt_path.is_symlink():
        try:
            loaded = json.loads(receipt_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                receipt_doc = loaded
        except (OSError, ValueError):
            receipt_doc = {}
    handoff_paths = {
        str(item.get("path"))
        for item in (receipt_doc.get("handoffs") or [])
        if isinstance(item, dict) and item.get("path")
    }
    skipped_handoffs.extend(sorted(handoff_paths))
    if src_mismatch := receipt_source_commit_mismatch(receipt_doc):
        return {"status": "recovery-required", "scope": "user", "detail": src_mismatch, "healed": [], "orphanHooksRemoved": [], "clearedBreakers": [], "skippedHandoffs": skipped_handoffs}
    if payload is not None and receipt_doc:
        launch_path = data / "current" / "launch.py"
        tool_path = data / "current" / "tool.py"
        before_launch = launch_path.read_bytes() if launch_path.is_file() else b""
        before_tool = tool_path.read_bytes() if tool_path.is_file() else b""
        launch, current_tool = write_current_forwarders(data)
        if launch.read_bytes() != before_launch:
            healed.append(str(launch))
        if current_tool.read_bytes() != before_tool:
            healed.append(str(current_tool))
        shim_path = data / "bin" / ("chaosengine-harness.cmd" if os.name == "nt" else "chaosengine-harness")
        before_shim = shim_path.read_bytes() if shim_path.is_file() else b""
        written_shim = _write_shim(data)
        if written_shim.read_bytes() != before_shim:
            healed.append(str(written_shim))
        if (repaired_stub := _heal_stale_local_cli_stub(written_shim)) is not None:
            healed.append(str(repaired_stub))
        skill_bytes = unified_user_skill_markdown(current_tool, data).encode("utf-8")
        cmd_bytes = _command_markdown(current_tool, data).encode("utf-8")
        toml_bytes = gemini_command_toml(current_tool, data).encode("utf-8")
        for rec in receipt_doc.get("files") or ():
            if not isinstance(rec, dict) or not rec.get("path"):
                continue
            target = Path(str(rec["path"]))
            if str(target) in handoff_paths or target.is_symlink():
                continue
            expected: bytes | None = None
            if target.name == "SKILL.md" and target.parent.name == CANONICAL_SKILL_NAME:
                expected = skill_bytes
            elif target.name == f"{CANONICAL_SKILL_NAME}.md" and target.parent.name == "commands":
                expected = cmd_bytes
            elif target.name == f"{CANONICAL_SKILL_NAME}.toml" and target.parent.name == "commands":
                expected = toml_bytes
            if expected is not None:
                current_bytes = target.read_bytes() if target.is_file() else None
                if current_bytes != expected:
                    atomic_write_bytes(target, expected)
                    healed.append(str(target))
    if project is not None:
        from runtime.setup_optimizer import heal_orphaned_project_hooks as _hoph
        orphan_healed.extend(_hoph(Path(project), home=user_home()))
        healed.extend(orphan_healed)
    probe_ok = bool((receipt_doc.get("hooksProbe") or {}).get("passed")) if isinstance(receipt_doc.get("hooksProbe"), dict) else False
    if re_probe and payload is not None and (payload / "hooks" / "guard.py").is_file():
        hooked = tuple(receipt_doc.get("hookHosts") or ()) or VERIFIED_HOOK_HOSTS
        probe_out = probe_user_hooks(
            hooked,
            payload_root=payload,
            launch=data / "current" / "launch.py",
            current_tool=data / "current" / "tool.py",
            home=user_home(),
            commit=str(receipt_doc.get("commit") or payload.name),
        )
        probe_ok = bool(probe_out.get("passed"))
        if probe_ok and "probedAt" not in probe_out:
            probe_out["probedAt"] = time.time()
        if receipt_doc and receipt_path.is_file():
            receipt_doc["hooksProbe"] = probe_out
            atomic_write_text(receipt_path, json.dumps(receipt_doc, indent=2, sort_keys=True) + "\n")
    if probe_ok:
        try:
            from runtime import identity_audit as _id_audit
            cleared_breakers.extend(_id_audit.clear_expired_circuit_breakers(st_root))
            healed.extend(f"circuit-breaker:{h}" for h in cleared_breakers)
        except Exception:
            pass
    return {
        "status": "healed" if healed else "clean",
        "scope": "user",
        "healed": healed,
        "orphanHooksRemoved": orphan_healed,
        "clearedBreakers": cleared_breakers,
        "skippedHandoffs": skipped_handoffs,
    }
