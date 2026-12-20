"""Issue 357: PPTX deck audit from zip and XML."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "addons/design-skills/scripts/deck_audit.py"
ALLOW = ROOT / "tests/fixtures/design-413/deck/allow-ab.json"
SLIDE_CX, SLIDE_CY = 9144000, 6858000

def _shape(name: str, x: int, y: int, cx: int, cy: int, text: str, fill: str = "FFFFFF", font: str = "000000", sz: str = "1400", kind: str = "solid") -> str:
    if kind == "grad":
        fill_xml = ("<a:gradFill><a:gsLst>" "<a:gs pos=\"0\"><a:srgbClr val=\"FFFFFF\"/></a:gs>" "<a:gs pos=\"100000\"><a:srgbClr val=\"000000\"/></a:gs>" "</a:gsLst></a:gradFill>")
    else:
        fill_xml = f"<a:solidFill><a:srgbClr val=\"{fill}\"/></a:solidFill>"
    return f"""<p:sp>
      <p:nvSpPr><p:cNvPr id="2" name="{name}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
      <p:spPr>
        <a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>
        {fill_xml}
      </p:spPr>
      <p:txBody><a:p><a:r>
        <a:rPr sz="{sz}"><a:solidFill><a:srgbClr val="{font}"/></a:solidFill></a:rPr>
        <a:t>{text}</a:t>
      </a:r></a:p></p:txBody>
    </p:sp>"""

def _pptx(path: Path, shapes: list[str], media: dict[str, bytes] | None = None) -> None:
    slide = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<p:cSld><p:spTree>{"".join(shapes)}</p:spTree></p:cSld></p:sld>'
    )
    presentation = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<p:sldSz cx="{SLIDE_CX}" cy="{SLIDE_CY}"/></p:presentation>'
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("ppt/presentation.xml", presentation)
        archive.writestr("ppt/slides/slide1.xml", slide)
        for name, payload in (media or {}).items():
            archive.writestr(f"ppt/media/{name}", payload)

def _run(pptx: Path, *extra: str) -> tuple[int, dict]:
    proc = subprocess.run([sys.executable, str(SCRIPT), str(pptx), *extra], capture_output=True, text=True, check=False, )
    return proc.returncode, json.loads(proc.stdout)

def _codes(data: dict) -> list[str]:
    return [item["code"] for item in data.get("findings", [])]

def test_clean_exits_0(tmp_path: Path) -> None:
    deck = tmp_path / "clean.pptx"
    _pptx(deck, [_shape("Title", 0, 0, 3000000, 800000, "Hi")])
    code, data = _run(deck)
    assert code == 0, data
    assert _codes(data) == [] or _codes(data) == ["TEXT_OVERFLOW_EST"]
    assert "OFF_SLIDE" not in _codes(data)
    assert "LOW_CONTRAST" not in _codes(data)

def test_off_slide(tmp_path: Path) -> None:
    deck = tmp_path / "off.pptx"
    _pptx(deck, [_shape("Title", 9000000, 0, 500000, 400000, "Hi")])
    code, data = _run(deck)
    assert code == 1
    assert "OFF_SLIDE" in _codes(data)

def test_overlap(tmp_path: Path) -> None:
    deck = tmp_path / "over.pptx"
    _pptx(deck, [_shape("A", 0, 0, 2000000, 1000000, "One"), _shape("B", 1000000, 0, 2000000, 1000000, "Two"), ])
    code, data = _run(deck)
    assert code == 1
    assert "OVERLAP" in _codes(data)

def test_low_contrast(tmp_path: Path) -> None:
    deck = tmp_path / "contrast.pptx"
    _pptx(deck, [_shape("Title", 0, 0, 3000000, 800000, "Hi", fill="444444", font="000000")])
    code, data = _run(deck)
    assert code == 1
    assert "LOW_CONTRAST" in _codes(data)

def test_allowlisted_overlap_exits_0(tmp_path: Path) -> None:
    deck = tmp_path / "allow.pptx"
    _pptx(deck, [_shape("A", 0, 0, 2000000, 1000000, "One"), _shape("B", 1000000, 0, 2000000, 1000000, "Two"), ])
    code, data = _run(deck, "--allow", str(ALLOW))
    assert code == 0, data
    assert "OVERLAP" not in _codes(data)

def test_overflow_estimate_does_not_fail_alone(tmp_path: Path) -> None:
    deck = tmp_path / "estimate.pptx"
    _pptx(deck, [_shape("Title", 0, 0, 200000, 800000, "A" * 40, sz="1800")])
    code, data = _run(deck)
    assert code == 0, data
    assert "TEXT_OVERFLOW_EST" in _codes(data)
    blob = json.dumps(data).casefold()
    assert "estimate" in blob

def test_gradient_behind_text_is_unknown(tmp_path: Path) -> None:
    deck = tmp_path / "grad.pptx"
    _pptx(deck, [_shape("Title", 0, 0, 3000000, 800000, "Hi", kind="grad")])
    code, data = _run(deck)
    assert code == 0, data
    assert "LOW_CONTRAST" not in _codes(data)
    assert "unknown" in json.dumps(data).casefold()

def test_asset_hash_is_exact(tmp_path: Path) -> None:
    payload = b"asset-bytes"
    digest = hashlib.sha256(payload).hexdigest()
    deck = tmp_path / "media.pptx"
    _pptx(deck, [_shape("Title", 0, 0, 3000000, 800000, "Hi")], {"hero.bin": payload})
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"claim_id": "hero", "source_file_sha256": digest[:16]}]), encoding="utf-8")
    code, data = _run(deck, "--manifest", str(bad))
    assert code == 1
    assert "ASSET_MISSING" in _codes(data)
    assert "hero" in json.dumps(data)
    good = tmp_path / "good.json"
    good.write_text(json.dumps([{"claim_id": "hero", "source_file_sha256": digest}]), encoding="utf-8")
    code, data = _run(deck, "--manifest", str(good))
    assert code == 0, data
    assert "ASSET_MISSING" not in _codes(data)
