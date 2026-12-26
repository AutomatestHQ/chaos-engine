# SPDX-License-Identifier: MIT
from __future__ import annotations

import importlib.util
import os
import stat
import sys
from pathlib import Path

MODULE_PATH = (
    Path(__file__).resolve().parents[2]
    / "harness"
    / "skills"
    / "architect"
    / "scripts"
    / "forge_undo_swarm_and_plan_guard.py"
)
SPEC = importlib.util.spec_from_file_location("forge_undo_swarm_and_plan_guard", MODULE_PATH)
assert SPEC and SPEC.loader
MOD = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MOD
SPEC.loader.exec_module(MOD)


def test_shadow_undo_restores_bash_modified_deleted_created_and_skips_secrets(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    store = tmp_path / "shadow_store"
    ws.mkdir()
    (ws / "app.py").write_text("v1\n")
    (ws / "keep.txt").write_text("orig\n")
    (ws / ".env").write_text("SECRET=123\n")
    (ws / "link.txt").symlink_to(ws / "keep.txt")

    undo = MOD.BashAwareShadowUndo(ws, store)
    snap = undo.snapshot("before-bash")
    assert ".env" in snap["skipped"]["secrets"]
    assert "link.txt" in snap["skipped"]["symlinks"]

    # Simulate bash side effects: modify, delete, create new untracked file.
    (ws / "app.py").write_text("v2\n")
    (ws / "keep.txt").unlink()
    (ws / "bash_created.txt").write_text("temp\n")
    (ws / ".env").write_text("SECRET=456\n")

    report = undo.rollback(snap["id"])
    assert "app.py" in report["restored"]
    assert "keep.txt" in report["restored"]
    assert "bash_created.txt" in report["removed"]
    assert (ws / "app.py").read_text() == "v1\n"
    assert (ws / "keep.txt").read_text() == "orig\n"
    assert not (ws / "bash_created.txt").exists()
    # Secret file is never staged or overwritten by rollback.
    assert (ws / ".env").read_text() == "SECRET=456\n"

    manifest_file = store / "manifests" / f"{snap['id']}.json"
    assert stat.S_IMODE(manifest_file.stat().st_mode) == 0o600


def test_plan_mode_blocks_mutating_bash_and_unclassified_mcp() -> None:
    guard = MOD.PlanAndHeadlessGuard()
    assert guard.check_tool_call("read_file", {"path": "a.py"}, mode="plan").allowed
    assert guard.check_tool_call("bash", {"command": "git status && ls -la"}, mode="plan").allowed
    assert not guard.check_tool_call("bash", {"command": "echo hi > out.txt"}, mode="plan").allowed
    assert not guard.check_tool_call("bash", {"command": "rm -f tmp.txt"}, mode="plan").allowed
    assert not guard.check_tool_call("bash", {"command": "git reset --hard HEAD"}, mode="plan").allowed
    assert not guard.check_tool_call("mcp__github__create_pr", {}, mode="plan").allowed
    assert guard.check_tool_call(
        "mcp__github__get_pr",
        {},
        mode="plan",
        read_only_mcp_tools=frozenset({"mcp__github__get_pr"}),
    ).allowed


def test_headless_policy_bounds_blast_radius() -> None:
    guard = MOD.PlanAndHeadlessGuard()
    pol = MOD.HeadlessPolicy(max_files_touched=2, allowed_globs=("src/*.py",), max_iterations=5, max_cost_usd=1.0)
    state = MOD.RunBudgetState()
    assert guard.check_tool_call("edit_file", {"path": "src/a.py"}, mode="headless", policy=pol, state=state).allowed
    assert guard.check_tool_call("edit_file", {"path": "src/b.py"}, mode="headless", policy=pol, state=state).allowed
    assert not guard.check_tool_call("edit_file", {"path": "src/c.py"}, mode="headless", policy=pol, state=state).allowed
    assert not guard.check_tool_call("edit_file", {"path": "../secret.py"}, mode="headless", policy=pol, state=state).allowed
    assert not guard.check_tool_call("bash", {"command": "git push --force origin main"}, mode="headless", policy=pol, state=state).allowed


def test_swarm_launch_collision_and_cleanup(tmp_path: Path) -> None:
    tasks = [
        MOD.SwarmTask("t1", "swarm-a", ("src/auth/**",)),
        MOD.SwarmTask("t2", "swarm-b", ("src/docs/**",)),
    ]
    res = MOD.SwarmWorktreeGuard.validate_launch(tmp_path, tasks, min_free_bytes=1, min_free_inodes=1)
    assert res["ok"]

    bad = MOD.SwarmWorktreeGuard.validate_launch(
        tmp_path,
        [MOD.SwarmTask("t1", "existing", ("src/a/**",)), MOD.SwarmTask("t2", "b2", ("src/a/**",))],
        existing_branches={"existing"},
        min_free_bytes=1,
        min_free_inodes=1,
    )
    assert not bad["ok"]
    assert "branch_collision:existing" in bad["errors"]
    assert any(e.startswith("overlapping_glob:") for e in bad["errors"])

    coll = MOD.SwarmWorktreeGuard.detect_collisions(
        {"w1": {"app.py": [(10, 20)]}, "w2": {"app.py": [(18, 25)]}},
        {"w1": {"new.py"}, "w2": {"new.py"}},
    )
    assert not coll["ok"]
    assert len(coll["hunk_conflicts"]) == 1
    assert len(coll["untracked_conflicts"]) == 1

    wt_dirty = tmp_path / "wt_dirty"
    wt_clean = tmp_path / "wt_clean"
    (wt_dirty / "__pycache__").mkdir(parents=True)
    wt_clean.mkdir()
    plan = MOD.SwarmWorktreeGuard.safe_cleanup_plan([
        {"path": wt_dirty, "dirty": True, "unmerged": False},
        {"path": wt_clean, "dirty": False, "unmerged": False},
    ])
    assert str(wt_dirty) in plan["preserve_for_review"]
    assert str(wt_clean) in plan["remove"]
    assert str(wt_dirty / "__pycache__") in plan["clean_caches"]


def test_atomic_checkpoint_redacts_secrets_and_mode_0600(tmp_path: Path) -> None:
    cp = MOD.AtomicSessionCheckpointer(tmp_path / "cp", "sess-1", tmp_path)
    out = cp.write(3, [{"role": "user", "content": "key=sk-proj-1234567890abcdef and ghp_1234567890abcdef1234", "meta": {"nested": ["Bearer abcdef1234567890"]}}])
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    data = cp.load()
    assert data["ce_epoch"].startswith("CE-EPOCH-")
    assert "sk-proj-1234567890abcdef" not in data["messages"][0]["content"]
    assert "ghp_1234567890abcdef1234" not in data["messages"][0]["content"]
    assert "abcdef1234567890" not in data["messages"][0]["meta"]["nested"][0]
    assert os.path.exists(out)


def test_r2_security_hardening_negative_cases(tmp_path: Path) -> None:
    import math, pytest, zlib
    guard = MOD.PlanAndHeadlessGuard()
    assert not guard.check_tool_call("read_file", {}, mode="unknown").allowed
    assert not guard.check_tool_call("bash", {"command": "echo $(touch x)"}, mode="plan").allowed
    assert not guard.check_tool_call("bash", {"command": "sudo ls"}, mode="plan").allowed
    assert not guard.check_tool_call("bash", {"command": "find . -delete"}, mode="plan").allowed
    assert not guard.check_tool_call("bash", {"command": "sed --in-place s/a/b/ f"}, mode="plan").allowed
    assert not guard.check_tool_call("bash", {"command": "git -C /tmp add ."}, mode="plan").allowed
    assert not guard.check_tool_call("edit_file", {"path": "src\\..\\secret.py"}, mode="headless").allowed
    assert not guard.check_tool_call(
        "edit_file", {"path": "src/a.py"}, mode="headless",
        policy=MOD.HeadlessPolicy(), state=MOD.RunBudgetState(cost_usd=math.nan),
    ).allowed
    ws, store = tmp_path / "w", tmp_path / "s"
    ws.mkdir()
    undo = MOD.BashAwareShadowUndo(ws, store)
    with pytest.raises(ValueError):
        undo.rollback("../escape")
    with pytest.raises(ValueError):
        MOD.AtomicSessionCheckpointer(tmp_path / "cp", "../bad", tmp_path)
    bad_dig = "a" * 64
    bpath = store / "blobs" / "aa" / bad_dig
    bpath.parent.mkdir(parents=True, exist_ok=True)
    bpath.write_bytes(zlib.compress(b"Z" * (MOD.MAX_BLOB_BYTES + 10)))
    with pytest.raises(ValueError):
        undo._get_blob(bad_dig)
    # Semantic glob overlap: src/** vs src/auth/**
    res = MOD.SwarmWorktreeGuard.validate_launch(
        ws,
        [MOD.SwarmTask("a", "b1", ("src/**",)), MOD.SwarmTask("b", "b2", ("src/auth/**",))],
        min_free_bytes=1, min_free_inodes=1,
    )
    assert not res["ok"]
    assert any(e.startswith("overlapping_glob:") for e in res["errors"])
    # R2 F2: plan-mode bypasses
    for cmd in (
        "git -c core.pager=sh status",
        "git -ccore.fsmonitor=sh status",
        "sed -ni s/a/b/ f",
        "sed -rni s/a/b/ f",
        "find . -fprint out",
        "find . -fprintf out '%p'",
        "find . -fls out",
        'python3 -c "print(1)"',
        "python3.14 -m http.server",
        'node -e "1"',
        'perl -e "1"',
        'ruby -e "1"',
    ):
        assert not guard.check_tool_call("bash", {"command": cmd}, mode="plan").allowed, f"plan should block: {cmd}"
    # R2 F2: headless destructive bypasses
    for cmd in (
        "rm -r -f /",
        "rm --recursive --force /home",
        "rm -rf /*",
        "rm -rf /etc",
        "rm -rf /usr",
        "rm -rf /var",
        "find /tmp -exec rm -rf {} +",
        "find /tmp -execdir rm {} ;",
        """python3 -c "import shutil; shutil.rmtree('/')" """,
        """python3 -c "import os; os.remove('/etc/passwd')" """,
    ):
        assert not guard.check_tool_call("bash", {"command": cmd}, mode="headless").allowed, f"headless should block: {cmd}"
    # R2 F6: case-insensitive secret filename matching
    assert MOD._is_secret_name(".ENV")
    assert MOD._is_secret_name("KEY.PEM")
    assert MOD._is_secret_name("ID_RSA")
