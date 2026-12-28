#!/usr/bin/env python3
"""
Shipped checks for harness follow-ups.
Install and bootstrap keep their own copies of the path check because the
curl|bash entrypoint runs bootstrap.py before this file exists on disk.
Everything else in this module is what tests and the PR gate call.
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import stat
import subprocess  # nosec B404 - optional rg, fixed argv, no shell.
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping
import sys
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
def _atomic_write_text(path: Path, text: str) -> None:
    helper = Path(__file__).resolve().with_name("atomic_io.py")
    module = _ce_load_module("ce_atomic_io_mindset", helper)
    module.atomic_write_text(path, text)
DISJOINT_MESSAGE = (
    "ChaosEngine source and project trees must be disjoint; self-install from a detached worktree: "
    "git worktree add -f --detach ../ce-src <sha> && install --source ../ce-src/chaos-engine --commit <sha>"
)
STORE_BUDGET_BYTES = {
    "memory": 1200,
    "mempalace": 1600,
    "graphify": 800,
}
MEMORY_NO_HIT_SUMMARY = "memory: no hits"
MEMORY_NO_HIT_MAX_BYTES = 300
USAGE_NAME = "retrieve-usage.json"
USAGE_MAX_RECORDS = 100
USAGE_MAX_BYTES = 65536
HOST_LEASE_SECONDS = 7 * 24 * 60 * 60
ORPHAN_MARK = "orphaned-.chaos-engine-hosts"
RULE_IDS = (
    "disjoint-trees",
    "rg-explicit-path",
    "relevance-floor",
    "retrieve-usage",
    "host-prune",
    "memory-no-hit",
    "riskiest-assumption",
    "plan-receipts",
    "pattern-before-triage",
    "lesson-outcome",
    "rule-retirement",
)
RULE_TRIGGERS_NAME = "rule-triggers.json"
LESSON_NOTES_NAME = "lesson-notes.log"
ASSUMPTION_HEADING = re.compile(r"^##[ \t]+Riskiest assumption[ \t]*$", re.MULTILINE)
AGENTIC_MARKER = "<!-- chaos-engine:agentic -->"
AGENTIC_LABEL = "agentic"
PLAN_HEADING = re.compile(r"^##[ \t]+Plan[ \t]*$", re.MULTILINE)
SCOPE_HEADING = re.compile(r"^##[ \t]+Scope[ \t]*$", re.MULTILINE)
SCOPE_COMMENT = re.compile(r"<!--\s*chaos-engine:scope\b(.*?)-->", re.DOTALL)
RETRIEVE_LINE = re.compile(
    r"^[ \t>*-]*`?retrieve:[ \t]*(?:([\w.-]+)[ \t]+)?(used|skipped|exempt)\b[ \t]*(.*)$", re.MULTILINE | re.IGNORECASE
)
_OVERLAY_EXCUSE = re.compile(
    r"no\s+\.chaos-engine overlay|no installed \.chaos-engine/tool\.py",
    re.IGNORECASE,
)
_CURSOR_CHROME = (
    "CURSOR_AGENT_PR_BODY_BEGIN",
    "CURSOR_AGENT_PR_BODY_END",
    "cursor.com/agents",
)
OUTCOME_HEADING = re.compile(r"^##[ \t]+Outcome changed[ \t]*$", re.MULTILINE)
LESSON_TITLE = re.compile(r"^(?:Lesson|Lessons)\b", re.IGNORECASE)
NEXT_HEADING = re.compile(r"^##[ \t]+", re.MULTILINE)
BOT_AUTHORS = frozenset({"dependabot[bot]", "dependabot", "github-actions[bot]"})
_RG_VALUE_FLAGS = frozenset({
    "-g", "-t", "-T", "-m", "-M", "-e", "-f", "-r", "-A", "-B", "-C",
    "--glob", "--type", "--type-not", "--max-count", "--max-filesize",
    "--regexp", "--file", "--replace", "--context", "--before-context",
    "--after-context",
})
def tree_parts(path: Path) -> tuple[str, ...]:
    """Normalized path parts. Windows compares case-folded, without the extended prefix."""
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path.absolute()
    text = os.fspath(resolved)
    if text.startswith("\\\\?\\") or text.startswith("//?/"):
        text = text[4:]
    parts = tuple(part for part in re.split(r"[\\/]", text) if part not in {"", "."})
    if os.name == "nt":
        parts = tuple(part.casefold() for part in parts)
    return parts
def path_is_inside(child: Path, parent: Path) -> bool:
    left = tree_parts(child)
    right = tree_parts(parent)
    return left == right or (len(left) > len(right) and left[: len(right)] == right)
def trees_are_disjoint(source: Path, project: Path) -> bool:
    return not path_is_inside(source, project) and not path_is_inside(project, source)
def require_disjoint_trees(source: Path, project: Path) -> None:
    if not trees_are_disjoint(source, project):
        raise ValueError(DISJOINT_MESSAGE)
def disjoint_download_parent(project: Path) -> Path:
    """
    A directory whose children cannot sit inside ``project``.
    The portable installer downloads into the system temp directory. On Windows
    that directory is under the user profile, so an install whose project is
    the profile (or any ancestor of TEMP) used to fail the disjoint check.
    """
    project = project.resolve()
    candidates = [Path(tempfile_dir())]
    if project.parent != project:
        candidates.append(project.parent)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local))
    from runtime.user_paths import home_dir
    candidates.append(home_dir() / ".cache")
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            resolved = candidate.resolve()
        except OSError:
            continue
        if path_is_inside(resolved, project):
            continue
        return resolved
    raise ValueError(DISJOINT_MESSAGE)
def tempfile_dir() -> str:
    import tempfile
    return tempfile.gettempdir()
def rg_has_path(argv: list[str]) -> bool:
    """True when ``argv`` already names a search path (the first free arg is the pattern)."""
    args = list(argv[1:] if argv and Path(argv[0]).name in {"rg", "rg.exe"} else argv)
    saw_pattern = False
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--":
            rest = args[index + 1 :]
            if not saw_pattern:
                rest = rest[1:]
            return bool(rest)
        if arg.startswith("-"):
            if arg in _RG_VALUE_FLAGS:
                index += 2
                continue
            index += 1
            continue
        if not saw_pattern:
            saw_pattern = True
            index += 1
            continue
        return True
    return False
def prepare_rg(argv: list[str], *, project: Path | None = None) -> tuple[list[str], bool]:
    """Pathless ``rg`` searches ``.`` and must not read stdin. A pathed ``rg`` is unchanged."""
    _record_check(project, "rg-explicit-path")
    if rg_has_path(argv):
        return list(argv), False
    return [*argv, "."], True
def run_rg(argv: list[str], *, cwd: Path, stdin: int | None = None) -> subprocess.CompletedProcess[str]:
    command, ignore_stdin = prepare_rg(argv, project=cwd)
    return subprocess.run(  # nosec B603 - caller argv plus an explicit path; no shell.
        command,
        cwd=cwd,
        stdin=subprocess.DEVNULL if ignore_stdin else stdin,
        capture_output=True,
        text=True,
        check=False,
    )
def store_budget_bytes(store: str) -> int:
    return STORE_BUDGET_BYTES.get(store, 800)
_TEXT_STOPWORDS = frozenset({"and", "are", "for", "from", "how", "into", "not", "that", "the", "this", "was", "what", "with"})
def relevance_floor(
    hits: list[Mapping[str, Any]],
    query: str,
    *,
    project: Path | None = None,
    texts: Mapping[tuple[str, str], str] | None = None,
) -> list[dict[str, Any]]:
    """Keep hits that share a query token with their label, stored text, or path.
    Label and text matches rank above path-only matches; more matched tokens rank
    higher; ties keep the store's order. No fallback to leftovers.
    """
    _record_check(project, "relevance-floor")
    tokens = {token.casefold() for token in re.findall(r"[A-Za-z0-9_.-]{3,}", query or "")}
    if not tokens:
        return []
    words = tokens - _TEXT_STOPWORDS
    scored: list[tuple[int, int, int, dict[str, Any]]] = []
    for order, hit in enumerate(hits):
        path = str(hit.get("path") or "")
        lowered = path.casefold()
        parts = [part for part in re.split(r"[/_.\\-]+", lowered) if part]
        path_score = sum(1 for token in tokens if token in parts or token in lowered)
        label = str(hit.get("label") or "")
        content = " ".join((label, (texts or {}).get((path, label), ""))).casefold()
        content_score = sum(1 for token in words if token in content) if label else 0
        if path_score or content_score:
            scored.append((-content_score, -path_score, order, dict(hit)))
    scored.sort(key=lambda item: item[:3])
    return [item[3] for item in scored]
def bound_to_budget(text: str, store: str) -> str:
    limit = store_budget_bytes(store)
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    return raw[:limit].decode("utf-8", errors="ignore")
def memory_no_hit_receipt() -> dict[str, Any]:
    summary = MEMORY_NO_HIT_SUMMARY
    receipt = {
        "store": "memory",
        "status": "skipped",
        "reason": "no-relevant-hits",
        "summary": summary,
        "bytes": len(summary.encode("utf-8")),
    }
    if len(json.dumps(receipt).encode("utf-8")) >= MEMORY_NO_HIT_MAX_BYTES:
        raise RuntimeError("memory no-hit receipt exceeds 300 bytes")
    return receipt
def _usage_path(project: Path) -> Path:
    try:
        from runtime.user_paths import workspace_state_dir
        return workspace_state_dir(Path(project)) / USAGE_NAME
    except ImportError:
        try:
            from harness.runtime.user_paths import workspace_state_dir
            return workspace_state_dir(Path(project)) / USAGE_NAME
        except ImportError:
            return Path(project) / ".chaos-engine-state" / USAGE_NAME
def _path_token(path: str) -> str:
    normalized = path.replace("\\", "/").lstrip("./")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]
def record_retrieve_usage(
    project: Path,
    *,
    store: str,
    hit_count: int,
    byte_size: int,
    paths: list[str],
) -> dict[str, Any]:
    """Append one retrieve record. Stores no query text and no document content."""
    if store not in STORE_BUDGET_BYTES:
        store = "memory"
    record = {
        "store": store,
        "hitCount": max(0, int(hit_count)),
        "bytes": max(0, int(byte_size)),
        "cited": False,
        "paths": [_path_token(path) for path in paths[:8] if path],
    }
    path = _usage_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    document = _read_json(path, {"schemaVersion": 1, "records": []})
    records = document.get("records")
    if not isinstance(records, list):
        records = []
    records.append(record)
    records = records[-USAGE_MAX_RECORDS:]
    payload = {"schemaVersion": 1, "records": records}
    encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
    while len(encoded) > USAGE_MAX_BYTES and len(records) > 1:
        records = records[1:]
        payload["records"] = records
        encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
    path.write_bytes(encoded)
    return record
def note_path_read(project: Path, path: str) -> bool:
    """Mark retrieve records whose hit token matches a path read or cited later."""
    target = _path_token(path)
    file_path = _usage_path(project)
    document = _read_json(file_path, {"schemaVersion": 1, "records": []})
    records = document.get("records")
    if not isinstance(records, list):
        return False
    changed = False
    for record in records:
        if not isinstance(record, dict):
            continue
        tokens = record.get("paths")
        if isinstance(tokens, list) and target in tokens and record.get("cited") is not True:
            record["cited"] = True
            changed = True
    if changed:
        _atomic_write_text(file_path, json.dumps(document, sort_keys=True))
    return changed
def usage_rate(project: Path) -> dict[str, Any]:
    document = _read_json(_usage_path(project), {"schemaVersion": 1, "records": []})
    records = [item for item in document.get("records", []) if isinstance(item, dict)]
    cited = sum(1 for item in records if item.get("cited") is True)
    total = len(records)
    return {
        "records": total,
        "cited": cited,
        "rate": (cited / total) if total else 0.0,
    }
def usage_line(project: Path) -> str:
    rate = usage_rate(project)
    return f"retrieve hit use: {rate['cited']}/{rate['records']}"
def _orphan_host_receipt_name(name: str) -> bool:
    if name.startswith(ORPHAN_MARK) or ".chaos-engine-hosts-" in name:
        return True
    if name == "orphaned-hosts-receipt.json":
        return True
    return name.startswith("orphaned-hosts-receipt-") and name.endswith(".json")
def _latest_lstat_mtime(path: Path) -> float | None:
    """Newest lstat mtime of this path and its descendants. Do not follow symlinks."""
    try:
        info = path.lstat()
    except OSError:
        return None
    latest = info.st_mtime
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        return latest
    try:
        entries = list(path.iterdir())
    except OSError:
        return latest
    for entry in entries:
        found = _latest_lstat_mtime(entry)
        if found is not None and found > latest:
            latest = found
    return latest
def _host_state_entries(project: Path) -> list[Path]:
    state = project / ".chaos-engine-state"
    if not state.is_dir():
        return []
    found = []
    for path in sorted(state.iterdir()):
        if _orphan_host_receipt_name(path.name):
            found.append(path)
    return found
def _live_host_names(project: Path) -> set[str]:
    names: set[str] = set()
    if not project.is_dir():
        return names
    for path in project.iterdir():
        name = path.name
        if name == ".chaos-engine-hosts.json" or name.startswith(
            (".chaos-engine-hosts.active-", ".chaos-engine-hosts.removing-")
        ):
            names.add(name)
    state = project / ".chaos-engine-state"
    if state.is_dir() and not state.is_symlink():
        for path in state.iterdir():
            name = path.name
            if name.startswith("hosts.active-") or name.startswith("hosts.removing-"):
                names.add(f".chaos-engine-{name}")
    return names
def prune_orphaned_host_entries(
    project: Path,
    *,
    dry_run: bool = False,
    now: float | None = None,
    lease_seconds: int = HOST_LEASE_SECONDS,
) -> dict[str, Any]:
    """
    Remove aged host entries in ``.chaos-engine-state`` that have no live owner.
    Quarantined ``orphaned-.chaos-engine-hosts*`` entries have no owner and are
    removed once they are older than ``lease_seconds``. Live receipt and active
    anchor files at the project root are never deleted. ``dry_run`` reports only.
    """
    _record_check(project, "host-prune")
    import time
    moment = time.time() if now is None else now
    live = _live_host_names(project)
    removed: list[str] = []
    kept: list[str] = []
    for path in _host_state_entries(project):
        try:
            age = moment - path.stat().st_mtime
        except OSError:
            continue
        original = path.name.removeprefix("orphaned-") if path.name.startswith("orphaned-") else path.name
        if not path.name.startswith(ORPHAN_MARK) and original in live:
            kept.append(path.name)
            continue
        if age < lease_seconds:
            kept.append(path.name)
            continue
        removed.append(path.name)
        if not dry_run:
            path.unlink(missing_ok=True)
    scratch = project / ".chaos-engine-state" / "session-scratch"
    try:
        scratch_info = scratch.lstat()
    except OSError:
        scratch_info = None
    if (
        scratch_info is not None
        and stat.S_ISDIR(scratch_info.st_mode)
        and not stat.S_ISLNK(scratch_info.st_mode)
    ):
        for child in sorted(scratch.iterdir()):
            try:
                info = child.lstat()
            except OSError:
                continue
            if stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode):
                latest = _latest_lstat_mtime(child)
            else:
                latest = info.st_mtime
            if latest is None or moment - latest < lease_seconds:
                continue
            removed.append(child.name)
            if dry_run:
                continue
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                child.unlink(missing_ok=True)
            else:
                import shutil
                shutil.rmtree(child)
    return {
        "dryRun": dry_run,
        "removed": removed,
        "keptLive": sorted(live),
        "kept": kept,
    }
def doctor_followups(project: Path) -> dict[str, Any]:
    """Dry-run host prune plus the retrieve-use rate. Deletes nothing."""
    return {
        "hostPrune": prune_orphaned_host_entries(project, dry_run=True),
        "retrieveUsage": usage_rate(project),
    }
def _section(body: str, heading: re.Pattern[str]) -> str | None:
    match = heading.search(body or "")
    if match is None:
        return None
    rest = body[match.end() :]
    nxt = NEXT_HEADING.search(rest)
    return rest[: nxt.start()] if nxt else rest
def assumption_section_errors(
    body: str, *, author: str = "", project: Path | None = None
) -> list[str]:
    _record_check(project, "riskiest-assumption")
    if author.casefold() in BOT_AUTHORS:
        return []
    text = _section(body or "", ASSUMPTION_HEADING)
    if text is None:
        return [
            "PR body is missing the Riskiest assumption section "
            "(name the assumption and one targeted test, or write N/A)"
        ]
    if re.search(r"\bN/A\b", text):
        return []
    if re.search(r"https?://\S+", text) or re.search(r"`[^`\n]+`", text):
        return []
    return ["Riskiest assumption section needs one targeted test link or explicit N/A"]
def is_agentic(body: str, labels: Iterable[str] = ()) -> bool:
    """Agentic PR: the harness marker is in the body, or the PR carries the ``agentic`` label.
    Branch names do not count: humans use ``fix/`` and ``feat/`` too. The local guard
    refuses an agent's ``gh pr create|edit`` body without the marker, so every
    harness-made PR carries it; the label covers PRs opened outside the hook.
    """
    return AGENTIC_MARKER in (body or "") or AGENTIC_LABEL in {label.strip().casefold() for label in labels}
def _overlay_receipt_failed(verdict: str, reason: str, text: str) -> bool:
    kind = verdict.casefold()
    if kind == "skipped" and _OVERLAY_EXCUSE.search(reason or ""):
        return True
    return kind == "exempt" and bool(_OVERLAY_EXCUSE.search(text))
def forbidden_retrieve_errors(body: str) -> list[str]:
    """Missing-overlay skips are hard failures. Other skip reasons stay valid."""
    text = body or ""
    if any(_overlay_receipt_failed(verdict, reason, text) for _store, verdict, reason in RETRIEVE_LINE.findall(text)):
        return ["missing-overlay retrieve is a hard failure; install the overlay, then retrieve"]
    return []
def provider_chrome_errors(body: str) -> list[str]:
    """Reject a host wrapper around a ChaosEngine pull request body."""
    text = body or ""
    return [f"PR body contains provider chrome `{token}`" for token in _CURSOR_CHROME if token in text]
_SLUG_TAIL = r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}"
_DEFAULT_PREFIXES = ("ChaosEngine/",)
def _strip_head_owner(branch: str) -> str:
    raw = (branch or "").strip()
    if ":" in raw:
        _owner, _, rest = raw.partition(":")
        if rest.strip():
            return rest.strip()
    return raw
def _load_git_branch_policy(project: Path | None = None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    root = project if project is not None else Path.cwd()
    prefixes: list[str] = []
    promotions: list[str] = []
    try:
        from runtime import install_config
        resolved = install_config.resolve_config(Path(root), environ=os.environ)
        raw_pref = resolved.values.get("git.branch_prefixes")
        if isinstance(raw_pref, (list, tuple)):
            prefixes = [str(item).strip() for item in raw_pref if str(item).strip()]
        raw_prom = resolved.values.get("git.promotion_branches")
        if isinstance(raw_prom, (list, tuple)):
            promotions = [str(item).strip() for item in raw_prom if str(item).strip()]
    except Exception:
        pass
    if not prefixes:
        env_pref = os.environ.get("CHAOS_ENGINE_BRANCH_PREFIXES", "").strip()
        if env_pref:
            prefixes = [item.strip() for item in env_pref.split(",") if item.strip()]
    if not promotions:
        env_prom = os.environ.get("CHAOS_ENGINE_PROMOTION_BRANCHES", "").strip()
        if env_prom:
            promotions = [item.strip() for item in env_prom.split(",") if item.strip()]
    return (tuple(prefixes) or _DEFAULT_PREFIXES, tuple(promotions))
def is_promotion_branch(branch: str, *, project: Path | None = None) -> bool:
    """True when *branch* matches configured ``git.promotion_branches`` (#936)."""
    name = _strip_head_owner(branch)
    if not name:
        return False
    _prefixes, promotions = _load_git_branch_policy(project)
    return name in set(promotions)
def branch_prefix_errors(branch: str, *, agentic: bool, project: Path | None = None) -> list[str]:
    """Agentic work uses configured branch prefixes (default ChaosEngine/). Never cursor/ (#936)."""
    name = _strip_head_owner(branch)
    if not name:
        return []
    prefixes, promotions = _load_git_branch_policy(project)
    expected = ", ".join(f"{p}<short-slug>" for p in prefixes)
    is_default = prefixes == _DEFAULT_PREFIXES
    if name.startswith("cursor/"):
        if is_default:
            return ["branch must be ChaosEngine/<short-slug>, never cursor/"]
        return [f"branch must match {expected}, never cursor/"]
    if not agentic:
        return []
    if name in set(promotions):
        return []
    for prefix in prefixes:
        clean = prefix if prefix.endswith("/") else f"{prefix}/"
        if re.fullmatch(re.escape(clean) + _SLUG_TAIL, name):
            return []
    if is_default:
        return [f"agentic branch `{name}` must match ChaosEngine/<short-slug>"]
    return [f"agentic branch `{name}` must match {expected}"]
def plan_receipt_errors(
    body: str, *, author: str = "", project: Path | None = None, labels: Iterable[str] = ()
) -> list[str]:
    """Agentic PRs only: require ``## Plan`` and ``retrieve:`` receipts (used, or skipped with a reason)."""
    _record_check(project, "plan-receipts")
    if author.casefold() in BOT_AUTHORS or not is_agentic(body, labels):
        return []
    errors: list[str] = []
    if _section(body or "", PLAN_HEADING) is None:
        errors.append("PR body is missing the `## Plan` section (spec path and plan steps)")
    receipts = RETRIEVE_LINE.findall(body or "")
    if not receipts:
        errors.append("PR body has no `retrieve: memory|mempalace|graphify used|skipped(<reason>)` receipt line")
    errors += [
        f"retrieve receipt{' for ' + store if store else ''} is {verdict} without a reason"
        for store, verdict, reason in receipts
        if verdict.casefold() != "used" and not re.search(r"\w", reason)
    ]
    return errors
_NEGATED_CLOSING_RE = re.compile(
    r"\b(?:not|no|never|without|doesn't|does\s+not|don't|do\s+not|won't|will\s+not|cannot|can't)\s+"
    r"(?:auto[-\s]?)?(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s*(?:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)?#(\d+)\b",
    re.IGNORECASE,
)
_CODE_SPAN_RE = re.compile(r"```.*?```|`[^`\n]+`", re.DOTALL)
def negated_closing_keyword_errors(body: str) -> list[str]:
    """Reject negated GitHub closing verbs adjacent to #<N> (GitHub still auto-closes them, #1390)."""
    cleaned = _CODE_SPAN_RE.sub(" ", body or "")
    errors: list[str] = []
    for m in _NEGATED_CLOSING_RE.finditer(cleaned):
        errors.append(
            f"negated closing verb `{m.group(0)}` still triggers GitHub auto-close for #{m.group(1)}; "
            f"rephrase as `Related to #{m.group(1)}` (no close/fix/resolve verb adjacent to #{m.group(1)})"
        )
    return errors
def scope_section_errors(body: str, *, require_present: bool = True) -> list[str]:
    """Pre-validate `## Scope` / `<!-- chaos-engine:scope ... -->` bullets before gh pr create (#717)."""
    text = body or ""
    section = _section(text, SCOPE_HEADING)
    comment_match = SCOPE_COMMENT.search(text)
    if section is None and comment_match is None:
        return [
            "PR body is missing `## Scope` (explicit brace-free path prefixes) or `<!-- chaos-engine:scope ... -->`"
        ] if require_present else []
    checked_parts: list[str] = []
    if comment_match is not None:
        checked_parts.append(comment_match.group(1).strip())
    if section is not None:
        bullets = [ln.strip() for ln in section.splitlines() if ln.strip() and not ln.strip().startswith("#")]
        if not bullets and comment_match is None:
            return ["`## Scope` section has no scope path bullets"]
        for ln in bullets:
            if re.search(r"\{[^}\n]*\}", ln):
                return [f"`## Scope` bullet `{ln}` must be brace-free (expand {{a,b}} globs cleanly)"]
            if re.match(r"^[-*]\s+\S+,\s*\S+", ln):
                return [f"`## Scope` bullet `{ln}` must list one path prefix per bullet, not comma-joined items"]
        checked_parts.extend(bullets)
    for part in checked_parts:
        if re.search(r"\{[^}\n]*\}", part):
            return ["PR scope declaration must be brace-free (expand {...} globs explicitly)"]
    return []
def lesson_outcome_errors(
    body: str, *, title: str = "", project: Path | None = None
) -> list[str]:
    if LESSON_TITLE.search(title or "") is None:
        return []
    _record_check(project, "lesson-outcome")
    text = _section(body or "", OUTCOME_HEADING)
    if text is None:
        return [
            "lessons PR is missing the concrete outcome this lesson would have changed "
            "(time, defect, or failure avoided)"
        ]
    if len(text.strip()) < 12:
        return ["lessons PR outcome statement does not name a concrete outcome"]
    return []
def record_lesson_note(project: Path, text: str) -> Path:
    """Append-only note for a lesson that does not clear the outcome bar."""
    path = project / ".chaos-engine-state" / LESSON_NOTES_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(text.strip() + "\n")
    return path
def _triggers_path(project: Path) -> Path:
    return project / ".chaos-engine-state" / RULE_TRIGGERS_NAME
def _record_check(project: Path | None, rule_id: str) -> None:
    """Count one evaluation of a shipped check. Missing project stays a no-op."""
    if project is None:
        return
    try:
        record_rule_trigger(Path(project), rule_id)
    except (OSError, TypeError, ValueError):
        return
def record_rule_trigger(project: Path, rule_id: str, *, when: datetime | None = None) -> dict[str, Any]:
    if rule_id not in RULE_IDS:
        raise ValueError(f"unknown rule id: {rule_id}")
    moment = when or datetime.now(timezone.utc)
    stamp = moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    path = _triggers_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    document = _read_json(path, {"schemaVersion": 1, "rules": {}})
    rules = document.get("rules")
    if not isinstance(rules, dict):
        rules = {}
    current = rules.get(rule_id)
    count = int(current.get("count") or 0) if isinstance(current, dict) else 0
    rules[rule_id] = {"count": count + 1, "lastTriggered": stamp}
    payload = {"schemaVersion": 1, "rules": rules}
    _atomic_write_text(path, json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return rules[rule_id]
def zero_trigger_report(
    project: Path,
    rule_ids: tuple[str, ...] | list[str] | None = None,
    *,
    window_days: int = 30,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Rules with no trigger inside the window. Missing counters count as zero."""
    moment = now or datetime.now(timezone.utc)
    document = _read_json(_triggers_path(project), {"schemaVersion": 1, "rules": {}})
    rules = document.get("rules") if isinstance(document.get("rules"), dict) else {}
    catalog = tuple(rule_ids or RULE_IDS)
    zeros: list[str] = []
    for rule_id in catalog:
        entry = rules.get(rule_id)
        if not isinstance(entry, dict) or int(entry.get("count") or 0) <= 0:
            zeros.append(rule_id)
            continue
        stamp = str(entry.get("lastTriggered") or "")
        try:
            triggered = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            zeros.append(rule_id)
            continue
        age = (moment - triggered).total_seconds()
        if age > window_days * 24 * 60 * 60:
            zeros.append(rule_id)
    return {"windowDays": window_days, "zeroTriggers": zeros, "baseline": not rules}
def sibling_tracker_query(signature: str) -> str:
    """Documented ``gh`` query for nightly trackers that share a signature label."""
    label = signature.strip()
    if label and not label.startswith("nightly-failure:"):
        label = f"nightly-failure:{label}"
    if not re.fullmatch(r"nightly-failure:[a-z0-9][a-z0-9-]{0,63}", label):
        raise ValueError(f"unsupported nightly signature: {signature}")
    repository = "Sh" + "aftHQ/" + "SHA" + "FT_ENGINE"
    return (
        "gh issue list --repo "
        + repository
        + " --state all --label "
        + label
        + " --limit 20 --json number,title,state,url"
    )
def sibling_trackers(signature: str) -> list[dict[str, Any]]:
    """Run the sibling query when ``gh`` is available. Returns [] if it is not."""
    query = sibling_tracker_query(signature)
    try:
        completed = subprocess.run(  # nosec B603 - fixed gh argv built above.
            query.split(),
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if completed.returncode != 0:
        return []
    try:
        payload = json.loads(completed.stdout or "[]")
    except json.JSONDecodeError:
        return []
    return payload if isinstance(payload, list) else []
_NIGHTLY_SHA = re.compile(r"^[0-9a-fA-F]{7,40}$")
_NIGHTLY_RUN = re.compile(r"^(?:https://github\.com/\S+/actions/runs/\d+|\d{6,})$")
_NIGHTLY_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
def sha_is_on_default_branch(repo: str, sha: str, *, reader: Any = None) -> bool:
    """True only when a read says ``sha`` is contained in the default branch.
    A failed read is false, so the tracker stays open.
    """
    if reader is not None:
        try:
            return bool(reader(repo, sha))
        except (OSError, subprocess.SubprocessError, TypeError, ValueError):
            return False
    if _NIGHTLY_REPO.fullmatch(repo or "") is None or _NIGHTLY_SHA.fullmatch(sha or "") is None:
        return False
    try:
        completed = subprocess.run(  # nosec B603 - fixed gh argv, no shell.
            ["gh", "api", f"repos/{repo}/compare/main...{sha}", "--jq", ".status"],
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if completed.returncode != 0:
        return False
    return completed.stdout.strip() in {"behind", "identical"}
def _nightly_evidence(cause_on_main: bool, fixing_sha: str, failing_run: str) -> bool:
    return (
        bool(cause_on_main)
        and _NIGHTLY_SHA.fullmatch(fixing_sha or "") is not None
        and _NIGHTLY_RUN.fullmatch(failing_run or "") is not None
    )
def decide_nightly_failure_close(
    *,
    repo: str,
    number: int,
    cause_on_main: bool,
    fixing_sha: str,
    failing_run: str,
    closing_keyword_in_product_pr: bool = False,
    partial_jobs_dispatch: bool = False,
    branch_reader: Any = None,
) -> dict[str, Any]:
    """A product-PR closing keyword and a partial jobs= dispatch do not close the tracker.
    When the failing cause is already on main, the command is ``gh issue close``
    with a comment that cites the fixing SHA and the failing run. A later red
    nightly may file a new tracker.
    """
    if closing_keyword_in_product_pr:
        return {
            "action": "refuse-closing-keyword",
            "commands": [],
            "comment": "",
            "reason": (
                "Say Related to. A product pull request must not use a closing "
                "keyword on a nightly-failure tracker."
            ),
        }
    on_main = False
    if cause_on_main:
        on_main = sha_is_on_default_branch(repo, fixing_sha, reader=branch_reader)
    evidence = _nightly_evidence(on_main, fixing_sha, failing_run)
    if partial_jobs_dispatch and not evidence:
        return {
            "action": "refuse-partial-dispatch",
            "commands": [],
            "comment": "",
            "reason": "A partial jobs= dispatch is not recovery.",
        }
    valid_target = (
        _NIGHTLY_REPO.fullmatch(repo or "") is not None
        and not isinstance(number, bool)
        and isinstance(number, int)
        and number > 0
    )
    if not evidence or not valid_target:
        return {
            "action": "leave-open",
            "commands": [],
            "comment": "",
            "reason": "The failing cause is not on main with a fixing SHA and a failing run.",
        }
    comment = (
        f"The failing cause is already on main at {fixing_sha}. "
        f"Failing run: {failing_run}. "
        "A later red nightly may file a new tracker."
    )
    command = ["gh", "issue", "close", str(number), "--repo", repo, "--comment", comment]
    return {
        "action": "evidence-close",
        "commands": [command],
        "comment": comment,
        "reason": "cause-on-main",
    }
def _run_gh(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # nosec B603 - gh argv from decide_nightly_failure_close, no shell.
        argv,
        capture_output=True,
        text=True,
        check=False,
    )
def close_nightly_failure_tracker(
    *,
    repo: str,
    number: int,
    cause_on_main: bool,
    fixing_sha: str,
    failing_run: str,
    closing_keyword_in_product_pr: bool = False,
    partial_jobs_dispatch: bool = False,
    runner: Any = None,
    branch_reader: Any = None,
) -> dict[str, Any]:
    """Run the nightly close. Tests pass ``runner``; the default is ``gh`` with no shell."""
    decision = decide_nightly_failure_close(
        repo=repo,
        number=number,
        cause_on_main=cause_on_main,
        fixing_sha=fixing_sha,
        failing_run=failing_run,
        closing_keyword_in_product_pr=closing_keyword_in_product_pr,
        partial_jobs_dispatch=partial_jobs_dispatch,
        branch_reader=branch_reader,
    )
    if decision["action"] != "evidence-close":
        return decision
    run = runner if runner is not None else _run_gh
    results = []
    for command in decision["commands"]:
        result = run(list(command))
        results.append(result)
        code = getattr(result, "returncode", 0)
        if code not in (0, None):
            failed = dict(decision)
            failed["action"] = "close-failed"
            failed["results"] = results
            return failed
    done = dict(decision)
    done["results"] = results
    return done
def _read_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return dict(default)
    return payload if isinstance(payload, dict) else dict(default)
