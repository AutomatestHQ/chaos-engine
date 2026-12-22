#!/usr/bin/env python3
"""Cross-OS shell/PowerShell portability lint for ChaosSkills, addons, and references (#879, #893)."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "harness") not in sys.path:
    sys.path.insert(0, str(ROOT / "harness"))
DEFAULT_DIRS = ("harness/skills", "addons", "harness/references")
MAX_PORTABLE_SKILL_FILES = 90
_BUDGET_EXCLUDE_NAMES = frozenset({"INVENTORY.md", "NOTICE.md"})
_EXEMPT_MARKERS = ("external-example", "repo-only", "posix-only", "linux-only", "os-example")
_OS_GUARD_RE = re.compile(r"\b(?:Darwin|uname|os\.name|OSTYPE|msys|cygwin|IS_MACOS|Get-CimInstance|PSVersionTable)\b")
_SHELL_FENCE_LANGS = frozenset({"sh", "bash", "zsh", "shell", "powershell", "pwsh"})
_FENCE_OPEN_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")

_GNU_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("OS-GNU-XARGS", re.compile(r"\bxargs\b[^\n;|&]*(?:\s-[a-zA-Z]*r\b|--no-run-if-empty)"), "xargs -r fails on macOS BSD xargs"),
    ("OS-GNU-SETSID", re.compile(r"\bsetsid\s+-f\b"), "setsid -f is missing on macOS BSD userland"),
    ("OS-GNU-MKTEMP", re.compile(r"\bmktemp\b[^\n;|&]*\s-(?:d\s+-p|p\s+\S+\s+-d|dp|pd)\b"), "mktemp -d -p fails on macOS; use mktemp -d or tempfile"),
    ("OS-GNU-READLINK", re.compile(r"\breadlink\s+-f\b"), "readlink -f fails on older macOS; use Python Path.resolve()"),
    ("OS-GNU-PS", re.compile(r"\bps\b[^\n;|&]*(?:\s--sort(?:=|\s)|\s-C\b)"), "ps --sort / ps -C are GNU procps-only flags"),
    ("OS-GNU-FREE", re.compile(r"\bfree\s+-g\b"), "free -g is Linux-only; use vm_stat / Python psutil/os"),
    ("OS-GNU-IP-ROUTE", re.compile(r"\bip\s+route\b"), "ip route is Linux-only; use route -n get default on macOS"),
    ("OS-GNU-GETENT", re.compile(r"\bgetent\s+hosts\b"), "getent hosts is missing on macOS; use dscacheutil or Python socket"),
    ("OS-GNU-SED-INPLACE", re.compile(r"(?:^|[;&|]\s*|\s)sed\b[^\n;|&]*\s-i(?:\S*)?(?=\s|$)"), "sed -i differs between GNU and BSD; guard or use Python"),
    ("OS-MSYS-GLOBAL-EXCL", re.compile(r"\b(?:export\s+)?MSYS2_ARG_CONV_EXCL=[\"']?\*[\"']?(?:\s*$|\s*[;#])"), 'global MSYS2_ARG_CONV_EXCL="*" breaks mvn; scope MSYS_NO_PATHCONV=1 per command'),
)
_SCAN_SUFFIXES = frozenset({".md", ".sh", ".bash", ".zsh", ".ps1"})
_PS7_RESPONSE_RE = re.compile(r"\bGetResponseStream\s*\(")
_TMP_PATH_RE = re.compile(r"(?:^|[\s\"'=])/tmp/[A-Za-z0-9_.-]+")
_BARE_PYTHON3_RE = re.compile(r"(?<![A-Za-z0-9_./-])python3\s+")

def _has_exempt(line: str, context: list[str]) -> bool:
    blob = "\n".join([*context, line]).casefold()
    return any(marker in blob for marker in _EXEMPT_MARKERS)

def _has_os_guard(lines: list[str], index: int) -> bool:
    lo = max(0, index - 3)
    hi = min(len(lines), index + 4)
    return bool(_OS_GUARD_RE.search("\n".join(lines[lo:hi])))

def scan_text(
    rel_path: str,
    text: str,
    *,
    strict_python3: bool = False,
) -> list[dict[str, object]]:
    """Return portability findings for one markdown or script file."""
    findings: list[dict[str, object]] = []
    lines = text.splitlines()
    norm = rel_path.replace("\\", "/")
    is_script = norm.endswith((".sh", ".bash", ".zsh", ".ps1"))
    fence_char: str | None = None
    fence_len = 0
    fence_lang = ""
    fence_exempt = False

    def emit(code: str, lineno: int, detail: str) -> None:
        findings.append({"code": code, "path": norm, "line": lineno, "detail": detail})

    for idx, line in enumerate(lines):
        lineno = idx + 1
        if not is_script:
            m = _FENCE_OPEN_RE.match(line)
            if m:
                marker, info = m.group(1), m.group(2).strip().casefold()
                if fence_char is None:
                    if marker[0] == "`" and "`" in info:
                        pass
                    else:
                        fence_char = marker[0]
                        fence_len = len(marker)
                        fence_lang = info.split()[0] if info else ""
                        fence_exempt = any(ex in info for ex in _EXEMPT_MARKERS)
                        continue
                elif marker[0] == fence_char and len(marker) >= fence_len and not info:
                    fence_char = None
                    fence_len = 0
                    fence_lang = ""
                    fence_exempt = False
                    continue

        in_shell_context = is_script or (fence_char is not None and fence_lang in _SHELL_FENCE_LANGS)
        ctx = lines[max(0, idx - 1):idx]
        if (fence_char is not None and fence_exempt) or _has_exempt(line, ctx):
            continue

        stripped = line.strip()
        if is_script and stripped.startswith("#!"):
            continue

        if in_shell_context:
            if not _has_os_guard(lines, idx):
                for code, pat, msg in _GNU_RULES:
                    if pat.search(line):
                        emit(code, lineno, msg)
                if _PS7_RESPONSE_RE.search(line):
                    emit(
                        "OS-PS7-WEB-RESPONSE",
                        lineno,
                        "HttpResponseMessage lacks GetResponseStream() in PowerShell 7+; read ErrorDetails.Message or Content.ReadAsStringAsync()",
                    )
            if _TMP_PATH_RE.search(line):
                emit("OS-POSIX-TMP", lineno, "hardcoded /tmp/ path in portable snippet; use <tmp> or tempfile")

        if strict_python3 and norm.startswith("harness/skills/") and (in_shell_context or norm.endswith(".md")):
            if _BARE_PYTHON3_RE.search(line) and not _has_os_guard(lines, idx):
                emit("OS-PYTHON3-CMD", lineno, "hardcoded python3 fails with Windows Store alias; use <python> or py -3 on Windows")

    return findings

def scan_repo(
    root: Path = ROOT,
    *,
    paths: list[str] | None = None,
    strict_python3: bool = False,
) -> list[dict[str, object]]:
    """Scan default skill/addon/reference trees or explicit relative *paths*."""
    root = Path(root).resolve()
    targets: list[Path] = []
    if paths:
        for rel in paths:
            p = (root / rel).resolve()
            if p.is_file():
                targets.append(p)
            elif p.is_dir():
                targets.extend(sorted(f for f in p.rglob("*") if f.is_file() and f.suffix in _SCAN_SUFFIXES))
    else:
        for rel_dir in DEFAULT_DIRS:
            base = root / rel_dir
            if base.is_dir():
                targets.extend(sorted(f for f in base.rglob("*") if f.is_file() and f.suffix in _SCAN_SUFFIXES))
    all_findings: list[dict[str, object]] = []
    for target in sorted(set(targets)):
        try:
            rel = target.relative_to(root).as_posix()
        except ValueError:
            rel = target.as_posix()
        text = target.read_text(encoding="utf-8", errors="replace")
        all_findings.extend(scan_text(rel, text, strict_python3=strict_python3))
    return all_findings

def check_skill_file_budget(
    root: Path = ROOT, *, max_files: int = MAX_PORTABLE_SKILL_FILES
) -> list[dict[str, object]]:
    """Fail when any portable skill or add-on exceeds *max_files* non-script entries (#939)."""
    root = Path(root).resolve()
    findings: list[dict[str, object]] = []
    for base_rel in ("harness/skills", "addons"):
        base = root / base_rel
        if not base.is_dir():
            continue
        for pkg in sorted(p for p in base.iterdir() if p.is_dir() and not p.is_symlink()):
            if not (pkg / "SKILL.md").is_file():
                continue
            count = 0
            for f in pkg.rglob("*"):
                if not f.is_file() or f.is_symlink():
                    continue
                rel = f.relative_to(pkg).as_posix()
                if rel.startswith("scripts/") or rel in _BUDGET_EXCLUDE_NAMES:
                    continue
                count += 1
            if count > max_files:
                findings.append(
                    {
                        "code": "OS-SKILL-FILE-BUDGET",
                        "path": pkg.relative_to(root).as_posix(),
                        "line": 1,
                        "detail": (
                            f"portable skill package has {count} non-script files (> {max_files} ceiling, "
                            "risks Gemini 100-entry ZIP_TOO_MANY_ENTRIES)"
                        ),
                    }
                )
    return findings

def check_skill_zip_entries(root: Path = ROOT, *, max_entries: int = 88) -> list[dict[str, object]]:
    from runtime.skill_federation import zip_entries
    root = Path(root).resolve()
    skills_dir = root / "harness" / "skills"
    findings: list[dict[str, object]] = []
    if not skills_dir.is_dir():
        return findings
    for pkg in sorted(p for p in skills_dir.iterdir() if p.is_dir() and not p.is_symlink() and (p / "SKILL.md").is_file()):
        total = zip_entries(pkg)
        if total > max_entries:
            findings.append({"code": "OS-SKILL-ZIP-ENTRIES", "path": pkg.relative_to(root).as_posix(), "line": 1, "detail": f"{total} total ZIP entries (> {max_entries})"})
    return findings
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Cross-OS portability lint for skills, addons, and references.")
    parser.add_argument("--check", action="store_true", help="Exit non-zero if portability findings exist.")
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root.")
    parser.add_argument("--paths", nargs="*", help="Optional relative file/dir paths to scan.")
    parser.add_argument("--strict-python3", action="store_true", help="Also flag bare python3 in portable skills.")
    args = parser.parse_args(argv)
    if not args.check:
        parser.print_usage(sys.stderr)
        return 2
    findings = scan_repo(args.root, paths=args.paths, strict_python3=args.strict_python3)
    if not args.paths:
        findings.extend(check_skill_file_budget(args.root))
        findings.extend(check_skill_zip_entries(args.root))
        import tempfile
        from runtime.skill_federation import export_gemini_portable, zip_entries
        with tempfile.TemporaryDirectory() as tmp:
            exported = export_gemini_portable(Path(tmp) / "gemini-portable")
            if exported["entries"] >= 88 or zip_entries(Path(tmp) / "gemini-portable") >= 88:
                findings.append({"code": "OS-SKILL-ZIP-ENTRIES", "path": "gemini-portable", "line": 1, "detail": "gemini-portable export exceeds 88 ZIP entries"})
            if not exported.get("quoted") or not exported.get("links_ok"):
                findings.append({"code": "OS-SKILL-PORTABLE-FRONTMATTER", "path": "gemini-portable", "line": 1, "detail": "gemini-portable export needs quoted frontmatter and no ../ links"})
    for item in findings:
        print(f"{item['code']}: {item['path']}:{item['line']}: {item['detail']}", file=sys.stderr)
    return 1 if findings else 0

if __name__ == "__main__":
    raise SystemExit(main())
