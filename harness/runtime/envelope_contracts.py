"""Tolerant-in/strict-out envelopes, code_answers gate & KeyedLanes (#1059)."""
from __future__ import annotations
import dataclasses, json, math, os, re, stat, sys, threading, types
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar, Union, get_args, get_origin, get_type_hints
try:
    from runtime import atomic_io
except ImportError:
    import atomic_io  # type: ignore[no-redef]
T = TypeVar("T")
SENSITIVE_ENVELOPE_KEYS = frozenset({
    "identitytoken", "identity_token", "authorization", "proxy_authorization",
    "cookie", "set_cookie", "api_key", "x_api_key", "x_auth_token",
    "access_token", "refresh_token", "id_token", "session_token",
    "token", "secret", "client_secret", "password", "passwd", "private_key",
})
_AUTH_HEADER_RE = re.compile(r"(?i)\b(bearer|basic)\s+[^\s,;\"']+")
_URL_USERINFO_RE = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)[^/\s@?#]+@")
_MAX_STATE_BYTES = 4 * 1024 * 1024
DEFAULT_MAX_ATTEMPTS, DEFAULT_MAX_HOPS = 3, 8
class EnvelopeContractError(ValueError): ...
class NoAnswerError(EnvelopeContractError): ...
class CausationBudgetError(EnvelopeContractError): ...
def _valid_cap(val: Any, name: str) -> None:
    if val is None or isinstance(val, bool) or not isinstance(val, int) or val < 1:
        raise ValueError(f"{name} must be an integer >= 1 (never None)")
def _redact_string(val: str) -> str:
    return _URL_USERINFO_RE.sub(r"\1[REDACTED]@", _AUTH_HEADER_RE.sub(r"\1 [REDACTED]", val))
def strip_envelope_credentials(obj: Any) -> Any:
    if isinstance(obj, Mapping):
        return {k: strip_envelope_credentials(v) for k, v in obj.items() if str(k).casefold().replace("-", "_") not in SENSITIVE_ENVELOPE_KEYS}
    if isinstance(obj, list):
        return [strip_envelope_credentials(v) for v in obj]
    if isinstance(obj, tuple):
        return tuple(strip_envelope_credentials(v) for v in obj)
    if isinstance(obj, str):
        return _redact_string(obj)
    return obj
def _matches(val: Any, hint: Any) -> bool:
    if hint in (Any, object):
        return True
    orig, args = get_origin(hint), get_args(hint)
    if orig in (Union, types.UnionType):
        return any(_matches(val, a) for a in args)
    if hint is type(None):
        return val is None
    if hint is int:
        return isinstance(val, int) and not isinstance(val, bool)
    if hint is float:
        return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)
    if orig in (dict, Mapping):
        return isinstance(val, Mapping) and (len(args) != 2 or all(_matches(k, args[0]) and _matches(v, args[1]) for k, v in val.items()))
    if orig is list:
        return isinstance(val, list) and (len(args) != 1 or all(_matches(v, args[0]) for v in val))
    if orig is tuple:
        if not isinstance(val, tuple):
            return False
        if not args:
            return True
        if len(args) == 2 and args[1] is Ellipsis:
            return all(_matches(v, args[0]) for v in val)
        return len(val) == len(args) and all(_matches(v, a) for v, a in zip(val, args))
    if orig in (set, frozenset):
        return isinstance(val, orig) and (len(args) != 1 or all(_matches(v, args[0]) for v in val))
    if orig is Sequence:
        return not isinstance(val, (str, bytes, bytearray)) and isinstance(val, Sequence) and (len(args) != 1 or all(_matches(v, args[0]) for v in val))
    return isinstance(val, hint) if isinstance(hint, type) else True
def _allows_none(hint: Any) -> bool:
    return hint in (Any, type(None)) or (get_origin(hint) in (Union, types.UnionType) and type(None) in get_args(hint))
def read_tolerantly(cls: type[T], raw: Mapping[str, Any]) -> T:
    if not dataclasses.is_dataclass(cls) or not isinstance(raw, Mapping):
        raise EnvelopeContractError("read_tolerantly requires a dataclass type and mapping")
    hints, kw = get_type_hints(cls), {}
    for f in dataclasses.fields(cls):
        if not f.init:
            continue
        h = hints.get(f.name, Any)
        if f.name in raw:
            v = raw[f.name]
            if (v is None and not _allows_none(h)) or not _matches(v, h):
                raise EnvelopeContractError(f"{cls.__name__}.{f.name}: invalid value for {h}")
            kw[f.name] = v
        elif f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING:
            raise EnvelopeContractError(f"{cls.__name__}.{f.name}: missing required field")
    return cls(**kw)
def validate_strict_outbound(obj: T) -> T:
    if not dataclasses.is_dataclass(obj) or isinstance(obj, type):
        raise EnvelopeContractError("validate_strict_outbound requires a dataclass instance")
    cls, hints, fields = type(obj), get_type_hints(type(obj)), dataclasses.fields(type(obj))
    extra = set(getattr(obj, "__dict__", ())) - {f.name for f in fields}
    if extra:
        raise EnvelopeContractError(f"{cls.__name__}: unexpected fields {sorted(extra)}")
    for f in fields:
        if f.default is not dataclasses.MISSING and f.default is not None and not f.metadata.get("allow_default"):
            raise EnvelopeContractError(f"{cls.__name__}.{f.name}: implicit non-None default forbidden")
        v, h = getattr(obj, f.name), hints.get(f.name, Any)
        if (v is None and not _allows_none(h)) or not _matches(v, h):
            raise EnvelopeContractError(f"{cls.__name__}.{f.name}: invalid outbound value for {h}")
    return obj
def require_answer(value: Any, *, code_answers: bool, label: str = "handler", required_keys: Sequence[str] = (), require_code_completeness: bool = False) -> Any:
    if code_answers:
        if require_code_completeness or (isinstance(value, Mapping) and "completeness_signal" in value):
            sig = value.get("completeness_signal") if isinstance(value, Mapping) else None
            if not isinstance(sig, Mapping) or not sig:
                raise NoAnswerError(f"{label}: code_answers completeness_signal required")
        return value
    if value is None or (isinstance(value, str) and not value.strip()) or (isinstance(value, (Mapping, list, tuple, set)) and not value):
        raise NoAnswerError(f"{label}: empty answer")
    if required_keys:
        if not isinstance(value, Mapping):
            raise NoAnswerError(f"{label}: mapping required")
        for k in required_keys:
            v = value.get(k)
            if v is None or (isinstance(v, str) and not v.strip()):
                raise NoAnswerError(f"{label}: missing key {k!r}")
    return value
def check_causation_budget(envelope: Mapping[str, Any], *, max_hops: int = DEFAULT_MAX_HOPS) -> int:
    _valid_cap(max_hops, "max_hops")
    depth, chain = envelope.get("causation_depth", 0), envelope.get("causation_chain") or ()
    if isinstance(depth, bool) or not isinstance(depth, int) or depth < 0:
        raise CausationBudgetError(f"invalid causation_depth={depth!r}")
    if isinstance(chain, (str, bytes)) or not isinstance(chain, Sequence):
        raise CausationBudgetError("causation_chain must be a sequence")
    seen: set[str] = set()
    for node in chain:
        key = str(node)
        if key in seen:
            raise CausationBudgetError(f"causation cycle on {key}")
        seen.add(key)
    for k in ("event_id", "source"):
        if envelope.get(k) is not None and str(envelope[k]) in seen:
            raise CausationBudgetError(f"causation cycle on {envelope[k]}")
    if depth >= max_hops:
        raise CausationBudgetError(f"causation_depth={depth} >= max_hops={max_hops}")
    return depth + 1
def quarantine_event(path: Path | str, envelope: Mapping[str, Any], *, reason: str, attempts: int, max_attempts: int = DEFAULT_MAX_ATTEMPTS) -> dict[str, Any]:
    _valid_cap(max_attempts, "max_attempts")
    rec = {
        "quarantined_at": datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"),
        "reason": str(reason), "attempts": int(attempts), "max_attempts": max_attempts,
        "envelope": strip_envelope_credentials(dict(envelope)),
    }
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(rec, sort_keys=True, separators=(",", ":")) + "\n"
    raw = line.encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with atomic_io.file_lock(p):
        if p.is_symlink() or getattr(p, "is_junction", lambda: False)():
            raise OSError(f"refusing symlink quarantine path: {p}")
        fd = os.open(str(p), flags, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError(f"refusing non-regular quarantine path: {p}")
            view = memoryview(raw)
            written = 0
            while written < len(raw):
                written += os.write(fd, view[written:])
            os.fsync(fd)
        finally:
            os.close(fd)
    return rec
class KeyedLanes:
    """Thread-safe FIFO-per-key lanes with durable bounded attempts."""
    def __init__(self, max_in_flight: int = 64, *, max_attempts: int = DEFAULT_MAX_ATTEMPTS, attempts_path: Path | str | None = None) -> None:
        _valid_cap(max_in_flight, "max_in_flight")
        _valid_cap(max_attempts, "max_attempts")
        self._sem, self._guard = threading.Semaphore(max_in_flight), threading.Lock()
        self._locks: dict[str, threading.Lock] = {}
        self._lock_refs: dict[str, int] = {}
        self._max, self._path = max_attempts, (Path(attempts_path) if attempts_path is not None else None)
        data: Any = {}
        if self._path is not None and self._path.is_file():
            with atomic_io.file_lock(self._path):
                try:
                    data = json.loads(atomic_io.read_regular_file(self._path, limit=_MAX_STATE_BYTES).decode("utf-8"))
                except (OSError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
                    data = {}
        self._attempts: dict[str, int] = {}
        if isinstance(data, dict):
            for k, v in data.items():
                if not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v):
                    self._attempts[str(k)] = int(v)
    def _save(self) -> None:
        if self._path is not None:
            with atomic_io.file_lock(self._path):
                atomic_io.atomic_write_json(self._path, self._attempts, sort_keys=True)
    def submit(self, key: str, event_id: str, fn: Callable[[], T], *, quarantine_path: Path | str | None = None, envelope: Mapping[str, Any] | None = None) -> T:
        with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._locks[key] = lock
            self._lock_refs[key] = self._lock_refs.get(key, 0) + 1
        slot = f"{key}\x00{event_id}"
        try:
            with lock, self._sem:
                with self._guard:
                    n = self._attempts[slot] = self._attempts.get(slot, 0) + 1
                    self._save()
                if n > self._max:
                    if quarantine_path is not None:
                        quarantine_event(quarantine_path, envelope or {"key": key, "event_id": event_id}, reason="max_attempts_exceeded", attempts=n, max_attempts=self._max)
                    raise EnvelopeContractError(f"{key}:{event_id} exceeded max_attempts={self._max}")
                try:
                    res = fn()
                except Exception as exc:
                    if n >= self._max and quarantine_path is not None:
                        quarantine_event(quarantine_path, envelope or {"key": key, "event_id": event_id}, reason=f"{type(exc).__name__}: {exc}", attempts=n, max_attempts=self._max)
                    raise
                with self._guard:
                    self._attempts.pop(slot, None)
                    self._save()
                return res
        finally:
            with self._guard:
                refs = self._lock_refs.get(key, 1) - 1
                if refs <= 0:
                    self._lock_refs.pop(key, None)
                    self._locks.pop(key, None)
                else:
                    self._lock_refs[key] = refs
def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] != ["strip"]:
        print("usage: tool.py envelope strip [json]", file=sys.stderr)
        return 2
    raw = args[1] if len(args) > 1 else sys.stdin.read()
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"invalid JSON: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(strip_envelope_credentials(parsed), sort_keys=True))
    return 0
