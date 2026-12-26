"""Surface checks for design_qc.py: web tokens, a11y, colour, captions, stills, decks, Arabic and OG images.
Sources: the batch-3 cards W07-W14, V10, I01, S04 and L07 (re-expressed rules, pins in INVENTORY.md).
Each check is red-then-green tested in tests/scripts/test_ce_design_batch3.py (deck review checks: test_ce_design_decks.py).
"""
from __future__ import annotations
import html
import json
import math
import re
import struct
import sys
import zipfile
from pathlib import Path
CSS_LIKE = {".css", ".scss", ".html", ".htm", ".vue", ".svelte", ".jsx", ".tsx"}
ARABIC = re.compile("[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
AR_SELECTOR = re.compile(r":lang\(ar|\[lang=['\"]?ar|\[dir=['\"]?rtl|arab", re.I)
HUES = ("red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|"
        "slate|gray|grey|zinc|neutral|stone")
PRIMITIVE_USE = re.compile(rf"var\(\s*--(?:{HUES})-\d{{2,3}}\b|\b(?:bg|text|border|ring|fill|stroke|from|to|via)-(?:{HUES})-\d{{2,3}}\b")
AL_LATIN = re.compile(r"(?:^|[\s(«\"])(?:وبال|فبال|بال|كال|فال|وال|لل|ال)ـ?\s?[A-Za-z]")
AL_ATTACHED = re.compile(r"(?:^|[\s(«\"])(?:وبال|فبال|بال|كال|فال|وال|لل|ال)(?:ـ)?[A-Za-z]")
def files_of(root: str, suffixes: set[str]) -> list[Path]:
    base = Path(root)
    return [base] if base.is_file() else sorted(p for p in base.rglob("*") if p.suffix in suffixes and p.is_file())
def line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1
def rules(text: str):
    """Yield (selector, body, start) for innermost CSS rules."""
    stack = []
    for match in re.finditer(r"[{}]", text):
        if match.group() == "{":
            head_start = max(text.rfind("}", 0, match.start()), text.rfind("{", 0, match.start())) + 1
            stack.append((text[head_start:match.start()], match.end()))
        elif stack:
            head, start = stack.pop()
            body = text[start:match.start()]
            if "{" not in body:
                yield head.strip(), body, start
def cmd_spacing(qc, args) -> int:
    scale = {int(v) for v in args.scale.split(",")} | {0}
    hits = []
    prop = re.compile(r"\b(margin|padding|gap|row-gap|column-gap)(?:-[a-z-]+)?\s*:\s*([^;}\n]+)", re.I)
    for file in files_of(args.path, CSS_LIKE):
        text = file.read_text(encoding="utf-8", errors="replace")
        for match in prop.finditer(text):
            for value in re.findall(r"(-?\d*\.?\d+)px", match.group(2)):
                if abs(float(value)) not in scale:
                    hits.append(f"{file}:{line_of(text, match.start())} {match.group(1)} {value}px off the scale")
    return qc.report("spacing", qc.FAIL if hits else qc.PASS, scale=sorted(scale), hits=hits)
def cmd_tokens(qc, args) -> int:
    hits = []
    for file in files_of(args.path, CSS_LIKE | {".js", ".ts"}):
        if re.search(r"token|theme|palette", file.name, re.I):
            continue
        text = file.read_text(encoding="utf-8", errors="replace")
        for match in PRIMITIVE_USE.finditer(text):
            hits.append(f"{file}:{line_of(text, match.start())} primitive {match.group(0).strip()} in a component")
    return qc.report("tokens", qc.FAIL if hits else qc.PASS, hits=hits)
def cmd_a11yscan(qc, args) -> int:
    checks = {
        "positive-tabindex": r"tabindex\s*=\s*['\"]?\s*[1-9]",
        "zoom-lock": r"user-scalable\s*=\s*(?:no|0)|maximum-scale\s*=\s*1(?:\.0)?\b",
        "transition-all": r"transition\s*:\s*all\b|transition-property\s*:\s*all\b",
        "ease-in-ui": r"(?:transition|animation)(?:-timing-function)?\s*:[^;}]*\bease-in\b(?!-)",
    }
    hits = []
    for file in files_of(args.path, CSS_LIKE):
        text = file.read_text(encoding="utf-8", errors="replace")
        for name, pattern in checks.items():
            for match in re.finditer(pattern, text, re.I):
                hits.append(f"{file}:{line_of(text, match.start())} {name}")
        for match in re.finditer(r"transition(?:-duration)?\s*:([^;}]*)", text, re.I):
            for number, unit in re.findall(r"(\d*\.?\d+)(ms|s)\b", match.group(1)):
                if float(number) * (1 if unit == "ms" else 1000) > args.max_ms:
                    hits.append(f"{file}:{line_of(text, match.start())} ui-duration {number}{unit} over {args.max_ms:g}ms")
                    break
    return qc.report("a11yscan", qc.FAIL if hits else qc.PASS, hits=hits)
def cmd_p3fallback(qc, args) -> int:
    hits = []
    for file in files_of(args.path, CSS_LIKE):
        text = file.read_text(encoding="utf-8", errors="replace")
        masked = text
        for media in re.finditer(r"@media[^{]*color-gamut\s*:\s*p3[^{]*\{", text, re.I):
            depth, end = 1, media.end()
            while depth and end < len(text):
                depth += {"{": 1, "}": -1}.get(text[end], 0)
                end += 1
            masked = masked[:media.start()] + " " * (end - media.start()) + masked[end:]
        for _selector, body, start in rules(masked):
            seen = set()
            for decl in re.finditer(r"([a-z-]+)\s*:\s*([^;]+)", body, re.I):
                name, value = decl.group(1).lower(), decl.group(2)
                if "display-p3" in value and name not in seen:
                    hits.append(f"{file}:{line_of(text, start + decl.start())} {name} p3 with no sRGB fallback first")
                if "display-p3" not in value:
                    seen.add(name)
    return qc.report("p3fallback", qc.FAIL if hits else qc.PASS, hits=hits)
def oklch(value: str) -> tuple[float, float, float]:
    match = re.fullmatch(r"\s*oklch\(\s*([\d.]+)(%?)\s+([\d.]+)\s+([\d.]+)(?:deg)?\s*(?:/[^)]*)?\)\s*", value)
    if not match:
        raise ValueError(f"not oklch(): {value}")
    lightness = float(match.group(1)) / (100 if match.group(2) else 1)
    return lightness, float(match.group(3)), float(match.group(4))
def hue_gap(a: float, b: float) -> float:
    gap = abs(a - b) % 360
    return min(gap, 360 - gap)
def oklch_css(text: str) -> dict:
    """Read --name-step: oklch(...) custom properties into ramps, accent and status (pairs need JSON)."""
    spec: dict = {"ramps": {}, "status": {}}
    for name, value in re.findall(r"--([\w-]+)\s*:\s*(oklch\([^)]*\))", text):
        step = re.fullmatch(r"(.+?)-(\d{2,3})", name)
        if name == "accent":
            spec["accent"] = value
        elif re.fullmatch(r"(?:status-)?(?:error|danger|warning|success|info)", name):
            spec["status"][name] = value
        elif step:
            spec["ramps"].setdefault(step.group(1), []).append(value)
    return spec
def cmd_oklch(qc, args) -> int:
    text = Path(args.file).read_text(encoding="utf-8")
    spec = oklch_css(text) if Path(args.file).suffix in CSS_LIKE else json.loads(text)
    hits = []
    for name, steps in spec.get("ramps", {}).items():
        hues = [oklch(s)[2] for s in steps if oklch(s)[1] >= 0.02]
        if hues and max(hue_gap(a, b) for a in hues for b in hues) > args.drift:
            hits.append(f"ramp {name}: hue drift over {args.drift:g} deg")
    accent = spec.get("accent")
    for name, value in spec.get("status", {}).items():
        if accent and hue_gap(oklch(value)[2], oklch(accent)[2]) < args.sep:
            hits.append(f"status {name}: within {args.sep:g} deg of the accent hue")
    for fg, bg in spec.get("pairs", []):
        lf, lb = oklch(fg)[0], oklch(bg)[0]
        if (lb > 0.85 and lf >= 0.45) or (lb < 0.25 and lf <= 0.75):
            hits.append(f"pair {fg} on {bg}: lightness gap too small")
    return qc.report("oklch", qc.FAIL if hits else qc.PASS, hits=hits)
def cmd_sidecar(qc, args) -> int:
    raw = Path(args.file).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return qc.report("sidecar", qc.FAIL, hits=["not UTF-8"], warnings=[])
    hits, warnings = [], []
    if args.file.lower().endswith(".vtt") and not text.lstrip("\ufeff").startswith("WEBVTT"):
        hits.append("WebVTT file without a WEBVTT header")
    cues = qc.parse_cues(re.sub(r"(?<![\d:])(\d{2}:\d{2}\.\d{3})", r"00:\1", text))  # WebVTT mm:ss.ttt
    if not cues:
        hits.append("no cues")
    for index, cue in enumerate(cues, 1):
        if cue["end"] <= cue["start"]:
            hits.append(f"cue {index}: end not after start")
        if index > 1 and cue["start"] < cues[index - 2]["start"]:
            hits.append(f"cue {index}: starts before the previous cue")
        if len(cue["lines"]) > args.max_lines:
            hits.append(f"cue {index}: {len(cue['lines'])} lines")
        hits += [f"cue {index}: {len(line)} chars in a line" for line in cue["lines"] if len(line) > args.max_chars]
        duration = cue["end"] - cue["start"]
        chars = sum(len(line) for line in cue["lines"])
        if duration > 0 and chars / duration > args.warn_cps:
            warnings.append(f"cue {index}: {chars / duration:.1f} chars/s")
    return qc.report("sidecar", qc.FAIL if hits else qc.PASS, cues=len(cues), hits=hits, warnings=warnings)
def cmd_thumb(qc, args) -> int:
    spec = json.loads(Path(args.file).read_text(encoding="utf-8"))
    width, height = (int(v) for v in str(spec.get("frame", "1280x720")).split("x"))
    hits = []
    count = len(re.findall(r"\S+", spec.get("headline", "")))
    if not 2 <= count <= 4:
        hits.append(f"headline of {count} words (2-4)")
    box = spec.get("subject")
    if not box:
        hits.append("no focal subject box")
    else:
        share = box["w"] * box["h"] / (width * height)
        if not 0.40 <= share <= 0.60:
            hits.append(f"focal subject fills {share:.0%} (40-60%)")
    if spec.get("people", 0) > 3:
        hits.append(f"{spec['people']} people (0-3)")
    if spec.get("headline_baked"):
        hits.append("headline baked into the generated image; add it as an overlay")
    return qc.report("thumb", qc.FAIL if hits else qc.PASS, hits=hits)
def cmd_pptxlint(qc, args) -> int:
    hits, path = [], Path(args.file)
    if path.suffix == ".pptx":
        with zipfile.ZipFile(path) as deck:
            size = re.search(r'<p:sldSz[^>]*cx="(\d+)"[^>]*cy="(\d+)"', deck.read("ppt/presentation.xml").decode()) \
                if "ppt/presentation.xml" in deck.namelist() else None
            for name in sorted(n for n in deck.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)):
                xml = deck.read(name).decode("utf-8", errors="replace")
                for para in re.findall(r"<a:p>.*?</a:p>|<a:p .*?</a:p>", xml, re.S):
                    if re.match(r"\s*[\u2022\u25cf\u25aa]", html.unescape("".join(re.findall(r"<a:t>([^<]*)</a:t>", para)))):
                        hits.append(f"{name}: typed bullet; use native bullets")
                if size:
                    cx, cy = int(size.group(1)), int(size.group(2))
                    for x, y, w, h in re.findall(r'<a:off x="(-?\d+)" y="(-?\d+)"/>\s*<a:ext cx="(\d+)" cy="(\d+)"', xml):
                        if int(x) < 0 or int(y) < 0 or int(x) + int(w) > cx or int(y) + int(h) > cy:
                            hits.append(f"{name}: shape off the slide canvas")
    else:
        text = path.read_text(encoding="utf-8", errors="replace")
        checks = {
            "hash-hex": r"(?:color|fill|fontFace|line)\w*\s*:\s*['\"]#[0-9a-fA-F]{3,8}['\"]",
            "8-digit-hex": r"['\"]#?[0-9a-fA-F]{8}['\"]",
            "typed-bullet": r"['\"`]\s*[\u2022\u25cf]\s",
            "negative-shadow-offset": r"offset\s*:\s*-\d",
        }
        for name, pattern in checks.items():
            hits += [f"{path}:{line_of(text, m.start())} {name}" for m in re.finditer(pattern, text)]
    return qc.report("pptxlint", qc.FAIL if hits else qc.PASS, hits=hits)
def cmd_harakat(qc, args) -> int:
    import sys
    lint_dir = Path(__file__).resolve().parents[3] / "scripts" / "design_qc_pkg"
    if str(lint_dir) not in sys.path:
        sys.path.insert(0, str(lint_dir))
    import arabic_harakat_lint as lint
    hits = []
    root = Path(args.path)
    files = [root] if root.is_file() else [p for p in root.rglob("*") if p.is_file()]
    for file in files:
        try:
            found = lint.lint_path(file)
        except (OSError, UnicodeDecodeError):
            continue
        hits.extend(f"{file}: {item}" for item in found)
    return qc.report("harakat", qc.FAIL if hits else qc.PASS, hits=hits)
def cmd_arabiccss(qc, args) -> int:
    hits = []
    for file in files_of(args.path, CSS_LIKE):
        text = file.read_text(encoding="utf-8", errors="replace")
        for selector, body, start in rules(text):
            if not AR_SELECTOR.search(selector):
                continue
            if re.search(r"font-style\s*:\s*italic", body, re.I):
                hits.append(f"{file}:{line_of(text, start)} italic on Arabic")
            height = re.search(r"line-height\s*:\s*(\d*\.?\d+)\s*(?:;|$)", body)
            if height and float(height.group(1)) < args.min_line_height:
                hits.append(f"{file}:{line_of(text, start)} line-height {height.group(1)} on Arabic")
            if re.search(r"direction\s*:\s*ltr", body, re.I):
                hits.append(f"{file}:{line_of(text, start)} direction ltr on an Arabic block")
        for match in re.finditer(r"<(\w+)[^>]*\bstyle=['\"][^'\"]*font-style\s*:\s*italic[^>]*>([^<]*)", text, re.I):
            if ARABIC.search(match.group(2)):
                hits.append(f"{file}:{line_of(text, match.start())} italic on Arabic")
        for match in re.finditer(r"<(\w+)[^>]*\bdir=['\"]ltr['\"][^>]*>([^<]*)", text, re.I):
            if ARABIC.search(match.group(2)):
                hits.append(f"{file}:{line_of(text, match.start())} Arabic text inside dir=ltr")
    return qc.report("arabiccss", qc.FAIL if hits else qc.PASS, hits=hits)
def cmd_alprefix(qc, args) -> int:
    hits = []
    for file in files_of(args.path, {".srt", ".vtt", ".txt", ".md", ".html", ".htm", ".json"}):
        pattern = AL_ATTACHED if file.suffix in {".srt", ".vtt"} else AL_LATIN
        for number, line in enumerate(file.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if pattern.search(line):
                hits.append(f"{file}:{number} Arabic article bound to a Latin word")
    return qc.report("alprefix", qc.FAIL if hits else qc.PASS, hits=hits)
def image_size(qc, path: Path) -> tuple[int, int]:
    head = path.read_bytes()[:32]
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", head[16:24])
    stream = next(s for s in qc.ffprobe(str(path))["streams"] if s.get("codec_type") == "video")
    return int(stream["width"]), int(stream["height"])
def cmd_ogimage(qc, args) -> int:
    hits, path = [], Path(args.file)
    if not path.is_file():
        return qc.report("ogimage", qc.FAIL, hits=["no OG image file"])
    width, height = image_size(qc, path)
    if (width, height) != (1200, 630):
        hits.append(f"{width}x{height}, want 1200x630")
    if args.spec:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        count = len(re.findall(r"\S+", spec.get("headline", "")))
        if not 1 <= count <= args.max_words:
            hits.append(f"headline of {count} words (max {args.max_words})")
        floor = math.ceil(min(width, height) * args.ratio * 10) / 10
        if spec.get("size", 0) < floor:
            hits.append(f"headline {spec.get('size', 0)} px under {floor} px")
        if spec.get("fg") and spec.get("bg") and qc.contrast_ratio(spec["fg"], spec["bg"]) < args.contrast:
            hits.append(f"contrast {qc.contrast_ratio(spec['fg'], spec['bg']):.2f} under {args.contrast}")
        if not spec.get("brand_mark", False):
            hits.append("no brand mark")
    return qc.report("ogimage", qc.FAIL if hits else qc.PASS, size=f"{width}x{height}", hits=hits)
EMU_PT = 12700.0
DECK_SLIDE = re.compile(r"ppt/slides/slide(\d+)\.xml$")
def _attr(tag: str, name: str) -> str | None:
    found = re.search(rf'(?<![\w:-]){name}="([^"]*)"', tag)
    return found.group(1) if found else None
def _deck_slides(deck: zipfile.ZipFile) -> list[tuple[int, str]]:
    """Slides in show order (presentation.xml sldIdLst via its rels), else by slideN.xml number."""
    names = set(deck.namelist())
    found = sorted((int(m.group(1)), n) for n in names if (m := DECK_SLIDE.match(n)))
    if not {"ppt/presentation.xml", "ppt/_rels/presentation.xml.rels"} <= names:
        return found
    rels = deck.read("ppt/_rels/presentation.xml.rels").decode("utf-8", errors="replace")
    target = {_attr(t, "Id"): "ppt/" + (_attr(t, "Target") or "").lstrip("/").removeprefix("ppt/")
              for t in re.findall(r"<Relationship\b[^>]*>", rels)}
    pres = deck.read("ppt/presentation.xml").decode("utf-8", errors="replace")
    ordered = [target.get(r) for r in re.findall(r'<p:sldId\b[^>]*\br:id="([^"]+)"', pres)]
    number = dict((n, k) for k, n in found)
    ordered = [(number[n], n) for n in ordered if n in number]
    return ordered or found
ELBOW_LEGS = {  # leg lengths of the preset path as (w, h, adj1, adj2, adj3) -> legs, start to arrow end
    "bentConnector2": lambda w, h, a1, a2, a3: [w, h],
    "bentConnector3": lambda w, h, a1, a2, a3: [w * a1, h, w * (1 - a1)],
    "bentConnector4": lambda w, h, a1, a2, a3: [w * a1, h * a2, w * (1 - a1), h * (1 - a2)],
    "bentConnector5": lambda w, h, a1, a2, a3: [w * a1, h * a2, abs(w * (a3 - a1)), h * (1 - a2), w * (1 - a3)],
}
def _connector_legs(block: str) -> tuple[str, list[float]]:
    """('straight'|'elbow'|preset, legs in pt). Legs come from ext and adj*; rot and flips move the
    path but never change a leg's length, so a 90/270 rotation only swaps which axis it runs on."""
    ext = re.search(r"<a:ext\b([^>]*)/?>", block)
    w = float(_attr(ext.group(1), "cx") or 0) / EMU_PT if ext else 0.0
    h = float(_attr(ext.group(1), "cy") or 0) / EMU_PT if ext else 0.0
    geom = re.search(r'<a:prstGeom\b[^>]*prst="([^"]+)"', block)
    prst = geom.group(1) if geom else "line"
    if prst in ELBOW_LEGS:
        adj = {n: 0.5 for n in ("adj1", "adj2", "adj3")}
        for name, val in re.findall(r'<a:gd\b[^>]*name="(adj\d)"[^>]*fmla="val (-?\d+)"', block):
            adj[name] = int(val) / 100000
        for val, name in re.findall(r'<a:gd\b[^>]*fmla="val (-?\d+)"[^>]*name="(adj\d)"', block):
            adj[name] = int(val) / 100000
        return "elbow", [abs(v) for v in ELBOW_LEGS[prst](w, h, adj["adj1"], adj["adj2"], adj["adj3"])]
    return "straight", [math.hypot(w, h)]
def cmd_cxnglue(qc, args) -> int:
    """Connectors glued at both ends; elbow legs >= --min-leg, elbow final leg >= --min-length,
    straights >= --min-straight (opt-in)."""
    hits = []
    with zipfile.ZipFile(args.file) as deck:
        slides = _deck_slides(deck)
        for position, (_number, name) in enumerate(slides, 1):
            xml = deck.read(name).decode("utf-8", errors="replace")
            for index, block in enumerate(re.findall(r"<p:cxnSp\b.*?</p:cxnSp>", xml, re.S), 1):
                label = html.unescape(_attr(block, "name") or f"connector {index}")
                where = f"slide {position} {label}"
                for end, tag in (("start", "a:stCxn"), ("end", "a:endCxn")):
                    if not re.search(rf"<{tag}\b", block):
                        hits.append(f"{where}: {end} not glued ({tag} missing)")
                kind, legs = _connector_legs(block)
                if kind == "elbow":
                    hits += [f"{where}: elbow leg {i} {leg:.1f} pt (min {args.min_leg:g})"
                             for i, leg in enumerate(legs, 1) if args.min_leg and leg < args.min_leg]
                    if args.min_length and legs[-1] < args.min_length:
                        hits.append(f"{where}: elbow final leg {legs[-1]:.1f} pt (min {args.min_length:g})")
                elif args.min_straight and legs[0] < args.min_straight:
                    hits.append(f"{where}: {legs[0]:.1f} pt long (min {args.min_straight:g})")
    return qc.report("cxnglue", qc.FAIL if hits else qc.PASS, slides=len(slides), hits=hits)
SKIP_PH = {"sldNum", "ftr", "dt", "sldImg"}
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]
def _shape_text(shape) -> str:
    """Paragraph texts of one shape joined by newlines (entities decoded by the XML parser)."""
    paras = []
    for para in shape.iter():
        if _local(para.tag) == "p":
            paras.append("".join(t.text or "" for t in para.iter() if _local(t.tag) == "t"))
    return "\n".join(re.sub(r"[ \t\u00a0]+", " ", p).strip() for p in paras if p.strip())
def _shapes(xml: str) -> list[tuple[str | None, str]]:
    """(placeholder type or None, text) for every p:sp; falls back to a regex read on broken XML."""
    import xml.etree.ElementTree as ET  # nosec B405 - local .pptx parts, no entity expansion beyond XML builtins
    try:
        root = ET.fromstring(xml)  # nosec B314
    except ET.ParseError:
        out = []
        for shape in re.findall(r"<p:sp\b.*?</p:sp>", xml, re.S):
            ph = re.search(r"<p:ph\b([^>]*)", shape)
            kind = None if ph is None else (_attr(ph.group(1), "type") or "body")
            paras = re.findall(r"<a:p\b.*?</a:p>", shape, re.S)
            out.append((kind, "\n".join(html.unescape("".join(re.findall(r"<a:t>([^<]*)</a:t>", x))).strip() for x in paras).strip()))
        return out
    out = []
    for shape in root.iter():
        if _local(shape.tag) != "sp":
            continue
        ph = next((e for e in shape.iter() if _local(e.tag) == "ph"), None)
        kind = None if ph is None else ph.get("type", "body")
        out.append((kind, _shape_text(shape)))
    return out
def _notes_text(xml: str) -> str:
    """Body-placeholder text of a notes slide, entities decoded, one line per paragraph."""
    return "\n".join(t for kind, t in _shapes(xml) if kind == "body" and t).strip()
def _body_text(xml: str) -> str:
    """Slide text without footer, date, slide-number placeholders."""
    return "\n".join(t for kind, t in _shapes(xml) if kind not in SKIP_PH and t).strip()
def _deck_facts(path: str) -> dict:
    """Per-slide (show order) notes, body text, external links, plus the typefaces used, from a .pptx."""
    facts: dict = {"notes": {}, "links": {}, "body": {}, "fonts": set()}
    with zipfile.ZipFile(path) as deck:
        slides = _deck_slides(deck)
        names = set(deck.namelist())
        for position, (number, name) in enumerate(slides, 1):
            xml = deck.read(name).decode("utf-8", errors="replace")
            facts["fonts"].update(re.findall(r'<a:(?:latin|ea|cs)\b[^>]*typeface="([^"]+)"', xml))
            rels_name = f"ppt/slides/_rels/slide{number}.xml.rels"
            rels = deck.read(rels_name).decode("utf-8", errors="replace") if rels_name in names else ""
            links, notes = [], ""
            for tag in re.findall(r"<Relationship\b[^>]*>", rels):
                target, kind = html.unescape(_attr(tag, "Target") or ""), _attr(tag, "Type") or ""
                if kind.endswith("/hyperlink") and _attr(tag, "TargetMode") == "External":
                    links.append(target)
                elif kind.endswith("/notesSlide"):
                    notes_name = "ppt/notesSlides/" + target.rsplit("/", 1)[-1]
                    if notes_name in names:
                        notes = _notes_text(deck.read(notes_name).decode("utf-8", errors="replace"))
            facts["notes"][position], facts["links"][position] = notes, sorted(links)
            facts["body"][position] = _body_text(xml)
    return facts
def _signature(facts: dict, position: int) -> str:
    """Slide identity that survives renumbering: body and notes text with digits removed."""
    return re.sub(r"\d+", "#", facts["body"][position] + "\x00" + facts["notes"][position])
def _slide_pairs(old: dict, new: dict) -> list[tuple[int, int]]:
    """(old, new) positions; by position when counts match, else aligned by signature."""
    a, b = sorted(old["notes"]), sorted(new["notes"])
    if len(a) == len(b):
        return list(zip(a, b))
    import difflib
    sa, sb = [_signature(old, p) for p in a], [_signature(new, p) for p in b]
    pairs = []
    for block in difflib.SequenceMatcher(None, sa, sb, autojunk=False).get_matching_blocks():
        pairs += [(a[block.a + i], b[block.b + i]) for i in range(block.size)]
    return pairs
def cmd_pptxparity(qc, args) -> int:
    """After a re-upload or export: size under the cap, and (with --before) notes, body text, links and fonts unchanged."""
    hits, size = [], Path(args.file).stat().st_size
    limit = args.max_bytes * (1 - args.headroom)
    if size > limit:
        hits.append(f"size {size} bytes above {limit:.0f} ({args.headroom:.0%} headroom under {args.max_bytes})")
    slides = None
    if args.before:
        old, new = _deck_facts(args.before), _deck_facts(args.file)
        slides = len(new["notes"])
        if len(old["notes"]) != slides:
            hits.append(f"slide count {len(old['notes'])} -> {slides}")
        pairs = _slide_pairs(old, new)
        if len(old["notes"]) != slides:
            hits += [f"old slide {p}: no match in new deck" for p in sorted(set(old["notes"]) - {o for o, _ in pairs})]
            hits += [f"new slide {p}: no match in old deck" for p in sorted(set(new["notes"]) - {n for _, n in pairs})]
        for was, now in pairs:
            if now in args.allow:
                continue
            tag = f"slide {now}" if was == now else f"slide {now} (was {was})"
            if old["notes"][was] != new["notes"][now]:
                hits.append(f"{tag}: speaker notes changed")
            if old["body"][was] != new["body"][now]:
                hits.append(f"{tag}: body text changed")
            if old["links"][was] != new["links"][now]:
                hits.append(f"{tag}: hyperlinks changed {old['links'][was]} -> {new['links'][now]}")
        hits += [f"typeface removed: {f}" for f in sorted(old["fonts"] - new["fonts"])]
        hits += [f"typeface added: {f}" for f in sorted(new["fonts"] - old["fonts"])]
    return qc.report("pptxparity", qc.FAIL if hits else qc.PASS, size=size, slides=slides, hits=hits)
def _box(item: dict) -> tuple[float, float, float, float]:
    return float(item["x"]), float(item["y"]), float(item["w"]), float(item["h"])
def _pad_rows(entry: dict, default: dict, sym: float | None) -> tuple[list[str], dict]:
    ox, oy, ow, oh = _box(entry["outer"])
    ix, iy, iw, ih = _box(entry["inner"])
    got = {"l": ix - ox, "r": (ox + ow) - (ix + iw), "t": iy - oy, "b": (oy + oh) - (iy + ih)}
    floor = {**default, **entry.get("min", {})}
    hits = [f"{entry['id']}: padding {side} {got[side]:.1f} below {floor[side]:g}" for side in "lrtb" if got[side] < floor[side]]
    tol = entry.get("sym", sym)
    if tol is not None:
        hits += [f"{entry['id']}: padding {a}/{b} {got[a]:.1f} vs {got[b]:.1f} not within {tol:g}"
                 for a, b in ("lr", "tb") if abs(got[a] - got[b]) > tol]
    return hits, {k: round(v, 1) for k, v in got.items()}
def cmd_deckgap(qc, args) -> int:
    """Spacing contracts on measured (rendered ink) boxes: container padding, gaps, whole gap chains."""
    data = json.loads(Path(args.file).read_text(encoding="utf-8"))
    default = dict(zip("lrtb", (float(v) for v in args.pad.split(","))))
    hits, table = [], []
    for entry in data.get("pads", []):
        found, got = _pad_rows(entry, default, args.sym)
        hits += found
        table.append({"id": entry["id"], "padding": got})
    for entry in data.get("gaps", []):
        hits += _gap_rows(entry, entry["a"], entry["b"], entry.get("min", args.min_gap), table, entry["id"])
    for chain in data.get("chains", []):
        boxes = chain["boxes"]
        for before, after in zip(boxes, boxes[1:]):
            hits += _gap_rows(chain, before, after, chain.get("min", args.min_gap), table, f"{chain['id']}:{before['id']}>{after['id']}")
    if not table:
        raise qc.Skip("no pads, gaps or chains in the measurement file")
    return qc.report("deckgap", qc.FAIL if hits else qc.PASS, hits=hits, table=table)
def _gap_rows(entry: dict, first: dict, second: dict, floor: float, table: list, label: str) -> list[str]:
    axis = entry.get("axis", "y")
    ax, ay, aw, ah = _box(first)
    bx, by, bw, bh = _box(second)
    gap = (by - (ay + ah)) if axis == "y" else (bx - (ax + aw))
    table.append({"id": label, "gap": round(gap, 1)})
    return [f"{label}: gap {gap:.1f} below {floor:g}"] if gap < floor else []
def _pixels(qc, path: str) -> tuple[int, int, bytes]:
    stream = qc.video_stream(qc.ffprobe(path))
    width, height = int(stream["width"]), int(stream["height"])
    return width, height, qc.decode_raw(path, ["-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24"])
def _changed_share(a: bytes, b: bytes, width: int, chan: int) -> float:
    row, over = width * 3, 0
    for start in range(0, len(a), row):
        left, right = a[start:start + row], b[start:start + row]
        if left == right:
            continue
        for i in range(0, row, 3):
            if abs(left[i] - right[i]) + abs(left[i + 1] - right[i + 1]) + abs(left[i + 2] - right[i + 2]) > chan:
                over += 1
    return 100.0 * over / (len(a) // 3)
def cmd_slidediff(qc, args) -> int:
    """Per-slide PNG diff between two rounds: only the slides listed in --expect may change."""
    before, after = {p.name: p for p in Path(args.before).glob("*.png")}, {p.name: p for p in Path(args.after).glob("*.png")}
    hits, changed = [f"{n}: missing from {side}" for side, a, b in (("after", before, after), ("before", after, before))
                     for n in sorted(set(a) - set(b))], {}
    for name in sorted(set(before) & set(after)):
        w1, h1, a = _pixels(qc, str(before[name]))
        w2, h2, b = _pixels(qc, str(after[name]))
        share = 100.0 if (w1, h1) != (w2, h2) else _changed_share(a, b, w1, args.chan)
        if share > args.min_pct:
            changed[name] = round(share, 3)
    expect = {e if e.endswith(".png") else f"{e}.png" for e in args.expect}
    hits += [f"{n}: changed {share}% of pixels, not expected" for n, share in changed.items() if n not in expect]
    hits += [f"{n}: expected to change but did not" for n in sorted(expect - set(changed)) if n in after]
    return qc.report("slidediff", qc.FAIL if hits else qc.PASS, compared=len(set(before) & set(after)), changed=changed, hits=hits)
def _load_web_and_media_qc():
    import importlib.util
    path = Path(__file__).resolve().parent / "web_and_media_qc.py"
    spec = importlib.util.spec_from_file_location("web_and_media_qc", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"missing {path}")
    mod = importlib.util.module_from_spec(spec)
    prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        if prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = prev
        raise
    return mod
def cmd_mirrorgate(qc, args) -> int:
    wm = _load_web_and_media_qc()
    routes = tuple(args.route) if args.route else ("/", "/docs", "/llms.txt")
    hits = wm.purge_and_verify_static_mirrors(
        Path(args.build_dir),
        mirror_subdir=args.mirror_subdir,
        required_routes=routes,
        site_url=getattr(args, "site_url", None),
    )
    return qc.report("mirrorgate", qc.FAIL if hits else qc.PASS, hits=hits)
def cmd_directivescan(qc, args) -> int:
    wm = _load_web_and_media_qc()
    hits = wm.scan_built_html_directives(Path(args.build_dir))
    return qc.report("directivescan", qc.FAIL if hits else qc.PASS, hits=hits)
def cmd_axebarrier(qc, args) -> int:
    wm = _load_web_and_media_qc()
    if args.print_js:
        print(wm.SETTLED_THEME_AXE_BARRIER_JS)
        return qc.PASS
    if not args.target:
        return qc.report("axebarrier", qc.USAGE, hits=["pass a test file path or --print-js"])
    src = Path(args.target).read_text(encoding="utf-8", errors="replace")
    hits = wm.validate_settled_theme_axe_test(src)
    return qc.report("axebarrier", qc.FAIL if hits else qc.PASS, hits=hits)
def cmd_uistates(qc, args) -> int:
    hits = _load_web_and_media_qc().audit_ui_state_coverage(Path(args.target))
    return qc.report("uistates", qc.FAIL if hits else qc.PASS, hits=hits)
# Wave-9 clean-room 63-rule P0..P3 anti-slop, resilience & firewall registry (zero copied upstream source).
_SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", ".chaos-engine-state"})
_LVL = {"P0": "error", "P1": "error", "P2": "warning", "P3": "note"}
_TOKEN_LINE = re.compile(r"(--[a-zA-Z][\w-]*)\s*[:|]\s*`?([^`|;\n]+?)`?(?:\s*(?:[;|]|$))")
_PAGE_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SLOP_RULES: tuple[tuple[str, str, str, str | None], ...] = (
    # P0 (8): CVE/license firewall & critical blockers
    ("mcp-raw-exec", "P0", "Unsanitized exec/execute_blender_code MCP passthrough (CVE-2026-10688)", r"\bexecute_blender_code\b|\bexec\s*\(\s*(?:req|cmd|code|payload|params)\b"),
    ("mcp-blender-port", "P0", "Hardcoded Blender MCP TCP port 9876 exposure", r"(?:localhost|127\.0\.0\.1|0\.0\.0\.0|:)\s*:?\s*9876\b"),
    ("lottie-expressions", "P0", "Lottie loader missing rendererSettings runExpressions: false", None),
    ("gsap-import", "P0", "Non-OSI GSAP import or CDN bundle forbidden in MIT/Apache repos", r"(?:from|require\()\s*['\"]gsap['\"/]|cdn[^\s'\"]*gsap"),
    ("csp-dev-variant", "P0", "Dev-server variant preview missing production/CSP guard", None),
    ("zoom-lock", "P0", "Viewport zoom disabled (user-scalable=no or maximum-scale=1)", r"user-scalable\s*=\s*(?:no|0)|maximum-scale\s*=\s*1(?:\.0+)?\b"),
    ("eval-dynamic", "P0", "Dynamic eval/new Function sink in UI code", r"\beval\s*\(|\bnew\s+Function\s*\("),
    ("danger-html", "P0", "Unescaped HTML injection sink (dangerouslySetInnerHTML/innerHTML)", r"\bdangerouslySetInnerHTML\b|\.innerHTML\s*="),
    # P1 (17): 5 production resilience rules + WCAG floor a11y
    ("reflow-heading-nowrap", "P1", "Heading blocks natural text reflow via nowrap/truncate", r"<h[1-6]\b[^>]*\b(?:whitespace-nowrap|truncate)\b"),
    ("zoom-200-fixed-clip", "P1", "overflow:hidden with fixed px height clips text at 200% zoom", None),
    ("chip-overflow-inoperable", "P1", "+n chip disclosure on non-interactive element", r"<(?:span|div|p)\b(?![^>]*(?:\brole=['\"]button['\"]|\btabindex=))[^>]*>\s*\+\d+\s*</(?:span|div|p)>"),
    ("badge-color-only", "P1", "Empty badge/status dot conveys state by color alone", r"<(?:span|div|i)\b(?![^>]*(?:\baria-label=|\baria-hidden=['\"]true['\"]))[^>]*\bclass=['\"][^'\"]*\b(?:badge|status|dot)\b[^'\"]*['\"][^>]*>\s*</(?:span|div|i)>"),
    ("motion-cancel-trap", "P1", "Animation end listener without cancel fallback or 0s duration", None),
    ("positive-tabindex", "P1", "Positive tabindex disrupts natural focus order", r"\btabindex\s*=\s*['\"]?\s*[1-9]"),
    ("outline-none-no-ring", "P1", "outline:none/0 without :focus-visible replacement", None),
    ("img-missing-alt", "P1", "<img> missing alt attribute", r"<img\b(?![^>]*\balt=)"),
    ("div-onclick", "P1", "Clickable div/span missing role or tabindex", r"<(?:div|span)\b(?![^>]*(?:\brole=|\btabindex=))[^>]*\bonclick="),
    ("aria-hidden-focus", "P1", "aria-hidden=true combined with focusable control", r"aria-hidden\s*=\s*['\"]true['\"][^>]*(?:tabindex=['\"]0|href=)"),
    ("reduced-motion-zero-s", "P1", "prefers-reduced-motion sets 0s instead of 0.01ms", r"prefers-reduced-motion[^}]*\b0s\b"),
    ("missing-lang-attr", "P1", "<html> root missing lang attribute", r"<html\b(?![^>]*\blang=)"),
    ("arabic-italic", "P1", "Italic styling applied to Arabic/RTL selector", None),
    ("arabic-ltr-dir", "P1", "Arabic text wrapped in dir=ltr", r"<[a-z]+\b[^>]*\bdir=['\"]ltr['\"][^>]*>[^<]*[\u0600-\u06FF]"),
    ("autoplay-unpaused", "P1", "Autoplay media missing muted or controls attribute", r"<(?:video|audio)\b(?![^>]*(?:\bmuted\b|\bcontrols\b))[^>]*\bautoplay\b"),
    ("low-line-height-body", "P1", "line-height below 1.3 floor", r"\bline-height\s*:\s*(?:0(?:\.\d+)?|1(?:\.[0-2]\d*)?)\s*(?:;|}|$)"),
    ("font-size-sub-12", "P1", "font-size below 12px readability floor", r"\bfont-size\s*:\s*(?:[0-9]|1[01])(?:\.\d+)?px\b"),
    # P2 (22): anti-slop visual tells & token discipline
    ("purple-blue-gradient", "P2", "Generic purple-to-blue gradient tell", r"(?:from|to|via)-(?:purple|violet|indigo)-\d{2,3}[^\n\"']*(?:blue|cyan|sky)-\d{2,3}|linear-gradient\([^)]*(?:purple|violet|indigo|#7c3aed|#8b5cf6|#6366f1)[^)]*(?:blue|cyan|#3b82f6|#06b6d4)"),
    ("gradient-text", "P2", "Decorative background-clip:text gradient fill", r"background-clip\s*:\s*text|bg-clip-text"),
    ("nested-card-border", "P2", "Card-in-card nested border layout tell", r"class=['\"][^'\"]*\bcard\b[^'\"]*['\"][^>]*>\s*<(?:div|section|article)\b[^>]*\bcard\b"),
    ("inter-only-stack", "P2", "Sole Inter default typeface declaration", r"font-family\s*:\s*['\"]?Inter['\"]?\s*(?:;|}|$)"),
    ("system-font-hero", "P2", "Hero heading uses bare Arial/Helvetica/system-ui default", r"<h1\b[^>]*font-family\s*:\s*['\"]?(?:Arial|Helvetica|system-ui)['\"]?"),
    ("primitive-hue-token", "P2", "Raw palette hue token in component file", PRIMITIVE_USE.pattern),
    ("p3-no-srgb-fallback", "P2", "display-p3 colour missing preceding sRGB fallback", None),
    ("transition-all", "P2", "transition:all animates layout/paint properties blindly", r"transition(?:-property)?\s*:\s*all\b"),
    ("ease-in-ui", "P2", "ease-in timing makes UI feel sluggish", r"(?:transition|animation)(?:-timing-function)?\s*:[^;}]*\bease-in\b(?!-)"),
    ("hover-scale-bump", "P2", "Hover scale bounce causes sibling jitter", r"\bhover:scale-(?:10[1-9]|1[1-9]\d)\b"),
    ("pulse-loop-bg", "P2", "Decorative infinite pulse/bounce loop", r"\banimate-(?:pulse|bounce)\b"),
    ("colored-drop-glow", "P2", "Large zero-offset neon drop glow shadow", r"box-shadow\s*:\s*0(?:px)?\s+0(?:px)?\s+(?:1[2-9]|[2-9]\d|\d{3,})px\s+[^;]*(?:#|rgba?\(|hsla?\(|oklch\()"),
    ("tracked-all-caps", "P2", "Tracked all-caps default label style", r"\buppercase\b[^\"'`]{0,40}\btracking-widest\b|\btracking-widest\b[^\"'`]{0,40}\buppercase\b"),
    ("eyebrow-over-heading", "P2", "Repeated eyebrow micro-label over heading", r"\beyebrow\b|data-eyebrow"),
    ("glass-blur-overload", "P2", "Heavy backdrop blur glassmorphism surface", r"\bbackdrop-blur-(?:2xl|3xl)\b|backdrop-filter\s*:\s*blur\(\s*(?:2[4-9]|[3-9]\d|\d{3,})px"),
    ("grey-on-color", "P2", "Muted grey text on tinted/coloured surface", r"\btext-(?:gray|slate|zinc|neutral)-[456]00\b[^\"'`]{0,40}\bbg-(?:blue|indigo|purple|violet|emerald|teal|rose|amber|red|green)-[5-9]00\b"),
    ("arbitrary-magic-px", "P2", "Arbitrary off-grid Tailwind px spacing", r"\b(?:p|px|py|m|mx|my|gap)-\[(?:[1-35-79]|1[013-57-9]|2[1-35-79])px\]"),
    ("physical-rtl-prop", "P2", "Physical left/right property instead of logical CSS", r"\b(?:margin|padding|border)-(?:left|right)\s*:"),
    ("vh-fixed-shell", "P2", "Fixed 100vh without dvh/min-height mobile trap", r"\bheight\s*:\s*100vh\b"),
    ("important-override", "P2", "!important specificity override", r"!important\b"),
    ("z-index-arms-race", "P2", "z-index >= 999 stacking arms race", r"\bz-index\s*:\s*(?:999\d*|\d{4,})\b"),
    ("font-display-missing", "P2", "@font-face declaration missing font-display", None),
    # P3 (16): polish, copy, telemetry & asset hygiene
    ("emoji-ui-icon", "P3", "Unicode emoji/pictograph used as UI icon", r"[\U0001F300-\U0001FAFF\u2600-\u27BF]"),
    ("ui-exclamation", "P3", "Exclamation mark in UI button or heading copy", r"<(?:button|h[1-6])\b[^>]*>[^<]*![^<]*</(?:button|h[1-6])>"),
    ("lorem-placeholder", "P3", "Lorem ipsum placeholder text shipped", r"\blorem\s+ipsum\b"),
    ("console-log-left", "P3", "Stray console.log left in UI source", r"\bconsole\.log\s*\("),
    ("todo-fixme-ui", "P3", "TODO/FIXME/HACK marker left in UI file", r"\b(?:TODO|FIXME|HACK)\b"),
    ("inline-style-color", "P3", "Hardcoded inline style hex colour", r"\bstyle=['\"][^'\"]*\bcolor\s*:\s*#[0-9a-fA-F]{3,8}\b"),
    ("missing-img-dims", "P3", "<img> missing explicit width or height (CLS risk)", r"<img\b(?![^>]*\bwidth=)|<img\b(?![^>]*\bheight=)"),
    ("eager-below-fold", "P3", "<img> missing loading=lazy attribute", r"<img\b(?![^>]*\bloading=['\"]lazy['\"])"),
    ("missing-target-rel", "P3", "target=_blank link missing rel=noopener", r"\btarget=['\"]_blank['\"](?![^>]*\brel=['\"][^'\"]*noopener)"),
    ("hash-dead-link", "P3", "Dead href='#' anchor action", r"<a\b[^>]*\bhref=['\"]#['\"]"),
    ("btn-missing-type", "P3", "<button> missing explicit type attribute", r"<button\b(?![^>]*\btype=)"),
    ("long-ui-duration", "P3", "UI transition/animation duration >= 500ms", r"(?:transition|animation)(?:-duration)?\s*:[^;}]*\b(?:[5-9]\d{2}|\d{4,})ms|(?:transition|animation)(?:-duration)?\s*:[^;}]*\b(?:0?\.[5-9]\d*|[1-9]\d*(?:\.\d+)?)s\b"),
    ("raw-hex-in-comp", "P3", "Raw hex colour literal in component file", r"\b(?:color|background(?:-color)?|border(?:-color)?|fill|stroke)\s*:\s*#[0-9a-fA-F]{3,8}\b"),
    ("unscoped-star-reset", "P3", "Unscoped universal * selector rule", r"(?:^|\n)\s*\*\s*\{"),
    ("pixel-outline-img", "P3", "Heavy blur > 20px or image-rendering:auto", r"filter\s*:\s*blur\(\s*(?:2[1-9]|[3-9]\d|\d{3,})px\)|image-rendering\s*:\s*auto\b"),
    ("telemetry-ping-beacon", "P3", "Version-ping or sendBeacon telemetry violates zero-telemetry", r"\bsendBeacon\s*\(|\bversion[_-]ping\b"),
)
_SLOP_INDEX = {rid: (pri, desc) for rid, pri, desc, _ in SLOP_RULES}
_SLOP_COMPILED = [(rid, pri, desc, re.compile(pat, re.I)) for rid, pri, desc, pat in SLOP_RULES if pat]
_TOKEN_SKIP_RULES = frozenset({"primitive-hue-token", "raw-hex-in-comp"})
def _mask_allowed(text: str) -> str:
    return "\n".join(" " * len(ln) if "design-qc: allow" in ln else ln for ln in text.splitlines())
def _parse_md_tokens(path: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
        for key, val in _TOKEN_LINE.findall(ln):
            found[key.strip()] = val.strip()
    return found
def resolve_design_tokens(design_root: Path, page: str | None = None) -> dict:
    """Resolve PRODUCT.md + hierarchical DESIGN.md/MASTER.md -> pages/<slug>.md tokens."""
    root = design_root.resolve()
    sources: list[str] = []
    tokens: dict[str, str] = {}
    for rel in ("DESIGN.md", "design-system/MASTER.md"):
        cand = root / rel
        if cand.is_file() and cand.resolve().is_relative_to(root):
            tokens.update(_parse_md_tokens(cand))
            sources.append(rel)
            break
    overrides: list[str] = []
    if page is not None:
        if not _PAGE_SLUG.fullmatch(page) or ".." in page:
            raise ValueError(f"invalid page slug: {page!r}")
        for rel in (f"design-system/pages/{page}.md", f"pages/{page}.md"):
            cand = root / rel
            if cand.is_file():
                if not cand.resolve().is_relative_to(root):
                    raise ValueError(f"page override escapes design root: {rel}")
                page_toks = _parse_md_tokens(cand)
                overrides = sorted(k for k in page_toks if tokens.get(k) != page_toks[k])
                tokens.update(page_toks)
                sources.append(rel)
                break
    return {"sources": sources, "tokens": tokens, "overrides": overrides, "product_context": (root / "PRODUCT.md").is_file()}
def _detect_files(target: str) -> list[Path]:
    base = Path(target)
    if base.is_file():
        return [base]
    if not base.is_dir():
        raise ValueError(f"path not found: {target}")
    exts = CSS_LIKE | {".js", ".ts", ".mjs", ".cjs"}
    return sorted(p for p in base.rglob("*") if p.is_file() and p.suffix in exts and not (_SKIP_DIRS & set(p.relative_to(base).parts)))
def _rel_uri(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return path.name
def scan_slop(target: str) -> list[dict]:
    """Scan CSS/HTML/JS/TS files against the exact 63 clean-room P0..P3 rules."""
    base = Path(target).resolve()
    root_dir = base.parent if base.is_file() else base
    hits: list[dict] = []
    def emit(file: Path, line: int, rid: str) -> None:
        pri, desc = _SLOP_INDEX[rid]
        hits.append({"ruleId": rid, "priority": pri, "level": _LVL[pri], "message": desc, "file": _rel_uri(file, root_dir), "line": line})
    for file in _detect_files(target):
        raw = file.read_text(encoding="utf-8", errors="replace")
        masked = _mask_allowed(raw)
        is_token_file = bool(re.search(r"token|theme|palette", file.name, re.I))
        for rid, _pri, _desc, rx in _SLOP_COMPILED:
            if is_token_file and rid in _TOKEN_SKIP_RULES:
                continue
            for m in rx.finditer(masked):
                emit(file, line_of(masked, m.start()), rid)
        # Block/file-scoped rules (zero-ReDoS)
        lm = re.search(r"loadAnimation\s*\(|@remotion/lottie", masked)
        if lm and not re.search(r"runExpressions\s*:\s*false", masked):
            emit(file, line_of(masked, lm.start()), "lottie-expressions")
        vm = re.search(r"__variant_preview|variant-preview|dev-variant-overlay", masked, re.I)
        if vm and not re.search(r"NODE_ENV|production|import\.meta\.env\.DEV|Content-Security-Policy|\bCSP\b", masked):
            emit(file, line_of(masked, vm.start()), "csp-dev-variant")
        z0 = re.search(r"(?:animation|transition)-duration\s*:\s*0s\b", masked, re.I)
        if z0:
            emit(file, line_of(masked, z0.start()), "motion-cancel-trap")
        ev = re.search(r"addEventListener\(\s*['\"](?:animation|transition)end['\"]", masked)
        if ev and not re.search(r"(?:animation|transition)cancel", masked):
            emit(file, line_of(masked, ev.start()), "motion-cancel-trap")
        om = re.search(r"\boutline\s*:\s*(?:none|0)\b", masked, re.I)
        if om and ":focus-visible" not in masked:
            emit(file, line_of(masked, om.start()), "outline-none-no-ring")
        for sel, body, start in rules(masked):
            ln = line_of(masked, start)
            if re.search(r"\bh[1-6]\b", sel, re.I) and re.search(r"white-space\s*:\s*nowrap|text-overflow\s*:\s*ellipsis", body, re.I):
                emit(file, ln, "reflow-heading-nowrap")
            if re.search(r"overflow\s*:\s*hidden", body, re.I) and re.search(r"(?:max-)?height\s*:\s*\d+(?:\.\d+)?px", body, re.I):
                emit(file, ln, "zoom-200-fixed-clip")
            if AR_SELECTOR.search(sel) and re.search(r"font-style\s*:\s*italic", body, re.I):
                emit(file, ln, "arabic-italic")
            if "@font-face" in sel.lower() and "font-display" not in body.lower():
                emit(file, ln, "font-display-missing")
            if "display-p3" in body.lower():
                seen: set[str] = set()
                for d in re.finditer(r"([a-z-]+)\s*:\s*([^;]+)", body, re.I):
                    prop, val = d.group(1).lower(), d.group(2).lower()
                    if "display-p3" in val and prop not in seen:
                        emit(file, line_of(masked, start + d.start()), "p3-no-srgb-fallback")
                    elif "display-p3" not in val:
                        seen.add(prop)
    return hits
def build_sarif(hits: list[dict], design_ctx: dict | None = None) -> dict:
    """Build SARIF 2.1.0 payload containing all 63 distinct rule descriptors."""
    from pathlib import Path as _P
    _root = _P(__file__).resolve().parents[3]
    for _cand in (_root / "harness", _root):
        if (_cand / "runtime").is_dir() and str(_cand) not in sys.path:
            sys.path.insert(0, str(_cand))
    from runtime.sarif_junit import emit_sarif
    base = emit_sarif(
        ({"rule_id": h["ruleId"], "level": h["level"], "message": f"{h['priority']}: {h['message']}", "path": h["file"], "line": h["line"]} for h in hits),
        tool_name="chaos-engine-surface-qc",
        version="1.0.0",
    )
    run = base["runs"][0]
    run["tool"]["driver"]["rules"] = [
        {"id": rid, "shortDescription": {"text": desc}, "defaultConfiguration": {"level": _LVL[pri]}, "properties": {"priority": pri}}
        for rid, pri, desc, _ in SLOP_RULES
    ]
    for res, h in zip(run["results"], hits):
        res["properties"] = {"priority": h["priority"]}
    run["properties"] = {"ruleCount": len(SLOP_RULES), **({"designContext": design_ctx} if design_ctx is not None else {})}
    return base
def format_annotations(hits: list[dict]) -> str:
    cmd = {"error": "error", "warning": "warning", "note": "notice"}
    return "\n".join(f"::{cmd[h['level']]} file={h['file']},line={h['line']},title={h['ruleId']}::{h['priority']} {h['message']}" for h in hits)
def cmd_detect(qc, args) -> int:
    hits = scan_slop(args.path)
    design_ctx = resolve_design_tokens(Path(args.design_root), args.page) if args.design_root else None
    fail_set = set() if args.fail_on.lower() == "none" else {p.strip().upper() for p in args.fail_on.split(",") if p.strip()}
    failed = any(h["priority"] in fail_set for h in hits)
    if args.sarif:
        print(json.dumps(build_sarif(hits, design_ctx), sort_keys=False))
        return qc.FAIL if failed else qc.PASS
    if args.annotations:
        text = format_annotations(hits)
        if text:
            print(text)
        return qc.FAIL if failed else qc.PASS
    return qc.report("detect", qc.FAIL if failed else qc.PASS, ruleCount=len(SLOP_RULES), designContext=design_ctx, hits=hits)
def register(add, qc) -> None:
    """Add the surface subcommands to design_qc's parser."""
    def bind(func):
        return lambda args: func(qc, args)
    p = add("spacing", bind(cmd_spacing), "margin/padding/gap px values off the spacing scale")
    p.add_argument("path")
    p.add_argument("--scale", default="4,8,16,24,32,48,64")
    p = add("tokens", bind(cmd_tokens), "primitive colour tokens used in component files")
    p.add_argument("path")
    p = add("a11yscan", bind(cmd_a11yscan), "positive tabindex, zoom lock, transition: all, ease-in, long UI motion")
    p.add_argument("path")
    p.add_argument("--max-ms", type=float, default=300.0)
    p = add("p3fallback", bind(cmd_p3fallback), "display-p3 colour without an sRGB value first")
    p.add_argument("path")
    p = add("oklch", bind(cmd_oklch), "OKLCH ramps, status-vs-accent hue gap, lightness pairs; CSS custom properties or JSON")
    p.add_argument("file")
    p.add_argument("--drift", type=float, default=10.0)
    p.add_argument("--sep", type=float, default=15.0)
    p = add("sidecar", bind(cmd_sidecar), "sidecar caption file: UTF-8, WEBVTT header, order, lines; CPS warns")
    p.add_argument("file")
    p.add_argument("--max-lines", type=int, default=2)
    p.add_argument("--max-chars", type=int, default=42)
    p.add_argument("--warn-cps", type=float, default=20.0)
    p = add("thumb", bind(cmd_thumb), "thumbnail spec: 2-4 word overlay headline, subject 40-60%%, 0-3 people")
    p.add_argument("file")
    p = add("pptxlint", bind(cmd_pptxlint), "pptxgenjs source or .pptx: hex, bullets, shadow offset, off-canvas")
    p.add_argument("file")
    p = add("harakat", bind(cmd_harakat), "Arabic harakat split from the base letter by markup")
    p.add_argument("path")
    p = add("arabiccss", bind(cmd_arabiccss), "Arabic CSS: no italic, line-height floor, no ltr block")
    p.add_argument("path")
    p.add_argument("--min-line-height", type=float, default=1.3)
    p = add("alprefix", bind(cmd_alprefix), "Arabic article (al-, bil-, lil-) bound to a Latin word in web/UI copy; captions accept the L02 form")
    p.add_argument("path")
    p = add("ogimage", bind(cmd_ogimage), "OG image exists at 1200x630; headline words, size and contrast")
    p.add_argument("file")
    p.add_argument("--spec")
    p.add_argument("--max-words", type=int, default=6)
    p.add_argument("--ratio", type=float, default=0.026)
    p.add_argument("--contrast", type=float, default=4.5)
    p = add("cxnglue", bind(cmd_cxnglue), ".pptx connectors glued at both ends (stCxn, endCxn) and long enough")
    p.add_argument("file")
    p.add_argument("--min-length", type=float, default=0.0, help="stricter floor for the elbow final (arrow) leg in pt, e.g. 36 (opt-in)")
    p.add_argument("--min-leg", type=float, default=10.0, help="shortest elbow leg of any kind in pt (0 disables)")
    p.add_argument("--min-straight", type=float, default=0.0, help="shortest straight connector in pt (opt-in)")
    p = add("pptxparity", bind(cmd_pptxparity), ".pptx export size under the cap; with --before: notes, links, typefaces unchanged")
    p.add_argument("file")
    p.add_argument("--before", help="the previous round's .pptx")
    p.add_argument("--max-bytes", type=int, default=10 * 1024 * 1024)
    p.add_argument("--headroom", type=float, default=0.05)
    p.add_argument("--allow", type=int, action="append", default=[], help="new slide number whose notes, body text or links may change")
    p = add("deckgap", bind(cmd_deckgap), "measured boxes JSON: container padding, gaps and gap chains")
    p.add_argument("file")
    p.add_argument("--pad", default="12,12,7,7", help="minimum padding l,r,t,b in pt")
    p.add_argument("--sym", type=float, default=None, help="opposite paddings may differ by at most this")
    p.add_argument("--min-gap", type=float, default=6.0)
    p = add("slidediff", bind(cmd_slidediff), "per-slide PNG diff between rounds; unexpected changes fail")
    p.add_argument("before")
    p.add_argument("after")
    p.add_argument("--expect", action="append", default=[], help="slide file (stem or name) that must change")
    p.add_argument("--chan", type=int, default=30, help="summed RGB difference that counts as a changed pixel")
    p.add_argument("--min-pct", type=float, default=0.02, help="percent of changed pixels that counts as a changed slide")
    p = add("mirrorgate", bind(cmd_mirrorgate), "purge orphaned static mirrors and verify required built routes")
    p.add_argument("build_dir")
    p.add_argument("--mirror-subdir", default="md")
    p.add_argument("--route", action="append", default=[])
    p.add_argument("--site-url", default=None)
    p = add("directivescan", bind(cmd_directivescan), "scan built HTML prose for unparsed directives or leaked MDX ESM")
    p.add_argument("build_dir")
    p = add("axebarrier", bind(cmd_axebarrier), "validate Playwright axe-core test settled-theme barrier or print JS")
    p.add_argument("target", nargs="?")
    p.add_argument("--print-js", action="store_true")
    p = add("uistates", bind(cmd_uistates), "verify 8-state UI coverage")
    p.add_argument("target")
    p = add("detect", bind(cmd_detect), "63-rule clean-room P0..P3 anti-slop/resilience/firewall gate (SARIF 2.1.0)")
    p.add_argument("path")
    p.add_argument("--sarif", action="store_true")
    p.add_argument("--annotations", action="store_true")
    p.add_argument("--design-root", default=None)
    p.add_argument("--page", default=None)
    p.add_argument("--fail-on", default="P0,P1,P2,P3")
class _StandaloneQC:
    PASS, FAIL, USAGE = 0, 1, 2
    @staticmethod
    def report(check: str, code: int, **details: object) -> int:
        status = {0: "pass", 1: "fail", 2: "error"}[code]
        print(json.dumps({"check": check, "status": status, **details}, sort_keys=True))
        return code
if __name__ == "__main__":
    import argparse
    _p = argparse.ArgumentParser(description="surface_qc standalone CLI")
    _sub = _p.add_subparsers(dest="command", required=True)
    def _add(name: str, fn, help_text: str):
        sp = _sub.add_parser(name, help=help_text)
        sp.set_defaults(func=fn)
        return sp
    register(_add, _StandaloneQC)
    _args = _p.parse_args()
    raise SystemExit(_args.func(_args))
