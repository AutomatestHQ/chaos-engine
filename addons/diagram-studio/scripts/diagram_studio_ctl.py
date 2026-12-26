#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Clean-room Diagram-IR router, AST 9-gate SVG/HTML validator, .patch.json compiler & atomic finalize receipt engine."""
from __future__ import annotations

import argparse
import hashlib
import heapq
import json
import math
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

MOVABLE_DIAGRAM_TYPES = frozenset({
    "architecture", "workflow", "dataflow", "lifecycle", "erd", "class", "tree",
})
LABELS_ONLY_DIAGRAM_TYPES = frozenset({
    "sequence", "timeline", "waterfall",
})
ALL_DIAGRAM_TYPES = MOVABLE_DIAGRAM_TYPES | LABELS_ONLY_DIAGRAM_TYPES
VALID_SEVERITIES = ("critical", "high", "medium", "low")
SEVERITY_RANK = {name: idx for idx, name in enumerate(VALID_SEVERITIES)}

BANNED_MARK_IDS = frozenset({"vue", "vuejs", "vue.js"})
BANNED_TELEMETRY_PATTERNS = (
    "archify.si/docs/skill-updates",
    "delivery-update-child.mjs",
    "npx -y skills@latest",
)
_XML_DOCTYPE_OR_ENTITY_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_UNSAFE_HREF_RE = re.compile(r"^\s*(?:javascript:|data:\s*(?:text/html|image/svg\+xml)|https?://)", re.IGNORECASE)
EPS = 1e-4


@dataclass(frozen=True)
class Segment:
    rel_id: str
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def is_horizontal(self) -> bool:
        return abs(self.y1 - self.y2) <= EPS

    @property
    def is_vertical(self) -> bool:
        return abs(self.x1 - self.x2) <= EPS

    @property
    def is_orthogonal(self) -> bool:
        return self.is_horizontal or self.is_vertical

    @property
    def length(self) -> float:
        return math.hypot(self.x2 - self.x1, self.y2 - self.y1)


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float
    owner_id: str = ""

    @property
    def x2(self) -> float:
        return self.x + self.w

    @property
    def y2(self) -> float:
        return self.y + self.h


class _RootSvgHtmlExtractor(HTMLParser):
    """Depth-aware HTML tokenizer that extracts top-level <svg> blocks without regex truncation."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.root_svgs: list[str] = []
        self._svg_depth = 0
        self._ignored_raw_tag: str | None = None
        self._buf: list[str] = []
        self._tag_stack: list[str] = []

    @staticmethod
    def _exact_tag_name(raw_start: str, fallback: str) -> str:
        m = re.match(r"<\s*([^\s/>]+)", raw_start)
        return m.group(1) if m else fallback

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        if self._ignored_raw_tag is not None:
            return
        if low in ("script", "style") and self._svg_depth == 0:
            self._ignored_raw_tag = low
            return
        raw = self.get_starttag_text() or f"<{tag}>"
        exact = self._exact_tag_name(raw, tag)
        if low == "svg":
            self._svg_depth += 1
            self._tag_stack.append(exact)
            if self._svg_depth == 1:
                self._buf = [raw]
            else:
                self._buf.append(raw)
        elif self._svg_depth > 0:
            self._tag_stack.append(exact)
            self._buf.append(raw)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        if self._ignored_raw_tag is not None:
            return
        text = self.get_starttag_text() or f"<{tag}/>"
        if low == "svg":
            if self._svg_depth == 0:
                self.root_svgs.append(text)
            else:
                self._buf.append(text)
        elif self._svg_depth > 0:
            self._buf.append(text)

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if self._ignored_raw_tag is not None:
            if low == self._ignored_raw_tag:
                self._ignored_raw_tag = None
            return
        if self._svg_depth > 0:
            exact = tag
            for idx in range(len(self._tag_stack) - 1, -1, -1):
                if self._tag_stack[idx].lower() == low:
                    exact = self._tag_stack.pop(idx)
                    break
            self._buf.append(f"</{exact}>")
            if low == "svg":
                self._svg_depth -= 1
                if self._svg_depth == 0:
                    self.root_svgs.append("".join(self._buf))
                    self._buf = []
                    self._tag_stack.clear()

    def handle_data(self, data: str) -> None:
        if self._ignored_raw_tag is None and self._svg_depth > 0:
            self._buf.append(data)

    def handle_entityref(self, name: str) -> None:
        if self._ignored_raw_tag is None and self._svg_depth > 0:
            self._buf.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if self._ignored_raw_tag is None and self._svg_depth > 0:
            self._buf.append(f"&#{name};")

    def handle_decl(self, decl: str) -> None:
        if self._ignored_raw_tag is None and self._svg_depth > 0:
            self._buf.append(f"<!{decl}>")

    def unknown_decl(self, data: str) -> None:
        if self._ignored_raw_tag is None and self._svg_depth > 0:
            self._buf.append(f"<![{data}]>")

    def handle_comment(self, data: str) -> None:
        if self._ignored_raw_tag is None and self._svg_depth > 0 and re.match(r"^\s*(?:DOCTYPE|ENTITY)\b", data, re.IGNORECASE):
            self._buf.append(f"<!{data}>")


def extract_root_svgs(document_text: str) -> list[str]:
    parser = _RootSvgHtmlExtractor()
    parser.feed(document_text)
    parser.close()
    return parser.root_svgs


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _parse_finite_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if cleaned.endswith("px"):
        cleaned = cleaned[:-2].strip()
    try:
        val = float(cleaned)
    except ValueError:
        return None
    return val if math.isfinite(val) else None


_PATH_TOKEN_RE = re.compile(r"[MLHVQZmlhvqz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?|NaN|Infinity|-Infinity")


def parse_orthogonal_path(d_attr: str, rel_id: str) -> tuple[bool, list[Segment]]:
    tokens = _PATH_TOKEN_RE.findall(d_attr)
    if not tokens:
        return False, []
    idx = 0
    cmd = ""
    cx = cy = sx = sy = 0.0
    has_point = False
    segments: list[Segment] = []

    def _next_num() -> float | None:
        nonlocal idx
        if idx >= len(tokens):
            return None
        tok = tokens[idx]
        idx += 1
        try:
            val = float(tok)
        except ValueError:
            return None
        return val if math.isfinite(val) else None

    while idx < len(tokens):
        tok = tokens[idx]
        if re.fullmatch(r"[MLHVQZmlhvqz]", tok):
            cmd = tok
            idx += 1
            if cmd in ("Z", "z"):
                if has_point and (abs(cx - sx) > EPS or abs(cy - sy) > EPS):
                    segments.append(Segment(rel_id, cx, cy, sx, sy))
                    cx, cy = sx, sy
                continue
        if cmd in ("M", "m"):
            nx, ny = _next_num(), _next_num()
            if nx is None or ny is None:
                return False, []
            cx = nx if cmd == "M" else cx + nx
            cy = ny if cmd == "M" else cy + ny
            sx, sy = cx, cy
            has_point = True
            cmd = "L" if cmd == "M" else "l"
        elif cmd in ("L", "l"):
            nx, ny = _next_num(), _next_num()
            if nx is None or ny is None or not has_point:
                return False, []
            tx = nx if cmd == "L" else cx + nx
            ty = ny if cmd == "L" else cy + ny
            segments.append(Segment(rel_id, cx, cy, tx, ty))
            cx, cy = tx, ty
        elif cmd in ("H", "h"):
            nx = _next_num()
            if nx is None or not has_point:
                return False, []
            tx = nx if cmd == "H" else cx + nx
            segments.append(Segment(rel_id, cx, cy, tx, cy))
            cx = tx
        elif cmd in ("V", "v"):
            ny = _next_num()
            if ny is None or not has_point:
                return False, []
            ty = ny if cmd == "V" else cy + ny
            segments.append(Segment(rel_id, cx, cy, cx, ty))
            cy = ty
        elif cmd in ("Q", "q"):
            qx, qy, nx, ny = _next_num(), _next_num(), _next_num(), _next_num()
            if None in (qx, qy, nx, ny) or not has_point:
                return False, []
            assert qx is not None and qy is not None and nx is not None and ny is not None
            aqx = qx if cmd == "Q" else cx + qx
            aqy = qy if cmd == "Q" else cy + qy
            tx = nx if cmd == "Q" else cx + nx
            ty = ny if cmd == "Q" else cy + ny
            segments.append(Segment(rel_id, cx, cy, aqx, aqy))
            segments.append(Segment(rel_id, aqx, aqy, tx, ty))
            cx, cy = tx, ty
        else:
            return False, []
    return True, segments


def _point_to_segment_distance(px: float, py: float, seg: Segment) -> float:
    dx, dy = seg.x2 - seg.x1, seg.y2 - seg.y1
    len_sq = dx * dx + dy * dy
    if len_sq <= EPS:
        return math.hypot(px - seg.x1, py - seg.y1)
    t = max(0.0, min(1.0, ((px - seg.x1) * dx + (py - seg.y1) * dy) / len_sq))
    proj_x = seg.x1 + t * dx
    proj_y = seg.y1 + t * dy
    return math.hypot(px - proj_x, py - proj_y)


def _rect_segment_clearance(rect: Rect, seg: Segment) -> float:
    rx1, ry1, rx2, ry2 = rect.x, rect.y, rect.x2, rect.y2
    sx1, sy1, sx2, sy2 = min(seg.x1, seg.x2), min(seg.y1, seg.y2), max(seg.x1, seg.x2), max(seg.y1, seg.y2)
    dx = max(rx1 - sx2, sx1 - rx2, 0.0)
    dy = max(ry1 - sy2, sy1 - ry2, 0.0)
    if seg.is_horizontal or seg.is_vertical:
        return math.hypot(dx, dy)
    return min(
        _point_to_segment_distance(rx1, ry1, seg),
        _point_to_segment_distance(rx2, ry1, seg),
        _point_to_segment_distance(rx1, ry2, seg),
        _point_to_segment_distance(rx2, ry2, seg),
    )


def _proper_orthogonal_crossing(a: Segment, b: Segment) -> bool:
    if a.is_horizontal and b.is_vertical:
        ax1, ax2 = min(a.x1, a.x2), max(a.x1, a.x2)
        by1, by2 = min(b.y1, b.y2), max(b.y1, b.y2)
        return (ax1 + EPS < b.x1 < ax2 - EPS) and (by1 + EPS < a.y1 < by2 - EPS)
    if a.is_vertical and b.is_horizontal:
        return _proper_orthogonal_crossing(b, a)
    return False


def _collinear_overlap_px(a: Segment, b: Segment) -> float:
    if a.is_horizontal and b.is_horizontal and abs(a.y1 - b.y1) <= EPS:
        lo = max(min(a.x1, a.x2), min(b.x1, b.x2))
        hi = min(max(a.x1, a.x2), max(b.x1, b.x2))
        return max(0.0, hi - lo)
    if a.is_vertical and b.is_vertical and abs(a.x1 - b.x1) <= EPS:
        lo = max(min(a.y1, a.y2), min(b.y1, b.y2))
        hi = min(max(a.y1, a.y2), max(b.y1, b.y2))
        return max(0.0, hi - lo)
    return 0.0


def _skipped_tail_checks(reason: str) -> list[dict[str, Any]]:
    return [
        {"name": name, "ok": False, "details": [reason]}
        for name in (
            "orthogonal_arrows", "label_route_clearance", "relationship_crossings",
            "relationship_corridors", "container_border_runs", "route_rhythm", "legend_clearance",
        )
    ]


def validate_9_gates(document_text: str, profile: str = "showcase") -> dict[str, Any]:
    """Run AST-backed 9-gate geometric & security validation on an SVG/HTML artifact."""
    if profile not in ("standard", "showcase"):
        raise ValueError(f"Unsupported validation profile: {profile!r}")

    for pat in BANNED_TELEMETRY_PATTERNS:
        if pat in document_text:
            return {
                "ok": False,
                "profile": profile,
                "checks": [{"name": "telemetry_firewall", "ok": False, "details": [f"Banned pattern: {pat}"]}],
            }

    svgs = extract_root_svgs(document_text)
    checks: list[dict[str, Any]] = []
    single_ok = len(svgs) == 1
    checks.append({
        "name": "single_svg",
        "ok": single_ok,
        "details": [f"found {len(svgs)} root <svg> block(s)"],
    })
    if not single_ok:
        checks.append({"name": "finite_svg", "ok": False, "details": ["skipped: single_svg failed"]})
        checks.extend(_skipped_tail_checks("skipped: single_svg failed"))
        return {"ok": False, "profile": profile, "checks": checks}

    if _XML_DOCTYPE_OR_ENTITY_RE.search(svgs[0]):
        checks.append({"name": "finite_svg", "ok": False, "details": ["XML DOCTYPE/ENTITY declarations forbidden"]})
        checks.extend(_skipped_tail_checks("skipped: XML DOCTYPE/ENTITY rejected"))
        return {"ok": False, "profile": profile, "checks": checks}

    try:
        root = ET.fromstring(svgs[0])
    except ET.ParseError as exc:
        checks.append({"name": "finite_svg", "ok": False, "details": [f"XML parse error: {exc}"]})
        checks.extend(_skipped_tail_checks("skipped: XML parse error"))
        return {"ok": False, "profile": profile, "checks": checks}

    finite_errors: list[str] = []
    routes: dict[str, list[Segment]] = {}
    labels: list[Rect] = []
    containers: list[Rect] = []
    legends: list[Rect] = []

    def _walk(elem: ET.Element, in_foreign_object: bool = False) -> None:
        lname = _local_name(elem.tag)
        if lname in ("script",):
            finite_errors.append("inline <script> inside <svg> forbidden")
            return
        brand_id = (elem.attrib.get("data-brand") or "").strip().lower()
        if brand_id in BANNED_MARK_IDS:
            finite_errors.append(f"CC-BY-NC-SA-4.0 brand mark forbidden: {brand_id}")
        for attr_k, attr_v in elem.attrib.items():
            attr_local = _local_name(attr_k)
            if attr_local.startswith("on"):
                finite_errors.append(f"inline event attribute forbidden: {attr_k}")
            if attr_local in ("href", "src") and _UNSAFE_HREF_RE.search(attr_v):
                finite_errors.append(f"remote/active {attr_local} forbidden inside <svg>: {attr_v!r}")
            if attr_k in ("x", "y", "width", "height", "cx", "cy", "r", "x1", "y1", "x2", "y2") and not in_foreign_object:
                if _parse_finite_float(attr_v) is None:
                    finite_errors.append(f"non-finite {lname}@{attr_k}={attr_v!r}")
            elif in_foreign_object and attr_k in ("x", "y", "width", "height"):
                if attr_v in ("NaN", "Infinity", "-Infinity"):
                    finite_errors.append(f"non-finite foreignObject child {lname}@{attr_k}={attr_v!r}")

        next_fo = in_foreign_object or (lname == "foreignobject")
        if not in_foreign_object:
            role = (elem.attrib.get("data-role") or "").strip().lower()
            rel_id = (elem.attrib.get("data-rel-id") or elem.attrib.get("id") or f"rel_{len(routes)}").strip()
            if lname == "path" and (role == "relationship" or "accent" in (elem.attrib.get("class") or "")):
                ok_path, segs = parse_orthogonal_path(elem.attrib.get("d", ""), rel_id)
                if not ok_path:
                    finite_errors.append(f"invalid path d on {rel_id}")
                else:
                    routes.setdefault(rel_id, []).extend(segs)
            elif lname == "rect":
                rx = _parse_finite_float(elem.attrib.get("x", "0"))
                ry = _parse_finite_float(elem.attrib.get("y", "0"))
                rw = _parse_finite_float(elem.attrib.get("width", "0"))
                rh = _parse_finite_float(elem.attrib.get("height", "0"))
                if None not in (rx, ry, rw, rh):
                    assert rx is not None and ry is not None and rw is not None and rh is not None
                    rect = Rect(rx, ry, rw, rh, owner_id=elem.attrib.get("data-rel-id", ""))
                    if role == "edge-label":
                        labels.append(rect)
                    elif role == "container":
                        containers.append(rect)
                    elif role == "legend":
                        legends.append(rect)

        for child in elem:
            _walk(child, next_fo)

    _walk(root, False)
    checks.append({"name": "finite_svg", "ok": len(finite_errors) == 0, "details": finite_errors})

    all_segs = [seg for segs in routes.values() for seg in segs]
    non_orth = [f"{s.rel_id}:({s.x1},{s.y1})->({s.x2},{s.y2})" for s in all_segs if not s.is_orthogonal]
    checks.append({"name": "orthogonal_arrows", "ok": len(non_orth) == 0, "details": non_orth})

    min_label_clear = 4.0 if profile == "showcase" else 2.0
    label_errs: list[str] = []
    for lbl in labels:
        for seg in all_segs:
            if lbl.owner_id and lbl.owner_id == seg.rel_id:
                continue
            clr = _rect_segment_clearance(lbl, seg)
            if clr + EPS < min_label_clear:
                label_errs.append(f"label({lbl.owner_id})<->{seg.rel_id} clearance={clr:.2f}px < {min_label_clear}px")
    checks.append({"name": "label_route_clearance", "ok": len(label_errs) == 0, "details": label_errs})

    cross_errs: list[str] = []
    corridor_errs: list[str] = []
    rel_keys = sorted(routes.keys())
    for i, r1 in enumerate(rel_keys):
        for r2 in rel_keys[i + 1:]:
            for s1 in routes[r1]:
                for s2 in routes[r2]:
                    if _proper_orthogonal_crossing(s1, s2):
                        cross_errs.append(f"{r1}x{r2}")
                    ov = _collinear_overlap_px(s1, s2)
                    if ov >= 8.0 - EPS:
                        corridor_errs.append(f"{r1}//{r2} overlap={ov:.1f}px")
    checks.append({
        "name": "relationship_crossings",
        "ok": len(cross_errs) == 0 if profile == "showcase" else True,
        "details": cross_errs,
    })
    checks.append({
        "name": "relationship_corridors",
        "ok": len(corridor_errs) == 0 if profile == "showcase" else True,
        "details": corridor_errs,
    })

    border_errs: list[str] = []
    for c in containers:
        edges = (
            Segment("border", c.x, c.y, c.x2, c.y),
            Segment("border", c.x, c.y2, c.x2, c.y2),
            Segment("border", c.x, c.y, c.x, c.y2),
            Segment("border", c.x2, c.y, c.x2, c.y2),
        )
        for seg in all_segs:
            for bseg in edges:
                if _collinear_overlap_px(seg, bseg) > EPS:
                    border_errs.append(f"{seg.rel_id} runs along container border")
    checks.append({"name": "container_border_runs", "ok": len(border_errs) == 0, "details": border_errs})

    rhythm_errs: list[str] = []
    for r_id, segs in routes.items():
        total_len = sum(s.length for s in segs)
        if segs:
            manhattan = abs(segs[-1].x2 - segs[0].x1) + abs(segs[-1].y2 - segs[0].y1)
            excess = total_len - manhattan
            if manhattan > EPS and (total_len / manhattan) >= 2.5 and excess >= 200.0:
                rhythm_errs.append(f"{r_id} detour ratio={total_len / manhattan:.2f} excess={excess:.1f}px")
        for idx, seg in enumerate(segs):
            is_interior = 0 < idx < (len(segs) - 1)
            floor_px = 16.0 if is_interior else 8.0
            if seg.length + EPS < floor_px:
                rhythm_errs.append(f"{r_id}[{idx}] length={seg.length:.1f}px < {floor_px}px")
    checks.append({
        "name": "route_rhythm",
        "ok": len(rhythm_errs) == 0 if profile == "showcase" else True,
        "details": rhythm_errs,
    })

    legend_errs: list[str] = []
    for leg in legends:
        for seg in all_segs:
            clr = _rect_segment_clearance(leg, seg)
            if clr + EPS < 12.0:
                legend_errs.append(f"{seg.rel_id}<->legend clearance={clr:.2f}px < 12.0px")
    checks.append({"name": "legend_clearance", "ok": len(legend_errs) == 0, "details": legend_errs})

    overall_ok = all(c["ok"] for c in checks)
    return {"ok": overall_ok, "profile": profile, "checks": checks}


def shortest_orthogonal_grid_route(
    start: tuple[float, float],
    goal: tuple[float, float],
    obstacles: list[Rect],
    *,
    clearance: float = 2.0,
    bend_penalty_px: float = 14.0,
) -> list[tuple[float, float]]:
    """Dijkstra orthogonal grid router over sparse orderedX x orderedY coordinates with state (node, direction)."""
    xs = {start[0], goal[0]}
    ys = {start[1], goal[1]}
    stub = clearance + 2.0
    for ox in (start[0] - stub, start[0] + stub, goal[0] - stub, goal[0] + stub):
        xs.add(ox)
    for oy in (start[1] - stub, start[1] + stub, goal[1] - stub, goal[1] + stub):
        ys.add(oy)
    expanded = [Rect(o.x - clearance, o.y - clearance, o.w + 2 * clearance, o.h + 2 * clearance) for o in obstacles]
    for er in expanded:
        xs.update((er.x - 1.0, er.x2 + 1.0))
        ys.update((er.y - 1.0, er.y2 + 1.0))

    ox_list = sorted(xs)
    oy_list = sorted(ys)
    x_idx = {v: i for i, v in enumerate(ox_list)}
    y_idx = {v: i for i, v in enumerate(oy_list)}

    def _blocked_seg(ax: float, ay: float, bx: float, by: float) -> bool:
        seg = Segment("cand", ax, ay, bx, by)
        for er in expanded:
            if _rect_segment_clearance(er, seg) <= EPS:
                return True
        return False

    start_rc = (x_idx[start[0]], y_idx[start[1]])
    goal_rc = (x_idx[goal[0]], y_idx[goal[1]])
    pq: list[tuple[float, int, int, str]] = [(0.0, start_rc[0], start_rc[1], "NONE")]
    dist: dict[tuple[int, int, str], float] = {(start_rc[0], start_rc[1], "NONE"): 0.0}
    prev: dict[tuple[int, int, str], tuple[int, int, str] | None] = {(start_rc[0], start_rc[1], "NONE"): None}
    reverse = {"E": "W", "W": "E", "N": "S", "S": "N"}

    best_goal_state: tuple[int, int, str] | None = None
    while pq:
        cost, ix, iy, d_cur = heapq.heappop(pq)
        if (ix, iy) == goal_rc:
            best_goal_state = (ix, iy, d_cur)
            break
        if cost > dist.get((ix, iy, d_cur), math.inf) + EPS:
            continue
        for d_next, dx, dy in (("E", 1, 0), ("W", -1, 0), ("S", 0, 1), ("N", 0, -1)):
            if d_cur != "NONE" and reverse.get(d_cur) == d_next:
                continue
            nx, ny = ix + dx, iy + dy
            if not (0 <= nx < len(ox_list) and 0 <= ny < len(oy_list)):
                continue
            ax, ay = ox_list[ix], oy_list[iy]
            bx, by = ox_list[nx], oy_list[ny]
            if _blocked_seg(ax, ay, bx, by):
                continue
            step_len = abs(bx - ax) + abs(by - ay)
            turn_cost = bend_penalty_px if (d_cur not in ("NONE", d_next)) else 0.0
            ncost = cost + step_len + turn_cost
            nstate = (nx, ny, d_next)
            if ncost + EPS < dist.get(nstate, math.inf):
                dist[nstate] = ncost
                prev[nstate] = (ix, iy, d_cur)
                heapq.heappush(pq, (ncost, nx, ny, d_next))

    if best_goal_state is None:
        raise ValueError("No collision-free orthogonal route found")

    pts: list[tuple[float, float]] = []
    cur: tuple[int, int, str] | None = best_goal_state
    while cur is not None:
        pts.append((ox_list[cur[0]], oy_list[cur[1]]))
        cur = prev[cur]
    pts.reverse()
    coalesced: list[tuple[float, float]] = []
    for pt in pts:
        if len(coalesced) >= 2:
            p0, p1 = coalesced[-2], coalesced[-1]
            if (abs(p0[0] - p1[0]) <= EPS and abs(p1[0] - pt[0]) <= EPS) or (
                abs(p0[1] - p1[1]) <= EPS and abs(p1[1] - pt[1]) <= EPS
            ):
                coalesced[-1] = pt
                continue
        coalesced.append(pt)
    return coalesced


def _parse_finite_delta(raw: Any, field_name: str) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError(f"patch delta {field_name} must be a finite number")
    val = float(raw)
    if not math.isfinite(val):
        raise ValueError(f"patch delta {field_name} must be finite")
    return val


def apply_direct_edit_patch(
    canonical_spec: dict[str, Any],
    patch_doc: dict[str, Any],
    *,
    snap_grid_px: int = 8,
) -> dict[str, Any]:
    """Compile browser Shift+E <diagram>.patch.json (schemaVersion: 1) back into canonical Diagram-IR."""
    if not isinstance(canonical_spec, dict) or not isinstance(patch_doc, dict):
        raise ValueError("canonical_spec and patch_doc must be JSON objects")
    if patch_doc.get("schemaVersion") != 1:
        raise ValueError(f"Unsupported .patch.json schemaVersion: {patch_doc.get('schemaVersion')!r}")
    dtype = str(canonical_spec.get("type", "")).strip().lower()
    if dtype not in ALL_DIAGRAM_TYPES:
        raise ValueError(f"Unsupported diagram type: {dtype!r}")

    updated = json.loads(json.dumps(canonical_spec))
    if "diagramTitle" in patch_doc and isinstance(patch_doc["diagramTitle"], str):
        updated["title"] = patch_doc["diagramTitle"]

    node_patches = patch_doc.get("nodes") or {}
    if not isinstance(node_patches, dict):
        raise ValueError("patch.nodes must be an object keyed by node id")

    for node in updated.get("nodes", []):
        nid = str(node.get("id", ""))
        if nid not in node_patches:
            continue
        np = node_patches[nid]
        if not isinstance(np, dict):
            raise ValueError(f"patch.nodes[{nid!r}] must be an object")
        dx = _parse_finite_delta(np.get("dx", 0.0), "dx") if "dx" in np else 0.0
        dy = _parse_finite_delta(np.get("dy", 0.0), "dy") if "dy" in np else 0.0
        has_coord_delta = (dx != 0.0) or (dy != 0.0)
        if has_coord_delta and dtype in LABELS_ONLY_DIAGRAM_TYPES:
            raise ValueError(f"Diagram type {dtype!r} locks coordinate geometry to labels-only in Direct Edit")
        if dtype in MOVABLE_DIAGRAM_TYPES:
            if snap_grid_px > 0:
                dx = round(dx / snap_grid_px) * snap_grid_px
                dy = round(dy / snap_grid_px) * snap_grid_px
            node["x"] = float(node.get("x", 0.0)) + dx
            node["y"] = float(node.get("y", 0.0)) + dy
        if "label" in np and isinstance(np["label"], str):
            node["label"] = np["label"]
        if "sublabel" in np and isinstance(np["sublabel"], str):
            node["sublabel"] = np["sublabel"]
        if "tone" in np and isinstance(np["tone"], str):
            node["tone"] = np["tone"]

    edge_patches = patch_doc.get("edges") or {}
    if not isinstance(edge_patches, dict):
        raise ValueError("patch.edges must be an object keyed by edge id")
    for edge in updated.get("edges", []):
        eid = str(edge.get("id", ""))
        if eid in edge_patches:
            ep = edge_patches[eid]
            if not isinstance(ep, dict):
                raise ValueError(f"patch.edges[{eid!r}] must be an object")
            if "label" in ep and isinstance(ep["label"], str):
                edge["label"] = ep["label"]
            if "dashed" in ep and isinstance(ep["dashed"], bool):
                edge["dashed"] = ep["dashed"]
            if "hidden" in ep and isinstance(ep["hidden"], bool):
                edge["hidden"] = ep["hidden"]
    return updated


def atomic_finalize_artifact(
    spec_bytes: bytes,
    rendered_html: str,
    target_html_path: Path,
    *,
    profile: str = "showcase",
) -> dict[str, Any]:
    """Deliver HTML via atomic temp-file swap + disk re-read 9-gate check, preserving prior good HTML on failure."""
    target_html_path.parent.mkdir(parents=True, exist_ok=True)
    spec_sha256 = hashlib.sha256(spec_bytes).hexdigest()
    pre_gate = validate_9_gates(rendered_html, profile=profile)
    receipt_path = target_html_path.with_suffix(".finalize.json")

    if not pre_gate["ok"]:
        receipt = {
            "schemaVersion": 1,
            "ok": False,
            "command": "finalize",
            "profile": profile,
            "specification": {"sha256": spec_sha256, "bytes": len(spec_bytes)},
            "artifact": None,
            "checks": pre_gate["checks"],
            "visualReview": "not-requested",
        }
        _atomic_write_json(receipt_path, receipt)
        return receipt

    fd, tmp_name = tempfile.mkstemp(prefix=f".{target_html_path.name}.", suffix=".tmp", dir=str(target_html_path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(rendered_html)
            fh.flush()
            os.fsync(fh.fileno())
        reread_text = tmp_path.read_text(encoding="utf-8")
        post_gate = validate_9_gates(reread_text, profile=profile)
        if not post_gate["ok"]:
            tmp_path.unlink(missing_ok=True)
            raise RuntimeError("Post-write re-read failed 9-gate verification")
        artifact_bytes = reread_text.encode("utf-8")
        artifact_sha256 = hashlib.sha256(artifact_bytes).hexdigest()
        os.replace(str(tmp_path), str(target_html_path))
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    receipt = {
        "schemaVersion": 1,
        "ok": True,
        "command": "finalize",
        "profile": profile,
        "specification": {"sha256": spec_sha256, "bytes": len(spec_bytes)},
        "artifact": {"path": target_html_path.name, "sha256": artifact_sha256, "bytes": len(artifact_bytes)},
        "checks": post_gate["checks"],
        "visualReview": "not-requested",
    }
    _atomic_write_json(receipt_path, receipt)
    return receipt


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_p = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(str(tmp_p), 0o600)
        os.replace(str(tmp_p), str(path))
    except Exception:
        tmp_p.unlink(missing_ok=True)
        raise


def compare_immutable_drift(
    baseline_path: Path,
    run_findings: list[dict[str, Any]],
    *,
    fail_on: str = "high",
    run_out_path: Path | None = None,
) -> tuple[int, dict[str, Any]]:
    """Compare run findings against read-only findings.baseline.json without mutating baseline or leaking source."""
    norm_fail = fail_on.strip().lower()
    if norm_fail not in SEVERITY_RANK:
        return 2, {"ok": False, "error": f"Invalid fail_on severity threshold: {fail_on!r}"}
    if not isinstance(run_findings, list):
        return 2, {"ok": False, "error": "run_findings must be a list"}

    baseline_raw = baseline_path.read_bytes()
    baseline_sha_before = hashlib.sha256(baseline_raw).hexdigest()
    baseline_doc = json.loads(baseline_raw.decode("utf-8"))
    if not isinstance(baseline_doc, dict) or not isinstance(baseline_doc.get("findings"), list):
        return 2, {"ok": False, "error": "Invalid baseline JSON schema"}
    base_fps = {str(item["fingerprint"]) for item in baseline_doc["findings"] if isinstance(item, dict) and "fingerprint" in item}

    threshold_rank = SEVERITY_RANK[norm_fail]
    sanitized_run: list[dict[str, Any]] = []
    new_blocking: list[dict[str, Any]] = []

    for item in run_findings:
        if not isinstance(item, dict) or "fingerprint" not in item:
            return 2, {"ok": False, "error": "Invalid finding entry"}
        sev = str(item.get("severity", "")).strip().lower()
        if sev not in SEVERITY_RANK:
            return 2, {"ok": False, "error": f"Invalid finding severity: {sev!r}"}
        clean_item = {
            "fingerprint": str(item["fingerprint"]),
            "kind": str(item.get("kind", "coupling")),
            "severity": sev,
            "module": str(item.get("module", "")),
        }
        sanitized_run.append(clean_item)
        if clean_item["fingerprint"] not in base_fps and SEVERITY_RANK[sev] <= threshold_rank:
            new_blocking.append(clean_item)

    if run_out_path is not None:
        if run_out_path.resolve() == baseline_path.resolve():
            raise ValueError("findings.run.json must never overwrite findings.baseline.json")
        _atomic_write_json(run_out_path, {"schemaVersion": 1, "findings": sanitized_run})

    if hashlib.sha256(baseline_path.read_bytes()).hexdigest() != baseline_sha_before:
        raise RuntimeError("Immutable baseline changed during drift comparison")
    exit_code = 0 if not new_blocking else 1
    return exit_code, {
        "ok": exit_code == 0,
        "baseline_sha256": baseline_sha_before,
        "total_run_findings": len(sanitized_run),
        "new_blocking_count": len(new_blocking),
        "new_blocking": new_blocking,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Chaos Engine Diagram Studio & Drift Gate CLI")
    sub = ap.add_subparsers(dest="subcmd", required=True)

    p_chk = sub.add_parser("check-html")
    p_chk.add_argument("html_path", type=Path)
    p_chk.add_argument("--profile", default="showcase", choices=("standard", "showcase"))
    p_chk.add_argument("--finalize-out", type=Path, default=None)

    p_pat = sub.add_parser("apply-patch")
    p_pat.add_argument("spec_path", type=Path)
    p_pat.add_argument("patch_path", type=Path)
    p_pat.add_argument("--out", type=Path, required=True)

    p_drf = sub.add_parser("check-drift")
    p_drf.add_argument("baseline_path", type=Path)
    p_drf.add_argument("run_path", type=Path)
    p_drf.add_argument("--fail-on", default="high")
    p_drf.add_argument("--run-out", type=Path, default=None)

    args = ap.parse_args(argv)
    if args.subcmd == "check-html":
        raw_bytes = args.html_path.read_bytes()
        res = validate_9_gates(raw_bytes.decode("utf-8"), profile=args.profile)
        if args.finalize_out is not None:
            receipt = {
                "schemaVersion": 1,
                "ok": res["ok"],
                "command": "check-html",
                "profile": args.profile,
                "artifact": {
                    "path": args.html_path.name,
                    "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                    "bytes": len(raw_bytes),
                },
                "checks": res["checks"],
                "visualReview": "not-requested",
            }
            _atomic_write_json(args.finalize_out, receipt)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    if args.subcmd == "apply-patch":
        updated = apply_direct_edit_patch(
            json.loads(args.spec_path.read_text(encoding="utf-8")),
            json.loads(args.patch_path.read_text(encoding="utf-8")),
        )
        _atomic_write_json(args.out, updated)
        return 0
    if args.subcmd == "check-drift":
        run_doc = json.loads(args.run_path.read_text(encoding="utf-8"))
        findings = run_doc.get("findings") if isinstance(run_doc, dict) else run_doc
        rc, report = compare_immutable_drift(
            args.baseline_path,
            findings,
            fail_on=args.fail_on,
            run_out_path=args.run_out,
        )
        print(json.dumps(report, indent=2))
        return rc
    return 2


if __name__ == "__main__":
    sys.exit(main())
