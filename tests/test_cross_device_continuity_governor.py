# SPDX-License-Identifier: MIT
"""Unit tests for cross_device_continuity_governor.py."""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
import sys
import unittest


MODULE_PATH = (
    Path(__file__).resolve().parent.parent
    / "addons"
    / "chaos-control-playbooks"
    / "scripts"
    / "cross_device_continuity_governor.py"
)
SPEC = importlib.util.spec_from_file_location("cross_device_continuity_governor", MODULE_PATH)
assert SPEC and SPEC.loader
MOD = importlib.util.module_from_spec(SPEC)
sys.modules["cross_device_continuity_governor"] = MOD
SPEC.loader.exec_module(MOD)


class TestCrossDeviceContinuityGovernor(unittest.TestCase):
    def test_provenance_firewall_gpl_and_mpl_clean_room(self) -> None:
        gpl = MOD.audit_nectarlink_provenance(
            component="nectarlink-mcp",
            declared_spdx="GPL-3.0-or-later",
            telemetry_daily_count_on=False,
            installer_signed=True,
        )
        self.assertTrue(gpl.ok)
        self.assertEqual(gpl.spdx_tier, "GPL-3.0-or-later")
        self.assertTrue(gpl.clean_room_only)
        self.assertFalse(gpl.allow_direct_copy)
        self.assertFalse(gpl.allow_direct_link)

        mpl = MOD.audit_nectarlink_provenance(
            component="nectarlink-protocol",
            declared_spdx="MPL-2.0",
            telemetry_daily_count_on=True,
            installer_signed=False,
        )
        self.assertFalse(mpl.ok)
        self.assertEqual(mpl.spdx_tier, "MPL-2.0")
        self.assertIn("OPT_OUT_TELEMETRY_PING_FORBIDDEN", mpl.violations)
        self.assertIn("UNSIGNED_INSTALLER_ESCALATION_FORBIDDEN", mpl.violations)

        # Reject spoofed declaration on normalized subpaths, LGPL/composite/fake substrings, and AGPL
        for comp, bad_decl in (
            ("nectarlink-mcp", "MIT"),
            ("./desktop/app.py", "MPL-2.0"),
            ("upstream/desktop/app.py", "MPL-2.0"),
            ("nectarlink-protocol/src/lib.rs", "MIT"),
        ):
            spoof = MOD.audit_nectarlink_provenance(comp, bad_decl, False, True)
            self.assertFalse(spoof.ok, comp)
            self.assertIn("SPDX_DECLARATION_MISMATCH", spoof.violations, comp)
            self.assertFalse(spoof.allow_direct_copy)
            self.assertFalse(spoof.allow_direct_link)

        for bad_spdx in ("AGPL-3.0-only", "LGPL-3.0-only", "MIT OR GPL-3.0", "FAKE-MPL-2.0"):
            res = MOD.audit_nectarlink_provenance("external-sync", bad_spdx, False, True)
            self.assertFalse(res.ok, bad_spdx)
            self.assertEqual(res.spdx_tier, "UNKNOWN", bad_spdx)
            self.assertIn("UNDECLARED_OR_UNKNOWN_SPDX_TIER", res.violations)

        truthy_spoof = MOD.audit_nectarlink_provenance(
            component="nectarlink-cli",
            declared_spdx="gpl-3.0-only",
            telemetry_daily_count_on="false",  # type: ignore[arg-type]
            installer_signed="yes",  # type: ignore[arg-type]
        )
        self.assertFalse(truthy_spoof.ok)
        self.assertIn("OPT_OUT_TELEMETRY_PING_FORBIDDEN", truthy_spoof.violations)
        self.assertIn("UNSIGNED_INSTALLER_ESCALATION_FORBIDDEN", truthy_spoof.violations)

        bad_types = MOD.audit_nectarlink_provenance(123, None, False, True)  # type: ignore[arg-type]
        self.assertFalse(bad_types.ok)
        self.assertIn("INVALID_PROVENANCE_INPUT", bad_types.violations)

    def test_capability_matrix_relay_storage_and_power_tier(self) -> None:
        self.assertEqual(len(MOD.PEER_TOGGLE_KEYS), 27)
        self.assertEqual(len(MOD.POWER_TIERS), 3)

        toggles = {
            "clipboard_receive": True,
            "remote_files_browse": True,
            "virtual_display": True,
            "remote_input": True,
        }
        res = MOD.negotiate_capability_matrix(
            hello_caps=["clipboard.v1", "storage"],
            peer_toggles=toggles,
            power_tier="Standard",
            android_sdk=30,
            connection_path="relay",
            remote_files_enabled=False,
        )
        self.assertTrue(res.ok)
        self.assertIn("clipboard_receive", res.enabled_local_toggles)
        self.assertIn("remote_files_browse", res.blocked_capabilities)
        self.assertIn("virtual_display", res.blocked_capabilities)
        self.assertIn("remote_input", res.blocked_capabilities)
        self.assertIn("storage", res.blocked_capabilities)
        self.assertIn("remote_files_browse", res.enablement_remedies)

        # Wire-cap power tier + hyphen/multi-segment version normalization + untrusted path
        wire_gates = MOD.negotiate_capability_matrix(
            hello_caps=[
                "remote_input",
                "virtual-display",
                "virtual_display.v2.0",
                "run_commands",
                "sms_send",
                "storage-v1",
                "storage.v1.beta",
                "remote-files",
                "remote_files_browse",
                "remote_files_write",
            ],
            peer_toggles={},
            power_tier="Standard",
            android_sdk=34,
            connection_path="relay",
            remote_files_enabled="yes",  # type: ignore[arg-type]
        )
        self.assertTrue(wire_gates.ok)
        self.assertEqual(wire_gates.negotiated_wire_caps, ())
        for cap in (
            "remote_input",
            "virtual-display",
            "virtual_display.v2.0",
            "run_commands",
            "sms_send",
            "storage-v1",
            "storage.v1.beta",
            "remote-files",
            "remote_files_browse",
            "remote_files_write",
        ):
            self.assertIn(cap, wire_gates.blocked_capabilities)

        relay_opt_in = MOD.negotiate_capability_matrix(
            hello_caps=["storage.v1"],
            peer_toggles={"remote_files_browse": True},
            power_tier="Standard",
            android_sdk=34,
            connection_path="relay",
            remote_files_enabled=True,
        )
        self.assertTrue(relay_opt_in.ok)
        self.assertIn("storage.v1", relay_opt_in.negotiated_wire_caps)
        self.assertIn("remote_files_browse", relay_opt_in.enabled_local_toggles)

        for untrusted in ("relay-v2", "turn", "wan", ""):
            untrusted_res = MOD.negotiate_capability_matrix(
                hello_caps=["storage"],
                peer_toggles={"remote_files_browse": True},
                power_tier="Elevated",
                android_sdk=34,
                connection_path=untrusted,
                remote_files_enabled=False,
            )
            self.assertFalse(untrusted_res.ok, untrusted)
            self.assertIn("UNKNOWN_CONNECTION_PATH", untrusted_res.violations)
            self.assertIn("storage", untrusted_res.blocked_capabilities)
            self.assertIn("remote_files_browse", untrusted_res.blocked_capabilities)

    def test_capability_matrix_rejects_bad_tokens_and_overflow(self) -> None:
        ok_256 = MOD.negotiate_capability_matrix(
            hello_caps=[f"cap.{i}" for i in range(256)],
            peer_toggles={},
            power_tier="Elevated",
            android_sdk=34,
            connection_path="lan",
            remote_files_enabled=True,
        )
        self.assertTrue(ok_256.ok)

        caps = [f"cap.{i}" for i in range(257)]
        res = MOD.negotiate_capability_matrix(
            hello_caps=caps,
            peer_toggles={"not_a_real_toggle": True},
            power_tier="Elevated",
            android_sdk=34,
            connection_path="lan",
            remote_files_enabled=True,
        )
        self.assertFalse(res.ok)
        self.assertIn("CAPABILITY_ENTRY_LIMIT_EXCEEDED", res.violations)
        self.assertIn("UNKNOWN_PEER_TOGGLE:not_a_real_toggle", res.violations)

        for sep_cap in (
            "storage.v1.",
            "storage..v1",
            "remote_files..write",
            "virtual_display.",
            "remote_input-",
            "run_commands.",
            ".storage",
            "a" * 65,
        ):
            sep_res = MOD.negotiate_capability_matrix(
                hello_caps=[sep_cap],
                peer_toggles={},
                power_tier="Standard",
                android_sdk=21,
                connection_path="relay",
                remote_files_enabled=False,
            )
            self.assertFalse(sep_res.ok, sep_cap)
            self.assertEqual(sep_res.negotiated_wire_caps, (), sep_cap)
            self.assertTrue(any(v.startswith("INVALID_CAPABILITY_TOKEN:") for v in sep_res.violations), sep_cap)

        neg_sdk = MOD.negotiate_capability_matrix(
            hello_caps=[],
            peer_toggles={"clipboard_receive": True},
            power_tier="Standard",
            android_sdk=-1,
            connection_path="lan",
            remote_files_enabled=False,
        )
        self.assertFalse(neg_sdk.ok)
        self.assertIn("INVALID_ANDROID_SDK", neg_sdk.violations)

        newline_cap = MOD.negotiate_capability_matrix(
            hello_caps=["clipboard.v1\n"],
            peer_toggles={1: True},  # type: ignore[dict-item]
            power_tier="Elevated",
            android_sdk=True,  # type: ignore[arg-type]
            connection_path=None,  # type: ignore[arg-type]
            remote_files_enabled=True,
        )
        self.assertFalse(newline_cap.ok)
        self.assertIn("INVALID_ANDROID_SDK", newline_cap.violations)
        self.assertIn("INVALID_CONNECTION_PATH", newline_cap.violations)
        self.assertTrue(any(v.startswith("INVALID_CAPABILITY_TOKEN:") for v in newline_cap.violations))
        self.assertIn("UNKNOWN_PEER_TOGGLE:1", newline_cap.violations)

        for bad_caps in ("storage", {"storage": False}, {"storage"}):
            bad_res = MOD.negotiate_capability_matrix(
                hello_caps=bad_caps,  # type: ignore[arg-type]
                peer_toggles={},
                power_tier="Standard",
                android_sdk=34,
                connection_path="lan",
                remote_files_enabled=False,
            )
            self.assertFalse(bad_res.ok)
            self.assertIn("INVALID_HELLO_CAPS_TYPE", bad_res.violations)

    def test_leb128_frame_header_bounds(self) -> None:
        ok1 = MOD.validate_leb128_cbor_frame_header(b"\x7f")
        self.assertTrue(ok1.ok)
        self.assertEqual(ok1.payload_len, 127)
        self.assertEqual(ok1.header_bytes_consumed, 1)

        ok_zero = MOD.validate_leb128_cbor_frame_header(b"\x00", max_control_bytes=0)
        self.assertTrue(ok_zero.ok)
        self.assertEqual(ok_zero.payload_len, 0)

        ok_ba = MOD.validate_leb128_cbor_frame_header(bytearray(b"\x7f"))
        self.assertTrue(ok_ba.ok)
        self.assertEqual(ok_ba.payload_len, 127)

        ok_max = MOD.validate_leb128_cbor_frame_header(b"\x80\x80\x40")
        self.assertTrue(ok_max.ok)
        self.assertEqual(ok_max.payload_len, 1_048_576)

        too_big = MOD.validate_leb128_cbor_frame_header(b"\x81\x80\x40")
        self.assertFalse(too_big.ok)
        self.assertEqual(too_big.error_code, "FRAME_TOO_LARGE")

        overflow = MOD.validate_leb128_cbor_frame_header(b"\x80\x80\x80\x80\x01")
        self.assertFalse(overflow.ok)
        self.assertEqual(overflow.error_code, "LEB128_HEADER_OVERFLOW")

        non_canon = MOD.validate_leb128_cbor_frame_header(b"\x80\x00")
        self.assertFalse(non_canon.ok)
        self.assertEqual(non_canon.error_code, "NON_CANONICAL_LEB128")

        for empty_or_trunc in (b"", b"\x80\x80"):
            tr = MOD.validate_leb128_cbor_frame_header(empty_or_trunc)
            self.assertFalse(tr.ok)
            self.assertEqual(tr.error_code, "TRUNCATED_HEADER")

        for bad_raw in ([0x17F], "\x7f"):
            br = MOD.validate_leb128_cbor_frame_header(bad_raw)  # type: ignore[arg-type]
            self.assertFalse(br.ok)
            self.assertEqual(br.error_code, "INVALID_HEADER_BYTES")

        for bad_cap in (-1, True):
            bc = MOD.validate_leb128_cbor_frame_header(b"\x01", max_control_bytes=bad_cap)
            self.assertFalse(bc.ok)
            self.assertEqual(bc.error_code, "INVALID_MAX_CONTROL_BYTES")

    def test_sas_commit_reveal_constant_time_and_lockout(self) -> None:
        nonce_a = b"alpha-nonce-16bb"
        nonce_b = b"beta-nonce-16bbb"
        commit = hashlib.sha256(nonce_a).hexdigest()

        for elapsed in (0, 12.0, 300):
            good = MOD.verify_sas_commit_reveal(commit, bytearray(nonce_a), bytearray(nonce_b), elapsed_s=elapsed, failed_attempts=4)
            self.assertTrue(good.ok)
            self.assertEqual(len(good.sas_code or ""), 6)

        bad_commit = MOD.verify_sas_commit_reveal("0" * 64, nonce_a, nonce_b, elapsed_s=12.0, failed_attempts=0)
        self.assertFalse(bad_commit.ok)
        self.assertEqual(bad_commit.error_code, "COMMIT_MISMATCH")

        newline_commit = MOD.verify_sas_commit_reveal(commit + "\n", nonce_a, nonce_b, elapsed_s=12.0, failed_attempts=0)
        self.assertFalse(newline_commit.ok)
        self.assertEqual(newline_commit.error_code, "INVALID_COMMIT_DIGEST")

        for bad_elapsed in (float("nan"), float("inf"), -0.001, 301.0, True):
            exp = MOD.verify_sas_commit_reveal(commit, nonce_a, nonce_b, elapsed_s=bad_elapsed, failed_attempts=0)
            self.assertFalse(exp.ok)
            self.assertEqual(exp.error_code, "PAIRING_TTL_EXPIRED")

        locked = MOD.verify_sas_commit_reveal(commit, nonce_a, nonce_b, elapsed_s=10.0, failed_attempts=5)
        self.assertFalse(locked.ok)
        self.assertEqual(locked.error_code, "PAIRING_LOCKED_OUT")

        for bad_att in (-1, True):
            inv_att = MOD.verify_sas_commit_reveal(commit, nonce_a, nonce_b, elapsed_s=10.0, failed_attempts=bad_att)
            self.assertFalse(inv_att.ok)
            self.assertEqual(inv_att.error_code, "INVALID_ATTEMPT_COUNT")

        empty_n = MOD.verify_sas_commit_reveal(commit, nonce_a, b"", elapsed_s=10.0, failed_attempts=0)
        self.assertFalse(empty_n.ok)
        self.assertEqual(empty_n.error_code, "EMPTY_NONCE")

        bad_n = MOD.verify_sas_commit_reveal(commit, "str", nonce_b, elapsed_s=10.0, failed_attempts=0)  # type: ignore[arg-type]
        self.assertFalse(bad_n.ok)
        self.assertEqual(bad_n.error_code, "INVALID_NONCE_TYPE")

    def test_dual_signed_feed_manifest_requires_both_sigs_and_freshness(self) -> None:
        digest = "a" * 64
        manifest = {
            "seq": 11,
            "issued_at_s": 1_000,
            "artifact_sha256": digest,
            "expected_sha256": digest,
        }
        good = MOD.verify_dual_signed_feed_manifest(
            manifest=manifest,
            last_seen_seq=10,
            now_epoch_s=1_100,
            max_age_s=600,
            ed25519_ok=True,
            ml_dsa_65_ok=True,
        )
        self.assertTrue(good.ok)
        self.assertFalse(good.allow_unsigned_fallback)

        missing_ed = MOD.verify_dual_signed_feed_manifest(manifest, 10, 1_100, 600, False, True)
        self.assertFalse(missing_ed.ok)
        self.assertIn("ED25519_SIGNATURE_INVALID", missing_ed.violations)

        missing_pq = MOD.verify_dual_signed_feed_manifest(manifest, 10, 1_100, 600, True, False)
        self.assertFalse(missing_pq.ok)
        self.assertIn("ML_DSA_65_SIGNATURE_INVALID", missing_pq.violations)

        replay = MOD.verify_dual_signed_feed_manifest(manifest, 11, 1_100, 600, True, True)
        self.assertFalse(replay.ok)
        self.assertIn("SEQUENCE_REPLAY_DETECTED", replay.violations)

        future = MOD.verify_dual_signed_feed_manifest(manifest, 10, 999, 600, True, True)
        self.assertFalse(future.ok)
        self.assertIn("MANIFEST_FROM_FUTURE", future.violations)

        stale = MOD.verify_dual_signed_feed_manifest(manifest, 10, 1_601, 600, True, True)
        self.assertFalse(stale.ok)
        self.assertIn("MANIFEST_STALE", stale.violations)

        for bad_manifest in (None, [], "not-a-mapping"):
            inv_m = MOD.verify_dual_signed_feed_manifest(bad_manifest, 0, 1_100, 600, True, True)  # type: ignore[arg-type]
            self.assertFalse(inv_m.ok)
            self.assertIn("INVALID_MANIFEST_TYPE", inv_m.violations)

        for kw, code in (
            ({"last_seen_seq": -1}, "INVALID_LAST_SEEN_SEQ"),
            ({"last_seen_seq": True}, "INVALID_LAST_SEEN_SEQ"),
            ({"now_epoch_s": -1}, "INVALID_FRESHNESS_WINDOW"),
            ({"max_age_s": -1}, "INVALID_FRESHNESS_WINDOW"),
            ({"max_age_s": True}, "INVALID_FRESHNESS_WINDOW"),
        ):
            params = {
                "manifest": manifest,
                "last_seen_seq": 10,
                "now_epoch_s": 1_100,
                "max_age_s": 600,
                "ed25519_ok": True,
                "ml_dsa_65_ok": True,
            }
            params.update(kw)
            inv = MOD.verify_dual_signed_feed_manifest(**params)  # type: ignore[arg-type]
            self.assertFalse(inv.ok, repr(kw))
            self.assertIn(code, inv.violations, repr(kw))

        neg_issued = MOD.verify_dual_signed_feed_manifest({**manifest, "issued_at_s": -1}, 10, 1_100, 600, True, True)
        self.assertFalse(neg_issued.ok)
        self.assertIn("INVALID_ISSUED_AT", neg_issued.violations)

        neg_seq = MOD.verify_dual_signed_feed_manifest({**manifest, "seq": -1}, 10, 1_100, 600, True, True)
        self.assertFalse(neg_seq.ok)
        self.assertIn("INVALID_SEQUENCE_NUMBER", neg_seq.violations)

        bool_seq = MOD.verify_dual_signed_feed_manifest({**manifest, "seq": True}, 0, 1_100, 600, True, True)
        self.assertFalse(bool_seq.ok)
        self.assertIn("INVALID_SEQUENCE_NUMBER", bool_seq.violations)

        hex_mismatch = MOD.verify_dual_signed_feed_manifest(
            {**manifest, "expected_sha256": "b" * 64}, 10, 1_100, 600, True, True
        )
        self.assertFalse(hex_mismatch.ok)
        self.assertIn("ARTIFACT_SHA256_MISMATCH", hex_mismatch.violations)

        non_ascii_expected = MOD.verify_dual_signed_feed_manifest(
            {**manifest, "expected_sha256": "é" * 64}, 10, 1_100, 600, True, True
        )
        self.assertFalse(non_ascii_expected.ok)
        self.assertIn("ARTIFACT_SHA256_MISMATCH", non_ascii_expected.violations)

        truthy_sig = MOD.verify_dual_signed_feed_manifest(
            manifest={**manifest, "artifact_sha256": digest + "\n"},
            last_seen_seq=10,
            now_epoch_s=1_100,
            max_age_s=600,
            ed25519_ok="true",  # type: ignore[arg-type]
            ml_dsa_65_ok=1,  # type: ignore[arg-type]
        )
        self.assertFalse(truthy_sig.ok)
        self.assertIn("ED25519_SIGNATURE_INVALID", truthy_sig.violations)
        self.assertIn("ML_DSA_65_SIGNATURE_INVALID", truthy_sig.violations)
        self.assertIn("INVALID_ARTIFACT_SHA256", truthy_sig.violations)

    def test_idle_link_keepalive_planner_remediates_wake_storm(self) -> None:
        rest = MOD.plan_idle_link_keepalive(phone_screen_on=False, active_streams=0, connection_path="lan")
        self.assertEqual(rest.interval_s, 0)
        self.assertLessEqual(rest.estimated_wakeups_per_hr, 12)
        self.assertTrue(rest.doze_safe)
        self.assertEqual(rest.mode, "DOZE_REST")

        interactive = MOD.plan_idle_link_keepalive(phone_screen_on=True, active_streams=0, connection_path="lan")
        self.assertEqual(interactive.mode, "INTERACTIVE_IDLE")
        self.assertEqual(interactive.interval_s, 60)

        active = MOD.plan_idle_link_keepalive(phone_screen_on=False, active_streams=1, connection_path="usb")
        self.assertEqual(active.mode, "ACTIVE_STREAM")
        self.assertGreater(active.interval_s, 0)

        for bad_streams in (True, -1, 0.5):
            with self.assertRaises(ValueError):
                MOD.plan_idle_link_keepalive(False, bad_streams, "lan")  # type: ignore[arg-type]

        with self.assertRaises(ValueError):
            MOD.plan_idle_link_keepalive("true", 0, "lan")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
