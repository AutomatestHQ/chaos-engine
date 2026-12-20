"""Offline tests for AG-UI 1.0/1.1 (#1050), TurnCoordinator (#1051) & preset_probe (#1091)."""
from __future__ import annotations

import json, pytest, sys, tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))

from runtime import agui_stream as ag, preset_probe


def test_agui_1050_wire_compactor_on_reader_and_fences() -> None:
    with pytest.raises(ValueError, match="proto"):
        ag.reject_protobuf_media_type("application/vnd.ag-ui.event+proto")

    big_int = (1 << 60) + 7
    ev = {"type": "STATE_DELTA", "delta": {"keep": None, "n": big_int}, "parentRunId": None}
    rt = json.loads(ag.serialize_event(ev))
    assert "parentRunId" not in rt and rt["delta"]["keep"] is None and rt["delta"]["n"] == big_int

    patched = ag.apply_json_patch({"a": 1, "b": {"c": 2}}, [{"op": "replace", "path": "/a", "value": None}, {"op": "test", "path": "/a", "value": None}, {"op": "add", "path": "/b/d", "value": big_int}])
    assert patched["a"] is None and patched["b"]["d"] == big_int

    evs = ag.project_task_events(
        [{"step": "s1", "toolCallId": "tc1", "toolName": "echo", "args": {"x": 1}, "result": "ok"}],
        thread_id="th", run_id="r1", parent_run_id="p0", plan={"items": []}, subagents=[{"subagentRunId": "sa1", "parentToolCallId": "tc1", "status": "suspended"}],
    )
    assert ag.classify_stream_outcome(evs) == "success"
    assert ag.classify_stream_outcome(evs[:-1]) == "truncated"

    seq = [
        {"type": "TEXT_MESSAGE_CONTENT", "messageId": "m1", "delta": "hel"},
        {"type": "TEXT_MESSAGE_CONTENT", "messageId": "m1", "delta": "lo"},
        {"type": "MESSAGES_SNAPSHOT", "messages": []},
        {"type": "TEXT_MESSAGE_CONTENT", "messageId": "m1", "delta": "!"},
    ]
    assert [c.get("delta") for c in ag.compact_events(seq) if c["type"] == "TEXT_MESSAGE_CONTENT"] == ["hello", "!"]

    line = json.dumps({"type": "CUSTOM", "value": "a" * 100}) + "\n"
    payload = (line * ((5 * 1024 * 1024) // len(line))).encode("utf-8")
    reader = ag.IncrementalNdjsonReader()
    tracemalloc.start()
    count = sum(len(reader.feed(payload[i : i + 5120])) for i in range(0, len(payload), 5120)) + len(reader.finish())
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert count > 1000 and peak < 12 * 1024 * 1024, (count, peak)

    closer = ag.OpenToolCallCloser()
    closer.observe({"type": "TOOL_CALL_START", "toolCallId": "orphan1", "toolCallName": "run"})
    closer.observe({"type": "TOOL_CALL_START", "toolCallId": "done1", "toolCallName": "ok"})
    closer.observe({"type": "TOOL_CALL_RESULT", "toolCallId": "done1", "content": "ok"})
    aborted = closer.close_orphans("cancelled")
    assert len(aborted) == 1 and aborted[0]["toolCallId"] == "orphan1" and closer.to_state() == {}
    enc = [ag.tag_reasoning_encrypted("sig", "anthropic.redacted_thinking"), ag.tag_reasoning_encrypted("oa", "openai.encrypted_content")]
    assert len(ag.filter_encrypted_for_provider(enc, "anthropic")) == 1


def test_turn_coordinator_1051_and_preset_probe_1091(tmp_path: Path) -> None:
    st_path = tmp_path / "orchestrator.json"
    tc = ag.TurnCoordinator(st_path, "exec-1", active_leaves=2)
    assert tc.suspend_leaf({"interrupt_id": "i1", "server_id": "s", "tool_name": "rm", "args_sha256": "abc"}, now=100, unattended=False) is None
    assert tc.state["status"] == "running"
    fin = tc.suspend_leaf({"interrupt_id": "i1", "server_id": "s", "tool_name": "rm", "args_sha256": "abc"}, now=100, unattended=False)
    assert fin is not None and fin["outcome"]["type"] == "interrupt" and len(fin["outcome"]["interrupts"]) == 1
    assert tc.resume_interrupt("scope", "th", "i1", decision="deny", now=101) == "denied"
    assert tc.resume_interrupt("scope", "th", "i1", decision="approve", now=101) == "idempotent"
    assert tc.is_tool_denied("rm", "abc") is True

    tc2 = ag.TurnCoordinator(tmp_path / "o2.json", "exec-2", active_leaves=1)
    tc2.suspend_leaf({"interrupt_id": "i2", "server_id": "s", "tool_name": "x", "args_sha256": "d"}, now=50, unattended=True)
    assert tc2.resume_interrupt("scope", "th", "i2", decision="approve", now=50) == "expired"
    assert tc2.state["status"] == "cancelled"

    stolen = ag.steal_paused_turn(st_path, "exec-new", pid_alive_fn=lambda _p: False)
    assert stolen["generation"] == 2 and stolen["active_executor_id"] == "exec-new"
    assert ag.normalize_cache_tokens({"input_tokens": 100, "cache_read_tokens": 40, "cache_write_tokens": 10}, "INPUT_IS_TOTAL")["uncached_input"] == 50
    assert ag.normalize_cache_tokens({"input_tokens": 50, "cache_read_tokens": 40, "cache_write_tokens": 10}, "INPUT_IS_UNCACHED")["total_input"] == 100

    persist = tmp_path / "preset.json"
    fb = {"engine": "cpu", "threads": 4}
    ok = preset_probe.validate_preset_in_subprocess(fb, fallback=None, persist_path=persist)
    assert ok["ok"] is True and json.loads(persist.read_text(encoding="utf-8")) == fb
    bad = preset_probe.validate_preset_in_subprocess({"engine": "cpu", "threads": -5}, fallback=fb, persist_path=persist)
    assert bad["ok"] is False and bad["preserved_fallback"] is True and bad["active"] == fb
    assert json.loads(persist.read_text(encoding="utf-8")) == fb
