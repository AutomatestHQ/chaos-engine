#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Clean-room hardened ICM workspace engine for ChaosEngine (stdlib only).

Implements zero-CDN, O_NOFOLLOW-safe L0-L4 contract verification, link/input
graph auditing, paged _index.md generation, Unicode/Arabic-safe quote checking,
3-universe system-map cross-referencing, safe restructure planning, and a
deterministic check.md branch walker. Zero lines copied from upstream.
"""
from __future__ import annotations

import argparse
from collections import deque
import hashlib
import html
import json
import math
import os
from pathlib import Path
import posixpath
import re
import stat
import sys
import tempfile
import unicodedata
import urllib.parse

_AR_STRIP = re.compile(r"[\u0640\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]")
_MD_LINK_RE = re.compile(r'\[[^\]]*\]\(([^)\s]+)(?:\s+"[^"]*")?\)')
_INLINE_CODE_RE = re.compile(r"`[^`]*`")
_BACKTICK_RE = re.compile(r"`([^`]+)`")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_EN_NEG = frozenset({
    "not", "never", "no", "none", "nothing", "nobody", "without",
    "cannot", "neither", "nor", "hardly", "barely",
})
_EN_NEG_NT = frozenset({
    "dont", "cant", "wont", "isnt", "arent", "wasnt", "werent",
    "didnt", "doesnt", "havent", "hasnt", "hadnt", "shouldnt",
    "couldnt", "wouldnt", "mustnt", "neednt", "shant", "darent",
})
_AR_NEG = frozenset({
    "لا", "لم", "لن", "ليس", "ليست", "مش", "ما", "غير", "بدون", "دون",
    "ولا", "فلا", "ولم", "ولن", "وليس", "وليست", "بغير", "ومش", "وما",
    "فما", "فلم", "فلن",
})
_MAX_READ_BYTES = 32 * 1024 * 1024


def _is_link_or_junction(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def _est_tokens(text_or_bytes: str | int) -> int:
    n = text_or_bytes if isinstance(text_or_bytes, int) else len(text_or_bytes.encode("utf-8"))
    return max(1, math.ceil(n / 4)) if n else 0


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _resolve_no_symlink_escape(base: Path, raw_rel: str, root_real: Path) -> tuple[Path | None, str]:
    """Walk base + raw_rel segment-by-segment rejecting symlinks/junctions before '..'."""
    if "\x00" in raw_rel:
        return None, "null byte in path"
    if raw_rel.startswith(("/", "\\")) or _DRIVE_RE.match(raw_rel) or Path(raw_rel).is_absolute():
        return None, "absolute path rejected"
    base_real = Path(os.path.realpath(base))
    if not _is_within(base_real, root_real):
        return None, "base escapes root"
    cur = base_real
    for part in raw_rel.replace("\\", "/").split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if cur == root_real:
                return None, "escapes root"
            if _is_link_or_junction(cur):
                return None, "symlink component rejected"
            cur = cur.parent
            if not _is_within(cur, root_real):
                return None, "escapes root"
            continue
        nxt = cur / part
        if _is_link_or_junction(nxt):
            return None, "symlink target"
        cur = nxt
    if not _is_within(cur, root_real):
        return None, "escapes root"
    resolved = Path(os.path.realpath(cur))
    if not _is_within(resolved, root_real):
        return None, "escapes root"
    return cur, ""


def _read_fd_all(fd: int, limit: int = _MAX_READ_BYTES) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = os.read(fd, 65536)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise PermissionError(f"file exceeds size limit ({limit} B)")
        chunks.append(chunk)
    return b"".join(chunks)


def _safe_open_bytes_nofollow(path: Path, root: Path) -> bytes:
    """Read a regular file strictly inside root without following symlinks (CWE-59)."""
    root_real = Path(os.path.realpath(root))
    if _is_link_or_junction(path):
        raise PermissionError(f"symlink rejected: {path}")
    rel: Path | None = None
    for candidate_root in (root, root_real):
        try:
            rel = path.relative_to(candidate_root)
            break
        except ValueError:
            continue
    if rel is None:
        raise PermissionError(f"path outside root: {path}")
    target, err = _resolve_no_symlink_escape(root_real, rel.as_posix(), root_real)
    if target is None:
        raise PermissionError(f"{err}: {path}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(str(target), flags)
    except OSError as exc:
        raise PermissionError(f"cannot open safely: {target}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise PermissionError(f"not a regular file: {target}")
        return _read_fd_all(fd)
    finally:
        os.close(fd)


def _safe_open_nofollow(path: Path, root: Path) -> str:
    return _safe_open_bytes_nofollow(path, root).decode("utf-8-sig", errors="replace")


def _safe_write_nofollow(path: Path, data: bytes, *, root: Path | None = None) -> None:
    """Write atomically via O_CREAT|O_EXCL temp file and os.replace without symlink traversal."""
    if _is_link_or_junction(path):
        raise PermissionError(f"symlink write target rejected: {path}")
    if root is not None:
        root_real = Path(os.path.realpath(root))
        rel: Path | None = None
        for cand_root in (root, root_real):
            try:
                rel = path.relative_to(cand_root)
                break
            except ValueError:
                continue
        if rel is None:
            raise PermissionError(f"write target outside root: {path}")
        target, err = _resolve_no_symlink_escape(root_real, rel.as_posix(), root_real)
        if target is None:
            raise PermissionError(f"write target rejected ({err}): {path}")
    else:
        cur = path.parent
        while cur.parent != cur:
            if _is_link_or_junction(cur):
                raise PermissionError(f"symlink parent write target rejected: {cur}")
            cur = cur.parent
        target = path
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".icm-", dir=str(target.parent))
    try:
        view = memoryview(data)
        written = 0
        while written < len(data):
            n = os.write(fd, view[written:])
            if n <= 0:
                raise OSError(f"short write: {target}")
            written += n
        os.fsync(fd)
        os.close(fd)
        fd = -1
        if os.name == "posix":
            os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, str(target))
    except BaseException:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _load_gitignore(root: Path) -> list[str]:
    patterns: list[str] = []
    for rel in (".gitignore", ".git/info/exclude"):
        p = root / rel
        if p.is_file() and not _is_link_or_junction(p):
            try:
                content = _safe_open_nofollow(p, root)
            except PermissionError:
                continue
            for raw in content.splitlines():
                s = raw.strip()
                if s and not s.startswith("#"):
                    patterns.append(s)
    return patterns


def _glob_to_regex(pat: str) -> re.Pattern[str]:
    out: list[str] = []
    i = 0
    while i < len(pat):
        ch = pat[i]
        if ch == "*":
            if i + 1 < len(pat) and pat[i + 1] == "*":
                if i + 2 < len(pat) and pat[i + 2] == "/":
                    out.append("(?:.*/)?")
                    i += 3
                else:
                    out.append(".*")
                    i += 2
            else:
                out.append("[^/]*")
                i += 1
        elif ch == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(ch))
            i += 1
    return re.compile("^" + "".join(out) + "$")


def _is_ignored(rel_posix: str, patterns: list[str]) -> bool:
    is_dir = rel_posix.endswith("/")
    rel = rel_posix.rstrip("/")
    parts = rel.split("/")
    ignored = False
    for raw in patterns:
        neg = raw.startswith("!")
        pat = raw[1:] if neg else raw
        dir_only = pat.endswith("/")
        anchored = pat.startswith("/")
        clean = pat.lstrip("/").rstrip("/")
        if not clean:
            continue
        rx = _glob_to_regex(clean)
        matched = False
        if dir_only:
            if "/" in clean:
                target_prefixes = ["/".join(parts[:i]) for i in range(1, len(parts) + (1 if is_dir else 0))]
                matched = any(rx.match(tp) for tp in target_prefixes)
            else:
                check_parts = parts if is_dir else parts[:-1]
                matched = any(rx.match(part) for part in check_parts)
        elif anchored or "/" in clean:
            matched = bool(rx.match(rel)) or rel.startswith(clean + "/")
        else:
            matched = any(rx.match(part) for part in parts)
        if matched:
            ignored = not neg
    return ignored


def _iter_safe_files(root: Path, suffix: str = ".md", skip: set[str] | None = None) -> list[Path]:
    """Walk root without following symlinks, honoring .gitignore and skip names."""
    root_real = Path(os.path.realpath(root))
    skip_set = {".git", "__pycache__", "node_modules"} | (skip or set())
    ig = _load_gitignore(root_real)
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root_real, followlinks=False):
        dp = Path(dirpath)
        kept: list[str] = []
        for d in sorted(dirnames):
            cand = dp / d
            if d in skip_set or _is_link_or_junction(cand):
                continue
            rel = cand.relative_to(root_real).as_posix()
            if _is_ignored(rel + "/", ig):
                continue
            kept.append(d)
        dirnames[:] = kept
        for fn in sorted(filenames):
            if suffix and not fn.endswith(suffix):
                continue
            cand = dp / fn
            if _is_link_or_junction(cand):
                continue
            rel = cand.relative_to(root_real).as_posix()
            if _is_ignored(rel, ig):
                continue
            out.append(cand)
    return out


def strip_fences(text: str) -> list[tuple[int, str]]:
    """Return (lineno, line) pairs outside CommonMark fenced code blocks."""
    out: list[tuple[int, str]] = []
    fence_char: str | None = None
    fence_len = 0
    for idx, line in enumerate(text.splitlines(), 1):
        m = _FENCE_RE.match(line)
        if m:
            tok = m.group(1)
            if fence_char is None:
                rest = line[m.end() :]
                if tok[0] == "`" and "`" in rest:
                    out.append((idx, line))
                    continue
                fence_char, fence_len = tok[0], len(tok)
                continue
            stripped = line.strip()
            if tok[0] == fence_char and len(tok) >= fence_len and stripped == tok[0] * len(stripped):
                fence_char, fence_len = None, 0
                continue
        if fence_char is None:
            out.append((idx, line))
    return out


def _slugify(heading: str) -> str:
    cleaned = _AR_STRIP.sub("", unicodedata.normalize("NFKC", heading)).strip().lower()
    out = []
    for ch in cleaned:
        cat = unicodedata.category(ch)
        if cat[0] in ("L", "N"):
            out.append(ch)
        elif ch in (" ", "-", "_"):
            out.append("-")
    return re.sub(r"-+", "-", "".join(out)).strip("-")


def _extract_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    cur = ""
    for _, line in strip_fences(text):
        hm = _HEADING_RE.match(line)
        if hm:
            cur = hm.group(2).strip().lower()
            sections.setdefault(cur, [])
        else:
            sections.setdefault(cur, []).append(line)
    return sections


def _headings_slugs(text: str) -> set[str]:
    return {_slugify(hm.group(2)) for _, line in strip_fences(text) if (hm := _HEADING_RE.match(line))}


def _bucket_prefix(line_low: str) -> str | None:
    m = re.match(r"^\s*(?:[-*]\s*)?(do\s+not\s+load|working|reference)\s*:", line_low)
    if not m:
        return None
    label = m.group(1)
    if label.startswith("do"):
        return "dnl"
    return "work" if label == "working" else "ref"


def _is_section_kind(key: str, kind: str) -> bool:
    if kind == "inputs":
        return bool(re.match(r"^(?:inputs?|working\s+inputs?)\b", key))
    if kind == "outputs":
        return bool(re.match(r"^outputs?\b", key))
    if kind == "check":
        return bool(re.match(r"^checks?\b", key))
    if kind == "do_not_load":
        return bool(re.match(r"^do\s+not\s+load\b", key))
    if kind == "write_scope":
        return bool(re.match(r"^write\s+scope\b", key))
    if kind == "override":
        return bool(re.match(r"^(?:overrides?|invariants?)\b", key))
    return False


def verify_stage_contract(
    stage_dir: Path,
    root: Path,
    *,
    max_step_tokens: int = 8000,
    max_l0_lines: int = 60,
) -> dict:
    """Validate L0 AGENTS.md, L1 CONTEXT.md, and L2 stage CONTEXT.md contracts."""
    root_real = Path(os.path.realpath(root))
    errors: list[str] = []
    warnings: list[str] = []

    agents = root_real / "AGENTS.md"
    if _is_link_or_junction(agents) or agents.is_file():
        try:
            atext = _safe_open_nofollow(agents, root_real)
            alines = atext.splitlines()
            if len(alines) > max_l0_lines:
                errors.append(f"L0 AGENTS.md exceeds {max_l0_lines} lines ({len(alines)})")
        except PermissionError as exc:
            errors.append(str(exc))
        claude = root_real / "CLAUDE.md"
        if _is_link_or_junction(claude) or claude.is_file():
            try:
                ctext = _safe_open_nofollow(claude, root_real)
                if not any(p in ctext.strip() for p in ("@AGENTS.md", "@./AGENTS.md")):
                    warnings.append("CLAUDE.md does not point to @AGENTS.md")
            except PermissionError as exc:
                errors.append(str(exc))

    ctx_path = stage_dir / "CONTEXT.md"
    if not (ctx_path.is_file() or _is_link_or_junction(ctx_path)):
        return {"ok": False, "errors": errors + [f"missing stage contract: {ctx_path}"], "warnings": warnings, "tokens": 0}
    try:
        ctext = _safe_open_nofollow(ctx_path, root_real)
    except PermissionError as exc:
        return {"ok": False, "errors": errors + [str(exc)], "warnings": warnings, "tokens": 0}

    secs = _extract_sections(ctext)
    for req in ("inputs", "outputs", "check"):
        if not any(_is_section_kind(k, req) for k in secs):
            errors.append(f"missing required section: {req}")

    working: list[str] = []
    reference: list[str] = []
    do_not_load: list[str] = []
    write_scope: list[str] = []
    override_count = 0

    for key, lines in secs.items():
        if _is_section_kind(key, "inputs"):
            bucket = "work"
            for line in lines:
                new_bucket = _bucket_prefix(line.lower())
                if new_bucket is not None:
                    bucket = new_bucket
                paths = _BACKTICK_RE.findall(line)
                if not paths:
                    continue
                if bucket == "dnl":
                    do_not_load.extend(paths)
                elif bucket == "ref":
                    reference.extend(paths)
                else:
                    working.extend(paths)
        elif _is_section_kind(key, "do_not_load"):
            for line in lines:
                do_not_load.extend(_BACKTICK_RE.findall(line))
        elif _is_section_kind(key, "write_scope"):
            for line in lines:
                write_scope.extend(_BACKTICK_RE.findall(line))
        elif _is_section_kind(key, "override"):
            override_count += sum(1 for ln in lines if ln.strip().startswith("-"))

    for wp in write_scope:
        wp_s = wp.strip()
        if not wp_s or wp_s in ("/", "\\") or wp_s.startswith(("/", "\\")) or _DRIVE_RE.match(wp_s):
            errors.append(f"write_scope escapes root: {wp}")
            continue
        resolved_wp, wp_err = _resolve_no_symlink_escape(root_real, wp_s.rstrip("/"), root_real)
        if resolved_wp is None:
            reason = "write_scope symlink rejected" if "symlink" in wp_err else "write_scope escapes root"
            errors.append(f"{reason}: {wp}")

    total_bytes = len(ctext.encode("utf-8"))
    stage_real = Path(os.path.realpath(stage_dir))
    for rel in working + reference:
        if any(rel == pat or re.fullmatch(_glob_to_regex(pat).pattern, rel) for pat in do_not_load):
            errors.append(f"input conflicts with Do NOT load: {rel}")
            continue
        if rel.startswith(("/", "\\")) or _DRIVE_RE.match(rel) or Path(rel).is_absolute():
            errors.append(f"input escapes root: {rel}")
            continue
        matched_file = False
        last_err = ""
        for base in (stage_real, root_real):
            cand, c_err = _resolve_no_symlink_escape(base, rel, root_real)
            if cand is None:
                last_err = c_err
                if "symlink" in c_err:
                    break
                continue
            if cand.is_file():
                try:
                    total_bytes += len(_safe_open_bytes_nofollow(cand, root_real))
                    matched_file = True
                except PermissionError as exc:
                    errors.append(str(exc))
                    matched_file = True
                break
        if not matched_file:
            errors.append(f"input rejected ({last_err or 'missing'}): {rel}")
    tokens = _est_tokens(total_bytes)
    if tokens > max_step_tokens:
        errors.append(f"step token load {tokens} exceeds ceiling {max_step_tokens}")

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "tokens": tokens,
        "working": working,
        "reference": reference,
        "do_not_load": do_not_load,
        "write_scope": write_scope,
        "overrides": override_count,
    }


def _norm_scope(raw: str) -> str:
    s = raw.strip().replace("\\", "/")
    if s in ("", "/", "./", "."):
        return ""
    norm = posixpath.normpath(s).strip("/")
    return "" if norm == "." else norm


def check_write_scope_overlaps(scopes: dict[str, list[str]]) -> list[tuple[str, str, str]]:
    """Detect pairwise Write Scope prefix collisions across parallel stages."""
    overlaps: list[tuple[str, str, str]] = []
    names = sorted(scopes)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            for pa in scopes[a]:
                na = _norm_scope(pa)
                for pb in scopes[b]:
                    nb = _norm_scope(pb)
                    if na == "" or nb == "" or na == nb or na.startswith(nb + "/") or nb.startswith(na + "/"):
                        overlaps.append((a, b, f"{pa} <-> {pb}"))
    return overlaps


def run_cold_walk_test(root: Path, *, max_hops: int = 2) -> dict:
    """Verify every stage CONTEXT.md is reachable in <= max_hops from AGENTS.md."""
    root_real = Path(os.path.realpath(root))
    entry = root_real / "AGENTS.md"
    if not entry.is_file() or _is_link_or_junction(entry):
        entry = root_real / "CONTEXT.md"
    if not entry.is_file() or _is_link_or_junction(entry):
        return {"ok": False, "unreachable": ["AGENTS.md/CONTEXT.md missing"], "hops": {}}
    stages = [p for p in _iter_safe_files(root_real, ".md") if p.name == "CONTEXT.md" and p.parent != root_real]
    hops: dict[str, int] = {entry.relative_to(root_real).as_posix(): 0}
    q: deque[Path] = deque([entry])
    while q:
        cur = q.popleft()
        cur_hop = hops[cur.relative_to(root_real).as_posix()]
        if cur_hop >= max_hops:
            continue
        try:
            text = _safe_open_nofollow(cur, root_real)
        except PermissionError:
            continue
        for _, line in strip_fences(text):
            cleaned = _INLINE_CODE_RE.sub("", line)
            for raw in _MD_LINK_RE.findall(cleaned):
                if raw.lower().startswith(("http://", "https://", "mailto:", "#")):
                    continue
                target_str = urllib.parse.unquote(raw.split("#", 1)[0].split("?", 1)[0])
                cand, _ = _resolve_no_symlink_escape(cur.parent, target_str, root_real)
                if cand is None or not cand.is_file():
                    continue
                rel = cand.relative_to(root_real).as_posix()
                if rel not in hops:
                    hops[rel] = cur_hop + 1
                    q.append(cand)
    unreachable = [
        p.relative_to(root_real).as_posix()
        for p in stages
        if p.relative_to(root_real).as_posix() not in hops
    ]
    return {"ok": not unreachable, "unreachable": unreachable, "hops": hops}


def audit_links_and_inputs(root: Path, *, skip: set[str] | None = None) -> dict:
    """Audit Markdown links (incl. headings & Unicode spaces) and Inputs paths safely."""
    root_real = Path(os.path.realpath(root))
    files = _iter_safe_files(root_real, ".md", skip=skip)
    nodes: list[str] = []
    edges: list[dict] = []
    broken: list[dict] = []
    slug_cache: dict[Path, set[str]] = {}

    for f in files:
        rel_f = f.relative_to(root_real).as_posix()
        nodes.append(rel_f)
        try:
            text = _safe_open_nofollow(f, root_real)
        except PermissionError as exc:
            broken.append({"file": rel_f, "line": 0, "target": rel_f, "reason": str(exc)})
            continue
        for lineno, line in strip_fences(text):
            cleaned = _INLINE_CODE_RE.sub("", line)
            for raw in _MD_LINK_RE.findall(cleaned):
                if raw.lower().startswith(("http://", "https://", "mailto:")):
                    continue
                path_part, _, frag = raw.partition("#")
                path_part = path_part.split("?", 1)[0]
                decoded = urllib.parse.unquote(path_part)
                if not decoded:
                    target, t_err = f, ""
                else:
                    target, t_err = _resolve_no_symlink_escape(f.parent, decoded, root_real)
                if target is None:
                    broken.append({"file": rel_f, "line": lineno, "target": raw, "reason": t_err})
                    continue
                if not target.exists():
                    broken.append({"file": rel_f, "line": lineno, "target": raw, "reason": "missing file"})
                    continue
                if target.is_file() and target.suffix == ".md":
                    if frag:
                        if target not in slug_cache:
                            try:
                                slug_cache[target] = _headings_slugs(_safe_open_nofollow(target, root_real))
                            except PermissionError as exc:
                                broken.append({"file": rel_f, "line": lineno, "target": raw, "reason": str(exc)})
                                continue
                        if _slugify(urllib.parse.unquote(frag)) not in slug_cache[target]:
                            broken.append({"file": rel_f, "line": lineno, "target": raw, "reason": "missing heading"})
                    edges.append({"src": rel_f, "dst": target.relative_to(root_real).as_posix(), "kind": "link"})
        for key, lines in _extract_sections(text).items():
            if not _is_section_kind(key, "inputs"):
                continue
            bucket = "work"
            for line in lines:
                new_bucket = _bucket_prefix(line.lower())
                if new_bucket is not None:
                    bucket = new_bucket
                if bucket == "dnl" or not line.lstrip().startswith(("-", "*")):
                    continue
                for bp in _BACKTICK_RE.findall(line):
                    if " " in bp or "*" in bp or bp.lower().startswith(("http://", "https://")):
                        continue
                    valid = False
                    for base in (f.parent, root_real):
                        cand, _ = _resolve_no_symlink_escape(base, bp, root_real)
                        if cand is not None and cand.exists():
                            valid = True
                            break
                    if not valid:
                        broken.append({"file": rel_f, "line": 0, "target": bp, "reason": "missing input path"})
    return {"ok": not broken, "files": len(files), "nodes": nodes, "edges": edges, "broken": broken}


def build_paged_index(root: Path, folder: Path, *, max_tokens_per_page: int = 2000) -> list[Path]:
    """Generate token-budgeted _index.md (and _index-pN.md continuation pages)."""
    root_real = Path(os.path.realpath(root))
    rel_folder: Path | None = None
    for base in (root, root_real):
        try:
            rel_folder = folder.relative_to(base)
            break
        except ValueError:
            continue
    if rel_folder is None or _is_link_or_junction(folder):
        raise PermissionError(f"folder escapes root or is symlink: {folder}")
    folder_safe, f_err = _resolve_no_symlink_escape(root_real, rel_folder.as_posix(), root_real)
    if folder_safe is None:
        raise PermissionError(f"folder escapes root: {folder} ({f_err})")
    folder_real = Path(os.path.realpath(folder_safe))
    entries = [
        f"- [{p.relative_to(folder_real).as_posix()}]({urllib.parse.quote(p.relative_to(folder_real).as_posix())})"
        for p in _iter_safe_files(folder_real, ".md")
        if p.name != "_index.md" and not re.fullmatch(r"_index-p\d+\.md", p.name)
    ]
    max_bytes = max(128, max_tokens_per_page * 4)
    header_reserve = 64
    body_budget = max(64, max_bytes - header_reserve)
    pages: list[list[str]] = []
    cur: list[str] = []
    cur_len = 0
    for row in entries:
        rlen = len(row.encode("utf-8")) + 1
        if cur and cur_len + rlen > body_budget:
            pages.append(cur)
            cur, cur_len = [], 0
        cur.append(row)
        cur_len += rlen
    if cur or not pages:
        pages.append(cur)
    written: list[Path] = []
    for i, rows in enumerate(pages, 1):
        name = "_index.md" if i == 1 else f"_index-p{i}.md"
        header = [f"# Index (page {i}/{len(pages)})", ""]
        if i < len(pages):
            header.extend([f"Next: [_index-p{i+1}.md](_index-p{i+1}.md)", ""])
        out = folder_real / name
        _safe_write_nofollow(out, ("\n".join(header + rows) + "\n").encode("utf-8"), root=root_real)
        written.append(out)
    return written


def export_offline_graph_html(graph: dict, out_path: Path, *, root: Path | None = None) -> Path:
    """Export a zero-CDN, HTML-escaped (CWE-79-safe) offline SVG topology viewer."""
    nodes = list(dict.fromkeys(graph.get("nodes", [])))
    edges = graph.get("edges", [])
    n = max(1, len(nodes))
    cx, cy, radius = 360, 260, 190
    coords: dict[str, tuple[float, float]] = {}
    for i, node in enumerate(nodes):
        angle = 2 * math.pi * i / n - math.pi / 2
        coords[node] = (cx + radius * math.cos(angle), cy + radius * math.sin(angle))
    parts = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\';">',
        "<title>ICM Offline Graph</title>",
        "<style>body{font-family:system-ui,sans-serif;margin:16px;background:#0f172a;color:#e2e8f0}</style>",
        "</head><body><h1>ICM Topology (Offline)</h1>",
        '<svg width="720" height="520" viewBox="0 0 720 520" role="img">',
    ]
    for e in edges:
        s, d = e.get("src", ""), e.get("dst", "")
        if s in coords and d in coords:
            x1, y1 = coords[s]
            x2, y2 = coords[d]
            parts.append(
                f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                'stroke="#64748b" stroke-width="1.5"/>'
            )
    for node in nodes:
        x, y = coords[node]
        label = html.escape(node, quote=True)
        parts.append(
            f"<g><title>{label}</title>"
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="10" fill="#38bdf8"/>'
            f'<text x="{x + 14:.1f}" y="{y + 4:.1f}" fill="#e2e8f0" font-size="11">{label}</text></g>'
        )
    parts.append("</svg></body></html>")
    _safe_write_nofollow(out_path, "".join(parts).encode("utf-8"), root=root)
    return out_path


def normalize_unicode(text: str) -> str:
    """NFKC-normalize and tokenize Unicode letters/digits (preserving Arabic/CJK/Latin and contractions)."""
    s = _AR_STRIP.sub("", unicodedata.normalize("NFKC", text))
    s = re.sub(r"(?<=\w)['’ʼ](?=\w)", "", s)
    tokens: list[str] = []
    cur: list[str] = []
    for ch in s:
        if unicodedata.category(ch)[0] in ("L", "N"):
            cur.append(ch.casefold())
        elif cur:
            tokens.append("".join(cur))
            cur = []
    if cur:
        tokens.append("".join(cur))
    return " ".join(tokens)


def _parse_pos_value(tok: str) -> int:
    t = tok.strip().lower().lstrip("p")
    if ":" in t:
        parts = t.split(":")
        if len(parts) not in (2, 3):
            raise ValueError(f"invalid timestamp: {tok}")
        nums = [int(p) for p in parts]
        if any(v < 0 for v in nums) or any(v >= 60 for v in nums[1:]):
            raise ValueError(f"timestamp component out of range: {tok}")
        sec = 0
        for v in nums:
            sec = sec * 60 + v
        return sec
    val = int(t)
    if val < 0:
        raise ValueError(f"negative position: {tok}")
    return val


def _has_negation(gap_text: str) -> bool:
    for tok in normalize_unicode(gap_text).split():
        if tok in _EN_NEG or tok in _AR_NEG or tok in _EN_NEG_NT:
            return True
    return False


def verify_source_quotes(
    quotes: list[dict],
    sources: dict[str, str],
    *,
    keep_out: list[str] | None = None,
) -> dict:
    """Verify multilingual quotes, range order, negation preservation, and keep-out terms."""
    problems: list[str] = []
    ko_norm = [normalize_unicode(p) for p in (keep_out or []) if normalize_unicode(p)]
    for q in quotes:
        src_id = q.get("source", "")
        text = q.get("text", "")
        pos = q.get("range", "")
        if pos and "-" in pos:
            a, b = pos.split("-", 1)
            try:
                if _parse_pos_value(a) > _parse_pos_value(b):
                    problems.append(f"reversed citation range: {pos} ({src_id})")
            except ValueError:
                problems.append(f"invalid citation range: {pos} ({src_id})")
        q_norm = normalize_unicode(text)
        for ko in ko_norm:
            if re.search(rf"(?:^| ){re.escape(ko)}(?: |$)", q_norm):
                problems.append(f"keep-out phrase detected in quote ({src_id})")
        src_raw = sources.get(src_id)
        if src_raw is None:
            problems.append(f"unknown source: {src_id}")
            continue
        src_norm = normalize_unicode(src_raw)
        pieces = [normalize_unicode(p) for p in re.split(r"\.{3}|…", text) if normalize_unicode(p)]
        if not pieces:
            problems.append(f"empty quote text ({src_id})")
            continue
        cursor = 0
        prev_end = 0
        for idx_p, piece in enumerate(pieces):
            pat = re.compile(rf"(?:^| ){re.escape(piece)}(?: |$)")
            m = pat.search(src_norm, cursor)
            if m is None:
                problems.append(f"quote segment not found in {src_id}: {piece[:40]}")
                break
            hit_start = m.start() + (1 if m.group(0).startswith(" ") else 0)
            hit_end = m.end() - (1 if m.group(0).endswith(" ") else 0)
            if idx_p > 0:
                gap = src_norm[prev_end:hit_start]
                if _has_negation(gap):
                    problems.append(f"ellipsis cut drops negation in {src_id}: {gap[:40]}")
            prev_end = hit_end
            cursor = hit_end
    return {"ok": not problems, "problems": problems}


def classify_system_map(
    declared: set[str],
    live_edges: dict[str, set[str]],
    brain_edges: dict[str, set[str]] | None = None,
) -> dict:
    """Classify nodes into live/leftover/ghost + cross-repo ChaosBrain referrer edges."""
    live_nodes = set(live_edges)
    for targets in live_edges.values():
        live_nodes.update(targets)
    brain = brain_edges or {}
    return {
        "live": sorted(declared & live_nodes),
        "leftover": sorted(declared - live_nodes),
        "ghost": sorted(live_nodes - declared),
        "cross_repo_referrers": {k: sorted(v) for k, v in sorted(brain.items()) if v},
    }


def plan_restructure(root: Path, *, backup_confirmed: bool = False) -> dict:
    """Plan non-destructive restructure with mandatory Step-1 backup & case-fold checks."""
    if not backup_confirmed:
        return {"ok": False, "status": "backup_required", "collisions": [], "actions": []}
    root_real = Path(os.path.realpath(root))
    files = _iter_safe_files(root_real, suffix="")
    seen_lower: dict[str, str] = {}
    collisions: list[tuple[str, str]] = []
    actions: list[dict] = []
    for f in files:
        rel = f.relative_to(root_real).as_posix()
        parts = set(Path(rel).parts[:-1])
        low = rel.casefold()
        if low in seen_lower:
            collisions.append((seen_lower[low], rel))
        else:
            seen_lower[low] = rel
        data = _safe_open_bytes_nofollow(f, root_real)
        name_low = f.name.lower()
        if name_low.startswith("_index"):
            role = "Catalog"
        elif name_low in ("agents.md", "claude.md", "context.md", "check.md"):
            role = "Contract"
        elif "output" in parts:
            role = "Product"
        elif "scripts" in parts or f.suffix == ".py":
            role = "Factory"
        else:
            role = "Dead" if len(data) == 0 else "Catalog"
        digest = hashlib.sha256(data).hexdigest()
        actions.append({"path": rel, "role": role, "sha256": digest, "archive_target": f"_archive/{rel}"})
    return {"ok": not collisions, "status": "planned", "collisions": collisions, "actions": actions}


def parse_check_verdict(check_md_path: Path, root: Path) -> tuple[bool, str]:
    """Parse deterministic first-line verdict: 'pass' or 'fail: <why>'."""
    text = _safe_open_nofollow(check_md_path, Path(os.path.realpath(root)))
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    if first.lower() == "pass":
        return True, "pass"
    if first.lower().startswith("fail:"):
        return False, first[5:].strip() or "unspecified"
    return False, f"invalid verdict line: {first[:60]}"


def walk_stage_branches(
    root: Path,
    start_stage: str,
    routes: dict[str, dict[str, str]],
    *,
    max_steps: int = 20,
) -> dict:
    """Deterministic guarded walker over stage check.md verdicts with cycle detection."""
    root_real = Path(os.path.realpath(root))
    cur = start_stage
    visited: list[str] = []
    seen_canon: set[str] = set()
    for _ in range(max(1, max_steps)):
        stage_dir, s_err = _resolve_no_symlink_escape(root_real, cur, root_real)
        if stage_dir is None:
            return {"ok": False, "error": f"invalid stage path {cur}: {s_err}", "path": visited}
        canon = stage_dir.relative_to(root_real).as_posix()
        if canon in seen_canon:
            return {"ok": False, "error": f"cycle detected at {canon}", "path": visited + [canon]}
        seen_canon.add(canon)
        visited.append(canon)
        if not stage_dir.is_dir():
            return {"ok": False, "error": f"stage directory not found: {canon}", "path": visited}
        check_path = stage_dir / "check.md"
        if not (check_path.is_file() or _is_link_or_junction(check_path)):
            return {"ok": True, "terminal": canon, "path": visited, "reason": "no check.md"}
        try:
            passed, reason = parse_check_verdict(check_path, root_real)
        except PermissionError as exc:
            return {"ok": False, "error": str(exc), "path": visited}
        nxt = routes.get(canon, routes.get(cur, {})).get("pass" if passed else "fail")
        if not nxt:
            return {"ok": passed, "terminal": canon, "path": visited, "reason": reason}
        cur = nxt
    return {"ok": False, "error": "max_steps exceeded", "path": visited}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hardened clean-room ICM workspace engine")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_links = sub.add_parser("links")
    p_links.add_argument("root")
    p_links.add_argument("--viz", default="")
    p_cold = sub.add_parser("cold-walk")
    p_cold.add_argument("root")
    p_cold.add_argument("--max-hops", type=int, default=2)
    try:
        ns = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2
    target = Path(ns.root)
    if not target.exists() or not target.is_dir():
        print(f"error: ROOT missing or not a directory: {target}", file=sys.stderr)
        return 2
    if ns.cmd == "links":
        res = audit_links_and_inputs(target)
        if ns.viz:
            try:
                export_offline_graph_html(res, Path(ns.viz))
            except PermissionError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
        print(json.dumps({"ok": res["ok"], "files": res["files"], "broken": len(res["broken"])}))
        return 0 if res["ok"] else 1
    if ns.cmd == "cold-walk":
        res = run_cold_walk_test(target, max_hops=ns.max_hops)
        print(json.dumps(res))
        return 0 if res["ok"] else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
