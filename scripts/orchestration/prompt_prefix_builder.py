"""Split cacheable static prompt prefixes from volatile dynamic context + wire-protocol cache linter."""
from __future__ import annotations
import hashlib, json, re
from dataclasses import dataclass
from typing import Any

_VOLATILE_RES = (
    ("iso_timestamp", re.compile(r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")),
    ("uuid", re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\b", re.I)),
    ("tmp_path", re.compile(r"(?i)(?:/tmp/|/var/tmp/|c:\\temp\\|%TEMP%)")),
    ("pid_counter", re.compile(r"\bpid\s*[:=]\s*\d+\b", re.I)),
)
_MODEL_CACHE_FLOORS = {"haiku": 4096, "sonnet": 1024, "opus": 1024, "gemini": 2048, "gpt": 1024, "small": 512}

@dataclass(frozen=True)
class Section:
    name: str
    text: str

def canonical_tools_json(tools: list[dict[str, Any]]) -> str:
    """Serialize tool schemas deterministically with alphabetical ordering and sorted keys."""
    return json.dumps(sorted(tools, key=lambda t: str(t.get("name", ""))), sort_keys=True, separators=(",", ":"))

def lint_prefix_determinism(prefix_text: str, *, preserved_signatures: list[dict[str, Any]] | None = None) -> list[str]:
    findings = [name for name, pat in _VOLATILE_RES if pat.search(str(prefix_text or ""))]
    for blk in preserved_signatures or ():
        if blk.get("thought") and not blk.get("signature"):
            findings.append("missing_opaque_signature")
    return findings

def lint_cache_breakpoints(blocks: list[dict[str, Any]], *, model_family: str = "sonnet", inter_turn_gap_p90_s: float = 60.0) -> dict[str, Any]:
    """Enforce max 4 cache_control breakpoints, 20-block lookback, model floor & 5m vs 1h TTL."""
    bps = [i for i, b in enumerate(blocks) if b.get("cache_control")]
    errors: list[str] = []
    if len(bps) > 4:
        errors.append("too_many_breakpoints")
    if bps and (len(blocks) - 1 - min(bps)) > 20:
        errors.append("breakpoint_outside_20_block_lookback")
    floor = _MODEL_CACHE_FLOORS.get(model_family.casefold(), 1024)
    tokens = sum(int(b.get("tokens", (len(str(b.get("text", ""))) + 3) // 4)) for b in blocks)
    if bps and tokens < floor:
        errors.append(f"below_cache_floor:{tokens}<{floor}")
    ttl = "1h" if inter_turn_gap_p90_s > 300.0 else "5m"
    return {"ok": not errors, "errors": errors, "breakpoints": len(bps), "ttl": ttl, "prefix_tokens": tokens, "floor": floor}

def evaluate_warm_prefix_switch(p_warm: float, remaining_turns: int, *, cheap_ratio: float = 0.5, ttl_mode: str = "5m", summary_output_ratio: float = 0.0) -> dict[str, Any]:
    """Cache-Aware Model-Switching Break-Even Theorem (blocks mid-loop switches when warm)."""
    k = max(0, int(remaining_turns))
    p = max(0.0, float(p_warm))
    c_write = 2.0 if ttl_mode == "1h" else 1.25
    cost_warm = 0.10 * k * p
    cost_switch = cheap_ratio * (c_write + 0.10 * max(0, k - 1)) * p + 4.0 * summary_output_ratio * p
    if cheap_ratio >= 1.0:
        return {"allow_switch": p == 0.0, "cost_warm": round(cost_warm, 3), "cost_switch": round(cost_switch, 3), "breakeven_turns": float("inf")}
    breakeven_k = (cheap_ratio * (c_write - 0.10) + 4.0 * summary_output_ratio) / max(0.10 * (1.0 - cheap_ratio), 1e-9)
    allow = (p == 0.0) or (k > breakeven_k)
    return {"allow_switch": allow, "cost_warm": round(cost_warm, 3), "cost_switch": round(cost_switch, 3), "breakeven_turns": round(breakeven_k, 2)}

def build(static_sections: tuple[Section, ...] | list[Section], dynamic_context: str = "", *, tools: list[dict[str, Any]] | None = None) -> dict[str, str]:
    parts = [f"## {s.name}\n{s.text.strip()}" for s in static_sections]
    if tools:
        parts.append(f"## tools\n{canonical_tools_json(tools)}")
    prefix = "\n\n".join(parts)
    digest = hashlib.sha256(prefix.encode("utf-8")).hexdigest()
    assembled = prefix if not dynamic_context.strip() else f"{prefix}\n\n## dynamic\n{dynamic_context.strip()}"
    return {"prefix": prefix, "prefix_sha256": digest, "dynamic": dynamic_context, "prompt": assembled}
