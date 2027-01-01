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
    r"\b(?:final\s+)?(?:Path|var)\s+([A-Za-z_]\w*)\s*=\s*[^;]*\.toRealPath\s*\("
)
_RELATIVIZE_CALL_RE = re.compile(
    r"(?P<recv>[A-Za-z_]\w*(?:\s*\.\s*[A-Za-z_]\w*\s*\([^;()]*\))*)\s*\.\s*relativize\s*\(\s*(?P<arg>[^);]+)\)"
)
_HOST_TOOLCHAIN_RE = re.compile(
    r"""(?:"xcrun"\s*,\s*"simctl"|\bxcrun\s+simctl\b|"simctl"\s*,\s*"(?:boot|shutdown|list|erase|create|delete)"|"lsof"\s*,|\blsof\s+-|\bsimctl\s+(?:boot|shutdown)\b)"""
)
_TEST_SEAM_OR_GUARD_RE = re.compile(
    r"""(?:@EnabledOnOs|@DisabledOnOs|\b(?:Assumptions\.|Assume\.|Mockito|mock\s*\(|when\s*\(|verify\s*\(|"""
    r"""CommandRunner|CommandExecutor|ProcessExecutor|HostExecutor|ShellExecutor|OsFamily|osFamily|"""
    r"""isMac|isMacOs|os\.name|fakeExecutor|stubExecutor|mockExecutor)\b|assert-justified\s*:)""",
    re.IGNORECASE,
)


def _strip_java_comments(source: str) -> str:
    """Strip ``//`` and ``/* ... */`` comments while preserving line count."""
    out: list[str] = []
    i, n = 0, len(source)
    in_str = False
    esc = False
    while i < n:
        ch = source[i]
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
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


def _is_canonical_expr(expr: str, real_vars: set[str]) -> bool:
    s = expr.strip()
    if ".toRealPath(" in s:
        return True
    root_ident = re.match(r"^([A-Za-z_]\w*)\b", s)
    return bool(root_ident and root_ident.group(1) in real_vars)


def check_java_mixed_relativize(path: str, text: str) -> list[dict[str, Any]]:
    """Flag Java ``.relativize()`` mixing canonical ``toRealPath()`` and non-canonical ``Path`` (#1517)."""
    if not path.casefold().endswith(".java"):
        return []
    cleaned = _strip_java_comments(text)
    real_vars = {m.group(1) for m in _REAL_PATH_ASSIGN_RE.finditer(cleaned)}
    findings: list[dict[str, Any]] = []
    for match in _RELATIVIZE_CALL_RE.finditer(cleaned):
        recv = match.group("recv").strip()
        arg = match.group("arg").strip()
        recv_real = _is_canonical_expr(recv, real_vars)
        arg_real = _is_canonical_expr(arg, real_vars)
        if recv_real != arg_real:
            lineno = cleaned.count("\n", 0, match.start()) + 1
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
    if _TEST_SEAM_OR_GUARD_RE.search(text):
        return []
    cleaned = _strip_java_comments(text)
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
        return []
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path.cwd())
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("paths", nargs="*")
    args = ap.parse_args(argv)
    root = args.root.resolve()
    targets = list(args.paths) if args.paths else _changed_files(root, args.base)
    findings = scan_paths(root, targets)
    if args.json:
        print(json.dumps({"ok": not findings, "findings": findings}, indent=2, sort_keys=True))
    else:
        for item in findings:
            print(f"{item['path']}:{item['line']}: [{item['code']}] {item['detail']}", file=sys.stderr)
    return 0 if not findings else 1


if __name__ == "__main__":
    raise SystemExit(main())
