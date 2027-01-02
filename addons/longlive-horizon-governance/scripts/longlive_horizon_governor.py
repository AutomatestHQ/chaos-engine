"""Clean-room LongLive horizon governance (Wave LLV, pure Python stdlib)."""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Mapping, Sequence

ALLOWED_CODE_SPDX = frozenset({"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC"})
ALLOWED_WEIGHTS_SPDX = frozenset({"Apache-2.0", "MIT", "OpenRAIL-M"})
ALLOWED_DATASET_SPDX = frozenset({"CC0-1.0", "MIT", "Apache-2.0", "Public-Domain"})
ALWAYS_BLOCKED_SPDX_TOKENS = ("minimax-h3-community-license-agreement",)
BLOCKED_SPDX_TOKENS = (
    "minimax-h3-community-license-agreement",
    "cc-by-4.0",
    "cc-by-nc",
    "non-commercial",
)
HEX40_RE = re.compile(r"^[0-9a-f]{40}$")


@dataclass(frozen=True)
class GateResult:
    allowed: bool
    reasons: tuple[str, ...]


def evaluate_split_spdx(
    code_spdx: str,
    weights_spdx: str,
    dataset_spdx: str,
    commit_sha: str,
    commercial_target: bool = True,
) -> GateResult:
    if not isinstance(commercial_target, bool):
        raise ValueError("commercial_target must be a bool")
    reasons: list[str] = []
    if not HEX40_RE.match((commit_sha or "").strip()):
        reasons.append("UNVERIFIED_COMMIT_SHA")
    code_clean = " ".join((code_spdx or "").strip().split())
    weights_clean = " ".join((weights_spdx or "").strip().split())
    dataset_clean = " ".join((dataset_spdx or "").strip().split())
    for field_name, val in (
        ("code_spdx", code_clean),
        ("weights_spdx", weights_clean),
        ("dataset_spdx", dataset_clean),
    ):
        norm = val.lower()
        norm_slug = re.sub(r"[\s_-]+", "-", norm)
        if not norm or norm in {"unknown", "noassertion", "none"}:
            reasons.append(f"MISSING_{field_name.upper()}")
        blocked_tokens = BLOCKED_SPDX_TOKENS if commercial_target else ALWAYS_BLOCKED_SPDX_TOKENS
        if any(tok in norm or tok in norm_slug for tok in blocked_tokens):
            reasons.append(f"BLOCKED_{field_name.upper()}:{val}")
    if code_clean not in ALLOWED_CODE_SPDX:
        reasons.append(f"DISALLOWED_CODE_SPDX:{code_clean}")
    if commercial_target and weights_clean not in ALLOWED_WEIGHTS_SPDX:
        reasons.append(f"DISALLOWED_WEIGHTS_SPDX:{weights_clean}")
    if commercial_target and dataset_clean not in ALLOWED_DATASET_SPDX:
        reasons.append(f"DISALLOWED_DATASET_SPDX:{dataset_clean}")
    return GateResult(allowed=len(reasons) == 0, reasons=tuple(reasons))


def plan_balanced_halo_shards(
    total_frames: int,
    num_shards: int,
    halo_frames: int,
    clean_ratio: float = 0.5,
    max_halo_cost_ratio: float = 0.15,
) -> dict[str, object]:
    if (
        isinstance(total_frames, bool)
        or isinstance(num_shards, bool)
        or not isinstance(total_frames, int)
        or not isinstance(num_shards, int)
        or total_frames <= 0
        or num_shards <= 0
    ):
        raise ValueError("total_frames and num_shards must be positive integers")
    if num_shards > total_frames:
        raise ValueError("num_shards must not exceed total_frames")
    if isinstance(halo_frames, bool) or not isinstance(halo_frames, int) or halo_frames < 0:
        raise ValueError("halo_frames must be a non-negative integer")
    if (
        isinstance(clean_ratio, bool)
        or not isinstance(clean_ratio, (int, float))
        or not math.isfinite(clean_ratio)
        or not (0.0 <= float(clean_ratio) <= 1.0)
    ):
        raise ValueError("clean_ratio must be a finite number in [0.0, 1.0]")
    if (
        isinstance(max_halo_cost_ratio, bool)
        or not isinstance(max_halo_cost_ratio, (int, float))
        or not math.isfinite(max_halo_cost_ratio)
        or float(max_halo_cost_ratio) < 0.0
    ):
        raise ValueError("max_halo_cost_ratio must be a finite non-negative number")
    base, rem = divmod(total_frames, num_shards)
    shards = []
    cursor = 0
    total_halo = 0
    for idx in range(num_shards):
        span = base + (1 if idx < rem else 0)
        start = cursor
        end = cursor + span
        left_halo = halo_frames if idx > 0 else 0
        right_halo = halo_frames if idx < num_shards - 1 else 0
        load_start = max(0, start - left_halo)
        load_end = min(total_frames, end + right_halo)
        total_halo += (start - load_start) + (load_end - end)
        clean_count = int(round(span * clean_ratio))
        shards.append({
            "shard_id": idx,
            "core_start": start,
            "core_end": end,
            "load_start": load_start,
            "load_end": load_end,
            "clean_frames": clean_count,
            "noisy_frames": span - clean_count,
        })
        cursor = end
    ratio = total_halo / float(total_frames)
    return {
        "shards": shards,
        "total_halo_frames": total_halo,
        "halo_cost_ratio": round(ratio, 6),
        "within_budget": ratio <= max_halo_cost_ratio,
    }


_FALSEY_STRINGS = frozenset({"", "0", "false", "no", "off"})


def _is_enabled_flag(val: object) -> bool:
    if val is None or val is False:
        return False
    if isinstance(val, str):
        return val.strip().lower() not in _FALSEY_STRINGS
    if isinstance(val, (int, float)):
        return val != 0
    return bool(val)


def audit_checkpoint_and_config_parity(
    load_flags: Mapping[str, object],
    env_vars: Mapping[str, str],
    base_config: Mapping[str, object],
    copied_config: Mapping[str, object],
    required_keys: Sequence[str] = ("sink_size", "local_attn_size", "num_frame_per_block"),
) -> GateResult:
    reasons: list[str] = []
    if load_flags.get("weights_only") is not True:
        reasons.append("UNSAFE_WEIGHTS_ONLY_FALSE")
    for env_k, env_v in env_vars.items():
        if str(env_k).strip().upper() == "TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD":
            if str(env_v).strip().lower() not in _FALSEY_STRINGS:
                reasons.append("UNSAFE_ENV_FORCE_NO_WEIGHTS_ONLY")
                break
    lora_ckpt = load_flags.get("lora_ckpt")
    has_lora_ckpt = bool(lora_ckpt.strip()) if isinstance(lora_ckpt, str) else bool(lora_ckpt)
    if _is_enabled_flag(load_flags.get("merge_lora")) and has_lora_ckpt:
        reasons.append("DOUBLE_LORA_MERGE_AND_CKPT")
    if _is_enabled_flag(load_flags.get("cast_quantized_buffers_to_dtype")):
        reasons.append("QUANTIZED_BUFFER_DTYPE_CORRUPTION")
    missing_from_copy = [k for k in base_config.keys() if k not in copied_config]
    if missing_from_copy:
        reasons.append("DROPPED_COPY_KEYS:" + ",".join(sorted(missing_from_copy)))
    mutated_in_copy = [
        k for k in base_config.keys() if k in copied_config and copied_config[k] != base_config[k]
    ]
    if mutated_in_copy:
        reasons.append("MUTATED_COPY_KEYS:" + ",".join(sorted(mutated_in_copy)))
    missing_required = [k for k in required_keys if k not in copied_config or copied_config.get(k) is None]
    if missing_required:
        reasons.append("MISSING_REQUIRED_KEYS:" + ",".join(sorted(missing_required)))
    return GateResult(allowed=len(reasons) == 0, reasons=tuple(reasons))
