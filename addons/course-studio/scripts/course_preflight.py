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


def _read_zip_bounded(zf: zipfile.ZipFile, name: str, remaining: int) -> tuple[bytes, int]:
    cap = min(remaining, 16 * 1024 * 1024)
    chunks: list[bytes] = []
    got = 0
    with zf.open(name, "r") as fh:
        while True:
            buf = fh.read(65536)
            if not buf:
                break
            got += len(buf)
            if got > cap:
                raise ValueError(f"pptx archive exceeds safety bounds: {name}")
            chunks.append(buf)
    return b"".join(chunks), remaining - got


def _parse_xml_safe(raw: bytes) -> ET.Element:
    head = raw[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in head:
        raise ValueError("unsafe XML DOCTYPE/ENTITY rejected")
    return ET.fromstring(raw)  # nosec B314


def _parse_motion_delta(path_attr: str, canvas_w: float = 1920.0, canvas_h: float = 1080.0) -> tuple[float, float]:
    nums = [float(t) for t in re.findall(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?", path_attr or "")]
    return ((nums[-2] - nums[0]) * canvas_w, (nums[-1] - nums[1]) * canvas_h) if len(nums) >= 4 else (0.0, 0.0)


def _swept_bbox(box: tuple[float, float, float, float], path_attr: str, dx: float = 0.0, dy: float = 0.0) -> tuple[float, float, float, float]:
    x, y, w, h = box
    nums = [float(t) for t in re.findall(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?", path_attr or "")]
    pts = [(x, y), (x + dx, y + dy)]
    if len(nums) >= 4:
        x0, y0 = nums[0], nums[1]
        for i in range(0, len(nums) - 1, 2):
            pts.append((x + (nums[i] - x0) * 1920.0, y + (nums[i + 1] - y0) * 1080.0))
    mx, my = min(px for px, _ in pts), min(py for _, py in pts)
    return (mx, my, max(px + w for px, _ in pts) - mx, max(py + h for _, py in pts) - my)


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
        if len(infos) > _MAX_PPTX_ENTRIES:
            return [f"pptx archive exceeds safety bounds: {pptx_path.name}"]
        remaining = _MAX_PPTX_UNCOMPRESSED_BYTES
        slide_cx, slide_cy = 18288000.0, 10287000.0
        try:
            if "ppt/presentation.xml" in zf.namelist():
                raw_p, remaining = _read_zip_bounded(zf, "ppt/presentation.xml", remaining)
                sld_sz = _parse_xml_safe(raw_p).find("p:sldSz", _OOXML_NS)
                if sld_sz is not None:
                    slide_cx = float(sld_sz.attrib.get("cx", slide_cx))
                    slide_cy = float(sld_sz.attrib.get("cy", slide_cy))
            if slide_cx <= 0 or slide_cy <= 0:
                return [f"invalid slide dimensions: {slide_cx}x{slide_cy}"]
        except ValueError as exc:
            return [str(exc)]
        slide_names = sorted(
            [n for n in zf.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
            key=lambda s: int(re.findall(r"\d+", s)[-1]),
        )
        for sname in slide_names:
            sidx = int(re.findall(r"\d+", sname)[-1])
            try:
                raw_s, remaining = _read_zip_bounded(zf, sname, remaining)
                sroot = _parse_xml_safe(raw_s)
            except ValueError as exc:
                return [str(exc)]
            shapes: dict[str, dict[str, Any]] = {}
            by_spid: dict[str, dict[str, Any]] = {}
            sp_tree = sroot.find(".//p:cSld/p:spTree", _OOXML_NS)
            if sp_tree is not None:
                for idx, node in enumerate(list(sp_tree)):
                    if node.tag.split("}")[-1] not in {"sp", "pic", "graphicFrame"}:
                        continue
                    cnv = node.find(".//p:cNvPr", _OOXML_NS)
                    sid = cnv.attrib.get("id", f"idx_{idx}") if cnv is not None else f"idx_{idx}"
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
                    rec = {"id": sid, "box": box, "full_bleed": full}
                    shapes[f"{sid}#{idx}"] = rec
                    by_spid.setdefault(sid, rec)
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
                if tid in by_spid and not by_spid[tid]["full_bleed"]:
                    path_attr = mn.attrib.get("path", "")
                    dx, dy = _parse_motion_delta(path_attr)
                    swept = _swept_bbox(by_spid[tid]["box"], path_attr, dx, dy)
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
            swept = _swept_bbox(by_id[tid], "", float(an.get("dx", 0.0)), float(an.get("dy", 0.0)))
            for other in fg:
                if other["id"] != tid and _aabb_overlap_ratio(swept, other["box"]) > max_overlap_ratio:
                    errors.append(f"chapter {cid}: gate_motion_overlap swept path of {tid} collides with {other['id']}")
    return errors


def _check_distill_budget_and_spdx(meta: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    b = meta.get("distill_budget")
    if b is not None and not isinstance(b, dict):
        errors.append(f"distill_budget must be a dict, got {b!r}")
    elif isinstance(b, dict):
        for used_k, max_k, dflt in (
            ("llm_calls_used", "max_llm_calls_per_run", 500),
            ("daily_llm_calls_used", "max_llm_calls_per_day", 2000),
        ):
            u = _nonneg_int(b[used_k]) if used_k in b and b[used_k] is not None else 0
            mx = _nonneg_int(b[max_k]) if max_k in b and b[max_k] is not None else dflt
            if u is None or mx is None:
                errors.append(f"distill_budget: {used_k}/{max_k} must be non-negative ints")
            elif u > mx:
                errors.append(f"distill_budget: {used_k} exceeds {max_k}")
        wm = _finite_float(b["wall_minutes"]) if "wall_minutes" in b and b["wall_minutes"] is not None else 0.0
        wmax = _finite_float(b["max_wall_minutes"]) if "max_wall_minutes" in b and b["max_wall_minutes"] is not None else 60.0
        if wm is None or wm < 0 or wmax is None or wmax < 0:
            errors.append("distill_budget: wall_minutes/max_wall_minutes must be finite non-negative numbers")
        elif wm > wmax:
            errors.append("distill_budget: wall_minutes exceeds max_wall_minutes")
    for src in meta.get("source_resources") or []:
        sid = src.get("id") or src.get("url") or "?"
        vals = [str(src[k]).strip() for k in ("spdx", "license") if src.get(k)]
        if not vals:
            vals = ["unknown"]
        for lic in vals:
            if _BLOCKED_LICENSE_RE.search(lic) or lic.lower() not in _ALLOWED_SPDX:
                errors.append(f"source_resource {sid}: blocked or non-commercial/copyleft license {lic!r}")
                break
    return errors


def _finite_float(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    import math
    return f if math.isfinite(f) else None


def _nonneg_int(val: Any) -> int | None:
    return val if isinstance(val, int) and not isinstance(val, bool) and val >= 0 else None


def _check_ligature(label: str, val: Any, errors: list[str]) -> None:
    if isinstance(val, list):
        if val:
            errors.append(f"{label}pdf ligature defects detected: {val!r}")
        return
    n = _nonneg_int(val)
    if n is None:
        errors.append(f"{label}pdf_ligature_errors must be a non-negative int or list, got {val!r}")
    elif n > 0:
        errors.append(f"{label}pdf ligature defects detected: {val!r}")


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
    amt = _finite_float(pricing.get("amount", 0.0))
    if amt is None or amt < 0:
        errors.append("negative or invalid price amount")
    if pricing.get("deals_enabled"):
        errors.append("deals_enabled must be false (Deals-OFF policy)")
    if "iec_status" in meta and str(meta["iec_status"]).strip().lower() not in {"pass", "ok"}:
        errors.append(f"iec_status failed: {meta['iec_status']!r}")
    if "pdf_ligature_errors" in meta:
        _check_ligature("", meta["pdf_ligature_errors"], errors)
    if "mcq_answer_counts" in meta and meta["mcq_answer_counts"] is not None:
        mcq = meta["mcq_answer_counts"]
        if not isinstance(mcq, dict) or not mcq:
            errors.append(f"mcq_answer_counts must be a non-empty dict, got {mcq!r}")
        else:
            parsed = {k: _nonneg_int(v) for k, v in mcq.items()}
            if any(v is None for v in parsed.values()):
                errors.append(f"mcq_answer_counts values must be non-negative ints: {mcq!r}")
            else:
                vals = [int(v) for v in parsed.values() if v is not None]
                exp_raw = meta.get("mcq_expected_per_option")
                exp_mcq = _nonneg_int(exp_raw) if exp_raw is not None else None
                if exp_raw is not None and exp_mcq is None:
                    errors.append(f"mcq_expected_per_option must be a non-negative int, got {exp_raw!r}")
                elif exp_mcq is not None and any(v != exp_mcq for v in vals):
                    errors.append(f"mcq_answer_counts imbalanced vs expected {exp_mcq}: {mcq}")
                elif len(set(vals)) > 1:
                    errors.append(f"mcq_answer_counts imbalanced: {mcq}")
    errors.extend(_check_distill_budget_and_spdx(meta))
    for ch in meta.get("chapters") or []:
        cid = ch.get("id", "?")
        if not ch.get("caption_path"):
            errors.append(f"chapter {cid}: missing caption file")
        lufs = _finite_float(ch.get("lufs", -16.0))
        if lufs is None or not (-18.0 <= lufs <= -12.0):
            errors.append(f"chapter {cid}: loudness {ch.get('lufs', -16.0)} LUFS out of [-18, -12]")
        tp_raw = ch.get("true_peak_db") if ch.get("true_peak_db") is not None else ch.get("tp_db")
        if tp_raw is not None:
            tp = _finite_float(tp_raw)
            if tp is None or tp > -1.0:
                errors.append(f"chapter {cid}: true peak {tp_raw!r} dBTP > -1.0 or invalid")
        if "atempo" in ch and ch["atempo"] is not None:
            at = _finite_float(ch["atempo"])
            if at is None or abs(at - 1.0) > 1e-6:
                errors.append(f"chapter {cid}: atempo {ch['atempo']!r} != 1.0")
        if "pdf_ligature_errors" in ch:
            _check_ligature(f"chapter {cid}: ", ch["pdf_ligature_errors"], errors)
        deck = ch.get("deck") or {}
        if deck:
            if (deck.get("width"), deck.get("height")) != (1920, 1080):
                errors.append(f"chapter {cid}: deck dimensions must be 1920x1080")
            if _contrast(str(deck.get("fg", "#FFFFFF")), str(deck.get("bg", "#0D1117"))) < 4.5:
                errors.append(f"chapter {cid}: deck contrast < 4.5:1")
            sm_raw = deck.get("safe_margin_px")
            mo_raw = deck.get("max_overlap_ratio")
            ma_raw = deck.get("max_animations_per_slide")
            sm = 64.0 if sm_raw is None else _finite_float(sm_raw)
            mo = 0.02 if mo_raw is None else _finite_float(mo_raw)
            ma = 6 if ma_raw is None else _nonneg_int(ma_raw)
            if sm is None or sm < 0 or mo is None or mo < 0 or ma is None:
                errors.append(f"chapter {cid}: invalid deck gate bounds (safe_margin_px={sm_raw!r}, max_overlap_ratio={mo_raw!r}, max_animations_per_slide={ma_raw!r})")
                continue
            errors.extend(_inspect_declarative_deck_gates(cid, deck, safe_margin_px=sm, max_overlap_ratio=mo, max_animations_per_slide=ma))
            if deck.get("pptx_path"):
                pp = Path(str(deck["pptx_path"]))
                if base_dir is not None:
                    base_res = base_dir.resolve()
                    cand = (base_res / pp).resolve() if not pp.is_absolute() else pp.resolve()
                    if not pp.is_absolute() and not cand.is_relative_to(base_res):
                        errors.append(f"chapter {cid}: pptx_path escapes base_dir")
                        continue
                    pp = cand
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
