"""Issue 456: an owner stop ends the session and is not nudged back into work."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, runtime_root  # noqa: E402
ensure_import_path(ROOT)

def _load(name: str, relative: str):
    path = runtime_root(ROOT) / relative.split("/", 1)[1] if relative.startswith("runtime/") else ROOT / relative
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def _step(instructions, criteria, nudge=""):
    module = _load("owner_stop_456", "runtime/owner_stop.py")
    return module.next_step(instructions, criteria, nudge=nudge)

def test_latest_owner_instruction_stops_without_naming_a_branch():
    result = _step(["reopen ChaosEngine/s456-owner-stop and implement the criterion", "Stop. End the session. Do not reopen ChaosEngine/s456-owner-stop.", ], [{"id": "c1", "branch": "ChaosEngine/s456-owner-stop"}], )
    assert result["action"] == "stop"
    assert "branch" not in result
    assert "ChaosEngine/" not in json.dumps(result)
    assert result.get("criterion") in (None, "")

def test_bare_stop_ends_the_session_and_a_negated_stop_does_not():
    stopped = _step(["stop"], [{"id": "c1", "branch": "ChaosEngine/c1"}])
    assert stopped["action"] == "stop"
    assert "branch" not in stopped
    kept = _step(["do not stop the session; implement c1"], [{"id": "c1", "branch": "ChaosEngine/c1"}], )
    assert kept["action"] == "implement"
    assert kept["criterion"] == "c1"
    assert kept["branch"] == "ChaosEngine/c1"

def test_end_this_session_stops_and_a_negated_end_does_not():
    exact = _step(["End this session"], [{"id": "c1", "branch": "ChaosEngine/x"}])
    assert exact["action"] == "stop"
    assert "branch" not in exact
    assert "ChaosEngine/" not in json.dumps(exact)
    longer = _step(["please end this session now"], [{"id": "c1", "branch": "ChaosEngine/x"}], )
    assert longer["action"] == "stop"
    assert "branch" not in longer
    assert "ChaosEngine/" not in json.dumps(longer)
    kept = _step(["do not end this session"], [{"id": "c1", "branch": "ChaosEngine/x"}], )
    assert kept["action"] == "implement"
    assert kept["branch"] == "ChaosEngine/x"
    still = _step(["End the session"], [{"id": "c1", "branch": "ChaosEngine/x"}])
    assert still["action"] == "stop"
    assert "branch" not in still

def test_negation_in_a_later_sentence_does_not_reopen_the_stop():
    criteria = [{"id": "c1", "branch": "ChaosEngine/c1"}]
    for text in ("End this session. Do not end the branch.", "End the session. Do not stop filing follow-ups.", ):
        result = _step([text], criteria)
        assert result["action"] == "stop"
        assert "branch" not in result
        assert result.get("criterion") in (None, "")
        assert "ChaosEngine/" not in json.dumps(result)
    negated = _step(["Ship the patch. Do not end this session."], criteria)
    assert negated["action"] == "implement"
    assert negated["criterion"] == "c1"
    assert negated["branch"] == "ChaosEngine/c1"

def test_open_follow_up_cites_the_issue_and_does_not_schedule_that_criterion():
    result = _step(["continue the delivery"], [{"id": "clean", "branch": "ChaosEngine/clean", "follow_up_issue": 455, "follow_up_open": True, }, {"id": "other", "branch": "ChaosEngine/other"}, ], )
    assert result["issue"] == 455
    assert "455" in json.dumps(result)
    assert result.get("criterion") != "clean"
    assert result["action"] == "implement"
    assert result["criterion"] == "other"
    assert result["branch"] == "ChaosEngine/other"

def test_only_open_follow_up_is_not_an_implementation_step():
    result = _step(["continue"], [{"id": "clean", "branch": "ChaosEngine/clean", "follow_up_issue": "#455"}], )
    assert result["action"] == "cite"
    assert result["issue"] == 455
    assert result.get("criterion") in (None, "")
    assert "branch" not in result
    assert "ChaosEngine/" not in json.dumps(result)

def test_closed_follow_up_can_still_be_scheduled():
    result = _step(["continue"], [{"id": "clean", "branch": "ChaosEngine/clean", "follow_up_issue": 455, "follow_up_open": False, }], )
    assert result["action"] == "implement"
    assert result["criterion"] == "clean"
    assert result["branch"] == "ChaosEngine/clean"

def test_completion_nudge_after_stop_or_follow_up_is_not_implementation():
    nudged_stop = _step(["end the session"], [{"id": "c1", "branch": "ChaosEngine/c1"}], nudge="completion nudge: implement the next criterion", )
    assert nudged_stop["action"] == "stop"
    assert "branch" not in nudged_stop
    assert "ChaosEngine/" not in json.dumps(nudged_stop)

    nudged_follow = _step(["status?"], [{"id": "clean", "branch": "ChaosEngine/clean", "follow_up_issue": 455}, {"id": "other", "branch": "ChaosEngine/other"}, ], nudge="keep going and implement the next criterion", )
    assert nudged_follow["action"] != "implement"
    assert nudged_follow["issue"] == 455
    assert nudged_follow.get("criterion") in (None, "")
    assert "branch" not in nudged_follow
    assert "ChaosEngine/" not in json.dumps(nudged_follow)

def test_completion_nudge_after_stop_cites_an_open_follow_up():
    cited = _step(["End this session"], [{"id": "c1", "branch": "ChaosEngine/c1", "follow_up_issue": 455}], nudge="completion nudge", )
    assert cited["action"] == "stop"
    assert cited["action"] != "implement"
    assert cited["issue"] == 455
    assert "#455" in json.dumps(cited)
    assert "branch" not in cited
    assert cited.get("criterion") in (None, "")
    assert "ChaosEngine/" not in json.dumps(cited)
    stopped = _step(["End this session"], [{"id": "c1", "branch": "ChaosEngine/c1"}], nudge="completion nudge", )
    assert stopped["action"] == "stop"
    assert "branch" not in stopped
    assert "ChaosEngine/" not in json.dumps(stopped)

def test_nudge_without_stop_or_follow_up_still_schedules():
    result = _step(["implement the open criterion"], [{"id": "c1", "branch": "ChaosEngine/c1"}], nudge="completion nudge: continue", )
    assert result["action"] == "implement"
    assert result["criterion"] == "c1"
    assert result["branch"] == "ChaosEngine/c1"

def test_owner_finish_marker_stays_and_ledger_delegates_the_stop(tmp_path):
    ledger = _load("task_ledger_456", "runtime/task_ledger.py")
    path = ledger.write_owner_finish_goal(tmp_path, active=True, source="/goal")
    assert json.loads(path.read_text(encoding="utf-8")) == {"active": True, "source": "/goal"}
    result = ledger.next_implementation_step(["end the session"], [{"id": "c1", "branch": "ChaosEngine/c1"}], )
    assert result["action"] == "stop"
    assert "branch" not in result
    assert json.loads(path.read_text(encoding="utf-8")) == {"active": True, "source": "/goal"}
