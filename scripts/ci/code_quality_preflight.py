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
    r"(?:\b(?:final\s+)?(?:Path|var)\s+|(?<![.\w]))(?:this\s*\.\s*)?([A-Za-z_]\w*)\s*=\s*([^;]+);"
)
_RELATIVIZE_HEAD_RE = re.compile(
    r"(?P<recv>(?:this\s*\.\s*)?[A-Za-z_]\w*(?:\s*\.\s*[A-Za-z_]\w*\s*\([^;()]*\))*)\s*\.\s*relativize\s*\("
)
_HOST_TOOLCHAIN_RE = re.compile(
    r"""(?:"xcrun"\s*,\s*"simctl"|\bxcrun\s+simctl\b|"simctl"\s*,\s*"(?:boot|shutdown|list|erase|create|delete)"|\bsimctl\s+(?:boot|shutdown)\b|"lsof"(?:\s*[,)\]]|\s*\+)|\blsof\s+-)"""
)
_TEST_SEAM_OR_GUARD_RE = re.compile(
    r"""(?:@EnabledOnOs|@DisabledOnOs|@Mock\b|@ExtendWith\s*\(\s*MockitoExtension|\b(?:Assumptions\.|Assume\.|Mockito\.|mock\s*\(|when\s*\(|"""
    r"""CommandRunner|CommandExecutor|ProcessExecutor|HostExecutor|ShellExecutor|OsFamily|osFamily|"""
    r"""isMac|isMacOs|os\.name|fakeExecutor|stubExecutor|mockExecutor)\b)"""
)
_ASSERT_JUSTIFIED_RE = re.compile(r"assert-justified\s*:", re.IGNORECASE)


def _strip_java_comments(source: str) -> str:
    """Strip ``//`` and ``/* ... */`` comments while respecting strings, char literals, and text blocks."""
    out: list[str] = []
    i, n = 0, len(source)
    state = "code"
    esc = False
    while i < n:
        ch = source[i]
        if state == "textblock":
            if source.startswith('"""', i) and not esc:
                out.append('"""')
                i += 3
                state = "code"
                continue
            out.append(ch)
            esc = (ch == "\\") if not esc else False
            i += 1
            continue
        if state in ("str", "char"):
            quote = '"' if state == "str" else "'"
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                state = "code"
            i += 1
            continue
        if source.startswith('"""', i):
            out.append('"""')
            i += 3
            state = "textblock"
            esc = False
            continue
        if ch == '"':
            out.append(ch)
            state = "str"
            esc = False
            i += 1
            continue
        if ch == "'":
            out.append(ch)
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


def _extract_paren_arg(text: str, open_paren_end: int) -> str | None:
    """Extract balanced-parenthesis argument starting immediately after ``(``."""
    depth = 1
    i, n = open_paren_end, len(text)
    in_q: str | None = None
    esc = False
    while i < n:
        ch = text[i]
        if in_q:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == in_q:
                in_q = None
        elif ch in ('"', "'"):
            in_q = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return text[open_paren_end:i].strip()
        elif ch == ";" and depth == 1:
            return None
        i += 1
    return None


def _is_canonical_expr(expr: str, real_vars: set[str]) -> bool:
    s = expr.strip()
    if ".toRealPath(" in s:
        return True
    s_no_this = re.sub(r"^this\s*\.\s*", "", s)
    root_ident = re.match(r"^([A-Za-z_]\w*)\b", s_no_this)
    return bool(root_ident and root_ident.group(1) in real_vars)


def _iter_java_scopes(cleaned: str) -> list[tuple[int, str]]:
    """Split Java source into brace-delimited method/block chunks at depth >= 2 (fallback whole file)."""
    scopes: list[tuple[int, str]] = []
    depth = 0
    scope_start: int | None = None
    i, n = 0, len(cleaned)
    in_q: str | None = None
    esc = False
    while i < n:
        ch = cleaned[i]
        if in_q:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == in_q:
                in_q = None
        elif ch in ('"', "'"):
            in_q = ch
        elif ch == "{":
            depth += 1
            if depth == 2:
                scope_start = i
        elif ch == "}":
            if depth == 2 and scope_start is not None:
                scopes.append((scope_start, cleaned[scope_start : i + 1]))
                scope_start = None
            depth = max(0, depth - 1)
        i += 1
    return scopes or [(0, cleaned)]


def check_java_mixed_relativize(path: str, text: str) -> list[dict[str, Any]]:
    """Flag Java ``.relativize()`` mixing canonical ``toRealPath()`` and non-canonical ``Path`` (#1517)."""
    if not path.casefold().endswith(".java"):
        return []
    cleaned = _strip_java_comments(text)
    findings: list[dict[str, Any]] = []
    for base_off, scope in _iter_java_scopes(cleaned):
        events: list[tuple[int, str, Any]] = []
        for m in _REAL_PATH_ASSIGN_RE.finditer(scope):
            events.append((m.start(), "assign", (m.group(1), m.group(2))))
        for m in _RELATIVIZE_HEAD_RE.finditer(scope):
            arg = _extract_paren_arg(scope, m.end())
            if arg is not None:
                events.append((m.start(), "relativize", (m.group("recv").strip(), arg)))
        events.sort(key=lambda item: item[0])
        real_vars: set[str] = set()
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
                lineno = cleaned.count("\n", 0, base_off + pos) + 1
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
        rel = raw.replace("\\", "/").lstrip("./")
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
