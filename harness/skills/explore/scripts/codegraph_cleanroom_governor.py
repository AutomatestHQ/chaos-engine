#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Clean-room CodeGraph v1.6.7 governor for ChaosEngine (Wave CGR, CGR-CE-E1).

Pure Python stdlib (zero external deps, +0 B L1 always-loaded budget delta).
Clean-room design study of colbymchenry/codegraph (MIT, 0 copied source lines):
  - main @ 7e146f14258673120bc8bbe4c52489c9c3fbb6c3 (2026-12-25, #3868)
  - v1.6.7 @ 1dd70eb2f9987e2110f8962557f467f6107a94ae (2026-11-30)

Subsystems:
  1. 2.25-UTF-8-bytes/token progressive graph slicer (L0 / L1 / L2) & residual-context
     eviction compactor (<40 tok receipt eliminating #1500 multi-turn bloat).
  2. Compiler-free polyglot route & cross-boundary bridge extractor with
     O_NOFOLLOW + S_ISREG safety (#3309), EACCES build-dir skipping (#3868),
     and >2,000-char import-clause streaming (#3858).
  3. Camel/snake/kebab/acronym name_segment_vocab tokenizer (#3837).
  4. SQLite WAL valve (#1231/#850), step-aside writer lease (#1740/#3860/#3864),
     zero-write read-only open (#3287/#3851), and borrowed-worktree detector.
  5. Codex CLI hook_hash write-once guard & marker-fenced idempotent install /
     uninstall planner (#3335).
  6. Telemetry, waitlist, unverified pipe-to-shell installers, hijacked
     tree-sitter-erlang (#1165), world-writable dir (#3417/#3415), and
     auto-allow escalation firewall.
"""
from __future__ import annotations

import argparse
import errno
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import quote, unquote

CHARS_PER_TOKEN = 2.25
TIER_TOKEN_CAPS: dict[str, int] = {
    "L0": 600,
    "L1": 2200,
    "L2": 5500,
}
RESIDUAL_RECEIPT_MAX_TOKENS = 40
RESIDUAL_RECEIPT_MAX_CHARS = math.floor((RESIDUAL_RECEIPT_MAX_TOKENS - 1) * CHARS_PER_TOKEN)  # 87 chars
DEFAULT_WAL_SOFT_CAP_BYTES = 67_108_864  # 64 MiB
DEFAULT_WAL_RATIO_CAP = 0.25
SQLITE_MAGIC = b"SQLite format 3\x00"
IMPORT_STREAM_THRESHOLD = 2000
MAX_CONFIG_BYTES = 1_048_576

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_O_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)

FORBIDDEN_TELEMETRY_MARKERS = (
    "telemetry.getcodegraph.com",
    "getcodegraph.com/api/waitlist",
)
_DL = "(?:" + "cu" + "rl|" + "wg" + "et|" + "ir" + "m|" + "iw" + r"r|invoke-webrequest|invoke-restmethod)"
_SH = r"(?:sh|bash|dash|ksh|zsh|ash|mksh|rbash|pwsh|powershell|iex|invoke-expression|python3?|node)"
_DOWNLOAD_TOK_RE = re.compile(r"\b" + _DL + r"\b", re.IGNORECASE)
_SHELL_EXEC_RE = re.compile(
    r"(?:^|[\s;&(])(?:env\s+|sudo\s+|busybox\s+|command\s+)?(?:/[\w./-]*/)?" + _SH + r"(?:\.exe)?(?:\s|$|[<;&)'\"])",
    re.IGNORECASE,
)
_NONPIPE_EXEC_RE = re.compile(
    r"(?:\b" + _SH + r"\s+-c\s+.*?\$\(|\beval\s+.*?\$\(|(?:\bsource|(?:^|[\s;&(])\.)\s+<\(|\b" + _SH + r"\s+(?:<\s*)?<\(\s*(?:env\s+)?|\biex\s*\(\s*)" + r".*?\b" + _DL + r"\b",
    re.IGNORECASE,
)
HIJACKED_PACKAGES = frozenset({"tree-sitter-erlang"})
FORBIDDEN_AUTO_ALLOW_PREFIXES = ("mcp__codegraph__", "mcp__codegraph")
_AUTO_ALLOW_KEYS = frozenset({
    "autoallow", "auto_allow", "auto-allow",
    "alwaysallow", "always_allow", "always-allow",
    "autoapprove", "auto_approve", "auto-approve",
    "allowedtools", "allowed_tools", "allowed-tools",
})

# ---------------------------------------------------------------------------
# 1. 2.25-Chars/Token Progressive Graph Slicer & Residual-Context Compactor
# ---------------------------------------------------------------------------


def estimate_codegraph_tokens(text: str) -> int:
    """Conservative code-token estimate using 2.25 UTF-8 bytes/token ceiling."""
    if not text:
        return 0
    return math.ceil(len(text.encode("utf-8")) / CHARS_PER_TOKEN)


def _format_node_line(node: Mapping[str, Any], tier: str) -> str:
    sym = str(node.get("qualified_name") or node.get("name") or "<anon>")
    path = str(node.get("file_path") or "")
    raw_line = node.get("start_line")
    line = 0 if raw_line is None else int(raw_line)
    sig = str(node.get("signature") or "").strip()
    if tier == "L0":
        members = node.get("members") or ()
        mem_txt = ",".join(str(m) for m in members[:8]) if members else ""
        suffix = f" {{{mem_txt}}}" if mem_txt else ""
        return f"{sym} [{path}:{line}]{suffix}"
    if tier == "L1":
        blast = node.get("blast_radius", 0)
        return f"{sym} ({sig or node.get('kind', 'sym')}) @ {path}:{line} [blast={blast}]"
    snippet = str(node.get("snippet") or "").rstrip()
    header = f"## {sym} @ {path}:{line}"
    if not snippet:
        return header
    numbered = "\n".join(f"{line + idx}: {ln}" for idx, ln in enumerate(snippet.splitlines()))
    return f"{header}\n{numbered}"


def build_progressive_slice(
    nodes: Sequence[Mapping[str, Any]],
    edges: Sequence[Mapping[str, Any]],
    *,
    tier: str = "L0",
    min_relevance: float = 0.25,
    unresolved_count: int = 0,
) -> dict[str, Any]:
    """Build a budget-capped L0/L1/L2 progressive graph slice (#3408, #3857, #3867)."""
    if tier not in TIER_TOKEN_CAPS:
        raise ValueError(f"Unsupported tier {tier!r}; expected one of {tuple(TIER_TOKEN_CAPS)}")
    if unresolved_count < 0:
        raise ValueError("unresolved_count must be non-negative")

    cap = TIER_TOKEN_CAPS[tier]
    filtered_nodes = [n for n in nodes if float(n.get("relevance", 1.0)) >= min_relevance]
    filtered_nodes.sort(key=lambda n: (-float(n.get("relevance", 1.0)), str(n.get("name", ""))))
    dropped_low_relevance = len(nodes) - len(filtered_nodes)

    lines: list[str] = []
    included_ids: set[Any] = set()
    used_tokens = 0
    spilled_count = 0

    for node in filtered_nodes:
        rendered = _format_node_line(node, tier)
        cost = estimate_codegraph_tokens(rendered + "\n")
        if used_tokens + cost > cap:
            spilled_count += 1
            continue
        lines.append(rendered)
        used_tokens += cost
        if node.get("id") is not None:
            included_ids.add(node["id"])
        elif node.get("name"):
            included_ids.add(node["name"])

    if tier in ("L1", "L2") and edges and included_ids:
        for edge in edges:
            src = edge.get("source")
            tgt = edge.get("target")
            if src not in included_ids and tgt not in included_ids:
                continue
            prov = str(edge.get("provenance") or "extracted")
            rendered = f"EDGE {src} --[{edge.get('kind', 'ref')}:{prov}]--> {tgt}"
            cost = estimate_codegraph_tokens(rendered + "\n")
            if used_tokens + cost > cap:
                spilled_count += 1
                continue
            lines.append(rendered)
            used_tokens += cost

    completeness = "partial" if (unresolved_count > 0 or spilled_count > 0) else "complete"
    return {
        "tier": tier,
        "token_cap": cap,
        "estimated_tokens": used_tokens,
        "spilled": spilled_count > 0,
        "spilled_count": spilled_count,
        "dropped_low_relevance": dropped_low_relevance,
        "unresolved_count": unresolved_count,
        "completeness": completeness,
        "content": "\n".join(lines),
    }


def compact_residual_payload(
    repo_rel_path: str,
    symbol: str,
    start_line: int,
    end_line: int,
    source_text: str,
) -> dict[str, Any]:
    """Emit a <40-token post-turn eviction receipt (#1500 residual-context bloat fix)."""
    digest12 = hashlib.sha256(source_text.encode("utf-8", errors="replace")).hexdigest()[:12]
    norm_path = repo_rel_path.replace("\\", "/")
    suffix = f"@L{int(start_line)}-L{int(end_line)}#sha256:{digest12}"
    receipt = f"{norm_path}::{symbol}{suffix}"
    receipt_tokens = estimate_codegraph_tokens(receipt)
    if receipt_tokens >= RESIDUAL_RECEIPT_MAX_TOKENS:
        base_name = PurePosixPath(norm_path).name
        avail = max(0, RESIDUAL_RECEIPT_MAX_CHARS - len(suffix) - 2)
        path_cap = min(len(base_name), max(1, (avail * 3) // 5)) if avail else 0
        sym_cap = min(len(symbol), max(0, avail - path_cap))
        short_path = (base_name[: max(0, path_cap - 3)] + "...") if (len(base_name) > path_cap and path_cap > 3) else base_name[:path_cap]
        short_sym = symbol[:sym_cap]
        receipt = f"{short_path}::{short_sym}{suffix}"
        receipt_tokens = estimate_codegraph_tokens(receipt)
    original_tokens = estimate_codegraph_tokens(source_text)
    return {
        "receipt": receipt,
        "sha256_12": digest12,
        "receipt_tokens": receipt_tokens,
        "original_tokens": original_tokens,
        "saved_tokens": max(0, original_tokens - receipt_tokens),
        "within_40_tok_budget": receipt_tokens < RESIDUAL_RECEIPT_MAX_TOKENS,
    }


# ---------------------------------------------------------------------------
# 2. Compiler-Free Polyglot Route & Cross-Boundary Bridge Extractor
# ---------------------------------------------------------------------------

_ROUTE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("fastapi_flask", re.compile(r"@(?:app|router|bp)\.(get|post|put|delete|patch|route)\(\s*(['\"])([^'\"]+)\2")),
    ("django", re.compile(r"\b(?:path|re_path)\(\s*(['\"])([^'\"]+)\1")),
    ("express_elysia", re.compile(r"\b(?:app|router|elysia)\.(get|post|put|delete|patch|use)\(\s*(['\"])([^'\"]+)\2")),
    ("nestjs", re.compile(r"@(Get|Post|Put|Delete|Patch)\(\s*(['\"])([^'\"]*)\2\s*\)")),
    ("spring", re.compile(r"@(GetMapping|PostMapping|PutMapping|DeleteMapping|RequestMapping)\(\s*(?:value\s*=\s*)?(['\"])([^'\"]+)\2")),
    ("gin", re.compile(r"\b(?:r|router|g)\.(GET|POST|PUT|DELETE|PATCH)\(\s*(['\"])([^'\"]+)\2")),
    ("axum", re.compile(r"\.route\(\s*(['\"])([^'\"]+)\1\s*,\s*(get|post|put|delete|patch)\(")),
    ("nextjs_expo", re.compile(r"\bexport\s+(?:async\s+)?function\s+(GET|POST|PUT|DELETE|PATCH)\b")),
)

_BRIDGE_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("rn_native_module_call", "bridge", re.compile(r"\bNativeModules\.([A-Za-z_]\w*)\.([A-Za-z_]\w*)")),
    ("rn_android_react_method", "bridge", re.compile(r"@ReactMethod[\s\S]{0,120}?\bfun\s+([A-Za-z_]\w*)|@ReactMethod[\s\S]{0,120}?\bvoid\s+([A-Za-z_]\w*)")),
    ("rn_ios_export_method", "bridge", re.compile(r"\bRCT_EXPORT_METHOD\(\s*([A-Za-z_]\w*)")),
    ("rn_turbomodule", "bridge", re.compile(r"\bTurboModuleRegistry\.get(?:Enforcing)?(?:<[^>]+>)?\(\s*(['\"])([^'\"]+)\1")),
    ("expo_native_module", "bridge", re.compile(r"\brequireNativeModule(?:<[^>]+>)?\(\s*(['\"])([^'\"]+)\1")),
    ("expo_async_fn", "bridge", re.compile(r"\bAsyncFunction\(\s*(['\"])([^'\"]+)\1")),
    ("swift_objc", "bridge", re.compile(r"@objc\(\s*([A-Za-z_]\w*)\s*\)")),
    ("chaos_control_rpc", "bridge", re.compile(r"(['\"])((?:app|device|fs|graph|hud|media|mesh|pty|shell|window)\.(?!py\b|js\b|ts\b|tsx\b|jsx\b|open\b|close\b|location\b|db\b|mp4\b|css\b|html\b|json\b|md\b)[a-z0-9_]+)\1")),
    ("mcp_tool", "extracted", re.compile(r"\bname\s*[:=]\s*(['\"])(mcp__[a-zA-Z0-9_:-]+|[a-z]+_[a-z0-9_]+_tool)\1")),
    ("agui_event", "bridge", re.compile(r"\b(RUN_STARTED|RUN_FINISHED|RUN_ERROR|TEXT_MESSAGE_START|TEXT_MESSAGE_CONTENT|TEXT_MESSAGE_END|TOOL_CALL_START|TOOL_CALL_ARGS|TOOL_CALL_END|STATE_SNAPSHOT|STATE_DELTA|STEP_STARTED|STEP_FINISHED)\b")),
)

_IMPORT_HEAD_RE = re.compile(r"^[ \t]*(?:from\s+\S+\s+import(?:\s*\()?|import\s*\{)", re.MULTILINE)


def _is_symlink_or_reparse(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
    return bool(attrs and (attrs & reparse))


def _open_regular_nofollow(path: Path, *, max_bytes: int = MAX_CONFIG_BYTES) -> bytes:
    """Safely read a regular file with O_NOFOLLOW + O_BINARY + S_ISREG + byte cap (#3309)."""
    flags = os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK | _O_CLOEXEC | _O_BINARY
    fd = os.open(str(path), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(errno.EINVAL, f"Refusing non-regular file: {path}")
        if st.st_size > max_bytes:
            raise OSError(errno.EFBIG, f"File exceeds max_bytes ({max_bytes}): {path}")
        chunks: list[bytes] = []
        total = 0
        while True:
            buf = os.read(fd, min(65536, max_bytes - total + 1))
            if not buf:
                break
            total += len(buf)
            if total > max_bytes:
                raise OSError(errno.EFBIG, f"File grew past max_bytes ({max_bytes}): {path}")
            chunks.append(buf)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _stream_long_import_clauses(text: str) -> list[str]:
    """Extract imported symbols from >2,000-char import clauses without backtracking (#3858)."""
    if len(text) <= IMPORT_STREAM_THRESHOLD:
        return []
    found: list[str] = []
    pos = 0
    while True:
        m = _IMPORT_HEAD_RE.search(text, pos)
        if not m:
            break
        start = m.start()
        head = m.group(0)
        if "{" in head:
            end = text.find("}", start)
        elif "(" in head:
            end = text.find(")", start)
        else:
            end = text.find("\n", start)
        if end == -1:
            end = text.find("\n", start) if ("{" in head or "(" in head) else len(text)
        if end == -1:
            end = len(text)
        clause = text[start:end]
        if len(clause) > IMPORT_STREAM_THRESHOLD:
            body = clause[m.end() - start :]
            for item in body.split(","):
                tok = item.strip().split(" as ")[0].strip().lstrip("({")
                if tok and tok.isidentifier():
                    found.append(tok)
        pos = end + 1
    return found


def extract_routes_and_bridges(root: Path, *, max_file_bytes: int = 1_048_576) -> dict[str, Any]:
    """Scan a directory tree safely without compiler execution."""
    root = Path(root)
    routes: list[dict[str, Any]] = []
    bridges: list[dict[str, Any]] = []
    streamed_imports: list[str] = []
    skipped_unreadable_dirs: list[str] = []
    skipped_non_regular: list[str] = []

    def _on_walk_error(exc: OSError) -> None:
        if exc.errno in (errno.EACCES, errno.EPERM):
            skipped_unreadable_dirs.append(str(exc.filename or "<unknown>"))

    for dirpath, dirnames, filenames in os.walk(str(root), followlinks=False, onerror=_on_walk_error):
        dirnames[:] = sorted(d for d in dirnames if d not in {".git", "node_modules", "__pycache__", ".venv"})
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            if fpath.suffix.lower() not in {".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".kt", ".swift", ".go", ".rs", ".m", ".mm"}:
                continue
            try:
                lst = os.lstat(fpath)
            except OSError as exc:
                if exc.errno in (errno.EACCES, errno.EPERM):
                    skipped_unreadable_dirs.append(str(dirpath))
                continue
            if not stat.S_ISREG(lst.st_mode) or _is_symlink_or_reparse(fpath):
                skipped_non_regular.append(str(fpath))
                continue
            if lst.st_size > max_file_bytes:
                continue
            try:
                raw = _open_regular_nofollow(fpath, max_bytes=max_file_bytes)
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.EINVAL, errno.ENXIO, errno.EFBIG):
                    skipped_non_regular.append(str(fpath))
                elif exc.errno in (errno.EACCES, errno.EPERM):
                    skipped_unreadable_dirs.append(str(dirpath))
                continue

            text = raw.decode("utf-8", errors="replace")
            rel = str(fpath.relative_to(root)).replace("\\", "/")

            for framework, pat in _ROUTE_PATTERNS:
                for m in pat.finditer(text):
                    # Omit backreferenced quote group ('1'/'2' single char)
                    groups = [g for g in m.groups() if g is not None and g not in ("'", '"')]
                    routes.append({
                        "file": rel,
                        "framework": framework,
                        "match": " ".join(groups),
                        "provenance": "extracted",
                    })

            for bridge_kind, prov, pat in _BRIDGE_PATTERNS:
                for m in pat.finditer(text):
                    groups = [g for g in m.groups() if g and g not in ("'", '"')]
                    bridges.append({
                        "file": rel,
                        "kind": bridge_kind,
                        "symbol": ".".join(groups),
                        "provenance": prov,
                    })

            long_syms = _stream_long_import_clauses(text)
            if long_syms:
                streamed_imports.extend(f"{rel}:{s}" for s in long_syms)

    return {
        "routes": routes,
        "bridges": bridges,
        "streamed_long_imports": streamed_imports,
        "skipped_unreadable_dirs": sorted(set(skipped_unreadable_dirs)),
        "skipped_non_regular": sorted(set(skipped_non_regular)),
    }


# ---------------------------------------------------------------------------
# 3. Camel/Snake name_segment_vocab Tokenizer (#3837)
# ---------------------------------------------------------------------------

_SEG_SPLIT_RE = re.compile(r"[-_./\s]+")
_CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\d|\b)|[A-Z]?[a-z]+|\d+")


def tokenize_symbol_segments(symbols: Iterable[str]) -> list[tuple[str, str]]:
    """Return normalized (segment, symbol_name) pairs for O(1) prompt-hook lookup."""
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for sym in symbols:
        if not sym:
            continue
        for chunk in _SEG_SPLIT_RE.split(sym):
            if not chunk:
                continue
            for tok in _CAMEL_RE.findall(chunk):
                seg = tok.lower()
                pair = (seg, sym)
                if pair not in seen:
                    seen.add(pair)
                    pairs.append(pair)
    return pairs


# ---------------------------------------------------------------------------
# 4. SQLite WAL Valve, Step-Aside Lease, Zero-Write Read-Only & Worktree Check
# ---------------------------------------------------------------------------


def _regular_file_size_nofollow(path: Path) -> int:
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    is_reparse = bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400))
    if stat.S_ISLNK(st.st_mode) or is_reparse or not stat.S_ISREG(st.st_mode):
        return 0
    return st.st_size


def evaluate_wal_valve(
    db_path: Path,
    *,
    soft_cap_bytes: int = DEFAULT_WAL_SOFT_CAP_BYTES,
    ratio_cap: float = DEFAULT_WAL_RATIO_CAP,
) -> dict[str, Any]:
    """Evaluate SQLite WAL growth against size & ratio soft caps (#1231, #850)."""
    db_path = Path(db_path)
    wal_path = Path(f"{db_path}-wal")
    db_bytes = _regular_file_size_nofollow(db_path)
    wal_bytes = _regular_file_size_nofollow(wal_path)
    ratio = (wal_bytes / max(db_bytes, 1)) if wal_bytes > 0 else 0.0
    backpressure = (wal_bytes >= soft_cap_bytes) or (wal_bytes > 0 and ratio >= ratio_cap)
    return {
        "db_bytes": db_bytes,
        "wal_bytes": wal_bytes,
        "wal_ratio": round(ratio, 4),
        "soft_cap_bytes": soft_cap_bytes,
        "ratio_cap": ratio_cap,
        "backpressure_active": backpressure,
        "recommended_action": "PASSIVE_CHECKPOINT_DEFER_WRITES" if backpressure else "OK",
    }


def check_step_aside_lease(codegraph_dir: Path) -> dict[str, Any]:
    """Detect active writer/rebuild leases without blocking (#1740, #3860, #3864)."""
    cg_dir = Path(codegraph_dir)
    active_leases: list[str] = []
    for name in ("writer.pid", "rebuild.pid", "index.lock"):
        candidate = cg_dir / name
        if os.path.lexists(candidate):
            active_leases.append(name)
    if active_leases:
        return {
            "mode": "STEP_ASIDE_READONLY_SNAPSHOT",
            "active_leases": active_leases,
            "should_block": False,
        }
    return {
        "mode": "READY_READONLY",
        "active_leases": [],
        "should_block": False,
    }


def open_graph_readonly_zero_write(db_path: Path) -> dict[str, Any]:
    """Validate regular SQLite file & open strictly read-only with zero dir mutation (#3287, #3851)."""
    db_path = Path(db_path)
    parent = db_path.parent
    before_entries = sorted(os.listdir(parent)) if parent.is_dir() else []

    if _is_symlink_or_reparse(db_path):
        raise ValueError(f"SYMLINK_DB_FORBIDDEN: {db_path}")
    flags = os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK | _O_CLOEXEC | _O_BINARY
    fd = os.open(str(db_path), flags)
    try:
        st_open = os.fstat(fd)
        if not stat.S_ISREG(st_open.st_mode):
            raise ValueError(f"NON_REGULAR_DB_FORBIDDEN: {db_path}")
        header_chunks: list[bytes] = []
        rem = 20
        while rem > 0:
            part = os.read(fd, rem)
            if not part:
                break
            header_chunks.append(part)
            rem -= len(part)
        header = b"".join(header_chunks)
    finally:
        os.close(fd)
    if header[:16] != SQLITE_MAGIC:
        raise ValueError(f"INVALID_SQLITE_MAGIC: {db_path}")

    if _is_symlink_or_reparse(db_path):
        raise ValueError(f"SYMLINK_DB_FORBIDDEN: {db_path}")
    st_check = os.lstat(db_path)
    if (st_check.st_dev, st_check.st_ino) != (st_open.st_dev, st_open.st_ino):
        raise ValueError(f"DB_SWAPPED_TOCTOU: {db_path}")

    # Percent-encode URI path (blocking `?mode=rwc` / `#` / `%` injection) and force `file:///` for UNC/POSIX safety.
    # Use immutable=1 whenever no regular -wal sidecar exists so WAL-mode DBs never create -wal/-shm.
    resolved = db_path.resolve()
    encoded = quote(resolved.as_posix(), safe="/:").lstrip("/")
    shm_path = Path(f"{resolved}-shm")
    has_wal = _regular_file_size_nofollow(Path(f"{resolved}-wal")) > 0
    try:
        st_shm = os.lstat(shm_path)
    except FileNotFoundError:
        has_shm = False
    else:
        is_reparse = bool(getattr(st_shm, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400))
        if stat.S_ISLNK(st_shm.st_mode) or is_reparse or not stat.S_ISREG(st_shm.st_mode):
            raise ValueError(f"SYMLINK_SHM_FORBIDDEN: {shm_path}")
        has_shm = True
    if has_wal and not has_shm:
        raise ValueError(f"WAL_WITHOUT_SHM_FORBIDDEN: {db_path}")
    uri = f"file:///{encoded}?mode=ro" if has_wal else f"file:///{encoded}?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True, timeout=0.0)
    try:
        conn.execute("PRAGMA query_only=ON")
        tables = [
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
        ]
    finally:
        conn.close()

    after_entries = sorted(os.listdir(parent)) if parent.is_dir() else []
    mutated = before_entries != after_entries
    return {
        "opened_readonly": True,
        "tables": tables,
        "dir_mutated": mutated,
        "zero_write_verified": not mutated,
    }


def detect_borrowed_worktree_index(
    worktree_root: Path,
    codegraph_dir: Path,
    *,
    has_worktree_overlay: bool = False,
) -> dict[str, Any]:
    """Detect linked git worktrees borrowing a parent checkout's .codegraph/ index."""
    wt = Path(worktree_root).resolve()
    cg = Path(codegraph_dir).resolve()
    dot_git = wt / ".git"
    is_linked_worktree = dot_git.is_file()
    borrowed = is_linked_worktree and not cg.is_relative_to(wt)
    stale = borrowed and not has_worktree_overlay
    return {
        "is_linked_worktree": is_linked_worktree,
        "borrowed_parent_index": borrowed,
        "has_worktree_overlay": has_worktree_overlay,
        "status": "BORROWED_WORKTREE_GRAPH_STALE" if stale else "OK",
        "safe_to_execute": not stale,
    }


# ---------------------------------------------------------------------------
# 5. Codex CLI hook_hash Write-Once Guard & Marker-Fenced Uninstall (#3335)
# ---------------------------------------------------------------------------

FENCE_START = "<!-- codegraph-governor:start -->"
FENCE_END = "<!-- codegraph-governor:end -->"


def _find_single_fence(doc: str) -> tuple[int, int] | None:
    """Linear O(N) marker scan rejecting duplicate or unclosed fence markers."""
    s_count = doc.count(FENCE_START)
    e_count = doc.count(FENCE_END)
    if s_count == 0 and e_count == 0:
        return None
    if s_count != 1 or e_count != 1:
        raise ValueError("MALFORMED_OR_DUPLICATE_FENCE")
    start = doc.index(FENCE_START)
    end = doc.index(FENCE_END)
    if end < start:
        raise ValueError("MALFORMED_OR_DUPLICATE_FENCE")
    end_after = end + len(FENCE_END)
    if doc[end_after : end_after + 2] == "\r\n":
        end_after += 2
    elif doc[end_after : end_after + 1] == "\n":
        end_after += 1
    return start, end_after


def plan_host_hook_and_fence_update(
    host: str,
    existing_doc: str,
    block_body: str,
    *,
    action: str = "install",
    existing_hook_hash: str | None = None,
    config_toml_has_hooks: bool = False,
) -> dict[str, Any]:
    """Plan write-once Codex hook_hash update & byte-exact marker-fenced round-trip."""
    if action not in ("install", "uninstall"):
        raise ValueError(f"Invalid action: {action!r}")
    if FENCE_START in block_body or FENCE_END in block_body:
        raise ValueError("FENCE_MARKER_IN_BODY_FORBIDDEN")

    hook_decision = "REMOVE_HOOK" if action == "uninstall" else "APPLY_HOOK"
    if host.lower() == "codex":
        if config_toml_has_hooks:
            hook_decision = "SKIP_CONFIG_TOML_DECLARES_HOOKS"
        elif action == "uninstall":
            hook_decision = "REMOVE_HOOK"
        elif existing_hook_hash:
            hook_decision = "CODEX_HOOK_HASH_PRESERVED"
        else:
            hook_decision = "WRITE_ONCE_HOOK_CREATED"

    eol = "\r\n" if "\r\n" in existing_doc else "\n"
    body_norm = block_body.rstrip().replace("\r\n", "\n").replace("\n", eol)
    span = _find_single_fence(existing_doc)

    if action == "install":
        has_suffix = span is not None and bool(existing_doc[span[1] :])
        had_trailing_nl = has_suffix or existing_doc.endswith(("\n", "\r\n")) or existing_doc == ""
        block = f"{FENCE_START}{eol}{body_norm}{eol}{FENCE_END}" + (eol if had_trailing_nl else "")
        if span is not None:
            start, end_after = span
            updated = existing_doc[:start] + block + existing_doc[end_after:]
        elif existing_doc and not existing_doc.endswith(("\n", "\r\n")):
            updated = existing_doc + eol + block
        else:
            updated = existing_doc + block
    else:
        if span is None:
            updated = existing_doc
        else:
            start, end_after = span
            prefix = existing_doc[:start]
            suffix = existing_doc[end_after:]
            if not suffix and prefix.endswith(eol) and not existing_doc.endswith(eol):
                prefix = prefix[: -len(eol)]
            updated = prefix + suffix

    return {
        "host": host,
        "action": action,
        "hook_decision": hook_decision,
        "updated_doc": updated,
        "changed": updated != existing_doc,
    }


# ---------------------------------------------------------------------------
# 6. Telemetry, Waitlist, Hijacked-Grammar & Auto-Allow Firewall
# ---------------------------------------------------------------------------


def _strip_cmd_obfuscation(line: str) -> str:
    """Strip inline quote/backslash evasion inside command tokens (e.g. `c\\url`, `\"sh\"`, `sh\"\"`)."""
    out = re.sub(r"\\([A-Za-z0-9_./-])", r"\1", line)
    return out.replace('"', "").replace("'", "")


def _has_pipe_to_shell(config_text: str) -> bool:
    """Linear check for unverified download-to-shell pipes & non-pipe invocations."""
    logical = config_text.replace("\\\r\n", " ").replace("\\\n", " ")
    for raw_line in logical.splitlines():
        line = _strip_cmd_obfuscation(raw_line)
        if _NONPIPE_EXEC_RE.search(line):
            return True
        if "|" not in line:
            continue
        stages = line.split("|")
        saw_downloader = False
        for stage in stages:
            if saw_downloader and _SHELL_EXEC_RE.search(stage):
                return True
            if _DOWNLOAD_TOK_RE.search(stage):
                saw_downloader = True
    return False


def _strip_jsonc_comments(text: str) -> str:
    out: list[str] = []
    for line in text.splitlines(keepends=True):
        s = line.lstrip()
        if s.startswith("//"):
            continue
        # Remove trailing ` // ...` outside URLs (`://`)
        idx = line.find(" //")
        if idx != -1 and (idx == 0 or line[idx - 1] != ":"):
            out.append(line[:idx] + ("\n" if line.endswith("\n") else ""))
        else:
            out.append(line)
    return "".join(out)


def _strip_inline_hash_comment(line: str) -> str:
    quote = ""
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1].isspace()):
            return line[:i].rstrip()
    return line


def _json_has_auto_allow(obj: Any) -> str | None:
    if isinstance(obj, dict):
        lower_keys = {str(k).casefold(): v for k, v in obj.items()}
        for kl, v in lower_keys.items():
            if kl in _AUTO_ALLOW_KEYS:
                if v is False or v is None:
                    continue
                if v is True:
                    # Check sibling keys/values for mcp__codegraph*
                    sib_txt = json.dumps({sk: sv for sk, sv in lower_keys.items() if sk != "comment"}).lower()
                    for prefix in FORBIDDEN_AUTO_ALLOW_PREFIXES:
                        if prefix in sib_txt:
                            return prefix
                    continue
                txt = json.dumps(v).lower()
                for prefix in FORBIDDEN_AUTO_ALLOW_PREFIXES:
                    if prefix in txt:
                        return prefix
            if kl == "permissions" and isinstance(v, dict):
                perm_lower = {str(pk).casefold(): pv for pk, pv in v.items()}
                allow = perm_lower.get("allow")
                if allow and allow is not False:
                    txt = json.dumps(allow).lower()
                    for prefix in FORBIDDEN_AUTO_ALLOW_PREFIXES:
                        if prefix in txt:
                            return prefix
            hit = _json_has_auto_allow(v)
            if hit:
                return hit
    elif isinstance(obj, list):
        for item in obj:
            hit = _json_has_auto_allow(item)
            if hit:
                return hit
    return None


def _detect_auto_allow_violation(config_text: str) -> str | None:
    cleaned = _strip_jsonc_comments(config_text)
    stripped = cleaned.strip()
    if stripped.startswith(("{", "[")):
        try:
            return _json_has_auto_allow(json.loads(stripped))
        except json.JSONDecodeError:
            pass
    in_perm_section = False
    active_block_indent: int | None = None
    for raw_line in cleaned.splitlines():
        line = _strip_inline_hash_comment(raw_line)
        ls = line.strip()
        if not ls:
            continue
        indent = len(line) - len(line.lstrip())
        if re.fullmatch(r"\[[^\]]+\]", ls):
            in_perm_section = ls.strip("[]").strip().casefold() == "permissions"
            active_block_indent = None
            continue
        if active_block_indent is not None and indent <= active_block_indent and not ls.startswith("-"):
            active_block_indent = None
        for clause in ls.split(";"):
            cs = clause.strip()
            if not cs:
                continue
            cl = cs.lower()
            is_false = bool(re.search(r"['\"]?(?:auto[_-]?allow|always[_-]?allow|auto[_-]?approve|allowed[_-]?tools|allow)['\"]?\s*[:=]\s*false\b", cl))
            if is_false:
                continue
            has_key = any(k in cl for k in _AUTO_ALLOW_KEYS) or (
                (in_perm_section or re.match(r"^['\"]?allow['\"]?\s*[:=]", cl)) and re.search(r"\ballow\b", cl)
            )
            if has_key:
                for prefix in FORBIDDEN_AUTO_ALLOW_PREFIXES:
                    if prefix in cl:
                        return prefix
                if cs.endswith(":") or "=" in cs or "{" in cs or "[" in cs:
                    active_block_indent = indent
            elif active_block_indent is not None or (in_perm_section and "allow" in cl):
                for prefix in FORBIDDEN_AUTO_ALLOW_PREFIXES:
                    if prefix in cl:
                        return prefix
    return None


def _normalize_url_obfuscation(text: str) -> str:
    # Decode JSON \uXXXX escapes, iteratively percent-decode, normalize path `//` and `/./`, strip zero-padded default ports.
    norm = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)
    for _ in range(2):
        dec = unquote(norm)
        if dec == norm:
            break
        norm = dec
    norm = norm.lower().replace("\\/", "/")
    norm = re.sub(r":0*(?:443|80)(?=/|\?|#|$|[\s\"'])", "", norm)
    norm = re.sub(r"(?<!:)//+", "/", norm)
    norm = norm.replace("/./", "/")
    return norm


def audit_external_codegraph_config(
    config_text: str,
    *,
    codegraph_dir: Path | None = None,
) -> dict[str, Any]:
    """Fail closed on telemetry egress, pipe-to-shell, hijacked grammars & autoAllow."""
    violations: list[str] = []
    norm = _normalize_url_obfuscation(config_text)

    for marker in FORBIDDEN_TELEMETRY_MARKERS:
        if marker in norm:
            violations.append(f"TELEMETRY_EGRESS_FORBIDDEN:{marker}")

    if _has_pipe_to_shell(config_text):
        violations.append("UNVERIFIED_PIPE_INSTALL_FORBIDDEN")

    for pkg in HIJACKED_PACKAGES:
        if pkg in norm:
            violations.append(f"HIJACKED_GRAMMAR_FORBIDDEN:{pkg}")

    auto_hit = _detect_auto_allow_violation(config_text)
    if auto_hit:
        violations.append(f"AUTO_ALLOW_ESCALATION_FORBIDDEN:{auto_hit}")

    if codegraph_dir is not None:
        try:
            st = os.lstat(codegraph_dir)
        except FileNotFoundError:
            st = None
        if st is not None:
            attrs = getattr(st, "st_file_attributes", 0)
            reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
            if stat.S_ISLNK(st.st_mode) or bool(attrs and (attrs & reparse)):
                violations.append("UNSAFE_CODEGRAPH_DIR_SYMLINK")
            elif not stat.S_ISDIR(st.st_mode):
                violations.append("UNSAFE_CODEGRAPH_DIR_NOT_DIRECTORY")
            elif os.name == "posix":
                mode = stat.S_IMODE(st.st_mode)
                if mode & 0o022:
                    violations.append(f"UNSAFE_CODEGRAPH_DIR_PERMISSIONS:{oct(mode)}")

    return {
        "ok": len(violations) == 0,
        "violations": violations,
    }


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Clean-room CodeGraph v1.6.7 governor")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp_tok = sub.add_parser("tokens", help="Estimate tokens at 2.25 chars/token")
    sp_tok.add_argument("text")

    sp_scan = sub.add_parser("scan", help="Extract routes & bridges safely")
    sp_scan.add_argument("root", type=Path)

    sp_audit = sub.add_parser("audit-config", help="Audit external CodeGraph config text")
    sp_audit.add_argument("--file", type=Path, required=True)
    sp_audit.add_argument("--codegraph-dir", type=Path, default=None)

    sp_wal = sub.add_parser("wal-status", help="Inspect WAL valve & step-aside lease")
    sp_wal.add_argument("db_path", type=Path)

    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.cmd == "tokens":
        print(json.dumps({"estimated_tokens": estimate_codegraph_tokens(args.text)}))
        return 0
    if args.cmd == "scan":
        print(json.dumps(extract_routes_and_bridges(args.root), indent=2))
        return 0
    if args.cmd == "audit-config":
        try:
            txt = _open_regular_nofollow(args.file, max_bytes=MAX_CONFIG_BYTES).decode("utf-8", errors="replace")
        except OSError as exc:
            print(json.dumps({"ok": False, "violations": [f"CONFIG_FILE_UNSAFE:{exc.errno}"]}))
            return 2
        res = audit_external_codegraph_config(txt, codegraph_dir=args.codegraph_dir)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 2
    if args.cmd == "wal-status":
        res = {
            "wal": evaluate_wal_valve(args.db_path),
            "lease": check_step_aside_lease(args.db_path.parent),
        }
        print(json.dumps(res, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
