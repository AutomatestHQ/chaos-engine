"""WEB-QA-CE-E1 design-qc hardening (#1356)."""
from __future__ import annotations
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from tests.support.io_helpers import load_mod
ROOT = Path(__file__).resolve().parents[2]
RULES = ROOT / "addons/design-qc/rules"
QC = ROOT / "addons/design-qc/scripts/design_qc.py"
def _rule(name: str):
    return load_mod("w1356_" + name, RULES / f"{name}.py", register=False)
def test_fluid_engine_desktop_crush_and_vacuous_preview() -> None:
    cms = _rule("cms_block_identity")
    base = {"current_block_text": "hi", "expected_pre_text": "hi", "block_id": "b1"}
    crushed = cms.evaluate({**base, "fluid_engine": True, "viewport_width_px": 1512, "container_width_px": 223})
    assert "fluid-engine-desktop-crush" in crushed["hits"]
    wide = cms.evaluate({**base, "fluid_engine": True, "viewport_width_px": 1512, "container_width_px": 1400})
    assert wide["ok"] is True
    prev = _rule("preview_at_real_width")
    vac = prev.evaluate({"orchestrator_pass": True, "preview_width_px": 223, "real_container_width_px": 223, "viewport_width_px": 1512})
    assert "vacuous-narrow-desktop-container" in vac["hits"]
    ok = prev.evaluate({"orchestrator_pass": True, "preview_width_px": 1200, "real_container_width_px": 1200, "viewport_width_px": 1512})
    assert ok["ok"] is True
def test_web_ui_nav_wrap_og_and_tombstone(tmp_path: Path) -> None:
    p390, p1440 = tmp_path / "390.png", tmp_path / "1440.png"
    p390.write_bytes(b"a"); p1440.write_bytes(b"b")
    h390, h1440 = hashlib.sha256(b"a").hexdigest(), hashlib.sha256(b"b").hexdigest()
    gate = _rule("web_ui_gate")
    obs = {
        "bidi_ok": True, "no_raw_urls_in_copy": True, "min_contrast_ratio": 5.0,
        "alignment_ok": True, "render_widths_px": [390, 1440], "independent_visual_review": True,
        "render_artifacts": [
            {"path": str(p390), "sha256": h390, "width_px": 390},
            {"path": str(p1440), "sha256": h1440, "width_px": 1440},
        ],
        "layout": {"viewport": {"x": 0, "y": 0, "w": 1512, "h": 900}, "elements": [
            {"x": 0, "y": 0, "w": 223, "h": 100, "engine": "fluid", "brand_wrap_lines": 2},
            {"x": 10, "y": 10, "w": 100, "h": 40, "role": "nav"},
            {"x": 90, "y": 20, "w": 100, "h": 40, "nav_item": True},
        ]},
        "og_title": "مرحبا SHAFT \u2014 Test",
        "page_text": "legacy AUTOMA-TEST token",
    }
    hits = gate.evaluate(obs)["hits"]
    for exp in (
        "elements[0]:fluid-engine-narrow-column-crush",
        "elements[0]:mid-word-brand-wrap",
        "nav-overlap:1:2",
        "og-title-banned-em-dash",
        "og-title-unisolated-bidi",
        "tombstoned-or-stale-token",
    ):
        assert exp in hits, (exp, hits)
def test_unslop_flags_legacy_mark_and_palette(tmp_path: Path) -> None:
    page = tmp_path / "leak.html"
    page.write_text("AUTOMA-TEST split-gear-C " + "#" + "FFB547\n", encoding="utf-8")
    proc = subprocess.run([sys.executable, str(QC), "unslop", str(page)], capture_output=True, text=True, check=False)
    data = json.loads(proc.stdout)
    rules = [hit.rsplit(" ", 1)[-1] for hit in data.get("hits", [])]
    assert proc.returncode == 1
    assert "legacy-brand-mark" in rules
    assert "legacy-caliber-palette" in rules
    svg = tmp_path / "mark.svg"
    svg.write_text('<svg><text>swirl-S</text><rect fill="#' + "14B8A6" + '"/></svg>\n', encoding="utf-8")
    proc = subprocess.run([sys.executable, str(QC), "unslop", str(svg)], capture_output=True, text=True, check=False)
    data = json.loads(proc.stdout)
    rules = [hit.rsplit(" ", 1)[-1] for hit in data.get("hits", [])]
    assert "legacy-brand-mark" in rules and "legacy-caliber-palette" in rules
