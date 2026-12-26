"""#616 protected-name TTS gate and ASR provenance; #617 shipped brand pack."""
from __future__ import annotations
import hashlib
import json
import subprocess
import sys
from pathlib import Path
import pytest
ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "addons" / "design-qc" / "scripts"
PACK = ROOT / "addons" / "design-qc" / "brand"
DOCS = ROOT / "docs" / "brand"
QC = SCRIPTS / "design_qc.py"
SHARED = ("symbol-primary.svg", "symbol-light.svg", "symbol-dark.svg", "lockup-light.svg", "lockup-dark.svg", "palette.json", )
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
if (ROOT / "harness").is_dir() and str(ROOT / "harness") not in sys.path:
    sys.path.insert(0, str(ROOT / "harness"))
import design_qc  # noqa: E402
from runtime.repo_layout import brand_root  # noqa: E402
def _words(count: int, swap: str | None = None) -> str:
    tokens = [f"w{i}" for i in range(count)]
    tokens[7] = "Acme"
    if swap is not None:
        tokens[7] = swap
    return " ".join(tokens)
def _ready(tmp: Path, script: str, transcript: str) -> list[str]:
    script_path = tmp / "script.txt"
    transcript_path = tmp / "transcript.txt"
    tokens = tmp / "tokens.txt"
    script_path.write_text(script + "\n", encoding="utf-8")
    transcript_path.write_text(transcript + "\n", encoding="utf-8")
    tokens.write_text(" ".join(["ok"] * 40), encoding="utf-8")
    return [sys.executable, str(QC), "tts", str(script_path), str(transcript_path), "--tokens", str(tokens), "--language-id", "en", "--max-wer", "0.05", ]
def _run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, check=False, capture_output=True, text=True)
def test_protected_name_fails_and_plain_wer_passes(tmp_path: Path) -> None:
    script = _words(40)
    heard = _words(40, "Akme")
    terms = tmp_path / "terms.json"
    terms.write_text(json.dumps([{"term": "Acme", "forbidden_variants": ["Akme"]}]), encoding="utf-8", )
    plain = _run(_ready(tmp_path, script, heard))
    assert plain.returncode == 0, plain.stdout + plain.stderr
    gated = _run(_ready(tmp_path, script, heard) + ["--protected", str(terms)])
    assert gated.returncode != 0
    assert "Acme" in gated.stdout and "Akme" in gated.stdout
def test_forbidden_variant_fails_even_when_term_is_present(tmp_path: Path) -> None:
    script = _words(40) + " extra"
    transcript = _words(40) + " Akme"
    terms = tmp_path / "terms.json"
    terms.write_text(json.dumps([{"term": "Acme", "forbidden_variants": ["Akme"]}]), encoding="utf-8", )
    result = _run(_ready(tmp_path, script, transcript) + ["--protected", str(terms)])
    assert result.returncode != 0
    assert "Akme" in result.stdout
def test_fold_does_not_hide_a_protected_variant(tmp_path: Path) -> None:
    script = _words(40)
    heard = _words(40, "Akme")
    terms = tmp_path / "terms.json"
    terms.write_text(json.dumps([{"term": "Acme", "forbidden_variants": ["Akme"]}]), encoding="utf-8", )
    result = _run(_ready(tmp_path, script, heard) + ["--fold", "akme=acme", "--protected", str(terms)])
    assert result.returncode != 0
    assert "Acme" in result.stdout and "Akme" in result.stdout
def test_asr_provenance(tmp_path: Path) -> None:
    script = _words(40)
    base = _ready(tmp_path, script, script)
    slow = tmp_path / "slow.json"
    ok = tmp_path / "ok.json"
    body = {"sample_rate_hz": 24000, "channels": 1, "compute_type": "float32", "model": "whisper-16k", "language": "en", "temperature": 0, }
    slow.write_text(json.dumps(body), encoding="utf-8")
    body["sample_rate_hz"] = 16000
    ok.write_text(json.dumps(body), encoding="utf-8")
    bad = _run(base + ["--asr-meta", str(slow)])
    assert bad.returncode != 0
    assert "24000" in bad.stdout
    good = _run(base + ["--asr-meta", str(ok)])
    assert good.returncode == 0, good.stdout
    missing = _run(base + ["--require-asr-meta"])
    assert missing.returncode != 0
    assert "provenance" in missing.stdout
def test_help_lists_flags_and_schemas_reject_unknown_keys(tmp_path: Path) -> None:
    help_text = _run([sys.executable, str(QC), "tts", "--help"])
    assert help_text.returncode == 0
    assert "--protected" in help_text.stdout
    assert "--asr-meta" in help_text.stdout
    terms = tmp_path / "terms.json"
    terms.write_text(json.dumps([{"term": "Acme", "forbidden_variants": [], "extra": 1}]), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown"):
        design_qc.load_protected_terms(str(terms))
    meta = tmp_path / "asr.json"
    meta.write_text(json.dumps({"sample_rate_hz": 16000, "channels": 1, "compute_type": "float32", "model": "whisper-16k", "language": "en", "temperature": 0, "extra": True, }), encoding="utf-8", )
    with pytest.raises(ValueError, match="unknown"):
        design_qc.load_asr_meta(str(meta))
def test_voice_over_doc_states_16k_rule() -> None:
    text = (ROOT / "addons" / "design-cards" / "references" / "voice-over-tts.md").read_text(encoding="utf-8")
    assert "16 kHz" in text
    assert "float32" in text
def test_brand_pack_hashes_and_sync() -> None:
    manifest = json.loads((PACK / "MANIFEST.json").read_text(encoding="utf-8"))
    listed = {row["path"]: row["sha256"] for row in manifest["files"]}
    assert set(listed) == set(SHARED)
    for name, digest in listed.items():
        payload = (PACK / name).read_bytes()
        assert hashlib.sha256(payload).hexdigest() == digest
        assert payload == (DOCS / name).read_bytes()
    total = sum(path.stat().st_size for path in PACK.iterdir() if path.is_file())
    assert total < 100 * 1024
def test_no_stale_assets_brand_in_design_skills() -> None:
    hits = []
    for name in ("design-skills", "design-cards", "design-qc"):
        root = ROOT / "addons" / name
        for path in root.rglob("*"):
            if path.is_file() and "test_issue_616" not in path.name:
                text = path.read_text(encoding="utf-8", errors="ignore")
                if "assets/brand" in text:
                    hits.append(str(path))
    assert hits == []
def test_brand_root_prefers_existing_pack(tmp_path: Path) -> None:
    assert brand_root(ROOT) == PACK
    assert PACK.is_dir()
    overlay = tmp_path / "install"
    shipped = overlay / "addons" / "design-qc" / "brand"
    shipped.mkdir(parents=True)
    (shipped / "MANIFEST.json").write_text("{}\n", encoding="utf-8")
    assert brand_root(overlay) == shipped
    with pytest.raises(FileNotFoundError):
        brand_root(tmp_path / "empty")
def test_doctor_hash_mismatch(tmp_path: Path) -> None:
    pack = tmp_path / "brand"
    pack.mkdir()
    for path in PACK.iterdir():
        if path.is_file():
            (pack / path.name).write_bytes(path.read_bytes())
    assert design_qc.brand_pack_status(pack) == "pass"
    symbol = pack / "symbol-primary.svg"
    symbol.write_bytes(symbol.read_bytes() + b" ")
    assert design_qc.brand_pack_status(pack) == "hash-mismatch"
    assert design_qc.brand_pack_status(tmp_path / "absent") == "missing"
    doctor = _run([sys.executable, str(QC), "doctor"])
    payload = json.loads(doctor.stdout)
    assert payload["brand_pack"] == "pass"
def test_launch_video_records_manifest_step() -> None:
    text = (ROOT / "addons" / "design-cards" / "references" / "launch-video.md").read_text(encoding="utf-8")
    assert "MANIFEST.json" in text
    assert "addons/design-qc/brand/" in text
