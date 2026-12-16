"""Integration and unit tests for #921 (PR triage & merge gate) and #922 (post-task knowledge refresh)."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "harness" / "tool.py"
GUARD = ROOT / "harness" / "hooks" / "guard.py"


def _load(name: str, rel: str):
    path = ROOT / rel
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _init_git(repo: Path) -> None:
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True)


# ---------------------------------------------------------------------------
# #921: PR review threads & actionable code-quality bot triage + merge gate
# ---------------------------------------------------------------------------


def test_921_classify_and_extract_bots_and_threads() -> None:
    pr_watch = _load("ce_pr_watch_921", "harness/runtime/pr_watch.py")

    comments_conn = {
        "pageInfo": {"hasNextPage": False},
        "nodes": [
            {
                "id": "C_CODACY",
                "author": {"login": "codacy-production[bot]"},
                "body": "Codacy found 1 new issue: unused import in app.py",
                "isMinimized": False,
            },
            {
                "id": "C_GH_CQ",
                "author": {"login": "github-code-quality"},
                "body": "Suggestion: avoid mutable default argument on line 42",
                "isMinimized": False,
            },
            {
                "id": "C_CODECOV",
                "author": {"login": "codecov[bot]"},
                "body": "## Coverage summary: 92.4% (+0.2%)",
                "isMinimized": False,
            },
            {
                "id": "C_CLEAN_CQ",
                "author": {"login": "codacy-production[bot]"},
                "body": "Quality Gate passed: 0 new issues found.",
                "isMinimized": False,
            },
            {
                "id": "C_NO_ACTIONABLE",
                "author": {"login": "coderabbitai[bot]"},
                "body": "No actionable comments were generated in the reviewed files.",
                "isMinimized": False,
            },
            {
                "id": "C_GH_ACTIONS",
                "author": {"login": "github-actions[bot]"},
                "body": "Build log: no error detected; see coverage report.",
                "isMinimized": False,
            },
            {
                "id": "C_MIXED_INFO_WARN",
                "author": {"login": "reviewdog[bot]"},
                "body": "0 vulnerabilities. Warning: unused variable detected.",
                "isMinimized": False,
            },
            {
                "id": "C_HUMAN",
                "author": {"login": "maintainer"},
                "body": "Looks promising overall, thanks!",
                "isMinimized": False,
            },
        ],
    }
    actionable, ignored, has_next = pr_watch.extract_actionable_bot_comments(comments_conn)
    assert has_next is False
    assert [c["id"] for c in actionable] == ["C_CODACY", "C_GH_CQ", "C_MIXED_INFO_WARN"]
    assert {c["id"] for c in ignored} == {"C_CODECOV", "C_CLEAN_CQ", "C_NO_ACTIONABLE", "C_GH_ACTIONS"}

    threads_conn = {
        "pageInfo": {"hasNextPage": False},
        "nodes": [
            {
                "id": "T_OPEN",
                "isResolved": False,
                "path": "src/service.py",
                "line": 77,
                "comments": {"nodes": [{"author": {"login": "copilot-pull-request-reviewer"}, "body": "Handle None return"}]},
            },
            {
                "id": "T_CLOSED",
                "isResolved": True,
                "path": "src/old.py",
                "line": 10,
                "comments": {"nodes": [{"author": {"login": "reviewer"}, "body": "Done"}]},
            },
        ],
    }
    threads, t_next = pr_watch.extract_unresolved_threads(threads_conn)
    assert t_next is False
    assert len(threads) == 1
    assert threads[0]["path"] == "src/service.py"
    assert threads[0]["line"] == 77
    assert threads[0]["author"] == "copilot-pull-request-reviewer"


def test_921_merge_gate_blocks_open_threads_and_actionable_bots_only(tmp_path: Path) -> None:
    guard = _load("ce_guard_921", "harness/hooks/guard.py")
    base_checks = [{"name": "CI", "status": "COMPLETED", "conclusion": "SUCCESS", "isRequired": True}]

    def _ready(**extra):
        snap = {
            "number": 921,
            "checks": base_checks,
            "unresolved": 0,
            "unresolvedThreads": [],
            "actionableBotComments": [],
            "ignoredBotComments": [],
            "hasNextPage": False,
            "commentsHasNextPage": False,
            "mergeStateStatus": "CLEAN",
            "stateDir": str(tmp_path / ".chaos-engine-state"),
        }
        snap.update(extra)
        return snap

    # Clean merge when only informational bot comments remain.
    assert guard.merge_readiness_reason(_ready(ignoredBotComments=[{"author": "codecov[bot]", "body": "92%"}])) == ""

    # Unresolved thread shows path:line in refusal while keeping canonical prefix.
    thread_msg = guard.merge_readiness_reason(
        _ready(
            unresolved=1,
            unresolvedThreads=[{"id": "T1", "path": "harness/tool.py", "line": 42, "author": "codacy", "body": "Fix complexity"}],
        )
    )
    assert thread_msg.startswith("ChaosEngine refused gh pr merge: review comments are still open.")
    assert "harness/tool.py:42" in thread_msg

    # Actionable code-quality bot issue comment blocks merge until addressed or waived.
    bot_msg = guard.merge_readiness_reason(
        _ready(actionableBotComments=[{"id": "B1", "author": "codacy-production[bot]", "body": "Unused variable"}])
    )
    assert "review comments are still open" in bot_msg
    assert "codacy-production[bot]" in bot_msg

    # Owner waiver file binds to headRefOid when provided (including failing closed when headRefOid is empty).
    (tmp_path / ".chaos-engine-state").mkdir(parents=True)
    (tmp_path / ".chaos-engine-state" / "pr-bot-waiver.json").write_text(
        json.dumps({"number": 921, "headRefOid": "abc123"}), encoding="utf-8"
    )
    assert guard.merge_readiness_reason(
        _ready(headRefOid="abc123", commentsHasNextPage=True, actionableBotComments=[{"id": "B1", "author": "codacy-production[bot]", "body": "False positive"}])
    ) == ""
    assert "codacy-production[bot]" in guard.merge_readiness_reason(
        _ready(headRefOid="def456", actionableBotComments=[{"id": "B1", "author": "codacy-production[bot]", "body": "New finding"}])
    )
    assert "codacy-production[bot]" in guard.merge_readiness_reason(
        _ready(actionableBotComments=[{"id": "B1", "author": "codacy-production[bot]", "body": "Missing SHA"}])
    )

    # Boolean True in waiver file must not match PR #1.
    (tmp_path / ".chaos-engine-state" / "pr-bot-waiver.json").write_text(
        json.dumps({"number": True, "numbers": [True]}), encoding="utf-8"
    )
    assert "codacy-production[bot]" in guard.merge_readiness_reason(
        _ready(number=1, actionableBotComments=[{"id": "B1", "author": "codacy-production[bot]", "body": "Real finding"}])
    )

    # Paginated comment list without waiver fails closed.
    assert "did not fit in one page" in guard.merge_readiness_reason(_ready(headRefOid="def456", commentsHasNextPage=True))

    # Fallback when pr_watch.py helper is unavailable still fails closed on bot comments.
    with mock.patch.object(guard, "_pr_watch_triage_helpers", return_value=None):
        def fake_gh_fallback(args, cwd=None):
            if args[:2] == ["pr", "view"]:
                return {"number": 88, "url": "https://github.com/ShaftHQ/chaos-engine/pull/88", "id": "PR_88", "mergeStateStatus": "CLEAN", "statusCheckRollup": [{"name": "CI", "status": "COMPLETED", "conclusion": "SUCCESS"}], "files": []}, ""
            if args[:2] == ["api", "graphql"]:
                q = next((a for a in args if "query=" in a), "")
                if "comments(first: 100, after:" in q:
                    return {"data": {"repository": {"pullRequest": {"comments": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [{"id": "B2", "author": {"__typename": "Bot", "login": "codacy-app"}, "body": "Issue found", "isMinimized": False}]}}}}}, ""
                if "reviewThreads" in q:
                    return {"data": {"repository": {"pullRequest": {"files": {"pageInfo": {"hasNextPage": False}, "nodes": []}, "reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": []}, "comments": {"pageInfo": {"hasNextPage": True, "endCursor": "CUR1"}, "nodes": []}}}}}, ""
            return None, ""

        with mock.patch.object(guard, "_call_gh_json", side_effect=fake_gh_fallback):
            fb_snap = guard.live_merge_probe(88, repo="ShaftHQ/chaos-engine", cwd=tmp_path)
    assert fb_snap["commentsHasNextPage"] is False
    assert len(fb_snap["actionableBotComments"]) == 1


def test_921_live_merge_probe_and_cli_triage(tmp_path: Path, capsys) -> None:
    guard = _load("ce_guard_921_probe", "harness/hooks/guard.py")
    pr_watch = _load("ce_pr_watch_921_cli", "harness/runtime/pr_watch.py")

    def fake_gh(args, cwd=None):
        if args[:2] == ["pr", "view"]:
            return {
                "number": 77,
                "url": "https://github.com/ShaftHQ/chaos-engine/pull/77",
                "id": "PR_77",
                "mergeStateStatus": "CLEAN",
                "statusCheckRollup": [{"name": "CI", "status": "COMPLETED", "conclusion": "SUCCESS"}],
                "files": [{"path": "harness/runtime/pr_watch.py"}],
            }, ""
        if args[:2] == ["api", "graphql"]:
            query = args[args.index("query=")] if "query=" in args else next((a for a in args if "query=" in a), "")
            if "reviewThreads" in query:
                return {
                    "data": {
                        "repository": {
                            "pullRequest": {
                                "files": {"pageInfo": {"hasNextPage": False}, "nodes": [{"path": "harness/runtime/pr_watch.py"}]},
                                "reviewThreads": {"pageInfo": {"hasNextPage": False}, "nodes": []},
                                "comments": {
                                    "pageInfo": {"hasNextPage": False},
                                    "nodes": [
                                        {
                                            "id": "IC_1",
                                            "author": {"login": "github-code-quality[bot]"},
                                            "body": "Finding: unused helper function `_tmp`",
                                            "isMinimized": False,
                                        }
                                    ],
                                },
                            }
                        }
                    }
                }, ""
        return None, ""

    with mock.patch.object(guard, "_call_gh_json", side_effect=fake_gh):
        snap = guard.live_merge_probe(77, repo="ShaftHQ/chaos-engine", cwd=tmp_path)
    assert snap["unresolved"] == 0
    assert len(snap["actionableBotComments"]) == 1
    assert "github-code-quality" in guard.merge_readiness_reason(snap)

    # CLI triage subcommand + --strict exit code.
    rc_strict = pr_watch.main(
        ["triage", "77", "--strict"],
        fetch_triage=lambda _n: {
            "number": 77,
            "unresolvedThreads": [{"id": "T1", "path": "a.py", "line": 9, "author": "alice", "body": "Fix edge case"}],
            "actionableBotComments": [{"id": "C1", "author": "codacy-production[bot]", "body": "Issue found"}],
            "ignoredBotComments": [{"id": "C2", "author": "codecov[bot]", "body": "Coverage 90%"}],
        },
    )
    out = capsys.readouterr().out
    assert rc_strict == 1
    assert "a.py:9 (@alice)" in out
    assert "@codacy-production[bot]" in out

    # Green watch with open triage items prints summary and returns 0.
    rc_watch = pr_watch.main(
        ["77", "--until", "green", "--backoff", "1"],
        fetch=lambda _n: "green",
        sleep=lambda _s: None,
        fetch_triage=lambda _n: {
            "number": 77,
            "unresolvedThreads": [],
            "actionableBotComments": [{"id": "C1", "author": "sonarcloud[bot]", "body": "Code smell detected"}],
            "ignoredBotComments": [],
        },
    )
    w_out = capsys.readouterr().out
    assert rc_watch == 0
    assert "pr 77 green" in w_out
    assert "sonarcloud[bot]" in w_out

    # Timeout/null-PR resilience in _gh_fetch_triage.
    with mock.patch.object(pr_watch.subprocess, "run", side_effect=subprocess.TimeoutExpired(["gh"], 15)):
        t_err = pr_watch._gh_fetch_triage(77)
    assert "failed" in t_err.get("error", "")


# ---------------------------------------------------------------------------
# #922: Significance-gated post-task ChaosBrain / Wiki / Graph / MemPalace refresh
# ---------------------------------------------------------------------------


def test_922_protected_checkout_and_consumer_mode_guard(tmp_path: Path, monkeypatch) -> None:
    heal = _load("ce_heal_922_prot", "harness/runtime/chaosbrain_heal.py")
    retro = _load("ce_retro_922_prot", "harness/runtime/retro_ledger.py")

    protected = tmp_path / "protected-repo"
    protected.mkdir()
    _init_git(protected)
    (protected / "app.py").write_text("def hello():\n    return 1\n", encoding="utf-8")

    monkeypatch.setenv("CHAOS_ENGINE_PROTECTED_CHECKOUTS", str(protected))
    wb = heal.chaosbrain_writeback(protected, {"title": "Durable rule", "lessons": ["Never leak secrets in retro logs."]})
    assert wb["skipped"] is True and wb["reason"] == "protected-checkout"
    refresh = heal.post_task_knowledge_refresh(protected, changed_files=["app.py"], message="KEEP: always validate paths")
    assert refresh["skipped"] is True and refresh["reason"] == "protected-checkout"
    assert not (protected / ".memory").exists()
    assert not (protected / ".chaos-engine-state" / "graph-delta.json").exists()

    # Consumer mode must not auto-export `.chaos-engine/retro/rules.json`.
    monkeypatch.delenv("CHAOS_ENGINE_PROTECTED_CHECKOUTS", raising=False)
    consumer = tmp_path / "consumer-repo"
    consumer.mkdir()
    _init_git(consumer)
    (consumer / ".chaos-engine").mkdir()
    (consumer / ".chaos-engine-state").mkdir()
    (consumer / ".chaos-engine-state" / "consumer-mode").write_text("1\n", encoding="utf-8")
    retro._maybe_export_git_tracked(consumer)
    assert not (consumer / ".chaos-engine" / "retro" / "rules.json").exists()


def test_922_secret_redaction_significance_dedup_and_quarantine(tmp_path: Path) -> None:
    heal = _load("ce_heal_922_sec", "harness/runtime/chaosbrain_heal.py")
    bridge = _load("ce_bridge_922_sec", "harness/runtime/brain_bridge.py")
    vault = _load("ce_vault_922_sec", "harness/runtime/domain_vault.py")
    dsl = _load("ce_dsl_922_sec", "harness/runtime/domain_dsl.py")

    repo = tmp_path / "sec-repo"
    repo.mkdir()
    _init_git(repo)
    (repo / "service.py").write_text("def run():\n    return True\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True)

    # 1. Insignificant / nothing-durable summary must not write churn.
    skip_res = heal.chaosbrain_writeback(repo, {"title": "nothing-durable", "lessons": ["nothing-durable"]})
    assert skip_res["skipped"] is True and skip_res["reason"] == "insignificant-signal"
    assert not (repo / ".memory" / "events.jsonl").exists()

    # 2. Secrets in durable lessons/gotchas are redacted across Memory, MemPalace, and Wiki.
    secret_tok = "ghp_1234567890abcdefghijKLMNOPQR"
    wb = heal.chaosbrain_writeback(
        repo,
        {
            "episode_id": "EP-SEC-1",
            "title": "Sanitize outbound auth headers before caching",
            "lessons": [f"Never log api_key=supersecret99 or token {secret_tok} in metrics."],
            "technology_gotchas": [{"dependency": "pytest", "title": "Token leak", "body": f"Drop Bearer {secret_tok} headers."}],
            "changed_files": ["service.py"],
        },
    )
    assert wb["ok"] is True and wb["deduplicated"] is False
    mem_txt = (repo / ".memory" / "events.jsonl").read_text(encoding="utf-8")
    assert secret_tok not in mem_txt
    assert "supersecret99" not in mem_txt
    assert "[REDACTED]" in mem_txt
    wiki_txt = Path(wb["pillars"]["wiki_dsl"]["filed_note"]).read_text(encoding="utf-8")
    assert secret_tok not in wiki_txt and "supersecret99" not in wiki_txt

    # 3. MemPalace KG and tunnels deduplicate identical active records.
    t1 = bridge.kg_record(repo, subject="svc", predicate="uses", obj="cache", wing="w1", room="r1")
    t2 = bridge.kg_record(repo, subject="svc", predicate="uses", obj="cache", wing="w1", room="r1")
    assert t1["deduplicated"] is False and t2["deduplicated"] is True
    l1 = bridge.tunnel_link(repo, source_room="r1", target_room="r2", label="relates", wing="w1")
    l2 = bridge.tunnel_link(repo, source_room="r1", target_room="r2", label="relates", wing="w1")
    assert l1["deduplicated"] is False and l2["deduplicated"] is True

    # 4. Wiki file_back deduplicates identical updates and tracks supersession on evolution.
    fb1 = vault.file_back(repo, title="Cache Policy", kind="decision", body="Use LRU cache with 60s TTL.", sync=False)
    fb2 = vault.file_back(repo, title="Cache Policy", kind="decision", body="Use LRU cache with 60s TTL.", sync=False)
    assert fb1["deduplicated"] is False and fb2["deduplicated"] is True
    fb3 = vault.file_back(repo, title="Cache Policy", kind="decision", body="Switch to LFU cache with 120s TTL.", sync=False)
    assert fb3["deduplicated"] is False
    policy_md = Path(fb3["path"]).read_text(encoding="utf-8")
    assert "supersedes:" in policy_md and "Switch to LFU cache" in policy_md

    # 5. Quarantined wiki notes (unquoted & quoted) must be excluded from MemPalace/Graphify store sync.
    q_dir = vault._kb_wiki_dir(repo) / "decisions"
    q_dir.mkdir(parents=True, exist_ok=True)
    (q_dir / "untrusted-poison.md").write_text(
        "---\ntitle: Untrusted\ntype: decision\ntags: []\nsources: [\"web\"]\nupdated_at: 2026-12-16\n"
        'verified_by: web\ntrust: "quarantined"\ncode_anchors: ["service.py::run"]\n---\n\n# Untrusted\n\nBad advice.\n',
        encoding="utf-8",
    )
    dsl.sync_untracked_overlay_to_stores(repo)
    bridge.sync_vault_links(repo)
    assert bridge.kg_query(repo, "untrusted-poison")["triples"] == []
    assert bridge.kg_query(repo, "service.py::run")["triples"] == []

    # Active summary is placed first in updated wiki notes and github_pat_ is scrubbed.
    fb4 = vault.file_back(repo, title="Token Check", kind="decision", body="Reject github_pat_1234567890abcdefghijklmnop leaks.", sync=False)
    assert "github_pat_" not in Path(fb4["path"]).read_text(encoding="utf-8")
    assert "Prior History" in policy_md and policy_md.index("Switch to LFU cache") < policy_md.index("Use LRU cache")


def test_922_graph_delta_md_nonpy_delete_pruning_and_task_hook(tmp_path: Path) -> None:
    stores = _load("ce_stores_922", "harness/runtime/stores.py")
    bridge = _load("ce_bridge_922_graph", "harness/runtime/brain_bridge.py")
    heal = _load("ce_heal_922_post", "harness/runtime/chaosbrain_heal.py")
    guard = _load("ce_guard_922_hook", "harness/hooks/guard.py")

    repo = tmp_path / "delta-repo"
    repo.mkdir()
    _init_git(repo)
    (repo / "docs").mkdir()
    (repo / "docs" / "guide.md").write_text("# Setup Guide\n\nSee [[index]].\n", encoding="utf-8")
    (repo / "widget.ts").write_text("export class WidgetBox {\n  render() {}\n}\n", encoding="utf-8")
    # Seed a base graph.json containing a deleted file node that delta must prune on read.
    gout = repo / "graphify-out"
    gout.mkdir()
    (gout / "graph.json").write_text(
        json.dumps({"nodes": [{"id": "deleted.py::Ghost", "label": "Ghost", "source_file": "deleted.py"}], "edges": []}),
        encoding="utf-8",
    )

    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / ".github" / "workflows" / "ci.yml").write_text("name: CI\n", encoding="utf-8")
    stores.refresh_graph_staleness_metadata(repo, ["docs/guide.md", "widget.ts", "deleted.py", ".github/workflows/ci.yml", "../outside.py", "docs/../../etc/passwd"])
    loaded = bridge.load_graph_json(repo)
    node_ids = {str(n.get("id")) for n in loaded["nodes"]}
    assert "deleted.py::Ghost" not in node_ids
    assert "docs/guide.md::h:Setup Guide" in node_ids
    assert "widget.ts::WidgetBox" in node_ids
    assert "file:.github/workflows/ci.yml" in node_ids
    delta_raw = json.loads((repo / ".chaos-engine-state" / "graph-delta.json").read_text(encoding="utf-8"))
    assert "../outside.py" not in delta_raw["files"] and "outside.py" not in delta_raw["files"]
    assert "docs/../../etc/passwd" not in delta_raw["files"]

    # post_task_knowledge_refresh writes delta once and deduplicates repeat calls.
    r1 = heal.post_task_knowledge_refresh(
        repo,
        session_id="sess-922",
        changed_files=["widget.ts"],
        message="- KEEP: isolate per-test state directories to prevent fixture races.",
        allow_background=False,
    )
    assert r1["ok"] is True and r1["deduplicated"] is False
    r2 = heal.post_task_knowledge_refresh(
        repo,
        session_id="sess-922",
        changed_files=["widget.ts"],
        message="- KEEP: isolate per-test state directories to prevent fixture races.",
        allow_background=False,
    )
    assert r2["ok"] is True and r2["deduplicated"] is True

    # Guard TaskCompleted hook updates delta safely and exits 0.
    hook_event = json.dumps({
        "hook_event_name": "TaskCompleted",
        "session_id": "hook-sess-922",
        "cwd": str(repo),
        "last_assistant_message": "- KEEP: validate generated manifests cleanly before push.",
    })
    prev_stdin = sys.stdin
    stdout = io.StringIO()
    sys.stdin = io.StringIO(hook_event)
    try:
        with redirect_stdout(stdout):
            rc = guard.main()
    finally:
        sys.stdin = prev_stdin
    assert rc == 0
