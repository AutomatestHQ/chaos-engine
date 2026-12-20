"""Issue 448: design_qc and craft_qc are importable packages behind the old paths."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "addons" / "design-skills" / "scripts"

def _load(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

def test_design_qc_main_stays_on_the_facade() -> None:
    module = _load("design_qc")
    assert callable(module.main)

def test_packages_hold_the_bodies() -> None:
    for name in ("design_qc", "craft_qc"):
        package = SCRIPTS / f"{name}_pkg"
        modules = [path for path in package.glob("*.py") if path.name != "__init__.py"]
        assert len(modules) >= 2
        facade = (SCRIPTS / f"{name}.py").stat().st_size
        body = sum(path.stat().st_size for path in modules)
        assert facade < body
