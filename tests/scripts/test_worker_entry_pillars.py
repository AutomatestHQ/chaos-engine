"""#629 worker entry pillars: companions, radio silence, brain anchor, size."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.repo_layout import runtime_root  # noqa: E402

MAX_BYTES = 900

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def test_worker_entry_always_emits_pillars(tmp_path: Path) -> None:
    module = _load("ce_worker_entry_629", runtime_root(ROOT) / "worker_entry.py")
    text = module.worker_entry_text(tmp_path)
    folded = text.casefold()
    assert "caveman=ultra" in folded
    assert "ponytail=ultra" in folded
    assert "radio-silence" in folded
    assert "radio silence" in folded
    assert "graphify" in folded and "mempalace" in folded
    assert "brain explain" in folded
    assert not (tmp_path / ".chaos-engine-state" / "brain-map.md").exists()

def test_worker_entry_body_within_budget() -> None:
    module = _load("ce_worker_entry_629_size", runtime_root(ROOT) / "worker_entry.py")
    assert len(module.worker_entry_text().encode("utf-8")) <= MAX_BYTES
