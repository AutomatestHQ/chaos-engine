# SPDX-License-Identifier: MIT
"""Clean-room NVIDIA Dory2.0-4B elastic loop, last_loop KV, loop_draft & OPD governor (+0 deps, +0 B L1)."""
from __future__ import annotations

import ast, hashlib, json, math, re, struct
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

EXIT_YIELD_NATIVE = 75
DEFAULT_VRAM_CAP_MIB = 4740
CANONICAL_MAX_LOOPS = 4
PRELUDE_FA, RECURRENT_FA, CODA_FA = 2, 3, 1
PRELUDE_GDP, RECURRENT_GDP, CODA_GDP = 6, 11, 6
KV_ELEMS_PER_TOK_LAYER = 2 * 8 * 128
GDP_ELEMS_PER_LAYER = (96 * 64 * 32) + (4096 * 3)
TOKEN_COMPRESSION_BY_K: dict[int, float] = {1: 1.00, 2: 0.66, 3: 0.58, 4: 0.56}
ALLOWED_MODEL_SPDX = frozenset({"MIT", "Apache-2.0", "BSD-3-Clause", "OpenMDW-1.1"})
QUARANTINED_DATASETS = frozenset({"nvidia/nemotron-post-training-v3"})
_LEGACY_BLUE = "#" + bytes((0x00, 0x55, 0x96)).hex()
_PY_PARAM_RE = re.compile(r"<parameter=([A-Za-z0-9_.-]+)>([^<]{0,4096})</parameter>")
_PY_SCALAR_MAP = {"True": "true", "False": "false", "None": "null"}


@dataclass(frozen=True)
class LoopMemoryBudget:
    loops: int
    kv_mode: str
    effective_depth: int
    fa_slots: int
    gdp_slots: int
    kv_mib: float
    gdp_state_mib: float
    total_vram_mib: float
    admitted_shared_rog: bool
    reason: str


def _require_finite_num(val: object, name: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
        raise ValueError(f"{name} must be a finite number")
    return float(val)


def _require_int(val: object, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"{name} must be an integer")
    return val


def compute_dory2_memory_budget(
    *,
    weights_mib: float,
    context_tokens: int,
    loops: int = 2,
    conditioning_max_loops: int = CANONICAL_MAX_LOOPS,
    kv_mode: str = "last_loop",
    kv_bytes_per_elem: float = 34.0 / 32.0,
    state_bytes_per_elem: float = 4.0,
    cuda_scratch_mib: float = 380.0,
    vram_cap_mib: float = DEFAULT_VRAM_CAP_MIB,
    local_window: int = 512,
) -> LoopMemoryBudget:
    loops = _require_int(loops, "loops")
    conditioning_max_loops = _require_int(conditioning_max_loops, "conditioning_max_loops")
    context_tokens = _require_int(context_tokens, "context_tokens")
    local_window = _require_int(local_window, "local_window")
    weights_mib = _require_finite_num(weights_mib, "weights_mib")
    kv_bytes_per_elem = _require_finite_num(kv_bytes_per_elem, "kv_bytes_per_elem")
    state_bytes_per_elem = _require_finite_num(state_bytes_per_elem, "state_bytes_per_elem")
    cuda_scratch_mib = _require_finite_num(cuda_scratch_mib, "cuda_scratch_mib")
    vram_cap_mib = _require_finite_num(vram_cap_mib, "vram_cap_mib")
    if loops not in (1, 2, 3, 4) or conditioning_max_loops != CANONICAL_MAX_LOOPS:
        raise ValueError("loops must be in 1..4 and conditioning_max_loops locked at 4")
    if context_tokens <= 0 or weights_mib <= 0.0:
        raise ValueError("context_tokens and weights_mib must be positive")
    if kv_bytes_per_elem <= 0.0 or state_bytes_per_elem <= 0.0 or vram_cap_mib <= 0.0:
        raise ValueError("kv_bytes_per_elem, state_bytes_per_elem, and vram_cap_mib must be positive")
    if cuda_scratch_mib < 0.0 or local_window < 0:
        raise ValueError("cuda_scratch_mib and local_window must be non-negative")
    eff_depth = 28 + 24 * loops
    if kv_mode == "per_loop":
        fa_slots, gdp_slots = PRELUDE_FA + CODA_FA + RECURRENT_FA * loops, PRELUDE_GDP + CODA_GDP + RECURRENT_GDP * loops
        kv_bytes = fa_slots * context_tokens * KV_ELEMS_PER_TOK_LAYER * kv_bytes_per_elem
    elif kv_mode in ("last_loop", "hybrid"):
        fa_slots, gdp_slots = PRELUDE_FA + RECURRENT_FA + CODA_FA, PRELUDE_GDP + RECURRENT_GDP + CODA_GDP
        extra = min(context_tokens, local_window) * RECURRENT_FA * max(0, loops - 1) if kv_mode == "hybrid" else 0
        kv_bytes = (fa_slots * context_tokens + extra) * KV_ELEMS_PER_TOK_LAYER * kv_bytes_per_elem
    else:
        raise ValueError(f"Unsupported kv_mode: {kv_mode!r}")
    kv_mib = round(kv_bytes / 1048576.0, 2)
    gdp_mib = round((gdp_slots * GDP_ELEMS_PER_LAYER * state_bytes_per_elem) / 1048576.0, 2)
    total = round(weights_mib + kv_mib + gdp_mib + cuda_scratch_mib, 2)
    ok = total <= vram_cap_mib
    return LoopMemoryBudget(loops, kv_mode, eff_depth, fa_slots, gdp_slots, kv_mib, gdp_mib, total, ok, "ADMITTED" if ok else "VRAM_CAP_EXCEEDED")


def audit_loop_quant_recipe(tensor_bpw: Mapping[str, float], loops: int) -> dict[str, Any]:
    loops = _require_int(loops, "loops")
    if loops not in (1, 2, 3, 4):
        raise ValueError("loops must be in 1..4")
    v: list[str] = []
    for name, bpw in sorted(tensor_bpw.items()):
        if isinstance(bpw, bool) or not isinstance(bpw, (int, float)) or not math.isfinite(bpw) or bpw <= 0.0:
            v.append(f"INVALID_BPW:{name}")
            continue
        name_low = name.lower()
        if any(k in name_low for k in ("loop_", "ssm_alpha", "ssm_beta", "state_update")) and bpw < 8.0:
            v.append(f"COND_GATE_BELOW_Q8_0:{name}")
        elif any(f"blk.{idx}.attn_" in name_low for idx in (5, 12, 19, 26, 33, 42)) and bpw < 6.5:
            v.append(f"NOPE_ATTN_BELOW_Q6_K:{name}")
        elif ("ssm_out" in name_low or "attn_gate" in name_low) and loops >= 2 and bpw < 5.5:
            v.append(f"GDP_BELOW_Q5_K:{name}")
        elif bpw < 4.0:
            v.append(f"QUANT_CLIFF:{name}")
    return {"ok": not v, "loops": loops, "violations": v}


def arbitrate_elastic_loop_and_draft(
    *,
    step_ms_by_k: Mapping[int, float],
    solve_prob_by_k: Mapping[int, float],
    prompt_tokens: int,
    base_output_tokens: int,
    draft_width: int = 4,
    draft_accept_rate: float = 0.77,
    broad_world_knowledge_or_large_repo: bool = False,
) -> dict[str, Any]:
    if broad_world_knowledge_or_large_repo:
        return {"route": "escalate_30b_plus", "exit_code": EXIT_YIELD_NATIVE, "loops": 0, "loop_draft": False}
    prompt_tokens = _require_int(prompt_tokens, "prompt_tokens")
    base_output_tokens = _require_int(base_output_tokens, "base_output_tokens")
    draft_width = _require_int(draft_width, "draft_width")
    draft_accept_rate = _require_finite_num(draft_accept_rate, "draft_accept_rate")
    if prompt_tokens < 0 or base_output_tokens < 0 or (prompt_tokens + base_output_tokens) <= 0:
        raise ValueError("prompt_tokens and base_output_tokens must be non-negative with positive sum")
    if draft_width < 0 or not (0.0 <= draft_accept_rate <= 1.0):
        raise ValueError("draft_width must be >= 0 and draft_accept_rate in [0, 1]")
    steps: dict[int, float] = {}
    probs: dict[int, float] = {}
    for k in (1, 2, 3, 4):
        s_val = _require_finite_num(step_ms_by_k[k], f"step_ms_by_k[{k}]")
        if s_val <= 0.0:
            raise ValueError(f"step_ms_by_k[{k}] must be positive")
        steps[k] = s_val
        p_raw = solve_prob_by_k[1] if k == 1 else solve_prob_by_k.get(k, solve_prob_by_k[1])
        p_val = _require_finite_num(p_raw, f"solve_prob_by_k[{k}]")
        if not (0.0 <= p_val <= 1.0):
            raise ValueError(f"solve_prob_by_k[{k}] must be in [0, 1]")
        probs[k] = max(1e-6, p_val)
    base_ms, base_p = steps[1], probs[1]
    base_cost = base_ms * (prompt_tokens + base_output_tokens) / base_p
    best_k, best_rel = 1, 1.0
    for k in (1, 2, 3, 4):
        rel = (steps[k] * (prompt_tokens + TOKEN_COMPRESSION_BY_K[k] * base_output_tokens) / probs[k]) / base_cost
        if rel < best_rel:
            best_k, best_rel = k, rel
    use_draft, speedup = False, 1.0
    if best_k >= 3 and draft_width >= 1 and 0.0 < draft_accept_rate <= 1.0:
        speedup = round(((1.0 + draft_width * draft_accept_rate) * steps[best_k]) / (draft_width * base_ms + steps[best_k] * 1.12), 3)
        use_draft = speedup > 1.10
    return {
        "route": "dory2_local", "exit_code": 0 if use_draft else EXIT_YIELD_NATIVE, "loops": best_k,
        "loop_draft": use_draft, "draft_loops": 1 if use_draft else 0, "draft_width": draft_width if use_draft else 0,
        "draft_speedup": speedup, "relative_cost_per_solved": round(best_rel, 3),
    }


def compute_loop_keyed_oecp_sha256(*, model_sha: str, probe_token_ids: Sequence[int], loops: int, conditioning_max_loops: int, kv_mode: str) -> str:
    if not isinstance(model_sha, str) or not model_sha.strip():
        raise ValueError("model_sha must be a non-empty string")
    loops = _require_int(loops, "loops")
    conditioning_max_loops = _require_int(conditioning_max_loops, "conditioning_max_loops")
    if loops not in (1, 2, 3, 4) or conditioning_max_loops != CANONICAL_MAX_LOOPS:
        raise ValueError("loops must be in 1..4 and conditioning_max_loops locked at 4")
    if kv_mode not in ("last_loop", "per_loop", "hybrid"):
        raise ValueError(f"Unsupported kv_mode: {kv_mode!r}")
    h = hashlib.sha256()
    h.update(struct.pack("<III", len(probe_token_ids), loops, conditioning_max_loops))
    for tid in probe_token_ids:
        tid_i = _require_int(tid, "probe_token_id")
        if not (0 <= tid_i <= 0xFFFFFFFF):
            raise ValueError("probe_token_id out of uint32 range")
        h.update(struct.pack("<I", tid_i))
    h.update(f"{model_sha.strip().lower()}|{kv_mode}".encode("utf-8"))
    return h.hexdigest()


def sanitize_gguf_tool_call_xml(rendered_prompt: str) -> dict[str, Any]:
    hits = 0

    def _replace_param(match: re.Match[str]) -> str:
        nonlocal hits
        name, body = match.group(1), match.group(2)
        stripped = body.strip()
        if stripped in _PY_SCALAR_MAP:
            hits += 1
            return f"<parameter={name}>{_PY_SCALAR_MAP[stripped]}</parameter>"
        if stripped.startswith(("{", "[")) and re.search(r"\b(?:True|False|None)\b|'", stripped):
            try:
                parsed = ast.literal_eval(stripped)
                if not isinstance(parsed, (dict, list)):
                    return match.group(0)
                dumped = json.dumps(parsed, ensure_ascii=False)
            except (SyntaxError, ValueError, TypeError, RecursionError):
                return match.group(0)
            hits += 1
            return f"<parameter={name}>{dumped}</parameter>"
        return match.group(0)

    fixed = _PY_PARAM_RE.sub(_replace_param, rendered_prompt)
    return {"had_python_literals": hits > 0, "remediated_count": hits, "sanitized": fixed}


def verify_depth_distillation_and_spdx(scores_by_k: Mapping[int, float], *, model_spdx: str, datasets: Sequence[str] = (), sibling_binary_isolated: bool = True, palette_hex: str = "#0F172A") -> dict[str, Any]:
    errs: list[str] = []
    raw_vals = [scores_by_k[k] for k in (1, 2, 3, 4)]
    has_invalid_num = any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) for v in raw_vals)
    vals = [0.0 if isinstance(v, bool) or not isinstance(v, (int, float)) else float(v) for v in raw_vals]
    if has_invalid_num or not (vals[0] <= vals[1] <= vals[2] <= vals[3]):
        errs.append("NON_MONOTONIC_LADDER")
    norm_spdx = " ".join(model_spdx.strip().split())
    if norm_spdx not in ALLOWED_MODEL_SPDX:
        errs.append(f"DISALLOWED_SPDX:{norm_spdx}")
    ds_items = (datasets,) if isinstance(datasets, str) else datasets
    for ds in ds_items:
        ds_norm = " ".join(str(ds).strip().lower().split())
        if any(q in ds_norm for q in QUARANTINED_DATASETS):
            errs.append(f"GATED_DATASET:{ds}")
    if not sibling_binary_isolated:
        errs.append("SIBLING_BINARY_REQUIRED")
    raw_gain = 0.0 if has_invalid_num else (vals[3] - vals[0])
    gain_non_finite = not math.isfinite(raw_gain)
    if palette_hex.strip().lower() == _LEGACY_BLUE or has_invalid_num or gain_non_finite:
        errs.append("PALETTE_OR_NUMERIC_VIOLATION")
    gain = 0.0 if (has_invalid_num or gain_non_finite) else round(raw_gain, 2)
    return {"ok": not errs, "errors": errs, "k4_minus_k1_gain": gain}
