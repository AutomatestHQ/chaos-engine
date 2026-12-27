"""Design-round labels (#358). Four labels, no round-cap change."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import ROOT, references_root, runtime_root, _rt  # noqa: E402
import sys
sys.path.insert(0, str(runtime_root(ROOT)))
sys.path.insert(0, str(ROOT / "addons" / "design-qc" / "scripts"))
import design_round  # noqa: E402
import honesty  # noqa: E402
def _row(**overrides):
    base = {"round": 2, "mechanical_pass": True, "failures": [], "actionable_before": 3, "actionable_after": 1, "artifact_sha256": "abc", "viewed": True, "tool": "pytest", }
    base.update(overrides)
    return base
def test_mechanical_fail_with_findings_down_is_rejected():
    label = design_round.label_round(_row(mechanical_pass=False, failures=["lint"], actionable_before=4, actionable_after=1))
    assert label == "rejected"
def test_mechanical_pass_with_findings_equal_is_unverified():
    assert design_round.label_round(_row(actionable_before=2, actionable_after=2)) == "unverified"
def test_pass_with_findings_down_is_improved():
    assert design_round.label_round(_row()) == "improved"
def test_same_artifact_sha_is_cycle():
    previous = _row(round=1, artifact_sha256="same")
    current = _row(round=2, artifact_sha256="same")
    assert design_round.label_round(current, previous) == "cycle"
def test_viewed_false_is_never_improved():
    label = design_round.label_round(_row(viewed=False))
    assert label != "improved"
    assert label == "unverified"
def test_round_one_without_prior_uses_mechanical_pass_alone():
    passed = design_round.label_round(_row(round=1, mechanical_pass=True, actionable_before=0, actionable_after=9), None, )
    failed = design_round.label_round(_row(round=1, mechanical_pass=False, actionable_before=1, actionable_after=0), None, )
    assert passed == "improved"
    assert failed == "rejected"
def test_contradicting_verdict_is_unverified_until_the_same_check_reruns():
    contradicted = _row(verdict="pass", checks=[{"id": "lint", "status": "failed", "ran": True, "howObtained": "measured"}], )
    assert design_round.label_round(contradicted) == "unverified"
    supported = _row(verdict="pass", checks=[{"id": "lint", "status": "failed", "ran": True, "howObtained": "measured"}, {"id": "lint", "status": "passed", "ran": True, "howObtained": "measured"}, ], )
    assert design_round.label_round(supported) == "improved"
def test_looks_fine_is_not_a_measurement():
    label = design_round.label_round(_row(mechanical_pass=False, actionable_before=2, actionable_after=2, verdict="looks fine to me"))
    assert label != "improved"
def test_model_only_does_not_change_the_mechanical_label():
    label = design_round.label_round(_row(checks=[{"id": "lint", "status": "failed", "ran": True, "howObtained": "model-only"}], verdict="pass", ))
    assert label == "improved"
    assert "model-only" not in honesty.MEASURED
def test_missing_tool_stays_unchecked_and_is_not_a_pass():
    row = _row()
    row.pop("tool")
    label = design_round.label_round(row)
    assert label == "unchecked"
    assert label != "improved"
def test_design_loop_names_four_labels_and_keeps_the_round_cap():
    text = _rt(references_root(ROOT) / "design-loop.md")
    assert "cap **2 fix rounds**" in text
    for name in ("rejected", "unverified", "improved", "cycle"):
        assert name in text
