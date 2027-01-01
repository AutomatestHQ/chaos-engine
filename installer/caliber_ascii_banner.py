# SPDX-License-Identifier: MIT
"""Clean-room Caliber v2.1 5-tier adaptive ASCII banner renderer (+0 B L1)."""
from __future__ import annotations
import math, os, sys
from dataclasses import dataclass
from typing import Literal, Mapping

BannerMode = Literal["block", "chrome", "shade"]
ThemeMode = Literal["dark", "light"]

# 9 Space-Separated Title Case brands (Caliber v2.1; zero LEGACY_HEX, 0% #005596 on Chaos*)
BRAND_PALETTES: dict[str, dict[str, str]] = {
 "Chaos Engine": {"primary": "#C4162A", "accent": "#526378", "dark_fg": "#F5F7FA", "light_fg": "#18181B"},
 "SHAFT Engine": {"primary": "#00335C", "accent": "#005596", "dark_fg": "#FFFFFF", "light_fg": "#00335C"},
 "Chaos Control": {"primary": "#526378", "accent": "#C4162A", "dark_fg": "#F5F7FA", "light_fg": "#18181B"},
 "Chaos Terminal": {"primary": "#00E676", "accent": "#38BDF8", "dark_fg": "#F5F7FA", "light_fg": "#18181B"},
 "Chaos Cut": {"primary": "#FF4081", "accent": "#FFD740", "dark_fg": "#F5F7FA", "light_fg": "#18181B"},
 "Chaos Hub": {"primary": "#7C4DFF", "accent": "#38BDF8", "dark_fg": "#F5F7FA", "light_fg": "#18181B"},
 "Chaos VR": {"primary": "#3C8527", "accent": "#4ADE32", "dark_fg": "#F5F7FA", "light_fg": "#18181B"},
 "Automatest": {"primary": "#005596", "accent": "#00A3E0", "dark_fg": "#F5F7FA", "light_fg": "#18181B"},
 "One More Game": {"primary": "#FFD600", "accent": "#FF1744", "dark_fg": "#F5F7FA", "light_fg": "#18181B"},
}
CHAOS_BRANDS = ("Chaos Engine", "Chaos Control", "Chaos Terminal", "Chaos Cut", "Chaos Hub", "Chaos VR")
FORBIDDEN_CHAOS_HEX = "#005596"
FORBIDDEN_SHAFT_HEXES = ("#C4162A", "#526378")
DEC_SYNC_START, DEC_SYNC_END, ANSI_RESET = "\x1b[?2026h", "\x1b[?2026l", "\x1b[0m"
SEMANTIC_SGR_ROLES: dict[str, dict[ThemeMode, str]] = {
 "brand_primary": {"dark": "\x1b[91m", "light": "\x1b[31m"},
 "brand_accent": {"dark": "\x1b[93m", "light": "\x1b[33m"},
 "emblem": {"dark": "\x1b[96m", "light": "\x1b[36m"},
 "text": {"dark": "\x1b[97m", "light": "\x1b[30m"},
 "muted": {"dark": "\x1b[90m", "light": "\x1b[30m"},
}
CALIBER_GLYPHS_5X3: dict[str, tuple[str, ...]] = {
 "A": (".#.", "#.#", "###", "#.#", "#.#"), "C": (".##", "#..", "#..", "#..", ".##"),
 "E": ("###", "#..", "##.", "#..", "###"), "F": ("###", "#..", "##.", "#..", "#.."),
 "G": (".##", "#..", "#.#", "#.#", ".##"), "H": ("#.#", "#.#", "###", "#.#", "#.#"),
 "I": ("###", ".#.", ".#.", ".#.", "###"), "L": ("#..", "#..", "#..", "#..", "###"),
 "M": ("#.#", "###", "#.#", "#.#", "#.#"), "N": ("#.#", "##.", "#.#", ".##", "#.#"),
 "O": (".#.", "#.#", "#.#", "#.#", ".#."), "R": ("##.", "#.#", "##.", "#.#", "#.#"),
 "S": (".##", "#..", ".#.", "..#", "##."), "T": ("###", ".#.", ".#.", ".#.", ".#."),
 "U": ("#.#", "#.#", "#.#", "#.#", "###"), "V": ("#.#", "#.#", "#.#", ".#.", ".#."),
 " ": ("...", "...", "...", "...", "..."),
}
SHAFT_18X20_MOAT_MATRIX: tuple[str, ...] = (
 "..................", "..vvvvvv..ssssss..", "..v....v..s....s..", "..v....v..s.......",
 "..v....v..s.......", "..v....v..ssssss..", "..v....v.......s..", "..v....v.......s..",
 "..vvvvvv..ssssss..", "..................", "..vvvvvv..ssssss..", "..v....v..s....s..",
 "..v....v..s.......", "..v....v..s.......", "..v....v..ssssss..", "..v....v.......s..",
 "..v....v.......s..", "..vvvvvv..ssssss..", "..................", "..................",
)
_MODES = ("block", "chrome", "shade")
_THEMES = ("dark", "light")

@dataclass(frozen=True)
class BannerConfig:
 brand: str = "Chaos Engine"
 columns: int = 100
 mode: BannerMode = "block"
 theme: ThemeMode = "dark"
 stdout_is_tty: bool = True
 stdin_is_tty: bool = True
 has_dev_tty: bool = False
 colorterm: str = ""
 no_color: bool = False
 ci: bool = False
 term: str = "xterm-256color"
 screen_reader: bool = False
 animate: bool = False
 animation_duration_s: float = 0.9

def _validate_cfg(cfg: BannerConfig) -> None:
 if not isinstance(cfg, BannerConfig): raise ValueError("expected BannerConfig")
 if not isinstance(cfg.brand, str) or cfg.brand not in BRAND_PALETTES: raise ValueError(f"Unknown brand: {cfg.brand!r}")
 if type(cfg.columns) is not int or cfg.columns < 1: raise ValueError(f"Invalid columns: {cfg.columns!r}")
 if cfg.mode not in _MODES or cfg.theme not in _THEMES: raise ValueError(f"Invalid mode/theme: {cfg.mode!r}/{cfg.theme!r}")
 if not isinstance(cfg.term, str) or not isinstance(cfg.colorterm, str): raise ValueError("term/colorterm must be str")
 dur = cfg.animation_duration_s
 if isinstance(dur, bool) or not isinstance(dur, (int, float)) or not math.isfinite(dur) or dur < 0:
  raise ValueError(f"Invalid animation_duration_s: {dur!r}")

def _hex_matches(val: str, targets: tuple[str, ...]) -> bool:
 u = val.strip().upper().lstrip("#")
 if len(u) == 8: cands = (f"#{u[:6]}", f"#{u[2:]}")
 elif len(u) == 6: cands = (f"#{u}",)
 else: return False
 return any(c in targets for c in cands)

def assert_chaos_palette_clean() -> None:
 """Ensure 0% #005596 on any Chaos* mark and 0% Garnet/Titanium on SHAFT."""
 for brand in CHAOS_BRANDS:
  for key, val in BRAND_PALETTES[brand].items():
   if _hex_matches(val, (FORBIDDEN_CHAOS_HEX,)):
    raise ValueError(f"Forbidden {FORBIDDEN_CHAOS_HEX} on {brand}.{key}")
 for key, val in BRAND_PALETTES["SHAFT Engine"].items():
  if _hex_matches(val, FORBIDDEN_SHAFT_HEXES):
   raise ValueError(f"Forbidden {val} on SHAFT Engine.{key}")

def verify_shaft_moat(matrix: tuple[str, ...] = SHAFT_18X20_MOAT_MATRIX) -> tuple[bool, int]:
 """Verify SHAFT 18x20 matrix has both 'v'/'s' and 0 orthogonal 'v'-'s' touches."""
 if not isinstance(matrix, (tuple, list)) or len(matrix) != 20 or not all(isinstance(r, str) and len(r) == 18 and set(r) <= {".", "v", "s"} for r in matrix):
  raise ValueError("Expected 18x20 (cols x rows) SHAFT matrix using ./v/s")
 joined = "".join(matrix)
 if "v" not in joined or "s" not in joined:
  raise ValueError("SHAFT matrix must contain both 'v' and 's'")
 touches = 0
 for r in range(20):
  for c in range(18):
   ch = matrix[r][c]
   if ch not in ("v", "s"): continue
   other = "s" if ch == "v" else "v"
   for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
    nr, nc = r + dr, c + dc
    if 0 <= nr < 20 and 0 <= nc < 18 and matrix[nr][nc] == other: touches += 1
 return (touches == 0, touches)

def _render_wordmark_rows(word: str, mode: BannerMode) -> list[str]:
 fg, edge, bar, bg = {"block": ("█", "╗", "═", " "), "chrome": ("╦", "╠", "╣", "╩"), "shade": ("▓", "▒", "░", " ")}[mode]
 chars = [ch.upper() if ch.upper() in CALIBER_GLYPHS_5X3 else " " for ch in word]
 lines: list[str] = []
 for r in range(5):
  tok = fg if mode == "block" else ((fg if r == 0 else bg if r == 4 else bar if r == 2 else edge) if mode == "chrome" else (fg if r < 2 else edge if r < 4 else bar))
  lines.append(" ".join(CALIBER_GLYPHS_5X3[ch][r].replace("#", tok).replace(".", bg if mode == "block" else " ") for ch in chars))
 return lines

def _sobel_emblem_2x2() -> list[str]:
 g = ((0,0,1,2,2,1,0,0),(0,2,3,3,3,3,2,0),(1,3,2,0,0,2,3,1),(2,3,0,0,0,0,3,2),(2,3,0,0,0,0,3,2),(1,3,2,0,0,2,3,1),(0,2,3,3,3,3,2,0),(0,0,1,2,2,1,0,0))
 out: list[str] = []
 for y in range(1, 7):
  row = []
  for x in range(1, 7):
   gx = -g[y-1][x-1]+g[y-1][x+1]-2*g[y][x-1]+2*g[y][x+1]-g[y+1][x-1]+g[y+1][x+1]
   gy = -g[y-1][x-1]-2*g[y-1][x]-g[y-1][x+1]+g[y+1][x-1]+2*g[y+1][x]+g[y+1][x+1]
   row.append(" " if abs(gx)+abs(gy) < 2 else "│" if abs(gx) > 2*abs(gy) else "─" if abs(gy) > 2*abs(gx) else "╲" if gx*gy > 0 else "╱")
  out.append("".join(row))
 return out

def _is_dumb(term: str) -> bool:
 t = term.strip().lower()
 return not t or t == "dumb"

def detect_color_enabled(cfg: BannerConfig) -> bool:
 """Enable color only when a real stdout or /dev/tty exists and no opt-out flags are set."""
 _validate_cfg(cfg)
 if cfg.screen_reader or cfg.no_color or cfg.ci or _is_dumb(cfg.term): return False
 return bool(cfg.stdout_is_tty or cfg.has_dev_tty)

def select_tier(cfg: BannerConfig) -> int:
 """Select one of the 5 adaptive rendering tiers (stdout/TTY decoupled from stdin)."""
 _validate_cfg(cfg)
 if cfg.screen_reader or cfg.no_color or cfg.ci or _is_dumb(cfg.term): return 5
 if not cfg.stdout_is_tty: return 4 if cfg.has_dev_tty else 5
 return 1 if cfg.columns >= 88 else 2 if cfg.columns >= 54 else 3

def _hex_to_truecolor_fg(hex_code: str) -> str:
 raw = hex_code.strip().lstrip("#")
 return f"\x1b[38;2;{int(raw[0:2], 16)};{int(raw[2:4], 16)};{int(raw[4:6], 16)}m"

def _resolve_banner_sgrs(cfg: BannerConfig, *, use_color: bool) -> tuple[str, str, str, str]:
 if not use_color:
  return ("", "", "", "")
 ct = cfg.colorterm.strip().casefold()
 if ct in {"truecolor", "24bit"}:
  pal = BRAND_PALETTES[cfg.brand]
  fg_key = "dark_fg" if cfg.theme == "dark" else "light_fg"
  return (
   _hex_to_truecolor_fg(pal["primary"]),
   _hex_to_truecolor_fg(pal["accent"]),
   _hex_to_truecolor_fg(pal[fg_key]),
   ANSI_RESET,
  )
 return (
  SEMANTIC_SGR_ROLES["brand_primary"][cfg.theme],
  SEMANTIC_SGR_ROLES["emblem"][cfg.theme],
  SEMANTIC_SGR_ROLES["text"][cfg.theme],
  ANSI_RESET,
 )

def render_banner(cfg: BannerConfig) -> str:
 """Render the 5-tier adaptive Caliber v2.1 banner string with full Space-Separated Title Case lockup."""
 _validate_cfg(cfg)
 assert_chaos_palette_clean()
 if cfg.brand == "SHAFT Engine":
  ok, touches = verify_shaft_moat()
  if not ok: raise ValueError(f"SHAFT moat check failed: {touches} touches")
 tier = select_tier(cfg)
 use_color = detect_color_enabled(cfg)
 use_dec = cfg.animate and tier in (1, 2) and cfg.animation_duration_s < 1.2
 p_sgr, e_sgr, t_sgr, rst = _resolve_banner_sgrs(cfg, use_color=use_color)
 if tier == 5: return f"[{cfg.brand}] Caliber v2.1 | tier=5 | semantic-header"
 max_w = max(1, cfg.columns - 1)
 if tier == 1:
  full_wm = _render_wordmark_rows(cfg.brand, cfg.mode)
  emb_rows = _sobel_emblem_2x2()
  needed = max((len(r) for r in full_wm), default=0) + 8
  wm_rows = full_wm if needed <= max_w else _render_wordmark_rows(cfg.brand.split()[0], cfg.mode)
  lines: list[str] = []
  for i in range(max(len(emb_rows), len(wm_rows))):
   emb = (emb_rows[i] if i < len(emb_rows) else "      ")[:max_w]
   avail = max(0, max_w - len(emb) - 2)
   wm = (wm_rows[i] if i < len(wm_rows) else "")[:avail]
   lines.append(f"{e_sgr}{emb}{rst}  {t_sgr}{wm}{rst}" if (wm and i in (0, 4)) else (f"{e_sgr}{emb}{rst}  {p_sgr}{wm}{rst}" if wm else f"{e_sgr}{emb}{rst}"))
  lines.append(f"{t_sgr}{f'{cfg.brand} | Caliber v2.1 | tier=1 | mode={cfg.mode}'[:max_w]}{rst}")
  body = "\n".join(lines)
 elif tier == 2 and max_w >= 53:
  badge = "⬡" if max_w >= 53 else "*"
  hdr = f"{badge} {cfg.brand} | Caliber v2.1 | tier=2"[:max_w]
  rule = ("═" * min(len(hdr), max_w))
  body = f"{p_sgr}{hdr}{rst}\n{e_sgr}{rule}{rst}"
 else:
  hdr = f"{cfg.brand} | Caliber v2.1 | tier={tier}"[:max_w]
  body = f"{p_sgr}{hdr}{rst}\n{e_sgr}{'─' * min(len(hdr), max_w)}{rst}"
 return f"{DEC_SYNC_START}{body}{DEC_SYNC_END}" if use_dec else body

def _safe_isatty(stream: object) -> bool:
 try: return bool(stream.isatty()) if stream is not None else False
 except (AttributeError, ValueError, OSError): return False

def _probe_dev_tty() -> bool:
 try:
  fd = os.open("/dev/tty", os.O_RDONLY | getattr(os, "O_NOCTTY", 0))
  os.close(fd)
  return True
 except OSError: return False

def config_from_env(brand: str = "Chaos Engine", columns: int | None = None, mode: BannerMode = "block", theme: ThemeMode = "dark", screen_reader: bool = False, animate: bool = False, env: Mapping[str, str] | None = None) -> BannerConfig:
 """Build BannerConfig from env without relying on stdin TTY."""
 e = os.environ if env is None else env
 if columns is None:
  try: cols = max(1, int(str(e.get("COLUMNS", "")).strip()))
  except ValueError: cols = 80
 else: cols = columns
 raw_term = str(e.get("TERM", "xterm-256color")).strip()
 return BannerConfig(
  brand=brand, columns=cols, mode=mode, theme=theme,
  stdout_is_tty=_safe_isatty(sys.stdout), stdin_is_tty=_safe_isatty(sys.stdin), has_dev_tty=_probe_dev_tty(),
  colorterm=str(e.get("COLORTERM", "")), no_color=bool(e.get("NO_COLOR", "")),
  ci=str(e.get("CI", "")).strip().lower() in ("1", "true", "yes"), term=raw_term,
  screen_reader=screen_reader, animate=animate,
 )
