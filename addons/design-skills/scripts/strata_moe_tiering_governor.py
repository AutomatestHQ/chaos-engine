"""Clean-room 3-tier MoE residency governor (Caliber v2.1, +0 deps)."""
from __future__ import annotations
from dataclasses import dataclass
from math import isfinite

ROG_VRAM_CAP_MIB = 4740
EARLYOOM_HEADROOM_GIB = 4.0
GOLDEN36_KLD_MAX = 0.05
GOLDEN36_FLIP_MAX = 0.001
ALLOWED_LICENSES = frozenset({"apache-2.0", "mit"})
BLOCKED_MODELS = frozenset({
  "mistralai/nemochonk-nano-95b-a7b-preview",
  "liquidai/lfm2.5-24b-a2b",
  "rustingstudio/rustingstrata",
  "tencent/hy4.1-flash",
})

@dataclass(frozen=True)
class TierPlan:
  ok: bool
  vram_mib: int
  ram_gib: float
  nvme_ple_gb: float
  reasoning_effort: str
  preserve_thinking: bool
  arena_mmap_readonly: bool
  reasons: tuple[str, ...]

def _fnum(v: object) -> bool:
  return not isinstance(v, bool) and isinstance(v, (int, float)) and isfinite(v)
def normalize_effort(effort: str) -> str:
  return "high" if effort.strip().lower() == "medium" else effort.strip().lower()
def evaluate_strata_plan(
  *, model_id: str, license_id: str, is_basalt: bool = False,
  vram_mib: int, host_ram_gib: float, resident_budget_gib: float,
  nvme_ple_gb: float = 0.0, speculative_draft: bool = True,
  kv_q4_0_with_draft: bool = False, arena_mmap_writable: bool = False,
  preserve_thinking: bool = False, reasoning_effort: str = "high",
  kld_mean: float = 0.01, high_conf_flip_rate: float = 0.0,
) -> TierPlan:
  r: list[str] = []
  m = model_id.strip().lower()
  if is_basalt or not m or m.endswith(".basalt") or m in BLOCKED_MODELS: r.append("blocked_model_firewall")
  if license_id.strip().lower() not in ALLOWED_LICENSES: r.append("blocked_license_spdx")
  if not speculative_draft: r.append("speculative_draft_required")
  if kv_q4_0_with_draft: r.append("hazard_12265_kv_q4_0_draft")
  if arena_mmap_writable: r.append("hazard_4044_mmap_writable")
  if preserve_thinking: r.append("hazard_804_preserve_thinking")
  if not (_fnum(vram_mib) and 0 <= vram_mib <= ROG_VRAM_CAP_MIB): r.append("vram_cap_exceeded")
  if not (_fnum(host_ram_gib) and _fnum(resident_budget_gib) and host_ram_gib > 0 and resident_budget_gib >= 0 and host_ram_gib - resident_budget_gib >= EARLYOOM_HEADROOM_GIB): r.append("earlyoom_headroom_low")
  if not (_fnum(nvme_ple_gb) and nvme_ple_gb >= 0): r.append("nvme_ple_invalid")
  if not (_fnum(kld_mean) and _fnum(high_conf_flip_rate) and 0 <= kld_mean <= GOLDEN36_KLD_MAX and 0 <= high_conf_flip_rate <= GOLDEN36_FLIP_MAX): r.append("golden36_quality_fail")
  return TierPlan(ok=not r, vram_mib=vram_mib, ram_gib=resident_budget_gib, nvme_ple_gb=nvme_ple_gb, reasoning_effort=normalize_effort(reasoning_effort), preserve_thinking=False, arena_mmap_readonly=True, reasons=tuple(r))
