"""Pure Python stdlib ChaosControl Wave LLV Phase-2 preflight & scrubber auditor."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import re
from typing import Any, Mapping, Sequence
import unicodedata
from urllib.parse import unquote, urlsplit

MAX_ENVELOPE_BYTES = 2_097_152
MAX_BATCH_TIMEOUT_MS = 300_000
MAX_EPIC_BODY_CHARS = 61_500
_MAX_NESTING_DEPTH = 64
_MAX_STEPS = 10_000

FORBIDDEN_INNER_KEYS = frozenset({"session_id", "task_id"})
GITHUB_BATCH_CMD = "github.issue_batch"
EXEC_3D_AUDIO_CMDS = frozenset({
    "3d_mesh_gen",
    "3dgs_train",
    "3dgs_render",
    "blender_headless",
    "tts_voice",
})

HEX40_RE = re.compile(r"\b[0-9a-f]{40}\b")
HEX64_RE = re.compile(r"\b[0-9a-f]{64}\b")
BACKUP_FILE_RE = re.compile(r"\bbackup-[A-Za-z0-9_.-]*issue-\d+-\d+\.json\b")
HTML_CODE_SUMMARY_RE = re.compile(r"<code>[^<]+</code>\s*\(\d+\s+B\)")
CANDIDATE_PAN_RE = re.compile(r"(?<!\w)(?:\d[ -]?){13,19}(?!\w)")
OTP_CONTEXT_RE = re.compile(
    r"(?i)\b(?:otp|one[-\s]?time[-\s]?password|passcode|verification\s+code)\s*[:=]\s*(\d{4,8})\b"
)
BASE64_INLINE_DATA_URI_RE = re.compile(r"data:[^;,\s]+;base64,[A-Za-z0-9+/=]{128,}")


def _strip_invisible(text: str) -> str:
    nfkc = unicodedata.normalize("NFKC", text)
    return "".join(ch for ch in nfkc if unicodedata.category(ch) not in {"Cf", "Mn"})


def _strip_scan_noise(text: str) -> str:
    nfkc = unicodedata.normalize("NFKC", text)
    return "".join(
        ch for ch in nfkc
        if unicodedata.category(ch) not in {"Cf", "Mn"}
        and (unicodedata.category(ch) != "Cc" or ch in "\t\n\r")
    )


def _has_forbidden_ctrl(text: str) -> bool:
    return any(unicodedata.category(ch) == "Cc" and ch not in "\t\n\r" for ch in text)


def _has_invisible_or_ctrl(text: str) -> bool:
    return any(unicodedata.category(ch) in {"Cc", "Cf", "Mn"} for ch in text)


def _is_safe_local_file_uri(uri: str) -> bool:
    if not isinstance(uri, str) or _has_invisible_or_ctrl(uri):
        return False
    if not uri.startswith("file://") or "?" in uri or "#" in uri or "\\" in uri:
        return False
    parsed = urlsplit(uri)
    if parsed.scheme != "file" or parsed.netloc not in ("", "localhost"):
        return False
    if parsed.query or parsed.fragment:
        return False
    decoded = parsed.path
    for _ in range(8):
        if _has_invisible_or_ctrl(decoded) or "\\" in decoded or decoded.startswith("//"):
            return False
        norm_step = unicodedata.normalize("NFKC", decoded)
        if "\\" in norm_step or norm_step.startswith("//"):
            return False
        step_parts = [p for p in re.split(r"[\\/]+", norm_step) if p]
        if any(p == ".." for p in step_parts):
            return False
        nxt = unquote(decoded)
        if nxt == decoded:
            break
        decoded = nxt
    else:
        if unquote(decoded) != decoded:
            return False
    if _has_invisible_or_ctrl(decoded) or "\\" in decoded or decoded.startswith("//"):
        return False
    path = unicodedata.normalize("NFKC", decoded)
    parts = [p for p in re.split(r"[\\/]+", path) if p]
    return bool(parts) and not any(p == ".." for p in parts)


@dataclass(frozen=True)
class AuditResult:
    ok: bool
    errors: tuple[str, ...]
    metrics: Mapping[str, Any]


def _luhn_valid(digits: str) -> bool:
    if not (13 <= len(digits) <= 19) or not digits.isdigit() or len(set(digits)) == 1:
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        d = ord(ch) - 48
        if idx % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return (total % 10) == 0


def _find_forbidden_keys(node: Any, path: str = "inner_task", depth: int = 0) -> list[str]:
    if depth > _MAX_NESTING_DEPTH:
        return [f"MAX_NESTING_DEPTH_EXCEEDED:{path}"]
    hits: list[str] = []
    if isinstance(node, Mapping):
        for k, v in node.items():
            ks = str(k)
            norm_k = _strip_invisible(ks).strip().casefold()
            if norm_k in FORBIDDEN_INNER_KEYS:
                hits.append(f"FORBIDDEN_INNER_KEY:{path}.{ks}")
            hits.extend(_find_forbidden_keys(v, f"{path}.{ks}", depth + 1))
    elif isinstance(node, (list, tuple)):
        for idx, item in enumerate(node):
            hits.extend(_find_forbidden_keys(item, f"{path}[{idx}]", depth + 1))
    return hits


def audit_wave_envelope_preflight(
    envelope_meta: Mapping[str, Any],
    inner_task: Mapping[str, Any],
    *,
    envelope_bytes: int | None = None,
    seen_pairs: Sequence[tuple[str, str]] = (),
    deny_markers: Sequence[str] = (),
) -> AuditResult:
    """Validate 1-to-1 lease isolation, envelope/timeout budgets, and command-scoped lease rules."""
    errors: list[str] = []
    raw_sid = str(envelope_meta.get("session_id") or "")
    raw_cid = str(envelope_meta.get("campaign_id") or "")
    if _has_invisible_or_ctrl(raw_sid) or _has_invisible_or_ctrl(raw_cid):
        errors.append("INVALID_SESSION_OR_CAMPAIGN_ID_CHARS")
    session_id = _strip_invisible(raw_sid).strip()
    campaign_id = _strip_invisible(raw_cid).strip()
    if not session_id or not campaign_id:
        errors.append("MISSING_SESSION_OR_CAMPAIGN_ID")
    else:
        for prev_sid, prev_cid in seen_pairs:
            p_sid = _strip_invisible(str(prev_sid)).strip()
            p_cid = _strip_invisible(str(prev_cid)).strip()
            if p_sid == session_id and p_cid != campaign_id:
                errors.append(f"SESSION_REUSED_ACROSS_CAMPAIGNS:{session_id}")
            if p_cid == campaign_id and p_sid != session_id:
                errors.append(f"CAMPAIGN_SPLIT_ACROSS_SESSIONS:{campaign_id}")

    errors.extend(_find_forbidden_keys(inner_task))

    if envelope_bytes is None:
        raw_val = envelope_meta.get("envelope_bytes", 0)
        envelope_bytes = raw_val if type(raw_val) is int else MAX_ENVELOPE_BYTES + 1
    elif type(envelope_bytes) is not int:
        errors.append("INVALID_ENVELOPE_BYTES")
        envelope_bytes = MAX_ENVELOPE_BYTES + 1
    if envelope_bytes <= 0 or envelope_bytes > MAX_ENVELOPE_BYTES:
        errors.append(f"ENVELOPE_BYTES_OUT_OF_BUDGET:{envelope_bytes}>{MAX_ENVELOPE_BYTES}")

    timeout_ms = inner_task.get("batch_timeout_ms")
    if type(timeout_ms) is not int:
        errors.append("INVALID_BATCH_TIMEOUT_MS")
    elif timeout_ms <= 0 or timeout_ms > MAX_BATCH_TIMEOUT_MS:
        errors.append(f"BATCH_TIMEOUT_EXCEEDED:{timeout_ms}>{MAX_BATCH_TIMEOUT_MS}")

    steps = inner_task.get("steps")
    github_batch_steps = 0
    exec_steps = 0
    file_uploads = 0
    lowered_markers = tuple(_strip_invisible(m).lower() for m in deny_markers if m)

    if not isinstance(steps, list) or not steps or len(steps) > _MAX_STEPS:
        errors.append("EMPTY_OR_INVALID_STEPS")
    else:
        for idx, step in enumerate(steps):
            if not isinstance(step, Mapping):
                errors.append(f"STEP_NOT_MAPPING:{idx}")
                continue
            raw_cmd = str(step.get("cmd") or "")
            raw_cap = str(step.get("capability") or "")
            if _has_invisible_or_ctrl(raw_cmd) or _has_invisible_or_ctrl(raw_cap):
                errors.append(f"INVALID_STEP_CMD_OR_CAP_CHARS:{idx}")
            cmd = _strip_scan_noise(raw_cmd).strip().lower()
            cap = _strip_scan_noise(raw_cap).strip().lower()
            if cmd == GITHUB_BATCH_CMD:
                github_batch_steps += 1
                if cap in EXEC_3D_AUDIO_CMDS:
                    errors.append(f"COMMAND_SCOPE_LEAK:{idx}:{cmd}:{cap}")
                ops = step.get("operations")
                if isinstance(ops, list):
                    for oidx, op in enumerate(ops):
                        if not isinstance(op, Mapping):
                            errors.append(f"OP_NOT_MAPPING:{idx}.{oidx}")
                            continue
                        for field in ("upload_path", "patch_path", "file_uri"):
                            val = op.get(field)
                            if val is not None:
                                s_val = str(val)
                                if not _is_safe_local_file_uri(s_val):
                                    errors.append(f"UPLOAD_NOT_FILE_URI:{idx}.{oidx}.{field}")
                                else:
                                    file_uploads += 1
                        if BASE64_INLINE_DATA_URI_RE.search(_strip_scan_noise(str(op))):
                            errors.append(f"INLINE_LLM_BASE64_UPLOAD:{idx}.{oidx}")
            elif cmd in EXEC_3D_AUDIO_CMDS or cap in EXEC_3D_AUDIO_CMDS:
                exec_steps += 1
                if lowered_markers:
                    blob = _strip_scan_noise(str(step)).lower()
                    for marker in lowered_markers:
                        if marker in blob:
                            errors.append(f"EXEC_STEP_DENY_MARKER:{idx}:{marker}")

    return AuditResult(
        ok=len(errors) == 0,
        errors=tuple(errors),
        metrics={
            "envelope_bytes": envelope_bytes,
            "batch_timeout_ms": timeout_ms,
            "github_batch_steps": github_batch_steps,
            "exec_steps": exec_steps,
            "file_uri_uploads": file_uploads,
        },
    )


def audit_receipt_redaction_integrity(
    original_text: str,
    scrubbed_text: str,
    *,
    expected_digests: Sequence[str] = (),
) -> AuditResult:
    """Ensure digests, backup filenames, and HTML code summaries survive scrubbing while PANs/OTPs are removed."""
    errors: list[str] = []
    preserved_digests = 0
    for digest in expected_digests:
        if digest not in scrubbed_text:
            errors.append(f"DIGEST_CORRUPTED:{digest[:12]}")
        else:
            preserved_digests += 1

    orig_hex40 = set(HEX40_RE.findall(original_text))
    scrub_hex40 = set(HEX40_RE.findall(scrubbed_text))
    for h in sorted(orig_hex40 - scrub_hex40):
        errors.append(f"HEX40_SCRUBBED:{h[:12]}")

    orig_hex64 = set(HEX64_RE.findall(original_text))
    scrub_hex64 = set(HEX64_RE.findall(scrubbed_text))
    for h in sorted(orig_hex64 - scrub_hex64):
        errors.append(f"HEX64_SCRUBBED:{h[:12]}")

    orig_backups = set(BACKUP_FILE_RE.findall(original_text))
    scrub_backups = set(BACKUP_FILE_RE.findall(scrubbed_text))
    for b in sorted(orig_backups - scrub_backups):
        errors.append(f"BACKUP_FILENAME_SCRUBBED:{b}")

    orig_codes = set(HTML_CODE_SUMMARY_RE.findall(original_text))
    scrub_codes = set(HTML_CODE_SUMMARY_RE.findall(scrubbed_text))
    for c in sorted(orig_codes - scrub_codes):
        errors.append(f"HTML_CODE_SUMMARY_SCRUBBED:{c}")

    if _has_forbidden_ctrl(scrubbed_text):
        errors.append("FORBIDDEN_CONTROL_CHAR_IN_SCRUBBED")
    norm_scrubbed = _strip_scan_noise(scrubbed_text)
    for match in CANDIDATE_PAN_RE.finditer(norm_scrubbed):
        digits = match.group(0).replace(" ", "").replace("-", "")
        if _luhn_valid(digits):
            errors.append("UNSCRUBBED_LUHN_PAN")
            break

    if OTP_CONTEXT_RE.search(norm_scrubbed):
        errors.append("UNSCRUBBED_OTP")

    return AuditResult(
        ok=len(errors) == 0,
        errors=tuple(errors),
        metrics={
            "preserved_expected_digests": preserved_digests,
            "preserved_hex40": len(orig_hex40 & scrub_hex40),
            "preserved_hex64": len(orig_hex64 & scrub_hex64),
            "preserved_backups": len(orig_backups & scrub_backups),
            "preserved_html_summaries": len(orig_codes & scrub_codes),
        },
    )


def audit_wave_epic_hygiene(
    body_text: str,
    *,
    raw_patch_bytes: bytes,
    inline_diff_sha256: str,
    b64_archive_patch_sha256: str,
    max_chars: int = MAX_EPIC_BODY_CHARS,
) -> AuditResult:
    """Verify Epic Markdown length, typography/color rules, and Triple-Format Patch SHA-256 parity."""
    if type(max_chars) is not int or max_chars <= 0:
        raise ValueError("max_chars must be a positive integer")
    if not isinstance(raw_patch_bytes, (bytes, bytearray)):
        raise TypeError("raw_patch_bytes must be bytes or bytearray")

    errors: list[str] = []
    char_count = len(body_text)
    if char_count > max_chars:
        errors.append(f"BODY_EXCEEDS_MAX_CHARS:{char_count}>{max_chars}")
    if _has_forbidden_ctrl(body_text):
        errors.append("FORBIDDEN_CONTROL_CHAR")
    em_dash_count = body_text.count("\u2014")
    if em_dash_count > 0:
        errors.append(f"FORBIDDEN_EM_DASH_COUNT:{em_dash_count}")
    bad_hex_token = "#" + "005596"
    bad_hex_count = _strip_invisible(body_text).lower().count(bad_hex_token)
    if bad_hex_count > 0:
        errors.append(f"FORBIDDEN_COLOR_HEX_COUNT:{bad_hex_count}")

    raw_sha = hashlib.sha256(bytes(raw_patch_bytes)).hexdigest()
    norm_inline = inline_diff_sha256.strip().lower()
    norm_b64 = b64_archive_patch_sha256.strip().lower()
    raw_sha_b = raw_sha.encode("ascii")
    inline_ok = norm_inline.isascii() and hmac.compare_digest(raw_sha_b, norm_inline.encode("ascii"))
    b64_ok = norm_b64.isascii() and hmac.compare_digest(raw_sha_b, norm_b64.encode("ascii"))
    if not inline_ok:
        errors.append("INLINE_DIFF_SHA256_MISMATCH")
    if not b64_ok:
        errors.append("BASE64_ARCHIVE_SHA256_MISMATCH")

    return AuditResult(
        ok=len(errors) == 0,
        errors=tuple(errors),
        metrics={
            "char_count": char_count,
            "em_dash_count": em_dash_count,
            "forbidden_hex_count": bad_hex_count,
            "raw_patch_sha256": raw_sha,
            "triple_format_parity": inline_ok and b64_ok,
        },
    )
