#!/usr/bin/env python3
"""Commercial-safe <5 GB VRAM digital twin lip-sync, 6x6 cinema optics, bidi captions, and studio director."""
from __future__ import annotations

import argparse
import html
import json
import re

ALLOW_LICENSES: dict[str, dict[str, str]] = {
    "musetalk-1.5": {"spdx": "MIT", "role": "fp16 batch-4 lip-sync synthesis"},
    "ditto-talkinghead-mediapipe": {"spdx": "Apache-2.0", "role": "motion-driven talking head lip-sync"},
    "liveportrait-mediapipe": {"spdx": "MIT OR Apache-2.0", "role": "CPU-landmark facial reenactment"},
    "chatterbox-tts": {"spdx": "MIT", "role": "expressive zero-shot TTS synthesis"},
    "qwen3-tts": {"spdx": "Apache-2.0", "role": "multilingual broadcast TTS"},
    "kokoro-82m": {"spdx": "Apache-2.0", "role": "lightweight low-latency TTS"},
    "faster-whisper": {"spdx": "MIT", "role": "word-level ASR timing for frosted-pill captions"},
    "stable-diffusion-cpp": {"spdx": "MIT", "role": "6 GB VRAM sd-cli plate & still generation"},
    "wan2.1-1.3b": {"spdx": "Apache-2.0", "role": "6 GB VRAM base motion plate generation"},
    "lightcraft": {"spdx": "MIT OR Apache-2.0", "role": "32-bit OkLCh HaldCLUT & linear denoise"},
    "filmcraft": {"spdx": "MIT OR Apache-2.0", "role": "linear scopes & EBU R128 loudness"},
    "effectcraft": {"spdx": "MIT OR Apache-2.0", "role": "studio compositing & light-wrap"},
    "photocraft": {"spdx": "MIT OR Apache-2.0", "role": "batch plate prep & matte refinement"},
    "marigold": {"spdx": "Apache-2.0", "role": "LCM surface normals & depth"},
    "mediapipe": {"spdx": "Apache-2.0", "role": "CPU-pinned 478->106/5 Face Landmarker (0 MB VRAM)"},
    "ben2": {"spdx": "MIT", "role": "foreground/background alpha matting"},
    "birefnet": {"spdx": "MIT", "role": "high-res dichotomous matting"},
    "inspyrenet": {"spdx": "MIT", "role": "salient presenter matting"},
    "modnet": {"spdx": "Apache-2.0", "role": "portrait matting"},
    "vitmatte": {"spdx": "Apache-2.0", "role": "10px hair trimap refinement"},
    "sam2": {"spdx": "Apache-2.0", "role": "SAM 2.1 subject rotoscoping"},
    "oidn": {"spdx": "Apache-2.0", "role": "albedo+normal linear denoise"},
    "real-esrgan": {"spdx": "BSD-3-Clause", "role": "realesr-general-x4v3 -dn 0.35 pore residual"},
    "basicvsr++": {"spdx": "Apache-2.0", "role": "temporal super-resolution"},
    "libplacebo": {"spdx": "LGPL-2.1+", "role": "Vulkan cas=0.40 sharpening & grain"},
    "cas": {"spdx": "MIT", "role": "contrast-adaptive sharpening"},
    "deepfilternet3": {"spdx": "MIT OR Apache-2.0", "role": "85/15 --atten-lim 14 speech denoise"},
}

DENY_LICENSES: dict[str, dict[str, str]] = {
    "wav2lip": {"spdx": "LRS2-NC", "reason": "non-commercial LRS2 weights"},
    "v-express": {"spdx": "NC", "reason": "non-commercial model weights"},
    "insightface-buffalo_l": {"spdx": "NC", "reason": "non-commercial InsightFace weights"},
    "codeformer": {"spdx": "S-Lab-NC", "reason": "non-commercial S-Lab license"},
    "gfpgan": {"spdx": "NVIDIA-FFHQ-NC", "reason": "non-commercial FFHQ prior"},
    "rmbg-1.4": {"spdx": "CC-BY-NC-4.0", "reason": "non-commercial BRIA weights"},
    "rmbg-2.0": {"spdx": "CC-BY-NC-4.0", "reason": "non-commercial BRIA weights"},
    "rvm": {"spdx": "GPL-3.0 / NC", "reason": "viral copyleft / VideoMatte240K-NC"},
    "ultralytics-yolo": {"spdx": "AGPL-3.0", "reason": "network copyleft"},
    "lbm-relighting": {"spdx": "CC-BY-NC-4.0", "reason": "non-commercial"},
    "relightvid": {"spdx": "CC-BY-NC-SA-4.0", "reason": "non-commercial share-alike"},
    "unirelight": {"spdx": "OneWay-NC", "reason": "non-commercial"},
    "ic-light-flux": {"spdx": "FLUX.1-dev-NC", "reason": "non-commercial base weights"},
    "yolo": {"spdx": "AGPL-3.0", "reason": "network copyleft"},
    "sadtalker": {"spdx": "CC-BY-NC-SA-4.0", "reason": "non-commercial audio-driven portrait"},
    "latentsync": {"spdx": "CC-BY-NC-4.0", "reason": "non-commercial lip-sync weights"},
}

_ALIASES: dict[str, str] = {
    "musetalk": "musetalk-1.5",
    "ditto": "ditto-talkinghead-mediapipe",
    "sd-cli": "stable-diffusion-cpp",
    "sd-cpp": "stable-diffusion-cpp",
    "wan2.1": "wan2.1-1.3b",
    "mediapipe-face-landmarker": "mediapipe",
    "deepfilternet": "deepfilternet3",
    "stock insightface-buffalo_l": "insightface-buffalo_l",
    "insightface-buffalo-l": "insightface-buffalo_l",
    "insightface": "insightface-buffalo_l",
    "bria-rmbg": "rmbg-2.0",
    "bria-rmbg-1.4": "rmbg-1.4",
    "bria-rmbg-2.0": "rmbg-2.0",
    "bria rmbg": "rmbg-2.0",
    "bria rmbg-1.4": "rmbg-1.4",
    "bria rmbg-2.0": "rmbg-2.0",
    "robustvideomatting": "rvm",
    "ultralytics yolo": "ultralytics-yolo",
}

MAX_VRAM_CAP_GB = 4.85
TWIN_PASSES: tuple[dict[str, object], ...] = (
    {
        "pass": 1,
        "name": "Audio & Viseme Prep",
        "tools": ["chatterbox-tts", "deepfilternet3"],
        "args": ["--atten-lim", "14"],
        "outputs": {"viseme_wav": "16kHz_mono_dry", "broadcast_stem": "48kHz_85_15_-14.0_LUFS"},
        "vram_gb": 2.4,
        "unload_gpu": True,
    },
    {
        "pass": 2,
        "name": "Lip-Sync & CPU Landmarking",
        "tools": ["musetalk-1.5", "mediapipe"],
        "args": ["--use_float16", "--batch_size", "4"],
        "cpu_landmarking": {
            "engine": "MediaPipe Face Landmarker",
            "spdx": "Apache-2.0",
            "gpu_vram_mb": 0,
            "mapping": "478->106/5",
            "alignment": "SO(2) 2.2x similarity crop + raised-cosine feathered jaw paste-back",
        },
        "vram_gb": 4.65,
        "unload_gpu": True,
    },
    {
        "pass": 3,
        "name": "Commercial-Safe Micro-Detail Restoration",
        "tools": ["real-esrgan"],
        "args": ["-dn", "0.35"],
        "blend": "38% zero-mean high-pass lower-face pore/stubble residual",
        "vram_gb": 1.8,
        "unload_gpu": True,
    },
    {
        "pass": 4,
        "name": "Final Sharpening & Grain",
        "tools": ["libplacebo"],
        "args": ["cas=0.40", "temporal_micro_grain=0.015"],
        "vram_gb": 0.6,
        "unload_gpu": True,
    },
)

CAMERA_BODIES: dict[str, dict[str, str]] = {
    "full_frame_cine_digital": {"sensor": "36x24mm full-frame digital cinema", "tone": "clean highlight rolloff, low shadow noise"},
    "grand_format_70mm_film": {"sensor": "65mm 5-perf grand-format film", "tone": "deep micro-contrast, fine organic halide grain"},
    "studio_digital_s35": {"sensor": "Super 35mm broadcast digital", "tone": "crisp neutral skin rendition, balanced dynamic range"},
    "classic_16mm_film": {"sensor": "16mm photochemical film", "tone": "textured grain structure, vintage shoulder rolloff"},
    "modular_8k_digital": {"sensor": "8K modular cinema sensor", "tone": "ultra-clean edge acutance, accurate Rec.2020 color"},
    "large_format_vista": {"sensor": "8-perf VistaVision large format", "tone": "shallow depth separation, natural perspective"},
}

CINEMA_LENSES: dict[str, dict[str, str]] = {
    "compact_anamorphic": {"optics": "2x compact anamorphic", "character": "oval bokeh, subtle horizontal flare, gentle barrel"},
    "70s_cinema_prime": {"optics": "1970s uncoated cinema prime", "character": "creamy skin halation, soft spherical falloff"},
    "extreme_macro": {"optics": "1:1 apochromatic macro prime", "character": "razor-thin focal plane, crisp micro-texture"},
    "creative_tilt": {"optics": "tilt-shift cinema optic", "character": "selective Scheimpflug focus plane, clean edges"},
    "cooke_warm_prime": {"optics": "warm cinema spherical prime", "character": "flattering amber skin warmth, gentle focus transition"},
    "clinical_aspherical": {"optics": "modern aspherical cinema prime", "character": "zero distortion, high-MTF edge-to-edge sharpness"},
}

DIRECTOR_STATES_16_9 = (
    "studio_keynote",
    "guided_scope_stage",
    "fullscreen_live_code_run",
    "split_compare_clinic",
)


def _norm(name: str) -> str:
    raw = name.strip().casefold()
    dashed = re.sub(r"[\s_]+", "-", raw)
    return _ALIASES.get(raw, _ALIASES.get(dashed, dashed))


def audit_licenses(tools: list[str], *, strict: bool = False) -> tuple[int, dict[str, object]]:
    allowed, denied, unknown = [], [], []
    for raw in tools:
        key = _norm(raw)
        if key in DENY_LICENSES:
            denied.append({"tool": raw, "canonical": key, **DENY_LICENSES[key]})
        elif key in ALLOW_LICENSES:
            allowed.append({"tool": raw, "canonical": key, **ALLOW_LICENSES[key]})
        else:
            unknown.append(raw)
    rc = 2 if denied else (1 if (strict and unknown) else 0)
    status = "DENY" if denied else ("UNKNOWN" if rc else "ALLOW")
    return rc, {"status": status, "allowed": allowed, "denied": denied, "unknown": unknown}


def bake_plates(*, count: int = 10, duration_s: float = 12.0) -> tuple[int, dict[str, object]]:
    if not 8 <= count <= 12:
        return 2, {"ok": False, "error": f"plate count must be 8..12, got {count}"}
    if not 10.0 <= duration_s <= 15.0:
        return 2, {"ok": False, "error": f"plate duration_s must be 10..15, got {duration_s}"}
    plates = [
        {"plate_id": f"plate_{i:02d}", "duration_s": round(duration_s, 2), "loop_seamless": True, "resolution": "1080x1920"}
        for i in range(1, count + 1)
    ]
    return 0, {"ok": True, "count": count, "duration_s": round(duration_s, 2), "plates": plates}


def plan_twin(*, vram_gb: float = 6.0, lip_sync_engine: str = "musetalk-1.5", tts_engine: str = "chatterbox-tts") -> tuple[int, dict[str, object]]:
    ls = _norm(lip_sync_engine)
    tts = _norm(tts_engine)
    if ls not in {"musetalk-1.5", "ditto-talkinghead-mediapipe"} or tts not in {"chatterbox-tts", "qwen3-tts", "kokoro-82m"}:
        return 2, {"ok": False, "error": "unsupported commercial-safe lip_sync_engine or tts_engine"}
    passes = []
    for item in TWIN_PASSES:
        row = dict(item)
        if row["pass"] == 1:
            row["tools"] = [tts, "deepfilternet3"]
        elif row["pass"] == 2:
            row["tools"] = [ls, "mediapipe"]
            row["args"] = ["--use_float16", "--batch_size", "4"] if ls == "musetalk-1.5" else ["--use_float16"]
        passes.append(row)
    peak = max(float(p["vram_gb"]) for p in passes)
    fits = vram_gb >= peak and peak <= MAX_VRAM_CAP_GB
    return (0 if fits else 2), {
        "ok": fits,
        "target_vram_gb": vram_gb,
        "peak_vram_gb": peak,
        "vram_cap_gb": MAX_VRAM_CAP_GB,
        "sequential_unload": all(bool(p["unload_gpu"]) for p in passes),
        "passes": passes,
    }


def compile_cinema_prompt(*, camera: str, lens: str, target: str, subject: str) -> tuple[int, dict[str, object]]:
    if camera not in CAMERA_BODIES or lens not in CINEMA_LENSES:
        return 2, {"ok": False, "error": f"unknown camera={camera!r} or lens={lens!r}"}
    norm_target = _norm(target)
    if norm_target not in {"stable-diffusion-cpp", "wan2.1-1.3b"}:
        return 2, {"ok": False, "error": f"unsupported target={target!r}"}
    cam = CAMERA_BODIES[camera]
    opt = CINEMA_LENSES[lens]
    cli = "sd-cli" if norm_target == "stable-diffusion-cpp" else "wan2.1-1.3b"
    prompt = (
        f"{subject.strip()}, shot on {cam['sensor']} ({cam['tone']}), "
        f"{opt['optics']} lens ({opt['character']}), natural studio key light, commercial-safe colorimetry"
    )
    negative = "plastic skin, waxy pores, distorted hands, unrequested logos, chromatic aberration"
    return 0, {
        "ok": True,
        "camera": camera,
        "lens": lens,
        "target": norm_target,
        "cli": cli,
        "vram_tier_gb": 6.0,
        "prompt": prompt,
        "negative_prompt": negative,
    }


def format_bidi_span(runs: list[tuple[str, str]], *, baseline_delta_px: float = 0.0, flex_direct_bdi: bool = False) -> tuple[int, dict[str, object]]:
    if flex_direct_bdi or abs(baseline_delta_px) > 1.0 or not runs:
        return 2, {
            "ok": False,
            "baseline_delta_px": baseline_delta_px,
            "flex_direct_bdi": flex_direct_bdi,
            "error": "single-<span> <bdi> wrapper required with <= 1px baseline delta",
        }
    parts = []
    for direction, text in runs:
        d = direction.strip().lower()
        if d not in {"rtl", "ltr"}:
            return 2, {"ok": False, "error": f"invalid direction {direction!r}"}
        parts.append(f'<bdi dir="{d}">{html.escape(text)}</bdi>')
    rendered = '<span class="ce-bidi-line" style="display:inline-block;vertical-align:baseline">' + " ".join(parts) + "</span>"
    return 0, {"ok": True, "baseline_delta_px": baseline_delta_px, "single_span_wrapper": True, "html": rendered}


def emit_frosted_captions(words: list[dict[str, object]]) -> tuple[int, dict[str, object]]:
    cues = []
    for idx, item in enumerate(words):
        word = str(item.get("word") or "").strip()
        start_ms = int(item.get("start_ms") or 0)
        end_ms = int(item.get("end_ms") or 0)
        direction = str(item.get("dir") or "ltr").lower()
        if not word or end_ms <= start_ms or direction not in {"rtl", "ltr"}:
            return 2, {"ok": False, "error": f"invalid caption word entry at index {idx}"}
        rc, bidi = format_bidi_span([(direction, word)])
        if rc != 0:
            return 2, bidi
        cues.append({
            "index": idx,
            "word": word,
            "start_ms": start_ms,
            "end_ms": end_ms,
            "pill_style": "frosted-active-pill",
            "backdrop_filter": "blur(12px)",
            "html": bidi["html"],
        })
    return 0, {"ok": True, "cues": cues}


def audit_mentioned_logos(transcript: str, rendered_logos: list[str]) -> tuple[int, dict[str, object]]:
    folded = " ".join(re.sub(r"[^a-z0-9]+", " ", transcript.casefold()).split())
    haystack = f" {folded} " if folded else " "
    allowed, unmentioned = [], []
    for logo in rendered_logos:
        norm_logo = " ".join(re.sub(r"[^a-z0-9]+", " ", logo.casefold()).split())
        if norm_logo and f" {norm_logo} " in haystack:
            allowed.append(logo)
        else:
            unmentioned.append(logo)
    rc = 2 if unmentioned else 0
    return rc, {"status": "DENY" if unmentioned else "ALLOW", "allowed": allowed, "unmentioned": unmentioned}


def plan_director(
    *,
    fmt: str,
    state: str = "studio_keynote",
    segment_kind: str = "stress_word",
    hud_steps: list[str] | None = None,
) -> tuple[int, dict[str, object]]:
    if fmt == "9:16":
        if segment_kind not in {"stress_word", "technical_keyword"}:
            return 2, {"ok": False, "error": f"unsupported 9:16 segment_kind {segment_kind!r}"}
        split = "100% full-speaker" if segment_kind == "stress_word" else "50/50 split"
        speaker_ratio = 1.0 if segment_kind == "stress_word" else 0.5
        return 0, {
            "ok": True,
            "format": "9:16",
            "segment_kind": segment_kind,
            "layout": split,
            "speaker_ratio": speaker_ratio,
            "pixel_companion": {"fps": 6, "bit_depth": 16, "chroma_key": "#FF00FF", "despill_px": 2},
        }
    if fmt == "16:9":
        if state not in DIRECTOR_STATES_16_9:
            return 2, {"ok": False, "error": f"invalid 16:9 state {state!r}"}
        steps = list(hud_steps) if hud_steps is not None else ["Prep", "Lip-Sync", "Restore", "Optics", "Broadcast"]
        if len(steps) != 5:
            return 2, {"ok": False, "error": f"Live Scope HUD requires exactly 5 steps, got {len(steps)}"}
        hud_box = {"x": 24, "y": 24, "w": 360, "h": 220}
        dock_box = {"x": 1496, "y": 796, "w": 400, "h": 260}
        overlap = not (
            hud_box["x"] + hud_box["w"] <= dock_box["x"]
            or dock_box["x"] + dock_box["w"] <= hud_box["x"]
            or hud_box["y"] + hud_box["h"] <= dock_box["y"]
            or dock_box["y"] + dock_box["h"] <= hud_box["y"]
        )
        return 0, {
            "ok": not overlap,
            "format": "16:9",
            "state": state,
            "states": list(DIRECTOR_STATES_16_9),
            "live_scope_hud": {"steps": steps, "box": hud_box},
            "mini_presenter_dock": {"anchor": "bottom-right", "box": dock_box, "overlaps_hud": overlap},
        }
    return 2, {"ok": False, "error": f"unsupported format {fmt!r}"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Commercial-safe <5 GB VRAM digital twin & studio director controller.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pa = sub.add_parser("audit-licenses")
    pa.add_argument("--tools", nargs="+", required=True)
    pa.add_argument("--strict", action="store_true")
    pt = sub.add_parser("plan-twin")
    pt.add_argument("--vram-gb", type=float, default=6.0)
    pt.add_argument("--lip-sync", default="musetalk-1.5")
    pt.add_argument("--tts", default="chatterbox-tts")
    pb = sub.add_parser("bake-plates")
    pb.add_argument("--count", type=int, default=10)
    pb.add_argument("--duration", type=float, default=12.0)
    pc = sub.add_parser("compile-cinema-prompt")
    pc.add_argument("--camera", required=True)
    pc.add_argument("--lens", required=True)
    pc.add_argument("--target", default="sd-cli")
    pc.add_argument("--subject", required=True)
    pbd = sub.add_parser("format-bidi")
    pbd.add_argument("--runs", nargs="+", required=True, help="dir:text items")
    pbd.add_argument("--baseline-delta", type=float, default=0.0)
    pec = sub.add_parser("emit-captions")
    pec.add_argument("--words-json", required=True, help="JSON array of {word, start_ms, end_ms, dir}")
    pl = sub.add_parser("audit-mentioned-logos")
    pl.add_argument("--transcript", required=True)
    pl.add_argument("--logos", nargs="*", default=[])
    pd = sub.add_parser("plan-director")
    pd.add_argument("--format", dest="fmt", required=True, choices=("9:16", "16:9"))
    pd.add_argument("--state", default="studio_keynote")
    pd.add_argument("--segment-kind", default="stress_word")

    args = ap.parse_args(argv)
    if args.cmd == "audit-licenses":
        rc, payload = audit_licenses(args.tools, strict=args.strict)
    elif args.cmd == "plan-twin":
        rc, payload = plan_twin(vram_gb=args.vram_gb, lip_sync_engine=args.lip_sync, tts_engine=args.tts)
    elif args.cmd == "bake-plates":
        rc, payload = bake_plates(count=args.count, duration_s=args.duration)
    elif args.cmd == "compile-cinema-prompt":
        rc, payload = compile_cinema_prompt(camera=args.camera, lens=args.lens, target=args.target, subject=args.subject)
    elif args.cmd == "format-bidi":
        parsed_runs: list[tuple[str, str]] = []
        for item in args.runs:
            d, sep, txt = item.partition(":")
            if not sep:
                rc, payload = 2, {"ok": False, "error": f"expected dir:text, got {item!r}"}
                break
            parsed_runs.append((d, txt))
        else:
            rc, payload = format_bidi_span(parsed_runs, baseline_delta_px=args.baseline_delta)
    elif args.cmd == "emit-captions":
        try:
            words_data = json.loads(args.words_json)
        except json.JSONDecodeError as exc:
            rc, payload = 2, {"ok": False, "error": f"invalid --words-json: {exc}"}
        else:
            if not isinstance(words_data, list):
                rc, payload = 2, {"ok": False, "error": "--words-json must be a JSON list"}
            else:
                rc, payload = emit_frosted_captions(words_data)
    elif args.cmd == "audit-mentioned-logos":
        rc, payload = audit_mentioned_logos(args.transcript, args.logos)
    else:
        rc, payload = plan_director(fmt=args.fmt, state=args.state, segment_kind=args.segment_kind)
    print(json.dumps(payload, indent=2, sort_keys=True))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
