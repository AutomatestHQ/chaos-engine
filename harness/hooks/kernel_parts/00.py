#!/usr/bin/env python3
"""Provider-neutral ChaosEngine lifecycle policy kernel."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re

class _LazyPattern:
    """Compile this pattern on first use so other rule groups stay unbuilt."""

    __slots__ = ("_pattern", "_flags", "_compiled")

    def __init__(self, pattern, flags=0):
        self._pattern = pattern
        self._flags = flags
        self._compiled = None

    def _get(self):
        compiled = self._compiled
        if compiled is None:
            compiled = re.compile(self._pattern, self._flags)
            self._compiled = compiled
        return compiled

    def __getattr__(self, name):
        return getattr(self._get(), name)


import threading
import time
from pathlib import Path
from types import MappingProxyType
from typing import Callable, Mapping

if "_ce_load_module" not in globals():
    try:
        from hooks._part_loader import (
            load_cached as _ce_load_cached,
            load_module as _ce_load_module,
            load_optional as _ce_load_optional,
        )
    except ImportError:
        _ce_root = str(Path(__file__).resolve().parents[2])
        if _ce_root not in sys.path:
            sys.path.insert(0, _ce_root)
        from hooks._part_loader import (
            load_cached as _ce_load_cached,
            load_module as _ce_load_module,
            load_optional as _ce_load_optional,
        )


# Stdlib dataclasses imports inspect. These hooks only need frozen records.
_MISSING = object()


class _Field:
    __slots__ = ("default", "default_factory", "init", "repr")

    def __init__(self, default=_MISSING, default_factory=None, init=True, repr=True):
        self.default = default
        self.default_factory = default_factory
        self.init = init
        self.repr = repr


def field(*, default=_MISSING, default_factory=None, init=True, repr=True):
    return _Field(default, default_factory, init, repr)


def _record_fields(cls):
    found = {}
    for klass in reversed(cls.__mro__):
        for name in getattr(klass, "__annotations__", {}):
            value = klass.__dict__.get(name, _MISSING)
            found[name] = value if isinstance(value, _Field) else _Field(default=value)
    return list(found.items())


def dataclass(cls=None, *, frozen=False):
    def wrap(cls):
        specs = _record_fields(cls)
        init_specs = [(name, spec) for name, spec in specs if spec.init]

        def __init__(self, *args, **kwargs):
            if len(args) > len(init_specs):
                raise TypeError(f"{cls.__name__} expected at most {len(init_specs)} arguments")
            for index, (name, spec) in enumerate(init_specs):
                if index < len(args):
                    if name in kwargs:
                        raise TypeError(f"{cls.__name__} got multiple values for {name}")
                    value = args[index]
                elif name in kwargs:
                    value = kwargs.pop(name)
                elif spec.default_factory is not None:
                    value = spec.default_factory()
                elif spec.default is not _MISSING:
                    value = spec.default
                else:
                    raise TypeError(f"{cls.__name__} missing {name}")
                object.__setattr__(self, name, value)
            if kwargs:
                unexpected = ", ".join(kwargs)
                raise TypeError(f"{cls.__name__} got unexpected arguments: {unexpected}")
            for name, spec in specs:
                if spec.init:
                    continue
                if spec.default_factory is not None:
                    value = spec.default_factory()
                elif spec.default is not _MISSING:
                    value = spec.default
                else:
                    value = None
                object.__setattr__(self, name, value)
            if frozen:
                object.__setattr__(self, "_ce_frozen", True)
            post = getattr(self, "__post_init__", None)
            if post is not None:
                post()

        def __setattr__(self, name, value):
            if getattr(self, "_ce_frozen", False):
                raise AttributeError("frozen")
            object.__setattr__(self, name, value)

        def __delattr__(self, name):
            if getattr(self, "_ce_frozen", False):
                raise AttributeError("frozen")
            object.__delattr__(self, name)

        def __eq__(self, other):
            if type(other) is not type(self):
                return NotImplemented
            return all(getattr(self, name) == getattr(other, name) for name, _spec in specs)

        def __hash__(self):
            return hash(tuple(getattr(self, name) for name, _spec in specs))

        def __repr__(self):
            parts = ", ".join(
                f"{name}={getattr(self, name)!r}" for name, spec in specs if spec.repr
            )
            return f"{cls.__name__}({parts})"

        cls.__init__ = __init__
        cls.__setattr__ = __setattr__
        cls.__delattr__ = __delattr__
        cls.__eq__ = __eq__
        cls.__repr__ = __repr__
        cls.__hash__ = __hash__ if frozen else None
        return cls

    if cls is None:
        return wrap
    return wrap(cls)


def replace(obj, **changes):
    data = {
        name: getattr(obj, name)
        for name, spec in _record_fields(type(obj))
        if spec.init
    }
    data.update(changes)
    return type(obj)(**data)


SCHEMA_VERSION = 1
STATE_SCHEMA_VERSION = 3
CANONICAL_IDENTITY = "chaos-engine"
# Provider-neutral roles. A person token is not an identity.
JOURNAL_ROLES = frozenset({
    "orchestrator",
    "implementer",
    "reviewer",
    "tester",
    "mechanical-helper",
    "scout",
})


def _accepted_journal_identity(identity: str, schema_version: int) -> bool:
    """Accept the product identity, or a v1 role. Never a person token."""
    if identity == CANONICAL_IDENTITY:
        return True
    return schema_version == 1 and identity in JOURNAL_ROLES


TERMINAL_PHASES = frozenset({"Complete", "Blocked"})
LIFECYCLE_TRANSITIONS: Mapping[str, tuple[str, ...]] = {
    "ReadOnly": ("Complete", "Planned", "Blocked"),
    "Planned": ("Approved", "Blocked"),
    "Approved": ("Do", "Blocked"),
    "Do": ("Check", "Blocked"),
    # A warm maven cache is not proof of a newly declared repository.
    # jitpack.io served the docker-java POM for a coordinate that was not the
    # intended artifact. Stay in Check until a resolve that does not reuse that
    # cache succeeds.
    "Check": ("Act", "Blocked"),
    "Act": ("PullRequest", "Blocked"),
    "PullRequest": ("Reviewed", "Blocked"),
    "Reviewed": ("Authorized", "Blocked"),
    "Authorized": ("Merged", "Blocked"),
    "Merged": ("Learned", "Blocked"),
    "Learned": ("Complete", "Blocked"),
    "Complete": (),
    "Blocked": (),
}

CLAUDE_EVENTS = (
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
    "Stop",
    "SubagentStop",
    "PreCompact",
    "PostCompact",
    "SessionEnd",
    "PreSkillShellCommand",
    "UserPromptExpansion",
    "PermissionRequest",
    "Setup",
    "InstructionsLoaded",
    "MessageDisplay",
    "PostToolBatch",
    "PermissionDenied",
    "Notification",
    "TaskCreated",
    "TaskCompleted",
    "StopFailure", "Interrupt",
    "TeammateIdle",
    "ConfigChange",
    "CwdChanged",
    "DirectoryAdded",
    "FileChanged",
    "WorktreeCreate",
    "WorktreeRemove",
    "PreModelSwitch",
    "PostModelSwitch",
    "Elicitation",
    "ElicitationResult",
)
# Official Codex hooks have no PostToolUseFailure. Failure stays on PostToolUse.
# PreCompact and PostCompact are official; the guard already emits them.
CODEX_EVENTS = (
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "Stop",
    "SubagentStop",
    "PreCompact",
    "PostCompact",
    "SessionEnd",
    "PermissionRequest",
    "PreModelRequest",
    "PostModelRequest",
    "Interrupt",
)
GROK_EVENTS = (
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
    "PermissionDenied",
    "Stop",
    "StopFailure",
    "SubagentStop",
    "Notification",
    "PreCompact",
    "PostCompact",
    "SessionEnd",
)
GEMINI_EVENTS = (
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "Stop",
    "PreCompact",
    "SessionEnd",
    # Native names. They are not REQUIRED_HOOK_EVENTS or LIFECYCLE_EVENTS.
    # BeforeModel and BeforeToolSelection alias to PreToolUse. AfterModel is
    # not a lifecycle event, so the protocol answers {}. Notification already is.
    "BeforeModel",
    "AfterModel",
    "BeforeToolSelection",
    "Notification",
)
COPILOT_EVENTS = (
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
    "Stop",
    "SubagentStop",
    "PreCompact",
    "SessionEnd",
    # Observe-only native names. Not REQUIRED_HOOK_EVENTS or LIFECYCLE_EVENTS.
    # The protocol answers {} and exits 0. notification must not inject context.
    "userPromptTransformed",
    "errorOccurred",
    "notification",
)


@dataclass(frozen=True)
class HostCapability:
    instruction_paths: tuple[str, ...]
    event_aliases: Mapping[str, str]
    supported_events: tuple[str, ...]
    strict_json_stdout: bool = True
    live_gate: bool = True
    static_surfaces: tuple[str, ...] = ()
    # How a deny becomes a hard block on this host (parity with #5579).
    hard_block_mechanism: str = "decision_json"
    deny_exit_code: int = 2
    # True when the host/process boundary reliably honors exit code 2 (or
    # equivalent native deny). False hosts still emit deny payloads + exit 2
    # from ChaosEngine; trust the adapter and surface blocking_gap to owners.
    process_exit2_honored: bool = True
    blocking_gap: str = ""
    # Host CLI executable doctor probes for exit-2 fidelity (#6408).
    cli: str = ""



# Plugin hook copies do not ship references/. Keep this equal to the
# GAP-EXIT2-SENTENCE line in references/host-parity-matrix.md.
_GAP_EXIT2_FALLBACK = (
    "GAP-EXIT2: ChaosEngine still emits decision=block or "
    "permissionDecision=deny and exit 2; verify host trust."
)


def gap_exit2_sentence() -> str:
    """Single compensating sentence owned by host-parity-matrix.md."""
    path = Path(__file__).resolve().parents[1] / "references" / "host-parity-matrix.md"
    marker = "GAP-EXIT2-SENTENCE:"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return _GAP_EXIT2_FALLBACK
    for line in lines:
        if line.startswith(marker):
            sentence = line[len(marker):].strip()
            if sentence:
                return sentence
    raise RuntimeError("GAP-EXIT2 sentence missing from host-parity-matrix.md")


GAP_EXIT2_SENTENCE = gap_exit2_sentence()

# A subagent is a new session on Claude, Codex, and Grok. Those hosts do not
# fire SessionStart for it. The same locator injection handles the native name.
# Official native name. Convenience spellings stay in INPUT_SYNONYMS so the
# pin check only sees names the host documents.
_OFFICIAL_SUBAGENT_START = {"SubagentStart": "SessionStart"}
INPUT_SYNONYMS = MappingProxyType({
    # Convenience spellings. Official names stay in each host's event_aliases.
    # The 2026-11-22 Grok hooks page lists PascalCase only.
    "SubagentStart": "SessionStart",
    "subagentStart": "SessionStart",
    "subagent_start": "SessionStart",
    "preToolUse": "PreToolUse",
    "postToolUse": "PostToolUse",
    "postToolUseFailure": "PostToolUseFailure",
    "agentStop": "Stop",
    "sessionEnd": "SessionEnd",
    "sessionStart": "SessionStart",
    "session_start": "SessionStart",
    "user_prompt_submit": "UserPromptSubmit",
    "pre_tool_use": "PreToolUse",
    "post_tool_use": "PostToolUse",
    "post_tool_use_failure": "PostToolUseFailure",
    "stop": "Stop",
    "subagent_stop": "SubagentStop",
    "session_end": "SessionEnd",
})


def _aliases(supported: tuple[str, ...], **values: str) -> Mapping[str, str]:
    base = {event: event for event in supported}
    base.update(values)
    return MappingProxyType(base)


HOST_CAPABILITIES: Mapping[str, HostCapability] = {
    "codex": HostCapability(
        ("AGENTS.md", ".agents/skills/chaos-engine/SKILL.md"),
        _aliases(CODEX_EVENTS, **_OFFICIAL_SUBAGENT_START),
        CODEX_EVENTS,
        hard_block_mechanism="permission_decision",
        deny_exit_code=2,
        process_exit2_honored=True,
    ),
    "claude": HostCapability(
        ("CLAUDE.md", ".claude/skills/chaos-engine/SKILL.md"),
        _aliases(CLAUDE_EVENTS, **_OFFICIAL_SUBAGENT_START),
        CLAUDE_EVENTS,
        hard_block_mechanism="exit_2",
        deny_exit_code=2,
        process_exit2_honored=True,
    ),
    "gemini": HostCapability(
        ("GEMINI.md", ".agents/skills/chaos-engine/SKILL.md"),
        _aliases(
            (),
            SessionStart="SessionStart",
            SessionEnd="SessionEnd",
            BeforeTool="PreToolUse",
            AfterTool="PostToolUse",
            BeforeAgent="UserPromptSubmit",
            AfterAgent="Stop",
            PreCompress="PreCompact",
            BeforeModel="PreToolUse",
            BeforeToolSelection="PreToolUse",
            AfterModel="AfterModel",
            Notification="Notification",
        ),
        GEMINI_EVENTS,
        hard_block_mechanism="decision_json",
        deny_exit_code=2,
        process_exit2_honored=True,
    ),
    "grok": HostCapability(
        ("AGENTS.md", ".grok/plugins/chaos-engine"),
        _aliases(GROK_EVENTS, **_OFFICIAL_SUBAGENT_START),
        GROK_EVENTS,
        hard_block_mechanism="decision_json",
        deny_exit_code=2,
        process_exit2_honored=True,
        cli="grok",
    ),
    "copilot": HostCapability(
        ("AGENTS.md", ".github/copilot-instructions.md", ".github/skills/chaos-engine/SKILL.md"),
        _aliases(
            (),
            sessionStart="SessionStart",
            userPromptSubmitted="UserPromptSubmit",
            preToolUse="PreToolUse",
            postToolUse="PostToolUse",
            postToolUseFailure="PostToolUseFailure",
            agentStop="Stop",
            subagentStop="SubagentStop",
            preCompact="PreCompact",
            sessionEnd="SessionEnd",
            permissionRequest="PreToolUse",
            subagentStart="SessionStart",
            userPromptTransformed="userPromptTransformed",
            errorOccurred="errorOccurred",
            notification="notification",
        ),
        COPILOT_EVENTS,
        static_surfaces=("cloud", "ide"),
        hard_block_mechanism="permission_decision",
        deny_exit_code=2,
        process_exit2_honored=False,
        blocking_gap=GAP_EXIT2_SENTENCE,
        cli="copilot",
    ),
    # Exit-2 stays unhonored until a live probe. The adapter still renders
    # the host's deny fields. Do not flip process_exit2_honored from docs.
    "cursor": HostCapability(
        ("AGENTS.md",),
        _aliases(
            (),
            sessionStart="SessionStart",
            beforeSubmitPrompt="UserPromptSubmit",
            preToolUse="PreToolUse",
            postToolUse="PostToolUse",
            postToolUseFailure="PostToolUseFailure",
            subagentStart="SessionStart",
            subagentStop="SubagentStop",
            stop="Stop",
            preCompact="PreCompact",
            sessionEnd="SessionEnd",
            beforeShellExecution="PreToolUse",
            beforeMCPExecution="PreToolUse",
            beforeReadFile="PreToolUse",
            beforeTabFileRead="PreToolUse",
        ),
        (
            "SessionStart",
            "UserPromptSubmit",
            "PreToolUse",
            "PostToolUse",
            "PostToolUseFailure",
            "SubagentStop",
            "Stop",
            "PreCompact",
            "SessionEnd",
        ),
        hard_block_mechanism="permission_decision",
        deny_exit_code=2,
        process_exit2_honored=False,
        blocking_gap=GAP_EXIT2_SENTENCE,
        cli="cursor-agent",
    ),
    "opencode": HostCapability(
        ("AGENTS.md",),
        # Current server names only. V1 keys are not aliases. These names are
        # not REQUIRED_HOOK_EVENTS. Observe names stay out of this map so they
        # cannot deny. session.created is not an alias and does not inject text.
        _aliases(
            (),
            **{
                "execute.before": "PreToolUse",
                "prompt": "UserPromptSubmit",
                "execute.after": "PostToolUse",
            },
        ),
        ("UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure", "Stop"),
        hard_block_mechanism="throw",
        deny_exit_code=2,
        process_exit2_honored=False,
        blocking_gap=GAP_EXIT2_SENTENCE,
        cli="opencode",
    ),
    "antigravity": HostCapability(
        ("AGENTS.md", "GEMINI.md", ".agents/skills/chaos-engine/SKILL.md"),
        _aliases(
            (),
            SessionStart="SessionStart",
            PreToolUse="PreToolUse",
            PostToolUse="PostToolUse",
            PreInvocation="UserPromptSubmit",
            PostInvocation="PostToolUse",
            Stop="Stop",
        ),
        ("SessionStart", "PreToolUse", "PostToolUse", "UserPromptSubmit", "Stop"),
        hard_block_mechanism="decision_json",
        deny_exit_code=0,
        process_exit2_honored=False,
        blocking_gap=GAP_EXIT2_SENTENCE,
        cli="agy",
    ),
}

FIELD_ALIASES = {
    "hookEventName": "hook_event_name",
    "toolName": "tool_name",
    "toolInput": "tool_input",
    "toolArgs": "tool_input",
    "sessionId": "session_id",
    "conversationId": "session_id",
    "agentId": "agent_id",
    "agentType": "agent_type",
    "subagentType": "subagent_type",
    "toolResponse": "tool_response",
    "toolResult": "tool_result",
    "lastAssistantMessage": "last_assistant_message",
    "lastUserInput": "prompt",
    "stopHookActive": "stop_hook_active",
    "continuationActive": "stop_hook_active",
    "toolUseId": "tool_use_id",
    "targetPhase": "target_phase",
}
TOOL_ALIASES = {
    "bash": "PowerShell",
    "powershell": "PowerShell",
    "shellcommand": "PowerShell",
    "shell_command": "PowerShell",
    "execcommand": "PowerShell",
    "exec_command": "PowerShell",
    "runshellcommand": "PowerShell",
    "run_shell_command": "PowerShell",
    "runinterminal": "PowerShell",
    "run_in_terminal": "PowerShell",
    "runcommand": "PowerShell",
    "run_command": "PowerShell",
    # Cursor names the tool Shell. Shell aliases share one canonical name.
    "shell": "PowerShell",
    "read": "Read",
    "view": "Read",
    "viewfile": "Read",
    "view_file": "Read",
    "readfile": "Read",
    "read_file": "Read",
    "readmanyfiles": "Read",
    "read_many_files": "Read",
    "glob": "Glob",
    "list_dir": "Glob",
    "listdir": "Glob",
    "findbyname": "Glob",
    "find_by_name": "Glob",
    "grep": "Grep",
    "search": "Grep",
    "grepsearch": "Grep",
    "grep_search": "Grep",
    "edit": "Edit",
    "strreplace": "Edit",
    "multiedit": "Edit",
    "editfile": "Edit",
    "edit_file": "Edit",
    "replace": "Edit",
    "replacestringinfile": "Edit",
    "replace_string_in_file": "Edit",
    "multireplacestringinfile": "Edit",
    "multi_replace_string_in_file": "Edit",
    "replacefilecontent": "Edit",
    "replace_file_content": "Edit",
    "multireplacefilecontent": "Edit",
    "multi_replace_file_content": "Edit",
    "write": "Write",
    "writefile": "Write",
    "write_file": "Write",
    "writetofile": "Write",
    "write_to_file": "Write",
    "createfile": "Write",
    "create_file": "Write",
    "applypatch": "apply_patch",
    "apply_patch": "apply_patch",
}

_DIRECT_READ_ONLY_TOOLS = frozenset({"glob", "grep", "listdir", "read"})


@dataclass(frozen=True)
class HookEvent:
    name: str
    host: str
    session_id: str
    agent_id: str
    tool_name: str
    tool_input: Mapping[str, object]
    stop_hook_active: bool
    stateful_mutation: bool
    raw_fields: tuple[str, ...]
    tool_call_id: str = ""
    phase: str = "ReadOnly"
    target_phase: str = ""
    cancelled: bool = False
    timed_out: bool = False
    cwd: str = ""
    identity_tier: str = "T0"
    identity_source: str = ""


_HOST_ALIASES = {"agy": "antigravity"}


def detect_host(raw: Mapping[str, object] | None = None) -> str:
    configured = os.environ.get("CHAOS_ENGINE_HOST", "").strip().lower()
    configured = _HOST_ALIASES.get(configured, configured)
    if configured in HOST_CAPABILITIES:
        return configured
    if os.environ.get("GROK_HOOK_EVENT"):
        return "grok"
    supplied = raw or {}
    declared = str(supplied.get("host") or supplied.get("provider") or "").strip().lower()
    declared = _HOST_ALIASES.get(declared, declared)
    if declared in HOST_CAPABILITIES:
        return declared
    if str(supplied.get("hook_event_name", "")).startswith(("Before", "After")):
        return "gemini"
    if any(key in supplied for key in ("toolArgs", "stopReason", "sessionId")):
        return "copilot"
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT") or os.environ.get("CLAUDE_PLUGIN_ROOT"):
        return "claude"
    if os.environ.get("CODEX_HOME"):
        return "codex"
    return "unknown"


def _event_name(value: object, host: str) -> str:
    rendered = str(value or "")
    capability = HOST_CAPABILITIES.get(host)
    if capability is not None and rendered in capability.event_aliases:
        return capability.event_aliases[rendered]
    # Copilot's input spells the lifecycle name. The registered key stays notification,
    # so this spelling is not an alias the pin check would publish.
    if host == "copilot" and rendered == "Notification":
        return "notification"
    if rendered in INPUT_SYNONYMS:
        return INPUT_SYNONYMS[rendered]
    return rendered


def _tool_name(value: object) -> str:
    rendered = str(value or "")
    key = re.sub(r"[^a-z_]", "", rendered.casefold())
    return TOOL_ALIASES.get(key, rendered)


# Absent or non-string body. An explicit "" is a real value and must not use this.
UNREADABLE = object()

_FILE_PATH_KEYS = (
    "file_path",
    "filePath",
    "path",
    "Path",
    "AbsolutePath",
    "target_file",
    "targetFile",
    "TargetFile",
    "notebook_path",
    "notebookPath",
)
# new_string and input are edit/patch fields. A Write that only has them is not a whole file.
_WRITE_BODY_KEYS = (
    "CodeContent",
    "content",
    "contents",
    "file_text",
    "text",
    "Content",
    "Text",
)
_OLD_TEXT_KEYS = (
    "old_string",
    "oldString",
    "old_str",
    "oldText",
    "old_text",
    "OldString",
    "TargetContent",
    "Target",
    "old",
)
_NEW_TEXT_KEYS = (
    "new_string",
    "newString",
    "new_str",
    "newText",
    "new_text",
    "NewString",
    "ReplacementContent",
    "Replacement",
    "replacement",
    "new",
    "content",
    "Content",
)
_CHUNK_KEYS = ("ReplacementChunks", "replacementChunks", "replacements")
_PATCH_BODY_KEYS = ("input", "patch", "diff")


@dataclass(frozen=True)
class FileChunk:
    old_text: str | None
    new_text: str | None
    recognized: bool


@dataclass(frozen=True)
class FilePayload:
    kind: str
    path: str
    old_text: object
    new_text: object
    chunks: tuple[FileChunk, ...]
    patch: object
    recognized: bool


def _present_str(mapping: Mapping[str, object], keys: tuple[str, ...]) -> object:
    """First string under ``keys``. Missing and non-strings are ``UNREADABLE``."""
    for key in keys:
        if key not in mapping:
            continue
        value = mapping[key]
        if isinstance(value, str):
            return value
    return UNREADABLE


def _file_chunks(mapping: Mapping[str, object]) -> tuple[FileChunk, ...]:
    found: list[FileChunk] = []
    for key in _CHUNK_KEYS:
        raw = mapping.get(key)
        if not isinstance(raw, list) or not raw:
            continue
        for item in raw:
            if not isinstance(item, Mapping):
                continue
            old = _present_str(item, _OLD_TEXT_KEYS)
            new = _present_str(item, _NEW_TEXT_KEYS)
            old_text = old if isinstance(old, str) else None
            new_text = new if isinstance(new, str) else None
            found.append(
                FileChunk(
                    old_text=old_text,
                    new_text=new_text,
                    recognized=old_text is not None or new_text is not None,
                )
            )
    return tuple(found)


def extract_file_payload(tool_name: str, tool_input: dict | None) -> FilePayload:
    """Read a Write, Edit, or apply_patch body. Does not mutate ``tool_input`` or the filesystem.

    ``UNREADABLE`` means the host omitted that side. An explicit ``""`` stays ``""``.
    """
    mapping: Mapping[str, object] = tool_input if isinstance(tool_input, Mapping) else {}
    found_path = _present_str(mapping, _FILE_PATH_KEYS)
    path = found_path if isinstance(found_path, str) else ""
    canonical = _tool_name(tool_name)
    if canonical == "Write":
        body = _present_str(mapping, _WRITE_BODY_KEYS)
        return FilePayload(
            kind="write",
            path=path,
            old_text=UNREADABLE,
            new_text=body,
            chunks=(),
            patch=UNREADABLE,
            recognized=isinstance(body, str),
        )
    if canonical == "Edit":
        chunks = _file_chunks(mapping)
        old = _present_str(mapping, _OLD_TEXT_KEYS)
        new = _present_str(mapping, _NEW_TEXT_KEYS)
        recognized = any(chunk.recognized for chunk in chunks) or isinstance(old, str) or isinstance(new, str)
        return FilePayload(
            kind="edit",
            path=path,
            old_text=old,
            new_text=new,
            chunks=chunks,
            patch=UNREADABLE,
            recognized=recognized,
        )
    if canonical == "apply_patch":
        body = _present_str(mapping, _PATCH_BODY_KEYS)
        return FilePayload(
            kind="patch",
            path=path,
            old_text=UNREADABLE,
            new_text=UNREADABLE,
            chunks=(),
            patch=body,
            recognized=isinstance(body, str),
        )
    return FilePayload(
        kind="other",
        path=path,
        old_text=UNREADABLE,
        new_text=UNREADABLE,
        chunks=(),
        patch=UNREADABLE,
        recognized=False,
    )


def _is_mutation(tool_name: str, _tool_input: Mapping[str, object]) -> bool:
    compact_name = re.sub(r"[^a-z]", "", tool_name.casefold())
    # Shell tools can execute configured helpers even for commands which look
    # read-only. Exempt only host-native tools whose contract is direct reading.
    return compact_name not in _DIRECT_READ_ONLY_TOOLS


def normalize_event(raw: Mapping[str, object], host: str | None = None) -> HookEvent:
    selected = host or detect_host(raw)
    normalized = dict(raw)
    for source, target in FIELD_ALIASES.items():
        if target not in normalized and source in normalized:
            normalized[target] = normalized[source]
    if selected == "grok" and not normalized.get("hook_event_name") and os.environ.get("GROK_HOOK_EVENT"):
        normalized["hook_event_name"] = os.environ["GROK_HOOK_EVENT"]
    if selected == "grok" and not normalized.get("session_id") and os.environ.get("GROK_SESSION_ID"):
        normalized["session_id"] = os.environ["GROK_SESSION_ID"]
    if selected == "cursor":
        if not normalized.get("session_id"):
            normalized["session_id"] = str(
                normalized.get("conversation_id") or raw.get("conversation_id") or ""
            )
        if not normalized.get("tool_use_id"):
            normalized["tool_use_id"] = str(
                raw.get("tool_call_id") or raw.get("generation_id") or ""
            )
    if selected == "opencode":
        if not normalized.get("tool_name"):
            normalized["tool_name"] = raw.get("tool") or raw.get("name") or ""
        if "tool_input" not in normalized:
            if isinstance(raw.get("input"), Mapping):
                normalized["tool_input"] = raw.get("input")
            elif isinstance(raw.get("args"), Mapping):
                normalized["tool_input"] = raw.get("args")
        if "prompt" not in normalized:
            prompt = raw.get("prompt")
            if isinstance(prompt, Mapping) and isinstance(prompt.get("text"), str):
                normalized["prompt"] = prompt.get("text")
            elif isinstance(prompt, str):
                normalized["prompt"] = prompt
    tool_call = raw.get("toolCall")
    if isinstance(tool_call, Mapping):
        if not normalized.get("tool_name") and tool_call.get("name"):
            normalized["tool_name"] = tool_call.get("name")
        if not normalized.get("tool_use_id") and tool_call.get("id"):
            normalized["tool_use_id"] = tool_call.get("id")
        if "tool_input" not in normalized and isinstance(tool_call.get("args"), Mapping):
            normalized["tool_input"] = tool_call.get("args")
    name = _event_name(normalized.get("hook_event_name"), selected)
    if selected == "antigravity" and name == "AfterAgent":
        name = "Stop"
    tool_input = normalized.get("tool_input")
    if isinstance(tool_input, str):
        try:
            tool_input = json.loads(tool_input)
        except (json.JSONDecodeError, ValueError):
            tool_input = {"invalidJson": True}
    if not isinstance(tool_input, Mapping):
        tool_input = {}
    tool_input = dict(tool_input)
    payload = extract_file_payload(str(normalized.get("tool_name") or ""), tool_input)
    if payload.path:
        tool_input["file_path"] = payload.path
    for alt_dir in ("SearchDirectory", "SearchPath", "DirectoryPath"):
        if "path" not in tool_input and alt_dir in tool_input:
            tool_input["path"] = tool_input[alt_dir]
    if "command" not in tool_input and "CommandLine" in tool_input:
        tool_input["command"] = tool_input["CommandLine"]
    if "startLine" not in tool_input and "StartLine" in tool_input:
        tool_input["startLine"] = tool_input["StartLine"]
    if "endLine" not in tool_input and "EndLine" in tool_input:
        tool_input["endLine"] = tool_input["EndLine"]
    tool_name = _tool_name(normalized.get("tool_name"))
    resolved_sid = str(normalized.get("session_id") or "").strip()
    identity_tier = "T0" if resolved_sid else "none"
    identity_source = "payload" if resolved_sid else "none"
    resolved_env = os.environ.get("CHAOS_ENGINE_RESOLVED_IDENTITY", "").strip()
    if resolved_env and ":" in resolved_env:
        r_tier, _, r_sid = resolved_env.partition(":")
        if r_tier in {"T0", "T1", "T2", "T3", "none"} and (not resolved_sid or r_sid.strip() == resolved_sid or r_sid.strip().startswith(f"{resolved_sid}:agent:")):
            if not resolved_sid and r_sid.strip():
                resolved_sid = r_sid.strip()
            identity_tier = r_tier
            identity_source = "env.resolved"
    return HookEvent(
        name=name,
        host=selected,
        session_id=resolved_sid,
        agent_id=str(normalized.get("agent_id") or "").strip(),
        tool_name=tool_name,
        tool_input=tool_input,
        stop_hook_active=bool(normalized.get("stop_hook_active")),
        stateful_mutation=_is_mutation(tool_name, tool_input),
        raw_fields=tuple(sorted(str(key) for key in raw if key != "_raw_fields")),
        tool_call_id=str(normalized.get("tool_use_id") or "").strip(),
        phase=str(normalized.get("phase") or "ReadOnly"),
        target_phase=str(normalized.get("target_phase") or ""),
        cancelled=(normalized.get("cancelled") is True or normalized.get("canceled") is True),
        timed_out=(normalized.get("timed_out") is True or normalized.get("timeout") is True),
        cwd=str(normalized.get("cwd") or "").strip(),
        identity_tier=identity_tier,
        identity_source=identity_source,
    )



def _read_transcript_tail(path: Path, max_tail_bytes: int) -> str:
    try:
        if not path.is_file():
            return ""
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > max_tail_bytes:
                fh.seek(size - max_tail_bytes)
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _extract_from_transcript_chunk(chunk: str) -> str:
    lines = [ln.strip() for ln in chunk.splitlines() if ln.strip().startswith("{")]
    for ln in reversed(lines):
        try:
            obj = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(obj, Mapping):
            continue
        msg_obj = obj.get("message") if isinstance(obj.get("message"), Mapping) else obj
        entry_type = str(obj.get("type") or "").strip().casefold()
        if entry_type in {"generic", "user_input", "system_message", "checkpoint"}:
            continue
        source = str(msg_obj.get("source") or obj.get("source") or "").strip().casefold()
        role = str(msg_obj.get("role") or obj.get("role") or obj.get("type") or obj.get("author") or "").strip().casefold()
        is_planner_model = entry_type == "planner_response" and source in {"assistant", "model", "agent", "bot"}
        if not is_planner_model and role not in {"assistant", "model", "agent", "bot"}:
            continue
        content = msg_obj.get("content") if "content" in msg_obj else (obj.get("content") or obj.get("text") or obj.get("response"))
        if isinstance(content, str) and content.strip():
            return content.strip()
        if isinstance(content, list):
            parts = [
                str(p.get("text") or "")
                for p in content
                if isinstance(p, Mapping) and str(p.get("type") or "text") in {"text", "output_text", ""} and p.get("text")
            ]
            joined = "\n".join(p.strip() for p in parts if p.strip())
            if joined:
                return joined
    return ""


def _extract_last_assistant_from_transcript(path: Path, max_tail_bytes: int = 524_288) -> str:
    """Extract latest assistant/model message text from JSONL/JSON transcript tail (#759, #831)."""
    if path.name.casefold() == "transcript.jsonl":
        full_path = path.with_name("transcript_full.jsonl")
        if full_path.is_file():
            extracted = _extract_from_transcript_chunk(_read_transcript_tail(full_path, max_tail_bytes))
            if extracted:
                return extracted
    return _extract_from_transcript_chunk(_read_transcript_tail(path, max_tail_bytes))

def normalize_hook_input(raw: Mapping[str, object]) -> dict[str, object]:
    """Compatibility projection for existing source callbacks."""
    event = normalize_event({k: v for k, v in raw.items() if k != "_raw_fields"})
    normalized = dict(raw)
    native = ""
    for key in ("hook_event_name", "hookEventName"):
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            native = value.strip()
            break
    normalized.pop("native_hook_event_name", None)
    normalized.update(
        {
            "_raw_fields": event.raw_fields,
            "hook_event_name": event.name,
            "session_id": event.session_id, "agent_id": event.agent_id,
            "tool_name": event.tool_name,
            "tool_input": dict(event.tool_input),
            "stop_hook_active": event.stop_hook_active,
        }
    )
    if event.host == "gemini" and native and native != event.name:
        normalized["native_hook_event_name"] = native
    if event.tool_call_id and not normalized.get("tool_use_id"):
        normalized["tool_use_id"] = event.tool_call_id
    if "prompt" not in normalized and isinstance(raw.get("lastUserInput"), str):
        normalized["prompt"] = raw["lastUserInput"]
    if not str(normalized.get("reason") or "").strip():
        term = normalized.get("terminationReason")
        if not isinstance(term, str) or not term.strip():
            term = normalized.get("termination_reason")
        if isinstance(term, str) and term.strip():
            normalized["reason"] = term.strip().casefold()
    if (
        event.name in {"Stop", "SubagentStop"}
        and not str(normalized.get("last_assistant_message") or normalized.get("lastAssistantMessage") or "").strip()
    ):
        tp = raw.get("transcriptPath") or raw.get("transcript_path")
        if isinstance(tp, str) and tp.strip():
            msg = _extract_last_assistant_from_transcript(Path(tp.strip()))
            if msg:
                normalized["last_assistant_message"] = msg
    err = raw.get("error")
    if isinstance(err, bool):
        has_err = err
    elif isinstance(err, (int, float)):
        has_err = err != 0
    elif isinstance(err, str):
        has_err = bool(err.strip())
    elif isinstance(err, (dict, list)):
        has_err = bool(err)
    else:
        has_err = False
    is_antigravity = event.host == "antigravity" or (
        event.host in ("", "unknown")
        and bool(raw.get("conversationId"))
        and isinstance(raw.get("toolCall"), dict)
    )
    if (
        is_antigravity
        and event.name == "PostToolUse"
        and has_err
        and all(normalized.get(k) in (None, {}, "") for k in ("tool_response", "tool_result", "toolResponse"))
    ):
        normalized["tool_response"] = {"isError": True, "error": err}
    return normalized


_NO_DECISION_EVENTS = frozenset({"Elicitation", "ElicitationResult"})

# Claude reads additionalContext only inside hookSpecificOutput, and only on
# these events. PreCompact stdout is the compaction summary. PostCompact has
# no context channel (use capsule hook). hookEventName=raw host name; Claude
# SubagentStart is normalized to SessionStart before this adapter runs.
_CLAUDE_CONTEXT_EVENTS = frozenset({
    "SessionStart",
    "SubagentStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
    "PostToolBatch",
    "Stop",
    "SubagentStop",
})


def _drop_permission_decision(output: dict[str, object]) -> dict[str, object]:
    """Elicitation stays guide-only. Never allow or deny."""
    cleaned = dict(output)
    for key in ("permissionDecision", "decision", "behavior"):
        cleaned.pop(key, None)
    specific = cleaned.get("hookSpecificOutput")
    if isinstance(specific, dict):
        inner = dict(specific)
        for key in ("permissionDecision", "permissionDecisionReason", "decision", "behavior"):
            inner.pop(key, None)
        cleaned["hookSpecificOutput"] = inner
    return cleaned


_ALLOW_DECISIONS = frozenset({"allow", "approve"})
_DENY_DECISIONS = frozenset({"deny", "block"})
_DECISION_KEYS = ("permissionDecision", "decision", "behavior")


def _has_deny(node: object) -> bool:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in _DECISION_KEYS and isinstance(value, str) and value.casefold() in _DENY_DECISIONS:
                return True
            if _has_deny(value):
                return True
        return False
    if isinstance(node, list):
        return any(_has_deny(item) for item in node)
    return False


def _strip_permission_allows(node: object) -> object:
    """Drop allow and approve decisions. Keep a deny that shares the payload."""
    if isinstance(node, list):
        return [_strip_permission_allows(item) for item in node]
    if not isinstance(node, dict):
        return node
    cleaned: dict[str, object] = {}
    for key, value in node.items():
        if key in _DECISION_KEYS and isinstance(value, str) and value.casefold() in _ALLOW_DECISIONS:
            continue
        cleaned[key] = _strip_permission_allows(value) if isinstance(value, (dict, list)) else value
    for key in _DECISION_KEYS:
        value = cleaned.get(key)
        if isinstance(value, dict) and not _has_deny(value):
            cleaned.pop(key, None)
    permission = cleaned.get("permissionDecision")
    permission_denies = (
        isinstance(permission, str) and permission.casefold() in _DENY_DECISIONS
    ) or (isinstance(permission, dict) and _has_deny(permission))
    if not permission_denies:
        cleaned.pop("permissionDecisionReason", None)
    return cleaned


def _claude_context_event(event_name: str, native_event: str) -> str:
    """Return the hookEventName Claude will read, or empty when it has no channel."""
    shown = native_event or event_name
    if shown in _CLAUDE_CONTEXT_EVENTS:
        return shown
    if event_name in _CLAUDE_CONTEXT_EVENTS:
        return event_name
    return ""


def _nest_claude_additional_context(
    adapted: dict[str, object], event_name: str, native_event: str
) -> None:
    """Move top-level additionalContext into hookSpecificOutput. Leave decisions."""
    shown = _claude_context_event(event_name, native_event)
    if not shown or "additionalContext" not in adapted:
        return
    context = adapted.pop("additionalContext")
    current = adapted.get("hookSpecificOutput")
    specific = dict(current) if isinstance(current, dict) else {}
    specific["hookEventName"] = shown
    specific["additionalContext"] = context
    adapted["hookSpecificOutput"] = specific


def _codex_permission_request(adapted: dict[str, object]) -> dict[str, object]:
    """Deny a Codex PermissionRequest. Allow is already stripped."""
    decision = adapted.pop("decision", None)
    reason = adapted.pop("reason", None)
    permission = adapted.pop("permissionDecision", None)
    adapted.pop("permissionDecisionReason", None)
    behavior = decision if isinstance(decision, str) else ""
    message = ""
    if isinstance(decision, dict):
        behavior = str(decision.get("behavior") or "")
        message = str(decision.get("message") or "")
    if isinstance(permission, str) and permission.casefold() in {"deny", "block"}:
        behavior = permission
    if behavior.casefold() not in {"deny", "block"}:
        return adapted
    text = str(reason or message or "Blocked by ChaosEngine.")
    specific_raw = adapted.pop("hookSpecificOutput", None)
    specific = dict(specific_raw) if isinstance(specific_raw, dict) else {}
    context = adapted.pop("additionalContext", None)
    if context is None and "additionalContext" in specific:
        context = specific.pop("additionalContext")
    specific["hookEventName"] = "PermissionRequest"
    specific["permissionDecision"] = "deny"
    specific["permissionDecisionReason"] = text
    specific["decision"] = {"behavior": "deny", "message": text}
    if context is not None:
        specific["additionalContext"] = context
    adapted["hookSpecificOutput"] = specific
    return adapted


def adapt_hook_output(
    output: Mapping[str, object],
    event_name: str,
    host: str,
    native_event: str = "",
) -> dict[str, object]:
    """Project canonical decisions/context into each host's native hook protocol."""
    if event_name == "PermissionRequest":
        adapted = _strip_permission_allows(dict(output))
        if not isinstance(adapted, dict):
            adapted = {}
        if host == "claude":
            _nest_claude_additional_context(adapted, event_name, native_event)
            return adapted
        if host == "codex":
            return _codex_permission_request(adapted)
        return adapted
    if event_name in _NO_DECISION_EVENTS:
        return _drop_permission_decision(dict(output))
    adapted = dict(output)
    if host == "claude":
        _nest_claude_additional_context(adapted, event_name, native_event)
    if host == "codex":
        # Codex docs require the native SubagentStart name. The alias to
        # SessionStart is internal and must not be what the host reads.
        shown = event_name
        if event_name == "SessionStart" and native_event in {
            "SubagentStart",
            "subagentStart",
            "subagent_start",
        }:
            shown = "SubagentStart"
        specific: dict[str, object] = {"hookEventName": shown}
        context = adapted.pop("additionalContext", None)
        if context is not None:
            specific["additionalContext"] = context
        if event_name == "PreToolUse":
            decision = adapted.pop("decision", None)
            reason = adapted.pop("reason", None)
            if decision in {"block", "deny"}:
                specific["permissionDecision"] = "deny"
                specific["permissionDecisionReason"] = str(
                    reason or "Blocked by ChaosEngine."
                )
            elif decision == "allow":
                specific["permissionDecision"] = "allow"
        if len(specific) > 1:
            adapted["hookSpecificOutput"] = specific
    if host == "gemini" and "additionalContext" in adapted:
        context = adapted.pop("additionalContext")
        adapted["hookSpecificOutput"] = {"additionalContext": context}
    if host == "copilot" and (
        event_name == "PreToolUse" or native_event == "permissionRequest"
    ):
        decision = adapted.pop("decision", None)
        reason = adapted.pop("reason", None)
        if decision in {"block", "deny"}:
            text = str(reason or "Blocked by ChaosEngine.")
            adapted["permissionDecision"] = "deny"
            adapted["permissionDecisionReason"] = text
            # CLI permission service short-circuits on behavior. permissionDecision
            # stays because exit 2 is not a proven process block.
            if native_event == "permissionRequest":
                adapted["behavior"] = "deny"
                adapted["message"] = text
        elif decision == "allow" and native_event != "permissionRequest":
            adapted["permissionDecision"] = "allow"
    # GAP-EXIT2 hosts ignore exit 2. The continuation channel is the text
    # they still surface after a Stop that returned decision=block.
    capability = HOST_CAPABILITIES.get(host)
    if (
        capability is not None
        and not capability.process_exit2_honored
        and event_name in {"Stop", "SubagentStop"}
        and adapted.get("decision") in {"block", "deny"}
    ):
        reason = str(adapted.get("reason") or "")
        if reason:
            adapted["additionalContext"] = reason
            if host == "copilot":
                adapted["permissionDecision"] = "deny"
                adapted["permissionDecisionReason"] = reason
    _copy_grok_session_start(adapted, event_name, host)
    if host == "cursor":
        _adapt_cursor(adapted, event_name, native_event)
    elif host == "antigravity":
        _adapt_antigravity(adapted, event_name, native_event)
    return adapted


def _adapt_cursor(adapted: dict[str, object], event_name: str, native_event: str = "") -> None:
    """Render Cursor fields. No policy: the decision is already made."""
    context = adapted.pop("additionalContext", None)
    decision = adapted.pop("decision", None)
    reason = adapted.pop("reason", None)
    if isinstance(context, str) and context:
        adapted["additional_context"] = context
    if decision in {"block", "deny"}:
        if event_name == "PreToolUse":
            text = str(reason or "Blocked by ChaosEngine.")
            adapted["permission"] = "deny"
            adapted["user_message"] = text
            adapted["agent_message"] = text
        elif event_name == "UserPromptSubmit":
            adapted["continue"] = False
            if reason:
                adapted["user_message"] = str(reason)
        elif event_name in {"Stop", "SubagentStop"}:
            adapted["followup_message"] = str(reason or "Blocked by ChaosEngine.")
    elif decision == "allow" and event_name == "PreToolUse":
        adapted["permission"] = "allow"
    # Shell and MCP schemas have no updated_input. Tab output is permission only.
    if native_event in {"beforeShellExecution", "beforeMCPExecution", "beforeReadFile", "beforeTabFileRead"}:
        adapted.pop("updated_input", None)
    if native_event == "beforeReadFile":
        adapted.pop("agent_message", None)
    if native_event == "beforeTabFileRead":
        permission = adapted.get("permission")
        adapted.clear()
        if permission in {"allow", "deny"}:
            adapted["permission"] = permission


def _adapt_antigravity(
    adapted: dict[str, object], event_name: str, native_event: str = ""
) -> None:
    """Project canonical decisions/context into Antigravity's native hook contract.

    Deny is JSON on exit 0. Context uses `injectSteps` with nested `systemMessage`.
    `PreToolUse` requires `decision`; `PostToolUse` expects `{}`; `Stop` continues
    with `decision: "continue"` and `reason`. `PostInvocation` observes: no
    `decision` and no `terminationBehavior`.
    """
    decision = adapted.get("decision")
    reason = adapted.get("reason")
    context = adapted.get("additionalContext")
    if event_name == "PreToolUse":
        adapted.clear()
        if decision in {"block", "deny"}:
            adapted["decision"] = "deny"
            if reason:
                adapted["reason"] = reason
        else:
            adapted["decision"] = "allow"
        return
    if event_name == "Stop":
        adapted.clear()
        if decision in {"block", "deny"}:
            adapted["decision"] = "continue"
            if reason:
                adapted["reason"] = reason
        return
    if event_name == "SessionStart":
        adapted.clear()
        if isinstance(context, str) and context:
            adapted["injectSteps"] = [{"systemMessage": {"systemMessage": context}}]
        return
    if event_name in {"UserPromptSubmit", "PreInvocation"} or native_event == "PreInvocation":
        adapted.clear()
        if decision in {"block", "deny"}:
            adapted["injectSteps"] = [
                {"errorMessage": {"userMessage": str(reason or "Blocked by ChaosEngine.")}}
            ]
            adapted["terminationBehavior"] = "terminate"
        elif isinstance(context, str) and context:
            adapted["injectSteps"] = [{"systemMessage": {"systemMessage": context}}]
        return
    if event_name == "PostInvocation" or native_event == "PostInvocation":
        # Observe. A deny is {}. Do not set terminationBehavior or decision.
        adapted.clear()
        if decision not in {"block", "deny"} and isinstance(context, str) and context:
            adapted["injectSteps"] = [{"systemMessage": {"systemMessage": context}}]
        return
    if event_name == "PostToolUse":
        adapted.clear()
        return


_IDENTITY_BODY = _LazyPattern(r"Identity \(`([^`]*)`\):\n(?:- [^\n]*\n)+")


def _session_start_max_bytes() -> int:
    cached = getattr(_session_start_max_bytes, "value", None)
    if isinstance(cached, int):
        return cached
    import importlib.util

    path = Path(__file__).resolve().parent / "lifecycle.py"
    module = _ce_load_module("chaos_engine_lifecycle_budget", path)
    value = int(module.SESSION_START_MAX_BYTES)
    _session_start_max_bytes.value = value
    return value


def _grok_session_bytes(context: str) -> int:
    payload = {"systemMessage": context}
    return len(json.dumps(payload).encode("utf-8"))


def _degrade_identity_to_path(context: str) -> str:
    match = _IDENTITY_BODY.search(context)
    if match is None:
        return context
    locator = match.group(1) or ".chaos-engine/identity.md"
    return f"{context[: match.start()]}Identity: `{locator}`\n{context[match.end() :]}"


def _fit_grok_session_start(context: str) -> str:
    """Keep the Grok systemMessage payload inside SESSION_START_MAX_BYTES.

    Drop the identity body to its path line before cutting the tail. Drift and
    unfinished-task lines are the tail, so the path line survives that cut.
    """
    budget = _session_start_max_bytes()
    if _grok_session_bytes(context) <= budget:
        return context
    degraded = _degrade_identity_to_path(context)
    if _grok_session_bytes(degraded) <= budget:
        return degraded
    lo, hi = 0, len(degraded)
    best = ""
    while lo <= hi:
        mid = (lo + hi) // 2
        candidate = degraded[:mid]
        if _grok_session_bytes(candidate) <= budget:
            best = candidate
            lo = mid + 1
        else:
            hi = mid - 1
    newline = best.rfind("\n")
    if newline > 0:
        return best[:newline]
    return best


_GROK_CONTEXT_EVENTS = frozenset({
    "SessionStart",
    "SessionEnd",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "Stop",
    "SubagentStop",
})


def _copy_grok_session_start(adapted: dict[str, object], event_name: str, host: str) -> None:
    """Grok reads hook text from systemMessage. SessionStart is still size-fitted."""
    if host != "grok":
        return
    had_system = "systemMessage" in adapted
    if event_name not in _GROK_CONTEXT_EVENTS or "additionalContext" not in adapted:
        return
    context = adapted.get("additionalContext")
    if not isinstance(context, str) or not context:
        if had_system:
            adapted.pop("additionalContext", None)
        return
    if event_name == "SessionStart":
        context = _fit_grok_session_start(context)
        adapted["systemMessage"] = context
        adapted.pop("additionalContext", None)
        return
    if event_name == "SessionEnd":
        existing = adapted.get("systemMessage")
        if isinstance(existing, str) and existing:
            adapted["systemMessage"] = existing + "\n" + context
        else:
            adapted["systemMessage"] = context
        adapted.pop("additionalContext", None)
        return
    decision = str(adapted.get("decision") or "").casefold()
    if not had_system and decision not in {"block", "deny"} and not adapted.get("reason"):
        return
    existing = adapted.get("systemMessage")
    if isinstance(existing, str) and existing:
        if context not in existing:
            adapted["systemMessage"] = existing + "\n" + context
    else:
        adapted["systemMessage"] = context
    if had_system or event_name != "Stop":
        adapted.pop("additionalContext", None)


@dataclass(frozen=True)
class _FactFlight:
    done: threading.Event


@dataclass
class HarnessSnapshot:
    providers: Mapping[str, Callable[[], object]] = field(default_factory=dict)
    wait_timeout: float = 0.1
    _cache: dict[str, object] = field(default_factory=dict, init=False, repr=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)
    _inflight: dict[str, _FactFlight] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        """Freeze providers and validate the bounded wait."""
        self.providers = MappingProxyType(dict(self.providers))
        if self.wait_timeout < 0:
            raise ValueError("fact wait timeout must be non-negative")

    def _resolve(
        self, name: str, provider: Callable[[], object] | None, flight: _FactFlight
    ) -> None:
        value: object = "unknown"
        try:
            if provider is not None:
                value = provider()
        except (Exception, KeyboardInterrupt, SystemExit):
            # Provider failures are facts, not authority to break the lifecycle caller.
            pass
        finally:
            with self._lock:
                self._cache.setdefault(name, value)
                if self._inflight.get(name) is flight:
                    self._inflight.pop(name, None)
                flight.done.set()

    def fact(self, name: str) -> object:
        start_resolver = False
        with self._lock:
            if name in self._cache:
                return self._cache[name]
            flight = self._inflight.get(name)
            if flight is None:
                flight = _FactFlight(threading.Event())
                self._inflight[name] = flight
                provider = self.providers.get(name)
                start_resolver = True

        if start_resolver:
            try:
                threading.Thread(
                    target=self._resolve,
                    args=(name, provider, flight),
                    name=f"chaos-engine-fact-{name}",
                    daemon=True,
                ).start()
            except Exception:
                with self._lock:
                    self._cache.setdefault(name, "unknown")
                    if self._inflight.get(name) is flight:
                        self._inflight.pop(name, None)
                    flight.done.set()

        if not flight.done.wait(self.wait_timeout):
            with self._lock:
                self._cache.setdefault(name, "unknown")
                if self._inflight.get(name) is flight:
                    self._inflight.pop(name, None)
                flight.done.set()
        with self._lock:
            return self._cache.get(name, "unknown")

    @property
    def used_facts(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._cache))


@dataclass(frozen=True)
class Rule:
    code: str
    event: str
    priority: int
    decision: str
    remedy: str | None
    terminal: bool
    predicate_code: str
    remedy_code: str | None = None


PREDICATE_CODES = frozenset(
    {
        "always",
        "cancelled",
        "timed_out",
        "missing_session",
        "missing_session_mutation",
        "stop_without_target",
    }
)
REMEDY_PREDICATES: Mapping[str, frozenset[str]] = {
    "retry_with_session": frozenset({"missing_session", "missing_session_mutation"})
}


def _predicate_matches(code: str, event: HookEvent) -> bool:
    if code == "always":
        return True
    if code == "missing_session":
        return not event.session_id
    if code == "missing_session_mutation":
        weak = (not event.session_id) or (event.identity_tier in {"T2", "T3", "none"})
        return weak and event.stateful_mutation
    if code == "cancelled":
        return event.cancelled
    if code == "timed_out":
        return event.timed_out
    if code == "stop_without_target":
        return event.name == "Stop" and not event.target_phase
    return False


@dataclass(frozen=True)
class Effect:
    session_id: str
    event: str
    tool_call_id: str
    rule: str
    effect: str
    payload: Mapping[str, object] = field(default_factory=dict)
    phase: str = ""

    def __post_init__(self) -> None:
        """Reject effects that cannot be scoped to a session."""
        if not self.session_id.strip():
            raise ValueError("effect requires a non-empty session identity")

    @property
    def key(self) -> str:
        rendered = json.dumps(
            [
                self.session_id,
                self.event,
                self.tool_call_id,
                self.rule,
                self.effect,
                self.phase,
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(rendered.encode("utf-8")).hexdigest()

    def to_record(self) -> dict[str, object]:
        record = {
            "schemaVersion": STATE_SCHEMA_VERSION,
            "identity": CANONICAL_IDENTITY,
            "idempotencyKey": self.key,
            "sessionId": self.session_id,
            "event": self.event,
            "toolCallId": self.tool_call_id,
            "rule": self.rule,
            "effect": self.effect,
            "payloadDigest": hashlib.sha256(
                json.dumps(
                    {"payload": self.payload, "phase": self.phase},
                    sort_keys=True,
                    default=str,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest(),
            "phase": self.phase,
        }
        if self.phase:
            if self.phase not in LIFECYCLE_TRANSITIONS:
                raise ValueError("effect lifecycle phase is invalid")
        return record


@dataclass(frozen=True)
class EvaluationReport:
    host: str
    event: str
    phase: str
    decision: str
    diagnostic_code: str
    reason: str
    remedy: str | None
    terminal_reason: str | None
    facts_used: tuple[str, ...] = ()
    effects: tuple[Effect, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "schemaVersion": SCHEMA_VERSION,
            "identity": CANONICAL_IDENTITY,
            "host": self.host,
            "event": self.event,
            "phase": self.phase,
            "decision": self.decision,
            "diagnosticCode": self.diagnostic_code,
            "reason": self.reason,
            "remedy": self.remedy,
            "factsUsed": list(self.facts_used),
            "effects": [effect.to_record() for effect in self.effects],
            "terminalReason": self.terminal_reason,
        }


RULES = (
    Rule(
        code="CE_CANCELLED",
        event="*",
        priority=300,
        decision="deny",
        remedy=None,
        terminal=True,
        predicate_code="cancelled",
    ),
    Rule(
        code="CE_TIMEOUT",
        event="*",
        priority=200,
        decision="deny",
        remedy=None,
        terminal=True,
        predicate_code="timed_out",
    ),
    Rule(
        code="CE_SESSION_REQUIRED",
        event="PreToolUse",
        priority=100,
        decision="deny",
        remedy="Retry from a host event carrying a unique session identity.",
        terminal=False,
        predicate_code="missing_session_mutation",
        remedy_code="retry_with_session",
    ),
    Rule(
        code="CE_SESSION_MISSING_STOP",
        event="Stop",
        priority=100,
        decision="allow",
        remedy="Configure the host adapter to provide session identity for stateful enforcement.",
        terminal=True,
        predicate_code="missing_session",
    ),
    Rule(
        code="CE_STOP_COMPLETE",
        event="Stop",
        priority=10,
        decision="allow",
        remedy=None,
        terminal=True,
        predicate_code="stop_without_target",
    ),
)


def _testing_prompt_hook_point() -> None:
    """UserPromptSubmit advisory when this kernel is the hook process. Never exits 2."""
    if __name__ != "__main__":
        return
    import importlib.util
    import sys

    try:
        raw = sys.stdin.read()
    except Exception:
        return
    router = Path(__file__).resolve().parent / "test_router.py"
    if not router.is_file():
        return
    try:
        module = _ce_load_module("ce_test_router", router)
        module.hook_main(raw)
    except Exception:
        return
