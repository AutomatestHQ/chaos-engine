"""Clean-room Full-Duplex Foreground/Background Voice Harness & Sovereignty Governor.

Zero third-party dependencies (+0 B L1 always-loaded-budget growth).
Codifies clean-room state machines, billing math, and zero-egress firewalls
distilled from the Qwen-Audio-4 (Live / ASR / TTS) technical audit:
  1. 3-mode delegation harness ("none" | "responses" | "client") keyed by
     delegation_id with non-blocking thinking/instruction/commentary channels
     surviving foreground TTS barge-in.
  2. Server-standby speech-only wake guard (detecting muted-mic / text-only
     deadlocks on paused sessions) + two-line-item billing (active $0.00065/s
     with 3s minimum, standby $0.000325/s, $0 local approval holds, separate
     backend responses tokens, and CJK=2x / Latin-Arabic=1x / SSML=0x TTS chars).
  3. ZDR silent-fallback, look-alike wrapper (qwenaudio4.com 5x-7.5x markup),
     regional availability, biometric Voice P zero-egress, and ROG <= 4,740 MiB
     shared VRAM firewall.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import math
import posixpath
import re
from typing import Mapping, Sequence
import unicodedata
import urllib.parse

ACTIVE_RATE_USD_PER_SEC: float = 0.00065
STANDBY_RATE_USD_PER_SEC: float = 0.000325
MIN_BILLABLE_LIVE_SECONDS: float = 3.0
TTS_INTL_USD_PER_10K_CHARS: float = 0.20
ASR_INTL_USD_PER_SEC: float = 0.00003
MAX_INSTRUCTION_WEIGHTED_CHARS: int = 100
ROG_SHARED_VRAM_CAP_MIB: int = 4740

ALLOWED_SPDX_LICENSES: frozenset[str] = frozenset(
    {"Apache-2.0", "MIT", "BSD-3-Clause", "LGPL-2.1"}
)
BLOCKED_WRAPPER_HOST_TOKENS: tuple[str, ...] = ("qwen" + "audio4.com",)
LOCKED_LOCAL_BIOMETRIC_REFS: frozenset[str] = frozenset(
    {"ref_t3_c011.wav", "voice_p_master.wav"}
)
LOCKED_LOCAL_BIOMETRIC_PREFIXES: tuple[str, ...] = (
    "voice_ref_en_c09_",
    "voice_p_",
)
ZDR_ELIGIBLE_CLOUD_MODELS: frozenset[str] = frozenset(
    {"qwen-audio-4-tts", "qwen-audio-4-asr"}
)
MODEL_ALLOWED_REGIONS: dict[str, frozenset[str]] = {
    "qwen-audio-4-live": frozenset({"ap-southeast-1", "cn-beijing"}),
    "qwen-audio-4-tts": frozenset({"ap-southeast-1", "cn-beijing"}),
    "qwen-audio-4-asr": frozenset({"ap-southeast-1", "cn-beijing", "eu-central-1"}),
    "qwen-audio-4-asr-streaming": frozenset({"ap-southeast-1", "cn-beijing"}),
}
VALID_DELEGATION_TYPES: frozenset[str] = frozenset({"none", "responses", "client"})

CALIBER_V21_PALETTE: dict[str, str] = {
    "canvas_dark": "#0F172A",
    "surface_dark": "#162033",
    "brand_navy": "#00335C",
    "pass_emerald": "#3C8527",
    "pass_bright": "#4ADE32",
    "alert_crimson": "#C8192E",
    "accent_cyan": "#61D4FF",
    "text_ice": "#F2F7FF",
}

_SSML_TAG_RE = re.compile(r"<[^>]+>")
_INVISIBLE_RE = re.compile(
    r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e"
    r"\u200b-\u200f\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\U000e0100-\U000e01ef]"
)


def _strip_invisible(text: str) -> str:
    """Remove invisible/control/format (`Cf`) characters without hiding NUL bytes."""
    return "".join(ch for ch in _INVISIBLE_RE.sub("", text) if unicodedata.category(ch) != "Cf")


def _unquote_and_scrub(text: str, *, field_name: str) -> str:
    """Fail-closed NUL/UTF-8 check, invisible-char strip, and bounded 3-pass URL unquote."""
    cur = text
    for _ in range(3):
        if "\x00" in cur:
            raise ValueError(f"{field_name} must not contain NUL bytes")
        try:
            cur.encode("utf-8", errors="strict")
        except UnicodeEncodeError as exc:
            raise ValueError(f"{field_name} contains invalid Unicode surrogates") from exc
        scrubbed = _strip_invisible(cur)
        try:
            unquoted = urllib.parse.unquote(scrubbed, errors="strict")
        except UnicodeDecodeError as exc:
            raise ValueError(f"{field_name} contains invalid percent-encoded UTF-8") from exc
        if "\x00" in unquoted:
            raise ValueError(f"{field_name} must not contain NUL bytes")
        cleaned = _strip_invisible(unquoted)
        if cleaned == scrubbed:
            return cleaned
        cur = cleaned
    if "\x00" in cur:
        raise ValueError(f"{field_name} must not contain NUL bytes")
    try:
        cur.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{field_name} contains invalid Unicode surrogates") from exc
    try:
        probe = urllib.parse.unquote(cur, errors="strict")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{field_name} contains invalid percent-encoded UTF-8") from exc
    if "\x00" in probe:
        raise ValueError(f"{field_name} must not contain NUL bytes")
    if _strip_invisible(probe) != cur:
        raise ValueError(f"{field_name} exceeds maximum percent-encoding depth")
    return cur


def _extract_biometric_candidates(voice_ref_path: str | None, clean_ref_path: str | None) -> list[str]:
    """Extract normalized path segment candidates from raw-split-then-unquoted and full-unquoted paths."""
    if voice_ref_path is None:
        return []
    raw_head = re.split(r"[?#]", voice_ref_path, maxsplit=1)[0]
    clean_head = _unquote_and_scrub(raw_head, field_name="voice_ref_path")
    candidates: list[str] = []
    seen: set[str] = set()

    def _add(token: str) -> None:
        low = token.strip().lower()
        if low and low not in (".", "..") and low not in seen:
            seen.add(low)
            candidates.append(low)

    for variant in (clean_head.strip(), (clean_ref_path or "").strip()):
        if not variant:
            continue
        slashed = variant.replace("\\", "/")
        for seg in slashed.split("/"):
            s = seg.strip()
            if not s:
                continue
            _add(s)
            _add(re.split(r"[?#]", s, maxsplit=1)[0])
        for norm_input in (slashed, re.split(r"[?#]", slashed, maxsplit=1)[0]):
            if not norm_input:
                continue
            normed = posixpath.normpath(norm_input)
            if normed not in ("", ".", "/"):
                base = posixpath.basename(normed)
                _add(base)
                _add(re.split(r"[?#]", base, maxsplit=1)[0])
    return candidates


class HarnessState(str, Enum):
    STANDBY_PAUSED = "STANDBY_PAUSED"
    ACTIVE_DUPLEX = "ACTIVE_DUPLEX"
    BARGE_IN_CANCEL = "BARGE_IN_CANCEL"
    LOCAL_APPROVAL_HOLD = "LOCAL_APPROVAL_HOLD"


@dataclass
class DelegationRecord:
    delegation_id: str
    delegation_type: str
    status: str = "RUNNING"
    thinking_log: list[str] = field(default_factory=list)
    instructions: list[str] = field(default_factory=list)
    commentaries: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class FirewallVerdict:
    allowed: bool
    route: str
    selected_engine: str
    vram_allocated_mib: int
    migration_advisory: str
    reasons: tuple[str, ...]


@dataclass
class FullDuplexVoiceHarness:
    """Foreground speech + non-blocking background delegation state machine."""

    delegation_type: str = "client"
    state: HarnessState = HarnessState.STANDBY_PAUSED
    foreground_speaking: bool = False
    mic_muted: bool = False
    active_seconds: float = 0.0
    paused_seconds: float = 0.0
    local_hold_seconds: float = 0.0
    barge_in_count: int = 0
    delegations: dict[str, DelegationRecord] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.delegation_type not in VALID_DELEGATION_TYPES:
            raise ValueError(f"Unsupported delegation_type: {self.delegation_type}")
        for attr in ("active_seconds", "paused_seconds", "local_hold_seconds"):
            val = getattr(self, attr)
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0.0:
                raise ValueError(f"{attr} must be a finite non-negative number")
        if isinstance(self.barge_in_count, bool) or not isinstance(self.barge_in_count, int) or self.barge_in_count < 0:
            raise ValueError("barge_in_count must be a non-negative integer")

    def create_delegation(self, delegation_id: str) -> DelegationRecord:
        clean = delegation_id.strip()
        if not clean:
            raise ValueError("delegation_id must be non-empty")
        if self.delegation_type == "none":
            raise ValueError("Cannot create background delegation when delegation_type=='none'")
        rec = DelegationRecord(delegation_id=clean, delegation_type=self.delegation_type)
        self.delegations[clean] = rec
        return rec

    def append_delegation_channel(self, delegation_id: str, channel: str, text: str) -> None:
        if delegation_id not in self.delegations:
            raise KeyError(f"Unknown delegation_id: {delegation_id}")
        rec = self.delegations[delegation_id]
        if channel == "thinking":
            rec.thinking_log.append(text)
        elif channel == "instruction":
            rec.instructions.append(text)
        elif channel == "commentary":
            rec.commentaries.append(text)
            rec.status = "COMPLETED"
        elif channel == "cancel":
            rec.status = "CANCELLED"
        else:
            raise ValueError(f"Unsupported delegation channel: {channel}")

    def handle_signal(self, signal: str) -> tuple[HarnessState, str]:
        """Process duplex session signal; returns (new_state, wake_warning)."""
        if signal == "SPEECH_VAD_ONSET":
            if self.mic_muted and self.state == HarnessState.STANDBY_PAUSED:
                return self.state, "STANDBY_WAKE_BLOCKED_MIC_MUTED"
            if self.foreground_speaking:
                self.foreground_speaking = False
                self.barge_in_count += 1
                self.state = HarnessState.BARGE_IN_CANCEL
            else:
                self.state = HarnessState.ACTIVE_DUPLEX
            return self.state, "OK"
        if signal in ("TEXT_APPEND", "BACKGROUND_TASK_DONE"):
            if self.state == HarnessState.STANDBY_PAUSED:
                return self.state, "STANDBY_REQUIRES_SPEECH_TO_WAKE"
            return self.state, "OK"
        if signal == "TTS_START":
            self.foreground_speaking = True
            self.state = HarnessState.ACTIVE_DUPLEX
            return self.state, "OK"
        if signal == "BARGE_IN_FLUSHED":
            self.foreground_speaking = False
            self.state = HarnessState.ACTIVE_DUPLEX
            return self.state, "OK"
        if signal == "IDLE_PAUSE":
            self.foreground_speaking = False
            self.state = HarnessState.STANDBY_PAUSED
            return self.state, "OK"
        if signal == "ENTER_LOCAL_APPROVAL_HOLD":
            self.foreground_speaking = False
            self.state = HarnessState.LOCAL_APPROVAL_HOLD
            return self.state, "OK"
        raise ValueError(f"Unknown signal: {signal}")

    def record_elapsed(self, seconds: float) -> None:
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds < 0.0:
            raise ValueError("seconds must be a finite non-negative number")
        if self.state == HarnessState.LOCAL_APPROVAL_HOLD:
            self.local_hold_seconds += seconds
        elif self.state in (HarnessState.ACTIVE_DUPLEX, HarnessState.BARGE_IN_CANCEL):
            self.active_seconds += seconds
        else:
            self.paused_seconds += seconds


def _is_cjk(ch: str) -> bool:
    cp = ord(ch)
    return (
        0x4E00 <= cp <= 0x9FFF
        or 0x3400 <= cp <= 0x4DBF
        or 0x3040 <= cp <= 0x30FF
        or 0xAC00 <= cp <= 0xD7AF
    )


def count_weighted_tts_characters(text: str, *, exclude_ssml: bool = True) -> dict[str, int]:
    """Compute Qwen-Audio-4-TTS character weights (CJK=2, other non-tag chars=1, SSML=0)."""
    ssml_chars = sum(len(m.group(0)) for m in _SSML_TAG_RE.finditer(text)) if exclude_ssml else 0
    cleaned = _SSML_TAG_RE.sub("", text) if exclude_ssml else text
    cjk = sum(1 for c in cleaned if _is_cjk(c))
    other = sum(1 for c in cleaned if not _is_cjk(c))
    return {
        "cjk_chars": cjk,
        "other_chars": other,
        "ssml_excluded_chars": ssml_chars,
        "billable_chars": (cjk * 2) + other,
    }


def validate_tts_instruction_budget(instruction: str) -> bool:
    """Verify instruction weighted length <= 100 chars (CJK=2, other=1)."""
    counts = count_weighted_tts_characters(instruction, exclude_ssml=False)
    return counts["billable_chars"] <= MAX_INSTRUCTION_WEIGHTED_CHARS


def reconcile_two_line_item_cost(
    harness: FullDuplexVoiceHarness,
    *,
    tts_text: str = "",
    asr_recorded_seconds: float = 0.0,
    backend_responses_cost_usd: float = 0.0,
) -> dict[str, float | int]:
    """Compute total USD across Live active/standby, backend Responses LLM, ASR, and TTS."""
    for name, val in (
        ("active_seconds", harness.active_seconds),
        ("paused_seconds", harness.paused_seconds),
        ("asr_recorded_seconds", asr_recorded_seconds),
        ("backend_responses_cost_usd", backend_responses_cost_usd),
    ):
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0.0:
            raise ValueError(f"{name} must be a finite non-negative number")
    total_live = harness.active_seconds + harness.paused_seconds
    eff_active = harness.active_seconds
    if 0.0 < total_live < MIN_BILLABLE_LIVE_SECONDS:
        eff_active += MIN_BILLABLE_LIVE_SECONDS - total_live
    live_active_usd = eff_active * ACTIVE_RATE_USD_PER_SEC
    live_standby_usd = harness.paused_seconds * STANDBY_RATE_USD_PER_SEC
    char_info = count_weighted_tts_characters(tts_text, exclude_ssml=True)
    tts_usd = (char_info["billable_chars"] / 10_000.0) * TTS_INTL_USD_PER_10K_CHARS
    asr_usd = float(asr_recorded_seconds) * ASR_INTL_USD_PER_SEC
    backend_usd = float(backend_responses_cost_usd)
    total_usd = live_active_usd + live_standby_usd + tts_usd + asr_usd + backend_usd
    return {
        "billable_chars": char_info["billable_chars"],
        "live_active_usd": round(live_active_usd, 6),
        "live_standby_usd": round(live_standby_usd, 6),
        "local_approval_hold_usd": 0.0,
        "backend_responses_usd": round(backend_usd, 6),
        "tts_usd": round(tts_usd, 6),
        "asr_usd": round(asr_usd, 6),
        "total_usd": round(total_usd, 6),
    }


def evaluate_voice_sovereignty_firewall(
    *,
    endpoint_host: str,
    model_id: str,
    region: str,
    workspace_scoped_domain: bool,
    require_zdr: bool,
    local_spdx_license: str,
    voice_ref_path: str | None,
    has_speaker_consent: bool,
    is_system_v4_voice: bool,
    requested_vram_mib: int,
) -> FirewallVerdict:
    """Enforce look-alike, ZDR, biometric Voice P, regional, SPDX, and ROG VRAM rules."""
    if isinstance(requested_vram_mib, bool) or not isinstance(requested_vram_mib, int) or requested_vram_mib < 0:
        raise ValueError("requested_vram_mib must be a non-negative integer")
    clean_host = _unquote_and_scrub(endpoint_host, field_name="endpoint_host")
    clean_ref_path = (
        _unquote_and_scrub(voice_ref_path, field_name="voice_ref_path")
        if voice_ref_path is not None
        else None
    )

    host_low = "".join(clean_host.lower().split())
    for bad in BLOCKED_WRAPPER_HOST_TOKENS:
        if bad in host_low:
            return FirewallVerdict(
                False,
                "DENIED_LOOKALIKE_WRAPPER",
                "NONE",
                0,
                "Use official Alibaba Model Studio or local ROG engines; wrapper charges 5x-7.5x markup on 3.1.",
                (f"blocked_wrapper_host:{host_low}",),
            )

    norm_spdx = " ".join(str(local_spdx_license or "").strip().split())
    if norm_spdx not in ALLOWED_SPDX_LICENSES:
        return FirewallVerdict(
            False,
            "DENIED_SPDX_FIREWALL",
            "NONE",
            0,
            "Commercial deliverables strictly require Apache-2.0, MIT, BSD-3-Clause, or LGPL-2.1.",
            (f"disallowed_spdx:{norm_spdx}",),
        )

    norm_model = model_id.strip().lower()
    norm_region = region.strip().lower()
    clamped_vram = max(0, min(requested_vram_mib, ROG_SHARED_VRAM_CAP_MIB))
    reasons: list[str] = []
    if requested_vram_mib > ROG_SHARED_VRAM_CAP_MIB:
        reasons.append(f"rog_vram_clamped:{ROG_SHARED_VRAM_CAP_MIB}")

    candidate_refs = _extract_biometric_candidates(voice_ref_path, clean_ref_path)
    matched_bio = next(
        (
            cand
            for cand in candidate_refs
            if cand in LOCKED_LOCAL_BIOMETRIC_REFS
            or any(cand.startswith(prefix) for prefix in LOCKED_LOCAL_BIOMETRIC_PREFIXES)
        ),
        None,
    )
    if matched_bio is not None:
        reasons.append(f"locked_biometric_zero_egress:{matched_bio}")
        return FirewallVerdict(
            True,
            "LOCAL_ROG_ONLY",
            "Chatterbox-Nano-VoiceP",
            clamped_vram,
            "Chatterbox Nano archived Aug 2026; keep Voice P locked and benchmark Qwen3-TTS-12Hz-1.7B (Apache-2.0).",
            tuple(reasons),
        )

    if voice_ref_path and not is_system_v4_voice and not has_speaker_consent:
        reasons.append("unconsented_voice_cloning_blocked")
        return FirewallVerdict(
            False,
            "DENIED_MISSING_SPEAKER_CONSENT",
            "NONE",
            0,
            "Obtain explicit speaker consent or use local consented reference / _v4 system voice.",
            tuple(reasons),
        )

    if require_zdr and norm_model not in ZDR_ELIGIBLE_CLOUD_MODELS:
        reasons.append(f"zdr_not_certified_silent_30d_fallback:{norm_model}")
        return FirewallVerdict(
            True,
            "LOCAL_ROG_ONLY",
            "Qwen3-TTS-12Hz-1.7B",
            clamped_vram,
            "qwen-audio-4-live is absent from ZDR Section 4.1; routed to local zero-egress runtime.",
            tuple(reasons),
        )

    allowed_regions = MODEL_ALLOWED_REGIONS.get(norm_model, frozenset())
    if norm_region not in allowed_regions:
        reasons.append(f"region_unavailable_fallback:{norm_model}:{norm_region}")
        return FirewallVerdict(
            True,
            "LOCAL_ROG_ONLY",
            "Qwen3-TTS-12Hz-1.7B",
            clamped_vram,
            "Model unavailable in requested region (e.g. US/Frankfurt streaming); routed locally.",
            tuple(reasons),
        )

    if not host_low:
        return FirewallVerdict(
            False,
            "DENIED_EMPTY_ENDPOINT_HOST",
            "NONE",
            0,
            "Provide an official Alibaba Model Studio endpoint host for cloud routes.",
            ("empty_endpoint_host",),
        )

    if norm_model == "qwen-audio-4-live" and not workspace_scoped_domain:
        return FirewallVerdict(
            False,
            "DENIED_UNSCOPED_LIVE_DOMAIN",
            "NONE",
            0,
            "qwen-audio-4-live requires {WorkspaceId}.{region}.maas.aliyuncs.com/api-ws/v1/live.",
            ("missing_workspace_scoped_domain",),
        )

    reasons.append(f"cloud_cleared:{norm_model}:{norm_region}")
    return FirewallVerdict(
        True,
        f"CLOUD_{norm_region.upper().replace('-', '_')}",
        norm_model,
        0,
        "Cloud route cleared for non-restricted workload.",
        tuple(reasons),
    )


def summarize_capability_matrix() -> Sequence[Mapping[str, object]]:
    """Return verified Dec 30-31, 2026 Qwen-Audio-4 capability summary."""
    return (
        {"model": "qwen-audio-4-live", "uplink_hz": 16000, "downlink_hz": 24000, "rpm": 60, "tpm": 100000},
        {"model": "qwen-audio-4-asr", "languages": 153, "aa_wer_pct": 1.58, "rpm": 600},
        {"model": "qwen-audio-4-tts", "languages": 138, "dialects": 24, "arabic_arz": True, "rpm": 180},
    )
