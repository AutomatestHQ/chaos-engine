"""TinyASR transducer, SPDX firewall, TZF header, and hybrid routing governor."""
from __future__ import annotations
import math, re
from typing import Any

DEFAULT_BIAS_SCORE = 2.2
MAX_BIAS_SCORE = 3.5
MAX_BEAM_SIZE = 8
MIN_TRAILING_SILENCE_SAMPLES = 12800  # 0.80 s at 16000 Hz
REQUIRED_SAMPLE_RATE_HZ = 16000
REQUIRED_QUANT_SPEC = "all=4g64,join=8,dec=8,embed=8"
MAX_VRAM_MIB = 4740
DEFAULT_WHISPER_VRAM_MIB = 1450
MIN_DEREVERB_FREE_SNR_DB = 18.0
MIN_CODE_SWITCH_RATIO = 0.05

_SHA40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_TRAILING_SYNTHETIC_ELLIPSIS_RE = re.compile(r"\.\.\.\s*$")
_UZBEK_TOKEN_RE = re.compile(r"(?:^|[^a-z0-9])uz(?:[^a-z0-9]|$)")
ALLOWED_APACHE_REPOS = frozenset({"dkaraush/tinyasr", "telegrammessenger/tinyasr", "litert-community/tinyasr"})
BLOCKED_GPL_REPOS = frozenset({"aminghaseminia/telegram-offline-asr-tinyasr", "ampl0/tinyasr"})
SUPPORTED_TZF_MAGIC = {b"TZF2": "Zipformer v9a TDT/LSTM", b"TZF7": "Zapformer v10 c6"}
MANDATORY_COMMERCIAL_NOTICES = ("Apache-2.0 (TinyASR)", "MIT (Silero VAD)", "CC-BY-3.0 (YODAS v3 / ESPnet)")
_PRE_RELICENSE_MARKERS = ("pre-ded454f", "pre_ded454f", "pre-relicense", "pre_relicense")

def _is_finite_real(value: Any) -> bool:
 return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

def check_tinyasr_spdx_and_firewall(repo_slug: str, commit_sha: str, path_hint: str = "") -> dict[str, Any]:
 """Validate repository SPDX allowlist, 40-hex pinning, and GPL firewall."""
 normalized_repo = (repo_slug or "").strip().lower()
 normalized_sha = (commit_sha or "").strip()
 normalized_hint = (path_hint or "").strip().replace("\\", "/").lower()
 if not _SHA40_RE.fullmatch(normalized_sha):
  return {"allowed": False, "reason_code": "UNPINNED_MUTABLE_REF_BLOCKED", "repo_slug": repo_slug, "commit_sha": commit_sha, "license": None, "notices": []}
 sha_lc = normalized_sha.lower()
 if normalized_repo in BLOCKED_GPL_REPOS or any(m in normalized_hint for m in _PRE_RELICENSE_MARKERS):
  return {"allowed": False, "reason_code": "PRE_RELICENSE_GPL_SNAPSHOT_BLOCKED", "repo_slug": repo_slug, "commit_sha": sha_lc, "license": "GPL-BLOCKED", "notices": []}
 if normalized_repo not in ALLOWED_APACHE_REPOS:
  return {"allowed": False, "reason_code": "UNAPPROVED_REPO_BLOCKED", "repo_slug": repo_slug, "commit_sha": sha_lc, "license": None, "notices": []}
 if "license-exception.md" in normalized_hint:
  return {"allowed": False, "reason_code": "ORPHANED_GPL_EXCEPTION_FILE_BLOCKED", "repo_slug": repo_slug, "commit_sha": sha_lc, "license": "Apache-2.0", "notices": []}
 notices = list(MANDATORY_COMMERCIAL_NOTICES)
 if _UZBEK_TOKEN_RE.search(normalized_hint):
  notices.append("kotib.ai (Uzbek pack)")
 return {"allowed": True, "reason_code": "ALLOW_APACHE2_PINNED", "repo_slug": repo_slug, "commit_sha": sha_lc, "license": "Apache-2.0", "notices": notices}

def validate_tzf_pack_header_and_quant_spec(magic_bytes: bytes, quant_spec: str, beam_size: int, bias_score: float) -> dict[str, Any]:
 """Validate TZF pack magic bytes, INT4/INT8 QAT spec, beam size, and bias score."""
 if magic_bytes not in SUPPORTED_TZF_MAGIC:
  return {"valid": False, "reason_code": "UNSUPPORTED_TZF_MAGIC", "magic": magic_bytes, "architecture": None}
 if quant_spec != REQUIRED_QUANT_SPEC:
  return {"valid": False, "reason_code": "INVALID_QUANT_SPEC", "magic": magic_bytes, "quant_spec": quant_spec}
 if not isinstance(beam_size, int) or isinstance(beam_size, bool):
  return {"valid": False, "reason_code": "INVALID_BEAM_SIZE", "beam_size": beam_size}
 if beam_size < 1 or beam_size > MAX_BEAM_SIZE:
  return {"valid": False, "reason_code": "BEAM_SIZE_OUT_OF_RANGE", "beam_size": beam_size, "detail": "beam_size must be in [1, 8]; beam=16 degrades ar-EG WER 16.88% -> 17.32%"}
 if not _is_finite_real(bias_score):
  return {"valid": False, "reason_code": "INVALID_BIAS_SCORE", "bias_score": bias_score}
 if bias_score >= 5.0:
  return {"valid": False, "reason_code": "BIAS_SCORE_HALLUCINATION_RISK", "bias_score": float(bias_score), "default_bias_score": DEFAULT_BIAS_SCORE}
 if bias_score <= 0.0 or bias_score > MAX_BIAS_SCORE:
  return {"valid": False, "reason_code": "BIAS_SCORE_OUT_OF_RANGE", "bias_score": float(bias_score), "default_bias_score": DEFAULT_BIAS_SCORE}
 return {"valid": True, "reason_code": "VALID_TZF_PACK_SPEC", "magic": magic_bytes, "architecture": SUPPORTED_TZF_MAGIC[magic_bytes], "quant_spec": quant_spec, "beam_size": beam_size, "bias_score": float(bias_score), "default_bias_score": DEFAULT_BIAS_SCORE}

def plan_trailing_silence_and_eou_normalization(sample_rate_hz: int, trailing_zero_samples: int, transcript: str, eou_prob: float | None, bounded_clip: bool = True) -> dict[str, Any]:
 """Compute trailing silence padding floor and normalize TinyASR EOU output."""
 if not isinstance(sample_rate_hz, int) or isinstance(sample_rate_hz, bool) or sample_rate_hz != REQUIRED_SAMPLE_RATE_HZ:
  raise ValueError(f"sample_rate_hz must be {REQUIRED_SAMPLE_RATE_HZ}, got {sample_rate_hz}")
 if not isinstance(trailing_zero_samples, int) or isinstance(trailing_zero_samples, bool):
  raise ValueError(f"trailing_zero_samples must be an int, got {trailing_zero_samples!r}")
 if eou_prob is not None and (not _is_finite_real(eou_prob) or eou_prob < 0.0 or eou_prob > 1.0):
  raise ValueError(f"eou_prob must be in [0.0, 1.0] or None, got {eou_prob!r}")
 existing_zeros = max(0, trailing_zero_samples)
 pad_samples_needed = max(0, MIN_TRAILING_SILENCE_SAMPLES - existing_zeros)
 total_trailing_samples = existing_zeros + pad_samples_needed
 eou_state = "SILENCE_1600MS_FALLBACK" if eou_prob is None else ("COMMITTED_TURN" if eou_prob > 0.5 else "OPEN_TURN")
 stripped_ellipsis = False
 normalized_transcript = transcript
 if bounded_clip and eou_prob is not None and eou_prob <= 0.5 and _TRAILING_SYNTHETIC_ELLIPSIS_RE.search(transcript):
  normalized_transcript = _TRAILING_SYNTHETIC_ELLIPSIS_RE.sub("", transcript).rstrip()
  stripped_ellipsis = True
 return {"sample_rate_hz": sample_rate_hz, "existing_trailing_zero_samples": existing_zeros, "pad_samples_needed": pad_samples_needed, "total_trailing_zero_samples": total_trailing_samples, "total_trailing_silence_sec": total_trailing_samples / float(sample_rate_hz), "eou_state": eou_state, "eou_prob": eou_prob, "bounded_clip": bounded_clip, "stripped_synthetic_ellipsis": stripped_ellipsis, "normalized_transcript": normalized_transcript}

def route_dual_pass_hybrid_asr(lang_tag: str, code_switch_ratio: float, snr_db: float, current_vram_mib: int, whisper_vram_mib: int = DEFAULT_WHISPER_VRAM_MIB, cloud_cpu_failover: bool = False) -> dict[str, Any]:
 """Select TinyASR CPU-only or dual-pass hybrid routing under ROG VRAM cap."""
 snr_finite = _is_finite_real(snr_db)
 requires_upstream_dereverb = (not snr_finite) or (snr_db < MIN_DEREVERB_FREE_SNR_DB)
 valid_vram = isinstance(current_vram_mib, int) and not isinstance(current_vram_mib, bool) and isinstance(whisper_vram_mib, int) and not isinstance(whisper_vram_mib, bool) and current_vram_mib >= 0 and whisper_vram_mib >= 0
 projected_vram_mib = current_vram_mib + whisper_vram_mib if valid_vram else MAX_VRAM_MIB + 1
 vram_headroom_ok = valid_vram and (projected_vram_mib <= MAX_VRAM_MIB)
 valid_ratio = _is_finite_real(code_switch_ratio) and (0.0 <= float(code_switch_ratio) <= 1.0)
 mode = "TINYASR_CPU_ONLY" if (cloud_cpu_failover or not valid_ratio or float(code_switch_ratio) < MIN_CODE_SWITCH_RATIO or not vram_headroom_ok) else "HYBRID_TINYASR_STAGE0_PLUS_WHISPER_SPANS"
 return {"lang_tag": lang_tag, "mode": mode, "requires_upstream_dereverb": requires_upstream_dereverb, "projected_vram_mib": projected_vram_mib, "max_vram_mib": MAX_VRAM_MIB, "vram_headroom_ok": vram_headroom_ok, "code_switch_ratio": float(code_switch_ratio) if _is_finite_real(code_switch_ratio) else 0.0, "cloud_cpu_failover": cloud_cpu_failover}
