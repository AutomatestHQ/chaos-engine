#!/usr/bin/env python3
"""Diff-scoped code quality preflight (stdlib only, #1517).

Catches cross-OS Java/macOS hazards before push:
1. Mixed canonical/non-canonical ``Path.relativize()`` where one side derives
   from ``.toRealPath()`` without canonicalizing both sides (breaks on macOS
   ``/var`` -> ``/private/var`` symlinks while passing silently on Linux).
2. Un-isolated macOS host-toolchain calls (``xcrun simctl``, ``simctl``,
   ``lsof``) inside Java unit tests without an injectable OS/executor seam or
   mock/platform guard.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404 - fixed git diff argv only
import sys
from pathlib import Path
from typing import Any

_JAVA_TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:src/test|tests?)/.*\.java$|(?:Test|Tests|IT)\.java$",
    re.IGNORECASE,
)
_REAL_PATH_ASSIGN_RE = re.compile(
    r"(?:\b(?:final\s+)?(?:Path|var)\s+|(?<![.\w]))(?:this\s*\.\s*)?([A-Za-z_]\w*)\s*(?<![=!<>])=(?!=)\s*([^;]+);"
)
_RELATIVIZE_DOT_RE = re.compile(r"\.\s*relativize\s*\(")
_TYPE_DECL_RE = re.compile(r"\b(?:class|interface|enum|record)\b")
_STOP_KEYWORDS = frozenset({"return", "throw", "new", "case", "yield", "else", "do"})
_HOST_TOOLCHAIN_RE = re.compile(
    r"""(?:"xcrun"\s*,\s*"simctl"|\bxcrun\s+simctl\b|"simctl"\s*,\s*"(?:boot|shutdown|list|erase|create|delete)"|\bsimctl\s+(?:boot|shutdown)\b|"lsof"(?:\s*[,)\]]|\s*\+)|\blsof\s+-)"""
)
_TEST_SEAM_OR_GUARD_RE = re.compile(
    r"""(?:@EnabledOnOs|@DisabledOnOs|@Mock\b|@ExtendWith\s*\(\s*MockitoExtension|\b(?:Assumptions\.|Assume\.|Mockito\.|mock\s*\(|when\s*\(|"""
    r"""CommandRunner|CommandExecutor|ProcessExecutor|HostExecutor|ShellExecutor|OsFamily|osFamily|"""
    r"""isMac|isMacOs|os\.name|fakeExecutor|stubExecutor|mockExecutor)\b)"""
)
_ASSERT_JUSTIFIED_RE = re.compile(r"assert-justified\s*:", re.IGNORECASE)


def _scan_java(source: str, *, blank_literals: bool = False) -> str:
    """Strip Java comments (and optionally blank string/char/textblock interiors), preserving line numbers."""
    out: list[str] = []
    i, n = 0, len(source)
    state = "code"
    esc = False
    while i < n:
        ch = source[i]
        if state == "textblock":
            if source.startswith('"""', i) and not esc:
                out.append('"""' if not blank_literals else "   ")
                i += 3
                state = "code"
                continue
            out.append("\n" if ch == "\n" else (" " if blank_literals else ch))
            esc = (ch == "\\") if not esc else False
            i += 1
            continue
        if state in ("str", "char"):
            quote = '"' if state == "str" else "'"
            if esc:
                out.append("\n" if ch == "\n" else (" " if blank_literals else ch))
                esc = False
            elif ch == "\\":
                out.append(" " if blank_literals else ch)
                esc = True
            elif ch == quote:
                out.append(" " if blank_literals else ch)
                state = "code"
            else:
                out.append("\n" if ch == "\n" else (" " if blank_literals else ch))
            i += 1
            continue
        if source.startswith('"""', i):
            out.append('"""' if not blank_literals else "   ")
            i += 3
            state = "textblock"
            esc = False
            continue
        if ch == '"':
            out.append(" " if blank_literals else ch)
            state = "str"
            esc = False
            i += 1
            continue
        if ch == "'":
            out.append(" " if blank_literals else ch)
            state = "char"
            esc = False
            i += 1
            continue
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            nl = source.find("\n", i)
            if nl == -1:
                break
            out.append("\n")
            i = nl + 1
            continue
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            end = source.find("*/", i + 2)
            chunk = source[i:] if end == -1 else source[i : end + 2]
            out.append("\n" * chunk.count("\n"))
            i = n if end == -1 else end + 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _strip_java_comments(source: str) -> str:
    """Strip ``//`` and ``/* ... */`` comments while respecting strings, char literals, and text blocks."""
    return _scan_java(source, blank_literals=False)


def _extract_paren_arg(masked: str, open_paren_end: int) -> str | None:
    """Extract balanced-parenthesis argument starting immediately after ``(`` on comment/literal-masked Java."""
    depth = 1
    i, n = open_paren_end, len(masked)
    while i < n:
        ch = masked[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return masked[open_paren_end:i].strip()
        elif ch == ";" and depth == 1:
            return None
        i += 1
    return None


def _extract_receiver(masked: str, dot_pos: int) -> str:
    """Extract chained receiver expression immediately before ``.relativize(`` with balanced parens."""
    i = dot_pos - 1
    while i >= 0 and masked[i].isspace():
        i -= 1
    end = i + 1
    while i >= 0:
        ch = masked[i]
        if ch == ")":
            depth = 1
            i -= 1
            while i >= 0 and depth > 0:
                if masked[i] == ")":
                    depth += 1
                elif masked[i] == "(":
                    depth -= 1
                i -= 1
            continue
        if ch.isalnum() or ch in ("_", "."):
            i -= 1
            continue
        if ch.isspace():
            j = i
            while j >= 0 and masked[j].isspace():
                j -= 1
            if j >= 0 and masked[j] == ".":
                i = j - 1
                continue
            if i + 1 < end and masked[i + 1] == ".":
                i = j
                continue
            break
        break
    expr = masked[i + 1 : end].strip()
    parts = expr.split(None, 1)
    if len(parts) == 2 and parts[0] in _STOP_KEYWORDS:
        expr = parts[1].strip()
    return expr


def _is_canonical_expr(expr: str, real_vars: set[str]) -> bool:
    s = expr.strip()
    if ".toRealPath(" in s:
        return True
    s_no_this = re.sub(r"^this\s*\.\s*", "", s)
    root_ident = re.match(r"^([A-Za-z_]\w*)\b", s_no_this)
    return bool(root_ident and root_ident.group(1) in real_vars)


def _iter_java_method_scopes(masked: str) -> list[tuple[int, str, set[str]]]:
    """Yield ``(offset, body, inherited_real_fields)`` for every method/initializer block in outer or inner classes."""
    stack: list[dict[str, Any]] = []
    types: list[dict[str, Any]] = []
    methods: list[dict[str, Any]] = []
    last_delim = 0
    for i, ch in enumerate(masked):
        if ch == "{":
            header = masked[last_delim:i]
            parent = stack[-1] if stack else None
            if _TYPE_DECL_RE.search(header):
                node: dict[str, Any] = {"kind": "type", "start": i, "end": len(masked), "children": [], "fields": set()}
                if parent and parent["kind"] == "type":
                    parent["children"].append(node)
                stack.append(node)
                types.append(node)
            elif parent and parent["kind"] == "type":
                node = {"kind": "method", "start": i, "end": len(masked), "owner": parent}
                parent["children"].append(node)
                stack.append(node)
                methods.append(node)
            else:
                stack.append({"kind": "block", "start": i, "end": len(masked)})
            last_delim = i + 1
        elif ch == "}":
            if stack:
                node = stack.pop()
                node["end"] = i + 1
            last_delim = i + 1
        elif ch == ";":
            last_delim = i + 1
    for tnode in types:
        chunks: list[str] = []
        cursor = tnode["start"] + 1
        for child in sorted(tnode["children"], key=lambda c: c["start"]):
            chunks.append(masked[cursor : child["start"]])
            cursor = max(cursor, child["end"])
        chunks.append(masked[cursor : tnode["end"] - 1])
        field_text = "\n".join(chunks)
        fields: set[str] = set()
        for m in _REAL_PATH_ASSIGN_RE.finditer(field_text):
            if _is_canonical_expr(m.group(2), fields):
                fields.add(m.group(1))
        tnode["fields"] = fields
    if not methods:
        return [(0, masked, set())]
    return [(m["start"], masked[m["start"] : m["end"]], set(m["owner"]["fields"])) for m in methods]


def check_java_mixed_relativize(path: str, text: str) -> list[dict[str, Any]]:
    """Flag Java ``.relativize()`` mixing canonical ``toRealPath()`` and non-canonical ``Path`` (#1517)."""
    if not path.casefold().endswith(".java"):
        return []
    masked = _scan_java(text, blank_literals=True)
    findings: list[dict[str, Any]] = []
    for base_off, scope, init_real_vars in _iter_java_method_scopes(masked):
        events: list[tuple[int, str, Any]] = []
        for m in _REAL_PATH_ASSIGN_RE.finditer(scope):
            events.append((m.start(), "assign", (m.group(1), m.group(2))))
        for m in _RELATIVIZE_DOT_RE.finditer(scope):
            recv = _extract_receiver(scope, m.start())
            arg = _extract_paren_arg(scope, m.end())
            if recv and arg is not None:
                events.append((m.start(), "relativize", (recv, arg)))
        events.sort(key=lambda item: item[0])
        real_vars = set(init_real_vars)
        for pos, kind, payload in events:
            if kind == "assign":
                var, rhs = payload
                if _is_canonical_expr(rhs, real_vars):
                    real_vars.add(var)
                else:
                    real_vars.discard(var)
                continue
            recv, arg = payload
            if _is_canonical_expr(recv, real_vars) != _is_canonical_expr(arg, real_vars):
                lineno = masked.count("\n", 0, base_off + pos) + 1
                findings.append(
                    {
                        "code": "java-mixed-canonical-relativize",
                        "severity": "warning",
                        "path": path,
                        "line": lineno,
                        "detail": (
                            f"Mixed canonical/non-canonical Path.relativize() (`{recv}.relativize({arg})`): "
                            "call `.toRealPath()` on both sides (or test with `Files.createSymbolicLink` temp root "
                            "to catch macOS `/var` -> `/private/var` mismatches on Linux)."
                        ),
                    }
                )
    return findings


def check_java_unisolated_host_toolchain(path: str, text: str) -> list[dict[str, Any]]:
    """Flag Java unit tests invoking host-toolchain commands without an injectable OS/executor seam (#1517)."""
    norm = path.replace("\\", "/")
    if not _JAVA_TEST_PATH_RE.search(norm):
        return []
    cleaned = _strip_java_comments(text)
    if _TEST_SEAM_OR_GUARD_RE.search(cleaned) or _ASSERT_JUSTIFIED_RE.search(text):
        return []
    findings: list[dict[str, Any]] = []
    for match in _HOST_TOOLCHAIN_RE.finditer(cleaned):
        lineno = cleaned.count("\n", 0, match.start()) + 1
        findings.append(
            {
                "code": "java-unisolated-host-toolchain",
                "severity": "warning",
                "path": path,
                "line": lineno,
                "detail": (
                    f"Java unit test touches host-toolchain command (`{match.group(0).strip()}`) without an "
                    "injectable OS/executor seam, mock, or `@EnabledOnOs`/`Assumptions` guard."
                ),
            }
        )
    return findings


def scan_text(path: str, text: str) -> list[dict[str, Any]]:
    """Run all preflight quality checks against a single file's text."""
    return [
        *check_java_mixed_relativize(path, text),
        *check_java_unisolated_host_toolchain(path, text),
    ]


def scan_paths(root: Path, paths: list[str]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for raw in paths:
        rel = re.sub(r"^(?:\./)+", "", raw.replace("\\", "/"))
        fp = (root / rel) if not Path(raw).is_absolute() else Path(raw)
        if not fp.is_file():
            continue
        try:
            text = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        findings.extend(scan_text(rel, text))
    return findings


def _changed_files(root: Path, base: str) -> list[str]:
    proc = subprocess.run(  # nosec B603 B607 - fixed git diff argv
        ["git", "-C", str(root), "diff", "--name-only", "--diff-filter=ACMR", f"{base}...HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        raise RuntimeError(f"git diff failed for base {base!r}: {msg}")
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path.cwd())
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("paths", nargs="*")
    args = ap.parse_args(argv)
    root = args.root.resolve()
    try:
        targets = list(args.paths) if args.paths else _changed_files(root, args.base)
    except RuntimeError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc), "findings": []}, indent=2, sort_keys=True))
        else:
            print(f"code_quality_preflight: {exc}", file=sys.stderr)
        return 2
    findings = scan_paths(root, targets)
    if args.json:
        print(json.dumps({"ok": not findings, "findings": findings}, indent=2, sort_keys=True))
    else:
        for item in findings:
            print(f"{item['path']}:{item['line']}: [{item['code']}] {item['detail']}", file=sys.stderr)
    return 0 if not findings else 1


if __name__ == "__main__":
    raise SystemExit(main())
