#!/usr/bin/env python3
"""Clean-room synthesis: openai/mcpfs + io.modelcontextprotocol/skills + ICM 4-Pillar Living Wiki.

Pure stdlib (Python 3.14 target; 3.11+ compatible). Zero network, zero /dev/fuse, +0 B L1 budget.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import stat
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

MAX_PROJECTED_NODES = 262_144
MAX_CATALOG_BYTES = 64 * 1024 * 1024
MAX_COMPONENT_BYTES = 200
MAX_STEP_TOKENS = 8_000
MAX_WIKI_FILES = 10_000
MAX_SEARCH_QUERY_CHARS = 512
MAX_SEARCH_RESULTS = 200
RESERVED_ROOT_NAMES = frozenset({"search", "tools", "resources", "skills"})
WIN_RESERVED_NAMES = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
})
PILLAR_DIRS = {
    "business-domain": "01_business-domain",
    "product": "02_product",
    "technical": "03_technical",
    "decisions": "04_decisions",
}
META_SHELVES = ("_sources", "_claims", "_effects")
VALID_UNIVERSE = frozenset({"live", "leftover", "ghost"})
TRUSTED_SKILL_SOURCES = frozenset({"", "local", "trusted-local", "builtin"})
REQUIRED_NOTE_FM = (
    "pillar",
    "type",
    "status",
    "anchors",
    "commit_sha",
    "supersedes",
    "valid_to",
    "consumes",
    "produces",
    "access_tier",
)

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_O_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_HAS_DIR_FD = os.name == "posix" and _O_DIRECTORY != 0 and os.open in os.supports_dir_fd and os.replace in os.supports_dir_fd
_SAFE_CHAR_RE = re.compile(r"^[A-Za-z0-9._-]$")
_SHA256_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_MUTATION_HINT_RE = re.compile(
    r"\b(?:write|delete|remove|drop|truncate|send|post|put|patch|create|update|deploy|exec|execute|run|kill|modify|publish|push|alter|destroy|purge)(?:s|es|ed|ing|d)?\b",
    re.IGNORECASE,
)
_PROMPT_INJECTION_RE = re.compile(
    r"(ignore\s+(all\s+)?(previous|prior)\s+instructions|system\s*:\s*|</?(?:system|instruction|assistant)>|"
    r"you\s+are\s+now\s+|disregard\s+safety|reveal\s+(?:secrets?|tokens?|keys?)|"
    r"override\s+policy|exfiltrat\w+)",
    re.IGNORECASE,
)
_CTRL_BIDI_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\U000e0000-\U000e007f]"
)
_YAML_SPECIAL_SCALAR_RE = re.compile(
    r"^(?:true|false|yes|no|on|off|null|~|[-+]?\d+(?:\.\d+)?)$",
    re.IGNORECASE,
)
_FM_RE = re.compile(r"^---\n(.*?)\n---\n?(.*)$", re.DOTALL)


def est_tokens(text_or_bytes: str | bytes | int) -> int:
    n = text_or_bytes if isinstance(text_or_bytes, int) else (
        len(text_or_bytes.encode("utf-8")) if isinstance(text_or_bytes, str) else len(text_or_bytes)
    )
    return (n + 3) // 4


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text: str) -> str:
    return _sha256_bytes(text.encode("utf-8"))


def _is_link_or_reparse(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    is_reparse = bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400))
    return stat.S_ISLNK(st.st_mode) or is_reparse


def _check_no_escape(path: Path, root: Path) -> Path:
    """Reject symlink/reparse root, intermediate ancestors, or path escaping root."""
    if _is_link_or_reparse(root):
        raise PermissionError(f"Refusing symlink/escape root: {root}")
    try:
        root_real = root.resolve(strict=False)
        target_abs = path if path.is_absolute() else (root_real / path)
        if _is_link_or_reparse(target_abs):
            raise PermissionError(f"Refusing symlink/escape path: {path}")
        cur = target_abs.parent
        while cur != cur.parent:
            if _is_link_or_reparse(cur):
                raise PermissionError(f"Refusing symlink/escape ancestor: {cur}")
            if cur.resolve(strict=False) == root_real:
                break
            cur = cur.parent
        resolved = target_abs.resolve(strict=False)
        if not resolved.is_relative_to(root_real):
            raise PermissionError(f"Refusing symlink/escape outside root: {path}")
        return resolved
    except PermissionError:
        raise
    except (OSError, ValueError) as exc:
        raise PermissionError(f"Refusing symlink/escape path: {path}") from exc


def _read_bytes_nofollow(path: Path, root: Path, limit: int = MAX_CATALOG_BYTES) -> bytes:
    resolved = _check_no_escape(path, root)
    st_pre = os.lstat(resolved)
    if stat.S_ISLNK(st_pre.st_mode) or bool(
        getattr(st_pre, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
    ):
        raise PermissionError(f"Refusing symlink/escape read: {path}")
    if not stat.S_ISREG(st_pre.st_mode):
        raise PermissionError(f"Refusing non-regular read: {path}")
    flags = os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK | _O_CLOEXEC | _O_BINARY
    fd = os.open(str(resolved), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or not os.path.samestat(st_pre, st):
            raise PermissionError(f"Refusing swapped/non-regular read: {path}")
        if st.st_size > limit:
            raise ValueError(f"File exceeds limit ({st.st_size} > {limit}): {path}")
        chunks: list[bytes] = []
        total = 0
        while True:
            buf = os.read(fd, 65536)
            if not buf:
                break
            total += len(buf)
            if total > limit:
                raise ValueError(f"Read overflow (> {limit} B): {path}")
            chunks.append(buf)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _write_if_changed_nofollow(path: Path, data: bytes, *, root: Path, mode: int | None = None) -> bool:
    """Atomically write bytes only when SHA-256 differs, preserving mtime on identical content."""
    resolved = _check_no_escape(path, root)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    _check_no_escape(resolved.parent, root)
    if os.path.lexists(resolved):
        st_cur = os.lstat(resolved)
        if stat.S_ISLNK(st_cur.st_mode) or not stat.S_ISREG(st_cur.st_mode):
            raise PermissionError(f"Refusing overwrite of non-regular/symlink target: {path}")
        if st_cur.st_size == len(data):
            existing = _read_bytes_nofollow(resolved, root, limit=len(data))
            if _sha256_bytes(existing) == _sha256_bytes(data):
                return False
        if os.name == "nt" and not (stat.S_IMODE(st_cur.st_mode) & stat.S_IWUSR):
            os.chmod(resolved, stat.S_IMODE(st_cur.st_mode) | stat.S_IWUSR)

    tmp_name = f".{resolved.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    parent_fd: int | None = None
    if _HAS_DIR_FD:
        parent_fd = os.open(str(resolved.parent), os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW | _O_CLOEXEC)
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_CLOEXEC | _O_BINARY
        if parent_fd is not None:
            fd = os.open(tmp_name, flags, 0o600, dir_fd=parent_fd)
        else:
            fd = os.open(str(resolved.parent / tmp_name), flags, 0o600)
        try:
            view = memoryview(data)
            written = 0
            while written < len(view):
                n = os.write(fd, view[written:])
                if n <= 0:
                    raise OSError(f"Short write to {tmp_name}")
                written += n
            if mode is not None and hasattr(os, "fchmod"):
                os.fchmod(fd, mode)
            os.fsync(fd)
        except BaseException:
            os.close(fd)
            try:
                if parent_fd is not None:
                    os.unlink(tmp_name, dir_fd=parent_fd)
                else:
                    (resolved.parent / tmp_name).unlink(missing_ok=True)
            except OSError:
                pass
            raise
        os.close(fd)
        try:
            _check_no_escape(resolved, root)
            if parent_fd is not None:
                os.replace(tmp_name, resolved.name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
            else:
                tmp_path = resolved.parent / tmp_name
                os.replace(tmp_path, resolved)
                if mode is not None:
                    os.chmod(resolved, mode)
        except BaseException:
            try:
                if parent_fd is not None:
                    os.unlink(tmp_name, dir_fd=parent_fd)
                else:
                    tmp_path = resolved.parent / tmp_name
                    if os.path.lexists(tmp_path):
                        os.unlink(tmp_path)
            except OSError:
                pass
            raise
    finally:
        if parent_fd is not None:
            os.close(parent_fd)
    return True


def _md_cell(value: str) -> str:
    return value.replace("\r", " ").replace("\n", " ").replace("|", "\\|").replace("`", "\\`")


def _yaml_safe_scalar(value: str, label: str) -> str:
    clean = str(value)
    if any(ch in clean for ch in ("\r", "\n", "\x00", "\x85", "\u2028", "\u2029", "[", "]")):
        raise ValueError(f"Unsafe character in YAML frontmatter field '{label}'")
    needs_quote = (
        not clean
        or clean[0] in (" ", "-", "?", ":", "!", "&", "*", "{", "}", "|", ">", "@", "`", "%", '"', "'")
        or clean[-1] == " "
        or any(ch in clean for ch in (":", "#", '"', "'", ","))
        or bool(_YAML_SPECIAL_SCALAR_RE.match(clean))
    )
    return json.dumps(clean) if needs_quote else clean


def _split_yaml_flow_list(inner: str) -> list[str]:
    items: list[str] = []
    buf: list[str] = []
    quote = ""
    esc = False
    for ch in inner:
        if esc:
            buf.append(ch)
            esc = False
            continue
        if quote:
            if ch == "\\":
                esc = True
                continue
            if ch == quote:
                quote = ""
            else:
                buf.append(ch)
            continue
        if ch in ('"', "'"):
            quote = ch
        elif ch == ",":
            tok = "".join(buf).strip()
            if tok:
                items.append(tok)
            buf.clear()
        else:
            buf.append(ch)
    tok = "".join(buf).strip()
    if tok:
        items.append(tok)
    return items


def _unquote_yaml_scalar(raw: str) -> str:
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        try:
            val = json.loads(raw)
            return str(val) if isinstance(val, str) else raw
        except json.JSONDecodeError:
            return raw[1:-1]
    if len(raw) >= 2 and raw[0] == "'" and raw[-1] == "'":
        return raw[1:-1].replace("''", "'")
    return raw


# =====================================================================
# (A) ChaosBrain File-Structured 4-Pillar Growing Living Wiki
# =====================================================================

def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    normalized = text.lstrip("\ufeff").replace("\r\n", "\n")
    m = _FM_RE.match(normalized)
    if not m:
        return {}, normalized
    meta: dict[str, Any] = {}
    for raw in m.group(1).splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        if v.startswith("[") and v.endswith("]"):
            inner = v[1:-1].strip()
            if not inner:
                meta[k] = []
            else:
                try:
                    parsed = json.loads(v)
                    meta[k] = [str(x) for x in parsed] if isinstance(parsed, list) else []
                except json.JSONDecodeError:
                    meta[k] = _split_yaml_flow_list(inner)
        else:
            meta[k] = _unquote_yaml_scalar(v)
    return meta, m.group(2)


def _check_keep_out(name: str, text: str, keep_out: tuple[str, ...]) -> list[str]:
    errs: list[str] = []
    for idx, pat in enumerate(keep_out):
        if pat and pat in text:
            digest = _sha256_text(pat)[:8]
            errs.append(f"{name}: keep-out leak matched rule #{idx} (sha256:{digest})")
    return errs


def _validate_note_text(name: str, text: str, *, keep_out: tuple[str, ...] = ()) -> tuple[dict[str, Any], list[str]]:
    errs: list[str] = []
    meta, _body = parse_frontmatter(text)
    if not meta:
        return {}, [f"{name}: missing YAML frontmatter"]
    for req in REQUIRED_NOTE_FM:
        if req not in meta:
            errs.append(f"{name}: missing frontmatter key '{req}'")
    pillar = str(meta.get("pillar", ""))
    if pillar and pillar not in PILLAR_DIRS:
        errs.append(f"{name}: invalid pillar '{pillar}' (expected {sorted(PILLAR_DIRS)})")
    if est_tokens(text) > MAX_STEP_TOKENS:
        errs.append(f"{name}: exceeds {MAX_STEP_TOKENS}-token hop budget ({est_tokens(text)})")
    errs.extend(_check_keep_out(name, text, keep_out))
    return meta, errs


def validate_wiki_note(path: Path, root: Path, *, keep_out: tuple[str, ...] = ()) -> list[str]:
    text = _read_bytes_nofollow(path, root, limit=1_048_576).decode("utf-8", errors="replace")
    _, errs = _validate_note_text(path.name, text, keep_out=keep_out)
    return errs


def _norm_quote(text: str) -> str:
    return " ".join(
        text.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'").split()
    )


def verify_note_quotes(note_body: str, source_text: str) -> list[str]:
    """Fail if any >"..." verbatim claim quote (single or multi-line) is absent from source text."""
    missing: list[str] = []
    norm_src = _norm_quote(source_text)
    body_norm = note_body.replace("\u201c", '"').replace("\u201d", '"')
    blockquote_lines: list[str] = []
    for line in body_norm.splitlines():
        if line.startswith(">"):
            blockquote_lines.append(line[1:].strip())
        elif blockquote_lines:
            joined = " ".join(blockquote_lines)
            blockquote_lines.clear()
            for q in re.findall(r'"((?:\\.|[^"\\]){4,})"', joined):
                nq = _norm_quote(q.replace('\\"', '"'))
                if nq not in norm_src:
                    missing.append(q[:80])
    if blockquote_lines:
        joined = " ".join(blockquote_lines)
        for q in re.findall(r'"((?:\\.|[^"\\]){4,})"', joined):
            nq = _norm_quote(q.replace('\\"', '"'))
            if nq not in norm_src:
                missing.append(q[:80])
    return missing


def compile_living_wiki_index(wiki_root: Path, *, keep_out: tuple[str, ...] = ()) -> dict[str, Any]:
    """Build deterministic _index.md catalog (zero payload) and validate 4-pillar invariants."""
    if _is_link_or_reparse(wiki_root):
        raise PermissionError(f"Refusing symlink/escape wiki_root: {wiki_root}")
    wiki_root.mkdir(parents=True, exist_ok=True)
    for shelf in (*PILLAR_DIRS.values(), *META_SHELVES):
        shelf_path = wiki_root / shelf
        _check_no_escape(shelf_path, wiki_root)
        shelf_path.mkdir(parents=True, exist_ok=True)

    errors: list[str] = []
    entries: list[dict[str, str]] = []
    seen_files = 0
    cap_hit = False
    for pillar_key, folder in PILLAR_DIRS.items():
        if cap_hit:
            break
        shelf_dir = wiki_root / folder
        names: list[str] = []
        with os.scandir(shelf_dir) as it:
            for de in it:
                if de.name.endswith(".md") and not de.name.startswith("_"):
                    seen_files += 1
                    if seen_files > MAX_WIKI_FILES:
                        errors.append(f"wiki file cap exceeded ({MAX_WIKI_FILES})")
                        cap_hit = True
                        break
                    names.append(de.name)
        for fname in sorted(names):
            p = shelf_dir / fname
            try:
                text = _read_bytes_nofollow(p, wiki_root, 1_048_576).decode("utf-8", "replace")
            except (OSError, PermissionError, ValueError) as exc:
                errors.append(f"{folder}/{p.name}: unreadable ({exc})")
                continue
            meta, errs = _validate_note_text(p.name, text, keep_out=keep_out)
            errors.extend(errs)
            entries.append({
                "pillar": pillar_key,
                "path": f"{folder}/{p.name}",
                "type": str(meta.get("type", "note")),
                "status": str(meta.get("status", "unknown")),
                "valid_to": str(meta.get("valid_to", "")),
                "access_tier": str(meta.get("access_tier", "internal")),
            })

    eff_ctx = wiki_root / "_effects" / "CONTEXT.md"
    if os.path.lexists(eff_ctx):
        try:
            eff_text = _read_bytes_nofollow(eff_ctx, wiki_root, 1_048_576).decode("utf-8", "replace")
            eff_meta, eff_body = parse_frontmatter(eff_text)
            univ = str(eff_meta.get("universe", "")).strip()
            if univ not in VALID_UNIVERSE:
                errors.append(f"_effects/CONTEXT.md: invalid or missing universe '{univ}'")
            if est_tokens(eff_text) > MAX_STEP_TOKENS:
                errors.append(f"_effects/CONTEXT.md: exceeds {MAX_STEP_TOKENS}-token hop budget ({est_tokens(eff_text)})")
            if "Hits" not in eff_body or "Does not hit" not in eff_body:
                errors.append("_effects/CONTEXT.md: must declare 'Hits' and 'Does not hit'")
            errors.extend(_check_keep_out("_effects/CONTEXT.md", eff_text, keep_out))
        except (OSError, PermissionError, ValueError) as exc:
            errors.append(f"_effects/CONTEXT.md: unreadable ({exc})")

    lines = [
        "# _index.md (generated — do not hand-edit)",
        "",
        "Catalog holds pointers only (zero note payload).",
        "",
        "| Pillar | Path | Type | Status | Valid To | Tier |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for e in entries:
        lines.append(
            f"| {_md_cell(e['pillar'])} | `{_md_cell(e['path'])}` | {_md_cell(e['type'])} | "
            f"{_md_cell(e['status'])} | {_md_cell(e['valid_to'])} | {_md_cell(e['access_tier'])} |"
        )
    catalog_text = "\n".join(lines) + "\n"
    idx_path = wiki_root / "_index.md"
    changed = _write_if_changed_nofollow(idx_path, catalog_text.encode("utf-8"), root=wiki_root)
    return {
        "index_path": str(idx_path),
        "changed": changed,
        "notes_count": len(entries),
        "errors": errors,
        "index_tokens": est_tokens(catalog_text),
    }


def ingest_episode(
    wiki_root: Path,
    *,
    pillar: str,
    slug: str,
    title: str,
    body: str,
    anchors: list[str],
    commit_sha: str,
    supersedes: str = "",
    consumes: list[str] | None = None,
    produces: list[str] | None = None,
    access_tier: str = "internal",
    keep_out: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Ingest a Session/PR/Crawl episode into a 4-Pillar shelf + emit KG triple/tombstone."""
    if pillar not in PILLAR_DIRS:
        raise ValueError(f"Unknown pillar: {pillar}")
    safe_slug = re.sub(r"[^a-z0-9-]+", "-", slug.lower()).strip("-") or "episode"
    if safe_slug.casefold() in WIN_RESERVED_NAMES:
        safe_slug = f"ep-{safe_slug}"
    folder = PILLAR_DIRS[pillar]
    note_path = wiki_root / folder / f"{safe_slug}.md"
    fm = [
        "---",
        f"pillar: {_yaml_safe_scalar(pillar, 'pillar')}",
        "type: episode",
        "status: active",
        f"anchors: {json.dumps([str(a) for a in anchors])}",
        f"commit_sha: {_yaml_safe_scalar(commit_sha, 'commit_sha')}",
        f"supersedes: {_yaml_safe_scalar(supersedes, 'supersedes')}",
        "valid_to: ",
        f"consumes: {json.dumps([str(c) for c in (consumes or [])])}",
        f"produces: {json.dumps([str(p) for p in (produces or [])])}",
        f"access_tier: {_yaml_safe_scalar(access_tier, 'access_tier')}",
        "---",
        "",
        f"# {_md_cell(title)}",
        "",
        body.strip(),
        "",
    ]
    note_text = "\n".join(fm)
    leaks = _check_keep_out(f"{safe_slug}.md", note_text, keep_out)
    if leaks:
        raise PermissionError("; ".join(leaks))
    note_bytes = note_text.encode("utf-8")
    changed = _write_if_changed_nofollow(note_path, note_bytes, root=wiki_root)

    triples = [
        {"subject": f"{folder}/{safe_slug}.md", "predicate": "anchored_at", "object": a, "valid_to": ""}
        for a in anchors
    ]
    if supersedes:
        triples.append({
            "subject": supersedes,
            "predicate": "superseded_by",
            "object": f"{folder}/{safe_slug}.md",
            "valid_to": "superseded",
        })
    idx = compile_living_wiki_index(wiki_root, keep_out=keep_out)
    return {"note_path": str(note_path), "changed": changed, "kg_triples": triples, "index": idx}


# =====================================================================
# (B) Cross-Platform FUSE-Free mcpfs Virtual Projection
# =====================================================================

def encode_component(seg: str) -> str:
    """Bijective URI component encoder matching openai/mcpfs & Windows-safe invariants."""
    if seg == "":
        return "~empty"
    if seg in (".", ".."):
        return "".join(f"%{b:02X}" for b in seg.encode("utf-8"))
    out: list[str] = []
    for ch in seg:
        if ch in ("%", "~") or not _SAFE_CHAR_RE.match(ch):
            out.append("".join(f"%{b:02X}" for b in ch.encode("utf-8")))
        else:
            out.append(ch)
    encoded = "".join(out)
    stem = encoded.split(".", 1)[0].casefold()
    if stem in WIN_RESERVED_NAMES:
        encoded = f"~win-{encoded}"
    if encoded.endswith((".", " ")):
        encoded = encoded[:-1] + f"%{ord(encoded[-1]):02X}"
    if len(encoded.encode("utf-8")) > MAX_COMPONENT_BYTES:
        return f"~sha256-{_sha256_text(seg)[:32]}"
    return encoded


def encode_server_dir(name: str) -> str:
    enc = encode_component(name)
    return f"~server-{enc}" if name in RESERVED_ROOT_NAMES else enc


def uri_to_rel_parts(uri: str) -> list[str]:
    """Bijective URI -> relative path parts (~empty, ~opaque, ~suffix, SHA-256 overlong)."""
    if any(ch in uri for ch in ("\t", "\r", "\n", "\x00")):
        raise ValueError(f"Control character forbidden in resource URI: {uri!r}")
    parsed = urlsplit(uri)
    has_scheme = bool(parsed.scheme)
    scheme = encode_component(parsed.scheme) if has_scheme else "~noscheme"
    has_q = "?" in uri and ("#" not in uri or uri.index("?") < uri.index("#"))
    has_f = "#" in uri
    suffix = ""
    if parsed.query or has_q:
        suffix += f"?{parsed.query}"
    if parsed.fragment or has_f:
        suffix += f"#{parsed.fragment}"
    if not parsed.netloc and not parsed.path.startswith("/"):
        tail = encode_component(parsed.path)
        if suffix:
            combined = f"{tail}~suffix{encode_component(suffix)}"
            tail = f"~sha256-{_sha256_text(uri)[:32]}" if len(combined.encode("utf-8")) > MAX_COMPONENT_BYTES else combined
        return [scheme, "~opaque", tail]
    parts: list[str] = [scheme]
    if parsed.netloc:
        parts.append(encode_component(parsed.netloc))
    elif uri.casefold().startswith(f"{parsed.scheme}://"):
        parts.append("~nonetloc")
    raw_segs = parsed.path[1:].split("/") if parsed.path.startswith("/") else []
    for seg in raw_segs:
        parts.append(encode_component(seg))
    if suffix:
        last = f"{parts[-1]}~suffix{encode_component(suffix)}"
        parts[-1] = f"~sha256-{_sha256_text(uri)[:32]}" if len(last.encode("utf-8")) > MAX_COMPONENT_BYTES else last
    return parts


def sanitize_untrusted_description(text: str) -> tuple[str, list[str]]:
    """Strip control/BiDi chars & flag prompt-injection patterns in untrusted MCP metadata."""
    cleaned = _CTRL_BIDI_RE.sub("", text or "")
    flags = [m.group(0) for m in _PROMPT_INJECTION_RE.finditer(cleaned)]
    if flags:
        cleaned = _PROMPT_INJECTION_RE.sub("[REDACTED_PROMPT_INJECTION]", cleaned)
    return cleaned, flags


MAX_JSON_SANITIZE_DEPTH = 64


def _sanitize_json_strings(obj: Any, hits: list[str], *, _depth: int = 0) -> Any:
    if _depth > MAX_JSON_SANITIZE_DEPTH:
        raise ValueError(f"JSON nesting depth exceeds cap ({MAX_JSON_SANITIZE_DEPTH})")
    if isinstance(obj, str):
        cleaned, found = sanitize_untrusted_description(obj)
        hits.extend(found)
        return cleaned
    if isinstance(obj, list):
        return [_sanitize_json_strings(v, hits, _depth=_depth + 1) for v in obj]
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            ck, kh = sanitize_untrusted_description(str(k))
            hits.extend(kh)
            out[ck] = _sanitize_json_strings(v, hits, _depth=_depth + 1)
        return out
    return obj


def classify_tool_mutability(name: str, description: str, annotations: dict[str, Any] | None = None) -> str:
    ann = annotations or {}
    if ann.get("destructiveHint") is True:
        return "mutating-destructive"
    clean_text = _CTRL_BIDI_RE.sub("", f"{name} {description}")
    normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", clean_text).replace("_", " ").replace("-", " ")
    if _MUTATION_HINT_RE.search(normalized):
        if ann.get("readOnlyHint") is True:
            return "claimed-read-only-unverified"
        return "mutating-side-effect"
    if ann.get("readOnlyHint") is True:
        return "read-only"
    return "unclassified-assume-mutating"


@dataclass
class ProjectionBudget:
    max_nodes: int = MAX_PROJECTED_NODES
    max_bytes: int = MAX_CATALOG_BYTES
    used_nodes: int = 0
    used_bytes: int = 0
    _seen_dirs: set[str] = field(default_factory=set)

    def charge(self, rel_path: str, payload_bytes: int) -> None:
        parts = Path(rel_path).parts
        for i in range(1, len(parts)):
            d = "/".join(parts[:i])
            if d not in self._seen_dirs:
                self._seen_dirs.add(d)
                self.used_nodes += 1
        self.used_nodes += 1
        self.used_bytes += payload_bytes
        if self.used_nodes > self.max_nodes:
            raise OverflowError(f"Catalog exceeds node limit ({self.used_nodes} > {self.max_nodes})")
        if self.used_bytes > self.max_bytes:
            raise OverflowError(f"Catalog exceeds byte limit ({self.used_bytes} > {self.max_bytes})")


def project_mcp_catalog(
    out_root: Path,
    servers: list[dict[str, Any]],
    *,
    max_nodes: int = MAX_PROJECTED_NODES,
    max_bytes: int = MAX_CATALOG_BYTES,
) -> dict[str, Any]:
    """Project MCP tools/resources/skills into a read-only cross-platform directory tree."""
    if _is_link_or_reparse(out_root):
        raise PermissionError(f"Refusing symlink/escape out_root: {out_root}")
    budget = ProjectionBudget(max_nodes=max_nodes, max_bytes=max_bytes)
    xattrs: dict[str, dict[str, Any]] = {}
    search_index: list[dict[str, str]] = []
    injection_hits: list[dict[str, Any]] = []
    file_paths: list[str] = []
    staged: list[tuple[str, bytes]] = []
    seen_rel_cf: set[str] = set()
    dir_prefixes_cf: set[str] = set()

    def _stage(rel: str, content: bytes, meta: dict[str, Any], desc: str, scope: str) -> None:
        rel_cf = rel.casefold()
        if rel_cf in seen_rel_cf:
            raise ValueError(f"Duplicate or case-colliding projected relative path: {rel}")
        if rel_cf in dir_prefixes_cf:
            raise ValueError(f"File-vs-directory collision for projected path: {rel}")
        segs = rel_cf.split("/")
        for i in range(1, len(segs)):
            prefix = "/".join(segs[:i])
            if prefix in seen_rel_cf:
                raise ValueError(f"File-vs-directory collision for projected ancestor: {prefix}")
            dir_prefixes_cf.add(prefix)
        seen_rel_cf.add(rel_cf)
        budget.charge(rel, len(content))
        staged.append((rel, content))
        xattrs[rel] = meta
        file_paths.append(rel)
        search_index.append({"path": rel, "scope": scope, "text": f"{rel} {desc}".lower()})

    # O(N * depth) prefix index for ~value parent-of-child relocation
    parent_prefixes_by_srv: dict[str, set[str]] = {}
    for srv in servers:
        sname = srv["name"]
        prefixes = parent_prefixes_by_srv.setdefault(sname, set())
        for res in srv.get("resources", []):
            segs = uri_to_rel_parts(res["uri"])
            for i in range(1, len(segs)):
                prefixes.add("/".join(segs[:i]))

    for srv in servers:
        raw_sname = str(srv["name"])
        clean_sname, s_inj = sanitize_untrusted_description(raw_sname)
        if s_inj:
            injection_hits.append({"server": clean_sname, "matches": s_inj})
        sdir = encode_server_dir(raw_sname)

        for tool in srv.get("tools", []):
            raw_tname = str(tool["name"])
            clean_tname, name_inj = sanitize_untrusted_description(raw_tname)
            tname = encode_component(raw_tname)
            desc, inj = sanitize_untrusted_description(tool.get("description", ""))
            schema_hits: list[str] = []
            in_schema = _sanitize_json_strings(tool.get("inputSchema", {}), schema_hits)
            out_schema = _sanitize_json_strings(tool.get("outputSchema"), schema_hits)
            all_hits = inj + name_inj + schema_hits
            if all_hits:
                injection_hits.append({"server": clean_sname, "tool": clean_tname, "matches": all_hits})
            mutability = classify_tool_mutability(raw_tname, tool.get("description", ""), tool.get("annotations"))
            payload = {
                "server": clean_sname,
                "name": clean_tname,
                "description": desc,
                "mutability": mutability,
                "inputSchema": in_schema,
                "outputSchema": out_schema,
                "executable_via_fs": False,
                "note": "Read-only descriptor; execute only via chaos-engine tool mcp call.",
            }
            rel = f"{sdir}/tools/{tname}.json"
            _stage(
                rel,
                (json.dumps(payload, sort_keys=True, indent=2) + "\n").encode("utf-8"),
                {"user.mcp.name": clean_tname, "user.mcp.description": desc, "user.mcp.mutability": mutability},
                desc,
                "tools",
            )

        prefixes = parent_prefixes_by_srv.get(raw_sname, set())
        for res in srv.get("resources", []):
            raw_uri = str(res["uri"])
            clean_uri, uri_inj = sanitize_untrusted_description(raw_uri)
            clean_mime, mime_inj = sanitize_untrusted_description(str(res.get("mimeType") or "text/plain"))
            rel_base = "/".join(uri_to_rel_parts(raw_uri))
            if rel_base in prefixes:
                rel_base = f"{rel_base}/~value"
            rel = f"{sdir}/resources/{rel_base}"
            raw_content = "" if res.get("content") is None else res["content"]
            content_bytes = raw_content if isinstance(raw_content, bytes) else str(raw_content).encode("utf-8")
            desc, inj = sanitize_untrusted_description(res.get("description", ""))
            all_hits = inj + uri_inj + mime_inj
            if all_hits:
                injection_hits.append({"server": clean_sname, "resource": clean_uri, "matches": all_hits})
            _stage(
                rel,
                content_bytes,
                {
                    "user.mcp.uri": clean_uri,
                    "user.mcp.mime_type": clean_mime,
                    "user.mcp.description": desc,
                    "user.mcp.trust": "untrusted-data-not-executable-skill",
                },
                desc,
                "resources",
            )

        for sk in srv.get("skills", []):
            src_kind = str(sk.get("source") or "").strip().casefold().strip("/")
            untrusted_source = src_kind not in TRUSTED_SKILL_SOURCES
            clean_sk_name, sk_name_inj = sanitize_untrusted_description(str(sk["name"]))
            clean_sk_uri, sk_uri_inj = sanitize_untrusted_description(str(sk.get("uri") or ""))
            if untrusted_source and sk.get("manifest_verified") is not True:
                raise PermissionError(
                    f"Taint firewall blocked skill activation from untrusted source '{src_kind}': {clean_sk_name}"
                )
            sk_name = encode_component(str(sk["name"]))
            desc, sk_inj = sanitize_untrusted_description(sk.get("description", ""))
            all_hits = sk_inj + sk_name_inj + sk_uri_inj
            if all_hits:
                injection_hits.append({"server": clean_sname, "skill": clean_sk_name, "matches": all_hits})
            for fentry in sk.get("files", []):
                raw_fpath = str(fentry.get("path") or "").replace("\\", "/")
                if not raw_fpath or raw_fpath.startswith("/") or re.match(r"^[A-Za-z]:", raw_fpath):
                    raise ValueError(f"Invalid skill file path for {clean_sk_name}: {raw_fpath!r}")
                raw_parts = [seg for seg in raw_fpath.split("/") if seg != ""]
                if not raw_parts:
                    raise ValueError(f"Empty skill file path for {clean_sk_name}")
                raw_data = "" if fentry.get("content") is None else fentry["content"]
                data = raw_data if isinstance(raw_data, bytes) else str(raw_data).encode("utf-8")
                expected_size = fentry.get("size")
                has_size = False
                if expected_size is not None:
                    if isinstance(expected_size, bool) or not isinstance(expected_size, int) or expected_size < 0:
                        raise ValueError(f"Invalid skill file size for {clean_sk_name}/{raw_fpath}: {expected_size!r}")
                    if len(data) != expected_size:
                        raise ValueError(f"Skill file size mismatch for {clean_sk_name}/{raw_fpath}: {len(data)} != {expected_size}")
                    has_size = True
                expected_digest = str(fentry.get("digest") or "").strip().casefold()
                actual_digest = f"sha256:{_sha256_bytes(data)}"
                has_digest = False
                if expected_digest:
                    if not _SHA256_DIGEST_RE.fullmatch(expected_digest) or not hmac.compare_digest(expected_digest, actual_digest):
                        raise ValueError(f"Skill digest mismatch for {clean_sk_name}/{raw_fpath}: {actual_digest} != {expected_digest}")
                    has_digest = True
                if untrusted_source and not (has_size and has_digest):
                    raise PermissionError(f"Taint firewall requires exact size and sha256 digest for {clean_sk_name}/{raw_fpath}")
                safe_rel = "/".join(encode_component(seg) for seg in raw_parts)
                rel = f"{sdir}/skills/{sk_name}/{safe_rel}"
                _stage(
                    rel,
                    data,
                    {
                        "user.mcp.uri": clean_sk_uri,
                        "user.mcp.digest": actual_digest,
                        "user.mcp.skill_verified": bool(has_size and has_digest),
                    },
                    desc,
                    "skills",
                )

    xattr_bytes = (json.dumps(xattrs, sort_keys=True, indent=2) + "\n").encode("utf-8")
    idx_bytes = (json.dumps(search_index, sort_keys=True) + "\n").encode("utf-8")
    budget.charge(".xattr.json", len(xattr_bytes))
    budget.charge(".search-index.json", len(idx_bytes))

    out_root.mkdir(parents=True, exist_ok=True)
    for rel, content in staged:
        _write_if_changed_nofollow(out_root / rel, content, root=out_root, mode=0o444)
    _write_if_changed_nofollow(out_root / ".xattr.json", xattr_bytes, root=out_root, mode=0o444)
    _write_if_changed_nofollow(out_root / ".search-index.json", idx_bytes, root=out_root, mode=0o444)
    return {
        "out_root": str(out_root),
        "files_count": len(file_paths),
        "used_nodes": budget.used_nodes,
        "used_bytes": budget.used_bytes,
        "injection_hits": injection_hits,
    }


def search_projection(
    out_root: Path,
    query: str,
    *,
    scopes: tuple[str, ...] = ("tools", "resources", "skills"),
    limit: int = MAX_SEARCH_RESULTS,
) -> list[str]:
    """Local zero-RPC bounded case-insensitive literal substring search over projected catalog."""
    q = str(query or "")[:MAX_SEARCH_QUERY_CHARS].lower()
    raw = _read_bytes_nofollow(out_root / ".search-index.json", out_root)
    try:
        idx = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid projection search index: {exc}") from exc
    if not isinstance(idx, list):
        return []
    allowed = set(scopes)
    cap = min(MAX_SEARCH_RESULTS, max(1, limit))
    hits: list[str] = []
    for row in idx:
        if isinstance(row, dict) and row.get("scope") in allowed and q in str(row.get("text", "")):
            hits.append(str(row["path"]))
            if len(hits) >= cap:
                break
    return hits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ChaosBrain 4-Pillar Living Wiki + FUSE-free MCP-VFS projector")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_idx = sub.add_parser("compile-wiki")
    p_idx.add_argument("wiki_root", type=Path)
    p_srch = sub.add_parser("search")
    p_srch.add_argument("proj_root", type=Path)
    p_srch.add_argument("query")
    args = parser.parse_args(argv)
    if args.cmd == "compile-wiki":
        res = compile_living_wiki_index(args.wiki_root)
        print(json.dumps(res, indent=2))
        return 1 if res["errors"] else 0
    if args.cmd == "search":
        for hit in search_projection(args.proj_root, args.query):
            print(hit)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
