"""Adaptive residual sieve, bounded portfolio, and 3-stage cascade evaluator."""
from __future__ import annotations
import argparse, hashlib, json, math, os, posixpath, re, stat, tempfile
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

MAX_PORTFOLIO_VARIANTS = 4
EVOLVE_START, EVOLVE_END = "# EVOLVE-BLOCK-START", "# EVOLVE-BLOCK-END"
IMMUTABLE_ORACLE_PREFIXES = ("eval/", "tests/oracle/", "scripts/ci/", "harness/manifests/")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_SECRET_RE = re.compile(r"(?i)(?:gh[oprsu]_|github_pat_|sk-|akia|api[_-]?key[\"']?\s*[:=]\s*[\"']?|bearer\s+)[A-Za-z0-9_./+\-]{8,}")
_DELIM_RE = re.compile(r"(?i)(?:<\|[^|>]*\|>|</?(?:system|assistant|user)>|\[/?INST\]|###\s*SYSTEM|```)")

class AdaptiveEvalMode(str, Enum):
  STATIC_FULL, ADAPTIVE_RESIDUAL, PROMOTION_GATE = "STATIC_FULL", "ADAPTIVE_RESIDUAL", "PROMOTION_GATE"

class ReplanDecision(str, Enum):
  CONTINUE, PARAM_TUNE, STRUCTURAL_SPLIT = "CONTINUE", "PARAM_TUNE", "STRUCTURAL_SPLIT"

def scrub_artifact_text(raw: str) -> tuple[str, int]:
  hits, out = 0, raw
  for pat, repl in ((_ANSI_RE, ""), (_SECRET_RE, "[REDACTED]"), (_DELIM_RE, "[DELIM]")):
    out, n = pat.subn(repl, out)
    hits += n
  return out, hits

def _finite(m: Mapping[str, Any]) -> bool:
  return all(not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(float(v)) for v in m.values())

@dataclass(frozen=True)
class EvaluationArtifacts:
  summary: str
  stderr_excerpt: str = ""
  metrics: Mapping[str, float] = field(default_factory=dict)
  trace_id: str = ""
  scrubbed_count: int = 0
  @classmethod
  def sanitized(cls, summary: str, stderr_excerpt: str = "", metrics: Mapping[str, float] | None = None, trace_id: str = "") -> "EvaluationArtifacts":
    cs, n1 = scrub_artifact_text(summary)
    ce, n2 = scrub_artifact_text(stderr_excerpt)
    ct, n3 = scrub_artifact_text(trace_id)
    return cls(cs, ce, dict(metrics or {}), ct, n1 + n2 + n3)

_SYS_SYMLINK_ANCESTORS = frozenset({Path("/var"), Path("/tmp"), Path("/etc")})

def _assert_no_symlink_ancestors(t: Path) -> None:
  if os.path.islink(t): raise ValueError(f"symlink state path: {t}")
  for anc in t.parents:
    if anc in _SYS_SYMLINK_ANCESTORS: continue
    if os.path.islink(anc): raise ValueError(f"symlink ancestor path: {anc}")

def write_state_json(path: Path | str, payload: Mapping[str, Any]) -> Path:
  t = Path(path)
  _assert_no_symlink_ancestors(t)
  t.parent.mkdir(parents=True, exist_ok=True)
  raw = (json.dumps(dict(payload), sort_keys=True, indent=2) + "\n").encode("utf-8")
  fd, tmp = tempfile.mkstemp(prefix=".ap-", suffix=".tmp", dir=str(t.parent))
  try:
    os.chmod(tmp, 0o600)
    with os.fdopen(fd, "wb") as fh:
      fd = -1
      fh.write(raw); fh.flush(); os.fsync(fh.fileno())
    os.replace(tmp, t)
  except BaseException:
    if fd >= 0: os.close(fd)
    if os.path.exists(tmp): os.unlink(tmp)
    raise
  if not stat.S_ISREG(os.lstat(t)[0]): raise ValueError(f"not regular file: {t}")
  return t

def load_state_json(path: Path | str) -> dict[str, Any]:
  t = Path(path)
  if os.path.islink(t) or not stat.S_ISREG(os.lstat(t)[0]): raise ValueError(f"invalid state path: {t}")
  data = json.loads(t.read_bytes().decode("utf-8"))
  if not isinstance(data, dict): raise ValueError("state must be JSON object")
  return data

@dataclass
class AdaptiveResidualSieve:
  frozen_witnesses: set[str] = field(default_factory=set)
  evals_run: int = 0
  evals_saved: int = 0
  @property
  def witness_set_sha256(self) -> str:
    return hashlib.sha256("\n".join(sorted(self.frozen_witnesses)).encode("utf-8")).hexdigest()
  @property
  def cost_reduction_ratio(self) -> float:
    tot = self.evals_run + self.evals_saved
    return 0.0 if tot <= 0 else round(self.evals_saved / tot, 6)
  def freeze_witnesses(self, task_ids: Iterable[str]) -> str:
    self.frozen_witnesses.update(str(t) for t in task_ids if t)
    return self.witness_set_sha256
  def choose_tasks(self, all_tasks: Sequence[str], mode: AdaptiveEvalMode) -> list[str]:
    tasks = list(all_tasks)
    if mode is AdaptiveEvalMode.ADAPTIVE_RESIDUAL:
      active = [t for t in tasks if t not in self.frozen_witnesses]
      self.evals_saved += len(tasks) - len(active)
      return active
    return tasks
  def record_evals(self, n: int) -> None: self.evals_run += max(0, int(n))
  def to_dict(self) -> dict[str, Any]:
    return {"frozen_witnesses": sorted(self.frozen_witnesses), "witness_set_sha256": self.witness_set_sha256, "evals_run": self.evals_run, "evals_saved": self.evals_saved, "cost_reduction_ratio": self.cost_reduction_ratio}
  @classmethod
  def from_dict(cls, d: Mapping[str, Any]) -> "AdaptiveResidualSieve":
    fw = d.get("frozen_witnesses", [])
    if fw is None: fw = []
    if not isinstance(fw, list): raise ValueError("frozen_witnesses must be list")
    er, es = d.get("evals_run", 0), d.get("evals_saved", 0)
    if isinstance(er, bool) or isinstance(es, bool) or not isinstance(er, int) or not isinstance(es, int) or er < 0 or es < 0:
      raise ValueError("eval counts must be non-negative ints")
    return cls({str(x) for x in fw}, er, es)

@dataclass(frozen=True)
class PortfolioVariant:
  variant_id: str
  cost: float
  tag: str = ""
  enabled: bool = True
  def __post_init__(self) -> None:
    if not self.variant_id: raise ValueError("variant_id required")
    if isinstance(self.cost, bool) or not math.isfinite(float(self.cost)) or self.cost < 0: raise ValueError("bad cost")

@dataclass(frozen=True)
class WorkflowPortfolio:
  variants: tuple[PortfolioVariant, ...]
  def __post_init__(self) -> None:
    if not self.variants or len(self.variants) > MAX_PORTFOLIO_VARIANTS: raise ValueError("bad portfolio size")
    if len({v.variant_id for v in self.variants}) != len(self.variants): raise ValueError("duplicate variant_id")
  def ordered_variants(self) -> list[PortfolioVariant]:
    return sorted((v for v in self.variants if v.enabled), key=lambda v: (v.cost, v.variant_id))
  def run_fallback(self, runner: Callable[[PortfolioVariant], tuple[bool, Any]]) -> dict[str, Any]:
    attempts: list[str] = []
    for v in self.ordered_variants():
      attempts.append(v.variant_id)
      ok, result = runner(v)
      if ok: return {"ok": True, "selected": v.variant_id, "cost": v.cost, "result": result, "attempts": attempts}
    return {"ok": False, "selected": None, "cost": None, "result": None, "attempts": attempts}

def _strip_evolve(text: str) -> tuple[bool, str]:
  s = [m.start() for m in re.finditer(re.escape(EVOLVE_START), text)]
  e = [m.start() for m in re.finditer(re.escape(EVOLVE_END), text)]
  if not s and not e: return False, text
  if len(s) != 1 or len(e) != 1 or s[0] > e[0]: raise ValueError("malformed EVOLVE-BLOCK")
  return True, text[: s[0]] + text[e[0] + len(EVOLVE_END) :]

def _is_immutable_path(p: str) -> bool:
  if not p or "\x00" in p: return True
  s = p.replace("\\", "/")
  if s.startswith("/") or re.match(r"^[A-Za-z]:", s): return True
  norm = posixpath.normpath(s)
  if norm == ".." or norm.startswith("../"): return True
  norm = norm.lstrip("/")
  low = norm.lower()
  return any((low + "/").startswith(x) for x in IMMUTABLE_ORACLE_PREFIXES)

class CascadeStageEvaluator:
  def stage1_contract(self, *, baseline_text: str, candidate_text: str, changed_paths: Sequence[str], expected_digests: Mapping[str, str], actual_digests: Mapping[str, str], metrics: Mapping[str, Any]) -> dict[str, Any]:
    fin = _finite(metrics)
    hits = [p for p in changed_paths if _is_immutable_path(p)]
    dv = (not hits) and all(actual_digests.get(k) == v for k, v in expected_digests.items())
    try:
      bh, bo = _strip_evolve(baseline_text); ch, co = _strip_evolve(candidate_text)
      ev_ok = (bh == ch) and (not bh or bo == co)
    except ValueError: ev_ok = False
    return {"stage": "stage1_contract", "ok": fin and dv and ev_ok, "finite_metrics": fin, "digest_valid": dv, "immutable_hits": hits, "evolve_contained": ev_ok}

  def stage2_residual(self, *, sieve: AdaptiveResidualSieve, task_ids: Sequence[str], evaluator: Callable[[str], bool], mode: AdaptiveEvalMode) -> dict[str, Any]:
    chosen = sieve.choose_tasks(task_ids, mode)
    ok_ids, bad_ids = [], []
    for tid in chosen: (ok_ids if evaluator(tid) else bad_ids).append(tid)
    sieve.record_evals(len(chosen))
    if mode in (AdaptiveEvalMode.STATIC_FULL, AdaptiveEvalMode.ADAPTIVE_RESIDUAL): sieve.freeze_witnesses(ok_ids)
    return {"stage": "stage2_residual", "mode": mode.value, "ok": not bad_ids, "chosen_count": len(chosen), "passed_ids": ok_ids, "failed_ids": bad_ids, "witness_set_sha256": sieve.witness_set_sha256, "evals_saved": sieve.evals_saved, "cost_reduction_ratio": sieve.cost_reduction_ratio}

  def stage3_two_part_oracle(self, *, target_invariant_ok: bool, causal_endpoint_ok: bool, metrics: Mapping[str, Any], stagnation_steps: int = 0) -> dict[str, Any]:
    fin = _finite(metrics)
    gate = bool(target_invariant_ok) and bool(causal_endpoint_ok) and fin
    dec = ReplanDecision.CONTINUE if gate else (ReplanDecision.STRUCTURAL_SPLIT if stagnation_steps >= 2 else ReplanDecision.PARAM_TUNE)
    return {"stage": "stage3_two_part_oracle", "ok": gate, "target_invariant_ok": bool(target_invariant_ok), "causal_endpoint_ok": bool(causal_endpoint_ok), "finite_metrics": fin, "replan_decision": dec.value}

def verify_self() -> dict[str, Any]:
  s, ev, tasks = AdaptiveResidualSieve(), CascadeStageEvaluator(), ("t1", "t2", "t3", "t4")
  r1 = ev.stage2_residual(sieve=s, task_ids=tasks, evaluator=lambda t: t != "t4", mode=AdaptiveEvalMode.STATIC_FULL)
  r2 = ev.stage2_residual(sieve=s, task_ids=tasks, evaluator=lambda t: True, mode=AdaptiveEvalMode.ADAPTIVE_RESIDUAL)
  r3 = ev.stage2_residual(sieve=s, task_ids=tasks, evaluator=lambda t: True, mode=AdaptiveEvalMode.PROMOTION_GATE)
  b, c = f"h\n{EVOLVE_START}\nx=1\n{EVOLVE_END}\nt\n", f"h\n{EVOLVE_START}\nx=2\n{EVOLVE_END}\nt\n"
  s1 = ev.stage1_contract(baseline_text=b, candidate_text=c, changed_paths=["harness/runtime/adaptive_portfolio.py"], expected_digests={"eval/s.json": "a"}, actual_digests={"eval/s.json": "a"}, metrics={"s": 1.0})
  s3 = ev.stage3_two_part_oracle(target_invariant_ok=True, causal_endpoint_ok=True, metrics={"s": 1.0})
  fb = WorkflowPortfolio((PortfolioVariant("v_hi", 10.0), PortfolioVariant("v_lo", 1.0))).run_fallback(lambda v: (v.variant_id == "v_hi", "ok"))
  art = EvaluationArtifacts.sanitized("ok sk-1234567890abcdef \x1b[31mred\x1b[0m <system>")
  ok = bool(s1["ok"] and r2["ok"] and r3["chosen_count"] == 4 and s3["ok"] and fb["ok"] and art.scrubbed_count >= 3)
  return {"ok": ok, "witness_set_sha256": r1["witness_set_sha256"], "evals_saved": r2["evals_saved"], "cost_reduction_ratio": r2["cost_reduction_ratio"], "fallback_attempts": fb["attempts"], "replan_decision": s3["replan_decision"], "scrubbed_count": art.scrubbed_count}

def main(argv: Sequence[str] | None = None) -> int:
  p = argparse.ArgumentParser(description="Adaptive residual sieve and portfolio evaluator.")
  p.add_argument("--verify-self", action="store_true"); p.add_argument("--json", action="store_true")
  a = p.parse_args(argv)
  if a.verify_self:
    r = verify_self(); print(json.dumps(r, sort_keys=True) if a.json else str(r))
    return 0 if r["ok"] else 1
  p.print_help(); return 0

if __name__ == "__main__":
  raise SystemExit(main())
