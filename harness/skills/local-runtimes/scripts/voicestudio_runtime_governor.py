#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Clean-room local speech runtime, skills-lock, GGUF Vulkan tiering & MCP voice governor.

Distills architectural lessons and defensive firewalls from debpalash/VoiceStudio
(v0.6.3 @ ff65067, AGPL-3.0-only — 0 lines copied) and debpalash/omnivoice-gallery
(5908cff, MIT tooling) for ChaosEngine (>= Python 3.14, +0 B L1 budget delta).
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
from typing import Any, Mapping
from urllib.parse import urlsplit

MAX_SHARED_WORKSTATION_VRAM_MIB = 4740
PYTORCH_UNQUANTIZED_VRAM_FLOOR_MIB = 6144
GGUF_BF16_VRAM_FLOOR_MIB = 12288
GGUF_Q8_VRAM_FLOOR_MIB = 4096
APU_SHARED_RAM_FLOOR_MIB = 16384
ACCELERATED_TIMEOUT_S = 300
CPU_BASE_TIMEOUT_S = 600
DEFAULT_SELFTEST_TIMEOUT_S = 90
MAX_READ_BYTES = 64 * 1024 * 1024

_HEX40_RE = re.compile(r"\A[0-9a-f]{40}\Z")
_HEX64_RE = re.compile(r"\A[0-9a-f]{64}\Z")
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


@dataclass(frozen=True)
class QuantSelection:
    quant: str
    backend: str
    effective_vram_mib: int
    approx_model_mib: int
    generate_timeout_s: int
    selftest_timeout_s: int
    strict_pin: bool
    reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "quant": self.quant,
            "backend": self.backend,
            "effective_vram_mib": self.effective_vram_mib,
            "approx_model_mib": self.approx_model_mib,
            "generate_timeout_s": self.generate_timeout_s,
            "selftest_timeout_s": self.selftest_timeout_s,
            "strict_pin": self.strict_pin,
            "reasons": list(self.reasons),
        }


def _is_link_or_junction(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def _is_safe_rel_posix_path(raw: str) -> bool:
    if not raw or "\x00" in raw or "\\" in raw or raw.startswith("/") or _DRIVE_RE.match(raw):
        return False
    p = PurePosixPath(raw)
    return bool(p.parts) and all(part not in ("", ".", "..") for part in p.parts)


def _has_symlink_under(root: Path, rel_posix: str) -> bool:
    cur = root
    for part in PurePosixPath(rel_posix).parts:
        cur = cur / part
        if _is_link_or_junction(cur):
            return True
    return False


def _read_regular_nofollow(target: Path, max_bytes: int = MAX_READ_BYTES) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(str(target), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise PermissionError(f"not a regular file: {target}")
        if st.st_size > max_bytes:
            raise PermissionError(f"file exceeds max_bytes ({st.st_size} > {max_bytes})")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise PermissionError(f"file exceeds max_bytes ({max_bytes})")
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def verify_skills_lock_manifest(
    manifest: Mapping[str, Any],
    skills_root: Path | None = None,
    *,
    require_commit_sha: bool = True,
) -> dict[str, Any]:
    """Verify a skills-lock.json manifest with 40-hex commit pinning & SHA-256 checks."""
    errors: list[str] = []
    verified: list[str] = []
    version = manifest.get("version")
    if type(version) is not int or version != 1:
        errors.append("UNSUPPORTED_SKILLS_LOCK_VERSION")
    skills = manifest.get("skills")
    if not isinstance(skills, Mapping) or not skills:
        errors.append("EMPTY_OR_INVALID_SKILLS_MAP")
        return {"ok": False, "verified_skills": [], "errors": errors}

    for skill_id, entry in sorted(skills.items()):
        if not isinstance(entry, Mapping):
            errors.append(f"INVALID_ENTRY:{skill_id}")
            continue
        rel_path = str(entry.get("skillPath") or "")
        digest = str(entry.get("computedHash") or "").lower()
        commit_sha = str(entry.get("commitSha") or "").lower()
        if not _is_safe_rel_posix_path(rel_path) or PurePosixPath(rel_path).name != "SKILL.md":
            errors.append(f"UNSAFE_SKILL_PATH:{skill_id}")
            continue
        if not _HEX64_RE.match(digest):
            errors.append(f"INVALID_SHA256_HASH:{skill_id}")
            continue
        entry_failed = False
        if require_commit_sha and not _HEX40_RE.match(commit_sha):
            errors.append(f"MISSING_40HEX_COMMIT_PIN:{skill_id}")
            entry_failed = True
        perms = entry.get("implicitAuthorizations")
        if perms is not None and not isinstance(perms, Mapping):
            errors.append(f"IMPLICIT_MAINTAINER_MUTATION_FORBIDDEN:{skill_id}")
            entry_failed = True
        elif isinstance(perms, Mapping) and any(bool(v) for v in perms.values()):
            errors.append(f"IMPLICIT_MAINTAINER_MUTATION_FORBIDDEN:{skill_id}")
            entry_failed = True
        if entry_failed:
            continue
        if skills_root is not None:
            try:
                root_resolved = skills_root.resolve(strict=True)
                if _has_symlink_under(root_resolved, rel_path):
                    errors.append(f"SYMLINK_SKILL_FORBIDDEN:{skill_id}")
                    continue
                candidate = root_resolved / rel_path
                resolved = candidate.resolve(strict=True)
                resolved.relative_to(root_resolved)
                data = _read_regular_nofollow(candidate)
            except (OSError, ValueError, PermissionError):
                errors.append(f"SKILL_FILE_MISSING_OR_ESCAPED:{skill_id}")
                continue
            actual = hashlib.sha256(data).hexdigest()
            if not hmac.compare_digest(actual, digest):
                errors.append(f"SKILL_HASH_DRIFT:{skill_id}")
                continue
        verified.append(skill_id)
    return {"ok": not errors, "verified_skills": verified, "errors": errors}


def arbitrate_gguf_speech_quant(
    *,
    probe_tier: str,
    dedicated_vram_mib: int = 0,
    host_ram_mib: int = 16384,
    is_integrated_apu: bool = False,
    bf16_shader_native: bool = False,
    explicit_device: str = "auto",
    explicit_quant: str = "auto",
    installed_quants: tuple[str, ...] = ("Q4_K_M", "Q8_0", "BF16"),
    resident_llm_active: bool = False,
    text_chars: int = 400,
) -> QuantSelection:
    """Select GGUF speech quantization & compute timeout without PyTorch device coupling."""
    reasons: list[str] = []
    dev = explicit_device.strip().lower()
    q_override = explicit_quant.strip().upper()
    cpu_timeout = CPU_BASE_TIMEOUT_S + int(max(0, text_chars) * 0.25)

    if not installed_quants:
        reasons.append("NO_INSTALLED_QUANTS")

    if dev == "cpu":
        reasons.append("EXPLICIT_CPU_LOCKS_Q4_K_M")
        target_q = "Q4_K_M" if q_override == "AUTO" else q_override
        if target_q not in installed_quants:
            reasons.append(f"MISSING_EXPLICIT_QUANT:{target_q}")
        return QuantSelection(
            quant=target_q,
            backend="cpu",
            effective_vram_mib=0,
            approx_model_mib=659,
            generate_timeout_s=cpu_timeout,
            selftest_timeout_s=DEFAULT_SELFTEST_TIMEOUT_S,
            strict_pin=True,
            reasons=tuple(reasons),
        )

    native_gpu_verified = probe_tier in ("vulkaninfo_full", "vulkaninfo_summary", "ggml_vulkan_probe", "cuda", "metal")
    if not native_gpu_verified:
        reasons.append("UNVERIFIED_GPU_FALLBACK_CPU_Q4_K_M")
        if q_override != "AUTO":
            target_q = q_override
            strict_pin = True
            if target_q not in installed_quants:
                reasons.append(f"MISSING_EXPLICIT_QUANT:{target_q}")
        else:
            target_q = "Q4_K_M"
            strict_pin = False
        return QuantSelection(
            quant=target_q,
            backend="cpu",
            effective_vram_mib=0,
            approx_model_mib=659,
            generate_timeout_s=cpu_timeout,
            selftest_timeout_s=DEFAULT_SELFTEST_TIMEOUT_S,
            strict_pin=strict_pin,
            reasons=tuple(reasons),
        )

    if is_integrated_apu and host_ram_mib >= APU_SHARED_RAM_FLOOR_MIB:
        eff_vram = host_ram_mib // 2
        reasons.append("APU_SHARED_RAM_HALF_BUDGET")
    else:
        eff_vram = max(0, dedicated_vram_mib)

    if resident_llm_active and eff_vram > MAX_SHARED_WORKSTATION_VRAM_MIB:
        eff_vram = MAX_SHARED_WORKSTATION_VRAM_MIB
        reasons.append("CLAMPED_TO_SHARED_WORKSTATION_4740_MIB")

    if q_override != "AUTO":
        strict = True
        chosen = q_override
        if chosen not in installed_quants:
            reasons.append(f"MISSING_EXPLICIT_QUANT:{chosen}")
    else:
        strict = False
        if eff_vram >= GGUF_BF16_VRAM_FLOOR_MIB and bf16_shader_native and probe_tier != "vulkaninfo_summary":
            chosen = "BF16"
            reasons.append("NATIVE_BF16_SHADER_VERIFIED")
        elif eff_vram >= GGUF_Q8_VRAM_FLOOR_MIB:
            chosen = "Q8_0"
            if eff_vram >= GGUF_BF16_VRAM_FLOOR_MIB and not bf16_shader_native:
                reasons.append("EMULATED_BF16_AVOIDED_USING_Q8_0")
        else:
            chosen = "Q4_K_M"
            reasons.append("LOW_VRAM_TIER_Q4_K_M")

        if chosen not in installed_quants:
            for stand_in in ("Q4_K_M", "Q8_0", "BF16"):
                if stand_in in installed_quants:
                    reasons.append(f"CACHED_STAND_IN:{stand_in}")
                    chosen = stand_in
                    break

    mib_map = {"Q4_K_M": 659, "Q8_0": 945, "BF16": 1600, "F32": 3200}
    timeout_s = cpu_timeout if eff_vram < PYTORCH_UNQUANTIZED_VRAM_FLOOR_MIB else ACCELERATED_TIMEOUT_S
    if timeout_s == cpu_timeout:
        reasons.append("SUB_6GB_VRAM_SCALED_CPU_TIMEOUT")
    backend = "metal" if probe_tier == "metal" else ("cuda" if probe_tier == "cuda" else "vulkan")
    return QuantSelection(
        quant=chosen,
        backend=backend,
        effective_vram_mib=eff_vram,
        approx_model_mib=mib_map.get(chosen, 945),
        generate_timeout_s=timeout_s,
        selftest_timeout_s=DEFAULT_SELFTEST_TIMEOUT_S,
        strict_pin=strict,
        reasons=tuple(reasons),
    )


def verify_native_runtime_bundle(bin_dir: Path, checksums: Mapping[str, str]) -> dict[str, Any]:
    """Verify native speech binaries & adjacent GGML shared libraries BEFORE chmod +x."""
    errors: list[str] = []
    verified: list[str] = []
    if not checksums:
        return {"ok": False, "verified_files": [], "errors": ["EMPTY_CHECKSUM_MANIFEST"]}
    try:
        root = bin_dir.resolve(strict=True)
    except OSError:
        return {"ok": False, "verified_files": [], "errors": ["BIN_DIR_NOT_FOUND"]}

    for rel_name, expected_hex in sorted(checksums.items()):
        if not isinstance(rel_name, str) or not _is_safe_rel_posix_path(rel_name):
            errors.append(f"UNSAFE_BINARY_NAME:{rel_name}")
            continue
        if not isinstance(expected_hex, str):
            errors.append(f"BINARY_SHA256_MISMATCH:{rel_name}")
            continue
        if _has_symlink_under(root, rel_name):
            errors.append(f"SYMLINK_BINARY_FORBIDDEN:{rel_name}")
            continue
        target = root / rel_name
        try:
            resolved = target.resolve(strict=True)
            resolved.relative_to(root)
            data = _read_regular_nofollow(target)
        except (OSError, ValueError, PermissionError):
            errors.append(f"BINARY_MISSING:{rel_name}")
            continue
        if len(data) == 0:
            errors.append(f"ZERO_BYTE_PLACEHOLDER_BINARY:{rel_name}")
            continue
        digest = hashlib.sha256(data).hexdigest()
        exp_low = expected_hex.lower()
        if not _HEX64_RE.match(exp_low) or not hmac.compare_digest(digest, exp_low):
            errors.append(f"BINARY_SHA256_MISMATCH:{rel_name}")
            continue
        verified.append(rel_name)
    return {"ok": not errors, "verified_files": verified, "cwd_locked_to": str(root), "errors": errors}


def build_isolated_hf_test_env(scratch_dir: Path) -> dict[str, str]:
    """Build an offline empty-cache HuggingFace test env so local weights never mask CI gaps."""
    empty_cache = scratch_dir / "hf_isolated_empty_cache"
    empty_cache.mkdir(parents=True, exist_ok=True)
    return {
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "HF_HUB_CACHE": str(empty_cache),
        "HUGGINGFACE_HUB_CACHE": str(empty_cache),
        "HF_HOME": str(empty_cache),
        "OMNIVOICE_CACHE_DIR": str(empty_cache),
    }


def _base_path_has_symlink(base_path: Path, workspace_root: Path | None) -> tuple[bool, bool]:
    """Return (has_symlink, escapes_workspace) inspecting unresolved segments before .resolve()."""
    if _is_link_or_junction(base_path):
        return True, False
    if workspace_root is None:
        cur = base_path
        while cur.parent != cur:
            if _is_link_or_junction(cur):
                return True, False
            cur = cur.parent
        return False, False
    ws_real = Path(os.path.realpath(workspace_root))
    rel: Path | None = None
    for cand_root in (workspace_root, ws_real):
        try:
            rel = base_path.relative_to(cand_root)
            break
        except ValueError:
            continue
    if rel is None:
        return False, True
    cur = ws_real
    for part in rel.parts:
        if part in ("", "."):
            continue
        if part == "..":
            return False, True
        cur = cur / part
        if _is_link_or_junction(cur):
            return True, False
    try:
        Path(os.path.realpath(cur)).relative_to(ws_real)
    except ValueError:
        return False, True
    return False, False


def audit_voice_mcp_config(
    *,
    endpoint_url: str,
    client_id: str,
    output_mode: str = "files",
    base_path: Path | None = None,
    workspace_root: Path | None = None,
    lan_pin_enabled: bool = False,
    transport_scheme: str = "http",
    resident_tts_server_cors: str = "none",
    has_auth_token_or_mtls: bool = False,
) -> dict[str, Any]:
    """Audit MCP voice server config for token-budget audio externalization & LAN safety."""
    errors: list[str] = []
    warnings: list[str] = []
    scheme = ""
    host = ""
    netloc = ""
    path = ""
    try:
        parsed = urlsplit(endpoint_url.strip())
        _ = parsed.port
        scheme = parsed.scheme.lower()
        host = (parsed.hostname or "").lower()
        netloc = parsed.netloc
        path = parsed.path
        if parsed.username is not None or parsed.password is not None or "@" in netloc:
            errors.append("MCP_ENDPOINT_USERINFO_FORBIDDEN")
    except ValueError:
        errors.append("INVALID_MCP_ENDPOINT_URL")

    if scheme not in ("http", "https") or not host:
        if "INVALID_MCP_ENDPOINT_URL" not in errors:
            errors.append("INVALID_MCP_ENDPOINT_URL")
    if not path.endswith("/mcp/"):
        warnings.append("MISSING_TRAILING_SLASH_ON_MCP_ENDPOINT")
    if not isinstance(client_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,63}", client_id):
        errors.append("INVALID_AGENT_VOICE_CLIENT_ID")
    if output_mode == "resources":
        warnings.append("INLINE_BASE64_WAV_BLOWS_CONTEXT_BUDGET_USE_FILES")
    elif output_mode not in ("files", "both"):
        errors.append("UNSUPPORTED_MCP_OUTPUT_MODE")

    if output_mode in ("files", "both"):
        if base_path is None:
            errors.append("MCP_BASE_PATH_REQUIRED_FOR_FILE_TRAFFIC")
        else:
            has_sym, escapes = _base_path_has_symlink(base_path, workspace_root)
            if has_sym:
                errors.append("MCP_BASE_PATH_SYMLINK_FORBIDDEN")
            elif escapes:
                errors.append("MCP_BASE_PATH_ESCAPES_WORKSPACE")

    tx_scheme = transport_scheme.strip().lower()
    if lan_pin_enabled and (scheme != "https" or tx_scheme != "https"):
        errors.append("CLEARTEXT_LAN_PIN_FORBIDDEN")
    cors_tokens = (
        [tok.strip().lower() for tok in resident_tts_server_cors.split(",") if tok.strip()]
        if isinstance(resident_tts_server_cors, str)
        else ["*"]
    )
    if any("*" in tok or tok == "null" for tok in cors_tokens):
        errors.append("WILDCARD_CORS_VOICE_CLONE_EXPOSURE_FORBIDDEN")
    is_loopback = host in _LOOPBACK_HOSTS
    if not is_loopback:
        if not has_auth_token_or_mtls:
            errors.append("NON_LOOPBACK_MCP_REQUIRES_MTLS_OR_BEARER")
        elif scheme != "https" or tx_scheme != "https":
            errors.append("CLEARTEXT_LAN_PIN_FORBIDDEN")

    return {
        "ok": not errors,
        "bound_client_id": client_id,
        "output_mode": output_mode,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="ChaosEngine clean-room VoiceStudio runtime & MCP governor.")
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--quant-json", help="JSON dict of arbitrate_gguf_speech_quant kwargs")
    grp.add_argument("--audit-mcp-json", help="JSON dict of audit_voice_mcp_config kwargs")
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2
    try:
        if args.quant_json:
            cfg = json.loads(args.quant_json)
            if not isinstance(cfg, dict):
                raise ValueError("quant-json must be an object")
            if "installed_quants" in cfg:
                iq = cfg["installed_quants"]
                if not isinstance(iq, (list, tuple)):
                    raise ValueError("installed_quants must be a list")
                cfg["installed_quants"] = tuple(iq)
            res = arbitrate_gguf_speech_quant(**cfg).to_dict()
            print(json.dumps(res, sort_keys=True, allow_nan=False))
            return 0
        cfg = json.loads(args.audit_mcp_json)
        if not isinstance(cfg, dict):
            raise ValueError("audit-mcp-json must be an object")
        for k in ("base_path", "workspace_root"):
            if cfg.get(k):
                cfg[k] = Path(cfg[k])
        res = audit_voice_mcp_config(**cfg)
        print(json.dumps(res, sort_keys=True, allow_nan=False))
        return 0 if res["ok"] else 1
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "errors": [str(exc)]}, sort_keys=True, allow_nan=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
