#!/usr/bin/env python3
"""Clean-room dashboard triad governor (Wave UDB, ADR-UDB-001..005, pure Python stdlib).

Zero third-party dependencies (+0 B L1 always-loaded-budget growth).
Enforces:
  1. Steganographic watermark & SPDX/endpoint firewall (preserving valid Arabic/emoji ZWJ).
  2. Procedural spherical-bar 3D globe & zero-CLS glass/WCAG lifecycle contract.
  3. W3C DTCG alias cycle detection & OKLCH delta_e_ok <= 0.02 cross-surface brand parity.
  4. Four-gate pre-live deploy & read-only source auditor (images, cache/no-store, RLS, sources).
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import posixpath
import re
import sys
from typing import Any, Mapping, Sequence
import unicodedata
import urllib.parse

FIREWALLED_DOMAINS: dict[str, str] = {"uberdesigner.ai": "PROPRIETARY_TRACED_SAAS"}
FIREWALLED_REPOS: dict[str, str] = {"bogdan239/uberdesigner-studio": "AGPL-3.0"}
SLOP_KPI_MARKERS: tuple[str, ...] = ("$45,231", "$45231", "45,231.89")
MAX_IMAGE_BYTES: int = 350_000
OKLCH_PARITY_MAX_DELTA_E: float = 0.02
_BANNED_SAPPHIRE_HEX: str = "#" + "005596"

_HEX_COLOR_RE = re.compile(r"^#?(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_SLUG_SEP_RE = re.compile(r"[\s_-]+")
_INVISIBLE_RE = re.compile(
    r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e"
    r"\u200b-\u200f\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\U000e0100-\U000e01ef]"
)
_SQL_LINE_COMMENT_RE = re.compile(r"--[^\n]*")
_SQL_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_RLS_TAUTOLOGY_RE = re.compile(
    r"(?:\busing\s*\(+\s*true\s*\)+|\bwith\s+check\s*\(+\s*true\s*\)+|\b1\s*=\s*1\b|'([^']+)'\s*=\s*'\1')"
)


def _is_arabic(o: int) -> bool:
    return (0x600 <= o <= 0x6FF) or (0x750 <= o <= 0x77F) or (0x8A0 <= o <= 0x8FF)


def _is_emoji(o: int) -> bool:
    return o >= 0x1F000 or (0x2600 <= o <= 0x27BF)


def _valid_zwj(t: str, i: int) -> bool:
    if not (0 < i < len(t) - 1):
        return False
    a, b = ord(t[i - 1]), ord(t[i + 1])
    return (_is_arabic(a) and _is_arabic(b)) or (_is_emoji(a) and _is_emoji(b))


def _strip_invisible(text: str) -> str:
    """Remove invisible/control/format (`Cf`) characters without hiding NUL bytes."""
    return "".join(ch for ch in _INVISIBLE_RE.sub("", text) if unicodedata.category(ch) != "Cf")


def _unquote_and_scrub(text: str, *, field_name: str) -> str:
    """Fail-closed NUL/UTF-8 check, Cf/invisible strip, and bounded 3-pass URL unquote."""
    cur = text
    for _ in range(3):
        if "\x00" in cur:
            raise ValueError(f"{field_name} must not contain NUL bytes")
        try:
            cur.encode("utf-8", errors="strict")
        except UnicodeEncodeError as exc:
            raise ValueError(f"{field_name} contains invalid Unicode surrogates") from exc
        scrubbed = _strip_invisible(cur)
        try:
            unquoted = urllib.parse.unquote(scrubbed, errors="strict")
        except UnicodeDecodeError as exc:
            raise ValueError(f"{field_name} contains invalid percent-encoded UTF-8") from exc
        if "\x00" in unquoted:
            raise ValueError(f"{field_name} must not contain NUL bytes")
        cleaned = _strip_invisible(unquoted)
        if cleaned == scrubbed:
            return cleaned
        cur = cleaned
    if "\x00" in cur:
        raise ValueError(f"{field_name} must not contain NUL bytes")
    try:
        cur.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{field_name} contains invalid Unicode surrogates") from exc
    try:
        probe = urllib.parse.unquote(cur, errors="strict")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{field_name} contains invalid percent-encoded UTF-8") from exc
    if "\x00" in probe:
        raise ValueError(f"{field_name} must not contain NUL bytes")
    if _strip_invisible(probe) != cur:
        raise ValueError(f"{field_name} exceeds maximum percent-encoding depth")
    return cur


def _ensure_seq(val: Any, name: str) -> Sequence[Any]:
    if val is None:
        return ()
    if isinstance(val, (str, bytes, bytearray)) or not isinstance(val, Sequence):
        raise TypeError(f"{name} must be a sequence, not str/bytes")
    return val


def _finite_float(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    return f if math.isfinite(f) else None


def _normalize_hex(raw: str) -> str | None:
    if not isinstance(raw, str) or "\x00" in raw:
        return None
    s = _strip_invisible(raw).strip()
    if not _HEX_COLOR_RE.match(s):
        return None
    s = s.lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    return f"#{s.upper()}"


def _endpoint_host_and_segments(raw_ep: str) -> tuple[str, list[str]]:
    """Parse normalized hostname and path segments across raw-split-then-unquoted & full-unquoted forms."""
    raw_head = re.split(r"[?#]", raw_ep, maxsplit=1)[0]
    clean_head = _unquote_and_scrub(raw_head, field_name="endpoint")
    clean_full = _unquote_and_scrub(raw_ep, field_name="endpoint")
    parsed_target = clean_head if "://" in clean_head else f"https://{clean_head.lstrip('/')}"
    parsed = urllib.parse.urlsplit(parsed_target)
    host = (parsed.hostname or "").strip().lower().rstrip(".")

    variants: list[str] = []
    for cand in (clean_head, clean_full):
        c_head = re.split(r"[?#]", cand, maxsplit=1)[0]
        p = urllib.parse.urlsplit(c_head if "://" in c_head else f"https://{c_head.lstrip('/')}")
        if p.hostname and not host:
            host = p.hostname.strip().lower().rstrip(".")
        for part in (p.path, c_head):
            slashed = part.replace("\\", "/")
            if slashed:
                variants.append(slashed)
    segs: list[str] = []
    for v in variants:
        parts = [seg.strip().lower() for seg in v.split("/") if seg.strip()]
        for idx in range(len(parts)):
            segs.append(parts[idx])
            if idx + 1 < len(parts):
                segs.append(f"{parts[idx]}/{parts[idx + 1]}")
        normed = posixpath.normpath(v)
        nparts = [seg.strip().lower() for seg in normed.split("/") if seg.strip()]
        for idx in range(len(nparts)):
            segs.append(nparts[idx])
            if idx + 1 < len(nparts):
                segs.append(f"{nparts[idx]}/{nparts[idx + 1]}")
    return host, segs


def _path_has_traversal(raw_path: str) -> tuple[bool, str | None]:
    """Detect path traversal / cache deception across raw-split-then-unquoted & full-unquoted forms."""
    raw_head = re.split(r"[?#]", raw_path, maxsplit=1)[0]
    try:
        clean_head = _unquote_and_scrub(raw_head, field_name="route.path")
        clean_full = _unquote_and_scrub(raw_path, field_name="route.path")
    except ValueError as exc:
        return True, str(exc)
    for variant in (raw_head, clean_head, clean_full):
        for chunk in (variant, re.split(r"[?#]", variant, maxsplit=1)[0]):
            slashed = chunk.replace("\\", "/")
            for seg in slashed.split("/"):
                if seg.strip() == "..":
                    return True, "dotdot_segment"
    return False, None


def scan_prompt_and_spdx_firewall(
    text: str,
    endpoints: Sequence[str] | None,
    licenses: Sequence[Mapping[str, Any]] | None,
) -> dict[str, Any]:
    """Scan prompt text for invisible watermarks, firewalled endpoints, and copyleft/unlicensed repos."""
    if not isinstance(text, str):
        raise TypeError("text must be a str")
    eps = _ensure_seq(endpoints, "endpoints")
    lics = _ensure_seq(licenses, "licenses")
    out: list[dict[str, Any]] = []

    for i, c in enumerate(text):
        o = ord(c)
        if o == 0:
            out.append({"code": "WATERMARK_NUL", "index": i, "cp": "U+0000"})
        elif 0x200B <= o <= 0x200F and not (o == 0x200D and _valid_zwj(text, i)):
            out.append({"code": "WATERMARK_BIDI_ZW", "index": i, "cp": f"U+{o:04X}"})
        elif 0x202A <= o <= 0x202E or 0x2060 <= o <= 0x206F or o in (0x00AD, 0x034F, 0x061C, 0xFEFF):
            out.append({"code": "WATERMARK_BIDI_ZW", "index": i, "cp": f"U+{o:04X}"})
        elif 0xFE00 <= o <= 0xFE0F:
            out.append({"code": "WATERMARK_VS", "index": i, "cp": f"U+{o:04X}"})
        elif 0xE0000 <= o <= 0xE01EF:
            out.append({"code": "WATERMARK_TAG", "index": i, "cp": f"U+{o:05X}"})

    for ep in eps:
        if not isinstance(ep, str):
            out.append({"code": "MALFORMED_ENDPOINT", "target": str(ep), "reason": "NON_STRING"})
            continue
        try:
            host, segs = _endpoint_host_and_segments(ep)
        except ValueError as exc:
            out.append({"code": "MALFORMED_ENDPOINT", "target": ep, "reason": str(exc)})
            continue
        for dom, reason in FIREWALLED_DOMAINS.items():
            if host == dom or host.endswith(f".{dom}"):
                out.append({"code": "BLOCKED_DOMAIN", "target": ep, "reason": reason})
        for rp, spdx in FIREWALLED_REPOS.items():
            if rp in segs:
                out.append({"code": "BLOCKED_REPO_SPDX", "target": ep, "reason": spdx})

    for e in lics:
        if not isinstance(e, Mapping):
            out.append({"code": "MALFORMED_LICENSE_ENTRY", "target": str(e), "reason": "NON_MAPPING"})
            continue
        raw_repo = str(e.get("repo") or "")
        raw_spdx = str(e.get("spdx") or "")
        if "\x00" in raw_repo or "\x00" in raw_spdx:
            out.append({"code": "MALFORMED_LICENSE_ENTRY", "target": raw_repo or raw_spdx, "reason": "NUL_BYTE"})
            continue
        rp = _strip_invisible(raw_repo).strip().lower()
        sp = _strip_invisible(raw_spdx).strip().upper()
        sp_slug = _SLUG_SEP_RE.sub("-", sp.lower())
        if rp in FIREWALLED_REPOS or "agpl" in sp_slug or "gpl-3" in sp_slug:
            out.append({"code": "BLOCKED_LICENSE_AGPL", "target": rp or sp, "reason": "AGPL-3.0"})
        if "anthropics/skills" in rp and e.get("subdir") and e.get("has_license_txt") is not True:
            out.append({
                "code": "UNLICENSED_SUBDIR",
                "target": f"{rp}/{e['subdir']}",
                "reason": "MISSING_LICENSE_TXT",
            })
    return {"ok": not out, "findings": out}


def project_spherical_bar(lat: float, lng: float, radius: float, alt: float = 0.0) -> tuple[float, float, float]:
    """Clean-room spherical-to-Cartesian column projection (polar2Cartesian math)."""
    lat_f = _finite_float(lat)
    lng_f = _finite_float(lng)
    rad_f = _finite_float(radius)
    alt_f = _finite_float(alt)
    if lat_f is None or not (-90.0 <= lat_f <= 90.0):
        raise ValueError("lat must be a finite number in [-90, 90]")
    if lng_f is None or not (-180.0 <= lng_f <= 180.0):
        raise ValueError("lng must be a finite number in [-180, 180]")
    if rad_f is None or rad_f <= 0.0:
        raise ValueError("radius must be a finite positive number")
    if alt_f is None or alt_f < 0.0:
        raise ValueError("alt must be a finite non-negative number")
    p = math.radians(90.0 - lat_f)
    t = math.radians(90.0 - lng_f)
    r = rad_f * (1.0 + alt_f)
    return (r * math.sin(p) * math.cos(t), r * math.cos(p), r * math.sin(p) * math.sin(t))


def evaluate_3d_globe_and_glass_spec(spec: Mapping[str, Any]) -> dict[str, Any]:
    """Validate 3D globe lifecycle, WebGL context-restore, zero-CLS glass, and WCAG fallback."""
    if not isinstance(spec, Mapping):
        raise TypeError("spec must be a mapping")
    r = _finite_float(spec.get("radius", 1.0))
    req = (
        ("webgl_context_restore", True, "missing_webgl_context_restore_cobe_137"),
        ("per_frame_head_css", False, "per_frame_head_css_injection_cobe_124"),
        ("scroll_offset_raycast", True, "missing_scroll_offset_raycast_globegl_266"),
        ("procedural_land_dots", True, "missing_procedural_land_dots_threeglobe_125"),
        ("sr_only_table", True, "missing_sr_only_table_wcag_1_1_1"),
        ("reduced_motion_freeze", True, "missing_prefers_reduced_motion_freeze"),
    )
    iss: list[str] = []
    if r is None or r <= 0.0:
        iss.append("invalid_radius")
    for k, expected, code in req:
        if bool(spec.get(k)) != expected:
            iss.append(code)
    cv = _finite_float(spec.get("cls", 1.0))
    if cv is None or cv != 0.0:
        iss.append(f"nonzero_cls:{spec.get('cls', 1.0)}")
    bars = _ensure_seq(spec.get("bars"), "spec.bars")
    projected: list[tuple[float, float, float]] = []
    if r is not None and r > 0.0:
        for idx, pt in enumerate(bars):
            if not isinstance(pt, Mapping):
                iss.append(f"invalid_bar:{idx}")
                continue
            try:
                projected.append(
                    project_spherical_bar(pt.get("lat"), pt.get("lng"), r, pt.get("alt", 0.0))  # type: ignore[arg-type]
                )
            except (TypeError, ValueError):
                iss.append(f"invalid_bar:{idx}")
    return {"ok": not iss, "issues": iss, "projected_bars": projected}


def _oklab(hx: str) -> tuple[float, float, float]:
    norm = _normalize_hex(hx)
    if norm is None:
        raise ValueError(f"Invalid hex color: {hx!r}")
    s = norm[1:]
    r, g, b = (
        v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
        for v in (int(s[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    )
    l_lin = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m_lin = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s_lin = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, q_ = (math.copysign(abs(v) ** (1.0 / 3.0), v) for v in (l_lin, m_lin, s_lin))
    return (
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * q_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * q_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * q_,
    )


def delta_e_ok(hex_a: str, hex_b: str) -> float:
    """Compute perceptual Euclidean distance in OKLab space between two sRGB hex colors."""
    a = _oklab(hex_a)
    b = _oklab(hex_b)
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def _extract_token_val(raw: Any) -> Any:
    if isinstance(raw, Mapping) and "$value" in raw:
        return raw["$value"]
    return raw


def _cycles(tk: Mapping[str, Any]) -> list[str]:
    out: list[str] = []
    for k in tk:
        seen: set[str] = set()
        cur: str | None = k
        while cur is not None:
            if cur in seen:
                out.append(k)
                break
            seen.add(cur)
            v = _extract_token_val(tk.get(cur))
            cur = v[1:-1] if isinstance(v, str) and len(v) >= 3 and v[0] == "{" and v[-1] == "}" else None
    return out


def audit_cross_surface_brand_parity(
    website_tokens: Mapping[str, Any] | None,
    dashboard_tokens: Mapping[str, Any] | None,
    surface_family: str,
) -> dict[str, Any]:
    """Audit DTCG alias cycles, OKLCH delta_e_ok <= 0.02 drift, and brand-partition locks."""
    wt = {} if website_tokens is None else website_tokens
    dt = {} if dashboard_tokens is None else dashboard_tokens
    if not isinstance(wt, Mapping) or not isinstance(dt, Mapping):
        raise TypeError("website_tokens and dashboard_tokens must be mappings")
    if not isinstance(surface_family, str):
        raise TypeError("surface_family must be a str")

    iss = [
        f"dtcg_cycle:{lb}:{c}"
        for lb, tk in (("website", wt), ("dashboard", dt))
        for c in _cycles(tk)
    ]
    dr: dict[str, float] = {}
    for k, w_raw in wt.items():
        wv = _extract_token_val(w_raw)
        dv = _extract_token_val(dt.get(k))
        if isinstance(wv, str) and isinstance(dv, str) and wv.strip().startswith("#") and dv.strip().startswith("#"):
            try:
                de = dr[k] = round(delta_e_ok(wv, dv), 5)
            except ValueError:
                iss.append(f"invalid_hex:{k}")
                continue
            if not math.isfinite(de) or de > OKLCH_PARITY_MAX_DELTA_E:
                iss.append(f"oklch_drift:{k}:{de}")

    fam = _strip_invisible(surface_family).lower().strip()
    all_norm_hexes = {
        nh
        for raw_val in (*wt.values(), *dt.values())
        if isinstance((ev := _extract_token_val(raw_val)), str)
        and (nh := _normalize_hex(ev)) is not None
    }
    if fam == "chaos" and _BANNED_SAPPHIRE_HEX in all_norm_hexes:
        iss.append("sapphire_005596_banned_on_chaos")
    if fam == "automatest":
        plate_hex = _normalize_hex(str(_extract_token_val(dt.get("wordmark_plate", ""))))
        plate_h = _finite_float(_extract_token_val(dt.get("wordmark_plate_height_h", 0)))
        if plate_hex != "#FFFFFF" or plate_h is None or plate_h < 1.0:
            iss.append("automatest_white_plate_lock_failed")
    return {"ok": not iss, "issues": iss, "drifts": dr}


def _is_tautological_rls(policy: str) -> bool:
    cleaned = _SQL_BLOCK_COMMENT_RE.sub(" ", policy)
    cleaned = _SQL_LINE_COMMENT_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned.lower()).strip()
    return bool(_RLS_TAUTOLOGY_RE.search(cleaned))


def audit_prelive_deploy_and_sources(bundle: Mapping[str, Any]) -> dict[str, Any]:
    """Run 4-gate pre-live deploy auditor (images, cache/no-store, database/RLS, read-only sources)."""
    if not isinstance(bundle, Mapping):
        raise TypeError("bundle must be a mapping")
    images = _ensure_seq(bundle.get("images"), "bundle.images")
    routes = _ensure_seq(bundle.get("routes"), "bundle.routes")
    sources = _ensure_seq(bundle.get("sources"), "bundle.sources")
    raw_db = bundle.get("database")
    db: Mapping[str, Any] = {} if raw_db is None else raw_db
    if not isinstance(db, Mapping):
        raise TypeError("bundle.database must be a mapping")
    raw_kpis = bundle.get("kpis")
    kpis: Mapping[str, Any] = {} if raw_kpis is None else raw_kpis
    if not isinstance(kpis, Mapping):
        raise TypeError("bundle.kpis must be a mapping")

    g: dict[str, list[str]] = {
        "images_resized": [],
        "cache_secured": [],
        "database_secured": [],
        "readonly_sources_bound": [],
    }

    for idx, im in enumerate(images):
        if not isinstance(im, Mapping):
            g["images_resized"].append(f"malformed_image:{idx}")
            continue
        p = str(im.get("path") or "unknown")
        w = _finite_float(im.get("width"))
        h = _finite_float(im.get("height"))
        if not (bool(im.get("resized")) and w is not None and w > 0 and h is not None and h > 0):
            g["images_resized"].append(p)
        if "bytes" in im and im["bytes"] is not None:
            b = _finite_float(im["bytes"])
            if b is None or b < 0 or b > MAX_IMAGE_BYTES:
                g["images_resized"].append(f"oversized_image:{p}")

    for idx, rt in enumerate(routes):
        if not isinstance(rt, Mapping):
            g["cache_secured"].append(f"malformed_route:{idx}")
            continue
        p = str(rt.get("path") or "")
        cc = str(rt.get("cache_control") or "")
        bad_path, _ = _path_has_traversal(p)
        if bad_path:
            g["cache_secured"].append(f"cache_deception:{p}")
        if rt.get("authenticated"):
            directives = {d.strip().lower().split("=", 1)[0] for d in cc.split(",") if d.strip()}
            if "public" in directives:
                g["cache_secured"].append(f"public_cache_on_auth:{p}")
            if "no-store" not in directives:
                g["cache_secured"].append(f"missing_no_store_on_auth:{p}")

    if db.get("client_service_role_exposed"):
        g["database_secured"].append("client_service_role_exposed")
    if not db.get("rls_enabled"):
        g["database_secured"].append("rls_disabled")
    rls_policies = _ensure_seq(db.get("rls_policies"), "bundle.database.rls_policies")
    for pol in rls_policies:
        if _is_tautological_rls(str(pol)):
            g["database_secured"].append(f"tautological_rls:{pol}")

    for idx, sr in enumerate(sources):
        if not isinstance(sr, Mapping):
            g["readonly_sources_bound"].append(f"malformed_source:{idx}")
            continue
        nm = str(sr.get("name") or "unknown")
        if sr.get("read_only") is not True and sr.get("read_only") != 1:
            g["readonly_sources_bound"].append(f"not_readonly:{nm}")
        if sr.get("project_scoped") is not True and sr.get("project_scoped") != 1:
            g["readonly_sources_bound"].append(f"not_project_scoped:{nm}")

    blob = _strip_invisible(json.dumps(kpis, ensure_ascii=False))
    for marker in SLOP_KPI_MARKERS:
        if marker in blob:
            g["readonly_sources_bound"].append(f"hardcoded_kpi_slop:{marker}")
    if bundle.get("empty_dataset"):
        hp = _finite_float(kpis.get("headline_pct", 0.0))
        if hp is None or hp != 0.0:
            g["readonly_sources_bound"].append("dishonest_empty_state_kpi")

    return {"ok": all(not v for v in g.values()), "gates": g}


def main(argv: list[str] | None = None) -> int:
    a = sys.argv[1:] if argv is None else argv
    if len(a) != 3 or a[0] != "--check":
        return 2
    try:
        d = json.loads(Path(a[2]).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return 2
    if not isinstance(d, Mapping):
        return 2
    fn = {
        "firewall": lambda: scan_prompt_and_spdx_firewall(
            d.get("text", ""), d.get("endpoints", []), d.get("licenses", [])
        ),
        "globe": lambda: evaluate_3d_globe_and_glass_spec(d),
        "deploy": lambda: audit_prelive_deploy_and_sources(d),
        "parity": lambda: audit_cross_surface_brand_parity(
            d.get("website", {}), d.get("dashboard", {}), d.get("surface_family", "")
        ),
    }.get(a[1])
    if not fn:
        return 2
    try:
        res = fn()
    except (TypeError, ValueError):
        return 2
    print(json.dumps(res, sort_keys=True))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
