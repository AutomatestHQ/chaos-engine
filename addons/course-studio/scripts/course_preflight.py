#!/usr/bin/env python3
"""Course preflight (AI disclosure, coupon window, audio/caption completeness, 1920x1080 deck WCAG, pure-OOXML EMU overlap/motion gates & SPDX distillation budget) (#711)."""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
import re
from typing import Any
import xml.etree.ElementTree as ET  # nosec B405
import zipfile

_OOXML_NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}
_BLOCKED_LICENSE_RE = re.compile(r"\b(agpl|gpl|sspl|elv2|cc-by-nc|by-nc|non-commercial|noncommercial|unknown)\b", re.IGNORECASE)
_ALLOWED_SPDX = {"mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "isc", "cc-by-4.0", "cc0-1.0"}
_MAX_PPTX_ENTRIES = 1024
_MAX_PPTX_UNCOMPRESSED_BYTES = 128 * 1024 * 1024


def _contrast(fg: str, bg: str) -> float:
    def lum(h: str) -> float:
        s = h.strip().lstrip("#")
        rgb = [int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    l1, l2 = lum(fg), lum(bg)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def _aabb_overlap_ratio(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    min_area = min(max(0.0, aw) * max(0.0, ah), max(0.0, bw) * max(0.0, bh))
    if min_area <= 0.0:
        return 0.0
    ix1, iy1 = max(ax, bx), max(ay, by)
    ix2, iy2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    return 0.0 if (ix2 <= ix1 or iy2 <= iy1) else ((ix2 - ix1) * (iy2 - iy1)) / min_area


def _parse_motion_delta(path_attr: str, canvas_w: float = 1920.0, canvas_h: float = 1080.0) -> tuple[float, float]:
    nums = [float(t) for t in re.findall(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?", path_attr or "")]
    return ((nums[-2] - nums[0]) * canvas_w, (nums[-1] - nums[1]) * canvas_h) if len(nums) >= 4 else (0.0, 0.0)


def _swept_bbox(box: tuple[float, float, float, float], dx: float, dy: float) -> tuple[float, float, float, float]:
    x, y, w, h = box
    mx, my = min(x, x + dx), min(y, y + dy)
    return (mx, my, max(x + w, x + dx + w) - mx, max(y + h, y + dy + h) - my)


def inspect_pptx_ooxml_gates(
    pptx_path: Path,
    *,
    safe_margin_px: float = 64.0,
    max_overlap_ratio: float = 0.02,
    max_animations_per_slide: int = 6,
    max_motion_paths_per_slide: int = 2,
) -> list[str]:
    """Pure-stdlib OOXML EMU slide overlap & motion budget check (zero AGPL pymupdf / soffice)."""
    errors: list[str] = []
    if not pptx_path.exists():
        return [f"missing pptx file: {pptx_path}"]
    with zipfile.ZipFile(pptx_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > _MAX_PPTX_ENTRIES or sum(i.file_size for i in infos) > _MAX_PPTX_UNCOMPRESSED_BYTES:
            return [f"pptx archive exceeds safety bounds: {pptx_path.name}"]
        slide_cx, slide_cy = 18288000.0, 10287000.0
        if "ppt/presentation.xml" in zf.namelist():
            sld_sz = ET.fromstring(zf.read("ppt/presentation.xml")).find("p:sldSz", _OOXML_NS)  # nosec B314
            if sld_sz is not None:
                slide_cx = float(sld_sz.attrib.get("cx", slide_cx))
                slide_cy = float(sld_sz.attrib.get("cy", slide_cy))
        slide_names = sorted(
            [n for n in zf.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
            key=lambda s: int(re.findall(r"\d+", s)[-1]),
        )
        for sname in slide_names:
            sidx = int(re.findall(r"\d+", sname)[-1])
            sroot = ET.fromstring(zf.read(sname))  # nosec B314
            shapes: dict[str, dict[str, Any]] = {}
            sp_tree = sroot.find(".//p:cSld/p:spTree", _OOXML_NS)
            if sp_tree is not None:
                for node in list(sp_tree):
                    if node.tag.split("}")[-1] not in {"sp", "pic", "graphicFrame"}:
                        continue
                    cnv = node.find(".//p:cNvPr", _OOXML_NS)
                    sid = cnv.attrib.get("id", f"idx_{len(shapes)}") if cnv is not None else f"idx_{len(shapes)}"
                    name = (cnv.attrib.get("name", "") if cnv is not None else "").lower()
                    xfrm = node.find(".//p:spPr/a:xfrm", _OOXML_NS)
                    if xfrm is None:
                        xfrm = node.find(".//p:xfrm", _OOXML_NS)
                    if xfrm is None:
                        continue
                    off, ext = xfrm.find("a:off", _OOXML_NS), xfrm.find("a:ext", _OOXML_NS)
                    if off is None or ext is None:
                        continue
                    cx_emu, cy_emu = float(ext.attrib.get("cx", "0")), float(ext.attrib.get("cy", "0"))
                    if cx_emu <= 0 or cy_emu <= 0:
                        continue
                    box = (
                        float(off.attrib.get("x", "0")) * 1920.0 / slide_cx,
                        float(off.attrib.get("y", "0")) * 1080.0 / slide_cy,
                        cx_emu * 1920.0 / slide_cx,
                        cy_emu * 1080.0 / slide_cy,
                    )
                    full = "background" in name or name == "bg" or (box[2] >= 1900.0 and box[3] >= 1060.0)
                    shapes[sid] = {"id": sid, "box": box, "full_bleed": full}
            fg = [v for v in shapes.values() if not v["full_bleed"]]
            for sh in fg:
                x, y, w, h = sh["box"]
                if x < safe_margin_px - 0.5 or y < safe_margin_px - 0.5 or (x + w) > (1920.0 - safe_margin_px + 0.5) or (y + h) > (1080.0 - safe_margin_px + 0.5):
                    errors.append(f"slide {sidx}: gate_overlap safe-margin violation on shape {sh['id']}")
            for i in range(len(fg)):
                for j in range(i + 1, len(fg)):
                    ov = _aabb_overlap_ratio(fg[i]["box"], fg[j]["box"])
                    if ov > max_overlap_ratio:
                        errors.append(f"slide {sidx}: gate_overlap collision ({ov:.3f} > {max_overlap_ratio:.3f}) between shapes {fg[i]['id']} and {fg[j]['id']}")
            anim_tags = ("animEffect", "animRot", "animMotion", "animScale")
            anim_count, motion_nodes = 0, []
            for elem in sroot.iter():
                tl = elem.tag.split("}")[-1]
                if tl in anim_tags:
                    anim_count += 1
                    if tl == "animMotion":
                        motion_nodes.append(elem)
            if anim_count > max_animations_per_slide:
                errors.append(f"slide {sidx}: gate_motion_budget {anim_count} animations > {max_animations_per_slide}")
            if len(motion_nodes) > max_motion_paths_per_slide:
                errors.append(f"slide {sidx}: gate_motion_budget {len(motion_nodes)} motion paths > {max_motion_paths_per_slide}")
            for mn in motion_nodes:
                spt = mn.find(".//p:spTgt", _OOXML_NS)
                tid = spt.attrib.get("spid", "") if spt is not None else ""
                if tid in shapes and not shapes[tid]["full_bleed"]:
                    dx, dy = _parse_motion_delta(mn.attrib.get("path", ""))
                    swept = _swept_bbox(shapes[tid]["box"], dx, dy)
                    for other in fg:
                        if other["id"] != tid and _aabb_overlap_ratio(swept, other["box"]) > max_overlap_ratio:
                            errors.append(f"slide {sidx}: gate_motion_overlap swept path of shape {tid} collides with shape {other['id']}")
    return errors


def _inspect_declarative_deck_gates(cid: Any, deck: dict[str, Any], *, safe_margin_px: float = 64.0, max_overlap_ratio: float = 0.02, max_animations_per_slide: int = 6) -> list[str]:
    errors, fg = [], []
    for idx, sh in enumerate(deck.get("shapes") or []):
        if sh.get("full_bleed"):
            continue
        box = (float(sh["x"]), float(sh["y"]), float(sh["w"]), float(sh["h"]))
        sid = str(sh.get("id", idx))
        fg.append({"id": sid, "box": box})
        x, y, w, h = box
        if x < safe_margin_px or y < safe_margin_px or (x + w) > (1920.0 - safe_margin_px) or (y + h) > (1080.0 - safe_margin_px):
            errors.append(f"chapter {cid}: gate_overlap safe-margin violation on shape {sid}")
    for i in range(len(fg)):
        for j in range(i + 1, len(fg)):
            ov = _aabb_overlap_ratio(fg[i]["box"], fg[j]["box"])
            if ov > max_overlap_ratio:
                errors.append(f"chapter {cid}: gate_overlap collision ({ov:.3f}) between {fg[i]['id']} and {fg[j]['id']}")
    anims = list(deck.get("animations") or [])
    if len(anims) > max_animations_per_slide:
        errors.append(f"chapter {cid}: gate_motion_budget {len(anims)} animations > {max_animations_per_slide}")
    by_id = {s["id"]: s["box"] for s in fg}
    for an in anims:
        if an.get("kind") == "motion" and str(an.get("target_id", "")) in by_id:
            tid = str(an["target_id"])
            swept = _swept_bbox(by_id[tid], float(an.get("dx", 0.0)), float(an.get("dy", 0.0)))
            for other in fg:
                if other["id"] != tid and _aabb_overlap_ratio(swept, other["box"]) > max_overlap_ratio:
                    errors.append(f"chapter {cid}: gate_motion_overlap swept path of {tid} collides with {other['id']}")
    return errors


def _check_distill_budget_and_spdx(meta: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    b = meta.get("distill_budget")
    if isinstance(b, dict):
        if int(b.get("llm_calls_used", 0)) > int(b.get("max_llm_calls_per_run", 500)):
            errors.append("distill_budget: llm_calls_used exceeds max_llm_calls_per_run")
        if int(b.get("daily_llm_calls_used", 0)) > int(b.get("max_llm_calls_per_day", 2000)):
            errors.append("distill_budget: daily_llm_calls_used exceeds max_llm_calls_per_day")
        if float(b.get("wall_minutes", 0.0)) > float(b.get("max_wall_minutes", 60.0)):
            errors.append("distill_budget: wall_minutes exceeds max_wall_minutes")
    for src in meta.get("source_resources") or []:
        sid = src.get("id") or src.get("url") or "?"
        lic = str(src.get("spdx") or src.get("license") or "unknown").strip()
        if _BLOCKED_LICENSE_RE.search(lic) or lic.lower() not in _ALLOWED_SPDX:
            errors.append(f"source_resource {sid}: blocked or non-commercial/copyleft license {lic!r}")
    return errors


def check_course_preflight(meta: dict[str, Any], *, today: str | None = None, base_dir: Path | None = None) -> dict[str, Any]:
    """Verify AI disclosure, pricing/coupon validity window, loudness/captions, 1920x1080 deck WCAG + OOXML EMU gates, and SPDX budget."""
    errors: list[str] = []
    if not meta.get("ai_disclosure_present"):
        errors.append("missing AI disclosure statement")
    pricing = meta.get("pricing") or {}
    if pricing.get("coupon_expires"):
        exp = dt.date.fromisoformat(str(pricing["coupon_expires"]))
        ref = dt.date.fromisoformat(today) if today else dt.date.today()
        if exp < ref:
            errors.append(f"coupon expired on {exp} (< {ref})")
    if float(pricing.get("amount", 0.0)) < 0:
        errors.append("negative price amount")
    errors.extend(_check_distill_budget_and_spdx(meta))
    for ch in meta.get("chapters") or []:
        cid = ch.get("id", "?")
        if not ch.get("caption_path"):
            errors.append(f"chapter {cid}: missing caption file")
        lufs = float(ch.get("lufs", -16.0))
        if not (-18.0 <= lufs <= -12.0):
            errors.append(f"chapter {cid}: loudness {lufs} LUFS out of [-18, -12]")
        deck = ch.get("deck") or {}
        if deck:
            if (deck.get("width"), deck.get("height")) != (1920, 1080):
                errors.append(f"chapter {cid}: deck dimensions must be 1920x1080")
            if _contrast(str(deck.get("fg", "#FFFFFF")), str(deck.get("bg", "#0D1117"))) < 4.5:
                errors.append(f"chapter {cid}: deck contrast < 4.5:1")
            sm = float(deck.get("safe_margin_px", 64.0))
            mo = float(deck.get("max_overlap_ratio", 0.02))
            ma = int(deck.get("max_animations_per_slide", 6))
            errors.extend(_inspect_declarative_deck_gates(cid, deck, safe_margin_px=sm, max_overlap_ratio=mo, max_animations_per_slide=ma))
            if deck.get("pptx_path"):
                pp = Path(str(deck["pptx_path"]))
                if not pp.is_absolute() and base_dir is not None:
                    pp = base_dir / pp
                for perr in inspect_pptx_ooxml_gates(pp, safe_margin_px=sm, max_overlap_ratio=mo, max_animations_per_slide=ma):
                    errors.append(f"chapter {cid}: {perr}")
    return {"status": "FAIL" if errors else "PASS", "errors": errors}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest", type=Path)
    p.add_argument("--today", default=None)
    a = p.parse_args(argv)
    res = check_course_preflight(json.loads(a.manifest.read_text(encoding="utf-8")), today=a.today, base_dir=a.manifest.parent)
    print(json.dumps(res, indent=2))
    return 2 if res["status"] == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
