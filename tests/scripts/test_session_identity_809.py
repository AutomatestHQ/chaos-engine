"""Tests for #809 session identity ladder, subagent scoping, and host-adapter contracts."""

from __future__ import annotations

import json
from pathlib import Path

from harness.hooks import reflection
from harness.runtime import session_identity

REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = REPO_ROOT / "harness" / "schemas" / "host-adapter.v1.json"


def test_t0_resolution_preserves_host_ids_byte_identical(tmp_path: Path) -> None:
    fixtures = [
        ("claude", {"session_id": "claude-sess_01:alpha"}, {}, "claude-sess_01:alpha", "payload.session_id"),
        ("codex", {"sessionId": "codex-02"}, {"CODEX_THREAD_ID": "ignored"}, "codex-02", "payload.sessionId"),
        ("codex", {}, {"CODEX_THREAD_ID": "codex-thread-99"}, "codex-thread-99", "env.CODEX_THREAD_ID"),
        ("cursor", {"conversation_id": "cur-conv-77", "generation_id": "gen-1"}, {}, "cur-conv-77", "payload.conversation_id"),
        ("grok", {}, {"GROK_SESSION_ID": "grok-env-42"}, "grok-env-42", "env.GROK_SESSION_ID"),
        ("opencode", {}, {"OPENCODE_SESSION_ID": "oc-env-12"}, "oc-env-12", "env.OPENCODE_SESSION_ID"),
        ("antigravity", {"conversationId": "agy-conv-9"}, {}, "agy-conv-9", "payload.conversationId"),
        ("gemini", {"session_id": "gem-1"}, {}, "gem-1", "payload.session_id"),
        ("copilot", {"sessionId": "cop-1"}, {}, "cop-1", "payload.sessionId"),
    ]
    for host, payload, env, expected_id, expected_source in fixtures:
        res = session_identity.resolve_identity(payload, host=host, env=env, state_root=tmp_path)
        assert res.tier == "T0"
        assert res.strong is True
        assert res.session_id == expected_id
        assert res.source == expected_source


def test_t1_t2_t3_none_ladder_and_sanitization(tmp_path: Path) -> None:
    tp = tmp_path / "transcript.jsonl"
    tp.write_text("{}\n", encoding="utf-8")
    link = tmp_path / "link.jsonl"
    link.symlink_to(tp)

    res_t1_a = session_identity.resolve_identity({"transcript_path": str(tp)}, host="claude", env={}, state_root=tmp_path)
    res_t1_b = session_identity.resolve_identity({"transcript_path": str(link)}, host="claude", env={}, state_root=tmp_path)
    assert res_t1_a.tier == "T1"
    assert res_t1_a.strong is True
    assert res_t1_a.session_id.startswith("d1-")
    assert res_t1_a.session_id == res_t1_b.session_id

    res_t2 = session_identity.resolve_identity({"generation_id": "gen-42"}, host="cursor", env={}, state_root=tmp_path)
    assert res_t2.tier == "T2"
    assert res_t2.strong is False
    assert res_t2.session_id.startswith("d2-")

    dir_a = tmp_path / "ws_a"
    dir_b = tmp_path / "ws_b"
    dir_a.mkdir()
    dir_b.mkdir()
    res_t3_a1 = session_identity.resolve_identity({"cwd": str(dir_a)}, host="grok-bot", env={}, state_root=tmp_path, now=1000.0)
    res_t3_a2 = session_identity.resolve_identity({"cwd": str(dir_a)}, host="grok-bot", env={}, state_root=tmp_path, now=1010.0)
    res_t3_b = session_identity.resolve_identity({"cwd": str(dir_b)}, host="grok-bot", env={}, state_root=tmp_path, now=1010.0)
    assert res_t3_a1.tier == "T3"
    assert res_t3_a1.strong is False
    assert res_t3_a1.session_id.startswith("a1-")
    assert res_t3_a1.session_id == res_t3_a2.session_id
    assert res_t3_a1.session_id != res_t3_b.session_id
    cache_files = list((tmp_path / "identity").glob("*.json"))
    assert cache_files
    cache_text = cache_files[0].read_text(encoding="utf-8")
    assert "ws_a" not in cache_text

    res_none = session_identity.resolve_identity({}, host="grok-bot", env={}, state_root=tmp_path, allow_process_fallback=False)
    assert res_none.tier == "none"
    assert res_none.strong is False
    assert res_none.session_id == ""

    dirty = "bad id/with spaces;" + ("x" * 100)
    clean = session_identity.sanitize_id(dirty)
    assert len(clean) == 80
    assert " " not in clean and "/" not in clean and ";" not in clean


def test_subagent_quirk_fixed_and_tier_bounds(tmp_path: Path) -> None:
    assert reflection.scope_session_id("", "sub-1") == ""
    assert reflection.scope_session_id("   ", "sub-1") == ""
    scoped = reflection.scope_session_id("root-1", "sub-1")
    assert scoped.startswith("root-1:agent:")
    assert len(scoped) == len("root-1:agent:") + 24

    res_empty = session_identity.resolve_identity(
        {"agent_id": "sub-1"}, host="grok-bot", env={}, state_root=tmp_path, allow_process_fallback=False,
    )
    assert res_empty.tier == "none"
    assert res_empty.session_id == ""

    res_strong = session_identity.resolve_identity(
        {"session_id": "root-1", "agent_id": "sub-1"}, host="claude", env={}, state_root=tmp_path,
    )
    assert res_strong.tier == "T0"
    assert res_strong.strong is True
    assert res_strong.session_id == scoped

    res_t3_sub = session_identity.resolve_identity(
        {"cwd": str(tmp_path), "subagent_id": "sub-2"}, host="cursor", env={}, state_root=tmp_path,
    )
    assert res_t3_sub.tier == "T2"
    assert res_t3_sub.strong is False
    assert ":agent:" in res_t3_sub.session_id


def test_host_adapter_manifest_has_identity_contract() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    by_id = {entry["id"]: entry for entry in manifest["hosts"]}
    assert set(by_id) == {
        "claude", "codex", "grok", "gemini", "copilot",
        "cursor", "opencode", "antigravity", "grok-bot", "openbot",
    }
    for host_id, entry in by_id.items():
        ident = entry["identity"]
        assert set(ident) == {"fields", "env", "subagentField", "reliability"}, host_id
        assert ident["reliability"] in {"verified", "unverified", "none"}, host_id
    assert by_id["grok-bot"]["identity"]["reliability"] == "none"
    assert by_id["cursor"]["identity"]["reliability"] == "unverified"
    assert by_id["grok"]["identity"]["reliability"] == "unverified"
    assert by_id["claude"]["identity"]["reliability"] == "verified"


def test_env_conversation_socket_and_missing_cwd_resilience(tmp_path: Path, monkeypatch) -> None:
    res_cur = session_identity.resolve_identity({}, host="cursor", env={"CURSOR_CONVERSATION_ID": "cur-env-809"}, state_root=tmp_path)
    assert res_cur.tier == "T0"
    assert res_cur.session_id == "cur-env-809"

    res_sock = session_identity.resolve_identity(
        {"cwd": str(tmp_path)}, host="cursor", env={"CURSOR_AGENT_SOCKET": "/tmp/cursor-sock-809"}, state_root=tmp_path,
    )
    assert res_sock.tier == "T1"
    assert res_sock.strong is True
    assert res_sock.session_id.startswith("d1-")

    monkeypatch.setattr(session_identity.os, "getcwd", lambda: (_ for _ in ()).throw(FileNotFoundError("gone")))
    assert session_identity._extract_workspace_path({}) == ""


def test_claude_session_id_and_missing_id_regression_1106(tmp_path: Path) -> None:
    """#1106: valid Claude session_id stays T0 while empty/null session_id stays weak T3."""
    base = {
        "hook_event_name": "PreToolUse",
        "stop_hook_active": False,
        "tool_name": "Read",
        "tool_input": {"file_path": "README.md"},
    }
    strong_cases = [
        ({**base, "session_id": "550e8400-e29b-41d4-a716-446655440000", "agent_id": ""}, {}, "T0", "payload.session_id"),
        ({**base, "session_id": "  claude-ws-01  ", "agent_id": "sub-99"}, {}, "T0", "payload.session_id"),
        ({**base, "session_id": "c" * 95, "agent_id": ""}, {}, "T0", "payload.session_id"),
        ({**base, "session_id": ""}, {"CLAUDE_SESSION_ID": "env-claude-1"}, "T0", "env.CLAUDE_SESSION_ID"),
    ]
    for payload, env, expected_tier, expected_src in strong_cases:
        res = session_identity.resolve_identity(payload, host="claude", env=env, state_root=tmp_path)
        assert res.tier == expected_tier, payload
        assert res.strong is True, payload
        assert res.source == expected_src, payload

    tp = tmp_path / "claude-transcript.jsonl"
    tp.write_text("{}\n", encoding="utf-8")
    res_t1 = session_identity.resolve_identity({**base, "session_id": "", "transcript_path": str(tp)}, host="claude", env={}, state_root=tmp_path)
    assert res_t1.tier == "T1" and res_t1.strong is True

    # Missing/empty/null session_id MUST remain weak T3 (never weaken missing-id detection).
    for bad_val in ("", "   ", None):
        res_weak = session_identity.resolve_identity({**base, "session_id": bad_val, "agent_id": ""}, host="claude", env={}, state_root=tmp_path)
        assert res_weak.tier == "T3", repr(bad_val)
        assert res_weak.strong is False, repr(bad_val)
        assert "session_id" in res_weak.raw_fields

