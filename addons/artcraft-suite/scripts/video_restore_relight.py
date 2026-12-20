#!/usr/bin/env python3
"""Commercial-safe AI video restoration, OkLCh HaldCLUT, 3-point relight rig, and VRAM planner."""
from __future__ import annotations

import argparse
import json
import re
import struct
import zlib
from pathlib import Path

ALLOW_LICENSES: dict[str, dict[str, str]] = {
    "lightcraft": {"spdx": "MIT OR Apache-2.0", "role": "32-bit OkLCh HaldCLUT & denoise-serve"},
    "filmcraft": {"spdx": "MIT OR Apache-2.0", "role": "linear curves, scopes & EBU R128 DSP"},
    "effectcraft": {"spdx": "MIT OR Apache-2.0", "role": "3D studio relight .ectemplate & SAM 2.1"},
    "photocraft": {"spdx": "MIT OR Apache-2.0", "role": "batch droplets & BEN2/ViTMatte matting"},
    "marigold": {"spdx": "Apache-2.0", "role": "LCM surface normals & IID"},
    "mediapipe": {"spdx": "Apache-2.0", "role": "3D face landmarks & pose"},
    "ic-light": {"spdx": "Apache-2.0 + OpenRAIL-M", "role": "iclight_sd15_fbc quotient relighting"},
    "light-a-video": {"spdx": "Apache-2.0", "role": "temporal quotient relighting"},
    "relit-live": {"spdx": "Apache-2.0", "role": "live relight consistency"},
    "ben2": {"spdx": "MIT", "role": "background/foreground base matting"},
    "birefnet": {"spdx": "MIT", "role": "dichotomous high-res matting"},
    "inspyrenet": {"spdx": "MIT", "role": "salient object and hair matting"},
    "modnet": {"spdx": "Apache-2.0", "role": "portrait matting"},
    "vitmatte": {"spdx": "Apache-2.0", "role": "10px hair trimap refinement"},
    "sam2": {"spdx": "Apache-2.0", "role": "SAM 2.1 subject rotoscoping"},
    "oidn": {"spdx": "Apache-2.0", "role": "albedo+normal linear denoise"},
    "real-esrgan": {"spdx": "BSD-3-Clause", "role": "realesr-general-x4v3 -dn 0.35 pore detail"},
    "basicvsr++": {"spdx": "Apache-2.0", "role": "temporal super-resolution"},
    "seedvr2": {"spdx": "Apache-2.0", "role": "video restoration"},
    "flashvsr": {"spdx": "Apache-2.0", "role": "fast video super-resolution"},
    "libplacebo": {"spdx": "LGPL-2.1+", "role": "Spline36/KrigBilateral chroma + CAS"},
    "cas": {"spdx": "MIT", "role": "FidelityFX contrast-adaptive sharpening"},
    "opencolorio": {"spdx": "BSD-3-Clause", "role": "OCIO v2 scene-referred color management"},
    "deepfilternet3": {"spdx": "MIT OR Apache-2.0", "role": "42 dB post-filtered speech isolation"},
    "pymatting": {"spdx": "MIT", "role": "variational estimate_foreground_ml color decontamination"},
    "nara-wpe": {"spdx": "MIT", "role": "weighted prediction error late-reverb dereverberation"},
    "mossformer2": {"spdx": "Apache-2.0", "role": "ClearerVoice MossFormer2_SE_48K speech enhancement"},
    "clearervoice": {"spdx": "Apache-2.0", "role": "48 kHz studio speech separation and isolation"},
}

DENY_LICENSES: dict[str, dict[str, str]] = {
    "codeformer": {"spdx": "S-Lab-NC", "reason": "non-commercial"},
    "gfpgan": {"spdx": "NVIDIA-FFHQ-NC", "reason": "non-commercial prior"},
    "bria-rmbg": {"spdx": "CC-BY-NC-4.0", "reason": "non-commercial"},
    "lbm-relighting": {"spdx": "CC-BY-NC-4.0", "reason": "non-commercial"},
    "relightvid": {"spdx": "CC-BY-NC-SA-4.0", "reason": "non-commercial share-alike"},
    "unirelight": {"spdx": "OneWay-NC", "reason": "non-commercial"},
    "robustvideomatting": {"spdx": "GPL-3.0 / NC", "reason": "viral copyleft / VideoMatte240K-NC"},
    "ic-light-flux": {"spdx": "FLUX.1-dev-NC", "reason": "non-commercial base weights"},
    "yolo": {"spdx": "AGPL-3.0", "reason": "network copyleft"},
    "ultralytics-yolo": {"spdx": "AGPL-3.0", "reason": "network copyleft"},
}

_ALIASES = {
    "bria rmbg": "bria-rmbg",
    "bria-rmbg-1.4": "bria-rmbg",
    "bria-rmbg-2.0": "bria-rmbg",
    "lbm_relighting": "lbm-relighting",
    "nvidia unirelight": "unirelight",
    "ic-light flux.1-dev": "ic-light-flux",
    "ultralytics yolo": "ultralytics-yolo",
    "flashvsr-v1.1": "flashvsr",
    "deepfilternet": "deepfilternet3",
    "mossformer2-se-48k": "mossformer2",
    "clearervoice-studio": "clearervoice",
    "nara_wpe": "nara-wpe",
}

PIPELINE_STAGES: tuple[dict[str, object], ...] = (
    {"stage": 1, "name": "4:4:4 Pre-Upscale", "tool": "libplacebo", "vram_gb": 0.4, "unload": False},
    {"stage": 2, "name": "Albedo+Normal Linear Denoise", "tool": "lightcraft", "vram_gb": 1.1, "unload": True},
    {"stage": 3, "name": "Frequency-Separated Pore Detail", "tool": "real-esrgan", "vram_gb": 1.8, "unload": True},
    {"stage": 4, "name": "Hair-Strand Alpha Matting", "tool": "ben2", "vram_gb": 2.4, "unload": True},
    {"stage": 5, "name": "Guided-Filter Snap & 7px Decontamination", "tool": "photocraft", "vram_gb": 0.6, "unload": False},
    {"stage": 6, "name": "Log-Luminance Overhead-Shadow Delighting", "tool": "lightcraft", "vram_gb": 0.5, "unload": False},
    {"stage": 7, "name": "3-Point 2.5D/3D Studio Relighting & Glare Knee", "tool": "effectcraft", "vram_gb": 2.9, "unload": True},
    {"stage": 8, "name": "Albedo-Preserving Quotient Diffusion Harmonization", "tool": "ic-light", "vram_gb": 4.4, "unload": True},
    {"stage": 9, "name": "LightCraft 32-Bit Float OkLCh HaldCLUT Bake", "tool": "lightcraft", "vram_gb": 0.7, "unload": False},
    {"stage": 10, "name": "FilmCraft Linear Scopes & HSL Secondary", "tool": "filmcraft", "vram_gb": 0.8, "unload": False},
    {"stage": 11, "name": "2.5px Exponential Light-Wrap Composite", "tool": "effectcraft", "vram_gb": 0.9, "unload": False},
    {"stage": 12, "name": "Vulkan CAS + 16-Bit Deband + Broadcast Voice", "tool": "deepfilternet3", "vram_gb": 1.2, "unload": True},
)


def _norm(name: str) -> str:
    key = re.sub(r"[\s_]+", "-", name.strip().casefold())
    return _ALIASES.get(name.strip().casefold(), _ALIASES.get(key, key))


def audit_licenses(tools: list[str], *, strict: bool = False) -> tuple[int, dict[str, object]]:
    allowed, denied, unknown = [], [], []
    for raw in tools:
        k = _norm(raw)
        if k in DENY_LICENSES:
            denied.append({"tool": raw, "canonical": k, **DENY_LICENSES[k]})
        elif k in ALLOW_LICENSES:
            allowed.append({"tool": raw, "canonical": k, **ALLOW_LICENSES[k]})
        else:
            unknown.append(raw)
    rc = 2 if denied else (1 if (strict and unknown) else 0)
    return rc, {"status": "DENY" if denied else ("UNKNOWN" if rc else "ALLOW"), "allowed": allowed, "denied": denied, "unknown": unknown}


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def generate_hald_png(out: Path, *, level: int = 8) -> dict[str, object]:
    if level < 2 or level > 16:
        raise ValueError(f"hald level must be 2..16, got {level}")
    cube_n = level * level
    side = level ** 3
    rows = bytearray()
    scale = 255.0 / max(1, cube_n - 1)
    px = 0
    for b_i in range(cube_n):
        for g_i in range(cube_n):
            for r_i in range(cube_n):
                if px % side == 0:
                    rows.append(0)
                rows.extend((int(round(r_i * scale)), int(round(g_i * scale)), int(round(b_i * scale))))
                px += 1
    height = px // side
    png = b"".join([
        b"\x89PNG\r\n\x1a\n",
        _png_chunk(b"IHDR", struct.pack(">IIBBBBB", side, height, 8, 2, 0, 0, 0)),
        _png_chunk(b"IDAT", zlib.compress(bytes(rows), 6)),
        _png_chunk(b"IEND", b""),
    ])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(png)
    return {
        "path": str(out),
        "level": level,
        "width": side,
        "height": height,
        "oklch_preset": {"highlights": -35, "shadows": 28, "blacks": -12, "dehaze": 14, "clarity": 16, "texture": 12, "vibrance": 18},
    }


def emit_effectcraft_rig(out: Path | None = None) -> dict[str, object]:
    rig = {
        "schema": "effectcraft.ectemplate/v1",
        "eyeglass_glare_knee": {"threshold_linear": 0.78, "formula": "0.78 + 0.22 * tanh((Y - 0.78)/0.22)"},
        "lights": [
            {"id": "key", "type": "spot", "kelvin": 5200, "azimuth_deg": -42.0, "intensity": 1.0, "style": "rembrandt"},
            {"id": "fill", "type": "point", "kelvin": 6500, "azimuth_deg": 48.0, "intensity": 0.32, "style": "cool-bounce"},
            {"id": "rim", "type": "ambient-fresnel", "kelvin": 5600, "intensity": 0.26, "exponent": 3.2, "formula": "(1 - N_z)^3.2"},
        ],
    }
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rig, indent=2) + "\n", encoding="utf-8")
    return rig


VOICE_ISOLATION_STAGES: tuple[dict[str, object], ...] = (
    {"stage": 1, "name": "NARA-WPE Late-Reverb Dereverberation", "tool": "nara-wpe", "params": {"size": 2048, "shift": 512, "delay": 3, "taps": 18}, "vram_gb": 0.0},
    {"stage": 2, "name": "Chunked MossFormer2_SE_48K Enhancement", "tool": "mossformer2", "params": {"window_s": 15, "sample_rate_hz": 48000}, "vram_gb": 2.4},
    {"stage": 3, "name": "DeepFilterNet3 Post-Filter Polish", "tool": "deepfilternet3", "params": {"pf": True, "atten_lim_db": 42, "dry_bleed_pct": 0}, "vram_gb": 0.6},
    {"stage": 4, "name": "Soft RMS Downward Expander", "tool": "filmcraft", "params": {"floor_db": -12.0}, "vram_gb": 0.0},
    {"stage": 5, "name": "3-Pole 80 Hz HPF & 155 Hz Anechoic Warmth", "tool": "filmcraft", "params": {"hpf_hz": 80, "warmth_hz": 155, "warmth_gain_db": 2.4}, "vram_gb": 0.0},
    {"stage": 6, "name": "290/310 Hz Room-Mode Cut", "tool": "filmcraft", "params": {"notch_hz": [290, 310]}, "vram_gb": 0.0},
    {"stage": 7, "name": "3.6/3.8 kHz Dynamic Presence & 9 kHz Air", "tool": "filmcraft", "params": {"presence_khz": [3.6, 3.8], "air_khz": 9.0}, "vram_gb": 0.0},
    {"stage": 8, "name": "Wideband 6.6 kHz De-Esser", "tool": "filmcraft", "params": {"center_khz": 6.6}, "vram_gb": 0.0},
    {"stage": 9, "name": "Serial 4:1 Peak + 2.5:1 Body Compression", "tool": "filmcraft", "params": {"ratios": [4.0, 2.5]}, "vram_gb": 0.0},
    {"stage": 10, "name": "Two-Pass Linear -14.0 LUFS / -1.5 dBTP 192 kHz Alimiter", "tool": "filmcraft", "params": {"lufs": -14.0, "dbtp": -1.5, "oversample_khz": 192, "level": 0}, "vram_gb": 0.0},
)


def check_raw_source_lock(source_path: str, *, pipeline_rendered: bool = False) -> tuple[int, dict[str, object]]:
    normalized = str(source_path or "").strip().replace("\\", "/")
    if not normalized:
        return 2, {"ok": False, "source": source_path, "reason": "empty source path rejected"}
    parts = [p for p in normalized.strip("/").split("/") if p and p != "."]
    in_output = "output" in {p.casefold() for p in parts[:-1]}
    locked_ok = not pipeline_rendered and not in_output
    reason = "" if locked_ok else ("pipeline_rendered=true" if pipeline_rendered else "rendered output/ path rejected")
    return (0 if locked_ok else 2), {"ok": locked_ok, "source": source_path, "reason": reason}


def plan_pipeline(vram_gb: float = 6.0, *, stack: str = "artcraft") -> tuple[int, dict[str, object]]:
    peak = max(float(s["vram_gb"]) for s in PIPELINE_STAGES)
    fits = vram_gb >= peak and peak < 5.0
    backends = ["native", "artcraft"] if stack == "both" else [stack]
    return (0 if fits else 2), {
        "stack": stack,
        "backends": backends,
        "ssim_parity_floor": 0.97,
        "outer_rim_glow": 0.0,
        "bottom_anchor_origin": "50% 100%",
        "target_vram_gb": vram_gb,
        "peak_vram_gb": peak,
        "under_5gb_cap": peak < 5.0,
        "fits_budget": fits,
        "stages": list(PIPELINE_STAGES),
        "voice_isolation_stages": list(VOICE_ISOLATION_STAGES),
    }


def qc_metrics(*, facial_key_ire: float, blacks_ire: float, skin_angle_deg: float, lufs: float, true_peak_dbtp: float, vram_peak_gb: float) -> tuple[int, dict[str, object]]:
    checks = {
        "facial_key_ire": 60.0 <= facial_key_ire <= 68.0,
        "blacks_ire": 3.0 <= blacks_ire <= 5.0,
        "skin_angle_deg": 115.0 <= skin_angle_deg <= 131.0,
        "lufs": -15.0 <= lufs <= -13.0,
        "true_peak_dbtp": true_peak_dbtp <= -1.5,
        "vram_peak_gb": vram_peak_gb < 5.0,
    }
    ok = all(checks.values())
    return (0 if ok else 1), {"ok": ok, "checks": checks}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Commercial-safe ArtCraft video restoration & relighting helper.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pa = sub.add_parser("audit-licenses")
    pa.add_argument("--tools", nargs="+", required=True)
    pa.add_argument("--strict", action="store_true")
    pg = sub.add_parser("generate-hald")
    pg.add_argument("--level", type=int, default=8)
    pg.add_argument("--out", type=Path, required=True)
    pr = sub.add_parser("emit-effectcraft-rig")
    pr.add_argument("--out", type=Path, default=None)
    pp = sub.add_parser("plan-pipeline")
    pp.add_argument("--vram-gb", type=float, default=6.0)
    pp.add_argument("--stack", choices=("native", "artcraft", "both"), default="artcraft")
    pl = sub.add_parser("check-raw-lock")
    pl.add_argument("--source", required=True)
    pl.add_argument("--pipeline-rendered", action="store_true")
    pq = sub.add_parser("qc-metrics")
    pq.add_argument("--facial-key-ire", type=float, required=True)
    pq.add_argument("--blacks-ire", type=float, required=True)
    pq.add_argument("--skin-angle-deg", type=float, required=True)
    pq.add_argument("--lufs", type=float, required=True)
    pq.add_argument("--true-peak-dbtp", type=float, required=True)
    pq.add_argument("--vram-peak-gb", type=float, required=True)
    args = ap.parse_args(argv)
    if args.cmd == "audit-licenses":
        rc, payload = audit_licenses(args.tools, strict=args.strict)
    elif args.cmd == "generate-hald":
        rc, payload = 0, generate_hald_png(args.out, level=args.level)
    elif args.cmd == "emit-effectcraft-rig":
        rc, payload = 0, emit_effectcraft_rig(args.out)
    elif args.cmd == "plan-pipeline":
        rc, payload = plan_pipeline(args.vram_gb, stack=args.stack)
    elif args.cmd == "check-raw-lock":
        rc, payload = check_raw_source_lock(args.source, pipeline_rendered=args.pipeline_rendered)
    else:
        rc, payload = qc_metrics(
            facial_key_ire=args.facial_key_ire,
            blacks_ire=args.blacks_ire,
            skin_angle_deg=args.skin_angle_deg,
            lufs=args.lufs,
            true_peak_dbtp=args.true_peak_dbtp,
            vram_peak_gb=args.vram_peak_gb,
        )
    print(json.dumps(payload, indent=2))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
