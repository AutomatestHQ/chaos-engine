#!/usr/bin/env python3
"""Web UI (#727) & 10-point Short QC gates (#732) backing surface_qc.py & short_pipeline.py."""
from __future__ import annotations
import html.parser, re, urllib.parse
from pathlib import Path
from typing import Any, Sequence
UNPARSED_ADMONITION_RE = re.compile(r":::\s*(?:info|note|tip|warning|danger|caution|details)\b")
LEAKED_ESM_IMPORT_RE = re.compile(r"(?:^|\n)\s*import\s+[^\n;]+?\s+from\s+['\"][^'\"]+['\"]")
LEAKED_ESM_EXPORT_RE = re.compile(r"(?:^|\n)\s*export\s+(?:const|let|var|default|function)\b")
_ARABIC_RE, _LATIN_TOKEN_RE = re.compile(r"[\u0600-\u06FF]"), re.compile(r"\b[A-Za-z][A-Za-z0-9_.-]*\b")
_DIR_LTR_SPAN_RE = re.compile(r"<span\b[^>]*\bdir\s*=\s*['\"]ltr['\"][^>]*>.*?</span>", re.IGNORECASE | re.DOTALL)
_GENERIC_FALLBACK_FONTS = frozenset({"", "sans-serif", "serif", "monospace", "arial", "helvetica", "system-ui", "-apple-system", "blinkmacsystemfont", "segoe ui", "roboto"})
_BLOCK_TAGS = frozenset({"p", "li", "div", "section", "article", "blockquote", "h1", "h2", "h3", "h4"})
SETTLED_THEME_AXE_BARRIER_JS = """async function waitForSettledTheme(page, expectedTheme) {
 await page.evaluate(async (theme) => {
  await document.fonts.ready;
  const raf2 = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  const lum = (rgb) => {
   const m = rgb.match(/\\d+(\\.\\d+)?/g); if (!m || m.length < 3) return null;
   const [r, g, b] = m.slice(0, 3).map((v) => { const c = Number(v) / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
   return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const effBg = (el) => {
   for (let c = el; c; c = c.parentElement) { const bg = getComputedStyle(c).backgroundColor; if (bg && bg !== "rgba(0, 0, 0, 0)" && bg !== "transparent") return bg; }
   return getComputedStyle(document.documentElement).backgroundColor;
  };
  const cr = (fg, bg) => { const l1 = lum(fg), l2 = lum(bg); return l1 === null || l2 === null ? 0 : (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05); };
  const ok = () => {
   if (document.documentElement.getAttribute("data-theme") !== theme) return false;
   for (const [sel, floor] of [["article h1", 3.0], ["article p", 4.5], ["article code", 4.5], [".theme-last-updated", 4.5]])
    for (const el of document.querySelectorAll(sel)) if (cr(getComputedStyle(el).color, effBg(el)) < floor) return false;
   return true;
  };
  for (let i = 0; i < 20; i += 1) { await raf2(); const a = ok(); await raf2(); if (a && ok()) return; }
  throw new Error(`Theme ${expectedTheme} failed settled contrast barrier`);
 }, expectedTheme);
}
"""
class _VisibleBlockExtractor(html.parser.HTMLParser):
 _IGNORED_TAGS = frozenset({"code", "pre", "script", "style", "textarea", "template"})
 def __init__(self) -> None:
  super().__init__(convert_charrefs=True); self._ignore_depth = 0; self.blocks: list[str] = []; self._buf: list[str] = []
 def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
  t = tag.lower()
  if t in self._IGNORED_TAGS: self._ignore_depth += 1
  elif self._ignore_depth == 0 and t in _BLOCK_TAGS: self._flush()
 def handle_endtag(self, tag: str) -> None:
  t = tag.lower()
  if t in self._IGNORED_TAGS: self._ignore_depth = max(0, self._ignore_depth - 1)
  elif self._ignore_depth == 0 and t in _BLOCK_TAGS: self._flush()
 def handle_data(self, data: str) -> None:
  if self._ignore_depth == 0 and data: self._buf.append(data)
 def _flush(self) -> None:
  if self._buf and (chunk := "".join(self._buf).strip()): self.blocks.append(chunk)
  self._buf.clear()
 def finish(self) -> list[str]:
  self._flush(); return self.blocks
def _non_empty_file(path: Path) -> bool:
 try: return path.is_file() and path.stat().st_size > 0
 except OSError: return False
def _route_backed(build_dir: Path, route: str) -> bool:
 clean = route.split("#", 1)[0].split("?", 1)[0].strip()
 if not clean or clean == "/": return _non_empty_file(build_dir / "index.html")
 rel = clean.lstrip("/"); cand, stem = build_dir / rel, rel.removesuffix("/")
 return _non_empty_file(cand) or (cand.is_dir() and _non_empty_file(cand / "index.html")) or _non_empty_file(build_dir / f"{stem}.html") or _non_empty_file(build_dir / stem / "index.html")
def _mirror_backed(build_dir: Path, rel_mirror: Path) -> bool:
 r = rel_mirror.with_suffix("")
 return _non_empty_file(build_dir / "index.html") if r.as_posix() == "index" else _non_empty_file(build_dir / f"{r.as_posix()}.html") or _non_empty_file(build_dir / r / "index.html")
def _normalize_origin(raw_url: str) -> tuple[str, str] | None:
 p = urllib.parse.urlsplit(raw_url.strip())
 return (p.scheme.lower(), p.netloc.lower()) if p.scheme.lower() in {"http", "https"} and p.netloc else None
def _detect_site_origins(build_dir: Path, site_url: str | None = None) -> set[tuple[str, str]]:
 origins = {n} if site_url and (n := _normalize_origin(site_url)) else set()
 if (sm := build_dir / "sitemap.xml").is_file():
  origins.update(n for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", sm.read_text(encoding="utf-8", errors="replace"), re.IGNORECASE) if (n := _normalize_origin(loc)))
 if (ix := build_dir / "index.html").is_file():
  for tag in re.findall(r"<link\b[^>]*>", ix.read_text(encoding="utf-8", errors="replace"), re.IGNORECASE):
   if re.search(r"\brel\s*=\s*['\"]canonical['\"]", tag, re.IGNORECASE) and (mh := re.search(r"\bhref\s*=\s*['\"]([^'\"]+)['\"]", tag, re.IGNORECASE)):
    if n := _normalize_origin(mh.group(1)): origins.add(n)
 return origins
def _extract_llms_internal_routes(text: str, same_origins: set[tuple[str, str]] | None = None) -> list[str]:
 routes, allowed = [], same_origins or set()
 for m in re.finditer(r"\]\(([^)\s]+)\)", text):
  t = m.group(1).strip()
  if t.startswith("/") and not t.startswith("//"): routes.append(t)
  elif t.startswith(("http://", "https://")) and allowed:
   p = urllib.parse.urlsplit(t)
   if (p.scheme.lower(), p.netloc.lower()) in allowed: routes.append(p.path or "/")
 return routes
def purge_and_verify_static_mirrors(build_dir: Path, mirror_subdir: str = "md", required_routes: Sequence[str] = ("/", "/docs", "/llms.txt"), site_url: str | None = None) -> list[str]:
 root = Path(build_dir)
 if not root.is_dir(): return [f"missing build directory: {root}"]
 findings, html_count, mroot = [], sum(1 for p in root.rglob("*.html") if p.is_file()), root / mirror_subdir
 if mroot.is_dir():
  for mf in sorted(p for p in mroot.rglob("*") if p.is_file()):
   if not _mirror_backed(root, (rel := mf.relative_to(mroot))):
    try: mf.unlink()
    except OSError as exc: findings.append(f"failed to purge orphaned mirror {rel.as_posix()}: {exc}")
 for llms in sorted(root.glob("llms*.txt")):
  if not llms.is_file(): continue
  if html_count == 0:
   try: llms.unlink()
   except OSError as exc: findings.append(f"failed to purge unbacked {llms.name}: {exc}")
   continue
  for r in _extract_llms_internal_routes(llms.read_text(encoding="utf-8", errors="replace"), same_origins=_detect_site_origins(root, site_url=site_url)):
   if not _route_backed(root, r): findings.append(f"{llms.name}: unbacked internal route {r}")
 findings.extend(f"required route missing or empty: {r}" for r in required_routes if not _route_backed(root, r))
 return findings
def scan_built_html_directives(build_dir: Path) -> list[str]:
 root = Path(build_dir)
 if not root.is_dir(): return [f"missing build directory: {root}"]
 findings: list[str] = []
 for hf in sorted(root.rglob("*.html")):
  if not hf.is_file(): continue
  ex = _VisibleBlockExtractor(); ex.feed(hf.read_text(encoding="utf-8", errors="replace")); ex.close()
  rel = hf.relative_to(root).as_posix()
  for blk in ex.finish():
   if ma := UNPARSED_ADMONITION_RE.search(blk): findings.append(f"{rel}: unparsed directive '{ma.group(0)}'")
   if LEAKED_ESM_IMPORT_RE.search(blk): findings.append(f"{rel}: leaked raw ESM import in visible prose")
   if LEAKED_ESM_EXPORT_RE.search(blk): findings.append(f"{rel}: leaked raw ESM export in visible prose")
 return findings
def validate_axe_barrier_js(js_source: str) -> list[str]:
 f = [m for cond, m in (
  ("document.fonts.ready" not in js_source, "missing document.fonts.ready wait"),
  (js_source.count("requestAnimationFrame") < 2, "missing double requestAnimationFrame settlement barrier"),
  ("data-theme" not in js_source, "missing data-theme attribute check"),
  ("3.0" not in js_source and ">= 3" not in js_source, "missing >= 3.0 large-heading contrast floor"),
  ("4.5" not in js_source, "missing >= 4.5 body/code contrast floor"),
 ) if cond]
 f.extend(f"missing contrast settlement selector: {s}" for s in ("article h1", "article p", "article code", ".theme-last-updated") if s not in js_source)
 return f
def validate_settled_theme_axe_test(test_source: str) -> list[str]:
 f = validate_axe_barrier_js(test_source)
 if (ai := test_source.find(".analyze(")) == -1: return f + ["missing AxeBuilder.analyze() call"]
 f.extend(f"barrier check '{m}' appears after .analyze()" for m in ("document.fonts.ready", "requestAnimationFrame", "data-theme") if (idx := test_source.find(m)) != -1 and idx > ai)
 return f
def _in_face_exclusion_zone(y0: float, y1: float) -> bool:
 return not (y1 < 120 or y0 > 860 or (190 <= y0 and y1 <= 310) or (920 <= y0 and y1 <= 1240))
def audit_short_storyboard_spec(spec: dict[str, Any]) -> list[str]:
 f: list[str] = []
 is_rtl, min_hook = bool(spec.get("is_rtl", False)), 1.6 if bool(spec.get("is_rtl", False)) else 2.0
 if (hh := float(spec.get("hook_hold_sec", 0.0))) < min_hook: f.append(f"1.hook-hold: hook_hold_sec={hh} < {min_hook}s")
 if (ff := int(spec.get("transition_flash_frames", 0))) != 0: f.append(f"1.transition-flash: transition_flash_frames={ff} != 0")
 beats = list(spec.get("beats") or [])
 ovs = [(str(o.get("mode") or spec.get("mode") or "a-roll"), o) for o in (spec.get("overlays") or []) if isinstance(o, dict)]
 for b in beats:
  if isinstance(b, dict):
   bm = str(b.get("mode") or spec.get("mode") or "")
   ovs.extend((str(o.get("mode") or bm), o) for o in (b.get("overlays") or []) if isinstance(o, dict))
 for om, ov in ovs:
  y0 = float(ov.get("y_start", ov.get("y", 0))); y1 = float(ov.get("y_end", y0 + float(ov.get("height", 0))))
  if om == "a-roll" and _in_face_exclusion_zone(y0, y1): f.append(f"2.face-exclusion-zone: a-roll overlay y={y0}..{y1} overlaps y=120..860 outside 190..310 or 920..1240")
 hm = {"a-roll", "60/40", "split-60-40", "split_60_40"}
 if "head_top_y" in spec and str(spec.get("mode") or "a-roll") in hm and float(spec["head_top_y"]) < 120: f.append(f"3.head-clearance: head_top_y={spec['head_top_y']} < 120")
 for i, b in enumerate(beats, 1):
  if isinstance(b, dict) and "head_top_y" in b and str(b.get("mode") or spec.get("mode") or "a-roll") in hm and float(b["head_top_y"]) < 120:
   f.append(f"3.head-clearance: beat {i} head_top_y={b['head_top_y']} < 120")
 if (font := str(spec.get("caption_font") or "").strip()).casefold() in _GENERIC_FALLBACK_FONTS: f.append(f"4.caption-font: non-bundled fallback font {font!r}")
 for i, cue in enumerate(list(spec.get("cues") or spec.get("captions") or []), 1):
  txt = str(cue.get("text") if isinstance(cue, dict) else cue)
  if (is_rtl or _ARABIC_RE.search(txt)) and _ARABIC_RE.search(txt) and _LATIN_TOKEN_RE.search(re.sub(r"<[^>]+>", "", _DIR_LTR_SPAN_RE.sub("", txt))):
   f.append(f"4.rtl-ltr-wrapper: cue {i} embeds Latin token without <span dir=\"ltr\">")
 seen: set[str] = set()
 for item in list(beats) + [c for c in (spec.get("cards") or []) if isinstance(c, dict)]:
  if isinstance(item, dict) and (cid := str(item.get("card_id") or "").strip()):
   if cid in seen: f.append(f"5.duplicate-card: duplicate card_id={cid!r}")
   seen.add(cid)
 for i, row in enumerate([b for b in beats if isinstance(b, dict)] + [b for b in (spec.get("broll") or []) if isinstance(b, dict)], 1):
  if row.get("has_bottom_hud") is True and float(row.get("scale", 1.0)) < 1.25 and float(row.get("bottom_crop_px", row.get("crop_bottom", 0))) <= 0:
   f.append(f"6.broll-bottom-hud: item {i} has_bottom_hud=True without scale>=1.25 or bottom crop")
 au = spec.get("audio") if isinstance(spec.get("audio"), dict) else spec
 vl, vt, bl, eq = float(au.get("voice_lufs", 0.0)), float(au.get("voice_tp_db", 0.0)), float(au.get("bgm_lufs", 0.0)), float(au.get("bgm_vocal_pocket_eq_db", 0.0))
 f.extend(m for c, m in (
  (not (-15.0 <= vl <= -13.0), f"7.vocal-lufs: voice_lufs={vl} outside [-15.0, -13.0]"),
  (vt > -1.0, f"7.vocal-tp: voice_tp_db={vt} > -1.0"),
  (bl > -24.0, f"7.bgm-lufs: bgm_lufs={bl} > -24.0"),
  ((vl - bl) < 10.0, f"7.vocal-ducking: voice_lufs - bgm_lufs = {vl - bl:.1f} < 10.0"),
  (eq > -3.5, f"7.vocal-pocket-eq: bgm_vocal_pocket_eq_db={eq} > -3.5"),
 ) if c)
 sp = [s for s in (spec.get("sprites") or spec.get("companion_sprites") or []) if isinstance(s, dict) and str(s.get("mode") or "a-roll") == "a-roll"]
 if len(sp) > 2: f.append(f"8.sprite-count: {len(sp)} A-roll sprite pop-ins > 2")
 for i, s in enumerate(sp, 1):
  sy0 = float(s.get("y_start", s.get("y", 0))); sy1 = float(s.get("y_end", sy0 + float(s.get("height", 0))))
  if not (sy1 < 120 or sy0 > 860): f.append(f"8.sprite-zone: sprite {i} y={sy0}..{sy1} inside y=120..860")
 trim, gaze, od, os_ = float(spec.get("presenter_trim_sec", 0.0)), float(spec.get("gaze_drop_sec", 0.0)), float(spec.get("outro_duration_sec", 0.0)), float(spec.get("outro_start_sec", -1.0))
 enc = spec.get("encode") if isinstance(spec.get("encode"), dict) else spec
 fps, pf, crf, mbps = int(enc.get("fps", 0)), str(enc.get("pix_fmt") or ""), int(enc.get("crf", 0)), float(enc.get("estimated_mb_per_sec", 999.0))
 f.extend(m for c, m in (
  (trim > gaze - 0.25, f"9.pre-lookaway-cut: presenter_trim_sec={trim} > gaze_drop_sec-0.25={gaze - 0.25}"),
  (od < 1.5, f"9.outro-duration: outro_duration_sec={od} < 1.5"),
  (os_ < trim, f"9.outro-start: outro_start_sec={os_} < presenter_trim_sec={trim}"),
  (fps != 30, f"10.encode-fps: fps={fps} != 30"),
  (pf != "yuv420p", f"10.encode-pix-fmt: pix_fmt={pf!r} != 'yuv420p'"),
  (not (18 <= crf <= 21), f"10.encode-crf: crf={crf} outside [18, 21]"),
  (mbps > 1.2, f"10.encode-bitrate: estimated_mb_per_sec={mbps} > 1.2"),
 ) if c)
 return f
REQUIRED_UI_STATES: tuple[str, ...] = ("default", "loading", "empty", "error", "offline", "disabled", "partial", "permission-denied")
def audit_ui_state_coverage(target: Path) -> list[str]:
 p = Path(target)
 if not p.exists(): return [f"missing target: {p}"]
 exts = {".md", ".json", ".tsx", ".jsx", ".ts", ".js", ".html", ".vue", ".svelte"}
 files = [p] if p.is_file() else [f for f in sorted(p.rglob("*")) if f.is_file() and f.suffix.lower() in exts]
 if not files: return [f"no UI spec files under {p}"]
 txt = "\n".join(f.read_text(encoding="utf-8", errors="replace").lower() for f in files)
 al = {"default": ("default", "ready", "idle", "loaded"), "loading": ("loading", "skeleton", "spinner", "pending", "aria-busy"), "empty": ("empty", "zero-state", "no results", "no items"), "error": ("error", "failed", "alert", "retry"), "offline": ("offline", "disconnected", "network-error"), "disabled": ("disabled", "aria-disabled", "readonly"), "partial": ("partial", "degraded", "stale", "truncated"), "permission-denied": ("permission-denied", "unauthorized", "forbidden", "403", "access denied")}
 return [f"missing UI state coverage: {s}" for s in REQUIRED_UI_STATES if not any(t in txt for t in al[s])]
