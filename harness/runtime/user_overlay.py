"""User-owned overlay. Lifecycle may create a missing skeleton and never edits one.

#465 REQ-1 carve-out (#474 REQ-11): lifecycle (install / upgrade / rollback /
uninstall / reinstall / syncOnUpgrade) may run ``lessons sync``, which writes
ONLY ``org-lessons/`` inside this overlay. ``org-hub.json`` and all other
user-owned files stay byte-identical; zero receipt hits name the overlay root.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

DEFAULT_REL = ".chaos-engine-user"
SKELETON_DIRS = (
    "knowledge",
    "skills",
    "instructions",
    "sources",
    "raw",
    "raw/assets",
    "wiki",
    "wiki/domain",
    "wiki/entities",
    "wiki/concepts",
    "wiki/decisions",
)
README = (
    "# User overlay\n\n"
    "ChaosEngine creates this skeleton when it is missing and does not edit files that already exist.\n"
    "Knowledge, skills, instructions, raw sources, and compiled wiki pages stay here across install, upgrade, rollback, and uninstall.\n"
)
WIKI_INDEX_TEMPLATE = "# Wiki Index\n\nMaster catalog of compiled domain notes (`wiki/`). Regenerate with `tool.py vault rebuild-index`.\n\n| Page | Type | Tags | Summary |\n| :--- | :--- | :--- | :--- |\n"
WIKI_LOG_TEMPLATE = "# Vault Log\n\nAppend-only chronological audit trail of `raw/` ingests, `file-back`, and `lint` passes.\n"
IGNORE_START = "# CHAOSENGINE-USER-OVERLAY:START"
IGNORE_END = "# CHAOSENGINE-USER-OVERLAY:END"
POINTER_NAME = ".chaos-engine-state/user-overlay-pointer.md"
README_START = "<!-- USER-OVERLAY-SKILLS:START -->"
README_END = "<!-- USER-OVERLAY-SKILLS:END -->"
ROUTE_START = "<!-- USER-OVERLAY:START -->"
ROUTE_END = "<!-- USER-OVERLAY:END -->"


def _clean_rel(value: str) -> str:
    text = str(value or "").strip().replace("\\", "/").strip("/")
    if not text or text.startswith("/") or ".." in text.split("/"):
        return DEFAULT_REL
    return text


def _raw_overlay_setting(project: Path) -> str:
    env_override = os.environ.get("CHAOS_ENGINE_USER_OVERLAY", "").strip()
    if env_override:
        return env_override
    try:
        import runtime.install_config as install_config

        resolved = install_config.resolve_config(Path(project))
        return str(resolved.values.get("overlay.path") or DEFAULT_REL).strip()
    except (OSError, RuntimeError, ValueError, TypeError, ImportError):
        return DEFAULT_REL


def _is_external_vault(raw: str) -> bool:
    if not raw:
        return False
    normalized = raw.replace("\\", "/")
    return raw.startswith("~") or Path(raw).is_absolute() or (len(normalized) >= 2 and normalized[1] == ":" and normalized[0].isalpha())


def overlay_rel(project: Path) -> str:
    """Config ``overlay.path``, or ``.chaos-engine-user``."""
    raw = _raw_overlay_setting(project)
    if _is_external_vault(raw):
        return str(Path(raw).expanduser().resolve())
    return _clean_rel(raw)


def vault_mode(project: Path) -> bool:
    """True unless ``overlay.vault_mode`` is explicitly false (#635)."""
    try:
        import runtime.install_config as install_config

        resolved = install_config.resolve_config(Path(project))
        val = resolved.values.get("overlay.vault_mode")
        return True if val is None else bool(val)
    except (OSError, RuntimeError, ValueError, TypeError, ImportError):
        return True


def overlay_commit(project: Path) -> bool:
    try:
        import runtime.install_config as install_config

        resolved = install_config.resolve_config(Path(project))
        return bool(resolved.values.get("overlay.commit"))
    except (OSError, RuntimeError, ValueError, TypeError, ImportError):
        return False


def max_age_days(project: Path) -> int:
    try:
        import runtime.install_config as install_config

        resolved = install_config.resolve_config(Path(project))
        value = int(resolved.values.get("freshness.maxAgeDays") or 30)
    except (OSError, RuntimeError, ValueError, TypeError, ImportError):
        value = 30
    return value if value > 0 else 30


def project_overlay(project: Path) -> Path:
    raw = _raw_overlay_setting(project)
    if _is_external_vault(raw):
        return Path(raw).expanduser().resolve()
    return Path(project) / _clean_rel(raw)


def user_scope_overlay() -> Path:
    """``~/.config/chaos-engine/user-overlay``. ``CHAOS_ENGINE_USER_HOME`` isolates it."""
    override = os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip()
    if override:
        return Path(os.path.expandvars(os.path.expanduser(override))) / ".config" / "chaos-engine" / "user-overlay"
    import runtime.user_paths as user_paths

    return user_paths.config_dir() / "user-overlay"


def is_overlay_relative(project: Path, relative: str) -> bool:
    rel = str(relative or "").replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    rel = rel.lstrip("/")
    root = overlay_rel(project)
    return rel == root or rel.startswith(root + "/")


def ensure_skeleton(root: Path) -> list[str]:
    """Create missing dirs and README. Never modify, rename, or delete an existing file."""
    created: list[str] = []
    root = Path(root)
    if root.is_symlink():
        return created
    if not root.exists():
        root.mkdir(parents=True)
        created.append(".")
    if not root.is_dir():
        return created
    for name in SKELETON_DIRS:
        path = root / name
        if path.exists() or path.is_symlink():
            continue
        path.mkdir(parents=True, exist_ok=True)
        created.append(name + "/")
    for rel, template in (
        ("README.md", README),
        ("wiki/index.md", WIKI_INDEX_TEMPLATE),
        ("wiki/log.md", WIKI_LOG_TEMPLATE),
    ):
        target = root / rel
        if not target.exists() and not target.is_symlink():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(template, encoding="utf-8")
            created.append(rel)
    return created


def hash_manifest(root: Path) -> list[tuple[str, str, str]]:
    """Path, kind, and content hash or symlink target. mtimes are ignored."""
    root = Path(root)
    rows: list[tuple[str, str, str]] = []
    if not root.exists():
        return rows
    paths = [root, *sorted(root.rglob("*"))]
    seen: set[str] = set()
    for path in paths:
        try:
            rel = "." if path == root else path.relative_to(root).as_posix()
        except ValueError:
            continue
        if rel in seen:
            continue
        seen.add(rel)
        if path.is_symlink():
            rows.append((rel, "symlink", os.readlink(path)))
        elif path.is_dir():
            rows.append((rel, "dir", ""))
        elif path.is_file():
            rows.append((rel, "file", hashlib.sha256(path.read_bytes()).hexdigest()))
    return rows


def _consumer(project: Path) -> bool:
    try:
        import runtime.consumer_mode as consumer_mode

        return bool(consumer_mode.enabled(Path(project)))
    except (OSError, RuntimeError, ValueError, TypeError, ImportError):
        return os.environ.get("CHAOS_ENGINE_CONSUMER", "").strip() == "1"


def _exclude_path(project: Path) -> Path | None:
    try:
        import runtime.consumer_mode as consumer_mode

        path = consumer_mode.exclude_file(Path(project))
        if path is not None:
            return Path(path)
    except (OSError, RuntimeError, ValueError, TypeError, ImportError):
        pass
    git = Path(project) / ".git"
    if git.is_file():
        try:
            raw = git.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        if raw.startswith("gitdir:"):
            git = Path(raw.split(":", 1)[1].strip())
    if git.is_dir():
        return git / "info" / "exclude"
    return None


def _block(rel: str) -> str:
    return f"{IGNORE_START}\n{rel.rstrip('/')}/\n{IGNORE_END}\n"


def _strip_block(text: str) -> str:
    if IGNORE_START not in text or IGNORE_END not in text:
        return text
    begin = text.index(IGNORE_START)
    finish = text.index(IGNORE_END, begin) + len(IGNORE_END)
    if finish < len(text) and text[finish] == "\n":
        finish += 1
    return text[:begin] + text[finish:]


def _write_block(path: Path, rel: str, *, present: bool) -> None:
    try:
        existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    except OSError:
        return
    body = _strip_block(existing)
    if present:
        if body and not body.endswith("\n"):
            body += "\n"
        body += _block(rel)
    if body == existing:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def _consumer_covers(rel: str) -> bool:
    name = rel.strip("/").split("/", 1)[0]
    return name.startswith(".chaos-engine-")


def _host_owns_gitignore(project: Path) -> bool:
    """The host receipt seals this marker. A later edit is adapter drift."""
    path = Path(project) / ".gitignore"
    if not path.is_file() or path.is_symlink():
        return False
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    return "# CHAOSENGINE-RUNTIME:START" in text


def apply_ignore(project: Path, *, commit: bool | None = None) -> None:
    """Add the overlay ignore only when ``overlay.commit`` is false.

    A host-owned ``.gitignore`` stays byte-identical. The exclude file carries
    the line instead.
    """
    project = Path(project)
    rel = overlay_rel(project)
    if _is_external_vault(rel):
        return
    enabled = overlay_commit(project) if commit is None else commit
    exclude = _exclude_path(project)
    owns = _host_owns_gitignore(project)
    present = not (enabled or (_consumer(project) and _consumer_covers(rel)))
    if not owns:
        _write_block(project / ".gitignore", rel, present=present)
    if exclude is not None:
        _write_block(exclude, rel, present=present)


def ignore_present(project: Path) -> bool:
    rel = overlay_rel(project).rstrip("/") + "/"
    for path in (Path(project) / ".gitignore", _exclude_path(project)):
        if path is None or not path.is_file():
            continue
        if rel in path.read_text(encoding="utf-8"):
            return True
    return False


def _pointer(project: Path) -> Path:
    return Path(project) / POINTER_NAME


def _promoted(project: Path) -> list[str]:
    root = project_overlay(project) / "skills"
    found: list[str] = []
    if not root.is_dir():
        return found
    for path in sorted(root.glob("*/SKILL.md")):
        if "_drafts" in path.parts:
            continue
        try:
            found.append(path.relative_to(Path(project)).as_posix())
        except ValueError:
            found.append(path.as_posix())
    return found


def write_pointer(project: Path) -> None:
    """CE-owned pointer. Paths only. Overlay bytes stay put."""
    project = Path(project)
    lines = [ROUTE_START, "Promoted overlay skills:"]
    skills = _promoted(project)
    lines.extend(f"skill: {item}" for item in skills)
    lines.append(ROUTE_END)
    text = "\n".join(lines) + "\n"
    path = _pointer(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.is_file() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")
    if not skills or _consumer(project):
        return
    readme = project / ".agents" / "skills" / "README.md"
    block = "\n".join([README_START, *[f"- `{item}`" for item in skills], README_END]) + "\n"
    try:
        current = readme.read_text(encoding="utf-8") if readme.is_file() else ""
    except OSError:
        return
    if README_START in current and README_END in current:
        begin = current.index(README_START)
        finish = current.index(README_END, begin) + len(README_END)
        if finish < len(current) and current[finish] == "\n":
            finish += 1
        current = current[:begin] + current[finish:]
    if current and not current.endswith("\n"):
        current += "\n"
    readme.parent.mkdir(parents=True, exist_ok=True)
    readme.write_text(current + block, encoding="utf-8")
    if not overlay_commit(project):
        _exclude_agent_pointer(project)


def _exclude_agent_pointer(project: Path) -> None:
    exclude = _exclude_path(project)
    if exclude is None or exclude.is_symlink():
        return
    entry = ".agents/skills/README.md"
    try:
        existing = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
    except OSError:
        return
    if entry in existing.splitlines() or ".agents/" in existing.splitlines():
        return
    prefix = "" if (not existing or existing.endswith("\n")) else "\n"
    try:
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text(existing + prefix + entry + "\n", encoding="utf-8")
    except OSError:
        return


def remove_pointer(project: Path) -> None:
    """Drop the generated pointer. Do not touch overlay files."""
    project = Path(project)
    path = _pointer(project)
    try:
        if path.is_file() and not path.is_symlink():
            path.unlink()
    except OSError:
        pass
    readme = project / ".agents" / "skills" / "README.md"
    if not readme.is_file() or readme.is_symlink():
        return
    current = readme.read_text(encoding="utf-8")
    if README_START not in current or README_END not in current:
        return
    begin = current.index(README_START)
    finish = current.index(README_END, begin) + len(README_END)
    if finish < len(current) and current[finish] == "\n":
        finish += 1
    readme.write_text(current[:begin] + current[finish:], encoding="utf-8")


def _marker(path: Path) -> str:
    try:
        first = path.read_text(encoding="utf-8").splitlines()[0].strip()
    except (OSError, IndexError, UnicodeError):
        return ""
    if first.startswith("marker:") and len(first) < 200:
        return first
    return ""


def _instruction_markers(project: Path) -> list[str]:
    markers: list[str] = []
    seen_dirs: set[str] = set()
    for base in (project_overlay(project), user_scope_overlay()):
        instructions = base / "instructions"
        if not instructions.is_dir() or instructions.is_symlink():
            continue
        try:
            key = os.path.normcase(str(instructions.resolve()))
        except OSError:
            key = os.path.normcase(str(instructions))
        if key in seen_dirs:
            continue
        seen_dirs.add(key)
        for path in sorted(instructions.glob("*.md")):
            if path.is_symlink() or not path.is_file():
                continue
            marker = _marker(path)
            if marker:
                line = f"overlay-instruction: {marker}"
                if line not in markers:
                    markers.append(line)
    return markers


def entry_lines(project: Path) -> str:
    """Pointer lines only. Quarantined bodies and overlay file text stay out."""
    project = Path(project)
    lines: list[str] = _instruction_markers(project)
    pointer = _pointer(project)
    if pointer.is_file():
        for line in pointer.read_text(encoding="utf-8").splitlines():
            if line.startswith("skill:"):
                lines.append("overlay-skill: " + line.split(":", 1)[1].strip())
    overlay = project_overlay(project)
    if vault_mode(project) and overlay.is_dir() and ((overlay / "wiki" / "index.md").is_file() or (overlay / "raw").is_dir()):
        wiki_dir = overlay / "wiki"
        raw_dir = overlay / "raw"
        wiki_pages = (
            sum(1 for p in wiki_dir.rglob("*.md") if p.is_file() and not p.is_symlink() and p.name not in {"index.md", "log.md"})
            if wiki_dir.is_dir()
            else 0
        )
        unprocessed = 0
        if raw_dir.is_dir():
            unprocessed = sum(
                1
                for p in raw_dir.rglob("*")
                if p.is_file() and not p.is_symlink() and "assets" not in p.relative_to(raw_dir).parts and not p.name.startswith(".")
            )
            if wiki_pages > 0:
                unprocessed = 0
        if wiki_pages or unprocessed or (overlay / "wiki" / "index.md").is_file():
            lines.append(
                f"Domain vault: {wiki_pages} wiki pages ({unprocessed} unprocessed in raw/); query via MemPalace kb_domain or wiki/index.md."
            )
    if not lines:
        return ""
    return "\n".join(lines) + "\n"


def core_edited(project: Path) -> list[str]:
    """Receipt-owned core files whose bytes differ from ``manifest.json``."""
    manifest_path = Path(project) / ".chaos-engine" / "manifest.json"
    try:
        import json

        document = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return []
    files = document.get("files") if isinstance(document, dict) else None
    if not isinstance(files, dict):
        return []
    edited: list[str] = []
    root = Path(project) / ".chaos-engine"
    for relative, digest in sorted(files.items()):
        if not isinstance(relative, str) or not isinstance(digest, str):
            continue
        if is_overlay_relative(project, relative):
            continue
        path = root / relative
        try:
            if path.is_symlink() or not path.is_file():
                continue
            current = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            continue
        if current != digest:
            edited.append(relative)
    return edited


def index_state(project: Path) -> str:
    import json

    stamp = Path(project) / ".chaos-engine-state" / "overlay-index.json"
    knowledge = project_overlay(project) / "knowledge"
    digest = hashlib.sha256()
    present = False
    if knowledge.is_dir():
        for path in sorted(knowledge.rglob("*")):
            if path.is_file() and not path.is_symlink():
                present = True
                digest.update(path.relative_to(knowledge).as_posix().encode())
                digest.update(path.read_bytes())
    current = digest.hexdigest()
    try:
        saved = json.loads(stamp.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        saved = {}
    if isinstance(saved, dict) and saved.get("sha256") == current:
        return "fresh"
    return "stale" if present else "fresh"


def doctor_lines(project: Path) -> str:
    project = Path(project)
    lines: list[str] = []
    edited = core_edited(project)
    rel = overlay_rel(project)
    for path in edited:
        lines.append(f"core-edited: {path}")
        lines.append(f"fix-next: move the change to {rel}/instructions/")
    if edited:
        lines.append("status: warn")
    lines.append(f"overlay-index: {index_state(project)}")
    return "\n".join(lines) + "\n"


def settle(project: Path) -> None:
    """Fill a skeleton only when the overlay directory already exists.

    A project that has no overlay stays unchanged. explore creates the
    directory when the user builds a knowledge base.
    """
    project = Path(project)
    overlay = project_overlay(project)
    if overlay.is_dir() and not overlay.is_symlink():
        ensure_skeleton(overlay)
    if os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip() or os.environ.get("CHAOS_ENGINE_CONFIG_HOME", "").strip():
        ensure_skeleton(user_scope_overlay())
    apply_ignore(project)
    write_pointer(project)


def receipt_overlay_hits(project: Path) -> list[str]:
    """Receipt JSON files whose text names the overlay root."""
    project = Path(project)
    root = overlay_rel(project)
    hits: list[str] = []
    for path in project.rglob("*receipt*.json"):
        if not path.is_file() or path.is_symlink():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        if root in text:
            hits.append(path.relative_to(project).as_posix())
    return hits
