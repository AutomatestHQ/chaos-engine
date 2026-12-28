#!/usr/bin/env python3
"""Deterministic, stdlib-only session identity ladder for ChaosEngine hooks (#809)."""
from __future__ import annotations
from collections.abc import Mapping, Sequence
import hashlib
import json
import os
from pathlib import Path
import re
import time
RESOLVED_ENV = "CHAOS_ENGINE_RESOLVED_IDENTITY"
TIERS = ("T0", "T1", "T2", "T3", "none")
STRONG_TIERS = frozenset({"T0", "T1"})
WEAK_TIERS = frozenset({"T2", "T3", "none"})
_TIER_RANK = {"T0": 0, "T1": 1, "T2": 2, "T3": 3, "none": 4}
MAX_ID_LEN = 80
T3_TTL_SECONDS = 12 * 3600
_VALID_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
_BAD_CHAR_RE = re.compile(r"[^A-Za-z0-9_.:-]+")
_PAYLOAD_ID_FIELDS = ("session_id", "sessionId", "conversation_id", "conversationId")
_AGENT_ID_FIELDS = ("agent_id", "agentId", "subagent_id", "subagentId")
_HOST_ENV_FIELDS: dict[str, tuple[str, ...]] = {
    "claude": ("CLAUDE_SESSION_ID",),
    "cursor": ("CURSOR_CONVERSATION_ID",),
    "grok": ("GROK_SESSION_ID",),
    "grok-bot": ("GROK_SESSION_ID", "CURSOR_CONVERSATION_ID"),
    "codex": ("CODEX_THREAD_ID",),
    "opencode": ("OPENCODE_SESSION_ID",),
}
_ALL_ENV_MARKERS = (
    "CLAUDE_SESSION_ID",
    "CURSOR_CONVERSATION_ID",
    "GROK_SESSION_ID",
    "CODEX_THREAD_ID",
    "OPENCODE_SESSION_ID",
)
_SHELL_COMMS = frozenset({
    "sh", "bash", "zsh", "dash", "fish", "ash", "ksh", "csh", "tcsh", "mksh",
    "pwsh", "powershell", "powershell.exe", "pwsh.exe", "cmd", "cmd.exe",
})
class Resolution:
    """Resolved hook session identity and diagnostic metadata."""
    __slots__ = (
        "tier",
        "session_id",
        "source",
        "raw_fields",
        "env_markers",
        "root_session_id",
        "agent_id",
    )
    def __init__(
        self,
        tier: str,
        session_id: str,
        source: str,
        raw_fields: tuple[str, ...] = (),
        env_markers: tuple[str, ...] = (),
        root_session_id: str = "",
        agent_id: str = "",
    ) -> None:
        object.__setattr__(self, "tier", tier)
        object.__setattr__(self, "session_id", session_id)
        object.__setattr__(self, "source", source)
        object.__setattr__(self, "raw_fields", raw_fields)
        object.__setattr__(self, "env_markers", env_markers)
        object.__setattr__(self, "root_session_id", root_session_id)
        object.__setattr__(self, "agent_id", agent_id)
    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("Resolution is immutable")
    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Resolution):
            return NotImplemented
        return all(getattr(self, slot) == getattr(other, slot) for slot in self.__slots__)
    def __repr__(self) -> str:
        fields = ", ".join(f"{slot}={getattr(self, slot)!r}" for slot in self.__slots__)
        return f"Resolution({fields})"
    @property
    def strong(self) -> bool:
        return self.tier in STRONG_TIERS and bool(self.session_id)
    @property
    def degraded(self) -> bool:
        return not self.strong
    @property
    def encoded(self) -> str:
        return f"{self.tier}:{self.session_id}"
    def to_dict(self) -> dict[str, object]:
        return {
            "tier": self.tier,
            "sessionId": self.session_id,
            "rootSessionId": self.root_session_id or self.session_id,
            "agentId": self.agent_id,
            "source": self.source,
            "strong": self.strong,
            "rawFields": list(self.raw_fields),
            "envMarkers": list(self.env_markers),
        }
def is_strong_tier(tier: str) -> bool:
    return tier in STRONG_TIERS
def is_weak_tier(tier: str) -> bool:
    return tier not in STRONG_TIERS
def sanitize_id(raw: object) -> str:
    """Sanitize a session identifier to [A-Za-z0-9_.:-]{1,80}, preserving valid ids."""
    text = str(raw or "").strip()
    if not text:
        return ""
    if _VALID_ID_RE.fullmatch(text):
        return text
    cleaned = _BAD_CHAR_RE.sub("_", text).strip("_")[:MAX_ID_LEN]
    if not cleaned or not cleaned.strip(":.-_"):
        return ""
    return cleaned
def default_state_dir(env: Mapping[str, str] | None = None) -> Path:
    """Resolve user state dir using stdlib only (matches runtime/user_paths.state_dir)."""
    env_map = os.environ if env is None else env
    override = str(env_map.get("CHAOS_ENGINE_STATE_DIR") or "").strip()
    if override:
        return Path(os.path.expanduser(override))
    home_override = str(env_map.get("CHAOS_ENGINE_USER_HOME") or "").strip()
    home = Path(os.path.expanduser(home_override)) if home_override else Path(os.path.expanduser("~"))
    if os.name == "nt":
        base = str(env_map.get("LOCALAPPDATA") or "").strip()
        root = Path(os.path.expanduser(base)) if base else home / "AppData" / "Local"
        return root / "chaos-engine" / "state"
    if os.sys.platform == "darwin":
        return home / "Library" / "Application Support" / "chaos-engine" / "state"
    xdg = str(env_map.get("XDG_STATE_HOME") or "").strip()
    root = Path(os.path.expanduser(xdg)) if xdg else home / ".local" / "state"
    return root / "chaos-engine"
def parse_resolved_env(value: str | None) -> Resolution | None:
    """Parse `<tier>:<id>` exported by launch.py in CHAOS_ENGINE_RESOLVED_IDENTITY."""
    if not isinstance(value, str) or ":" not in value:
        return None
    tier, _, sid = value.partition(":")
    if tier not in TIERS:
        return None
    if tier == "none":
        return Resolution(tier="none", session_id="", source="env.resolved", root_session_id="")
    clean_sid = sid.strip()
    if not clean_sid:
        return None
    return Resolution(
        tier=tier,
        session_id=clean_sid,
        source="env.resolved",
        root_session_id=clean_sid.split(":agent:", 1)[0],
    )
def resolve_strong_session_id() -> str:
    """Return explicit CHAOS_ENGINE_SESSION_ID or a T0/T1 CHAOS_ENGINE_RESOLVED_IDENTITY id."""
    sid = os.environ.get("CHAOS_ENGINE_SESSION_ID", "").strip()
    if not sid:
        parsed = parse_resolved_env(os.environ.get(RESOLVED_ENV, "").strip())
        sid = parsed.session_id if parsed is not None and parsed.strong else ""
    agent = sanitize_id(os.environ.get("CHAOS_ENGINE_AGENT_ID") or os.environ.get("CLAUDE_AGENT_ID") or "")
    if not sid and agent:
        sid = sanitize_id(os.environ.get("CHAOS_ENGINE_PARENT_SESSION_ID", ""))
    if sid and agent and ":agent:" not in sid:
        return f"{sid}:agent:{agent}"
    return sid
def _boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
    except OSError:
        return "0"
def _read_proc_stat(pid: int) -> tuple[str, int, str] | None:
    try:
        line = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    open_paren = line.find("(")
    close_paren = line.rfind(")")
    if open_paren == -1 or close_paren <= open_paren:
        return None
    comm = line[open_paren + 1 : close_paren]
    rest = line[close_paren + 2 :].split()
    if len(rest) < 20:
        return None
    try:
        ppid = int(rest[1])
    except ValueError:
        return None
    starttime = rest[19]
    return comm, ppid, starttime
def _nearest_non_shell_ancestor() -> tuple[int, str]:
    pid = os.getppid()
    if pid <= 0:
        return 0, "0"
    current = pid
    for _ in range(16):
        stat = _read_proc_stat(current)
        if stat is None:
            return current, "0"
        comm, ppid, starttime = stat
        if comm.strip().lower() not in _SHELL_COMMS:
            return current, starttime
        if ppid <= 1 or ppid == current:
            return current, starttime
        current = ppid
    return pid, "0"
def _extract_workspace_path(payload: Mapping[str, object]) -> str:
    raw_cwd = payload.get("cwd")
    if isinstance(raw_cwd, str) and raw_cwd.strip():
        return os.path.realpath(raw_cwd.strip())
    roots = payload.get("workspace_roots")
    if isinstance(roots, Sequence) and not isinstance(roots, (str, bytes)):
        for item in roots:
            if isinstance(item, str) and item.strip():
                return os.path.realpath(item.strip())
    try:
        return os.path.realpath(os.getcwd())
    except OSError:
        return ""
def _resolve_t3_cached(
    *,
    host: str,
    workspace_real: str,
    state_root: Path,
    now: float,
) -> str:
    uid = str(os.getuid()) if hasattr(os, "getuid") else "0"
    anc_pid, anc_start = _nearest_non_shell_ancestor()
    fp_material = "\0".join([
        host.strip().lower() or "unknown",
        uid,
        _boot_id(),
        str(anc_pid),
        anc_start,
        workspace_real,
    ])
    fp_hash = hashlib.sha256(fp_material.encode("utf-8")).hexdigest()
    sid = f"a1-{fp_hash[:32]}"
    cache_dir = state_root / "identity"
    cache_file = cache_dir / f"{fp_hash[:24]}.json"
    try:
        if cache_file.is_file() and not cache_file.is_symlink():
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and float(cached.get("expiresAt", 0)) > now:
                cached_id = sanitize_id(cached.get("id"))
                if cached_id.startswith("a1-"):
                    return cached_id
        cache_dir.mkdir(parents=True, exist_ok=True)
        record = {
            "schemaVersion": 1,
            "id": sid,
            "tier": "T3",
            "host": host.strip().lower() or "unknown",
            "createdAt": int(now),
            "expiresAt": int(now + T3_TTL_SECONDS),
        }
        from runtime import atomic_io
        atomic_io.atomic_write_json(cache_file, record, indent=None, fsync=False)
    except OSError:
        pass
    return sid
def apply_subagent_scope(parent: Resolution, payload: Mapping[str, object]) -> Resolution:
    """Scope parent resolution for subagents without leaking an empty-root ':agent:' id."""
    agent_raw = None
    for key in _AGENT_ID_FIELDS:
        val = payload.get(key)
        if val is not None and str(val).strip():
            agent_raw = str(val).strip()
            break
    if not agent_raw:
        return parent
    if not parent.session_id or parent.tier == "none":
        return Resolution(
            tier="none",
            session_id="",
            source=parent.source,
            raw_fields=parent.raw_fields,
            env_markers=parent.env_markers,
            root_session_id="",
            agent_id=agent_raw,
        )
    digest = hashlib.sha256(agent_raw.encode("utf-8")).hexdigest()[:24]
    child_id = f"{parent.session_id}:agent:{digest}"
    parent_rank = _TIER_RANK.get(parent.tier, 4)
    child_rank = min(parent_rank, _TIER_RANK["T2"])
    child_tier = TIERS[child_rank]
    return Resolution(
        tier=child_tier,
        session_id=child_id,
        source=parent.source,
        raw_fields=parent.raw_fields,
        env_markers=parent.env_markers,
        root_session_id=parent.session_id,
        agent_id=agent_raw,
    )
def resolve_identity(
    payload: Mapping[str, object] | None,
    *,
    host: str = "",
    env: Mapping[str, str] | None = None,
    state_root: Path | None = None,
    allow_process_fallback: bool = True,
    now: float | None = None,
) -> Resolution:
    """Resolve hook session identity across T0 -> T1 -> T2 -> T3 -> none."""
    data: Mapping[str, object] = payload if isinstance(payload, Mapping) else {}
    env_map = os.environ if env is None else env
    raw_fields = tuple(sorted(str(k) for k in data.keys()))
    env_markers = tuple(name for name in _ALL_ENV_MARKERS if str(env_map.get(name) or "").strip())
    for field in _PAYLOAD_ID_FIELDS:
        raw_val = data.get(field)
        if raw_val is not None:
            sid = sanitize_id(raw_val)
            if sid:
                base = Resolution(
                    tier="T0",
                    session_id=sid,
                    source=f"payload.{field}",
                    raw_fields=raw_fields,
                    env_markers=env_markers,
                    root_session_id=sid,
                )
                return apply_subagent_scope(base, data)
    host_norm = host.strip().lower()
    env_candidates = _HOST_ENV_FIELDS.get(host_norm, _ALL_ENV_MARKERS if not host_norm else ())
    for var in env_candidates:
        sid = sanitize_id(env_map.get(var))
        if sid:
            base = Resolution(
                tier="T0",
                session_id=sid,
                source=f"env.{var}",
                raw_fields=raw_fields,
                env_markers=env_markers,
                root_session_id=sid,
            )
            return apply_subagent_scope(base, data)
    for field in ("transcript_path", "transcriptPath"):
        raw_tp = data.get(field)
        if isinstance(raw_tp, str) and raw_tp.strip():
            tp_real = os.path.realpath(raw_tp.strip())
            sid = f"d1-{hashlib.sha256(tp_real.encode('utf-8')).hexdigest()[:32]}"
            base = Resolution(
                tier="T1",
                session_id=sid,
                source=f"payload.{field}",
                raw_fields=raw_fields,
                env_markers=env_markers,
                root_session_id=sid,
            )
            return apply_subagent_scope(base, data)
    for field in ("generation_id", "generationId"):
        raw_gen = data.get(field)
        if raw_gen is not None and str(raw_gen).strip():
            sid = f"d2-{hashlib.sha256(str(raw_gen).strip().encode('utf-8')).hexdigest()[:32]}"
            base = Resolution(
                tier="T2",
                session_id=sid,
                source=f"payload.{field}",
                raw_fields=raw_fields,
                env_markers=env_markers,
                root_session_id=sid,
            )
            return apply_subagent_scope(base, data)
    raw_sock = str(env_map.get("CURSOR_AGENT_SOCKET") or "").strip()
    if raw_sock:
        ws_real = _extract_workspace_path(data)
        sock_key = f"{raw_sock}\0{ws_real}"
        sid = f"d1-{hashlib.sha256(sock_key.encode('utf-8')).hexdigest()[:32]}"
        base = Resolution(
            tier="T1",
            session_id=sid,
            source="env.CURSOR_AGENT_SOCKET",
            raw_fields=raw_fields,
            env_markers=env_markers,
            root_session_id=sid,
        )
        return apply_subagent_scope(base, data)
    if allow_process_fallback and not str(env_map.get("CHAOS_ENGINE_DISABLE_T3") or "").strip():
        anc_pid, _ = _nearest_non_shell_ancestor()
        workspace_real = _extract_workspace_path(data)
        if anc_pid > 0 and workspace_real:
            resolved_state = state_root or default_state_dir(env_map)
            ts = time.time() if now is None else float(now)
            sid = _resolve_t3_cached(
                host=host_norm,
                workspace_real=workspace_real,
                state_root=resolved_state,
                now=ts,
            )
            base = Resolution(
                tier="T3",
                session_id=sid,
                source="process.fingerprint",
                raw_fields=raw_fields,
                env_markers=env_markers,
                root_session_id=sid,
            )
            return apply_subagent_scope(base, data)
    base = Resolution(
        tier="none",
        session_id="",
        source="none",
        raw_fields=raw_fields,
        env_markers=env_markers,
        root_session_id="",
    )
    return apply_subagent_scope(base, data)
def load_host_identity_contracts(manifest_path: Path | None = None) -> dict[str, dict[str, object]]:
    """Return host id -> identity block from host-adapter.v1.json."""
    path = manifest_path or (Path(__file__).resolve().parents[1] / "schemas" / "host-adapter.v1.json")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    contracts: dict[str, dict[str, object]] = {}
    for entry in doc.get("hosts", []):
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            identity = entry.get("identity")
            if isinstance(identity, dict):
                contracts[entry["id"]] = dict(identity)
    return contracts
