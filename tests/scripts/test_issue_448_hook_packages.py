"""Issue 448 hook loaders must import sibling *_parts packages, not compile/exec them."""

from __future__ import annotations
from runtime.repo_layout import hooks_root  # noqa: E402

import importlib
import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
_HARNESS = REPO_ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
LOADER_PATHS = (hooks_root(REPO_ROOT) / "kernel.py", hooks_root(REPO_ROOT) / "guard.py", hooks_root(REPO_ROOT) / "retrieve_justification.py", )
# exec_module is allowed: the call tokens are compile( and exec(.
_FORBIDDEN_PART_LOADER_CALL = re.compile(r"\b(?:compile|exec)\s*\(")
_PARTS_DIR_NAME = re.compile(r"[A-Za-z0-9_.-]*_parts\b")
_HOOK_MODULES = ("hooks.kernel", "hooks.guard", "hooks.retrieve_justification", )

def _read_loaders() -> dict[Path, str]:
    return {path: path.read_text(encoding="utf-8") for path in LOADER_PATHS}

def _ensure_repo_on_path() -> None:
    root = str(REPO_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)

def test_loader_sources_do_not_compile_or_exec_parts() -> None:
    """Fail when compile( or exec( loads a sibling directory whose name ends with _parts."""
    for path, text in _read_loaders().items():
        relative = path.relative_to(REPO_ROOT).as_posix()
        parts_ref = _PARTS_DIR_NAME.search(text)
        forbidden = _FORBIDDEN_PART_LOADER_CALL.search(text)
        assert parts_ref is not None, (f"{relative} does not reference a sibling directory whose name ends with _parts")
        assert forbidden is None, (f"{relative} contains {forbidden.group(0)!r} used to load {parts_ref.group(0)!r}")

def test_hook_modules_import() -> None:
    _ensure_repo_on_path()
    for name in _HOOK_MODULES:
        module = importlib.import_module(name)
        assert module is not None
        assert getattr(module, "__file__", None)

def test_architect_intake_required_examples() -> None:
    _ensure_repo_on_path()
    from runtime.architect_intake import intake_required

    assert intake_required("build a billing system") is True
    assert intake_required("fix typo in README.md") is False

def test_kernel_cli_help_has_no_syntax_error() -> None:
    _ensure_repo_on_path()
    importlib.import_module("hooks.kernel")
    env = os.environ.copy()
    root = str(REPO_ROOT)
    prior = env.get("PYTHONPATH")
    env["PYTHONPATH"] = root if not prior else root + os.pathsep + prior
    completed = subprocess.run([sys.executable, str(hooks_root(REPO_ROOT) / "kernel.py"), "--help"], cwd=root, env=env, capture_output=True, text=True, timeout=60, check=False, )
    combined = f"{completed.stdout}\n{completed.stderr}"
    assert "SyntaxError" not in combined, combined
