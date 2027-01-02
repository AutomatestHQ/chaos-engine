"""Clean-room Egyptian Arabic (arz/avl) voice refinement and dialect governor.

Remediates upstream VoiceStudio v0.6.4-beta.6 gaps without copying AGPL-3.0 code:
- Prevents silent collapse of ISO-639-3 Arabic dialects (arz, avl, aec, apc, ary) to "ar".
- Enforces hard 4,740 MiB VRAM ceiling for 6 GB GPUs (RTX 4050/3060 class).
- Firewalls non-commercial models (OmniVoice weights, Higgs Audio 2 tokenizer, CC-BY-NC).
- Validates Arch 1 (chatterbox-egyptian-v0) mtl_tokenizer.json vocab < 2352 & [ar] ID 721.
- Enforces single-shared-engine residency, 120s slow-take watchdog, and $HOME log scrubbing.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Mapping, Sequence

HARD_VRAM_CEILING_MIB = 4740
ARCH1_TOKENIZER_MAX_ID = 2351
ARCH1_CHECKPOINT_ROWS = 2454
ARCH1_AR_TOKEN_ID = 721
MAX_AUDIO_SPEED_RATE_SOFT = 1.25
SLOW_TAKE_WATCHDOG_S = 120.0
MCP_SCHEMA_BUDGET_BYTES = 15360

ARABIC_DIALECT_CODES = frozenset({
    "arz", "avl", "aec", "apc", "ary", "arq", "aeb", "apd",
    "ayp", "acm", "afb", "acw", "acq", "ajp", "abh", "shu",
})

FIREWALLED_MODEL_PREFIXES = (
    "k2-fsa/omnivoice",
    "serveurperso/omnivoice",
    "bosonai/higgs-audio-v2",
    "eustlb/higgs-audio-v2",
    "mng-dev-ai/higgs-audio-2",
    "trelis/egyptian-arabic-tts-research",
    "rassmos/egyptian-arabic-tts-gguf",
    "madel121/f5-tts-egyptian-arabic",
    "facebook/nllb-200-distilled-600m",
    "tarek737/masriswitch-tts",
)

COMMERCIAL_SAFE_ALLOWLIST = frozenset({
    "oddadmix/chatterbox-egyptian-v0",
    "namaa-space/namaa-egyptian-tts",
    "resembleai/chatterbox",
    "itshamdi404/egy_arabic_qwen3-tts-12hz-1.7b-base",
    "qwen/qwen3-tts-12hz-1.7b-base",
    "qwen/qwen3-tts-12hz-0.6b-base",
    "abdelfattah-khaled/qwen3-tts-12hz-1.7b-base-egy-arabic-gguf",
    "silma-ai/silma-tts",
    "mohammedaly22/qwencleo-asr",
    "reomar15/qwencleo-asr-transcribe-cpp-gguf",
})

_HOME_RE = re.compile(
    r"[A-Za-z]:\\[Uu][Ss][Ee][Rr][Ss]\\[^\\/\r\n:<>\"|?*]+(?=\\)"
    r"|[A-Za-z]:/[Uu][Ss][Ee][Rr][Ss]/[^\\/\r\n:<>\"|?*]+(?=/)"
    r"|[A-Za-z]:[\\/][Uu][Ss][Ee][Rr][Ss][\\/][^\\/\s]+"
    r"|/(?:home|Users)/[^/\s]+"
    r"|/root(?=/|\s|$)"
)


@dataclass(frozen=True)
class DialectRouteDecision:
    requested_locale: str
    effective_model_lang: str
    preserved_dialect: bool
    reason: str


@dataclass(frozen=True)
class VramBudgetVerdict:
    allowed: bool
    peak_mib: int
    ceiling_mib: int
    gradient_checkpointing: bool
    evicted_aux_models: bool
    reason: str


def resolve_arabic_dialect_route(
    iso_code: str,
    model_id: str,
    *,
    is_egyptian_pretrained_t3: bool = False,
) -> DialectRouteDecision:
    """Route ISO-639-3 Arabic dialect codes without silent MSA collapse."""
    code = (iso_code or "").strip().lower()
    mid = (model_id or "").strip().lower()
    if any(mid.startswith(p) for p in FIREWALLED_MODEL_PREFIXES):
        raise ValueError(f"Model {model_id!r} is hard-firewalled from commercial pipelines")
    if code == "arz" and mid == "oddadmix/chatterbox-egyptian-v0":
        if not is_egyptian_pretrained_t3:
            raise ValueError("Refusing arz->ar routing without verified Egyptian-pretrained T3")
        return DialectRouteDecision(
            requested_locale=code,
            effective_model_lang="ar",
            preserved_dialect=True,
            reason="Verified Egyptian-pretrained T3 uses [ar] token ID 721 with mtl_tokenizer.json",
        )
    if code in ARABIC_DIALECT_CODES:
        return DialectRouteDecision(
            requested_locale=code,
            effective_model_lang=code,
            preserved_dialect=True,
            reason=f"Preserved ISO-639-3 dialect {code} without collapsing to generic 'ar'",
        )
    return DialectRouteDecision(
        requested_locale=code or "und",
        effective_model_lang=code or "und",
        preserved_dialect=False,
        reason="Non-dialect locale passed through unchanged",
    )


def evaluate_arch1_tokenizer_ids(token_ids: Sequence[int]) -> dict[str, object]:
    """Validate Arch 1 mtl_tokenizer.json IDs fit inside 0..2351 on 2454-row checkpoint."""
    if not token_ids:
        raise ValueError("token_ids must be non-empty")
    if any(isinstance(tid, bool) or not isinstance(tid, int) for tid in token_ids):
        raise ValueError("token_ids must contain only integers (not bool)")
    out_of_range = [tid for tid in token_ids if tid < 0 or tid > ARCH1_TOKENIZER_MAX_ID]
    return {
        "valid": len(out_of_range) == 0,
        "count": len(token_ids),
        "max_id": max(token_ids),
        "out_of_range": out_of_range,
        "checkpoint_rows_preserved": ARCH1_CHECKPOINT_ROWS,
        "ar_token_id": ARCH1_AR_TOKEN_ID,
    }


def evaluate_vram_budget(
    estimated_peak_mib: int,
    *,
    gradient_checkpointing: bool,
    aux_models_on_cpu: bool,
    ceiling_mib: int = HARD_VRAM_CEILING_MIB,
) -> VramBudgetVerdict:
    """Enforce hard GPU VRAM ceiling rather than advisory-only RAM checks."""
    if isinstance(estimated_peak_mib, bool) or not isinstance(estimated_peak_mib, int):
        raise ValueError("estimated_peak_mib must be a non-negative int")
    if estimated_peak_mib < 0:
        raise ValueError("estimated_peak_mib must be non-negative")
    if isinstance(ceiling_mib, bool) or not isinstance(ceiling_mib, int) or ceiling_mib < 0:
        raise ValueError("ceiling_mib must be a non-negative int")
    gc = gradient_checkpointing is True
    aux_cpu = aux_models_on_cpu is True
    allowed = estimated_peak_mib <= ceiling_mib and gc and aux_cpu
    if not gc:
        reason = "gradient_checkpointing must be enabled (prevents Arch 1 / Silma 6GB OOM)"
    elif not aux_cpu:
        reason = "S3Gen/VoiceEncoder must be evicted to CPU before T3 backward pass"
    elif estimated_peak_mib > ceiling_mib:
        reason = f"Estimated peak {estimated_peak_mib} MiB exceeds hard ceiling {ceiling_mib} MiB"
    else:
        reason = f"Within hard ceiling {ceiling_mib} MiB with checkpointing and CPU offload"
    return VramBudgetVerdict(
        allowed=allowed,
        peak_mib=estimated_peak_mib,
        ceiling_mib=ceiling_mib,
        gradient_checkpointing=gc,
        evicted_aux_models=aux_cpu,
        reason=reason,
    )


def check_spdx_commercial_gate(model_id: str, bundled_archives: Sequence[str] = ()) -> dict[str, object]:
    """Enforce commercial SPDX firewall across model IDs and bundled archives."""
    if isinstance(bundled_archives, (str, bytes, bytearray)):
        raise TypeError("bundled_archives must be a sequence of archive names, not str/bytes")
    mid = (model_id or "").strip().lower()
    blocked_archives = [a for a in bundled_archives if "espeak-ng-arz" in a.lower() or "gpl" in a.lower()]
    is_firewalled = any(mid.startswith(p) for p in FIREWALLED_MODEL_PREFIXES)
    is_allowlisted = mid in COMMERCIAL_SAFE_ALLOWLIST
    allowed = is_allowlisted and not is_firewalled and not blocked_archives
    return {
        "model_id": model_id,
        "allowed": allowed,
        "allowlisted": is_allowlisted,
        "firewalled": is_firewalled,
        "blocked_archives": blocked_archives,
    }


def scrub_home_paths(text: str) -> str:
    """Scrub local $HOME paths from diagnostic logs (VoiceStudio #5089 clean-room)."""
    return _HOME_RE.sub("$HOME", text or "")


def enforce_mcp_schema_budget(payload_bytes: int) -> bool:
    """Keep MCP engine-list schema trimmed under 15 KiB (86 KB -> 15 KB)."""
    if isinstance(payload_bytes, bool) or not isinstance(payload_bytes, int):
        return False
    return 0 <= payload_bytes <= MCP_SCHEMA_BUDGET_BYTES


def _is_cuda_device(dev: object) -> bool:
    norm = dev.strip().lower() if isinstance(dev, str) else ""
    return norm == "cuda" or norm.startswith("cuda:")


def check_single_engine_residency(loaded_engines: Mapping[str, str], take_elapsed_s: float) -> dict[str, object]:
    """Ensure at most 1 heavy TTS engine is GPU-resident and watch slow takes (120s)."""
    resident = [k for k, v in loaded_engines.items() if _is_cuda_device(v)]
    invalid_elapsed = (
        isinstance(take_elapsed_s, bool)
        or not isinstance(take_elapsed_s, (int, float))
        or not math.isfinite(take_elapsed_s)
        or take_elapsed_s < 0
    )
    watchdog_tripped = invalid_elapsed or take_elapsed_s > SLOW_TAKE_WATCHDOG_S
    return {
        "ok": len(resident) <= 1 and not watchdog_tripped,
        "cuda_resident_count": len(resident),
        "cuda_resident": resident,
        "watchdog_tripped": watchdog_tripped,
    }
