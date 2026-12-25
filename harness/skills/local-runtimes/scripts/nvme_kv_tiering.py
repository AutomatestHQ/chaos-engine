#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Clean-room NVMe KV-cache tiering, 3FSK header verifier, and runtime KV planner."""
from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import stat
import struct
import sys
from typing import Any

MAGIC_3FSK, FORMAT_VERSION, ALIGN_BYTES, HEADER_SIZE = b"3FSK", 1, 4096, 4096
MAX_SLOT_KV_BYTES, MAX_SEQ_ID, FLAG_HYBRID_SSM_MTP = 16 * 1024**3, 64, 1
_HDR_FMT = "<4sHHIQQQQI32s32s"
_HDR_FULL_LEN = struct.calcsize(_HDR_FMT)
_HDR_BODY_LEN = _HDR_FULL_LEN - 32
MAX_VRAM_MIB, MAX_BOUNCE_RAM_MIB, MIN_FREE_NVME_MIB = 4740, 256, 16384
DEFAULT_MAX_DAILY_WRITE_MIB = 102400
_VALID_CLUSTER_MODES = frozenset({"single_node", "3fs"})


def chain_chunk_sha256(chunk_bytes: bytes, prev_digest: bytes = b"") -> bytes:
    """Return chained SHA-256 digest over optional prior digest and chunk bytes."""
    h = hashlib.sha256()
    if prev_digest:
        h.update(prev_digest)
    h.update(chunk_bytes)
    return h.digest()


@dataclass(frozen=True)
class PrefixManifest:
    model_id: str
    chunk_size: int
    total_bytes: int
    digests: tuple[bytes, ...]
    root_hash: bytes
    aligned_bytes: int
    recurrent_checkpoint_count: int = 0


def build_prefix_manifest(
    payload: bytes,
    *,
    model_id: str,
    chunk_size: int = ALIGN_BYTES,
    recurrent_checkpoint_count: int = 0,
) -> PrefixManifest:
    """Chunk payload into content-addressed SHA-256 prefix manifests."""
    if chunk_size <= 0 or chunk_size % ALIGN_BYTES != 0:
        raise ValueError(f"chunk_size must be a positive multiple of {ALIGN_BYTES}")
    if recurrent_checkpoint_count < 0:
        raise ValueError("recurrent_checkpoint_count must be >= 0")
    digests: list[bytes] = []
    prev = b""
    for off in range(0, len(payload), chunk_size):
        prev = chain_chunk_sha256(payload[off : off + chunk_size], prev)
        digests.append(prev)
    root = prev if digests else hashlib.sha256(b"").digest()
    aligned = ((len(payload) + ALIGN_BYTES - 1) // ALIGN_BYTES) * ALIGN_BYTES
    return PrefixManifest(
        model_id,
        chunk_size,
        len(payload),
        tuple(digests),
        root,
        aligned,
        recurrent_checkpoint_count,
    )


def pack_3fsk_header(
    *,
    seq_id: int,
    cell_count: int,
    bytes_per_cell: int,
    kv_bytes: int,
    aligned_offset: int,
    manifest_root: bytes,
    recurrent_checkpoint_count: int = 0,
    is_hybrid_ssm_or_mtp: bool = False,
) -> bytes:
    """Pack a 4096-byte O_DIRECT-aligned 3FSK slot header with integrity digest."""
    if len(manifest_root) != 32:
        raise ValueError("manifest_root must be 32 bytes")
    if isinstance(seq_id, bool) or not isinstance(seq_id, int) or not (0 <= seq_id <= 0xFFFFFFFF):
        raise ValueError("seq_id must be uint32 integer in [0, 0xFFFFFFFF]")
    for name, val, upper in (
        ("cell_count", cell_count, 0xFFFFFFFFFFFFFFFF),
        ("bytes_per_cell", bytes_per_cell, 0xFFFFFFFFFFFFFFFF),
        ("kv_bytes", kv_bytes, 0xFFFFFFFFFFFFFFFF),
        ("aligned_offset", aligned_offset, 0xFFFFFFFFFFFFFFFF),
        ("recurrent_checkpoint_count", recurrent_checkpoint_count, 0xFFFFFFFF),
    ):
        if isinstance(val, bool) or not isinstance(val, int) or not (0 <= val <= upper):
            raise ValueError(f"{name} must be an integer in [0, {upper}]")
    flags = FLAG_HYBRID_SSM_MTP if is_hybrid_ssm_or_mtp else 0
    body = struct.pack(
        "<4sHHIQQQQI32s",
        MAGIC_3FSK,
        FORMAT_VERSION,
        flags,
        seq_id,
        cell_count,
        bytes_per_cell,
        kv_bytes,
        aligned_offset,
        recurrent_checkpoint_count,
        manifest_root,
    )
    digest = hashlib.sha256(body).digest()
    return body + digest + b"\x00" * (HEADER_SIZE - len(body) - len(digest))


def verify_3fsk_header(
    header: bytes,
    *,
    expected_root: bytes | None = None,
    is_hybrid_ssm_or_mtp: bool = False,
) -> dict[str, Any]:
    """Verify 3FSK header alignment, integrity, CVEs, zero padding, and hybrid SSM checkpointing."""
    if len(header) != HEADER_SIZE:
        return {"ok": False, "errors": ["INVALID_HEADER_SIZE"]}
    magic, version, flags, seq_id, cells, bpc, kv_bytes, off, ckpts, root, stored = struct.unpack(
        _HDR_FMT, header[:_HDR_FULL_LEN]
    )
    errors: list[str] = []
    if magic != MAGIC_3FSK:
        errors.append("INVALID_MAGIC")
    if version != FORMAT_VERSION:
        errors.append("UNSUPPORTED_VERSION")
    if flags & ~FLAG_HYBRID_SSM_MTP:
        errors.append("INVALID_FLAGS")
    if any(header[_HDR_FULL_LEN:]):
        errors.append("NONZERO_HEADER_PADDING")
    if not hmac.compare_digest(hashlib.sha256(header[:_HDR_BODY_LEN]).digest(), stored):
        errors.append("HEADER_DIGEST_MISMATCH")
    if off % ALIGN_BYTES != 0:
        errors.append("UNALIGNED_OFFSET")
    if not (0 <= seq_id < MAX_SEQ_ID):
        errors.append("CVE_2026_43630_SEQ_ID_OOB")
    total = cells * bpc
    if cells <= 0 or bpc <= 0 or total > MAX_SLOT_KV_BYTES or kv_bytes != total:
        errors.append("CVE_2026_43629_CELL_OVERFLOW")
    if ((flags & FLAG_HYBRID_SSM_MTP) or is_hybrid_ssm_or_mtp) and ckpts == 0:
        errors.append("HYBRID_RECURRENT_CHECKPOINT_MISSING")
    if expected_root is not None and not hmac.compare_digest(root, expected_root):
        errors.append("MANIFEST_ROOT_MISMATCH")
    return {
        "ok": not errors,
        "errors": errors,
        "seq_id": seq_id,
        "kv_bytes": kv_bytes,
        "aligned_offset": off,
        "recurrent_checkpoint_count": ckpts,
        "manifest_root": root.hex(),
    }


def validate_partial_restore(
    manifest: PrefixManifest,
    prefix_chunks: int,
    *,
    is_hybrid_ssm_or_mtp: bool = False,
) -> dict[str, Any]:
    """Validate prefix-chunk restore bounds and hybrid SSM/MTP checkpoint invariants."""
    errors: list[str] = []
    invalid_range = isinstance(prefix_chunks, bool) or prefix_chunks < 0 or prefix_chunks > len(manifest.digests)
    if invalid_range:
        errors.append("PREFIX_CHUNK_RANGE_INVALID")
    if is_hybrid_ssm_or_mtp and manifest.recurrent_checkpoint_count == 0:
        errors.append("HYBRID_RECURRENT_CHECKPOINT_MISSING")
    restored = 0 if invalid_range else min(prefix_chunks * manifest.chunk_size, manifest.total_bytes)
    return {
        "ok": not errors,
        "errors": errors,
        "restored_chunks": prefix_chunks,
        "restored_bytes": restored,
    }


def _valid_num(val: float, *, positive: bool = False) -> bool:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
        return False
    return val > 0 if positive else val >= 0


def arbitrate_nvme_kv_tier(
    *,
    hit_tokens: int,
    prefill_tok_per_s: float,
    kv_mib: float,
    eff_nvme_bw_mib_s: float,
    seek_ms: float = 0.25,
    vram_mib: float = 0.0,
    bounce_ram_mib: float = 64.0,
    free_nvme_mib: float = 32768.0,
    daily_written_mib: float = 0.0,
    max_daily_write_mib: float = DEFAULT_MAX_DAILY_WRITE_MIB,
    cluster_mode: str = "single_node",
    node_count: int = 1,
    has_rdma: bool = False,
) -> dict[str, Any]:
    """Arbitrate NVMe KV load vs prefill recompute with VRAM, RAM, NVMe, TBW, and 3FS guards."""
    reasons: list[str] = []
    nums_ok = (
        _valid_num(hit_tokens)
        and _valid_num(prefill_tok_per_s, positive=True)
        and _valid_num(kv_mib)
        and _valid_num(eff_nvme_bw_mib_s, positive=True)
        and _valid_num(seek_ms)
        and _valid_num(vram_mib)
        and _valid_num(bounce_ram_mib)
        and _valid_num(free_nvme_mib)
        and _valid_num(daily_written_mib)
        and _valid_num(max_daily_write_mib)
    )
    if not nums_ok:
        return {
            "decision": "reject",
            "t_recompute_ms": 0.0,
            "t_nvme_ms": 0.0,
            "save_policy": "on_eviction_or_idle",
            "reasons": ["INVALID_NUMERIC_INPUT"],
        }
    cmode = cluster_mode.strip().lower() if isinstance(cluster_mode, str) else ""
    if cmode not in _VALID_CLUSTER_MODES:
        reasons.append("INVALID_CLUSTER_MODE")
    elif cmode == "3fs" and (node_count < 2 or not has_rdma):
        reasons.append("CLUSTER_3FS_REJECTED")
    t_recompute = (hit_tokens / prefill_tok_per_s) * 1000.0
    t_nvme = seek_ms + (kv_mib / eff_nvme_bw_mib_s) * 1000.0
    if vram_mib > MAX_VRAM_MIB:
        reasons.append("VRAM_BUDGET_EXCEEDED")
    if bounce_ram_mib > MAX_BOUNCE_RAM_MIB:
        reasons.append("BOUNCE_RAM_BUDGET_EXCEEDED")
    if free_nvme_mib < MIN_FREE_NVME_MIB:
        reasons.append("NVME_FREE_SPACE_LOW")
    if daily_written_mib + kv_mib > max_daily_write_mib:
        reasons.append("DAILY_TBW_BUDGET_EXCEEDED")
    decision = "reject" if reasons else ("nvme_load" if t_nvme < t_recompute else "recompute")
    return {
        "decision": decision,
        "t_recompute_ms": round(t_recompute, 3),
        "t_nvme_ms": round(t_nvme, 3),
        "save_policy": "on_eviction_or_idle",
        "reasons": reasons,
    }


def _parse_rpc_port(rpc_port: Any) -> tuple[int | None, str | None]:
    if rpc_port is None:
        return None, None
    if isinstance(rpc_port, bool):
        return None, "INVALID_RPC_PORT"
    if isinstance(rpc_port, int):
        port = rpc_port
    elif isinstance(rpc_port, str) and re.fullmatch(r"[0-9]+", rpc_port.strip()):
        port = int(rpc_port.strip())
    else:
        return None, "INVALID_RPC_PORT"
    if not (1 <= port <= 65535):
        return None, "INVALID_RPC_PORT"
    return port, None


def compile_runtime_kv_plan(
    runtime: str,
    *,
    slot_save_path: str = "/var/cache/ce-kv",
    ctk: str = "q8_0",
    ctv: str = "q8_0",
    is_hybrid_ssm_or_mtp: bool = False,
    ctx_checkpoints: int = 0,
    rpc_port: int | None = None,
    kv_mib: float = 0.0,
    vram_budget_mib: float = MAX_VRAM_MIB,
    num_keep: int = 256,
) -> dict[str, Any]:
    """Compile hardened single-GPU KV tiering configuration for supported runtimes."""
    if not isinstance(runtime, str) or not isinstance(ctk, str) or not isinstance(ctv, str):
        return {"ok": False, "runtime": str(runtime), "errors": ["UNSUPPORTED_RUNTIME"], "warnings": []}
    rt = runtime.lower().strip()
    ctk_n = ctk.lower().strip()
    ctv_n = ctv.lower().strip()
    errors: list[str] = []
    warnings: list[str] = []
    if isinstance(ctx_checkpoints, bool) or not isinstance(ctx_checkpoints, int) or ctx_checkpoints < 0:
        errors.append("INVALID_CTX_CHECKPOINTS")
        ctx_checkpoints = 0
    if (
        not isinstance(slot_save_path, str)
        or not slot_save_path.strip()
        or slot_save_path.startswith("-")
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in slot_save_path)
        or ".." in slot_save_path.replace("\\", "/").split("/")
    ):
        errors.append("INVALID_SLOT_SAVE_PATH")
    if not _valid_num(kv_mib) or not _valid_num(vram_budget_mib) or isinstance(num_keep, bool) or num_keep < 0:
        errors.append("INVALID_NUMERIC_CONFIG")
    if rt == "llama.cpp":
        if ctk_n == "q4_0":
            errors.append("LLAMACPP_CTK_Q4_0_BLOCKED_23470")
        if is_hybrid_ssm_or_mtp and ctv_n == "q4_0":
            errors.append("LLAMACPP_CTV_Q4_0_HYBRID_BLOCKED")
        parsed_port, port_err = _parse_rpc_port(rpc_port)
        if port_err:
            errors.append(port_err)
        elif parsed_port == 50052:
            errors.append("CVE_2026_34159_RPC_PORT_EXPOSED")
        if is_hybrid_ssm_or_mtp and ctx_checkpoints <= 0:
            errors.append("LLAMACPP_HYBRID_NEEDS_CTX_CHECKPOINTS_25913")
        args = [
            "--slot-save-path", slot_save_path, "--host", "127.0.0.1",
            "--cache-reuse", "256", "-ctk", ctk_n, "-ctv", ctv_n,
        ]
        if ctx_checkpoints > 0:
            args.extend(["--ctx-checkpoints", str(ctx_checkpoints)])
        return {
            "ok": not errors,
            "runtime": rt,
            "slot_dir_mode": "0700",
            "args": args,
            "errors": errors,
            "warnings": warnings,
        }
    if rt == "vllm":
        return {
            "ok": not errors,
            "runtime": rt,
            "lmcache": {
                "chunk_size": 256,
                "local_disk": slot_save_path,
                "extra_config": {"use_odirect": True, "disk_io_threads": 4},
                "enable_api_server_run_script": False,
            },
            "errors": errors,
            "warnings": warnings,
        }
    if rt == "ollama":
        if _valid_num(kv_mib) and _valid_num(vram_budget_mib) and kv_mib > vram_budget_mib:
            warnings.append("FAKE_SSD_SPILL_WARNING")
        return {
            "ok": not errors,
            "runtime": rt,
            "env": {"OLLAMA_KV_CACHE_TYPE": "q8_0"},
            "num_keep": num_keep,
            "errors": errors,
            "warnings": warnings,
        }
    return {"ok": False, "runtime": rt, "errors": ["UNSUPPORTED_RUNTIME"], "warnings": warnings}


class CraqChunkLedger:
    """Clean-room CRAQ-style CLEAN/DIRTY versioned chunk state tracker."""

    def __init__(self) -> None:
        self._entries: dict[str, dict[str, Any]] = {}

    def write_begin(self, key: str, digest: bytes) -> int:
        cur = self._entries.get(key)
        ver = 1 if cur is None else int(cur["pending_version"]) + 1
        self._entries[key] = {
            "state": "DIRTY",
            "pending_version": ver,
            "last_clean_version": None if cur is None else cur["last_clean_version"],
            "digest": digest,
        }
        return ver

    def commit(self, key: str, version: int) -> None:
        cur = self._entries[key]
        if cur["pending_version"] != version:
            raise ValueError(f"version mismatch for {key}: {version} != {cur['pending_version']}")
        cur["state"], cur["last_clean_version"] = "CLEAN", version

    def read(self, key: str) -> dict[str, Any]:
        cur = self._entries[key]
        return {
            "state": cur["state"],
            "version": cur["last_clean_version"],
            "needs_tail_query": cur["state"] == "DIRTY",
        }


class UsrbioRingBuffer:
    """Bounded 4 KiB-aligned Iov slice allocator and Ior submission ring."""

    def __init__(self, total_bytes: int, ring_depth: int = 8) -> None:
        if (
            isinstance(total_bytes, bool)
            or not isinstance(total_bytes, int)
            or total_bytes <= 0
            or total_bytes % ALIGN_BYTES != 0
            or isinstance(ring_depth, bool)
            or not isinstance(ring_depth, int)
            or ring_depth <= 0
        ):
            raise ValueError("total_bytes must be positive multiple of 4096 and ring_depth > 0")
        self.total_bytes, self.ring_depth, self._next_off = total_bytes, ring_depth, 0
        self._allocated: dict[int, int] = {}
        self._ring: deque[tuple[str, int, int]] = deque()

    def alloc(self, nbytes: int) -> int:
        if isinstance(nbytes, bool) or not isinstance(nbytes, int) or nbytes <= 0:
            raise ValueError("IOV_INVALID_SIZE")
        aligned = ((nbytes + ALIGN_BYTES - 1) // ALIGN_BYTES) * ALIGN_BYTES
        if self._next_off + aligned > self.total_bytes:
            raise MemoryError("IOV_OUT_OF_SPACE")
        off, self._next_off = self._next_off, self._next_off + aligned
        self._allocated[off] = aligned
        return off

    def free(self, offset: int) -> None:
        if offset not in self._allocated:
            raise ValueError(f"IOV_DOUBLE_OR_INVALID_FREE:{offset}")
        if any(entry[1] == offset for entry in self._ring):
            raise ValueError(f"IOV_FREE_IN_FLIGHT:{offset}")
        del self._allocated[offset]

    def submit(self, op: str, offset: int, length: int) -> None:
        if (
            offset not in self._allocated
            or isinstance(length, bool)
            or not isinstance(length, int)
            or length <= 0
            or length > self._allocated[offset]
        ):
            raise ValueError("IOR_BOUNDS_ERROR")
        if len(self._ring) >= self.ring_depth:
            raise RuntimeError("IOR_RING_FULL")
        self._ring.append((op, offset, length))

    def poll(self) -> tuple[str, int, int] | None:
        return self._ring.popleft() if self._ring else None


def _is_link_or_junction(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def _read_header_nofollow(path: Path) -> bytes:
    if _is_link_or_junction(path) or _is_link_or_junction(path.parent):
        raise PermissionError(f"SYMLINK_HEADER_FORBIDDEN:{path}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(str(path), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise PermissionError(f"NON_REGULAR_HEADER_FORBIDDEN:{path}")
        chunks: list[bytes] = []
        total = 0
        while total <= HEADER_SIZE:
            chunk = os.read(fd, (HEADER_SIZE + 1) - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="NVMe KV tiering & 3FSK header verifier.")
    grp = p.add_mutually_exclusive_group(required=True)
    grp.add_argument("--plan-json")
    grp.add_argument("--verify-header")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2
    try:
        if args.plan_json:
            cfg = json.loads(args.plan_json)
            if not isinstance(cfg, dict) or "runtime" not in cfg:
                raise ValueError("plan-json must be an object containing 'runtime'")
            rt = cfg.pop("runtime")
            res = compile_runtime_kv_plan(rt, **cfg)
        else:
            res = verify_3fsk_header(_read_header_nofollow(Path(args.verify_header)))
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "errors": [str(exc)]}, sort_keys=True, allow_nan=False))
        return 2
    print(json.dumps(res, sort_keys=True, allow_nan=False))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
