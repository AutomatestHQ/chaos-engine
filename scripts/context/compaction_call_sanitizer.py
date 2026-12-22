"""Compaction-before-dangling-tool-call sanitizer (CVE-2026-142786)."""
from __future__ import annotations
from copy import deepcopy
from typing import Any, Collection, Sequence


class CompactionOrderViolationError(ValueError):
    """Raised when post-compaction history still holds dangling or unapproved calls."""


def _is_client(msg: dict[str, Any]) -> bool:
    return msg.get("role") == "user" or msg.get("source") == "client"


def compact_history(messages: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Run compaction part-pruning first, dropping pre-compaction turns and compaction parts."""
    last_idx = max((i for i, m in enumerate(messages) if m.get("kind") == "compaction" or any(p.get("type") == "compaction" for p in m.get("parts") or ())), default=-1)
    compacted: list[dict[str, Any]] = []
    for msg in messages[max(0, last_idx) :]:
        copied = deepcopy(msg)
        if copied.get("kind") == "compaction":
            if copied.get("summary"):
                compacted.append({"role": "system", "parts": [{"type": "text", "text": str(copied["summary"])}]})
            continue
        if "parts" in copied:
            kept = []
            for p in copied["parts"]:
                if p.get("type") == "compaction":
                    if p.get("summary"):
                        kept.append({"type": "text", "text": str(p["summary"])})
                    continue
                kept.append(p)
            if not kept:
                continue
            copied["parts"] = kept
        compacted.append(copied)
    return compacted


def strip_dangling_and_unleased_tool_calls(
    messages: Sequence[dict[str, Any]],
    *,
    approved_tools: Collection[str] | None = None,
    leased_call_ids: Collection[str] | None = None,
) -> list[dict[str, Any]]:
    """Strip client-submitted, unapproved, unleased, dangling calls and orphan results."""
    approved = set(approved_tools) if approved_tools is not None else None
    leased = set(leased_call_ids) if leased_call_ids is not None else None
    calls, results = set(), set()
    for msg in messages:
        client = _is_client(msg)
        for p in msg.get("parts") or ():
            pt, cid = p.get("type"), str(p.get("call_id", ""))
            if pt == "tool_call" and cid and not client:
                if (approved is None or str(p.get("name", "")) in approved) and (leased is None or cid in leased):
                    calls.add(cid)
            elif pt == "tool_result" and cid:
                results.add(cid)
    paired = calls & results
    cleaned: list[dict[str, Any]] = []
    for msg in messages:
        copied = deepcopy(msg)
        if "parts" not in copied:
            cleaned.append(copied)
            continue
        client = _is_client(copied)
        kept = [
            p for p in copied["parts"]
            if (p.get("type") == "tool_call" and not client and str(p.get("call_id", "")) in paired)
            or (p.get("type") == "tool_result" and str(p.get("call_id", "")) in paired)
            or p.get("type") not in ("tool_call", "tool_result")
        ]
        if kept:
            copied["parts"] = kept
            cleaned.append(copied)
    return cleaned


def sanitize_compacted_history(
    messages: Sequence[dict[str, Any]],
    *,
    approved_tools: Collection[str] | None = None,
    leased_call_ids: Collection[str] | None = None,
) -> list[dict[str, Any]]:
    """Enforce CVE-2026-142786 invariant: strip_dangling_and_unleased_tool_calls(compact_history(messages))."""
    sanitized = strip_dangling_and_unleased_tool_calls(
        compact_history(messages),
        approved_tools=approved_tools,
        leased_call_ids=leased_call_ids,
    )
    verify_sanitized_history(sanitized, approved_tools=approved_tools, leased_call_ids=leased_call_ids)
    return sanitized


def verify_sanitized_history(
    messages: Sequence[dict[str, Any]],
    *,
    approved_tools: Collection[str] | None = None,
    leased_call_ids: Collection[str] | None = None,
) -> None:
    """Fail closed if any compaction part, client tool_call, or unpaired call/result remains."""
    approved = set(approved_tools) if approved_tools is not None else None
    leased = set(leased_call_ids) if leased_call_ids is not None else None
    calls, results = set(), set()
    for msg in messages:
        client = _is_client(msg)
        if msg.get("kind") == "compaction":
            raise CompactionOrderViolationError("unpruned compaction message")
        for p in msg.get("parts") or ():
            pt, cid = p.get("type"), str(p.get("call_id", ""))
            if pt == "compaction":
                raise CompactionOrderViolationError("unpruned compaction part")
            if pt == "tool_call":
                if client:
                    raise CompactionOrderViolationError(f"client tool_call survived: {cid}")
                if approved is not None and str(p.get("name", "")) not in approved:
                    raise CompactionOrderViolationError(f"unapproved tool_call survived: {cid}")
                if leased is not None and cid not in leased:
                    raise CompactionOrderViolationError(f"unleased tool_call survived: {cid}")
                calls.add(cid)
            elif pt == "tool_result":
                results.add(cid)
    if calls != results:
        raise CompactionOrderViolationError(f"dangling/orphan tool calls: {calls ^ results}")
