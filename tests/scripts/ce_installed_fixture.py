"""Installed empty-project fixture shared by the #6173 contract tests.

The fixture copies the portable payload exactly as ``install.py`` stages it
(``source_files(..., "portable")``) into ``<tmp>/.chaos-engine``. It never
runs the installer, never touches the network, and never reads untracked
host files from the checkout, so it behaves the same in a fresh worktree,
a fresh clone, and CI (#6197).
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import installer_entry, manifest_path  # noqa: E402
SOURCE = ROOT
PARITY = ROOT / "scripts/ci/agent_harness_parity.json"
HOOK_HOSTS = (
    "claude",
    "codex",
    "copilot",
    "gemini",
    "grok",
    "opencode",
    "cursor",
    "antigravity",
)
READ_EVENTS = {
    "claude": {"hook_event_name": "PreToolUse", "tool_name": "Read"},
    "codex": {"hook_event_name": "PreToolUse", "tool_name": "read_file"},
    "gemini": {"hook_event_name": "BeforeTool", "tool_name": "read_file"},
    "grok": {"hook_event_name": "pre_tool_use", "tool_name": "read_file"},
    "copilot": {"hook_event_name": "preToolUse", "toolName": "read_file"},
}


def load_module(name: str, path: Path, *, register: bool = True):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    module = importlib.util.module_from_spec(spec)
    if not register:
        spec.loader.exec_module(module)
        return module
    prev = sys.modules.get(name)
    sys.modules[name] = module  # dataclasses resolve their module during exec.
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if prev is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = prev
        raise
    return module


def load_unregistered(name: str, path: Path):
    return load_module(name, path, register=False)


@lru_cache(maxsize=1)
def installer():
    return load_module("ce_fixture_install", installer_entry(SOURCE, "install.py"))


@lru_cache(maxsize=1)
def installed_layout() -> frozenset[str]:
    """Relative paths under `.chaos-engine/` in a portable install."""
    return frozenset(_installed_sources())


@lru_cache(maxsize=1)
def _installed_sources() -> dict[str, Path]:
    """Installed relative path to the source file that is copied there."""
    staged = installer()
    found: dict[str, Path] = {}
    for path in staged.source_files(SOURCE, "portable"):
        found[staged.payload_relative(SOURCE, path).as_posix()] = path
    return found


def source_for_installed(relative: str) -> Path:
    """Source file for an installed path. Unmapped paths stay under the source root."""
    return _installed_sources().get(relative, SOURCE / relative)


def parity_hosts() -> list[str]:
    return list(json.loads(PARITY.read_text(encoding="utf-8"))["hosts"])


def build_installed_project(target: Path) -> Path:
    """Materialize `.chaos-engine/` plus one project source file."""
    tree = target / ".chaos-engine"
    staged = installer()
    for path in staged.source_files(SOURCE, "portable"):
        relative = staged.payload_relative(SOURCE, path)
        destination = tree / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
    (target / "src/sub").mkdir(parents=True, exist_ok=True)
    (target / "src/Foo.java").write_text("class Foo {}\n", encoding="utf-8")
    (target / "src/sub/Bar.java").write_text("class Bar {}\n", encoding="utf-8")
    return target
