"""5-tier HiDPI terminal graphics & flicker-free frame engine for ChaosInstaller 3.0 (#1253)."""
from __future__ import annotations

import base64
import math
import os
import select
import shutil
import sys
import time
from dataclasses import dataclass

CALIBER_GEOMETRY = "caliber-v1"
CALIBER_PALETTE = {"bg": "#FFFFFF", "titanium": "#526378", "navy": "#00335C", "garnet": "#C4162A", "obsidian": "#0F172A"}
CALM_CANVAS_HEX = "#FFFFFF"
TITANIUM_HEX = "#526378"
DEEP_NAVY_HEX = "#00335C"
CYBER_GARNET_HEX = "#C4162A"

SYNC_BEGIN = "\x1b[?2026h"
SYNC_END = "\x1b[?2026l"

_QUADRANT_GLYPHS = (
    " ", "\u2597", "\u2596", "\u2584",
    "\u259d", "\u2590", "\u259e", "\u259f",
    "\u2598", "\u259a", "\u258c", "\u2599",
    "\u2580", "\u259c", "\u259b", "\u2588",
)


def _finite_num(val: object, *, lo: float | None = None, hi: float | None = None) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"expected finite number, got {type(val).__name__}")
    f = float(val)
    if not math.isfinite(f):
        raise ValueError("non-finite numeric value")
    if lo is not None and f < lo:
        return lo
    if hi is not None and f > hi:
        return hi
    return f


def _clamp_byte(c: object) -> int:
    return int(round(_finite_num(c, lo=0.0, hi=255.0)))


@dataclass(frozen=True)
class DisplayCaps:
    tier: int  # 1=Kitty, 2=iTerm2, 3=Sixel, 4=2x2 TrueColor quadrant, 5=plain
    cols: int
    compact: bool
    truecolor: bool
    sync_output: bool
    osc94_progress: bool


def _srgb_to_linear(c: int) -> float:
    x = _clamp_byte(c) / 255.0
    return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4


def _linear_to_srgb(v: float) -> int:
    x = _finite_num(v, lo=0.0, hi=1.0)
    s = 12.92 * x if x <= 0.0031308 else 1.055 * (x ** (1.0 / 2.4)) - 0.055
    return int(round(max(0.0, min(255.0, s * 255.0))))


def _enable_windows_vt() -> bool:
    if os.name != "nt":
        return True
    try:
        import ctypes
        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        h = k32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if not k32.GetConsoleMode(h, ctypes.byref(mode)):
            return False
        return bool(k32.SetConsoleMode(h, mode.value | 0x0004))
    except Exception:
        return False


def _probe_kitty_tty(timeout_ms: int = 25) -> bool:
    """Pipe-safe non-blocking <25ms Kitty Graphics probe via /dev/tty with termios restore."""
    if os.name == "nt" or not os.path.exists("/dev/tty"):
        return False
    ms = _finite_num(timeout_ms, lo=1.0, hi=500.0)
    fd = None
    old_attrs = None
    try:
        import termios
        import tty
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        old_attrs = termios.tcgetattr(fd)
        tty.setraw(fd)
        os.write(fd, b"\x1b_Gi=31,s=1,v=1,a=q,t=d,f=24;AAAA\x1b\\\x1b[c")
        deadline = time.monotonic() + (ms / 1000.0)
        buf = bytearray()
        while time.monotonic() < deadline:
            rem = max(0.0, deadline - time.monotonic())
            ready, _, _ = select.select([fd], [], [], rem)
            if not ready:
                break
            try:
                chunk = os.read(fd, 4096)
            except BlockingIOError:
                continue
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > 16384 or (b"c" in chunk and b"\x1b[?" in buf):
                break
        return b"_Gi=31;OK" in buf
    except Exception:
        return False
    finally:
        if fd is not None:
            try:
                if old_attrs is not None:
                    import termios
                    termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)
            except Exception:
                pass
            try:
                os.close(fd)
            except OSError:
                pass


def detect_display_caps(*, environ: dict[str, str] | None = None, probe: bool = True) -> DisplayCaps:
    env = os.environ if environ is None else environ
    cols = shutil.get_terminal_size((80, 24)).columns
    compact = cols < 64
    term = (env.get("TERM") or "").lower()
    if bool(env.get("NO_COLOR")) or term == "dumb" or env.get("CHAOS_ENGINE_COLOR") == "never" or bool(env.get("CI")) or env.get("CHAOS_ENGINE_JSON") == "1":
        return DisplayCaps(tier=5, cols=cols, compact=compact, truecolor=False, sync_output=False, osc94_progress=False)
    vt_ok = _enable_windows_vt()
    in_tmux = bool(env.get("TMUX"))
    colorterm = (env.get("COLORTERM") or "").lower()
    prog = (env.get("TERM_PROGRAM") or "").casefold()
    truecolor = vt_ok and ("truecolor" in colorterm or "24bit" in colorterm or env.get("WT_SESSION") is not None)
    osc94 = bool(env.get("WT_SESSION") or prog in {"wezterm", "ghostty"})
    if not in_tmux and (env.get("KITTY_WINDOW_ID") or "kitty" in term or prog == "ghostty" or (probe and _probe_kitty_tty())):
        return DisplayCaps(tier=1, cols=cols, compact=compact, truecolor=True, sync_output=True, osc94_progress=osc94)
    if not in_tmux and prog in {"iterm.app", "wezterm"}:
        return DisplayCaps(tier=2, cols=cols, compact=compact, truecolor=True, sync_output=True, osc94_progress=osc94)
    if "sixel" in term or prog == "mlterm":
        return DisplayCaps(tier=3, cols=cols, compact=compact, truecolor=truecolor, sync_output=True, osc94_progress=osc94)
    if truecolor:
        return DisplayCaps(tier=4, cols=cols, compact=compact, truecolor=True, sync_output=vt_ok, osc94_progress=osc94)
    return DisplayCaps(tier=5, cols=cols, compact=compact, truecolor=False, sync_output=False, osc94_progress=False)


def encode_kitty_png(png_bytes: bytes, *, cols: int = 10) -> str:
    """Emit chunked (<=4096 B) Kitty Graphics APC payload with C=1 cursor preservation."""
    c_val = int(_finite_num(cols, lo=1.0, hi=500.0))
    b64 = base64.b64encode(png_bytes).decode("ascii")
    chunks = [b64[i:i + 4096] for i in range(0, len(b64), 4096)] or [""]
    out: list[str] = []
    for idx, ch in enumerate(chunks):
        more = 1 if idx < len(chunks) - 1 else 0
        if idx == 0:
            out.append(f"\x1b_Ga=T,f=100,t=d,q=2,C=1,c={c_val},m={more};{ch}\x1b\\")
        else:
            out.append(f"\x1b_Gm={more};{ch}\x1b\\")
    return "".join(out)


def encode_iterm2_image(png_bytes: bytes, *, width: int = 10) -> str:
    w_val = int(_finite_num(width, lo=1.0, hi=500.0))
    b64 = base64.b64encode(png_bytes).decode("ascii")
    return f"\x1b]1337;File=inline=1;width={w_val};preserveAspectRatio=1:{b64}\x07"


def is_dark_terminal(environ: dict[str, str] | None = None) -> bool:
    return resolve_theme_mode(environ) == "dark"
def resolve_theme_mode(environ: dict[str, str] | None = None) -> str:
    """3-state theme resolver: system -> light | dark via CHAOS_ENGINE_THEME / COLORFGBG."""
    e = os.environ if environ is None else environ
    t = (e.get("CHAOS_ENGINE_THEME") or "system").strip().casefold()
    if t in {"light", "dark"}:
        return t
    tail = (e.get("COLORFGBG") or "").rsplit(";", 1)[-1].strip()
    return "light" if tail.isdigit() and (int(tail) == 7 or 9 <= int(tail) <= 15) else "dark"
def _stream_tty(stream: object | None) -> bool:
    fn = getattr(sys.stdout if stream is None else stream, "isatty", None)
    try: return bool(callable(fn) and fn())
    except (OSError, ValueError): return False
_TIER_NAMES = ("kitty", "iterm2", "sixel", "quadrant24", "halfblock")
def detect_emblem_tier_name(environ=None, *, stream: object | None = None, tty: bool | None = None) -> str:
    if not (_stream_tty(stream) if tty is None else bool(tty)):
        return "halfblock"
    return _TIER_NAMES[detect_display_caps(environ=environ, probe=False).tier - 1]
def render_quadrant_theme_grid(grid: tuple[tuple[str, str], ...], fg_map: dict[str, str], *, environ=None, dark_bg: bool | None = None) -> list[str]:
    bg = "" if (is_dark_terminal(environ) if dark_bg is None else bool(dark_bg)) else "\x1b[48;2;255;255;255m"
    rows: list[str] = []
    for glyphs, masks in grid:
        parts, i, n = [], 0, len(glyphs)
        while i < n:
            m = masks[i] if i < len(masks) else " "
            fg, j = fg_map.get(m, ""), i + 1
            while j < n and (masks[j] if j < len(masks) else " ") == m: j += 1
            s = glyphs[i:j]
            parts.append(f"{bg}{fg}{s}\x1b[0m" if fg else (f"{bg}{s}\x1b[0m" if bg else s))
            i = j
        rows.append("".join(parts))
    return rows
def encode_sixel_stub(palette_rgb: tuple[tuple[int, int, int], ...] = ((255, 255, 255), (82, 99, 120), (0, 51, 92), (196, 22, 42)), *, compact_header: bool = False) -> str:
    regs = "".join(f"#{i};2;{_clamp_byte(r)*100//255};{_clamp_byte(g)*100//255};{_clamp_byte(b)*100//255}" for i, (r, g, b) in enumerate(palette_rgb))
    return f"\x1bPq{regs}\x1b\\" if compact_header else f"\x1bP0;1;q{regs}\x1b\\"


def render_quadrant_mark(grid: list[list[tuple[int, int, int]]], *, truecolor: bool = True) -> str:
    """Rasterize RGB pixel grid using 2x2 Unicode quadrant blocks (U+2580..U+259F) in linear-sRGB."""
    if not grid or not any(grid):
        return ""
    h = len(grid)
    w = max((len(row) for row in grid), default=0)
    if w == 0:
        return ""
    lines: list[str] = []
    for y in range(0, h, 2):
        r0 = grid[y]
        r1 = grid[y + 1] if y + 1 < h else r0
        if not r0 and not r1:
            continue
        fallback = r0[0] if r0 else r1[0]
        row_out: list[str] = []
        for x in range(0, w, 2):
            p00 = r0[x] if x < len(r0) else (r0[-1] if r0 else fallback)
            p01 = r0[x + 1] if x + 1 < len(r0) else p00
            p10 = r1[x] if x < len(r1) else p00
            p11 = r1[x + 1] if x + 1 < len(r1) else p10
            pts = [p00, p01, p10, p11]
            lums = [0.2126 * _srgb_to_linear(r) + 0.7152 * _srgb_to_linear(g) + 0.0722 * _srgb_to_linear(b) for r, g, b in pts]
            mid = (min(lums) + max(lums)) / 2.0
            mask = sum((1 << (3 - i)) for i, lum in enumerate(lums) if lum > mid)
            glyph = _QUADRANT_GLYPHS[mask]
            if not truecolor:
                row_out.append(glyph)
                continue
            fg_pts = [pts[i] for i, lum in enumerate(lums) if lum > mid] or [pts[0]]
            bg_pts = [pts[i] for i, lum in enumerate(lums) if lum <= mid] or [pts[0]]
            fg = tuple(_linear_to_srgb(sum(_srgb_to_linear(p[c]) for p in fg_pts) / len(fg_pts)) for c in range(3))
            bg = tuple(_linear_to_srgb(sum(_srgb_to_linear(p[c]) for p in bg_pts) / len(bg_pts)) for c in range(3))
            row_out.append(f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]};48;2;{bg[0]};{bg[1]};{bg[2]}m{glyph}")
        lines.append("".join(row_out) + ("\x1b[0m" if truecolor else ""))
    return "\n".join(lines)


def osc94_progress(percent: int | None = None, *, state: int = 1) -> str:
    """Emit OSC 9;4 native terminal progress bar (state=0 clears)."""
    st = int(_finite_num(state, lo=0.0, hi=4.0))
    if percent is None or st == 0:
        return "\x1b]9;4;0\x07"
    pct = int(_finite_num(percent, lo=0.0, hi=100.0))
    return f"\x1b]9;4;{st};{pct}\x07"


def render_sync_frame(text: str, *, caps: DisplayCaps | None = None, stream=None) -> None:
    out = sys.stdout if stream is None else stream
    use_sync = bool(caps.sync_output) if caps is not None else False
    out.write(f"{SYNC_BEGIN}{text}{SYNC_END}" if use_sync else text)
    out.flush()
