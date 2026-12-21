"""Tests for orphan-proof Boomerang subtask contract & ledger (#1173)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "orchestration"))

from boomerang_contract import (  # noqa: E402
    MAX_DELEGATION_DEPTH,
    RECOVERABLE_IO_MISS,
    BoomerangLedger,
    ContractError,
    canonical_role,
    validate_summary,
)


class BoomerangContractTests(unittest.TestCase):
    def test_depth_cap_blocks_nested_subtasks(self) -> None:
        self.assertEqual(1, MAX_DELEGATION_DEPTH)
        ledger = BoomerangLedger()
        ledger.register_root("root-1", "architect")
        child = ledger.spawn_child("root-1", "child-1", "coder")
        self.assertEqual(1, child.depth)
        with self.assertRaises(ContractError):
            ledger.spawn_child("child-1", "grandchild-1", "reviewer")

    def test_role_normalization_rejects_mode_slug_drift_conflict(self) -> None:
        self.assertEqual("reviewer", canonical_role({"mode_slug": "Reviewer"}))
        with self.assertRaises(ContractError):
            canonical_role({"role": "coder", "mode_slug": "reviewer"})

    def test_transient_io_miss_preserves_parent_and_child_entries(self) -> None:
        ledger = BoomerangLedger()
        ledger.register_root("parent-1", "architect")
        ledger.spawn_child("parent-1", "child-1", "coder")

        def broken_reader(_cid: str) -> dict:
            raise OSError("transient read timeout")

        recovered = ledger.recover_child_read("child-1", broken_reader)
        self.assertEqual(RECOVERABLE_IO_MISS, recovered.status)
        self.assertIn("parent-1", ledger.entries)
        self.assertIn("child-1", ledger.entries)
        self.assertIsNotNone(recovered.summary)
        self.assertEqual(RECOVERABLE_IO_MISS, recovered.summary.status)

    def test_valid_summary_completion(self) -> None:
        ledger = BoomerangLedger()
        ledger.register_root("p1", "architect")
        ledger.spawn_child("p1", "c1", {"mode": "coder"})
        summary = validate_summary(
            {
                "task_id": "c1",
                "parent_id": "p1",
                "role": "coder",
                "status": "ok",
                "verified_facts": ["tests pass"],
                "file_anchors": ["scripts/policy/role_write_sandbox.py:1"],
                "unverified_gaps": [],
            }
        )
        done = ledger.complete_child(summary.to_dict())
        self.assertEqual("ok", done.status)
        self.assertEqual("coder", done.role)


if __name__ == "__main__":
    unittest.main()
