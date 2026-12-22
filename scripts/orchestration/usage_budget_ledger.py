"""Monotonic child-propagated UsageLimits ledger (#17485, #11480)."""
from __future__ import annotations
from dataclasses import dataclass, field, replace
from typing import Any

_DIMS = {
    "request_limit": "requests_used",
    "tool_calls_limit": "tool_calls_used",
    "total_tokens_limit": "total_tokens_used",
    "cost_limit": "cost_used",
    "unmeasured_requests_limit": "unmeasured_requests_used",
}


@dataclass(frozen=True)
class UsageLimits:
    """Quota envelope propagated monotonically from parent to child subagents."""
    request_limit: int | None = None
    tool_calls_limit: int | None = None
    total_tokens_limit: int | None = None
    cost_limit: float | None = None
    unmeasured_requests_limit: int | None = None

    def __post_init__(self) -> None:
        for k in _DIMS:
            val = getattr(self, k)
            if val is not None and val < 0:
                raise ValueError(f"{k} must be >= 0")


@dataclass(frozen=True)
class ModelResponseRecord:
    """Usage and partial-response payload for one model/tool step."""
    agent_id: str
    requests: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0
    cache_write_tokens: int = 0
    verified_file_edits: int = 0
    prefix_invalidation_events: int = 0
    total_tokens: int | None = None
    cost: float = 0.0
    unmeasured_requests: int = 0
    partial: bool = False
    content: Any = None

    def resolved_tokens(self) -> int:
        return self.total_tokens if self.total_tokens is not None else self.input_tokens + self.output_tokens


class UsageExceededError(RuntimeError):
    """Raised when usage crosses a limit; preserves partial ModelResponse records (#11480)."""

    def __init__(self, dimension: str, limit: int | float, attempted: int | float, partial_records: tuple[ModelResponseRecord, ...]) -> None:
        super().__init__(f"{dimension} exceeded: {attempted} > {limit}")
        self.dimension, self.limit, self.attempted, self.partial_records = dimension, limit, attempted, partial_records


def _clamp(child_val: int | float | None, rem: int | float | None) -> int | float | None:
    if rem is None:
        return child_val
    return rem if child_val is None else min(child_val, rem)


@dataclass
class UsageBudgetLedger:
    """Shared parent-linked usage ledger preventing child budget escapes (#17485)."""
    limits: UsageLimits
    agent_id: str = "root"
    parent: UsageBudgetLedger | None = None
    requests_used: int = 0
    tool_calls_used: int = 0
    total_tokens_used: int = 0
    cost_used: float = 0.0
    unmeasured_requests_used: int = 0
    committed_records: list[ModelResponseRecord] = field(default_factory=list)
    partial_records: list[ModelResponseRecord] = field(default_factory=list)

    def _used_for(self, dim: str) -> int | float:
        return getattr(self, _DIMS[dim])

    def remaining(self) -> dict[str, int | float | None]:
        rem = {
            k: (None if getattr(self.limits, k) is None else max(0, getattr(self.limits, k) - self._used_for(k)))
            for k in _DIMS
        }
        if self.parent is None:
            return rem
        parent_rem = self.parent.remaining()
        return {k: _clamp(rem[k], parent_rem[k]) for k in _DIMS}

    def spawn_child(self, child_id: str, requested_limits: UsageLimits | None = None) -> UsageBudgetLedger:
        """Create a child ledger linked to self with monotonically clamped limits (#17485)."""
        if not child_id:
            raise ValueError("child_id must be non-empty")
        rem, req = self.remaining(), requested_limits or UsageLimits()
        effective = UsageLimits(**{k: _clamp(getattr(req, k), rem[k]) for k in _DIMS})  # type: ignore[arg-type]
        return UsageBudgetLedger(limits=effective, agent_id=child_id, parent=self)

    def _chain(self) -> list[UsageBudgetLedger]:
        out, node = [], self
        while node is not None:
            out.append(node)
            node = node.parent
        return out

    def _deltas(self, rec: ModelResponseRecord) -> dict[str, int | float]:
        return {
            "request_limit": rec.requests,
            "tool_calls_limit": rec.tool_calls,
            "total_tokens_limit": rec.resolved_tokens(),
            "cost_limit": rec.cost,
            "unmeasured_requests_limit": rec.unmeasured_requests,
        }

    def record_usage(self, record: ModelResponseRecord) -> None:
        """Charge usage against self and all ancestors; preserve partial on exceed (#11480)."""
        deltas, chain = self._deltas(record), self._chain()
        for ledger in chain:
            for dim, delta in deltas.items():
                limit = getattr(ledger.limits, dim)
                proj = ledger._used_for(dim) + delta
                if limit is not None and proj > limit:
                    partial = replace(record, total_tokens=deltas["total_tokens_limit"], partial=True)
                    for anc in chain:
                        anc.partial_records.append(partial)
                    raise UsageExceededError(dim, limit, proj, tuple(self.partial_records))
        for ledger in chain:
            ledger.requests_used += record.requests
            ledger.tool_calls_used += record.tool_calls
            ledger.total_tokens_used += int(deltas["total_tokens_limit"])
            ledger.cost_used += record.cost
            ledger.unmeasured_requests_used += record.unmeasured_requests
            ledger.committed_records.append(record)

    def all_records(self) -> tuple[ModelResponseRecord, ...]:
        """Return committed records plus preserved partial records."""
        return tuple(self.committed_records) + tuple(self.partial_records)

    def efficiency_metrics(self, *, waste_taxonomy: dict[str, int] | None = None) -> dict[str, Any]:
        """Compute cache_hit_ratio, effective_cost_tokens & tokens_per_verified_edit."""
        in_tok = sum(r.input_tokens for r in self.committed_records)
        cached = sum(r.cached_input_tokens for r in self.committed_records)
        writes = sum(r.cache_write_tokens for r in self.committed_records)
        out_tok = sum(r.output_tokens for r in self.committed_records)
        edits = sum(r.verified_file_edits for r in self.committed_records)
        inv = sum(r.prefix_invalidation_events for r in self.committed_records)
        uncached = max(0, in_tok - cached - writes)
        eff = round(0.10 * cached + 1.25 * writes + 1.00 * uncached + 4.00 * out_tok, 2)
        return {
            "cache_hit_ratio": round(min(1.0, max(0.0, cached / max(in_tok, 1))), 4),
            "effective_cost_tokens": eff,
            "tokens_per_verified_edit": round(eff / max(edits, 1), 2),
            "prefix_invalidation_events": inv,
            "waste_taxonomy": dict(waste_taxonomy or {"duplicate_file_reads": 0, "unreferenced_rag_chunks": 0, "retry_loop_turns": 0, "post_compaction_refetches": 0}),
        }
