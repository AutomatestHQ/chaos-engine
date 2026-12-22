"""#1170 docs fallback and clean-room notice stay recorded."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_mcp_cli_names_llms_txt_fallback() -> None:
    text = (ROOT / "harness/skills/mcp-cli/SKILL.md").read_text(encoding="utf-8")
    assert "llms.txt" in text
    assert "llms-full.txt" in text
    assert 'description: "Call MCP servers via tool.py mcp (opt-in leases)."' in text


def test_notices_record_gemini_and_mobile_attribution() -> None:
    text = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "google-gemini/gemini-skills" in text
    assert "google-gemini/gemini-api-cli" in text
    assert "RikkaApps/Shizuku" in text
    assert "Genymobile/scrcpy" in text
