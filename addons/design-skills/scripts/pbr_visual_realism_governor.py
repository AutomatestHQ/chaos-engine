# SPDX-License-Identifier: MIT
"""Clean-room 12-primitive PBR realism governor (+0 B L1)."""
from __future__ import annotations
import math, re, unicodedata
from typing import Any, Mapping

PBR_PRIMITIVES: tuple[str, ...] = (
 "procedural_noise",
 "normal_mapping",
 "roughness_mapping",
 "ambient_occlusion",
 "soft_directional_shadows",
 "subsurface_scattering",
 "planar_reflections",
 "water_caustics",
 "fresnel_effect",
 "volumetric_fog",
 "emissive_bloom",
 "aces_and_agx_tone_mapping",
)
LINEAR_CHANNELS: frozenset[str] = frozenset({"normal", "roughness", "ao", "metallic"})
SRGB_CHANNELS: frozenset[str] = frozenset({"albedo", "emissive"})
_CHANNEL_ALIASES: dict[str, str] = {
 "normalmap": "normal",
 "roughnessmap": "roughness",
 "aomap": "ao",
 "occlusion": "ao",
 "metalnessmap": "metallic",
 "metalness": "metallic",
 "basecolor": "albedo",
 "map": "albedo",
 "emissivemap": "emissive",
}
MOBILE_PROFILES: frozenset[str] = frozenset({"mobile_gles32", "godot_mobile", "cardboard_vr"})
VALID_TONE_MAPPERS: frozenset[str] = frozenset({"AgX", "ACES_Filmic", "Khronos_PBR_Neutral"})
BLOCKED_LICENSE_PREFIXES: tuple[str, ...] = ("GPL", "AGPL", "CC-BY-SA", "CC-BY-NC", "BLENDER_DERIVATIVE_PROVENANCE_TAINT", "UE_CUSTOM_EULA")
MOBILE_MIN_PERCEPTUAL_ROUGHNESS = 0.045
MOBILE_MIN_ALPHA = 0.002025
MAX_WCAG_BLOOM_HZ = 3.0
MAX_MOBILE_PLANAR_REFLECTIONS = 1
_HY = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2015": "-", "\u2212": "-"})
_VAGUE_RE = re.compile(
 r"\b(make\s+it\s+(?:more\s+)?(?:photo[-\s]?)?realistic|hyper[-\s]?realistic\s+graphics|ultra[-\s]?realistic)\b",
 re.I,
)
_BAD_SPDX_RE = re.compile(
 r"(?:^|[^A-Z0-9])(?:(?:L?GPL|AGPL)(?:[-_.\s/]*V?\d+(?:\.\d+)*(?:[-_.\s/]*(?:ONLY|OR[-_.\s/]*LATER|PLUS)|\+)?)?(?:$|[^A-Z0-9])|"
 r"CC[-_.\s/]*BY[-_.\s/]*(?:ND[-_.\s/]*)?(?:SA|NC)|"
 r"BLENDER[-_.\s/]+(?:DERIVATIVE[-_.\s/]+PROVENANCE[-_.\s/]+)?TAINT(?:$|[^A-Z0-9])|"
 r"UE[-_.\s/]+CUSTOM[-_.\s/]+EULA(?:$|[^A-Z0-9])|"
 r"MATERIALMAKER[-_.\s/]+ORG(?:$|[^A-Z0-9]))",
 re.I,
)

def _has_ctrl(s: str) -> bool:
 return any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in s)

def _norm(s: str) -> str:
 return unicodedata.normalize("NFKC", s).translate(_HY)

def _prompt_forms(s: str) -> tuple[str, str]:
 a = _norm("".join("" if unicodedata.category(c) == "Cf" else (" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c) for c in s))
 b = _norm("".join(" " if unicodedata.category(c) in ("Cf", "Cc", "Zl", "Zp") else c for c in s))
 return (a, b)

def _finite(val: Any, err: str) -> float:
 if isinstance(val, bool) or not isinstance(val, (int, float)):
  raise ValueError(err)
 f = float(val)
 if not math.isfinite(f):
  raise ValueError(err)
 return 0.0 if f == 0.0 else f

def _str_field(val: Any, err: str) -> str:
 if not isinstance(val, str) or _has_ctrl(val):
  raise ValueError(err)
 s = _norm(val).strip()
 if not s:
  raise ValueError(err)
 return s

def _check_spdx(spdx: str) -> str:
 if not isinstance(spdx, str) or _has_ctrl(spdx):
  raise ValueError("SPDX_LICENSE_REQUIRED")
 clean = _norm(spdx).strip()
 if not clean:
  raise ValueError("SPDX_LICENSE_REQUIRED")
 upper = clean.upper()
 if any(upper.startswith(b.upper()) for b in BLOCKED_LICENSE_PREFIXES) or _BAD_SPDX_RE.search(upper):
  raise ValueError(f"SPDX_LICENSE_BLOCKED:{clean}")
 if not clean.isascii():
  raise ValueError("SPDX_LICENSE_INVALID")
 return clean

def reject_vague_realism_prompt(prompt: str, primitives: list[str] | tuple[str, ...] | set[str] | frozenset[str] | None = ()) -> None:
 if not isinstance(prompt, str):
  raise ValueError("INVALID_PROMPT")
 if primitives is None:
  prims: tuple[str, ...] = ()
 elif isinstance(primitives, (str, bytes)) or not isinstance(primitives, (list, tuple, set, frozenset)):
  raise ValueError("INVALID_PRIMITIVES")
 else:
  prims = tuple(primitives)
 if any(not isinstance(p, str) for p in prims):
  raise ValueError("INVALID_PRIMITIVES")
 has_concrete = any(p in PBR_PRIMITIVES for p in prims)
 if any(_VAGUE_RE.search(f) for f in _prompt_forms(prompt)) and not has_concrete:
  raise ValueError("VAGUE_REALISM_PROMPT_REJECTED")

def schlick_f0(metallic: float, albedo_rgb: tuple[float, float, float] = (0.5, 0.5, 0.5)) -> tuple[float, float, float]:
 m = max(0.0, min(1.0, _finite(metallic, "INVALID_METALLIC")))
 if not isinstance(albedo_rgb, (tuple, list)) or len(albedo_rgb) != 3:
  raise ValueError("INVALID_ALBEDO_RGB")
 d = 0.04 * (1.0 - m)
 return tuple((round(d + m * max(0.0, min(1.0, _finite(c, "INVALID_ALBEDO_RGB"))), 6) or 0.0) for c in albedo_rgb)

def compile_pbr_realism_manifest(spec: Mapping[str, Any]) -> dict[str, Any]:
 if not isinstance(spec, Mapping):
  raise ValueError("INVALID_SPEC")
 raw_prims = spec.get("primitives")
 if raw_prims is None:
  primitives: list[str] = []
 elif isinstance(raw_prims, (str, bytes)) or not isinstance(raw_prims, (list, tuple, set, frozenset)):
  raise ValueError("INVALID_PRIMITIVES")
 else:
  primitives = list(raw_prims)
 if any(not isinstance(p, str) for p in primitives):
  raise ValueError("INVALID_PRIMITIVES")
 prompt = "" if spec.get("prompt") is None else spec.get("prompt")
 reject_vague_realism_prompt(prompt, primitives)
 unknown = [p for p in primitives if p not in PBR_PRIMITIVES]
 if unknown:
  raise ValueError(f"UNKNOWN_PBR_PRIMITIVES:{','.join(unknown)}")
 spdx = _check_spdx(spec["spdx_license"] if "spdx_license" in spec else "MIT")
 profile = "desktop_forward_plus" if "target_profile" not in spec else _str_field(spec["target_profile"], "INVALID_TARGET_PROFILE").lower()
 is_mobile = profile in MOBILE_PROFILES
 channels_raw = spec.get("channel_colorspaces")
 if channels_raw is None:
  channels_in: Mapping[str, Any] = {}
 elif not isinstance(channels_raw, Mapping):
  raise ValueError("INVALID_COLORSPACES")
 else:
  channels_in = channels_raw
 channels_out: dict[str, str] = {}
 seen_ch: set[str] = set()
 for ch, cs in channels_in.items():
  ch_s = _str_field(ch, "INVALID_COLORSPACE_CHANNEL")
  ch_k = _CHANNEL_ALIASES.get(ch_s.lower(), ch_s.lower())
  if ch_k in seen_ch:
   raise ValueError(f"DUPLICATE_COLORSPACE_CHANNEL:{ch_s}")
  seen_ch.add(ch_k)
  cs_s = _str_field(cs, f"INVALID_COLORSPACE:{ch_s}")
  if ch_k in LINEAR_CHANNELS and cs_s != "NoColorSpace":
   raise ValueError(f"INVALID_COLORSPACE:{ch_s}:{cs_s}")
  if ch_k in SRGB_CHANNELS and cs_s != "SRGBColorSpace":
   raise ValueError(f"INVALID_COLORSPACE:{ch_s}:{cs_s}")
  channels_out[ch_s] = cs_s
 roughness = _finite(spec.get("perceptual_roughness", 0.5), "ROUGHNESS_OUT_OF_RANGE")
 if not (0.0 <= roughness <= 1.0):
  raise ValueError("ROUGHNESS_OUT_OF_RANGE")
 if is_mobile and roughness < MOBILE_MIN_PERCEPTUAL_ROUGHNESS:
  roughness = MOBILE_MIN_PERCEPTUAL_ROUGHNESS
 alpha = round(roughness * roughness, 6) or 0.0
 pc_raw = spec.get("planar_reflections", 0)
 if isinstance(pc_raw, bool) or not isinstance(pc_raw, int):
  raise ValueError("INVALID_PLANAR_REFLECTIONS")
 if pc_raw < 0:
  raise ValueError("PLANAR_REFLECTION_NEGATIVE")
 if is_mobile and pc_raw > MAX_MOBILE_PLANAR_REFLECTIONS:
  raise ValueError(f"PLANAR_REFLECTION_CAP_EXCEEDED:{pc_raw}>{MAX_MOBILE_PLANAR_REFLECTIONS}")
 bloom_hz = _finite(spec.get("bloom_pulse_hz", 0.0), "INVALID_BLOOM_HZ")
 if bloom_hz < 0.0:
  raise ValueError("INVALID_BLOOM_HZ")
 if bloom_hz > MAX_WCAG_BLOOM_HZ:
  raise ValueError(f"WCAG_BLOOM_FLASH_EXCEEDED:{bloom_hz}>{MAX_WCAG_BLOOM_HZ}")
 tone_mapper = "AgX" if "tone_mapper" not in spec else _str_field(spec["tone_mapper"], "UNSUPPORTED_TONE_MAPPER")
 if tone_mapper not in VALID_TONE_MAPPERS:
  raise ValueError(f"UNSUPPORTED_TONE_MAPPER:{tone_mapper}")
 fog_mode = "analytical_height_exp_fog" if is_mobile else ("volumetric_beer_lambert" if "fog_mode" not in spec else _str_field(spec["fog_mode"], "INVALID_FOG_MODE"))
 ao_mode = "baked_voxel_ao_4corner" if is_mobile else ("gtao_multibounce" if "ao_mode" not in spec else _str_field(spec["ao_mode"], "INVALID_AO_MODE"))
 return {
  "target_profile": profile,
  "spdx_license": spdx,
  "primitives": sorted(set(primitives)),
  "channel_colorspaces": channels_out,
  "perceptual_roughness": round(roughness, 6) or 0.0,
  "alpha": alpha,
  "fresnel_f0": schlick_f0(spec.get("metallic", 0.0), spec.get("albedo_rgb", (0.8, 0.8, 0.8))),
  "planar_reflections": pc_raw,
  "planar_res_scale": 0.5 if (is_mobile and pc_raw > 0) else 1.0,
  "fog_mode": fog_mode,
  "ao_mode": ao_mode,
  "bloom_pulse_hz": round(bloom_hz, 3) or 0.0,
  "tone_mapper": tone_mapper,
  "agx_ev_range": [-12.47393, 4.026069] if tone_mapper == "AgX" else None,
  "mobile_gi_fallback": is_mobile,
 }
