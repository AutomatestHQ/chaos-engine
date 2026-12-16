"""Blocking pull-request watcher. Backoff is at least 60 seconds (#576)."""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404 - fixed gh argv, no shell
import time
from collections.abc import Callable
from pathlib import Path

MIN_BACKOFF_SECONDS = 60

_GREEN = frozenset({"green", "success", "passing"})
_RED = frozenset({"red", "failure", "failed", "fail"})
_TERMINAL_GREEN = frozenset({"success", "skipped", "neutral"})
_TERMINAL_RED = frozenset({"failure", "failed", "cancelled", "timed_out", "error"})

CODE_QUALITY_BOTS = frozenset({
    "codacy-production",
    "github-code-quality",
    "sonarcloud",
    "sonarcloud-enterprise",
    "copilot-pull-request-reviewer",
    "coderabbitai",
    "deepsource-autofix",
    "codeclimate",
    "qodo-merge-pro",
})
INFORMATIONAL_BOTS = frozenset({
    "codecov",
    "coveralls",
    "netlify",
    "vercel",
    "dependabot",
    "renovate",
})
CI_INFO_BOTS = frozenset({"github-actions"})
_INFO_ONLY_RE = re.compile(
    r"(?:\b(?:0|no)\s+(?:new\s+|actionable\s+)?(?:code[- ]quality\s+)?(?:issues?|findings?|problems?|warnings?|vulnerabilities|comments?)\b"
    r"|\bno\s+(?:issues|actionable\s+comments)\s+(?:found|were\s+generated)\b|\blooks\s+good\s+to\s+me\b|\bquality\s+gate\s+passed\b"
    r"|\bcoverage\s+(?:stayed|increased|remained|summary)\b)",
    re.IGNORECASE,
)
_ACTIONABLE_FINDING_RE = re.compile(
    r"(?:\b(?:issue|finding|warning|error|bug|vulnerability|smell|complexity|unused|refactor|suggestion|fix|replace|avoid|redundant)\b"
    r"|```suggestion\b)",
    re.IGNORECASE,
)
_CODE_QUALITY_SIGNAL_RE = re.compile(
    r"\b(?:code[- ]quality|codacy|sonar|vulnerability|security\s+finding|complexity|unused\s+(?:import|variable)|lint\s+error)\b",
    re.IGNORECASE,
)


def backoff_seconds(requested: float | None = None) -> float:
    if requested is None:
        return float(MIN_BACKOFF_SECONDS)
    return max(float(MIN_BACKOFF_SECONDS), float(requested))


def _satisfied(state: str, until: str) -> bool:
    folded = state.strip().casefold()
    if until == "merged":
        return folded == "merged"
    if until == "green":
        return folded in _GREEN
    if until == "red":
        return folded in _RED
    return False


def classify_rollup(payload: dict) -> tuple[str, list[str]]:
    """Return ``(state, red_check_names)`` from a gh pr view JSON payload.

    Pending-only checks and green required checks with pending optional checks
    return ``'pending'`` (never ``'red'``).
    """
    if str(payload.get("state") or "").upper() == "MERGED":
        return "merged", []
    rollup = payload.get("statusCheckRollup")
    states: list[str] = []
    red_names: list[str] = []
    if isinstance(rollup, list):
        for item in rollup:
            if not isinstance(item, dict):
                continue
            state = str(item.get("conclusion") or item.get("state") or "").casefold()
            states.append(state)
            if state in _TERMINAL_RED:
                name = str(item.get("name") or item.get("context") or "check")
                red_names.append(name)
    if red_names:
        return "red", red_names
    if states and all(item in _TERMINAL_GREEN for item in states):
        return "green", []
    return "pending", []


def _gh_fetch(number: int) -> str:
    """One ``gh pr view``. Tests pass ``fetch`` and do not call this."""
    completed = subprocess.run(
        ["gh", "pr", "view", str(number), "--json", "state,statusCheckRollup"],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        return "pending"
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return "pending"
    if not isinstance(payload, dict):
        return "pending"
    state, _red_names = classify_rollup(payload)
    return state


_ORIG_GH_FETCH = _gh_fetch
_ORIG_SUBPROCESS_RUN = subprocess.run


def _current_head_sha(root: Path) -> str:
    if not (Path(root) / ".git").exists():
        return ""
    completed = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.stdout.strip() if completed.returncode == 0 else ""


def _target_paths(tool_input: object) -> list[str]:
    if not isinstance(tool_input, dict):
        return []
    found: list[str] = []
    for key in ("file_path", "path", "TargetFile", "AbsolutePath", "target_file"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            found.append(value.strip().replace("\\", "/"))
    return found


def _is_state_only_mutation(tool_name: str, tool_input: object, commands: tuple[str, ...]) -> bool:
    canonical = re.sub(r"[^a-z]", "", str(tool_name or "").casefold())
    if canonical in {"read", "readfile", "view", "viewfile", "readmanyfiles", "glob", "grep", "grepsearch", "listdir", "findbyname", "search", "find", "ls", "cat"}:
        return True
    paths = _target_paths(tool_input)
    if paths and all(".chaos-engine-state/" in p or p.startswith(".chaos-engine-state") for p in paths):
        return True
    if commands:
        text = "\n".join(commands).casefold()
        if ".chaos-engine-state/" in text and not re.search(r"\b(?:harness|src|tests|scripts|installer)/", text):
            return True
    return False


def red_head_edit_block(
    root: Path,
    *,
    tool_name: str = "",
    tool_input: object = None,
    commands: tuple[str, ...] = (),
) -> str:
    """Deny product-file mutations on a watched red head until the analyst report exists (#653/#665)."""
    from runtime import orchestrator_state

    root = Path(root)
    state = orchestrator_state.load_head_ci_status(root)
    if state.get("status") != "red":
        return ""
    sha = str(state.get("sha") or "").strip()
    if not sha:
        return ""
    current = _current_head_sha(root)
    if current and not (current.startswith(sha) or sha.startswith(current)):
        return ""
    if _is_state_only_mutation(tool_name, tool_input, commands):
        return ""
    report_rel = str(state.get("analyst_report") or orchestrator_state.default_ci_analyst_report(sha))
    report_path = Path(report_rel) if Path(report_rel).is_absolute() else root / report_rel
    if report_path.is_file() and report_path.read_text(encoding="utf-8", errors="ignore").strip():
        return ""
    return (
        f"red-head CI analyst gate: watched head {sha[:12]} has red check(s); "
        f"write full-scope analyst report to {report_rel} before product edits"
    )


def _normalize_bot_login(login: object) -> str:
    raw = str(login or "").strip().casefold()
    if raw.endswith("[bot]"):
        raw = raw[:-5]
    return raw


def _snippet(text: object, limit: int = 120) -> str:
    collapsed = " ".join(str(text or "").split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 3].rstrip() + "..."


def classify_bot_comment(comment: dict) -> str:
    """Classify a PR issue comment as ``'actionable'``, ``'informational'``, or ``'human'``."""
    if not isinstance(comment, dict):
        return "informational"
    author_obj = comment.get("author")
    login = author_obj.get("login") if isinstance(author_obj, dict) else comment.get("author")
    typename = str(author_obj.get("__typename") or "") if isinstance(author_obj, dict) else ""
    raw_login = str(login or "").strip()
    norm_login = _normalize_bot_login(raw_login)
    if not norm_login:
        return "human"
    is_bot = typename == "Bot" or raw_login.casefold().endswith("[bot]") or norm_login in CODE_QUALITY_BOTS or norm_login in INFORMATIONAL_BOTS or norm_login in CI_INFO_BOTS
    if not is_bot:
        return "human"
    if comment.get("isMinimized") is True or norm_login in INFORMATIONAL_BOTS:
        return "informational"
    body = str(comment.get("body") or "").strip()
    if not body:
        return "informational"
    cleaned_body = _INFO_ONLY_RE.sub(" ", body)
    has_actionable = bool(_ACTIONABLE_FINDING_RE.search(cleaned_body))
    if norm_login in CI_INFO_BOTS:
        return "actionable" if _CODE_QUALITY_SIGNAL_RE.search(cleaned_body) else "informational"
    if norm_login in CODE_QUALITY_BOTS:
        if _INFO_ONLY_RE.search(body) and not has_actionable:
            return "informational"
        return "actionable"
    return "actionable" if has_actionable else "informational"


def extract_unresolved_threads(threads_conn: object) -> tuple[list[dict], bool]:
    """Extract normalized unresolved review threads plus ``hasNextPage``."""
    if not isinstance(threads_conn, dict):
        return [], False
    page = threads_conn.get("pageInfo")
    has_next = isinstance(page, dict) and page.get("hasNextPage") is True
    nodes = threads_conn.get("nodes")
    if not isinstance(nodes, list):
        return [], has_next
    unresolved: list[dict] = []
    for node in nodes:
        if not isinstance(node, dict):
            unresolved.append({"id": "", "path": "<unknown>", "line": None, "author": "", "body": "unreadable thread"})
            continue
        if node.get("isResolved") is True:
            continue
        comments_obj = node.get("comments")
        first_nodes = comments_obj.get("nodes") if isinstance(comments_obj, dict) else None
        first = first_nodes[0] if isinstance(first_nodes, list) and first_nodes and isinstance(first_nodes[0], dict) else {}
        author_obj = first.get("author") if isinstance(first.get("author"), dict) else {}
        unresolved.append({
            "id": str(node.get("id") or ""),
            "path": str(node.get("path") or "<unknown>"),
            "line": node.get("line"),
            "author": str(author_obj.get("login") or ""),
            "body": _snippet(first.get("body") or ""),
        })
    return unresolved, has_next


def extract_actionable_bot_comments(comments_conn: object) -> tuple[list[dict], list[dict], bool]:
    """Split PR issue comments into ``(actionable_bot_comments, ignored_bot_comments, has_next_page)``."""
    if not isinstance(comments_conn, dict):
        return [], [], False
    page = comments_conn.get("pageInfo")
    has_next = isinstance(page, dict) and page.get("hasNextPage") is True
    nodes = comments_conn.get("nodes")
    if not isinstance(nodes, list):
        return [], [], has_next
    actionable: list[dict] = []
    ignored: list[dict] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        kind = classify_bot_comment(node)
        if kind == "human":
            continue
        author_obj = node.get("author")
        login = str(author_obj.get("login") if isinstance(author_obj, dict) else (node.get("author") or ""))
        item = {
            "id": str(node.get("id") or ""),
            "author": login,
            "body": _snippet(node.get("body") or ""),
            "kind": kind,
        }
        if kind == "actionable":
            actionable.append(item)
        else:
            ignored.append(item)
    return actionable, ignored, has_next


def format_pr_triage_report(
    number: int,
    threads: list[dict],
    actionable_bots: list[dict],
    ignored_bots: list[dict] | tuple[dict, ...] = (),
) -> str:
    """Format a compact triage summary of unresolved threads and actionable bot findings."""
    lines = [
        f"pr {number} triage: {len(threads)} unresolved thread(s), {len(actionable_bots)} actionable bot comment(s), {len(ignored_bots)} informational bot comment(s)"
    ]
    for item in threads[:10]:
        loc = f"{item.get('path') or '<unknown>'}"
        if item.get("line"):
            loc += f":{item['line']}"
        who = f"@{item['author']}" if item.get("author") else "reviewer"
        tid = f" [id={item['id']}]" if item.get("id") else ""
        lines.append(f"  - thread {loc} ({who}){tid}: {item.get('body') or '(no snippet)'}")
    for item in actionable_bots[:10]:
        who = f"@{item.get('author') or 'bot'}"
        cid = f" [id={item['id']}]" if item.get("id") else ""
        lines.append(f"  - bot {who}{cid}: {item.get('body') or '(no snippet)'}")
    if threads or actionable_bots:
        lines.append("  action: batch genuine fixes in one commit/push, reply with commit SHA, and resolveReviewThread via GraphQL.")
    return "\n".join(lines)


def _gh_fetch_triage(number: int) -> dict:
    """Fetch paginated reviewThreads and issue comments for ``number`` via ``gh api graphql``."""
    try:
        repo_proc = subprocess.run(
            ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return {"error": f"repository slug lookup failed: {exc}"}
    slug = repo_proc.stdout.strip()
    if repo_proc.returncode != 0 or "/" not in slug:
        return {"error": "repository slug could not be read"}
    owner, name = slug.split("/", 1)

    def _run_gql(query: str, cursor: str | None = None) -> dict:
        cmd = ["gh", "api", "graphql", "-f", f"query={query}", "-F", f"owner={owner}", "-F", f"name={name}", "-F", f"number={int(number)}"]
        if cursor is not None:
            cmd.extend(["-F", f"cursor={cursor}"])
        try:
            completed = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
        except (subprocess.TimeoutExpired, OSError) as exc:
            return {"_error": f"graphql query failed: {exc}"}
        if completed.returncode != 0:
            return {"_error": completed.stderr.strip() or "graphql query failed"}
        try:
            payload = json.loads(completed.stdout)
            pr_obj = payload["data"]["repository"]["pullRequest"]
            return pr_obj if isinstance(pr_obj, dict) else {"_error": "missing pull request in graphql response"}
        except (ValueError, KeyError, TypeError):
            return {"_error": "invalid graphql response"}

    base_q = (
        "query($owner: String!, $name: String!, $number: Int!) { "
        "repository(owner: $owner, name: $name) { pullRequest(number: $number) { "
        "reviewThreads(first: 100) { pageInfo { hasNextPage endCursor } nodes { id isResolved path line comments(first: 1) { nodes { author { __typename login } body } } } } "
        "comments(first: 100) { pageInfo { hasNextPage endCursor } nodes { id author { __typename login } body isMinimized } } "
        "} } }"
    )
    pr = _run_gql(base_q)
    if "_error" in pr:
        return {"error": pr["_error"]}

    t_conn = dict(pr.get("reviewThreads") or {})
    t_nodes = list(t_conn.get("nodes") or [])
    t_page = dict(t_conn.get("pageInfo") or {})
    for _ in range(10):
        if t_page.get("hasNextPage") is not True or not t_page.get("endCursor"):
            break
        nxt = _run_gql(
            "query($owner: String!, $name: String!, $number: Int!, $cursor: String!) { "
            "repository(owner: $owner, name: $name) { pullRequest(number: $number) { "
            "reviewThreads(first: 100, after: $cursor) { pageInfo { hasNextPage endCursor } nodes { id isResolved path line comments(first: 1) { nodes { author { __typename login } body } } } } } } }",
            cursor=str(t_page["endCursor"]),
        )
        sub = nxt.get("reviewThreads") if isinstance(nxt, dict) and "_error" not in nxt else None
        if not isinstance(sub, dict):
            break
        t_nodes.extend(sub.get("nodes") or [])
        t_page = dict(sub.get("pageInfo") or {})

    c_conn = dict(pr.get("comments") or {})
    c_nodes = list(c_conn.get("nodes") or [])
    c_page = dict(c_conn.get("pageInfo") or {})
    for _ in range(10):
        if c_page.get("hasNextPage") is not True or not c_page.get("endCursor"):
            break
        nxt = _run_gql(
            "query($owner: String!, $name: String!, $number: Int!, $cursor: String!) { "
            "repository(owner: $owner, name: $name) { pullRequest(number: $number) { "
            "comments(first: 100, after: $cursor) { pageInfo { hasNextPage endCursor } nodes { id author { __typename login } body isMinimized } } } } }",
            cursor=str(c_page["endCursor"]),
        )
        sub = nxt.get("comments") if isinstance(nxt, dict) and "_error" not in nxt else None
        if not isinstance(sub, dict):
            break
        c_nodes.extend(sub.get("nodes") or [])
        c_page = dict(sub.get("pageInfo") or {})

    threads, threads_next = extract_unresolved_threads({"pageInfo": t_page, "nodes": t_nodes})
    actionable, ignored, comments_next = extract_actionable_bot_comments({"pageInfo": c_page, "nodes": c_nodes})
    return {
        "number": int(number),
        "unresolvedThreads": threads,
        "threadsHasNextPage": threads_next,
        "actionableBotComments": actionable,
        "ignoredBotComments": ignored,
        "commentsHasNextPage": comments_next,
    }


def main(
    argv: list[str] | None = None,
    *,
    fetch: Callable[[int], str] | None = None,
    sleep: Callable[[float], None] | None = None,
    fetch_triage: Callable[[int], dict] | None = None,
) -> int:
    """Watch a PR until ``--until`` or triage unresolved review threads and bot comments."""
    if argv and argv[0] == "triage":
        tp = argparse.ArgumentParser(prog="pr_triage", description="Triage unresolved PR review threads and code-quality bot comments (#921).")
        tp.add_argument("number", type=int)
        tp.add_argument("--json", action="store_true", dest="as_json")
        tp.add_argument("--strict", action="store_true", help="Exit 1 when unresolved threads or actionable bot comments remain.")
        targs = tp.parse_args(argv[1:])
        data = (fetch_triage or _gh_fetch_triage)(int(targs.number))
        if data.get("error"):
            print(json.dumps(data) if targs.as_json else f"pr {targs.number} triage error: {data['error']}")
            return 1
        if targs.as_json:
            print(json.dumps(data, indent=2, sort_keys=True))
        else:
            print(format_pr_triage_report(
                int(targs.number),
                list(data.get("unresolvedThreads") or []),
                list(data.get("actionableBotComments") or []),
                list(data.get("ignoredBotComments") or ()),
            ))
        if targs.strict and (data.get("unresolvedThreads") or data.get("actionableBotComments") or data.get("threadsHasNextPage") or data.get("commentsHasNextPage")):
            return 1
        return 0
    parser = argparse.ArgumentParser(prog="pr_watch", description=__doc__)
    parser.add_argument("number", type=int)
    parser.add_argument("--until", required=True, choices=("merged", "green", "red"))
    parser.add_argument("--backoff", type=float, default=MIN_BACKOFF_SECONDS)
    args = parser.parse_args(argv)
    pause = backoff_seconds(args.backoff)
    read = fetch or _gh_fetch
    pause_for = sleep or time.sleep
    previous = ""
    while True:
        state = str(read(int(args.number)))
        if state != previous:
            print(f"pr {args.number} {state}")
            previous = state
        if _satisfied(state, args.until):
            if args.until == "green" and (
                fetch_triage is not None
                or (fetch is None and _gh_fetch is _ORIG_GH_FETCH and subprocess.run is _ORIG_SUBPROCESS_RUN)
            ):
                data = (fetch_triage or _gh_fetch_triage)(int(args.number))
                if not data.get("error"):
                    if data.get("unresolvedThreads") or data.get("actionableBotComments"):
                        print(format_pr_triage_report(
                            int(args.number),
                            list(data.get("unresolvedThreads") or []),
                            list(data.get("actionableBotComments") or []),
                            list(data.get("ignoredBotComments") or ()),
                        ))
                    if data.get("threadsHasNextPage") or data.get("commentsHasNextPage"):
                        print(f"pr {args.number} warning: triage results truncated (hasNextPage=true); inspect remaining pages via gh api graphql.")
            return 0
        pause_for(pause)
