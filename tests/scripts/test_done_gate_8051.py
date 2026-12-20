"""Mechanical done gate (#8051, #8032 R1, #8048 R3/R6). Shipped command and functions."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root, tool_entry, references_root  # noqa: E402
sys.path.insert(0, str(runtime_root(ROOT)))

import dod  # noqa: E402
import pre_done_review  # noqa: E402


def _clean(**extra) -> dict:
    obs = {"proofs": [{"id": "pytest", "ran": True, "exit": 0}], "sources": ["honesty.py"], "tests": ["tests/scripts/test_honesty_8062.py"], }
    obs.update(extra)
    return obs


def test_open_pr_count_skipped_fails():
    reasons = pre_done_review.mechanical_problems(_clean(pr_create=True))
    assert "open-PR count skipped before create" in reasons


def test_required_proof_missing_fails():
    reasons = pre_done_review.mechanical_problems({"proof_required": True, "proofs": []})
    assert "required proof missing" in reasons


def test_sources_without_tests_fail():
    reasons = pre_done_review.mechanical_problems({"proofs": [{"id": "pytest", "ran": True, "exit": 0}], "sources": ["a.py"], "tests": []})
    assert "sources without tests" in reasons


def test_clean_fixture_passes():
    assert pre_done_review.mechanical_problems(_clean(pr_create=True, open_pr_count=1)) == []


def test_gate_cli_fails_when_rule_skipped(tmp_path: Path, capsys):
    path = tmp_path / "obs.json"
    path.write_text(json.dumps(_clean(pr_create=True)), encoding="utf-8")
    assert pre_done_review.main(["--gate", str(path)]) == 1
    assert "open-PR count skipped before create" in capsys.readouterr().out


def test_tool_py_pre_done_gate_fails_when_rule_skipped(tmp_path: Path):
    import subprocess

    path = tmp_path / "obs.json"
    path.write_text(json.dumps(_clean(pr_create=True)), encoding="utf-8")
    completed = subprocess.run([sys.executable, str(tool_entry(ROOT)), "pre-done", "--gate", str(path)], cwd=ROOT, capture_output=True, text=True, check=False, )
    assert completed.returncode == 1
    assert "open-PR count skipped before create" in completed.stdout


def test_unverified_write_needs_waiver():
    bare = pre_done_review.mechanical_problems(_clean(write_target="skill", verified_write=False))
    assert "anti-compounding: unverified write" in bare
    waived = pre_done_review.mechanical_problems(_clean(write_target="skill", verified_write=False, anti_compound_waiver="owner kept it a note"))
    assert "anti-compounding: unverified write" not in waived
    assert waived == []


def test_outbound_disclose_needs_check_or_waiver():
    bare = pre_done_review.mechanical_problems(_clean(outbound=True, agent_drafted=True, disclosed=False, claims=["ships Friday"], checked_claims=[]))
    assert "outbound disclose missing" in bare
    assert "outbound unchecked claims" in bare
    waived = pre_done_review.mechanical_problems(_clean(outbound=True, agent_drafted=True, disclosed=False, claims=["ships Friday"], outbound_waiver="not a send", ))
    assert waived == []


def test_agentic_pr_without_done_gate_fails_validator():
    rows = dod.evaluate({"pr": {"labels": [{"name": "bug"}], "body": "<!-- chaos-engine:agentic -->\n\nFixes #1\n", "files": [], }, "checks": [], })
    assert dod.exit_code(rows) == 1
    assert any(name == "done-gate" and status == "gap" for name, status, _detail in rows)


def test_human_pr_is_exempt():
    rows = dod.evaluate({"pr": {"labels": [{"name": "bug"}], "body": "Fixes #1\n", "files": []}, "checks": [], "human": True})
    assert dod.exit_code(rows) == 0
    assert any(name == "done-gate" and status == "ok" for name, status, _detail in rows)
    marked = dod.evaluate({"pr": {"labels": [{"name": "bug"}], "body": "<!-- chaos-engine:agentic -->\n\nFixes #1\n\ndone-gate: pass\n", "files": [], }, "checks": [], })
    assert any(name == "done-gate" and status == "ok" for name, status, _detail in marked)


def test_bot_entry_catalogue_names_a_command_per_mechanical_row():
    text = (references_root(ROOT) / "bot-entry.md").read_text(encoding="utf-8")
    assert "## Mechanical gates" in text
    for command in ("tool.py pre-done --gate", "tool.py dod", "tool.py delete-check", "tool.py resume", ):
        assert command in text
    assert "Judgement stays prose" in text


def test_bot_entry_ships_hookless_sync_rules():
    text = (references_root(ROOT) / "bot-entry.md").read_text(encoding="utf-8")
    for phrase in (
        "Never arm `gh pr merge --auto`",
        "gh pr merge --merge",
        "required checks are green",
        "owner has authorized the merge",
        "tool.py ethics-check",
        "assessment submit",
        "live answer-feed",
        "exit 0",
        "exit 2",
        "live_feed",
        "tool.py checkpoint TASK STEP --start --spec PATH",
        "spec-<task>.md",
        "## Session cap",
        "tool.py dod <PR>",
        "Definition of Done",
        "Fresh worktree",
        ".chaos-engine/runtime/",
        "--no-verify",
        "workflows/10-pr-scope-check-h-pr-scope.md#commit-identity-h-identity",
        "tool.py signoff-verify",
    ):
        assert phrase in text, phrase


def test_issue_712_git_consolidate_bloat_and_signoff_verify(tmp_path: Path) -> None:
    import json, subprocess
    from runtime import git_consolidate, signoff_verify

    # 1. Binary bloat > 1 MiB + secret rejection
    src = tmp_path / "src_repo"
    src.mkdir()
    subprocess.run(["git", "-C", str(src), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(src), "config", "user.name", "T"], check=True)
    subprocess.run(["git", "-C", str(src), "config", "user.email", "t@example.com"], check=True)
    (src / "big.bin").write_bytes(b"x" * 1024)
    (src / "cfg.txt").write_text("AKIA" + "0123456789ABCDEF\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(src), "add", "."], check=True)
    subprocess.run(["git", "-C", str(src), "commit", "-q", "-m", "seed"], check=True)

    rc_fail, plan = git_consolidate.plan_consolidation([src], target=tmp_path / "mono", max_blob_bytes=512, retire_sources=True, confirm_token="")
    assert rc_fail == 2
    assert plan["binary_bloat_quarantine"]
    assert plan["secret_hits"]
    assert any("confirm-token" in r for r in plan["reasons"])

    (src / "cfg.txt").unlink()
    rc_ok, clean_plan = git_consolidate.plan_consolidation([src], target=tmp_path / "mono", max_blob_bytes=2048, retire_sources=True, confirm_token="HUMAN-YES", remote_verified=True)
    assert rc_ok == 0, clean_plan

    # 2. signoff-verify SHA-256 tamper & self-review gates
    art = tmp_path / "deck.md"
    art.write_text("# Deck v1\n", encoding="utf-8")
    rec = tmp_path / "signoff.json"
    assert 0 == signoff_verify.main(["--artifact", str(art), "--receipt", str(rec), "--write-template", "--reviewer", "rev-a", "--author", "writer"])
    rc_pass, rep_pass = signoff_verify.verify_signoff([art], rec)
    assert rc_pass == 0, rep_pass

    # 1-byte post-review edit invalidates signoff
    art.write_text("# Deck v2\n", encoding="utf-8")
    rc_tamper, rep_tamper = signoff_verify.verify_signoff([art], rec)
    assert rc_tamper == 2
    assert any("tampered" in e for e in rep_tamper["errors"])

    # Self-review fails even on matching digest
    art.write_text("# Deck v1\n", encoding="utf-8")
    rec_doc = json.loads(rec.read_text(encoding="utf-8"))
    rec_doc["reviewers"] = [{"reviewer": "writer", "status": "PASS"}]
    rec.write_text(json.dumps(rec_doc), encoding="utf-8")
    rc_self, rep_self = signoff_verify.verify_signoff([art], rec)
    assert rc_self == 2
    assert any("self-review" in e for e in rep_self["errors"])

    # Corrupt receipt JSON returns clean failure instead of unhandled exception
    rec.write_text("{bad json", encoding="utf-8")
    rc_bad, rep_bad = signoff_verify.verify_signoff([art], rec)
    assert rc_bad == 2 and "invalid signoff receipt" in str(rep_bad.get("error", ""))
