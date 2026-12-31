#!/usr/bin/env python3
"""ChaosEngine entry gate: session injection plus entrypoint ack before mutations."""
from __future__ import annotations
import hashlib
import json
import os
import re
import secrets
import shlex
import time
from pathlib import Path
import sys
def _ce_loader_mod():
    try:
        from hooks import _part_loader
        return _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        try:
            from hooks import _part_loader
            return _part_loader
        except ImportError:
            _h = str(Path(__file__).resolve().parent)
            if _h not in sys.path:
                sys.path.insert(0, _h)
            import _part_loader
            return _part_loader
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    return _ce_loader_mod().load_module(module_name, path, cache=cache, check_mtime=check_mtime)
STATE_VERSION = 2
STATE_DIR_NAME = "sessions"
ENTRY_SUFFIX = ".entry.json"
UNPUSHED_SUFFIX = ".unpushed"
LATEST_SESSION_FILE = "latest"
EPOCH_NONCE_PREFIX = "CE-EPOCH-"
HOOKLESS_HOSTS = frozenset({
    "openbot", "aider", "grok-bot", "muse-cloud", "muse-code", "crush", "goose", "junie", "windsurf", "zed", "cline", "roo",
})
DEFAULT_ACTIVE_PILLARS = (
    "caveman=ultra",
    "ponytail=ultra",
    "radio-silence",
    "graphify",
    "mempalace",
    "memory",
)
PROTECTED_TOOL_NAMES = frozenset({"entry", "retrieve", "brain", "graphify", "memory", "plan"})
READ_ONLY_TOOL_NAMES = frozenset(
    {
        "read",
        "readfile",
        "view",
        "viewfile",
        "readmanyfiles",
        "list",
        "listdir",
        "glob",
        "grep",
        "grepsearch",
        "search",
        "find",
        "findbyname",
        "ls",
        "cat",
        "notebookread",
        "viewfileoutline",
        "viewcodeitem",
    }
)
MUTATING_TOOL_NAMES = frozenset(
    {
        "write",
        "writefile",
        "writetofile",
        "edit",
        "editfile",
        "multiedit",
        "applypatch",
        "patch",
        "strreplace",
        "searchreplace",
        "replace",
        "replacefilecontent",
        "multireplacefilecontent",
        "replacestringinfile",
        "multireplacestringinfile",
        "notebookedit",
        "creat",
        "createfile",
        "delete",
        "remove",
        "move",
        "copy",
        "drop",
        "push",
        "commit",
        "bash",
        "shell",
        "powershell",
        "exec",
        "execcommand",
        "shellcommand",
        "runcmd",
        "run",
        "runcommand",
        "runterminalcommand",
        "runshellcommand",
        "runinterminal",
        "apply",
    }
)
DENY_REASON = (
    "entry gate: mutating tool blocked before session entry injection and entrypoint ack "
    "(read .chaos-engine/skills/chaos-engine/SKILL.md or run tool.py entry --full)"
)
_FILE_READ_TOOL_NAMES = frozenset({"read", "readfile", "view", "viewfile", "readmanyfiles", "cat", "notebookread"})
def _workspace_state_dir(project: Path) -> Path:
    proj = Path(project)
    user_iso = os.environ.get("CHAOS_ENGINE_HOOK_LAYER") == "user" and not (proj / ".chaos-engine").is_dir()
    parents = Path(__file__).resolve().parents
    for parent_idx in (1, 2):
        if parent_idx < len(parents):
            cand = parents[parent_idx] / "runtime" / "user_paths.py"
            if cand.is_file():
                mod = _ce_load_module("_ce_user_paths_eg", cand)
                return mod.workspace_state_dir(proj, user_state_root=mod.state_dir()) if user_iso else mod.workspace_state_dir(proj)
    if user_iso:
        try: resolved = proj.resolve()
        except OSError: resolved = proj
        uh = os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip()
        home = Path(uh).expanduser() if uh else Path(os.path.expanduser("~"))
        se, xe = os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip(), os.environ.get("XDG_STATE_HOME", "").strip()
        if se: sroot = Path(se).expanduser()
        elif os.name == "nt": sroot = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local")) / "chaos-engine"
        elif sys.platform == "darwin": sroot = home / "Library" / "Application Support" / "chaos-engine"
        else: sroot = (Path(xe).expanduser() if xe else home / ".local" / "state") / "chaos-engine"
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", resolved.name or "workspace").strip("-")[:32] or "workspace"
        return sroot / "workspaces" / f"{slug}-{hashlib.sha256(os.path.normcase(str(resolved)).encode()).hexdigest()[:12]}"
    return proj / ".chaos-engine-state"
def resolve_entry_root(root: Path | None = None) -> Path:
    """Resolve canonical repo root for entry-gate state (strips .agents/, walks to .chaos-engine/.git)."""
    if root is not None:
        base = Path(root)
    else:
        env_project = os.environ.get("CHAOS_ENGINE_PROJECT_DIR", "").strip()
        base = Path(env_project).expanduser() if env_project else Path.cwd()
    try:
        resolved = Path(os.path.abspath(str(base)))
    except OSError:
        resolved = base
    while not resolved.exists() and resolved != resolved.parent:
        resolved = resolved.parent
    if resolved.is_file():
        resolved = resolved.parent
    parts = resolved.parts
    if ".agents" in parts:
        idx = parts.index(".agents")
        if idx > 0:
            resolved = Path(*parts[:idx])
    for candidate in (resolved, *resolved.parents):
        if (candidate / ".chaos-engine").is_dir() or (candidate / ".git").exists():
            return candidate
    return resolved
def session_hash(session_id: str) -> str:
    digest = hashlib.sha256(str(session_id or "").strip().encode("utf-8")).hexdigest()
    return digest[:24]
def derive_fallback_session_id(host: str = "", cwd: str | Path | None = None, ppid: int | None = None) -> str:
    """Deterministic fallback session key when host omits session_id.

    Parent pid is ignored so ack, guard, and git commit share one receipt.
    """
    del ppid
    h = str(host or os.environ.get("CHAOS_ENGINE_HOST") or "unknown").strip().casefold() or "unknown"
    base = os.path.realpath(str(cwd if cwd is not None else Path.cwd()))
    return hashlib.sha256(f"{h}:{base}".encode("utf-8")).hexdigest()[:24]
def mint_epoch_nonce() -> str:
    """Mint a 12-byte CE-EPOCH-<8hex> compaction watermark nonce."""
    return f"{EPOCH_NONCE_PREFIX}{secrets.token_hex(4)}"
def entry_state_path(root: Path | None, session_id: str) -> Path:
    base = resolve_entry_root(root)
    return _workspace_state_dir(base) / STATE_DIR_NAME / f"{session_hash(session_id)}{ENTRY_SUFFIX}"
def latest_session_path(root: Path | None = None) -> Path:
    base = resolve_entry_root(root)
    return _workspace_state_dir(base) / STATE_DIR_NAME / LATEST_SESSION_FILE
def persist_latest_session(session_id: str, *, root: Path | None = None) -> Path | None:
    """Persist the latest active session_id atomically for subshell entry ack fallback (#675)."""
    sid = str(session_id or "").strip()
    if not sid:
        return None
    path = latest_session_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    tmp.write_text(sid + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path
def read_latest_session(root: Path | None = None) -> str:
    path = latest_session_path(root)
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
def unpushed_state_path(root: Path | None, session_id: str) -> Path:
    base = resolve_entry_root(root)
    key = session_hash(session_id or "default")
    return _workspace_state_dir(base) / STATE_DIR_NAME / f"{key}{UNPUSHED_SUFFIX}"
def arm_unpushed(session_id: str, *, root: Path | None = None, now: float | None = None) -> Path:
    """Arm session-scoped PreToolUse deny on git push and gh pr create (#679)."""
    path = unpushed_state_path(root, session_id or "default")
    _write_entry_state(
        path,
        {
            "schemaVersion": STATE_VERSION,
            "sessionId": str(session_id or "default"),
            "armed": True,
            "updatedAt": float(time.time() if now is None else now),
        },
    )
    return path
def clear_unpushed(session_id: str, *, root: Path | None = None) -> None:
    """Disarm session-scoped unpushed guard when owner explicitly requests push/PR."""
    for sid in dict.fromkeys(s for s in (str(session_id or "").strip(), read_latest_session(root), "default") if s):
        path = unpushed_state_path(root, sid)
        if path.is_file():
            try:
                path.unlink()
            except OSError:
                _write_entry_state(path, {"schemaVersion": STATE_VERSION, "sessionId": sid, "armed": False})
def is_unpushed(session_id: str, *, root: Path | None = None) -> bool:
    candidates: list[str] = []
    explicit = str(session_id or "").strip()
    if explicit:
        candidates.append(explicit)
    latest = read_latest_session(root)
    if latest and latest not in candidates:
        candidates.append(latest)
    if "default" not in candidates:
        candidates.append("default")
    for sid in candidates:
        path = unpushed_state_path(root, sid)
        if not path.is_file():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return True
        if not isinstance(payload, dict) or payload.get("armed", True):
            return True
    return False
def _canonical(tool_name: str) -> str:
    return re.sub(r"[^a-z]", "", str(tool_name or "").casefold())
def default_entry_state(session_id: str, now: float | None = None, *, host_id: str = "") -> dict:
    return {
        "schemaVersion": STATE_VERSION,
        "sessionId": str(session_id or ""),
        "hostId": str(host_id or os.environ.get("CHAOS_ENGINE_HOST") or "").strip().casefold(),
        "injected": False,
        "acked": False,
        "epochNonce": "",
        "compactionEpoch": 0,
        "activePillars": [],
        "updatedAt": float(time.time() if now is None else now),
    }
def load_entry_state(root: Path | None, session_id: str, now: float | None = None) -> dict:
    state = default_entry_state(session_id, now=now)
    path = entry_state_path(root, session_id)
    if not path.is_file():
        return state
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return state
    if not isinstance(payload, dict):
        return state
    state["injected"] = bool(payload.get("injected"))
    state["acked"] = bool(payload.get("acked"))
    if isinstance(payload.get("hostId"), str):
        state["hostId"] = payload["hostId"].strip().casefold()
    if isinstance(payload.get("epochNonce"), str):
        state["epochNonce"] = payload["epochNonce"].strip()
    epoch = payload.get("compactionEpoch")
    if isinstance(epoch, int) and not isinstance(epoch, bool) and epoch >= 0:
        state["compactionEpoch"] = epoch
    raw_pillars = payload.get("activePillars")
    if isinstance(raw_pillars, list):
        state["activePillars"] = [
            str(item) for item in raw_pillars if isinstance(item, str) and item.strip()
        ]
    updated = payload.get("updatedAt")
    if isinstance(updated, (int, float)) and not isinstance(updated, bool):
        state["updatedAt"] = float(updated)
    return state
def _write_entry_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    temporary.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)
def _chaosbrain_heal_module():
    for parent_idx in (1, 2):
        parents = Path(__file__).resolve().parents
        if parent_idx < len(parents):
            cand = parents[parent_idx] / "runtime" / "chaosbrain_heal.py"
            if cand.is_file():
                return _ce_load_module("_ce_chaosbrain_heal_eg", cand)
    return None
def ensure_first_prompt_chaosbrain(
    root: Path | None = None,
    *,
    auto_heal: bool = True,
    post_pillar_heal: object = None,
) -> dict:
    """Probe and self-heal the 4 ChaosBrain pillars (Memory, MemPalace, Graphify, 3-arm DSL/Wiki) on first prompt."""
    base = resolve_entry_root(root)
    if not base.is_dir():
        return {"status": "skipped-missing-root", "pillars": {}, "healed": []}
    try:
        mod = _chaosbrain_heal_module()
        if mod is None or not hasattr(mod, "probe_and_heal_pillars"):
            return {"status": "skipped-unavailable", "pillars": {}, "healed": []}
        return mod.probe_and_heal_pillars(base, auto_heal=auto_heal, post_pillar_heal=post_pillar_heal)
    except Exception as exc:  # noqa: BLE001 - first-prompt self-heal must never wedge entry gate
        return {"status": "degraded", "error": str(exc), "pillars": {}, "healed": []}
def _first_prompt_converger_module():
    for parent_idx in (1, 2):
        parents = Path(__file__).resolve().parents
        if parent_idx < len(parents):
            cand = parents[parent_idx] / "runtime" / "first_prompt_converger.py"
            if cand.is_file():
                return _ce_load_module("_ce_first_prompt_converger_eg", cand)
    return None
def mark_session_injected(
    session_id: str,
    *,
    root: Path | None = None,
    now: float | None = None,
    active_pillars: tuple[str, ...] | list[str] | None = None,
    reset_ack: bool = True,
    heal_chaosbrain: bool = True,
) -> dict:
    state = load_entry_state(root, session_id, now=now)
    state["injected"] = True
    if reset_ack:
        state["acked"] = False
        state["epochNonce"] = mint_epoch_nonce()
        state["compactionEpoch"] = int(state.get("compactionEpoch") or 0) + 1
    elif not state.get("epochNonce"):
        state["epochNonce"] = mint_epoch_nonce()
    if active_pillars is not None:
        state["activePillars"] = [str(item) for item in active_pillars if str(item).strip()]
    elif not state.get("activePillars"):
        state["activePillars"] = list(DEFAULT_ACTIVE_PILLARS)
    state["updatedAt"] = float(time.time() if now is None else now)
    _write_entry_state(entry_state_path(root, session_id), state)
    if heal_chaosbrain and os.environ.get("CHAOS_ENGINE_SKIP_CHAOSBRAIN_HEAL", "").strip() != "1":
        base = resolve_entry_root(root)
        if base.is_dir() and (
            (base / ".git").exists()
            or (base / ".chaos-engine").is_dir()
            or os.environ.get("CHAOS_ENGINE_HOOK_LAYER", "").strip() == "user"
        ):
            ensure_first_prompt_chaosbrain(base, auto_heal=True)
            try:
                conv = _first_prompt_converger_module()
                if conv is not None and hasattr(conv, "converge_worktree"):
                    conv.converge_worktree(base, scope="user" if os.environ.get("CHAOS_ENGINE_HOOK_LAYER", "").strip() == "user" else "project")
            except Exception:
                pass
    return state
def mark_entrypoint_acked(session_id: str, *, root: Path | None = None, now: float | None = None, host_id: str = "", epoch_nonce: str = "") -> dict:
    state = load_entry_state(root, session_id, now=now)
    state["injected"] = True
    state["acked"] = True
    if host_id:
        state["hostId"] = str(host_id).strip().casefold()
    state["epochNonce"] = str(epoch_nonce or state.get("epochNonce") or mint_epoch_nonce()).strip()
    state["updatedAt"] = float(time.time() if now is None else now)
    _write_entry_state(entry_state_path(root, session_id), state)
    persist_latest_session(session_id, root=root)
    return state
def verify_or_rotate_epoch_nonce(
    session_id: str,
    supplied_nonce: str = "",
    *,
    root: Path | None = None,
    host: str = "",
    now: float | None = None,
) -> tuple[str, dict, dict]:
    """Validate supplied CE-EPOCH nonce; rotate and return re-anchor payload on eviction."""
    sid = str(session_id or "").strip() or derive_fallback_session_id(host=host, cwd=root)
    state = load_entry_state(root, sid, now=now)
    supplied = str(supplied_nonce or "").strip()
    expected = str(state.get("epochNonce") or "").strip()
    if not state.get("injected") or not state.get("acked") or not expected:
        nonce = expected or mint_epoch_nonce()
        state["epochNonce"] = nonce
        if host:
            state["hostId"] = str(host).strip().casefold()
        state["updatedAt"] = float(time.time() if now is None else now)
        _write_entry_state(entry_state_path(root, sid), state)
        return ("uninitialized", state, {"code": "SESSION_UNINITIALIZED", "epochNonce": nonce, "sessionId": sid})
    if supplied and secrets.compare_digest(supplied, expected):
        return ("ok", state, {"code": "OK", "epochNonce": expected, "sessionId": sid})
    new_nonce = mint_epoch_nonce()
    state["epochNonce"] = new_nonce
    state["compactionEpoch"] = int(state.get("compactionEpoch") or 0) + 1
    state["acked"] = False
    state["updatedAt"] = float(time.time() if now is None else now)
    _write_entry_state(entry_state_path(root, sid), state)
    return ("compacted", state, {"code": "NONCE_EVICTED_BY_COMPACTION", "epochNonce": new_nonce, "sessionId": sid, "compactionEpoch": state["compactionEpoch"], "activePillars": list(state.get("activePillars") or DEFAULT_ACTIVE_PILLARS)})
_MUTATION_MARKER = re.compile(
    r"(?<![a-z0-9_-])(?:write|writefile|edit|editfile|multiedit|applypatch|patch|strreplace|creat|create|"
    r"delete|remove|move|copy|drop|push|commit|deploy|destroy|truncate|chmod|chown|mkdir|touch|rm|mv|cp|"
    r"tee|apply|insert|update|replace|install|uninstall|reload|restart|kill|halt|wipe|clean|fetch|pull|push|"
    r"(?:set|add|clear)-content|out-file|new-item|rename-item)(?![a-z0-9_-])"
)
_SHELL_LIKE = frozenset(
    {
        "bash",
        "shell",
        "powershell",
        "exec",
        "execcommand",
        "shellcommand",
        "runcmd",
        "run",
        "runcommand",
        "runterminalcommand",
        "runshellcommand",
        "runinterminal",
        "terminal",
        "console",
    }
)
_TOOL_PY_ENTRY_RE = re.compile(r"""(?:^|[\s"'/\\])tool\.py["']?\s+["']?entry(?:\b|$)""")
_TOOL_PY_PROTECTED_RE = re.compile(
    r"""(?:^|[\s"'/\\])tool\.py["']?\s+["']?(?:entry|retrieve|brain|graphify|memory|plan|reflection)(?:\b|$)"""
)
_SKILL_MD_RE = re.compile(r"""(?:^|[\s"'/\\])skills[/\\]chaos-engine[/\\]skill\.md(?:["'\s]|$)""")
_CHAIN_SPLIT_RE = re.compile(r"(?:&&|\|\||;|\n)+")
_CD_PREFIX_RE = re.compile(r"^\s*(?:cd|pushd|set-location)\b")
def _flatten_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return "\n".join(part for item in value.values() if (part := _flatten_text(item)))
    if isinstance(value, (list, tuple, set)):
        return "\n".join(part for item in value if (part := _flatten_text(item)))
    return str(value)
def _shell_command_text(tool_input: object) -> str:
    if isinstance(tool_input, dict):
        for key in ("command", "cmd", "CommandLine", "command_line", "script"):
            value = tool_input.get(key)
            if isinstance(value, str) and value.strip():
                return value
    return _flatten_text(tool_input)
_PROTECTED_LEAD_RE = re.compile(
    r"^\s*(?:(?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)*(?:[\w./\\:\"-]*python(?:3(?:\.\d+)?)?(?:\.exe)?|py(?:\.exe)?|chaos-engine))(?:\s|$)",
    re.I,
)
def _unquoted_shell_view(text: str) -> str:
    """Replace single/double-quoted characters with spaces while keeping unquoted shell operators."""
    out: list[str] = []
    quote = ""
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\" and quote == '"' and i + 1 < len(text):
                out.extend((" ", " "))
                i += 2
                continue
            if ch == quote:
                quote = ""
            out.append(" ")
            i += 1
            continue
        if ch in {"'", '"'}:
            quote = ch
            out.append(" ")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)
def is_protected_shell_command(tool_input: object) -> bool:
    """True when shell command only runs protected tool.py entrypoints (and optional cd)."""
    text = _shell_command_text(tool_input).strip()
    folded = text.casefold()
    if not folded or not _TOOL_PY_PROTECTED_RE.search(folded):
        return False
    unquoted = _unquoted_shell_view(text)
    if re.search(r"[<>`]|(?<!\|)\|(?!\|)|\$\(", unquoted):
        return False
    segments = [seg.strip() for seg in _CHAIN_SPLIT_RE.split(text) if seg.strip()]
    if not segments:
        return False
    saw_protected = False
    for segment in segments:
        seg_folded = segment.casefold()
        if _TOOL_PY_PROTECTED_RE.search(seg_folded) and _PROTECTED_LEAD_RE.match(segment):
            saw_protected = True
            continue
        if _CD_PREFIX_RE.match(seg_folded):
            continue
        return False
    return saw_protected
_PY_BIN_RE = re.compile(r"^(?:python(?:3(?:\.\d+)?)?|py)(?:\.exe)?$", re.I)
def _seg_runs_entry(seg: str) -> bool:
    try:
        toks = shlex.split(seg, comments=True, posix=(os.name != "nt"))
    except ValueError:
        return False
    toks = [t[1:-1] if os.name == "nt" and len(t) >= 2 and t[0] == t[-1] and t[0] in {"'", '"'} else t for t in toks]
    i = 0
    while i < len(toks) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[i]):
        i += 1
    if i >= len(toks):
        return False
    head = re.split(r"[/\\]", toks[i])[-1].casefold()
    i += 1
    if head in {"chaos-engine", "chaos-engine.exe"}:
        rest = [t.casefold() for t in toks[i:]]
        return (len(rest) >= 1 and rest[0] == "entry") or (len(rest) >= 2 and rest[0] == "tool" and rest[1] == "entry")
    if not _PY_BIN_RE.match(head):
        return False
    while i < len(toks) and toks[i].startswith("-"):
        flg = toks[i]
        if flg in {"-c", "-m"} or flg.startswith(("-c", "-m")):
            return False
        i += 2 if flg in {"-W", "-X"} else 1
    if i + 1 >= len(toks):
        return False
    script = re.split(r"[/\\]", toks[i])[-1].casefold()
    return script == "tool.py" and toks[i + 1].casefold() == "entry"
def _shell_runs_entry(tool_input: object, commands: tuple[str, ...] = ()) -> bool:
    for raw in (_shell_command_text(tool_input), *commands):
        text = str(raw or "").strip()
        if not text or re.search(r"[<>`]|(?<!\|)\|(?!\|)|\$\(", _unquoted_shell_view(text)):
            continue
        for seg in _CHAIN_SPLIT_RE.split(text):
            if (s := seg.strip()) and _seg_runs_entry(s):
                return True
    return False
def is_entrypoint_ack(
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...] = (),
    *,
    event_name: str = "PostToolUse",
) -> bool:
    """True when tool call reads SKILL.md or invokes tool.py entry."""
    if event_name not in {"PreToolUse", "PostToolUse"}:
        return False
    canonical = _canonical(tool_name)
    if canonical in _FILE_READ_TOOL_NAMES:
        text = "\n".join(part for part in (_flatten_text(tool_input), *commands) if part).casefold()
        return bool(_SKILL_MD_RE.search(text))
    if canonical in _SHELL_LIKE:
        return _shell_runs_entry(tool_input, commands)
    return False
_TOOL_PY_DRY_INSTALL_RE = re.compile(r"""(?:^|[\s"'/\\])tool\.py["']?\s+["']?install\b[^\n]*\s--dry-run(?:\s|$)""")
def _dry_install_only(text: str) -> bool:
    if re.search(r"[<>`|]|\$\(|&&|;|\n", _unquoted_shell_view(text)):
        return False
    seg = text.strip()
    return bool(_PROTECTED_LEAD_RE.match(seg) and _TOOL_PY_DRY_INSTALL_RE.search(seg.casefold()))
def _mutating(canonical: str, tool_input: object) -> bool:
    if canonical in _SHELL_LIKE:
        if is_protected_shell_command(tool_input):
            return False
        text = str(_shell_command_text(tool_input) or "")
        if _dry_install_only(text):
            return False
        return bool(_MUTATION_MARKER.search(text.casefold()))
    return canonical in MUTATING_TOOL_NAMES
def _chaosskills_write_block(tool_name: str, tool_input: object, *, root: Path | None = None) -> str | None:
    for parent_idx in (1, 2):
        parents = Path(__file__).resolve().parents
        if parent_idx < len(parents):
            cand = parents[parent_idx] / "rules" / "self_modify.py"
            if cand.is_file():
                try:
                    mod = _ce_load_module("_ce_self_modify_eg", cand, cache=True)
                    fn = getattr(mod, "chaosskills_write_guard", None)
                    if callable(fn):
                        return fn(tool_name, tool_input, root=root)
                except Exception:  # noqa: BLE001
                    return None
    return None
def check_pretool(
    tool_name: str,
    tool_input: object = None,
    *,
    session_id: str = "",
    root: Path | None = None,
    now: float | None = None,
) -> str | None:
    """Return a denial reason for a mutating tool call before injection and entrypoint ack.
    A blank session id falls back to derive_fallback_session_id() instead of failing open.
    """
    canonical = _canonical(tool_name)
    if not canonical or canonical in PROTECTED_TOOL_NAMES or canonical in READ_ONLY_TOOL_NAMES:
        return None
    if not _mutating(canonical, tool_input):
        return None
    immutable = _chaosskills_write_block(tool_name, tool_input, root=root)
    if immutable:
        return immutable
    sid = str(session_id or "").strip()
    host_env = os.environ.get("CHAOS_ENGINE_HOST", "").strip().casefold()
    require_entry = os.environ.get("CHAOS_ENGINE_REQUIRE_TOOL_ENTRY", "").strip() == "1"
    hookless = host_env in HOOKLESS_HOSTS or require_entry
    if not sid:
        if hookless:
            sid = derive_fallback_session_id(host=host_env, cwd=root)
        else:
            return None
    state = load_entry_state(root, sid, now=now)
    if state.get("injected") and state.get("acked"):
        return None
    if hookless and not state.get("injected"):
        for alt in (derive_fallback_session_id(host=host_env, cwd=root), read_latest_session(root)):
            if alt and alt != sid:
                alt_state = load_entry_state(root, alt, now=now)
                if alt_state.get("injected") and alt_state.get("acked"):
                    return None
    return f"{DENY_REASON} (tool {canonical})"
