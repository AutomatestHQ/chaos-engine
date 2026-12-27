"""Reviewer model label on each review record (#344)."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import ROOT, runtime_root  # noqa: E402
import sys
sys.path.insert(0, str(runtime_root(ROOT)))
import pre_done_review  # noqa: E402
import review_packet  # noqa: E402
def _record(**extra) -> dict:
    body = {"reviewer_model": "writer-model", "same_model_as_writer": True, "verified": "self-reported", }
    body.update(extra)
    return body
def test_record_carries_model_fields():
    stored = review_packet.normalize_review_record({})
    assert stored["reviewer_model"] == "unrecorded"
    assert stored["same_model_as_writer"] == "unknown"
    assert stored["verified"] == "none"
    explicit = review_packet.normalize_review_record({"reviewer_model": "other", "same_model_as_writer": False, "verified": "app-log"})
    assert explicit["reviewer_model"] == "other"
    assert explicit["same_model_as_writer"] is False
    assert explicit["verified"] == "app-log"
def test_different_model_passes():
    report = "Reviewed the diff.\nindependent notes are fine here.\n"
    reasons = pre_done_review.review_model_problems(report, _record(reviewer_model="other-model", same_model_as_writer=False, verified="self-reported"), )
    assert reasons == []
def test_same_model_passes_only_with_the_label():
    record = _record(same_model_as_writer=True, verified="self-reported")
    bare = pre_done_review.review_model_problems("Reviewed the diff.\n", record)
    assert bare
    labeled = pre_done_review.review_model_problems("same-model review\nReviewed the diff.\n", record)
    assert labeled == []
    other_line = pre_done_review.review_model_problems("second lens unavailable\n", record)
    assert other_line == []
def test_independent_fails_unless_same_model_is_false():
    record = _record(same_model_as_writer="unknown", reviewer_model="writer-model")
    reasons = pre_done_review.review_model_problems("second lens unavailable\nindependent review\n", record, )
    assert any("independent" in item for item in reasons)
    unknown_bare = pre_done_review.review_model_problems("Reviewed the diff.\n", record)
    assert unknown_bare
def test_unrecorded_fails():
    reasons = pre_done_review.review_model_problems("same-model review\n", {"reviewer_model": "unrecorded", "same_model_as_writer": False, "verified": "none"}, )
    assert any("unrecorded" in item for item in reasons)
def test_pre_done_uses_the_record_and_does_not_read_host_logs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    reasons = pre_done_review.mechanical_problems({"proof_required": False, "report": "passed\n", "review_record": {"reviewer_model": "writer-model", "same_model_as_writer": True, "verified": "none", }, })
    assert any("same-model" in item or "second lens" in item for item in reasons)
