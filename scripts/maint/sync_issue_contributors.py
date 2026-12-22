#!/usr/bin/env python3
"""Sync CONTRIBUTORS.md from all issue openers, commenters, and aliases (#709)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.credits import (  # noqa: E402
    DEFAULT_REPO,
    detect_duplicate_accounts,
    gh_json,
    is_bot_account,
    load_contributor_aliases,
    override_for_login,
    resolve_account_merge,
)

def _paginated_rows(endpoint: str) -> list[dict[str, Any]]:
    data = gh_json(["api", "--paginate", "--slurp", endpoint], timeout=60.0)
    return [r for page in (data if isinstance(data, list) else []) for r in (page if isinstance(page, list) else [page]) if isinstance(r, dict)]

def build_contributors_markdown(repo: str, root: Path = ROOT) -> str:
    al = load_contributor_aliases(root)
    ia, ov = al.get("issueAliases") or {}, al.get("userOverrides") or {}
    issues = {r["number"]: r for r in _paginated_rows(f"repos/{repo}/issues?state=all&per_page=100") if not r.get("pull_request") and isinstance(r.get("number"), int)}
    comments = _paginated_rows(f"repos/{repo}/issues/comments?per_page=100")
    people: dict[str, dict[str, Any]] = {}

    def rec(lg: str, num: int, role: str, uid: Any = None, nm: str = "", ut: str = "") -> None:
        raw_cl = lg.strip()
        if not raw_cl or is_bot_account(raw_cl, ut):
            return
        cl = resolve_account_merge(raw_cl, al)
        if not cl or is_bot_account(cl, ut):
            return
        merged = cl.casefold() != raw_cl.casefold()
        e = people.setdefault(
            cl.casefold(),
            {"login": cl, "id": None if merged else uid, "name": "" if merged else nm, "opened": set(), "commented": set(), "credited": set()},
        )
        if not merged:
            e["name"], e["id"] = e["name"] or nm, e["id"] or uid
        else:
            e["credited"].add(num)
        e[role].add(num)

    for n, issue in issues.items():
        u = issue.get("user") if isinstance(issue.get("user"), dict) else {}
        rec(str(u.get("login") or ""), n, "opened", u.get("id"), "", str(u.get("type") or ""))
    for c in comments:
        t = str(c.get("issue_url") or "").rsplit("/", 1)[-1]
        if t.isdigit() and int(t) in issues and isinstance(c.get("user"), dict):
            u = c["user"]
            rec(str(u.get("login") or ""), int(t), "commented", u.get("id"), "", str(u.get("type") or ""))
    for ns, items in ia.items():
        if str(ns).isdigit() and isinstance(items, list):
            for a in items:
                if isinstance(a, dict) and a.get("login"):
                    rec(str(a["login"]), int(ns), "credited", a.get("id"), str(a.get("name") or ""))
    for e in people.values():
        ov_entry = override_for_login(e["login"], ov)
        e["name"] = str(ov_entry.get("name") or e["name"] or "").strip()
        e["id"] = e["id"] or ov_entry.get("id")
        if not e["name"]:
            try:
                p = gh_json(["api", f"users/{e['login']}"])
                e["name"] = str((p or {}).get("name") or "").strip() if isinstance(p, dict) else ""
            except (RuntimeError, ValueError, OSError):
                pass
        e["name"] = e["name"] or e["login"]
    fmt = lambda ns: "—" if not (s := sorted(ns)) else (f"{len(s)} issues (#{s[0]}..#{s[-1]})" if len(s) > 8 else ", ".join(f"#{n}" for n in s))
    lines = ["# Contributors", "", f"Human contributors across issues in `{repo}` (`python3 scripts/maint/sync_issue_contributors.py --write`).", "", "| GitHub Handle | Name | Opened | Commented | Aliases |", "|---|---|---:|---:|---:|"]
    for e in sorted(people.values(), key=lambda x: (-(len(x["opened"]) + len(x["commented"]) + len(x["credited"])), x["login"].casefold())):
        lines.append(f"| [@{e['login']}](https://github.com/{e['login']}) | {e['name']} | {fmt(e['opened'])} | {fmt(e['commented'])} | {fmt(e['credited'])} |")
    return "\n".join(lines) + "\n"

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", default=DEFAULT_REPO)
    p.add_argument("--output", type=Path, default=ROOT / "CONTRIBUTORS.md")
    p.add_argument("--write", action="store_true")
    p.add_argument("--check", action="store_true")
    a = p.parse_args(argv)
    if a.check:
        if not a.output.is_file():
            return 1
        body = a.output.read_text(encoding="utf-8")
        if "| GitHub Handle |" not in body:
            return 1
        merges = (load_contributor_aliases(ROOT).get("accountMerges") or {})
        for old_login in merges:
            if f"@{old_login}" in body:
                return 1
        rows = [{"login": m, "name": m} for m in __import__("re").findall(r"@([A-Za-z0-9-]+)\]\(", body)]
        if detect_duplicate_accounts(rows):
            return 1
        return 0
    out = build_contributors_markdown(a.repo, ROOT)
    if a.write:
        a.output.write_text(out, encoding="utf-8")
        print(f"wrote {a.output} ({len(out.splitlines())} lines)")
    else:
        print(out, end="")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
