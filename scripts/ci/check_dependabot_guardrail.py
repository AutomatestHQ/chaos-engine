#!/usr/bin/env python3
"""Lint .github/dependabot.yml grouping/PR-limit & workflow concurrency for single-runner repos (#1479)."""
from __future__ import annotations
import argparse, json, re, sys
from pathlib import Path

DEFAULT_MAX_OPEN_PRS = 3

def _parse_updates_fallback(text: str) -> list[dict[str, object]]:
 """Minimal stdlib parser for Dependabot v2 updates entries when PyYAML is absent."""
 entries: list[dict[str, object]] = []
 cur: dict[str, object] | None = None
 in_updates = False
 for raw in text.splitlines():
  s = raw.split("#", 1)[0].rstrip()
  if not s.strip(): continue
  indent = len(s) - len(s.lstrip(" "))
  st = s.strip()
  if indent == 0:
   in_updates = st.startswith("updates:")
   continue
  if not in_updates: continue
  if st.startswith("- "):
   if cur is not None: entries.append(cur)
   cur = {"package-ecosystem": "", "open-pull-requests-limit": None, "groups": False}
   st = st[2:].strip()
  if cur is None: continue
  if st.startswith("package-ecosystem:"): cur["package-ecosystem"] = st.split(":", 1)[1].strip().strip("'\"")
  elif st.startswith("open-pull-requests-limit:"):
   val = st.split(":", 1)[1].strip()
   cur["open-pull-requests-limit"] = int(val) if val.isdigit() else val
  elif st.startswith("groups:"): cur["groups"] = True
 if cur is not None: entries.append(cur)
 return entries

def lint_dependabot_config(text: str, *, max_open_prs: int = DEFAULT_MAX_OPEN_PRS) -> list[str]:
 """Return guardrail findings for a .github/dependabot.yml targeting single self-hosted runners."""
 findings: list[str] = []
 updates: list[dict[str, object]] = []
 try:
  import yaml
  doc = yaml.safe_load(text)
  if isinstance(doc, dict) and isinstance(doc.get("updates"), list):
   updates = [u for u in doc["updates"] if isinstance(u, dict)]
 except Exception:
  updates = _parse_updates_fallback(text)
 if not updates:
  return ["dependabot.yml: no updates entries found"]
 for idx, entry in enumerate(updates, 1):
  eco = str(entry.get("package-ecosystem") or f"entry#{idx}")
  grp = entry.get("groups")
  if not grp or (isinstance(grp, dict) and len(grp) == 0):
   findings.append(f"dependabot.yml[{eco}]: missing `groups` (unbounded PR storm risk on single self-hosted runner)")
  lim = entry.get("open-pull-requests-limit")
  if lim is None or isinstance(lim, bool) or not isinstance(lim, int) or lim > max_open_prs or lim < 1:
   findings.append(f"dependabot.yml[{eco}]: open-pull-requests-limit={lim!r} must be bounded in 1..{max_open_prs}")
 return findings

def lint_workflow_concurrency(text: str, *, name: str = "workflow.yml") -> list[str]:
 """Check that PR workflows define concurrency with cancel-in-progress to drop superseded Dependabot runs."""
 if not re.search(r"(?m)^concurrency\s*:", text):
  return [f"{name}: missing top-level `concurrency:` block (superseded Dependabot runs can starve single runner)"]
 if not re.search(r"(?m)^\s+cancel-in-progress\s*:", text):
  return [f"{name}: concurrency block missing `cancel-in-progress`"]
 return []

def main(argv: list[str] | None = None) -> int:
 ap = argparse.ArgumentParser(description=__doc__)
 ap.add_argument("dependabot", nargs="?", default=".github/dependabot.yml")
 ap.add_argument("--max-open-prs", type=int, default=DEFAULT_MAX_OPEN_PRS)
 ap.add_argument("--workflow", action="append", default=[])
 ap.add_argument("--json", action="store_true")
 args = ap.parse_args(argv)
 dp = Path(args.dependabot)
 findings = lint_dependabot_config(dp.read_text(encoding="utf-8"), max_open_prs=args.max_open_prs) if dp.is_file() else [f"missing {dp}"]
 for wf in args.workflow:
  wp = Path(wf)
  findings.extend(lint_workflow_concurrency(wp.read_text(encoding="utf-8"), name=wp.name) if wp.is_file() else [f"missing {wp}"])
 if args.json:
  print(json.dumps({"ok": not findings, "findings": findings}))
 else:
  for f in findings: print(f, file=sys.stderr)
 return 0 if not findings else 1

if __name__ == "__main__": raise SystemExit(main())
