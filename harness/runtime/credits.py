#!/usr/bin/env python3
"""Issue opener, commenter, and PR co-author attribution (#709)."""
from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404
import time
from pathlib import Path
from typing import Any

DEFAULT_REPO = "AutomatestHQ/chaos-engine"
KNOWN_BOT_LOGINS = frozenset({
    "github-actions",
    "dependabot",
    "renovate",
    "copilot-swe-agent",
    "codecov",
    "coderabbitai",
    "cursoragent",
    "claude",
    "anthropic",
    "actions-user",
})
_DUPLICATE_SUFFIX_RE = ("-qa", "-dev", "-work", "-alt", "-test", "-bot")


def noreply_email(login: str, user_id: int | str) -> str:
    c, u = login.strip(), str(user_id).strip()
    return f"{u}+{c}@users.noreply.github.com" if u.isdigit() else f"{c}@users.noreply.github.com"


def is_bot_account(login: str, user_type: str = "") -> bool:
    low = login.strip().casefold()
    return not low or low.endswith("[bot]") or user_type.casefold() == "bot" or low in KNOWN_BOT_LOGINS


def repo_root_from(start: Path | None = None) -> Path:
    here = (start or Path(__file__).resolve()).resolve()
    return next((p for p in (here, *here.parents) if (p / ".github").is_dir() and ((p / "harness").is_dir() or (p / "AGENTS.md").is_file())), Path.cwd())


def load_contributor_aliases(root: Path) -> dict[str, Any]:
    p = root / ".github/contributor-aliases.json"
    try:
        doc = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        if isinstance(doc, dict):
            doc.setdefault("accountMerges", {})
            doc.setdefault("emailAliases", {})
            doc.setdefault("epicConsolidations", {})
            doc.setdefault("issueAliases", {})
            doc.setdefault("userOverrides", {})
            return doc
        return {"accountMerges": {}, "emailAliases": {}, "epicConsolidations": {}, "issueAliases": {}, "userOverrides": {}}
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {"accountMerges": {}, "emailAliases": {}, "epicConsolidations": {}, "issueAliases": {}, "userOverrides": {}}


def resolve_account_merge(login: str, aliases: dict[str, Any]) -> str:
    """Resolve secondary/duplicate GitHub logins through ``accountMerges`` (case-insensitive)."""
    merges_raw = aliases.get("accountMerges") or {}
    if not isinstance(merges_raw, dict):
        return login.strip()
    folded: dict[str, str] = {}
    for key, value in merges_raw.items():
        if isinstance(value, dict):
            target = str(value.get("canonicalLogin") or "").strip()
        else:
            target = str(value or "").strip()
        if str(key).strip() and target:
            folded[str(key).strip().casefold()] = target
    current = login.strip()
    seen: set[str] = set()
    while current and current.casefold() not in seen:
        seen.add(current.casefold())
        nxt = folded.get(current.casefold())
        if not nxt or nxt.casefold() == current.casefold():
            if nxt:
                current = nxt
            break
        current = nxt
    return current


def override_for_login(login: str, overrides: dict[str, Any]) -> dict[str, Any]:
    """Case-insensitive lookup inside ``userOverrides``."""
    if not isinstance(overrides, dict):
        return {}
    if login in overrides and isinstance(overrides[login], dict):
        return overrides[login]
    target = login.casefold()
    for k, v in overrides.items():
        if str(k).strip().casefold() == target and isinstance(v, dict):
            return v
    return {}


def detect_duplicate_accounts(records: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    """Heuristic detection of unmerged duplicate contributor accounts (-QA/-dev/stem/name)."""
    by_folded: dict[str, dict[str, Any]] = {}
    for row in records:
        login = str(row.get("login") or "").strip()
        if login and not is_bot_account(login):
            by_folded.setdefault(login.casefold(), row)
    suspects: list[tuple[str, str, str]] = []
    seen_pairs: set[tuple[str, str]] = set()
    def _stem(s: str) -> str:
        cur = s
        for suffix in _DUPLICATE_SUFFIX_RE:
            if cur.endswith(suffix):
                cur = cur[: -len(suffix)]
                break
        return cur.rstrip("0123456789-_")

    items = sorted(by_folded.items())
    for folded, row in items:
        login = str(row.get("login") or "").strip()
        stem_digits = _stem(folded)
        for other_folded, other_row in items:
            if other_folded == folded:
                continue
            other_login = str(other_row.get("login") or "").strip()
            other_stem = _stem(other_folded)
            reason = ""
            if stem_digits and stem_digits == other_stem:
                reason = "handle-stem-match"
            else:
                n1 = str(row.get("name") or "").strip().casefold()
                n2 = str(other_row.get("name") or "").strip().casefold()
                if n1 and n1 == n2 and n1 not in {folded, other_folded}:
                    reason = "display-name-match"
            if reason:
                pair = tuple(sorted((login, other_login), key=str.casefold))
                if pair not in seen_pairs:
                    seen_pairs.add(pair)
                    suspects.append((pair[0], pair[1], reason))
    return suspects


def _decode_json_stream(text: str) -> Any:
    """Decode single JSON value or concatenated `--paginate` JSON arrays (`[...][...]`)."""
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        dec = json.JSONDecoder()
        idx, items, n = 0, [], len(raw)
        while idx < n:
            while idx < n and raw[idx].isspace():
                idx += 1
            if idx >= n:
                break
            chunk, idx = dec.raw_decode(raw, idx)
            if isinstance(chunk, list):
                items.extend(chunk)
            elif chunk is not None:
                items.append(chunk)
        return items


def gh_json(args: list[str], *, runner=None, timeout: float = 10.0) -> Any:
    run_fn = runner or subprocess.run
    try:
        res = run_fn(["gh", *args], capture_output=True, text=True, check=False, timeout=timeout)  # nosec B603
    except TypeError:
        res = run_fn(["gh", *args], capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed: {(res.stderr or res.stdout).strip()}")
    return _decode_json_stream(res.stdout or "null")


BULK_ISSUE_THRESHOLD = 12
_EPIC_FORWARD_LINE_RE = re.compile(
    r"(?im)(?:consolidat(?:es|ed|ing)|supersede[sd]?|fold(?:s|ed|ing)\s+in|merg(?:es|ed)\s+in|absorbs?|replaces?|closes?|fixes|resolves)"
    r"([^\n.;]{1,240})"
)
_CHILD_REVERSE_RE = re.compile(
    r"(?i)(?:consolidat(?:ed|ing)\s+(?:into|in|under)|superseded\s+by|folded\s+into|merged\s+into|"
    r"tracked\s+(?:in|under|by)|duplicate\s+of|closed\s+in\s+favou?r\s+of|covered\s+(?:in|by)|absorbed\s+(?:into|by))"
    r"\s*:?\s*(?:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)?#(\d+)\b"
)
_HASH_NUM_RE = re.compile(r"(?<![A-Za-z0-9_])#(\d+)\b")


def build_consolidation_maps(
    issues_by_num: dict[int, dict[str, Any]],
    comments_by_num: dict[int, list[dict[str, Any]]] | None = None,
    explicit_map: dict[str, list[int]] | None = None,
) -> tuple[dict[int, set[int]], dict[int, set[int]]]:
    """Return (children_of_epic, parents_of_child) from epicConsolidations, reverse child pointers, and Epic declarations."""
    children_of: dict[int, set[int]] = {}
    parents_of: dict[int, set[int]] = {}
    cmap = comments_by_num or {}

    def link(parent: int, child: int) -> None:
        if parent > 0 and child > 0 and parent != child and parent not in children_of.get(child, set()):
            children_of.setdefault(parent, set()).add(child)
            parents_of.setdefault(child, set()).add(parent)

    for epic_s, kids in (explicit_map or {}).items():
        if str(epic_s).isdigit() and isinstance(kids, list):
            for k in kids:
                if str(k).isdigit():
                    link(int(epic_s), int(k))

    for num, row in sorted(issues_by_num.items()):
        blobs = [str(row.get("body") or ""), *(str(c.get("body") or "") for c in cmap.get(num, ()) if isinstance(c, dict))]
        for blob in blobs:
            for m in _CHILD_REVERSE_RE.finditer(blob):
                link(int(m.group(1)), num)

    for num, row in sorted(issues_by_num.items()):
        title, body = str(row.get("title") or ""), str(row.get("body") or "")
        if not re.search(r"\b(?:epic|mega|wave|consolidat)\b", f"{title}\n{body[:600]}", re.I):
            continue
        for fm in _EPIC_FORWARD_LINE_RE.finditer(f"{title}\n{body}"):
            for hm in _HASH_NUM_RE.finditer(fm.group(1)):
                link(num, int(hm.group(1)))

    return children_of, parents_of


def expand_consolidated_issue_numbers(
    seed_numbers: set[int],
    children_of: dict[int, set[int]],
    *,
    max_depth: int = 6,
) -> set[int]:
    expanded = {int(n) for n in seed_numbers if int(n) > 0}
    frontier = set(expanded)
    for _ in range(max_depth):
        nxt = {ch for cur in frontier for ch in children_of.get(cur, ()) if ch not in expanded}
        if not nxt:
            break
        expanded.update(nxt)
        frontier = nxt
    return expanded


def deduplicate_contributors(
    records: list[dict[str, Any]],
    *,
    exclude_logins: set[str] | None = None,
    exclude_emails: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Enforce strict uniqueness across canonical user ID, login, email, and primary author exclusion."""
    ex_logins = {x.strip().casefold() for x in (exclude_logins or set()) if x and x.strip()}
    ex_emails = {x.strip().casefold() for x in (exclude_emails or set()) if x and x.strip()}
    seen_ids: set[int] = set()
    seen_logins: set[str] = set()
    seen_emails: set[str] = set()
    unique: list[dict[str, Any]] = []
    for rec in sorted(records, key=lambda r: str(r.get("login") or "").casefold()):
        login = str(rec.get("login") or "").strip()
        email = str(rec.get("email") or "").strip()
        uid = rec.get("id")
        uid_int = int(uid) if isinstance(uid, int) or (isinstance(uid, str) and uid.isdigit()) else None
        lk, ek = login.casefold(), email.casefold()
        if not lk or not ek or lk in ex_logins or ek in ex_emails:
            continue
        if (uid_int is not None and uid_int in seen_ids) or lk in seen_logins or ek in seen_emails:
            for existing in unique:
                if (uid_int is not None and existing.get("id") == uid_int) or str(existing["login"]).casefold() == lk or str(existing["email"]).casefold() == ek:
                    existing["issues"] = sorted(set(existing.get("issues", ())) | set(rec.get("issues", ())))
                    existing["roles"] = sorted(set(existing.get("roles", ())) | set(rec.get("roles", ())))
                    break
            continue
        if uid_int is not None:
            seen_ids.add(uid_int)
        seen_logins.add(lk)
        seen_emails.add(ek)
        unique.append(dict(rec))
    return unique


def _iter_rows(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        return [payload]
    if not isinstance(payload, list):
        return []
    out: list[dict[str, Any]] = []
    for item in payload:
        if isinstance(item, list):
            out.extend(sub for sub in item if isinstance(sub, dict))
        elif isinstance(item, dict):
            out.append(item)
    return out


def fetch_bulk_issues_and_comments(
    repo: str,
    target_numbers: set[int],
    gh_runner=None,
    *,
    per_page: int = 100,
    max_pages: int = 200,
    page_timeout: float = 15.0,
    deadline: float | None = None,
) -> tuple[dict[int, dict[str, Any]], dict[int, list[dict[str, Any]]]]:
    """Paginate bulk /issues (early-stopping on min(page_numbers) < min_target) and /issues/comments (#730)."""
    targets = {int(n) for n in target_numbers if int(n) > 0}
    if not targets:
        return {}, {}
    min_target = min(targets)
    issues_by_num: dict[int, dict[str, Any]] = {}
    seen_prs: set[int] = set()

    for page in range(1, max_pages + 1):
        if deadline is not None and time.monotonic() >= deadline:
            break
        t_out = min(page_timeout, max(1.0, deadline - time.monotonic())) if deadline is not None else page_timeout
        rows = _iter_rows(
            gh_json(
                ["api", f"repos/{repo}/issues?state=all&per_page={per_page}&page={page}"],
                runner=gh_runner,
                timeout=t_out,
            )
        )
        if not rows:
            break
        page_numbers: list[int] = []
        for row in rows:
            num = row.get("number")
            if not isinstance(num, int):
                continue
            page_numbers.append(num)
            if num not in targets:
                continue
            if "pull_request" in row:
                seen_prs.add(num)
                continue
            issues_by_num[num] = row
        if (issues_by_num.keys() | seen_prs) >= targets or len(rows) < per_page:
            break
        if page_numbers and min(page_numbers) < min_target:
            break

    comments_by_num: dict[int, list[dict[str, Any]]] = {n: [] for n in issues_by_num}
    if issues_by_num:
        valid_nums = set(issues_by_num)
        for page in range(1, max_pages + 1):
            if deadline is not None and time.monotonic() >= deadline:
                break
            t_out = min(page_timeout, max(1.0, deadline - time.monotonic())) if deadline is not None else page_timeout
            rows = _iter_rows(
                gh_json(
                    ["api", f"repos/{repo}/issues/comments?per_page={per_page}&page={page}"],
                    runner=gh_runner,
                    timeout=t_out,
                )
            )
            if not rows:
                break
            for row in rows:
                tail = str(row.get("issue_url") or "").rsplit("/", 1)[-1]
                if tail.isdigit() and int(tail) in valid_nums:
                    comments_by_num[int(tail)].append(row)
            if len(rows) < per_page:
                break
    return issues_by_num, comments_by_num


def collect_issue_credits(
    repo: str,
    issue_numbers: list[int],
    *,
    root: Path | None = None,
    runner=None,
    offline_only: bool = False,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    aliases = load_contributor_aliases(repo_root_from(root))
    ia, ov = aliases.get("issueAliases") or {}, aliases.get("userOverrides") or {}
    by_login: dict[str, dict[str, Any]] = {}
    seed_set = {int(n) for n in issue_numbers if int(n) > 0}
    offline_children, _ = build_consolidation_maps({}, None, aliases.get("epicConsolidations"))
    target_set = expand_consolidated_issue_numbers(seed_set, offline_children)
    nums = sorted(target_set)
    default_budget = 180.0 if len(target_set) >= BULK_ISSUE_THRESHOLD else 15.0
    budget = default_budget if timeout_seconds is None else float(timeout_seconds)
    deadline = time.monotonic() + max(0.5, budget)

    rest_cache: dict[tuple[str, ...], Any] = {}

    def _cached_runner(argv: list[str], **kw):
        key = tuple(argv)
        if key in rest_cache:
            return rest_cache[key]
        fn = runner or subprocess.run
        res = fn(argv, **kw) if kw else fn(argv)
        if getattr(res, "returncode", 1) == 0:
            rest_cache[key] = res
        return res

    def rec(login: str, role: str, issue: int, uid: Any = None, name: str = "", ut: str = "") -> None:
        raw_cl = login.strip()
        if not raw_cl or is_bot_account(raw_cl, ut):
            return
        cl = resolve_account_merge(raw_cl, aliases)
        if not cl or is_bot_account(cl, ut):
            return
        merged_from_other = cl.casefold() != raw_cl.casefold()
        e = by_login.setdefault(cl.casefold(), {"login": cl, "id": uid if not merged_from_other else None, "name": name if not merged_from_other else "", "issues": set(), "roles": set()})
        if not merged_from_other:
            e["id"], e["name"] = e["id"] or uid, e["name"] or name
        e["issues"].add(issue)
        e["roles"].add(role)

    def _fetch_batch(batch_nums: list[int]) -> tuple[dict[int, dict[str, Any]], dict[int, list[dict[str, Any]]], list[tuple[str, str, int, Any, str, str]]]:
        fetched_iss: dict[int, dict[str, Any]] = {}
        fetched_com: dict[int, list[dict[str, Any]]] = {}
        people_rows: list[tuple[str, str, int, Any, str, str]] = []
        gql_ok = False
        bset = set(batch_nums)
        if runner is None and "/" in repo:
            owner, name = repo.split("/", 1)
            try:
                for i in range(0, len(batch_nums), 25):
                    if time.monotonic() >= deadline:
                        break
                    chunk = batch_nums[i:i + 25]
                    fields = " ".join(
                        f'i{n}: issueOrPullRequest(number: {n}) {{ __typename ... on Issue {{ number title body author {{ login __typename ... on User {{ databaseId name }} }} comments(first: 100) {{ nodes {{ body author {{ login __typename ... on User {{ databaseId name }} }} }} }} }} }}'
                        for n in chunk
                    )
                    query = f"query {{ repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{ {fields} }} }}"
                    gdata = gh_json(["api", "graphql", "-f", f"query={query}"], timeout=min(10.0, max(1.0, deadline - time.monotonic())))
                    gql_ok = True
                    rep_node = ((gdata or {}).get("data") or {}).get("repository") or {}
                    for n in chunk:
                        iss = rep_node.get(f"i{n}")
                        if not isinstance(iss, dict) or iss.get("__typename") != "Issue":
                            continue
                        fetched_iss[n] = iss
                        au = iss.get("author")
                        if isinstance(au, dict):
                            ut = "Bot" if str(au.get("__typename") or "") == "Bot" else "User"
                            people_rows.append((str(au.get("login") or ""), "opener", n, au.get("databaseId"), str(au.get("name") or ""), ut))
                        c_nodes = []
                        for cm in ((iss.get("comments") or {}).get("nodes") or []):
                            if not isinstance(cm, dict):
                                continue
                            c_nodes.append(cm)
                            cu = cm.get("author")
                            if isinstance(cu, dict):
                                ut = "Bot" if str(cu.get("__typename") or "") == "Bot" else "User"
                                people_rows.append((str(cu.get("login") or ""), "commenter", n, cu.get("databaseId"), str(cu.get("name") or ""), ut))
                        fetched_com[n] = c_nodes
            except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
                gql_ok = False
                fetched_iss.clear()
                fetched_com.clear()
                people_rows.clear()

        if not gql_ok and time.monotonic() < deadline:
            try:
                issues_by_num, comments_by_num = fetch_bulk_issues_and_comments(
                    repo,
                    bset,
                    gh_runner=_cached_runner,
                    deadline=deadline,
                )
                fetched_iss.update(issues_by_num)
                for num, row in issues_by_num.items():
                    u = row.get("user")
                    if isinstance(u, dict):
                        people_rows.append((str(u.get("login") or ""), "opener", num, u.get("id"), "", str(u.get("type") or "")))
                for num, crows in comments_by_num.items():
                    fetched_com[num] = crows
                    for row in crows:
                        u = row.get("user")
                        if isinstance(u, dict):
                            people_rows.append((str(u.get("login") or ""), "commenter", num, u.get("id"), "", str(u.get("type") or "")))
            except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
                pass
        return fetched_iss, fetched_com, people_rows

    if not offline_only and nums and time.monotonic() < deadline:
        all_iss, all_com, all_people = _fetch_batch(nums)
        dyn_children, _ = build_consolidation_maps(all_iss, all_com, aliases.get("epicConsolidations"))
        expanded_set = expand_consolidated_issue_numbers(target_set, dyn_children)
        missing = sorted((expanded_set - target_set) - all_iss.keys())
        if missing and time.monotonic() < deadline:
            extra_iss, extra_com, extra_people = _fetch_batch(missing)
            all_iss.update(extra_iss)
            all_com.update(extra_com)
            all_people.extend(extra_people)
        target_set = expanded_set
        nums = sorted(target_set)
        for p_args in all_people:
            rec(*p_args)

    for n in nums:
        for a in ia.get(str(n), []):
            if isinstance(a, dict) and a.get("login"):
                rec(str(a["login"]), str(a.get("role") or "reporter"), n, a.get("id"), str(a.get("name") or ""))

    user_cache: dict[str, dict[str, Any]] = {}
    raw_contributors = []
    for k in sorted(by_login):
        raw = by_login[k]
        o = override_for_login(raw["login"], ov)
        uid, name = o.get("id") or raw["id"], str(o.get("name") or raw["name"] or "").strip()
        if (not uid or not name) and not offline_only and time.monotonic() < deadline:
            ck = raw["login"].casefold()
            if ck not in user_cache:
                try:
                    p = gh_json(["api", f"users/{raw['login']}"], runner=_cached_runner, timeout=min(5.0, max(0.5, deadline - time.monotonic())))
                    user_cache[ck] = p if isinstance(p, dict) else {}
                except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
                    user_cache[ck] = {}
            cached = user_cache[ck]
            uid, name = uid or cached.get("id"), name or str(cached.get("name") or "").strip()
        ui = int(uid) if isinstance(uid, int) or (isinstance(uid, str) and uid.isdigit()) else None
        nm = name or raw["login"]
        em = noreply_email(raw["login"], ui or "")
        raw_contributors.append({"login": raw["login"], "id": ui, "name": nm, "email": em, "issues": sorted(raw["issues"]), "roles": sorted(raw["roles"]), "trailer": f"Co-authored-by: {nm} <{em}>"})
    contributors = deduplicate_contributors(raw_contributors)
    return {"repo": repo, "issues": nums, "contributors": contributors}


def render_coauthor_trailers(
    doc: dict[str, Any],
    *,
    exclude_logins: set[str] | None = None,
    exclude_emails: set[str] | None = None,
) -> list[str]:
    unique = deduplicate_contributors(
        list(doc.get("contributors") or []),
        exclude_logins=exclude_logins,
        exclude_emails=exclude_emails,
    )
    return [str(c["trailer"]) for c in unique]


def render_pr_acknowledgments(doc: dict[str, Any], *, exclude_logins: set[str] | None = None) -> str:
    ex = {x.strip().casefold() for x in (exclude_logins or set()) if x.strip()}
    rows = [f"- @{c['login']} ({c['name']}) — {', '.join(c.get('roles', []))} ({', '.join(f'#{n}' for n in c.get('issues', []))})" for c in doc.get("contributors", []) if c.get("login", "").casefold() not in ex]
    return "## Issue & Discussion Contributors\n\n" + ("\n".join(rows) if rows else "No external issue openers or commenters recorded.")


def pre_done_credits_problems(obs: dict[str, Any], root: Path | None = None) -> list[str]:
    raw = obs.get("linked_issues") or obs.get("closes_issues") or []
    issues = [int(x) for x in raw if str(x).isdigit()] if isinstance(raw, (list, tuple)) else []
    if not issues:
        return []
    doc = collect_issue_credits(str(obs.get("repo") or DEFAULT_REPO), issues, root=root, offline_only=bool(obs.get("offline_credits_only", True)))
    author = str(obs.get("author_login") or "").strip().casefold()
    combined = (str(obs.get("pr_body") or "") + "\n" + "\n".join(str(x) for x in (obs.get("commit_trailers") or []))).casefold()
    return [f"credits: missing Co-authored-by / PR mention for @{c['login']} (issues {c.get('issues')})" for c in doc.get("contributors", []) if c.get("login") and c["login"].casefold() != author and c["login"].casefold() not in combined and str(c.get("email") or "").casefold() not in combined]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--issues", nargs="+", type=int, required=True)
    p.add_argument("--repo", default=DEFAULT_REPO)
    p.add_argument("--exclude-login", action="append", default=[])
    p.add_argument("--offline", action="store_true")
    p.add_argument("--format", choices=("json", "trailers", "markdown"), default="json")
    a = p.parse_args(argv)
    doc = collect_issue_credits(a.repo, a.issues, offline_only=a.offline)
    ex = set(a.exclude_login)
    if a.format == "trailers":
        print("\n".join(render_coauthor_trailers(doc, exclude_logins=ex)))
    elif a.format == "markdown":
        print(render_pr_acknowledgments(doc, exclude_logins=ex))
    else:
        print(json.dumps({**doc, "trailers": render_coauthor_trailers(doc, exclude_logins=ex), "markdown": render_pr_acknowledgments(doc, exclude_logins=ex)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
