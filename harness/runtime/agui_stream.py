"""Zero-dep AG-UI 1.0/1.1 NDJSON projector, O(n) compactor, orphan closer & turn coordinator."""
from __future__ import annotations
import argparse, copy, json, os, sys, threading, time
from pathlib import Path
from typing import Any
from runtime import atomic_io
PROTO_MEDIA_TYPE = "application/vnd.ag-ui.event+proto"
NDJSON_MEDIA_TYPE = "application/x-ndjson"
PROTOCOL_VERSION = "1.0"
PRESERVE_NULL_KEYS = frozenset({"state", "delta", "content", "metadata", "arguments", "value"})
REASONING_ENCRYPTED_TYPES = frozenset({"anthropic.redacted_thinking", "openai.encrypted_content", "google.thought_signature"})
_COMPACT_MAP = {"TEXT_MESSAGE_CONTENT": ("messageId", "delta"), "TOOL_CALL_ARGS": ("toolCallId", "delta"), "REASONING_MESSAGE_CONTENT": ("messageId", "delta")}
DEFAULT_HITL_TTL_SEC = 7200
MAX_NDJSON_LINE_BYTES = 16 * 1024 * 1024
_STEAL_LOCK = threading.Lock()
def _reject_json_constant(token: str) -> None:
    raise ValueError(f"non-standard JSON constant {token!r} not allowed")
def _loads_strict(raw: str) -> Any:
    return json.loads(raw, parse_constant=_reject_json_constant)
def _array_index(seg: str, *, allow_append: bool = False, length: int | None = None, allow_eq: bool = False) -> int | str:
    if allow_append and seg == "-":
        return "-"
    if not seg or not seg.isascii() or not seg.isdigit() or (len(seg) > 1 and seg.startswith("0")):
        raise ValueError(f"invalid RFC 6902 array index {seg!r}")
    idx = int(seg)
    if length is not None:
        if (allow_eq and idx > length) or (not allow_eq and idx >= length):
            raise IndexError(f"RFC 6902 array index {idx} out of range")
    return idx
def reject_protobuf_media_type(media_type: str) -> None:
    if PROTO_MEDIA_TYPE in str(media_type or "").casefold():
        raise ValueError(f"unsupported media type {PROTO_MEDIA_TYPE}; use {NDJSON_MEDIA_TYPE}")
def serialize_event(event: dict[str, Any]) -> str:
    """Emit NDJSON preserving explicit null inside state/delta/content/metadata/value maps."""
    if not isinstance(event, dict) or not event.get("type"):
        raise ValueError("AG-UI event must be a dict with 'type'")
    return json.dumps({k: v for k, v in event.items() if v is not None or k in PRESERVE_NULL_KEYS}, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
def _ptr_parent(doc: Any, pointer: str) -> tuple[Any, str]:
    if not pointer.startswith("/"):
        raise ValueError(f"invalid JSON pointer {pointer!r}")
    parts = [p.replace("~1", "/").replace("~0", "~") for p in pointer[1:].split("/")]
    cur = doc
    for seg in parts[:-1]:
        if isinstance(cur, list):
            cur = cur[int(_array_index(seg, length=len(cur)))]
        else:
            cur = cur[seg]
    return cur, parts[-1]
def apply_json_patch(doc: Any, ops: list[dict[str, Any]]) -> Any:
    """Pure-stdlib RFC 6902 patcher preserving explicit None/null values."""
    out = copy.deepcopy(doc)
    for op in ops:
        kind, path = op.get("op"), str(op.get("path") or "")
        if kind == "test":
            if path == "":
                ok = out == op.get("value")
            else:
                par, k = _ptr_parent(out, path)
                ok = (par[int(_array_index(k, length=len(par)))] == op.get("value")) if isinstance(par, list) else (k in par and par[k] == op.get("value"))
            if not ok:
                raise ValueError(f"RFC 6902 test failed at {path!r}")
            continue
        if path == "":
            if kind in {"add", "replace"}:
                out = copy.deepcopy(op.get("value"))
                continue
            raise ValueError(f"unsupported root op {kind!r}")
        par, k = _ptr_parent(out, path)
        if kind in {"add", "replace"}:
            val = copy.deepcopy(op.get("value"))
            if isinstance(par, list):
                if kind == "add" and k == "-":
                    par.append(val)
                elif kind == "add":
                    par.insert(int(_array_index(k, length=len(par), allow_eq=True)), val)
                else:
                    par[int(_array_index(k, length=len(par)))] = val
            else:
                if kind == "replace" and k not in par:
                    raise KeyError(path)
                par[k] = val
        elif kind == "remove":
            del par[int(_array_index(k, length=len(par))) if isinstance(par, list) else k]
        elif kind in {"move", "copy"}:
            sp, sk = _ptr_parent(out, str(op.get("from") or ""))
            val = sp[int(_array_index(sk, length=len(sp)))] if isinstance(sp, list) else sp[sk]
            if kind == "move":
                del sp[int(_array_index(sk, length=len(sp))) if isinstance(sp, list) else sk]
            else:
                val = copy.deepcopy(val)
            if isinstance(par, list):
                par.append(val) if k == "-" else par.insert(int(_array_index(k, length=len(par), allow_eq=True)), val)
            else:
                par[k] = val
        else:
            raise ValueError(f"unsupported RFC 6902 op {kind!r}")
    return out
class IncrementalNdjsonReader:
    """O(n) bytearray NDJSON reader with bounded line length."""
    def __init__(self, *, max_line_bytes: int = MAX_NDJSON_LINE_BYTES) -> None:
        if isinstance(max_line_bytes, bool) or not isinstance(max_line_bytes, int) or max_line_bytes <= 0:
            raise ValueError("max_line_bytes must be a positive int")
        self._max_line_bytes = max_line_bytes
        self._pend = bytearray()
    def feed(self, chunk: bytes) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not chunk:
            return out
        start = 0
        n = len(chunk)
        while start < n:
            nl = chunk.find(b"\n", start)
            if nl < 0:
                rem = chunk[start:]
                if len(self._pend) + len(rem) > self._max_line_bytes:
                    self._pend.clear()
                    raise ValueError(f"NDJSON line exceeds {self._max_line_bytes} bytes")
                self._pend.extend(rem)
                break
            piece = chunk[start:nl]
            if self._pend:
                if len(self._pend) + len(piece) > self._max_line_bytes:
                    self._pend.clear()
                    raise ValueError(f"NDJSON line exceeds {self._max_line_bytes} bytes")
                self._pend.extend(piece)
                raw = bytes(self._pend).strip()
                self._pend.clear()
            else:
                if len(piece) > self._max_line_bytes:
                    raise ValueError(f"NDJSON line exceeds {self._max_line_bytes} bytes")
                raw = piece.strip()
            if raw:
                out.append(_loads_strict(raw.decode("utf-8")))
            start = nl + 1
        return out
    def finish(self) -> list[dict[str, Any]]:
        if not self._pend:
            return []
        raw = bytes(self._pend).strip()
        self._pend.clear()
        return [_loads_strict(raw.decode("utf-8"))] if raw else []
def compact_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Coalesce deltas in open order; flush at MESSAGES_SNAPSHOT boundaries."""
    out: list[dict[str, Any]] = []
    idx: dict[tuple[str, str], int] = {}
    for ev in events:
        t = str(ev.get("type") or "")
        if t == "MESSAGES_SNAPSHOT":
            idx.clear()
            out.append(copy.deepcopy(ev))
            continue
        spec = _COMPACT_MAP.get(t)
        if spec is None:
            if t in {"TEXT_MESSAGE_END", "TOOL_CALL_END", "REASONING_MESSAGE_END"}:
                p = t.rsplit("_", 1)[0]
                kf = "toolCallId" if p == "TOOL_CALL" else "messageId"
                idx.pop((p + ("_ARGS" if p == "TOOL_CALL" else "_CONTENT"), str(ev.get(kf) or "")), None)
            out.append(copy.deepcopy(ev))
            continue
        idk, dk = spec
        key = (t, str(ev.get(idk) or ""))
        if key in idx:
            out[idx[key]][dk] = str(out[idx[key]].get(dk) or "") + str(ev.get(dk) or "")
        else:
            idx[key] = len(out)
            out.append(copy.deepcopy(ev))
    return out
class OpenToolCallCloser:
    """Durable toolCallId map synthesizing aborted TOOL_CALL_RESULT for orphans."""
    def __init__(self, initial: dict[str, dict[str, Any]] | None = None) -> None:
        self.open_tool_call_ids: dict[str, dict[str, Any]] = {str(k): dict(v) for k, v in (initial or {}).items()}
    def observe(self, event: dict[str, Any]) -> None:
        t, tid = str(event.get("type") or ""), str(event.get("toolCallId") or "")
        if not tid:
            return
        if t == "TOOL_CALL_START":
            self.open_tool_call_ids[tid] = {"toolCallName": event.get("toolCallName", ""), "messageId": event.get("parentMessageId", "")}
        elif t == "TOOL_CALL_RESULT":
            self.open_tool_call_ids.pop(tid, None)
    def close_orphans(self, reason: str = "interrupted") -> list[dict[str, Any]]:
        out = []
        for tid in list(self.open_tool_call_ids):
            m = self.open_tool_call_ids.pop(tid)
            out.append({"type": "TOOL_CALL_RESULT", "toolCallId": tid, "messageId": m.get("messageId") or f"abort-{tid}", "content": json.dumps({"aborted": True, "reason": reason}), "role": "tool"})
        return out
    def to_state(self) -> dict[str, dict[str, Any]]:
        return copy.deepcopy(self.open_tool_call_ids)
def tag_reasoning_encrypted(value: str, value_type: str) -> dict[str, Any]:
    if value_type not in REASONING_ENCRYPTED_TYPES:
        raise ValueError(f"unsupported encryptedValueType {value_type!r}")
    return {"type": "REASONING_ENCRYPTED_VALUE", "encryptedValue": str(value), "encryptedValueType": value_type}
def filter_encrypted_for_provider(events: list[dict[str, Any]], target_provider: str) -> list[dict[str, Any]]:
    pref = f"{str(target_provider or '').strip().casefold()}."
    return [ev for ev in events if ev.get("type") != "REASONING_ENCRYPTED_VALUE" or str(ev.get("encryptedValueType") or "").casefold().startswith(pref)]
def classify_stream_outcome(events: list[dict[str, Any]]) -> str:
    for ev in reversed(events):
        t = str(ev.get("type") or "")
        if t == "RUN_ERROR":
            return "error"
        if t == "RUN_FINISHED":
            oc = ev.get("outcome")
            return str(oc.get("type") or "success") if isinstance(oc, dict) else str(oc or "success")
    return "truncated"
def project_task_events(task_rows: list[dict[str, Any]], *, thread_id: str, run_id: str, parent_run_id: str | None = None, plan: dict[str, Any] | None = None, subagents: list[dict[str, Any]] | None = None, outcome: dict[str, Any] | str | None = None) -> list[dict[str, Any]]:
    """Project TASK.jsonl / plan / subagent rows to AG-UI 1.0/1.1 events."""
    start: dict[str, Any] = {"type": "RUN_STARTED", "protocolVersion": PROTOCOL_VERSION, "threadId": thread_id, "runId": run_id}
    if parent_run_id:
        start["parentRunId"] = parent_run_id
    evs: list[dict[str, Any]] = [start]
    if plan is not None:
        evs.append({"type": "ACTIVITY_SNAPSHOT", "messageId": f"plan-{run_id}", "activityType": "chaos.plan.v1", "content": plan, "replace": True})
    missing = [row for row in task_rows if isinstance(row, dict) and row.get("parts_not_loaded")]
    if missing:
        parts = []
        for row in missing:
            raw = row.get("parts_not_loaded")
            if isinstance(raw, list):
                parts.extend(p for p in raw if isinstance(p, dict))
        if parts:
            evs.append(parts_not_loaded_event(parts))
    for row in task_rows:
        if "step" in row:
            sn = str(row["step"])
            evs.append({"type": "STEP_STARTED", "stepName": sn})
            if row.get("toolCallId"):
                tid = str(row["toolCallId"])
                evs.append({"type": "TOOL_CALL_START", "toolCallId": tid, "toolCallName": str(row.get("toolName") or sn)})
                if "args" in row:
                    evs.append({"type": "TOOL_CALL_ARGS", "toolCallId": tid, "delta": json.dumps(row["args"], sort_keys=True)})
                evs.append({"type": "TOOL_CALL_END", "toolCallId": tid})
                if "result" in row:
                    evs.append({"type": "TOOL_CALL_RESULT", "toolCallId": tid, "messageId": f"res-{tid}", "content": row["result"], "role": "tool"})
            evs.append({"type": "STEP_FINISHED", "stepName": sn})
        elif row.get("type") == "ACTIVITY_DELTA":
            evs.append(dict(row))
        elif row.get("type") == "REASONING_ENCRYPTED_VALUE":
            vt = str(row.get("encryptedValueType") or "")
            if vt not in REASONING_ENCRYPTED_TYPES:
                raise ValueError(f"unsupported encryptedValueType {vt!r}")
            carried = carry_reasoning_blocks([{"type": vt, "signature": row.get("signature") or row.get("encryptedValue"), "encryptedValue": row.get("encryptedValue")}], str(row.get("from_family") or ""), str(row.get("to_family") or row.get("from_family") or ""))
            if carried:
                evs.append(tag_reasoning_encrypted(str(row.get("encryptedValue") or ""), vt))
    for sa in subagents or ():
        sr = str(sa.get("subagentRunId") or "")
        es: dict[str, Any] = {"type": "SUBAGENT_STARTED", "subagentRunId": sr}
        for k in ("parentSubagentRunId", "parentToolCallId"):
            if sa.get(k):
                es[k] = str(sa[k])
        evs.append(es)
        st = str(sa.get("status") or "success")
        evs.append({"type": "SUBAGENT_ERROR", "subagentRunId": sr, "message": str(sa.get("error") or "subagent error")} if st == "error" else {"type": "SUBAGENT_FINISHED", "subagentRunId": sr, "outcome": {"type": st}})
    if outcome == "truncated":
        return evs
    if outcome == "error":
        evs.append({"type": "RUN_ERROR", "message": "run failed"})
    else:
        oc = outcome if isinstance(outcome, dict) else {"type": str(outcome or "success")}
        evs.append({"type": "RUN_FINISHED", "threadId": thread_id, "runId": run_id, "outcome": oc})
    return evs
def hitl_expires_at(now: float | None = None, *, interactive_ttl: int = DEFAULT_HITL_TTL_SEC, unattended: bool | None = None) -> float:
    ts = float(time.time() if now is None else now)
    ua = (os.environ.get("CHAOS_UNATTENDED") == "1") if unattended is None else bool(unattended)
    return ts if ua else ts + max(0, int(interactive_ttl))
def normalize_cache_tokens(usage: dict[str, Any], mode: str) -> dict[str, int]:
    inp, cr, cw = int(usage.get("input_tokens") or 0), int(usage.get("cache_read_tokens") or 0), int(usage.get("cache_write_tokens") or 0)
    if mode == "INPUT_IS_TOTAL":
        unc = inp - cr - cw
        if unc < 0:
            raise ValueError("INPUT_IS_TOTAL uncached_input cannot be negative")
        return {"total_input": inp, "uncached_input": unc, "cache_read": cr, "cache_write": cw}
    if mode == "INPUT_IS_UNCACHED":
        return {"total_input": inp + cr + cw, "uncached_input": inp, "cache_read": cr, "cache_write": cw}
    raise ValueError(f"unsupported token normalization mode {mode!r}")
class TurnCoordinator:
    """Persist-before-mutate non-blocking leaf continuation, coalesced interrupts & sticky-deny."""
    def __init__(self, state_path: Path, executor_id: str, *, active_leaves: int = 0) -> None:
        self.state_path = Path(state_path)
        self._persist({"status": "running", "active_executor_id": str(executor_id), "generation": 1, "pid": os.getpid(), "heartbeat_monotonic_ts": time.monotonic(), "active_runnable_leaves": int(active_leaves), "pending_interrupts": {}, "resumed_keys": [], "denied_tool_digests": []})
    def _persist(self, nxt: dict[str, Any]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_io.atomic_write_json(self.state_path, nxt, indent=2)
        self.state = nxt
    def suspend_leaf(self, interrupt: dict[str, Any], *, now: float | None = None, unattended: bool | None = None) -> dict[str, Any] | None:
        nxt = copy.deepcopy(self.state)
        ck = f"{interrupt.get('server_id', '')}:{interrupt.get('tool_name', '')}:{interrupt.get('args_sha256', '')}"
        prior = nxt["pending_interrupts"].get(ck)
        if prior is not None:
            prior_id = str(prior.get("interrupt_id") or "")
            new_id = str(interrupt.get("interrupt_id") or "")
            if prior_id and new_id and new_id != prior_id:
                raise ValueError(f"conflicting interrupt_id {new_id!r} for coalesce key {ck!r} (existing {prior_id!r})")
        entry = dict(prior) if prior is not None else dict(interrupt)
        entry.setdefault("expires_at", hitl_expires_at(now, unattended=unattended))
        nxt["active_runnable_leaves"] = max(0, int(nxt["active_runnable_leaves"]) - 1)
        nxt["pending_interrupts"][ck] = entry
        nxt["heartbeat_monotonic_ts"] = time.monotonic()
        emitted = None
        if nxt["active_runnable_leaves"] == 0:
            nxt["status"] = "paused"
            emitted = {"type": "RUN_FINISHED", "outcome": {"type": "interrupt", "interrupts": list(nxt["pending_interrupts"].values())}}
        self._persist(nxt)
        return emitted
    def is_tool_denied(self, tool_name: str, args_sha256: str) -> bool:
        return [tool_name, args_sha256] in self.state["denied_tool_digests"]
    def resume_interrupt(self, auth_scope: str, thread_id: str, interrupt_id: str, *, decision: str, now: float | None = None) -> str:
        ts = float(time.time() if now is None else now)
        rk = f"{auth_scope}:{thread_id}:{interrupt_id}"
        if rk in self.state["resumed_keys"]:
            return "idempotent"
        nxt = copy.deepcopy(self.state)
        tk = next((k for k, v in nxt["pending_interrupts"].items() if str(v.get("interrupt_id") or "") == interrupt_id), None)
        if tk is None:
            raise KeyError(f"unknown interrupt {interrupt_id!r}")
        item = nxt["pending_interrupts"].pop(tk)
        nxt["resumed_keys"].append(rk)
        if ts >= float(item.get("expires_at") or 0):
            nxt["status"] = "cancelled"
            self._persist(nxt)
            return "expired"
        if decision == "deny":
            pair = [str(item.get("tool_name") or ""), str(item.get("args_sha256") or "")]
            if pair not in nxt["denied_tool_digests"]:
                nxt["denied_tool_digests"].append(pair)
            if not nxt["pending_interrupts"]:
                nxt["status"] = "running"
            self._persist(nxt)
            return "denied"
        if not nxt["pending_interrupts"]:
            nxt["status"] = "running"
        self._persist(nxt)
        return "approved"
def steal_paused_turn(state_path: Path, new_executor_id: str, *, pid_alive_fn, expected_generation: int | None = None) -> dict[str, Any]:
    """CAS reclaim permitted ONLY when status == 'paused', generation matches, and prior executor PID is dead."""
    p = Path(state_path)
    if expected_generation is None:
        observed_gen = int(_loads_strict(p.read_text(encoding="utf-8")).get("generation") or 0)
    else:
        observed_gen = int(expected_generation)
    with _STEAL_LOCK, atomic_io.file_lock(p):
        cur = _loads_strict(p.read_text(encoding="utf-8"))
        if cur.get("status") != "paused":
            raise RuntimeError(f"cannot steal turn in status {cur.get('status')!r}")
        cur_gen = int(cur.get("generation") or 0)
        if cur_gen != observed_gen:
            raise RuntimeError(f"generation CAS mismatch: expected {observed_gen}, saw {cur_gen}")
        if isinstance(cur.get("pid"), int) and pid_alive_fn(cur["pid"]):
            raise RuntimeError(f"prior executor pid {cur['pid']} still alive")
        cur.update({"active_executor_id": str(new_executor_id), "generation": cur_gen + 1, "pid": os.getpid(), "heartbeat_monotonic_ts": time.monotonic()})
        atomic_io.atomic_write_json(p, cur, indent=2)
        return cur
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="agui_stream")
    ap.add_argument("--input", required=True)
    ap.add_argument("--thread-id", default="default")
    ap.add_argument("--run-id", default="run-1")
    ap.add_argument("--compact", action="store_true")
    a = ap.parse_args(argv)
    rows = [_loads_strict(ln) for ln in Path(a.input).read_text(encoding="utf-8").splitlines() if ln.strip()]
    evs = project_task_events(rows, thread_id=a.thread_id, run_id=a.run_id)
    for ev in (compact_events(evs) if a.compact else evs):
        print(serialize_event(ev))
    return 0
def carry_reasoning_blocks(blocks, from_family, to_family):
    from runtime.cob_openbot import carry_reasoning
    return carry_reasoning(blocks, from_family, to_family)
def parts_not_loaded_event(parts):
    from runtime.cob_openbot import parts_not_loaded
    return parts_not_loaded(parts)
if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
