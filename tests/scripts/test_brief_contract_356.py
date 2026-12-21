"""Issue 356: design-brief strings compare under NFC only."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "addons/design-skills/scripts/brief_contract.py"
FIX = ROOT / "tests/fixtures/design-413/brief"

def canon(texts: list[str], colours: list[str]) -> str:
    raw = json.dumps({"required_hex": colours, "required_texts": texts}, ensure_ascii=False, sort_keys=True, separators=(",", ":"), ).encode()
    return hashlib.sha256(raw).hexdigest()

def run(brief: Path, artifact: Path, *extra: str) -> tuple[int, dict]:
    proc = subprocess.run([sys.executable, str(SCRIPT), str(brief), str(artifact), *extra], capture_output=True, text=True, check=False, )
    return proc.returncode, json.loads(proc.stdout)

def test_exact_pass() -> None:
    code, data = run(FIX / "exact-brief.json", FIX / "exact-artifact.json")
    assert code == 0
    assert data["status"] == "pass"

def test_case_fold_fails() -> None:
    code, data = run(FIX / "exact-brief.json", FIX / "case-artifact.json")
    assert code == 1
    assert any("Hello" in item for item in data.get("problems", []))

def test_double_space_fails() -> None:
    code, _data = run(FIX / "space-brief.json", FIX / "space-artifact.json")
    assert code == 1

def test_ellipsis_fails() -> None:
    code, _data = run(FIX / "exact-brief.json", FIX / "ellipsis-artifact.json")
    assert code == 1

def test_split_boxes_fail() -> None:
    code, _data = run(FIX / "exact-brief.json", FIX / "split-artifact.json")
    assert code == 1

def test_nfc_equivalent_passes() -> None:
    code, data = run(FIX / "nfc-brief.json", FIX / "nfc-artifact.json")
    assert code == 0, data
    assert data["status"] == "pass"

def test_missing_hex_is_named() -> None:
    code, data = run(FIX / "exact-brief.json", FIX / "missing-hex-artifact.json")
    assert code == 1
    blob = json.dumps(data)
    assert "#112233" in blob.casefold()

def test_thin_strip_warns_without_failing() -> None:
    code, data = run(FIX / "exact-brief.json", FIX / "strip-artifact.json")
    assert code == 0
    blob = json.dumps(data).casefold()
    assert "warn" in blob or "warning" in blob
    assert "#112233" in blob

def test_changed_brief_names_both_hashes(tmp_path: Path) -> None:
    approved = canon(["Hello"], ["#112233"])
    brief = {"round": 2, "approved_sha256": approved, "required_texts": ["Hello there"], "required_hex": ["#112233"], }
    artifact = {"boxes": ["Hello there"], "fills": [{"hex": "#112233", "height": 24}]}
    brief_path = tmp_path / "brief.json"
    art_path = tmp_path / "art.json"
    brief_path.write_text(json.dumps(brief), encoding="utf-8")
    art_path.write_text(json.dumps(artifact), encoding="utf-8")
    code, data = run(brief_path, art_path)
    assert code == 1
    blob = json.dumps(data)
    assert approved in blob
    assert canon(["Hello there"], ["#112233"]) in blob
    code, data = run(brief_path, art_path, "--owner-approved")
    assert code == 0, data
