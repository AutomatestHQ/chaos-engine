# SPDX-License-Identifier: MIT
"""Clean-room governance checks for console recompilation and porting workflows."""

from __future__ import annotations

import hashlib
import re
import struct
from typing import Any, Mapping
import unicodedata
import zlib

CSK_REGISTRY: dict[str, dict[str, str]] = {
    "CSK01": {
        "title": "Dual-CRC Disc Identity",
        "scope": "Require IEEE CRC32, PCSX2 XOR CRC, and SHA-256 digests.",
    },
    "CSK02": {
        "title": "SYSTEM.CNF Serial & Region Lock",
        "scope": "Parse BOOT2 only, normalize serial, reject PS1 BOOT-only discs.",
    },
    "CSK03": {
        "title": "CWE-22 Disc Path Containment",
        "scope": "Block parent traversal, control chars, and drive colons in disc paths.",
    },
    "CSK04": {
        "title": "MIPS ELF32 Header & Segment Bounds",
        "scope": "Verify ELF32 LE EM_MIPS, flag IOP IRX, validate PT_LOAD bounds.",
    },
    "CSK05": {
        "title": "SPDX Copyleft Process Isolation",
        "scope": "Allow MIT/Apache-2.0/Zlib concepts; isolate GPL-3.0/AGPL-3.0 externally.",
    },
    "CSK06": {
        "title": "Full-Sample Proprietary Asset Firewall",
        "scope": "Scan complete payloads without 256 KB truncation for game/BIOS signatures.",
    },
    "CSK07": {
        "title": "9-Tier Recomp Log Ranker",
        "scope": "Rank recompilation diagnostics from fatal=0 through input=8.",
    },
    "CSK08": {
        "title": "Three-Strike Architect Escalation",
        "scope": "Escalate to ESCALATE_ARCHITECT when strikes >= 3.",
    },
    "CSK09": {
        "title": "CE-EPOCH Canary Verification",
        "scope": "Require a CE-EPOCH- prefixed canary token on triage payloads.",
    },
    "CSK10": {
        "title": "Override API Grounding",
        "scope": "Reject hallucinated Runtime.h / Runtime::OverrideFunction usage.",
    },
    "CSK11": {
        "title": "Whole-Archive Override Registration",
        "scope": "Require PS2_REGISTER_GAME_OVERRIDE and whole-archive link flag.",
    },
    "CSK12": {
        "title": "Zero Always-Loaded Budget Growth",
        "scope": "Add 0 bytes to always-loaded skill metadata budgets.",
    },
}

_PERMISSIVE_SPDX = frozenset({"MIT", "APACHE-2.0", "ZLIB"})
_STRONG_COPYLEFT_SPDX = frozenset({
    "GPL-3.0", "GPL-3.0-ONLY", "GPL-3.0-OR-LATER", "AGPL-3.0", "AGPL-3.0-ONLY", "AGPL-3.0-OR-LATER",
})
_COPYLEFT_PROCESS_BOUNDARY = "external_process_or_stream"
_SPDX_SPLIT_RE = re.compile(r"\s+(?:AND|OR|WITH)\s+|[()]", re.IGNORECASE)

_SERIAL_RE = re.compile(r"\b(SLUS|SCUS|SLES|SCES|SLPS|SCPS|SLPM|SCPM)[_-]?(\d{3})[._]?(\d{2})\b", re.IGNORECASE)
_REGION_BY_PREFIX = {
    "SLUS": "NTSC-U",
    "SCUS": "NTSC-U",
    "SLES": "PAL",
    "SCES": "PAL",
    "SLPS": "NTSC-J",
    "SCPS": "NTSC-J",
    "SLPM": "NTSC-J",
    "SCPM": "NTSC-J",
}

_DISALLOWED_EXTS = (".irx", ".iso", ".bin", ".chd", ".cso", ".zso", ".rom", ".bios", ".tim2", ".tm2", ".vag", ".afs")
_DISALLOWED_SIGNATURES: list[tuple[str, bytes]] = [
    ("CD001", b"CD001"),
    ("MComprHD", b"MComprHD"),
    ("CISO", b"CISO"),
    ("ZISO", b"ZISO"),
    ("MIPS_ELF", b"\x7fELF"),
    ("TIM2", b"TIM2"),
    ("VAGp", b"VAGp"),
    ("VAGi", b"VAGi"),
    ("AFS", b"AFS\x00"),
    ("BIOS_DUMP", b"SONY COMPUTER ENTERTAINMENT"),
]

_LOG_TIERS: list[tuple[str, int, tuple[str, ...]]] = [
    ("fatal", 0, ("fatal", "segfault", "sigsegv", "abort", "panic")),
    ("crash", 1, ("crash", "exception", "bus error", "access violation")),
    ("link", 2, ("undefined reference", "linker", "ld:", "unresolved symbol")),
    ("compile", 3, ("compile error", "syntax error", "expected ';'", "fatal error:")),
    ("abi", 4, ("abi mismatch", "calling convention", "stack alignment")),
    ("stub", 5, ("unimplemented stub", "missing stub", "stubbed", "todo stub")),
    ("syscall", 6, ("syscall", "sifcall", "bios call")),
    ("audio_gfx", 7, ("gs register", "spu2", "vif", "gif", "vram")),
    ("input", 8, ("pad", "dualshock", "controller", "input")),
]

_CANARY_RE = re.compile(r"^CE-EPOCH-[A-Za-z0-9._-]+$")
_WHOLE_ARCHIVE_FLAGS = ("--whole-archive", "-force_load", "/WHOLEARCHIVE")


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


def _has_control_chars(value: str) -> bool:
    return any(unicodedata.category(ch) in {"Cc", "Cf", "Zl", "Zp"} for ch in value)


def _has_nonws_ctrl(value: str) -> bool:
    return any(unicodedata.category(ch) == "Cc" and ch not in "\t\n\r" for ch in value)


def compute_dual_crc(data: bytes) -> dict[str, Any]:
    """Compute IEEE CRC32, PCSX2 XOR-word PNACH CRC, and SHA-256 for bytes."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("data must be bytes or bytearray")
    buf = bytes(data)
    crc32_std = zlib.crc32(buf) & 0xFFFFFFFF
    word_count = len(buf) // 4
    crc_pnach = 0
    for idx in range(word_count):
        (word,) = struct.unpack_from("<I", buf, idx * 4)
        crc_pnach ^= word
    return {
        "length_bytes": len(buf),
        "trailing_bytes_ignored": len(buf) % 4,
        "crc32_std": f"{crc32_std:08X}",
        "crc32_std_int": crc32_std,
        "crc_pnach": f"{crc_pnach:08X}",
        "crc_pnach_int": crc_pnach,
        "sha256": hashlib.sha256(buf).hexdigest(),
    }


def parse_ps2_system_cnf(text: str) -> dict[str, Any]:
    """Parse a PS2 SYSTEM.CNF string and enforce path and disc-type rules."""
    if not isinstance(text, str):
        raise TypeError("text must be str")

    errors: list[str] = []
    boot2_raw: str | None = None
    boot2_count = 0
    has_boot1 = False
    kv: dict[str, str] = {}

    for raw_line in re.split(r"\r\n|\n|\r", text):
        line = raw_line.strip(" \t")
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        norm_key = key.strip(" \t").upper()
        norm_val = val.strip(" \t")
        kv[norm_key] = norm_val
        if norm_key == "BOOT2":
            boot2_count += 1
            if boot2_raw is None:
                boot2_raw = norm_val
        elif norm_key == "BOOT":
            has_boot1 = True

    if boot2_count > 1:
        errors.append("duplicate_boot2_rejected")

    if boot2_raw is None:
        if has_boot1:
            errors.append("ps1_boot_only_rejected")
        else:
            errors.append("missing_boot2")
        return {
            "ok": False,
            "errors": errors,
            "boot2_path": None,
            "serial": None,
            "region": None,
            "metadata": kv,
        }

    if _has_control_chars(boot2_raw):
        errors.append("cwe22_control_char")

    boot2_norm = unicodedata.normalize("NFKC", boot2_raw)
    cdrom_match = re.match(r"^cdrom0?:[\\/]", boot2_norm, flags=re.IGNORECASE)
    if not cdrom_match:
        errors.append("invalid_cdrom_device_prefix")
        cleaned = boot2_norm
    else:
        cleaned = boot2_norm[cdrom_match.end():]
        if cleaned.startswith(("/", "\\")):
            errors.append("cwe22_leading_separator")
    cleaned_no_ver = re.sub(r";\d+$", "", cleaned)

    if ":" in cleaned_no_ver:
        errors.append("cwe22_drive_colon")

    parts = [p for p in re.split(r"[\\/]+", cleaned_no_ver) if p != ""]
    if any(p == ".." for p in parts):
        errors.append("cwe22_parent_traversal")

    serial: str | None = None
    region: str | None = None
    match = _SERIAL_RE.search(cleaned_no_ver)
    if match:
        prefix = match.group(1).upper()
        serial = f"{prefix}-{match.group(2)}{match.group(3)}"
        region = _REGION_BY_PREFIX.get(prefix, "UNKNOWN")
    else:
        errors.append("missing_or_invalid_serial")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "boot2_path": cleaned_no_ver.replace("\\", "/"),
        "serial": serial,
        "region": region,
        "metadata": kv,
    }


def validate_mips_elf32_header(data: bytes) -> dict[str, Any]:
    """Validate an ELF32 little-endian MIPS header and PT_LOAD bounds."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("data must be bytes or bytearray")
    buf = bytes(data)
    size = len(buf)
    errors: list[str] = []

    if size < 52:
        return {"ok": False, "errors": ["truncated_elf32_header"], "is_irx": False, "pt_load_count": 0}

    if buf[:4] != b"\x7fELF":
        errors.append("bad_elf_magic")
    ei_class = buf[4]
    ei_data = buf[5]
    if ei_class != 1:
        errors.append("not_elf32")
    if ei_data != 1:
        errors.append("not_little_endian")

    e_type, e_machine, _e_version, e_entry, e_phoff, _e_shoff, _e_flags, _e_ehsize, e_phentsize, e_phnum = (
        struct.unpack_from("<HHIIIIIHHH", buf, 16)
    )
    if e_machine != 8:
        errors.append("not_em_mips")

    is_irx = e_type == 0xFF80
    pt_load_segments: list[dict[str, int]] = []

    if e_phnum > 0:
        if e_phentsize < 32:
            errors.append("invalid_phentsize")
        elif e_phoff < 52 or e_phoff + e_phnum * e_phentsize > size:
            errors.append("phdr_table_out_of_bounds")
        else:
            for i in range(e_phnum):
                off = e_phoff + i * e_phentsize
                p_type, p_offset, p_vaddr, _p_paddr, p_filesz, p_memsz = struct.unpack_from("<IIIIII", buf, off)
                if p_type == 1:  # PT_LOAD
                    if p_offset + p_filesz > size:
                        errors.append(f"pt_load_{i}_offset_overflow")
                    if p_memsz < p_filesz:
                        errors.append(f"pt_load_{i}_memsz_lt_filesz")
                    pt_load_segments.append(
                        {
                            "index": i,
                            "p_offset": p_offset,
                            "p_vaddr": p_vaddr,
                            "p_filesz": p_filesz,
                            "p_memsz": p_memsz,
                        }
                    )

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "e_type": e_type,
        "e_machine": e_machine,
        "e_entry": e_entry,
        "is_irx": is_irx,
        "pt_load_count": len(pt_load_segments),
        "pt_load_segments": pt_load_segments,
    }


def evaluate_spdx_and_asset_firewall(
    spdx: str,
    boundary: str,
    file_samples: list[dict[str, Any]],
) -> dict[str, Any]:
    """Check SPDX compatibility, process isolation, and full-sample asset firewall."""
    reasons: list[str] = []
    findings: list[dict[str, Any]] = []
    if not isinstance(spdx, str) or any(unicodedata.category(ch) == "Cc" for ch in spdx):
        norm_spdx = ""
        tokens: list[str] = []
    else:
        norm_spdx = _strip_invisible(spdx).strip().upper()
        tokens = [t.strip() for t in _SPDX_SPLIT_RE.split(norm_spdx) if t.strip()]
    norm_boundary = _strip_invisible(str(boundary)).strip().lower()

    if not tokens or any(t.startswith("LICENSEREF-") for t in tokens):
        license_verdict = "REVIEW_UNKNOWN_SPDX"
        reasons.append(f"unknown_spdx:{norm_spdx}")
    elif any(t not in _PERMISSIVE_SPDX and t not in _STRONG_COPYLEFT_SPDX for t in tokens):
        license_verdict = "REVIEW_UNKNOWN_SPDX"
        reasons.append(f"unknown_spdx:{norm_spdx}")
    elif any(t in _STRONG_COPYLEFT_SPDX for t in tokens):
        if norm_boundary == _COPYLEFT_PROCESS_BOUNDARY:
            license_verdict = "ALLOW_ISOLATED_EXTERNAL"
        else:
            license_verdict = "REJECT_COPYLEFT_BOUNDARY"
            reasons.append("copyleft_requires_external_process_or_stream")
    else:
        license_verdict = "ALLOW_CONCEPT"

    bytes_scanned = 0
    for sample in file_samples:
        if not isinstance(sample, Mapping):
            findings.append({"name": "<invalid>", "rule": "invalid_sample_entry"})
            reasons.append("invalid_sample_entry")
            continue
        name = str(sample.get("name", ""))
        if _has_control_chars(name):
            findings.append({"name": name, "rule": "control_char_filename"})
            reasons.append(f"blocked_ctrl:{name}")
        lower_name = _strip_invisible(name).strip().lower()
        raw = sample.get("content", b"")
        if isinstance(raw, str):
            payload = raw.encode("utf-8", errors="ignore")
        elif isinstance(raw, (bytes, bytearray)):
            payload = bytes(raw)
        else:
            findings.append({"name": name, "rule": "invalid_sample_content"})
            reasons.append(f"invalid_sample_content:{name}")
            continue

        # Deliberately scan the entire sample with zero 256 KB truncation.
        bytes_scanned += len(payload)

        if any(lower_name.endswith(ext) for ext in _DISALLOWED_EXTS):
            findings.append({"name": name, "rule": "disallowed_extension"})
            reasons.append(f"blocked_ext:{name}")
        if "bios" in lower_name and any(tok in lower_name for tok in ("scph", "dump", "rom", ".bin")):
            findings.append({"name": name, "rule": "bios_dump_filename"})
            reasons.append(f"blocked_bios:{name}")

        for sig_name, sig_bytes in _DISALLOWED_SIGNATURES:
            if sig_bytes in payload:
                findings.append({"name": name, "rule": f"magic:{sig_name}"})
                reasons.append(f"blocked_magic:{sig_name}:{name}")

    allowed = license_verdict in {"ALLOW_CONCEPT", "ALLOW_ISOLATED_EXTERNAL"} and len(findings) == 0
    return {
        "allowed": allowed,
        "license_verdict": license_verdict,
        "spdx": norm_spdx,
        "boundary": norm_boundary,
        "bytes_scanned": bytes_scanned,
        "findings": findings,
        "reasons": reasons,
    }


def triage_recomp_logs_and_override(
    log_lines: list[str],
    cpp_override: str,
    strikes: int,
    canary_epoch: str,
) -> dict[str, Any]:
    """Rank recomp logs in 9 tiers, enforce 3-strike breaker, canary, and override API."""
    if isinstance(strikes, bool) or not isinstance(strikes, int) or strikes < 0:
        raise ValueError("strikes must be a non-negative integer")
    ranked: list[dict[str, Any]] = []
    for line in log_lines:
        lower = str(line).lower()
        tier_name = "input"
        tier_rank = 8
        for name, rank, keywords in _LOG_TIERS:
            if any(kw in lower for kw in keywords):
                tier_name = name
                tier_rank = rank
                break
        ranked.append({"tier": tier_name, "rank": tier_rank, "line": line})
    ranked.sort(key=lambda item: item["rank"])

    canary_ok = (
        isinstance(canary_epoch, str)
        and not _has_control_chars(canary_epoch)
        and not any(unicodedata.category(ch) == "Mn" for ch in canary_epoch)
        and bool(_CANARY_RE.match(canary_epoch.strip()))
    )
    action = "ESCALATE_ARCHITECT" if strikes >= 3 else "CONTINUE"

    raw_cpp = str(cpp_override)
    norm_cpp = _strip_scan_noise(raw_cpp)
    override_errors: list[str] = []
    if _has_nonws_ctrl(raw_cpp):
        override_errors.append("forbidden_control_char_in_override")
    if re.search(r'#\s*include\s*[<"]Runtime\.h[>"]', norm_cpp):
        override_errors.append("hallucinated_runtime_header")
    if "Runtime::OverrideFunction" in norm_cpp:
        override_errors.append("hallucinated_override_function")
    if "PS2_REGISTER_GAME_OVERRIDE" not in norm_cpp:
        override_errors.append("missing_ps2_register_game_override")
    if not any(flag in norm_cpp for flag in _WHOLE_ARCHIVE_FLAGS):
        override_errors.append("missing_whole_archive_link_flag")

    return {
        "ok": canary_ok and len(override_errors) == 0 and action != "ESCALATE_ARCHITECT",
        "action": action,
        "strikes": strikes,
        "canary_ok": canary_ok,
        "canary_epoch": canary_epoch,
        "top_issue": ranked[0] if ranked else None,
        "ranked_logs": ranked,
        "override_ok": len(override_errors) == 0,
        "override_errors": override_errors,
    }
