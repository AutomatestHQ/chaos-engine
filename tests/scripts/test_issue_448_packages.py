"""Issue 448: production loaders do not compile and exec numbered part files."""

from __future__ import annotations

import importlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, hooks_root, installer_entry, runtime_root  # noqa: E402
ensure_import_path(ROOT)
LOADERS = ("install.py", "runtime/stores.py", "runtime/dependencies.py", "runtime/retrieve.py", "runtime/delete_guard.py", "runtime/hosts.py", "hooks/kernel.py", "hooks/guard.py", "hooks/retrieve_justification.py", )
_FORBIDDEN = re.compile(r"\b(?:compile|exec)\s*\(")


def _loader_path(relative: str) -> Path:
    if relative == "install.py":
        return installer_entry(ROOT, "install.py")
    if relative.startswith("runtime/"):
        return runtime_root(ROOT) / relative.split("/", 1)[1]
    if relative.startswith("hooks/"):
        return hooks_root(ROOT) / relative.split("/", 1)[1]
    return ROOT / relative


def test_loaders_do_not_compile_or_exec_parts() -> None:
    for relative in LOADERS:
        text = _loader_path(relative).read_text(encoding="utf-8")
        assert "_parts" in text, relative
        assert _FORBIDDEN.search(text) is None, relative


def test_runtime_packages_import() -> None:
    ensure_import_path(ROOT)
    for name in ("runtime.stores", "runtime.dependencies", "runtime.retrieve", "runtime.delete_guard", "runtime.hosts", ):
        assert importlib.import_module(name).__file__
