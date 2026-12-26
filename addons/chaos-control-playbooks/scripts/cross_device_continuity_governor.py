# SPDX-License-Identifier: MIT
"""Clean-room NectarLink Cross-Device Continuity Governor for ChaosEngine.

Lives under addons/chaos-control-playbooks/scripts/ because addons/chaos-control/
was retired by #1229 (enforced by tests/scripts/test_skill_forge_1229.py).

Provides zero-copy architectural governance for cross-device continuity:
- Dual-SPDX (MPL-2.0 / GPL-3.0-or-later) clean-room provenance firewall
- Capability-matrix negotiation with 27 local peer toggles & 3 power tiers
- Bounded 1-4B unsigned LEB128 CBOR frame header validation (1 MiB cap)
- Constant-time SAS commit-reveal verification with TTL & lockout
- Dual-signed Ed25519 + FIPS 204 ML-DSA-65 feed manifest verification
- Adaptive Doze idle link keep-alive planner (remediating 5s wake-storm)

Pure stdlib, zero network imports, zero telemetry, zero copied upstream code.
"""

from __future__ import annotations

import hashlib
import hmac
import posixpath
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

CAPABILITY_TOKEN_RE = re.compile(r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$")
MAX_CAPABILITY_TOKEN_LEN = 64
MAX_CAPABILITY_ENTRIES = 256
DEFAULT_MAX_CONTROL_BYTES = 1_048_576  # 1 MiB
MAX_LEB128_BYTES = 4
PAIRING_TTL_S = 300
MAX_FAILED_ATTEMPTS = 5
MAX_IDLE_WAKEUPS_PER_HR = 12
SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_VERSION_SUFFIX_RE = re.compile(r"_v\d+(?:_[a-z0-9]+)*$")

DIRECT_CONNECTION_PATHS: frozenset[str] = frozenset({"lan", "usb", "direct"})
KNOWN_CONNECTION_PATHS: frozenset[str] = DIRECT_CONNECTION_PATHS | frozenset({"relay"})
RELAY_STORAGE_CAPS: frozenset[str] = frozenset(
    {"storage", "remote_files", "remote_files_browse", "remote_files_write"}
)

ALLOWED_GPL_SPDX: frozenset[str] = frozenset({"GPL-3.0-OR-LATER", "GPL-3.0-ONLY", "GPL-3.0+"})
ALLOWED_MPL_SPDX: frozenset[str] = frozenset({"MPL-2.0"})

GPL_COMPONENT_PREFIXES: tuple[str, ...] = (
    "nectarlink-mcp",
    "nectarlink-cli",
    "desktop/",
    "android/",
)

MPL_COMPONENTS: frozenset[str] = frozenset(
    {
        "nectarlink-protocol",
        "nectarlink-core",
        "nectarlink-ffi",
        "nectarlink-feed-signature",
        "nectarlink-adb",
        "nectarlink-actions",
    }
)

POWER_TIERS: frozenset[str] = frozenset({"Standard", "Assist", "Elevated"})

PEER_TOGGLE_KEYS: frozenset[str] = frozenset(
    {
        "notifications_read",
        "notifications_reply",
        "notifications_dismiss",
        "clipboard_receive",
        "clipboard_send",
        "clipboard_images",
        "clipboard_history",
        "file_send",
        "file_receive",
        "remote_files_browse",
        "remote_files_write",
        "camera_stream",
        "microphone_stream",
        "screen_mirror",
        "virtual_display",
        "remote_input",
        "media_controls",
        "media_handoff",
        "url_handoff",
        "geo_handoff",
        "sms_read",
        "sms_send",
        "call_controls",
        "battery_telemetry",
        "find_device",
        "run_commands",
        "auto_reconnect",
    }
)

# Minimum power tier required for privileged toggles and wire capabilities.
TOGGLE_MIN_POWER_TIER: Mapping[str, str] = {
    "remote_input": "Assist",
    "virtual_display": "Elevated",
    "run_commands": "Elevated",
    "notifications_reply": "Assist",
    "notifications_dismiss": "Assist",
    "sms_send": "Assist",
}

POWER_TIER_RANK: Mapping[str, int] = {
    "Standard": 0,
    "Assist": 1,
    "Elevated": 2,
}

# Minimum Android SDK for selected capabilities.
CAP_MIN_ANDROID_SDK: Mapping[str, int] = {
    "virtual_display": 31,  # Android 12+
    "media_handoff": 30,
    "clipboard_images": 29,
    "notifications_reply": 28,
}


@dataclass(frozen=True)
class ProvenanceVerdict:
    component: str
    declared_spdx: str
    spdx_tier: str
    clean_room_only: bool
    allow_direct_copy: bool
    allow_direct_link: bool
    ok: bool
    violations: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class CapabilityNegotiationResult:
    ok: bool
    negotiated_wire_caps: tuple[str, ...]
    enabled_local_toggles: tuple[str, ...]
    blocked_capabilities: tuple[str, ...]
    power_tier: str
    connection_path: str
    enablement_remedies: Mapping[str, str]
    violations: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class FrameHeaderResult:
    ok: bool
    payload_len: int | None
    header_bytes_consumed: int
    error_code: str | None = None


@dataclass(frozen=True)
class SasVerificationResult:
    ok: bool
    sas_code: str | None
    error_code: str | None = None


@dataclass(frozen=True)
class FeedManifestVerdict:
    ok: bool
    seq: int | None
    artifact_sha256: str | None
    allow_unsigned_fallback: bool
    violations: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class KeepAlivePlan:
    interval_s: int
    estimated_wakeups_per_hr: int
    mode: str
    doze_safe: bool
    rationale: str


def _spdx_token_tier(declared_spdx: str) -> str:
    spdx = declared_spdx.strip().upper()
    if spdx in ALLOWED_GPL_SPDX:
        return "GPL-3.0-or-later"
    if spdx in ALLOWED_MPL_SPDX:
        return "MPL-2.0"
    return "UNKNOWN"


def _component_tier(component: str) -> str:
    comp = posixpath.normpath(component.strip().lower().replace("\\", "/")).lstrip("/")
    padded = f"/{comp}"
    if any(
        comp == p or comp.startswith(p) or (p.endswith("/") and f"/{p}" in padded)
        for p in GPL_COMPONENT_PREFIXES
    ):
        return "GPL-3.0-or-later"
    if any(comp == m or comp.startswith(f"{m}/") or f"/{m}/" in padded for m in MPL_COMPONENTS):
        return "MPL-2.0"
    return "UNKNOWN"


def _normalize_cap_name(cap: str) -> str:
    collapsed = re.sub(r"_+", "_", cap.replace(".", "_").replace("-", "_")).strip("_")
    return _VERSION_SUFFIX_RE.sub("", collapsed)


def audit_nectarlink_provenance(
    component: str,
    declared_spdx: str,
    telemetry_daily_count_on: bool,
    installer_signed: bool,
) -> ProvenanceVerdict:
    """Firewall GPL-3.0-or-later / MPL-2.0 components, telemetry pings, and unsigned updaters."""
    violations: list[str] = []
    if not isinstance(component, str) or not isinstance(declared_spdx, str):
        tier = "UNKNOWN"
        violations.append("INVALID_PROVENANCE_INPUT")
    else:
        comp_tier = _component_tier(component)
        spdx_tier = _spdx_token_tier(declared_spdx)
        if comp_tier != "UNKNOWN":
            tier = comp_tier
            if spdx_tier != comp_tier:
                violations.append("SPDX_DECLARATION_MISMATCH")
        else:
            tier = spdx_tier

    if telemetry_daily_count_on is not False:
        violations.append("OPT_OUT_TELEMETRY_PING_FORBIDDEN")

    if installer_signed is not True:
        violations.append("UNSIGNED_INSTALLER_ESCALATION_FORBIDDEN")

    if tier == "UNKNOWN":
        violations.append("UNDECLARED_OR_UNKNOWN_SPDX_TIER")

    # Clean-room rule: neither GPL-3.0-or-later nor MPL-2.0 upstream code may be copied or linked.
    return ProvenanceVerdict(
        component=component if isinstance(component, str) else "",
        declared_spdx=declared_spdx if isinstance(declared_spdx, str) else "",
        spdx_tier=tier,
        clean_room_only=True,
        allow_direct_copy=False,
        allow_direct_link=False,
        ok=len(violations) == 0,
        violations=tuple(violations),
    )


def negotiate_capability_matrix(
    hello_caps: Sequence[str],
    peer_toggles: Mapping[str, bool],
    power_tier: str,
    android_sdk: int,
    connection_path: str,
    remote_files_enabled: bool,
) -> CapabilityNegotiationResult:
    """Validate wire capabilities separately from 27 local toggles and 3 power tiers."""
    violations: list[str] = []
    blocked: list[str] = []
    remedies: dict[str, str] = {}

    if not isinstance(power_tier, str) or power_tier not in POWER_TIERS:
        violations.append("INVALID_POWER_TIER")
        tier_rank = -1
    else:
        tier_rank = POWER_TIER_RANK[power_tier]

    if isinstance(android_sdk, bool) or not isinstance(android_sdk, int) or android_sdk < 0:
        violations.append("INVALID_ANDROID_SDK")
        effective_sdk = -1
    else:
        effective_sdk = android_sdk

    if not isinstance(connection_path, str):
        violations.append("INVALID_CONNECTION_PATH")
        norm_path = ""
    else:
        norm_path = connection_path.strip().lower()
        if norm_path not in KNOWN_CONNECTION_PATHS:
            violations.append("UNKNOWN_CONNECTION_PATH")

    remote_files_ok = remote_files_enabled is True
    untrusted_path = norm_path not in DIRECT_CONNECTION_PATHS

    if not isinstance(hello_caps, Sequence) or isinstance(hello_caps, (str, bytes, bytearray)):
        violations.append("INVALID_HELLO_CAPS_TYPE")
        cap_items: Sequence[str] = ()
    else:
        cap_items = hello_caps

    if len(cap_items) > MAX_CAPABILITY_ENTRIES:
        violations.append("CAPABILITY_ENTRY_LIMIT_EXCEEDED")

    valid_wire_caps: list[str] = []
    for cap in cap_items[:MAX_CAPABILITY_ENTRIES]:
        if (
            not isinstance(cap, str)
            or len(cap) > MAX_CAPABILITY_TOKEN_LEN
            or not CAPABILITY_TOKEN_RE.fullmatch(cap)
        ):
            violations.append(f"INVALID_CAPABILITY_TOKEN:{cap!r}")
            continue
        if cap not in valid_wire_caps:
            valid_wire_caps.append(cap)

    if not isinstance(peer_toggles, Mapping):
        violations.append("INVALID_PEER_TOGGLES_TYPE")
        toggle_map: Mapping[str, bool] = {}
    else:
        toggle_map = peer_toggles
        for key in toggle_map:
            if not isinstance(key, str):
                violations.append(f"UNKNOWN_PEER_TOGGLE:{key!r}")
        unknown_toggles = sorted(
            k for k in toggle_map if isinstance(k, str) and k not in PEER_TOGGLE_KEYS
        )
        for key in unknown_toggles:
            violations.append(f"UNKNOWN_PEER_TOGGLE:{key}")

    enabled_toggles: list[str] = []
    for toggle in sorted(PEER_TOGGLE_KEYS):
        if toggle_map.get(toggle, False) is not True:
            continue

        reasons: list[str] = []
        if toggle in RELAY_STORAGE_CAPS and untrusted_path and not remote_files_ok:
            reasons.append(
                "Enable explicit remote_files_enabled opt-in or switch to direct LAN/USB path."
            )

        min_tier = TOGGLE_MIN_POWER_TIER.get(toggle)
        if min_tier is not None and tier_rank < POWER_TIER_RANK[min_tier]:
            reasons.append(
                f"Upgrade power_tier from {power_tier} to {min_tier} to enable {toggle}."
            )

        min_sdk = CAP_MIN_ANDROID_SDK.get(toggle)
        if min_sdk is not None and effective_sdk < min_sdk:
            reasons.append(
                f"Device Android SDK {effective_sdk} is below required SDK {min_sdk} for {toggle}."
            )

        if reasons:
            blocked.append(toggle)
            remedies[toggle] = " ".join(reasons)
        else:
            enabled_toggles.append(toggle)

    for cap in valid_wire_caps:
        norm_cap = _normalize_cap_name(cap)
        reasons = []
        if norm_cap in RELAY_STORAGE_CAPS and untrusted_path and not remote_files_ok:
            reasons.append(
                "Storage over untrusted/relay path is blocked without remote_files_enabled=True; "
                "switch to LAN/USB or enable opt-in."
            )
        min_tier = TOGGLE_MIN_POWER_TIER.get(norm_cap)
        if min_tier is not None and tier_rank < POWER_TIER_RANK[min_tier]:
            reasons.append(
                f"Upgrade power_tier from {power_tier} to {min_tier} to enable {cap}."
            )
        min_sdk = CAP_MIN_ANDROID_SDK.get(norm_cap)
        if min_sdk is not None and effective_sdk < min_sdk:
            reasons.append(f"Upgrade Android SDK from {effective_sdk} to >= {min_sdk} for {cap}.")

        if reasons:
            if cap not in blocked:
                blocked.append(cap)
            remedies[cap] = " ".join(reasons)

    return CapabilityNegotiationResult(
        ok=len(violations) == 0,
        negotiated_wire_caps=tuple(c for c in valid_wire_caps if c not in blocked),
        enabled_local_toggles=tuple(enabled_toggles),
        blocked_capabilities=tuple(blocked),
        power_tier=power_tier if isinstance(power_tier, str) else "",
        connection_path=norm_path,
        enablement_remedies=remedies,
        violations=tuple(violations),
    )


def validate_leb128_cbor_frame_header(
    raw_header_bytes: bytes,
    max_control_bytes: int = DEFAULT_MAX_CONTROL_BYTES,
) -> FrameHeaderResult:
    """Decode and validate a 1-4 byte unsigned LEB128 CBOR control frame length prefix."""
    if isinstance(max_control_bytes, bool) or not isinstance(max_control_bytes, int) or max_control_bytes < 0:
        return FrameHeaderResult(
            ok=False,
            payload_len=None,
            header_bytes_consumed=0,
            error_code="INVALID_MAX_CONTROL_BYTES",
        )
    if not isinstance(raw_header_bytes, (bytes, bytearray)):
        return FrameHeaderResult(
            ok=False,
            payload_len=None,
            header_bytes_consumed=0,
            error_code="INVALID_HEADER_BYTES",
        )
    if not raw_header_bytes:
        return FrameHeaderResult(
            ok=False,
            payload_len=None,
            header_bytes_consumed=0,
            error_code="TRUNCATED_HEADER",
        )

    value = 0
    shift = 0
    consumed = 0
    terminated = False

    for byte in raw_header_bytes:
        consumed += 1
        if consumed > MAX_LEB128_BYTES:
            return FrameHeaderResult(
                ok=False,
                payload_len=None,
                header_bytes_consumed=consumed,
                error_code="LEB128_HEADER_OVERFLOW",
            )
        value |= (byte & 0x7F) << shift
        if (byte & 0x80) == 0:
            terminated = True
            # Reject non-canonical trailing zero continuation byte
            if consumed > 1 and byte == 0:
                return FrameHeaderResult(
                    ok=False,
                    payload_len=None,
                    header_bytes_consumed=consumed,
                    error_code="NON_CANONICAL_LEB128",
                )
            break
        shift += 7

    if not terminated:
        return FrameHeaderResult(
            ok=False,
            payload_len=None,
            header_bytes_consumed=consumed,
            error_code="TRUNCATED_HEADER",
        )

    if value > max_control_bytes:
        return FrameHeaderResult(
            ok=False,
            payload_len=value,
            header_bytes_consumed=consumed,
            error_code="FRAME_TOO_LARGE",
        )

    return FrameHeaderResult(
        ok=True,
        payload_len=value,
        header_bytes_consumed=consumed,
        error_code=None,
    )


def verify_sas_commit_reveal(
    commit_sha256_hex: str,
    nonce_a_bytes: bytes,
    nonce_b_bytes: bytes,
    elapsed_s: float,
    failed_attempts: int,
) -> SasVerificationResult:
    """Verify SAS commit-reveal binding using constant-time digest comparison."""
    if isinstance(failed_attempts, bool) or not isinstance(failed_attempts, int) or failed_attempts < 0:
        return SasVerificationResult(
            ok=False, sas_code=None, error_code="INVALID_ATTEMPT_COUNT"
        )
    if failed_attempts >= MAX_FAILED_ATTEMPTS:
        return SasVerificationResult(
            ok=False, sas_code=None, error_code="PAIRING_LOCKED_OUT"
        )
    if (
        isinstance(elapsed_s, bool)
        or not isinstance(elapsed_s, (int, float))
        or not (0 <= elapsed_s <= PAIRING_TTL_S)
    ):
        return SasVerificationResult(
            ok=False, sas_code=None, error_code="PAIRING_TTL_EXPIRED"
        )
    if not isinstance(commit_sha256_hex, str) or not SHA256_HEX_RE.fullmatch(commit_sha256_hex):
        return SasVerificationResult(
            ok=False, sas_code=None, error_code="INVALID_COMMIT_DIGEST"
        )
    if not isinstance(nonce_a_bytes, (bytes, bytearray)) or not isinstance(nonce_b_bytes, (bytes, bytearray)):
        return SasVerificationResult(
            ok=False, sas_code=None, error_code="INVALID_NONCE_TYPE"
        )
    if not nonce_a_bytes or not nonce_b_bytes:
        return SasVerificationResult(
            ok=False, sas_code=None, error_code="EMPTY_NONCE"
        )

    expected_commit = hashlib.sha256(nonce_a_bytes).hexdigest()
    if not hmac.compare_digest(expected_commit, commit_sha256_hex.lower()):
        return SasVerificationResult(
            ok=False, sas_code=None, error_code="COMMIT_MISMATCH"
        )

    sas_digest = hashlib.sha256(nonce_a_bytes + nonce_b_bytes).digest()
    sas_int = int.from_bytes(sas_digest[:4], "big") % 1_000_000
    return SasVerificationResult(ok=True, sas_code=f"{sas_int:06d}", error_code=None)


def verify_dual_signed_feed_manifest(
    manifest: Mapping[str, object],
    last_seen_seq: int,
    now_epoch_s: int,
    max_age_s: int,
    ed25519_ok: bool,
    ml_dsa_65_ok: bool,
) -> FeedManifestVerdict:
    """Require dual Ed25519 + FIPS 204 ML-DSA-65 signatures, monotonic seq, freshness, and SHA-256."""
    if not isinstance(manifest, Mapping):
        return FeedManifestVerdict(
            ok=False,
            seq=None,
            artifact_sha256=None,
            allow_unsigned_fallback=False,
            violations=("INVALID_MANIFEST_TYPE",),
        )
    violations: list[str] = []

    if ed25519_ok is not True:
        violations.append("ED25519_SIGNATURE_INVALID")
    if ml_dsa_65_ok is not True:
        violations.append("ML_DSA_65_SIGNATURE_INVALID")

    seq_raw = manifest.get("seq")
    seq_val: int | None = None
    if isinstance(seq_raw, bool) or not isinstance(seq_raw, int) or seq_raw < 0:
        violations.append("INVALID_SEQUENCE_NUMBER")
    elif isinstance(last_seen_seq, bool) or not isinstance(last_seen_seq, int) or last_seen_seq < 0:
        violations.append("INVALID_LAST_SEEN_SEQ")
    else:
        seq_val = seq_raw
        if seq_val <= last_seen_seq:
            violations.append("SEQUENCE_REPLAY_DETECTED")

    issued_raw = manifest.get("issued_at_s")
    if isinstance(issued_raw, bool) or not isinstance(issued_raw, int) or issued_raw < 0:
        violations.append("INVALID_ISSUED_AT")
    elif (
        isinstance(now_epoch_s, bool)
        or not isinstance(now_epoch_s, int)
        or now_epoch_s < 0
        or isinstance(max_age_s, bool)
        or not isinstance(max_age_s, int)
        or max_age_s < 0
    ):
        violations.append("INVALID_FRESHNESS_WINDOW")
    else:
        age_s = now_epoch_s - issued_raw
        if age_s < 0:
            violations.append("MANIFEST_FROM_FUTURE")
        elif age_s > max_age_s:
            violations.append("MANIFEST_STALE")

    artifact_sha = manifest.get("artifact_sha256")
    expected_sha = manifest.get("expected_sha256")
    artifact_sha_str: str | None = None
    if not isinstance(artifact_sha, str) or not SHA256_HEX_RE.fullmatch(artifact_sha):
        violations.append("INVALID_ARTIFACT_SHA256")
    else:
        artifact_sha_str = artifact_sha.lower()
        if expected_sha is not None:
            if not isinstance(expected_sha, str) or not SHA256_HEX_RE.fullmatch(expected_sha):
                violations.append("ARTIFACT_SHA256_MISMATCH")
            elif not hmac.compare_digest(artifact_sha_str, expected_sha.lower()):
                violations.append("ARTIFACT_SHA256_MISMATCH")

    return FeedManifestVerdict(
        ok=len(violations) == 0,
        seq=seq_val,
        artifact_sha256=artifact_sha_str,
        allow_unsigned_fallback=False,
        violations=tuple(violations),
    )


def plan_idle_link_keepalive(
    phone_screen_on: bool,
    active_streams: int,
    connection_path: str,
) -> KeepAlivePlan:
    """Adaptive Doze keep-alive planner fixing 5s wake-storm (1,200-1,600 Wi-Fi wakeups/hr)."""
    if not isinstance(phone_screen_on, bool):
        raise ValueError("phone_screen_on must be a bool")
    if isinstance(active_streams, bool) or not isinstance(active_streams, int) or active_streams < 0:
        raise ValueError("active_streams must be a non-negative int")
    if not isinstance(connection_path, str):
        raise ValueError("connection_path must be a str")

    norm_path = connection_path.strip().lower()
    if active_streams > 0:
        return KeepAlivePlan(
            interval_s=15,
            estimated_wakeups_per_hr=240,
            mode="ACTIVE_STREAM",
            doze_safe=False,
            rationale=f"Maintaining 15s liveness probe for {active_streams} active stream(s) on {norm_path}.",
        )
    if phone_screen_on:
        return KeepAlivePlan(
            interval_s=60,
            estimated_wakeups_per_hr=60,
            mode="INTERACTIVE_IDLE",
            doze_safe=True,
            rationale=f"Screen-on idle link on {norm_path} uses 60s probe instead of 5s wake-storm.",
        )
    # Screen off and zero active streams: rest link to stay <= 12 wakeups/hr.
    return KeepAlivePlan(
        interval_s=0,
        estimated_wakeups_per_hr=4,
        mode="DOZE_REST",
        doze_safe=True,
        rationale=(
            f"Idle screen-off link on {norm_path} rests with 0s periodic ping "
            "(push/event-driven wakeup only, <= 12 wakeups/hr; remediates #1729)."
        ),
    )
