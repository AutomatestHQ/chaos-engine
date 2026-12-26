"""Regression tests for PDCA-3 RSI fixes (#1309, #1310, guard FP, #1298/#1302 P3)."""
from __future__ import annotations
import json, os, sys
from pathlib import Path
from unittest import mock
import pytest
from tests.support.io_helpers import load_mod
ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
for _p in (str(ROOT), str(HARNESS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from runtime import liveness, proc_utils  # noqa: E402
GUARD = load_mod("ce_guard_pdca3", HARNESS / "hooks" / "guard.py")
GATE = load_mod("ce_gate_pdca3", HARNESS / "hooks" / "delegation_gate.py")
def _mk_repo(tmp_path: Path, name: str) -> Path:
    r = tmp_path / name
    (r / ".git").mkdir(parents=True)
    return r
def test_1309_missing_pillars_never_increments_review_rounds(tmp_path: Path) -> None:
    repo = _mk_repo(tmp_path, "repo-1309")
    bad_ti = {"TypeName": "adversarial-reviewer", "Role": "R1", "Prompt": "Read-only adversarial review.\nreview-subject: subj-1309"}
    ev = {"hook_event_name": "PreToolUse", "cwd": str(repo), "session_id": "s1309", "tool_name": "invoke_subagent", "toolCallId": "tc-bad", "tool_input": bad_ti}
    with mock.patch.object(GUARD, "_resolved_identity_state", return_value=("s1309", "strong", False, ())):
        rc = GUARD._run_event(ev, "antigravity")
    assert rc != 0
    assert not (repo / ".chaos-engine-state" / "review-rounds.json").exists()
    assert GATE.writer_block("invoke_subagent", bad_ti, (), repo, commit_review=True, session_id="s1309") is not None
    assert not (repo / ".chaos-engine-state" / "review-rounds.json").exists()
    ok_ti = {**bad_ti, "Prompt": bad_ti["Prompt"] + "\n" + GATE.ESSENTIAL_SUBAGENT_PILLARS}
    assert GUARD._delegation_commit_review(ev, "PreToolUse", "invoke_subagent", ok_ti, (), delegation_checked=False) == ""
    assert not (repo / ".chaos-engine-state" / "review-rounds.json").exists()
    assert GATE.record_review_round(ok_ti, repo, tool_call_id="tc-real-1", session_id="s1309") is None
    assert GATE._review_subjects(repo)["subj-1309"] == 1
    assert GUARD._delegation_commit_review(ev, "PreToolUse", "invoke_subagent", bad_ti, (), delegation_checked=False) == ""
    assert GATE._review_subjects(repo)["subj-1309"] == 1
def test_1310_orphan_ttl_emits_once_and_preserves_native_tool(tmp_path: Path) -> None:
    liveness.record_heartbeat(tmp_path, "p1:agent:orph", parent_session_id="p1", host="antigravity", event="PreToolUse", in_flight_tool="run_command", cmd_preview="python3 tool.py", status="running", now=100.0)
    a1 = liveness.stall_alerts(tmp_path, stale_seconds=300.0, orphan_ttl_s=3600.0, viewer_session="p1", exclude_session="p1", cooldown_s=60.0, now=9405.0)
    assert len(a1) == 1 and "status=expired" in a1[0] and "tool=run_command" in a1[0]
    a2 = liveness.stall_alerts(tmp_path, stale_seconds=300.0, orphan_ttl_s=3600.0, viewer_session="p1", exclude_session="p1", cooldown_s=60.0, now=9470.0)
    assert a2 == []
    a3 = liveness.stall_alerts(tmp_path, stale_seconds=300.0, orphan_ttl_s=3600.0, viewer_session="p1", exclude_session="p1", cooldown_s=60.0, now=13200.0)
    assert a3 == []
    liveness.record_heartbeat(tmp_path, "p1:agent:orph", parent_session_id="p1", host="antigravity", event="PreToolUse", in_flight_tool="run_command", status="running", now=13201.0)
    assert liveness.stall_alerts(tmp_path, stale_seconds=300.0, orphan_ttl_s=3600.0, viewer_session="p1", exclude_session="p1", cooldown_s=60.0, now=13600.0) != []
    liveness.record_heartbeat(tmp_path, "p1:agent:livepid", parent_session_id="p1", host="hookless", in_flight_tool="run", pgid=4242, pid=4242, owner=liveness.OWNER_TAG, start_token="tok:1", run_cookie="ck1", status="running", now=100.0)
    with mock.patch.object(proc_utils, "pid_alive", return_value=True), mock.patch.object(liveness, "_verify_pgid_owner", return_value=(True, "")):
        la1 = liveness.stall_alerts(tmp_path, stale_seconds=300.0, orphan_ttl_s=3600.0, viewer_session="p1", cooldown_s=60.0, now=5000.0)
        la2 = liveness.stall_alerts(tmp_path, stale_seconds=300.0, orphan_ttl_s=3600.0, viewer_session="p1", cooldown_s=60.0, now=5070.0)
    assert any("livepid" in x and "status=expired" not in x for x in la1)
    assert any("livepid" in x and "status=expired" not in x for x in la2)
    reaped = {r["session_id"]: r for r in liveness.reap_stale(tmp_path, stale_seconds=300.0, orphan_ttl_s=3600.0, now=20000.0)}
    assert reaped["p1:agent:orph"]["action"] == "expired"
    norm = GUARD._kernel.normalize_hook_input({"conversationId": "c1", "hookEventName": "PreToolUse", "toolCall": {"id": "t1", "name": "run_command", "args": {"CommandLine": "ls"}}})
    # assert-justified: drop duplicate assert after removing unused row lookup
    assert norm["tool_name"] == "PowerShell" and norm["native_tool_name"] == "run_command"
    ev_ag = {"hook_event_name": "PreToolUse", "cwd": str(tmp_path), "session_id": "ag-cmd", "tool_name": "PowerShell", "native_tool_name": "run_command", "tool_input": {"CommandLine": "ls"}}
    GUARD._liveness_hook(ev_ag, "antigravity", "PreToolUse", False, 0)
    assert liveness._read_json(liveness.liveness_path(tmp_path, "ag-cmd"), tmp_path)["in_flight_tool"] == "run_command"
    GUARD._liveness_hook({**ev_ag, "hook_event_name": "SessionEnd"}, "antigravity", "SessionEnd", False, 0)
    assert liveness._read_json(liveness.liveness_path(tmp_path, "ag-cmd"), tmp_path)["status"] == "done"
def test_readonly_gh_api_base64_sed_allowed_and_mutations_blocked() -> None:
    ok = "gh api repos/o/r/contents/harness/hooks/guard.py | jq -r .content | base64 -d | sed -n '1,20p'"
    assert GUARD._is_safe_inspection_or_gh_command(ok)
    assert GUARD._anti_bypass_target_reason("Bash", {"command": ok}, (ok,), ROOT) == ""
    for bad in (
        "gh api -X POST repos/o/r/contents/harness/hooks/guard.py -f x=y",
        "gh api repos/o/r/contents/harness/hooks/guard.py -f x=y",
        "gh api repos/o/r/contents/harness/hooks/guard.py | base64 -d > out.py",
        "gh api repos/o/r/contents/harness/hooks/guard.py | base64 -d -o out.py",
        "gh api repos/o/r/contents/harness/hooks/guard.py | base64 | sed -n '1p'",
    ):
        assert not GUARD._is_safe_inspection_or_gh_command(bad), bad
def test_p3_governor_mcpfs_and_bot_router(tmp_path: Path) -> None:
    gov = load_mod("ce_gov_pdca3", ROOT / "addons" / "design-qc" / "scripts" / "motion_studio_stack_governor.py")
    assert not gov.audit_three_r3f_source('const s = "frameloop=\\"demand\\""; useFrame(() => {});').ok
    big = tmp_path / "big.svg"
    big.write_bytes(b"<svg/>" + b" " * (gov.MAX_SVG_BYTES + 1))
    assert gov.main(["audit-svg", "--file", str(big)]) == 2
    sym = tmp_path / "sym.svg"
    if os.name != "nt":
        sym.symlink_to(big)
        assert gov.main(["audit-svg", "--file", str(sym)]) == 2
    mcp = load_mod("ce_mcpfs_pdca3", HARNESS / "skills" / "explore" / "scripts" / "mcpfs_wiki_projection.py")
    deep: object = "leaf"
    for _ in range(mcp.MAX_JSON_SANITIZE_DEPTH + 2):
        deep = [deep]
    with pytest.raises(ValueError, match="depth"):
        mcp._sanitize_json_strings(deep, [])
    bot = (HARNESS / "runtime" / "grok_bot_skill" / "SKILL.md").read_text(encoding="utf-8")
    assert "chaos_bootstrap" not in bot and ".chaos-engine/" not in bot and "confirmation" in bot
