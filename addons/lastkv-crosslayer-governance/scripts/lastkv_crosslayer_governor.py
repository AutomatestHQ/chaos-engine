"""Clean-room LastKV cross-layer donor KV-cache governor (Wave LKV, LKV-CE-E1).

Pure Python stdlib (+0 third-party runtime dependencies, 0 copied lines).
"""
from __future__ import annotations

from collections.abc import Sequence
import math
import re
from typing import Any
import unicodedata

PERMISSIVE_SPDX = frozenset({
    "mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "isc", "cc0-1.0", "openmdw-1.1",
})
RESTRICTED_WEIGHT_TOKENS = (
    "minimax-h3-community-license-agreement",
    "minimax-h3",
    "excluded-territories-us-eu-uk-kr",
)
NONCOMMERCIAL_DATASET_TOKENS = (
    "dl3dv-10k",
    "objaverse-mixed-nc-sa",
    "cc-by-nc",
    "non-commercial",
)
NONCOMMERCIAL_PERCEPTUAL_TOKENS = (
    "imagenet-non-commercial",
    "vgg19-imagenet",
)
_SPDX_SPLIT_RE = re.compile(r"\s+(?:and|or|with)\s+|[()]", re.IGNORECASE)


def _strip_invisible(text: str) -> str:
    nfkc = unicodedata.normalize("NFKC", text)
    return "".join(ch for ch in nfkc if unicodedata.category(ch) not in {"Cf", "Mn"})


def _has_control_chars(text: str) -> bool:
    return any(unicodedata.category(ch) == "Cc" for ch in text)


def _is_strict_int(val: object) -> bool:
    return type(val) is int


def _is_strict_num(val: object) -> bool:
    return type(val) in (int, float) and math.isfinite(float(val))


def _spdx_tokens(raw: str) -> list[str]:
    norm = _strip_invisible(raw).strip().lower()
    return [t.strip() for t in _SPDX_SPLIT_RE.split(norm) if t.strip()]


def _all_permissive_spdx(raw: str) -> bool:
    if not isinstance(raw, str) or _has_control_chars(raw):
        return False
    tokens = _spdx_tokens(raw)
    return bool(tokens) and all(not t.startswith("licenseref-") and t in PERMISSIVE_SPDX for t in tokens)


def merge_lse_zones(
    zones: Sequence[tuple[Sequence[float], float, float]],
) -> tuple[list[float], float]:
    """Merge disjoint attention zones via guarded online-softmax Log-Sum-Exp.

    Each entry is `(output_vec, lse_scalar, v_scale)`. Empty zones (`lse == -inf`)
    are skipped safely without NaN generation.
    """
    if not zones:
        return [], -math.inf
    dim = len(zones[0][0])
    if dim == 0:
        return [], -math.inf
    for idx, (vec, lse, v_scale) in enumerate(zones):
        if len(vec) != dim:
            raise ValueError(f"Zone {idx} dim {len(vec)} != {dim}")
        if isinstance(lse, bool) or not isinstance(lse, (int, float)) or math.isnan(float(lse)) or float(lse) == math.inf:
            raise ValueError(f"Invalid lse at zone {idx}: {lse}")
        if not _is_strict_num(v_scale):
            raise ValueError(f"Invalid v_scale at zone {idx}: {v_scale}")
        if float(lse) != -math.inf:
            for d, elem in enumerate(vec):
                if not _is_strict_num(elem):
                    raise ValueError(f"Invalid vec element at zone {idx}[{d}]: {elem}")

    max_lse = max(float(lse) for _, lse, _ in zones)
    if max_lse == -math.inf:
        return [0.0] * dim, -math.inf

    acc = [0.0] * dim
    z_sum = 0.0
    for vec, lse, v_scale in zones:
        lse_f = float(lse)
        if lse_f == -math.inf:
            continue
        w = math.exp(lse_f - max_lse)
        z_sum += w
        sw = w * float(v_scale)
        for d in range(dim):
            acc[d] += sw * float(vec[d])

    if z_sum <= 0.0:
        return [0.0] * dim, -math.inf
    inv_z = 1.0 / z_sum
    merged_out = [v * inv_z for v in acc]
    merged_lse = max_lse + math.log(z_sum)
    if not math.isfinite(merged_lse) or any(not math.isfinite(v) for v in merged_out):
        raise ValueError("LSE merge produced non-finite output")
    return merged_out, merged_lse


def plan_anchor_augmented_zones(
    total_tokens: int,
    chunk_size: int,
    num_layers: int,
    donor_layers: int = 1,
    sink_tokens: int = 4,
    pointer_anchor_tokens: int = 64,
    bytes_per_kv_elem: int = 2,
    num_kv_heads: int = 2,
    head_dim: int = 256,
) -> dict[str, Any]:
    """Size full-KV vs LastKV sliding_1c vs anchor-augmented 3-zone KV cache.

    Anchor-augmented 3-zone retains per-layer sink + high-entropy lexical/variable-tracking
    (RULER vt) anchors outside the 1C ring so multi-hop variable bindings survive N->1L compression.
    """
    int_args = (
        total_tokens, chunk_size, num_layers, donor_layers, sink_tokens,
        pointer_anchor_tokens, bytes_per_kv_elem, num_kv_heads, head_dim,
    )
    if not all(_is_strict_int(v) for v in int_args):
        raise ValueError("All sizing parameters must be strict integers")
    if total_tokens < 0 or chunk_size <= 0 or num_layers <= 0:
        raise ValueError("Invalid token/chunk/layer dimensions")
    if not (1 <= donor_layers <= num_layers):
        raise ValueError("donor_layers out of bounds")
    if sink_tokens < 0 or pointer_anchor_tokens < 0:
        raise ValueError("Anchor token counts must be non-negative")
    if bytes_per_kv_elem <= 0 or num_kv_heads <= 0 or head_dim <= 0:
        raise ValueError("KV element/head dimensions must be positive")

    bytes_per_tok_layer = 2 * num_kv_heads * head_dim * bytes_per_kv_elem
    full_kv_bytes = total_tokens * num_layers * bytes_per_tok_layer

    non_donor = num_layers - donor_layers
    local_ring = min(total_tokens, chunk_size)
    far_tokens = max(0, total_tokens - local_ring)
    kept_anchors = min(far_tokens, sink_tokens + pointer_anchor_tokens)

    donor_bytes = total_tokens * donor_layers * bytes_per_tok_layer
    sliding_1c_bytes = donor_bytes + local_ring * non_donor * bytes_per_tok_layer
    anchor_extra_bytes = kept_anchors * non_donor * bytes_per_tok_layer
    anchor_3zone_bytes = sliding_1c_bytes + anchor_extra_bytes

    extra_vs_full_pct = (anchor_extra_bytes / full_kv_bytes * 100.0) if full_kv_bytes else 0.0
    return {
        "full_kv_bytes": full_kv_bytes,
        "sliding_1c_bytes": sliding_1c_bytes,
        "anchor_3zone_bytes": anchor_3zone_bytes,
        "anchor_extra_bytes": anchor_extra_bytes,
        "kept_far_anchors_per_layer": kept_anchors,
        "compression_ratio_sliding_1c": round(full_kv_bytes / sliding_1c_bytes, 4) if sliding_1c_bytes else 1.0,
        "compression_ratio_anchor_3zone": round(full_kv_bytes / anchor_3zone_bytes, 4) if anchor_3zone_bytes else 1.0,
        "extra_vs_full_pct": round(extra_vs_full_pct, 4),
        "vt_anchor_budget_ok": extra_vs_full_pct < 3.0,
    }


def arbitrate_concurrency_crossover(
    batch_size: int,
    seq_len: int,
    free_vram_mib: float,
    model_weights_mib: float,
    full_kv_kib_per_tok: float,
    donor_kv_kib_per_tok: float,
    b1_decode_ratio: float = 0.83,
    cold_prefill_ratio: float = 9.54,
    prefix_cached: bool = True,
    cuda_reserve_mib: float = 380.0,
) -> dict[str, Any]:
    """Arbitrate full-KV vs 1L donor sharing across HBM walls, B=1 latency, and cold-prefill cliffs."""
    if not (_is_strict_int(batch_size) and _is_strict_int(seq_len)):
        raise ValueError("batch_size and seq_len must be strict integers")
    if not isinstance(prefix_cached, bool):
        raise ValueError("prefix_cached must be bool")
    nums = (
        free_vram_mib, model_weights_mib, full_kv_kib_per_tok, donor_kv_kib_per_tok,
        b1_decode_ratio, cold_prefill_ratio, cuda_reserve_mib,
    )
    if not all(_is_strict_num(v) for v in nums):
        raise ValueError("All numeric rates and memory bounds must be finite numbers")
    if (
        batch_size <= 0
        or seq_len <= 0
        or full_kv_kib_per_tok <= 0
        or donor_kv_kib_per_tok <= 0
        or free_vram_mib < 0
        or model_weights_mib < 0
        or cuda_reserve_mib < 0
        or b1_decode_ratio <= 0
        or cold_prefill_ratio <= 0
    ):
        raise ValueError("Batch, sequence length, and KV rates must be positive")

    avail_kv_mib = float(free_vram_mib) - (float(model_weights_mib) + float(cuda_reserve_mib))
    flags: list[str] = []
    if not prefix_cached and float(cold_prefill_ratio) > 2.0:
        flags.append("COLD_PREFILL_CLIFF_GUARD")

    if avail_kv_mib <= 0.0:
        flags.append("WEIGHTS_EXCEED_VRAM")
        return {
            "activate_donor": False,
            "mode": "REJECT",
            "reason": "WEIGHTS_EXCEED_VRAM",
            "flags": flags,
            "max_full_kv_batch": 0,
            "max_donor_kv_batch": 0,
        }

    full_seq_mib = (seq_len * float(full_kv_kib_per_tok)) / 1024.0
    donor_seq_mib = (seq_len * float(donor_kv_kib_per_tok)) / 1024.0
    max_full_b = int(math.floor(avail_kv_mib / full_seq_mib))
    max_donor_b = int(math.floor(avail_kv_mib / donor_seq_mib))

    if batch_size == 1 and batch_size <= max_full_b and float(b1_decode_ratio) < 1.0:
        flags.append("B1_LATENCY_REGRESSION_GUARD")
        return {
            "activate_donor": False,
            "mode": "FULL_KV",
            "reason": "B1_LATENCY_REGRESSION_GUARD",
            "flags": flags,
            "max_full_kv_batch": max_full_b,
            "max_donor_kv_batch": max_donor_b,
        }

    if batch_size <= max_full_b:
        return {
            "activate_donor": False,
            "mode": "FULL_KV",
            "reason": "FULL_KV_FITS_HBM",
            "flags": flags,
            "max_full_kv_batch": max_full_b,
            "max_donor_kv_batch": max_donor_b,
        }

    if batch_size <= max_donor_b:
        if "COLD_PREFILL_CLIFF_GUARD" in flags:
            return {
                "activate_donor": False,
                "mode": "HOLD_COLD_PREFILL",
                "reason": "COLD_PREFILL_CLIFF_GUARD",
                "flags": flags,
                "max_full_kv_batch": max_full_b,
                "max_donor_kv_batch": max_donor_b,
            }
        return {
            "activate_donor": True,
            "mode": "DONOR_1L",
            "reason": "HBM_WALL_CROSSOVER_ACTIVATED",
            "flags": flags,
            "max_full_kv_batch": max_full_b,
            "max_donor_kv_batch": max_donor_b,
        }

    flags.append("DONOR_KV_EXCEEDS_VRAM")
    return {
        "activate_donor": False,
        "mode": "REJECT",
        "reason": "DONOR_KV_EXCEEDS_VRAM",
        "flags": flags,
        "max_full_kv_batch": max_full_b,
        "max_donor_kv_batch": max_donor_b,
    }


def audit_lastkv_provenance_and_supply_chain(
    checkpoint_id: str,
    declared_hf_license: str,
    upstream_weights_spdx: str,
    dataset_spdx: str,
    perceptual_loss_spdx: str = "none",
    http_status: int = 200,
    vllm_monkey_patch: bool = False,
    trust_remote_code: bool = False,
    apache2_overlay_attributed: bool = True,
) -> dict[str, Any]:
    """Fail-closed 4-axis SPDX, tag-laundering, HTTP-401, monkey-patch, and RCE firewall."""
    reasons: list[str] = []
    if any(_has_control_chars(str(x)) for x in (checkpoint_id, declared_hf_license, upstream_weights_spdx, dataset_spdx, perceptual_loss_spdx)):
        reasons.append("CONTROL_CHAR_IN_PROVENANCE_INPUT")

    hf_perm = _all_permissive_spdx(str(declared_hf_license))
    wt_norm = _strip_invisible(str(upstream_weights_spdx)).strip().lower()
    wt_perm = _all_permissive_spdx(str(upstream_weights_spdx))
    ds_norm = _strip_invisible(str(dataset_spdx)).strip().lower()
    ds_perm = _all_permissive_spdx(str(dataset_spdx))
    pl_norm = _strip_invisible(str(perceptual_loss_spdx)).strip().lower()
    pl_perm = pl_norm == "none" or _all_permissive_spdx(str(perceptual_loss_spdx))
    cid_norm = _strip_invisible(str(checkpoint_id)).strip().lower()

    if not hf_perm:
        reasons.append(f"DISALLOWED_DECLARED_HF_LICENSE:{declared_hf_license}")

    if any(tok in wt_norm for tok in RESTRICTED_WEIGHT_TOKENS) or ("lastkv-h3" in cid_norm and not wt_perm):
        if hf_perm:
            reasons.append("HF_TAG_LAUNDERING_OVER_RESTRICTED_BASE_WEIGHTS")
        reasons.append("TERRITORY_RESTRICTED_WEIGHTS_AND_OUTPUTS")
    elif not wt_perm:
        reasons.append(f"DISALLOWED_UPSTREAM_WEIGHTS_SPDX:{upstream_weights_spdx}")

    if any(tok in ds_norm for tok in NONCOMMERCIAL_DATASET_TOKENS):
        if hf_perm:
            reasons.append("HF_TAG_LAUNDERING_OVER_NC_DATASET")
        reasons.append("NONCOMMERCIAL_DATASET_TAINT")
    elif not ds_perm:
        reasons.append(f"DISALLOWED_DATASET_SPDX:{dataset_spdx}")

    if any(tok in pl_norm for tok in NONCOMMERCIAL_PERCEPTUAL_TOKENS):
        reasons.append("NONCOMMERCIAL_PERCEPTUAL_LOSS_TAINT")
    elif not pl_perm:
        reasons.append(f"DISALLOWED_PERCEPTUAL_LOSS_SPDX:{perceptual_loss_spdx}")

    if not _is_strict_int(http_status) or http_status < 100:
        reasons.append(f"INVALID_HTTP_STATUS:{http_status}")
    elif http_status in (401, 403):
        reasons.append(f"GATED_OR_PRIVATE_CHECKPOINT_HTTP_{http_status}")
    elif not (200 <= http_status < 300):
        reasons.append(f"UNVERIFIABLE_CHECKPOINT_HTTP_{http_status}")

    if vllm_monkey_patch:
        reasons.append("SITE_PACKAGES_MONKEY_PATCH_FORBIDDEN")
    if trust_remote_code:
        reasons.append("TRUST_REMOTE_CODE_RCE_FORBIDDEN")
    if apache2_overlay_attributed is not True:
        reasons.append("MISSING_23_FILE_APACHE2_VLLM_OVERLAY_NOTICE")

    return {
        "checkpoint_id": checkpoint_id,
        "allowed": len(reasons) == 0,
        "reasons": reasons,
    }
