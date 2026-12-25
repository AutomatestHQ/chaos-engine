"""Clean-room inference compositor primitives for local runtimes.

Pure Python stdlib (no third-party deps, no copied upstream source).
Implements:
  1. Verify-row cost inequality & EXIT_YIELD_NATIVE (75) arbitrator.
  2. Zero-VRAM Neural Reflex rational discounted bandit, absorbing-refusal
     exponential probe (1..64), 3-token suffix history, and repetition veto.
  3. OECP-1 L0/L2 canonical multilingual tokenizer probe & XKV1 hybrid frame
     validator (KV + MLA + GatedDeltaNet) with host-RAM prefix cap.
  4. Lock-free single-writer Seqlock snapshot buffer (<=5-load reader).
  5. Anti-placebo ABBA benchmark receipt auditor.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import hashlib
import math
import struct
import zlib
from typing import Mapping, Sequence

EXIT_YIELD_NATIVE = 75
DEFAULT_VRAM_CAP_MIB = 4740
MAX_HOST_PREFIX_MIB = 2048
XKV_MAGIC = b"XKV1"
XKV_HEADER = struct.Struct("<4sBBHIIQ")  # magic, type, flags, rsv, seq, crc32, len
XKV_FRAME_DESC, XKV_FRAME_TOKENS, XKV_FRAME_CHUNK, XKV_FRAME_STATE, XKV_FRAME_END = (
    1,
    2,
    3,
    4,
    5,
)
CACHE_LINE_BYTES = 64
PAGE_BYTES = 4096

CANONICAL_MULTILINGUAL_PROBE: tuple[str, ...] = (
    "hello world",
    "azayak ya basha",
    "def f(x): return {'ok': True}",
)


@dataclass(frozen=True)
class CompositorDecision:
    mode: str
    exit_code: int
    reason: str
    draft_k: int = 0
    speedup: float = 1.0
    cost_ratio: float = 1.0


@dataclass(frozen=True)
class ReflexFeatures:
    context_pos: int
    prev_k: int
    accept_ema_permille: int
    margin_ema_permille: int
    topk_entropy_permille: int
    load_permille: int
    fast_slow_ratio_permille: int
    low_margin_risk_permille: int

    def as_tuple(self) -> tuple[int, ...]:
        return (
            self.context_pos,
            self.prev_k,
            self.accept_ema_permille,
            self.margin_ema_permille,
            self.topk_entropy_permille,
            self.load_permille,
            self.fast_slow_ratio_permille,
            self.low_margin_risk_permille,
        )


def _finite_num(v: object) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(float(v))


def arbitrate_speculative_mode(
    *,
    plain_step_ms: float,
    verify_width_ms_map: Mapping[int, float],
    draft_overhead_delta: float,
    expected_accepted_drafts: Mapping[int, float],
    native_mtp_or_myelin: bool = False,
    vram_required_mib: int = 0,
    vram_cap_mib: int = DEFAULT_VRAM_CAP_MIB,
    explicit_gpu_layers_set: bool = True,
    regression_tolerance: float = 0.02,
) -> CompositorDecision:
    """Apply verify-row cost inequality and fail-closed VRAM/native guards."""
    if not explicit_gpu_layers_set:
        return CompositorDecision("native", EXIT_YIELD_NATIVE, "MISSING_EXPLICIT_GPU_LAYERS")
    if not _finite_num(vram_required_mib) or not _finite_num(vram_cap_mib) or vram_required_mib < 0 or vram_cap_mib <= 0:
        return CompositorDecision("native", EXIT_YIELD_NATIVE, "INVALID_VRAM_BOUNDS")
    if vram_required_mib > vram_cap_mib:
        return CompositorDecision("native", EXIT_YIELD_NATIVE, "VRAM_BUDGET_EXCEEDED")
    if native_mtp_or_myelin:
        return CompositorDecision("native", EXIT_YIELD_NATIVE, "YIELD_NATIVE_SPECULATION")
    if not _finite_num(plain_step_ms) or plain_step_ms <= 0:
        return CompositorDecision("native", EXIT_YIELD_NATIVE, "INVALID_PLAIN_STEP_MS")
    if not _finite_num(draft_overhead_delta) or draft_overhead_delta < 0:
        return CompositorDecision("native", EXIT_YIELD_NATIVE, "INVALID_DRAFT_OVERHEAD")
    if not _finite_num(regression_tolerance) or regression_tolerance < 0:
        return CompositorDecision("native", EXIT_YIELD_NATIVE, "INVALID_REGRESSION_TOLERANCE")

    best_k = 0
    best_speedup = 1.0
    best_cw = 1.0
    for k in (1, 2, 3, 4):
        verify_ms = verify_width_ms_map.get(k)
        exp_a = expected_accepted_drafts.get(k)
        if not _finite_num(verify_ms) or not _finite_num(exp_a) or verify_ms <= 0 or exp_a < 0 or exp_a > k:
            continue
        c_w = verify_ms / plain_step_ms
        # Inequality: E[a] > c_W - 1 + delta
        net_gain = exp_a - (c_w - 1.0 + draft_overhead_delta)
        if net_gain <= 0.0:
            continue
        # S = N / (N - A + R*(c_W - 1 + delta)), normalized for R=1, N=1+exp_a
        n_tok = 1.0 + exp_a
        denom = n_tok - exp_a + (c_w - 1.0 + draft_overhead_delta)
        speedup = n_tok / denom if denom > 0 else 0.0
        if speedup > best_speedup:
            best_k, best_speedup, best_cw = k, speedup, c_w

    if best_k == 0 or best_speedup <= 1.0 + regression_tolerance:
        return CompositorDecision("native", EXIT_YIELD_NATIVE, "NO_PROFITABLE_DRAFT_WIDTH", 0, best_speedup, best_cw)
    return CompositorDecision("splice", 0, "DRAFT_PROFITABLE", best_k, best_speedup, best_cw)


def detect_repetition_loop(tokens: Sequence[int], min_period: int = 1, max_period: int = 8) -> bool:
    """Return True if the tail ends with 2 consecutive repeats of an n-gram (1..8)."""
    n = len(tokens)
    for p in range(max(1, min_period), max_period + 1):
        if n >= 2 * p and list(tokens[n - p : n]) == list(tokens[n - 2 * p : n - p]):
            return True
    return False


@dataclass
class NeuralReflex:
    """Rational 9/10 EMA bandit with absorbing-refusal probe and loop veto."""

    accept_num: int = 500
    accept_den: int = 1000
    margin_ema_permille: int = 500
    topk_entropy_permille: int = 500
    load_permille: int = 0
    fast_slow_ratio_permille: int = 1000
    low_margin_risk_permille: int = 0
    prev_k: int = 0
    context_pos: int = 0
    quiet_rounds: int = 0
    probe_interval: int = 1
    max_suffix_entries: int = 1024
    suffix_history: dict[tuple[int, int, int], list[int]] = field(default_factory=dict)
    recent_tokens: deque[int] = field(default_factory=lambda: deque(maxlen=32))

    @property
    def accept_ema_permille(self) -> int:
        return (self.accept_num * 1000) // self.accept_den if self.accept_den else 0

    def features(self) -> ReflexFeatures:
        return ReflexFeatures(
            context_pos=self.context_pos,
            prev_k=self.prev_k,
            accept_ema_permille=self.accept_ema_permille,
            margin_ema_permille=self.margin_ema_permille,
            topk_entropy_permille=self.topk_entropy_permille,
            load_permille=self.load_permille,
            fast_slow_ratio_permille=self.fast_slow_ratio_permille,
            low_margin_risk_permille=self.low_margin_risk_permille,
        )

    def _update_ema910(self, reward_scaled: int, scale: int) -> None:
        if scale <= 0:
            return
        rate = (reward_scaled * 1000) // scale
        self.accept_num = (9 * self.accept_num + rate) // 10
        self.accept_den = 1000

    def observe(
        self,
        *,
        offered: int,
        accepted: int,
        emitted_tokens: Sequence[int] = (),
        margin_permille: int | None = None,
        entropy_permille: int | None = None,
    ) -> None:
        self.context_pos += max(1, len(emitted_tokens))
        if margin_permille is not None:
            self.margin_ema_permille = (9 * self.margin_ema_permille + margin_permille) // 10
        if entropy_permille is not None:
            self.topk_entropy_permille = (9 * self.topk_entropy_permille + entropy_permille) // 10

        if len(self.recent_tokens) >= 3 and offered > 0:
            key = (self.recent_tokens[-3], self.recent_tokens[-2], self.recent_tokens[-1])
            if key in self.suffix_history:
                hist = self.suffix_history.pop(key)
            else:
                if self.max_suffix_entries > 0 and len(self.suffix_history) >= self.max_suffix_entries:
                    self.suffix_history.pop(next(iter(self.suffix_history)))
                hist = [0, 0]
            hist[0] += max(0, min(accepted, offered))
            hist[1] += offered
            if self.max_suffix_entries > 0:
                self.suffix_history[key] = hist

        self.recent_tokens.extend(emitted_tokens)
        if offered <= 0:
            # Absorbing-refusal guard: skip accept_ema decay when no draft was offered.
            self.quiet_rounds += 1
            return
        self.quiet_rounds = 0
        clamped = max(0, min(accepted, offered))
        self._update_ema910(clamped, offered)
        if clamped == 0:
            self.probe_interval = min(64, self.probe_interval * 2)
        else:
            self.probe_interval = 1

    def choose_k(self, max_k: int = 4) -> int:
        if max_k <= 0 or detect_repetition_loop(list(self.recent_tokens)):
            self.prev_k = 0
            return 0
        # Absorbing-refusal exponential probe (1, 2, 4, ..., 64).
        if self.quiet_rounds > 0 and self.quiet_rounds >= self.probe_interval:
            self.probe_interval = min(64, self.probe_interval * 2)
            self.quiet_rounds = 0
            self.prev_k = 1
            return 1
        # 3-token suffix history lookup when available.
        if len(self.recent_tokens) >= 3:
            key = (self.recent_tokens[-3], self.recent_tokens[-2], self.recent_tokens[-1])
            if key in self.suffix_history:
                hist = self.suffix_history.pop(key)
                self.suffix_history[key] = hist
                if hist[1] >= 2:
                    rate = (hist[0] * 1000) // hist[1]
                    k = 0 if rate < 250 else (1 if rate < 500 else (2 if rate < 750 else min(max_k, 4)))
                    self.prev_k = k
                    return k
        ema = self.accept_ema_permille
        k = 0 if ema < 250 else (1 if ema < 500 else (2 if ema < 750 else min(max_k, 4)))
        self.prev_k = k
        return k


def compute_oecp_fingerprint(
    *,
    probe_token_ids: Sequence[int],
    quant_codec: str,
    rope_style: str,
    n_layers: int,
    n_kv_heads: int,
    head_dim: int,
    gdn_recurrent_layers: int = 0,
    eos_token_ids: Sequence[int] = (),
) -> str:
    """SHA-256 over canonical multilingual probe IDs and model KV geometry."""
    h = hashlib.sha256()
    eos_sorted = sorted(int(x) for x in eos_token_ids)
    h.update(struct.pack("<II", len(probe_token_ids), len(eos_sorted)))
    for tid in probe_token_ids:
        h.update(struct.pack("<I", int(tid)))
    for eid in eos_sorted:
        h.update(struct.pack("<I", eid))
    meta = f"{quant_codec}|{rope_style}|{n_layers}|{n_kv_heads}|{head_dim}|{gdn_recurrent_layers}"
    h.update(meta.encode("utf-8"))
    return h.hexdigest()


def evaluate_xkv_admission(
    *,
    t_prefill_src_s: float,
    t_transfer_s: float,
    t_install_s: float,
    t_decode_dst_s: float,
    t_standalone_dst_s: float,
    prefix_mib: int,
    max_prefix_mib: int = MAX_HOST_PREFIX_MIB,
) -> tuple[bool, str]:
    """Check host-RAM prefix cap and disaggregated break-even inequality."""
    if isinstance(prefix_mib, bool) or isinstance(max_prefix_mib, bool) or not isinstance(prefix_mib, int) or not isinstance(max_prefix_mib, int) or prefix_mib < 0 or max_prefix_mib < 0:
        return False, "INVALID_PREFIX_MIB"
    timings = (t_prefill_src_s, t_transfer_s, t_install_s, t_decode_dst_s, t_standalone_dst_s)
    if any(not _finite_num(t) or float(t) < 0.0 for t in timings) or float(t_standalone_dst_s) <= 0.0:
        return False, "INVALID_TIMING"
    if prefix_mib > max_prefix_mib:
        return False, "HOST_PREFIX_CAP_EXCEEDED"
    total_disagg = t_prefill_src_s + t_transfer_s + t_install_s + t_decode_dst_s
    if total_disagg < t_standalone_dst_s:
        return True, "ADMITTED"
    return False, "SLOWER_THAN_STANDALONE"


def validate_xkv_stream(
    data: bytes,
    *,
    require_aligned: bool = True,
    max_prefix_bytes: int = MAX_HOST_PREFIX_MIB * 1024 * 1024,
) -> tuple[bool, str]:
    """Validate XKV1 framing: DESC -> TOKENS? -> (CHUNK | STATE)* -> END."""
    offset = 0
    total = len(data)
    state = "START"
    seen_end = False
    payload_bytes = 0
    while offset < total:
        if seen_end:
            return False, "TRAILING_BYTES"
        if total - offset < XKV_HEADER.size:
            return False, "TRUNCATED_HEADER"
        magic, ftype, _flags, _rsv, _seq, crc, plen = XKV_HEADER.unpack_from(data, offset)
        offset += XKV_HEADER.size
        if magic != XKV_MAGIC:
            return False, "BAD_MAGIC"
        if offset + plen > total:
            return False, "TRUNCATED_PAYLOAD"
        payload = data[offset : offset + plen]
        offset += plen
        if (zlib.crc32(payload) & 0xFFFFFFFF) != crc:
            return False, "CRC32_MISMATCH"
        payload_bytes += plen
        if payload_bytes > max_prefix_bytes:
            return False, "HOST_PREFIX_CAP_EXCEEDED"
        if require_aligned and ftype in (XKV_FRAME_CHUNK, XKV_FRAME_STATE):
            if plen % CACHE_LINE_BYTES != 0:
                return False, "UNALIGNED_CACHE_LINE"
            if plen >= PAGE_BYTES and plen % PAGE_BYTES != 0:
                return False, "UNALIGNED_PAGE"
        if state == "START":
            if ftype != XKV_FRAME_DESC:
                return False, "EXPECTED_DESC"
            state = "AFTER_DESC"
        elif state == "AFTER_DESC":
            if ftype == XKV_FRAME_TOKENS:
                state = "BODY"
            elif ftype in (XKV_FRAME_CHUNK, XKV_FRAME_STATE):
                state = "BODY"
            elif ftype == XKV_FRAME_END:
                seen_end = True
            else:
                return False, "INVALID_TRANSITION"
        elif state == "BODY":
            if ftype in (XKV_FRAME_CHUNK, XKV_FRAME_STATE):
                continue
            if ftype == XKV_FRAME_END:
                seen_end = True
            else:
                return False, "INVALID_TRANSITION"
    if not seen_end:
        return False, "MISSING_END"
    return True, "OK"


class SeqlockSnapshot:
    """Lock-free single-writer snapshot buffer with <=5-load non-blocking reader."""

    def __init__(self, initial: tuple[int, ...] = ()) -> None:
        self._seq = 0
        self._value = initial

    def write(self, value: tuple[int, ...]) -> None:
        self._seq += 1  # odd = writer active
        self._value = value
        self._seq += 1  # even = stable

    def simulate_mid_write(self) -> None:
        if self._seq % 2 == 0:
            self._seq += 1

    def read(self, max_loads: int = 5) -> tuple[int, ...] | None:
        loads = 0
        while loads + 3 <= max_loads:
            s1 = self._seq
            loads += 1
            if s1 & 1:
                return None  # fail open on odd seqlock without spinning
            val = self._value
            loads += 1
            s2 = self._seq
            loads += 1
            if s1 == s2:
                return val
        return None


def audit_benchmark_receipt(receipt: Mapping[str, object]) -> tuple[bool, str]:
    """Reject proxy-only, mismatched, degenerate, or non-ABBA benchmark receipts."""
    if receipt.get("proxy_only") is True:
        return False, "PROXY_ONLY_REJECTED"
    if str(receipt.get("order", "")).upper() != "ABBA":
        return False, "NON_ABBA_ORDER"
    expected_sha = receipt.get("expected_output_sha256")
    actual_sha = receipt.get("output_token_ids_sha256")
    if not isinstance(expected_sha, str) or not isinstance(actual_sha, str) or not expected_sha.strip() or expected_sha != actual_sha:
        return False, "OUTPUT_TOKEN_SHA_MISMATCH"
    tokens = receipt.get("output_token_ids")
    if isinstance(tokens, Sequence) and not isinstance(tokens, (str, bytes)) and tokens:
        try:
            ratio = len(set(tokens)) / len(tokens)
        except TypeError:
            return False, "DEGENERATE_UNIQUE_TOKEN_RATIO"
        if ratio < 0.15:
            return False, "DEGENERATE_UNIQUE_TOKEN_RATIO"
    else:
        raw_ratio = receipt.get("unique_token_ratio")
        if not _finite_num(raw_ratio) or not (0.15 <= float(raw_ratio) <= 1.0):
            return False, "DEGENERATE_UNIQUE_TOKEN_RATIO"
    return True, "VALID_RECEIPT"
