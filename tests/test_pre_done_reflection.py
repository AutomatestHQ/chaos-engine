import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[1]))  # noqa: E402,E702
from tests.support import _TD, _wt  # noqa: E402
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "harness") not in sys.path:
    sys.path.insert(0, str(ROOT / "harness"))

from tools import pre_done, worktree_ops


class PreDoneReflectionAndWorktreeOpsTests(unittest.TestCase):
    def test_filter_reflected_findings_drops_low_nitpicks_keeps_security(self) -> None:
        items = [
            pre_done.ReviewSuggestion("a.py", 1, "nitpick", 4, "rename var"),
            pre_done.ReviewSuggestion("a.py", 2, "nitpick", 8, "clear bug"),
            pre_done.ReviewSuggestion("b.py", 10, "security", 6, "missing check"),
            pre_done.ReviewSuggestion("c.py", 5, "correctness", 4, "weak hunch"),
        ]
        kept = pre_done.filter_reflected_findings(items, min_score=7)
        self.assertEqual([k.summary for k in kept], ["clear bug", "missing check"])
        kept_low = pre_done.filter_reflected_findings(items, min_score=4)
        self.assertEqual(len(kept_low), 4)

    def test_prioritize_diff_hunks_prefers_security_over_lockfile(self) -> None:
        diff = (
            "diff --git a/package-lock.json b/package-lock.json\n" + "+noise\n" * 40
            + "diff --git a/harness/hooks/guard.py b/harness/hooks/guard.py\n+check()\n"
        )
        compressed = pre_done.prioritize_diff_hunks(diff, max_chars=120)
        self.assertIn("harness/hooks/guard.py", compressed)
        self.assertNotIn("package-lock.json", compressed)

    def test_extract_epic_acceptance_and_compliance(self) -> None:
        body = "- [x] Item A\n- [ ] Item B\n"
        self.assertEqual(pre_done.extract_epic_acceptance_items(body), [(True, "Item A"), (False, "Item B")])
        comp_fail = pre_done.build_epic_checklist_compliance(body)
        self.assertFalse(comp_fail["ok"])
        comp_pass = pre_done.build_epic_checklist_compliance(body, {"Item B": True})
        self.assertTrue(comp_pass["ok"])
        self.assertEqual(pre_done.extract_linked_issue_numbers("Closes #1252 and Fixes #1248"), [1248, 1252])
        self.assertEqual(pre_done.route_review_tier("summary"), "weak")
        self.assertEqual(pre_done.route_review_tier("reflection"), "reasoning")
        self.assertEqual(pre_done.route_review_tier("diff"), "default")

    def test_worktree_ops_scoped_disposal_and_acp_quota(self) -> None:
        with _TD() as tmp:
            root = Path(tmp)
            reg = root / "workers.json"
            wt1, wt2 = root / "wt1", root / "wt2"
            wt1.mkdir(); wt2.mkdir()
            sock1 = root / "w1.sock"
            _wt(sock1, "")
            worktree_ops.register_worktree_worker(reg, wt1, pid=999999, socket_path=str(sock1))
            worktree_ops.register_worktree_worker(reg, wt2, pid=999998)
            res = worktree_ops.dispose_worktree_workers(reg, wt1, dry_run=True)
            self.assertEqual(res["disposed_pids"], [999999])
            self.assertEqual(res["siblings_untouched"], 1)
            self.assertIn("multi-root", worktree_ops.check_multiroot_scope([wt1, wt2]) or "")
        self.assertEqual(worktree_ops.classify_acp_error(-32003)["action"], "fallback_paid_tier")
        self.assertFalse(worktree_ops.classify_acp_error(-32003)["consume_two_strike"])
        self.assertIn("DENY_DEPRECATED_ENV_SECRETS", worktree_ops.reject_deprecated_env_secrets("write env_secrets") or "")


if __name__ == "__main__":
    unittest.main()
