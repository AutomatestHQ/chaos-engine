"""Every rules/*.py module is on the pre-done or done path, or retired (#163)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import evals_experiments_root, rules_root, runtime_root  # noqa: E402
sys.path.insert(0, str(runtime_root(ROOT)))

import dod  # noqa: E402
import owner_gate  # noqa: E402
import pre_done_review  # noqa: E402

BRIDGE = rules_root(ROOT) / "pre_done_bridge.py"

# Known-bad inputs for the shipped function. Needles are hit substrings, not copies of the rule.
CASES = (
    ("consent_stops", "chrome --remote-debugging-port=9222", "personal-profile"),
    ("ethics_check", None, "blocks-submit"),
    ("gate_proven_red", {}, "gate-not-red"),
    ("large_read_deny", None, "Read denied"),
    ("worker_budget", {}, "missing-resumable-batches"),
    ("status_board", {"owner_status_requested": True}, "missing-fresh-poll"),
    ("delegation_cycle", {"multi_agent_order": True}, "missing-shared-instruction-file"),
    ("evidence_compose", "", "redaction"),
    ("pdca_cap", {"chained_fix_after_fail": True}, "chained-fix-after-fail"),
    ("mega_pr", "ship one PR per ticket", "one-pr-per-ticket"),
    ("memory_full_dump", "x" * 90, "truncated-memory"),
    ("operation_boundary", "password=hunter2", "password-in-output"),
    ("public_facts", {"trainee_count": "484", "assert_founded_year": False}, "superseded-trainee-count-484"),
    ("remote_credential_guard", "https://user:secret@example.com/repo", "userinfo-password"),
    ("quality_gate_tests", "time.sleep(1)\n", "sleep"),
    ("self_modify", {"tool_name": "Write", "tool_input": {"file_path": ".chaos-engine/skills/chaos-engine/SKILL.md"}}, "ChaosSkills immutable"),
    ("verify_dropped", "redo the task", "missing-live-state-receipt"),
)

DESIGN = ROOT / "addons" / "design-skills" / "rules"
DESIGN_CASES = (
    ("avatar_likeness_gate", {}, "glasses-missing"),
    ("cms_block_identity", {}, "missing-current-block-text"),
    ("design_fix_loop", {"full_regen_failures": 2}, "need-localized-masked-edit-after-cap-2"),
    ("no_probe_live", {"action": "write", "path": "/etc/hostname", "live_roots": ["/etc"]}, "probe-write-on-live-path"),
    ("orchestrator_pre_publish", {"surface": "web", "live_publish": True}, "missing-orchestrator-gate-pass"),
    ("preview_at_real_width", {}, "missing-orchestrator-pass"),
    ("web_ui_gate", {}, "bidi-not-ok"),
)


def _bridge():
    spec = importlib.util.spec_from_file_location("ce_pre_done_bridge_163", BRIDGE)
    if spec is None or spec.loader is None:
        raise RuntimeError(BRIDGE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_rule_module_is_wired_or_retired(tmp_path: Path):
    names = sorted(path.stem for path in (rules_root(ROOT)).glob("*.py") if path.stem != "pre_done_bridge")
    bridge = _bridge()
    assert set(names) == set(bridge.WIRED) | set(bridge.RETIRED)
    assert not (set(bridge.WIRED) & set(bridge.RETIRED))
    for name, reason in bridge.RETIRED.items():
        assert str(reason).strip()
    pre = (runtime_root(ROOT) / "pre_done_review.py").read_text(encoding="utf-8")
    done = (runtime_root(ROOT) / "dod.py").read_text(encoding="utf-8")
    assert "apply_wired_rules" in pre
    assert "apply_wired_rules" in done
    dump = tmp_path / "dump.log"
    dump.write_bytes(b"x" * 8192)
    cases = []
    for name, payload, needle in CASES:
        if name == "large_read_deny":
            payload = {"tool_name": "read", "tool_input": {"file_path": str(dump)}}
        cases.append((name, payload, needle))
    assert {name for name, _payload, _needle in cases} == set(bridge.WIRED)
    for name, payload, needle in cases:
        result = bridge.invoke(name, payload)
        assert result["ok"] is False, name
        assert any(needle in str(hit) for hit in result["hits"]), (name, result)
    direct = bridge.load_module("mega_pr").evaluate("ship one PR per ticket")
    via = bridge.invoke("mega_pr", "ship one PR per ticket")
    assert direct["hits"] == via["hits"]
    ethics = bridge.load_module("ethics_check")
    assert ethics.blocks_submit(None) is True


def _load_design(name: str):
    path = DESIGN / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"ce_design_{name}", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_design_rules_keep_their_evaluate_contract():
    for name, payload, needle in DESIGN_CASES:
        result = _load_design(name).evaluate(payload)
        assert result["ok"] is False, name
        assert any(needle in str(hit) for hit in result["hits"]), (name, result)


def test_pre_done_and_dod_call_the_shipped_rule():
    plan = "ship one PR per ticket"
    reasons = pre_done_review.mechanical_problems({"proofs": [{"id": "pytest", "ran": True}], "rules": {"mega_pr": plan}})
    assert any("one-pr-per-ticket" in item for item in reasons)
    rows = dod.evaluate({"pr": {"labels": [{"name": "bug"}], "body": "Fixes #1\n", "files": []}, "checks": [], "human": True, "rules": {"mega_pr": plan}, })
    assert any(status == "gap" and "one-pr-per-ticket" in detail for _name, status, detail in rows)


def test_record_unverifiable_gate_once_without_sign_off(tmp_path: Path):
    path = tmp_path / "owner-gate.json"
    reason = "voice recording is not available in this session"
    first = owner_gate.record_unverifiable_gate(path, issue_id="71", reason=reason)
    assert first["blocking"] == "blocking: unverifiable"
    assert first["record"] is True
    assert first["sign_off"] is False
    assert first["ask"] == ""
    assert first["poll"] is False
    second = owner_gate.record_unverifiable_gate(path, issue_id="71", reason=reason)
    assert second["record"] is False
    assert second["blocking"] == "blocking: unverifiable"
    body = path.read_text(encoding="utf-8")
    assert "blocking: unverifiable" in body
    assert '"issue": "71"' in body
    assert "sign_off" in body
    assert "approved" not in body.casefold()
    assert "PNG" not in body


def test_ab_report_host_is_scrubbed():
    text = (evals_experiments_root(ROOT) / "harness-ab" / "REPORT.md").read_text(encoding="utf-8")
    assert "TheMohie" not in text
    assert "mohab@" not in text.casefold()
    assert "<user>@<host>" in text


def test_large_read_deny_binary_images(tmp_path: Path):
    rule = _bridge().load_module("large_read_deny")
    png_magic = b"\x89PNG\r\n\x1a\n"
    jpg_magic = b"\xff\xd8\xff"
    webp_magic = b"RIFF\x00\x00\x00\x00WEBP"

    def write(name: str, head: bytes, size: int) -> Path:
        path = tmp_path / name
        path.write_bytes(head + b"\x00" * (size - len(head)))
        return path

    text_file = write("big.txt", b"a", 262_144)
    log_file = write("dump.log", b"x", 8_192)
    valid_png = write("ok.png", png_magic, 300_000)
    valid_jpg = write("ok.jpg", jpg_magic, 300_000)
    valid_webp = write("ok.webp", webp_magic, 300_000)
    spoof_png = write("spoof.png", b"not an image ", 300_000)
    mismatch_png = write("mismatch.png", jpg_magic, 300_000)
    huge_png = tmp_path / "huge.png"
    with huge_png.open("wb") as handle:
        handle.write(png_magic)
        handle.seek(rule.IMAGE_BYTES - 1)
        handle.write(b"\x00")

    text_deny = rule.deny_reason("read", {"file_path": str(text_file)})
    assert text_deny is not None and "Read denied" in text_deny and "image cap" not in text_deny

    log_deny = rule.deny_reason("read", {"file_path": str(log_file)})
    assert log_deny is not None and "Read denied" in log_deny and "image cap" not in log_deny

    assert rule.deny_reason("read", {"file_path": str(valid_png)}) is None
    assert rule.deny_reason("read", {"file_path": str(valid_jpg)}) is None
    assert rule.deny_reason("read", {"file_path": str(valid_webp)}) is None

    spoof_deny = rule.deny_reason("read", {"file_path": str(spoof_png)})
    assert spoof_deny is not None and "Read denied" in spoof_deny and "image cap" not in spoof_deny

    mismatch_deny = rule.deny_reason("read", {"file_path": str(mismatch_png)})
    assert mismatch_deny is not None and "Read denied" in mismatch_deny and "image cap" not in mismatch_deny

    huge_deny = rule.deny_reason("read", {"file_path": str(huge_png)})
    assert huge_deny is not None and "Read denied" in huge_deny and f"image cap {rule.IMAGE_BYTES} bytes" in huge_deny

    assert rule.deny_reason("read", {"file_path": str(huge_png), "limit": 1}) is None
    assert rule._is_binary_image(str(valid_png)) is True
    assert rule._is_binary_image(str(tmp_path / "missing.png")) is False
