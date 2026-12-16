"""Issue 306: opt-in sticky plan comment. Fake gh, no network."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402
sys.path.insert(0, str(runtime_root(ROOT)))

import plan_sticky  # noqa: E402


class Result:
    def __init__(self, code: int, out: str = "", err: str = "") -> None:
        self.returncode = code
        self.stdout = out
        self.stderr = err


class FakeGh:
    def __init__(self, *, authed: bool = True) -> None:
        self.authed = authed
        self.calls: list[list[str]] = []
        self.comments: list[dict] = []
        self.next_id = 7

    def __call__(self, argv: list[str], cwd: Path) -> Result:
        self.calls.append(list(argv))
        if not self.authed:
            return Result(1, "", "auth")
        if argv[:3] == ["gh", "repo", "view"]:
            return Result(0, "ShaftHQ/chaos-engine\n")
        if "--paginate" in argv:
            return Result(0, json.dumps(self.comments))
        body = argv[-1].split("=", 1)[1]
        if "POST" in argv:
            self.next_id += 1
            self.comments.append({"id": self.next_id, "body": body})
            return Result(0, json.dumps({"id": self.next_id}))
        if "PATCH" in argv:
            self.comments[0]["body"] = body
            return Result(0, json.dumps({"id": self.comments[0]["id"]}))
        return Result(1, "", "unexpected")


def _plan(goal: str = "Open the gate") -> dict:
    return {"schema": "ce-plan/v1", "task": "demo", "goal": goal, "revision": 1, "steps": [{"id": "s1", "title": "Open the gate", "status": "pending", "evidence": [{"kind": "pr", "ref": "#12"}], }], }


class PlanStickyTests(unittest.TestCase):
    def test_default_is_off_and_posts_nothing(self) -> None:
        fake = FakeGh()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertFalse(plan_sticky.sticky_enabled(root))
            result = plan_sticky.publish(_plan(), root=root, runner=fake, now=1, enabled=False)
        self.assertEqual("disabled", result["status"])
        self.assertEqual([], fake.calls)

    def test_one_comment_is_edited_in_place(self) -> None:
        fake = FakeGh()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            created = plan_sticky.publish(_plan(), root=root, runner=fake, now=1000, enabled=True)
            updated = plan_sticky.publish(_plan("Open the gate again"), root=root, runner=fake, now=1061, enabled=True, )
        self.assertEqual("created", created["status"])
        self.assertEqual("updated", updated["status"])
        self.assertEqual(1, len(fake.comments))
        body = fake.comments[0]["body"]
        self.assertEqual(1, body.count("<!-- ce-plan:demo -->"))
        self.assertIn("Open the gate again", body)
        self.assertIn("```mermaid", body)
        self.assertIn("- [ ] Open the gate", body)
        self.assertTrue(any("PATCH" in call for call in fake.calls))
        self.assertEqual(1, sum("POST" in call for call in fake.calls))

    def test_rate_limit_skips_gh(self) -> None:
        fake = FakeGh()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            plan_sticky.publish(_plan(), root=root, runner=fake, now=1000, enabled=True)
            calls = len(fake.calls)
            limited = plan_sticky.publish(_plan("later"), root=root, runner=fake, now=1010, enabled=True)
        self.assertEqual("rate-limited", limited["status"])
        self.assertEqual(calls, len(fake.calls))
        self.assertNotIn("later", fake.comments[0]["body"])

    def test_scrub_removes_secret_client_and_price(self) -> None:
        fake = FakeGh()
        goal = "use " + "api_" + "key = " + "Abcdefgh" + "12345678" + " for AcmeCorp at $42.00"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            plan_sticky.publish(_plan(goal), root=root, runner=fake, now=1000, enabled=True, denylist=("AcmeCorp",), )
        body = fake.comments[0]["body"]
        self.assertNotIn("Abcdefgh12345678", body)
        self.assertNotIn("AcmeCorp", body)
        self.assertNotIn("$42.00", body)
        self.assertIn("[redacted]", body)

    def test_unauthenticated_gh_warns_once(self) -> None:
        fake = FakeGh(authed=False)
        with tempfile.TemporaryDirectory() as temporary:
            result = plan_sticky.publish(_plan(), root=Path(temporary), runner=fake, now=1000, enabled=True, )
        self.assertEqual("skipped", result["status"])
        self.assertIn("not authenticated", result["warning"])
        self.assertEqual([], fake.comments)


if __name__ == "__main__":
    unittest.main()
