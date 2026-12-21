#!/usr/bin/env python3
"""Parse, order and validate ChaosEngine version strings.

VERSION lives at the harness repository root. ``read``, ``broadcast`` and
``check`` use that file unless ``--path`` is passed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import ensure_import_path, installer_entry, installer_root  # noqa: E402
ensure_import_path(ROOT)
VERSION_PATH = ROOT / "VERSION"
# Commit-date scheme <major>.<YYYYMMDD>.<index> (index is 0-based on that UTC day).
# 0.<quarter>.<YYYYMMDD>.<n> and legacy YYYY.MM.DD[.N] still parse.
COMMIT_VERSION_RE = re.compile(r"^(?P<major>[1-9]\d*)\.(?P<date>\d{8})\.(?P<index>\d+)$")
NEW_VERSION_RE = re.compile(r"^(?P<major>\d+)\.(?P<quarter>[1-4])\.(?P<date>\d{8})\.(?P<n>[1-9]\d*)$")
LEGACY_VERSION_RE = re.compile(r"^(?P<y>\d{4})\.(?P<m>\d{2})\.(?P<d>\d{2})(?:\.(?P<ln>\d+))?$")
LAUNCH_VERSION = "2.0.0"
VERSION_RE = re.compile(
    r"^(?:2\.0\.0|[1-9]\d*\.\d{8}\.\d+|\d+\.[1-4]\.\d{8}\.[1-9]\d*|\d{4}\.\d{2}\.\d{2}(?:\.\d+)?)$"
)
_EMBEDDED_RE = re.compile(r'^_EMBEDDED_VERSION = "([^"]*)"', re.MULTILINE)
_VER_LINE = re.compile(r"\bVersion ([^\s]+)\.$", re.MULTILINE)
_PLUGIN_JSONS = (".claude-plugin/plugin.json", ".codex-plugin/plugin.json")
_PLUGIN_GLOBS = (".agents/plugins/*/plugin.json", "harness/agent-plugins/*/plugin.json", "agent-plugins/*/plugin.json")
_DOC_MIRRORS = (
    ("docs/agents/reference.md", _VER_LINE),
    ("docs/reference/settings.md", _VER_LINE),
    ("llms.txt", _VER_LINE),
    ("docs/guides/overview.md", re.compile(r"^Tree version: `([^`]+)`", re.MULTILINE)),
)

def _quarter_from_yyyymmdd(date_int: int) -> int:
    """Calendar quarter 1-4 derived from a YYYYMMDD stamp (Cairo calendar day)."""
    month = (date_int // 100) % 100
    if not 1 <= month <= 12:
        raise ValueError(f"invalid month in date stamp {date_int}")
    return (month - 1) // 3 + 1

def _validated_yyyymmdd(date_int: int) -> int:
    text = f"{date_int:08d}"
    year, month, day = int(text[:4]), int(text[4:6]), int(text[6:8])
    dt.date(year, month, day)
    return date_int

def version_key(value: str) -> tuple[int, int, int]:
    """Comparable key (major, date, n); quarter is derived from the date.

    Ordering by date (not the quarter field) keeps Q4 to Q1 year rollover correct:
    ``0.4.20261231.1`` < ``0.1.20270101.1``. A commit-date version such as
    ``1.20261126.0`` sorts by major, then the validated UTC day, then the index.
    """
    text = str(value).strip()
    if text == LAUNCH_VERSION:
        return 2, 0, 0
    commit = COMMIT_VERSION_RE.fullmatch(text)
    if commit:
        date_int = _validated_yyyymmdd(int(commit["date"]))
        return int(commit["major"]), date_int, int(commit["index"])
    new = NEW_VERSION_RE.fullmatch(text)
    if new:
        date_int = int(new["date"])
        declared = int(new["quarter"])
        derived = _quarter_from_yyyymmdd(date_int)
        if declared != derived:
            raise ValueError(
                f"CE version {text!r} quarter {declared} does not match date "
                f"(expected {derived})"
            )
        return int(new["major"]), date_int, int(new["n"])
    old = LEGACY_VERSION_RE.fullmatch(text)
    if old:
        date_int = int(old["y"] + old["m"] + old["d"])
        return 0, date_int, int(old["ln"] or 0)
    raise ValueError(f"invalid CE version {text!r}")

def next_version(current: str, merge_day: str) -> str:
    """Next version for ``merge_day`` (YYYY-MM-DD).

    A commit-date version keeps its major and bumps the 0-based index on the
    same day, or resets the index on a later day. A quarter or calendar
    version transitions to ``1.<YYYYMMDD>.0``.
    """
    day = dt.date.fromisoformat(merge_day)
    major, cur_date, cur_n = version_key(current)
    stamp = int(f"{day:%Y%m%d}")
    if stamp < cur_date:
        raise ValueError("merge day is before the current CE version date")
    text = current.strip()
    if text == LAUNCH_VERSION:
        return f"2.{stamp}.0"
    if COMMIT_VERSION_RE.fullmatch(text):
        if stamp == cur_date:
            return f"{major}.{stamp}.{cur_n + 1}"
        return f"{major}.{stamp}.0"
    return f"1.{stamp}.0"

def future_version_error(value: str, today: dt.date | None = None) -> str | None:
    """Reject a version dated later than ``today``.

    ``version_key`` still orders future stamps so Q4 to Q1 comparisons stay valid.
    ``check`` uses this function.
    """
    _major, date_int, _n = version_key(value)
    day = today or dt.datetime.now(dt.timezone.utc).date()
    stamp = int(f"{day:%Y%m%d}")
    if date_int > stamp:
        return (
            f"CE version {value!r} is dated {date_int}, after {stamp}. "
            "Never publish a future-dated ChaosEngine version."
        )
    return None

def resolve_effective_version(root: Path, *, allow_remote: bool | None = None) -> str:
    """Derived, manifest, or offline-fallback version. Not the raw VERSION bytes."""
    from runtime.version_resolver import resolve_version

    remote = (os.environ.get("CHAOS_ENGINE_OFFLINE") != "1") if allow_remote is None else allow_remote
    return resolve_version(Path(root), allow_remote=remote).version

def read_version(path: Path | None = None) -> str:
    """Return the stripped VERSION string; raise ValueError if missing or invalid."""
    target = VERSION_PATH if path is None else Path(path)
    if not target.is_file():
        raise ValueError(f"missing VERSION file: {target}")
    value = target.read_text(encoding="utf-8").strip().splitlines()[0].strip()
    if VERSION_RE.fullmatch(value) is None or version_key(value)[0] < 0:
        raise ValueError(
            f"invalid VERSION {value!r}; expected 2.0.0, <major>.<YYYYMMDD>.<index> "
            "or 0.<quarter>.<YYYYMMDD>.<n>"
        )
    return value

def embedded_version(root: Path | None = None) -> str:
    """Return ``_EMBEDDED_VERSION`` from ``bootstrap.py``."""
    base = ROOT if root is None else Path(root)
    text = installer_entry(base, "bootstrap.py").read_text(encoding="utf-8")
    match = _EMBEDDED_RE.search(text)
    if match is None:
        raise ValueError("bootstrap.py is missing _EMBEDDED_VERSION")
    return match.group(1)

def _utc_day(timestamp: int) -> str:
    moment = dt.datetime.fromtimestamp(timestamp, dt.timezone.utc)
    return f"{moment:%Y%m%d}"

def is_shallow_repository(root: Path = ROOT) -> bool:
    """True for a shallow checkout, whose truncated log cannot index a day."""
    completed = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--is-shallow-repository"],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.returncode == 0 and completed.stdout.strip() == "true"

def _major_from_version_file(root: Path, fallback: int) -> int:
    try:
        text = (Path(root) / "VERSION").read_text(encoding="utf-8").strip().splitlines()[0].strip()
    except OSError:
        return fallback
    if text == LAUNCH_VERSION or text.startswith("2."):
        return 2
    return fallback

def derive_commit_version(root: Path = ROOT, *, major: int = 1, ref: str = "HEAD") -> str:
    """``<major>.<UTC YYYYMMDD>.<0-based first-parent index on that day>``."""
    if major == 1:
        major = _major_from_version_file(root, 1)
    if major < 1:
        raise ValueError("major must be >= 1")
    if is_shallow_repository(root):
        raise ValueError("shallow checkout has no reliable first-parent history")
    env = {**os.environ, "TZ": "UTC"}
    show = subprocess.run(
        ["git", "-C", str(root), "show", "-s", "--format=%ct", ref],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    if show.returncode != 0 or not show.stdout.strip():
        detail = (show.stderr or "git show failed").strip()
        raise ValueError(detail)
    target_day = _utc_day(int(show.stdout.strip()))
    log = subprocess.run(
        ["git", "-C", str(root), "log", "--first-parent", "--format=%ct", ref],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    if log.returncode != 0:
        raise ValueError((log.stderr or "git log failed").strip())
    same_day = 0
    for line in log.stdout.splitlines():
        if not line.strip():
            continue
        day = _utc_day(int(line.strip()))
        if day < target_day:
            break
        if day == target_day:
            same_day += 1
    index = same_day - 1
    if index < 0:
        raise ValueError(f"no commit on {target_day} for {ref}")
    return f"{major}.{target_day}.{index}"

def _sync_embedded_version(path: Path, version: str) -> bool:
    text = path.read_text(encoding="utf-8")
    updated, count = re.subn(
        r'^_EMBEDDED_VERSION = "[^"]*"',
        f'_EMBEDDED_VERSION = "{version}"',
        text,
        count=1,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise ValueError(f"{path.name} is missing _EMBEDDED_VERSION")
    if updated != text:
        path.write_text(updated, encoding="utf-8")
        return True
    return False

def _part01_path(base: Path) -> Path:
    preferred = base / "installer" / "bootstrap_parts" / "01.py"
    return preferred if preferred.is_file() else installer_root(base) / "bootstrap_parts" / "01.py"

def sync_version_files(root: Path, version: str) -> list[str]:
    """Write ``VERSION``, ``bootstrap.py`` / ``bootstrap_parts/01.py`` ``_EMBEDDED_VERSION``, and ``package.json``."""
    version_key(version)
    if VERSION_RE.fullmatch(version) is None:
        raise ValueError(f"invalid VERSION {version!r}")
    changed: list[str] = []
    base = Path(root)
    version_path = base / "VERSION"
    rendered = version + "\n"
    current = version_path.read_text(encoding="utf-8") if version_path.is_file() else ""
    if current != rendered:
        version_path.write_text(rendered, encoding="utf-8")
        changed.append("VERSION")
    bootstrap = installer_entry(base, "bootstrap.py")
    if _sync_embedded_version(bootstrap, version):
        changed.append("bootstrap.py")
    part01 = _part01_path(base)
    if part01.is_file() and _sync_embedded_version(part01, version):
        changed.append("bootstrap_parts/01.py")
    pkg_path = base / "package.json"
    if pkg_path.is_file():
        pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
        if isinstance(pkg, dict) and pkg.get("version") != version:
            pkg["version"] = version
            pkg_path.write_text(json.dumps(pkg, indent=2) + "\n", encoding="utf-8")
            changed.append("package.json")
    return changed

def _first(base: Path, name: str) -> Path | None:
    return next((base / p / name for p in ("harness/agent-plugins/chaos-engine", "agent-plugins/chaos-engine") if (base / p / name).is_file()), None)

def version_mirror_defects(root: Path, *, value: str | None = None, require_bootstrap: bool = False) -> list[str]:
    """Return defects for every present file mirroring root ``VERSION``."""
    base = Path(root)
    exp = read_version(base / "VERSION") if value is None else value
    out: list[str] = []
    for path, lbl, req in ((installer_entry(base, "bootstrap.py"), "_EMBEDDED_VERSION", require_bootstrap), (_part01_path(base), "bootstrap_parts/01.py _EMBEDDED_VERSION", False)):
        if not path.is_file():
            if req:
                out.append(f"missing {path.name}: {path}")
            continue
        m = _EMBEDDED_RE.search(path.read_text(encoding="utf-8"))
        if not m:
            out.append(f"{path.name} is missing _EMBEDDED_VERSION")
        elif m.group(1) != exp:
            out.append(f"{lbl} {m.group(1)!r} != VERSION {exp!r}")
    jpaths = [base / "package.json", *(base / r for r in _PLUGIN_JSONS), *(p for g in _PLUGIN_GLOBS for p in sorted(base.glob(g)))]
    for p in dict.fromkeys(jpaths):
        if not p.is_file():
            continue
        rel = p.relative_to(base).as_posix()
        try:
            got = json.loads(p.read_text(encoding="utf-8"))
            got = got.get("version") if isinstance(got, dict) else None
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            out.append(f"{rel} invalid JSON: {exc}")
            continue
        if got != exp:
            out.append(f"{rel} version {got!r} != VERSION {exp!r}")
    if (cl := _first(base, "CHANGELOG.md")):
        h = f"## {exp}"
        if not any(ln == h or ln.startswith(h + " ") for ln in cl.read_text(encoding="utf-8").splitlines()):
            out.append(f"{cl.relative_to(base).as_posix()} missing '{h}'")
    if (cm := _first(base, "COMPATIBILITY.md")) and not re.search(rf"(?<![0-9]){re.escape(exp)}(?![0-9]|\.\d)", cm.read_text(encoding="utf-8")):
        out.append(f"{cm.relative_to(base).as_posix()} missing VERSION {exp}")
    for rel, pat in _DOC_MIRRORS:
        if (p := base / rel).is_file():
            m = pat.search(p.read_text(encoding="utf-8"))
            if (got := m.group(1) if m else None) != exp:
                out.append(f"{rel} version {got!r} != VERSION {exp!r}")
    return out

def check_tree(root: Path) -> str:
    """Validate ``VERSION`` and require every present version mirror to match."""
    base = Path(root)
    value = read_version(base / "VERSION")
    if (future := future_version_error(value)):
        raise ValueError(future)
    if (defects := version_mirror_defects(base, value=value, require_bootstrap=True)):
        raise ValueError("; ".join(defects))
    return value

def upgrade_broadcast(version: str | None = None) -> str:
    """Return the canonical broadcast string ``CE upgrade <version>``."""
    value = read_version() if version is None else version.strip()
    if VERSION_RE.fullmatch(value) is None:
        raise ValueError(f"invalid VERSION {value!r}")
    return f"CE upgrade {value}"

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    read = sub.add_parser("read", help="print a VERSION file")
    read.add_argument("--path", type=Path, default=None)
    read.add_argument("--raw", action="store_true", help="print the VERSION file bytes")
    broadcast = sub.add_parser("broadcast", help="print CE upgrade <version>")
    broadcast.add_argument("--path", type=Path, default=None)
    check = sub.add_parser("check", help="validate VERSION file; exit 1 on failure")
    check.add_argument("--path", type=Path, default=None)
    check.add_argument(
        "--root",
        type=Path,
        default=None,
        help="compare VERSION with _EMBEDDED_VERSION in this tree",
    )
    derive = sub.add_parser("derive", help="print the commit-date version of a git ref")
    derive.add_argument("--major", type=int, default=1)
    derive.add_argument("--ref", default="HEAD")
    derive.add_argument("--root", type=Path, default=ROOT)
    sync = sub.add_parser("sync", help="write VERSION and _EMBEDDED_VERSION")
    sync.add_argument("--version", default="")
    sync.add_argument("--major", type=int, default=1)
    sync.add_argument("--ref", default="HEAD")
    sync.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    try:
        if args.command == "read":
            if args.raw:
                print(read_version(args.path))
            else:
                target = VERSION_PATH if args.path is None else Path(args.path)
                root = target.parent if target.name == "VERSION" else target
                print(resolve_effective_version(root))
            return 0
        if args.command == "broadcast":
            print(upgrade_broadcast(read_version(args.path)))
            return 0
        if args.command == "derive":
            print(derive_commit_version(args.root, major=args.major, ref=args.ref))
            return 0
        if args.command == "sync":
            version = args.version.strip() or derive_commit_version(args.root, major=args.major, ref=args.ref)
            changed = sync_version_files(args.root, version)
            print(version if not changed else f"{version} ({', '.join(changed)})")
            return 0
        if args.command == "check":
            if args.root is not None:
                value = check_tree(args.root)
            else:
                value = read_version(args.path)
                future = future_version_error(value)
                if future:
                    raise ValueError(future)
                if args.path is None:
                    value = check_tree(ROOT)
            print(f"ce_version: pass {value}")
            return 0
    except ValueError as exc:
        print(f"ce_version: {exc}", file=sys.stderr)
        return 1
    return 2

if __name__ == "__main__":
    sys.exit(main())
