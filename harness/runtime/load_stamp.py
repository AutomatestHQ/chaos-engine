"""Lightweight entry-stamp writer/reader so SessionStart avoids importing tool.py."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

_STAMP_SOURCES = (
    "identity.md",
    "companions/style-card.md",
    "companions/ethics-card.md",
    "skills/chaos-engine/SKILL.md",
)


def _user_paths_attr(installed_root: Path, attr: str, default):
    up_path = Path(__file__).resolve().with_name("user_paths.py")
    if not up_path.is_file():
        return default
    try:
        from runtime import user_paths
        return getattr(user_paths, attr)(installed_root)
    except Exception:
        pass
    try:
        loader_path = Path(__file__).resolve().parents[1] / "hooks" / "_part_loader.py"
        if not loader_path.is_file():
            return default
        import importlib.util
        import sys

        resolved_loader = loader_path.resolve()
        mod = sys.modules.get("_ce_part_loader")
        mod_file = getattr(mod, "__file__", None) if mod is not None else None
        if mod is None or mod_file is None or Path(mod_file).resolve() != resolved_loader:
            spec = importlib.util.spec_from_file_location("_ce_part_loader", resolved_loader)
            if spec is None or spec.loader is None:
                return default
            mod = importlib.util.module_from_spec(spec)
            _had = spec.name in sys.modules
            _prev = sys.modules.get(spec.name)
            sys.modules[spec.name] = mod
            try:
                spec.loader.exec_module(mod)
            except BaseException:
                if _had:
                    sys.modules[spec.name] = _prev
                else:
                    sys.modules.pop(spec.name, None)
                raise
        up_mod = mod.load_module("ce_user_paths_load_stamp", up_path)
        return getattr(up_mod, attr)(installed_root)
    except Exception:
        return default


def stamp_path(installed_root: Path) -> Path:
    """Return the entry-stamp path for an installed project overlay or user payload."""
    root = Path(installed_root)
    if root.name == ".chaos-engine":
        return root / "runtime" / "entry-stamp"
    return Path(_user_paths_attr(root, "entry_stamp_path", root / "runtime" / "entry-stamp"))


def has_stamp_gate(installed_root: Path) -> bool:
    """True when ``installed_root`` is a project overlay or user payload with a stamp gate."""
    root = Path(installed_root)
    if root.name == ".chaos-engine":
        return True
    return bool(_user_paths_attr(root, "is_user_payload_root", False))


def entry_digest(installed_root: Path, opt_out: str = "") -> str:
    """Compute a lightweight 12-hex digest over the installed entry cards and opt-out state."""
    root = Path(installed_root)
    h = hashlib.sha256()
    for rel in _STAMP_SOURCES:
        candidate = root / rel
        if candidate.is_file():
            try:
                h.update(rel.encode("utf-8"))
                h.update(b"\0")
                h.update(candidate.read_bytes())
                h.update(b"\0")
            except OSError:
                continue
    if opt_out:
        h.update(opt_out.encode("utf-8"))
    return h.hexdigest()[:12]


def read_entry_stamp(installed_root: Path) -> tuple[str, int, str]:
    """Return ``(digest, timestamp, opt_out)`` or ``("", 0, "")`` when absent/malformed."""
    try:
        parts = stamp_path(installed_root).read_text(encoding="utf-8").strip().split(" ", 2)
        digest = parts[0] if len(parts) > 0 else ""
        stamped = int(parts[1]) if len(parts) > 1 else 0
        opt_out = parts[2].strip() if len(parts) > 2 else ""
        return digest, stamped, opt_out
    except (OSError, ValueError):
        return "", 0, ""


def entry_stamp_time(installed_root: Path) -> int:
    """Return the integer Unix timestamp of the entry stamp, or 0 when absent."""
    return read_entry_stamp(installed_root)[1]


def write_entry_stamp(installed_root: Path, opt_out: str = "", digest: str = "") -> Path | None:
    """Write the entry load stamp without importing the 1,681-line ``harness/tool.py``."""
    root = Path(installed_root)
    if not digest:
        existing_digest, _, existing_opt = read_entry_stamp(root)
        if existing_digest and existing_opt == opt_out.strip():
            digest = existing_digest
        else:
            digest = entry_digest(root, opt_out)
    target = stamp_path(root)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"{digest} {int(time.time())} {opt_out}".rstrip() + "\n", encoding="utf-8")
        return target
    except OSError:
        return None
