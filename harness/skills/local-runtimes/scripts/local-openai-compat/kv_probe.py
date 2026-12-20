#!/usr/bin/env python3
"""Read-only KV cache and window probe against loopback OpenAI-compat `/props`.

Strictly read-only (GET `/props` only, never mutates server state or config).
"""
from __future__ import annotations
import argparse
import json
import sys
import urllib.error
import urllib.request
from typing import Any, Mapping
from urllib.parse import urlsplit
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
KV_BYTES_NOMINAL: dict[str, float] = {
    "f16": 2.0,
    "fp16": 2.0,
    "bf16": 2.0,
    "f32": 4.0,
    "q8_0": 1.0,
    "q5_1": 0.75,
    "q5_0": 0.6875,
    "q4_1": 0.625,
    "q4_0": 0.5,
}
KV_BYTES_EXACT_GGML: dict[str, float] = {
    "f16": 2.0,
    "fp16": 2.0,
    "bf16": 2.0,
    "f32": 4.0,
    "q8_0": 34.0 / 32.0,
    "q5_1": 24.0 / 32.0,
    "q5_0": 22.0 / 32.0,
    "q4_1": 20.0 / 32.0,
    "q4_0": 18.0 / 32.0,
}
def bytes_per_element(kv_type: str, *, exact_ggml: bool = False) -> float:
    table = KV_BYTES_EXACT_GGML if exact_ggml else KV_BYTES_NOMINAL
    key = kv_type.strip().casefold()
    if key not in table:
        raise ValueError(f"unsupported KV type: {kv_type!r}")
    return table[key]
def compute_kv_mib(
    n_ctx: int,
    kv_layers: int,
    kv_heads: int,
    head_dim: int,
    *,
    type_k: str = "f16",
    type_v: str | None = None,
    slots: int = 1,
    exact_ggml: bool = False,
) -> float:
    """Compute KV cache size in MiB using `KV_layers * 2 * KV_heads * head_dim * B/elt`."""
    if min(n_ctx, kv_layers, kv_heads, head_dim, slots) <= 0:
        raise ValueError("n_ctx, kv_layers, kv_heads, head_dim, and slots must be positive")
    bk = bytes_per_element(type_k, exact_ggml=exact_ggml)
    bv = bytes_per_element(type_v or type_k, exact_ggml=exact_ggml)
    total_bytes = float(n_ctx) * float(kv_layers) * float(kv_heads) * float(head_dim) * (bk + bv) * float(slots)
    return round(total_bytes / (1024.0 * 1024.0), 2)
def is_loopback_http_url(url: str) -> bool:
    parsed = urlsplit(url.strip())
    if parsed.scheme != "http" or parsed.username or parsed.password:
        return False
    return (parsed.hostname or "").lower() in LOOPBACK_HOSTS
def props_url(base_url: str) -> str:
    raw = base_url.strip().rstrip("/")
    if not is_loopback_http_url(raw):
        raise ValueError("non-loopback URL refused for read-only /props probe")
    if raw.endswith("/v1"):
        raw = raw[:-3]
    if raw.endswith("/props"):
        return raw
    return raw + "/props"
def fetch_props(base_url: str, *, timeout: float = 2.0) -> dict[str, Any]:
    url = props_url(base_url)
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        payload = json.loads(resp.read(262144).decode("utf-8", errors="replace"))
    if not isinstance(payload, dict):
        raise ValueError("/props response is not a JSON object")
    return payload
def _pos_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None
def inspect_props(
    payload: Mapping[str, Any],
    *,
    kv_layers: int | None = None,
    kv_heads: int | None = None,
    head_dim: int | None = None,
    kv_type_override: str | None = None,
    slots_override: int | None = None,
    exact_ggml: bool = False,
) -> dict[str, Any]:
    """Extract read-only `n_ctx`, KV types when exposed, and KV MiB from `/props`."""
    dgs = payload.get("default_generation_settings")
    dgs_map = dgs if isinstance(dgs, Mapping) else {}
    kv_map = payload.get("kv_cache") if isinstance(payload.get("kv_cache"), Mapping) else {}
    n_ctx = _pos_int(payload.get("n_ctx")) or _pos_int(dgs_map.get("n_ctx"))
    slots = slots_override or _pos_int(payload.get("total_slots")) or 1
    exposed_k = (
        payload.get("cache_type_k")
        or dgs_map.get("cache_type_k")
        or kv_map.get("type_k")
        or payload.get("type_k")
    )
    exposed_v = (
        payload.get("cache_type_v")
        or dgs_map.get("cache_type_v")
        or kv_map.get("type_v")
        or payload.get("type_v")
    )
    kv_exposed = bool(exposed_k or exposed_v)
    eff_k = str(kv_type_override or exposed_k or "f16")
    eff_v = str(kv_type_override or exposed_v or eff_k)
    eff_layers = kv_layers or _pos_int(payload.get("kv_layers")) or _pos_int(kv_map.get("kv_layers"))
    eff_heads = kv_heads or _pos_int(payload.get("kv_heads")) or _pos_int(kv_map.get("kv_heads"))
    eff_dim = head_dim or _pos_int(payload.get("head_dim")) or _pos_int(kv_map.get("head_dim"))
    kv_mib: float | None = None
    if n_ctx and eff_layers and eff_heads and eff_dim:
        kv_mib = compute_kv_mib(
            n_ctx,
            eff_layers,
            eff_heads,
            eff_dim,
            type_k=eff_k,
            type_v=eff_v,
            slots=slots,
            exact_ggml=exact_ggml,
        )
    return {
        "n_ctx": n_ctx,
        "slots": slots,
        "kv_types_exposed": kv_exposed,
        "type_k": eff_k if kv_exposed or kv_type_override else "unknown",
        "type_v": eff_v if kv_exposed or kv_type_override else "unknown",
        "assumed_type_k": eff_k,
        "assumed_type_v": eff_v,
        "kv_layers": eff_layers,
        "kv_heads": eff_heads,
        "head_dim": eff_dim,
        "kv_mib_at_window": kv_mib,
    }
def format_report(summary: Mapping[str, Any]) -> str:
    n_ctx = summary.get("n_ctx")
    lines = [f"n_ctx: {n_ctx if n_ctx is not None else 'unknown'} (slots={summary.get('slots', 1)})"]
    if summary.get("kv_types_exposed"):
        lines.append(f"KV types: K={summary.get('type_k')} V={summary.get('type_v')}")
    else:
        lines.append(
            f"KV types: unexposed by /props (sizing with K={summary.get('assumed_type_k')} V={summary.get('assumed_type_v')})"
        )
    mib = summary.get("kv_mib_at_window")
    lines.append(
        f"KV MiB at window: {mib:.2f} MiB" if isinstance(mib, (int, float)) else "KV MiB at window: unknown (pass --kv-layers --kv-heads --head-dim)"
    )
    return "\n".join(lines) + "\n"
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--url", default="http://127.0.0.1:8080", help="Loopback server base URL")
    parser.add_argument("--kv-layers", type=int, default=None, help="Full-attention layer count")
    parser.add_argument("--kv-heads", type=int, default=None, help="KV head count per layer")
    parser.add_argument("--head-dim", type=int, default=None, help="Head dimension")
    parser.add_argument("--kv-type", default=None, help="Override KV quant type (f16, q8_0, q4_0)")
    parser.add_argument("--slots", type=int, default=None, help="Override slot count")
    parser.add_argument("--exact-ggml", action="store_true", help="Use GGML block-scale byte factors")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    return parser.parse_args(argv)
def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        payload = fetch_props(args.url)
        summary = inspect_props(
            payload,
            kv_layers=args.kv_layers,
            kv_heads=args.kv_heads,
            head_dim=args.head_dim,
            kv_type_override=args.kv_type,
            slots_override=args.slots,
            exact_ggml=args.exact_ggml,
        )
    except (ValueError, urllib.error.URLError, OSError) as err:
        print(f"kv_probe error: {err}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        print(format_report(summary), end="")
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
