"""Installer-owned lean Grok user config.

Merges ChaosEngine-owned spans into ``~/.grok/config.toml`` (or ``$GROK_HOME``)
without clobbering foreign keys. Uninstall removes only the CE marker span.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

try:  # Python 3.11+
    import tomllib as _toml
except ImportError:  # pragma: no cover - older interpreters
    try:
        import tomli as _toml  # type: ignore[no-redef]
    except ImportError:
        _toml = None  # type: ignore[assignment]

LEAN_START = "# CHAOSENGINE-GROK-LEAN:START"
LEAN_END = "# CHAOSENGINE-GROK-LEAN:END"
SKILLS_START = "# CHAOSENGINE-GROK-SKILLS:START"
SKILLS_END = "# CHAOSENGINE-GROK-SKILLS:END"
UI_START = "# CHAOSENGINE-GROK-UI:START"
UI_END = "# CHAOSENGINE-GROK-UI:END"
UI_ASSIGNMENTS = (
    ("show_thinking_blocks", "true"),
    ("group_tool_verbs", "false"),
)

COMPAT_FALSE_KEYS = (
    "hooks",
    "rules",
    "agents",
    "mcps",
    "skills",
    "sessions",
)

# First-pass lean skill disable set (#5805). Office/resume-* deferred.
LEAN_GROK_SKILL_DISABLE = (
    "game-animation-frames",
    "game-asset-core",
    "game-character-consistency",
    "game-tilesets",
    "game-ui-icons",
    "imagine",
)

_TABLE_HEADER = re.compile(r"^\[([^\]]+)\]\s*(?:#.*)?$")
_ANY_HEADER = re.compile(r"^\[\[[^\]]+\]\]\s*(?:#.*)?$|^\[[^\]]+\]\s*(?:#.*)?$")


def grok_home(home: Path | None = None) -> Path:
    """Return Grok home directory (``GROK_HOME`` or ``~/.grok``)."""
    env = os.environ.get("GROK_HOME")
    if env:
        return Path(env).expanduser()
    if home is not None:
        return home / ".grok"
    from runtime.user_paths import home_dir

    return home_dir() / ".grok"


def grok_user_config_path(home: Path | None = None) -> Path:
    return grok_home(home) / "config.toml"


def grok_detected(*, which=shutil.which) -> bool:
    return which("grok") is not None


def project_has_grok_hooks(project: Path) -> bool:
    path = project / ".grok" / "hooks" / "lifecycle.json"
    return path.is_file()


def should_apply_grok_lean(project: Path, *, which=shutil.which) -> bool:
    """Apply lean compat when Grok CLI exists or project already has `.grok/hooks`."""
    return grok_detected(which=which) or project_has_grok_hooks(project)


def lean_compat_block() -> str:
    lines = [LEAN_START]
    for section in ("compat.claude", "compat.cursor"):
        lines.append(f"[{section}]")
        for key in COMPAT_FALSE_KEYS:
            lines.append(f"{key} = false")
        lines.append("")
    lines.append(LEAN_END)
    return "\n".join(lines).rstrip() + "\n"


def lean_skills_block(disabled: tuple[str, ...] = LEAN_GROK_SKILL_DISABLE) -> str:
    items = ", ".join(f'"{name}"' for name in disabled)
    return (
        f"{SKILLS_START}\n"
        f"[skills]\n"
        f"disabled = [{items}]\n"
        f"{SKILLS_END}\n"
    )


_ARRAY_HEADER = re.compile(r"^\[\[([^\]]+)\]\]\s*(?:#.*)?$")

# What each marker span owns. Anything else found between the markers (for
# example tables the Grok CLI appended before our END line) belongs to the user
# and survives every strip (#8070).
_SPAN_OWNERSHIP: dict[str, tuple[frozenset[str], frozenset[str]]] = {}


def _register_ownership() -> None:
    _SPAN_OWNERSHIP[LEAN_START] = (
        frozenset({"compat.claude", "compat.cursor"}), frozenset(COMPAT_FALSE_KEYS)
    )
    _SPAN_OWNERSHIP[SKILLS_START] = (frozenset({"skills"}), frozenset({"disabled"}))
    _SPAN_OWNERSHIP[UI_START] = (
        frozenset({"ui"}), frozenset(key for key, _value in UI_ASSIGNMENTS)
    )


def _foreign_lines(interior: list[str], start: str) -> list[str]:
    """Return the lines inside a span that ChaosEngine does not own, in order.

    A comment in an owned region is kept when the next header is foreign.
    """
    tables, keys = _SPAN_OWNERSHIP.get(start, (frozenset(), frozenset()))
    kept: list[str] = []
    current_owned = True  # assignments before any header belong to the host table
    pending_header: str | None = None
    owned_notes: list[str] = []

    def take_notes(foreign_next: bool) -> None:
        nonlocal owned_notes
        if foreign_next:
            kept.extend(owned_notes)
        owned_notes = []

    for line in interior:
        stripped = line.strip()
        array = _ARRAY_HEADER.match(stripped)
        table = None if array else _TABLE_HEADER.match(stripped)
        if array is not None or table is not None:
            foreign = True
            if table is not None:
                name = table.group(1).strip().strip('"')
                foreign = name not in tables
            take_notes(foreign)
            if array is not None:
                current_owned = False
                pending_header = None
                kept.append(line)
                continue
            current_owned = not foreign
            pending_header = line if current_owned else None
            if not current_owned:
                kept.append(line)
            continue
        if not stripped or stripped.startswith("#"):
            if current_owned:
                if stripped.startswith("#"):
                    owned_notes.append(line)
            else:
                kept.append(line)
            continue
        take_notes(False)
        key = _assignment_key(line)
        if current_owned and key in keys:
            continue
        if current_owned and pending_header is not None:
            kept.append(pending_header)
            pending_header = None
        kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    return kept


def _strip_marker_span(text: str, start: str, end: str) -> str:
    """Remove ChaosEngine-owned lines between paired markers; keep everything else.

    Only complete START/END pairs are touched. Foreign lines inside a span are
    kept in place, and a blank separator line the merge added before the span
    is dropped so repeated installs do not pile up blank lines.
    """
    if not _SPAN_OWNERSHIP:
        _register_ownership()
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    index = 0
    while index < len(lines):
        if lines[index].strip() != start:
            out.append(lines[index])
            index += 1
            continue
        close = next(
            (j for j in range(index + 1, len(lines)) if lines[j].strip() == end), None
        )
        if close is None:
            out.extend(lines[index:])
            break
        at_eof = close + 1 >= len(lines)
        blank_after = not at_eof and not lines[close + 1].strip()
        if out and not out[-1].strip() and (blank_after or at_eof):
            out.pop()
        foreign = _foreign_lines(lines[index + 1 : close], start)
        if foreign and not foreign[-1].endswith("\n"):
            foreign[-1] += "\n"
        out.extend(foreign)
        index = close + 1
        if not out and blank_after:
            index += 1  # span opened the file: drop the separator after it
    result = "".join(out)
    if not result.strip():
        return ""
    return result




def _ensure_trailing_newline(text: str) -> str:
    if not text:
        return ""
    return text if text.endswith("\n") else text + "\n"


def _top_level_spans(lines: list[str]) -> list[tuple[str, int, int]]:
    """``(name, start, end)`` for each ``[table]``. An array header ends the previous table."""
    spans: list[tuple[str, int, int]] = []
    start: int | None = None
    name = ""
    for index, line in enumerate(lines):
        stripped = line.strip()
        if _ANY_HEADER.match(stripped) is None:
            continue
        if start is not None:
            spans.append((name, start, index))
            start = None
        if stripped.startswith("[["):
            continue
        match = _TABLE_HEADER.match(stripped)
        if match is None:
            continue
        name = match.group(1).strip().strip('"')
        start = index
    if start is not None:
        spans.append((name, start, len(lines)))
    return spans


def _table_span(lines: list[str], wanted: str) -> tuple[int, int] | None:
    for name, start, end in _top_level_spans(lines):
        if name == wanted:
            return start, end
    return None


def _keys_in_span(lines: list[str], start: int, end: int) -> set[str]:
    found: set[str] = set()
    for line in lines[start + 1 : end]:
        key = _assignment_key(line)
        if key:
            found.add(key)
    return found


def merge_lean_compat(text: str) -> str:
    """Install lean compat keys. An existing table is updated in place, never duplicated."""
    body = _strip_marker_span(text, LEAN_START, LEAN_END)
    lines = body.splitlines()
    inserts: list[tuple[int, list[str]]] = []
    missing_sections: list[str] = []
    for section in ("compat.claude", "compat.cursor"):
        span = _table_span(lines, section)
        if span is None:
            missing_sections.append(section)
            continue
        _start, end = span
        present = _keys_in_span(lines, span[0], span[1])
        missing = [key for key in COMPAT_FALSE_KEYS if key not in present]
        if missing:
            inserts.append((end, [f"{key} = false" for key in missing]))
    for end, extra in sorted(inserts, reverse=True):
        lines[end:end] = extra
    rebuilt = "\n".join(lines)
    if rebuilt.strip():
        rebuilt = _ensure_trailing_newline(rebuilt)
        if not rebuilt.endswith("\n\n"):
            rebuilt = rebuilt.rstrip("\n") + "\n\n"
    else:
        rebuilt = ""
    block = [LEAN_START]
    for section in missing_sections:
        block.append(f"[{section}]")
        block.extend(f"{key} = false" for key in COMPAT_FALSE_KEYS)
        block.append("")
    if not missing_sections:
        block.append("# lean compat keys are in the existing tables")
    block.append(LEAN_END)
    return rebuilt + "\n".join(block) + "\n"


def remove_lean_compat(text: str) -> str:
    """Remove only the CE lean-compat marker span."""
    return _strip_marker_span(text, LEAN_START, LEAN_END)


def lean_compat_applied(text: str) -> bool:
    """True when the marker is present and every lean key lives in a compat table."""
    if LEAN_START not in text or LEAN_END not in text:
        return False
    lines = text.splitlines()
    for section in ("compat.claude", "compat.cursor"):
        span = _table_span(lines, section)
        if span is None or not set(COMPAT_FALSE_KEYS) <= _keys_in_span(lines, span[0], span[1]):
            return False
    return True



def grok_ui_block() -> str:
    """Owned ``[ui]`` span. Used only when the user has no ``[ui]`` table."""
    lines = [UI_START, "[ui]"]
    for key, value in UI_ASSIGNMENTS:
        lines.append(f"{key} = {value}")
    lines.append(UI_END)
    return "\n".join(lines) + "\n"


def _assignment_key(line: str) -> str | None:
    bare = line.split("#", 1)[0].strip()
    if not bare or bare.startswith("["):
        return None
    key, _sep, _value = bare.partition("=")
    key = key.strip()
    return key or None


def _ui_table_span(lines: list[str]) -> tuple[int, int] | None:
    """Return ``[start, end)`` covering a top-level ``[ui]`` table, header included."""
    start = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if _ANY_HEADER.match(stripped) is None:
            continue
        match = _TABLE_HEADER.match(stripped)
        # ``[[array]]`` headers end the [ui] table too (#8070 review).
        name = match.group(1).strip().strip('"') if match and not stripped.startswith("[[") else None
        if start is None:
            if name == "ui":
                start = index
            continue
        return start, index
    if start is None:
        return None
    return start, len(lines)


def _keys_in_ui(lines: list[str], start: int, end: int) -> set[str]:
    found: set[str] = set()
    for line in lines[start + 1 : end]:
        key = _assignment_key(line)
        if key:
            found.add(key)
    return found


def merge_grok_ui(text: str) -> str:
    """Pin thinking visibility without a second ``[ui]`` table or clobbering user keys."""
    body = _strip_marker_span(text, UI_START, UI_END)
    lines = body.splitlines()
    span = _ui_table_span(lines)
    if span is None:
        prefix = _ensure_trailing_newline(body)
        if prefix and not prefix.endswith("\n\n"):
            prefix = prefix.rstrip("\n") + "\n\n"
        return prefix + grok_ui_block()
    start, end = span
    present = _keys_in_ui(lines, start, end)
    missing = [(key, value) for key, value in UI_ASSIGNMENTS if key not in present]
    if not missing:
        return _ensure_trailing_newline(body)
    insertion = [UI_START]
    insertion.extend(f"{key} = {value}" for key, value in missing)
    insertion.append(UI_END)
    updated = lines[:end] + insertion + lines[end:]
    return _ensure_trailing_newline("\n".join(updated))


def remove_grok_ui(text: str) -> str:
    """Remove only the CE Grok UI marker span."""
    return _strip_marker_span(text, UI_START, UI_END)


def grok_ui_applied(text: str) -> bool:
    """True when both pins are set, either by the user or inside the CE span."""
    body = _strip_marker_span(text, UI_START, UI_END)
    lines = body.splitlines()
    span = _ui_table_span(lines)
    outside = _keys_in_ui(lines, *span) if span else set()
    interior = ""
    if UI_START in text and UI_END in text:
        interior = text.split(UI_START, 1)[1].split(UI_END, 1)[0]
    for key, _value in UI_ASSIGNMENTS:
        in_span = f"{key} =" in interior or f"{key}=" in interior
        if key not in outside and not in_span:
            return False
    return True


class GrokConfigWriteRefused(OSError):
    """Raised when a write would corrupt ``config.toml`` or touch a protected home.

    An ``OSError`` subtype so callers that already handle I/O failures (doctor
    heal paths catch ``OSError``) report a refused write instead of crashing.
    """


def _toml_problem(text: str) -> str | None:
    if _toml is None or not text.strip():
        return None
    try:
        _toml.loads(text)
    except Exception as error:  # noqa: BLE001 - any parser error refuses the write
        return str(error)
    return None


def _guard_protected_home(path: Path) -> None:
    """Test isolation tripwire: refuse writes under ``CHAOS_ENGINE_PROTECTED_GROK_HOME``."""
    protected = os.environ.get("CHAOS_ENGINE_PROTECTED_GROK_HOME", "").strip()
    if not protected:
        return
    root_raw = Path(protected).expanduser()
    roots = {Path(os.path.abspath(root_raw)), Path(os.path.realpath(root_raw))}
    targets = {Path(os.path.abspath(path)), Path(os.path.realpath(path))}
    target = Path(os.path.abspath(path))
    hit = next(
        (root for root in roots for item in targets if item == root or root in item.parents),
        None,
    )
    if hit is not None:
        root = hit
        log = os.environ.get("CHAOS_ENGINE_PROTECTED_GROK_HOME_LOG", "").strip()
        if log:
            with contextlib.suppress(OSError), open(log, "a", encoding="utf-8") as handle:
                handle.write(f"{target}\n")
        raise GrokConfigWriteRefused(
            f"refusing to write {target}: it is under the protected Grok home {root} "
            "(tests must sandbox GROK_HOME/HOME, #8070)"
        )


CONFIG_LOCK_TIMEOUT_SECONDS = 10.0


def lock_retry_delay(attempt: int) -> float:
    """Backoff for a contended msvcrt byte-range lock. ``attempt`` is 0-based."""
    return min(0.5, 0.01 * (2 ** min(max(attempt, 0), 8)))


@contextlib.contextmanager
def _config_lock(path: Path):
    """Exclusive advisory lock beside ``path`` so ChaosEngine writers serialize."""
    lock_path = path.with_name(f".{path.name}.chaosengine.lock")
    handle = open(lock_path, "a+b")
    try:
        windows_lock = False
        try:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        except ImportError:  # pragma: no cover - Windows
            import msvcrt

            windows_lock = True
            handle.seek(0)
            attempt = 0
            deadline = time.monotonic() + CONFIG_LOCK_TIMEOUT_SECONDS
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(
                            f"ChaosEngine config lock timed out after {CONFIG_LOCK_TIMEOUT_SECONDS}s"
                        )
                    time.sleep(lock_retry_delay(attempt))
                    attempt += 1
        yield
    finally:
        if windows_lock:
            with contextlib.suppress(OSError):
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        handle.close()


def _read_snapshot(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _write_temp(path: Path, data: bytes) -> str:
    """Write ``data`` to a fsynced temp file beside ``path``; return its name."""
    mode = None
    with contextlib.suppress(FileNotFoundError):
        mode = path.stat().st_mode & 0o7777
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        # New files get the usual 0o644 rather than mkstemp's 0o600.
        os.chmod(tmp_name, mode if mode is not None else 0o644)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp_name)
        raise
    return tmp_name


def _commit_temp(tmp_name: str, path: Path) -> None:
    try:
        os.replace(tmp_name, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp_name)
        raise
    with contextlib.suppress(OSError, AttributeError):
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)


def update_config_file(
    path: Path,
    transform,
    *,
    dry_run: bool = False,
    attempts: int = 5,
    validate=None,
) -> tuple[str, str]:
    """Read-transform-write ``path`` safely (#8070); return ``(before, after)``.

    Under an exclusive lock: read, transform, refuse if the result does not parse
    as TOML, write to a temp file in the same directory and fsync it, then
    re-read the destination and replace it only if no other writer (for example
    the Grok CLI, which does not take our lock) changed it meanwhile; otherwise
    discard the temp file and retry. Without the other writer's cooperation a
    tiny window between that re-read and the rename remains.

    ``validate(text) -> str | None`` returns a problem description to refuse the
    write; it defaults to the TOML check. Other host configs (JSON) pass their own.
    """
    check = _toml_problem if validate is None else validate
    _guard_protected_home(path)
    # A symlinked config.toml (dotfile managers) is edited at its target so the
    # link survives; os.replace on the link itself would swap it for a file.
    path = Path(os.path.realpath(path))
    if dry_run:
        raw = _read_snapshot(path)
        before = "" if raw is None else raw.decode("utf-8")
        return before, transform(before)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _config_lock(path):
        for _attempt in range(attempts):
            raw = _read_snapshot(path)
            before = "" if raw is None else raw.decode("utf-8")
            after = transform(before)
            if after == before:
                return before, after
            problem = check(after)
            if problem is not None:
                raise GrokConfigWriteRefused(
                    f"refusing to write {path}: result does not parse ({problem}); file left unchanged"
                )
            tmp_name = _write_temp(path, after.encode("utf-8"))
            if _read_snapshot(path) != raw:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(tmp_name)
                continue
            _commit_temp(tmp_name, path)
            return before, after
    raise GrokConfigWriteRefused(
        f"refusing to write {path}: another writer kept changing it; file left unchanged"
    )


def apply_grok_ui_file(path: Path, *, dry_run: bool = False) -> dict[str, object]:
    result: dict[str, object] = {"path": str(path), "changed": False, "status": "healthy"}
    before, after = update_config_file(path, lambda text: merge_grok_ui(text), dry_run=dry_run)
    if after == before:
        result["detail"] = "grok-ui-already-applied"
        return result
    result["changed"] = True
    result["detail"] = "grok-ui-applied"
    return result


def remove_grok_ui_file(path: Path, *, dry_run: bool = False) -> dict[str, object]:
    result: dict[str, object] = {"path": str(path), "changed": False, "status": "healthy"}
    if not path.is_file():
        result["detail"] = "missing"
        return result
    before, after = update_config_file(path, lambda text: remove_grok_ui(text), dry_run=dry_run)
    if after == before:
        result["detail"] = "grok-ui-absent"
        return result
    result["changed"] = True
    result["detail"] = "grok-ui-removed"
    return result


def _disabled_names(line: str) -> list[str] | None:
    if _assignment_key(line) != "disabled":
        return None
    raw = line.split("=", 1)[1].split("#", 1)[0]
    return re.findall(r'"([^"]+)"', raw)


def _balanced_end(lines: list[str], index: int) -> int:
    """Exclusive end of the assignment at ``index``, including a multiline array."""
    code = lines[index].split("#", 1)[0]
    if "[" not in code:
        return index + 1
    depth = 0
    for cursor in range(index, len(lines)):
        code = lines[cursor].split("#", 1)[0]
        depth += code.count("[") - code.count("]")
        if depth <= 0:
            return cursor + 1
    return len(lines)


def _flatten_disabled(lines: list[str], start: int, end: int) -> list[str]:
    """Collapse a multiline ``disabled`` array so the table stays valid TOML."""
    region = lines[start + 1 : end]
    flat: list[str] = []
    index = 0
    while index < len(region):
        line = region[index]
        if _assignment_key(line) != "disabled":
            flat.append(line)
            index += 1
            continue
        stop = _balanced_end(region, index)
        names = re.findall(r'"([^"]+)"', "\n".join(region[index:stop]))
        items = ", ".join(f'"{name}"' for name in names)
        flat.append(f"disabled = [{items}]")
        index = stop
    return [*lines[: start + 1], *flat, *lines[end:]]


def merge_lean_skills(
    text: str, disabled: tuple[str, ...] = LEAN_GROK_SKILL_DISABLE
) -> str:
    """Install the lean disable list. An existing ``[skills]`` table is not repeated."""
    body = _strip_marker_span(text, SKILLS_START, SKILLS_END)
    lines = body.splitlines()
    span = _table_span(lines, "skills")
    if span is not None:
        lines = _flatten_disabled(lines, span[0], span[1])
        body = "\n".join(lines)
        if body.strip():
            body = _ensure_trailing_newline(body)
        lines = body.splitlines()
        span = _table_span(lines, "skills")
    if span is None:
        prefix = _ensure_trailing_newline(body.rstrip("\n") + "\n" if body.strip() else "")
        if prefix and not prefix.endswith("\n\n"):
            prefix = prefix.rstrip("\n") + "\n\n"
        return prefix + lean_skills_block(disabled)
    start, end = span
    replaced = False
    for index in range(start + 1, end):
        found = _disabled_names(lines[index])
        if found is None:
            continue
        merged = list(found)
        for name in disabled:
            if name not in merged:
                merged.append(name)
        items = ", ".join(f'"{name}"' for name in merged)
        lines[index] = f"disabled = [{items}]"
        replaced = True
        break
    if not replaced:
        items = ", ".join(f'"{name}"' for name in disabled)
        lines[end:end] = [f"disabled = [{items}]"]
    rebuilt = "\n".join(lines)
    if rebuilt.strip():
        rebuilt = _ensure_trailing_newline(rebuilt)
        if not rebuilt.endswith("\n\n"):
            rebuilt = rebuilt.rstrip("\n") + "\n\n"
    else:
        rebuilt = ""
    marker = f"{SKILLS_START}\n# lean skills live in the existing skills table\n{SKILLS_END}\n"
    return rebuilt + marker


def remove_lean_skills(text: str) -> str:
    return _strip_marker_span(text, SKILLS_START, SKILLS_END)


def lean_skills_applied(
    text: str, disabled: tuple[str, ...] = LEAN_GROK_SKILL_DISABLE
) -> bool:
    """True when the marker is present and every lean name is in a ``[skills]`` table."""
    if SKILLS_START not in text or SKILLS_END not in text:
        return False
    lines = text.splitlines()
    span = _table_span(lines, "skills")
    if span is None:
        return False
    blob = "\n".join(lines[span[0] : span[1]])
    interior = text.split(SKILLS_START, 1)[1].split(SKILLS_END, 1)[0]
    return all(name in blob or name in interior for name in disabled)


def lean_skills_flag_enabled(
    *,
    cli_flag: bool | None = None,
    env: dict[str, str] | None = None,
) -> bool:
    """Return True when ``--lean-grok-skills`` or ``CHAOS_ENGINE_LEAN_GROK_SKILLS=1``."""
    if cli_flag is True:
        return True
    if cli_flag is False:
        return False
    source = os.environ if env is None else env
    return str(source.get("CHAOS_ENGINE_LEAN_GROK_SKILLS", "")).strip() in {
        "1",
        "true",
        "True",
        "yes",
        "YES",
    }


def apply_lean_compat_file(
    path: Path,
    *,
    dry_run: bool = False,
) -> dict[str, object]:
    """Write lean compat into ``path``; create parent dirs as needed."""
    result: dict[str, object] = {
        "path": str(path),
        "changed": False,
        "status": "healthy",
    }
    before, after = update_config_file(path, lambda text: merge_lean_compat(text), dry_run=dry_run)
    if after == before:
        result["detail"] = "lean-compat-already-applied"
        return result
    result["changed"] = True
    result["detail"] = "lean-compat-applied"
    return result


def remove_lean_compat_file(path: Path, *, dry_run: bool = False) -> dict[str, object]:
    result: dict[str, object] = {
        "path": str(path),
        "changed": False,
        "status": "healthy",
    }
    if not path.is_file():
        result["detail"] = "missing"
        return result
    before, after = update_config_file(path, lambda text: remove_lean_compat(text), dry_run=dry_run)
    if after == before:
        result["detail"] = "lean-compat-absent"
        return result
    result["changed"] = True
    result["detail"] = "lean-compat-removed"
    return result


def apply_lean_skills_file(
    path: Path,
    *,
    dry_run: bool = False,
    disabled: tuple[str, ...] = LEAN_GROK_SKILL_DISABLE,
) -> dict[str, object]:
    result: dict[str, object] = {
        "path": str(path),
        "changed": False,
        "status": "healthy",
    }
    before, after = update_config_file(path, lambda text: merge_lean_skills(text, disabled), dry_run=dry_run)
    if after == before:
        result["detail"] = "lean-skills-already-applied"
        return result
    result["changed"] = True
    result["detail"] = "lean-skills-applied"
    return result


def remove_lean_skills_file(path: Path, *, dry_run: bool = False) -> dict[str, object]:
    result: dict[str, object] = {
        "path": str(path),
        "changed": False,
        "status": "healthy",
    }
    if not path.is_file():
        result["detail"] = "missing"
        return result
    before, after = update_config_file(path, lambda text: remove_lean_skills(text), dry_run=dry_run)
    if after == before:
        result["detail"] = "lean-skills-absent"
        return result
    result["changed"] = True
    result["detail"] = "lean-skills-removed"
    return result


def sync_project_grok_lean(
    project: Path,
    *,
    home: Path | None = None,
    which=shutil.which,
    lean_skills: bool = False,
    uninstall: bool = False,
) -> dict[str, object]:
    """Apply or remove lean Grok user config for one project activation."""
    report: dict[str, object] = {
        "status": "skipped",
        "reason": "grok-not-detected",
    }
    if uninstall:
        path = grok_user_config_path(home)
        compat = remove_lean_compat_file(path)
        skills = remove_lean_skills_file(path)
        ui = remove_grok_ui_file(path)
        report = {
            "status": "healthy",
            "compat": compat,
            "skills": skills,
            "ui": ui,
            "path": str(path),
        }
        return report
    if not should_apply_grok_lean(project, which=which):
        return report
    path = grok_user_config_path(home)
    compat = apply_lean_compat_file(path)
    ui = apply_grok_ui_file(path)
    skills_result: dict[str, object] = {"status": "skipped", "detail": "flag-off"}
    if lean_skills:
        skills_result = apply_lean_skills_file(path)
    report = {
        "status": "healthy",
        "compat": compat,
        "skills": skills_result,
        "ui": ui,
        "path": str(path),
    }
    return report


def doctor_lean_compat(
    project: Path,
    *,
    home: Path | None = None,
    which=shutil.which,
    heal: bool = True,
) -> dict[str, object]:
    """Heal lean compat when Grok is in play; else sync-advisory (never recovery-required)."""
    if not should_apply_grok_lean(project, which=which):
        return {"status": "skipped", "detail": "grok-not-in-play"}
    path = grok_user_config_path(home)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    ui_text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if not grok_ui_applied(ui_text):
        if heal:
            try:
                apply_grok_ui_file(path)
            except OSError as error:
                return {
                    "status": "sync-advisory",
                    "detail": f"grok-ui-heal-failed: {error}",
                    "path": str(path),
                    "fixNext": f"Ensure write access to {path}, then rerun doctor.",
                }
        else:
            return {
                "status": "sync-advisory",
                "detail": "grok-ui-missing",
                "path": str(path),
                "fixNext": f"Rerun doctor to merge the Grok UI span into {path}.",
            }
    if lean_compat_applied(text):
        return {
            "status": "healthy",
            "detail": "lean-compat-ok",
            "path": str(path),
            "ui": "grok-ui-ok",
        }
    if heal:
        try:
            applied = apply_lean_compat_file(path)
            return {
                "status": "healthy",
                "detail": "lean-compat-healed",
                "path": str(path),
                "changed": applied.get("changed"),
            }
        except OSError as error:
            return {
                "status": "sync-advisory",
                "detail": f"lean-compat-heal-failed: {error}",
                "path": str(path),
                "fixNext": (
                    f"Ensure write access to {path}, then rerun doctor "
                    "or re-run install/activate so ChaosEngine can merge lean "
                    "[compat.claude]/[compat.cursor]."
                ),
            }
    return {
        "status": "sync-advisory",
        "detail": "lean-compat-missing",
        "path": str(path),
        "fixNext": (
            "Rerun install/activate or doctor to merge lean Grok compat "
            f"into {path}."
        ),
    }


def doctor_lean_skills_tip(
    project: Path,
    *,
    home: Path | None = None,
    which=shutil.which,
    env: dict[str, str] | None = None,
) -> dict[str, object]:
    """Sync-advisory tip when Grok is present and lean skills are not applied."""
    if not should_apply_grok_lean(project, which=which):
        return {"status": "skipped", "detail": "grok-not-in-play"}
    path = grok_user_config_path(home)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if lean_skills_applied(text):
        return {"status": "healthy", "detail": "lean-skills-ok", "path": str(path)}
    if lean_skills_flag_enabled(env=env):
        return {
            "status": "sync-advisory",
            "detail": "lean-skills-flag-set-but-not-applied",
            "fixNext": (
                "Rerun install with --lean-grok-skills or set "
                "CHAOS_ENGINE_LEAN_GROK_SKILLS=1 during activate."
            ),
        }
    return {
        "status": "sync-advisory",
        "detail": "lean-skills-recommended",
        "fixNext": (
            "Recommended for ChaosEngine: reinstall/activate with "
            "--lean-grok-skills (or CHAOS_ENGINE_LEAN_GROK_SKILLS=1) to disable "
            "game-* and imagine bundled skills. Undo by removing the "
            f"{SKILLS_START} span from ~/.grok/config.toml."
        ),
    }


def _inspect_skill_path(item: dict) -> str:
    source = item.get("source")
    if isinstance(source, dict):
        return str(source.get("path") or "")
    return str(item.get("path") or source or item.get("target") or item.get("location") or "")


def duplicate_chaos_engine_skills_from_inspect(
    payload: object,
) -> list[str]:
    """Best-effort: list duplicate chaos-engine skill paths from ``grok inspect`` JSON."""
    if not isinstance(payload, dict):
        return []
    skills = payload.get("skills")
    paths: list[str] = []
    if isinstance(skills, list):
        for item in skills:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or item.get("id") or "").casefold()
            target = _inspect_skill_path(item).replace("\\", "/")
            if name not in {"chaos-engine", "chaosengine"} and not target.casefold().endswith(
                "skills/chaos-engine/skill.md"
            ):
                continue
            paths.append(target or name)
    # Alternate shapes: skills.entries / bundledSkills
    if not paths:
        for key in ("bundledSkills", "projectSkills", "skillEntries"):
            entries = payload.get(key)
            if not isinstance(entries, list):
                continue
            for item in entries:
                if not isinstance(item, dict):
                    continue
                blob = str(item).casefold()
                if "chaos-engine" in blob:
                    paths.append(
                        str(
                            item.get("path")
                            or item.get("name")
                            or item.get("id")
                            or "chaos-engine"
                        )
                    )
    # Deduplicate while preserving order; report only when 2+ distinct.
    seen: list[str] = []
    for path in paths:
        normalized = path.replace("\\", "/")
        if normalized not in seen:
            seen.append(normalized)
    return seen if len(seen) >= 2 else []


def expected_chaos_engine_pointer_pair(paths: list[str]) -> bool:
    """True when grok lists only the plugin stub plus one router pointer.

    Grok discovers ``.grok/skills/chaos-engine`` and does not discover
    ``.agents/skills``. Other hosts use the ``.agents`` pointer. A skill whose
    name is not chaos-engine is not part of this pair.
    """
    if len(paths) != 2:
        return False
    norms = [path.replace("\\", "/").casefold() for path in paths]
    has_agents = any(".agents/skills/chaos-engine" in path for path in norms)
    has_grok = any(".grok/skills/chaos-engine" in path for path in norms)
    has_plugin = any("plugins/chaos-engine/skills/chaos-engine" in path for path in norms)
    return has_plugin and (has_agents or has_grok)


def doctor_grok_skill_dedupe(
    project: Path,
    *,
    executable: str | None = None,
    runner=None,
) -> dict[str, object]:
    """Sync-advisory when grok inspect shows duplicate chaos-engine skills."""
    import json
    import subprocess

    command = executable or shutil.which("grok")
    if not command:
        return {"status": "skipped", "detail": "grok-not-detected"}
    if not project_has_grok_hooks(project) and executable is None:
        # Still probe when CLI exists; cheap advisory.
        pass
    run = subprocess.run if runner is None else runner
    try:
        completed = run(
            [command, "inspect", "--json"],
            cwd=project.resolve(),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        payload = json.loads(completed.stdout or "{}") if completed.returncode == 0 else {}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"status": "skipped", "detail": "grok-inspect-unavailable"}
    dupes = duplicate_chaos_engine_skills_from_inspect(payload)
    if not dupes:
        return {"status": "healthy", "detail": "no-duplicate-chaos-engine-skills"}
    if expected_chaos_engine_pointer_pair(dupes):
        return {
            "status": "healthy",
            "detail": "expected-pointer-adapters",
            "paths": dupes,
        }
    return {
        "status": "sync-advisory",
        "detail": "duplicate-chaos-engine-skills",
        "paths": dupes,
        "fixNext": (
            "Grok listed multiple chaos-engine skills. Prefer AGENTS.md + "
            ".grok/hooks and pointer adapters (.agents/skills + plugins skill "
            "stubs). Ensure lean [compat.claude] skills=false so Claude-compat "
            "does not load a second full body."
        ),
    }


def _fmt_toml_val(val: object) -> str:
    import datetime as _dt
    import json as _json

    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, (_dt.datetime, _dt.date, _dt.time)):
        return val.isoformat()
    if isinstance(val, str):
        return _json.dumps(val)
    if isinstance(val, (list, tuple)):
        return "[" + ", ".join(_fmt_toml_val(v) for v in val) + "]"
    raise TypeError(f"Unsupported TOML scalar: {val!r}")


def _fmt_toml_key(k: object) -> str:
    import json as _json

    raw = str(k)
    return raw if re.fullmatch(r"[A-Za-z0-9_-]+", raw) else _json.dumps(raw)


def _dump_toml(doc: dict[str, object], prefix: str = "") -> list[str]:
    lines: list[str] = []
    scalars = {k: v for k, v in doc.items() if not isinstance(v, dict)}
    tables = {k: v for k, v in doc.items() if isinstance(v, dict)}
    if prefix and (scalars or not tables):
        lines.append(f"[{prefix}]")
    for k, v in scalars.items():
        lines.append(f"{_fmt_toml_key(k)} = {_fmt_toml_val(v)}")
    for k, sub in tables.items():
        ks = _fmt_toml_key(k)
        lines.extend(_dump_toml(sub, f"{prefix}.{ks}" if prefix else ks))
    return lines


def merge_project_grok_config(project: Path) -> Path:
    if _toml is None:
        raise RuntimeError("tomllib is required")
    cfg_path = Path(project) / ".grok/config.toml"
    prev_mode = (cfg_path.stat().st_mode & 0o777) if cfg_path.is_file() else None
    raw = cfg_path.read_text(encoding="utf-8") if cfg_path.is_file() else ""
    parsed: dict[str, object] = dict(_toml.loads(raw)) if raw.strip() else {}
    feat = dict(parsed.get("features")) if isinstance(parsed.get("features"), dict) else {}
    feat.setdefault("worktree_inherits_main_approvals", False)
    parsed["features"] = feat
    tools = dict(parsed.get("tools")) if isinstance(parsed.get("tools"), dict) else {}
    tools.setdefault("respect_gitignore", True)
    parsed["tools"] = tools
    if (Path(project) / ".claude").exists() or (Path(project) / ".cursor").exists():
        compat = dict(parsed.get("compat")) if isinstance(parsed.get("compat"), dict) else {}
        for peer in ("claude", "cursor"):
            compat[peer] = {**(compat.get(peer) if isinstance(compat.get(peer), dict) else {}), **{k: False for k in ("skills", "rules", "agents", "mcps", "hooks")}}
        parsed["compat"] = compat
    rendered = "\n".join([LEAN_START, *_dump_toml(parsed), LEAN_END]).strip() + "\n"
    _toml.loads(rendered)
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".grok-cfg-", suffix=".toml", dir=str(cfg_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as h:
            h.write(rendered)
        if prev_mode is not None:
            with contextlib.suppress(OSError):
                os.chmod(tmp_name, prev_mode)
        os.replace(tmp_name, cfg_path)
    finally:
        if os.path.exists(tmp_name):
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
    return cfg_path
