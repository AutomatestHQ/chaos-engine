"""Tests for duplicate file-read deduplication & budget projection (#1173)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "context"))

from read_dedupe_projector import content_sha256, dedupe_and_project  # noqa: E402


class ReadDedupeProjectorTests(unittest.TestCase):
    def test_collapses_older_identical_reads_and_keeps_newest(self) -> None:
        body = "line\n" * 400
        entries = [
            {"role": "user", "content": "refactor module"},
            {"kind": "file_read", "path": "./src/app.py", "content": body},
            {"role": "assistant", "content": "thinking"},
            {"kind": "file_read", "path": "src/app.py", "content": body},
        ]
        res = dedupe_and_project(entries, max_tokens=1500, max_bytes=6000)
        self.assertEqual(1, res.tombstoned_count)
        self.assertTrue(res.entries[1].get("deduped"))
        self.assertIn("[deduped-read: path=src/app.py", res.entries[1]["content"])
        self.assertEqual(body, res.entries[3]["content"])
        self.assertLess(res.after_tokens, res.before_tokens)
        self.assertLess(res.after_bytes, res.before_bytes)
        self.assertTrue(res.within_budget)

    def test_modified_file_reads_with_different_sha256_not_collapsed(self) -> None:
        v1 = "x = 1\n" * 100
        v2 = "x = 2\n" * 100
        entries = [
            {"kind": "file_read", "path": "a.py", "content": v1},
            {"kind": "file_read", "path": "a.py", "content": v2},
        ]
        res = dedupe_and_project(entries)
        self.assertEqual(0, res.tombstoned_count)
        self.assertEqual(v1, res.entries[0]["content"])
        self.assertEqual(v2, res.entries[1]["content"])
        self.assertNotEqual(content_sha256(v1), content_sha256(v2))

    def test_projects_413_limit_overflow_when_still_over_budget(self) -> None:
        huge = "a" * 5000
        res = dedupe_and_project(
            [{"kind": "file_read", "path": "big.txt", "content": huge}],
            max_tokens=500,
            max_bytes=2000,
        )
        self.assertFalse(res.within_budget)
        self.assertTrue(res.would_exceed_limit)


if __name__ == "__main__":
    unittest.main()
