"""Routing-preserving context condenser pipeline (#7506)."""
from __future__ import annotations
import hashlib
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Callable, Sequence
from urllib.parse import urlparse

_FIREWALLED_HOSTS = frozenset({"app.all-hands.dev", "api.lmnr.ai"})


class RouteViolationError(ValueError):
    """Raised when condensation attempts to mutate or leak a pinned privacy route."""


@dataclass(frozen=True)
class RoutingProfile:
    """Immutable caller routing profile pinned across condensation passes (#7506)."""
    profile_id: str
    provider: str
    endpoint: str
    privacy_tier: str
    model: str = ""

    def __post_init__(self) -> None:
        if self.privacy_tier not in ("local_private", "cloud"):
            raise ValueError(f"invalid privacy_tier: {self.privacy_tier}")
        host = (urlparse(self.endpoint).hostname or "").lower()
        if host in _FIREWALLED_HOSTS:
            raise RouteViolationError(f"firewalled endpoint refused: {host}")
        if self.privacy_tier == "local_private" and host not in ("", "localhost", "127.0.0.1", "::1"):
            raise RouteViolationError(f"local_private route cannot target external host {host}")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> RoutingProfile:
        return cls(str(d["profile_id"]), str(d["provider"]), str(d["endpoint"]), str(d["privacy_tier"]), str(d.get("model", "")))


@dataclass(frozen=True)
class ContextEvent:
    """Structured context event processed by PipelineCondenser."""
    event_id: str
    role: str
    kind: str
    content: str
    resource_key: str = ""
    content_hash: str = ""
    has_screenshot: bool = False
    turn_index: int = 0

    def resolved_hash(self) -> str:
        return self.content_hash or hashlib.sha256(self.content.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class CondenseResult:
    """Output of PipelineCondenser with preserved routing proof."""
    events: tuple[ContextEvent, ...]
    pinned_route: RoutingProfile
    deduped_reads: int = 0
    pruned_screenshots: int = 0
    summarized_count: int = 0
    routing_preserved: bool = True


class ReadDedupeStage:
    """Keep only the latest full file_read per resource_key."""

    def apply(self, events: Sequence[ContextEvent]) -> tuple[list[ContextEvent], int]:
        latest = {ev.resource_key: i for i, ev in enumerate(events) if ev.kind == "file_read" and ev.resource_key}
        kept, deduped = [], 0
        for i, ev in enumerate(events):
            if ev.kind == "file_read" and ev.resource_key and latest.get(ev.resource_key) != i:
                deduped += 1
            else:
                kept.append(ev)
        return kept, deduped


class ScreenshotPruneStage:
    """Retain only the newest keep_recent screenshots."""

    def __init__(self, keep_recent: int = 1) -> None:
        if keep_recent < 0:
            raise ValueError("keep_recent must be >= 0")
        self.keep_recent = keep_recent

    def apply(self, events: Sequence[ContextEvent]) -> tuple[list[ContextEvent], int]:
        shots = [i for i, ev in enumerate(events) if ev.kind == "screenshot" or ev.has_screenshot]
        keep = set(shots[-self.keep_recent :]) if self.keep_recent else set()
        out, pruned = [], 0
        for i, ev in enumerate(events):
            if i in shots and i not in keep:
                pruned += 1
                out.append(replace(ev, content="[screenshot pruned]", has_screenshot=False))
            else:
                out.append(ev)
        return out, pruned


SummarizerFn = Callable[[Sequence[ContextEvent], RoutingProfile], str]


class LLMSummarizeStage:
    """Optional summarization stage preserving caller's pinned RoutingProfile."""

    def __init__(self, summarizer: SummarizerFn | None = None, *, trigger_count: int = 12, keep_tail: int = 4) -> None:
        if trigger_count < 1 or keep_tail < 0:
            raise ValueError("invalid trigger_count or keep_tail")
        self.summarizer, self.trigger_count, self.keep_tail = summarizer, trigger_count, keep_tail

    def apply(self, events: Sequence[ContextEvent], *, pinned_route: RoutingProfile, stage_route: RoutingProfile | None = None) -> tuple[list[ContextEvent], int]:
        if stage_route is not None and stage_route != pinned_route:
            raise RouteViolationError(f"condenser route drift: {stage_route.profile_id} != {pinned_route.profile_id}")
        if self.summarizer is None or len(events) <= self.trigger_count:
            return list(events), 0
        cutoff = max(0, len(events) - self.keep_tail)
        head, tail = list(events[:cutoff]), list(events[cutoff:])
        if not head:
            return list(events), 0
        summary_ev = ContextEvent(f"summary-{head[0].turn_index}-{head[-1].turn_index}", "system", "summary", self.summarizer(head, pinned_route), turn_index=head[-1].turn_index)
        return [summary_ev, *tail], len(head)


@dataclass
class PipelineCondenser:
    """Chain deterministic read-dedupe + screenshot-prune before optional LLM summary."""
    read_dedupe: ReadDedupeStage = field(default_factory=ReadDedupeStage)
    screenshot_prune: ScreenshotPruneStage = field(default_factory=ScreenshotPruneStage)
    llm_summarize: LLMSummarizeStage = field(default_factory=LLMSummarizeStage)

    def condense(self, events: Sequence[ContextEvent], *, pinned_route: RoutingProfile, stage_route: RoutingProfile | None = None) -> CondenseResult:
        if stage_route is not None and stage_route != pinned_route:
            raise RouteViolationError("cannot switch caller privacy route during condensation")
        cur, deduped = self.read_dedupe.apply(events)
        cur, pruned = self.screenshot_prune.apply(cur)
        cur, summarized = self.llm_summarize.apply(cur, pinned_route=pinned_route, stage_route=stage_route)
        return CondenseResult(tuple(cur), pinned_route, deduped, pruned, summarized, True)
