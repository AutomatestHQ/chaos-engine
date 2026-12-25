"""Deterministic unittest suite for nvme_kv_tiering."""
from __future__ import annotations

from contextlib import redirect_stdout
import importlib.util
import io
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest

MOD_PATH = (
    Path(__file__).resolve().parents[1]
    / "harness"
    / "skills"
    / "local-runtimes"
    / "scripts"
    / "nvme_kv_tiering.py"
)
_SPEC = importlib.util.spec_from_file_location("nvme_kv_tiering", MOD_PATH)
assert _SPEC and _SPEC.loader
nkt = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = nkt
_SPEC.loader.exec_module(nkt)


class NvmeKvTieringTests(unittest.TestCase):
    def test_manifest_and_valid_3fsk_header(self) -> None:
        m = nkt.build_prefix_manifest(b"A" * 5000, model_id="qwen", recurrent_checkpoint_count=2)
        self.assertEqual((len(m.digests), m.aligned_bytes, m.digests[-1]), (2, 8192, m.root_hash))
        hdr = nkt.pack_3fsk_header(
            seq_id=3,
            cell_count=16,
            bytes_per_cell=256,
            kv_bytes=4096,
            aligned_offset=8192,
            manifest_root=m.root_hash,
            recurrent_checkpoint_count=2,
            is_hybrid_ssm_or_mtp=True,
        )
        self.assertEqual(len(hdr), nkt.HEADER_SIZE)
        self.assertTrue(nkt.verify_3fsk_header(hdr, expected_root=m.root_hash, is_hybrid_ssm_or_mtp=True)["ok"])
        tampered = hdr[:-1] + b"\x01"
        self.assertIn("NONZERO_HEADER_PADDING", nkt.verify_3fsk_header(tampered)["errors"])
        self.assertTrue(nkt.validate_partial_restore(m, 1, is_hybrid_ssm_or_mtp=True)["ok"])
        self.assertEqual(nkt.validate_partial_restore(m, -1)["restored_bytes"], 0)

    def test_header_cve_and_hybrid_blocks(self) -> None:
        root = nkt.chain_chunk_sha256(b"x")
        with self.assertRaises(ValueError):
            nkt.pack_3fsk_header(seq_id=2**32, cell_count=1, bytes_per_cell=4096, kv_bytes=4096, aligned_offset=0, manifest_root=root)
        with self.assertRaises(ValueError):
            nkt.pack_3fsk_header(seq_id=0, cell_count=1, bytes_per_cell=4096, kv_bytes=4096, aligned_offset=-5, manifest_root=root)
        with self.assertRaises(ValueError):
            nkt.pack_3fsk_header(seq_id=0, cell_count=2**64, bytes_per_cell=1, kv_bytes=1, aligned_offset=0, manifest_root=root)
        overflow = nkt.pack_3fsk_header(
            seq_id=0, cell_count=1024 * 1024, bytes_per_cell=32768, kv_bytes=1, aligned_offset=0, manifest_root=root
        )
        self.assertIn("CVE_2026_43629_CELL_OVERFLOW", nkt.verify_3fsk_header(overflow)["errors"])
        oob = nkt.pack_3fsk_header(
            seq_id=64, cell_count=1, bytes_per_cell=4096, kv_bytes=4096, aligned_offset=0, manifest_root=root
        )
        self.assertIn("CVE_2026_43630_SEQ_ID_OOB", nkt.verify_3fsk_header(oob)["errors"])
        no_ckpt = nkt.pack_3fsk_header(
            seq_id=1, cell_count=1, bytes_per_cell=4096, kv_bytes=4096, aligned_offset=0, manifest_root=root,
            is_hybrid_ssm_or_mtp=True,
        )
        self.assertIn("HYBRID_RECURRENT_CHECKPOINT_MISSING", nkt.verify_3fsk_header(no_ckpt)["errors"])
        m0 = nkt.build_prefix_manifest(b"B" * 4096, model_id="m", recurrent_checkpoint_count=0)
        self.assertIn(
            "HYBRID_RECURRENT_CHECKPOINT_MISSING",
            nkt.validate_partial_restore(m0, 1, is_hybrid_ssm_or_mtp=True)["errors"],
        )

    def test_arbitrator_crossover_and_guards(self) -> None:
        load = nkt.arbitrate_nvme_kv_tier(hit_tokens=8000, prefill_tok_per_s=200.0, kv_mib=512.0, eff_nvme_bw_mib_s=2000.0)
        self.assertEqual((load["decision"], load["save_policy"]), ("nvme_load", "on_eviction_or_idle"))
        recomp = nkt.arbitrate_nvme_kv_tier(hit_tokens=100, prefill_tok_per_s=2000.0, kv_mib=512.0, eff_nvme_bw_mib_s=500.0)
        self.assertEqual(recomp["decision"], "recompute")
        self.assertEqual(
            nkt.arbitrate_nvme_kv_tier(hit_tokens=100, prefill_tok_per_s=200.0, kv_mib=math.nan, eff_nvme_bw_mib_s=500.0)["decision"],
            "reject",
        )
        self.assertEqual(
            nkt.arbitrate_nvme_kv_tier(hit_tokens=100, prefill_tok_per_s=200.0, kv_mib=-5.0, eff_nvme_bw_mib_s=500.0)["decision"],
            "reject",
        )
        rej = nkt.arbitrate_nvme_kv_tier(
            hit_tokens=1000, prefill_tok_per_s=500.0, kv_mib=512.0, eff_nvme_bw_mib_s=1000.0,
            vram_mib=5000.0, bounce_ram_mib=512.0, free_nvme_mib=1024.0, daily_written_mib=102400.0,
            cluster_mode="3FS", node_count=1, has_rdma=False,
        )
        self.assertEqual(rej["decision"], "reject")
        for code in (
            "CLUSTER_3FS_REJECTED",
            "VRAM_BUDGET_EXCEEDED",
            "BOUNCE_RAM_BUDGET_EXCEEDED",
            "NVME_FREE_SPACE_LOW",
            "DAILY_TBW_BUDGET_EXCEEDED",
        ):
            self.assertIn(code, rej["reasons"])

    def test_runtime_playbook_compiler(self) -> None:
        ok = nkt.compile_runtime_kv_plan("llama.cpp")
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["slot_dir_mode"], "0700")
        bad = nkt.compile_runtime_kv_plan(
            "llama.cpp", ctk="Q4_0", ctv="q4_0", is_hybrid_ssm_or_mtp=True, rpc_port="050052", slot_save_path="../escape"
        )
        self.assertFalse(bad["ok"])
        for code in (
            "INVALID_SLOT_SAVE_PATH",
            "LLAMACPP_CTK_Q4_0_BLOCKED_23470",
            "LLAMACPP_CTV_Q4_0_HYBRID_BLOCKED",
            "CVE_2026_34159_RPC_PORT_EXPOSED",
            "LLAMACPP_HYBRID_NEEDS_CTX_CHECKPOINTS_25913",
        ):
            self.assertIn(code, bad["errors"])
        self.assertFalse(nkt.compile_runtime_kv_plan(123)["ok"])
        self.assertFalse(nkt.compile_runtime_kv_plan("llama.cpp", is_hybrid_ssm_or_mtp=True, ctx_checkpoints=True)["ok"])  # type: ignore[arg-type]
        vllm = nkt.compile_runtime_kv_plan("vllm")
        self.assertTrue(vllm["lmcache"]["extra_config"]["use_odirect"])
        self.assertFalse(vllm["lmcache"]["enable_api_server_run_script"])
        ollama = nkt.compile_runtime_kv_plan("ollama", kv_mib=6000.0, vram_budget_mib=4740.0)
        self.assertIn("FAKE_SSD_SPILL_WARNING", ollama["warnings"])
        self.assertEqual(ollama["env"]["OLLAMA_KV_CACHE_TYPE"], "q8_0")

    def test_craq_and_usrbio_and_cli(self) -> None:
        ledger = nkt.CraqChunkLedger()
        v1 = ledger.write_begin("k", b"1" * 32)
        self.assertTrue(ledger.read("k")["needs_tail_query"])
        ledger.commit("k", v1)
        self.assertEqual(ledger.read("k"), {"state": "CLEAN", "version": 1, "needs_tail_query": False})
        ledger.write_begin("k", b"2" * 32)
        self.assertEqual(ledger.read("k"), {"state": "DIRTY", "version": 1, "needs_tail_query": True})
        ring = nkt.UsrbioRingBuffer(8192, ring_depth=1)
        off = ring.alloc(100)
        ring.submit("read", off, 100)
        with self.assertRaises(ValueError):
            ring.free(off)
        with self.assertRaises(RuntimeError):
            ring.submit("read", off, 100)
        self.assertEqual(ring.poll(), ("read", 0, 100))
        ring.free(off)
        with self.assertRaises(ValueError):
            ring.free(off)
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(nkt.main(["--plan-json", json.dumps({"runtime": "llama.cpp"})]), 0)
        self.assertTrue(json.loads(buf.getvalue())["ok"])
        with tempfile.TemporaryDirectory() as td:
            hdr_file = Path(td) / "hdr.bin"
            hdr_file.write_bytes(
                nkt.pack_3fsk_header(
                    seq_id=1, cell_count=1, bytes_per_cell=4096, kv_bytes=4096, aligned_offset=0, manifest_root=b"r" * 32
                )
            )
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                self.assertEqual(nkt.main(["--verify-header", str(hdr_file)]), 0)
            self.assertTrue(json.loads(buf2.getvalue())["ok"])
            link = Path(td) / "hdr_link.bin"
            os.symlink(hdr_file, link)
            buf3 = io.StringIO()
            with redirect_stdout(buf3):
                self.assertEqual(nkt.main(["--verify-header", str(link)]), 2)


if __name__ == "__main__":
    unittest.main()
