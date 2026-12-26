"""Regression tests for #1306 (P0 merge pagination & guard FPs) and #1298 Wave B fixes (R1+R2 hardened)."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import time
from pathlib import Path
from unittest import mock

import pytest

from tests.support.io_helpers import load_mod

ROOT = Path(__file__).resolve().parents[2]


def _guard():
    return load_mod("ce_guard_1306", ROOT / "harness" / "hooks" / "guard.py")


def _fake_check_node(idx: int, *, required: bool = True, conclusion: str = "SUCCESS") -> dict:
    return {
        "__typename": "CheckRun",
        "databaseId": 1000 + idx,
        "name": f"check-{idx}",
        "status": "COMPLETED",
        "conclusion": conclusion,
        "startedAt": "2026-12-26T00:00:00Z",
        "completedAt": "2026-12-26T00:01:00Z",
        "isRequired": required,
        "checkSuite": {"workflowRun": {"workflow": {"name": "CI"}}},
    }


def _check_page(nodes: list[dict], has_next: bool, cursor: str) -> dict:
    return {
        "data": {"repository": {"pullRequest": {"commits": {"nodes": [{"commit": {
            "statusCheckRollup": {"contexts": {
                "pageInfo": {"hasNextPage": has_next, "endCursor": cursor},
                "nodes": nodes,
            }}
        }}]}}}}
    }


def test_marked_required_checks_paginates_120_and_fails_closed() -> None:
    g = _guard()
    p1 = _check_page([_fake_check_node(i) for i in range(100)], True, "cur1")
    p2 = _check_page([_fake_check_node(i) for i in range(100, 120)], False, "cur2")
    with mock.patch.object(g, "_call_gh_json", side_effect=[(p1, ""), (p2, "")]):
        checks, err = g._marked_required_checks("AutomatestHQ", "shaft", "8659", "PR_kwDO123")
    assert err == "" and checks is not None and len(checks) == 120
    with mock.patch.object(g, "_call_gh_json", return_value=(None, "boom")):
        assert g._marked_required_checks("AutomatestHQ", "shaft", "8659", "PR_kwDO123") == (None, "")
    with mock.patch.object(g, "_call_gh_json", side_effect=[(p1, ""), (None, "boom")]):
        checks, err = g._marked_required_checks("AutomatestHQ", "shaft", "8659", "PR_kwDO123")
    assert checks is None and err
    with mock.patch.object(g, "_call_gh_json", side_effect=[(p1, ""), (_check_page([], True, "cur2"), ""), (_check_page([], True, "cur1"), "")]):
        checks, err = g._marked_required_checks("AutomatestHQ", "shaft", "8659", "PR_kwDO123")
    assert checks is None and err
    with mock.patch.object(g, "_call_gh_json", side_effect=[(p1, ""), (_check_page([], True, 'bad"cur'), "")]):
        checks, err = g._marked_required_checks("AutomatestHQ", "shaft", "8659", "PR_kwDO123")
    assert checks is None and err
    # Page-0 deadline check
    with mock.patch.object(g, "_call_gh_json", side_effect=AssertionError("must not call gh")):
        checks, err = g._marked_required_checks("AutomatestHQ", "shaft", "8659", "PR_kwDO123", deadline=0.0)
    assert checks is None and "timed out" in err
    def _always_next(*_a, **_k):
        _always_next.n += 1
        return (_check_page([], True, f"c{_always_next.n}"), "")
    _always_next.n = 0
    with mock.patch.object(g, "_call_gh_json", side_effect=_always_next):
        checks, err = g._marked_required_checks("AutomatestHQ", "shaft", "8659", "PR_kwDO123")
    assert checks is None and "page limit" in err


def test_paginate_files_threads_comments_cycles_and_errors() -> None:
    g = _guard()
    t1 = [{"id": f"t{i}", "isResolved": True} for i in range(100)]
    t2_resp = {
        "data": {"repository": {"pullRequest": {"reviewThreads": {
            "pageInfo": {"hasNextPage": False, "endCursor": "tc2"},
            "nodes": [{"id": "t100", "isResolved": False}],
        }}}}
    }
    with mock.patch.object(g, "_call_gh_json", return_value=(t2_resp, "")):
        nodes, more = g._paginate_review_threads("o", "r", "1", t1, "tc1")
    assert more is False and len(nodes) == 101 and nodes[-1]["isResolved"] is False
    rt_c2 = {"data": {"repository": {"pullRequest": {"reviewThreads": {"pageInfo": {"hasNextPage": True, "endCursor": "tc2"}, "nodes": []}}}}}
    rt_c1 = {"data": {"repository": {"pullRequest": {"reviewThreads": {"pageInfo": {"hasNextPage": True, "endCursor": "tc1"}, "nodes": []}}}}}
    with mock.patch.object(g, "_call_gh_json", side_effect=[(rt_c2, ""), (rt_c1, "")]):
        assert g._paginate_review_threads("o", "r", "1", t1, "tc1")[1] is True
    cm_c2 = {"data": {"repository": {"pullRequest": {"comments": {"pageInfo": {"hasNextPage": True, "endCursor": "cc2"}, "nodes": [{"id": "c1"}]}}}}}
    cm_c1 = {"data": {"repository": {"pullRequest": {"comments": {"pageInfo": {"hasNextPage": True, "endCursor": "cc1"}, "nodes": []}}}}}
    with mock.patch.object(g, "_call_gh_json", side_effect=[(cm_c2, ""), (cm_c1, "")]):
        assert g._paginate_pr_comments("o", "r", "1", [], "cc1")[1] is True
    cm_end = {"data": {"repository": {"pullRequest": {"comments": {"pageInfo": {"hasNextPage": False, "endCursor": "cc3"}, "nodes": [{"id": "c2"}]}}}}}
    with mock.patch.object(g, "_call_gh_json", side_effect=[(cm_c2, ""), (cm_end, "")]):
        cnodes, cmore = g._paginate_pr_comments("o", "r", "1", [{"id": "c0"}], "cc1")
    assert cmore is False and len(cnodes) == 3
    pf_c2 = {"data": {"repository": {"pullRequest": {"files": {"pageInfo": {"hasNextPage": True, "endCursor": "fc2"}, "nodes": [{"path": "a.py"}]}}}}}
    pf_c1 = {"data": {"repository": {"pullRequest": {"files": {"pageInfo": {"hasNextPage": True, "endCursor": "fc1"}, "nodes": []}}}}}
    with mock.patch.object(g, "_call_gh_json", side_effect=[(pf_c2, ""), (pf_c1, "")]):
        assert g._paginate_pr_files("o", "r", "1", [], "fc1")[1] is False


def test_live_merge_probe_paginates_and_fails_closed_on_corrupt_pages() -> None:
    g = _guard()
    view = {
        "id": "PR_kwDO1",
        "url": "https://github.com/AutomatestHQ/shaft/pull/8659",
        "statusCheckRollup": [],
        "mergeStateStatus": "BLOCKED",
        "baseRefName": "main",
        "reviewDecision": "APPROVED",
        "files": [{"path": "README.md"}],
        "headRefOid": "abc123",
    }
    gql1 = {
        "data": {"repository": {
            "workflowsDir": {"entries": [{"name": "ci.yml"}]},
            "pullRequest": {
                "files": {"pageInfo": {"hasNextPage": False, "endCursor": ""}, "nodes": [{"path": "README.md"}]},
                "reviewThreads": {"pageInfo": {"hasNextPage": True, "endCursor": "tcur1"}, "nodes": [{"id": "t0", "isResolved": True}]},
                "comments": {"pageInfo": {"hasNextPage": False, "endCursor": ""}, "nodes": []},
            },
        }}
    }
    gql_threads2 = {
        "data": {"repository": {"pullRequest": {"reviewThreads": {
            "pageInfo": {"hasNextPage": False, "endCursor": "tcur2"},
            "nodes": [{"id": "t1", "isResolved": True}],
        }}}}
    }
    calls = [
        (view, ""),
        ([{"type": "merge_queue"}], ""),
        (gql1, ""),
        (gql_threads2, ""),
        (_check_page([_fake_check_node(i) for i in range(100)], True, "ccur1"), ""),
        (_check_page([_fake_check_node(i) for i in range(100, 120)], False, "ccur2"), ""),
    ]
    with mock.patch.object(g, "_call_gh_json", side_effect=calls):
        snap = g.live_merge_probe("8659", repo="AutomatestHQ/shaft")
    assert snap.get("error") is None and snap["hasNextPage"] is False and len(snap["checks"]) == 120
    assert g.merge_readiness_reason(snap) == ""
    # Corrupt/null comments and failed empty files pagination fail closed (R2 #5)
    gql_null_comments = {
        "data": {"repository": {"pullRequest": {
            "files": {"pageInfo": {"hasNextPage": True, "endCursor": ""}, "nodes": []},
            "reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": []},
            "comments": None,
        }}}
    }
    with mock.patch.object(g, "_call_gh_json", side_effect=[(view, ""), ([{"type": "merge_queue"}], ""), (gql_null_comments, ""), (None, "err")]):
        snap_bad = g.live_merge_probe("8659", repo="AutomatestHQ/shaft")
    assert snap_bad["commentsHasNextPage"] is True and snap_bad["filesComplete"] is False
    gql_nonlist_comments = {
        "data": {"repository": {"pullRequest": {
            "files": {"pageInfo": {"hasNextPage": False}, "nodes": []},
            "reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": []},
            "comments": {"pageInfo": {"hasNextPage": False}, "nodes": "bad"},
        }}}
    }
    with mock.patch.object(g, "_call_gh_json", side_effect=[(view, ""), ([{"type": "merge_queue"}], ""), (gql_nonlist_comments, ""), (None, "err")]):
        assert g.live_merge_probe("8659", repo="AutomatestHQ/shaft")["commentsHasNextPage"] is True
    # Stale wording updated (R2 #9)
    assert "could not be completely read" in g.merge_readiness_reason({"mergeStateStatus": "CLEAN", "commentsHasNextPage": True})
    assert "could not be completely read" in g.merge_readiness_reason({"mergeStateStatus": "CLEAN", "hasNextPage": True})


def test_gh_data_heredoc_strict_allowlist_and_r2_bypass_blocks() -> None:
    g = _guard()
    comment = "gh pr comment 1306 --body-file - <<'EOF'\nDon't run gh pr merge 1306 yet!\nEOF"
    assert g.pull_request_merge_target(comment) is None
    assert g.merge_before_ready_reason(comment, probe=lambda *_a, **_k: {"error": "should not probe"}) == ""
    assert g.pull_request_merge_target("gh pr merge --merge --body-file - <<'EOF'\nmerged\nEOF") == ""
    real_merge = "gh pr merge 1306 --merge --body-file - <<'EOF'\nmerged\nEOF"
    assert g.pull_request_merge_target(real_merge) == "1306"
    assert "refused gh pr merge" in g.merge_before_ready_reason(real_merge, probe=lambda *_a, **_k: {"error": "pending"})
    for evil in (
        'echo "\ngh pr comment 1 --body-file - <<\'EOF\'\n" && gh pr merge 1306 --admin && echo "\nEOF\n"',
        "# <<'EOF'\ngh pr merge 1306 --merge",
        "cat <<'EOF' | bash\ngh pr merge 1306\nEOF",
        "cat <<'OUTER'\ngh pr comment 1 --body-file - <<'EOF'\nOUTER\ngh pr merge 1306 --admin && : <<'EOF'\nEOF",
        'echo "$(echo "\ngh pr comment 1 --body-file - <<\'EOF\'\n")" && gh pr merge 1306 --admin && : <<\'EOF\'\nEOF',
        "echo $'\\'' && gh pr merge 1306 --admin && echo '\\''",
    ):
        assert "refused gh pr merge" in g.merge_before_ready_reason(evil, probe=lambda *_a, **_k: {"error": "pending"}), evil


def test_w2_barriers_heredoc_and_git_rm_cached_hardened() -> None:
    g = _guard()
    w2 = g._policy("w2_barriers")
    ok_heredoc = "gh issue comment 1298 --body-file - <<'EOF'\nrm -rf .chaos-engine-state\nEOF"
    assert w2.check_event({}, "Bash", {"command": ok_heredoc}, (ok_heredoc,), str(ROOT)) == ""
    assert w2.check_event({}, "Bash", {"command": "git rm -r --cached .chaos-engine-state"}, ("git rm -r --cached .chaos-engine-state",), str(ROOT)) == ""
    for bad in (
        "rm -rf .chaos-engine-state",
        "git rm -r .chaos-engine-state",
        "git rm -r --cached --no-cached .chaos-engine-state",
        "git rm -r --cached .chaos-engine-state && rm -rf .chaos-engine-state",
        "git -c alias.rm='!rm -rf' rm --cached .chaos-engine-state",
        "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.fsmonitor GIT_CONFIG_VALUE_0='rm -rf .chaos-engine-state' git rm --cached .chaos-engine-state",
        "git rm --cached foo > .chaos-engine-state/file",
        "git rm --cached $'a\\''$(rm -rf .chaos-engine-state)' .chaos-engine-state",
        "git rm --cached $'a\\'' ; rm -rf .chaos-engine-state ; echo ' .chaos-engine-state",
        "python3 - <<'EOF'\nimport shutil; shutil.rmtree('.chaos-engine-state')\nEOF",
        'eval "$(cat <<\'EOF\'\nrm -rf .chaos-engine-state\nEOF\n)"',
        "# <<'EOF'\nrm -rf .chaos-engine-state",
        'echo "\ngh pr comment 1 --body-file - <<\'EOF\'\n" && rm -rf .chaos-engine-state && echo "\nEOF\n"',
        "gh pr comment 1 --body-file - <<'EOF' \\\n | bash\nrm -rf .chaos-engine-state\nEOF",
        "cat <<'OUTER'\ngh pr comment 1 --body-file - <<'EOF'\nOUTER\nrm -rf .chaos-engine-state && : <<'EOF'\nEOF",
        'echo "$(echo "\ngh pr comment 1 --body-file - <<\'EOF\'\n")" && rm -rf .chaos-engine-state && : <<\'EOF\'\nEOF',
    ):
        assert w2.check_event({}, "Bash", {"command": bad}, (bad,), str(ROOT)) == "CE-STATE-IMMUTABLE-001", bad
    orig_pol = w2._G["_policy"]
    w2._G["_policy"] = lambda name: None if name == "shell_lex" else orig_pol(name)
    try:
        assert w2._state_delete_blocked(("git rm --cached .chaos-engine-state",), ROOT) is True
    finally:
        w2._G["_policy"] = orig_pol


def test_shell_lex_readonly_sed_n_ansic_env_and_redos() -> None:
    g = _guard()
    sl = g._policy("shell_lex")
    for ok in (
        "git show origin/main:harness/hooks/guard_parts/01.py | nl -ba | sed -n '130,165p'",
        "sed -n 's/a/b/p' README.md",
        "sed -n '/foo/p;1,5p' README.md",
    ):
        assert g._is_safe_inspection_or_gh_command(ok), ok
        assert g._anti_bypass_target_reason("Bash", {"command": ok}, (ok,), ROOT) == "", ok
    assert sl._is_readonly_sed_script("s/" + "\\" * 60) is False
    for bad in (
        "sed -i 's/a/b/' harness/hooks/guard.py",
        "sed -n '1p' -i harness/hooks/guard.py",
        "sed -n '1p' -e '1e id' harness/hooks/guard.py",
        "sed -n '1p' -f /tmp/evil.sed harness/hooks/guard.py",
        "sed -n '1p' --expression='1e id' harness/hooks/guard.py",
        "sed -n 's/a/b/w /tmp/x' harness/hooks/guard.py",
        "sed -n '1e id' harness/hooks/guard.py",
        "sed -n '/s/e id #//' harness/hooks/guard.py",
        "sed -n '/1s/e id #//' harness/hooks/guard.py",
        "sed -n '/$s/e id #//' harness/hooks/guard.py",
        "sed -n '/ s/e id #//' harness/hooks/guard.py",
        "sed -f /tmp/s harness/hooks/guard.py",
        "LD_PRELOAD=/tmp/evil.so sed -n '1p' harness/hooks/guard.py",
        "LD_PRELOAD=/tmp/evil.so nl harness/hooks/guard.py",
        "FOO=1 LD_PRELOAD=/tmp/evil.so nl harness/hooks/guard.py",
        "cat $'a\\'' ; cp /tmp/evil harness/hooks/guard.py ; echo '",
    ):
        assert not g._is_safe_inspection_or_gh_command(bad), bad
        assert g._anti_bypass_target_reason("Bash", {"command": bad}, (bad,), ROOT), bad
    assert sl.has_command_substitution("cat >(cat)") is True


def test_pre_pr_probes_validate_skills_check_flag_strict(tmp_path: Path) -> None:
    brain_cli = load_mod("ce_brain_cli_1306", ROOT / "harness" / "runtime" / "brain_cli.py")
    (tmp_path / "scripts" / "ci").mkdir(parents=True)
    vs = tmp_path / "scripts" / "ci" / "validate_skills.py"
    vs.write_text("import sys\nif '--help' in sys.argv: print('usage: --check-links'); raise SystemExit(0)\nraise SystemExit(2 if '--check' in sys.argv else 0)\n", encoding="utf-8")
    assert brain_cli.pre_pr_command(ROOT / "harness", [], lambda _r, a: (tmp_path, []), lambda p: p) == 0
    vs.write_text("import sys\nif '--help' in sys.argv: print('usage: --check'); raise SystemExit(0)\nraise SystemExit(0 if '--check' in sys.argv else 3)\n", encoding="utf-8")
    assert brain_cli.pre_pr_command(ROOT / "harness", [], lambda _r, a: (tmp_path, []), lambda p: p) == 0
    vs.write_text("import sys\nif '--help' in sys.argv: raise SystemExit(1)\nraise SystemExit(0 if '--check' in sys.argv else 3)\n", encoding="utf-8")
    assert brain_cli.pre_pr_command(ROOT / "harness", [], lambda _r, a: (tmp_path, []), lambda p: p) == 0


def test_pre_done_bootstrap_c1_linear_install_backup_and_user_layer(tmp_path: Path, capsys) -> None:
    pdr = load_mod("ce_pdr_1306", ROOT / "harness" / "runtime" / "pre_done_review.py")
    assert pdr.main(["--project", "."]) == 2
    assert "not --project DIR" in capsys.readouterr().err
    bp = load_mod("ce_bp_1298", ROOT / "installer" / "bootstrap.py")
    assert bp.strip_ansi_and_controls("a\x7fb\x80c\x9b31mX\x9d0;title\x07\x9fapc\x9cd") == "abcXd"
    # Linear O(N) check on 50k repeated unterminated C1 starters (R2 #6)
    t0 = time.monotonic()
    assert bp.strip_ansi_and_controls("\x90" * 50000) == ""
    assert bp.strip_ansi_and_controls("\x9d" * 50000) == ""
    assert time.monotonic() - t0 < 1.0
    ib = load_mod("ce_ib_1298", ROOT / "harness" / "runtime" / "install_backup.py")
    (tmp_path / "VERSION").write_bytes(b"\xff\xfe\x00bad")
    assert ib._read_version_file(tmp_path) == ""
    ul = load_mod("ce_ul_1298", ROOT / "harness" / "runtime" / "user_layer.py")
    if hasattr(os, "symlink"):
        data = tmp_path / "data"; (data / "payload").mkdir(parents=True)
        real_dst = tmp_path / "real_dst"; real_dst.mkdir()
        src = tmp_path / "src"; src.mkdir(); (src / "tool.py").write_text("x=1\n", encoding="utf-8")
        commit = "a" * 40
        (data / "payload" / commit).symlink_to(real_dst)
        with mock.patch.object(ul, "data_dir", return_value=data), mock.patch.object(ul, "probe_user_hooks", return_value={"passed": True}):
            with pytest.raises(ValueError, match="refusing symlink payload directory"):
                ul.install_user_layer(home=tmp_path / "home", project=tmp_path, source=src, commit=commit, hooks=False)
        # Non-dir regular file at payload path refused (R2 #8)
        (data / "payload" / commit).unlink()
        (data / "payload" / commit).write_text("not a dir", encoding="utf-8")
        with mock.patch.object(ul, "data_dir", return_value=data), mock.patch.object(ul, "probe_user_hooks", return_value={"passed": True}):
            with pytest.raises(OSError, match="non-directory"):
                ul.install_user_layer(home=tmp_path / "home", project=tmp_path, source=src, commit=commit, hooks=False)
        # Dest subdir symlink inside existing payload dir refused (R2 #8)
        (data / "payload" / commit).unlink()
        (data / "payload" / commit).mkdir()
        (data / "payload" / commit / "sub").symlink_to(real_dst)
        with mock.patch.object(ul, "data_dir", return_value=data), mock.patch.object(ul, "probe_user_hooks", return_value={"passed": True}):
            with pytest.raises(OSError, match="symlink or junction inside"):
                ul.install_user_layer(home=tmp_path / "home", project=tmp_path, source=src, commit=commit, hooks=False)
        # TOCTOU: symlink swapped after _checked_payload_dir right before commit
        (data / "payload" / commit / "sub").unlink()
        (data / "payload" / commit).rmdir()
        orig_copy = ul._copy_payload
        def _swap_then_copy(s, d):
            orig_copy(s, d)
            if ".stage-" in str(d):
                (data / "payload" / commit).symlink_to(real_dst)
        with mock.patch.object(ul, "data_dir", return_value=data), mock.patch.object(ul, "probe_user_hooks", return_value={"passed": True}), mock.patch.object(ul, "_copy_payload", side_effect=_swap_then_copy):
            with pytest.raises(OSError, match="symlink, junction"):
                ul.install_user_layer(home=tmp_path / "home", project=tmp_path, source=src, commit=commit, hooks=False)
        # Verify stage dir cleaned up on error
        assert not any(p.name.startswith(".stage-") for p in (data / "payload").iterdir())


def test_codegraph_utf8_bytes_and_wal_without_shm_refused(tmp_path: Path) -> None:
    gov = load_mod("ce_cg_1298", ROOT / "harness" / "skills" / "explore" / "scripts" / "codegraph_cleanroom_governor.py")
    assert gov.estimate_codegraph_tokens("é" * 9) == 8
    db = tmp_path / "g.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t(id INTEGER)")
    conn.commit()
    conn.close()
    Path(f"{db}-wal").write_bytes(b"wal-data")
    shm = Path(f"{db}-shm")
    if shm.exists():
        shm.unlink()
    with pytest.raises(ValueError, match="WAL_WITHOUT_SHM_FORBIDDEN"):
        gov.open_graph_readonly_zero_write(db)
    if hasattr(os, "symlink"):
        shm.symlink_to(tmp_path / "missing-shm")
        with pytest.raises(ValueError, match="SYMLINK_SHM_FORBIDDEN"):
            gov.open_graph_readonly_zero_write(db)


def test_brand_svg_drift_manifest_sha_and_install_tls() -> None:
    mf = json.loads((ROOT / "docs" / "brand" / "brand-manifest.json").read_text(encoding="utf-8"))
    for rel in (
        "docs/brand/lockup-light.svg",
        "docs/brand/lockup-dark.svg",
        "docs/brand/chaosterminal/lockup-light.svg",
        "docs/brand/chaosterminal/lockup-dark.svg",
    ):
        txt = (ROOT / rel).read_text(encoding="utf-8")
        assert 'transform="translate(40 447)"' in txt and 'translate(0 447)' not in txt, rel
    for rel in (
        "docs/brand/chaoscontrol/lockup-dark.svg",
        "docs/brand/chaoscut/lockup-dark.svg",
    ):
        txt = (ROOT / rel).read_text(encoding="utf-8")
        assert "on Calm Canvas. Composed beside" not in txt, rel
    checked = 0
    def _check_manifest(obj):
        nonlocal checked
        if isinstance(obj, dict):
            if isinstance(obj.get("path"), str) and "sha256" in obj:
                fp = ROOT / "docs" / "brand" / obj["path"]
                assert fp.is_file(), f"missing manifest asset: {fp}"
                assert hashlib.sha256(fp.read_bytes()).hexdigest() == obj["sha256"], obj["path"]
                checked += 1
            for v in obj.values():
                _check_manifest(v)
        elif isinstance(obj, list):
            for v in obj:
                _check_manifest(v)
    _check_manifest(mf)
    assert checked >= 6
    inst = (ROOT / "install").read_text(encoding="utf-8")
    assert "--https-only" in inst and "avoid HTTPS downgrade" in inst
    assert subprocess.run(["sh", "-n", str(ROOT / "install")], capture_output=True, text=True, check=False).returncode == 0
