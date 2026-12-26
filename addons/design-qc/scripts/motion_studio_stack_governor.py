#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Clean-room Motion Design Studio & YouTube Creator Stack Governor (Wave MDS-CE-E1).

Enforces license/team-size firewalls across the 21-repository Motion Design Studio + YouTube
Creator skill stack, Three.js r188 / R3F #3750 disposal hygiene, SVGO Caliber v2.0
zero-CLS preservation, Lottie CWE-95 expression blocking, and draft-only creator actions.
Zero third-party dependencies; +0 B L1 always-loaded-budget delta.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import html
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import xml.etree.ElementTree as ET
from typing import Any

MAX_LOTTIE_BYTES = 5 * 1024 * 1024
MAX_LOTTIE_DEPTH = 64
MAX_LOTTIE_NODES = 100_000
MAX_SVG_BYTES = 2 * 1024 * 1024
MAX_SOURCE_BYTES = 2 * 1024 * 1024

FIREWALLED_PACKAGES: dict[str, str] = {
    "remotion-skills": "NOASSERTION missing LICENSE (remotion-dev/skills#31)",
    "remotion-dev/skills": "NOASSERTION missing LICENSE (remotion-dev/skills#31)",
    "@tldraw/tldraw": "Non-commercial tldraw SDK license",
    "tldraw": "Non-commercial tldraw SDK license",
    "gsap": "Proprietary Webflow Standard License competing-product restriction",
    "audiowaveform": "Strong copyleft GPL-3.0-only binary/source dependency",
    "openmontage": "Strong copyleft AGPL-3.0 (OpenMontageInc/OpenMontage)",
    "qiaomu-anything-to-notebooklm": "Paywall-spoof fetch_url.sh firewall block",
    "mcp-for-blender": "Strong copyleft GPL-3.0 + CVE-2026-10688",
    "cairosvg": "LGPL-3.0-or-later copyleft dependency",
}

STALE_THREE_R188_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\bsRGBEncoding\b", "Removed pre-r188 constant; use THREE.SRGBColorSpace"),
    (r"\bLinearEncoding\b", "Removed pre-r188 constant; use THREE.LinearSRGBColorSpace"),
    (r"\boutputEncoding\b", "Removed pre-r188 property; use renderer.outputColorSpace"),
    (
        r"\b(?:tex|texture|map|envMap|diffuseMap|normalMap|roughnessMap|bumpMap|alphaMap)\s*\.\s*encoding\b",
        "Removed pre-r188 property; use texture.colorSpace",
    ),
    (r"\bphysicallyCorrectLights\b", "Removed pre-r188 property; enabled by default"),
    (r"\bWebGL1Renderer\b", "Removed in Three.js r163+; use WebGLRenderer / WebGPURenderer"),
    (r"\buseLegacyLights\b", "Removed physically-incorrect lighting toggle"),
    (r"\bnew\s+(?:THREE\.)?Geometry\s*\(", "Removed legacy Geometry; use BufferGeometry"),
    (r"""["']?runExpressions["']?\s*[:=]\s*(?:true|!0)\b""", "Lottie runExpressions must be false (CWE-95)"),
)

FORBIDDEN_REMOTE_3D_HOSTS: tuple[str, ...] = (
    "raw.githack.com",
    "cdn.jsdelivr.net",
    "unpkg.com",
    "esm.sh",
    "cdn.skypack.dev",
    "cdnjs.cloudflare.com",
    "dl.polyhaven.org",
    "raw.githubusercontent.com",
    "fonts.googleapis.com",
    "fonts.gstatic.com",
    "fonts.bunny.net",
    "www.gstatic.com/draco",
)

FORBIDDEN_CREATOR_MUTATIONS: frozenset[str] = frozenset({
    "youtube.videos.insert_public",
    "youtube.videos.delete",
    "youtube.commentthreads.insert",
    "youtube.captions.delete",
    "youtube.monetization.update",
})

ALLOWED_CREATOR_DRAFT_ACTIONS: frozenset[str] = frozenset({
    "youtube.analytics.read",
    "youtube.transcript.fetch_public",
    "youtube.rss.inspect",
    "youtube.packaging.score_offline",
    "youtube.studio.stage_private_draft",
})

_GPU_CLASS_NAMES = (
    r"BufferGeometry|MeshStandardMaterial|MeshBasicMaterial|MeshPhysicalMaterial|"
    r"MeshLambertMaterial|MeshPhongMaterial|ShaderMaterial|PointsMaterial|LineBasicMaterial|"
    r"WebGLRenderer|WebGLRenderTarget|InstancedMesh|EffectComposer|ShaderPass|"
    r"Texture|CubeTexture|DataTexture|CanvasTexture|VideoTexture"
)
_GPU_CLASS_RE = re.compile(rf"\b(?:{_GPU_CLASS_NAMES})\b")
_GPU_ALLOC_RE = re.compile(rf"\bnew\s+(?:THREE\.)?(?:{_GPU_CLASS_NAMES})\s*\(")
_CANVAS_TAG_RE = re.compile(r"<Canvas\b[^>]*>", re.IGNORECASE)
_SVG_HEX_CSS_ESC_RE = re.compile(r"\\([0-9a-fA-F]{1,6})\s?")
_SVG_RGB_RE = re.compile(
    r"rgba?\(\s*0+(?:\.0+)?\s*(?:,|\s)\s*85(?:\.0+)?\s*(?:,|\s)\s*150(?:\.0+)?(?:\s*(?:,|/)\s*[\d.%]+)?\s*\)",
    re.IGNORECASE,
)
_SVG_HSL_RE = re.compile(
    r"hsla?\(\s*206(?:\.\d+)?(?:deg)?\s*(?:,|\s)\s*100%\s*(?:,|\s)\s*29(?:\.\d+)?%",
    re.IGNORECASE,
)
_SVG_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_PEP503_RE = re.compile(r"[-_.]+")
_REGEX_PREV_CHARS = frozenset("=(,[!:;?{}&|+-*%~^")
_REGEX_PREV_WORDS = frozenset({"return", "throw", "case", "in", "of", "typeof", "void", "delete", "new", "yield", "await"})


@dataclass(frozen=True)
class StackAuditReport:
    ok: bool
    violations: tuple[str, ...]
    checked_packages: int


def _pep503(name: str) -> str:
    return _PEP503_RE.sub("-", name).strip("-")


def _normalize_pkg_spec(raw: str) -> str:
    spec = str(raw or "").strip().lower()
    if not spec:
        return ""
    # Unwrap npm/pip alias forms like `foo@npm:gsap@3.15.1` or `foo=npm:gsap`
    for _ in range(6):
        prev = spec
        m_alias = re.match(r"^[a-z0-9@._/\-]+(?:@npm:|=npm:)(.+)$", spec)
        if m_alias:
            spec = m_alias.group(1).strip()
            continue
        for prefix in (
            "npm:",
            "github:",
            "git+https://",
            "git+http://",
            "git+ssh://",
            "git://",
            "https://",
            "http://",
            "file:",
        ):
            if spec.startswith(prefix):
                spec = spec[len(prefix):]
                break
        if spec.startswith("git@"):
            spec = spec[4:].replace(":", "/", 1)
        for host in ("www.github.com/", "github.com/"):
            if spec.startswith(host):
                spec = spec[len(host):]
                break
        if spec == prev:
            break
    spec = spec.split(";", 1)[0].split("?", 1)[0].split("#", 1)[0].strip()
    spec = re.split(r"\s+", spec, maxsplit=1)[0]
    spec = re.sub(r"/(?:tree|blob|releases|archive|commits)/.*$", "", spec)
    if spec.startswith("./") or spec.startswith("../") or spec.startswith("/"):
        spec = spec.rstrip("/").rsplit("/", 1)[-1]
    if spec.startswith("@"):
        scope, _, rest = spec.partition("/")
        name = rest.split("@", 1)[0].split("/", 1)[0].split("[", 1)[0]
        name = name.removesuffix(".git")
        return f"{scope}/{_pep503(name)}" if name else scope
    if "/" in spec:
        parts = [p for p in spec.split("/") if p]
        if len(parts) >= 2:
            org = parts[0] if len(parts) == 2 else parts[-2]
            repo_raw = parts[1] if len(parts) == 2 else parts[-1]
            repo = re.split(r"(?:==|>=|<=|~=|\!=|<|>|\^|~|@|\[)", repo_raw, maxsplit=1)[0].removesuffix(".git")
            return f"{org}/{_pep503(repo)}"
        spec = parts[0]
    spec = re.split(r"(?:==|>=|<=|~=|\!=|<|>|\^|~|@|\[)", spec, maxsplit=1)[0].strip()
    spec = spec.removesuffix(".git")
    return _pep503(spec)


def audit_package_dependencies(
    package_names: list[str] | tuple[str, ...],
    *,
    team_size: int | None = None,
) -> StackAuditReport:
    violations: list[str] = []
    checked = 0
    for raw in package_names:
        pkg = _normalize_pkg_spec(raw)
        if not pkg:
            continue
        checked += 1
        base = pkg.split("/", 1)[-1]
        org = pkg.split("/", 1)[0]
        if pkg in FIREWALLED_PACKAGES:
            violations.append(f"FIREWALLED_DEPENDENCY:{pkg}:{FIREWALLED_PACKAGES[pkg]}")
        elif base in FIREWALLED_PACKAGES:
            violations.append(f"FIREWALLED_DEPENDENCY:{pkg}:{FIREWALLED_PACKAGES[base]}")
        elif org in FIREWALLED_PACKAGES and not pkg.startswith("@"):
            violations.append(f"FIREWALLED_DEPENDENCY:{pkg}:{FIREWALLED_PACKAGES[org]}")
        elif pkg.startswith("@tldraw/"):
            violations.append(f"FIREWALLED_DEPENDENCY:{pkg}:Non-commercial tldraw SDK namespace")
        elif pkg.startswith("@gsap/"):
            violations.append(f"FIREWALLED_DEPENDENCY:{pkg}:Proprietary Webflow/GSAP namespace")
        elif (pkg == "remotion" or pkg.startswith("@remotion/") or pkg == "remotion-dev/remotion") and team_size is not None:
            if isinstance(team_size, bool) or not isinstance(team_size, int) or team_size < 1:
                violations.append(f"REMOTION_SEAT_GATE:invalid team_size={team_size!r}")
            elif team_size > 3:
                violations.append(f"REMOTION_SEAT_GATE:team_size={team_size}>3 requires Remotion Company License")
    return StackAuditReport(ok=not violations, violations=tuple(violations), checked_packages=checked)


def _strip_js_comments(text: str, *, blank_strings: bool = False) -> str:
    """Linear O(N) JS/TS comment stripper aware of strings and regex literals."""
    out: list[str] = []
    n = len(text)
    i = 0
    last_sig = ""
    last_word: list[str] = []
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch in ('"', "'", "`"):
            quote = ch
            j = i + 1
            while j < n:
                cj = text[j]
                if cj == "\\":
                    j += 2
                    continue
                if cj == quote:
                    j += 1
                    break
                j += 1
            out.append(" " if blank_strings else text[i:j])
            last_sig = quote
            last_word.clear()
            i = j
            continue
        if ch == "/" and nxt == "/":
            nl = text.find("\n", i + 2)
            out.append(" ")
            if nl == -1:
                break
            i = nl
            continue
        if ch == "/" and nxt == "*":
            end = text.find("*/", i + 2)
            out.append(" ")
            if end == -1:
                break
            i = end + 2
            continue
        if ch == "/":
            word = "".join(last_word)
            is_regex = (not last_sig) or (last_sig in _REGEX_PREV_CHARS) or (word in _REGEX_PREV_WORDS)
            if is_regex:
                j = i + 1
                in_class = False
                closed = False
                while j < n:
                    cj = text[j]
                    if cj == "\\":
                        j += 2
                        continue
                    if cj == "[":
                        in_class = True
                    elif cj == "]":
                        in_class = False
                    elif cj == "/" and not in_class:
                        j += 1
                        while j < n and text[j].isalpha():
                            j += 1
                        closed = True
                        break
                    elif cj in ("\n", "\r"):
                        break
                    j += 1
                if closed:
                    out.append(" " if blank_strings else text[i:j])
                    last_sig = "/"
                    last_word.clear()
                    i = j
                    continue
        out.append(ch)
        if not ch.isspace():
            if ch.isalnum() or ch in ("_", "$"):
                last_word.append(ch)
            else:
                last_word.clear()
            last_sig = ch
        i += 1
    return "".join(out)


def _extract_jsx_opening_tags(code: str) -> list[str]:
    """Scan JSX opening tags (<Name ...>) outside JS strings/comments, respecting quotes and {braces}."""
    tags: list[str] = []
    n, i = len(code), 0
    while i < n:
        ch = code[i]
        if ch in ('"', "'", "`"):
            q, j = ch, i + 1
            while j < n:
                if code[j] == "\\":
                    j += 2
                    continue
                if code[j] == q:
                    j += 1
                    break
                j += 1
            i = j
            continue
        if ch == "<" and i + 1 < n and code[i + 1].isupper():
            j, brace, quote = i + 1, 0, ""
            while j < n:
                cj = code[j]
                if quote:
                    if cj == "\\":
                        j += 2
                        continue
                    if cj == quote:
                        quote = ""
                elif cj in ('"', "'", "`"):
                    quote = cj
                elif cj == "{":
                    brace += 1
                elif cj == "}" and brace > 0:
                    brace -= 1
                elif cj == ">" and brace == 0:
                    tags.append(code[i:j + 1])
                    break
                j += 1
            i = j + 1
            continue
        i += 1
    return tags


def _tag_has_demand_frameloop(tag: str) -> bool:
    """True only when tag has a top-level frameloop='demand' attribute (not inside another attr string)."""
    n, i, brace, quote = len(tag), 1, 0, ""
    while i < n and (tag[i].isalnum() or tag[i] in "_."):
        i += 1
    while i < n:
        ch = tag[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in ('"', "'", "`"):
            quote = ch
            i += 1
            continue
        if ch == "{":
            brace += 1
            i += 1
            continue
        if ch == "}" and brace > 0:
            brace -= 1
            i += 1
            continue
        if brace == 0 and ch.isspace():
            m = re.match(r"""\s+frameloop\s*=\s*(?:["']demand["']|\{\s*["']demand["']\s*\})""", tag[i:])
            if m:
                return True
        i += 1
    return False


def audit_three_r3f_source(source_text: str, *, require_demand_frameloop: bool = True) -> StackAuditReport:
    raw = str(source_text or "")
    if len(raw.encode("utf-8")) > MAX_SOURCE_BYTES:
        return StackAuditReport(ok=False, violations=("SOURCE_SIZE_CAP_EXCEEDED",), checked_packages=1)
    stripped = _strip_js_comments(raw, blank_strings=False)
    code_only = _strip_js_comments(raw, blank_strings=True)
    violations: list[str] = []
    for pattern, reason in STALE_THREE_R188_PATTERNS:
        if re.search(pattern, stripped):
            violations.append(f"STALE_THREE_API:{reason}")
    low = stripped.lower()
    for host in FORBIDDEN_REMOTE_3D_HOSTS:
        if host in low:
            violations.append(f"REMOTE_3D_CDN_FORBIDDEN:{host}")
    jsx_tags = _extract_jsx_opening_tags(stripped)
    canvas_tags = [t for t in jsx_tags if re.match(r"<Canvas\b", t, re.IGNORECASE)]
    uses_frame = bool(re.search(r"\buseFrame\s*\(", code_only))
    if (canvas_tags or uses_frame) and require_demand_frameloop:
        targets = canvas_tags if canvas_tags else jsx_tags
        demand_ok = bool(targets) and all(_tag_has_demand_frameloop(t) for t in targets) if canvas_tags else any(_tag_has_demand_frameloop(t) for t in targets)
        if not demand_ok:
            violations.append("R3F_FRAMELOOP_DEMAND_REQUIRED:headless/Remotion capture requires frameloop='demand'")
    if _GPU_CLASS_RE.search(code_only):
        allocs = len(_GPU_ALLOC_RE.findall(code_only))
        disposes = len(re.findall(r"\.dispose\s*\(", code_only))
        if disposes == 0 or (allocs > 1 and disposes < allocs):
            violations.append("THREE_DISPOSAL_MISSING:explicit .dispose() required for GPU lifecycle hygiene")
    return StackAuditReport(ok=not violations, violations=tuple(violations), checked_packages=1)


def _decode_css_escapes(text: str) -> str:
    def _repl(m: re.Match[str]) -> str:
        cp = int(m.group(1), 16)
        return chr(cp) if cp <= 0x10FFFF else "\ufffd"

    return _SVG_HEX_CSS_ESC_RE.sub(_repl, text)


def _strip_css_comments(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        idx = text.find("/*", i)
        if idx == -1:
            out.append(text[i:])
            break
        out.append(text[i:idx])
        end = text.find("*/", idx + 2)
        if end == -1:
            break
        i = end + 2
    return "".join(out)


def audit_caliber_svg(svg_text: str, *, chaos_surface: bool = True) -> StackAuditReport:
    violations: list[str] = []
    raw = str(svg_text or "")
    if len(raw.encode("utf-8")) > MAX_SVG_BYTES:
        return StackAuditReport(ok=False, violations=("SVG_SIZE_CAP_EXCEEDED",), checked_packages=1)
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b|<\?\s*xml-stylesheet\b", raw, re.IGNORECASE):
        return StackAuditReport(ok=False, violations=("SVG_DTD_ENTITY_FORBIDDEN",), checked_packages=1)
    decoded = html.unescape(html.unescape(raw))
    decoded = _decode_css_escapes(decoded)
    no_comments = _strip_css_comments(_SVG_COMMENT_RE.sub("", decoded))
    low = no_comments.lower()
    compact_scheme = re.sub(r"[\x00-\x20]+", "", low)
    if (
        re.search(r"<(?:\w+:)?(?:script|foreignobject|iframe|object|embed|feimage)\b|\bon[a-z]+\s*=|@import\b", low)
        or re.search(r"(?:javascript|vbscript):|data:(?:text/html|image/svg\+xml|application/)", compact_scheme)
        or re.search(r"""(?:xlink:)?href\s*=\s*["']?\s*(?:https?:|//|ftp:|data:|javascript:|vbscript:)""", low)
    ):
        violations.append("SVG_ACTIVE_CONTENT_FORBIDDEN")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return StackAuditReport(ok=False, violations=tuple([*violations, "SVG_XML_INVALID"]), checked_packages=1)
    local_root = root.tag.split("}", 1)[-1].lower()
    if local_root != "svg":
        violations.append("SVG_ROOT_TAG_REQUIRED")
    vb = (root.attrib.get("viewBox") or "").strip()
    vb_parts = re.split(r"[\s,]+", vb) if vb else []
    vb_ok = False
    if len(vb_parts) == 4:
        try:
            vals = [float(p) for p in vb_parts]
            vb_ok = all(math.isfinite(v) for v in vals) and vals[2] > 0 and vals[3] > 0
        except ValueError:
            vb_ok = False
    if not vb_ok:
        violations.append("SVG_VIEWBOX_REQUIRED:preserve viewBox for zero-CLS rendering")
    if not re.search(r"@media\s*\(\s*prefers-color-scheme\s*:\s*light\s*\)", low) or not re.search(
        r"@media\s*\(\s*prefers-color-scheme\s*:\s*dark\s*\)", low
    ):
        violations.append("SVG_ADAPTIVE_MEDIA_MISSING:require both light and dark prefers-color-scheme blocks")
    if chaos_surface and (
        "#005596" in low or _SVG_RGB_RE.search(no_comments) or _SVG_HSL_RE.search(no_comments)
    ):
        violations.append("CALIBER_PALETTE_LEAK:Krypton Sapphire forbidden on Chaos* SVG surfaces")
    return StackAuditReport(ok=not violations, violations=tuple(violations), checked_packages=1)


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-RFC-8259 JSON constant forbidden: {token}")


def audit_lottie_json(raw_json: str) -> StackAuditReport:
    if not isinstance(raw_json, str):
        return StackAuditReport(ok=False, violations=("LOTTIE_JSON_INVALID",), checked_packages=1)
    if len(raw_json) > MAX_LOTTIE_BYTES or len(raw_json.encode("utf-8")) > MAX_LOTTIE_BYTES:
        return StackAuditReport(ok=False, violations=("LOTTIE_SIZE_CAP_EXCEEDED",), checked_packages=1)
    violations: list[str] = []

    def _pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k == "x" and isinstance(v, str) and v.strip():
                violations.append("LOTTIE_EXPRESSION_FORBIDDEN:duplicate_or_key.x")
            out[k] = v
        return out

    try:
        doc: Any = json.loads(raw_json, object_pairs_hook=_pairs_hook, parse_constant=_reject_json_constant)
    except (ValueError, TypeError, RecursionError):
        return StackAuditReport(ok=False, violations=("LOTTIE_JSON_INVALID",), checked_packages=1)

    if not isinstance(doc, dict):
        return StackAuditReport(ok=False, violations=("LOTTIE_ROOT_OBJECT_REQUIRED",), checked_packages=1)

    stack: list[tuple[Any, str, int]] = [(doc, "$", 0)]
    seen_nodes = 1
    while stack:
        node, path, depth = stack.pop()
        if depth > MAX_LOTTIE_DEPTH:
            violations.append("LOTTIE_DEPTH_CAP_EXCEEDED")
            break
        if isinstance(node, dict):
            expr_val = node.get("x")
            if isinstance(expr_val, str) and expr_val.strip():
                tag = f"LOTTIE_EXPRESSION_FORBIDDEN:{path}.x"
                if tag not in violations:
                    violations.append(tag)
            for k, v in node.items():
                seen_nodes += 1
                if seen_nodes > MAX_LOTTIE_NODES:
                    violations.append("LOTTIE_NODE_CAP_EXCEEDED")
                    stack.clear()
                    break
                stack.append((v, f"{path}.{k}", depth + 1))
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                seen_nodes += 1
                if seen_nodes > MAX_LOTTIE_NODES:
                    violations.append("LOTTIE_NODE_CAP_EXCEEDED")
                    stack.clear()
                    break
                stack.append((item, f"{path}[{idx}]", depth + 1))
    return StackAuditReport(ok=not violations, violations=tuple(dict.fromkeys(violations)), checked_packages=1)


def audit_creator_action_plan(actions: list[str] | tuple[str, ...]) -> StackAuditReport:
    violations: list[str] = []
    for act in actions:
        clean = str(act or "").strip().lower()
        if clean in FORBIDDEN_CREATOR_MUTATIONS:
            violations.append(f"CREATOR_PUBLIC_MUTATION_BLOCKED:{clean}")
        elif clean not in ALLOWED_CREATOR_DRAFT_ACTIONS:
            violations.append(f"CREATOR_ACTION_UNALLOWLISTED:{clean}")
    return StackAuditReport(ok=not violations, violations=tuple(violations), checked_packages=len(actions))


def _emit_report(rep: StackAuditReport) -> int:
    print(json.dumps({"ok": rep.ok, "violations": rep.violations, "checked_packages": rep.checked_packages}))
    return 0 if rep.ok else 2


def _read_cli_file(path: Path, max_bytes: int) -> str:
    lst = os.lstat(str(path))
    if not stat.S_ISREG(lst.st_mode):
        raise PermissionError(f"Refusing non-regular or symlink file: {path}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(str(path), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or not os.path.samestat(lst, st):
            raise PermissionError(f"Refusing non-regular or replaced file: {path}")
        if st.st_size > max_bytes:
            raise ValueError(f"File exceeds {max_bytes} byte cap: {path}")
        chunks: list[bytes] = []
        total = 0
        while total <= max_bytes:
            buf = os.read(fd, min(65536, max_bytes + 1 - total))
            if not buf:
                break
            chunks.append(buf)
            total += len(buf)
        if total > max_bytes:
            raise ValueError(f"File exceeds {max_bytes} byte cap: {path}")
        return b"".join(chunks).decode("utf-8")
    finally:
        os.close(fd)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Motion Design Studio & YouTube Creator Stack Governor")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_pkg = sub.add_parser("audit-deps")
    p_pkg.add_argument("packages", nargs="+")
    p_pkg.add_argument("--team-size", type=int, default=None)
    p_three = sub.add_parser("audit-three")
    p_three.add_argument("--file", required=True)
    p_svg = sub.add_parser("audit-svg")
    p_svg.add_argument("--file", required=True)
    p_svg.add_argument("--non-chaos", action="store_true")
    p_lot = sub.add_parser("audit-lottie")
    p_lot.add_argument("--file", required=True)
    p_act = sub.add_parser("audit-creator")
    p_act.add_argument("actions", nargs="+")
    args = parser.parse_args(argv)
    if args.cmd == "audit-deps":
        return _emit_report(audit_package_dependencies(args.packages, team_size=args.team_size))
    if args.cmd == "audit-creator":
        return _emit_report(audit_creator_action_plan(args.actions))
    max_bytes = {"audit-three": MAX_SOURCE_BYTES, "audit-svg": MAX_SVG_BYTES, "audit-lottie": MAX_LOTTIE_BYTES}.get(args.cmd, MAX_SOURCE_BYTES)
    try:
        text = _read_cli_file(Path(args.file), max_bytes)
    except (OSError, UnicodeError, ValueError) as exc:
        print(json.dumps({"ok": False, "violations": [f"FILE_READ_FAILED:{exc}"], "checked_packages": 0}))
        return 2
    if args.cmd == "audit-three":
        return _emit_report(audit_three_r3f_source(text))
    if args.cmd == "audit-svg":
        return _emit_report(audit_caliber_svg(text, chaos_surface=not args.non_chaos))
    if args.cmd == "audit-lottie":
        return _emit_report(audit_lottie_json(text))
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
