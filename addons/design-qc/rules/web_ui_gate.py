"""L66: web pre-publish - overflow/clip, FE crush, nav overlap, bidi OG, WCAG."""
from __future__ import annotations
import hashlib, math, re
from pathlib import Path
from typing import Any
_AR = re.compile(r"[\u0621-\u063A\u0641-\u064A]")
_LA = re.compile(r"[A-Za-z]{2,}")
_BAD_TOK = re.compile(r"(?<![A-Za-z0-9-])automa-test(?![A-Za-z0-9-])|ShaftHQ/SHAFT_ENGINE/main/chaos-engine", re.I)
def _bidi_isolated(s: str) -> bool:
    stack: list[int] = []
    outside: list[str] = []
    saw_iso = False
    for i, ch in enumerate(s):
        if ch in "\u2066\u2067\u2068":
            stack.append(i + 1)
        elif ch == "\u2069":
            if not stack: return False
            seg = s[stack.pop():i]
            if not (_AR.search(seg) or _LA.search(seg)): return False
            saw_iso = True
        elif not stack:
            outside.append(ch)
    if stack or not saw_iso: return False
    out = "".join(outside)
    return not (_AR.search(out) and _LA.search(out))
def _bbox(o: Any) -> dict[str, float] | None:
    if not isinstance(o, dict): return None
    try:
        vals = (o.get("x", 0), o.get("y", 0), o.get("w") if o.get("w") is not None else o.get("width", 0), o.get("h") if o.get("h") is not None else o.get("height", 0))
        if any(isinstance(v, bool) for v in vals): return None
        x, y, w, h = (float(v) for v in vals)
        if not all(math.isfinite(v) for v in (x, y, w, h)) or w < 0 or h < 0: return None
        return {"x": x, "y": y, "w": w, "h": h}
    except (TypeError, ValueError):
        return None
def _inside(i: dict[str, float], o: dict[str, float], *, tol: float = 1.0) -> bool:
    return i["x"] >= o["x"] - tol and i["y"] >= o["y"] - tol and i["x"] + i["w"] <= o["x"] + o["w"] + tol and i["y"] + i["h"] <= o["y"] + o["h"] + tol
def _overlap(a: dict[str, float], b: dict[str, float]) -> bool:
    return min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"]) > 0 and min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"]) > 0
def layout_overflow_hits(obs: dict[str, Any]) -> list[str]:
    """Measure scrollWidth/bboxes vs viewport, container, clipping ancestors, FE, nav."""
    layout = obs.get("layout") if isinstance(obs.get("layout"), dict) else {}
    elements = layout.get("elements") if layout else obs.get("elements")
    if not isinstance(elements, list) or not elements: return ["missing-layout-metrics"]
    vp, ct = _bbox(layout.get("viewport") or obs.get("viewport")), _bbox(layout.get("container") or obs.get("container"))
    hits: list[str] = [] if vp is not None else ["missing-viewport-bbox"]
    nav_boxes: list[tuple[int, dict[str, float]]] = []
    for idx, el in enumerate(elements):
        if not isinstance(el, dict): hits.append(f"elements[{idx}]:bad-row"); continue
        eh: list[str] = []
        try:
            sw, cw = el.get("scrollWidth"), el.get("clientWidth")
            if sw is not None and cw is not None:
                if isinstance(sw, bool) or isinstance(cw, bool): raise ValueError("bool")
                fsw, fcw = float(sw), float(cw)
                if not (math.isfinite(fsw) and math.isfinite(fcw)) or fsw < 0 or fcw < 0: raise ValueError("bad")
                if fsw > fcw + 1.0: eh.append(f"elements[{idx}]:overflow-scrollwidth")
        except (TypeError, ValueError):
            eh.append(f"elements[{idx}]:bad-scroll-metrics")
        box = _bbox(el.get("bbox") or el)
        if box is None: hits.extend(eh + [f"elements[{idx}]:missing-bbox"]); continue
        if vp is not None and not _inside(box, vp): eh.append(f"elements[{idx}]:bbox-outside-viewport")
        if ct is not None and not _inside(box, ct): eh.append(f"elements[{idx}]:bbox-outside-container")
        ancestors = el.get("clipping_ancestors") or []
        if not isinstance(ancestors, list): eh.append(f"elements[{idx}]:bad-clipping-ancestors")
        else:
            for ai, anc in enumerate(ancestors):
                ab = _bbox(anc.get("bbox") if isinstance(anc, dict) else anc)
                if ab is None: eh.append(f"elements[{idx}]:clipping-ancestor[{ai}]-bad-bbox")
                elif not _inside(box, ab): eh.append(f"elements[{idx}]:clipped-by-ancestor[{ai}]")
        style = str(el.get("style") or el.get("transform") or "").casefold()
        fe = "calc(50%" in style.replace(" ", "") or "fluid" in str(el.get("engine") or "").casefold()
        if fe and vp is not None and math.isfinite(vp["w"]) and vp["w"] >= 768.0 and (box["w"] / vp["w"]) < 0.75:
            eh.append(f"elements[{idx}]:fluid-engine-narrow-column-crush")
        if fe and any(k in h for h in eh for k in ("overflow-scrollwidth", "clipped-by-ancestor", "bbox-outside")):
            eh.append(f"elements[{idx}]:fluid-engine-off-centre-clip")
        bwl = el.get("brand_wrap_lines", 1)
        if isinstance(bwl, bool) or not isinstance(bwl, (int, float)) or not math.isfinite(bwl) or bwl < 0:
            eh.append(f"elements[{idx}]:bad-brand-wrap-lines")
        elif bwl > 1:
            eh.append(f"elements[{idx}]:mid-word-brand-wrap")
        if el.get("role") == "nav" or el.get("nav_item") is True: nav_boxes.append((idx, box))
        hits.extend(eh)
    for p, (i1, b1) in enumerate(nav_boxes):
        for i2, b2 in nav_boxes[p + 1:]:
            if _overlap(b1, b2): hits.append(f"nav-overlap:{i1}:{i2}")
    return hits
def _receipt_hits(obs: dict[str, Any]) -> list[str]:
    hits: list[str] = []
    if obs.get("bidi_ok") is not True: hits.append("bidi-not-ok")
    og_t = str(obs.get("og_title") or "")
    if og_t:
        if "\u2014" in og_t: hits.append("og-title-banned-em-dash")
        if _AR.search(og_t) and _LA.search(og_t) and not _bidi_isolated(og_t): hits.append("og-title-unisolated-bidi")
    if _BAD_TOK.search(str(obs.get("page_text") or "")): hits.append("tombstoned-or-stale-token")
    if obs.get("no_raw_urls_in_copy") is not True: hits.append("raw-urls-in-copy")
    try:
        mcr = obs.get("min_contrast_ratio")
        if isinstance(mcr, bool): raise ValueError("bool")
        fmcr = float(mcr)
        if not math.isfinite(fmcr): raise ValueError("nan")
        if fmcr < 4.5: hits.append("wcag-aa-contrast<4.5")
    except (TypeError, ValueError):
        hits.append("missing-contrast")
    if obs.get("alignment_ok") is not True: hits.append("alignment-not-ok")
    try: have = {int(w) for w in (obs.get("render_widths_px") or [])}
    except (TypeError, ValueError): have = set()
    if not ({390, 1440} <= have): hits.append("missing-390-or-1440-render")
    if obs.get("independent_visual_review") is not True: hits.append("missing-independent-visual-review")
    if obs.get("schema_only_done") is True: hits.append("schema-only-not-done")
    return hits
def _artifact_hits(obs: dict[str, Any]) -> list[str]:
    arts = obs.get("render_artifacts")
    if not isinstance(arts, list) or not arts: return ["missing-render-artifacts"]
    hits: list[str] = []
    have: set[int] = set()
    for i, a in enumerate(arts):
        if not isinstance(a, dict): hits.append(f"render_artifacts[{i}]:bad-row"); continue
        pv = str(a.get("path") or "").strip()
        p = Path(pv) if pv else None
        if not pv: hits.append(f"render_artifacts[{i}]:missing-path")
        elif not p.is_file(): hits.append(f"render_artifacts[{i}]:path-missing-file")
        cl = str(a.get("sha256") or a.get("hash") or "").strip().casefold()
        if not cl: hits.append(f"render_artifacts[{i}]:missing-hash")
        elif p and p.is_file():
            try:
                if cl != hashlib.sha256(p.read_bytes()).hexdigest().casefold(): hits.append(f"render_artifacts[{i}]:sha256-mismatch")
            except OSError: hits.append(f"render_artifacts[{i}]:sha256-unreadable")
        try:
            w = int(a.get("width_px") if a.get("width_px") is not None else a.get("width"))
            if w in (390, 1440): have.add(w)
        except (TypeError, ValueError): pass
    if not ({390, 1440} <= have): hits.append("missing-390-or-1440-render-artifact")
    return hits
def evaluate(obs: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(obs, dict): return {"ok": False, "hits": ["missing-input"]}
    hits = _receipt_hits(obs) + _artifact_hits(obs) + layout_overflow_hits(obs)
    return {"ok": not hits, "hits": hits}
