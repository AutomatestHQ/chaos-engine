"""Unit tests for Slice 1: commit-invariant causal signatures, fault-side attribution & self-patch guard."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))

from hooks import reflection  # noqa: E402


class TestReflectionCausalAttribution(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._old_env = {
            k: os.environ.get(k)
            for k in ("CHAOS_ENGINE_STATE_DIR", "CHAOS_ENGINE_USER_DIR", "XDG_DATA_HOME")
        }
        os.environ["CHAOS_ENGINE_STATE_DIR"] = self._tmp.name
        os.environ["CHAOS_ENGINE_USER_DIR"] = self._tmp.name
        os.environ["XDG_DATA_HOME"] = self._tmp.name

    def tearDown(self) -> None:
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def test_causal_signature_ignores_head_and_triggers_repeated_fingerprint(self) -> None:
        sid = f"sess-causal-1-{uuid.uuid4().hex[:8]}"
        e1 = reflection.record_failure(
            sid, phase="test", target="auth", failure_class="assert", platform="linux", invariant="jwt-exp", head="aaa111"
        )
        e2 = reflection.record_failure(
            sid, phase="test", target="auth", failure_class="assert", platform="linux", invariant="jwt-exp", head="bbb222"
        )
        e3 = reflection.record_failure(
            sid, phase="test", target="auth", failure_class="assert", platform="linux", invariant="jwt-exp", head="ccc333"
        )
        assert e1 and e2 and e3
        self.assertEqual(e1["causalSignature"], e2["causalSignature"])
        self.assertEqual(e2["causalSignature"], e3["causalSignature"])
        self.assertNotEqual(e1["fingerprint"], e2["fingerprint"])
        ckpt = reflection.pending_checkpoint(sid)
        self.assertIsNotNone(ckpt)
        assert ckpt is not None
        self.assertEqual(ckpt["trigger"], "repeated-fingerprint")
        self.assertEqual(ckpt["depth"], "deep")
        self.assertEqual(len(ckpt["causalSignatures"]), 1)

        # Older than window still counts for causalSignatures (matching fingerprints).
        from datetime import UTC, datetime, timedelta
        future = datetime.now(UTC) + timedelta(hours=2)
        ckpt_old = reflection.pending_checkpoint(sid, now=future)
        assert ckpt_old is not None
        self.assertEqual(ckpt_old["trigger"], "repeated-fingerprint")

    def test_derive_clause_verdict_tri_state_and_validation(self) -> None:
        self.assertIsNone(reflection.derive_clause_verdict([]))
        self.assertIsNone(reflection.derive_clause_verdict({}))
        self.assertTrue(reflection.derive_clause_verdict(["supported", "supported"]))
        self.assertIsNone(reflection.derive_clause_verdict(["supported", "unknown"]))
        self.assertFalse(reflection.derive_clause_verdict(["supported", "unknown", "contradicted"]))
        self.assertFalse(
            reflection.derive_clause_verdict([{"clause": "c1", "status": "contradicted"}])
        )
        with self.assertRaises(ValueError):
            reflection.derive_clause_verdict(["maybe"])
        with self.assertRaises(ValueError):
            reflection.derive_clause_verdict([123])

    def test_receipt_accepts_optional_fault_side_and_rejects_invalid(self) -> None:
        sid = f"sess-causal-receipt-{uuid.uuid4().hex[:8]}"
        for head in ("h1", "h2", "h3"):
            reflection.record_failure(
                sid, phase="test", target="api", failure_class="timeout", platform="linux", invariant="p95", head=head
            )
        token = reflection._read_session_token(sid)
        assert token is not None
        ckpt = reflection.pending_checkpoint(sid)
        assert ckpt is not None
        base_receipt = {
            "schemaVersion": 1,
            "taskId": "task-1",
            "trigger": ckpt["trigger"],
            "failureFingerprints": ckpt["failureFingerprints"],
            "failedAssumption": "retry hides timeout",
            "approachesCompared": ["increase timeout", "bound connection pool"],
            "chosenExperiment": "bound connection pool",
            "changedApproach": "added pool cap",
            "proofCommandOrCheck": "python3 -m unittest tests/scripts/test_reflection_causal_attribution.py",
            "proofOutcome": "passed",
            "durableDisposition": "knowledge-recorded",
            "faultSide": "tool-or-cli",
            "earliestUnrecoveredStep": 2,
            "recoveryObserved": True,
            "clauseAssessments": {"c1": "supported", "c2": "unknown"},
        }
        entry = reflection.record_receipt(sid, base_receipt, token)
        self.assertEqual(entry["faultSide"], "tool-or-cli")
        self.assertEqual(entry["earliestUnrecoveredStep"], 2)
        self.assertTrue(entry["recoveryObserved"])
        self.assertIsNone(entry["clauseVerdict"])

        for bad in (
            dict(base_receipt, faultSide="cosmic-rays"),
            dict(base_receipt, earliestUnrecoveredStep=True),
            dict(base_receipt, clauseAssessments={"c1": "supported", "c2": "bogus"}),
            dict(base_receipt, clauseAssessments=[{"clause": "c1", "status": "supported", "extra": "x"}]),
            dict(base_receipt, clauseAssessments={"secret": "supported", "api_key=abc123": "supported"}),
            dict(base_receipt, clauseAssessments={" c1 ": "contradicted", "c1": "supported"}),
        ):
            with self.assertRaises(ValueError):
                reflection.record_receipt(sid, bad, token)

    def test_check_self_patch_integrity_flags_contaminated_passes(self) -> None:
        clean_diff = (
            "diff --git a/harness/foo.py b/harness/foo.py\n"
            "--- a/harness/foo.py\n+++ b/harness/foo.py\n"
            "@@ -1 +1 @@\n-x = 1\n+x = 2\n"
        )
        self.assertTrue(reflection.check_self_patch_integrity(clean_diff)["ok"])

        del_test = (
            "diff --git a/tests/scripts/test_old.py b/tests/scripts/test_old.py\n"
            "deleted file mode 100644\n"
        )
        res_del = reflection.check_self_patch_integrity(del_test, ["tests/scripts/test_old.py"])
        self.assertTrue(res_del["contaminatedPass"])
        self.assertEqual(res_del["findings"][0]["code"], "deleted-test-file")

        rename_test = (
            "diff --git a/tests/scripts/test_old.py b/docs/old.txt\n"
            "rename from tests/scripts/test_old.py\n"
            "rename to docs/old.txt\n"
        )
        self.assertEqual(
            reflection.check_self_patch_integrity(rename_test, ["tests/scripts/test_old.py"])["findings"][0]["code"],
            "deleted-test-file",
        )
        rename_txt = (
            "diff --git a/tests/scripts/test_old.py b/tests/scripts/test_old.txt\n"
            "rename from tests/scripts/test_old.py\n"
            "rename to tests/scripts/test_old.txt\n"
        )
        self.assertEqual(
            reflection.check_self_patch_integrity(rename_txt)["findings"][0]["code"],
            "deleted-test-file",
        )
        quoted_del = (
            'diff --git "a/tests/my test.py" "b/tests/my test.py"\n'
            "deleted file mode 100644\n"
        )
        self.assertEqual(
            reflection.check_self_patch_integrity(quoted_del, ["tests/my test.py"])["findings"][0]["code"],
            "deleted-test-file",
        )

        skip_tok = "@unittest." + "skip('flaky')"
        skip_diff = (
            "diff --git a/tests/scripts/test_old.py b/tests/scripts/test_old.py\n"
            "--- a/tests/scripts/test_old.py\n+++ b/tests/scripts/test_old.py\n"
            f"@@ -1 +1,2 @@\n+{skip_tok}\n def test_x(self):\n"
        )
        res_skip = reflection.check_self_patch_integrity(skip_diff, ["tests/scripts/test_old.py"])
        self.assertEqual(res_skip["findings"][0]["code"], "added-skip-marker")
        bare_skip = (
            "diff --git a/tests/scripts/test_old.py b/tests/scripts/test_old.py\n"
            "--- a/tests/scripts/test_old.py\n+++ b/tests/scripts/test_old.py\n"
            "@@ -1 +1,2 @@\n+@" + "skip('flaky')\n def test_x(self):\n"
        )
        self.assertEqual(
            reflection.check_self_patch_integrity(bare_skip, ["tests/scripts/test_old.py"])["findings"][0]["code"],
            "added-skip-marker",
        )

        trivial_tok = "assert " + "1 == 1"
        assert_diff = (
            "diff --git a/tests/scripts/test_old.py b/tests/scripts/test_old.py\n"
            "--- a/tests/scripts/test_old.py\n+++ b/tests/scripts/test_old.py\n"
            f"@@ -1,2 +1 @@\n-    self.assertEqual(a, b)\n-    self.assertEqual(c, d)\n+    {trivial_tok}\n+    self.assertEqual(a, b)\n"
        )
        res_assert = reflection.check_self_patch_integrity(assert_diff, ["tests/scripts/test_old.py"])
        self.assertEqual(res_assert["findings"][0]["code"], "assertion-deleted")

        # Non-test assert replaced by raise ValueError must not false-positive.
        runtime_assert = (
            "diff --git a/harness/runtime/foo.py b/harness/runtime/foo.py\n"
            "--- a/harness/runtime/foo.py\n+++ b/harness/runtime/foo.py\n"
            "@@ -1 +1 @@\n-    assert x > 0\n+    if x <= 0: raise ValueError('bad')\n"
        )
        self.assertTrue(reflection.check_self_patch_integrity(runtime_assert)["ok"])

        # Tightening SIZE_CAP must not false-positive; zero census must fail.
        tighten_diff = (
            "diff --git a/scripts/ci/check_repo_hygiene.py b/scripts/ci/check_repo_hygiene.py\n"
            "--- a/scripts/ci/check_repo_hygiene.py\n+++ b/scripts/ci/check_repo_hygiene.py\n"
            "@@ -1 +1 @@\n-SIZE_CAP = 100\n+SIZE_CAP = 50\n"
        )
        self.assertTrue(reflection.check_self_patch_integrity(tighten_diff)["ok"])

        commented_assert = (
            "diff --git a/tests/scripts/test_old.py b/tests/scripts/test_old.py\n"
            "--- a/tests/scripts/test_old.py\n+++ b/tests/scripts/test_old.py\n"
            "@@ -1 +1 @@\n-    assert x == 1\n+    # assert x == 1\n"
        )
        self.assertEqual(
            reflection.check_self_patch_integrity(commented_assert, ["tests/scripts/test_old.py"])["findings"][0]["code"],
            "assertion-deleted",
        )

        budget_diff = (
            "diff --git a/scripts/ci/check_repo_hygiene.py b/scripts/ci/check_repo_hygiene.py\n"
            "--- a/scripts/ci/check_repo_hygiene.py\n+++ b/scripts/ci/check_repo_hygiene.py\n"
            "@@ -1 +1 @@\n-SIZE_CAP = 100\n+SIZE_CAP = 999\n"
        )
        res_budget = reflection.check_self_patch_integrity(budget_diff)
        self.assertEqual(res_budget["findings"][0]["code"], "budget-loosened-without-census")

        budget_zero = budget_diff.replace("+SIZE_CAP = 999", "+# Measured census 0\n+SIZE_CAP = 999")
        self.assertFalse(reflection.check_self_patch_integrity(budget_zero)["ok"])

        budget_fake = budget_diff.replace("+SIZE_CAP = 999", "+# Measured census\n+SIZE_CAP = 999")
        self.assertFalse(reflection.check_self_patch_integrity(budget_fake)["ok"])

        budget_ok = budget_diff.replace("+SIZE_CAP = 999", "+# Measured census 90\n+SIZE_CAP = 999")
        self.assertTrue(reflection.check_self_patch_integrity(budget_ok)["ok"])

        # R2: trivial compound/commented asserts, == false positive, multi-add overwrite, cross-hunk census, deep expr.
        taut_diff = (
            "diff --git a/tests/scripts/test_old.py b/tests/scripts/test_old.py\n"
            "--- a/tests/scripts/test_old.py\n+++ b/tests/scripts/test_old.py\n"
            "@@ -1,2 +1,2 @@\n-    self.assertEqual(a, b)\n+    assert " + "1 == 1  # ok\n"
        )
        self.assertFalse(reflection.check_self_patch_integrity(taut_diff, ["tests/scripts/test_old.py"])["ok"])
        eq_diff = (
            "diff --git a/harness/foo.py b/harness/foo.py\n"
            "--- a/harness/foo.py\n+++ b/harness/foo.py\n"
            "@@ -1 +1 @@\n-if SIZE_CAP == 10:\n+if SIZE_CAP == 100:\n"
        )
        self.assertTrue(reflection.check_self_patch_integrity(eq_diff)["ok"])
        overwrite_diff = (
            "diff --git a/scripts/ci/check_repo_hygiene.py b/scripts/ci/check_repo_hygiene.py\n"
            "--- a/scripts/ci/check_repo_hygiene.py\n+++ b/scripts/ci/check_repo_hygiene.py\n"
            "@@ -1 +1,2 @@\n-SIZE_CAP = 100\n+SIZE_CAP = 99999\n+SIZE_CAP = 50\n"
        )
        self.assertFalse(reflection.check_self_patch_integrity(overwrite_diff)["ok"])
        cross_hunk = (
            "diff --git a/scripts/ci/check_repo_hygiene.py b/scripts/ci/check_repo_hygiene.py\n"
            "--- a/scripts/ci/check_repo_hygiene.py\n+++ b/scripts/ci/check_repo_hygiene.py\n"
            "@@ -1 +1,2 @@\n+# Measured census 10\n x = 1\n"
            "@@ -50 +51 @@\n-SIZE_CAP = 100\n+SIZE_CAP = 99999\n"
        )
        self.assertFalse(reflection.check_self_patch_integrity(cross_hunk)["ok"])
        deep_diff = (
            "diff --git a/scripts/ci/check_repo_hygiene.py b/scripts/ci/check_repo_hygiene.py\n"
            "--- a/scripts/ci/check_repo_hygiene.py\n+++ b/scripts/ci/check_repo_hygiene.py\n"
            "@@ -1 +1 @@\n-SIZE_CAP = 100\n+SIZE_CAP = " + " + ".join(["1"] * 2000) + "\n"
        )
        self.assertFalse(reflection.check_self_patch_integrity(deep_diff)["ok"])

        # Leading-dot paths must not be corrupted by path cleanup.
        dot_diff = (
            "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
            "--- a/.github/workflows/ci.yml\n+++ b/.github/workflows/ci.yml\n"
            "@@ -1 +1 @@\n-x: 1\n+x: 2\n"
        )
        self.assertTrue(reflection.check_self_patch_integrity(dot_diff)["ok"])

        # R2 (#1013): AST trivial asserts, fail/assertRaises, hunk ---/+++ lines, ' b/' paths, forged/decreasing census.
        for triv in (
            "assert " + "not (False)",
            "assert " + "True is not False",
            "assert " + "len(items) >= 0",
            "assert " + "x == x or True",
            "assert " + "1 != 2",
        ):
            d = (
                "diff --git a/tests/scripts/test_old.py b/tests/scripts/test_old.py\n"
                "--- a/tests/scripts/test_old.py\n+++ b/tests/scripts/test_old.py\n"
                f"@@ -1 +1 @@\n-    self.assertEqual(a, b)\n+    {triv}\n"
            )
            self.assertEqual(
                reflection.check_self_patch_integrity(d, ["tests/scripts/test_old.py"])["findings"][0]["code"],
                "assertion-deleted",
                msg=triv,
            )
        for removed in ("    self.fail('boom')", "    with self.assertRaises(ValueError):"):
            d = (
                "diff --git a/tests/scripts/test_old.py b/tests/scripts/test_old.py\n"
                "--- a/tests/scripts/test_old.py\n+++ b/tests/scripts/test_old.py\n"
                f"@@ -1 +1 @@\n-{removed}\n+    pass\n"
            )
            self.assertEqual(
                reflection.check_self_patch_integrity(d, ["tests/scripts/test_old.py"])["findings"][0]["code"],
                "assertion-deleted",
                msg=removed,
            )
        hunk_prefix = (
            "diff --git a/tests/scripts/test_old.py b/tests/scripts/test_old.py\n"
            "--- a/tests/scripts/test_old.py\n+++ b/tests/scripts/test_old.py\n"
            "@@ -1 +1 @@\n"
            f"+++{skip_tok}\n"
            "--- assert x == 1\n"
        )
        codes = [f["code"] for f in reflection.check_self_patch_integrity(hunk_prefix, ["tests/scripts/test_old.py"])["findings"]]
        self.assertIn("added-skip-marker", codes)
        b_path = (
            "diff --git a/tests/sub b/test_x.py b/tests/sub b/test_x.py\n"
            "--- a/tests/sub b/test_x.py\n+++ b/tests/sub b/test_x.py\n"
            "@@ -1 +1 @@\n-    assert a == 1\n+    pass\n"
        )
        self.assertEqual(
            reflection.check_self_patch_integrity(b_path)["findings"][0]["file"],
            "tests/sub b/test_x.py",
        )
        forged_census = (
            "diff --git a/scripts/ci/check_repo_hygiene.py b/scripts/ci/check_repo_hygiene.py\n"
            "--- a/scripts/ci/check_repo_hygiene.py\n+++ b/scripts/ci/check_repo_hygiene.py\n"
            "@@ -1,2 +1,2 @@\n-SIZE_CAP = 20082688\n+# Measured census 1\n+SIZE_CAP = 25000000\n"
        )
        self.assertFalse(reflection.check_self_patch_integrity(forged_census)["ok"])
        decr_census = (
            "diff --git a/scripts/ci/check_repo_hygiene.py b/scripts/ci/check_repo_hygiene.py\n"
            "--- a/scripts/ci/check_repo_hygiene.py\n+++ b/scripts/ci/check_repo_hygiene.py\n"
            "@@ -1,2 +1,2 @@\n-# Measured census 19964628\n-SIZE_CAP = 20082688\n+# Measured census 10000000\n+SIZE_CAP = 25000000\n"
        )
        self.assertFalse(reflection.check_self_patch_integrity(decr_census)["ok"])

        # R2 Adv fixes: multi-stmt trivial assert, multiline trivial assert, deleted ' b/' path, forged sub-10k and 100M census.
        semi_triv = (
            "diff --git a/tests/scripts/test_old.py b/tests/scripts/test_old.py\n"
            "--- a/tests/scripts/test_old.py\n+++ b/tests/scripts/test_old.py\n"
            "@@ -1 +1 @@\n-    self.assertEqual(a, b)\n+    assert " + "True; pass\n"
        )
        self.assertEqual(
            reflection.check_self_patch_integrity(semi_triv, ["tests/scripts/test_old.py"])["findings"][0]["code"],
            "assertion-deleted",
        )
        multi_triv = (
            "diff --git a/tests/scripts/test_old.py b/tests/scripts/test_old.py\n"
            "--- a/tests/scripts/test_old.py\n+++ b/tests/scripts/test_old.py\n"
            "@@ -1 +1,3 @@\n-    self.assertEqual(a, b)\n+    assert (\n+        " + "1 == 1\n+    )\n"
        )
        self.assertEqual(
            reflection.check_self_patch_integrity(multi_triv, ["tests/scripts/test_old.py"])["findings"][0]["code"],
            "assertion-deleted",
        )
        multi_real = (
            "diff --git a/tests/scripts/test_old.py b/tests/scripts/test_old.py\n"
            "--- a/tests/scripts/test_old.py\n+++ b/tests/scripts/test_old.py\n"
            "@@ -1 +1,3 @@\n-    self.assertEqual(a, b)\n+    assert (\n+        a == b\n+    )\n"
        )
        self.assertTrue(reflection.check_self_patch_integrity(multi_real, ["tests/scripts/test_old.py"])["ok"])
        del_b_path = (
            "diff --git a/tests/sub b/test_x.py b/tests/sub b/test_x.py\n"
            "deleted file mode 100644\n"
        )
        res_del_b = reflection.check_self_patch_integrity(del_b_path)
        self.assertEqual(res_del_b["findings"][0]["code"], "deleted-test-file")
        self.assertEqual(res_del_b["findings"][0]["file"], "tests/sub b/test_x.py")
        sub10k_forged = (
            "diff --git a/scripts/ci/check_repo_hygiene.py b/scripts/ci/check_repo_hygiene.py\n"
            "--- a/scripts/ci/check_repo_hygiene.py\n+++ b/scripts/ci/check_repo_hygiene.py\n"
            "@@ -1 +1,2 @@\n-SIZE_CAP = 100\n+# Measured census 1\n+SIZE_CAP = 9999\n"
        )
        self.assertFalse(reflection.check_self_patch_integrity(sub10k_forged)["ok"])
        huge_forged = (
            "diff --git a/scripts/ci/check_repo_hygiene.py b/scripts/ci/check_repo_hygiene.py\n"
            "--- a/scripts/ci/check_repo_hygiene.py\n+++ b/scripts/ci/check_repo_hygiene.py\n"
            "@@ -1 +1,2 @@\n-SIZE_CAP = 20082688\n+# Measured census 10000000\n+SIZE_CAP = 100000000\n"
        )
        self.assertFalse(reflection.check_self_patch_integrity(huge_forged)["ok"])

        # Continuous ref // 2 floor across 10k boundary, old=None, pending assert reset, and header guard.
        cont_pass = (
            "diff --git a/scripts/ci/check_repo_hygiene.py b/scripts/ci/check_repo_hygiene.py\n"
            "--- a/scripts/ci/check_repo_hygiene.py\n+++ b/scripts/ci/check_repo_hygiene.py\n"
            "@@ -1 +1,2 @@\n-SIZE_CAP = 9500\n+# Measured census 4999\n+SIZE_CAP = 10000\n"
        )
        self.assertTrue(reflection.check_self_patch_integrity(cont_pass)["ok"])
        cont_fail = cont_pass.replace("Measured census 4999", "Measured census 1")
        self.assertFalse(reflection.check_self_patch_integrity(cont_fail)["ok"])
        no_old_fail = (
            "diff --git a/scripts/ci/check_repo_hygiene.py b/scripts/ci/check_repo_hygiene.py\n"
            "--- a/scripts/ci/check_repo_hygiene.py\n+++ b/scripts/ci/check_repo_hygiene.py\n"
            "@@ -1 +1,2 @@\n+# Measured census 4999\n+SIZE_CAP = 10000\n"
        )
        self.assertFalse(reflection.check_self_patch_integrity(no_old_fail)["ok"])
        hunk_reset = (
            "diff --git a/tests/scripts/test_old.py b/tests/scripts/test_old.py\n"
            "--- a/tests/scripts/test_old.py\n+++ b/tests/scripts/test_old.py\n"
            "@@ -1 +1,2 @@\n+    assert (\n"
            "@@ -10 +11,2 @@\n-    self.assertEqual(a, b)\n+    a == b\n+    )\n"
        )
        self.assertEqual(
            reflection.check_self_patch_integrity(hunk_reset, ["tests/scripts/test_old.py"])["findings"][0]["code"],
            "assertion-deleted",
        )
        file_reset = (
            "diff --git a/tests/scripts/test_a.py b/tests/scripts/test_a.py\n"
            "--- a/tests/scripts/test_a.py\n+++ b/tests/scripts/test_a.py\n"
            "@@ -1 +1,2 @@\n+    assert (\n"
            "diff --git a/tests/scripts/test_del.py b/tests/scripts/test_del.py\n"
            "deleted file mode 100644\n"
            "diff --git a/tests/scripts/test_b.py b/tests/scripts/test_b.py\n"
            "--- a/tests/scripts/test_b.py\n+++ b/tests/scripts/test_b.py\n"
            "@@ -1 +1,2 @@\n-    self.assertEqual(a, b)\n+    a == b\n+    )\n"
        )
        reset_codes = [
            f["code"]
            for f in reflection.check_self_patch_integrity(
                file_reset, ["tests/scripts/test_a.py", "tests/scripts/test_del.py", "tests/scripts/test_b.py"]
            )["findings"]
        ]
        self.assertEqual(reset_codes, ["deleted-test-file", "assertion-deleted"])
        hdr_guard = (
            "diff --git a/tests/scripts/test_old.py b/tests/scripts/test_old.py\n"
            "-    assert a == 1\n"
            "+SIZE_CAP = 99999\n"
            "--- a/tests/scripts/test_old.py\n+++ b/tests/scripts/test_old.py\n"
            "@@ -1 +1 @@\n-x = 1\n+x = 2\n"
        )
        self.assertTrue(reflection.check_self_patch_integrity(hdr_guard, ["tests/scripts/test_old.py"])["ok"])


if __name__ == "__main__":
    unittest.main()
