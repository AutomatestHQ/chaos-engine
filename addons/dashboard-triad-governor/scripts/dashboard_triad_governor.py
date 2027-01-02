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

_HEX_COLOR_RE = re.compile(r"^#?(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_SLUG_SEP_RE = re.compile(r"[\s_-]+")
_INVISIBLE_FILLERS: frozenset[int] = frozenset({
    0x00AD, 0x034F, 0x061C, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x180E, 0x3164, 0xFEFF, 0xFFA0,
})
_INVISIBLE_RE = re.compile(
    r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e"
    r"\u200b-\u200f\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\U000e0100-\U000e01ef]"
)
_UTS46_DOTS_TABLE = str.maketrans({"\u3002": ".", "\uff0e": ".", "\uff61": "."})
_WHATWG_STRIP_RE = re.compile(r"[\t\r\n]+")
_SPECIAL_SCHEME_RE = re.compile(r"^(https?|wss?|ftp|ssh|git|git\+[a-z0-9.+-]+):[/\\]*", re.IGNORECASE)
_SCP_GIT_RE = re.compile(r"^(?:[^/@:\s]+@)?([^/:\s]+):([^/\s].*)$")
_NON_PORT_COLON_RE = re.compile(r":(?![0-9]+(?:/|$))")
_PG_IDENT_RE = re.compile(r"[A-Za-z_\x80-\U0010ffff][A-Za-z0-9_$\x80-\U0010ffff]*")
_PG_DOLLAR_TAG_RE = re.compile(r"\$(?:[A-Za-z_\x80-\U0010ffff][A-Za-z0-9_\x80-\U0010ffff]*)?\$")
_COPYLEFT_SPDX_RE = re.compile(r"agpl|\bgpl[-_v\s]*3\b", re.IGNORECASE)
_RLS_TAUTOLOGY_RE = re.compile(
    r"(?:"
    r"\b(?:using|with\s+check)\s*\(+\s*(?:true(?:\s*::\s*bool(?:ean)?)?|not\s*\(?\s*false(?:\s*::\s*bool(?:ean)?)?\s*\)?)\s*\)+"
    r"|\bor\s+\(*\s*(?:true(?:\s*::\s*bool(?:ean)?)?|not\s*\(?\s*false(?:\s*::\s*bool(?:ean)?)?\s*\)?)\b"
    r"|\b(?:true(?:\s*::\s*bool(?:ean)?)?|not\s*\(?\s*false(?:\s*::\s*bool(?:ean)?)?\s*\)?)\s*\)*\s+or\b"
    r"|\b(\d+)\s*=\s*\1\b"
    r"|\b(true|false)\s*=\s*\2\b"
    r"|'([^']*)'\s*=\s*'\3'"
    r")"
)


def _is_arabic(c: str) -> bool:
    o = ord(c)
    if unicodedata.category(c) not in ("Lo", "Lm"):
        return False
    return (0x600 <= o <= 0x6FF) or (0x750 <= o <= 0x77F) or (0x8A0 <= o <= 0x8FF)


def _is_emoji(c: str) -> bool:
    o = ord(c)
    if unicodedata.category(c) == "Cf":
        return False
    return (0x2600 <= o <= 0x27BF) or (0x1F000 <= o <= 0x1FAFF)


def _valid_zwj(t: str, i: int) -> bool:
    if not (0 < i < len(t) - 1):
        return False
    a, b = t[i - 1], t[i + 1]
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


def _strict_bool(val: Any) -> bool | None:
    """Accept only bool or exact integer 0/1; fail closed on strings like 'false'."""
    if isinstance(val, bool):
        return val
    if isinstance(val, int) and val in (0, 1):
        return bool(val)
    return None


def _finite_float(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    return f if math.isfinite(f) else None


def _normalize_hex(raw: str) -> str | None:
    """Normalize 3/4/6/8-digit CSS hex to canonical 6-digit `#RRGGBB`."""
    if not isinstance(raw, str) or "\x00" in raw:
        return None
    s = _strip_invisible(raw).strip()
    if not _HEX_COLOR_RE.match(s):
        return None
    s = s.lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    elif len(s) == 4:
        s = "".join(c * 2 for c in s[:3])
    elif len(s) == 8:
        s = s[:6]
    return f"#{s.upper()}"


def _normalize_opaque_hex(raw: str) -> str | None:
    """Normalize CSS hex requiring 100% opacity (3/6-digit, or 4/8-digit with F/FF alpha)."""
    if not isinstance(raw, str) or "\x00" in raw:
        return None
    s = _strip_invisible(raw).strip()
    if not _HEX_COLOR_RE.match(s):
        return None
    s = s.lstrip("#").upper()
    if len(s) == 3:
        return f"#{''.join(c * 2 for c in s)}"
    if len(s) == 6:
        return f"#{s}"
    if len(s) == 4:
        return f"#{''.join(c * 2 for c in s[:3])}" if s[3] == "F" else None
    if len(s) == 8:
        return f"#{s[:6]}" if s[6:8] == "FF" else None
    return None


def _normalize_host(raw_host: str) -> set[str]:
    """Normalize host with NFKC, UTS#46 dot folding, and IDNA ASCII/Unicode forms."""
    out: set[str] = set()
    folded = unicodedata.normalize("NFKC", _strip_invisible(raw_host)).translate(_UTS46_DOTS_TABLE).strip().lower().rstrip(".")
    if not folded:
        return out
    out.add(folded)
    try:
        ascii_host = folded.encode("idna").decode("ascii").lower().rstrip(".")
        if ascii_host:
            out.add(ascii_host)
            decoded = ascii_host.encode("ascii").decode("idna").lower().rstrip(".")
            if decoded:
                out.add(decoded)
    except UnicodeError:
        pass
    return out


def _extract_repo_pairs(path_text: str) -> set[str]:
    """Extract normalized `owner/repo` pairs (stripping `;param`, `.git`, and folding `_` -> `-`)."""
    out: set[str] = set()
    cleaned = path_text.replace("\\", "/")
    colon_folded = _NON_PORT_COLON_RE.sub("/", cleaned)
    for raw_cand in (cleaned, colon_folded):
        stripped_segs = [seg.split(";", 1)[0].strip().lower() for seg in raw_cand.split("/")]
        rebuilt = "/".join(seg for seg in stripped_segs if seg)
        for candidate in (rebuilt, posixpath.normpath(rebuilt) if rebuilt else ""):
            parts = [seg.strip().lower() for seg in candidate.split("/") if seg.strip()]
            for idx in range(len(parts)):
                cur = parts[idx]
                cur_nogit = cur[:-4] if cur.endswith(".git") else cur
                out.add(cur_nogit)
                out.add(cur_nogit.replace("_", "-"))
                if idx + 1 < len(parts):
                    nxt = parts[idx + 1]
                    nxt_nogit = nxt[:-4] if nxt.endswith(".git") else nxt
                    out.add(f"{cur}/{nxt_nogit}")
                    out.add(f"{cur.replace('_', '-')}/{nxt_nogit.replace('_', '-')}")
    return out


def _normalize_scp_to_url(s: str) -> str:
    """Normalize WHATWG special schemes and git SCP syntax (`user@host:owner/repo`) into URL form."""
    if "\x00" in s:
        raise ValueError("endpoint must not contain NUL bytes")
    st = _WHATWG_STRIP_RE.sub("", s).strip()
    sm = _SPECIAL_SCHEME_RE.match(st)
    if sm:
        rest = st[sm.end() :].lstrip("/\\")
        return f"{sm.group(1).lower()}://{rest}"
    if "://" in st:
        return st
    m = _SCP_GIT_RE.match(st)
    if m:
        return f"ssh://{m.group(1)}/{m.group(2)}"
    return f"https://{st.lstrip('/')}"


def _endpoint_hosts_and_segments(raw_ep: str) -> tuple[set[str], set[str]]:
    """Collect ALL candidate hosts and repo segments across raw, backslash-folded, and unquoted forms."""
    if "\x00" in raw_ep:
        raise ValueError("endpoint must not contain NUL bytes")
    raw_clean = _strip_invisible(raw_ep).strip()
    raw_head = re.split(r"[?#]", raw_ep, maxsplit=1)[0]
    clean_head = _unquote_and_scrub(raw_head, field_name="endpoint")
    clean_full = _unquote_and_scrub(raw_ep, field_name="endpoint")

    parse_candidates: list[str] = []
    for base in (raw_clean, raw_head, clean_head, clean_full):
        b = base.strip()
        if not b:
            continue
        parse_candidates.append(b)
        parse_candidates.append(b.replace("\\", "/"))
        parse_candidates.append(re.split(r"[?#]", b, maxsplit=1)[0])
        parse_candidates.append(re.split(r"[?#]", b.replace("\\", "/"), maxsplit=1)[0])

    hosts: set[str] = set()
    segs: set[str] = set()
    for cand in parse_candidates:
        url_form = _normalize_scp_to_url(cand)
        try:
            parsed = urllib.parse.urlsplit(url_form)
        except ValueError as exc:
            raise ValueError(f"endpoint has invalid URL syntax: {exc}") from exc
        if parsed.hostname:
            hosts.update(_normalize_host(parsed.hostname))
            try:
                uq_host = _unquote_and_scrub(parsed.hostname, field_name="endpoint.host")
                hosts.update(_normalize_host(uq_host))
            except ValueError:
                pass
        if parsed.netloc and "@" in parsed.netloc:
            after_at = parsed.netloc.rsplit("@", 1)[1].split(":", 1)[0]
            hosts.update(_normalize_host(after_at))
        if parsed.netloc:
            netloc_with_path = f"{_NON_PORT_COLON_RE.sub('/', parsed.netloc)}{parsed.path}"
            segs.update(_extract_repo_pairs(netloc_with_path))
        if parsed.path:
            segs.update(_extract_repo_pairs(parsed.path))
        segs.update(_extract_repo_pairs(cand))
    return hosts, segs


def _path_has_traversal(raw_path: str) -> tuple[bool, str | None]:
    """Detect path traversal / cache deception (including `;` path params) across unquoted forms."""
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
                base_seg = seg.split(";", 1)[0].strip()
                if base_seg == "..":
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
        elif 0xE0000 <= o <= 0xE01EF:
            out.append({"code": "WATERMARK_TAG", "index": i, "cp": f"U+{o:05X}"})
        elif 0xFE00 <= o <= 0xFE0F:
            out.append({"code": "WATERMARK_VS", "index": i, "cp": f"U+{o:04X}"})
        elif o == 0x200D:
            if not _valid_zwj(text, i):
                out.append({"code": "WATERMARK_BIDI_ZW", "index": i, "cp": "U+200D"})
        elif (
            unicodedata.category(c) == "Cf"
            or 0x200B <= o <= 0x200F
            or 0x202A <= o <= 0x202E
            or 0x2060 <= o <= 0x206F
            or o in _INVISIBLE_FILLERS
        ):
            cp = f"U+{o:05X}" if o > 0xFFFF else f"U+{o:04X}"
            out.append({"code": "WATERMARK_BIDI_ZW", "index": i, "cp": cp})

    for ep in eps:
        if not isinstance(ep, str):
            out.append({"code": "MALFORMED_ENDPOINT", "target": str(ep), "reason": "NON_STRING"})
            continue
        try:
            hosts, segs = _endpoint_hosts_and_segments(ep)
        except ValueError as exc:
            out.append({"code": "MALFORMED_ENDPOINT", "target": ep, "reason": str(exc)})
            continue
        for dom, reason in FIREWALLED_DOMAINS.items():
            if any(h == dom or h.endswith(f".{dom}") for h in hosts):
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
        rp_clean = _strip_invisible(raw_repo).strip().lower()
        repo_pairs = _extract_repo_pairs(_normalize_scp_to_url(rp_clean)) if rp_clean else set()
        sp_clean = _strip_invisible(raw_spdx).strip()
        sp_slug = _SLUG_SEP_RE.sub("-", sp_clean.lower())
        if (
            rp_clean in FIREWALLED_REPOS
            or any(rp in repo_pairs for rp in FIREWALLED_REPOS)
            or bool(_COPYLEFT_SPDX_RE.search(sp_clean))
            or "agpl" in sp_slug
            or "gpl-3" in sp_slug
        ):
            out.append({"code": "BLOCKED_LICENSE_AGPL", "target": rp_clean or sp_clean, "reason": "AGPL-3.0"})
        if ("anthropics/skills" in rp_clean or "anthropics/skills" in repo_pairs) and e.get("subdir") and e.get("has_license_txt") is not True:
            out.append({
                "code": "UNLICENSED_SUBDIR",
                "target": f"{rp_clean}/{e['subdir']}",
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
        val = _strict_bool(spec.get(k)) if k in spec else (False if not expected else None)
        if val is None or val != expected:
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


def _flatten_dtcg(tokens: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    """Flatten nested W3C DTCG token groups into dotted keys."""
    out: dict[str, Any] = {}
    for k, v in tokens.items():
        if not isinstance(k, str) or k.startswith("$"):
            continue
        full_key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, Mapping):
            if "$value" in v:
                out[full_key] = v["$value"]
            else:
                out.update(_flatten_dtcg(v, full_key))
        else:
            out[full_key] = v
    return out


def _cycles(tk: Mapping[str, Any]) -> list[str]:
    flat = _flatten_dtcg(tk)
    out: list[str] = []
    for k in flat:
        seen: set[str] = set()
        cur: str | None = k
        while cur is not None:
            if cur in seen:
                out.append(k)
                break
            seen.add(cur)
            v = flat.get(cur)
            if isinstance(v, str):
                vs = _strip_invisible(v).strip()
                cur = vs[1:-1].strip() if len(vs) >= 3 and vs[0] == "{" and vs[-1] == "}" else None
            else:
                cur = None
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

    wt_flat = _flatten_dtcg(wt)
    dt_flat = _flatten_dtcg(dt)
    iss = [
        f"dtcg_cycle:{lb}:{c}"
        for lb, tk in (("website", wt), ("dashboard", dt))
        for c in _cycles(tk)
    ]
    dr: dict[str, float] = {}
    for k, wv in wt_flat.items():
        dv = dt_flat.get(k)
        if isinstance(wv, str) and isinstance(dv, str):
            w_clean = _strip_invisible(wv).strip()
            d_clean = _strip_invisible(dv).strip()
            if w_clean.startswith("#") and d_clean.startswith("#"):
                try:
                    de = dr[k] = round(delta_e_ok(w_clean, d_clean), 5)
                except ValueError:
                    iss.append(f"invalid_hex:{k}")
                    continue
                if not math.isfinite(de) or de > OKLCH_PARITY_MAX_DELTA_E:
                    iss.append(f"oklch_drift:{k}:{de}")

    fam = _strip_invisible(surface_family).lower().strip()
    all_norm_hexes = {
        nh
        for ev in (*wt_flat.values(), *dt_flat.values())
        if isinstance(ev, str) and (nh := _normalize_hex(ev)) is not None
    }
    if fam == "chaos" and _BANNED_SAPPHIRE_HEX in all_norm_hexes:
        iss.append("sapphire_005596_banned_on_chaos")
    if fam == "automatest":
        plate_hex = _normalize_opaque_hex(str(dt_flat.get("wordmark_plate", "")))
        plate_h = _finite_float(dt_flat.get("wordmark_plate_height_h", 0))
        if plate_hex != "#FFFFFF" or plate_h is None or plate_h < 1.0:
            iss.append("automatest_white_plate_lock_failed")
    return {"ok": not iss, "issues": iss, "drifts": dr}


def _strip_nested_sql_comments(sql: str) -> str:
    """Single-pass PostgreSQL lexer stripping `--` and nested `/* ... */` comments fail-closed."""
    out: list[str] = []
    i = 0
    n = len(sql)
    depth = 0
    in_quote = False
    escape_str = False
    in_dquote = False
    while i < n:
        if depth > 0:
            if i + 1 < n and sql[i : i + 2] == "/*":
                depth += 1
                i += 2
            elif i + 1 < n and sql[i : i + 2] == "*/":
                depth -= 1
                i += 2
            else:
                i += 1
            continue
        if in_quote:
            if escape_str and sql[i] == "\\" and i + 1 < n:
                out.append(sql[i : i + 2])
                i += 2
                continue
            if sql[i] == "'":
                if i + 1 < n and sql[i + 1] == "'":
                    out.append("''")
                    i += 2
                    continue
                in_quote = False
                escape_str = False
                out.append("'")
                i += 1
                continue
            out.append(sql[i])
            i += 1
            continue
        if in_dquote:
            if sql[i] == '"':
                if i + 1 < n and sql[i + 1] == '"':
                    out.append('""')
                    i += 2
                    continue
                in_dquote = False
                out.append('"')
                i += 1
                continue
            out.append(sql[i])
            i += 1
            continue
        if i + 1 < n and sql[i : i + 2] == "--":
            out.append(" ")
            i += 2
            while i < n and sql[i] not in ("\n", "\r"):
                i += 1
            continue
        if i + 1 < n and sql[i : i + 2] == "/*":
            depth = 1
            out.append(" ")
            i += 2
            continue
        im = _PG_IDENT_RE.match(sql, i)
        if im:
            ident = im.group(0)
            out.append(ident)
            i = im.end()
            if ident in ("e", "E") and i < n and sql[i] == "'":
                out.append("'")
                in_quote = True
                escape_str = True
                i += 1
            continue
        if sql[i] == "$":
            dm = _PG_DOLLAR_TAG_RE.match(sql, i)
            if dm:
                tag = dm.group(0)
                end_idx = sql.find(tag, dm.end())
                if end_idx == -1:
                    raise ValueError("Unclosed PostgreSQL dollar-quoted string")
                out.append(sql[i : end_idx + len(tag)])
                i = end_idx + len(tag)
                continue
        if sql[i] == "'":
            in_quote = True
            escape_str = False
            out.append("'")
            i += 1
            continue
        if sql[i] == '"':
            in_dquote = True
            out.append('"')
            i += 1
            continue
        out.append(sql[i])
        i += 1
    if depth > 0 or in_quote or in_dquote:
        raise ValueError("Unclosed SQL comment or string literal")
    return "".join(out)


def _is_tautological_rls(policy: str) -> bool:
    try:
        cleaned = _strip_nested_sql_comments(_strip_invisible(policy))
    except ValueError:
        return True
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
        if not (_strict_bool(im.get("resized")) is True and w is not None and w > 0 and h is not None and h > 0):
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
    if _strict_bool(db.get("rls_enabled")) is not True:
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
        if _strict_bool(sr.get("read_only")) is not True:
            g["readonly_sources_bound"].append(f"not_readonly:{nm}")
        if _strict_bool(sr.get("project_scoped")) is not True:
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
