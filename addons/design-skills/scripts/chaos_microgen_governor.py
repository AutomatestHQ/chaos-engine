"""Wave CMG-CE-E1: .cmg1 cartridge codec, CopyAST-PDA transducer, entropy gate & firewall."""
from __future__ import annotations

import hashlib
import math
import os
import re
import stat
import struct
from dataclasses import dataclass
from typing import Dict, List, Mapping, Sequence, Tuple

CMG1_MAGIC = b"CMG1"
CMG1_VERSION = 1
MAX_CARTRIDGE_BYTES = 1_048_576
CMG_ABSTAIN_EXIT_CODE = 75
O200K_VOCAB_SIZE = 200_019
ROG_VRAM_CAP_MIB = 4740
ALLOWED_SPDX = frozenset({"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC"})
FORBIDDEN_BRAND_TOKENS = ("scify", "daynamic")
FORBIDDEN_LEGACY_HEX = bytes((0x00, 0x55, 0x96)).hex()
HEADER_FMT = "<4sHHII32s"
HEADER_SIZE = struct.calcsize(HEADER_FMT)
O200K_RE = re.compile(r'[A-Za-z_][A-Za-z0-9_]*|[0-9]{1,3}|"[^"]*"|[^\sA-Za-z0-9_]+')
_SYMBOL_SLOT_RE = re.compile(r"@[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True)
class CartridgeHeader:
    version: int
    arch_id: int
    payload_len: int
    family_count: int
    sha256_hex: str


def encode_cmg1(payload: bytes, arch_id: int = 2, family_count: int = 4) -> bytes:
    """Encode payload into a signed-metadata .cmg1 binary cartridge (< 1 MiB)."""
    if isinstance(arch_id, bool) or not isinstance(arch_id, int) or not (0 <= arch_id <= 0xFFFF):
        raise ValueError("arch_id must be a uint16 integer")
    if isinstance(family_count, bool) or not isinstance(family_count, int) or not (0 <= family_count <= 0xFFFFFFFF):
        raise ValueError("family_count must be a uint32 integer")
    if len(payload) + HEADER_SIZE >= MAX_CARTRIDGE_BYTES:
        raise ValueError(f"Cartridge exceeds {MAX_CARTRIDGE_BYTES} B hard cap")
    digest = hashlib.sha256(payload).digest()
    hdr = struct.pack(HEADER_FMT, CMG1_MAGIC, CMG1_VERSION, arch_id, len(payload), family_count, digest)
    return hdr + payload


def decode_cmg1_bytes(raw: bytes) -> Tuple[CartridgeHeader, bytes]:
    if len(raw) >= MAX_CARTRIDGE_BYTES:
        raise ValueError("Cartridge size >= 1,048,576 B")
    if len(raw) < HEADER_SIZE:
        raise ValueError("Truncated CMG1 header")
    magic, ver, arch_id, plen, fcnt, digest = struct.unpack(HEADER_FMT, raw[:HEADER_SIZE])
    if magic != CMG1_MAGIC or ver != CMG1_VERSION:
        raise ValueError("Invalid CMG1 magic or version")
    payload = raw[HEADER_SIZE:]
    if len(payload) != plen:
        raise ValueError("Payload length mismatch")
    if hashlib.sha256(payload).digest() != digest:
        raise ValueError("SHA-256 integrity check failed")
    return CartridgeHeader(ver, arch_id, plen, fcnt, digest.hex()), payload


def load_cmg1_nofollow(path: str) -> Tuple[CartridgeHeader, bytes]:
    """Safely open a regular .cmg1 file using O_NOFOLLOW."""
    if "\x00" in path:
        raise ValueError("Cartridge path contains NUL byte")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("Cartridge path is not a regular file")
        if st.st_size >= MAX_CARTRIDGE_BYTES:
            raise ValueError("Cartridge file exceeds 1,048,576 B")
        chunks: List[bytes] = []
        total_read = 0
        while True:
            b = os.read(fd, 65536)
            if not b:
                break
            total_read += len(b)
            if total_read >= MAX_CARTRIDGE_BYTES:
                raise ValueError("Cartridge file exceeds 1,048,576 B")
            chunks.append(b)
    finally:
        os.close(fd)
    return decode_cmg1_bytes(b"".join(chunks))


def embedding_impossibility_bytes(vocab: int = O200K_VOCAB_SIZE, dim: int = 64, bpw: float = 1.58) -> Dict[str, object]:
    """Prove why a 200k-vocab embedding table cannot fit inside a 1 MiB L2 cartridge."""
    if isinstance(vocab, bool) or not isinstance(vocab, int) or vocab <= 0:
        raise ValueError("vocab must be a positive integer")
    if isinstance(dim, bool) or not isinstance(dim, int) or dim <= 0:
        raise ValueError("dim must be a positive integer")
    if isinstance(bpw, bool) or not isinstance(bpw, (int, float)) or not math.isfinite(bpw) or bpw <= 0.0:
        raise ValueError("bpw must be a finite positive number")
    total_bits = vocab * dim * float(bpw)
    total_bytes = math.ceil(total_bits / 8.0)
    return {
        "vocab": vocab,
        "dim": dim,
        "bits_per_weight": float(bpw),
        "embedding_bytes": total_bytes,
        "fits_in_1mib": total_bytes < MAX_CARTRIDGE_BYTES,
        "l2_2mib_ratio": round(total_bytes / (2 * 1024 * 1024), 3),
    }


def shannon_entropy_bits(logits: Sequence[float]) -> float:
    if not logits:
        return 0.0
    vals: List[float] = []
    for x in logits:
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
            raise ValueError("logits must contain finite numbers")
        vals.append(float(x))
    m = max(vals)
    exps = [math.exp(x - m) for x in vals]
    s = sum(exps)
    h = -sum((e / s) * math.log2(max(e / s, 1e-12)) for e in exps)
    return 0.0 if h <= 0.0 else h


def entropy_gate(logits: Sequence[float], tau_bits: float = 1.50) -> Dict[str, object]:
    if isinstance(tau_bits, bool) or not isinstance(tau_bits, (int, float)) or not math.isfinite(tau_bits) or tau_bits < 0.0:
        raise ValueError("tau_bits must be a finite non-negative number")
    if not logits:
        return {"decision": "CMG_ABSTAIN", "exit_code": CMG_ABSTAIN_EXIT_CODE, "entropy_bits": 0.0}
    h = shannon_entropy_bits(logits)
    if not math.isfinite(h) or h > float(tau_bits):
        return {"decision": "CMG_ABSTAIN", "exit_code": CMG_ABSTAIN_EXIT_CODE, "entropy_bits": round(h, 4)}
    return {"decision": "CMG_ACCEPT", "exit_code": 0, "entropy_bits": round(h, 4)}


def transduce_copy_ast(template: str, symbols: Mapping[str, str]) -> str:
    """Pushdown-style pointer-copy transducer resolving @sym slots in one pass."""
    for key in symbols:
        if not isinstance(key, str) or not _SYMBOL_SLOT_RE.fullmatch(key):
            raise ValueError(f"Symbol pointer must match @identifier: {key}")

    def _replace(match: re.Match[str]) -> str:
        slot = match.group(0)
        if slot not in symbols:
            raise ValueError(f"Unresolved pointer-copy symbol in AST output: {slot}")
        return str(symbols[slot])

    return _SYMBOL_SLOT_RE.sub(_replace, template)


def estimate_o200k_tokens(text: str) -> int:
    return sum(max(1, math.ceil(len(m.group(0)) / 4.5)) if len(m.group(0)) > 6 else 1 for m in O200K_RE.finditer(text))


def check_cleanroom_firewall(
    spdx: str,
    identifier_text: str,
    distillation_vram_mib: int,
    uses_pickle: bool = False,
) -> Dict[str, object]:
    reasons: List[str] = []
    norm_spdx = " ".join(spdx.strip().split())
    if norm_spdx not in ALLOWED_SPDX:
        reasons.append(f"disallowed_spdx:{norm_spdx}")
    low = " ".join(identifier_text.lower().split())
    compact = re.sub(r"[^a-z0-9]+", "", identifier_text.lower())
    for tok in FORBIDDEN_BRAND_TOKENS:
        if tok in low or tok in compact:
            reasons.append(f"forbidden_brand:{tok}")
    if FORBIDDEN_LEGACY_HEX in low or FORBIDDEN_LEGACY_HEX in compact:
        reasons.append("forbidden_legacy_blue")
    if uses_pickle:
        reasons.append("unsafe_pickle")
    if isinstance(distillation_vram_mib, bool) or not isinstance(distillation_vram_mib, int) or distillation_vram_mib < 0:
        reasons.append("invalid_vram_mib")
    elif distillation_vram_mib > ROG_VRAM_CAP_MIB:
        reasons.append("vram_cap_exceeded")
    return {"ok": len(reasons) == 0, "reasons": reasons, "l1_budget_delta_bytes": 0}


def median_of_3_gate(runs_ms: Sequence[float], max_ms: float = 50.0) -> Dict[str, object]:
    if len(runs_ms) != 3:
        raise ValueError("Exactly 3 runs required")
    if isinstance(max_ms, bool) or not isinstance(max_ms, (int, float)) or not math.isfinite(max_ms) or max_ms <= 0.0:
        raise ValueError("max_ms must be a finite positive number")
    vals: List[float] = []
    for x in runs_ms:
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x < 0.0:
            raise ValueError("runs_ms must contain finite non-negative numbers")
        vals.append(float(x))
    med = sorted(vals)[1]
    return {"ok": med <= float(max_ms), "median_ms": round(med, 3), "max_ms": float(max_ms)}
