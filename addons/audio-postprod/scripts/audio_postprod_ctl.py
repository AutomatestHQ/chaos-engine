#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Scoped preset resolver, cloud-training egress guard, and supply-chain firewall for audio post-production."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import re
import sys
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

FORBIDDEN_LICENSES: frozenset[str] = frozenset({
    "AGPL-3.0",
    "AGPL-3.0-ONLY",
    "AGPL-3.0-OR-LATER",
    "GPL-2.0",
    "GPL-2.0-ONLY",
    "GPL-2.0-OR-LATER",
    "GPL-3.0",
    "GPL-3.0-ONLY",
    "GPL-3.0-OR-LATER",
    "LGPL-2.1",
    "LGPL-2.1-ONLY",
    "LGPL-2.1-OR-LATER",
    "LGPL-3.0",
    "LGPL-3.0-ONLY",
    "LGPL-3.0-OR-LATER",
    "CC-BY-NC",
    "CC-BY-NC-4.0",
})

CLOUD_TRAINING_HOSTS: frozenset[str] = frozenset({
    "auphonic.com",
    "us.auphonic.com",
    "api.auphonic.com",
})

_PIPE_TO_SHELL_RE = re.compile(
    r"(?:curl|wget)\b[^|\n]*\|\s*(?:sudo\s+)?(?:env\s+)?(?:(?:/[A-Za-z0-9_./-]+/)?(?:ba|z|da|k)?sh|python3?(?:\.\d+)?)\b"
    r"|\b(?:sudo\s+)?(?:(?:/[A-Za-z0-9_./-]+/)?(?:ba|z|da|k)?sh)\s+<\(\s*(?:curl|wget)\b",
    re.IGNORECASE,
)
_CLOUD_TRAINING_HOST_RE = re.compile(
    r"(?<![a-z0-9-])(?:[a-z0-9-]+\.)*"
    + r"(?:" + "|".join(re.escape(h) for h in sorted(CLOUD_TRAINING_HOSTS)) + r")"
    + r"(?![a-z0-9-])",
    re.IGNORECASE,
)
_SCOPED_PRESET_RE = re.compile(r"^(?P<scope>chaos|omg|automatest|shaft):(?P<slug>[a-z0-9][a-z0-9._-]{1,63})$")
_SPDX_OP_TOKENS: frozenset[str] = frozenset({"AND", "OR", "WITH"})
_CONTROL_OR_WS_RE = re.compile(r"[\s\x00-\x1f\x7f]")


@dataclass(frozen=True, slots=True)
class ScopedPreset:
    scope: str
    slug: str
    denoise_mode: str
    filter_mode: str
    target_lufs: float
    true_peak_dbtp: float
    max_dialog_lra_lu: float
    cut_mode: str

    def canonical_json(self) -> str:
        payload = {
            "cut_mode": self.cut_mode,
            "denoise_mode": self.denoise_mode,
            "filter_mode": self.filter_mode,
            "max_dialog_lra_lu": round(self.max_dialog_lra_lu, 2),
            "scope": self.scope,
            "slug": self.slug,
            "target_lufs": round(self.target_lufs, 2),
            "true_peak_dbtp": round(self.true_peak_dbtp, 2),
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))

    @property
    def preset_sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


BUILTIN_SCOPED_PRESETS: dict[str, ScopedPreset] = {
    "omg:mobile-mic-v9.3": ScopedPreset(
        scope="omg",
        slug="mobile-mic-v9.3",
        denoise_mode="voice_cleaner_keep_music",
        filter_mode="autoeq_speech_bwe",
        target_lufs=-14.0,
        true_peak_dbtp=-1.5,
        max_dialog_lra_lu=4.5,
        cut_mode="export_uncut_edl",
    ),
    "automatest:shorts-v9.3": ScopedPreset(
        scope="automatest",
        slug="shorts-v9.3",
        denoise_mode="voice_cleaner_keep_music",
        filter_mode="autoeq_speech_bwe",
        target_lufs=-14.0,
        true_peak_dbtp=-1.5,
        max_dialog_lra_lu=4.5,
        cut_mode="export_uncut_edl",
    ),
    "automatest:course-acx-v1": ScopedPreset(
        scope="automatest",
        slug="course-acx-v1",
        denoise_mode="speech_isolation_studio_dereverb",
        filter_mode="autoeq_speech_bwe",
        target_lufs=-16.0,
        true_peak_dbtp=-1.5,
        max_dialog_lra_lu=6.0,
        cut_mode="set_cuts_to_silence_on_ide",
    ),
    "chaos:ptt-raw-v1": ScopedPreset(
        scope="chaos",
        slug="ptt-raw-v1",
        denoise_mode="speech_isolation_studio_dereverb",
        filter_mode="autoeq_deplosive",
        target_lufs=-16.0,
        true_peak_dbtp=-1.5,
        max_dialog_lra_lu=5.0,
        cut_mode="none",
    ),
}


def resolve_scoped_preset(
    preset_ref: str,
    *,
    expected_sha256: str = "",
    registry: dict[str, ScopedPreset] | None = None,
) -> dict[str, Any]:
    """Resolve an explicit `<scope>:<slug>` preset without ambiguous personal/shared/default shadowing."""
    clean_ref = (preset_ref or "").strip()
    if not _SCOPED_PRESET_RE.fullmatch(clean_ref):
        raise ValueError(
            f"PRESET_NAMESPACE_REQUIRED: bare or malformed preset {preset_ref!r}; use '<scope>:<slug>'"
        )
    active_reg = BUILTIN_SCOPED_PRESETS if registry is None else registry
    preset = active_reg.get(clean_ref)
    if preset is None:
        raise KeyError(f"PRESET_NOT_FOUND: {clean_ref!r}")
    digest = preset.preset_sha256
    expected = (expected_sha256 or "").strip().lower()
    if expected and not hmac.compare_digest(expected, digest):
        raise ValueError(
            f"PRESET_DIGEST_MISMATCH: expected {expected}, got {digest}"
        )
    return {
        "ok": True,
        "ref": clean_ref,
        "preset_sha256": digest,
        "config": json.loads(preset.canonical_json()),
    }


def audit_cli_or_egress_command(
    command: str,
    *,
    allow_external_cloud_upload: bool = False,
) -> dict[str, Any]:
    """Block pipe-to-shell installers and unconsented presenter audio uploads to external cloud training APIs."""
    text = (command or "").strip()
    if _PIPE_TO_SHELL_RE.search(text):
        return {
            "ok": False,
            "error_code": "SUPPLY_CHAIN_PIPE_TO_SHELL_BLOCKED",
            "reason": "Unverified curl/wget pipe-to-shell installer is forbidden; require SHA-256 pinned binary.",
        }
    match = _CLOUD_TRAINING_HOST_RE.search(text)
    if match and not allow_external_cloud_upload:
        return {
            "ok": False,
            "error_code": "CLOUD_TRAINING_EGRESS_BLOCKED",
            "reason": f"External audio upload to {match.group(0).lower()} blocked by local-first privacy firewall.",
        }
    return {"ok": True, "error_code": ""}


def audit_dependency_license(spdx_id: str) -> dict[str, Any]:
    norm = (spdx_id or "").strip().upper()
    tokens = [tok for tok in re.split(r"[\s()]+", norm) if tok and tok not in _SPDX_OP_TOKENS]
    if not tokens:
        return {
            "ok": False,
            "error_code": "LICENSE_FIREWALL_BLOCKED",
            "spdx": spdx_id,
        }
    for tok in tokens:
        if tok in FORBIDDEN_LICENSES or tok.startswith(("AGPL", "GPL", "LGPL")) or "CC-BY-NC" in tok:
            return {
                "ok": False,
                "error_code": "LICENSE_FIREWALL_BLOCKED",
                "spdx": spdx_id,
            }
    return {"ok": True, "spdx": spdx_id}


def audit_webhook_contract(
    url: str,
    *,
    has_hmac_sha256: bool,
    allows_unsigned_multipart_retry: bool = False,
) -> dict[str, Any]:
    raw_url = (url or "").strip()
    if not raw_url or _CONTROL_OR_WS_RE.search(raw_url):
        return {
            "ok": False,
            "error_code": "WEBHOOK_CLEARTEXT_FORBIDDEN",
            "reason": "Media completion webhooks must use a valid HTTPS URL.",
        }
    try:
        parts = urlsplit(raw_url)
        _ = parts.port
    except ValueError:
        return {
            "ok": False,
            "error_code": "WEBHOOK_CLEARTEXT_FORBIDDEN",
            "reason": "Media completion webhooks must use a valid HTTPS URL.",
        }
    if parts.scheme.lower() != "https" or not parts.hostname:
        return {
            "ok": False,
            "error_code": "WEBHOOK_CLEARTEXT_FORBIDDEN",
            "reason": "Media completion webhooks must use HTTPS.",
        }
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return {
            "ok": False,
            "error_code": "WEBHOOK_CLEARTEXT_FORBIDDEN",
            "reason": "Media completion webhooks forbid embedded URL userinfo.",
        }
    if not has_hmac_sha256 or allows_unsigned_multipart_retry:
        return {
            "ok": False,
            "error_code": "WEBHOOK_UNSIGNED_CALLBACK_FORBIDDEN",
            "reason": "Webhooks require HMAC-SHA256 signatures and forbid unsigned multipart fallback retries.",
        }
    return {"ok": True, "host": parts.hostname.lower()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chaos audio-postprod add-on controller")
    sub = parser.add_subparsers(dest="subcmd", required=True)
    p_res = sub.add_parser("resolve-preset")
    p_res.add_argument("--ref", required=True)
    p_res.add_argument("--sha256", default="")

    p_cmd = sub.add_parser("audit-command")
    p_cmd.add_argument("--cmd", required=True)

    p_wh = sub.add_parser("audit-webhook")
    p_wh.add_argument("--url", required=True)
    p_wh.add_argument("--has-hmac", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.subcmd == "resolve-preset":
            out = resolve_scoped_preset(args.ref, expected_sha256=args.sha256)
        elif args.subcmd == "audit-command":
            out = audit_cli_or_egress_command(args.cmd)
        else:
            out = audit_webhook_contract(args.url, has_hmac_sha256=bool(args.has_hmac))
    except (ValueError, KeyError) as exc:
        out = {"ok": False, "error": str(exc)}
    sys.stdout.write(json.dumps(out, sort_keys=True) + "\n")
    return 0 if out.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
