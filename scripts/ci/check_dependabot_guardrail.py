#!/usr/bin/env python3
"""Lint .github/dependabot.yml grouping/PR-limit & workflow concurrency for single-runner repos (#1479)."""
from __future__ import annotations
import argparse, json, re, shutil, subprocess, sys  # nosec B404 - optional gh CLI probe for --check-alerts
from pathlib import Path
from typing import Callable

DEFAULT_MAX_OPEN_PRS = 3
DEFAULT_ACTIVE_REPOS: tuple[str, ...] = (
 "AutomatestHQ/chaos-engine",
 "AutomatestHQ/chaos-terminal",
 "AutomatestHQ/chaos-control",
 "MohabMohie/chaos-hub",
 "AutomatestHQ/chaos-vr",
 "AutomatestHQ/chaos-cut",
 "MohabMohie/automatest-website",
 "AutomatestHQ/automatest-brain",
 "AutomatestHQ/omg-brain",
 "ShaftHQ/SHAFT_ENGINE",
)
_REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9_.-]*[A-Za-z0-9])?/[A-Za-z0-9_.-]+$")
_HTTP_204_RE = re.compile(r"^HTTP/\S+\s+204(?:\s|$)")
_EMPTY_GROUP_VALS = frozenset({"{}", "[]", "null", "~", "false"})
_DISABLED_CIP_VALS = frozenset({"", "false", "0", "null", "~"})
_YAML_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+\s*:")
_INLINE_CIP_RE = re.compile(r"(?i)cancel-in-progress\s*:\s*([^,}\s]+)")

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
  if st.startswith("- ") and (item_indent is None or indent == item_indent) and _YAML_KEY_RE.match(st[2:].strip()):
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
   if rest and rest.casefold() not in _EMPTY_GROUP_VALS: cur["groups"] = True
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
  if cip in (None, False, 0) or (isinstance(cip, str) and cip.strip().casefold() in _DISABLED_CIP_VALS):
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
   if in_conc:
    saw_conc = True
    rest = st.split(":", 1)[1].strip()
    if rest.startswith("{"):
     m = _INLINE_CIP_RE.search(rest)
     if m and m.group(1).strip("'\"").casefold() not in _DISABLED_CIP_VALS: return []
     return [f"{name}: top-level concurrency missing enabled `cancel-in-progress`"]
   continue
  if in_conc and st.startswith("cancel-in-progress:"):
   val = st.split(":", 1)[1].strip().strip("'\"").casefold()
   if val not in _DISABLED_CIP_VALS: return []
   return [f"{name}: top-level concurrency `cancel-in-progress` is disabled"]
 if not saw_conc:
  return [f"{name}: missing top-level `concurrency:` block (superseded Dependabot runs can starve single runner)"]
 return [f"{name}: top-level concurrency block missing `cancel-in-progress`"]

def _gh_check_vulnerability_alerts(repo: str) -> tuple[bool, str]:
 """Query GitHub passive Dependabot vulnerability-alerts status (HTTP 204 enabled, 404/403 disabled, #1521)."""
 parts = repo.split("/")
 if not _REPO_SLUG_RE.fullmatch(repo) or len(parts) != 2 or any(p in {".", ".."} for p in parts):
  return False, f"invalid repo slug: {repo!r}"
 gh = shutil.which("gh")
 if not gh:
  return False, "gh CLI not found on PATH"
 try:
  proc = subprocess.run(  # nosec B603 - fixed gh api argv, no shell
   [gh, "api", "-i", f"repos/{repo}/vulnerability-alerts"],
   capture_output=True,
   text=True,
   check=False,
   timeout=15,
  )
 except (OSError, subprocess.SubprocessError) as exc:
  return False, f"gh api error: {exc}"
 first_line = (proc.stdout or proc.stderr or "").splitlines()[:1]
 header = first_line[0].strip() if first_line else f"rc={proc.returncode}"
 if proc.returncode == 0 and _HTTP_204_RE.match(header):
  return True, header
 return False, header


def audit_vulnerability_alerts(
 repos: list[str] | tuple[str, ...] = DEFAULT_ACTIVE_REPOS,
 *,
 checker: Callable[[str], tuple[bool, str]] | None = None,
) -> list[str]:
 """Return findings for any active repo with passive Dependabot vulnerability alerts disabled (#1521)."""
 fn = checker or _gh_check_vulnerability_alerts
 findings: list[str] = []
 for repo in repos:
  slug = str(repo or "").strip()
  if not slug:
   continue
  enabled, detail = fn(slug)
  if not enabled:
   findings.append(
    f"vulnerability-alerts[{slug}]: passive Dependabot vulnerability alerts disabled or unreachable ({detail}); "
    f"enable via `gh api -X PUT repos/{slug}/vulnerability-alerts` (0 runner minutes, 0 auto-PRs)"
   )
 return findings


def main(argv: list[str] | None = None) -> int:
 ap = argparse.ArgumentParser(description=__doc__)
 ap.add_argument("dependabot", nargs="?", default=".github/dependabot.yml")
 ap.add_argument("--max-open-prs", type=int, default=DEFAULT_MAX_OPEN_PRS)
 ap.add_argument("--workflow", action="append", default=[])
 ap.add_argument("--check-alerts", action="store_true", help="Audit passive Dependabot vulnerability alerts across active repos (#1521)")
 ap.add_argument("--repo", action="append", default=[], help="Target repo OWNER/NAME for --check-alerts (repeatable; defaults to ecosystem active repos)")
 ap.add_argument("--json", action="store_true")
 args = ap.parse_args(argv)
 findings: list[str] = []
 if args.check_alerts:
  target_repos = args.repo or list(DEFAULT_ACTIVE_REPOS)
  findings.extend(audit_vulnerability_alerts(target_repos))
 else:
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
