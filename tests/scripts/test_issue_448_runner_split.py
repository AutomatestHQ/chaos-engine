"""Issue 448: the omniroute runner body is an importable package."""
from __future__ import annotations
from pathlib import Path
from tests.support.io_helpers import load_mod
ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, skills_root  # noqa: E402
ensure_import_path(ROOT)
RUNNER = skills_root(ROOT) / "local-runtimes" / "scripts" / "omniroute" / "runner.py"
PACKAGE = RUNNER.parent / "runner_pkg"
def test_runner_facade_exposes_main_and_the_body_moved() -> None:
    module = load_mod('omniroute_runner_448', RUNNER, register=False)
    assert callable(module.main)
    assert callable(module.probe)
    modules = [path for path in PACKAGE.glob("*.py") if path.name != "__init__.py"]
    assert len(modules) >= 2
    assert RUNNER.stat().st_size < sum(path.stat().st_size for path in modules)
