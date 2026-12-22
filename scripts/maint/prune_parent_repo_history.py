#!/usr/bin/env python3
"""Dry-run audit, 4-tier retroactive attribution DAG rewriter, and parent-repo history pruning (#709, #721)."""
from __future__ import annotations

import argparse
import bisect
import json
import os
import re
import shutil
import subprocess  # nosec B404
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.credits import (  # noqa: E402
    DEFAULT_REPO,
    build_consolidation_maps,
    deduplicate_contributors,
    expand_consolidated_issue_numbers,
    gh_json,
    is_bot_account,
    load_contributor_aliases,
    noreply_email,
    override_for_login,
    resolve_account_merge,
)

LEGACY_TAG_PREFIX = "0.4.20261115."
RETAIN_PATHS = (
    "AGENTS.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "CONTRIBUTORS.md",
    "GEMINI.md",
    "LICENSE",
    ".mailmap",
    "README.md",
    "THIRD_PARTY_NOTICES.md",
    "VERSION",
    "chaosengine_harness.py",
    "install.ps1",
    "install.sh",
    "package.json",
    "pyproject.toml",
    ".chaos-engine",
    ".github",
    ".gitignore",
    "addons",
    "agent-plugins/chaos-engine",
    "chaos-engine",
    "docs",
    "harness",
    "installer",
    "scripts",
    "skills",
    "tests",
)
_ISSUE_TOKEN_RE = re.compile(r"(?:(?<![A-Za-z0-9_])#(\d+)|\bissue\s+#?(\d+)\b)", re.IGNORECASE)
_COAUTHOR_RE = re.compile(r"(?im)^Co-authored-by:\s*(.+?)\s*<([^>\s]+)>\s*$")
_NOREPLY_RE = re.compile(r"^(?:(\d+)\+)?([^@]+)@users\.noreply\.github\.com$", re.IGNORECASE)

def _author_counts(repo: Path, extra: tuple[str, ...] = ()) -> Counter[str]:
    counts: Counter[str] = Counter()
    seen: set[str] = set()
    for line in subprocess.check_output(
        ["git", "log", "-m", "--format=%H\t%ae\t%an", "HEAD", *extra],
        cwd=repo,
        text=True,
        encoding="utf-8",
        errors="replace",
    ).splitlines():
        p = line.split("\t", 2)
        if len(p) == 3 and p[0] not in seen:
            seen.add(p[0])
            counts[f"{p[2]} <{p[1]}>"] += 1
    return counts

def analyze_history(repo: Path) -> dict[str, object]:
    all_a, kept_a = _author_counts(repo), _author_counts(repo, ("--", *RETAIN_PATHS))
    tags = subprocess.check_output(["git", "tag", "--list"], cwd=repo, text=True, encoding="utf-8").splitlines()
    tot, ret = sum(all_a.values()), sum(kept_a.values())
    return {
        "totalCommits": tot,
        "retainedCommits": ret,
        "prunedCommits": max(0, tot - ret),
        "retainedAuthors": dict(kept_a.most_common()),
        "prunedParentRepoOnlyAuthors": {a: c for a, c in all_a.items() if a not in kept_a},
        "legacyTags": sorted(t for t in tags if t.startswith(LEGACY_TAG_PREFIX)),
    }

def _parse_iso_epoch(ts: str | None) -> int:
    if not ts:
        return 0
    return int(datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc).timestamp())

def _canonical_person(
    login: str,
    aliases: dict[str, Any],
    *,
    uid: Any = None,
    name: str = "",
) -> dict[str, Any] | None:
    resolved_login = resolve_account_merge(login, aliases)
    if not resolved_login or is_bot_account(resolved_login):
        return None
    ov = override_for_login(resolved_login, aliases.get("userOverrides") or {})
    final_id = ov.get("id") or (uid if resolved_login.casefold() == login.strip().casefold() else None)
    final_name = str(ov.get("name") or (name if resolved_login.casefold() == login.strip().casefold() else "") or resolved_login).strip()
    email = noreply_email(resolved_login, final_id or "")
    return {
        "login": resolved_login,
        "id": int(final_id) if str(final_id or "").isdigit() else None,
        "name": final_name,
        "email": email,
        "trailer": f"Co-authored-by: {final_name} <{email}>",
    }

def parse_mailmap(text: str) -> dict[tuple[str, str], tuple[str, str]]:
    """Parse all 4 gitmailmap(5) shapes into {(commit_name_cf, commit_email_cf): (proper_name, proper_email)}."""
    mapping: dict[tuple[str, str], tuple[str, str]] = {}
    email_re = re.compile(r"<([^<>]+)>")
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        matches = list(email_re.finditer(line))
        if len(matches) == 1:
            m0 = matches[0]
            proper_name = line[: m0.start()].strip()
            commit_email = m0.group(1).strip()
            if proper_name and commit_email:
                mapping[("", commit_email.casefold())] = (proper_name, commit_email)
        elif len(matches) >= 2:
            m0, m1 = matches[0], matches[1]
            proper_name = line[: m0.start()].strip()
            proper_email = m0.group(1).strip()
            commit_name = line[m0.end() : m1.start()].strip()
            commit_email = m1.group(1).strip()
            if commit_email and proper_email:
                mapping[(commit_name.casefold(), commit_email.casefold())] = (proper_name, proper_email)
    return mapping

def load_mailmap(repo: Path) -> dict[tuple[str, str], tuple[str, str]]:
    path = Path(repo) / ".mailmap"
    if not path.is_file():
        return {}
    return parse_mailmap(path.read_text(encoding="utf-8", errors="replace"))

def normalize_git_identity(
    name: str,
    email: str,
    *,
    mailmap: dict[tuple[str, str], tuple[str, str]],
    aliases: dict[str, Any],
    is_committer: bool = False,
) -> tuple[str, str]:
    """Normalize primary author/committer header via .mailmap -> emailAliases -> noreply."""
    cur_name = name.strip()
    cur_email = email.strip()
    if is_committer and cur_name == "GitHub" and cur_email.casefold() == "noreply@github.com":
        return ("GitHub", "noreply@github.com")

    mapped = mailmap.get((cur_name.casefold(), cur_email.casefold())) or mailmap.get(("", cur_email.casefold()))
    if mapped is not None:
        m_name, m_email = mapped
        if m_name:
            cur_name = m_name
        if m_email:
            cur_email = m_email

    email_aliases = {str(k).strip().casefold(): str(v).strip() for k, v in (aliases.get("emailAliases") or {}).items() if k and v}
    alias_login = email_aliases.get(cur_email.casefold())
    if alias_login:
        person = _canonical_person(alias_login, aliases, name=cur_name)
        if person:
            return (person["name"], person["email"])

    m = _NOREPLY_RE.match(cur_email)
    if m:
        uid_str, login = m.group(1) or "", m.group(2)
        person = _canonical_person(login, aliases, uid=uid_str or None, name=cur_name)
        if person:
            return (person["name"], person["email"])

    return (cur_name, cur_email)

def _canonicalize_existing_trailer(name: str, email: str, aliases: dict[str, Any]) -> dict[str, Any] | None:
    em = email.strip()
    m = _NOREPLY_RE.match(em)
    if m:
        uid_str, login = m.group(1) or "", m.group(2)
        if is_bot_account(login):
            return None
        return _canonical_person(login, aliases, uid=uid_str or None, name=name)
    local = em.split("@", 1)[0]
    if is_bot_account(local) or is_bot_account(name) or "grokbot.com" in em.casefold():
        return None
    email_aliases = {str(k).strip().casefold(): str(v).strip() for k, v in (aliases.get("emailAliases") or {}).items() if k and v}
    alias_login = email_aliases.get(em.casefold())
    if alias_login:
        return _canonical_person(alias_login, aliases, name=name)
    merged = resolve_account_merge(name.strip(), aliases)
    if merged.casefold() != name.strip().casefold():
        return _canonical_person(merged, aliases)
    ov = aliases.get("userOverrides") or {}
    for canonical_login, meta in ov.items():
        if isinstance(meta, dict) and str(meta.get("name") or "").strip().casefold() == name.strip().casefold():
            return _canonical_person(canonical_login, aliases)
    nm = name.strip()
    return {"login": nm.casefold() or em.casefold(), "id": None, "name": nm, "email": em, "trailer": f"Co-authored-by: {nm} <{em}>"}

def _rewrite_commit_message(
    message: str,
    added_people: list[dict[str, Any]],
    aliases: dict[str, Any],
    *,
    primary_author_email: str = "",
    primary_author_login: str = "",
) -> str:
    body_lines: list[str] = []
    candidates: list[dict[str, Any]] = []
    for line in message.splitlines():
        m = _COAUTHOR_RE.match(line)
        if m:
            canon = _canonicalize_existing_trailer(m.group(1), m.group(2), aliases)
            if canon:
                candidates.append(canon)
            continue
        body_lines.append(line)
    for person in added_people:
        if person and person.get("trailer"):
            candidates.append(person)
    ex_logins = {primary_author_login.strip().casefold()} if primary_author_login.strip() else set()
    ex_emails = {primary_author_email.strip().casefold()} if primary_author_email.strip() else set()
    unique = deduplicate_contributors(candidates, exclude_logins=ex_logins, exclude_emails=ex_emails)
    while body_lines and not body_lines[-1].strip():
        body_lines.pop()
    if not unique:
        return "\n".join(body_lines) + "\n"
    ordered = sorted((str(c["trailer"]) for c in unique), key=str.casefold)
    return "\n".join(body_lines) + "\n\n" + "\n".join(ordered) + "\n"

def _extract_issue_numbers(text: str, valid_issues: set[int]) -> list[int]:
    found: list[int] = []
    for m in _ISSUE_TOKEN_RE.finditer(text or ""):
        raw = m.group(1) or m.group(2)
        if raw and raw.isdigit():
            num = int(raw)
            if num in valid_issues and num not in found:
                found.append(num)
    return found

def _read_git_commits(repo: Path, base_rev: str | None) -> list[dict[str, Any]]:
    rev_spec = f"{base_rev}^..HEAD" if base_rev else "HEAD"
    probe = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{base_rev}^"], cwd=repo, capture_output=True, text=True, check=False) if base_rev else None
    if base_rev and (probe is None or probe.returncode != 0):
        rev_spec = f"{base_rev}..HEAD"
    fmt = "%H%x1f%P%x1f%T%x1f%an%x1f%ae%x1f%ad%x1f%cn%x1f%ce%x1f%cd%x1f%B%x1e"
    out = subprocess.check_output(["git", "log", "--reverse", "--topo-order", "--date=raw", f"--format={fmt}", rev_spec], cwd=repo, text=True, encoding="utf-8", errors="replace")
    rows: list[dict[str, Any]] = []
    if base_rev and (probe is None or probe.returncode != 0):
        root_out = subprocess.check_output(["git", "log", "-n", "1", "--date=raw", f"--format={fmt}", base_rev], cwd=repo, text=True, encoding="utf-8", errors="replace")
        out = root_out + out
    seen: set[str] = set()
    for rec in out.split("\x1e"):
        rec = rec.lstrip("\n")
        if not rec.strip():
            continue
        parts = rec.split("\x1f", 9)
        if len(parts) != 10:
            continue
        sha = parts[0].strip()
        if sha in seen:
            continue
        seen.add(sha)
        ad_raw = parts[5].strip() or "0 +0000"
        cd_raw = parts[8].strip() or "0 +0000"
        at_epoch = int((ad_raw.split() or ["0"])[0])
        ct_epoch = int((cd_raw.split() or ["0"])[0])
        rows.append({
            "sha": sha,
            "parents": [p for p in parts[1].split() if p],
            "tree": parts[2].strip(),
            "authorName": parts[3],
            "authorEmail": parts[4],
            "authorTime": at_epoch,
            "authorDateRaw": ad_raw,
            "committerName": parts[6],
            "committerEmail": parts[7],
            "committerTime": ct_epoch,
            "committerDateRaw": cd_raw,
            "message": parts[9],
        })
    return rows

def plan_retroactive_attribution(
    repo: Path,
    *,
    base_rev: str | None = None,
    issues_data: list[dict[str, Any]],
    comments_data: list[dict[str, Any]],
    prs_data: list[dict[str, Any]] | None = None,
    pr_commits_map: dict[int, list[str]] | None = None,
    graphql_closers: dict[int, list[str]] | None = None,
) -> dict[str, Any]:
    """Build 4-tier issue -> non-merge fixing commit plan and canonical Co-authored-by attribution."""
    aliases = load_contributor_aliases(repo)
    mailmap = load_mailmap(repo)
    commits = _read_git_commits(repo, base_rev)
    commit_by_sha = {c["sha"]: c for c in commits}
    non_merge_commits = [c for c in commits if len(c["parents"]) <= 1]
    non_merge_times = [c["committerTime"] for c in non_merge_commits]
    first_sha = non_merge_commits[0]["sha"] if non_merge_commits else (commits[0]["sha"] if commits else "")

    issues_by_num = {int(r["number"]): r for r in issues_data if not r.get("pull_request") and str(r.get("number", "")).isdigit()}
    valid_issues = set(issues_by_num)
    issue_people: dict[int, dict[str, dict[str, Any]]] = {n: {} for n in valid_issues}

    def add_person(num: int, login: str, uid: Any = None, name: str = "", ut: str = "") -> None:
        if num not in issue_people or not login or is_bot_account(login, ut):
            return
        person = _canonical_person(login, aliases, uid=uid, name=name)
        if person:
            issue_people[num].setdefault(person["login"].casefold(), person)

    for num, row in issues_by_num.items():
        u = row.get("user") if isinstance(row.get("user"), dict) else {}
        add_person(num, str(u.get("login") or ""), u.get("id"), str(u.get("name") or ""), str(u.get("type") or ""))
    comments_by_num: dict[int, list[dict[str, Any]]] = {}
    for row in comments_data:
        tail = str(row.get("issue_url") or "").rsplit("/", 1)[-1]
        if tail.isdigit():
            num = int(tail)
            comments_by_num.setdefault(num, []).append(row)
            u = row.get("user") if isinstance(row.get("user"), dict) else {}
            add_person(num, str(u.get("login") or ""), u.get("id"), str(u.get("name") or ""), str(u.get("type") or ""))
    for ns, items in (aliases.get("issueAliases") or {}).items():
        if str(ns).isdigit() and isinstance(items, list):
            for entry in items:
                if isinstance(entry, dict) and entry.get("login"):
                    add_person(int(ns), str(entry["login"]), entry.get("id"), str(entry.get("name") or ""))

    children_of, parents_of = build_consolidation_maps(issues_by_num, comments_by_num, aliases.get("epicConsolidations"))
    commit_issues: dict[str, set[int]] = {c["sha"]: set() for c in commits}
    issue_to_commits: dict[int, set[str]] = {n: set() for n in valid_issues}
    tier_hits = {"tier0_consolidated": 0, "tier1": 0, "tier2": 0, "tier3": 0, "tier4": 0}

    def bind(num: int, sha: str, tier: str) -> None:
        if sha not in commit_by_sha or num not in valid_issues:
            return
        cur_sha = sha
        seen_chain: set[str] = set()
        while cur_sha in commit_by_sha and len(commit_by_sha[cur_sha]["parents"]) >= 2 and cur_sha not in seen_chain:
            seen_chain.add(cur_sha)
            p2 = commit_by_sha[cur_sha]["parents"][1]
            if p2 not in commit_by_sha:
                break
            cur_sha = p2
        target = cur_sha
        if num not in commit_issues[target]:
            commit_issues[target].add(num)
            issue_to_commits[num].add(target)
            tier_hits[tier] += 1

    # Tier 1: Direct #N / issue N tokens in commits (propagating 2-parent merge matches onto P2)
    for c in commits:
        for num in _extract_issue_numbers(c["message"], valid_issues):
            bind(num, c["sha"], "tier1")

    # Tier 2: Merged PR title/body/branch #N references -> PR commits or merge_commit_sha
    for pr in (prs_data or ()):
        if not pr.get("merged_at"):
            continue
        pr_num = int(pr.get("number") or 0)
        blob = f"{pr.get('title') or ''}\n{pr.get('body') or ''}\n{(pr.get('head') or {}).get('ref') or ''}"
        matched = _extract_issue_numbers(blob, valid_issues)
        shas = list((pr_commits_map or {}).get(pr_num) or ())
        msha = str(pr.get("merge_commit_sha") or "")
        if msha and msha not in shas:
            shas.append(msha)
        for num in matched:
            for sha in shas:
                bind(num, sha, "tier2")

    # Tier 3: GraphQL closers / ClosedEvent commit bindings
    for num, shas in (graphql_closers or {}).items():
        for sha in shas:
            bind(int(num), sha, "tier3")

    # Tier 4: Nearest-prior non-merge commit (<= closed_at + 300s) for closed-completed issues lacking binding
    closed_issues = [
        row for row in issues_by_num.values()
        if str(row.get("state") or "").casefold() == "closed"
        and (str(row.get("state_reason") or "").casefold() != "not_planned" or int(row["number"]) in parents_of)
    ]
    for row in closed_issues:
        num = int(row["number"])
        if issue_to_commits[num] or not non_merge_commits or parents_of.get(num):
            continue
        cutoff = _parse_iso_epoch(str(row.get("closed_at") or "")) + 300
        idx = bisect.bisect_right(non_merge_times, cutoff) - 1
        chosen = non_merge_commits[idx]["sha"] if idx >= 0 else first_sha
        bind(num, chosen, "tier4")

    # Tier 0: Transitive Epic-to-Child commit propagation (#731)
    for parent_epic in sorted(issue_to_commits):
        bound_shas = sorted(issue_to_commits[parent_epic])
        if not bound_shas:
            continue
        descendants = expand_consolidated_issue_numbers({parent_epic}, children_of) - {parent_epic}
        for child_num in sorted(descendants):
            if child_num not in valid_issues:
                continue
            for sha in bound_shas:
                bind(child_num, sha, "tier0_consolidated")

    planned_messages: dict[str, str] = {}
    planned_headers: dict[str, dict[str, str]] = {}
    for c in commits:
        an, ae = normalize_git_identity(c["authorName"], c["authorEmail"], mailmap=mailmap, aliases=aliases, is_committer=False)
        cn, ce = normalize_git_identity(c["committerName"], c["committerEmail"], mailmap=mailmap, aliases=aliases, is_committer=True)
        if (an, ae, cn, ce) != (c["authorName"], c["authorEmail"], c["committerName"], c["committerEmail"]):
            planned_headers[c["sha"]] = {
                "authorName": an,
                "authorEmail": ae,
                "committerName": cn,
                "committerEmail": ce,
            }
        m_nr = _NOREPLY_RE.match(ae)
        pa_login = resolve_account_merge(m_nr.group(2), aliases) if m_nr else ""
        people: list[dict[str, Any]] = []
        for num in sorted(commit_issues[c["sha"]]):
            people.extend(issue_people.get(num, {}).values())
        new_msg = _rewrite_commit_message(
            c["message"],
            people,
            aliases,
            primary_author_email=ae,
            primary_author_login=pa_login,
        )
        if new_msg != c["message"]:
            planned_messages[c["sha"]] = new_msg

    # Verify all closed human contributors are covered in planned commit messages or primary author
    credited_emails_by_issue: dict[int, set[str]] = {}
    for c in commits:
        msg = planned_messages.get(c["sha"], c["message"])
        emails = {m.group(2).casefold() for m in _COAUTHOR_RE.finditer(msg)}
        hdr = planned_headers.get(c["sha"])
        ae_norm = (hdr["authorEmail"] if hdr else c["authorEmail"]).strip().casefold()
        if ae_norm:
            emails.add(ae_norm)
        for num in commit_issues[c["sha"]]:
            credited_emails_by_issue.setdefault(num, set()).update(emails)

    uncredited: list[dict[str, Any]] = []
    for row in closed_issues:
        num = int(row["number"])
        covered = credited_emails_by_issue.get(num, set())
        for p in issue_people.get(num, {}).values():
            if p["email"].casefold() not in covered:
                uncredited.append({"issue": num, "login": p["login"], "email": p["email"]})

    rewritten_shas = planned_messages.keys() | planned_headers.keys()
    return {
        "totalCommits": len(commits),
        "rewrittenCommitCount": len(rewritten_shas),
        "rewrittenHeaderCount": len(planned_headers),
        "closedCompletedIssues": len(closed_issues),
        "tierHits": tier_hits,
        "uncreditedClosedIssueContributors": uncredited,
        "plannedMessages": planned_messages,
        "plannedHeaders": planned_headers,
        "commits": commits,
    }

def rewrite_attribution_dag(repo: Path, plan: dict[str, Any], *, target_ref: str = "refs/heads/main") -> str:
    """Pure-Python topological git commit-tree DAG rewriter preserving trees, timestamps, and merges."""
    sha_map: dict[str, str] = {}
    head_out = ""
    planned_headers = plan.get("plannedHeaders") or {}
    for c in plan["commits"]:
        old_sha = c["sha"]
        new_parents = [sha_map.get(p, p) for p in c["parents"]]
        cmd = ["git", "commit-tree", c["tree"]]
        for p in new_parents:
            cmd.extend(["-p", p])
        msg = plan["plannedMessages"].get(old_sha, c["message"])
        hdr = planned_headers.get(old_sha, {})
        env = dict(os.environ)
        env["GIT_AUTHOR_NAME"] = hdr.get("authorName", c["authorName"])
        env["GIT_AUTHOR_EMAIL"] = hdr.get("authorEmail", c["authorEmail"])
        env["GIT_AUTHOR_DATE"] = str(c.get("authorDateRaw") or f"{c['authorTime']} +0000")
        env["GIT_COMMITTER_NAME"] = hdr.get("committerName", c["committerName"])
        env["GIT_COMMITTER_EMAIL"] = hdr.get("committerEmail", c["committerEmail"])
        env["GIT_COMMITTER_DATE"] = str(c.get("committerDateRaw") or f"{c['committerTime']} +0000")
        new_sha = subprocess.check_output(cmd, cwd=repo, input=msg, text=True, encoding="utf-8", env=env).strip()
        sha_map[old_sha] = new_sha
        head_out = new_sha
    if head_out and target_ref:
        subprocess.check_call(["git", "update-ref", target_ref, head_out], cwd=repo)
    return head_out

def _fetch_repo_attribution_data(remote: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    def slurp(ep: str) -> list[dict[str, Any]]:
        data = gh_json(["api", "--paginate", "--slurp", ep], timeout=60.0)
        return [r for page in (data if isinstance(data, list) else []) for r in (page if isinstance(page, list) else [page]) if isinstance(r, dict)]

    return (
        slurp(f"repos/{remote}/issues?state=all&per_page=100"),
        slurp(f"repos/{remote}/issues/comments?per_page=100"),
        slurp(f"repos/{remote}/pulls?state=closed&per_page=100"),
    )

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    for f, kw in (
        ("--repo", {"type": Path, "default": ROOT}),
        ("--base-rev", {"default": "1da0115"}),
        ("--retroactive-audit", {"action": "store_true"}),
        ("--rewrite-attribution", {"action": "store_true"}),
        ("--apply", {"action": "store_true"}),
        ("--offline", {"action": "store_true"}),
        ("--report-out", {"type": Path, "default": None}),
        ("--execute", {"action": "store_true"}),
        ("--mirror-dir", {"type": Path, "default": None}),
        ("--remote", {"default": DEFAULT_REPO}),
        ("--branch", {"default": "main"}),
        ("--json", {"action": "store_true"}),
    ):
        p.add_argument(f, **kw)
    a = p.parse_args(argv)
    repo = a.repo.resolve()
    if a.rewrite_attribution:
        base_rev: str | None = a.base_rev
        if base_rev in {"", "ALL", "root"}:
            base_rev = None
        elif base_rev == "1da0115":
            probe = subprocess.run(["git", "rev-parse", "--verify", "--quiet", base_rev], cwd=repo, capture_output=True, text=True, check=False)
            if probe.returncode != 0:
                base_rev = None
        if a.offline:
            issues_data, comments_data, prs_data = [], [], []
        else:
            issues_data, comments_data, prs_data = _fetch_repo_attribution_data(a.remote)
        plan = plan_retroactive_attribution(repo, base_rev=base_rev, issues_data=issues_data, comments_data=comments_data, prs_data=prs_data)
        summary = {k: v for k, v in plan.items() if k not in {"plannedMessages", "plannedHeaders", "commits"}}
        summary["mode"] = "apply" if a.apply else ("mirror" if a.mirror_dir is not None else "dry-run")
        summary["offline"] = bool(a.offline)
        if a.apply:
            if subprocess.check_output(["git", "status", "--porcelain"], cwd=repo, text=True).strip():
                print("refusing --apply: requires clean worktree", file=sys.stderr)
                return 2
            new_head = rewrite_attribution_dag(repo, plan, target_ref=f"refs/heads/{a.branch}")
            summary["rewrittenHead"] = new_head
        elif a.mirror_dir is not None:
            m = a.mirror_dir.resolve()
            if m == repo or m.exists():
                print("refusing --mirror-dir: target must be a fresh non-existent directory", file=sys.stderr)
                return 2
            subprocess.check_call(["git", "clone", "--no-local", str(repo), str(m)])
            new_head = rewrite_attribution_dag(m, plan, target_ref=f"refs/heads/{a.branch}")
            summary["mirrorDir"] = str(m)
            summary["rewrittenHead"] = new_head
        print(json.dumps(summary, indent=2) if a.json else f"rewrite-attribution ({summary['mode']}): {summary['rewrittenCommitCount']}/{summary['totalCommits']} commits (headers={summary['rewrittenHeaderCount']})")
        return 0
    if a.retroactive_audit:
        issues_data, comments_data, prs_data = _fetch_repo_attribution_data(a.remote)
        plan = plan_retroactive_attribution(repo, base_rev=a.base_rev, issues_data=issues_data, comments_data=comments_data, prs_data=prs_data)
        summary = {k: v for k, v in plan.items() if k not in {"plannedMessages", "plannedHeaders", "commits"}}
        out_path = a.report_out or (repo / "dist" / "retroactive-attribution-report.json")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(summary, indent=2) if a.json else f"retroactive-audit: {summary['rewrittenCommitCount']}/{summary['totalCommits']} commits updated; uncredited={len(summary['uncreditedClosedIssueContributors'])}")
        return 1 if summary["uncreditedClosedIssueContributors"] else 0

    rep = analyze_history(repo)
    if not a.execute:
        print(json.dumps(rep, indent=2) if a.json else f"dry-run: {rep['retainedCommits']}/{rep['totalCommits']} kept; legacyTags={rep['legacyTags']}")
        return 0
    if not shutil.which("git-filter-repo") or a.mirror_dir is None or a.mirror_dir.resolve() == repo or a.mirror_dir.exists() or subprocess.check_output(["git", "status", "--porcelain"], cwd=repo, text=True).strip():
        print("refusing --execute: requires git-filter-repo, clean repo, fresh --mirror-dir", file=sys.stderr)
        return 2
    m = a.mirror_dir.resolve()
    subprocess.check_call(["git", "clone", "--no-local", str(repo), str(m)])
    snap = subprocess.run(["gh", "api", f"repos/{a.remote}/branches/{a.branch}/protection"], capture_output=True, text=True, check=False)
    if snap.returncode == 0 and snap.stdout.strip():
        (m.parent / f"{a.branch}-protection-snapshot.json").write_text(snap.stdout, encoding="utf-8")
    for t in rep["legacyTags"]:
        subprocess.check_call(["git", "tag", "-d", str(t)], cwd=m)
    subprocess.check_call(["git-filter-repo"] + [x for path in RETAIN_PATHS for x in ("--path", path)], cwd=m)
    print(f"filtered mirror ready at {m}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
