#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Clean-room CodeGraph v1.6.7 governor for ChaosEngine (Wave CGR, CGR-CE-E1).

Pure Python stdlib (zero external deps, +0 B L1 always-loaded budget delta).
Clean-room design study of colbymchenry/codegraph (MIT, 0 copied source lines):
  - main @ 7e146f14258673120bc8bbe4c52489c9c3fbb6c3 (2026-12-25, #3868)
  - v1.6.7 @ 1dd70eb2f9987e2110f8962557f467f6107a94ae (2026-11-30)

Subsystems:
  1. 2.25-chars/token progressive graph slicer (L0 / L1 / L2) & residual-context
     eviction compactor (<40 tok receipt eliminating #1500 multi-turn bloat).
  2. Compiler-free polyglot route & cross-boundary bridge extractor with
     O_NOFOLLOW + S_ISREG safety (#3309), EACCES build-dir skipping (#3868),
     and >2,000-char import-clause streaming (#3858).
  3. Camel/snake/kebab/acronym name_segment_vocab tokenizer (#3837).
  4. SQLite WAL valve (#1231/#850), step-aside writer lease (#1740/#3860/#3864),
     zero-write read-only open (#3287/#3851), and borrowed-worktree detector.
  5. Codex CLI hook_hash write-once guard & marker-fenced idempotent install /
     uninstall planner (#3335).
  6. Telemetry, waitlist, unverified curl|sh / irm|iex, hijacked tree-sitter-
     erlang (#1165), world-writable dir (#3417/#3415), and autoAllow firewall.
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
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

CHARS_PER_TOKEN = 2.25
TIER_TOKEN_CAPS: dict[str, int] = {
    "L0": 600,
    "L1": 2200,
    "L2": 5500,
}
RESIDUAL_RECEIPT_MAX_TOKENS = 40
DEFAULT_WAL_SOFT_CAP_BYTES = 67_108_864  # 64 MiB
DEFAULT_WAL_RATIO_CAP = 0.25
SQLITE_MAGIC = b"SQLite format 3\x00"
IMPORT_STREAM_THRESHOLD = 2000

_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_O_CLOEXEC = getattr(os, "O_CLOEXEC", 0)

FORBIDDEN_TELEMETRY_MARKERS = (
    "telemetry.getcodegraph.com",
    "getcodegraph.com/api/waitlist",
)
FORBIDDEN_INSTALL_PIPE_RE = re.compile(
    r"(?:curl|wget)\b[^\n|]*\|\s*(?:sh|bash|zsh)\b|irm\b[^\n|]*\|\s*iex\b",
    re.IGNORECASE,
)
HIJACKED_PACKAGES = frozenset({"tree-sitter-erlang"})
FORBIDDEN_AUTO_ALLOW_PREFIXES = ("mcp__codegraph__", "mcp__codegraph")

# ---------------------------------------------------------------------------
# 1. 2.25-Chars/Token Progressive Graph Slicer & Residual-Context Compactor
# ---------------------------------------------------------------------------


def estimate_codegraph_tokens(text: str) -> int:
    """Conservative code-token estimate using 2.25 chars/token ceiling."""
    if not text:
        return 0
    return math.ceil(len(text) / CHARS_PER_TOKEN)


def _format_node_line(node: Mapping[str, Any], tier: str) -> str:
    sym = str(node.get("qualified_name") or node.get("name") or "<anon>")
    path = str(node.get("file_path") or "")
    line = node.get("start_line", 0)
    sig = str(node.get("signature") or "").strip()
    if tier == "L0":
        # Compact object_members-style signature (#3408)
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
    numbered = "\n".join(
        f"{int(line) + idx}: {ln}" for idx, ln in enumerate(snippet.splitlines())
    )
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
    filtered_nodes = [
        n for n in nodes if float(n.get("relevance", 1.0)) >= min_relevance
    ]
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
        if "id" in node:
            included_ids.add(node["id"])
        elif "name" in node:
            included_ids.add(node["name"])

    if tier in ("L1", "L2") and edges:
        for edge in edges:
            src = edge.get("source")
            tgt = edge.get("target")
            if included_ids and (src not in included_ids and tgt not in included_ids):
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
    receipt = f"{repo_rel_path}::{symbol}@L{int(start_line)}-L{int(end_line)}#sha256:{digest12}"
    receipt_tokens = estimate_codegraph_tokens(receipt)
    if receipt_tokens >= RESIDUAL_RECEIPT_MAX_TOKENS:
        short_path = Path(repo_rel_path).name
        if len(short_path) > 28:
            short_path = short_path[:25] + "..."
        short_sym = symbol[:20]
        receipt = f"{short_path}::{short_sym}@L{int(start_line)}-L{int(end_line)}#sha256:{digest12}"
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
    ("fastapi_flask", re.compile(r"@(?:app|router|bp)\.(get|post|put|delete|patch|route)\(\s*['\"]([^'\"]+)['\"]")),
    ("django", re.compile(r"\b(?:path|re_path)\(\s*['\"]([^'\"]+)['\"]")),
    ("express_elysia", re.compile(r"\b(?:app|router|elysia)\.(get|post|put|delete|patch|use)\(\s*['\"]([^'\"]+)['\"]")),
    ("nestjs", re.compile(r"@(Get|Post|Put|Delete|Patch)\(\s*['\"]([^'\"]*)['\"]\s*\)")),
    ("spring", re.compile(r"@(GetMapping|PostMapping|PutMapping|DeleteMapping|RequestMapping)\(\s*(?:value\s*=\s*)?['\"]([^'\"]+)['\"]")),
    ("gin", re.compile(r"\b(?:r|router|g)\.(GET|POST|PUT|DELETE|PATCH)\(\s*['\"]([^'\"]+)['\"]")),
    ("axum", re.compile(r"\.route\(\s*['\"]([^'\"]+)['\"]\s*,\s*(get|post|put|delete|patch)\(")),
    ("nextjs_expo", re.compile(r"\bexport\s+(?:async\s+)?function\s+(GET|POST|PUT|DELETE|PATCH)\b")),
)

_BRIDGE_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("rn_native_module_call", "bridge", re.compile(r"\bNativeModules\.([A-Za-z_]\w*)\.([A-Za-z_]\w*)")),
    ("rn_android_react_method", "bridge", re.compile(r"@ReactMethod[\s\S]{0,120}?\bfun\s+([A-Za-z_]\w*)|@ReactMethod[\s\S]{0,120}?\bvoid\s+([A-Za-z_]\w*)")),
    ("rn_ios_export_method", "bridge", re.compile(r"\bRCT_EXPORT_METHOD\(\s*([A-Za-z_]\w*)")),
    ("rn_turbomodule", "bridge", re.compile(r"\bTurboModuleRegistry\.get(?:Enforcing)?(?:<[^>]+>)?\(\s*['\"]([^'\"]+)['\"]")),
    ("expo_native_module", "bridge", re.compile(r"\brequireNativeModule(?:<[^>]+>)?\(\s*['\"]([^'\"]+)['\"]")),
    ("expo_async_fn", "bridge", re.compile(r"\bAsyncFunction\(\s*['\"]([^'\"]+)['\"]")),
    ("swift_objc", "bridge", re.compile(r"@objc\(\s*([A-Za-z_]\w*)\s*\)")),
    ("chaos_control_rpc", "bridge", re.compile(r"['\"]((?:app|device|fs|graph|hud|media|mesh|pty|shell|window)\.[a-z0-9_]+)['\"]")),
    ("mcp_tool", "extracted", re.compile(r"\bname\s*[:=]\s*['\"](mcp__[a-zA-Z0-9_:-]+|[a-z]+_[a-z0-9_]+_tool)['\"]")),
    ("agui_event", "bridge", re.compile(r"\b(RUN_STARTED|RUN_FINISHED|RUN_ERROR|TEXT_MESSAGE_START|TEXT_MESSAGE_CONTENT|TEXT_MESSAGE_END|TOOL_CALL_START|TOOL_CALL_ARGS|TOOL_CALL_END|STATE_SNAPSHOT|STATE_DELTA|STEP_STARTED|STEP_FINISHED)\b")),
)

_IMPORT_HEAD_RE = re.compile(r"^\s*(?:from\s+\S+\s+import|import\s*\{)", re.MULTILINE)


def _open_regular_nofollow(path: Path) -> bytes:
    """Safely read a regular file with O_NOFOLLOW + S_ISREG (blocks #3309 FIFO hangs)."""
    flags = os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK | _O_CLOEXEC
    fd = os.open(str(path), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(errno.EINVAL, f"Refusing non-regular file: {path}")
        chunks: list[bytes] = []
        while True:
            buf = os.read(fd, 65536)
            if not buf:
                break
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
        end = text.find("}", start) if "{" in m.group(0) else text.find(")", start)
        if end == -1:
            end = text.find("\n", start)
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
            if not stat.S_ISREG(lst.st_mode) or stat.S_ISLNK(lst.st_mode):
                skipped_non_regular.append(str(fpath))
                continue
            if lst.st_size > max_file_bytes:
                continue
            try:
                raw = _open_regular_nofollow(fpath)
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.EINVAL, errno.ENXIO):
                    skipped_non_regular.append(str(fpath))
                elif exc.errno in (errno.EACCES, errno.EPERM):
                    skipped_unreadable_dirs.append(str(dirpath))
                continue

            text = raw.decode("utf-8", errors="replace")
            rel = str(fpath.relative_to(root)).replace("\\", "/")

            for framework, pat in _ROUTE_PATTERNS:
                for m in pat.finditer(text):
                    groups = [g for g in m.groups() if g is not None]
                    routes.append({
                        "file": rel,
                        "framework": framework,
                        "match": " ".join(groups),
                        "provenance": "extracted",
                    })

            for bridge_kind, prov, pat in _BRIDGE_PATTERNS:
                for m in pat.finditer(text):
                    groups = [g for g in m.groups() if g]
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
_CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\b)|[A-Z]?[a-z]+|\d+")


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


def evaluate_wal_valve(
    db_path: Path,
    *,
    soft_cap_bytes: int = DEFAULT_WAL_SOFT_CAP_BYTES,
    ratio_cap: float = DEFAULT_WAL_RATIO_CAP,
) -> dict[str, Any]:
    """Evaluate SQLite WAL growth against size & ratio soft caps (#1231, #850)."""
    db_path = Path(db_path)
    wal_path = Path(f"{db_path}-wal")
    db_bytes = db_path.stat().st_size if db_path.is_file() else 0
    wal_bytes = wal_path.stat().st_size if wal_path.is_file() else 0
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

    if os.path.islink(db_path):
        raise ValueError(f"SYMLINK_DB_FORBIDDEN: {db_path}")
    flags = os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK | _O_CLOEXEC
    fd = os.open(str(db_path), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"NON_REGULAR_DB_FORBIDDEN: {db_path}")
        magic = os.read(fd, 16)
    finally:
        os.close(fd)
    if magic != SQLITE_MAGIC:
        raise ValueError(f"INVALID_SQLITE_MAGIC: {db_path}")

    uri = f"file:{db_path.resolve()}?mode=ro"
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
    borrowed = is_linked_worktree and not str(cg).startswith(str(wt))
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

    hook_decision = "APPLY_HOOK"
    if host.lower() == "codex":
        if config_toml_has_hooks:
            hook_decision = "SKIP_CONFIG_TOML_DECLARES_HOOKS"
        elif existing_hook_hash:
            hook_decision = "CODEX_HOOK_HASH_PRESERVED"
        else:
            hook_decision = "WRITE_ONCE_HOOK_CREATED"

    block = f"{FENCE_START}\n{block_body.rstrip()}\n{FENCE_END}\n"
    fence_re = re.compile(
        re.escape(FENCE_START) + r".*?" + re.escape(FENCE_END) + r"\n?",
        re.DOTALL,
    )

    if action == "install":
        if fence_re.search(existing_doc):
            updated = fence_re.sub(lambda _: block, existing_doc, count=1)
        elif existing_doc and not existing_doc.endswith("\n"):
            updated = existing_doc + "\n" + block
        else:
            updated = existing_doc + block
    else:
        updated = fence_re.sub("", existing_doc, count=1)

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


def audit_external_codegraph_config(
    config_text: str,
    *,
    codegraph_dir: Path | None = None,
) -> dict[str, Any]:
    """Fail closed on telemetry egress, pipe-to-shell, hijacked grammars & autoAllow."""
    violations: list[str] = []
    lower = config_text.lower()

    for marker in FORBIDDEN_TELEMETRY_MARKERS:
        if marker in lower:
            violations.append(f"TELEMETRY_EGRESS_FORBIDDEN:{marker}")

    if FORBIDDEN_INSTALL_PIPE_RE.search(config_text):
        violations.append("UNVERIFIED_PIPE_INSTALL_FORBIDDEN")

    for pkg in HIJACKED_PACKAGES:
        if pkg in lower:
            violations.append(f"HIJACKED_GRAMMAR_FORBIDDEN:{pkg}")

    # Detect autoAllow referencing mcp__codegraph*
    if "autoallow" in lower or "auto_allow" in lower:
        for prefix in FORBIDDEN_AUTO_ALLOW_PREFIXES:
            if prefix in lower:
                violations.append(f"AUTO_ALLOW_ESCALATION_FORBIDDEN:{prefix}")
                break

    if codegraph_dir is not None and os.path.lexists(codegraph_dir):
        st = os.lstat(codegraph_dir)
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
        txt = args.file.read_text(encoding="utf-8")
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
