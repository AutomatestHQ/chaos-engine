"""Unit tests for addons/longlive-wave-preflight/scripts/wave_preflight_governor.py."""
from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
import sys
import unittest

_MOD_PATH = (
    Path(__file__).resolve().parents[1]
    / "addons"
    / "longlive-wave-preflight"
    / "scripts"
    / "wave_preflight_governor.py"
)
_SPEC = importlib.util.spec_from_file_location("wave_preflight_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
gov = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = gov
_SPEC.loader.exec_module(gov)


class TestWavePreflightGovernor(unittest.TestCase):
    def _base_inner_task(self) -> dict:
        return {
            "batch_timeout_ms": 180_000,
            "stop_bg_on_complete": True,
            "target_nickname": "rog",
            "steps": [
                {
                    "cmd": "github.issue_batch",
                    "owner": "AutomatestHQ",
                    "repo": "chaos-engine",
                    "operations": [
                        {
                            "op": "upload_patch",
                            "upload_path": "file:///tmp/llv_e2/12-LLV-CE-E2.patch",
                        }
                    ],
                }
            ],
        }

    def test_preflight_accepts_valid_isolated_envelope(self) -> None:
        res = gov.audit_wave_envelope_preflight(
            {"session_id": "sess-1", "campaign_id": "camp-1"},
            self._base_inner_task(),
            envelope_bytes=42_000,
            seen_pairs=[("sess-0", "camp-0")],
        )
        self.assertTrue(res.ok, res.errors)
        self.assertEqual(res.metrics["github_batch_steps"], 1)
        self.assertEqual(res.metrics["file_uri_uploads"], 1)

    def test_preflight_rejects_session_reuse_and_inner_forbidden_keys(self) -> None:
        task = self._base_inner_task()
        task["session\u200b_id"] = "sess-bad"
        task["steps"][0]["task_id"] = "task-bad"
        res = gov.audit_wave_envelope_preflight(
            {"session_id": "sess-1", "campaign_id": "camp-2"},
            task,
            envelope_bytes=2_100_000,
            seen_pairs=[("sess-1", "camp-1")],
        )
        self.assertFalse(res.ok)
        joined = "|".join(res.errors)
        self.assertIn("SESSION_REUSED_ACROSS_CAMPAIGNS", joined)
        self.assertIn("FORBIDDEN_INNER_KEY", joined)
        self.assertIn("ENVELOPE_BYTES_OUT_OF_BUDGET", joined)

    def test_preflight_enforces_timeout_and_command_scoped_isolation(self) -> None:
        task = self._base_inner_task()
        task["batch_timeout_ms"] = 300_001
        task["steps"][0]["capability"] = "3d_mesh_gen"
        task["steps"][0]["operations"][0]["upload_path"] = "/tmp/raw.patch"
        res = gov.audit_wave_envelope_preflight(
            {"session_id": "sess-2", "campaign_id": "camp-2"},
            task,
            envelope_bytes=10_000,
        )
        self.assertFalse(res.ok)
        joined = "|".join(res.errors)
        self.assertIn("BATCH_TIMEOUT_EXCEEDED", joined)
        self.assertIn("COMMAND_SCOPE_LEAK", joined)
        self.assertIn("UPLOAD_NOT_FILE_URI", joined)

        trav_task = self._base_inner_task()
        trav_task["steps"][0]["operations"][0]["upload_path"] = "file:///tmp/../etc/passwd"
        trav = gov.audit_wave_envelope_preflight(
            {"session_id": "sess-2b", "campaign_id": "camp-2b"},
            trav_task,
            envelope_bytes=10_000,
        )
        self.assertFalse(trav.ok)
        self.assertTrue(any("UPLOAD_NOT_FILE_URI" in e for e in trav.errors))
        for bad_uri in (
            "file:///tmp/%2e%2e/etc/passwd",
            "file:///tmp/%25252e%25252e/etc/hosts",
            "file:///tmp/a%00b",
            "file:///tmp/ok.patch?x=1",
            "file:///tmp/ok.patch?",
            "file:///tmp/ok.patch#",
            "file:////evil.com/share/x",
            "file:///\\evil.com\\share\\x",
        ):
            t2 = self._base_inner_task()
            t2["steps"][0]["operations"][0]["upload_path"] = bad_uri
            r2 = gov.audit_wave_envelope_preflight({"session_id": "s2c", "campaign_id": "c2c"}, t2, envelope_bytes=10_000)
            self.assertFalse(r2.ok, bad_uri)
        # Case/invisible cmd/session bypasses
        t3 = self._base_inner_task()
        t3["steps"][0]["cmd"] = "GITHUB.ISSUE_BATCH"
        t3["steps"][0]["capability"] = "3d_mesh_gen"
        r3 = gov.audit_wave_envelope_preflight({"session_id": "sess\u200b-1", "campaign_id": "camp-9"}, t3, envelope_bytes=10_000, seen_pairs=[("sess-1", "camp-1")])
        self.assertFalse(r3.ok)
        self.assertIn("SESSION_REUSED_ACROSS_CAMPAIGNS:sess-1", r3.errors)
        self.assertTrue(any("COMMAND_SCOPE_LEAK" in e for e in r3.errors))
        ctrl_otp = gov.audit_receipt_redaction_integrity("x", "otp: 482\x07910")
        self.assertFalse(ctrl_otp.ok)
        self.assertIn("UNSCRUBBED_OTP", ctrl_otp.errors)

    def test_preflight_flags_inline_base64_and_exec_deny_marker(self) -> None:
        task = self._base_inner_task()
        task["steps"][0]["operations"][0]["payload"] = "data:application/octet-stream;base64," + ("A" * 160)
        task["steps"].append({"cmd": "tts_voice", "model": "restricted-sample"})
        res = gov.audit_wave_envelope_preflight(
            {"session_id": "sess-3", "campaign_id": "camp-3"},
            task,
            envelope_bytes=20_000,
            deny_markers=("restricted-sample",),
        )
        self.assertFalse(res.ok)
        joined = "|".join(res.errors)
        self.assertIn("INLINE_LLM_BASE64_UPLOAD", joined)
        self.assertIn("EXEC_STEP_DENY_MARKER", joined)

    def test_redaction_integrity_preserves_artifacts_and_scrubs_secrets(self) -> None:
        sha40 = "4a3a58175ddbc9cbba6bed68ed62d99044f9ed04"
        sha64 = "86504fba99cd2fea7c9de8df010b6855d9d9ed089351573ca7ebb0a499477db8"
        original = (
            f"sha40={sha40} sha64={sha64} "
            "backup-llv-issue-1527-1798761600.json "
            "<code>12-LLV-CE-E2.patch</code> (8192 B) "
            "pan=4532-0151-1283-0366 otp: 482910"
        )
        scrubbed = (
            f"sha40={sha40} sha64={sha64} "
            "backup-llv-issue-1527-1798761600.json "
            "<code>12-LLV-CE-E2.patch</code> (8192 B) "
            "pan=[REDACTED_PAN] otp: [REDACTED_OTP]"
        )
        res = gov.audit_receipt_redaction_integrity(
            original,
            scrubbed,
            expected_digests=(sha40, sha64),
        )
        self.assertTrue(res.ok, res.errors)
        bad = gov.audit_receipt_redaction_integrity(
            original,
            original.replace(sha40, "[REDACTED_PAN]"),
            expected_digests=(sha40, sha64),
        )
        self.assertFalse(bad.ok)
        joined = "|".join(bad.errors)
        self.assertIn("DIGEST_CORRUPTED", joined)
        self.assertIn("UNSCRUBBED_LUHN_PAN", joined)
        self.assertIn("UNSCRUBBED_OTP", joined)
        zw_otp = gov.audit_receipt_redaction_integrity("x", "otp: 482\u200b910")
        self.assertFalse(zw_otp.ok)
        self.assertIn("UNSCRUBBED_OTP", zw_otp.errors)

    def test_epic_hygiene_checks_and_triple_format_sha(self) -> None:
        raw_patch = b"diff --git a/x b/x\n"
        digest = hashlib.sha256(raw_patch).hexdigest()
        ok_res = gov.audit_wave_epic_hygiene(
            "Clean epic body",
            raw_patch_bytes=raw_patch,
            inline_diff_sha256=digest,
            b64_archive_patch_sha256=digest,
        )
        self.assertTrue(ok_res.ok, ok_res.errors)

        bad_res = gov.audit_wave_epic_hygiene(
            "Bad " + chr(0x2014) + " body\x00 #" + "005596",
            raw_patch_bytes=raw_patch,
            inline_diff_sha256="0" * 64,
            b64_archive_patch_sha256="1" * 64,
            max_chars=10,
        )
        self.assertFalse(bad_res.ok)
        joined = "|".join(bad_res.errors)
        self.assertIn("BODY_EXCEEDS_MAX_CHARS", joined)
        self.assertIn("FORBIDDEN_CONTROL_CHAR", joined)
        self.assertIn("FORBIDDEN_EM_DASH_COUNT", joined)
        self.assertIn("FORBIDDEN_COLOR_HEX_COUNT", joined)
        self.assertIn("INLINE_DIFF_SHA256_MISMATCH", joined)
        self.assertIn("BASE64_ARCHIVE_SHA256_MISMATCH", joined)


if __name__ == "__main__":
    unittest.main()
