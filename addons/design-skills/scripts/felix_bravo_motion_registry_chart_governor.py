"""Clean-room Felix-Bravo motion, UI registry, chart a11y, and agent UI governor.

Contract: fbm-ce-v1.
Zero third-party dependencies (+0 B L1). No upstream code copied.
1-space indentation matches AutomatestHQ/chaos-engine repository convention.
"""
from __future__ import annotations
import math
import re
from typing import Any

CONTRACT_ID = "fbm-ce-v1"
PRIMITIVE_IDS = ("FB01", "FB02", "FB03", "FB04", "FB05", "FB06", "FB07", "FB08")

_HEX_64_RE = re.compile(r"^[0-9a-f]{64}$")
_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
_PER_CHAR_SPAN_RE = re.compile(
 r"<(?:span|i|b|em)\b[^>]{0,200}>[^<][\u064B-\u065F\u0670]{0,3}</(?:span|i|b|em)>",
 re.IGNORECASE,
)
_INJECTION_RE = re.compile(
 r"(ignore\s+(?:all\s+)?previous\s+instructions|system\s+prompt|override\s+policy|exfiltrate)",
 re.IGNORECASE,
)
_DANGEROUS_JS_RE = re.compile(
 r"(\binnerHTML\b|\beval\s*\(|(?:\bnew\s+)?\bFunction\s*\()",
)
_RAW_RAF_RE = re.compile(r"\b(?:requestAnimationFrame|Date\.now|performance\.now)\s*\(")
_FOCUSABLE_CLONE_RE = re.compile(
 r"(<a\s+[^>]{0,200}href=|<button\b|<input\b|<select\b|<textarea\b|\btabindex\s*=)",
 re.IGNORECASE,
)
_DUP_ID_RE = re.compile(r'\bid\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)
_INVISIBLE_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")

_BLOCKED_PACKAGES = (
 "motion+",
 "motion-plus",
 "motion.dev/plus",
 "kokonut ui pro",
 "kokonut-ui-pro",
 "kokonutui.pro",
 "bklit/studio",
 "bklit-studio",
 "packages/studio",
 "license-studio",
 "manus.im",
)
_ALLOWED_PERMISSIVE_SPDX = frozenset({"MIT", "APACHE-2.0", "BSD-2-CLAUSE", "BSD-3-CLAUSE", "ISC"})
_NON_EXEMPTABLE_FINDINGS = frozenset({
 "FB05_DANGEROUS_DYNAMIC_JS_BLOCKED",
 "FB05_PROMPT_INJECTION_DETECTED",
})
_FALSEY_STRINGS = frozenset({"", "0", "false", "no", "off"})

def _is_hazard_true(val: Any) -> bool:
 if val is None or val is False:
  return False
 if isinstance(val, str):
  return val.strip().lower() not in _FALSEY_STRINGS
 if isinstance(val, (int, float)):
  return val != 0
 return bool(val)

def _finite_float(val: Any) -> float | None:
 if isinstance(val, bool) or not isinstance(val, (int, float)):
  return None
 out = float(val)
 return out if math.isfinite(out) else None

def solve_spring_displacement(
 t_sec: float,
 mass: float = 1.0,
 stiffness: float = 100.0,
 damping: float = 10.0,
 velocity: float = 0.0,
) -> float:
 """Closed-form 3-branch damped harmonic oscillator displacement from target (0.0).

 Starts at initial displacement x0 = 1.0 with initial velocity v0 = velocity.
 Returns remaining displacement toward equilibrium 0.0 at time t_sec >= 0.
 """
 for name, raw in (("t_sec", t_sec), ("mass", mass), ("stiffness", stiffness), ("damping", damping), ("velocity", velocity)):
  if _finite_float(raw) is None:
   raise ValueError(f"{name} must be a finite number")
 if mass <= 0.0 or stiffness <= 0.0 or damping < 0.0:
  raise ValueError("mass and stiffness must be > 0 and damping must be >= 0")
 if t_sec < 0.0:
  raise ValueError("t_sec must be >= 0")
 sqrt_s = math.sqrt(stiffness)
 sqrt_m = math.sqrt(mass)
 if sqrt_m <= 0.0 or sqrt_s <= 0.0:
  raise ValueError("spring sqrt parameters underflowed")
 omega_n = sqrt_s / sqrt_m
 denom = 2.0 * sqrt_s * sqrt_m
 if not (math.isfinite(omega_n) and omega_n > 0.0 and math.isfinite(denom) and denom > 0.0):
  raise ValueError("spring natural frequency or damping denominator out of finite range")
 zeta = damping / denom
 if not math.isfinite(zeta):
  raise ValueError("spring damping ratio overflowed")
 x0 = 1.0
 v0 = velocity
 if math.isclose(zeta, 1.0, rel_tol=1e-9, abs_tol=1e-9):
  lin = x0 + (v0 + omega_n * x0) * t_sec
  exp_term = math.exp(-omega_n * t_sec)
  res = lin * exp_term
  if not (math.isfinite(lin) and math.isfinite(exp_term) and math.isfinite(res)):
   raise ValueError("critically damped spring displacement overflowed")
  return res
 if zeta < 1.0:
  omega_d = omega_n * math.sqrt(1.0 - zeta * zeta)
  if not (math.isfinite(omega_d) and omega_d > 0.0):
   raise ValueError("underdamped spring frequency out of finite range")
  phase = omega_d * t_sec
  decay = math.exp(-zeta * omega_n * t_sec)
  a_coeff = x0
  b_coeff = (v0 + zeta * omega_n * x0) / omega_d
  if not (math.isfinite(phase) and math.isfinite(decay) and math.isfinite(b_coeff)):
   raise ValueError("underdamped spring intermediate overflowed")
  res = decay * (a_coeff * math.cos(phase) + b_coeff * math.sin(phase))
  if not math.isfinite(res):
   raise ValueError("spring displacement overflowed to non-finite value")
  return res
 s_root = math.sqrt((zeta - 1.0) * (zeta + 1.0)) if zeta < 1e150 else zeta
 zeta_plus = zeta + s_root
 if not (math.isfinite(zeta_plus) and zeta_plus > 0.0):
  raise ValueError("overdamped damping factor out of finite range")
 r1 = -omega_n / zeta_plus
 r2 = -omega_n * zeta_plus
 if not math.isfinite(r1):
  raise ValueError("overdamped root r1 out of finite range")
 if not math.isfinite(r2) or r1 == r2:
  res = x0 * math.exp(r1 * t_sec)
 else:
  c1 = (v0 - r2 * x0) / (r1 - r2)
  c2 = x0 - c1
  t1 = c1 * math.exp(r1 * t_sec)
  t2 = c2 * math.exp(r2 * t_sec)
  if not (math.isfinite(c1) and math.isfinite(c2) and math.isfinite(t1) and math.isfinite(t2)):
   raise ValueError("overdamped spring term overflowed")
  res = t1 + t2
 if not math.isfinite(res):
  raise ValueError("spring displacement overflowed to non-finite value")
 return res

def sample_css_linear_easing(
 steps: int = 16,
 mass: float = 1.0,
 stiffness: float = 100.0,
 damping: float = 10.0,
 duration_sec: float = 0.8,
) -> list[float]:
 """Sample normalized spring progress (1 - displacement) for CSS linear(...) easing."""
 if isinstance(steps, bool) or not isinstance(steps, int) or steps < 2:
  raise ValueError("steps must be an integer >= 2")
 if _finite_float(duration_sec) is None or duration_sec <= 0.0:
  raise ValueError("duration_sec must be finite and > 0")
 samples: list[float] = []
 for i in range(steps + 1):
  t = duration_sec * (i / steps)
  disp = solve_spring_displacement(t, mass=mass, stiffness=stiffness, damping=damping, velocity=0.0)
  samples.append(round(1.0 - disp, 6))
 return samples

def compute_rubber_band_offset(
 delta_px: float,
 friction: float = 0.8,
 speed: float = 1.0,
) -> float:
 """Tactile monotonic rubber-band drag displacement resistant to overshoot."""
 if _finite_float(delta_px) is None or _finite_float(friction) is None or _finite_float(speed) is None:
  raise ValueError("rubber-band parameters must be finite numbers")
 if friction <= 0.0 or friction >= 1.0:
  raise ValueError("friction must be in (0, 1)")
 if speed <= 0.0:
  raise ValueError("speed must be > 0")
 sign = 1.0 if delta_px >= 0.0 else -1.0
 mag = abs(delta_px)
 if mag == 0.0:
  return 0.0
 scale = (1.0 - friction) * speed
 res = sign * scale / ((1.0 / mag) + 0.015)
 if not math.isfinite(res):
  raise ValueError("rubber-band offset overflowed to non-finite value")
 return res

def _check_fb01(spec: dict[str, Any]) -> list[str]:
 findings: list[str] = []
 source = str(spec.get("source_code", ""))
 deterministic = spec.get("deterministic_mode", True) is not False
 if deterministic and _RAW_RAF_RE.search(source):
  findings.append("FB01_RAW_RAF_IN_DETERMINISTIC_MODE")
 mass = _finite_float(spec.get("mass", 1.0))
 stiffness = _finite_float(spec.get("stiffness", 100.0))
 damping = _finite_float(spec.get("damping", 10.0))
 if mass is None or stiffness is None or damping is None:
  findings.append("FB01_INVALID_SPRING_PARAMETERS")
 else:
  try:
   val = solve_spring_displacement(0.25, mass=mass, stiffness=stiffness, damping=damping)
   if not math.isfinite(val):
    findings.append("FB01_NON_FINITE_SPRING_OUTPUT")
  except ValueError:
   findings.append("FB01_INVALID_SPRING_PARAMETERS")
 if spec.get("has_css_linear_fallback", True) is not True:
  findings.append("FB01_MISSING_CSS_LINEAR_EASING")
 return findings

def _check_fb02(spec: dict[str, Any]) -> list[str]:
 findings: list[str] = []
 if spec.get("has_single_pointer_fallback", False) is not True:
  findings.append("FB02_MISSING_SC257_SINGLE_POINTER_FALLBACK")
 if spec.get("has_keyboard_fallback", False) is not True:
  findings.append("FB02_MISSING_SC257_KEYBOARD_FALLBACK")
 is_touch = _is_hazard_true(spec.get("is_touch_target", False))
 min_target = 44.0 if is_touch else 24.0
 target_px = _finite_float(spec.get("target_size_px", 0.0))
 if target_px is None or target_px < min_target:
  findings.append(f"FB02_SC258_TARGET_BELOW_{int(min_target)}PX")
 if spec.get("uses_pointer_events", False) is not True:
  findings.append("FB02_MISSING_POINTERDOWN_PARITY")
 return findings

def _check_fb03(spec: dict[str, Any]) -> list[str]:
 findings: list[str] = []
 cls_score = _finite_float(spec.get("cls_score", 0.0))
 if cls_score is None or cls_score != 0.0:
  findings.append("FB03_NON_ZERO_CLS")
 if spec.get("has_reduced_motion_media_query", False) is not True:
  findings.append("FB03_MISSING_PREFERS_REDUCED_MOTION")
 rm_jump = _finite_float(spec.get("reduced_motion_jump_px", 0.0))
 if rm_jump is None or rm_jump != 0.0:
  findings.append("FB03_REDUCED_MOTION_JUMP_NON_ZERO")
 rm_opacity_ms = _finite_float(spec.get("reduced_motion_opacity_ms", 0.0))
 if rm_opacity_ms is None or rm_opacity_ms < 0.0 or rm_opacity_ms > 120.0:
  findings.append("FB03_REDUCED_MOTION_OPACITY_EXCEEDS_120MS")
 if _is_hazard_true(spec.get("uses_physical_left_right", False)) or spec.get("uses_logical_inset_inline", True) is not True:
  findings.append("FB03_UNSAFE_PHYSICAL_DIRECTION_PROPERTY")
 return findings

def _check_fb04(spec: dict[str, Any]) -> list[str]:
 findings: list[str] = []
 text = str(spec.get("text", ""))
 html = str(spec.get("html_markup", ""))
 sr_mirror = str(spec.get("sr_only_mirror", ""))
 has_arabic = bool(_ARABIC_RE.search(text)) or bool(_ARABIC_RE.search(html))
 if has_arabic:
  if spec.get("uses_intl_segmenter_locale", False) is not True:
   findings.append("FB04_ARABIC_MISSING_INTL_SEGMENTER_LOCALE")
  if _PER_CHAR_SPAN_RE.search(html) or _is_hazard_true(spec.get("splits_arabic_per_char", False)):
   findings.append("FB04_ARABIC_PER_CHAR_SPAN_BANNED")
 if sr_mirror:
  if _FOCUSABLE_CLONE_RE.search(sr_mirror):
   findings.append("FB04_SR_ONLY_FOCUSABLE_CLONE_BANNED")
  main_ids = set(_DUP_ID_RE.findall(html))
  mirror_ids = set(_DUP_ID_RE.findall(sr_mirror))
  if main_ids.intersection(mirror_ids):
   findings.append("FB04_SR_ONLY_DUPLICATE_ID")
 if spec.get("awaits_fonts_ready", False) is not True:
  findings.append("FB04_MISSING_FONTS_READY_BARRIER")
 return findings

def _check_fb05(spec: dict[str, Any]) -> list[str]:
 findings: list[str] = []
 manifest_sha = str(spec.get("manifest_sha256", "")).strip().lower()
 if not _HEX_64_RE.match(manifest_sha):
  findings.append("FB05_UNPINNED_COMPONENT_MANIFEST_SHA256")
 if _is_hazard_true(spec.get("remote_unpinned_shadcn_json", False)):
  findings.append("FB05_UNPINNED_REMOTE_SHADCN_JSON_BLOCKED")
 payload = _INVISIBLE_RE.sub("", str(spec.get("component_source", "")))
 if _DANGEROUS_JS_RE.search(payload):
  findings.append("FB05_DANGEROUS_DYNAMIC_JS_BLOCKED")
 if _INJECTION_RE.search(payload):
  findings.append("FB05_PROMPT_INJECTION_DETECTED")
 mcp_url = str(spec.get("mcp_url", "")).strip().lower()
 if mcp_url and spec.get("mcp_url_verified", False) is not True:
  findings.append("FB05_UNVERIFIED_THIRD_PARTY_MCP_URL")
 return findings

def _check_fb06(spec: dict[str, Any]) -> list[str]:
 findings: list[str] = []
 steps_sha = str(spec.get("steps_sha256", "")).strip().lower()
 digest_sha = str(spec.get("plan_digest_sha256", "")).strip().lower()
 if not _HEX_64_RE.match(steps_sha) or not _HEX_64_RE.match(digest_sha):
  findings.append("FB06_MISSING_LEASE_CRYPTO_BINDING")
 max_approvals = spec.get("max_approvals", 0)
 if isinstance(max_approvals, bool) or not isinstance(max_approvals, int) or max_approvals != 1:
  findings.append("FB06_MAX_APPROVALS_MUST_BE_1")
 mid_prompts = spec.get("mid_run_prompts", 0)
 if isinstance(mid_prompts, bool) or not isinstance(mid_prompts, int) or mid_prompts != 0:
  findings.append("FB06_MID_RUN_PROMPTS_MUST_BE_0")
 if spec.get("has_enter_space_parity", False) is not True:
  findings.append("FB06_MISSING_KEYBOARD_ENTER_SPACE_PARITY")
 return findings

def _check_fb07(spec: dict[str, Any]) -> list[str]:
 findings: list[str] = []
 if spec.get("uses_tabular_nums", False) is not True:
  findings.append("FB07_MISSING_TABULAR_NUMS")
 text_contrast = _finite_float(spec.get("text_contrast_ratio", 0.0))
 stroke_contrast = _finite_float(spec.get("series_stroke_contrast_ratio", 0.0))
 if text_contrast is None or text_contrast < 4.5:
  findings.append("FB07_TEXT_CONTRAST_BELOW_4_5")
 if stroke_contrast is None or stroke_contrast < 3.0:
  findings.append("FB07_SERIES_CONTRAST_BELOW_3_0")
 if spec.get("has_sr_only_data_table", False) is not True:
  findings.append("FB07_MISSING_SR_ONLY_DATA_TABLE")
 if spec.get("no_new_numbers_verified", False) is not True:
  findings.append("FB07_NO_NEW_NUMBERS_INTEGRITY_FAILED")
 return findings

def _check_fb08(spec: dict[str, Any]) -> list[str]:
 findings: list[str] = []
 raw_deps = spec.get("dependencies", [])
 if raw_deps is None:
  deps: list[str] = []
 elif isinstance(raw_deps, str):
  deps = [" ".join(raw_deps.lower().split())]
 elif isinstance(raw_deps, (list, tuple, set, frozenset)):
  deps = [" ".join(str(d).lower().split()) for d in raw_deps]
 else:
  findings.append("FB08_INVALID_DEPENDENCIES_TYPE")
  deps = []
 for dep in deps:
  for blocked in _BLOCKED_PACKAGES:
   if blocked in dep:
    findings.append(f"FB08_BLOCKED_PROPRIETARY_DEP:{blocked}")
 lic = " ".join(str(spec.get("license_spdx", "")).strip().upper().split())
 if lic not in _ALLOWED_PERMISSIVE_SPDX:
  findings.append(f"FB08_BLOCKED_LICENSE:{lic or 'EMPTY'}")
 if _is_hazard_true(spec.get("unleased_agent_mutation", False)):
  findings.append("FB08_UNLEASED_AGENT_MUTATION_BLOCKED")
 return findings

def evaluate_fbm(payload: dict[str, Any]) -> dict[str, Any]:
 """Evaluate all eight primitives FB01..FB08 under contract fbm-ce-v1."""
 root = payload if isinstance(payload, dict) else {}
 def _sec(key: str) -> dict[str, Any]:
  val = root.get(key)
  return val if isinstance(val, dict) else {}
 checks = {
  "FB01": _check_fb01(_sec("FB01")),
  "FB02": _check_fb02(_sec("FB02")),
  "FB03": _check_fb03(_sec("FB03")),
  "FB04": _check_fb04(_sec("FB04")),
  "FB05": _check_fb05(_sec("FB05")),
  "FB06": _check_fb06(_sec("FB06")),
  "FB07": _check_fb07(_sec("FB07")),
  "FB08": _check_fb08(_sec("FB08")),
 }
 all_findings = [item for code in PRIMITIVE_IDS for item in checks[code]]
 return {
  "contract": CONTRACT_ID,
  "ok": len(all_findings) == 0,
  "primitives": checks,
  "findings": all_findings,
  "exempted": [],
 }

def evaluate_fbm_with_exemptions(
 payload: dict[str, Any],
 exemptions: dict[str, str],
) -> dict[str, Any]:
 """Evaluate FB01..FB08 while auditing explicit non-empty finding exemptions."""
 base = evaluate_fbm(payload)
 remaining: list[str] = []
 applied: list[dict[str, str]] = []
 for finding in base["findings"]:
  non_exemptable = finding in _NON_EXEMPTABLE_FINDINGS or finding.startswith("FB08_")
  raw_reason = exemptions.get(finding)
  reason = raw_reason.strip() if isinstance(raw_reason, str) else ""
  if reason and not non_exemptable:
   applied.append({"finding": finding, "reason": reason})
  else:
   remaining.append(finding)
 return {
  "contract": CONTRACT_ID,
  "ok": len(remaining) == 0,
  "primitives": base["primitives"],
  "findings": remaining,
  "exempted": applied,
 }
