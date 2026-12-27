"""Advisory and below-bar evidence labels (#369). Same honesty fields."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import ROOT, runtime_root  # noqa: E402
import sys
import pytest
sys.path.insert(0, str(runtime_root(ROOT)))
import honesty  # noqa: E402
def test_numeric_result_without_a_bar_must_say_advisory():
    evidence = {"value": 3, "deciding": False, "ran": True, "howObtained": "measured"}
    missing = honesty.pre_done_problems("score 3", evidence)
    assert missing
    assert honesty.pre_done_problems("score 3 advisory", evidence) == []
    assert honesty.evidence_label(evidence) == "advisory"
def test_below_bar_renders_below_bar_and_a_passed_report_fails():
    evidence = {"value": 1, "bar": 5, "deciding": True, "ran": True, "howObtained": "measured"}
    assert honesty.evidence_label(evidence) == "below-bar"
    assert honesty.evidence_label(evidence) != "pass"
    problems = honesty.pre_done_problems("the check passed", evidence)
    assert problems
def test_non_measured_claims_default_to_inferred():
    evidence = {"claim": "ready", "howObtained": "model-only", "ran": True}
    assert honesty.evidence_label(evidence) == "inferred"
def test_inferred_or_pending_confirmation_cannot_say_verified():
    inferred = {"claim": "ready", "howObtained": "model-only", "ran": False}
    pending = {"claim": "ready", "status": "pending-confirmation", "deciding": False}
    for word in ("verified", "confirmed", "measured"):
        assert honesty.pre_done_problems(f"it was {word}", inferred)
        assert honesty.pre_done_problems(f"it was {word}", pending)
    assert honesty.evidence_label(pending) == "pending-confirmation"
def test_measured_check_may_say_measured():
    evidence = {"id": "lint", "ran": True, "howObtained": "measured", "status": "passed", "deciding": True}
    assert honesty.evidence_label(evidence) == "measured"
    assert honesty.pre_done_problems("lint measured", evidence) == []
def test_probability_outside_zero_to_one_is_rejected():
    with pytest.raises(honesty.HonestyError):
        honesty.evidence_label({"probability": 1.4, "ran": True, "howObtained": "measured"})
    with pytest.raises(honesty.HonestyError):
        honesty.evidence_label({"probability": -0.1})
def test_no_second_schema_version():
    assert honesty.SCHEMA_VERSION == 1
    assert not hasattr(honesty, "ADVISORY_SCHEMA_VERSION")
