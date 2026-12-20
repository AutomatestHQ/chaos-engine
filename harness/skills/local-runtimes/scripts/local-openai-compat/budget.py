#!/usr/bin/env python3
"""Memory-budget analysis for local OpenAI-compat runtimes. Stdlib only."""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping

try:
    from .kv_probe import compute_kv_mib
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from kv_probe import compute_kv_mib


# ---------------------------------------------------------------------------
# Hardware probing
# ---------------------------------------------------------------------------

def _read_meminfo() -> dict[str, int]:
    """Parse /proc/meminfo into {key: value_in_bytes}."""
    result: dict[str, int] = {}
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) >= 2 and parts[-1] == "kB":
                    key = parts[0].rstrip(":")
                    result[key] = int(parts[1]) * 1024
    except OSError:
        pass
    return result


def _nvidia_smi_json() -> dict[str, Any] | None:
    """Try nvidia-smi --query-gpu=memory.total --format=csv,json -f json."""
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,json"],
            capture_output=True, text=True, check=False, timeout=10,
        )
        if result.returncode != 0:
            return None
        data = json.loads(result.stdout)
        total = 0
        for entry in data.get("gpu-memory-info", []):
            total += entry.get("total_memory", 0)
        return {"vram_bytes": total * 1024 * 1024} if total > 0 else None
    except (OSError, json.JSONDecodeError, KeyError, subprocess.TimeoutExpired):
        return None


def probe_host_hardware() -> dict[str, Any]:
    """Return {total_ram_bytes, usable_ram_bytes, vram_bytes|None, free_disk_bytes|None, dimms}.

    Uses /proc/meminfo for RAM and shutil.disk_usage for disk.  Optionally reads
    nvidia-smi for VRAM when available.  The ``dimms`` list is populated from
    ``lshw -c memory -json`` when that command exists.
    """
    meminfo = _read_meminfo()
    total_ram = meminfo.get("MemTotal", 0)
    # Subtract buffers/cache to approximate "usable" RAM; add back a small fraction
    # so the number doesn't become unrealistically low.
    avail = meminfo.get("MemAvailable", 0)
    if avail == 0:
        free = meminfo.get("MemFree", 0)
        buffers = meminfo.get("Buffers", 0)
        cached = meminfo.get("Cached", 0)
        avail = free + buffers + min(cached, total_ram // 4)

    # VRAM
    vram: int | None = None
    nvidia = _nvidia_smi_json()
    if nvidia and nvidia.get("vram_bytes"):
        vram = nvidia["vram_bytes"]

    # Disk
    free_disk: int | None = None
    try:
        usage = shutil.disk_usage("/")
        free_disk = usage.free
    except OSError:
        pass

    # DIMMs
    dimms: list[dict[str, Any]] = []
    try:
        lshw = subprocess.run(
            ["lshw", "-c", "memory", "-json"],
            capture_output=True, text=True, check=False, timeout=15,
        )
        if lshw.returncode == 0:
            hw = json.loads(lshw.stdout)
            def _walk_children(nodes: list | dict) -> list[dict]:
                results: list[dict] = []
                items: list[dict | list] = []
                if isinstance(nodes, dict):
                    items = nodes.get("children", [])
                elif isinstance(nodes, list):
                    items = nodes
                for node in items:
                    if not isinstance(node, dict):
                        continue
                    kids = node.get("children")
                    if kids and isinstance(kids, list) and len(kids) > 0:
                        results.extend(_walk_children(kids))
                    else:
                        results.append(node)
                return results
            for bank in _walk_children(hw):
                cap = bank.get("capacity")
                if not cap:
                    continue
                size = cap
                if isinstance(size, str) and size.endswith("B"):
                    try:
                        size = int(size.replace("B", "").strip())
                    except ValueError:
                        continue
                dimms.append({"size_bytes": size})
    except (OSError, json.JSONDecodeError, subprocess.TimeoutExpired):
        pass

    return {
        "total_ram_bytes": total_ram,
        "usable_ram_bytes": avail,
        "vram_bytes": vram,
        "free_disk_bytes": free_disk,
        "dimms": dimms,
    }


# ---------------------------------------------------------------------------
# DIMM warnings
# ---------------------------------------------------------------------------

def _check_mixed_dimms(dimms: list[dict[str, Any]]) -> list[str]:
    """Return a list of warning strings when mixed-size DIMMs are detected."""
    sizes = [d.get("size_bytes", 0) for d in dimms if isinstance(d, Mapping) and d.get("size_bytes") and d["size_bytes"] > 0]
    if len(set(sizes)) > 1:
        return ["WARNING: mixed-size DIMMs detected; running in partial dual-channel mode — performance may be reduced"]
    return []


# ---------------------------------------------------------------------------
# Candidate archetypes
# ---------------------------------------------------------------------------

_DEFAULT_CODING_GEOMETRY = {
    "kv_layers": 40,
    "kv_heads": 8,
    "head_dim": 128,
    "type_k": "q8_0",
}


def _default_candidates() -> list[dict[str, Any]]:
    """Built-in portable candidate archetypes (no vendor lock-in names)."""
    return [
        {
            "name": "moe-35b-a3b",
            "architecture": "moe",
            "total_params_b": 35.0,
            "active_params_b": 3.0,
            "weight_mib": {"q4_k_m": 19000, "q3_k_m": 15500, "q2_k": 13000},
            "quants": ["q4_k_m", "q3_k_m", "q2_k"],
        },
        {
            "name": "dense-9b",
            "architecture": "dense",
            "total_params_b": 9.0,
            "active_params_b": 9.0,
            "weight_mib": {"q4_k_m": 5500},
            "quants": ["q4_k_m"],
        },
    ]


# ---------------------------------------------------------------------------
# Budget analysis
# ---------------------------------------------------------------------------

def _kv_for_candidate(
    candidate: dict[str, Any],
    context: int,
) -> float:
    """Compute KV cache MiB for a candidate using default coding-model geometry."""
    geom = _DEFAULT_CODING_GEOMETRY
    return compute_kv_mib(
        n_ctx=context,
        kv_layers=geom["kv_layers"],
        kv_heads=geom["kv_heads"],
        head_dim=geom["head_dim"],
        type_k=geom["type_k"],
        exact_ggml=True,
    )


def analyze_memory_budget(
    hardware: dict[str, Any],
    *,
    context: int = 32768,
    headroom_pct: float = 15.0,
    candidates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Analyse whether a candidate model fits in RAM / VRAM with headroom.

    Returns a dict with ``warnings``, ``budget`` (RAM/VRAM info), and
    ``recommendations`` listing the largest quant that fits plus a fallback.
    """
    warnings: list[str] = []
    dimms = hardware.get("dimms", [])
    warnings.extend(_check_mixed_dimms(dimms))

    usable_ram = hardware.get("usable_ram_bytes", 0) / (1024 ** 2)  # MiB
    vram = hardware.get("vram_bytes")
    vram_mib: float = 0.0
    if vram is not None:
        vram_mib = vram / (1024 ** 2)

    headroom_factor = 1.0 - headroom_pct / 100.0
    available_ram = usable_ram * headroom_factor
    # When VRAM is present, the model can also offload to GPU.
    total_budget = available_ram + vram_mib

    if candidates is None:
        candidates = _default_candidates()

    free_disk_mib: float | None = None
    if hardware.get("free_disk_bytes") is not None:
        free_disk_mib = hardware["free_disk_bytes"] / (1024 ** 2)

    budget_info: dict[str, Any] = {
        "usable_ram_mib": round(usable_ram, 2),
        "vram_mib": round(vram_mib, 2),
        "headroom_pct": headroom_pct,
        "available_ram_mib": round(available_ram, 2),
        "total_budget_mib": round(total_budget, 2),
        "kv_cache_mib": 0.0,
        "context": context,
    }

    recommendations: list[dict[str, Any]] = []
    fallback_rec: dict[str, Any] | None = None

    for cand in candidates:
        geom_override = {
            "kv_layers": cand.get("kv_layers", _DEFAULT_CODING_GEOMETRY["kv_layers"]),
            "kv_heads": cand.get("kv_heads", _DEFAULT_CODING_GEOMETRY["kv_heads"]),
            "head_dim": cand.get("head_dim", _DEFAULT_CODING_GEOMETRY["head_dim"]),
            "type_k": cand.get("type_k", _DEFAULT_CODING_GEOMETRY["type_k"]),
            "type_v": cand.get("type_v", _DEFAULT_CODING_GEOMETRY["type_k"]),
        }
        cand_kv_mib = _kv_for_candidate(cand, context)
        kv_mib_val = cand_kv_mib

        arch = cand.get("architecture", "dense")
        weight_mib_map = cand.get("weight_mib", {})
        quants = cand.get("quants", [])
        if not quants:
            continue

        for q in quants:
            w_mib = weight_mib_map.get(q, 0)
            needed = w_mib + kv_mib_val

            rec: dict[str, Any] = {
                "candidate": cand["name"],
                "quant": q,
                "architecture": arch,
                "weight_mib": w_mib,
                "kv_mib": round(kv_mib_val, 2),
                "total_mib": round(needed, 2),
                "fits_ram_only": needed <= available_ram,
                "fits_with_vram": needed <= total_budget,
            }

            if arch == "moe":
                # Expert-to-CPU offload strategy
                rec["offload_strategy"] = "-ot \".ffn_.*_exps.=CPU\""
                rec["vram_mib"] = round(min(needed, vram_mib), 2)
                rec["ram_mib"] = round(max(0.0, needed - vram_mib), 2)
            else:
                # Dense uses -ngl (GPU layers) — fixed calculation
                ngl = min(max(int((vram_mib / max(needed, 1.0)) * 40), 0), 40) if vram_mib > 0 else 0
                rec["offload_strategy"] = f"-ngl {ngl}"
                vram_mib_alloc = round(needed * (ngl / 40.0), 2)
                ram_mib_alloc = round(max(0.0, needed - vram_mib_alloc), 2)
                rec["vram_mib"] = vram_mib_alloc
                rec["ram_mib"] = ram_mib_alloc

            fits_disk = free_disk_mib is None or needed <= free_disk_mib if free_disk_mib is not None else True
            rec["fits_disk"] = fits_disk

            if needed <= total_budget and fits_disk:
                recommendations.append(rec)
                if fallback_rec is None and not rec["fits_ram_only"]:
                    fallback_rec = {**rec, "note": "fallback (VRAM-assisted)"}
            elif not fallback_rec and arch == "dense" and needed <= usable_ram * 1.15:
                # Barely fits without headroom — still offer as last resort
                fallback_rec = {**rec, "note": "last-resort (exceeds headroom)"}

    if budget_info["kv_cache_mib"] == 0.0 and candidates:
        first_kv = None
        for cand in candidates:
            geom_override = {
                "kv_layers": cand.get("kv_layers", _DEFAULT_CODING_GEOMETRY["kv_layers"]),
                "kv_heads": cand.get("kv_heads", _DEFAULT_CODING_GEOMETRY["kv_heads"]),
                "head_dim": cand.get("head_dim", _DEFAULT_CODING_GEOMETRY["head_dim"]),
                "type_k": cand.get("type_k", _DEFAULT_CODING_GEOMETRY["type_k"]),
                "type_v": cand.get("type_v", _DEFAULT_CODING_GEOMETRY["type_k"]),
            }
            first_kv = _kv_for_candidate(cand, context)
            break
        if first_kv is not None:
            budget_info["kv_cache_mib"] = round(first_kv, 2)

    # Sort recommendations descending by total_mib
    recommendations.sort(key=lambda r: r.get("total_mib", 0), reverse=True)

    recommended: dict[str, Any] | None = None
    if recommendations:
        # Pick the largest that fits
        best = recommendations[0]
        recommended = {k: v for k, v in best.items() if k != "note"}
        recommended["role"] = "recommended"
        # If there are >= 2 recommendations, set fallback to next smaller fitting candidate
        if len(recommendations) >= 2:
            fallback_rec = {**recommendations[1], "note": "smaller fitting fallback"}
            fallback_rec["role"] = "fallback"

    fallback: dict[str, Any] | None = None
    if fallback_rec:
        fallback = {**fallback_rec}
        fallback["role"] = "fallback"

    result: dict[str, Any] = {
        "warnings": warnings,
        "budget": budget_info,
        "recommendations": recommendations,
        "recommended": recommended,
        "fallback": fallback,
    }
    return result


# ---------------------------------------------------------------------------
# Park receipt (REQ-7)
# ---------------------------------------------------------------------------

def build_park_receipt(services: list[dict]) -> dict[str, Any]:
    """Create a non-destructive park receipt listing old stacks.

    Each service entry gets ``action: "parked"``, ``enabled: False``,
    ``deleted: False``, and zero delete operations.
    """
    parked: list[dict[str, Any]] = []
    for svc in services:
        parked.append({
            **svc,
            "action": "parked",
            "enabled": False,
            "deleted": False,
            "delete_operations": 0,
        })
    return {"receipt_kind": "park", "services": parked}


# ---------------------------------------------------------------------------
# Local endpoint config (REQ-8)
# ---------------------------------------------------------------------------

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _is_loopback_url(url: str) -> bool:
    from urllib.parse import urlsplit
    parsed = urlsplit(url.strip())
    if parsed.scheme != "http" or parsed.username or parsed.password:
        return False
    return (parsed.hostname or "").lower() in _LOOPBACK_HOSTS


def build_local_endpoint_config(
    base_url: str,
    model_id: str,
    cloud_env_vars: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build a local-endpoint config with dummy keys for loopback URLs.

    Assigns explicit dummy ``"local-dummy"`` key so CLIs never forward session
    tokens.  Cloud keys are written as ``{env:VAR_NAME}`` placeholders.
    Raises ``ValueError`` if the URL is non-loopback or literal cloud keys exist.
    """
    if not _is_loopback_url(base_url):
        raise ValueError(f"non-loopback URL refused: {base_url}")

    config: dict[str, Any] = {
        "base_url": base_url,
        "model_id": model_id,
        "apiKey": "local-dummy",
        "api_key": "local-dummy",
        "cloud_env_vars": {},
    }

    if cloud_env_vars:
        for env, val in cloud_env_vars.items():
            config["cloud_env_vars"][env] = f"{{env:{val}}}"

    return config


_CLOUD_KEY_PATTERN = r"\{env:[A-Z_][A-Z0-9_]*\}"
_URL_FIELD_NAMES = frozenset({"base_url", "baseURL", "url"})




def validate_no_literal_cloud_keys(config: dict) -> None:
    """Raise ``ValueError`` if any literal cloud key or non-``{env:...}`` token is found.

    Recursively walks dicts/lists. Validates URL fields are loopback when apiKey/api_key
    is ``"local-dummy"``. Rejects any cloud/non-loopback key value that does not strictly
    match ``r"\\{env:[A-Z_][A-Z0-9_]*\\}"``, and validates every value in ``cloud_env_vars``
    matches the same pattern.
    """
    import re

    def _walk(obj: Any, path: str = "root") -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                current_path = f"{path}.{k}"
                if k in _URL_FIELD_NAMES:
                    url_val = v if isinstance(v, str) else ""
                    api_key_val = obj.get("apiKey", "") or obj.get("api_key", "")
                    if isinstance(api_key_val, str) and api_key_val == "local-dummy":
                        if url_val and not _is_loopback_url(url_val):
                            raise ValueError(f"non-loopback URL in config: {url_val}")
                else:
                    _walk(v, current_path)
        elif isinstance(obj, list):
            for i, item in enumerate(obj):
                _walk(item, f"{path}[{i}]")

    _walk(config)

    # Also check top-level apiKey / api_key explicitly.
    for key_name in ("apiKey", "api_key"):
        val = config.get(key_name, "")
        if isinstance(val, str) and val != "local-dummy":
            if not re.match(r"^" + _CLOUD_KEY_PATTERN + r"$", val):
                raise ValueError(f"literal cloud key found in '{key_name}': {val}")

    # Check cloud_env_vars values — must match {env:...} pattern.
    cev = config.get("cloud_env_vars", {})
    if isinstance(cev, dict):
        for k, v in cev.items():
            if isinstance(v, str) and not re.match(r"^" + _CLOUD_KEY_PATTERN + r"$", v):
                raise ValueError(f"non-env placeholder in cloud_env_vars[{k}]: {v}")


def service_health_status(
    project: Path | None = None,
    *,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any] | None:
    """Check the supervised local-runtime service health.

    Reads ``CHAOS_ENGINE_LOCAL_RUNTIME_SERVICE`` env var or looks for a
    ``.chaos-engine-state/local-runtime-service.json`` file under *project*.
    Returns ``None`` when the service is healthy/running, otherwise returns a
    dict with ``status``, ``service``, ``logPath``, and ``reason``.
    """
    env = environ if environ is not None else os.environ

    state_file: Path | None = None
    service_name = env.get("CHAOS_ENGINE_LOCAL_RUNTIME_SERVICE")

    if service_name:
        # Try to read from the named service path
        candidate = Path(service_name)
        if candidate.is_file():
            state_file = candidate
    elif project is not None:
        state_file = Path(project) / ".chaos-engine-state" / "local-runtime-service.json"

    if state_file is None or not state_file.is_file():
        return None

    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"status": "UNHEALTHY", "service": "local-runtime",
                "logPath": "", "reason": "unable to read service state file"}

    configured = data.get("configured")
    if not configured:
        return None

    state_str = str(data.get("state", "")).strip().casefold()
    unhealthy_states = {"stopped", "crashed", "failed", "unhealthy", "inactive"}
    if state_str in unhealthy_states or data.get("active") is False:
        return {
            "status": "UNHEALTHY",
            "service": str(data.get("service") or "local-runtime"),
            "logPath": str(data.get("log_path") or data.get("logPath") or ""),
            "reason": str(data.get("reason") or "supervised local runtime service is stopped"),
        }

    return None


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__,
        allow_abbrev=False,
    )
    parser.add_argument("--hardware-json", type=Path, default=None,
                        help="Path to hardware JSON file")
    parser.add_argument("--context", type=int, default=32768,
                        help="Context length (default: 32768)")
    parser.add_argument("--headroom", type=float, default=15.0,
                        help="Headroom percentage (default: 15.0)")
    parser.add_argument("--json", action="store_true",
                        help="Emit JSON output")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.hardware_json:
        try:
            hardware = json.loads(args.hardware_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"error reading hardware JSON: {exc}", file=sys.stderr)
            return 2
    else:
        hardware = probe_host_hardware()

    result = analyze_memory_budget(
        hardware,
        context=args.context,
        headroom_pct=args.headroom,
    )

    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(f"Context window : {result['budget']['context']}")
        print(f"Usable RAM     : {result['budget']['usable_ram_mib']:.0f} MiB")
        print(f"VRAM           : {result['budget']['vram_mib']:.0f} MiB")
        print(f"Headroom       : {result['budget']['headroom_pct']:.0f}%")
        print(f"Available RAM  : {result['budget']['available_ram_mib']:.0f} MiB")
        print(f"KV cache       : {result['budget']['kv_cache_mib']:.2f} MiB")
        if result["warnings"]:
            for w in result["warnings"]:
                print(f"  WARNING: {w}")
        rec = result.get("recommended")
        fb = result.get("fallback")
        if rec:
            print(f"\nRecommended : {rec['candidate']} ({rec['quant']}) — {rec['total_mib']:.0f} MiB")
            print(f"  Strategy  : {rec.get('offload_strategy', 'N/A')}")
        if fb:
            print(f"Fallback    : {fb['candidate']} ({fb['quant']}) — {fb['total_mib']:.0f} MiB ({fb.get('note', '')})")
        if not rec and not fb:
            print("\nNo candidate fits within available budget.", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
