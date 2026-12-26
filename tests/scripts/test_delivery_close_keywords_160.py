"""Linked-issue check: a closing keyword before the number, not a stay-open note."""
from __future__ import annotations
import unittest
from pathlib import Path
from tests.support.io_helpers import load_mod
ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402
def _load():
 path = runtime_root(ROOT) / 'dod.py'; return load_mod('ce_dod_close_160', path, register=False)
def _body(text: str) -> dict:
    return {"pr": {"body": text, "labels": [{"name": "bug"}], "files": [], }, "checks": [], "human": True, }
def _linked(rows: list[tuple[str, str, str]]) -> str:
    return next(status for name, status, _detail in rows if name == "linked issue")
class DeliveryCloseKeywordTest(unittest.TestCase):
    def test_fixes_is_a_closing_reference_and_stays_open_is_not(self) -> None:
        dod = _load()
        self.assertEqual("ok", _linked(dod.evaluate(_body("fixes #160"))))
        self.assertEqual("gap", _linked(dod.evaluate(_body("issue #160 stays open"))))
if __name__ == "__main__":
    unittest.main()
