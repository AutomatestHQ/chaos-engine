"""5-tier HiDPI terminal graphics & flicker-free frame engine for ChaosInstaller 3.0 (#1253)."""
from __future__ import annotations

import base64
import math
import os
import re
import select
import shutil
import sys
import time
import unicodedata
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
    if isinstance(val, bool) or not isinstance(val, (int, float)): raise ValueError(f"expected finite number, got {type(val).__name__}")
    f = float(val)
    if not math.isfinite(f): raise ValueError("non-finite numeric value")
    return lo if lo is not None and f < lo else (hi if hi is not None and f > hi else f)
def _clamp_byte(c: object) -> int: return int(round(_finite_num(c, lo=0.0, hi=255.0)))
@dataclass(frozen=True)
class DisplayCaps:
    tier: int; cols: int; compact: bool; truecolor: bool; sync_output: bool; osc94_progress: bool
def _srgb_to_linear(c: int) -> float:
    x = _clamp_byte(c) / 255.0
    return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4
def _linear_to_srgb(v: float) -> int:
    x = _finite_num(v, lo=0.0, hi=1.0)
    return int(round(max(0.0, min(255.0, (12.92 * x if x <= 0.0031308 else 1.055 * (x ** (1.0 / 2.4)) - 0.055) * 255.0))))
def _enable_windows_vt() -> bool:
    if os.name != "nt": return True
    try:
        import ctypes
        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        h, mode = k32.GetStdHandle(-12), ctypes.c_uint32()
        return bool(k32.GetConsoleMode(h, ctypes.byref(mode)) and k32.SetConsoleMode(h, mode.value | 0x0004))
    except Exception: return False
def _probe_kitty_tty(timeout_ms: int = 25) -> bool:
    """Pipe-safe non-blocking <25ms Kitty Graphics probe via /dev/tty with termios restore."""
    if os.name == "nt" or not os.path.exists("/dev/tty"): return False
    ms, fd, old_attrs = _finite_num(timeout_ms, lo=1.0, hi=500.0), None, None
    try:
        import termios, tty
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        old_attrs = termios.tcgetattr(fd); tty.setraw(fd)
        os.write(fd, b"\x1b_Gi=31,s=1,v=1,a=q,t=d,f=24;AAAA\x1b\\\x1b[c")
        deadline, buf = time.monotonic() + (ms / 1000.0), bytearray()
        while time.monotonic() < deadline:
            if not select.select([fd], [], [], max(0.0, deadline - time.monotonic()))[0]: break
            try: chunk = os.read(fd, 4096)
            except BlockingIOError: continue
            if not chunk: break
            buf.extend(chunk)
            if len(buf) > 16384 or (b"c" in chunk and b"\x1b[?" in buf): break
        return b"_Gi=31;OK" in buf
    except Exception: return False
    finally:
        if fd is not None:
            try:
                if old_attrs is not None: import termios; termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)
            except Exception: pass
            try: os.close(fd)
            except OSError: pass


_TRUECOLOR_TERM_PROGRAMS = frozenset({"vscode", "warpterminal", "alacritty", "hyper", "tabby", "rio", "contour", "konsole", "ghostty", "wezterm", "iterm.app"})
def _is_truecolor_terminal(env) -> bool:
    ct = (env.get("COLORTERM") or "").lower()
    if "truecolor" in ct or "24bit" in ct or bool(env.get("WT_SESSION")) or bool(env.get("KONSOLE_VERSION")):
        return True
    vte = (env.get("VTE_VERSION") or "").strip()
    return (vte.isascii() and vte.isdigit() and int(vte) >= 5000) or (env.get("TERM_PROGRAM") or "").casefold() in _TRUECOLOR_TERM_PROGRAMS
def detect_display_caps(*, environ: dict[str, str] | None = None, probe: bool = False) -> DisplayCaps:
    env = os.environ if environ is None else environ
    cols = shutil.get_terminal_size((80, 24)).columns
    compact = cols < 64
    term = (env.get("TERM") or "").lower()
    if bool(env.get("NO_COLOR")) or term == "dumb" or env.get("CHAOS_ENGINE_COLOR") == "never" or bool(env.get("CI")) or env.get("CHAOS_ENGINE_JSON") == "1" or env.get("CHAOS_ENGINE_ASCII") == "1":
        return DisplayCaps(5, cols, compact, False, False, False)
    vt_ok = _enable_windows_vt()
    in_tmux, prog = bool(env.get("TMUX")), (env.get("TERM_PROGRAM") or "").casefold()
    truecolor = vt_ok and _is_truecolor_terminal(env)
    osc94 = vt_ok and bool(env.get("WT_SESSION") or prog in {"wezterm", "ghostty"})
    can_probe = bool(probe and _stream_tty(sys.stderr))
    if not in_tmux and (env.get("KITTY_WINDOW_ID") or "kitty" in term or prog == "ghostty" or (can_probe and _probe_kitty_tty())):
        return DisplayCaps(1, cols, compact, vt_ok, vt_ok, osc94)
    if not in_tmux and prog in {"iterm.app", "wezterm"}: return DisplayCaps(2, cols, compact, vt_ok, vt_ok, osc94)
    if "sixel" in term or prog == "mlterm": return DisplayCaps(3, cols, compact, truecolor, vt_ok, osc94)
    if truecolor: return DisplayCaps(4, cols, compact, True, vt_ok, osc94)
    return DisplayCaps(5, cols, compact, False, False, False)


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
    return f"\x1b]1337;File=inline=1;width={w_val};size={len(png_bytes)};preserveAspectRatio=1:{base64.b64encode(png_bytes).decode('ascii')}\x07"
def is_dark_terminal(environ: dict[str, str] | None = None) -> bool: return resolve_theme_mode(environ) == "dark"
def resolve_theme_mode(environ: dict[str, str] | None = None) -> str:
    """3-state theme resolver: system -> light | dark via CHAOS_ENGINE_THEME / COLORFGBG."""
    e = os.environ if environ is None else environ; t = (e.get("CHAOS_ENGINE_THEME") or "system").strip().casefold()
    if t in {"light", "dark"}: return t
    b = (e.get("COLORFGBG") or "").rsplit(";", 1)[-1].strip()
    return "light" if b.isascii() and b.isdigit() and (int(b) == 7 or 9 <= int(b) <= 15) else "dark"
def _stream_tty(stream: object | None) -> bool:
    fn = getattr(sys.stdout if stream is None else stream, "isatty", None)
    try: return bool(callable(fn) and fn())
    except (OSError, ValueError): return False
_TIER_NAMES = ("kitty", "iterm2", "sixel", "quadrant24", "halfblock")
def detect_emblem_tier_name(environ=None, *, stream: object | None = None, tty: bool | None = None) -> str:
    return "halfblock" if not (_stream_tty(stream) if tty is None else bool(tty)) else _TIER_NAMES[detect_display_caps(environ=environ, probe=False).tier - 1]
def render_quadrant_theme_grid(grid: tuple[tuple[str, str], ...], fg_map: dict[str, str], *, environ=None, dark_bg: bool | None = None) -> list[str]:
    bg = "" if (is_dark_terminal(environ) if dark_bg is None else bool(dark_bg)) else "\x1b[48;2;255;255;255m"
    rows: list[str] = []
    for gs, ms in grid:
        parts, i, n = [], 0, len(gs)
        while i < n:
            m = ms[i] if i < len(ms) else " "; fg, j = fg_map.get(m, ""), i + 1
            while j < n and (ms[j] if j < len(ms) else " ") == m: j += 1
            s = gs[i:j]; parts.append(f"{bg}{fg}{s}\x1b[0m" if fg else (f"{bg}{s}\x1b[0m" if bg else s)); i = j
        rows.append("".join(parts))
    return rows
def encode_sixel_stub(palette_rgb: tuple[tuple[int, int, int], ...] = ((255, 255, 255), (82, 99, 120), (0, 51, 92), (196, 22, 42)), *, compact_header: bool = False, raster_band: str = "") -> str:
    regs = "".join(f"#{i};2;{round(_clamp_byte(r)*100/255)};{round(_clamp_byte(g)*100/255)};{round(_clamp_byte(b)*100/255)}" for i, (r, g, b) in enumerate(palette_rgb))
    return ("\x1bPq" if compact_header else "\x1bP0;1;q") + regs + raster_band + "\x1b\\"
def has_sixel_raster(payload: str) -> bool:
    """Return True only when a Sixel DCS string starts with ESC P, ends with ST, and holds raster data."""
    if not isinstance(payload, str) or not payload.startswith("\x1bP") or not payload.endswith("\x1b\\"):
        return False
    body = payload[2:-2]
    idx = body.find("q")
    import re as _re
    if idx < 0 or not _re.fullmatch(r"[0-9;]*", body[:idx]):
        return False
    tail = _re.sub(r'#\d+(?:;\d+)*|"\d+(?:;\d+)*', "", body[idx + 1 :])
    return bool(_re.search(r"[?-~]", tail))


def render_quadrant_mark(grid: list[list[tuple[int, int, int]]], *, truecolor: bool = True) -> str:
    """Rasterize RGB pixel grid using 2x2 Unicode quadrant blocks (U+2580..U+259F) in linear-sRGB."""
    if not grid or not any(grid): return ""
    h, w = len(grid), max((len(r) for r in grid), default=0)
    if not w: return ""
    lines: list[str] = []
    for y in range(0, h, 2):
        r0 = grid[y]; r1 = grid[y + 1] if y + 1 < h else r0
        if not r0 and not r1: continue
        fb, row = (r0[0] if r0 else r1[0]), []
        for x in range(0, w, 2):
            p00 = r0[x] if x < len(r0) else (r0[-1] if r0 else fb)
            p01 = r0[x + 1] if x + 1 < len(r0) else p00
            p10 = r1[x] if x < len(r1) else p00
            pts = (p00, p01, p10, r1[x + 1] if x + 1 < len(r1) else p10)
            lums = [0.2126 * _srgb_to_linear(r) + 0.7152 * _srgb_to_linear(g) + 0.0722 * _srgb_to_linear(b) for r, g, b in pts]
            mid = (min(lums) + max(lums)) / 2.0
            g = _QUADRANT_GLYPHS[sum((1 << (3 - i)) for i, l in enumerate(lums) if l > mid)]
            if not truecolor: row.append(g); continue
            fp = [pts[i] for i, l in enumerate(lums) if l > mid] or [pts[0]]
            bp = [pts[i] for i, l in enumerate(lums) if l <= mid] or [pts[0]]
            fg = tuple(_linear_to_srgb(sum(_srgb_to_linear(p[c]) for p in fp) / len(fp)) for c in range(3))
            bg = tuple(_linear_to_srgb(sum(_srgb_to_linear(p[c]) for p in bp) / len(bp)) for c in range(3))
            row.append(f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]};48;2;{bg[0]};{bg[1]};{bg[2]}m{g}")
        lines.append("".join(row) + ("\x1b[0m" if truecolor else ""))
    return "\n".join(lines)
def osc94_progress(percent: int | None = None, *, state: int = 1) -> str:
    """Emit OSC 9;4 native terminal progress bar (state=0 clears)."""
    st = int(_finite_num(state, lo=0.0, hi=4.0))
    return "\x1b]9;4;0\x07" if percent is None or st == 0 else f"\x1b]9;4;{st};{int(_finite_num(percent, lo=0.0, hi=100.0))}\x07"
def render_sync_frame(text: str, *, caps: DisplayCaps | None = None, stream=None) -> None:
    out = sys.stdout if stream is None else stream
    out.write(f"{SYNC_BEGIN}{text}{SYNC_END}" if caps and caps.sync_output else text); out.flush()


COCKPIT_STAGES: tuple[tuple[str, str], ...] = (
    ("preflight", "Preflight"),
    ("source", "Source"),
    ("install", "Install"),
    ("verify", "Verify"),
)
_STAGE_KEYWORDS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (3, ("verify", "doctor", "clean", "finalize", "roll back")),
    (1, ("resolve", "download", "fetch", "source")),
    (0, ("check", "preflight", "backup", "plan")),
    (2, ("install", "write", "activate", "overlay", "hook", "shim", "addon", "depend", "python")),
)


def map_operation_to_cockpit_stage(operation: str) -> int:
    """Map an installer operation name to one of the 4 Caliber v2.0 cockpit stages (0..3)."""
    low = (operation or "").strip().casefold()
    for idx, keys in _STAGE_KEYWORDS:
        if any(k in low for k in keys):
            return idx
    return 2


def _ver_key(ver: str) -> tuple[int, ...] | None:
    v = ver.strip()
    if v[:1] in {"v", "V"}:
        v = v[1:]
    parts = v.split(".")
    return tuple(int(p) for p in parts) if parts and all(p.isascii() and p.isdigit() for p in parts) else None


def format_version_transition(old_version: str = "", new_version: str = "") -> str:
    """Format explicit Upgrade / Downgrade / Already up to date / Install version transition text."""
    old_v, new_v = (old_version or "").strip(), (new_version or "").strip()
    if old_v and new_v:
        ok_o, ok_n = _ver_key(old_v), _ver_key(new_v)
        if old_v == new_v or (ok_o is not None and ok_o == ok_n):
            return f"Already up to date ({new_v})"
        verb = "Downgrade" if (ok_o is not None and ok_n is not None and ok_n < ok_o) else "Upgrade"
        return f"{verb} {old_v} -> {new_v}"
    if new_v:
        return f"Install {new_v}"
    return f"Installed {old_v}" if old_v else ""


_ANSI_CTRL_RE = re.compile(
    r"\x1b[P_^X][\s\S]*?(?:\x1b\\|\x07|$)"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\|$)"
    r"|\x1b\[[0-9;?]*[ -/]*[@-~]"
    r"|\x9b[0-9;?]*[ -/]*[@-~]"
    r"|\x9d[^\x07\x9c]*(?:\x07|\x9c|$)"
    r"|[\x90\x98\x9e\x9f][^\x9c]*(?:\x9c|$)"
    r"|\x1b[()][A-Za-z0-9]"
    r"|\x1b[@-~]"
    r"|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]"
)


def _cell_width(s: str) -> int:
    t=pw=0
    for c in s:
        if c=="\ufe0f" and pw==1:t+=1;pw=2;continue
        w=0 if unicodedata.combining(c) or unicodedata.category(c) in {"Mn","Me","Cf"} else 2 if unicodedata.east_asian_width(c) in {"W","F"} else 1
        t+=w
        if w:pw=w
    return t
def clamp_notice_lines(text: str, *, cols: int = 80) -> list[str]:
    """Word-boundary wrap notice text to min(cols - 1, 76) preserving URLs on their own line."""
    width = max(19, min(int(_finite_num(cols, lo=20.0, hi=500.0)) - 1, 76))
    lines: list[str] = []
    for raw in _ANSI_CTRL_RE.sub("", text or "").splitlines():
        words = raw.split()
        if not words:
            lines.append("")
            continue
        cur = ""
        for word in words:
            if word.startswith(("https://", "http://")):
                if cur:
                    lines.append(cur)
                    cur = ""
                lines.append(word)
                continue
            cand = f"{cur} {word}" if cur else word
            if _cell_width(cand) <= width or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
    return lines


def render_cockpit_summary(
    stages_done: int,
    *,
    current_stage: int = 0,
    transition: str = "",
    cols: int = 80,
    unicode: bool = True,
) -> list[str]:
    """Render compact 4-stage Caliber v2.0 cockpit summary clamped for mobile portrait."""
    total = len(COCKPIT_STAGES)
    done = max(0, min(total, int(_finite_num(stages_done, lo=0.0, hi=float(total)))))
    cur = max(0, min(total - 1, int(_finite_num(current_stage, lo=0.0, hi=float(total - 1)))))
    sep = " · " if unicode else " | "
    bar = ("█" * done + "░" * (total - done)) if unicode else ("#" * done + "-" * (total - done))
    stage_label = f"Stage {min(cur + 1, total)}/{total}{sep}{COCKPIT_STAGES[cur][1]} [{bar}]"
    header = f"Chaos Engine{sep}{transition}" if transition else "Chaos Engine"
    out = clamp_notice_lines(header, cols=cols) + clamp_notice_lines(stage_label, cols=cols)
    return out
