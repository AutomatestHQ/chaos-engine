"""Pure-stdlib Gemini and Cursor pre-tool event filters for guard."""
from __future__ import annotations
import json
import re
from pathlib import Path
_G: dict = {}
def gemini_native(event: dict) -> str:
    native = event.get("native_hook_event_name")
    if isinstance(native, str) and native.strip():
        return native.strip()
    return str(event.get("hook_event_name") or event.get("hookEventName") or "")
def gemini_message_texts(event: dict) -> tuple[str, ...]:
    request = event.get("llm_request")
    messages = request.get("messages") if isinstance(request, dict) else None
    if not isinstance(messages, list):
        return ()
    found: list[str] = []
    for message in messages:
        text = message if isinstance(message, str) else (message.get("content") if isinstance(message, dict) else "")
        if isinstance(text, str) and text.strip():
            found.append(text.strip())
    return tuple(found)
def gemini_command_candidates(event: dict) -> tuple[str, ...]:
    found: list[str] = []
    tool_input = event.get("tool_input")
    if isinstance(tool_input, dict):
        command = tool_input.get("command") or tool_input.get("cmd")
        if isinstance(command, str) and command.strip():
            found.append(command.strip())
    found.extend(gemini_message_texts(event))
    return tuple(found)
def gemini_command_blocked(command: str, cwd: Path) -> bool:
    if not command or command == _G["_UNINSPECTED_PROCESS"]:
        return False
    commands = (command,)
    return bool(
        _G["delete_guard_reason"](commands, cwd)
        or _G["linked_worktree_stash_reason"](commands, cwd)
        or _G["pre_rebase_guard_reason"](commands, cwd)
        or _G["_command_is_destructive"](command)
    )
def gemini_blocked_command(event: dict) -> str:
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    return next((cmd for cmd in gemini_command_candidates(event) if gemini_command_blocked(cmd, cwd)), "")
def gemini_offered_tools(event: dict) -> list[str]:
    request = event.get("llm_request")
    config = (request.get("toolConfig") or request.get("tool_config")) if isinstance(request, dict) else None
    raw = (config.get("allowedFunctionNames") or config.get("allowed_function_names")) if isinstance(config, dict) else None
    if not isinstance(raw, list):
        return []
    return list(dict.fromkeys(item for item in raw if isinstance(item, str) and item))
def gemini_shell_tool(name: str) -> bool:
    try:
        return _G["_kernel"]._tool_name(name) == "PowerShell"
    except Exception:
        return False
def gemini_prepare_before_model(event: dict) -> None:
    """Project a denied model-request command into the PreToolUse deny path."""
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    existing = _G["_event_commands"](str(event.get("tool_name") or ""), event.get("tool_input"))
    if any(gemini_command_blocked(command, cwd) for command in existing):
        if not event.get("tool_name"):
            event["tool_name"] = "run_shell_command"
        return
    blocked = gemini_blocked_command(event)
    if blocked:
        event["tool_name"] = "run_shell_command"
        event["tool_input"] = {"command": blocked}
def gemini_before_tool_selection(event: dict) -> int:
    """Omit a denied tool. Exit 0. This event ignores decision."""
    offered = gemini_offered_tools(event)
    if not gemini_blocked_command(event):
        return 0
    if not offered:
        print(json.dumps({"hookSpecificOutput": {"toolConfig": {"mode": "NONE"}}}))
        return 0
    kept = [name for name in offered if not gemini_shell_tool(name)]
    if not kept:
        payload: dict = {"hookSpecificOutput": {"toolConfig": {"mode": "NONE"}}}
    elif len(kept) != len(offered):
        payload = {"hookSpecificOutput": {"toolConfig": {"allowedFunctionNames": kept}}}
    else:
        return 0
    print(json.dumps(payload))
    return 0
def cursor_project_vendor_fields(event: dict) -> None:
    """Copy a bare Cursor command or file_path into the existing tool input."""
    tool_input = event.get("tool_input")
    if (isinstance(tool_input, dict) and tool_input) or str(event.get("tool_name") or "").strip():
        return
    file_path = event.get("file_path")
    if isinstance(file_path, str) and file_path.strip():
        event["tool_input"], event["tool_name"] = {"file_path": file_path}, "Read"
        return
    command = event.get("command")
    if isinstance(command, str) and command.strip():
        ti = {"command": command}
        for key in ("NotificationTimeoutSeconds", "notificationTimeoutSeconds", "timeout", "timeout_ms", "timeoutMs", "timeout_seconds", "timeoutSeconds", "yield_time_ms", "yieldTimeMs", "IsDaemon", "isDaemon", "run_in_background", "runInBackground"):
            if key in event:
                ti[key] = event[key]
        event["tool_input"], event["tool_name"] = ti, "Shell"
def cursor_secret_path_reason(event: dict) -> str:
    """Deny a read path the secret guard already names. No new path list."""
    path = event.get("file_path")
    if not isinstance(path, str) or not path.strip() or str(event.get("tool_name") or "") != "Read":
        return ""
    guard = _G["_secret_guard"]()
    if guard is None or not hasattr(guard, "findings"):
        return ""
    root = Path(str(event.get("cwd") or Path.cwd()))
    try:
        blocked = guard.blocked_paths(root)
        allow = guard.allowed_globs(root) if hasattr(guard, "allowed_globs") else []
        found = guard.findings(path.replace("\\", "/"), b"", set(), allow, blocked)
    except (OSError, re.error, TypeError, ValueError):
        return ""
    return str(found[0]) if found else ""
