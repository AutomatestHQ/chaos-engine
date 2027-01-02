"""Bilingual studio corpus curation, tombstoned voice registry, and ROG GPU lease governor.

Implements Wave VSR-AZ Phase-2 architectural decisions (ADR-VSR-AZ-001, ADR-VSR-AZ-005, ADR-VSR-AZ-006):
- Permanently tombstones rejected zero-recording bilingual TTS workarounds (zero-shot Egy_Qwen3 ICL
  and mid-sentence dual-engine clause splicing) and compressed room-mic YouTube-panel LoRAs.
- Enforces interim production fallback to real presenter studio recordings or locked English Voice P
  with bilingual AR/EN captions until a studio-trained bilingual LoRA receives blind owner ear sign-off.
- Governs approved `workstation-gpu-session` leases (<= 4,740 MiB ceiling, resident `llama-server:18080`
  pre-pause snapshot + automatic post-job restore, and `backend="tmux"` `app.slice` memory guard).
- Guards `tmux new-session` inline command payloads (<= 1,500 B) and CPU bilingual Whisper flags
  (`temperature=0.0`, `beam_size=1`) to prevent silent command truncation and 6-temperature CPU stalls.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import math
import re
import shlex
from types import MappingProxyType
import unicodedata

HARD_VRAM_CEILING_MIB = 4740
MAX_TMUX_INLINE_ARGV_BYTES = 1500
RESIDENT_LLM_DEFAULT_SERVICE = "llama-server:18080"

TOMBSTONED_VOICE_VARIANTS: Mapping[str, str] = MappingProxyType({
    "vsr_v10_qwen_zeroshot_icl": (
        "Hard-rejected by owner ear test (2027-01-02 KM): zero-shot Egy_Arabic_Qwen3-TTS-12Hz-1.7B-Base "
        "ICL vowel-fronts presenter name, hardens qaf->kaf, phoneticizes acronyms, and imposes foreign cadence."
    ),
    "vsr_v10_clause_spliced_chatterbox_voicep": (
        "Hard-rejected by owner ear test (2027-01-02 VN): mid-sentence dual-engine splicing breaks vocal-tract "
        "resonance, breath momentum, and pitch contour across code-switches while softening ghayn->ra."
    ),
    "vsr_v9_youtube_panel_lora": (
        "Rejected in blind A/B (2027-01-02 BY): 91.7% compressed room-mic YouTube panel audio degraded clean "
        "studio speaker cosine (0.9592 -> 0.9486)."
    ),
    "vsr_v9_arabic_translit_english": (
        "Not accepted for production (2027-01-02 AX): Arabic phonetic spelling of English technical nouns "
        "produces stretched unnatural syllable timing."
    ),
})

TOMBSTONED_AUDIO_SHA256_PREFIXES: Mapping[str, str] = MappingProxyType({
    "2bec751e": "vsr_v10_qwen_zeroshot_icl",
    "33941281": "vsr_v10_clause_spliced_chatterbox_voicep",
    "bd76713a": "vsr_v10_clause_spliced_chatterbox_voicep",
})

APPROVED_INTERIM_FALLBACK_MODES: frozenset[str] = frozenset({
    "real_presenter_studio_voice",
    "locked_english_voice_p_with_bilingual_captions",
})

_SESSION_ID_RE = re.compile(r"^sess-[A-Za-z0-9][A-Za-z0-9._-]{3,119}$")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_HEX_SEP_RE = re.compile(r"[\s:_-]+")
_HEX_RE = re.compile(r"^[0-9a-f]{8,}$")
_TOMBSTONED_ALNUM_MAP: Mapping[str, str] = MappingProxyType({
    re.sub(r"[^a-z0-9]+", "", k): k for k in TOMBSTONED_VOICE_VARIANTS
})


class TombstonedVoiceVariantError(ValueError):
    """Raised when a permanently rejected zero-recording or panel-mined voice preset is requested."""


class WorkstationGpuLeaseError(PermissionError):
    """Raised when a GPU training job violates VRAM, cgroup, or resident-LLM rollback invariants."""


@dataclass(frozen=True)
class BilingualVoiceRoutingDecision:
    selected_mode: str
    uses_arabic_tts_clone: bool
    requires_bilingual_captions: bool
    reason: str


@dataclass(frozen=True)
class WorkstationGpuSessionLease:
    owner_gpu_approved: bool
    backend: str
    estimated_peak_vram_mib: int
    resident_service: str
    rollback_doc_written: bool
    post_restore_hook_armed: bool
    session_id: str


def _strip_format_chars(text: str) -> str:
    """Strip invisible Unicode format (Cf) characters to prevent identifier spoofing."""
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf")


def _normalize_text(raw: str) -> str:
    """Apply NFKC + strip Unicode Cf chars (pre- and post-NFKC) to defeat homoglyph/format bypasses."""
    stage1 = _strip_format_chars(raw)
    stage2 = unicodedata.normalize("NFKC", stage1)
    return _strip_format_chars(stage2)


def _canonical_variant_key(raw: str) -> str:
    cleaned = _normalize_text(raw).strip().lower()
    return _NON_ALNUM_RE.sub("_", cleaned).strip("_")


def _has_disallowed_control_or_format(text: str) -> bool:
    """True when text contains Unicode Cf or ASCII C0/DEL control characters."""
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F or unicodedata.category(ch) == "Cf" for ch in text)


def _match_tombstoned_token(token: str) -> tuple[str, str] | None:
    """Return (canonical_variant_name, reason) if token matches a tombstoned preset or SHA-256 digest."""
    canonical = _canonical_variant_key(token)
    if canonical in TOMBSTONED_VOICE_VARIANTS:
        return canonical, TOMBSTONED_VOICE_VARIANTS[canonical]
    alnum = _NON_ALNUM_RE.sub("", canonical)
    if alnum in _TOMBSTONED_ALNUM_MAP:
        vname = _TOMBSTONED_ALNUM_MAP[alnum]
        return vname, TOMBSTONED_VOICE_VARIANTS[vname]
    digest_candidate = _normalize_text(token).strip().lower()
    for prefix_tag in ("sha256:", "sha-256:", "sha_256:", "0x"):
        if digest_candidate.startswith(prefix_tag):
            digest_candidate = digest_candidate[len(prefix_tag) :].strip()
            break
    if digest_candidate.startswith("0x"):
        digest_candidate = digest_candidate[2:].strip()
    digest_compact = _HEX_SEP_RE.sub("", digest_candidate)
    if _HEX_RE.fullmatch(digest_compact):
        for prefix, variant_name in TOMBSTONED_AUDIO_SHA256_PREFIXES.items():
            if digest_compact.startswith(prefix):
                return variant_name, TOMBSTONED_VOICE_VARIANTS[variant_name]
    head_token = re.split(r"[\s_\-.]+", digest_candidate, maxsplit=1)[0]
    if _HEX_RE.fullmatch(head_token):
        for prefix, variant_name in TOMBSTONED_AUDIO_SHA256_PREFIXES.items():
            if head_token.startswith(prefix):
                return variant_name, TOMBSTONED_VOICE_VARIANTS[variant_name]
    return None


def _expand_tombstone_candidates(normalized: str) -> list[str]:
    """Expand URI/query/fragment, path segments, tag suffixes, and stacked extensions."""
    seeds = [normalized]
    no_qf = re.split(r"[?#]", normalized, maxsplit=1)[0]
    if no_qf and no_qf not in seeds:
        seeds.append(no_qf)
    candidates: list[str] = []
    seen: set[str] = set()

    def _add(item: str) -> None:
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            candidates.append(cleaned)

    for seed in seeds:
        _add(seed)
        parts = [seg for seg in re.split(r"[/\\]+", seed) if seg]
        for seg in parts:
            _add(seg)
            # Split container/tag/version suffixes like ':latest' or '@v1' (preserve sha256: prefix too).
            sub_tokens = [seg]
            if not seg.lower().startswith(("sha256:", "sha-256:", "sha_256:")):
                for delim in (":", "@"):
                    if delim in seg:
                        sub_tokens.append(seg.split(delim, 1)[0])
            for tok in sub_tokens:
                _add(tok)
                cur = tok
                while "." in cur:
                    cur = cur.rsplit(".", 1)[0]
                    _add(cur)
    return candidates


def _check_not_tombstoned(raw: str, *, label: str = "voice variant") -> str:
    """Raise TombstonedVoiceVariantError if raw or any normalized component matches a tombstoned preset or digest."""
    if not isinstance(raw, str):
        raise TypeError(f"{label} must be str, got {type(raw).__name__}")
    normalized = _normalize_text(raw).strip()
    for cand in _expand_tombstone_candidates(normalized):
        hit = _match_tombstoned_token(cand)
        if hit is not None:
            variant_name, detail = hit
            raise TombstonedVoiceVariantError(
                f"Tombstoned {label} {variant_name!r} is permanently banned: {detail}"
            )
    return normalized


def resolve_bilingual_production_voice(
    requested_variant: str,
    *,
    owner_ear_approved_lora_id: str | None = None,
    fallback_mode: str = "real_presenter_studio_voice",
) -> BilingualVoiceRoutingDecision:
    """Fail closed against tombstoned voice variants and route unapproved Arabic requests to safe fallbacks."""
    if requested_variant is None:
        clean_requested = ""
    else:
        clean_requested = _check_not_tombstoned(requested_variant, label="voice variant")
    canonical_requested = _canonical_variant_key(clean_requested)

    clean_approved = ""
    if owner_ear_approved_lora_id is not None:
        clean_approved = _check_not_tombstoned(
            owner_ear_approved_lora_id,
            label="owner_ear_approved_lora_id",
        )
        if clean_approved and canonical_requested == _canonical_variant_key(clean_approved):
            return BilingualVoiceRoutingDecision(
                selected_mode=clean_approved,
                uses_arabic_tts_clone=True,
                requires_bilingual_captions=True,
                reason="Owner ear-approved studio bilingual LoRA preset verified.",
            )

    if not isinstance(fallback_mode, str) or _has_disallowed_control_or_format(fallback_mode):
        raise ValueError(f"Unsupported interim fallback_mode: {fallback_mode!r}")
    clean_fallback = fallback_mode.strip()
    if clean_fallback not in APPROVED_INTERIM_FALLBACK_MODES:
        raise ValueError(f"Unsupported interim fallback_mode: {fallback_mode!r}")
    return BilingualVoiceRoutingDecision(
        selected_mode=clean_fallback,
        uses_arabic_tts_clone=False,
        requires_bilingual_captions=True,
        reason="No Egyptian-Arabic TTS clone is ear-approved yet; enforced safe interim fallback.",
    )


def validate_workstation_gpu_training_lease(lease: WorkstationGpuSessionLease) -> None:
    """Validate owner approval, 4,740 MiB VRAM guard, tmux app.slice backend, and resident LLM rollback."""
    if not isinstance(lease, WorkstationGpuSessionLease):
        raise WorkstationGpuLeaseError(
            f"Expected WorkstationGpuSessionLease, got {type(lease).__name__}."
        )
    if lease.owner_gpu_approved is not True:
        raise WorkstationGpuLeaseError(
            "GPU LoRA training requires explicit owner approval for workstation GPU time."
        )
    if (
        not isinstance(lease.backend, str)
        or _has_disallowed_control_or_format(lease.backend)
        or lease.backend.strip().lower() != "tmux"
    ):
        raise WorkstationGpuLeaseError(
            f"Heavy ML/audio jobs must run under backend='tmux' (app.slice memory.high=max), got {lease.backend!r}."
        )
    if (
        isinstance(lease.estimated_peak_vram_mib, bool)
        or not isinstance(lease.estimated_peak_vram_mib, int)
        or lease.estimated_peak_vram_mib <= 0
        or lease.estimated_peak_vram_mib > HARD_VRAM_CEILING_MIB
    ):
        raise WorkstationGpuLeaseError(
            f"Estimated peak VRAM {lease.estimated_peak_vram_mib!r} MiB must be an int in 1..{HARD_VRAM_CEILING_MIB} MiB."
        )
    if (
        not isinstance(lease.resident_service, str)
        or _has_disallowed_control_or_format(lease.resident_service)
        or not lease.resident_service.strip()
    ):
        raise WorkstationGpuLeaseError(
            f"Resident {RESIDENT_LLM_DEFAULT_SERVICE} requires a valid single-line service name, ROLLBACK.md, and finally-restore hook."
        )
    service_name = lease.resident_service.strip()
    if lease.rollback_doc_written is not True or lease.post_restore_hook_armed is not True:
        raise WorkstationGpuLeaseError(
            f"Resident {service_name or RESIDENT_LLM_DEFAULT_SERVICE} requires ROLLBACK.md and finally-restore hook."
        )
    if (
        not isinstance(lease.session_id, str)
        or _strip_format_chars(lease.session_id) != lease.session_id
        or ".." in lease.session_id
        or not _SESSION_ID_RE.fullmatch(lease.session_id)
    ):
        raise WorkstationGpuLeaseError(
            f"Queue envelope session_id {lease.session_id!r} must use per-task 'sess-<task_id>' isolation."
        )


def validate_tmux_inline_command_and_cpu_asr(
    argv: Sequence[str],
    *,
    whisper_temperature: float = 0.0,
    whisper_beam_size: int = 1,
) -> int:
    """Reject oversized inline tmux commands (> 1,500 B) and multi-temperature CPU ASR stalls."""
    if isinstance(argv, (str, bytes, bytearray)) or not isinstance(argv, Sequence):
        raise TypeError("argv must be a non-empty sequence of str tokens, not str/bytes")
    if not argv:
        raise ValueError("argv must be non-empty")
    raw_bytes = 0
    for token in argv:
        if not isinstance(token, str):
            raise TypeError(f"argv elements must be str, got {type(token).__name__}")
        if any(ch in token for ch in ("\x00", "\n", "\r")):
            raise ValueError("argv elements must not contain NUL or newline characters")
        raw_bytes += len(token.encode("utf-8"))
    if raw_bytes == 0 or not any(tok.strip() for tok in argv):
        raise ValueError("argv must contain non-empty command tokens")
    total_bytes = len(" ".join(shlex.quote(tok) for tok in argv).encode("utf-8"))
    if total_bytes > MAX_TMUX_INLINE_ARGV_BYTES:
        raise ValueError(
            f"Inline tmux argv payload ({total_bytes} B) exceeds {MAX_TMUX_INLINE_ARGV_BYTES} B safe limit; "
            "stage worker script via Drive/rclone and launch with a <1 KB bootstrap."
        )
    if (
        isinstance(whisper_temperature, bool)
        or not isinstance(whisper_temperature, (int, float))
        or not math.isfinite(whisper_temperature)
        or float(whisper_temperature) != 0.0
    ):
        raise ValueError(
            "CPU code-switched Whisper validation requires temperature=0.0 and beam_size=1 to prevent 6-pass fallback stalls."
        )
    if (
        isinstance(whisper_beam_size, bool)
        or not isinstance(whisper_beam_size, int)
        or whisper_beam_size != 1
    ):
        raise ValueError(
            "CPU code-switched Whisper validation requires temperature=0.0 and beam_size=1 to prevent 6-pass fallback stalls."
        )
    return total_bytes
