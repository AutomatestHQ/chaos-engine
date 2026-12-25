"""Unit tests for clean-room inference_compositor.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import struct
import sys
import unittest
import zlib

_MOD_PATH = (
    Path(__file__).resolve().parents[1]
    / "harness"
    / "skills"
    / "local-runtimes"
    / "scripts"
    / "inference_compositor.py"
)
_SPEC = importlib.util.spec_from_file_location("inference_compositor", _MOD_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MOD
_SPEC.loader.exec_module(_MOD)


def _pack_frame(ftype: int, payload: bytes, seq: int = 0) -> bytes:
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    return _MOD.XKV_HEADER.pack(_MOD.XKV_MAGIC, ftype, 0, 0, seq, crc, len(payload)) + payload


class TestInferenceCompositor(unittest.TestCase):
    def test_arbitrator_yields_on_native_mtp(self) -> None:
        d = _MOD.arbitrate_speculative_mode(
            plain_step_ms=10.0,
            verify_width_ms_map={2: 12.0},
            draft_overhead_delta=0.05,
            expected_accepted_drafts={2: 1.8},
            native_mtp_or_myelin=True,
        )
        self.assertEqual((d.mode, d.exit_code, d.reason), ("native", 75, "YIELD_NATIVE_SPECULATION"))

    def test_arbitrator_fails_closed_on_vram_and_missing_ngl(self) -> None:
        d1 = _MOD.arbitrate_speculative_mode(
            plain_step_ms=10.0,
            verify_width_ms_map={2: 12.0},
            draft_overhead_delta=0.05,
            expected_accepted_drafts={2: 1.8},
            vram_required_mib=5000,
        )
        self.assertEqual((d1.exit_code, d1.reason), (75, "VRAM_BUDGET_EXCEEDED"))
        d2 = _MOD.arbitrate_speculative_mode(
            plain_step_ms=10.0,
            verify_width_ms_map={2: 12.0},
            draft_overhead_delta=0.05,
            expected_accepted_drafts={2: 1.8},
            explicit_gpu_layers_set=False,
        )
        self.assertEqual((d2.exit_code, d2.reason), (75, "MISSING_EXPLICIT_GPU_LAYERS"))

    def test_arbitrator_selects_profitable_width(self) -> None:
        d = _MOD.arbitrate_speculative_mode(
            plain_step_ms=10.0,
            verify_width_ms_map={1: 11.0, 2: 12.0, 3: 14.0, 4: 19.0},
            draft_overhead_delta=0.05,
            expected_accepted_drafts={1: 0.7, 2: 1.6, 3: 2.1, 4: 2.2},
        )
        self.assertEqual((d.mode, d.exit_code, d.draft_k), ("splice", 0, 3))
        self.assertGreater(d.speedup, 1.02)

    def test_arbitrator_rejects_nonfinite_and_out_of_bounds_inputs(self) -> None:
        self.assertEqual(_MOD.arbitrate_speculative_mode(plain_step_ms=10.0, verify_width_ms_map={2: 12.0}, draft_overhead_delta=-0.1, expected_accepted_drafts={2: 1.5}).exit_code, 75)
        self.assertEqual(_MOD.arbitrate_speculative_mode(plain_step_ms=10.0, verify_width_ms_map={2: 12.0}, draft_overhead_delta=float("nan"), expected_accepted_drafts={2: 1.5}).exit_code, 75)
        self.assertEqual(_MOD.arbitrate_speculative_mode(plain_step_ms=10.0, verify_width_ms_map={2: 12.0}, draft_overhead_delta=0.05, expected_accepted_drafts={2: 1.5}, regression_tolerance=-0.5).exit_code, 75)
        self.assertEqual(_MOD.arbitrate_speculative_mode(plain_step_ms=10.0, verify_width_ms_map={2: 12.0}, draft_overhead_delta=0.05, expected_accepted_drafts={2: 1.5}, vram_required_mib=-1).exit_code, 75)
        self.assertEqual(_MOD.arbitrate_speculative_mode(plain_step_ms=10.0, verify_width_ms_map={2: 12.0}, draft_overhead_delta=0.05, expected_accepted_drafts={2: 1.5}, vram_cap_mib=0).exit_code, 75)
        self.assertEqual(_MOD.arbitrate_speculative_mode(plain_step_ms=10.0, verify_width_ms_map={2: 12.0}, draft_overhead_delta=0.05, expected_accepted_drafts={2: 1.5}, vram_required_mib=float("nan")).exit_code, 75)
        self.assertEqual(_MOD.arbitrate_speculative_mode(plain_step_ms=10.0, verify_width_ms_map={2: 12.0}, draft_overhead_delta=0.05, expected_accepted_drafts={2: 1.5}, vram_cap_mib=float("inf")).exit_code, 75)
        self.assertEqual(_MOD.arbitrate_speculative_mode(plain_step_ms=10.0, verify_width_ms_map={1: 11.0}, draft_overhead_delta=0.05, expected_accepted_drafts={1: 9.0}).exit_code, 75)
        self.assertEqual(_MOD.arbitrate_speculative_mode(plain_step_ms=10.0, verify_width_ms_map={1: 11.0}, draft_overhead_delta=0.05, expected_accepted_drafts={1: float("nan")}).exit_code, 75)

    def test_reflex_rational_ema_and_absorbing_refusal(self) -> None:
        r = _MOD.NeuralReflex(max_suffix_entries=4)
        before = r.accept_ema_permille
        r.observe(offered=0, accepted=0, emitted_tokens=[10])
        r.observe(offered=-2, accepted=0, emitted_tokens=[11])
        self.assertEqual(r.accept_ema_permille, before)
        self.assertEqual(r.choose_k(), 1)
        self.assertEqual(r.probe_interval, 2)
        self.assertEqual(len(r.features().as_tuple()), 8)
        for i in range(200):
            r.observe(offered=4, accepted=4, emitted_tokens=[100 + i])
        self.assertEqual(r.accept_den, 1000)
        self.assertGreaterEqual(r.accept_ema_permille, 990)
        self.assertLessEqual(len(r.suffix_history), 4)

    def test_reflex_suffix_history_and_repetition_veto(self) -> None:
        r = _MOD.NeuralReflex()
        r.recent_tokens.extend([1, 2, 3])
        r.observe(offered=4, accepted=4, emitted_tokens=[4])
        r.recent_tokens.extend([1, 2, 3])
        self.assertGreaterEqual(r.choose_k(4), 1)
        # Cyclic repetition loop snaps K -> 0
        r.recent_tokens.extend([7, 8, 9, 7, 8, 9])
        self.assertEqual(r.choose_k(4), 0)

    def test_oecp_fingerprint_distinguishes_geometry(self) -> None:
        a = _MOD.compute_oecp_fingerprint(
            probe_token_ids=[1, 2, 3], quant_codec="q8_0", rope_style="neox", n_layers=32, n_kv_heads=8, head_dim=128
        )
        b = _MOD.compute_oecp_fingerprint(
            probe_token_ids=[1, 2, 3], quant_codec="f16", rope_style="neox", n_layers=32, n_kv_heads=8, head_dim=128
        )
        self.assertNotEqual(a, b)
        self.assertEqual(len(a), 64)

    def test_xkv_stream_validation_and_host_cap(self) -> None:
        good = (
            _pack_frame(_MOD.XKV_FRAME_DESC, b"{}", 0)
            + _pack_frame(_MOD.XKV_FRAME_TOKENS, struct.pack("<II", 1, 2), 1)
            + _pack_frame(_MOD.XKV_FRAME_CHUNK, b"\x00" * 64, 2)
            + _pack_frame(_MOD.XKV_FRAME_STATE, b"\x01" * 64, 3)
            + _pack_frame(_MOD.XKV_FRAME_END, b"", 4)
        )
        self.assertEqual(_MOD.validate_xkv_stream(good), (True, "OK"))
        self.assertEqual(_MOD.validate_xkv_stream(good + b"\x00"), (False, "TRAILING_BYTES"))
        self.assertEqual(
            _MOD.evaluate_xkv_admission(
                t_prefill_src_s=1.0,
                t_transfer_s=0.5,
                t_install_s=0.5,
                t_decode_dst_s=2.0,
                t_standalone_dst_s=6.0,
                prefix_mib=20 * 1024,
            ),
            (False, "HOST_PREFIX_CAP_EXCEEDED"),
        )
        self.assertEqual(_MOD.evaluate_xkv_admission(t_prefill_src_s=-1.0, t_transfer_s=0.1, t_install_s=0.1, t_decode_dst_s=0.1, t_standalone_dst_s=2.0, prefix_mib=10)[0], False)
        self.assertEqual(_MOD.evaluate_xkv_admission(t_prefill_src_s=0.1, t_transfer_s=0.1, t_install_s=0.1, t_decode_dst_s=0.1, t_standalone_dst_s=float("inf"), prefix_mib=10)[0], False)
        self.assertEqual(_MOD.evaluate_xkv_admission(t_prefill_src_s=0.1, t_transfer_s=0.1, t_install_s=0.1, t_decode_dst_s=0.1, t_standalone_dst_s=2.0, prefix_mib=-1)[0], False)

    def test_seqlock_snapshot_non_blocking(self) -> None:
        sl = _MOD.SeqlockSnapshot((1, 2, 3))
        self.assertEqual(sl.read(), (1, 2, 3))
        self.assertIsNone(sl.read(max_loads=2))
        sl.write((4, 5, 6))
        self.assertEqual(sl.read(), (4, 5, 6))
        sl.simulate_mid_write()
        self.assertIsNone(sl.read())

    def test_benchmark_receipt_auditor(self) -> None:
        ok, _ = _MOD.audit_benchmark_receipt(
            {
                "order": "ABBA",
                "expected_output_sha256": "abc",
                "output_token_ids_sha256": "abc",
                "output_token_ids": [1, 2, 3, 4, 5, 6, 7, 8],
            }
        )
        self.assertTrue(ok)
        self.assertEqual(_MOD.audit_benchmark_receipt({"proxy_only": True})[1], "PROXY_ONLY_REJECTED")
        self.assertEqual(_MOD.audit_benchmark_receipt({"order": "AB"})[1], "NON_ABBA_ORDER")
        self.assertEqual(_MOD.audit_benchmark_receipt({"order": "ABBA", "expected_output_sha256": 123, "output_token_ids_sha256": 123, "unique_token_ratio": 0.9})[1], "OUTPUT_TOKEN_SHA_MISMATCH")
        self.assertEqual(_MOD.audit_benchmark_receipt({"order": "ABBA", "expected_output_sha256": "a", "output_token_ids_sha256": "a", "unique_token_ratio": float("nan")})[1], "DEGENERATE_UNIQUE_TOKEN_RATIO")
        self.assertEqual(_MOD.audit_benchmark_receipt({"order": "ABBA", "expected_output_sha256": "a", "output_token_ids_sha256": "a", "unique_token_ratio": "bad"})[1], "DEGENERATE_UNIQUE_TOKEN_RATIO")
        self.assertEqual(_MOD.audit_benchmark_receipt({"order": "ABBA", "expected_output_sha256": "a", "output_token_ids_sha256": "a", "unique_token_ratio": 1.5})[1], "DEGENERATE_UNIQUE_TOKEN_RATIO")
        self.assertEqual(_MOD.audit_benchmark_receipt({"order": "ABBA", "expected_output_sha256": "a", "output_token_ids_sha256": "a", "output_token_ids": [[1], [2]]})[1], "DEGENERATE_UNIQUE_TOKEN_RATIO")


if __name__ == "__main__":
    unittest.main()
