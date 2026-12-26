"""Unit tests for MIT corporate Hub client & local fail-closed verifiers (#1301)."""
from __future__ import annotations
import base64, json, sys
from datetime import datetime, timezone
from pathlib import Path
import pytest
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime import corp_client as cc  # noqa: E402
def _b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
def test_org_policy_envelope_strict_b64_version_and_expiry() -> None:
    pk = "ab" * 32
    payload = {"policy_version": "1.4.0", "expires_at": "2099-01-01T00:00:00Z", "corp_floors": {"require_signed_commits": True, "max_delete_bypass": 0}}
    pb64 = _b64u(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    sig = _b64u(b"S" * 64)
    env = {"policy_version": "1.4.0", "payload_b64": pb64, "ed25519_sig_b64": sig}
    seen: list[tuple[bytes, bytes, bytes]] = []
    def _ok(p: bytes, m: bytes, s: bytes) -> bool:
        seen.append((p, m, s)); return True
    out = cc.verify_org_policy_envelope(env, pk, now_utc=datetime(2026, 12, 26), verify_fn=_ok)
    assert out["corp_floors"]["require_signed_commits"] is True
    assert seen == [(bytes.fromhex(pk), pb64.encode("ascii"), b"S" * 64)]
    with pytest.raises(cc.PolicyTamperError): cc.verify_org_policy_envelope({**env, "ed25519_sig_b64": "!" + sig}, pk, verify_fn=_ok)
    with pytest.raises(cc.PolicyTamperError): cc.verify_org_policy_envelope({**env, "policy_version": "9.9.9"}, pk, verify_fn=_ok)
    with pytest.raises(cc.PolicyTamperError): cc.verify_org_policy_envelope(env, pk, verify_fn=lambda *_: False)
    with pytest.raises(cc.PolicyTamperError): cc.verify_org_policy_envelope(env, "bad", verify_fn=_ok)
    with pytest.raises(cc.PolicyTamperError): cc.verify_org_policy_envelope(env, pk, now_utc=datetime(2100, 1, 1, tzinfo=timezone.utc), verify_fn=_ok)
    no_exp = _b64u(json.dumps({"policy_version": "1.4.0"}).encode("utf-8"))
    with pytest.raises(cc.PolicyTamperError): cc.verify_org_policy_envelope({**env, "payload_b64": no_exp}, pk, verify_fn=_ok)
def test_corp_receipt_rsi_and_sanitizer_block_all_bypasses() -> None:
    with pytest.raises(ValueError): cc.build_corp_receipt(receipt_id="x", kind="review_2x", repo="o/a", commit_sha="a" * 40, verdict="PASS")
    with pytest.raises(ValueError): cc.build_corp_receipt(receipt_id="x", kind="slice_lease", repo="o/a", commit_sha="a" * 40, review_round=True)
    r1 = cc.build_corp_receipt(receipt_id="r1", kind="review_2x", repo="org/app", commit_sha="a" * 40, review_round=2, reviewer_id="rev-2", reviewer_model_tier="pro", touched_paths=["src/a.py"], verdict="PASS")
    r2 = cc.build_corp_receipt(receipt_id="r2", kind="slice_lease", repo="org/app", commit_sha="b" * 40, prev_receipt_hash=r1["sha256_digest"])
    assert r1["schema"] == "ce.corp.receipt/v1" and r2["prev_receipt_hash"] == r1["sha256_digest"]
    assert cc.build_rsi_payload(repo="org/app", head_sha="b" * 40, window="2026-W52", keep=["k"])["schema"] == "ce.rsi-payload/v1"
    for bad in ({"raw_diff": "s"}, {"api-key": "x"}, {"apiKey": "x"}, {"x": ("github_pat_" + "A" * 24,)}, {"x": ("Bearer " + "B" * 20,)}, {"ghp_" + "A" * 24: 1}):
        with pytest.raises(ValueError): cc.sanitize_outbound_payload(bad)
    for bad_url in ("http://localhost.evil.com", "http://127.0.0.1.nip.io", "https://user:pw@hub.example", "https://hub.example/?q=1"):
        with pytest.raises(ValueError): cc.post_corp_json(bad_url, "receipts", r2)
    with pytest.raises(ValueError): cc.post_corp_json("https://hub.example", "receipts", r2, headers={"x-chaoshub-evaluation-label": "1"})
    assert cc._validate_hub_url("http://[::1]:8080") == "http://[::1]:8080"
def test_local_lease_and_posture_verifier(tmp_path: Path) -> None:
    with cc.local_single_slot_lease(tmp_path / "build.lock") as lease:
        assert lease["mode"] == "local-fallback"
    wf = tmp_path / ".github" / "workflows"; wf.mkdir(parents=True)
    (wf / "ci.yml").write_text("jobs:\n  t:\n    steps:\n      - { uses: actions/checkout@v4 }\n      - uses: docker://alpine:latest\n      - uses:\n          actions/setup-python@v5\n      - run: |\n          uses: ignored-shell-text\n", encoding="utf-8")
    bad = cc.verify_repo_posture(tmp_path, require_sbom_slsa=True)
    assert bad["ok"] is False and len(bad["unpinned_actions"]) == 3 and bad["sbom_present"] is False
    (wf / "ci.yml").write_text(f"jobs:\n  t:\n    steps:\n      - uses: actions/checkout@{'a' * 40}\n      - uses: docker://alpine@sha256:{'b' * 64}\n", encoding="utf-8")
    (tmp_path / "sbom.cdx.json").write_text("{}", encoding="utf-8")
    assert cc.verify_repo_posture(tmp_path, require_sbom_slsa=True)["sbom_present"] is False  # empty {}
    (tmp_path / "sbom.cdx.json").write_text('{"bomFormat":"CycloneDX"}', encoding="utf-8")
    (tmp_path / "provenance.intoto.jsonl").write_text('{"_type":"in-toto"}\n', encoding="utf-8")
    assert cc.verify_repo_posture(tmp_path, require_sbom_slsa=True)["ok"] is True
