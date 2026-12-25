"""5-tier Caliber v2.0 HiDPI emblem data delegating to ce_ui_ignition (generated)."""
from __future__ import annotations
import base64
import os
from pathlib import Path
from typing import Mapping
CALIBER_GEOMETRY = "caliber-v1"
CALIBER_PALETTE = {"bg": "#FFFFFF", "titanium": "#526378", "navy": "#00335C", "garnet": "#C4162A"}
_FG = {"t": "\x1b[38;2;82;99;120m", "n": "\x1b[38;2;0;51;92m", "g": "\x1b[38;2;196;22;42m"}
EMBLEM_PNG_B64 = 'iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAIAAAD8GO2jAAAAnUlEQVR42u3WsQ2AMAwEwJ+CIWjZhJqOJRiQvSBlBMn7cQyiSOSO8IeIjcDx8kIH/g7M61asdGkfxlRNQC09B0wDjvQLwA040u8AMeBILwI1A0p67ekUwwb4GbYC8XPAAbE1nYDYNs5PhdgzNoBpyes7IOwVESDmkDkQ0KYXwDTMzTZADGUnlNvEejAHUels0ELSjUluT+//RR0IWSfIVOxdc7fnIwAAAABJRU5ErkJggg=='
QUADRANT_GRID = (
    ('                 ', '                 '),
    ('     ▄▄▄▄▖▄▖     ', '     tttttgg     '),
    ('   ▄█████▌██▙▖   ', '   tttttttgggg   '),
    ('   ██▌  ▄▖ ▀▀▘   ', '   ttt  gg ggg   '),
    ('   ▄▄▖ ███▌      ', '   nnn gggg      '),
    ('   ██▌  ▀▘ ▄▄▖   ', '   nnn  gg nnn   '),
    ('   ▀████████▛▘   ', '   nnnnnnnnnnn   '),
    ('     ▀▀▀▀▀▀▘     ', '     nnnnnnn     '),
    ('                 ', '                 '),
)
def _ignition():
    try:
        from runtime import ce_ui_ignition as mod
        return mod
    except ImportError:
        import importlib.util, sys
        p = Path(__file__).resolve().with_name("ce_ui_ignition.py")
        if "ce_ui_ignition" in sys.modules: return sys.modules["ce_ui_ignition"]
        if p.is_symlink(): raise ImportError("symlink ce_ui_ignition.py")
        spec = importlib.util.spec_from_file_location("ce_ui_ignition", p)
        if spec is None or spec.loader is None: raise ImportError("ce_ui_ignition")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["ce_ui_ignition"] = mod
        try: spec.loader.exec_module(mod)
        except BaseException:
            sys.modules.pop("ce_ui_ignition", None)
            raise
        return mod
def detect_tier(environ: Mapping[str, str] | None = None, *, stream: object | None = None, tty: bool | None = None) -> str:
    return _ignition().detect_emblem_tier_name(environ, stream=stream, tty=tty)
def render_kitty() -> str:
    return _ignition().encode_kitty_png(base64.b64decode(EMBLEM_PNG_B64), cols=9)
def render_iterm2() -> str:
    return _ignition().encode_iterm2_image(base64.b64decode(EMBLEM_PNG_B64), width=9)
def render_sixel() -> str:
    return _ignition().encode_sixel_stub(compact_header=False, raster_band="#0!32~-#1!10~#2!12~#3!10~")
def render_quadrant24(environ: Mapping[str, str] | None = None, *, dark_bg: bool | None = None) -> str:
    return "\n".join(_ignition().render_quadrant_theme_grid(QUADRANT_GRID, _FG, environ=environ, dark_bg=dark_bg))
def render_emblem(environ: Mapping[str, str] | None = None, *, tier: str | None = None, stream: object | None = None, tty: bool | None = None) -> str:
    ig = _ignition()
    chosen = tier or ig.detect_emblem_tier_name(environ, stream=stream, tty=tty)
    if chosen == "kitty": return render_kitty()
    if chosen == "iterm2": return render_iterm2()
    if chosen == "sixel": return render_sixel()
    if chosen == "quadrant24": return render_quadrant24(environ=environ)
    from runtime import ce_ui
    env = os.environ if environ is None else environ
    is_tty = ig._stream_tty(stream) if tty is None else bool(tty)
    disabled = bool(not is_tty or env.get("NO_COLOR") or env.get("TERM") == "dumb" or env.get("CHAOS_ENGINE_COLOR") == "never" or env.get("CI") or env.get("CHAOS_ENGINE_JSON") == "1")
    return "\n".join(ce_ui.paint_mark_lines(ce_ui.BRAND_MARK_WIDE, level="none" if disabled else "16"))
