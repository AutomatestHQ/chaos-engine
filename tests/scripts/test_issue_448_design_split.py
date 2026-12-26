"""Issue 448: design_qc and craft_qc are importable packages behind the old paths."""
from __future__ import annotations
import sys
from pathlib import Path
from tests.support.io_helpers import load_mod
ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "addons" / "design-qc" / "scripts"
def _load(name: str):
 path = SCRIPTS / f'{name}.py'; return load_mod(name, path)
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
