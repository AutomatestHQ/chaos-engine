# SPDX-License-Identifier: MIT
"""Caliber v2.1 starter scaffolder for android/ios/web/desktop (+0 B L1)."""
from __future__ import annotations
import argparse, errno, importlib.util, json, os, stat, sys, unicodedata
from pathlib import Path
from typing import Any

def _load_gov() -> Any:
 try:
  import caliber_v2_motion_and_component_governor as mod
  return mod
 except ImportError:
  p = Path(__file__).resolve().parent / "caliber_v2_motion_and_component_governor.py"
  nm = "caliber_v2_motion_and_component_governor"
  sp = importlib.util.spec_from_file_location(nm, p)
  assert sp and sp.loader
  m = importlib.util.module_from_spec(sp)
  prev = sys.modules.get(nm)
  sys.modules[nm] = m
  try:
   sp.loader.exec_module(m)
  except BaseException:
   if prev is None: sys.modules.pop(nm, None)
   else: sys.modules[nm] = prev
   raise
  return m

_G = _load_gov()
TARGETS = ("android", "ios", "web", "desktop")
LAUNCH_PATTERNS = {"web": "Promise.all", "desktop": "Promise.all", "android": "kotlinx.coroutines.async", "ios": "withTaskGroup"}

def _theme_css(t: str) -> str:
 hit = {"android": "48px", "ios": "44px", "web": "40px", "desktop": "36px"}[t]
 return "\n".join((
  f':root,[data-geometry="{_G.CALIBER_GEOMETRY}"]{{--bg:{_G.LIGHT_SURFACES["canvas"]};--surface:{_G.LIGHT_SURFACES["raised"]};--ink:{_G.LIGHT_SURFACES["ink"]};--border:#64748B;--hit:{hit};}}',
  f'@media(prefers-color-scheme:dark){{:root{{--bg:{_G.DARK_SURFACES["canvas"]};--surface:{_G.DARK_SURFACES["raised"]};--ink:{_G.DARK_SURFACES["ink"]};}}}}',
  'body{background:var(--bg);color:var(--ink);font-weight:400;min-height:100svh;text-align:start;}h1{line-height:1.15;}.metric{font-variant-numeric:tabular-nums slashed-zero;text-align:end;}.caliber-destructive{margin-inline-end:auto;}',
  '.caliber-btn{min-block-size:var(--hit);min-inline-size:var(--hit);transition:transform 180ms ease,opacity 180ms ease;}.caliber-btn:focus-visible{outline:2px solid var(--border);outline-offset:2px;}',
  '@media(hover:hover){.caliber-btn:hover{opacity:.92;}}.caliber-sticky{position:fixed;inset-inline:0;bottom:0;padding-block-end:env(safe-area-inset-bottom);}@media(prefers-reduced-motion:reduce){.caliber-btn{transition-duration:0ms;}}',
 ))

def build_scaffold(target: str, brand: str = "Caliber App") -> dict[str, Any]:
 if target not in TARGETS: raise ValueError(f"Unsupported target: {target!r}")
 if not isinstance(brand, str) or len(brand) > 80 or any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in brand): raise ValueError("invalid brand")
 b = " ".join(unicodedata.normalize("NFKC", brand).split())
 is_chaos = bool(_G._CH.search(b))
 banned = _G.BANNED_LEGACY_HEXES + (("#005596",) if is_chaos else ())
 if not b or len(b) > 80 or "\u2014" in b or any(t in b.lower() for t in _G.PROD_STRIP_TOKENS) or _G._banned_hex_hits(b, banned): raise ValueError("invalid brand")
 tokens: dict[str, Any] = {"geometry": _G.CALIBER_GEOMETRY, "target": target, "light": dict(_G.LIGHT_SURFACES), "dark": dict(_G.DARK_SURFACES), "elevation_tiers": 3, "concentric": "R_outer=R_inner+padding"}
 if b.lower() == "chaos vr": tokens["emblem"] = {k: v for k, v in _G.GREEN_LANTERN_EMBLEM.items() if k != "forbidden"}
 skills = [{"id": str(11 + i), "name": nm, "duration_ms": 0 if nm == "FrequencyZeroGate" else 220, "sync_feedback_ms": 0 if nm == "FrequencyZeroGate" else 60, "reduced_motion_ms": 0, "rtl_logical": True} for i, nm in enumerate(_G.MOTION_SKILL_NAMES)]
 comps = [{"name": nm, "states": sorted(_G.REQUIRED_8_STATES), "primary_cta_count": int(nm in ("CaliberActionButton", "CaliberSharedModalSheet", "CaliberEmptyErrorState")), "focus_visible_ring": True, "min_hit": dict(_G.FITTS_FLOORS)} for nm in _G.CALIBER_KIT_COMPONENTS]
 spec = {"brand": b, "geometry": _G.CALIBER_GEOMETRY, "target": target, "tokens": tokens, "motion_skills": skills, "components": comps, "launch": {"pattern": LAUNCH_PATTERNS[target], "cached_shell_ms": 0, "waterfall_depth": 1}}
 design_md = f"# {b}\nTarget: {target} | {_G.CALIBER_GEOMETRY} | Launch: {LAUNCH_PATTERNS[target]} (depth=1, 0ms shell).\n"
 return {"target": target, "brand": b, "tokens": tokens, "spec": spec, "theme_css": _theme_css(target), "launch_pattern": LAUNCH_PATTERNS[target], "design_md": design_md}

def _open_dir_nofollow(out_dir: Path) -> int:
 raw = out_dir if out_dir.is_absolute() else Path.cwd() / out_dir
 if ".." in raw.parts: raise ValueError("path traversal refused")
 fd = os.open(raw.anchor or "/", os.O_RDONLY | os.O_DIRECTORY)
 try:
  for part in raw.parts[1:] if raw.anchor else raw.parts:
   if part in ("", "."): continue
   nfd: int | None = None
   try:
    try: nfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
    except FileNotFoundError:
     try: os.mkdir(part, 0o755, dir_fd=fd)
     except FileExistsError: pass
     nfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
   except OSError as exc:
    if exc.errno == errno.ELOOP: raise ValueError("symlink in output path") from exc
    if exc.errno == errno.ENOTDIR: raise ValueError("non-directory in output path") from exc
    raise
   try: os.close(fd)
   except OSError: pass
   fd, nfd = nfd, None
  return fd
 except BaseException:
  if nfd is not None: os.close(nfd)
  os.close(fd); raise

def write_scaffold(out_dir: Path, target: str, brand: str = "Caliber App") -> list[str]:
 bundle = build_scaffold(target, brand)
 files = {"tokens.json": json.dumps(bundle["tokens"], indent=2) + "\n", "caliber-spec.json": json.dumps(bundle["spec"], indent=2) + "\n", "theme.css": bundle["theme_css"] + "\n", "DESIGN.md": bundle["design_md"]}
 dfd = _open_dir_nofollow(Path(out_dir))
 try:
  for name, content in files.items():
   try: ffd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_NONBLOCK, 0o644, dir_fd=dfd)
   except OSError as exc:
    if exc.errno == errno.ELOOP: raise ValueError(f"symlink output file: {name}") from exc
    if exc.errno == errno.ENXIO: raise ValueError(f"non-regular output file: {name}") from exc
    raise
   try: is_reg = stat.S_ISREG(os.fstat(ffd).st_mode)
   except BaseException: os.close(ffd); raise
   if not is_reg:
    os.close(ffd); raise ValueError(f"non-regular output file: {name}")
   with os.fdopen(ffd, "w", encoding="utf-8") as fh: fh.write(content)
 finally: os.close(dfd)
 return list(files)

def main(argv: list[str] | None = None) -> int:
 ap = argparse.ArgumentParser(description="Scaffold Caliber v2.1 starter kit")
 ap.add_argument("--target", choices=TARGETS, required=True)
 ap.add_argument("--brand", default="Caliber App")
 ap.add_argument("--out", type=Path)
 a = ap.parse_args(argv)
 print(json.dumps({"target": a.target, "written": write_scaffold(a.out, a.target, a.brand)} if a.out is not None else build_scaffold(a.target, a.brand)))
 return 0

if __name__ == "__main__": raise SystemExit(main())
