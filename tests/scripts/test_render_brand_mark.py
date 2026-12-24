"""Scan of the Caliber v2.0 (caliber-v1) ChaosEngine symbol, 5-tier HiDPI engine, and CI validator (#1270)."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import brand_root, runtime_root  # noqa: E402

SVG = brand_root(ROOT) / "symbol-primary.svg"
_BITS = (0x1, 0x2)
_FORBIDDEN_QUADRANTS = set("▗▟▞▝▛▜▙▌▐▖▘▚")
_INK = {
    "titanium upper arch": (300.0, 260.0),
    "navy lower base": (300.0, 760.0),
    "garnet upper gate": (720.0, 280.0),
    "garnet cyber-octagon": (528.0, 450.0),
}
_GAPS = {
    (9, 17): {
        "left mid-channel": (240.0, 512.0),
        "right aperture": (740.0, 512.0),
    },
}


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    spec.loader.exec_module(module)
    return module


MARK = load("ce_render_brand_mark", ROOT / "scripts" / "ci" / "render_brand_mark.py")
CALIBER_CHECK = load("ce_check_caliber_brand", ROOT / "scripts" / "ci" / "check_caliber_brand.py")


def _rect(x0: float, y0: float, x1: float, y1: float) -> list[list[tuple[float, float]]]:
    return [[(x0, y0), (x1, y0), (x1, y1), (x0, y1)]]


def _source(layers, x: float, y: float) -> str:
    role = MARK._sample_role(layers, x, y)
    bucket = MARK._bucket(role)
    return {"core": "c", "armour": "a"}.get(bucket, " ")


def _letterbox(layers, rows: int, cols: int):
    left, top, right, bottom = MARK.ink_box(layers)
    ink_w = right - left
    ink_h = bottom - top
    box_w = float(cols)
    box_h = float(rows * 2)
    scale = min(box_w / ink_w, box_h / ink_h)
    drawn_w = ink_w * scale
    drawn_h = ink_h * scale
    return {
        "left": left,
        "top": top,
        "pad_x": (box_w - drawn_w) / 2.0,
        "pad_y": (box_h - drawn_h) / 2.0,
        "scale": scale,
        "x_step": box_w / cols,
        "y_step": box_h / (rows * 2),
        "box_w": box_w,
        "box_h": box_h,
    }


def _pixel(box, x: float, y: float) -> tuple[int, int]:
    sx = box["pad_x"] + (x - box["left"]) * box["scale"]
    sy = box["pad_y"] + (y - box["top"]) * box["scale"]
    if not (0 <= sx < box["box_w"] and 0 <= sy < box["box_h"]):
        raise AssertionError(f"({x}, {y}) is outside the mark")
    px = min(int(box["box_w"] / box["x_step"]) - 1, int(sx / box["x_step"]))
    py = min(int(box["box_h"] / box["y_step"]) - 1, int(sy / box["y_step"]))
    return px, py


def _subpixel(table, box, x: float, y: float) -> str:
    px, py = _pixel(box, x, y)
    row, col = py // 2, px
    glyphs, mask = table[row]
    bits = next(key for key, value in MARK.HALF_BLOCKS.items() if value == glyphs[col])
    if bits & _BITS[py % 2] == 0:
        return " "
    return "c" if mask[col] == "c" else "a"


def test_thin_armour_sample_does_not_count_as_coverage() -> None:
    layers = [("navy", _rect(0.02, 0.02, 0.12, 0.70)), ("garnet", _rect(1.0, 0.0, 2.0, 2.0))]
    glyphs, mask = MARK.raster(layers, 1, 2)[0]
    assert glyphs[0] == " "
    assert mask[0] == " "
    assert glyphs[1] == "█"
    assert mask[1] == "c"
    assert MARK.COVERAGE == MARK.SAMPLES * MARK.SAMPLES // 2 + 1


def test_wide_and_stack_keep_caliber_geometry_and_half_blocks() -> None:
    layers = MARK.load_layers(SVG.read_text(encoding="utf-8"))
    assert MARK.WIDE == MARK.STACK == (9, 17)
    for rows, cols in (MARK.WIDE, MARK.STACK):
        table = MARK.raster(layers, rows, cols)
        assert not any(ch in _FORBIDDEN_QUADRANTS for glyphs, _m in table for ch in glyphs)
        box = _letterbox(layers, rows, cols)
        for name, point in _GAPS[(rows, cols)].items():
            assert _source(layers, *point) == " ", name
        for name, point in _INK.items():
            expect = _source(layers, *point)
            assert expect in {"a", "c"}, name
            assert _subpixel(table, box, *point) == expect, (rows, cols, name)


def test_red_core_never_bleeds_into_armour() -> None:
    tied = [("navy", _rect(0.0, 0.0, 1.0, 1.0)), ("garnet", _rect(0.0, 1.0, 1.0, 2.0))]
    glyph, mask = MARK.raster(tied, 1, 1)[0]
    bits = next(key for key, value in MARK.HALF_BLOCKS.items() if value == glyph)
    assert mask == "c"
    assert bits & 0x2 == 0x2
    assert bits & 0x1 == 0
    armour_wins = [
        ("navy", _rect(0.0, 0.0, 1.0, 2.0)),
        ("garnet", _rect(0.0, 0.0, 1.0, 0.4) + _rect(1.0, 0.0, 2.0, 2.0)),
    ]
    row = MARK.raster(armour_wins, 1, 2)
    glyph, mask = row[0]
    bits = next(key for key, value in MARK.HALF_BLOCKS.items() if value == glyph[0])
    assert mask[0] == " "
    assert bits == 0x3
    assert mask[1] == "c"


def test_symbol_paths_are_in_both_lockups() -> None:
    primary = SVG.read_text(encoding="utf-8")
    paths = re.findall(r'\sd="([^"]+)"', primary)
    assert len(paths) == 4
    for name in ("lockup-light.svg", "lockup-dark.svg"):
        lockup = (brand_root(ROOT) / name).read_text(encoding="utf-8")
        for path in paths:
            assert path in lockup, name


def test_wide_wordmark_and_hidpi_engine_match_generator() -> None:
    import io
    symbol = MARK.load_layers(SVG.read_text(encoding="utf-8"))
    light = (brand_root(ROOT) / "lockup-light.svg").read_text(encoding="utf-8")
    table, row = MARK.scan_wordmark(symbol, light)
    assert row > 0
    assert any(glyph != " " for glyphs, _mask in table for glyph in glyphs)
    for _glyphs, mask in table:
        assert "c" not in mask
    ui = load("ce_ui_wordmark", runtime_root(ROOT) / "ce_ui.py")
    assert ui.BRAND_WORDMARK_WIDE == table
    assert ui.BRAND_WORDMARK_ROW == row
    hidpi = load("ce_ui_hidpi_test", runtime_root(ROOT) / "ce_ui_hidpi.py")
    assert hidpi.CALIBER_GEOMETRY == "caliber-v1"
    assert hidpi.detect_tier({"KITTY_WINDOW_ID": "1"}, tty=True) == "kitty"
    assert hidpi.detect_tier({"TERM_PROGRAM": "iTerm.app"}, tty=True) == "iterm2"
    assert hidpi.detect_tier({"TERM": "xterm-sixel"}, tty=True) == "sixel"
    assert hidpi.detect_tier({"COLORTERM": "truecolor"}, tty=True) == "quadrant24"
    # NO_COLOR, TERM=dumb, CHAOS_ENGINE_COLOR=never, CI, and non-TTY force halfblock + 0 ESC bytes
    for env in (
        {"NO_COLOR": "1", "KITTY_WINDOW_ID": "1", "COLORTERM": "truecolor"},
        {"TERM": "dumb", "KITTY_WINDOW_ID": "1", "COLORTERM": "truecolor"},
        {"CHAOS_ENGINE_COLOR": "never", "KITTY_WINDOW_ID": "1"},
        {"CI": "true", "KITTY_WINDOW_ID": "1"},
    ):
        assert hidpi.detect_tier(env, tty=True) == "halfblock", env
        assert "\x1b" not in hidpi.render_emblem(env, tty=True), env
    non_tty_env = {"KITTY_WINDOW_ID": "1", "COLORTERM": "truecolor"}
    assert hidpi.detect_tier(non_tty_env, stream=io.StringIO()) == "halfblock"
    assert "\x1b" not in hidpi.render_emblem(non_tty_env, stream=io.StringIO())
    assert "\x1b" not in hidpi.render_emblem(non_tty_env, tty=False)
    assert "\x1b_G" in hidpi.render_emblem(tier="kitty")
    assert "\x1b]1337;File=" in hidpi.render_emblem(tier="iterm2")
    assert "\x1bPq" in hidpi.render_emblem(tier="sixel")
    assert "38;2;196;22;42m" in hidpi.render_emblem(tier="quadrant24")
    assert MARK.main(["--check"]) == 0
    assert CALIBER_CHECK.main([]) == 0


def test_caliber_brand_validator_rejects_spoofs_xss_alt_colors_and_unlisted_svgs(tmp_path) -> None:
    import hashlib
    import json
    brand = tmp_path / "docs" / "brand"
    pack = tmp_path / "addons" / "design-skills" / "brand"
    brand.mkdir(parents=True)
    pack.mkdir(parents=True)
    pal = {
        "schemaVersion": 4,
        "colors": {
            "calmCanvas": "#FFFFFF", "deepNavy": "#00335C", "kryptonSapphire": "#005596",
            "cyberGarnet": "#C4162A", "anodizedTitanium": "#526378", "stealthObsidian": "#0F172A",
        },
    }
    (brand / "palette.json").write_text(json.dumps(pal), encoding="utf-8")
    good_svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" data-geometry="caliber-v1"><path d="M0 0H10V10H0Z" fill="#00335C"/></svg>'

    def _write_case(svg_text: str, *, extra_unlisted: bool = False) -> list[str]:
        target = brand / "symbol-primary.svg"
        target.write_text(svg_text, encoding="utf-8")
        sha = hashlib.sha256(target.read_bytes()).hexdigest()
        manifest = {"first_party": {"chaosengine": {"assets": {"symbol": {"path": "symbol-primary.svg", "viewBox": "0 0 10 10", "sha256": sha}}}}}
        (brand / "brand-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (pack / "MANIFEST.json").write_text(json.dumps({"files": []}), encoding="utf-8")
        extra = brand / "rogue.svg"
        if extra_unlisted:
            extra.write_text(good_svg, encoding="utf-8")
        elif extra.exists():
            extra.unlink()
        return CALIBER_CHECK.audit_caliber_brand(tmp_path)

    assert _write_case(good_svg) == []
    # Comment spoof without root data-geometry attribute
    spoof = '<!-- data-geometry="caliber-v1" --><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><path d="M0 0H10V10H0Z" fill="#00335C"/></svg>'
    assert any("data-geometry" in f for f in _write_case(spoof))
    # Active <script> element
    xss = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" data-geometry="caliber-v1"><script>alert(1)</script></svg>'
    assert any("<script>" in f for f in _write_case(xss))
    # 8-digit hex and rgb() Sapphire bypasses
    hex8 = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" data-geometry="caliber-v1"><rect width="10" height="10" fill="#005596FF"/></svg>'
    assert any("005596" in f for f in _write_case(hex8))
    rgb = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" data-geometry="caliber-v1"><rect width="10" height="10" fill="rgb(0, 85, 150)"/></svg>'
    assert any("005596" in f for f in _write_case(rgb))
    # Unlisted SVG in docs/brand/
    assert any("unlisted SVG" in f for f in _write_case(good_svg, extra_unlisted=True))


def test_check_fails_when_the_checked_in_wordmark_drifts(tmp_path, monkeypatch) -> None:
    source = (runtime_root(ROOT) / "ce_ui.py").read_text(encoding="utf-8")
    assert "BRAND_WORDMARK_WIDE = (" in source
    mutated = source.replace("BRAND_WORDMARK_WIDE = (", "BRAND_WORDMARK_WIDE = (\n    ('x', ' '),", 1)
    target = tmp_path / "ce_ui.py"
    target.write_text(mutated, encoding="utf-8")
    monkeypatch.setattr(MARK, "TARGET", target)
    assert MARK.main(["--check"]) == 1
