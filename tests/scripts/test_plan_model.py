"""ce-plan/v1 validation, ledger projection, and host fold."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import harness_root, runtime_root  # noqa: E402
sys.path.insert(0, str(runtime_root(ROOT)))

import plan_model  # noqa: E402


def _approval(*, required: bool = False, state: str = "approved", revision: int = 1) -> dict:
    return {"required": required, "state": state, "revision": revision, "by": "owner" if state == "approved" else "", "at": "", "ref": "", "comments": [], }


def _plan(steps: list[dict], **extra) -> dict:
    body = {"schema": plan_model.SCHEMA, "task": "sample", "goal": "", "explanation": "", "revision": 1, "approval": _approval(), "steps": steps, "walkthrough": None, }
    body.update(extra)
    return body


def test_schema_enums_match_the_model():
    schema = json.loads((harness_root(ROOT) / "schemas" / "ce-plan.v1.json").read_text(encoding="utf-8"))
    assert schema["$defs"]["step"]["properties"]["status"]["enum"] == list(plan_model.STATUSES)
    assert schema["$defs"]["evidence"]["properties"]["kind"]["enum"] == list(plan_model.EVIDENCE_KINDS)
    assert schema["properties"]["steps"]["maxItems"] == 100


def test_each_defect_has_one_message():
    steps = [{"id": "s1", "title": "   ", "status": "nope"}, {"id": "s1", "title": "Ok", "status": "pending"}, ]
    errors = plan_model.validate(_plan(steps))
    assert errors.count("empty title: s1") == 1
    assert errors.count("unknown status: nope") == 1
    assert errors.count("duplicate step id: s1") == 1


def test_too_many_steps():
    steps = [plan_model.blank_step(f"s{index}", f"Step {index}") for index in range(1, 102)]
    errors = plan_model.validate(_plan(steps))
    assert errors == ["too many steps: 101 > 100"]


def test_depends_on_must_exist_and_be_acyclic():
    chain = [plan_model.blank_step("s1", "One"), plan_model.blank_step("s2", "Two"), ]
    chain[1]["dependsOn"] = ["s1"]
    assert plan_model.validate(_plan(chain)) == []
    broken = [{"id": "s1", "title": "One", "status": "pending", "dependsOn": ["s2"]}, {"id": "s2", "title": "Two", "status": "pending", "dependsOn": ["s1", "s9"]}, ]
    errors = plan_model.validate(_plan(broken))
    assert errors.count("dependsOn missing: s9") == 1
    assert sum(item.startswith("dependsOn cycle:") for item in errors) == 1


def test_text_is_collapsed_and_capped():
    step = plan_model.blank_step("s1", "a   b")
    step["title"] = "a   \n  b"
    plan = plan_model.normalize(_plan([step]))
    assert plan["steps"][0]["title"] == "a b"
    long = plan_model.blank_step("s1", "x" * 600)
    plan = plan_model.normalize(_plan([long]))
    assert len(plan["steps"][0]["title"]) == 500


def test_markdown_checklist_round_trip():
    explanation, steps = plan_model.parse_markdown("Fix login\n\n- [ ] Reproduce\n- [x] Patch\n")
    plan = plan_model.fresh_plan("login", steps, explanation=explanation, now=0)
    assert explanation == "Fix login"
    assert [step["status"] for step in plan["steps"]] == ["pending", "done"]
    again = plan_model.normalize(json.loads(json.dumps(plan)))
    assert again["steps"][1]["status"] == "done"


def test_ledger_restores_cached_status(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    plan = plan_model.fresh_plan("sample", [plan_model.blank_step("s1", "One")], now=0)
    plan_model.save(plan)
    plan_model.set_status(plan, "s1", "done", now=10)
    plan_model.save(plan)
    path = plan_model.plan_path("sample")
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["steps"][0]["status"] = "pending"
    path.write_text(json.dumps(raw), encoding="utf-8")
    assert plan_model.load("sample")["steps"][0]["status"] == "done"


def test_host_status_map():
    assert plan_model.host_status("in_progress", "openbot") == "inProgress"
    assert plan_model.host_status("blocked", "codex") == "pending"
    assert plan_model.host_status("skipped", "codex") == "completed"
    assert plan_model.host_status("in_progress", "acp") == "in_progress"
    assert plan_model.host_status("done", "claude") == "completed"


def test_fold_todowrite_and_unknown(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    plan_model.save(plan_model.fresh_plan("sample", [plan_model.blank_step("s1", "Old")], now=0))
    payload = {"todos": [{"content": "Reproduce", "status": "completed"}, {"content": "Patch", "status": "in_progress", "activeForm": "Patching"}, ]}
    folded = plan_model.fold_tool_call("TodoWrite", payload, [])
    assert folded is not None
    assert [step["status"] for step in folded] == ["done", "in_progress"]
    assert folded[1]["activeText"] == "Patching"
    assert plan_model.fold_tool_call("MysteryTool", {"todos": []}, []) is None
    assert plan_model.apply_fold("sample", "MysteryTool", {"x": 1}) is False
    assert "unknown tool payload" in capsys.readouterr().err
    assert plan_model.apply_fold("sample", "TodoWrite", payload) is True
    loaded = plan_model.load("sample")
    assert [step["title"] for step in loaded["steps"]] == ["Reproduce", "Patch"]


def test_on_checkpoint_matches_step_id_only(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    plan = plan_model.fresh_plan("sample", [plan_model.blank_step("s1", "One"), plan_model.blank_step("s3", "Three")], now=0, )
    plan_model.save(plan)
    assert plan_model.on_checkpoint("sample", "s3", now=5) is True
    assert plan_model.on_checkpoint("sample", "other") is False
    loaded = plan_model.load("sample")
    assert loaded["steps"][1]["status"] == "in_progress"
    assert loaded["steps"][0]["status"] == "pending"


def test_parallel_checklist_writes_keep_their_temp_files(tmp_path: Path) -> None:
    import threading

    target = tmp_path / ".chaos-engine-state" / "active-checklist.md"
    errors: list[BaseException] = []

    def write(index: int) -> None:
        try:
            plan_model._atomic_text(target, f"{index}\n")
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=write, args=(index,)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert target.read_text(encoding="utf-8").strip().isdigit()


def test_838_taskupdate_numeric_id_and_invalid_partition(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    monkeypatch.setattr(plan_model.sys.stderr, "write", lambda _s: 0)
    seed_step = plan_model.blank_step("s1", "Understand user request", "in_progress")
    seed_step["intent"] = "autoseeded"
    plan_model.save(plan_model.fresh_plan("tu-num", [seed_step], now=1.0))

    # Numeric TaskUpdate "1" resolves to existing step "s1"
    assert plan_model.apply_fold("tu-num", "TaskUpdate", {"taskId": "1", "status": "completed"}) is True
    loaded = plan_model.load("tu-num")
    assert loaded["steps"][0]["status"] == "done"

    # Invalid partition: out-of-range numeric ID "999" and blank status are safe no-ops
    assert plan_model.apply_fold("tu-num", "TaskUpdate", {"taskId": "999", "status": "in_progress"}) is False
    assert plan_model.fold_tool_call("TaskUpdate", {"taskId": "", "status": "completed"}, loaded["steps"]) is None

    # TaskCreate strips autoseeded placeholder step s1
    s1_auto = plan_model.blank_step("s1", "Placeholder", "in_progress")
    s1_auto["intent"] = "autoseeded"
    plan_model.save(plan_model.fresh_plan("tc-strip", [s1_auto], now=1.0))
    assert plan_model.apply_fold("tc-strip", "TaskCreate", {"subject": "Implement fix", "status": "in_progress"}) is True
    tc_loaded = plan_model.load("tc-strip")
    assert [s["title"] for s in tc_loaded["steps"]] == ["Implement fix"]


def test_838_rewording_preserves_done_and_delegation_steps(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    done_step = plan_model.blank_step("s1", "Audit auth module completely", "done")
    dlg_done = plan_model.blank_step("dlg-research-abc", "research/Codebase audit", "done")
    dlg_live = plan_model.blank_step("dlg-writer-xyz", "writer/Patch helper", "in_progress")
    todo_step = plan_model.blank_step("s2", "Old next task", "pending")
    plan_model.save(plan_model.fresh_plan("reword", [done_step, dlg_done, dlg_live, todo_step], now=1.0))

    # Incremental merge rewording preserves done non-delegation s1 + both dlg-* steps
    assert plan_model.apply_fold("reword", "TodoWrite", {"merge": True, "todos": [{"id": "s2", "content": "Completely different final verification", "status": "in_progress"}]}) is True
    loaded = plan_model.load("reword")
    ids = {s["id"]: s for s in loaded["steps"]}
    assert ids["s1"]["status"] == "done"
    assert ids["dlg-research-abc"]["status"] == "done"
    assert ids["dlg-writer-xyz"]["status"] == "in_progress"

    # Full un-ID'd rewording (<0.40 overlap) still preserves delegation history without reset_plan
    assert plan_model.apply_fold("reword", "TodoWrite", {"todos": [{"content": "Unrelated wrap up", "status": "in_progress"}]}) is True
    after_full = {s["id"]: s for s in plan_model.load("reword")["steps"]}
    assert after_full["dlg-research-abc"]["status"] == "done"
    assert after_full["dlg-writer-xyz"]["status"] == "in_progress"


def test_838_apply_fold_delta_jsonl_and_concurrent_file_lock(tmp_path: Path, monkeypatch) -> None:
    import threading

    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path))
    steps = [plan_model.blank_step(f"s{i}", f"Step {i}") for i in range(1, 5)]
    plan_model.save(plan_model.fresh_plan("delta-lock", steps, now=1.0))

    # Only s1 changes status -> ledger appends only 1 row, not 4
    assert plan_model.apply_fold("delta-lock", "TaskUpdate", {"taskId": "s1", "status": "in_progress"}) is True
    jsonl = plan_model.task_ledger.ledger("delta-lock")
    rows = [line for line in jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) == 1 and json.loads(rows[0])["step"] == "s1"

    errors: list[BaseException] = []

    def update_step(idx: int) -> None:
        try:
            plan_model.apply_fold("delta-lock", "TaskUpdate", {"taskId": f"s{idx}", "status": "done"})
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=update_step, args=(i,)) for i in (1, 2, 3, 4, 2, 3, 4, 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    final_plan = plan_model.load("delta-lock")
    assert all(s["status"] == "done" for s in final_plan["steps"])


def test_838_reset_plan_clears_session_terminal_and_owners(tmp_path: Path, monkeypatch) -> None:
    tasks = tmp_path / "tasks"
    ws = tmp_path / "repo"
    ws.mkdir()
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tasks))
    monkeypatch.setenv("CHAOS_ENGINE_SESSION_ID", "reset-sid-123")
    monkeypatch.setenv("CHAOS_ENGINE_PLAN_TERMINAL_KEY", "tmux:%11")
    plan_model.save(plan_model.fresh_plan("own-reset", [plan_model.blank_step("s1", "Run", "in_progress")], now=1.0))
    plan_model.bind_active_task("own-reset", session_id="reset-sid-123", terminal_key="tmux:%11", root=ws)
    owner_file = tasks / ".owners" / "own-reset.json"
    assert owner_file.is_file()

    assert plan_model.reset_plan("own-reset", session_id="reset-sid-123", root=ws) is None
    assert not plan_model.plan_path("own-reset").exists()
    assert not owner_file.exists()
    active = plan_model.read_active_session(root=ws, session_id="reset-sid-123", terminal_key="tmux:%11")
    assert active is None or active.get("task") == ""

    # Calling reset_plan with empty session_id resolves CHAOS_ENGINE_SESSION_ID even under non-empty terminal_key
    plan_model.save(plan_model.fresh_plan("env-reset", [plan_model.blank_step("s1", "Env", "in_progress")], now=1.0))
    plan_model.bind_active_task("env-reset", session_id="reset-sid-123", terminal_key="tmux:%11", root=ws)
    plan_model.reset_plan("env-reset", root=ws)
    sdoc = json.loads(plan_model.session_record_path("reset-sid-123", root=ws).read_text(encoding="utf-8"))
    assert sdoc.get("task") == ""
    assert (plan_model.read_active_session(root=ws, session_id="reset-sid-123", terminal_key="tmux:%11") or {}).get("task", "") == ""
