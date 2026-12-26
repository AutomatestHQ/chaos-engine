"""Unit tests for MIT corporate Hub client & local fail-closed verifiers (#1301)."""
from __future__ import annotations
import base64, json, sys
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock
import pytest
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime import corp_client as cc  # noqa: E402
def _b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
def test_org_policy_envelope_matches_hub_schema_and_strict_b64url() -> None:
    pk = "ab" * 32
    payload = {"policy_version": 7, "issued_at": "2026-12-26T00:00:00Z", "offline_ttl_hours": 24, "corp_floors": {"require_signed_commits": True, "max_delete_bypass": 0}}
    pb64 = _b64u(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    sig = _b64u(b"S" * 64)
    env = {"policy_version": 7, "payload_b64": pb64, "ed25519_sig_b64": sig}
    seen: list[tuple[bytes, bytes, bytes]] = []
    def _ok(p: bytes, m: bytes, s: bytes) -> bool:
        seen.append((p, m, s)); return True
    out = cc.verify_org_policy_envelope(env, pk, now_utc=datetime(2026, 12, 26, 12, 0), verify_fn=_ok)
    assert out["corp_floors"]["require_signed_commits"] is True
    assert out["policy_version"] == 7
    assert seen == [(bytes.fromhex(pk), pb64.encode("ascii"), b"S" * 64)]
    for bad_env in (
        {**env, "policy_version": "7"},
        {**env, "policy_version": 8},
        {**env, "ed25519_sig_b64": "!" + sig},
        {**env, "payload_b64": _b64u(json.dumps({"issued_at": "2026-12-26T00:00:00Z", "offline_ttl_hours": 24}).encode("utf-8"))},
    ):
        with pytest.raises(cc.PolicyTamperError):
            cc.verify_org_policy_envelope(bad_env, pk, verify_fn=lambda *_: True)
    for bad_b64 in ("AA=", "AAAA==", "AB=="):
        with pytest.raises(cc.PolicyTamperError): cc._b64url_decode(bad_b64)
    with pytest.raises(cc.PolicyTamperError):
        cc.verify_org_policy_envelope(env, pk, now_utc=datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc), verify_fn=_ok)
def test_corp_receipt_omits_unset_fields_and_blocks_bypasses() -> None:
    with pytest.raises(ValueError): cc.build_corp_receipt(receipt_id="x", kind="review_2x", repo="o/a", commit_sha="a" * 40, verdict="PASS")
    with pytest.raises(ValueError): cc.build_corp_receipt(receipt_id="x", kind="review_2x", repo="o/a", commit_sha="a" * 40, review_round=2, reviewer_id="r2", reviewer_model_tier="flash", review_subject="s", touched_paths=["a.py"], verdict="PASS")
    with pytest.raises(ValueError): cc.build_corp_receipt(receipt_id="x", kind="slice_lease", repo="o/a", commit_sha="a" * 40, review_round=True)
    r1 = cc.build_corp_receipt(receipt_id="r1", kind="review_2x", repo="org/app", commit_sha="a" * 40, review_round=2, reviewer_id="rev-2", reviewer_model_tier="pro", review_subject="sub", touched_paths=["src/a.py"], verdict="PASS")
    r2 = cc.build_corp_receipt(receipt_id="r2", kind="slice_lease", repo="org/app", commit_sha="b" * 40, prev_receipt_hash=r1["sha256_digest"])
    assert r1["schema"] == "ce.corp.receipt/v1" and r2["prev_receipt_hash"] == r1["sha256_digest"]
    assert "review_round" not in r2 and "ticket_id" not in r2
    assert cc.build_rsi_payload(repo="org/app", head_sha="b" * 40, window="2026-W52", keep=["k"])["schema"] == "ce.rsi-payload/v1"
    cyc: dict = {}; cyc["self"] = cyc
    for bad in ({"raw_diff": "s"}, {"api-key": "x"}, {"APIKey": "x"}, {"pr\u200bompt": "x"}, {"file_contents": "x"}, {"x": ("chp_" + "A" * 20,)}, {"x": ("Basic " + "B" * 20,)}, {"dsn": "postgres://u:p@h/db"}, cyc):
        with pytest.raises(ValueError): cc.sanitize_outbound_payload(bad)
    for bad_url in ("http://localhost.evil.com", "https://@hub.example", "https://hub.example/api", "https://hub.example/?q=1"):
        with pytest.raises(ValueError): cc.post_corp_json(bad_url, "receipts", r2)
    for bad_hdr in ({"x-chaoshub-evaluation-label": "1"}, {"x-evaluation-label": "1"}, {"x-eval-label": "1"}):
        with pytest.raises(ValueError): cc.post_corp_json("https://hub.example", "receipts", r2, headers=bad_hdr)
    assert cc._validate_hub_url("http://[::1]:8080") == "http://[::1]:8080"
    fake_resp = mock.MagicMock(); fake_resp.__enter__.return_value = fake_resp; fake_resp.read.return_value = b"x" * (cc.MAX_RESPONSE_BYTES + 1)
    with mock.patch("urllib.request.build_opener") as bo:
        bo.return_value.open.return_value = fake_resp
        with pytest.raises(ValueError): cc.post_corp_json("https://hub.example", "receipts", r2)
def test_local_lease_and_posture_verifier(tmp_path: Path) -> None:
    with cc.local_single_slot_lease(tmp_path / "build.lock") as lease:
        assert lease["mode"] == "local-fallback"
    wf = tmp_path / ".github" / "workflows"; wf.mkdir(parents=True)
    (wf / "ci.yml").write_text("jobs:\n  t:\n    steps:\n      - { name: x, uses: actions/checkout@v4 }\n      - uses: docker://@sha256:" + "b" * 64 + "\n      - uses:\n          actions/setup-python@v5 # comment\n      - uses: ./../../evil\n      - run: |\n          uses: ignored\n", encoding="utf-8")
    bad = cc.verify_repo_posture(tmp_path, require_sbom_slsa=True)
    assert bad["ok"] is False and len(bad["unpinned_actions"]) == 4 and bad["sbom_present"] is False
    (wf / "ci.yml").write_text(f"jobs:\n  t:\n    steps:\n      - uses:\n          actions/checkout@{'a' * 40} # v7\n      - uses: docker://alpine@sha256:{'b' * 64}\n", encoding="utf-8")
    (tmp_path / "sbom.cdx.json").write_text('{"bomFormat":"CycloneDX"}', encoding="utf-8")
    (tmp_path / "provenance.intoto.jsonl").write_text("{}\n", encoding="utf-8")
    assert cc.verify_repo_posture(tmp_path, require_sbom_slsa=True)["slsa_present"] is False
    (tmp_path / "provenance.intoto.jsonl").write_text('{"_type":"in-toto"}\n', encoding="utf-8")
    assert cc.verify_repo_posture(tmp_path, require_sbom_slsa=True)["ok"] is True
    assert cc.verify_repo_posture(tmp_path, require_signed_commit=True)["ok"] is False
