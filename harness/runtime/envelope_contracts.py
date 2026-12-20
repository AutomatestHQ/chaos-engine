"""Tolerant-in/strict-out envelopes, code_answers gate & KeyedLanes (#1059)."""
from __future__ import annotations
import dataclasses, json, threading, types
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar, Union, get_args, get_origin, get_type_hints

T = TypeVar("T")
SENSITIVE_ENVELOPE_KEYS = frozenset({"identitytoken", "authorization", "cookie", "api_key", "access_token", "x_api_key"})
DEFAULT_MAX_ATTEMPTS, DEFAULT_MAX_HOPS = 3, 8

class EnvelopeContractError(ValueError): ...
class NoAnswerError(EnvelopeContractError): ...
class CausationBudgetError(EnvelopeContractError): ...

def _valid_cap(val: Any, name: str) -> None:
    if val is None or isinstance(val, bool) or not isinstance(val, int) or val < 1:
        raise ValueError(f"{name} must be an integer >= 1 (never None)")

def strip_envelope_credentials(obj: Any) -> Any:
    if isinstance(obj, Mapping):
        return {k: strip_envelope_credentials(v) for k, v in obj.items() if str(k).casefold().replace("-", "_") not in SENSITIVE_ENVELOPE_KEYS}
    if isinstance(obj, list):
        return [strip_envelope_credentials(v) for v in obj]
    if isinstance(obj, tuple):
        return tuple(strip_envelope_credentials(v) for v in obj)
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
        return isinstance(val, (int, float)) and not isinstance(val, bool)
    if orig in (dict, Mapping):
        return isinstance(val, Mapping) and (len(args) != 2 or all(_matches(k, args[0]) and _matches(v, args[1]) for k, v in val.items()))
    if orig in (list, tuple, set, frozenset, Sequence):
        return not isinstance(val, (str, bytes, bytearray)) and isinstance(val, (list, tuple, set, frozenset)) and (len(args) != 1 or all(_matches(v, args[0]) for v in val))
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

def require_answer(value: Any, *, code_answers: bool, label: str = "handler", required_keys: Sequence[str] = ()) -> Any:
    if code_answers:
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
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, sort_keys=True, separators=(",", ":")) + "\n")
    return rec

class KeyedLanes:
    """Thread-safe FIFO-per-key lanes with durable bounded attempts."""
    def __init__(self, max_in_flight: int = 64, *, max_attempts: int = DEFAULT_MAX_ATTEMPTS, attempts_path: Path | str | None = None) -> None:
        _valid_cap(max_in_flight, "max_in_flight")
        _valid_cap(max_attempts, "max_attempts")
        self._sem, self._guard, self._locks = threading.Semaphore(max_in_flight), threading.Lock(), {}
        self._max, self._path = max_attempts, (Path(attempts_path) if attempts_path is not None else None)
        data = json.loads(self._path.read_text(encoding="utf-8")) if self._path and self._path.is_file() else {}
        self._attempts: dict[str, int] = {str(k): int(v) for k, v in data.items()} if isinstance(data, dict) else {}

    def _save(self) -> None:
        if self._path is not None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._attempts, sort_keys=True), encoding="utf-8")

    def submit(self, key: str, event_id: str, fn: Callable[[], T], *, quarantine_path: Path | str | None = None, envelope: Mapping[str, Any] | None = None) -> T:
        with self._guard:
            lock = self._locks.setdefault(key, threading.Lock())
        slot = f"{key}\x00{event_id}"
        with self._sem, lock:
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


def main(argv: list[str] | None = None) -> int:
    import json, sys
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] != ["strip"]:
        print("usage: tool.py envelope strip [json]", file=sys.stderr)
        return 2
    raw = args[1] if len(args) > 1 else sys.stdin.read()
    print(json.dumps(strip_envelope_credentials(json.loads(raw)), sort_keys=True))
    return 0
