"""Ported from SHAFT_ENGINE scripts/ci for the root layout. Materialize a generated ChaosEngine overlay in a temporary project (#5713)."""

from __future__ import annotations

import atexit
import importlib.util
import os
import shutil
import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_HARNESS = _ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from runtime.repo_layout import installer_entry  # noqa: E402
from tests.support.fast_harness import LazyOverlayProxy, atomic_file_lock, shared_overlay_root  # noqa: E402

def load_installer(source: Path):
    path = installer_entry(source, "install.py")
    spec = importlib.util.spec_from_file_location("ce_overlay_temp_install", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load installer: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def materialize_overlay(origin: Path, *, copy_pom: bool = False, destination: Path | None = None) -> Path:
    source = origin
    installer = load_installer(source)
    if destination is not None:
        destination.mkdir(parents=True, exist_ok=True)
        temporary = destination
    else:
        temporary = Path(tempfile.mkdtemp(prefix="ce-overlay-"))
    if copy_pom:
        pom = origin / "pom.xml"
        if pom.is_file():
            shutil.copy2(pom, temporary / "pom.xml")
    installer.install_with_dependencies(
        temporary,
        source,
        "0" * 40,
        provisioner=lambda *_a, **_k: None,
    )
    return temporary

def ensure_overlay(root: Path, *, destination: Path | None = None) -> Path:
    """Return a generated overlay tree. Never mutates origin."""
    source = root
    if not installer_entry(source, "install.py").is_file():
        nested = root / "chaos-engine"
        if installer_entry(nested, "install.py").is_file():
            source = nested
        else:
            return root
    return materialize_overlay(source, copy_pom=False, destination=destination)

_session_overlay: Path | None = None

def session_overlay(origin: Path) -> Path:
    """Reuse one temp overlay per process (or file-locked across xdist workers) for tests; never writes into origin."""
    global _session_overlay
    if _session_overlay is not None and _session_overlay.exists():
        return _session_overlay
    session_id = os.environ.get("CE_OVERLAY_SESSION_ID", "").strip()
    if session_id:
        shared_base = shared_overlay_root(origin, session_id)
        template_dir = shared_base / "template"
        done_marker = shared_base / "done"
        with atomic_file_lock(shared_base / "overlay.lock"):
            if not (done_marker.is_file() and template_dir.is_dir()):
                if template_dir.exists():
                    shutil.rmtree(template_dir, ignore_errors=True)
                built = ensure_overlay(origin, destination=template_dir)
                if built == template_dir:
                    done_marker.write_text("ok\n", encoding="utf-8")
        if template_dir.is_dir():
            local_copy = Path(tempfile.mkdtemp(prefix="ce-overlay-"))
            shutil.copytree(template_dir, local_copy, dirs_exist_ok=True, symlinks=True)
            _session_overlay = local_copy
            atexit.register(cleanup_overlay, _session_overlay)
            return _session_overlay
    _session_overlay = ensure_overlay(origin)
    if _session_overlay != origin:
        atexit.register(cleanup_overlay, _session_overlay)
    return _session_overlay

def lazy_session_overlay(origin: Path) -> LazyOverlayProxy:
    """Return a zero-import-cost proxy that materializes session_overlay(origin) on first use."""
    return LazyOverlayProxy(lambda: session_overlay(origin))

def cleanup_overlay(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
