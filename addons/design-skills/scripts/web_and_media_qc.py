#!/usr/bin/env python3
"""Objective Web UI (#727) and 10-point Short-Form Video QC gates (#732).

Stdlib-only module backing ``surface_qc.py`` (``mirrorgate``, ``directivescan``,
``axebarrier``) and ``short_pipeline.py --audit-storyboard``.
"""
from __future__ import annotations

import html.parser
import re
from pathlib import Path
from typing import Any, Sequence

UNPARSED_ADMONITION_RE = re.compile(
    r":::\s*(?:info|note|tip|warning|danger|caution|details)\b"
)
LEAKED_ESM_IMPORT_RE = re.compile(
    r"(?:^|\n)\s*import\s+[^\n;]+?\s+from\s+['\"][^'\"]+['\"]"
)
LEAKED_ESM_EXPORT_RE = re.compile(
    r"(?:^|\n)\s*export\s+(?:const|let|var|default|function)\b"
)
_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
_LATIN_TOKEN_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9_.-]*\b")
_DIR_LTR_SPAN_RE = re.compile(
    r"<span\b[^>]*\bdir\s*=\s*['\"]ltr['\"][^>]*>.*?</span>",
    re.IGNORECASE | re.DOTALL,
)
_GENERIC_FALLBACK_FONTS = frozenset(
    {
        "",
        "sans-serif",
        "serif",
        "monospace",
        "arial",
        "helvetica",
        "system-ui",
        "-apple-system",
        "blinkmacsystemfont",
        "segoe ui",
        "roboto",
    }
)

SETTLED_THEME_AXE_BARRIER_JS = """async function waitForSettledTheme(page, expectedTheme) {
  await page.evaluate(async (theme) => {
    await document.fonts.ready;
    const raf2 = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    const luminance = (rgb) => {
      const m = rgb.match(/\\d+(\\.\\d+)?/g);
      if (!m || m.length < 3) return null;
      const [r, g, b] = m.slice(0, 3).map((v) => {
        const c = Number(v) / 255;
        return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const effectiveBg = (el) => {
      let cur = el;
      while (cur) {
        const bg = getComputedStyle(cur).backgroundColor;
        if (bg && bg !== "rgba(0, 0, 0, 0)" && bg !== "transparent") return bg;
        cur = cur.parentElement;
      }
      return getComputedStyle(document.documentElement).backgroundColor;
    };
    const contrast = (fg, bg) => {
      const l1 = luminance(fg);
      const l2 = luminance(bg);
      if (l1 === null || l2 === null) return 0;
      return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
    };
    const checkTargets = () => {
      if (document.documentElement.getAttribute("data-theme") !== theme) return false;
      const rules = [
        ["article h1", 3.0],
        ["article p", 4.5],
        ["article code", 4.5],
        [".theme-last-updated", 4.5],
      ];
      for (const [sel, floor] of rules) {
        const nodes = document.querySelectorAll(sel);
        for (const el of nodes) {
          const fg = getComputedStyle(el).color;
          const bg = effectiveBg(el);
          if (contrast(fg, bg) < floor) return false;
        }
      }
      return true;
    };
    for (let i = 0; i < 20; i += 1) {
      await raf2();
      const firstOk = checkTargets();
      await raf2();
      const secondOk = checkTargets();
      if (firstOk && secondOk) return;
    }
    throw new Error(`Theme ${expectedTheme} failed settled contrast barrier`);
  }, expectedTheme);
}
"""

class _VisibleBlockExtractor(html.parser.HTMLParser):
    """Extract visible prose text outside code/pre/script/style/textarea/template."""

    _IGNORED_TAGS = frozenset({"code", "pre", "script", "style", "textarea", "template"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._ignore_depth = 0
        self.blocks: list[str] = []
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self._IGNORED_TAGS:
            self._ignore_depth += 1
        elif self._ignore_depth == 0 and t in {"p", "li", "div", "section", "article", "blockquote", "h1", "h2", "h3", "h4"}:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._IGNORED_TAGS:
            if self._ignore_depth > 0:
                self._ignore_depth -= 1
        elif self._ignore_depth == 0 and t in {"p", "li", "div", "section", "article", "blockquote", "h1", "h2", "h3", "h4"}:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._ignore_depth == 0 and data:
            self._buf.append(data)

    def _flush(self) -> None:
        if self._buf:
            chunk = "".join(self._buf).strip()
            if chunk:
                self.blocks.append(chunk)
            self._buf.clear()

    def finish(self) -> list[str]:
        self._flush()
        return self.blocks

def _non_empty_file(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False

def _route_backed(build_dir: Path, route: str) -> bool:
    clean = route.split("#", 1)[0].split("?", 1)[0].strip()
    if not clean or clean == "/":
        return _non_empty_file(build_dir / "index.html")
    rel = clean.lstrip("/")
    candidate = build_dir / rel
    if _non_empty_file(candidate):
        return True
    if candidate.is_dir() and _non_empty_file(candidate / "index.html"):
        return True
    stem = rel.removesuffix("/")
    if _non_empty_file(build_dir / f"{stem}.html"):
        return True
    if _non_empty_file(build_dir / stem / "index.html"):
        return True
    return False

def _mirror_backed(build_dir: Path, rel_mirror: Path) -> bool:
    rel_no_ext = rel_mirror.with_suffix("")
    if rel_no_ext.as_posix() == "index":
        return _non_empty_file(build_dir / "index.html")
    return _non_empty_file(build_dir / f"{rel_no_ext.as_posix()}.html") or _non_empty_file(
        build_dir / rel_no_ext / "index.html"
    )

def _normalize_origin(raw_url: str) -> tuple[str, str] | None:
    import urllib.parse

    parsed = urllib.parse.urlsplit(raw_url.strip())
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None
    return (parsed.scheme.lower(), parsed.netloc.lower())

def _detect_site_origins(build_dir: Path, site_url: str | None = None) -> set[tuple[str, str]]:
    origins: set[tuple[str, str]] = set()
    if site_url:
        norm = _normalize_origin(site_url)
        if norm is not None:
            origins.add(norm)
    sitemap = build_dir / "sitemap.xml"
    if sitemap.is_file():
        text = sitemap.read_text(encoding="utf-8", errors="replace")
        for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", text, re.IGNORECASE):
            norm = _normalize_origin(loc)
            if norm is not None:
                origins.add(norm)
    index_html = build_dir / "index.html"
    if index_html.is_file():
        text = index_html.read_text(encoding="utf-8", errors="replace")
        for tag in re.findall(r"<link\b[^>]*>", text, re.IGNORECASE):
            if re.search(r"\brel\s*=\s*['\"]canonical['\"]", tag, re.IGNORECASE):
                m_href = re.search(r"\bhref\s*=\s*['\"]([^'\"]+)['\"]", tag, re.IGNORECASE)
                if m_href:
                    norm = _normalize_origin(m_href.group(1))
                    if norm is not None:
                        origins.add(norm)
    return origins

def _extract_llms_internal_routes(
    text: str, same_origins: set[tuple[str, str]] | None = None
) -> list[str]:
    import urllib.parse

    routes: list[str] = []
    allowed = same_origins or set()
    for m in re.finditer(r"\]\(([^)\s]+)\)", text):
        target = m.group(1).strip()
        if target.startswith("/") and not target.startswith("//"):
            routes.append(target)
        elif target.startswith(("http://", "https://")) and allowed:
            parsed = urllib.parse.urlsplit(target)
            origin = (parsed.scheme.lower(), parsed.netloc.lower())
            if origin in allowed:
                routes.append(parsed.path or "/")
    return routes

def purge_and_verify_static_mirrors(
    build_dir: Path,
    mirror_subdir: str = "md",
    required_routes: Sequence[str] = ("/", "/docs", "/llms.txt"),
    site_url: str | None = None,
) -> list[str]:
    """Delete orphaned static mirrors/llms files and verify required routes exist."""
    root = Path(build_dir)
    if not root.is_dir():
        return [f"missing build directory: {root}"]
    findings: list[str] = []
    html_count = sum(1 for p in root.rglob("*.html") if p.is_file())
    mirror_root = root / mirror_subdir
    if mirror_root.is_dir():
        for mirror_file in sorted(p for p in mirror_root.rglob("*") if p.is_file()):
            rel = mirror_file.relative_to(mirror_root)
            if not _mirror_backed(root, rel):
                try:
                    mirror_file.unlink()
                except OSError as exc:
                    findings.append(f"failed to purge orphaned mirror {rel.as_posix()}: {exc}")

    for llms in sorted(root.glob("llms*.txt")):
        if not llms.is_file():
            continue
        if html_count == 0:
            try:
                llms.unlink()
            except OSError as exc:
                findings.append(f"failed to purge unbacked {llms.name}: {exc}")
            continue
        same_origins = _detect_site_origins(root, site_url=site_url)
        text = llms.read_text(encoding="utf-8", errors="replace")
        for internal_route in _extract_llms_internal_routes(text, same_origins=same_origins):
            if not _route_backed(root, internal_route):
                findings.append(f"{llms.name}: unbacked internal route {internal_route}")

    for route in required_routes:
        if not _route_backed(root, route):
            findings.append(f"required route missing or empty: {route}")
    return findings

def scan_built_html_directives(build_dir: Path) -> list[str]:
    """Scan built HTML prose blocks for unparsed admonitions or leaked MDX ESM."""
    root = Path(build_dir)
    if not root.is_dir():
        return [f"missing build directory: {root}"]
    findings: list[str] = []
    for html_file in sorted(root.rglob("*.html")):
        if not html_file.is_file():
            continue
        extractor = _VisibleBlockExtractor()
        extractor.feed(html_file.read_text(encoding="utf-8", errors="replace"))
        extractor.close()
        rel = html_file.relative_to(root).as_posix()
        for block in extractor.finish():
            m_adm = UNPARSED_ADMONITION_RE.search(block)
            if m_adm:
                findings.append(f"{rel}: unparsed directive '{m_adm.group(0)}'")
            if LEAKED_ESM_IMPORT_RE.search(block):
                findings.append(f"{rel}: leaked raw ESM import in visible prose")
            if LEAKED_ESM_EXPORT_RE.search(block):
                findings.append(f"{rel}: leaked raw ESM export in visible prose")
    return findings

def validate_axe_barrier_js(js_source: str) -> list[str]:
    """Verify JS barrier enforces fonts, double-rAF, data-theme, and contrast checks."""
    findings: list[str] = []
    if "document.fonts.ready" not in js_source:
        findings.append("missing document.fonts.ready wait")
    if js_source.count("requestAnimationFrame") < 2:
        findings.append("missing double requestAnimationFrame settlement barrier")
    if "data-theme" not in js_source:
        findings.append("missing data-theme attribute check")
    for selector in ("article h1", "article p", "article code", ".theme-last-updated"):
        if selector not in js_source:
            findings.append(f"missing contrast settlement selector: {selector}")
    if "3.0" not in js_source and ">= 3" not in js_source:
        findings.append("missing >= 3.0 large-heading contrast floor")
    if "4.5" not in js_source:
        findings.append("missing >= 4.5 body/code contrast floor")
    return findings

def validate_settled_theme_axe_test(test_source: str) -> list[str]:
    """Verify Playwright axe-core test runs the settled-theme barrier before analyze()."""
    findings = validate_axe_barrier_js(test_source)
    analyze_idx = test_source.find(".analyze(")
    if analyze_idx == -1:
        findings.append("missing AxeBuilder.analyze() call")
        return findings
    barrier_markers = ("document.fonts.ready", "requestAnimationFrame", "data-theme")
    for marker in barrier_markers:
        idx = test_source.find(marker)
        if idx != -1 and idx > analyze_idx:
            findings.append(f"barrier check '{marker}' appears after .analyze()")
    return findings

def _in_face_exclusion_zone(y0: float, y1: float) -> bool:
    """True when [y0, y1] violates the A-roll Face-Exclusion Zone (120..860) outside 190..310 / 920..1240."""
    if y1 < 120 or y0 > 860:
        return False
    if 190 <= y0 and y1 <= 310:
        return False
    if 920 <= y0 and y1 <= 1240:
        return False
    return True

def audit_short_storyboard_spec(spec: dict[str, Any]) -> list[str]:
    """Run the 10-point 1080x1920 9:16 30fps objective storyboard QC gate."""
    findings: list[str] = []
    is_rtl = bool(spec.get("is_rtl", False))

    # 1. Hook hold & transition flash
    min_hook = 1.6 if is_rtl else 2.0
    hook_hold = float(spec.get("hook_hold_sec", 0.0))
    if hook_hold < min_hook:
        findings.append(f"1.hook-hold: hook_hold_sec={hook_hold} < {min_hook}s")
    flash_frames = int(spec.get("transition_flash_frames", 0))
    if flash_frames != 0:
        findings.append(f"1.transition-flash: transition_flash_frames={flash_frames} != 0")

    beats = list(spec.get("beats") or [])

    # 2. A-roll overlays vs Face-Exclusion Zone (y: 120..860; allowed bands 190..310 or 920..1240)
    overlays: list[tuple[str, dict[str, Any]]] = [
        (str(ov.get("mode") or spec.get("mode") or "a-roll"), ov)
        for ov in (spec.get("overlays") or [])
        if isinstance(ov, dict)
    ]
    for b in beats:
        if not isinstance(b, dict):
            continue
        b_mode = str(b.get("mode") or spec.get("mode") or "")
        for ov in b.get("overlays") or []:
            if isinstance(ov, dict):
                overlays.append((str(ov.get("mode") or b_mode), ov))
    for ov_mode, ov in overlays:
        if ov_mode != "a-roll":
            continue
        y0 = float(ov.get("y_start", ov.get("y", 0)))
        y1 = float(ov.get("y_end", y0 + float(ov.get("height", 0))))
        if _in_face_exclusion_zone(y0, y1):
            findings.append(
                f"2.face-exclusion-zone: a-roll overlay y={y0}..{y1} overlaps y=120..860 outside 190..310 or 920..1240"
            )

    # 3. Presenter top-of-head clearance >= 120 on A-roll and 60/40 split-screen
    head_modes = {"a-roll", "60/40", "split-60-40", "split_60_40"}
    if "head_top_y" in spec and str(spec.get("mode") or "a-roll") in head_modes:
        if float(spec["head_top_y"]) < 120:
            findings.append(f"3.head-clearance: head_top_y={spec['head_top_y']} < 120")
    for idx, b in enumerate(beats, 1):
        if isinstance(b, dict) and "head_top_y" in b:
            b_mode = str(b.get("mode") or spec.get("mode") or "a-roll")
            if b_mode in head_modes and float(b["head_top_y"]) < 120:
                findings.append(f"3.head-clearance: beat {idx} head_top_y={b['head_top_y']} < 120")

    # 4. Bundled display/pixel caption_font & RTL <span dir="ltr"> Latin wrappers
    font = str(spec.get("caption_font") or "").strip()
    if font.casefold() in _GENERIC_FALLBACK_FONTS:
        findings.append(f"4.caption-font: non-bundled fallback font {font!r}")
    cues = list(spec.get("cues") or spec.get("captions") or [])
    for idx, cue in enumerate(cues, 1):
        text = str(cue.get("text") if isinstance(cue, dict) else cue)
        if is_rtl or _ARABIC_RE.search(text):
            stripped = _DIR_LTR_SPAN_RE.sub("", text)
            stripped = re.sub(r"<[^>]+>", "", stripped)
            if _ARABIC_RE.search(text) and _LATIN_TOKEN_RE.search(stripped):
                findings.append(f"4.rtl-ltr-wrapper: cue {idx} embeds Latin token without <span dir=\"ltr\">")

    # 5. Zero duplicate card_id across beats/cards
    seen_cards: set[str] = set()
    card_sources = list(beats) + [c for c in (spec.get("cards") or []) if isinstance(c, dict)]
    for item in card_sources:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("card_id") or "").strip()
        if cid:
            if cid in seen_cards:
                findings.append(f"5.duplicate-card: duplicate card_id={cid!r}")
            seen_cards.add(cid)

    # 6. Gameplay/screen B-roll with has_bottom_hud == True requires scale >= 1.25 or bottom crop
    broll_rows = [b for b in beats if isinstance(b, dict)] + [
        b for b in (spec.get("broll") or []) if isinstance(b, dict)
    ]
    for idx, row in enumerate(broll_rows, 1):
        if row.get("has_bottom_hud") is True:
            scale = float(row.get("scale", 1.0))
            crop = float(row.get("bottom_crop_px", row.get("crop_bottom", 0)))
            if scale < 1.25 and crop <= 0:
                findings.append(
                    f"6.broll-bottom-hud: item {idx} has_bottom_hud=True without scale>=1.25 or bottom crop"
                )

    # 7. Broadcast vocal-pocket mix
    audio = spec.get("audio") if isinstance(spec.get("audio"), dict) else spec
    voice_lufs = float(audio.get("voice_lufs", 0.0))
    voice_tp = float(audio.get("voice_tp_db", 0.0))
    bgm_lufs = float(audio.get("bgm_lufs", 0.0))
    eq_db = float(audio.get("bgm_vocal_pocket_eq_db", 0.0))
    if not (-15.0 <= voice_lufs <= -13.0):
        findings.append(f"7.vocal-lufs: voice_lufs={voice_lufs} outside [-15.0, -13.0]")
    if voice_tp > -1.0:
        findings.append(f"7.vocal-tp: voice_tp_db={voice_tp} > -1.0")
    if bgm_lufs > -24.0:
        findings.append(f"7.bgm-lufs: bgm_lufs={bgm_lufs} > -24.0")
    if (voice_lufs - bgm_lufs) < 10.0:
        findings.append(f"7.vocal-ducking: voice_lufs - bgm_lufs = {voice_lufs - bgm_lufs:.1f} < 10.0")
    if eq_db > -3.5:
        findings.append(f"7.vocal-pocket-eq: bgm_vocal_pocket_eq_db={eq_db} > -3.5")

    # 8. Companion sprite discipline: <= 2 A-roll pop-ins, all outside y: 120..860
    sprites = [s for s in (spec.get("sprites") or spec.get("companion_sprites") or []) if isinstance(s, dict)]
    aroll_sprites = [s for s in sprites if str(s.get("mode") or "a-roll") == "a-roll"]
    if len(aroll_sprites) > 2:
        findings.append(f"8.sprite-count: {len(aroll_sprites)} A-roll sprite pop-ins > 2")
    for idx, s in enumerate(aroll_sprites, 1):
        sy0 = float(s.get("y_start", s.get("y", 0)))
        sy1 = float(s.get("y_end", sy0 + float(s.get("height", 0))))
        if not (sy1 < 120 or sy0 > 860):
            findings.append(f"8.sprite-zone: sprite {idx} y={sy0}..{sy1} inside y=120..860")

    # 9. Pre-look-away cut & <OutroBumper />
    trim = float(spec.get("presenter_trim_sec", 0.0))
    gaze = float(spec.get("gaze_drop_sec", 0.0))
    if trim > gaze - 0.25:
        findings.append(f"9.pre-lookaway-cut: presenter_trim_sec={trim} > gaze_drop_sec-0.25={gaze - 0.25}")
    outro_dur = float(spec.get("outro_duration_sec", 0.0))
    outro_start = float(spec.get("outro_start_sec", -1.0))
    if outro_dur < 1.5:
        findings.append(f"9.outro-duration: outro_duration_sec={outro_dur} < 1.5")
    if outro_start < trim:
        findings.append(f"9.outro-start: outro_start_sec={outro_start} < presenter_trim_sec={trim}")

    # 10. Delivery encode budget
    enc = spec.get("encode") if isinstance(spec.get("encode"), dict) else spec
    fps = int(enc.get("fps", 0))
    pix_fmt = str(enc.get("pix_fmt") or "")
    crf = int(enc.get("crf", 0))
    mbps = float(enc.get("estimated_mb_per_sec", 999.0))
    if fps != 30:
        findings.append(f"10.encode-fps: fps={fps} != 30")
    if pix_fmt != "yuv420p":
        findings.append(f"10.encode-pix-fmt: pix_fmt={pix_fmt!r} != 'yuv420p'")
    if not (18 <= crf <= 21):
        findings.append(f"10.encode-crf: crf={crf} outside [18, 21]")
    if mbps > 1.2:
        findings.append(f"10.encode-bitrate: estimated_mb_per_sec={mbps} > 1.2")

    return findings

REQUIRED_UI_STATES: tuple[str, ...] = ("default", "loading", "empty", "error", "offline", "disabled", "partial", "permission-denied")

def audit_ui_state_coverage(target: Path) -> list[str]:
    p = Path(target)
    if not p.exists():
        return [f"missing target: {p}"]
    exts = {".md", ".json", ".tsx", ".jsx", ".ts", ".js", ".html", ".vue", ".svelte"}
    files = [p] if p.is_file() else [f for f in sorted(p.rglob("*")) if f.is_file() and f.suffix.lower() in exts]
    if not files:
        return [f"no UI spec files under {p}"]
    txt = "\n".join(f.read_text(encoding="utf-8", errors="replace").lower() for f in files)
    aliases = {
        "default": ("default", "ready", "idle", "loaded"), "loading": ("loading", "skeleton", "spinner", "pending", "aria-busy"),
        "empty": ("empty", "zero-state", "no results", "no items"), "error": ("error", "failed", "alert", "retry"),
        "offline": ("offline", "disconnected", "network-error"), "disabled": ("disabled", "aria-disabled", "readonly"),
        "partial": ("partial", "degraded", "stale", "truncated"), "permission-denied": ("permission-denied", "unauthorized", "forbidden", "403", "access denied"),
    }
    return [f"missing UI state coverage: {s}" for s in REQUIRED_UI_STATES if not any(t in txt for t in aliases[s])]
