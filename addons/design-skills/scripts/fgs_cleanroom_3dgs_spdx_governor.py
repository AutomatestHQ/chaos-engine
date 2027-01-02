#!/usr/bin/env python3
"""Clean-room 60 Hz 3DGS 23-target commercial SPDX & shared-VRAM firewall (Wave FGS, ADR-FGS-001/004).

Pure Python stdlib (+0 B L1 always-loaded-budget growth).
"""
from __future__ import annotations

import math
import re
from typing import Any, Mapping, Sequence
import unicodedata

L1_CAP: int = 7083
ROG_SHARED_VRAM_CAP_MIB: float = 6144.0
LLAMA_RESIDENT_MIB: float = 5094.0
TORCH_SHARED_CAP_MIB: float = 491.0

BLOCKED: frozenset[str] = frozenset({
    "aigc3d/lam",
    "lam-1",
    "lam-2",
    "lam-3",
    "lam-4",
    "lam-5",
    "flame-classic",
    "inria@59f5f77",
    "gaussianavatars",
    "splattingavatar",
    "a2e-v2.2@ce1358310179",
    "ngc-nim",
    "vocaset",
    "biwi",
    "insightface",
    "liveportrait",
    "ditto",
    "musetalk",
})

_BLOCKED_ALIASES: frozenset[str] = frozenset({
    "classic-flame",
    "diff-gaussian-rasterization",
    "inria-diff-gaussian-rasterization",
    "audio2emotion-v2.2",
    "audio2emotion",
    "buffalo-l",
    "insightface/buffalo-l",
    "vocaset/biwi",
})

ALLOWED: dict[str, str] = {
    "flame-2023-open": "ALLOW_NOTICE",
    "ict-facekit": "ALLOW",
    "mpfb2": "ALLOW",
    "mediapipe@1.5.0": "ALLOW",
    "gsplat@1.5.3": "ALLOW",
    "a2f-sdk@1ca0f02535ed": "ALLOW",
    "a2f-train@112c5eb3408a": "ALLOW",
    "a2f-james@327d000d9f76": "ALLOW_NOTICE",
    "a2f-claire@a46eafb067ad": "ALLOW_NOTICE",
    "a2f-mark@5451728e0737": "ALLOW_NOTICE",
    "a2f-v3@b74132732fd9": "ALLOW_GPU_ONLY",
    "wav2vec2@22aad52d435e": "ALLOW",
    "hubert@dba3bb02fda4": "ALLOW",
}

_A2F_V3_PREFIXES: tuple[str, ...] = ("a2f-v3", "audio2face-3d-v3", "audio2face-v3")

_INVISIBLE_RE = re.compile(
    r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e"
    r"\u200b-\u200f\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\U000e0100-\U000e01ef]"
)
_SLUG_SEP_RE = re.compile(r"[\s_-]+")


def _strip_invisible(text: str) -> str:
    """Remove invisible/control/format (`Cf`) characters without hiding NUL bytes."""
    return "".join(ch for ch in _INVISIBLE_RE.sub("", text) if unicodedata.category(ch) != "Cf")


def _normalize_component_id(cid: str) -> tuple[str, str]:
    """Return `(lower_clean, slug_normalized)` after fail-closed NUL/UTF-8 and Cf checks."""
    if not isinstance(cid, str):
        raise TypeError("cid must be a str")
    if "\x00" in cid:
        raise ValueError("cid must not contain NUL bytes")
    try:
        cid.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise ValueError("cid contains invalid Unicode surrogates") from exc
    cleaned = _strip_invisible(cid).strip().lower()
    slug = _SLUG_SEP_RE.sub("-", cleaned).strip("-")
    return cleaned, slug


def eval_spdx(
    cid: str,
    l1: int = L1_CAP,
    notice: bool = True,
    *,
    gpu_available: bool = True,
) -> dict[str, Any]:
    """Evaluate a 3DGS component ID against the 23-target SPDX firewall and L1 budget."""
    if isinstance(l1, bool) or not isinstance(l1, int) or l1 < 0:
        raise ValueError("l1 must be a non-negative integer")
    if not isinstance(notice, bool):
        raise ValueError("notice must be a bool")
    if not isinstance(gpu_available, bool):
        raise ValueError("gpu_available must be a bool")
    if l1 > L1_CAP:
        return {"ok": False, "code": "FGS001"}
    try:
        c, slug = _normalize_component_id(cid)
    except (TypeError, ValueError):
        return {"ok": False, "code": "FGS003"}
    if not c:
        return {"ok": False, "code": "FGS003"}
    if c in BLOCKED or slug in BLOCKED or c in _BLOCKED_ALIASES or slug in _BLOCKED_ALIASES:
        return {"ok": False, "code": "FGS002"}
    st = ALLOWED.get(c) or ALLOWED.get(slug)
    if not st:
        return {"ok": False, "code": "FGS003"}
    if st == "ALLOW_NOTICE" and not notice:
        return {"ok": False, "code": "FGS004"}
    if st == "ALLOW_GPU_ONLY" and not gpu_available:
        return {"ok": False, "code": "FGS005"}
    return {"ok": True, "status": st}


def eval_spdx_batch(
    cids: Sequence[str],
    *,
    l1: int = L1_CAP,
    notice: bool = True,
    gpu_available: bool = True,
) -> dict[str, Any]:
    """Evaluate a sequence of component IDs (rejects bare str/bytes)."""
    if isinstance(cids, (str, bytes, bytearray)) or not isinstance(cids, Sequence):
        raise TypeError("cids must be a sequence of component IDs, not str/bytes")
    results: list[dict[str, Any]] = []
    for cid in cids:
        res = eval_spdx(cid, l1=l1, notice=notice, gpu_available=gpu_available)
        results.append({"cid": cid, **res})
    return {"ok": all(r["ok"] for r in results), "results": results}


def audit_shared_vram_budget(
    *,
    llama_mib: float = LLAMA_RESIDENT_MIB,
    torch_mib: float = 253.35,
    a2f_cpu_onnx_mib: float = 0.0,
    total_vram_mib: float = ROG_SHARED_VRAM_CAP_MIB,
    a2f_component: str = "a2f-james@327d000d9f76",
) -> dict[str, Any]:
    """Audit ADR-FGS-004 shared 6 GiB workstation VRAM budget alongside resident llama-server."""
    nums: Mapping[str, float] = {
        "llama_mib": llama_mib,
        "torch_mib": torch_mib,
        "a2f_cpu_onnx_mib": a2f_cpu_onnx_mib,
        "total_vram_mib": total_vram_mib,
    }
    for name, val in nums.items():
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0:
            raise ValueError(f"{name} must be a finite non-negative number")
    failures: list[str] = []
    if torch_mib > TORCH_SHARED_CAP_MIB:
        failures.append("FGS006_TORCH_VRAM_CAP")
    if a2f_cpu_onnx_mib > 0.0:
        failures.append("FGS007_A2F_NONZERO_VRAM")
    if llama_mib + torch_mib + a2f_cpu_onnx_mib > total_vram_mib:
        failures.append("FGS008_TOTAL_VRAM_OVERFLOW")
    try:
        comp_c, comp_slug = _normalize_component_id(a2f_component)
    except (TypeError, ValueError):
        failures.append("FGS009_INVALID_A2F_COMPONENT")
    else:
        if not comp_c:
            failures.append("FGS009_INVALID_A2F_COMPONENT")
        elif comp_c == "a2f-v3@b74132732fd9" or any(comp_slug.startswith(p) for p in _A2F_V3_PREFIXES):
            failures.append("FGS009_A2F_V3_BLOCKED_ON_SHARED_HOST")
        else:
            spdx_res = eval_spdx(a2f_component, gpu_available=False)
            if not spdx_res["ok"]:
                failures.append(f"FGS009_DISALLOWED_A2F_COMPONENT:{spdx_res['code']}")
    return {
        "ok": not failures,
        "failures": failures,
        "headroom_mib": round(total_vram_mib - (llama_mib + torch_mib + a2f_cpu_onnx_mib), 3),
    }
