"""Deterministic 5-pattern stuck-loop detector with edit-test progress exemption."""
from __future__ import annotations
import json
from dataclasses import asdict, dataclass
from typing import Any, Sequence


@dataclass(frozen=True)
class StuckThresholds:
    """Losslessly serializable thresholds for stuck-loop detection (#6242)."""
    identical_repeat_limit: int = 3
    error_streak_limit: int = 3
    max_recovery_nudges: int = 1
    monologue_limit: int = 3
    ping_pong_cycles: int = 2
    condensation_stall_limit: int = 2
    exempt_monotonic_edit_test: bool = True

    def __post_init__(self) -> None:
        for k in ("identical_repeat_limit", "error_streak_limit", "monologue_limit", "ping_pong_cycles", "condensation_stall_limit"):
            if getattr(self, k) < 1:
                raise ValueError(f"{k} must be >= 1")
        if self.max_recovery_nudges < 0:
            raise ValueError("max_recovery_nudges must be >= 0")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> StuckThresholds:
        return cls(
            int(d["identical_repeat_limit"]), int(d["error_streak_limit"]), int(d["max_recovery_nudges"]),
            int(d["monologue_limit"]), int(d["ping_pong_cycles"]), int(d["condensation_stall_limit"]),
            bool(d["exempt_monotonic_edit_test"]),
        )

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True)

    @classmethod
    def from_json(cls, raw: str) -> StuckThresholds:
        return cls.from_dict(json.loads(raw))


@dataclass(frozen=True)
class EventRecord:
    """Append-only execution event evaluated by StuckLoopDetector."""
    kind: str
    action: str = ""
    observation_hash: str = ""
    error_class: str = ""
    tool_calls: int = 0
    diff_hash: str = ""
    failing_assertions: int | None = None
    step_index: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> EventRecord:
        return cls(**d)


@dataclass(frozen=True)
class StuckVerdict:
    """Deterministic outcome of evaluating trailing events."""
    stuck: bool
    decision: str
    pattern: str | None = None
    reason: str = ""
    exempted: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _is_monologue(ev: EventRecord) -> bool:
    return ev.kind in ("message", "assistant", "monologue") and ev.tool_calls == 0


def _is_productive(ev: EventRecord) -> bool:
    return not _is_monologue(ev) and not ev.error_class and ev.kind != "condensation"


def _is_edit_test_progress(window: Sequence[EventRecord]) -> bool:
    diffs = [e.diff_hash for e in window if e.diff_hash]
    fails = [e.failing_assertions for e in window if e.failing_assertions is not None]
    if len(diffs) < 2 or len(fails) < 2:
        return False
    return all(a != b for a, b in zip(diffs, diffs[1:])) and all(a > b for a, b in zip(fails, fails[1:]))


def _condensation_stalled(events: Sequence[EventRecord], limit: int) -> bool:
    idxs = [i for i, e in enumerate(events) if e.kind == "condensation"]
    if len(idxs) < limit:
        return False
    tail = idxs[-limit:]
    for a, b in zip(tail, tail[1:]):
        ea, eb = events[a], events[b]
        if ea.step_index is not None and eb.step_index is not None and eb.step_index > ea.step_index:
            return False
        if any(_is_productive(e) for e in events[a + 1 : b]):
            return False
    return not any(_is_productive(e) for e in events[tail[-1] + 1 :])


def detect_stuck(events: Sequence[EventRecord], thresholds: StuckThresholds | None = None, *, nudges_used: int = 0) -> StuckVerdict:
    """Evaluate trailing EventRecords against the 5 stuck-loop patterns."""
    cfg = thresholds or StuckThresholds()
    if not events:
        return StuckVerdict(False, "continue")
    if _condensation_stalled(events, cfg.condensation_stall_limit):
        return StuckVerdict(True, "halt", "condensation_loop", "repeated condensation without progress")
    if len(events) >= cfg.monologue_limit and all(_is_monologue(e) for e in events[-cfg.monologue_limit :]):
        return StuckVerdict(True, "halt", "monologue_stall", f"{cfg.monologue_limit} zero-tool monologues")
    last = events[-1]
    if last.error_class and last.action:
        streak = 0
        for e in reversed(events):
            if e.action != last.action or e.error_class != last.error_class:
                break
            streak += 1
        if streak >= cfg.error_streak_limit:
            if cfg.exempt_monotonic_edit_test and _is_edit_test_progress(events[-streak:]):
                return StuckVerdict(False, "continue", exempted=True)
            if nudges_used < cfg.max_recovery_nudges and streak == cfg.error_streak_limit:
                return StuckVerdict(False, "nudge", "error_streak", f"nudge for {last.action}/{last.error_class}")
            return StuckVerdict(True, "halt", "error_streak", f"error streak {streak} for {last.action}/{last.error_class}")
    if len(events) >= cfg.identical_repeat_limit and last.action and last.kind != "condensation":
        tail = events[-cfg.identical_repeat_limit :]
        if all(e.kind != "condensation" and e.action == last.action and e.observation_hash == last.observation_hash for e in tail):
            if cfg.exempt_monotonic_edit_test and _is_edit_test_progress(tail):
                return StuckVerdict(False, "continue", exempted=True)
            return StuckVerdict(True, "halt", "identical_repeat", f"{cfg.identical_repeat_limit} identical ({last.action})")
    span = cfg.ping_pong_cycles * 2
    if len(events) >= span:
        tail = events[-span:]
        if all(e.action and e.kind != "condensation" for e in tail):
            sa, sb = (tail[0].action, tail[0].observation_hash), (tail[1].action, tail[1].observation_hash)
            aa, ab = tail[0].action, tail[1].action
            sig_pp = sa != sb and all((e.action, e.observation_hash) == (sa if i % 2 == 0 else sb) for i, e in enumerate(tail))
            act_pp = aa != ab and all(e.action == (aa if i % 2 == 0 else ab) for i, e in enumerate(tail))
            if sig_pp or act_pp:
                if cfg.exempt_monotonic_edit_test and _is_edit_test_progress(tail):
                    return StuckVerdict(False, "continue", exempted=True)
                return StuckVerdict(True, "halt", "ping_pong", f"A-B-A-B oscillation {aa}/{ab}")
    return StuckVerdict(False, "continue")


class StuckLoopDetector:
    """Stateful evaluator that tracks per-streak recovery nudges."""

    def __init__(self, thresholds: StuckThresholds | None = None) -> None:
        self.thresholds = thresholds or StuckThresholds()
        self._nudges: dict[tuple[str, str], int] = {}

    def evaluate(self, events: Sequence[EventRecord]) -> StuckVerdict:
        key = (events[-1].action, events[-1].error_class) if events and events[-1].error_class else None
        if key is None:
            self._nudges.clear()
            return detect_stuck(events, self.thresholds, nudges_used=0)
        used = self._nudges.get(key, 0)
        verdict = detect_stuck(events, self.thresholds, nudges_used=used)
        if verdict.decision == "nudge":
            self._nudges[key] = used + 1
        return verdict
