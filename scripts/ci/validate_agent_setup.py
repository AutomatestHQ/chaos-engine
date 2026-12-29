#!/usr/bin/env python3
"""Agent setup, zero-drift, 10-host parity, and byte-budget validator (#1433)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_HARNESS = _REPO / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
 sys.path.insert(0, str(_HARNESS))
if str(_REPO) not in sys.path:
 sys.path.insert(0, str(_REPO))
from runtime.repo_layout import harness_root, manifest_path, references_root, skills_root  # noqa: E402

RETIRED_LEAN_SENTENCES = frozenset({
 "- One blocking CI wait per push; retry at most once.",
 "Stop and report.",
 "- An in-tree copy is not a resolved upstream adapter, even when its unit test passes.",
})

SKILL_MD_MAX_BYTES = 2544
SKILL_MD_WARN_HEADROOM = 16
AGENT_REF_MAX_BYTES = 32767
AGENT_REF_WARN_HEADROOM = 64
LLMS_MAX_BYTES = 4096
LLMS_WARN_HEADROOM = 128
ALWAYS_LOADED_MAX_BYTES = 7200
ALWAYS_LOADED_WARN_HEADROOM = 64
EXPECTED_HOOK_HOSTS = frozenset({"claude", "codex", "copilot", "gemini", "grok", "opencode", "cursor", "antigravity"})
EXPECTED_BOT_HOSTS = frozenset({"grok-bot", "openbot"})
EXPECTED_ALL_HOSTS = EXPECTED_HOOK_HOSTS | EXPECTED_BOT_HOSTS


def _sentences(text: str) -> list[str]:
 flat = " ".join(text.split())
 parts = re.split(r"(?<=[.!?])\s+", flat)
 return [part.strip() for part in parts if part.strip()]


def unique_sentence_loss(before: dict[str, str], after: dict[str, str]) -> list[tuple[str, str]]:
 """Sentences that had a single home and are absent after the edit."""
 surviving: set[str] = set()
 for text in after.values():
  surviving.update(_sentences(text))
 losses: list[tuple[str, str]] = []
 for path, text in before.items():
  for sentence in _sentences(text):
   if sentence in RETIRED_LEAN_SENTENCES or sentence in surviving:
    continue
   losses.append((path, sentence))
 return losses


def _load_script(path: Path, name: str):
 spec = importlib.util.spec_from_file_location(name, path)
 if spec is None or spec.loader is None:
  raise ImportError(f"cannot load {path}")
 mod = importlib.util.module_from_spec(spec)
 prev = sys.modules.get(name)
 sys.modules[name] = mod
 try:
  spec.loader.exec_module(mod)
 except BaseException:
  if prev is None:
   sys.modules.pop(name, None)
  else:
   sys.modules[name] = prev
  raise
 return mod


def _budget_entry(label: str, size: int, max_bytes: int, warn_headroom: int) -> dict[str, object]:
 headroom = max_bytes - size
 if size > max_bytes:
  status = "fail"
 elif headroom < warn_headroom:
  status = "warn"
 else:
  status = "ok"
 return {
  "surface": label,
  "bytes": size,
  "max_bytes": max_bytes,
  "headroom": headroom,
  "warn_headroom": warn_headroom,
  "status": status,
 }


def _lf_utf8_bytes(path: Path) -> int:
 """Measure LF-normalized UTF-8 byte length so Windows CRLF checkouts do not false-fail."""
 return len(path.read_text(encoding="utf-8").encode("utf-8"))


def _run_isolated_script(root: Path, script: Path, args: list[str], label: str) -> list[str]:
 env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
 try:
  proc = subprocess.run(
   [sys.executable, str(script), *args],
   cwd=root,
   env=env,
   capture_output=True,
   text=True,
   encoding="utf-8",
   errors="replace",
   timeout=120,
   check=False,
  )
 except (OSError, subprocess.SubprocessError) as exc:
  return [f"{label}: execution failed ({exc})"]
 if proc.returncode == 0:
  return []
 lines = [ln.strip() for ln in (proc.stderr + "\n" + proc.stdout).splitlines() if ln.strip()]
 return [f"{label}: {ln}" for ln in lines] or [f"{label}: exited {proc.returncode}"]


def _mandated_chain_errors_offline(root: Path) -> list[str]:
 budget_cfg = root / "scripts" / "ci" / "agent_guidance_budget.json"
 if not budget_cfg.is_file():
  return []
 try:
  bdoc = json.loads(budget_cfg.read_text(encoding="utf-8"))
  chain = bdoc["mandated_chain"]
  cap = int(chain["max_bytes"])
  hosts = list(chain["hosts"])
 except (OSError, ValueError, KeyError, TypeError) as exc:
  return [f"invalid agent_guidance_budget.json: {exc}"]
 total = 0
 for rel in ("AGENTS.md", "identity.md", "skills/chaos-engine/SKILL.md"):
  p = root / "harness" / rel
  if not p.is_file():
   p = root / rel
  if p.is_file():
   try:
    total += _lf_utf8_bytes(p)
   except (OSError, UnicodeError) as exc:
    return [f"unreadable mandated chain file {rel}: {exc}"]
 return [f"{host} always-loaded chain exceeds {cap}" for host in hosts if total > cap]


def byte_budget_report(
 root: Path,
 *,
 skill_warn_headroom: int = SKILL_MD_WARN_HEADROOM,
 ref_warn_headroom: int = AGENT_REF_WARN_HEADROOM,
 llms_warn_headroom: int = LLMS_WARN_HEADROOM,
 always_loaded_warn_headroom: int = ALWAYS_LOADED_WARN_HEADROOM,
) -> dict[str, object]:
 """Check SKILL.md, generated reference manifests, and always-loaded byte budgets."""
 root = Path(root).resolve()
 rows: list[dict[str, object]] = []
 errors: list[str] = []
 warnings: list[str] = []

 def _measure_surface(label: str, path: Path, cap: int, warn_h: int) -> None:
  if not path.is_file():
   errors.append(f"missing {label}")
   return
  try:
   size = _lf_utf8_bytes(path)
  except (OSError, UnicodeError) as exc:
   errors.append(f"unreadable {label}: {exc}")
   return
  rows.append(_budget_entry(label, size, cap, warn_h))

 skill_path = root / "harness" / "skills" / "chaos-engine" / "SKILL.md"
 if not skill_path.is_file():
  skill_path = skills_root(root) / "chaos-engine" / "SKILL.md"
 _measure_surface("harness/skills/chaos-engine/SKILL.md", skill_path, SKILL_MD_MAX_BYTES, skill_warn_headroom)
 _measure_surface("docs/agents/reference.md", root / "docs" / "agents" / "reference.md", AGENT_REF_MAX_BYTES, ref_warn_headroom)
 _measure_surface("llms.txt", root / "llms.txt", LLMS_MAX_BYTES, llms_warn_headroom)

 budget_path = root / "harness" / "manifests" / "always-loaded-budget.json"
 if not budget_path.is_file():
  budget_path = manifest_path(root, "always-loaded-budget.json")
 if not budget_path.is_file():
  errors.append("missing harness/manifests/always-loaded-budget.json")
 else:
  try:
   raw_al = json.loads(budget_path.read_text(encoding="utf-8"))["bytes"]
   if isinstance(raw_al, bool) or not isinstance(raw_al, int):
    raise TypeError("bytes must be an integer")
   al_bytes = raw_al
  except (OSError, ValueError, KeyError, TypeError) as exc:
   errors.append(f"invalid always-loaded-budget.json: {exc}")
  else:
   rows.append(_budget_entry("harness/manifests/always-loaded-budget.json", al_bytes, ALWAYS_LOADED_MAX_BYTES, always_loaded_warn_headroom))

 idx_path = root / "harness" / "manifests" / "harness-index.json"
 if not idx_path.is_file():
  idx_path = manifest_path(root, "harness-index.json")
 if not idx_path.is_file():
  errors.append("missing harness/manifests/harness-index.json")
 else:
  try:
   idx_doc = json.loads(idx_path.read_text(encoding="utf-8"))
   if not isinstance(idx_doc, dict) or not isinstance(idx_doc.get("entries"), list) or not idx_doc["entries"]:
    errors.append("harness/manifests/harness-index.json has empty or invalid entries")
  except (OSError, ValueError, TypeError) as exc:
   errors.append(f"invalid harness-index.json: {exc}")

 for row in rows:
  if row["status"] == "fail":
   errors.append(f"byte-budget exceeded: {row['surface']} is {row['bytes']} B > {row['max_bytes']} B")
  elif row["status"] == "warn":
   warnings.append(
    f"byte-budget headroom alert: {row['surface']} has {row['headroom']} B headroom (< {row['warn_headroom']} B; {row['bytes']}/{row['max_bytes']} B)"
   )

 return {"surfaces": rows, "errors": errors, "warnings": warnings}


def _host_parity_roster_errors(root: Path) -> list[str]:
 errors: list[str] = []
 parity_path = root / "scripts" / "ci" / "agent_harness_parity.json"
 if not parity_path.is_file():
  return ["missing scripts/ci/agent_harness_parity.json"]
 try:
  parity = json.loads(parity_path.read_text(encoding="utf-8"))
 except (OSError, ValueError) as exc:
  return [f"invalid agent_harness_parity.json: {exc}"]
 if not isinstance(parity, dict) or not isinstance(parity.get("hosts"), list):
  return ["invalid agent_harness_parity.json: root must be object with list 'hosts'"]
 host_list = [h for h in parity["hosts"] if isinstance(h, str)]
 if len(host_list) != len(parity["hosts"]) or len(host_list) != len(set(host_list)):
  errors.append("10-host parity roster contains non-string or duplicate host entries")
 hosts = set(host_list)
 if hosts != EXPECTED_ALL_HOSTS:
  errors.append(f"10-host parity roster mismatch: got {sorted(hosts)}, expected {sorted(EXPECTED_ALL_HOSTS)}")
 refs = references_root(root)
 for req in ("bot-entry.md", "host-parity-matrix.md"):
  if not (refs / req).is_file():
   errors.append(f"missing reference {req}")
 return errors


def validate_agent_setup(
 root: Path = _REPO,
 *,
 skip_external: bool = False,
 strict_headroom: bool = False,
 skill_warn_headroom: int = SKILL_MD_WARN_HEADROOM,
 ref_warn_headroom: int = AGENT_REF_WARN_HEADROOM,
 llms_warn_headroom: int = LLMS_WARN_HEADROOM,
 always_loaded_warn_headroom: int = ALWAYS_LOADED_WARN_HEADROOM,
) -> dict[str, object]:
 """Run zero-drift, 10-host roster, guidance cap, and byte-budget headroom checks."""
 del skip_external
 root = Path(root).resolve()
 same_repo = root == _REPO.resolve()
 errors: list[str] = []
 warnings: list[str] = []

 budgets = byte_budget_report(
  root,
  skill_warn_headroom=skill_warn_headroom,
  ref_warn_headroom=ref_warn_headroom,
  llms_warn_headroom=llms_warn_headroom,
  always_loaded_warn_headroom=always_loaded_warn_headroom,
 )
 errors.extend(budgets["errors"])
 warnings.extend(budgets["warnings"])
 errors.extend(_host_parity_roster_errors(root))

 gen_ref_path = root / "scripts" / "docs" / "gen_reference.py"
 if not gen_ref_path.is_file():
  errors.append("missing scripts/docs/gen_reference.py")
 elif same_repo:
  gen_mod = _load_script(gen_ref_path, "ce_validate_setup_gen_ref")
  errors.extend(f"gen_reference: {item}" for item in gen_mod.check(root))
 else:
  errors.extend(_run_isolated_script(root, gen_ref_path, ["--check"], "gen_reference"))

 readme_val_path = root / "scripts" / "ci" / "validate_chaos_engine_readme.py"
 if not readme_val_path.is_file():
  errors.append("missing scripts/ci/validate_chaos_engine_readme.py")
 elif same_repo:
  readme_mod = _load_script(readme_val_path, "ce_validate_setup_readme")
  errors.extend(f"readme_inventory: {item}" for item in readme_mod.validate(root))
 else:
  errors.extend(_run_isolated_script(root, readme_val_path, ["--root", str(root)], "readme_inventory"))

 guidance_path = root / "scripts" / "ci" / "validate_agent_guidance.py"
 if not guidance_path.is_file():
  errors.append("missing scripts/ci/validate_agent_guidance.py")
 elif same_repo:
  gmod = _load_script(guidance_path, "ce_validate_setup_guidance")
  errors.extend(gmod.ghost_findings(root))
  errors.extend(gmod.root_and_host_entry_cap_findings(root))
  errors.extend(gmod.cross_host_duplication_findings(root))
  budget_cfg = root / "scripts" / "ci" / "agent_guidance_budget.json"
  if budget_cfg.is_file():
   try:
    bdoc = json.loads(budget_cfg.read_text(encoding="utf-8"))
    errors.extend(gmod.mandated_chain_errors(root, bdoc))
   except (OSError, ValueError, KeyError, TypeError) as exc:
    errors.append(f"invalid agent_guidance_budget.json: {exc}")
 else:
  errors.extend(_run_isolated_script(root, guidance_path, ["--root", str(root)], "agent_guidance"))
  errors.extend(_mandated_chain_errors_offline(root))

 if strict_headroom and warnings:
  errors.extend(f"strict-headroom: {w}" for w in warnings)

 return {
  "ok": not errors,
  "root": str(root),
  "hosts_expected": len(EXPECTED_ALL_HOSTS),
  "budgets": budgets["surfaces"],
  "warnings": warnings,
  "errors": errors,
 }


def main(argv: list[str] | None = None) -> int:
 parser = argparse.ArgumentParser(description=__doc__)
 parser.add_argument("--root", type=Path, default=_REPO)
 parser.add_argument("--skip-external", action="store_true", help="run offline deterministic checks only")
 parser.add_argument("--json", action="store_true", dest="as_json", help="emit JSON telemetry")
 parser.add_argument("--strict-headroom", action="store_true", help="fail on byte-budget headroom alerts")
 parser.add_argument("--skill-warn-headroom", type=int, default=SKILL_MD_WARN_HEADROOM)
 parser.add_argument("--ref-warn-headroom", type=int, default=AGENT_REF_WARN_HEADROOM)
 parser.add_argument("--llms-warn-headroom", type=int, default=LLMS_WARN_HEADROOM)
 parser.add_argument("--always-loaded-warn-headroom", type=int, default=ALWAYS_LOADED_WARN_HEADROOM)
 args = parser.parse_args(argv)
 report = validate_agent_setup(
  args.root,
  skip_external=args.skip_external,
  strict_headroom=args.strict_headroom,
  skill_warn_headroom=args.skill_warn_headroom,
  ref_warn_headroom=args.ref_warn_headroom,
  llms_warn_headroom=args.llms_warn_headroom,
  always_loaded_warn_headroom=args.always_loaded_warn_headroom,
 )
 if args.as_json:
  print(json.dumps(report, indent=2, sort_keys=True))
 else:
  for w in report["warnings"]:
   print(f"WARNING: {w}", file=sys.stderr)
  for e in report["errors"]:
   print(f"FAIL: {e}", file=sys.stderr)
  if report["ok"]:
   print(f"validate_agent_setup: pass (warnings={len(report['warnings'])}, hosts={report['hosts_expected']})")
 return 0 if report["ok"] else 1


if __name__ == "__main__":
 raise SystemExit(main())



