#!/usr/bin/env python3
"""Read-only context-window detection & small-window budget policy (#495 REQ-1).
Detection order (read-only; never mutates host config or server state):
1. ``CHAOS_ENGINE_CONTEXT_WINDOW`` env var
2. Host config (``limit.context`` / ``limit.input`` in OpenCode JSON/JSONC)
3. Loopback ``/props`` ``n_ctx`` (when ``CHAOS_ENGINE_LOOPBACK_URL`` is set on loopback)
4. Unknown (mode off + 1-line hint)
"""
from __future__ import annotations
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
from collections.abc import Mapping
from pathlib import Path
from typing import Any
DEFAULT_SMALL_WINDOW_THRESHOLD = 256000
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_JSONC_LINE_COMMENT = _LazyPattern(r"(?m)(^|[^:\\])//[^\n]*")
_JSONC_BLOCK_COMMENT = _LazyPattern(r"/\*.*?\*/", re.DOTALL)
def _positive_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None
def small_window_threshold(environ: Mapping[str, str] | None = None) -> int:
    env = os.environ if environ is None else environ
    parsed = _positive_int(env.get("CHAOS_ENGINE_SMALL_WINDOW_THRESHOLD"))
    return parsed if parsed is not None else DEFAULT_SMALL_WINDOW_THRESHOLD
def _parse_json_lenient(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        cleaned = _JSONC_BLOCK_COMMENT.sub("", text)
        cleaned = _JSONC_LINE_COMMENT.sub(r"\1", cleaned)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            return None
def _extract_limit_tokens(node: object) -> int | None:
    """Recursively pick the smallest positive limit.context or limit.input."""
    found: list[int] = []
    def walk(obj: object) -> None:
        if isinstance(obj, dict):
            limit = obj.get("limit")
            if isinstance(limit, dict):
                for key in ("context", "input"):
                    val = _positive_int(limit.get(key))
                    if val is not None:
                        found.append(val)
            for value in obj.values():
                walk(value)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)
    walk(node)
    return min(found) if found else None
def _is_opencode_host(environ: Mapping[str, str]) -> bool:
    host = str(environ.get("CHAOS_ENGINE_HOST") or "").strip().casefold()
    if host == "opencode":
        return True
    return any(
        bool(str(environ.get(k) or "").strip())
        for k in ("OPENCODE", "OPENCODE_CONFIG", "OPENCODE_CONFIG_CONTENT", "OPENCODE_PID")
    )
def _host_config_candidates(project: Path | None, environ: Mapping[str, str]) -> list[Path]:
    explicit = str(environ.get("CHAOS_ENGINE_HOST_CONFIG") or "").strip()
    if explicit:
        return [Path(explicit).expanduser()]
    candidates: list[Path] = []
    if project is not None:
        for name in ("opencode.json", "opencode.jsonc", ".opencode/opencode.json"):
            candidates.append(project / name)
    if _is_opencode_host(environ):
        inline_cfg = str(environ.get("OPENCODE_CONFIG_CONTENT") or "").strip()
        explicit_cfg = str(environ.get("OPENCODE_CONFIG") or "").strip()
        if explicit_cfg:
            candidates.append(Path(explicit_cfg).expanduser())
        home = str(environ.get("HOME") or environ.get("USERPROFILE") or "").strip()
        base_home = Path(home).expanduser() if home else Path(os.path.expanduser("~"))
        xdg = str(environ.get("XDG_CONFIG_HOME") or "").strip()
        cfg_root = Path(xdg).expanduser() if xdg else (base_home / ".config")
        for name in ("opencode.json", "opencode.jsonc"):
            candidates.append(cfg_root / "opencode" / name)
        _ = inline_cfg
    return candidates
def _detect_from_host_config(project: Path | None, environ: Mapping[str, str]) -> int | None:
    if _is_opencode_host(environ):
        inline_cfg = str(environ.get("OPENCODE_CONFIG_CONTENT") or "").strip()
        if inline_cfg:
            tokens = _extract_limit_tokens(_parse_json_lenient(inline_cfg))
            if tokens is not None:
                return tokens
    for path in _host_config_candidates(project, environ):
        if not path.is_file():
            continue
        try:
            parsed = _parse_json_lenient(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        tokens = _extract_limit_tokens(parsed)
        if tokens is not None:
            return tokens
    return None
def is_loopback_http_url(url: str) -> bool:
    from urllib.parse import urlsplit
    parsed = urlsplit(url)
    if parsed.scheme != "http" or parsed.username or parsed.password:
        return False
    host = (parsed.hostname or "").lower()
    return host in LOOPBACK_HOSTS
def _props_url_from_base(base: str) -> str | None:
    raw = base.strip().rstrip("/")
    if not raw or not is_loopback_http_url(raw):
        return None
    if raw.endswith("/v1"):
        raw = raw[:-3]
    if raw.endswith("/props"):
        return raw
    return raw + "/props"
def _detect_from_loopback_props(environ: Mapping[str, str]) -> int | None:
    base = str(environ.get("CHAOS_ENGINE_LOOPBACK_URL") or "").strip()
    if not base:
        return None
    url = _props_url_from_base(base)
    if url is None:
        return None
    import urllib.error
    import urllib.request
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=0.5) as resp:
            payload = json.loads(resp.read(65536).decode("utf-8", errors="replace"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    n_ctx = _positive_int(payload.get("n_ctx"))
    if n_ctx is not None:
        return n_ctx
    dgs = payload.get("default_generation_settings")
    if isinstance(dgs, dict):
        return _positive_int(dgs.get("n_ctx"))
    return None
def delegate_context_limit(server_n_ctx: int, budget: int) -> int:
    """OpenCode ``limit.context`` is the smaller of the server ``n_ctx`` and the delegate budget."""
    return min(int(server_n_ctx), int(budget))
def n_ctx_doctor(server_n_ctx: int, delegate_limit: int) -> str:
    """Warn when unused server context is more than 1.5 times the delegate limit.
    A matching pair, or a server context at or under that multiple, returns no warning.
    """
    limit = int(delegate_limit)
    n_ctx = int(server_n_ctx)
    if limit > 0 and n_ctx > limit * 1.5:
        return (
            f"server n_ctx {n_ctx} is more than 1.5 times the delegate limit {limit}"
        )
    return ""
def detect_context_budget(
    project: Path | None = None,
    *,
    environ: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Return read-only detection state: ``enabled``, ``window``, ``threshold``, ``source``, ``line``."""
    env = os.environ if environ is None else environ
    threshold = small_window_threshold(env)
    window = _positive_int(env.get("CHAOS_ENGINE_CONTEXT_WINDOW"))
    source = "env" if window is not None else ""
    if window is None:
        window = _detect_from_host_config(project, env)
        if window is not None:
            source = "host-config"
    if window is None:
        window = _detect_from_loopback_props(env)
        if window is not None:
            source = "loopback"
    if window is None:
        return {
            "enabled": False,
            "window": None,
            "threshold": threshold,
            "source": "unknown",
            "line": "context-budget: off (unknown window; set CHAOS_ENGINE_CONTEXT_WINDOW)",
        }
    enabled = window < threshold
    state = "on" if enabled else "off"
    return {
        "enabled": enabled,
        "window": window,
        "threshold": threshold,
        "source": source,
        "line": f"context-budget: {state} (window {window}, source {source})",
    }
def effective_token_budget(
    budget_info: Mapping[str, object],
    environ: Mapping[str, str] | None = None,
) -> tuple[str, bool]:
    """Return ``(token_budget_mode, overridden)`` prioritizing explicit env over small-window."""
    env = os.environ if environ is None else environ
    raw = str(env.get("CHAOS_ENGINE_TOKEN_BUDGET") or "").strip().casefold().replace("_", "-")
    aliases = {"lean": "ultra-lean", "ultra": "ultra-lean", "default": "balanced"}
    if raw:
        normalized = aliases.get(raw, raw)
        if normalized in {"ultra-lean", "balanced", "deep"}:
            return normalized, True
    if budget_info.get("enabled"):
        compaction_reserve(int(budget_info.get("thinking_tokens") or 0))
        return "ultra-lean", False
    return "balanced", False
def protected_truth_block(identity_text: str) -> str:
    """Extract the verbatim Identity Truth anchor block from ``identity.md``."""
    start_marker = "<!-- CHAOSENGINE-IDENTITY-TRUTH:START -->"
    end_marker = "<!-- CHAOSENGINE-IDENTITY-TRUTH:END -->"
    start = identity_text.find(start_marker)
    end = identity_text.find(end_marker)
    if start != -1 and end != -1 and end >= start:
        return identity_text[start : end + len(end_marker)]
    return identity_text.strip()
def small_entry_bundle(
    installed_root: Path,
    budget_info: Mapping[str, object],
    retrieve_footer: str,
) -> str:
    """Compact entry bundle (<1,200 tokens) preserving exact safety blocks (#495 REQ-1)."""
    parts: list[str] = []
    try:
        from repo_layout import harness_root as _harness_root
    except ImportError:
        from runtime.repo_layout import harness_root as _harness_root
    identity_path = _harness_root(installed_root) / "identity.md"
    if not identity_path.is_file():
        identity_path = installed_root / "identity.md"
    if identity_path.is_file():
        parts.append(
            "<!-- identity.md -->\n"
            + protected_truth_block(identity_path.read_text(encoding="utf-8"))
            + "\n"
        )
    for relative in ("companions/ethics-card.md", "companions/micro-worker.md"):
        path = _harness_root(installed_root) / relative
        if not path.is_file():
            path = installed_root / relative
        if path.is_file():
            parts.append(f"<!-- {relative} -->\n{path.read_text(encoding='utf-8').strip()}\n")
    mode, overridden = effective_token_budget(budget_info)
    suffix = " (explicit CHAOS_ENGINE_TOKEN_BUDGET override)" if overridden else ""
    parts.append(str(budget_info.get("line") or "context-budget: on"))
    parts.append(f"Token budget: {mode}{suffix}")
    parts.append(retrieve_footer)
    return "\n".join(parts)
def entry_budget_footer(budget_info: Mapping[str, object]) -> list[str]:
    """Return standard footer lines for full entry output (#495 REQ-1)."""
    mode, overridden = effective_token_budget(budget_info)
    lines = [str(budget_info.get("line") or "context-budget: off")]
    if overridden:
        lines.append(f"Token budget: {mode} (explicit CHAOS_ENGINE_TOKEN_BUDGET override)")
    return lines
SOFT_PRODUCT_READS = 25
HARD_PRODUCT_READS = 50
TOPIC_LOAD_CAP = 5
_READ_TOOLS = frozenset({"read", "readfile", "readmanyfiles", "view", "grep", "ripgrep", "rg"})
_DISPATCH_TOOL = _LazyPattern(
    r"^(?:task|agent|spawn_agent|spawn_subagent|invoke_subagent|collaboration\.spawn_agent)$",
    re.IGNORECASE,
)
_FREE_DISPATCH = _LazyPattern(
    r"\bopencode(?:\.exe)?\b[^\n]{0,160}\brun\b|\bdispatch\.py\b",
    re.IGNORECASE,
)
_HELP_ONLY = _LazyPattern(r"\brun\s+(?:--help|-h)\b", re.IGNORECASE)
_RETRIEVE = _LazyPattern(
    r"(?:^|[\s;&|])[\w./\\-]*tool\.py\s+retrieve\b",
    re.IGNORECASE,
)
_SHELL_READ = _LazyPattern(r"(?:^|[;&|]\s*)(?:rg|grep)\b", re.IGNORECASE)
def _compact_tool(name: str) -> str:
    return "".join(char for char in str(name or "").casefold() if char.isalpha())
def _command_texts(tool_input: object, commands: tuple[str, ...]) -> tuple[str, ...]:
    found = [item for item in commands if isinstance(item, str) and item.strip()]
    if isinstance(tool_input, dict):
        for key in ("command", "cmd"):
            value = tool_input.get(key)
            if isinstance(value, str) and value.strip() and value not in found:
                found.append(value)
    return tuple(found)
def _is_retrieve(texts: tuple[str, ...]) -> bool:
    return any(_RETRIEVE.search(text) for text in texts)
def _is_dispatch(tool_name: str, texts: tuple[str, ...]) -> bool:
    if _DISPATCH_TOOL.match(str(tool_name or "").strip()):
        return True
    for text in texts:
        if _FREE_DISPATCH.search(text) and not _HELP_ONLY.search(text):
            return True
    return False
def _is_product_read(tool_name: str, texts: tuple[str, ...]) -> bool:
    if _compact_tool(tool_name) in _READ_TOOLS:
        return True
    return any(_SHELL_READ.search(text) for text in texts)
def _budget_line(limit: int) -> str:
    return (
        f"Product read budget: {limit} product reads before the first dispatch. "
        "Dispatch a scoped writer or consultant."
    )
def product_read_state_path(session_id: str) -> Path:
    key = hashlib.sha256(str(session_id or "").strip().encode("utf-8")).hexdigest()[:32]
    base = os.environ.get("TMPDIR") or os.environ.get("TEMP") or os.environ.get("TMP")
    if not base or not os.path.isabs(base):
        if os.name == "nt":
            local = os.environ.get("LOCALAPPDATA", "").strip()
            base = str(Path(local) / "Temp") if local else str(Path.cwd())
        else:
            base = str(Path("/", "tmp"))
    return Path(base) / "agent-session-ledger" / f"{key}.product-reads.json"
def _load_product_reads(session_id: str) -> dict[str, object]:
    path = product_read_state_path(session_id)
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        loaded = {}
    if not isinstance(loaded, dict):
        loaded = {}
    try:
        count = int(loaded.get("count") or 0)
    except (TypeError, ValueError):
        count = 0
    return {
        "count": count if count > 0 else 0,
        "warned": bool(loaded.get("warned")),
        "dispatched": bool(loaded.get("dispatched")),
    }
def _save_product_reads(session_id: str, state: Mapping[str, object]) -> None:
    path = product_read_state_path(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(state), separators=(",", ":")), encoding="utf-8")
_SESSION_MODE_REL = Path(".chaos-engine-state") / "session-mode.json"
def _budget_project_root(start: Path) -> Path:
    current = start.resolve()
    if current.is_file():
        current = current.parent
    for part_name in (".chaos-engine", ".chaos-engine-state"):
        if part_name in current.parts:
            idx = current.parts.index(part_name)
            if idx > 0:
                current = Path(*current.parts[:idx])
                break
    for candidate in (current, *current.parents):
        if (
            (candidate / ".chaos-engine").is_dir()
            or (candidate / ".chaos-engine-state").is_dir()
            or (candidate / ".git").exists()
        ):
            return candidate
    return current
def execution_mode(root: Path | str | None = None) -> str:
    """Return ``single`` (default) or ``orchestrated`` for *root*."""
    env_mode = os.environ.get("CHAOS_ENGINE_EXECUTION_MODE", "").strip().casefold()
    if env_mode in {"single", "orchestrated"}:
        return env_mode
    if root is None:
        return "single"
    project = _budget_project_root(Path(root))
    for base in (Path(root), project):
        mode_file = base / _SESSION_MODE_REL
        try:
            payload = json.loads(mode_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeError):
            payload = None
        if isinstance(payload, dict):
            raw = str(payload.get("mode") or "").strip().casefold()
            if raw in {"orchestrated", "orchestrate-only"}:
                return "orchestrated"
            if raw == "single":
                return "single"
    for base in (Path(root), project):
        for candidate in (base / ".chaos-engine.toml", base / ".chaos-engine" / "config.toml"):
            if not candidate.is_file():
                continue
            try:
                import tomllib
                with candidate.open("rb") as handle:
                    doc = tomllib.load(handle)
            except Exception:
                continue
            sec = doc.get("execution") if isinstance(doc, dict) else None
            if isinstance(sec, dict):
                raw = str(sec.get("mode") or "").strip().casefold()
                if raw in {"single", "orchestrated"}:
                    return raw
    return "single"
def _effective_mode(mode: str | None, root: Path | str | None) -> str:
    if mode is not None:
        normalized = str(mode).strip().casefold()
        if normalized in {"orchestrated", "orchestrate-only"}:
            return "orchestrated"
        if normalized == "single":
            return "single"
    return execution_mode(root)
def product_read_block_reason(
    session_id: str,
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...] = (),
    *,
    execution_mode: str | None = None,
    root: Path | str | None = None,
) -> str | None:
    """PreToolUse deny at 50 product reads in orchestrated mode. ``tool.py retrieve`` stays allowed."""
    if _effective_mode(execution_mode, root) != "orchestrated":
        return None
    if not str(session_id or "").strip():
        return None
    texts = _command_texts(tool_input, commands)
    if _is_retrieve(texts):
        return None
    state = _load_product_reads(session_id)
    if _is_dispatch(tool_name, texts):
        if not state["dispatched"]:
            state["dispatched"] = True
            _save_product_reads(session_id, state)
        return None
    if state["dispatched"] or not _is_product_read(tool_name, texts):
        return None
    count = state["count"]
    if isinstance(count, int) and count + 1 >= HARD_PRODUCT_READS:
        return _budget_line(HARD_PRODUCT_READS)
    return None
def product_read_post_note(
    session_id: str,
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...] = (),
    *,
    execution_mode: str | None = None,
    root: Path | str | None = None,
) -> str:
    """Count a finished product read in orchestrated mode. Warn once at 25, before the first dispatch."""
    if _effective_mode(execution_mode, root) != "orchestrated":
        return ""
    if not str(session_id or "").strip():
        return ""
    texts = _command_texts(tool_input, commands)
    if _is_retrieve(texts):
        return ""
    state = _load_product_reads(session_id)
    if _is_dispatch(tool_name, texts):
        state["dispatched"] = True
        _save_product_reads(session_id, state)
        return ""
    if state["dispatched"] or not _is_product_read(tool_name, texts):
        return ""
    count = state["count"] if isinstance(state["count"], int) else 0
    if count >= HARD_PRODUCT_READS:
        return ""
    count += 1
    state["count"] = count
    note = ""
    if count >= SOFT_PRODUCT_READS and not state["warned"]:
        state["warned"] = True
        note = _budget_line(SOFT_PRODUCT_READS)
    _save_product_reads(session_id, state)
    return note
def _topic_files(root: Path) -> list[Path]:
    bases: list[Path] = []
    memory_topics = root / ".memory" / "topics"
    if memory_topics.is_dir():
        bases.append(memory_topics)
    for memory_root in (root / "memory-v2", root / ".memory" / "memory-v2"):
        if not memory_root.is_dir():
            continue
        bases.extend(path for path in memory_root.rglob("topics") if path.is_dir())
    found: list[Path] = []
    seen: set[str] = set()
    for base in bases:
        for path in sorted(base.glob("*.md")):
            if path.name.casefold() in {"index.md", "readme.md"}:
                continue
            try:
                key = str(path.resolve())
            except OSError:
                key = str(path)
            if key in seen or not path.is_file():
                continue
            seen.add(key)
            found.append(path)
    return found
def _topic_title(path: Path, load: bool) -> str:
    if not load:
        return path.stem
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return path.stem
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            title = stripped.lstrip("#").strip()
            return title or path.stem
        if stripped:
            break
    return path.stem
def memory_session_note(root: Path) -> dict[str, object]:
    """List every topic title. Open at most TOPIC_LOAD_CAP topic files."""
    files = _topic_files(root)
    titles: list[str] = []
    loaded = 0
    for path in files:
        load = loaded < TOPIC_LOAD_CAP
        if load:
            loaded += 1
        titles.append(_topic_title(path, load))
    text = "Memory titles: " + ", ".join(titles) if titles else ""
    return {"text": text, "loaded": loaded, "listed": len(titles)}
TOPIC_CARD_CAP = 5
_COVERING_TEST = _LazyPattern(
    r"(?:^|[\s`'\"(])((?:[\w.-]+/)*test_[\w.-]+\.py)\b",
)
def session_memory_card(root: Path) -> dict[str, object]:
    """Session-start card: at most five topic titles, and no topic bodies."""
    files = _topic_files(root)[:TOPIC_CARD_CAP]
    titles = [_topic_title(path, True) for path in files]
    text = "Memory titles: " + ", ".join(titles) if titles else ""
    return {"text": text, "titles": titles, "listed": len(titles)}
DEFAULT_MICRO_BRIEF_CONTEXT = 65536
MICRO_BRIEF_MAX_FILES = 2
def micro_brief_budget(served_context: int | None = None) -> dict[str, int]:
    """Return canonical micro-brief limits shared across work-item, kanban, and dispatch."""
    budget = (
        int(served_context)
        if isinstance(served_context, int) and not isinstance(served_context, bool) and served_context > 0
        else DEFAULT_MICRO_BRIEF_CONTEXT
    )
    return {
        "context_budget": budget,
        "max_files": MICRO_BRIEF_MAX_FILES,
        "max_verify_commands": 1,
    }
def consultant_decision_rejection(decision: str, tests_root: Path | None = None) -> str | None:
    """Reject a consultant decision that does not name an existing covering test."""
    named = []
    seen: set[str] = set()
    for match in _COVERING_TEST.finditer(str(decision or "")):
        token = match.group(1).replace("\\", "/")
        if token not in seen:
            seen.add(token)
            named.append(token)
    if not named:
        return "consultant decision omitted covering tests"
    if tests_root is None:
        return None
    root = Path(tests_root)
    for token in named:
        path = root / token
        if not path.is_file():
            path = root / "tests" / token
        if not path.is_file():
            return f"consultant decision names a missing covering test: {token}"
    return None
def compaction_reserve(thinking_tokens: int = 0) -> dict:
    from runtime.cob_crush import compaction_budget
    return compaction_budget(thinking_tokens)
COMPACT_TRIGGER = 0.70
COMPACT_KEEP = 0.30
def compact_with_prefix(messages: list, summary: object) -> list:
    """Keep the startup prefix at index 0. Reject an empty standalone summary."""
    text = str(summary or "")
    if not text.strip():
        raise ValueError("empty compaction summary")
    if not messages:
        return [{"role": "system", "content": text}]
    return [messages[0], {"role": "system", "content": text}, *list(messages[1:])]
