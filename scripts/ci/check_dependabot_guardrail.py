#!/usr/bin/env python3
"""Lint .github/dependabot.yml grouping/PR-limit & workflow concurrency for single-runner repos (#1479)."""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path

DEFAULT_MAX_OPEN_PRS = 3

def _strip_yaml_comment(raw: str) -> str:
 q = ""
 for i, ch in enumerate(raw):
  if q:
   if ch == q: q = ""
  elif ch in {"'", '"'}: q = ch
  elif ch == "#" and (i == 0 or raw[i - 1].isspace()): return raw[:i].rstrip()
 return raw.rstrip()

def _parse_updates_fallback(text: str) -> list[dict[str, object]]:
 """Indent-aware stdlib parser for Dependabot v2 updates entries when PyYAML is absent."""
 entries: list[dict[str, object]] = []
 cur: dict[str, object] | None = None
 in_updates = False
 item_indent: int | None = None
 in_groups_indent: int | None = None
 for raw in text.splitlines():
  s = _strip_yaml_comment(raw)
  if not s.strip(): continue
  indent = len(s) - len(s.lstrip(" "))
  st = s.strip()
  if indent == 0:
   in_updates = st.startswith("updates:")
   item_indent, in_groups_indent = None, None
   continue
  if not in_updates: continue
  if in_groups_indent is not None:
   if indent > in_groups_indent and cur is not None: cur["groups"] = True
   else: in_groups_indent = None
  if st.startswith("- ") and (item_indent is None or indent == item_indent):
   item_indent = indent
   in_groups_indent = None
   if cur is not None: entries.append(cur)
   cur = {"package-ecosystem": "", "open-pull-requests-limit": None, "groups": False}
   st = st[2:].strip()
  if cur is None: continue
  if st.startswith("package-ecosystem:"): cur["package-ecosystem"] = st.split(":", 1)[1].strip().strip("'\"")
  elif st.startswith("open-pull-requests-limit:"):
   val = st.split(":", 1)[1].strip()
   cur["open-pull-requests-limit"] = int(val) if val.isdigit() else val
  elif st.startswith("groups:"):
   rest = st.split(":", 1)[1].strip()
   if rest and rest != "{}": cur["groups"] = True
   elif not rest: in_groups_indent = indent
 if cur is not None: entries.append(cur)
 return entries

def lint_dependabot_config(text: str, *, max_open_prs: int = DEFAULT_MAX_OPEN_PRS) -> list[str]:
 """Return guardrail findings for a .github/dependabot.yml targeting single self-hosted runners."""
 findings: list[str] = []
 updates: list[dict[str, object]] = []
 try:
  import yaml
 except ImportError:
  updates = _parse_updates_fallback(text)
 else:
  try: doc = yaml.safe_load(text)
  except Exception as exc: return [f"dependabot.yml: invalid YAML: {exc}"]
  if isinstance(doc, dict) and isinstance(doc.get("updates"), list):
   updates = [u for u in doc["updates"] if isinstance(u, dict)]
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
 """Check top-level workflow concurrency defines enabled cancel-in-progress (not false)."""
 try:
  import yaml
 except ImportError:
  pass
 else:
  try: doc = yaml.safe_load(text)
  except Exception as exc: return [f"{name}: invalid YAML: {exc}"]
  if not isinstance(doc, dict) or not isinstance(doc.get("concurrency"), dict):
   return [f"{name}: missing top-level `concurrency:` mapping (superseded Dependabot runs can starve single runner)"]
  cip = doc["concurrency"].get("cancel-in-progress")
  if cip is None or cip is False or (isinstance(cip, str) and cip.strip().casefold() == "false"):
   return [f"{name}: top-level concurrency missing enabled `cancel-in-progress`"]
  return []
 in_conc = saw_conc = False
 for raw in text.splitlines():
  s = _strip_yaml_comment(raw)
  if not s.strip(): continue
  indent = len(s) - len(s.lstrip(" "))
  st = s.strip()
  if indent == 0:
   in_conc = st.startswith("concurrency:")
   if in_conc: saw_conc = True
   continue
  if in_conc and st.startswith("cancel-in-progress:"):
   val = st.split(":", 1)[1].strip().strip("'\"").casefold()
   if val and val != "false": return []
   return [f"{name}: top-level concurrency `cancel-in-progress` is disabled"]
 if not saw_conc:
  return [f"{name}: missing top-level `concurrency:` block (superseded Dependabot runs can starve single runner)"]
 return [f"{name}: top-level concurrency block missing `cancel-in-progress`"]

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
