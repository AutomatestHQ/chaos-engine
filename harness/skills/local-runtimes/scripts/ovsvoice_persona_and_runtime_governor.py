# SPDX-License-Identifier: MIT
"""Pure-stdlib governance for `.ovsvoice` personas, triple-stack voice licenses,
offline zero-hang runtime loads, and daemon log/proxy hygiene.

No third-party dependencies. Compatible with Python 3.11-3.14.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import re
import stat
import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Mapping, Sequence

# --- Constants & Policy Thresholds -------------------------------------------

MAX_OVSVOICE_ENTRIES = 32
MAX_COMPRESSION_RATIO = 12.0
MAX_OVSVOICE_TOTAL_BYTES = 64 * 1024 * 1024
MIN_CONSENT_DURATION_S = 3.0
RESIDENT_LLM_VOICE_VRAM_CAP_MIB = 4_740
MAX_HIGGS_ANNUAL_ACTIVE_USERS = 100_000

SUPPORTED_OFFLINE_ENGINES = frozenset(
    {
        "qwen3-tts-lora",
        "kokoro-82m",
        "chatterbox",
        "sherpa-onnx",
        "omnivoice",
        "cosyvoice",
        "ace-music",
    }
)

CLEARED_COMMERCIAL_SPDX = frozenset(
    {
        "apache-2.0",
        "mit",
        "bsd-2-clause",
        "bsd-3-clause",
        "isc",
        "cc0-1.0",
    }
)

LOOPBACK_NO_PROXY_DEFAULTS = (
    "127.0.0.1",
    "localhost",
    "::1",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
)

_API_KEY_RE = re.compile(
    r"(?i)(?:bearer\s+|sk-|ghp_|gho_|x-api-key[=:\s]+|x-omnivoice-pin[=:\s]+)[A-Za-z0-9._\-]{6,}"
)


@dataclass(frozen=True)
class LicenseAuditResult:
    allowed: bool
    status_code: int
    reason_codes: tuple[str, ...]
    app_spdx: str
    weights_spdx: str
    tokenizer_spdx: str


@dataclass(frozen=True)
class BundleInspectionResult:
    allowed: bool
    status_code: int
    reason_codes: tuple[str, ...]
    entry_count: int
    consent_duration_s: float = 0.0
    consent_audio_sha256: str = ""
    license_audit: LicenseAuditResult | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RuntimeLoadPlan:
    allowed: bool
    reason_code: str
    env_overrides: dict[str, str]
    backend: str
    quant: str
    allocated_vram_mib: int
    remote_probe_ms: int
    ace_music_enabled: bool


def _norm_spdx(value: str) -> str:
    return str(value or "").strip().lower()


def _check_single_spdx(
    layer: str,
    raw_spdx: str,
    *,
    commercial_use: bool,
    annual_active_users: int,
    competitive_llm_training: bool,
    has_boson_llama3_attribution: bool,
) -> list[str]:
    spdx = _norm_spdx(raw_spdx)
    if not spdx:
        return [f"MISSING_{layer}_SPDX"]
    reasons: list[str] = []
    if spdx.startswith("agpl"):
        reasons.append(f"BLOCKED_{layer}_AGPL_COPYLEFT")
    if "cc-by-nc" in spdx and commercial_use:
        reasons.append(f"BLOCKED_{layer}_NON_COMMERCIAL_CC_BY_NC")
    if spdx in ("fish-audio-community", "fish-audio") and commercial_use:
        reasons.append(f"BLOCKED_{layer}_FISH_AUDIO_COMMUNITY")
    if "higgs-audio-2" in spdx or spdx == "llama3-community":
        if annual_active_users > MAX_HIGGS_ANNUAL_ACTIVE_USERS:
            reasons.append(f"BLOCKED_{layer}_HIGGS_MAU_EXCEEDED")
        if competitive_llm_training:
            reasons.append(f"BLOCKED_{layer}_HIGGS_COMPETITIVE_TRAINING")
        if not has_boson_llama3_attribution:
            reasons.append(f"BLOCKED_{layer}_HIGGS_MISSING_ATTRIBUTION")
    if commercial_use and not reasons and spdx not in CLEARED_COMMERCIAL_SPDX:
        if "higgs-audio-2" not in spdx and spdx != "llama3-community":
            reasons.append(f"UNVERIFIED_{layer}_SPDX_FOR_COMMERCIAL")
    return reasons


def evaluate_triple_stack_voice_license(
    app_spdx: str,
    weights_spdx: str,
    tokenizer_spdx: str,
    *,
    annual_active_users: int = 0,
    commercial_use: bool = True,
    competitive_llm_training: bool = False,
    has_boson_llama3_attribution: bool = False,
) -> LicenseAuditResult:
    """Audit (app, weights, tokenizer) SPDX stack before loading or importing."""
    if isinstance(annual_active_users, bool) or not isinstance(annual_active_users, int) or annual_active_users < 0:
        raise ValueError("annual_active_users must be a non-negative integer")

    reasons: list[str] = []
    reasons.extend(
        _check_single_spdx(
            "APP",
            app_spdx,
            commercial_use=commercial_use,
            annual_active_users=annual_active_users,
            competitive_llm_training=competitive_llm_training,
            has_boson_llama3_attribution=has_boson_llama3_attribution,
        )
    )
    reasons.extend(
        _check_single_spdx(
            "WEIGHTS",
            weights_spdx,
            commercial_use=commercial_use,
            annual_active_users=annual_active_users,
            competitive_llm_training=competitive_llm_training,
            has_boson_llama3_attribution=has_boson_llama3_attribution,
        )
    )
    reasons.extend(
        _check_single_spdx(
            "TOKENIZER",
            tokenizer_spdx,
            commercial_use=commercial_use,
            annual_active_users=annual_active_users,
            competitive_llm_training=competitive_llm_training,
            has_boson_llama3_attribution=has_boson_llama3_attribution,
        )
    )

    allowed = len(reasons) == 0
    return LicenseAuditResult(
        allowed=allowed,
        status_code=200 if allowed else 403,
        reason_codes=tuple(reasons),
        app_spdx=str(app_spdx or "").strip(),
        weights_spdx=str(weights_spdx or "").strip(),
        tokenizer_spdx=str(tokenizer_spdx or "").strip(),
    )


def _wav_pcm_duration_seconds(data: bytes) -> float:
    """Parse minimal PCM RIFF/WAVE header without loading external audio libs."""
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("INVALID_PCM_RIFF_HEADER")
    offset = 12
    byte_rate = 0
    data_size = 0
    while offset + 8 <= len(data):
        chunk_id = data[offset : offset + 4]
        chunk_size = struct.unpack_from("<I", data, offset + 4)[0]
        offset += 8
        if chunk_id == b"fmt " and chunk_size >= 16 and offset + 16 <= len(data):
            audio_fmt, _channels, _sample_rate, br = struct.unpack_from(
                "<HHII", data, offset
            )
            if audio_fmt != 1:
                raise ValueError("UNSUPPORTED_WAV_ENCODING")
            byte_rate = br
        elif chunk_id == b"data":
            data_size = min(chunk_size, max(0, len(data) - offset))
            break
        offset += chunk_size + (chunk_size & 1)
    if byte_rate <= 0 or data_size <= 0:
        raise ValueError("INVALID_PCM_RIFF_DURATION")
    return data_size / float(byte_rate)


def _normalize_archive_path(name: str) -> str:
    norm = name.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def _is_unsafe_zip_entry(info: zipfile.ZipInfo) -> str | None:
    name = info.filename
    if not name or "\x00" in name:
        return "UNSAFE_ARCHIVE_PATH"
    if info.flag_bits & 0x1:
        return "ENCRYPTED_ARCHIVE_ENTRY_BLOCKED"
    if name.startswith("/") or name.startswith("\\") or re.match(r"^[A-Za-z]:", name):
        return "ABSOLUTE_ARCHIVE_PATH_BLOCKED"
    posix = PurePosixPath(name.replace("\\", "/"))
    if ".." in posix.parts:
        return "PATH_TRAVERSAL_BLOCKED"
    mode = (info.external_attr >> 16) & 0o170000
    if mode == stat.S_IFLNK:
        return "SYMLINK_ENTRY_BLOCKED"
    if info.compress_size > 0:
        ratio = info.file_size / float(info.compress_size)
        if ratio > MAX_COMPRESSION_RATIO:
            return "COMPRESSION_BOMB_5011"
    elif info.file_size > 0:
        return "COMPRESSION_BOMB_5011"
    return None


def _read_zip_entry_bounded(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    remaining_bytes: int,
) -> bytes:
    """Read a ZIP member enforcing a hard uncompressed byte cap even on spoofed headers."""
    limit = max(0, remaining_bytes)
    with zf.open(info, mode="r") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise OverflowError("ARCHIVE_TOTAL_SIZE_EXCEEDED_5011")
    return data


def inspect_and_enforce_ovsvoice_bundle(
    bundle_bytes: bytes,
    *,
    commercial_use: bool = True,
    annual_active_users: int = 0,
    competitive_llm_training: bool = False,
    has_boson_llama3_attribution: bool = False,
    require_watermark_for_preview: bool = True,
) -> BundleInspectionResult:
    """Safely inspect an `.ovsvoice` ZIP archive and enforce consent, watermark, and SPDX."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(bundle_bytes), mode="r")
    except zipfile.BadZipFile:
        return BundleInspectionResult(
            allowed=False,
            status_code=400,
            reason_codes=("INVALID_ZIP_ARCHIVE",),
            entry_count=0,
        )

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_OVSVOICE_ENTRIES:
            return BundleInspectionResult(
                allowed=False,
                status_code=413,
                reason_codes=("TOO_MANY_ARCHIVE_ENTRIES_5011",),
                entry_count=len(infos),
            )

        by_name: dict[str, zipfile.ZipInfo] = {}
        declared_total = 0
        for info in infos:
            err = _is_unsafe_zip_entry(info)
            if err:
                return BundleInspectionResult(
                    allowed=False,
                    status_code=400,
                    reason_codes=(err,),
                    entry_count=len(infos),
                )
            declared_total += max(0, info.file_size)
            if declared_total > MAX_OVSVOICE_TOTAL_BYTES:
                return BundleInspectionResult(
                    allowed=False,
                    status_code=413,
                    reason_codes=("ARCHIVE_TOTAL_SIZE_EXCEEDED_5011",),
                    entry_count=len(infos),
                )
            norm_name = _normalize_archive_path(info.filename)
            if norm_name in by_name:
                return BundleInspectionResult(
                    allowed=False,
                    status_code=400,
                    reason_codes=("DUPLICATE_ARCHIVE_ENTRY",),
                    entry_count=len(infos),
                )
            by_name[norm_name] = info

        if "manifest.json" not in by_name:
            return BundleInspectionResult(
                allowed=False,
                status_code=400,
                reason_codes=("MISSING_MANIFEST_JSON",),
                entry_count=len(infos),
            )
        if "consent.json" not in by_name:
            return BundleInspectionResult(
                allowed=False,
                status_code=403,
                reason_codes=("MISSING_CONSENT_JSON",),
                entry_count=len(infos),
            )

        remaining_bytes = MAX_OVSVOICE_TOTAL_BYTES
        try:
            raw_manifest = _read_zip_entry_bounded(zf, by_name["manifest.json"], remaining_bytes)
            remaining_bytes -= len(raw_manifest)
            raw_consent = _read_zip_entry_bounded(zf, by_name["consent.json"], remaining_bytes)
            remaining_bytes -= len(raw_consent)
            manifest = json.loads(raw_manifest.decode("utf-8"))
            consent = json.loads(raw_consent.decode("utf-8"))
        except OverflowError as exc:
            return BundleInspectionResult(
                allowed=False,
                status_code=413,
                reason_codes=(str(exc),),
                entry_count=len(infos),
            )
        except (UnicodeDecodeError, json.JSONDecodeError):
            return BundleInspectionResult(
                allowed=False,
                status_code=400,
                reason_codes=("MALFORMED_BUNDLE_JSON",),
                entry_count=len(infos),
            )
        if not isinstance(manifest, dict) or not isinstance(consent, dict):
            return BundleInspectionResult(
                allowed=False,
                status_code=400,
                reason_codes=("MALFORMED_BUNDLE_JSON",),
                entry_count=len(infos),
            )

        reasons: list[str] = []
        status_code = 200

        statement_text = str(consent.get("statement_text") or "").strip()
        if not statement_text:
            reasons.append("EMPTY_CONSENT_STATEMENT")

        consent_audio_name = _normalize_archive_path(str(consent.get("consent_audio") or "").strip())
        duration_s = 0.0
        audio_sha = ""
        if not consent_audio_name or consent_audio_name not in by_name:
            reasons.append("MISSING_CONSENT_AUDIO")
        else:
            try:
                raw_audio = _read_zip_entry_bounded(zf, by_name[consent_audio_name], remaining_bytes)
            except OverflowError as exc:
                return BundleInspectionResult(
                    allowed=False,
                    status_code=413,
                    reason_codes=(str(exc),),
                    entry_count=len(infos),
                )
            audio_sha = hashlib.sha256(raw_audio).hexdigest()
            expected_sha = str(consent.get("consent_audio_sha256") or "").strip().lower()
            if expected_sha and not hmac.compare_digest(expected_sha, audio_sha):
                reasons.append("CONSENT_AUDIO_SHA256_MISMATCH")
            try:
                duration_s = _wav_pcm_duration_seconds(raw_audio)
                if duration_s < MIN_CONSENT_DURATION_S:
                    reasons.append("CONSENT_AUDIO_TOO_SHORT")
            except ValueError as exc:
                reasons.append(str(exc))

        include_raw_clip = bool(manifest.get("include_raw_clip", False))
        audioseal_proof = str(manifest.get("audioseal_watermark_proof") or "").strip()
        if require_watermark_for_preview and not include_raw_clip and not audioseal_proof:
            reasons.append("PREVIEW_WATERMARK_REQUIRED")
            status_code = 409

        license_audit = evaluate_triple_stack_voice_license(
            str(manifest.get("app_spdx") or ""),
            str(manifest.get("weights_spdx") or ""),
            str(manifest.get("tokenizer_spdx") or ""),
            annual_active_users=annual_active_users,
            commercial_use=commercial_use,
            competitive_llm_training=competitive_llm_training,
            has_boson_llama3_attribution=has_boson_llama3_attribution,
        )
        if not license_audit.allowed:
            reasons.extend(license_audit.reason_codes)
            if status_code == 200:
                status_code = 403

        if reasons and status_code == 200:
            status_code = 403

        return BundleInspectionResult(
            allowed=len(reasons) == 0,
            status_code=status_code,
            reason_codes=tuple(reasons),
            entry_count=len(infos),
            consent_duration_s=round(duration_s, 3),
            consent_audio_sha256=audio_sha,
            license_audit=license_audit,
            metadata={"include_raw_clip": include_raw_clip, "has_audioseal": bool(audioseal_proof)},
        )


def plan_offline_zero_hang_engine_load(
    engine_id: str,
    *,
    cache_manifest_present: bool,
    quant: str = "Q8_0",
    backend: str = "cuda",
    estimated_vram_mib: int = 0,
    resident_llm_active: bool = False,
    deadline_remaining_ms: int = 10_000,
    ace_music_requested: bool = False,
) -> RuntimeLoadPlan:
    """Plan offline-first model load with deadline abort and VRAM arbitration."""
    if isinstance(estimated_vram_mib, bool) or isinstance(deadline_remaining_ms, bool):
        raise ValueError("numeric load parameters must not be booleans")

    norm_engine = str(engine_id or "").strip().lower()
    norm_backend = str(backend or "cpu").strip().lower()
    norm_quant = str(quant or "Q8_0").strip().upper()
    env_overrides = {
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
    }

    if norm_engine not in SUPPORTED_OFFLINE_ENGINES:
        return RuntimeLoadPlan(
            allowed=False,
            reason_code="UNSUPPORTED_ENGINE_ID",
            env_overrides=env_overrides,
            backend=norm_backend,
            quant=norm_quant,
            allocated_vram_mib=0,
            remote_probe_ms=0,
            ace_music_enabled=False,
        )

    if deadline_remaining_ms <= 0:
        return RuntimeLoadPlan(
            allowed=False,
            reason_code="DEADLINE_EXPIRED_PRE_LOAD_4987",
            env_overrides=env_overrides,
            backend=norm_backend,
            quant=norm_quant,
            allocated_vram_mib=0,
            remote_probe_ms=0,
            ace_music_enabled=False,
        )

    if not cache_manifest_present:
        return RuntimeLoadPlan(
            allowed=False,
            reason_code="OFFLINE_CACHE_MANIFEST_MISSING_5008",
            env_overrides=env_overrides,
            backend=norm_backend,
            quant=norm_quant,
            allocated_vram_mib=0,
            remote_probe_ms=0,
            ace_music_enabled=False,
        )

    if norm_quant not in ("BF16", "Q8_0", "Q4_K_M"):
        return RuntimeLoadPlan(
            allowed=False,
            reason_code="UNSUPPORTED_QUANTIZATION",
            env_overrides=env_overrides,
            backend=norm_backend,
            quant=norm_quant,
            allocated_vram_mib=0,
            remote_probe_ms=0,
            ace_music_enabled=False,
        )

    if norm_backend not in ("cuda", "vulkan", "cpu"):
        norm_backend = "cpu"

    alloc_vram = max(0, int(estimated_vram_mib))
    ace_enabled = bool(ace_music_requested)
    reason = "OFFLINE_READY"

    if resident_llm_active and norm_backend in ("cuda", "vulkan"):
        if alloc_vram > RESIDENT_LLM_VOICE_VRAM_CAP_MIB:
            if norm_quant == "BF16":
                norm_quant = "Q4_K_M"
                alloc_vram = int(alloc_vram * 0.45)
                reason = "DOWNGRADED_TO_Q4_K_M_FOR_RESIDENT_LLM"
            if alloc_vram > RESIDENT_LLM_VOICE_VRAM_CAP_MIB:
                norm_backend = "cpu"
                alloc_vram = 0
                ace_enabled = False
                reason = "FALLBACK_CPU_VRAM_CAP_4740"
        if ace_enabled and (alloc_vram + 1_800) > RESIDENT_LLM_VOICE_VRAM_CAP_MIB:
            ace_enabled = False
            reason = "ACE_MUSIC_DEFERRED_VRAM_CAP_4740"

    return RuntimeLoadPlan(
        allowed=True,
        reason_code=reason,
        env_overrides=env_overrides,
        backend=norm_backend,
        quant=norm_quant,
        allocated_vram_mib=alloc_vram,
        remote_probe_ms=0,
        ace_music_enabled=ace_enabled,
    )


def sanitize_voice_log_and_proxy_env(
    message: str,
    *,
    secrets_or_prompts: Sequence[str] = (),
    existing_env: Mapping[str, str] | None = None,
) -> tuple[str, dict[str, str]]:
    """Scrub spoken prompts/secrets from daemon logs and enforce loopback NO_PROXY."""
    cleaned = str(message or "")
    for item in secrets_or_prompts:
        secret_text = str(item or "").strip()
        if len(secret_text) >= 4:
            cleaned = cleaned.replace(secret_text, "[REDACTED_VOICE_TEXT]")
    cleaned = _API_KEY_RE.sub("[REDACTED_CREDENTIAL]", cleaned)

    base_env = dict(os.environ if existing_env is None else existing_env)
    raw_no_proxy = base_env.get("NO_PROXY") or base_env.get("no_proxy") or ""
    existing_entries = [p.strip() for p in raw_no_proxy.split(",") if p.strip()]
    merged: list[str] = []
    seen: set[str] = set()
    for entry in (*existing_entries, *LOOPBACK_NO_PROXY_DEFAULTS):
        low = entry.lower()
        if low not in seen:
            seen.add(low)
            merged.append(entry)
    no_proxy_val = ",".join(merged)
    base_env["NO_PROXY"] = no_proxy_val
    base_env["no_proxy"] = no_proxy_val
    return cleaned, base_env
