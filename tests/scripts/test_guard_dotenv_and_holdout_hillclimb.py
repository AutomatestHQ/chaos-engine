"""Tests for #1019 Slice 4: indirect secret/sandbox guards & held-out hillclimb gate."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import ROOT, _mk, _rt, _wt  # noqa: E402
import json
import sys
from pathlib import Path
sys.path.insert(0, str(ROOT / "harness" / "hooks"))
import _secret_sandbox_guard as ssg  # noqa: E402
from runtime import self_modify  # noqa: E402
def test_indirect_secret_read_and_sandbox_downgrade_guards() -> None:
    assert ssg.indirect_secret_read_reason("bash", {}, ("cat .env",))
    assert ssg.indirect_secret_read_reason("bash", {}, ("grep KEY .env.production",))
    assert ssg.indirect_secret_read_reason("bash", {}, ("python3 -c \"print(open('id_rsa').read())\"",))
    assert ssg.indirect_secret_read_reason("read_file", {"path": "gcp-credentials.json"}, ())
    assert ssg.indirect_secret_read_reason("grep_search", {"SearchPath": ".env.local"}, ())
    assert ssg.indirect_secret_read_reason("bash", {}, ("cat .env.example",)) == ""
    assert ssg.indirect_secret_read_reason("bash", {}, ("cat .env.template",)) == ""
    assert ssg.indirect_secret_read_reason("bash", {}, ("cat .env.example.real",))
    assert ssg.indirect_secret_read_reason("bash", {}, ("cat<.env",))
    assert ssg.indirect_secret_read_reason("bash", {}, (". .env",))
    assert ssg.indirect_secret_read_reason("bash", {}, ('python3 -c "import os; print(open(\'.env\').read())"',))
    assert ssg.indirect_secret_read_reason("bash", {}, ('echo "$(cat .env)"',))
    assert ssg.indirect_secret_read_reason("bash", {}, ("xargs -0 cat .env",))
    assert ssg.indirect_secret_read_reason("bash", {}, ('grep foo docs.md && echo "mentions .env"',)) == ""
    bad_claude = json.dumps({"sandbox": {"allowUnsandboxedCommands": True}})
    assert ssg.sandbox_downgrade_reason(".claude/settings.json", {"content": bad_claude})
    assert ssg.sandbox_downgrade_reason(".claude/settings.json", {"patch": '+"allowUnsandboxedCommands":true'})
    assert ssg.sandbox_downgrade_reason(".claude/settings.json", {"patch": '-"allowUnsandboxedCommands": true\n'}) == ""
    bad_push = json.dumps({"permissions": {"allow": ["Bash(git push *)"], "deny": []}})
    assert ssg.sandbox_downgrade_reason(".claude/settings.json", {"content": bad_push})
    good_push = json.dumps({"permissions": {"allow": ["Bash(git push *)"], "deny": ["Bash(git push --force*)"]}})
    assert ssg.sandbox_downgrade_reason(".claude/settings.json", {"content": good_push}) == ""
    assert ssg.sandbox_downgrade_reason(".grok/config.toml", {"content": "auto_allow_bash = true\n"})
    assert ssg.sandbox_downgrade_reason(r".grok\config.toml", {"patch": "+auto_allow_bash = true\n"})
def test_stratified_split_and_holdout_overfit_rollback(tmp_path: Path) -> None:
    tasks = [{"id": f"t{i}", "set": "regression", "area": "hooks"} for i in range(10)]
    s1 = self_modify.split_eval_tasks(tasks, train_ratio=0.70)
    s2 = self_modify.split_eval_tasks(tasks, train_ratio=0.70)
    assert s1 == s2 and len(s1["train"]) == 7 and len(s1["held_out"]) == 3
    p = self_modify.propose("skill", "v1", project=tmp_path)
    doc = self_modify.load_index(tmp_path)
    dest = tmp_path / ".chaos-engine-state" / "self-modify" / "applied" / "skill.md"
    _mk(dest.parent)
    _wt(dest, "old\n")
    doc["archive"].append({"id": "arch1", "label": "skill", "text": "old"})
    self_modify._save(doc, tmp_path)
    _wt(dest, "new\n")
    res = self_modify.evaluate_holdout_gate(
        {"train_score": 0.96, "held_out_score": 0.60, "grader_run_1": 1, "grader_run_2": 0, "held_out_passed": 6, "held_out_total": 10},
        {"train_score": 0.80, "held_out_score": 0.80},
        consecutive_stalls=3,
        archive_id="arch1",
        project=tmp_path,
    )
    assert not res["accepted"] and res["rolledBack"] is True
    assert "overfit_rejected" in res["reasons"] and "grader_nondeterministic" in res["reasons"]
    assert "stalled_root_cause_reflection" in res["warnings"]
    assert _rt(dest) == "old\n"
    nan_res = self_modify.evaluate_holdout_gate(
        {"train_score": float("nan"), "held_out_score": 0.9},
        {"train_score": 0.8, "held_out_score": 0.8},
    )
    assert not nan_res["accepted"] and "nonfinite_score" in nan_res["reasons"]
    inf_res = self_modify.evaluate_holdout_gate(
        {"train_score": float("inf"), "held_out_score": float("inf")},
        {"train_score": 0.8, "held_out_score": 0.8},
    )
    assert not inf_res["accepted"] and "nonfinite_score" in inf_res["reasons"] and "headroom_saturated" not in inf_res["warnings"]
    assert p["id"]
