def _load_preflight_for_subagent_contract():
    import importlib.util
    from pathlib import Path

    script_path = Path(__file__).resolve().parents[2] / "harness" / "scripts" / "orchestration_preflight.py"
    spec = importlib.util.spec_from_file_location("ce_orchestration_preflight_contract", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_subagent_contract_emitted_brief_passes_all_invariants():
    mod = _load_preflight_for_subagent_contract()
    brief = mod.emit_subagent_brief("Build and verify release artifact")
    report = mod.validate_subagent_brief_text(brief)
    assert report["schema_version"] == "ce-subagent-contract/v1"
    assert report["valid"] is True
    assert report["violations"] == []


def test_subagent_contract_rejects_artificial_offline_bans_unless_airgapped():
    mod = _load_preflight_for_subagent_contract()
    brief = mod.emit_subagent_brief("Compile Android SDK 35 target")
    poisoned = brief + "\nConstraint: run 100% OFFLINE with ZERO network calls.\n"
    rejected = mod.validate_subagent_brief_text(poisoned)
    assert rejected["valid"] is False
    codes = {v["code"] for v in rejected["violations"]}
    assert "ARTIFICIAL_OFFLINE_BAN" in codes

    allowed = mod.validate_subagent_brief_text(poisoned, airgapped_fixture_test=True)
    assert allowed["valid"] is True


def test_subagent_contract_rejects_taint_tools_and_ask_question():
    mod = _load_preflight_for_subagent_contract()
    brief = mod.emit_subagent_brief("Publish release diagnostics")
    tainted = (
        brief
        + "\nStep 1: call google:search to check docs.\n"
        + "Step 2: call ask_question if an SDK path is missing.\n"
    )
    report = mod.validate_subagent_brief_text(tainted)
    assert report["valid"] is False
    codes = {v["code"] for v in report["violations"]}
    assert "WEB_TAINT_TOOL_FORWARDED" in codes
    assert "INTERACTIVE_QUESTION_ALLOWED" in codes


def test_subagent_contract_structured_validator_and_cli_roundtrip(tmp_path):
    import json
    import subprocess
    import sys
    from pathlib import Path

    mod = _load_preflight_for_subagent_contract()
    script_path = Path(__file__).resolve().parents[2] / "harness" / "scripts" / "orchestration_preflight.py"

    emit_proc = subprocess.run(
        [sys.executable, str(script_path), "--emit-subagent-brief", "Wave delivery worker"],
        capture_output=True,
        text=True,
        check=True,
    )
    brief_file = tmp_path / "brief.md"
    brief_file.write_text(emit_proc.stdout, encoding="utf-8")

    check_proc = subprocess.run(
        [sys.executable, str(script_path), "--check-subagent-brief", str(brief_file)],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(check_proc.stdout)
    assert payload["valid"] is True

    bad_contract = mod.validate_subagent_contract(
        {
            "untainted_vm": True,
            "full_network": False,
            "full_vm": True,
            "interactive_questions": "allowed",
            "taint_tools": ["google:search"],
        }
    )
    assert bad_contract["valid"] is False
    bad_codes = {v["code"] for v in bad_contract["violations"]}
    assert {
        "TAINT_TOOLS_NONEMPTY",
        "FULL_NETWORK_REQUIRED",
        "INTERACTIVE_QUESTIONS_MUST_BE_FORBIDDEN",
    }.issubset(bad_codes)
