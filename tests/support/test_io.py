"""Shared test I/O and temp-directory helpers."""
# assert-justified: shared test I/O helper module under tests/support/, not a test file

from __future__ import annotations

import tempfile
from pathlib import Path

_TD = tempfile.TemporaryDirectory


class _TDP:
    """Context manager yielding a temporary directory as a ``Path``."""

    def __init__(self) -> None:
        self._t = _TD()

    def __enter__(self) -> Path:
        return Path(self._t.__enter__())

    def __exit__(self, *exc: object) -> bool | None:
        return self._t.__exit__(*exc)


def _wt(path: Path, text: str) -> int:
    return path.write_text(text, encoding="utf-8")


def _rt(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _mk(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
