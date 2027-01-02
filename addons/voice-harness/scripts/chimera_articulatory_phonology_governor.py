#!/usr/bin/env python3
"""Clean-room Chimera articulatory phonology & SPDX/VST firewall governor."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Any
import unicodedata

ALLOWED_SPDX = frozenset({"MIT", "Apache-2.0", "CC0-1.0", "BSD-3-Clause"})
_ALLOWED_SPDX_UPPER = frozenset(s.upper() for s in ALLOWED_SPDX)
_SPDX_SPLIT_RE = re.compile(r"\s+(?:AND|OR|WITH)\s+|[()]", re.IGNORECASE)

PHARYNGEALS = frozenset({"ħ", "ʕ", "ḥ", "H", "3"})
_PHARYNGEALS_IPA = frozenset({"ħ", "ʕ", "ḥ"})
UVULARS = frozenset({"q", "χ", "ʁ", "x", "gh"})
_UVULARS_IPA = frozenset({"χ", "ʁ"})
_ARABIZI_DIGITS = frozenset("2356789")
_ARABIZI_ONSET_CODA_CUES = frozenset({"3", "H", "ħ", "ʕ", "ḥ", "q", "gh", "χ", "ʁ"})
EMPHATICS = frozenset({"sˤ", "dˤ", "tˤ", "ðˤ", "ص", "ض", "ط", "ظ"})
INTERDENTALS = frozenset({"θ", "ð", "ðˤ", "ث", "ذ", "ظ"})
SHADDA_MARK = "ّ"
RISING_MEDIALS = frozenset({"j", "w", "ي", "و", "y"})


def _is_strict_num(val: object) -> bool:
    return type(val) in (int, float) and math.isfinite(float(val))


def _spdx_allowed(spdx_id: object) -> bool:
    if not isinstance(spdx_id, str) or not spdx_id.strip():
        return False
    if any(unicodedata.category(ch) in {"Cc", "Cf", "Mn"} for ch in spdx_id):
        return False
    norm = unicodedata.normalize("NFKC", spdx_id).strip()
    if norm != spdx_id.strip():
        return False
    tokens = [t.strip() for t in _SPDX_SPLIT_RE.split(norm) if t.strip()]
    if not tokens:
        return False
    return all(not t.upper().startswith("LICENSEREF-") and t.upper() in _ALLOWED_SPDX_UPPER for t in tokens)


@dataclass(frozen=True)
class FirewallVerdict:
    allowed: bool
    reasons: tuple[str, ...]


def verify_chimera_spdx_and_vst_firewall(
    spdx_id: str,
    *,
    nih_plug_default_features: bool = False,
    uses_vst3_sys: bool = False,
    is_copyrighted_cover_melody: bool = False,
    target_use: str = "articulatory_prior",
    tsp_jnd_cost: float = 0.0,
) -> FirewallVerdict:
    reasons: list[str] = []
    if not _spdx_allowed(spdx_id):
        reasons.append(f"disallowed_spdx:{spdx_id}")
    if nih_plug_default_features or uses_vst3_sys:
        reasons.append("gpl3_vst3_sys_blocked")
    if is_copyrighted_cover_melody:
        reasons.append("copyrighted_cover_melody_blocked")
    if not isinstance(target_use, str) or any(unicodedata.category(ch) in {"Cc", "Cf", "Mn"} for ch in target_use):
        reasons.append("invalid_target_use")
        norm_target = ""
    else:
        norm_target = unicodedata.normalize("NFKC", target_use).strip().lower()
    if not _is_strict_num(tsp_jnd_cost) or float(tsp_jnd_cost) < 0.0:
        reasons.append("invalid_tsp_jnd_cost")
    elif norm_target == "voice_p_clone" and float(tsp_jnd_cost) > 0.50:
        reasons.append(f"raw_fdtd_voice_p_clone_blocked:jnd={float(tsp_jnd_cost):.3f}")
    return FirewallVerdict(allowed=not reasons, reasons=tuple(reasons))


def _is_latin_tech_token(tok: str) -> bool:
    return any("a" <= ch.lower() <= "z" for ch in tok) and not any("؀" <= ch <= "ۿ" for ch in tok)


def _apply_egyptian_epenthesis(onset: str) -> str:
    # Egyptian Arabic CCC -> CCeC cluster break (clean-room rule)
    consonants = [ch for ch in onset if ch not in "aeiouAEIOU"]
    if len(consonants) == 3 and len(onset) == 3:
        return f"{onset[0]}{onset[1]}e{onset[2]}"
    return onset


def compile_bilingual_syllable_ir(
    tokens: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Extend frozen JSON Syllable IR to Egyptian/MSA Arabic + inline Latin EN tokens."""
    ir: list[dict[str, Any]] = []
    for tok in tokens:
        text = str(tok.get("text", ""))
        raw_lang = str(tok.get("lang", "arz"))
        onset = str(tok.get("onset", ""))
        nucleus = str(tok.get("nucleus", ""))
        coda = str(tok.get("coda", ""))
        has_arabizi_cue = (
            raw_lang in ("arz", "ar")
            and (
                any(ch in _ARABIZI_DIGITS for ch in text)
                or any(c in onset or c in coda for c in (_ARABIZI_ONSET_CODA_CUES | EMPHATICS | INTERDENTALS))
            )
        )
        lang = "en" if (raw_lang == "en" or (not has_arabizi_cue and _is_latin_tech_token(text) and (len(text) >= 4 or any(c.isupper() for c in text)))) else raw_lang
        word_end = bool(tok.get("word_end", False))
        phrase_end = bool(tok.get("phrase_end", False))

        if lang in ("arz", "ar"):
            onset = _apply_egyptian_epenthesis(onset)

        ph_set = PHARYNGEALS if lang in ("arz", "ar") else _PHARYNGEALS_IPA
        uv_set = UVULARS if lang in ("arz", "ar") else _UVULARS_IPA
        has_pharyngeal = any(p in text or p in onset or p in coda for p in ph_set)
        has_uvular = any(u in text or u in onset or u in coda for u in uv_set)
        has_emphatic = any(e in text or e in onset or e in coda for e in EMPHATICS)
        has_interdental = any(i in text or i in onset or i in coda for i in INTERDENTALS)
        has_shadda = (SHADDA_MARK in text) or bool(tok.get("shadda", False))

        f1_shift_hz = 175.0 if has_pharyngeal else 0.0
        f2_target_hz = 1100.0 if has_emphatic else None
        anti_rounding_lock = has_emphatic
        geminate_hold_mult = 1.8 if has_shadda else 1.0

        ir.append({
            "text": text,
            "lang": lang,
            "onset": onset,
            "nucleus": nucleus,
            "coda": coda,
            "word_end": word_end,
            "phrase_end": phrase_end,
            "f1_shift_hz": f1_shift_hz,
            "f2_target_hz": f2_target_hz,
            "uvular_backing": has_uvular,
            "interdental": has_interdental,
            "anti_rounding_lock": anti_rounding_lock,
            "geminate_hold_mult": geminate_hold_mult,
        })
    return ir


def plan_pre_beat_consonant_lead(
    syllable_ir: list[dict[str, Any]],
    beat_times_ms: list[float],
    *,
    consonant_lead_ms: float = 80.0,
    glide_lead_ms: float = 50.0,
) -> list[dict[str, Any]]:
    """Schedule onset consonants before musical/prosodic beat and rising medials as 50 ms glides."""
    if not _is_strict_num(consonant_lead_ms) or float(consonant_lead_ms) < 0.0:
        raise ValueError("consonant_lead_ms must be non-negative finite")
    if not _is_strict_num(glide_lead_ms) or float(glide_lead_ms) < 0.0:
        raise ValueError("glide_lead_ms must be non-negative finite")
    events: list[dict[str, Any]] = []
    for idx, syl in enumerate(syllable_ir):
        raw_beat = beat_times_ms[idx] if idx < len(beat_times_ms) else float(idx * 500.0)
        if not _is_strict_num(raw_beat) or float(raw_beat) < 0.0:
            raise ValueError(f"beat_times_ms[{idx}] must be non-negative finite")
        beat_ms = float(raw_beat)
        onset = str(syl.get("onset", ""))
        has_rising_medial = any(ch in RISING_MEDIALS for ch in onset)
        onset_start_ms = max(0.0, beat_ms - float(consonant_lead_ms)) if onset else beat_ms
        glide_start_ms = max(0.0, beat_ms - float(glide_lead_ms)) if has_rising_medial else None
        events.append({
            "text": syl["text"],
            "beat_ms": beat_ms,
            "onset_start_ms": onset_start_ms,
            "glide_start_ms": glide_start_ms,
            "geminate_hold_mult": syl.get("geminate_hold_mult", 1.0),
        })
    return events


def compute_rate_invariant_frication_gain(sample_rate_hz: float, reference_hz: float = 96000.0) -> float:
    """Fix Chimera sqrt(96000/fs) noise inflation bug to rate-invariant sqrt(fs/96000)."""
    if not _is_strict_num(sample_rate_hz) or not _is_strict_num(reference_hz):
        raise ValueError("sample_rate_hz and reference_hz must be finite numbers")
    if float(sample_rate_hz) <= 0.0 or float(reference_hz) <= 0.0:
        raise ValueError("sample_rate_hz and reference_hz must be positive")
    return math.sqrt(float(sample_rate_hz) / float(reference_hz))
