#!/usr/bin/env python3
"""Exact AutomatestHQ/chaos-engine self-review & enhancement invariant engine (#732).

Origin-only maintenance gate (``installer.is_origin_only() == True``).
Enforces 8 deterministic invariants across workflows, skills, budgets, config paths,
credits/attribution, installer self-heal, and portable privacy.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any
ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
 sys.path.insert(0, str(_HARNESS))
_USES_RE = re.compile(r"^\s*(?:-\s*)?uses:\s*([^\s#]+)")
_SHA_PIN_RE = re.compile(r"^[^@]+@[0-9a-f]{40}$")
def audit_workflow_sha_pins(root: Path) -> list[str]:
 """Verify every external uses: target in workflows and composite actions is a 40-char SHA."""
 findings: list[str] = []
 targets: list[Path] = []
 wf_dir = root / ".github" / "workflows"
 act_dir = root / ".github" / "actions"
 if wf_dir.is_dir():
  targets.extend(sorted(wf_dir.glob("*.yml")))
  targets.extend(sorted(wf_dir.glob("*.yaml")))
 if act_dir.is_dir():
  targets.extend(sorted(act_dir.glob("*/action.yml")))
  targets.extend(sorted(act_dir.glob("*/action.yaml")))
 for path in targets:
  rel = path.relative_to(root).as_posix()
  for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
   m = _USES_RE.match(line)
   if not m:
    continue
   ref = m.group(1).strip().strip("\"'")
   if ref.startswith("./") or ref.startswith("docker://"):
    continue
   if not _SHA_PIN_RE.match(ref):
    findings.append(f"{rel}:{lineno}: unpinned external action '{ref}' (require 40-char SHA)")
 return findings
def audit_skill_entrypoints_and_links(root: Path) -> list[str]:
 """Delegate to runtime.harness_index.verify_skill_entrypoints_and_links."""
 from runtime.harness_index import verify_skill_entrypoints_and_links
 return verify_skill_entrypoints_and_links(root)
def audit_skill_scripts_discoverability(root: Path) -> list[str]:
 """Verify every top-level scripts/*.py under harness/skills/* and addons/* is referenced in *.md."""
 findings: list[str] = []
 for base in (root / "harness" / "skills", root / "addons"):
  if not base.is_dir():
   continue
  for skill_dir in sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith(".")):
   scripts_dir = skill_dir / "scripts"
   if not scripts_dir.is_dir():
    continue
   md_corpus = "\n".join(
    md.read_text(encoding="utf-8", errors="replace")
    for md in sorted(skill_dir.rglob("*.md"))
    if md.is_file()
   )
   for script in sorted(scripts_dir.glob("*.py")):
    if script.name == "__init__.py":
     continue
    if script.name not in md_corpus and script.stem not in md_corpus:
     findings.append(f"undocumented-skill-script: {script.relative_to(root).as_posix()}")
 return findings
def audit_shard_timings_compactness(root: Path, max_bytes: int = 25_600) -> list[str]:
 """Enforce compact <= 25.6 KiB, <= 2-decimal scripts/ci/shard_timings.json."""
 findings: list[str] = []
 path = root / "scripts" / "ci" / "shard_timings.json"
 if not path.is_file():
  return ["missing scripts/ci/shard_timings.json"]
 size = path.stat().st_size
 if size > max_bytes:
  findings.append(f"shard_timings.json size {size} B exceeds {max_bytes} B cap")
 try:
  data = json.loads(path.read_text(encoding="utf-8"))
 except (OSError, json.JSONDecodeError) as exc:
  return [*findings, f"shard_timings.json invalid JSON: {exc}"]
 if not isinstance(data, dict):
  return [*findings, "shard_timings.json root must be an object"]
 for key, val in data.items():
  if not isinstance(val, (int, float)):
   findings.append(f"shard_timings.json non-numeric value for {key}")
   continue
  if round(float(val), 2) != float(val):
   findings.append(f"shard_timings.json >2 decimal places for {key}: {val}")
   break
 return findings
def audit_user_scope_config_paths(root: Path) -> list[str]:
 """Verify perspectives.py & extract_voice_card.py use config_dir() and block new .chaos-engine-user writes."""
 findings: list[str] = []
 perspectives = root / "harness" / "runtime" / "perspectives.py"
 if not perspectives.is_file():
  findings.append("missing harness/runtime/perspectives.py")
 else:
  p_text = perspectives.read_text(encoding="utf-8", errors="replace")
  if "config_dir()" not in p_text:
   findings.append("harness/runtime/perspectives.py must resolve config_dir() before .chaos-engine-user")
 evc = root / "addons" / "owned-channel-comms" / "scripts" / "extract_voice_card.py"
 if not evc.is_file():
  findings.append("missing addons/owned-channel-comms/scripts/extract_voice_card.py")
 else:
  e_text = evc.read_text(encoding="utf-8", errors="replace")
  if "config_dir()" not in e_text:
   findings.append("extract_voice_card.py must default output under runtime.user_paths.config_dir()")
 addons_dir = root / "addons"
 if addons_dir.is_dir():
  for py in sorted(addons_dir.rglob("*.py")):
   if py == evc:
    continue
   txt = py.read_text(encoding="utf-8", errors="replace")
   if ".chaos-engine-user" in txt and "config_dir()" not in txt:
    findings.append(f"hardcoded .chaos-engine-user path in {py.relative_to(root).as_posix()}")
 return findings
def audit_attribution_and_credits_resilience(root: Path) -> list[str]:
 """Verify credits.py bulk/PR-safe GraphQL and prune_parent_repo_history.py --rewrite-attribution."""
 findings: list[str] = []
 credits_py = root / "harness" / "runtime" / "credits.py"
 if not credits_py.is_file():
  findings.append("missing harness/runtime/credits.py")
 else:
  c_text = credits_py.read_text(encoding="utf-8", errors="replace")
  for marker in ("issueOrPullRequest", "fetch_bulk_issues_and_comments", "BULK_ISSUE_THRESHOLD"):
   if marker not in c_text:
    findings.append(f"harness/runtime/credits.py missing {marker}")
 prune_py = root / "scripts" / "maint" / "prune_parent_repo_history.py"
 if not prune_py.is_file():
  findings.append("missing scripts/maint/prune_parent_repo_history.py")
 else:
  pr_text = prune_py.read_text(encoding="utf-8", errors="replace")
  for marker in ("--rewrite-attribution", "normalize_git_identity", "parse_mailmap"):
   if marker not in pr_text:
    findings.append(f"scripts/maint/prune_parent_repo_history.py missing {marker}")
 return findings
def audit_installer_resilience_and_pipe_hints(root: Path) -> list[str]:
 """Verify memory timeout self-heal, SubprocessError fallback, resolve_palace, quiet packs, pipe hints."""
 findings: list[str] = []
 hosts0 = root / "harness" / "runtime" / "hosts_parts" / "00.py"
 h_text = hosts0.read_text(encoding="utf-8", errors="replace") if hosts0.is_file() else ""
 for marker in ("def retrieval_runtime_status", "TimeoutExpired", "_clear_stale_memory_locks", "_fast_inprocess_memory_check"):
  if marker not in h_text:
   findings.append(f"harness/runtime/hosts_parts/00.py missing {marker}")
 boot2 = root / "installer" / "bootstrap_parts" / "02.py"
 b2_text = boot2.read_text(encoding="utf-8", errors="replace") if boot2.is_file() else ""
 if "def final_install_doctor" not in b2_text or "SubprocessError" not in b2_text:
  findings.append("installer/bootstrap_parts/02.py final_install_doctor missing SubprocessError catch")
 opt = root / "harness" / "runtime" / "setup_optimizer.py"
 o_text = opt.read_text(encoding="utf-8", errors="replace") if opt.is_file() else ""
 if "resolve_palace(project)" not in o_text or 'project / ".chaos-engine-state" / "mempalace"' in o_text:
  findings.append("harness/runtime/setup_optimizer.py must use resolve_palace(project) instead of hardcoded path")
 boot6 = root / "installer" / "bootstrap_parts" / "06.py"
 b6_text = boot6.read_text(encoding="utf-8", errors="replace") if boot6.is_file() else ""
 for marker in ("def run_pack_post_install", "capture_output=True", "bash -s -- --migrate-to-user"):
  if marker not in b6_text:
   findings.append(f"installer/bootstrap_parts/06.py missing {marker}")
 return findings
def audit_portable_privacy(root: Path) -> list[str]:
 """Run skill_sync.audit_privacy_and_policy across harness/skills and addons."""
 from runtime import skill_sync
 findings: list[str] = []
 for rel in ("harness/skills", "addons"):
  target = root / rel
  if target.is_dir():
   findings.extend(skill_sync.audit_privacy_and_policy(target, root=root))
 return findings
def audit_sqlite_quick_check_bounds(root: Path) -> list[str]:
 txt = (root / "harness/runtime/stores_parts/00.py").read_text(encoding="utf-8", errors="replace")
 return [f"stores_parts/00.py missing {m}" for m in ("SQLite format 3", ".quick-check-stamp.json", "set_progress_handler") if m not in txt]
def audit_migrate_to_user_routing(root: Path) -> list[str]:
 ul = (root / "harness/runtime/user_layer.py").read_text(encoding="utf-8", errors="replace")
 cli = (root / "installer/cli.py").read_text(encoding="utf-8", errors="replace")
 return ([] if '"bootstrap.py"' in ul else ["user_layer.py missing bootstrap.py"]) + ([] if "_is_migrate_request" in cli else ["installer/cli.py missing _is_migrate_request"])
def audit_grok_compat_dedup(root: Path) -> list[str]:
 glc = (root / "harness/runtime/grok_lean_config.py").read_text(encoding="utf-8", errors="replace")
 mcp = (root / "harness/runtime/mcp_policy.py").read_text(encoding="utf-8", errors="replace")
 return ([] if "def merge_project_grok_config" in glc else ["grok_lean_config.py missing merge_project_grok_config"]) + ([] if "def audit_grok_mcp_shadowing" in mcp else ["mcp_policy.py missing audit_grok_mcp_shadowing"])
def audit_map_and_l1_catalog_parity(root: Path) -> list[str]:
 """Enforce harness-map.md freshness and level-1-catalog.md parity (#752)."""
 if str(root) not in sys.path:
  sys.path.insert(0, str(root))
 from scripts.ci.validate_skills import check_harness_map_and_l1_catalog_parity
 return check_harness_map_and_l1_catalog_parity(root)
def audit_brand_manifest(root: Path) -> list[str]:
 """Verify docs/brand/brand-manifest.json SVG paths, SHA-256 digests, and viewBox (#860)."""
 brand_dir = root / "docs" / "brand"
 manifest_path = brand_dir / "brand-manifest.json"
 if not manifest_path.is_file():
  return ["missing docs/brand/brand-manifest.json"]
 try:
  manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
 except (OSError, UnicodeError, json.JSONDecodeError) as exc:
  return [f"docs/brand/brand-manifest.json invalid JSON: {exc}"]
 if not isinstance(manifest, dict):
  return ["docs/brand/brand-manifest.json root must be an object"]
 entries: list[tuple[str, dict[str, Any]]] = []
 first_party = manifest.get("first_party")
 if isinstance(first_party, dict):
  for brand_key, brand_val in first_party.items():
   if not isinstance(brand_val, dict):
    continue
   assets = brand_val.get("assets")
   if isinstance(assets, dict):
    for asset_key, asset_val in assets.items():
     if isinstance(asset_val, dict):
      entries.append((f"first_party.{brand_key}.{asset_key}", asset_val))
 clients = manifest.get("clients")
 if isinstance(clients, dict):
  for client_key, client_val in clients.items():
   if isinstance(client_val, dict):
    entries.append((f"clients.{client_key}", client_val))
 if not entries:
  return ["docs/brand/brand-manifest.json contains no verifiable assets"]
 findings: list[str] = []
 for label, entry in entries:
  rel = str(entry.get("path") or "").strip()
  expected_sha = str(entry.get("sha256") or "").strip()
  expected_vb = str(entry.get("viewBox") or "").strip()
  if not rel or not expected_sha or not expected_vb:
   findings.append(f"brand-manifest:{label}: missing path, sha256, or viewBox")
   continue
  asset_path = brand_dir / rel
  if not asset_path.is_file():
   findings.append(f"brand-manifest:{label}: missing file docs/brand/{rel}")
   continue
  raw = asset_path.read_bytes()
  actual_sha = hashlib.sha256(raw).hexdigest()
  if actual_sha != expected_sha:
   findings.append(f"brand-manifest:{label}: sha256 mismatch for {rel}")
  svg_text = raw.decode("utf-8", errors="replace")
  vb_match = re.search(r"viewBox=[\"']([^\"']+)[\"']", svg_text)
  if not vb_match or vb_match.group(1) != expected_vb:
   findings.append(f"brand-manifest:{label}: viewBox mismatch for {rel}")
 return findings
def audit_marketplace_parity(root: Path) -> list[str]:
 """Verify .claude-plugin/marketplace.json matches live harness/skills and addons routers."""
 findings: list[str] = []
 mp_path = root / ".claude-plugin" / "marketplace.json"
 if not mp_path.is_file():
  return ["missing .claude-plugin/marketplace.json"]
 try:
  doc = json.loads(mp_path.read_text(encoding="utf-8"))
 except (OSError, UnicodeError, json.JSONDecodeError) as exc:
  return [f".claude-plugin/marketplace.json invalid JSON: {exc}"]
 if not isinstance(doc, dict) or not isinstance(doc.get("plugins"), list):
  return [".claude-plugin/marketplace.json missing plugins list"]
 by_name = {p.get("name"): p for p in doc["plugins"] if isinstance(p, dict) and isinstance(p.get("name"), str)}
 for plugin_name, base_rel in (("chaos-engine-core", "harness/skills"), ("chaos-engine-addons", "addons")):
  plugin = by_name.get(plugin_name)
  if plugin is None or not isinstance(plugin.get("skills"), list):
   findings.append(f"marketplace.json missing plugin '{plugin_name}' skills list")
   continue
  declared = [str(s) for s in plugin["skills"]]
  if len(declared) != len(set(declared)):
   seen: set[str] = set()
   dups = sorted({s for s in declared if s in seen or seen.add(s)})
   findings.append(f"marketplace.json '{plugin_name}' duplicate skills: {dups}")
  base = root / base_rel
  live = sorted(f"./{p.name}" for p in base.iterdir() if p.is_dir() and not p.name.startswith(".") and (p / "SKILL.md").is_file()) if base.is_dir() else []
  missing = sorted(set(live) - set(declared))
  extra = sorted(set(declared) - set(live))
  if missing:
   findings.append(f"marketplace.json '{plugin_name}' missing live routers: {missing}")
  if extra:
   findings.append(f"marketplace.json '{plugin_name}' lists stale routers: {extra}")
  if not missing and not extra and declared != live:
   findings.append(f"marketplace.json '{plugin_name}' skills list is not sorted")
 addons_dir = root / "addons"
 if addons_dir.is_dir():
  for p in sorted(addons_dir.iterdir()):
   if p.is_dir() and not p.name.startswith(".") and not (p / "SKILL.md").is_file():
    findings.append(f"addons/{p.name} missing router SKILL.md (required for marketplace parity)")
 return findings
def run_self_review(root: Path = ROOT) -> dict[str, Any]:
 """Run all deterministic repository self-review invariants."""
 resolved = Path(root).resolve()
 checks = {
  "workflow_sha_pins": audit_workflow_sha_pins(resolved),
  "map_and_l1_catalog_parity": audit_map_and_l1_catalog_parity(resolved),
  "marketplace_parity": audit_marketplace_parity(resolved),
  "skill_entrypoints_and_links": audit_skill_entrypoints_and_links(resolved),
  "skill_scripts_discoverability": audit_skill_scripts_discoverability(resolved),
  "shard_timings_compactness": audit_shard_timings_compactness(resolved),
  "user_scope_config_paths": audit_user_scope_config_paths(resolved),
  "attribution_and_credits_resilience": audit_attribution_and_credits_resilience(resolved),
  "installer_resilience_and_pipe_hints": audit_installer_resilience_and_pipe_hints(resolved),
  "portable_privacy": audit_portable_privacy(resolved),
  "sqlite_quick_check_bounds": audit_sqlite_quick_check_bounds(resolved),
  "migrate_to_user_routing": audit_migrate_to_user_routing(resolved),
  "grok_compat_dedup": audit_grok_compat_dedup(resolved),
  "brand_manifest": audit_brand_manifest(resolved),
 }
 total = sum(len(items) for items in checks.values())
 return {
  "status": "PASS" if total == 0 else "FAIL",
  "total_findings": total,
  "checks": checks,
 }
def main(argv: list[str] | None = None) -> int:
 parser = argparse.ArgumentParser(description=__doc__)
 parser.add_argument("--root", type=Path, default=ROOT)
 parser.add_argument("--strict", action="store_true")
 parser.add_argument("--json", action="store_true")
 args = parser.parse_args(argv)
 report = run_self_review(args.root)
 if args.json:
  print(json.dumps(report, indent=2))
 else:
  print(f"harness-self-review: {report['status']} ({report['total_findings']} findings)")
  for name, items in report["checks"].items():
   for item in items:
    print(f"  [{name}] {item}")
 if args.strict and report["total_findings"] > 0:
  return 1
 return 0
if __name__ == "__main__":
 raise SystemExit(main())
