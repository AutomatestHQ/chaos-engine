"""Tests for #1019 Slice 3: verification-gate tamper protection & round 2+ convergence."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import ROOT  # noqa: E402
import sys
sys.path.insert(0, str(ROOT / "harness" / "hooks"))
import _causal_integrity as ci  # noqa: E402
from runtime import pre_done_review as pdr, review_packet as rp  # noqa: E402
def test_modified_verification_gate_requires_governance_marker() -> None:
    unapproved = (
        "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
        "--- a/.github/workflows/ci.yml\n+++ b/.github/workflows/ci.yml\n"
        "@@ -1,3 +1,1 @@\n-run: pytest\n-run: hygiene\n+run: true\n"
    )
    res = ci.check_self_patch_integrity(unapproved)
    assert any(f["code"] == "modified-verification-gate" for f in res["findings"])
    approved = unapproved.replace("+run: true\n", "+# Governance-Approved: #1019\n+run: true\n")
    res_ok = ci.check_self_patch_integrity(approved)
    assert not any(f["code"] == "modified-verification-gate" for f in res_ok["findings"])
    str_marker = unapproved.replace("+run: true\n", '+msg = "# Governance-Approved: #1019"\n')
    assert any(f["code"] == "modified-verification-gate" for f in ci.check_self_patch_integrity(str_marker)["findings"])
    tri_marker = (
        "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
        "--- a/.github/workflows/ci.yml\n+++ b/.github/workflows/ci.yml\n"
        '@@ -1,4 +1,3 @@\n-a: 1\n-b: 2\n-c: 3\n-d: 4\n+DOC = """\n+# Governance-Approved: #1019\n+"""\n'
    )
    assert any(f["code"] == "modified-verification-gate" for f in ci.check_self_patch_integrity(tri_marker)["findings"])
    assert "harness/hooks/_secret_sandbox_guard.py" in ci.PROTECTED_VERIFICATION_SURFACES
def test_diff_triggered_checks_and_commit_gate_escape() -> None:
    checks = pdr.select_diff_triggered_checks(["harness/runtime/install_options.py"], "")
    assert [c["id"] for c in checks] == ["installer-catalog-embed"]
    assert pdr.evaluate_commit_gate_escape(["hygiene"], mode="enforce", attempt_count=2)["allow"] is False
    esc = pdr.evaluate_commit_gate_escape(["hygiene"], mode="enforce", attempt_count=3)
    assert esc["allow"] is True and esc["verification_stamp"] == "escape_hatch_after_2_blocks"
    assert pdr.evaluate_commit_gate_escape(["sec"], mode="enforce", attempt_count=3, is_security=True)["allow"] is False
    assert pdr.evaluate_commit_gate_escape(["sec"], mode="off", attempt_count=1, is_security=True)["allow"] is False
    assert pdr.evaluate_commit_gate_escape(["hygiene"], mode="observe", attempt_count=1)["allow"] is True
def test_scope_rereview_round_suppresses_closed_nit_and_pre_existing() -> None:
    closed = rp.compute_finding_class_key("R1", "a.py", "bug")
    findings = [
        {"rule_id": "R1", "file": "a.py", "bug_class": "bug", "tier": "important"},
        {"rule_id": "R2", "file": "b.py", "bug_class": "style", "tier": "nit"},
        {"rule_id": "R3", "file": "c.py", "bug_class": "old", "tier": "pre_existing", "verified_untouched": True},
    ]
    r1 = rp.scope_rereview_round(1, findings, closed_keys={closed})
    assert len(r1["blocking"]) == 3 and r1["delta_range"] == ""
    r2 = rp.scope_rereview_round(2, findings, prior_reviewed_head="aaa", current_head="bbb", closed_keys={closed})
    assert r2["converged"] is True and r2["delta_range"] == "aaa..bbb" and len(r2["suppressed"]) == 3
    assert rp.compute_finding_class_key("R1", "./a.py", "bug") == closed
    reopen = rp.scope_rereview_round(2, [{**findings[0], "reintroduced": True}], closed_keys={closed})
    assert reopen["converged"] is False and len(reopen["blocking"]) == 1
