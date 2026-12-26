from __future__ import annotations
import re
class _LazyPattern:
    """Compile this pattern on first use so other rule groups stay unbuilt."""
    __slots__ = ("_pattern", "_flags", "_compiled")
    def __init__(self, pattern, flags=0):
        self._pattern = pattern
        self._flags = flags
        self._compiled = None
    def _get(self):
        compiled = self._compiled
        if compiled is None:
            compiled = re.compile(self._pattern, self._flags)
            self._compiled = compiled
        return compiled
    def __getattr__(self, name):
        return getattr(self._get(), name)
def _pr_watch_triage_helpers():
    try:
        mod_path = _overlay_module("pr_watch.py")
        if mod_path.is_file():
            return _ce_load_module("ce_pr_watch_g01", mod_path, cache=True)
    except Exception:
        pass
    return None
_USER_PATHS_G01_MOD = None
def _user_paths_g01():
    global _USER_PATHS_G01_MOD
    if _USER_PATHS_G01_MOD is not None:
        return _USER_PATHS_G01_MOD
    for mod_name in ("_ce_user_paths_g01", "_ce_user_paths_g02", "_ce_user_paths_g03", "harness.runtime.user_paths", "runtime.user_paths"):
        mod = sys.modules.get(mod_name)
        if mod is not None and hasattr(mod, "workspace_state_dir"):
            _USER_PATHS_G01_MOD = mod
            return mod
    parents = Path(__file__).resolve().parents
    for parent_idx in (1, 2):
        if parent_idx < len(parents):
            cand = parents[parent_idx] / "runtime" / "user_paths.py"
            if cand.is_file():
                mod = _ce_load_module("_ce_user_paths_g01", cand, cache=True)
                _USER_PATHS_G01_MOD = mod
                return mod
    return None
def _workspace_state_g01(cwd: Path) -> Path:
    base = cwd if isinstance(cwd, Path) else Path(cwd)
    if (base / ".chaos-engine").is_dir() or (base / "harness" / "tool.py").is_file():
        return base / ".chaos-engine-state"
    mod = _user_paths_g01()
    if mod is not None and hasattr(mod, "workspace_state_dir"):
        try:
            return mod.workspace_state_dir(base)
        except Exception:
            pass
    return base / ".chaos-engine-state"
def _bot_comments_waived(snapshot: Mapping) -> bool:
    if snapshot.get("waiveBotComments") is True:
        return True
    number = snapshot.get("number")
    if not isinstance(number, int) or isinstance(number, bool):
        return False
    state_dirs: list[Path] = []
    for raw in (snapshot.get("stateDir"), os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip()):
        if raw:
            state_dirs.append(Path(str(raw)))
    state_dirs.append(_workspace_state_g01(Path.cwd()))
    head_sha = str(snapshot.get("headRefOid") or "").strip()
    for sdir in state_dirs:
        waiver = sdir / "pr-bot-waiver.json"
        if not waiver.is_file() or waiver.is_symlink():
            continue
        try:
            doc = json.loads(waiver.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(doc, Mapping):
            continue
        bound_sha = str(doc.get("headRefOid") or "").strip()
        if bound_sha and bound_sha != head_sha:
            continue
        waived_num = doc.get("number")
        if not isinstance(waived_num, bool) and waived_num == number:
            return True
        numbers = doc.get("numbers")
        if isinstance(numbers, list) and any(not isinstance(x, bool) and x == number for x in numbers):
            return True
    return False
def _format_triage_lines(threads: object, bots: object) -> str:
    lines: list[str] = []
    if isinstance(threads, list):
        for item in threads[:5]:
            if not isinstance(item, Mapping):
                continue
            loc = str(item.get("path") or "<unknown>")
            if item.get("line"):
                loc += f":{item['line']}"
            who = f" (@{item['author']})" if item.get("author") else ""
            snip = f": {item['body']}" if item.get("body") else ""
            lines.append(f"- thread {loc}{who}{snip}")
    if isinstance(bots, list):
        for item in bots[:5]:
            if not isinstance(item, Mapping):
                continue
            who = f"@{item.get('author') or 'bot'}"
            snip = f": {item['body']}" if item.get("body") else ""
            lines.append(f"- bot {who}{snip}")
    return ("\n" + "\n".join(lines)) if lines else ""
def merge_readiness_reason(snapshot: Mapping, *, admin_receipt_verified: bool = False) -> str:
    """Empty when merge is allowed. A denial when checks or review threads are not ready.
    A pending check is not success. An empty check list has not finished.
    A skipped required check is not success. When at least one check is
    required, only that set is decided: ``isRequired: false`` does not block.
    One exception: an installer diff (``install.py``, ``bootstrap.py``,
    ``runtime/dependencies.py``, ``install.sh``, or ``install.ps1``) — or a
    truncated/unreadable file list — still blocks on a failed, cancelled, or
    pending installer-contract check that is not required. ``SKIPPED`` and
    ``NEUTRAL`` stay outside that set.
    When no check is required, ``SKIPPED`` and ``NEUTRAL`` with
    ``isRequired: false`` stay outside the set, and a failure, cancellation,
    or pending check still blocks. An unmarked skip still blocks, so a probe
    that cannot read ``isRequired`` does not let every skip pass.
    ``DRAFT``, ``DIRTY``, and ``BLOCKED`` deny. ``BEHIND`` does not deny by itself.
    ``UNSTABLE`` does not deny by itself.
    """
    error = str(snapshot.get("error") or "").strip()
    if error:
        return "ChaosEngine refused gh pr merge: " + error
    state = str(snapshot.get("mergeStateStatus") or "").strip().upper()
    merge_queue_enqueue = (
        state == "BLOCKED"
        and snapshot.get("baseHasMergeQueue") is True
        and snapshot.get("hasStrategyFlag") is not True
        and str(snapshot.get("reviewDecision") or "").strip().upper()
        not in {"CHANGES_REQUESTED", "REVIEW_REQUIRED"}
    )
    if state in {"DRAFT", "DIRTY"} or (state == "BLOCKED" and not merge_queue_enqueue and not admin_receipt_verified):
        return "ChaosEngine refused gh pr merge: merge state is " + state + "."
    if snapshot.get("baseHasMergeQueue") is True and snapshot.get("hasDeleteBranchFlag") is True:
        return (
            "ChaosEngine refused gh pr merge: cannot pass -d or --delete-branch when merge_queue is enabled on the base branch; "
            "run gh pr merge without --delete-branch and clean up local branches post-merge."
        )
    if snapshot.get("hasNextPage") is True:
        return "ChaosEngine refused gh pr merge: review threads could not be completely read."
    waived_bots = _bot_comments_waived(snapshot)
    if snapshot.get("commentsHasNextPage") is True and not waived_bots:
        return "ChaosEngine refused gh pr merge: PR comments could not be completely read."
    unresolved = snapshot.get("unresolved")
    if isinstance(unresolved, bool) or not isinstance(unresolved, int) or unresolved < 0:
        return "ChaosEngine refused gh pr merge: review threads could not be read."
    if unresolved:
        detail = _format_triage_lines(snapshot.get("unresolvedThreads"), ())
        return "ChaosEngine refused gh pr merge: review comments are still open." + detail
    actionable_bots = snapshot.get("actionableBotComments")
    if isinstance(actionable_bots, list) and actionable_bots and not waived_bots:
        detail = _format_triage_lines((), actionable_bots)
        return (
            "ChaosEngine refused gh pr merge: review comments are still open "
            "(actionable code-quality bot feedback)." + detail
        )
    checks = snapshot.get("checks")
    if not isinstance(checks, list) or not checks:
        if admin_receipt_verified:
            return ""
        if isinstance(checks, list) and state == "CLEAN" and snapshot.get("repoHasWorkflows") is False:
            return ""
        return "ChaosEngine refused gh pr merge: CI checks have not finished."
    if admin_receipt_verified:
        return ""
    checks = _collapse_superseded_checks(checks)
    required_present = any(
        isinstance(check, Mapping) and check.get("isRequired") is True for check in checks
    )
    installer_diff = _diff_touches_installer(snapshot) or _diff_files_incomplete(snapshot)
    reclaimed_checks: list[tuple[Mapping, str]] = []
    for check in checks:
        if _skippable_nonrequired(check, required_present, installer_diff):
            continue
        if _pr_check_waived(check, snapshot):
            continue
        reason = _check_block_reason(check)
        if reason:
            if isinstance(check, Mapping) and _confirmed_runner_reclaim_cancel(check):
                if "pending a rerun" in reason:
                    check_name = str(check.get("name") or "installer-contract")
                    reason = (
                        check_name
                        + " had a second empty-step cancel (runner problem, not a failed test)."
                    )
                reclaimed_checks.append((check, reason))
                continue
            if installer_diff and isinstance(check, Mapping) and _is_installer_contract_check(check):
                if "installer-contract" not in reason.casefold():
                    reason = "installer-contract " + reason
            return "ChaosEngine refused gh pr merge: " + reason
    if reclaimed_checks:
        waiver, _waiver_path = _find_runner_reclaim_waiver(snapshot)
        if waiver is not None:
            return ""
        first_check, first_reason = reclaimed_checks[0]
        if installer_diff and _is_installer_contract_check(first_check):
            if "installer-contract" not in first_reason.casefold():
                first_reason = "installer-contract " + first_reason
        return "ChaosEngine refused gh pr merge: " + first_reason
    return ""
def _skippable_nonrequired(check: object, required_present: bool, installer_diff: bool) -> bool:
    if not isinstance(check, Mapping) or check.get("isRequired") is not False:
        return False
    outside = _check_conclusion(check) in _OUTSIDE_REQUIRED_CONCLUSIONS
    binds = installer_diff and _is_installer_contract_check(check)
    return outside or (required_present and not binds)
def _snapshot_has_confirmed_reclaim(snapshot: Mapping) -> bool:
    raw_checks = snapshot.get("checks")
    if not isinstance(raw_checks, list) or not raw_checks:
        return False
    checks = _collapse_superseded_checks(raw_checks)
    required_present = any(isinstance(c, Mapping) and c.get("isRequired") is True for c in checks)
    installer_diff = _diff_touches_installer(snapshot) or _diff_files_incomplete(snapshot)
    return any(
        not _skippable_nonrequired(c, required_present, installer_diff) and _confirmed_runner_reclaim_cancel(c)
        for c in checks
    )
def _accepts_kwarg(fn: object, name: str) -> bool:
    import inspect
    try:
        sig = inspect.signature(fn)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    return any(
        p.kind == inspect.Parameter.VAR_KEYWORD or p.name == name
        for p in sig.parameters.values()
    )
def _call_gh_json(args: list[str], cwd: Path | None = None) -> tuple[object | None, str]:
    if cwd is not None and _accepts_kwarg(_gh_json, "cwd"):
        return _gh_json(args, cwd=cwd)
    return _gh_json(args)
def _gh_json(args: list[str], cwd: Path | None = None) -> tuple[object | None, str]:
    gh = _which("gh")
    if not gh:
        return None, "gh is missing."
    try:
        completed = subprocess.run(  # nosec B603 - absolute gh from which, fixed argv.
            [gh, *args],
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
            text=True,
            timeout=_OPEN_PR_GH_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None, "gh timed out."
    except OSError:
        return None, "gh could not be started."
    if completed.returncode != 0:
        return None, "gh could not read the pull request."
    try:
        return json.loads(completed.stdout or ""), ""
    except json.JSONDecodeError:
        return None, "gh returned invalid JSON."
def _valid_iso_ts(value: object) -> str:
    text = value.strip() if isinstance(value, str) else ""
    return text if text and not text.startswith("0001-") else ""
def _parse_iso_epoch(text: str) -> float | None:
    if not text:
        return None
    import datetime as _dt
    normalized = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = _dt.datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_dt.timezone.utc)
    return parsed.timestamp()
def _check_effective_ts(check: Mapping) -> tuple[float | None, str]:
    cands = [
        raw
        for raw in (
            _valid_iso_ts(check.get("completedAt")),
            _valid_iso_ts(check.get("startedAt")),
            _valid_iso_ts(check.get("createdAt")),
        )
        if raw
    ]
    if not cands:
        return None, ""
    epochs = [(ep, raw) for raw in cands if (ep := _parse_iso_epoch(raw)) is not None]
    if epochs:
        return max(epochs, key=lambda pair: pair[0])
    return None, max(cands)
def _check_db_id(check: Mapping) -> int:
    raw = check.get("databaseId")
    return raw if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0 else 0
def _check_is_completed(check: Mapping) -> bool:
    if not str(check.get("name") or "").strip() and "context" in check:
        return str(check.get("state") or "").strip().upper() not in {"", "PENDING", "EXPECTED"}
    status = str(check.get("status") or "").strip().upper()
    if status == "COMPLETED":
        return True
    return status == "" and "conclusion" in check and bool(str(check.get("conclusion") or "").strip())
def _check_collapse_key(check: object) -> tuple[str, str, str] | None:
    if not isinstance(check, Mapping):
        return None
    name = str(check.get("name") or "").strip().casefold()
    if not name and "context" in check:
        ctx = str(check.get("context") or "").strip().casefold()
        return ("StatusContext", "", ctx) if ctx else None
    if not name:
        return None
    workflow = str(check.get("workflowName") or "").strip().casefold()
    return ("CheckRun", workflow, name)
def _is_newer_check(candidate: Mapping, current: Mapping) -> bool:
    cand_id = _check_db_id(candidate)
    cur_id = _check_db_id(current)
    if cand_id and cur_id and cand_id != cur_id:
        return cand_id > cur_id
    cand_ep, cand_raw = _check_effective_ts(candidate)
    cur_ep, cur_raw = _check_effective_ts(current)
    cand_done = _check_is_completed(candidate)
    cur_done = _check_is_completed(current)
    if not cand_raw and not cand_done and cur_done:
        return True
    if not cur_raw and not cur_done and cand_done:
        return False
    if cand_ep is not None and cur_ep is not None and cand_ep != cur_ep:
        return cand_ep > cur_ep
    if cand_raw and cur_raw and cand_raw != cur_raw:
        return cand_raw > cur_raw
    return True
def _collapse_superseded_checks(checks: list) -> list:
    """Keep only the latest run per ``(kind, workflowName, name/context)`` (#823)."""
    collapsed: list = []
    positions: dict[tuple[str, str, str], int] = {}
    for item in checks:
        key = _check_collapse_key(item)
        if key is None:
            collapsed.append(item)
            continue
        existing_idx = positions.get(key)
        if existing_idx is None:
            positions[key] = len(collapsed)
            collapsed.append(item)
            continue
        current = collapsed[existing_idx]
        if _is_newer_check(item, current):
            merged = dict(item)
            if "isRequired" not in merged and current.get("isRequired") is True:
                merged["isRequired"] = True
            collapsed[existing_idx] = merged
    return collapsed
def checks_from_rollup_contexts(nodes: list) -> list:
    """Map GraphQL status-check nodes to the dicts ``merge_readiness_reason`` reads.
    ``isRequired`` is copied only when GitHub returned a boolean. A missing flag
    stays unmarked so the gate treats that check as required. Superseded runs
    for the same check name/workflow collapse to the latest run (#823).
    """
    checks: list = []
    for node in nodes:
        if not isinstance(node, Mapping):
            checks.append(node)
            continue
        if node.get("__typename") == "StatusContext":
            item: dict = {
                "context": str(node.get("context") or ""),
                "state": str(node.get("state") or ""),
            }
            created_at = _valid_iso_ts(node.get("createdAt"))
            if created_at:
                item["createdAt"] = created_at
        else:
            item = {
                "name": str(node.get("name") or ""),
                "status": str(node.get("status") or ""),
                "conclusion": str(node.get("conclusion") or ""),
            }
            for ts_key in ("startedAt", "completedAt"):
                ts_val = _valid_iso_ts(node.get(ts_key))
                if ts_val:
                    item[ts_key] = ts_val
            if isinstance(node.get("databaseId"), int) and not isinstance(node.get("databaseId"), bool):
                item["databaseId"] = node["databaseId"]
            if isinstance(node.get("steps"), list):
                item["steps"] = list(node["steps"])
            if isinstance(node.get("stepCount"), int) and not isinstance(node.get("stepCount"), bool):
                item["stepCount"] = node["stepCount"]
            for attempt_key in ("runAttempt", "emptyStepCancelCount"):
                val = node.get(attempt_key)
                if isinstance(val, int) and not isinstance(val, bool) and val >= 1:
                    item[attempt_key] = val
        if isinstance(node.get("isRequired"), bool):
            item["isRequired"] = node["isRequired"]
        workflow = _check_workflow_name(node)
        if workflow:
            item["workflowName"] = workflow
        checks.append(item)
    return _collapse_superseded_checks(checks)
def _check_workflow_name(node: Mapping) -> str:
    """Workflow name from a direct field or ``checkSuite.workflowRun.workflow.name``."""
    direct = node.get("workflowName")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    suite = node.get("checkSuite")
    if not isinstance(suite, Mapping):
        return ""
    run = suite.get("workflowRun")
    if not isinstance(run, Mapping):
        return ""
    workflow = run.get("workflow")
    if not isinstance(workflow, Mapping):
        return ""
    name = workflow.get("name")
    return name.strip() if isinstance(name, str) else ""
def _file_paths(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    paths: list[str] = []
    for item in value:
        if isinstance(item, str):
            paths.append(item)
        elif isinstance(item, Mapping):
            path = item.get("path")
            if isinstance(path, str):
                paths.append(path)
    return paths
def _marked_required_checks(
    owner: str, name: str, number: str, pr_id: str, *, cwd: Path | None = None, deadline: float | None = None
) -> tuple[list | None, str]:
    """Return checks with ``isRequired`` set, or ``(None, "")`` when the query cannot be read.
    Paginates ``statusCheckRollup.contexts`` with ``endCursor`` (bounded to 20 pages,
    cycle-checked via ``seen_cursors``, and bounded by ``deadline``).
    Page-1 failure falls back to the unmarked REST rollup; any gap/error/cap on a
    subsequent page fails closed so truncated rollups cannot mask failing checks.
    """
    if not re.fullmatch(r"[A-Za-z0-9_-]+", pr_id or ""):
        return None, ""
    end_time = deadline if deadline is not None else (time.monotonic() + 60.0)
    collected: list = []
    seen_cursors: set[str] = set()
    cursor = ""
    for page_idx in range(20):
        if time.monotonic() >= end_time:
            return None, "CI checks pagination timed out."
        after_clause = ', after: "%s"' % cursor if cursor else ""
        query = (
            "query { repository(owner: \"%s\", name: \"%s\") { pullRequest(number: %d) "
            "{ commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 100%s) "
            "{ pageInfo { hasNextPage endCursor } nodes { __typename "
            "... on CheckRun { databaseId name status conclusion startedAt completedAt isRequired(pullRequestId: \"%s\") "
            "checkSuite { workflowRun { workflow { name } } } } "
            "... on StatusContext { context state createdAt isRequired(pullRequestId: \"%s\") } "
            "} } } } } } } } }"
            % (owner, name, int(number), after_clause, pr_id, pr_id)
        )
        graph, graph_error = _call_gh_json(["api", "graphql", "-f", "query=" + query], cwd=cwd)
        if graph_error or not isinstance(graph, dict) or graph.get("errors"):
            if page_idx == 0:
                return None, ""
            return None, "CI checks could not be completely read."
        try:
            commit = graph["data"]["repository"]["pullRequest"]["commits"]["nodes"][0]["commit"]
            contexts = commit["statusCheckRollup"]["contexts"]
            page = contexts["pageInfo"]
            nodes = contexts["nodes"]
        except (KeyError, TypeError, IndexError):
            if page_idx == 0:
                return None, ""
            return None, "CI checks could not be completely read."
        if not isinstance(page, dict) or not isinstance(nodes, list):
            if page_idx == 0:
                return None, ""
            return None, "CI checks could not be completely read."
        collected.extend(nodes)
        has_next = page.get("hasNextPage")
        if has_next is False:
            return checks_from_rollup_contexts(collected), ""
        if has_next is not True:
            return None, "CI checks could not be completely read."
        next_cursor = page.get("endCursor")
        if (
            not isinstance(next_cursor, str)
            or not next_cursor
            or not re.fullmatch(r"[A-Za-z0-9_=+/.-]+", next_cursor)
            or next_cursor in seen_cursors
        ):
            return None, "CI checks could not be completely read."
        seen_cursors.add(next_cursor)
        cursor = next_cursor
    return None, "CI checks did not fit in page limit."
def _paginate_pr_files(
    owner: str,
    name: str,
    number: str,
    initial_files: list[str],
    end_cursor: object,
    *,
    cwd: Path | None = None,
    deadline: float | None = None,
) -> tuple[list[str], bool]:
    """Fetch remaining PR file pages until ``hasNextPage`` is false (fail-closed on gap/cycle/deadline)."""
    end_time = deadline if deadline is not None else (time.monotonic() + 60.0)
    collected = list(initial_files)
    seen_cursors: set[str] = set()
    cursor = end_cursor if isinstance(end_cursor, str) and end_cursor else ""
    for _ in range(30):
        if time.monotonic() >= end_time:
            return collected, False
        if not cursor or not re.fullmatch(r"[A-Za-z0-9_=+/.-]+", cursor) or cursor in seen_cursors:
            return collected, False
        seen_cursors.add(cursor)
        query = (
            "query { repository(owner: \"%s\", name: \"%s\") { pullRequest(number: %d) "
            "{ files(first: 100, after: \"%s\") { pageInfo { hasNextPage endCursor } nodes { path } } } } }"
            % (owner, name, int(number), cursor)
        )
        graph, graph_error = _call_gh_json(["api", "graphql", "-f", "query=" + query], cwd=cwd)
        if graph_error or not isinstance(graph, dict) or graph.get("errors"):
            return collected, False
        try:
            connection = graph["data"]["repository"]["pullRequest"]["files"]
            page_info = connection["pageInfo"]
            nodes = connection["nodes"]
        except (KeyError, TypeError):
            return collected, False
        if not isinstance(page_info, dict) or not isinstance(nodes, list):
            return collected, False
        collected.extend(_file_paths(nodes))
        has_next = page_info.get("hasNextPage")
        if has_next is False:
            return collected, True
        if has_next is not True:
            return collected, False
        next_cursor = page_info.get("endCursor")
        cursor = next_cursor if isinstance(next_cursor, str) and next_cursor else ""
    return collected, False
def _paginate_review_threads(
    owner: str,
    name: str,
    number: str,
    initial_nodes: list[object],
    end_cursor: object,
    *,
    cwd: Path | None = None,
    deadline: float | None = None,
) -> tuple[list[object], bool]:
    """Fetch remaining PR review thread pages; returns ``(nodes, has_next_page)`` (fail-closed on gap/cycle/deadline)."""
    end_time = deadline if deadline is not None else (time.monotonic() + 60.0)
    collected = list(initial_nodes)
    seen_cursors: set[str] = set()
    cursor = end_cursor if isinstance(end_cursor, str) and end_cursor else ""
    for _ in range(20):
        if time.monotonic() >= end_time:
            return collected, True
        if not cursor or not re.fullmatch(r"[A-Za-z0-9_=+/.-]+", cursor) or cursor in seen_cursors:
            return collected, True
        seen_cursors.add(cursor)
        query = (
            "query { repository(owner: \"%s\", name: \"%s\") { pullRequest(number: %d) "
            "{ reviewThreads(first: 100, after: \"%s\") { pageInfo { hasNextPage endCursor } "
            "nodes { id isResolved path line comments(first: 1) { nodes { author { __typename login } body } } } } } } }"
            % (owner, name, int(number), cursor)
        )
        graph, graph_error = _call_gh_json(["api", "graphql", "-f", "query=" + query], cwd=cwd)
        if graph_error or not isinstance(graph, dict) or graph.get("errors"):
            return collected, True
        try:
            conn = graph["data"]["repository"]["pullRequest"]["reviewThreads"]
            page_info = conn["pageInfo"]
            nodes = conn["nodes"]
        except (KeyError, TypeError):
            return collected, True
        if not isinstance(page_info, dict) or not isinstance(nodes, list):
            return collected, True
        collected.extend(nodes)
        has_next = page_info.get("hasNextPage")
        if has_next is False:
            return collected, False
        if has_next is not True:
            return collected, True
        next_cursor = page_info.get("endCursor")
        cursor = next_cursor if isinstance(next_cursor, str) and next_cursor else ""
    return collected, True
def _paginate_pr_comments(
    owner: str,
    name: str,
    number: str,
    initial_nodes: list[object],
    end_cursor: object,
    *,
    cwd: Path | None = None,
    deadline: float | None = None,
) -> tuple[list[object], bool]:
    """Fetch remaining PR comment pages; returns ``(nodes, has_next_page)`` (fail-closed on gap/cycle/deadline)."""
    end_time = deadline if deadline is not None else (time.monotonic() + 60.0)
    collected = list(initial_nodes)
    seen_cursors: set[str] = set()
    cursor = end_cursor if isinstance(end_cursor, str) and end_cursor else ""
    for _ in range(20):
        if time.monotonic() >= end_time:
            return collected, True
        if not cursor or not re.fullmatch(r"[A-Za-z0-9_=+/.-]+", cursor) or cursor in seen_cursors:
            return collected, True
        seen_cursors.add(cursor)
        query = (
            "query { repository(owner: \"%s\", name: \"%s\") { pullRequest(number: %d) "
            "{ comments(first: 100, after: \"%s\") { pageInfo { hasNextPage endCursor } "
            "nodes { id author { __typename login } body isMinimized } } } } }"
            % (owner, name, int(number), cursor)
        )
        graph, graph_error = _call_gh_json(["api", "graphql", "-f", "query=" + query], cwd=cwd)
        if graph_error or not isinstance(graph, dict) or graph.get("errors"):
            return collected, True
        try:
            conn = graph["data"]["repository"]["pullRequest"]["comments"]
            page_info = conn["pageInfo"]
            nodes = conn["nodes"]
        except (KeyError, TypeError):
            return collected, True
        if not isinstance(page_info, dict) or not isinstance(nodes, list):
            return collected, True
        collected.extend(nodes)
        has_next = page_info.get("hasNextPage")
        if has_next is False:
            return collected, False
        if has_next is not True:
            return collected, True
        next_cursor = page_info.get("endCursor")
        cursor = next_cursor if isinstance(next_cursor, str) and next_cursor else ""
    return collected, True
def live_merge_probe(
    target: str,
    *,
    repo: str | None = None,
    has_strategy_flag: bool | None = None,
    cwd: Path | None = None,
) -> dict:
    """Read check rollup, complete PR files, and unresolved review threads. Fail closed on any gap."""
    view = [
        "pr", "view", "--json",
        "id,statusCheckRollup,url,mergeStateStatus,baseRefName,reviewDecision,files,headRefOid",
    ]
    if repo:
        view.extend(["--repo", repo])
    if target:
        view.insert(2, target)
    payload, error = _call_gh_json(view, cwd=cwd)
    if error:
        if error == "gh could not read the pull request." and not repo:
            return {"error": "gh could not read the pull request (pass -R owner/repo or cd into the target repo)."}
        return {"error": error}
    if not isinstance(payload, dict):
        return {"error": "gh could not read the pull request."}
    match = _PR_URL.search(str(payload.get("url") or ""))
    if match is None:
        return {"error": "the pull request URL could not be read."}
    owner, name, number = match.group(1), match.group(2), match.group(3)
    if _GITHUB_NAME.fullmatch(owner) is None or _GITHUB_NAME.fullmatch(name) is None:
        return {"error": "the pull request URL could not be read."}
    merge_state = str(payload.get("mergeStateStatus") or "").strip().upper()
    base_ref = str(payload.get("baseRefName") or "").strip()
    review_decision = str(payload.get("reviewDecision") or "").strip()
    base_has_merge_queue = False
    if merge_state == "BLOCKED" and has_strategy_flag is not True and base_ref:
        import urllib.parse
        encoded_base = urllib.parse.quote(base_ref, safe="")
        rules_path = "repos/%s/%s/rules/branches/%s" % (owner, name, encoded_base)
        rules, rules_error = _call_gh_json(["api", rules_path], cwd=cwd)
        if not rules_error and isinstance(rules, list):
            base_has_merge_queue = any(
                isinstance(rule, Mapping) and rule.get("type") == "merge_queue"
                for rule in rules
            )
    query = (
        "query { repository(owner: \"%s\", name: \"%s\") { "
        "workflowsDir: object(expression: \"HEAD:.github/workflows\") { __typename ... on Tree { entries { name } } } "
        "pullRequest(number: %d) "
        "{ files(first: 100) { pageInfo { hasNextPage endCursor } nodes { path } } "
        "reviewThreads(first: 100) { pageInfo { hasNextPage endCursor } nodes { id isResolved path line comments(first: 1) { nodes { author { __typename login } body } } } } "
        "comments(first: 100) { pageInfo { hasNextPage endCursor } nodes { id author { __typename login } body isMinimized } } } } }"
        % (owner, name, int(number))
    )
    graph, graph_error = _call_gh_json(["api", "graphql", "-f", "query=" + query], cwd=cwd)
    if graph_error:
        return {"error": graph_error}
    if not isinstance(graph, dict) or graph.get("errors"):
        return {"error": "review threads could not be read."}
    repo_has_workflows: bool | None = None
    try:
        repo_node = graph["data"]["repository"]
        if isinstance(repo_node, dict) and "workflowsDir" in repo_node:
            wf_obj = repo_node.get("workflowsDir")
            if wf_obj is None:
                repo_has_workflows = False
            elif isinstance(wf_obj, dict) and isinstance(wf_obj.get("entries"), list):
                repo_has_workflows = any(
                    isinstance(e, dict) and str(e.get("name") or "").casefold().endswith((".yml", ".yaml"))
                    for e in wf_obj["entries"]
                )
        pull = repo_node["pullRequest"]
        threads = pull["reviewThreads"]
        page = threads["pageInfo"]
        nodes = threads["nodes"]
    except (KeyError, TypeError):
        return {"error": "review threads could not be read."}
    deadline = time.monotonic() + 60.0
    graphql_files: list[str] = []
    graphql_files_had_page_info = False
    files_complete = False
    if isinstance(pull, dict):
        connection = pull.get("files")
        if isinstance(connection, dict):
            graphql_files = _file_paths(connection.get("nodes"))
            file_page = connection.get("pageInfo")
            if isinstance(file_page, dict):
                graphql_files_had_page_info = True
                if file_page.get("hasNextPage") is True:
                    graphql_files, files_complete = _paginate_pr_files(
                        owner, name, number, graphql_files, file_page.get("endCursor"), cwd=cwd, deadline=deadline
                    )
                elif file_page.get("hasNextPage") is False and isinstance(connection.get("nodes"), list):
                    files_complete = True
    if not isinstance(nodes, list) or not isinstance(page, dict):
        return {"error": "review threads could not be read."}
    threads_has_next = page.get("hasNextPage")
    if threads_has_next is True:
        nodes, threads_more = _paginate_review_threads(
            owner, name, number, list(nodes), page.get("endCursor"), cwd=cwd, deadline=deadline
        )
        page = {"hasNextPage": threads_more}
    elif threads_has_next is not False:
        return {"error": "review threads could not be read."}
    raw_comments = pull.get("comments") if isinstance(pull, dict) else None
    comments_page_unreadable = not (isinstance(raw_comments, dict) and isinstance(raw_comments.get("nodes"), list))
    if not comments_page_unreadable:
        cpage = raw_comments.get("pageInfo")
        cnodes = list(raw_comments["nodes"])
        if isinstance(cpage, dict) and cpage.get("hasNextPage") is True:
            cnodes, paged_more = _paginate_pr_comments(
                owner, name, number, cnodes, cpage.get("endCursor"), cwd=cwd, deadline=deadline
            )
            raw_comments = {"pageInfo": {"hasNextPage": paged_more}, "nodes": cnodes}
        elif not isinstance(cpage, dict) or cpage.get("hasNextPage") is not False:
            comments_page_unreadable = True
    triage_mod = _pr_watch_triage_helpers()
    if triage_mod is not None:
        unresolved_threads, _ = triage_mod.extract_unresolved_threads({"pageInfo": page, "nodes": nodes})
        actionable_bots, ignored_bots, comments_next = triage_mod.extract_actionable_bot_comments(raw_comments)
        unresolved = len(unresolved_threads)
    else:
        unresolved_threads = []
        unresolved = 0
        for node in nodes:
            if not isinstance(node, dict) or node.get("isResolved") is not True:
                unresolved += 1
        actionable_bots, ignored_bots, comments_next = [], [], False
        if isinstance(raw_comments, dict):
            cp = raw_comments.get("pageInfo")
            comments_next = not isinstance(cp, dict) or cp.get("hasNextPage") is not False
            for cnode in raw_comments.get("nodes") or ():
                if not isinstance(cnode, dict) or cnode.get("isMinimized") is True:
                    continue
                auth = cnode.get("author") if isinstance(cnode.get("author"), dict) else {}
                login = str(auth.get("login") or "")
                is_bot = auth.get("__typename") == "Bot" or login.casefold().endswith("[bot]")
                if is_bot and str(cnode.get("body") or "").strip():
                    actionable_bots.append({"id": str(cnode.get("id") or ""), "author": login, "body": str(cnode.get("body") or "")[:120], "kind": "actionable"})
    if comments_page_unreadable:
        comments_next = True
    checks = payload.get("statusCheckRollup")
    if not isinstance(checks, list):
        checks = []
    marked, mark_error = _marked_required_checks(owner, name, number, str(payload.get("id") or ""), cwd=cwd, deadline=deadline)
    if mark_error:
        return {"error": mark_error}
    if marked is not None:
        checks = marked
    for check in checks:
        if (
            isinstance(check, dict)
            and _is_installer_contract_check(check)
            and _check_conclusion(check) == "CANCELLED"
            and "steps" not in check
            and "stepCount" not in check
        ):
            job_id = check.get("databaseId")
            if not (isinstance(job_id, int) and not isinstance(job_id, bool) and job_id > 0):
                m = re.search(r"/job/(\d+)\b", str(check.get("detailsUrl") or ""))
                job_id = int(m.group(1)) if m else 0
            if isinstance(job_id, int) and not isinstance(job_id, bool) and job_id > 0:
                job_payload, job_err = _call_gh_json(["api", f"repos/{owner}/{name}/actions/jobs/{job_id}"], cwd=cwd)
                if not job_err and isinstance(job_payload, Mapping):
                    if isinstance(job_payload.get("steps"), list):
                        check["steps"] = list(job_payload["steps"])
                    run_attempt = job_payload.get("run_attempt")
                    if isinstance(run_attempt, int) and not isinstance(run_attempt, bool) and run_attempt >= 1:
                        check["runAttempt"] = run_attempt
    view_files = _file_paths(payload.get("files"))
    if graphql_files:
        combined_files = list(dict.fromkeys([*view_files, *graphql_files]))
    else:
        combined_files = view_files
        if view_files and (not graphql_files_had_page_info or len(view_files) >= 100):
            files_complete = len(view_files) < 100
    if repo_has_workflows is False:
        if not files_complete:
            repo_has_workflows = None
        elif any(
            f.startswith(".github/workflows/") and f.casefold().endswith((".yml", ".yaml"))
            for f in combined_files
        ):
            repo_has_workflows = True
    snapshot = {
        "number": int(number),
        "url": str(payload.get("url") or "").strip(),
        "checks": checks,
        "unresolved": unresolved,
        "unresolvedThreads": unresolved_threads,
        "actionableBotComments": actionable_bots,
        "ignoredBotComments": ignored_bots,
        "hasNextPage": page.get("hasNextPage") is True,
        "commentsHasNextPage": comments_next,
        "mergeStateStatus": str(payload.get("mergeStateStatus") or ""),
        "baseHasMergeQueue": base_has_merge_queue,
        "reviewDecision": review_decision,
        "hasStrategyFlag": has_strategy_flag is True,
        "headRefOid": str(payload.get("headRefOid") or "").strip(),
        "files": combined_files,
        "filesComplete": files_complete,
        **({"repoHasWorkflows": repo_has_workflows} if repo_has_workflows is not None else {}),
    }
    if cwd is not None:
        snapshot["stateDir"] = str(_workspace_state_g01(Path(cwd)))
    return snapshot
def _trailing_backslashes(chars: list[str]) -> int:
    count = 0
    while count < len(chars) and chars[-1 - count] == "\\":
        count += 1
    return count
_GH_DATA_HEREDOC_OP_RE = _LazyPattern(
    r"(?P<prefix>.*?)\s*<<(?P<dash>-?)\s*(?P<quote>['\"])(?P<delim>[A-Za-z_][A-Za-z0-9_]*)(?P=quote)\s*$"
)
def _advance_shell_quote_state(line: str, quote: str, ansic: bool) -> tuple[str, bool]:
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if ansic:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "'":
                ansic = False
            i += 1
            continue
        if quote:
            if ch == "\\" and quote == '"' and i + 1 < n:
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "#" and (i == 0 or line[i - 1].isspace()):
            break
        if ch == "$" and i + 1 < n and line[i + 1] == "'":
            ansic = True
            i += 2
            continue
        if ch in {"'", '"'}:
            quote = ch
        i += 1
    return quote, ansic
def _is_safe_gh_body_file_opener(prefix: str) -> bool:
    """Strictly match standalone ``gh [-R repo] pr|issue comment|create|edit|merge ... --body-file -``."""
    if not prefix or prefix.rstrip().endswith("\\") or "$'" in prefix:
        return False
    q, a = _advance_shell_quote_state(prefix, "", False)
    if q or a:
        return False
    # Reject pipes, chaining, redirects, substitution, or comments outside quotes.
    sl_q = ""
    sl_a = False
    i, n = 0, len(prefix)
    while i < n:
        ch = prefix[i]
        if sl_a:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "'":
                sl_a = False
            i += 1
            continue
        if sl_q:
            if ch == "\\" and sl_q == '"' and i + 1 < n:
                i += 2
                continue
            if ch == sl_q:
                sl_q = ""
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch in {"'", '"'}:
            sl_q = ch
            i += 1
            continue
        if ch in {"|", ";", "&", ">", "<", "`"} or (ch == "$" and i + 1 < n and prefix[i + 1] == "("):
            return False
        if ch == "#" and (i == 0 or prefix[i - 1].isspace()):
            return False
        i += 1
    toks = shell_tokens(prefix)
    if len(toks) < 4:
        return False
    if Path(toks[0]).name.casefold() not in {"gh", "gh.exe"}:
        return False
    idx = 1
    while idx < len(toks):
        tok = toks[idx]
        if tok in {"-R", "--repo", "-h", "-H", "--hostname"}:
            idx += 2
            continue
        if tok.startswith(("--repo=", "-R", "--hostname=", "-H")):
            idx += 1
            continue
        if tok.startswith("-"):
            return False
        break
    if idx + 1 >= len(toks):
        return False
    if toks[idx] not in {"pr", "issue"} or toks[idx + 1] not in {"comment", "create", "edit", "merge"}:
        return False
    rest = toks[idx + 2 :]
    for k, tok in enumerate(rest):
        if tok in {"--body-file", "-F"} and k + 1 < len(rest) and rest[k + 1] == "-":
            return True
        if tok in {"--body-file=-", "-F-", "-F=-"}:
            return True
    return False
def _strip_safe_gh_data_heredocs(command: str) -> str:
    """Strip ONLY standalone top-level quoted ``gh pr|issue ... --body-file - <<'EOF'`` bodies."""
    if "<<" not in command or ("\n" not in command and "\r" not in command):
        return command
    lines = re.split(r"\r?\n", command)
    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        # Fail closed on any prior/inline substitution, continuation, quote, or non-allowlisted heredoc.
        if any(tok in line for tok in ("$(", "`", "<(", ">(")) or line.rstrip().endswith("\\"):
            return command
        if "<<" in line:
            m = _GH_DATA_HEREDOC_OP_RE.match(line)
            if m is None or not _is_safe_gh_body_file_opener(m.group("prefix")):
                return command
            delim, strip_tabs = m.group("delim"), bool(m.group("dash"))
            close_idx = next(
                (j for j in range(index + 1, len(lines)) if (lines[j].lstrip("\t") if strip_tabs else lines[j]) == delim),
                -1,
            )
            if close_idx == -1:
                return command
            out.append(m.group("prefix").rstrip())
            index = close_idx + 1
            continue
        q, a = _advance_shell_quote_state(line, "", False)
        if q or a:
            return command
        out.append(line)
        index += 1
    return "\n".join(out)
def _merge_command_segments(command: str) -> list[tuple[str, str]]:
    """Split on ``&&``, ``||``, ``;``, ``|``, ``&``, and newlines outside quotes (including $'...')."""
    if "<<" in command and ("\n" in command or "\r" in command):
        command = _strip_safe_gh_data_heredocs(command)
    parts: list[tuple[str, str]] = []
    buf: list[str] = []
    sep_before = ""
    quote = ""
    ansic = False
    index = 0
    while index < len(command):
        char = command[index]
        if ansic:
            buf.append(char)
            if char == "\\" and index + 1 < len(command):
                buf.append(command[index + 1])
                index += 2
                continue
            if char == "'":
                ansic = False
            index += 1
            continue
        if quote:
            slashes = _trailing_backslashes(buf) if quote == '"' else 0
            buf.append(char)
            if char == quote and (quote == "'" or slashes % 2 == 0):
                quote = ""
            index += 1
            continue
        if char == "$" and index + 1 < len(command) and command[index + 1] == "'" and _trailing_backslashes(buf) % 2 == 0:
            ansic = True
            buf.extend((char, "'"))
            index += 2
            continue
        if char in {"'", '"'} and _trailing_backslashes(buf) % 2 == 0:
            quote = char
            buf.append(char)
            index += 1
            continue
        if char == "#" and (not buf or buf[-1].isspace() or buf[-1] in {";", "&", "|", "(", "{"}):
            while index < len(command) and command[index] != "\n":
                index += 1
            continue
        if command.startswith("&&", index) or command.startswith("||", index):
            text = "".join(buf).strip()
            if text:
                parts.append((sep_before, text))
            buf = []
            sep_before = command[index : index + 2]
            index += 2
            continue
        if command.startswith("|&", index):
            text = "".join(buf).strip()
            if text:
                parts.append((sep_before, text))
            buf = []
            sep_before = "|"
            index += 2
            continue
        if char == "|" and (not buf or buf[-1] != ">"):
            text = "".join(buf).strip()
            if text:
                parts.append((sep_before, text))
            buf = []
            sep_before = "|"
            index += 1
            continue
        if (
            char == "&"
            and (not buf or buf[-1] not in {">", "<"})
            and (index + 1 >= len(command) or command[index + 1] != ">")
        ):
            text = "".join(buf).strip()
            if text:
                parts.append((sep_before, text))
            buf = []
            sep_before = "&"
            index += 1
            continue
        if char == "\r" and index + 1 < len(command) and command[index + 1] == "\n":
            if _trailing_backslashes(buf) % 2 == 1:
                buf.pop()
                index += 2
                continue
            text = "".join(buf).strip()
            if text:
                parts.append((sep_before, text))
            buf = []
            sep_before = "\n"
            index += 2
            continue
        if char == "\n":
            if _trailing_backslashes(buf) % 2 == 1:
                buf.pop()
                index += 1
                continue
            text = "".join(buf).strip()
            if text:
                parts.append((sep_before, text))
            buf = []
            sep_before = "\n"
            index += 1
            continue
        if char == ";":
            text = "".join(buf).strip()
            if text:
                parts.append((sep_before, text))
            buf = []
            sep_before = ";"
            index += 1
            continue
        buf.append(char)
        index += 1
    text = "".join(buf).strip()
    if text:
        parts.append((sep_before, text))
    return parts
def _merge_command_statements(command: str) -> list[str]:
    """Split on ``&&``, ``||``, ``;``, ``|``, ``&``, and newlines outside quotes.
    A separator inside ``--body`` must stay one merge statement. A quote-blind
    split turns that statement into fragments ``shell_tokens`` cannot read, and
    the gate then allows the merge.
    An odd run of unquoted backslashes before a newline (or CRLF) is a continuation:
    drop that one backslash and do not split. An even run is a real separator.
    A newline inside quotes stays in that statement.
    """
    return [part for _sep, part in _merge_command_segments(command)]
_REDIR_OPS = ("&>>", "&>", "<<<", "<<", ">>", "<>", ">&", "<&", ">|", ">", "<")
def _strip_shell_redirections(segment: str) -> str:
    """Remove unquoted I/O redirections (e.g. ``>/dev/null``, ``2>/dev/null``)."""
    out: list[str] = []
    n = len(segment)
    index = 0
    quote = ""
    backslashes = 0
    while index < n:
        ch = segment[index]
        if quote:
            out.append(ch)
            if quote == '"' and ch == '"' and backslashes % 2 == 0:
                quote = ""
            elif quote == "'" and ch == "'":
                quote = ""
            backslashes = (backslashes + 1) if ch == "\\" else 0
            index += 1
            continue
        if ch in {"'", '"'} and backslashes % 2 == 0:
            quote = ch
            backslashes = 0
            out.append(ch)
            index += 1
            continue
        if ch == "\\" and backslashes % 2 == 0:
            backslashes = 1
            out.append(ch)
            index += 1
            continue
        backslashes = 0
        op_index = -1
        if (
            ch in "012"
            and (not out or out[-1].isspace() or out[-1] in "(){};&|")
            and any(segment.startswith(op, index + 1) for op in _REDIR_OPS)
        ):
            op_index = index + 1
        elif any(segment.startswith(op, index) for op in _REDIR_OPS):
            op_index = index
        if op_index >= 0:
            op = next(item for item in _REDIR_OPS if segment.startswith(item, op_index))
            cursor = op_index + len(op)
            while cursor < n and segment[cursor] in " \t":
                cursor += 1
            t_quote = ""
            t_slashes = 0
            while cursor < n:
                tch = segment[cursor]
                if t_quote:
                    if t_quote == '"' and tch == '"' and t_slashes % 2 == 0:
                        t_quote = ""
                    elif t_quote == "'" and tch == "'":
                        t_quote = ""
                    t_slashes = (t_slashes + 1) if tch == "\\" else 0
                    cursor += 1
                    continue
                if tch in {"'", '"'} and t_slashes % 2 == 0:
                    t_quote = tch
                    t_slashes = 0
                    cursor += 1
                    continue
                if tch == "\\" and t_slashes % 2 == 0:
                    t_slashes = 1
                    cursor += 1
                    continue
                t_slashes = 0
                if tch.isspace() or tch in "(){};&|><":
                    break
                cursor += 1
            if out and not out[-1].isspace() and cursor < n and not segment[cursor].isspace():
                out.append(" ")
            index = cursor
            continue
        out.append(ch)
        index += 1
    return " ".join("".join(out).split())
def _strip_group_tokens(segment: str) -> tuple[str, int, int]:
    """Strip outer subshell ``( ... )`` and brace-group ``{ ... }`` wrappers."""
    text = segment.strip()
    opens = 0
    while text:
        if text.startswith("(") and not text.startswith("(("):
            opens += 1
            text = text[1:].lstrip()
            continue
        if text == "{":
            text = ""
            break
        if text.startswith("{") and len(text) > 1 and text[1].isspace():
            text = text[1:].lstrip()
            continue
        break
    closes = 0
    while text:
        paren_depth = 0
        brace_depth = 0
        quote = ""
        idx = 0
        backslashes = 0
        unmatched_kind = ""
        while idx < len(text):
            ch = text[idx]
            if quote:
                if quote == '"' and ch == '"' and backslashes % 2 == 0:
                    quote = ""
                elif quote == "'" and ch == "'":
                    quote = ""
                backslashes = (backslashes + 1) if ch == "\\" else 0
                idx += 1
                continue
            if ch in {"'", '"'} and backslashes % 2 == 0:
                quote = ch
                backslashes = 0
                idx += 1
                continue
            if ch == "\\" and backslashes % 2 == 0:
                backslashes = 1
                idx += 1
                continue
            backslashes = 0
            if ch == "(":
                paren_depth += 1
            elif ch == ")":
                paren_depth -= 1
                if paren_depth < 0 and idx == len(text) - 1:
                    unmatched_kind = ")"
            elif ch == "{":
                brace_depth += 1
            elif ch == "}":
                brace_depth -= 1
                if brace_depth < 0 and idx == len(text) - 1:
                    unmatched_kind = "}"
            idx += 1
        if not unmatched_kind:
            break
        if unmatched_kind == ")":
            closes += 1
        text = text[:-1].rstrip()
    return text, opens, closes
_SHELL_CONTROL_LEAD = ("if", "elif", "then", "else", "while", "until", "do")
_SHELL_CONTROL_END = ("fi", "done", "esac")
def _unwrap_shell_statement(segment: str) -> tuple[str, int, int]:
    """Strip outer redirections, group parens/braces, and shell control keywords."""
    text = _strip_shell_redirections(segment)
    total_opens = 0
    total_closes = 0
    while text:
        prev = text
        for kw in _SHELL_CONTROL_LEAD:
            if text == kw:
                text = ""
                break
            if text.startswith(kw) and len(text) > len(kw) and text[len(kw)].isspace():
                text = text[len(kw) :].lstrip()
                break
        if text in _SHELL_CONTROL_END:
            text = ""
            break
        for kw in _SHELL_CONTROL_END:
            if len(text) > len(kw) and text.endswith(kw) and text[-len(kw) - 1].isspace():
                text = text[: -len(kw)].rstrip()
                break
        text, opens, closes = _strip_group_tokens(text)
        total_opens += opens
        total_closes += closes
        if text == prev:
            break
    return text, total_opens, total_closes
def _split_windows_preserving_backslashes(segment: str) -> list[str]:
    """Split on whitespace outside quotes while keeping literal backslashes and mid-token quotes."""
    tokens_out: list[str] = []
    cur: list[str] = []
    in_token = False
    quote = ""
    for ch in segment:
        if quote:
            if ch == quote:
                quote = ""
            else:
                cur.append(ch)
            in_token = True
            continue
        if ch in {"'", '"'}:
            quote = ch
            in_token = True
            continue
        if ch.isspace():
            if in_token:
                tokens_out.append("".join(cur))
                cur = []
                in_token = False
            continue
        cur.append(ch)
        in_token = True
    if in_token:
        tokens_out.append("".join(cur))
    return tokens_out
def _cd_tokens(segment: str) -> list[str]:
    """Tokenize a shell directory/env command without mangling Windows backslashes."""
    if os.name == "nt" or re.search(r"[A-Za-z]:\\", segment):
        return _split_windows_preserving_backslashes(segment)
    return shell_tokens(segment)
def _cd_command_tokens(segment: list[str]) -> tuple[str, list[str]]:
    index = 0
    while index < len(segment):
        tok = segment[index].strip("\"'")
        if ENV_ASSIGNMENT.match(tok):
            index += 1
            continue
        low = tok.casefold()
        if low in {"builtin", "command"}:
            index += 1
            while index < len(segment):
                flag = segment[index]
                if flag == "--":
                    index += 1
                    break
                if low == "command" and flag in {"-p", "-v", "-V"}:
                    index += 1
                    continue
                break
            continue
        return low, segment[index + 1 :]
    return "", []
def _extract_env_chdir(segment: list[str]) -> str | None:
    """Return chdir directory from wrapped ``env -C`` / ``env --chdir=`` / ``sudo -D`` invocations."""
    index = 0
    while index < len(segment):
        tok = segment[index].strip("\"'")
        if ENV_ASSIGNMENT.match(tok):
            index += 1
            continue
        head = re.split(r"[/\\]", tok)[-1].casefold()
        if head.endswith(".exe"):
            head = head[:-4]
        if head in {"command", "builtin", "exec", "nohup", "nice", "time", "timeout"}:
            index += 1
            vflags = {"-a"} if head == "exec" else ({"-n", "--adjustment"} if head == "nice" else ({"-k", "--kill-after", "-s", "--signal"} if head == "timeout" else set()))
            while index < len(segment) and (segment[index].startswith("-") or ENV_ASSIGNMENT.match(segment[index])):
                ftok = segment[index]
                index += 1
                if ftok == "--":
                    break
                if ftok in vflags and index < len(segment):
                    index += 1
            if head == "timeout" and index < len(segment) and re.fullmatch(r"\d+[smhd]?", segment[index]):
                index += 1
            continue
        if head not in {"env", "sudo"}:
            return None
        args = segment[index + 1 :]
        target: str | None = None
        arg_idx = 0
        value_flags = (
            {"-u", "--unset", "-S", "--split-string"}
            if head == "env"
            else {"-u", "--user", "-g", "--group", "-h", "--host", "-p", "--prompt"}
        )
        chdir_flags = {"-C", "--chdir"} if head == "env" else {"-D", "--chdir"}
        chdir_short = "C" if head == "env" else "D"
        short_value_chars = {"C", "u", "S"} if head == "env" else {"u", "g", "h", "C", "D", "p"}
        while arg_idx < len(args):
            arg = args[arg_idx]
            if arg == "--":
                break
            if arg.startswith("--chdir="):
                target = arg.partition("=")[2]
                arg_idx += 1
                continue
            if arg in chdir_flags:
                if arg_idx + 1 >= len(args):
                    return None
                target = args[arg_idx + 1]
                arg_idx += 2
                continue
            if arg in value_flags:
                if arg_idx + 1 >= len(args):
                    return None
                arg_idx += 2
                continue
            if arg.startswith("--"):
                arg_idx += 1
                continue
            if arg.startswith("-") and len(arg) > 1:
                consumed_next = False
                for pos in range(1, len(arg)):
                    ch = arg[pos]
                    if ch in short_value_chars:
                        inline_val = arg[pos + 1 :]
                        if ch == chdir_short:
                            if inline_val:
                                target = inline_val
                            elif arg_idx + 1 < len(args):
                                target = args[arg_idx + 1]
                                consumed_next = True
                            else:
                                return None
                        elif not inline_val:
                            if arg_idx + 1 >= len(args):
                                return None
                            consumed_next = True
                        break
                arg_idx += 2 if consumed_next else 1
                continue
            if ENV_ASSIGNMENT.match(arg):
                arg_idx += 1
                continue
            break
        if not target or any(ch in target for ch in ("$", "`", "(", ")", ">", "<")):
            return None
        return target
    return None
def _resolve_cd_path(base: Path, raw_target: str) -> Path:
    raw = raw_target.strip("\"'")
    win_drive = bool(re.match(r"^[A-Za-z]:[/\\]", raw))
    if os.name != "nt":
        raw = raw.replace("\\", "/")
    expanded = Path(os.path.expanduser(raw))
    return expanded if (expanded.is_absolute() or win_drive) else (base / expanded)
def _inline_shell_script(part: str) -> str | None:
    """Extract inline shell payload from ``bash -c '...'``, ``cmd /c '...'``, etc."""
    parsed = shell_tokens(part)
    if not parsed:
        return None
    head, args = command_head(parsed)
    if head in {"bash", "sh", "dash", "zsh", "ksh", "ash"}:
        idx = 0
        while idx < len(args):
            tok = args[idx]
            if tok == "--":
                break
            if tok in {"-c", "--command"} or re.fullmatch(r"-[A-Za-z]*c", tok):
                return args[idx + 1] if idx + 1 < len(args) else None
            idx += 1
        return None
    if head == "eval":
        return " ".join(args) if args else None
    if head == "cmd":
        for idx, tok in enumerate(args):
            if tok.casefold() in {"/c", "/k"} and idx + 1 < len(args):
                rest = args[idx + 1 :]
                return rest[0] if len(rest) == 1 else " ".join(rest)
        return None
    if head in {"powershell", "pwsh"}:
        for idx, tok in enumerate(args):
            if tok.casefold() in {"-c", "-command"} and idx + 1 < len(args):
                rest = args[idx + 1 :]
                return rest[0] if len(rest) == 1 else " ".join(rest)
        return None
    return None
def _merge_statement_contexts(
    command: str,
    cwd: Path | None = None,
    *,
    _depth: int = 0,
) -> list[tuple[str, Path, bool]]:
    """Track effective cwd across leading ``cd`` / ``chdir`` / ``pushd`` / ``popd`` / ``Set-Location`` / ``env -C`` statements."""
    base_cwd = Path(cwd) if cwd is not None else Path.cwd()
    effective_cwd = base_cwd
    has_explicit_cwd = cwd is not None
    dir_stack: list[Path] = []
    subshell_stack: list[tuple[Path, bool, list[Path]]] = []
    prev_cd_restore: tuple[Path, bool, list[Path]] | None = None
    contexts: list[tuple[str, Path, bool]] = []
    segments = _merge_command_segments(command)
    for idx, (sep, raw_part) in enumerate(segments):
        next_sep = segments[idx + 1][0] if idx + 1 < len(segments) else ""
        if sep in {"|", "&"}:
            effective_cwd = base_cwd
            prev_cd_restore = None
        elif sep == "||":
            if prev_cd_restore is not None:
                effective_cwd, has_explicit_cwd, dir_stack = prev_cd_restore
            prev_cd_restore = None
        else:
            prev_cd_restore = None
        part, opens, closes = _unwrap_shell_statement(raw_part)
        for _ in range(opens):
            subshell_stack.append((effective_cwd, has_explicit_cwd, list(dir_stack)))
        if not part:
            for _ in range(closes):
                if subshell_stack:
                    effective_cwd, has_explicit_cwd, dir_stack = subshell_stack.pop()
            continue
        parsed_dir = _cd_tokens(part)
        head_raw, _dir_args = _cd_command_tokens(parsed_dir)
        cd_target = _safe_cd_target(parsed_dir)
        if cd_target is not None:
            prev_cd_restore = (effective_cwd, has_explicit_cwd, list(dir_stack))
            if head_raw == "pushd":
                dir_stack.append(effective_cwd)
            effective_cwd = _resolve_cd_path(effective_cwd, cd_target)
            has_explicit_cwd = True
            for _ in range(closes):
                if subshell_stack:
                    effective_cwd, has_explicit_cwd, dir_stack = subshell_stack.pop()
            continue
        if head_raw == "popd":
            prev_cd_restore = (effective_cwd, has_explicit_cwd, list(dir_stack))
            if dir_stack:
                effective_cwd = dir_stack.pop()
                has_explicit_cwd = has_explicit_cwd or effective_cwd != base_cwd
            else:
                effective_cwd = base_cwd
            for _ in range(closes):
                if subshell_stack:
                    effective_cwd, has_explicit_cwd, dir_stack = subshell_stack.pop()
            continue
        if head_raw in {"cd", "chdir", "pushd", "set-location"}:
            prev_cd_restore = None
            effective_cwd = base_cwd
            for _ in range(closes):
                if subshell_stack:
                    effective_cwd, has_explicit_cwd, dir_stack = subshell_stack.pop()
            continue
        env_dir = _extract_env_chdir(parsed_dir)
        stmt_cwd = _resolve_cd_path(effective_cwd, env_dir) if env_dir is not None else effective_cwd
        stmt_has_cwd = has_explicit_cwd or stmt_cwd != base_cwd
        if sep == "|" or next_sep in {"|", "&"}:
            pipe_marker = f"{sep} {part}" if sep == "|" else f"{part} {next_sep}"
            contexts.append((pipe_marker, stmt_cwd, stmt_has_cwd))
        else:
            inline_script = _inline_shell_script(part) if _depth < 4 else None
            if inline_script:
                inner_contexts = _merge_statement_contexts(inline_script, stmt_cwd, _depth=_depth + 1)
                if inner_contexts:
                    contexts.extend(inner_contexts)
                else:
                    contexts.append((part, stmt_cwd, stmt_has_cwd))
            else:
                contexts.append((part, stmt_cwd, stmt_has_cwd))
        for _ in range(closes):
            if subshell_stack:
                effective_cwd, has_explicit_cwd, dir_stack = subshell_stack.pop()
    return contexts
_RUNNER_RECLAIM_WAIVER_FILENAME = "runner-reclaim-waiver.json"
_PR_CHECK_WAIVER_FILENAME = "pr-check-waiver.json"
def _pr_check_waived(check: object, snapshot: Mapping) -> bool:
    """True when a ``headRefOid``-bound owner waiver covers this non-required check (#934)."""
    if not isinstance(check, Mapping) or check.get("isRequired") is True:
        return False
    check_name = str(check.get("name") or check.get("context") or "").strip()
    if not check_name:
        return False
    head_sha = str(snapshot.get("headRefOid") or "").strip()
    pr_num = _snapshot_pr_number(snapshot)
    candidates: list[dict] = []
    inline = snapshot.get("prCheckWaiver")
    if isinstance(inline, Mapping):
        candidates.append(dict(inline))
    cands = [snapshot.get("stateDir"), os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip(), _workspace_state_g01(Path.cwd())]
    seen: set[Path] = set()
    for base in cands:
        if not base:
            continue
        p = Path(base) / _PR_CHECK_WAIVER_FILENAME
        try:
            r = p.resolve()
        except OSError:
            continue
        if r in seen or not p.is_file() or p.is_symlink():
            continue
        seen.add(r)
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if isinstance(doc, Mapping):
            candidates.append(dict(doc))
    for waiver in candidates:
        if not str(waiver.get("reason") or "").strip():
            continue
        if not (str(waiver.get("recordedBy") or "").strip() or waiver.get("ownerApproved") is True):
            continue
        w_sha = str(waiver.get("headRefOid") or "").strip()
        if not w_sha or not head_sha or w_sha != head_sha:
            continue
        w_pr = waiver.get("prNumber")
        if w_pr is not None and (isinstance(w_pr, bool) or not isinstance(w_pr, int) or pr_num != w_pr):
            continue
        if waiver.get("allNonRequired") is True and check.get("isRequired") is False:
            return True
        waived_checks = waiver.get("checks")
        if isinstance(waived_checks, list) and check_name in {str(x).strip() for x in waived_checks}:
            return True
    return False
def _confirmed_runner_reclaim_cancel(check: object) -> bool:
    if not isinstance(check, Mapping) or not _is_empty_step_cancelled_installer_contract(check):
        return False
    cnt = check.get("emptyStepCancelCount")
    return (isinstance(cnt, int) and not isinstance(cnt, bool) and cnt >= 2) or _empty_step_cancel_attempt(check) >= 2
def _snapshot_pr_number(snapshot: Mapping) -> int | None:
    raw = snapshot.get("number")
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    m = re.search(r"/pull/(\d+)\b", str(snapshot.get("url") or ""))
    return int(m.group(1)) if m else None
def _waiver_matches_snapshot(waiver: object, snapshot: Mapping) -> bool:
    if not isinstance(waiver, Mapping) or waiver.get("kind") != "runner-reclaim-waiver" or waiver.get("consumedAt"):
        return False
    if not str(waiver.get("reason") or "").strip():
        return False
    if not (str(waiver.get("recordedBy") or "").strip() or waiver.get("ownerApproved") is True):
        return False
    w_pr = waiver.get("prNumber")
    if not isinstance(w_pr, int) or isinstance(w_pr, bool) or w_pr <= 0 or _snapshot_pr_number(snapshot) != w_pr:
        return False
    w_sha = str(waiver.get("headRefOid") or "").strip()
    s_sha = str(snapshot.get("headRefOid") or "").strip()
    return bool(w_sha and s_sha and s_sha == w_sha)
def _find_runner_reclaim_waiver(snapshot: Mapping) -> tuple[dict | None, Path | None]:
    inline = snapshot.get("runnerReclaimWaiver")
    if _waiver_matches_snapshot(inline, snapshot):
        return dict(inline), None
    cands = [snapshot.get("stateDir"), os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip(), _workspace_state_g01(Path.cwd())]
    seen: set[Path] = set()
    for base in cands:
        if not base:
            continue
        p = Path(base) / _RUNNER_RECLAIM_WAIVER_FILENAME
        r = p.resolve()
        if r in seen or not p.is_file():
            continue
        seen.add(r)
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if _waiver_matches_snapshot(doc, snapshot):
            return dict(doc), p
    return None, None
def _consume_runner_reclaim_waiver(snapshot: Mapping) -> None:
    w, p = _find_runner_reclaim_waiver(snapshot)
    if w is None or p is None:
        return
    w["consumedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        p.write_text(json.dumps(w, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass
def _admin_merge_waiver_ok(part: str, normalized: list[str], cwd: Path, already_verified: bool) -> bool:
    path = Path(__file__).resolve().with_name("guard_policies") / "admin_receipt.py"
    if not path.is_file():
        return False
    try:
        mod = _ce_load_module("_ce_guard_policy_admin_receipt", path, cache=True)
        parsed = mod._parse_gh_merge(normalized)
    except Exception:
        return False
    if not parsed or parsed.get("error") or parsed.get("has_squash") or parsed.get("has_rebase") or not parsed.get("has_admin"):
        return False
    if already_verified:
        return True
    try:
        return mod.admin_merge_block((part,), cwd) == ""
    except Exception:
        return False
def merge_before_ready_reason(command: str, probe=None, *, cwd: Path | None = None, admin_receipt_verified: bool = False) -> str:
    """Refuse ``gh pr merge`` until the required checks are ready and review threads are resolved.
    A skipped or neutral check outside the required set does not block. A failed,
    cancelled, or pending check blocks when it is required and when no check is
    marked required. An unmarked skip blocks. An empty check list is not success.
    ``--auto`` is not an exception. On a repository with auto-merge disabled
    that flag merges immediately, so a pending check must still deny it.
    """
    reader = live_merge_probe if probe is None else probe
    contexts = _merge_statement_contexts(command, cwd) or [(command, Path(cwd) if cwd is not None else Path.cwd(), cwd is not None)]
    saw = False
    for part, part_cwd, use_cwd in contexts:
        parsed = shell_tokens(part)
        if not parsed:
            if re.search(r"\bgh\s+pr\s+merge\b", part):
                return "ChaosEngine refused gh pr merge: the command could not be read."
            continue
        if any(item in {";", "&&", "||", "|", "&"} for item in parsed):
            if _invokes_pr_merge(parsed):
                return "ChaosEngine refused gh pr merge: the command could not be read."
            continue
        _head, arguments = command_head(parsed)
        if _head != "gh":
            continue
        tail = _gh_pr_merge_tail(arguments)
        if tail is None:
            continue
        normalized, pre_repo = tail
        if pre_repo is _UNREADABLE_MERGE:
            return "ChaosEngine refused gh pr merge: the command could not be read."
        saw = True
        target, repo, has_strategy, has_delete_branch = _parse_gh_pr_merge(
            normalized, initial_repo=pre_repo if isinstance(pre_repo, str) else None
        )
        if target is _UNREADABLE_MERGE:
            return "ChaosEngine refused gh pr merge: the command could not be read."
        try:
            kwargs: dict[str, object] = {}
            if _accepts_kwarg(reader, "repo"):
                kwargs["repo"] = repo
            if _accepts_kwarg(reader, "has_strategy_flag"):
                kwargs["has_strategy_flag"] = has_strategy
            if use_cwd and _accepts_kwarg(reader, "cwd"):
                kwargs["cwd"] = part_cwd
            snapshot = reader(target, **kwargs)
        except Exception:
            return "ChaosEngine refused gh pr merge: the pull request checks could not be read."
        if not isinstance(snapshot, Mapping):
            return "ChaosEngine refused gh pr merge: the pull request checks could not be read."
        if isinstance(snapshot, dict):
            snapshot = dict(snapshot)
            snapshot["hasStrategyFlag"] = has_strategy
            snapshot["hasDeleteBranchFlag"] = has_delete_branch
        admin_waiver = _admin_merge_waiver_ok(part, normalized, part_cwd, admin_receipt_verified)
        reason = merge_readiness_reason(snapshot, admin_receipt_verified=admin_waiver)
        if reason:
            return reason
        if _snapshot_has_confirmed_reclaim(snapshot):
            _consume_runner_reclaim_waiver(snapshot)
    if saw:
        return ""
    scan_command = (
        _strip_safe_gh_data_heredocs(command)
        if "<<" in command and ("\n" in command or "\r" in command)
        else command
    )
    if not shell_tokens(scan_command) and re.search(r"\bgh\s+pr\s+merge\b", scan_command):
        return "ChaosEngine refused gh pr merge: the command could not be read."
    return ""
def learning_session_finalize_command(command: str) -> bool:
    """True only for one direct terminal Learning Session finalizer."""
    parsed = shell_tokens(command)
    if not parsed or any(item in {";", "&&", "||", "|", "&"} for item in parsed):
        return False
    head, arguments = command_head(parsed)
    if head not in {"py", "python", "python3"}:
        return False
    while arguments and arguments[0] in {"-3", "-u", "-B"}:
        arguments = arguments[1:]
    if len(arguments) < 4:
        return False
    script = arguments[0].replace("\\", "/").casefold()
    portable = (
        script.endswith("scripts/agents/learning_session.py")
        or script.endswith("chaos-engine/learning_session.py")
        or script.endswith(".chaos-engine/learning_session.py")
        or script.endswith("/learning_session.py")
        and ("chaos-engine" in script or "scripts/agents" in script)
    )
    return bool(
        portable
        and arguments[1] in {"finalize", "finalize-runtime"}
        and "--session-id" in arguments[2:]
    )
GIT_READ_ONLY_SUBCOMMANDS = frozenset({
    "status", "diff", "show", "log", "rev-parse", "cat-file",
    "merge-base", "fetch", "ls-files", "ls-tree", "for-each-ref",
    "describe", "rev-list", "show-ref", "name-rev",
})
GIT_READONLY_BRANCH_FLAGS = frozenset({
    "--show-current", "-a", "--all", "-r", "--remotes", "--list",
    "--contains", "--merged", "--no-merged", "-v", "-vv",
})
GIT_GLOBAL_OPTIONS_WITH_VALUE = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix"})
_SAFE_OUTPUT_REDIR_RE = _LazyPattern(
    r"(?:(?:1|2|&)?>>?\s*(?:/dev/null|'/dev/null'|\"/dev/null\")|(?:1|2)?>&[12])(?=$|[\s;|&)])"
)
def _strip_safe_output_redirections(command: str) -> str:
    """Remove unquoted safe null-sink (/dev/null) and fd-dup (2>&1) redirections."""
    if ">" not in command:
        return command
    flags = _unquoted_shell_spans(command)
    out = list(command)
    for match in _SAFE_OUTPUT_REDIR_RE.finditer(command):
        start, end = match.span()
        gt_pos = command.find(">", start, end)
        if gt_pos < 0 or gt_pos >= len(flags) or not flags[gt_pos]:
            continue
        if start > 0 and command[start - 1].isalnum():
            continue
        for idx in range(start, end):
            out[idx] = " "
    return "".join(out)
def _has_output_redirection(command: str) -> bool:
    """True if an unquoted non-null ``>`` or ``>>`` appears in the command."""
    cleaned = _strip_safe_output_redirections(command)
    quote = ""
    index = 0
    while index < len(cleaned):
        char = cleaned[index]
        if quote:
            index += 1
            if char == quote and cleaned[index - 1] != "\\":
                quote = ""
            continue
        if char in {"'", '"'}:
            quote = char
            index += 1
            continue
        if cleaned.startswith(">>", index):
            return True
        if cleaned[index] == ">" and (index + 1 >= len(cleaned) or cleaned[index + 1] != ">"):
            return True
        index += 1
    return False
def _has_sub_outside_single_quotes(command: str) -> bool:
    """True if ``$(...)`` or backtick appears outside single-quoted spans.
    Double-quoted command substitutions are NOT skipped because bash expands them,
    so ``_is_gh_remote_post`` rejects ``gh ... --body "$(rm -rf ...)"``."""
    index = 0
    while index < len(command):
        char = command[index]
        if char == "'":
            end = command.find("'", index + 1)
            index = end if end != -1 else len(command)
            continue
        if command.startswith("$(", index):
            return True
        if char == "`":
            return True
        index += 1
    return False
def _skip_git_global_options(arguments: list[str]) -> list[str]:
    """Skip global git options and return [subcommand, ...]."""
    index = 0
    while index < len(arguments):
        arg = arguments[index]
        if arg == "--":
            index += 1
            break
        if not arg.startswith("-"):
            return arguments[index:]
        if arg in GIT_GLOBAL_OPTIONS_WITH_VALUE:
            index += 2
            continue
        index += 1
    return []
def _is_read_only_git_statement(statement: str) -> bool:
    """Check if a single statement is a read-only git/rg/grep command."""
    parsed = shell_tokens(statement)
    if not parsed:
        return False
    head, arguments = command_head(parsed)
    if head in {"rg", "grep", "get-content"}:
        return True
    if head != "git" or not arguments:
        return False
    remaining = _skip_git_global_options(arguments)
    if not remaining:
        return False
    subcommand = remaining[0]
    if subcommand in GIT_READ_ONLY_SUBCOMMANDS:
        return True
    if subcommand == "branch":
        for arg in remaining[1:]:
            if arg in {"-d", "-D", "-m", "-M", "-c", "-C", "--delete", "--move", "--copy", "--force", "-f"}:
                return False
            if arg.startswith("-") and not arg.startswith("--") and any(c in "dDmMcCf" for c in arg[1:]):
                return False
            if not arg.startswith("-"):
                return False
        return True
    return False
_READ_ONLY_SIMPLE_PROBES = frozenset(
    {"ls", "cat", "head", "tail", "wc", "stat", "which", "pwd"}
)
_FIND_MUTATING_FLAGS = frozenset(
    {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fls", "-fprint", "-fprintf", "-fprint0"}
)
_GH_READ_ONLY_NOUNS = frozenset(
    {
        "issue", "pr", "run", "release", "repo", "workflow", "gist",
        "project", "ruleset", "cache", "label", "extension", "search",
        "auth", "ssh-key", "gpg-key", "variable", "secret",
    }
)
_GH_READ_ONLY_ACTIONS = frozenset({"view", "list", "status", "diff", "checks"})
_GH_SEARCH_ACTIONS = frozenset({"issues", "prs", "repos", "commits", "code"})
_GH_VALUE_FLAGS = frozenset({"-R", "--repo", "-H", "--hostname"})
def _is_read_only_gh_arguments(arguments: list[str]) -> bool:
    """True for non-mutating gh CLI view/list/status/diff/checks and GET api calls."""
    if not arguments:
        return False
    positional: list[str] = []
    index = 0
    while index < len(arguments):
        tok = arguments[index]
        if tok == "--":
            positional.extend(arguments[index + 1 :])
            break
        if tok in _GH_VALUE_FLAGS:
            index += 2
            continue
        if tok.startswith(("--repo=", "-R=", "--hostname=", "-H=")):
            index += 1
            continue
        if tok.startswith("-"):
            index += 1
            continue
        positional.append(tok)
        index += 1
    if not positional:
        return False
    noun = positional[0].casefold()
    if noun == "status":
        return True
    if noun == "api":
        rest = arguments[arguments.index("api") + 1 :] if "api" in arguments else arguments[1:]
        explicit_get = False
        has_body_flag = False
        idx = 0
        while idx < len(rest):
            item = rest[idx]
            low = item.casefold()
            if item in {"-X", "--method"}:
                if idx + 1 >= len(rest):
                    return False
                method = rest[idx + 1].strip().upper()
                if method != "GET":
                    return False
                explicit_get = True
                idx += 2
                continue
            if low.startswith("--method=") or (item.startswith("-X") and len(item) > 2):
                method = (item.split("=", 1)[1] if "=" in item else item[2:]).strip().upper()
                if method != "GET":
                    return False
                explicit_get = True
                idx += 1
                continue
            if item in {"-f", "-F", "--field", "--raw-field", "--input"} or low.startswith(
                ("--field=", "--raw-field=", "--input=", "-f", "-F")
            ):
                has_body_flag = True
                if item in {"-f", "-F", "--field", "--raw-field", "--input"}:
                    idx += 2
                    continue
            idx += 1
        return (not has_body_flag) or explicit_get
    if len(positional) >= 2:
        action = positional[1].casefold()
        if noun == "search" and action in _GH_SEARCH_ACTIONS:
            return True
        if noun in _GH_READ_ONLY_NOUNS and action in _GH_READ_ONLY_ACTIONS:
            return True
    return False
def _is_read_only_probe_statement(statement: str) -> bool:
    """True for non-mutating git/rg/grep and safe read-only inspection probes."""
    if _is_read_only_git_statement(statement):
        return True
    parsed = shell_tokens(statement)
    if not parsed:
        return False
    raw_idx = 0
    while raw_idx < len(parsed) and ENV_ASSIGNMENT.match(parsed[raw_idx]):
        raw_idx += 1
    if raw_idx < len(parsed):
        raw_head = re.split(r"[/\\]", parsed[raw_idx].strip("\"'"))[-1].casefold()
        if raw_head == "command":
            is_command_probe = False
            for arg in parsed[raw_idx + 1 :]:
                if arg == "--" or not arg.startswith("-") or arg == "-":
                    break
                if "v" in arg[1:].casefold() and set(arg[1:].casefold()) <= {"p", "v"}:
                    is_command_probe = True
            if is_command_probe:
                return True
    head, arguments = command_head(parsed)
    if head in _READ_ONLY_SIMPLE_PROBES:
        return True
    if head == "find":
        for arg in arguments:
            low = arg.casefold()
            if low in _FIND_MUTATING_FLAGS or low.startswith(("-exec", "-ok", "-fprint")):
                return False
        return True
    if head == "gh":
        return _is_read_only_gh_arguments(arguments)
    return False
def read_only_diagnostic_command(command: str) -> bool:
    statements = _shell_statements(command)
    if not statements:
        return False
    for statement in statements:
        statement = statement.strip()
        if not statement:
            continue
        if _has_output_redirection(statement):
            return False
        if _has_sub_outside_single_quotes(statement):
            return False
        tokens = shell_tokens(statement)
        if not tokens:
            return False
        head, _arguments = command_head(tokens)
        if head == "cd":
            continue
        if not _is_read_only_probe_statement(statement):
            return False
    return True
_GH_REMOTE_POST_PAIRS = frozenset({
    ("issue", "create"), ("issue", "comment"), ("issue", "edit"),
    ("pr", "create"), ("pr", "comment"), ("pr", "edit"),
})
_GH_SKIP_FLAGS = frozenset({
    "--repo", "-R", "--hostname", "-H",
    "--title", "-t", "--body", "-b", "--body-file", "-F", "--label", "-l",
})
def _is_gh_remote_post(command: str) -> bool:
    parsed = shell_tokens(command)
    if not parsed or any(item in {";", "&&", "||", "|", "&"} for item in parsed):
        return False
    if _has_sub_outside_single_quotes(command):
        return False
    head, arguments = command_head(parsed)
    if head != "gh":
        return False
    positionals: list[str] = []
    index = 0
    while index < len(arguments):
        arg = arguments[index]
        if arg in _GH_SKIP_FLAGS and index + 1 < len(arguments) and not arguments[index + 1].startswith("-"):
            index += 2
            continue
        if not arg.startswith("-"):
            positionals.append(arg)
        index += 1
    return (positionals[0], positionals[1]) in _GH_REMOTE_POST_PAIRS if len(positionals) >= 2 else False
def _script_subcommand(arguments: list[str], script: str) -> str:
    try:
        idx = arguments.index(script)
    except ValueError:
        return ""
    for arg in arguments[idx + 1:]:
        if not arg.startswith("-"):
            return arg
    return ""
def _extract_shell_subcommand_body(text: str, subcmd: str) -> str | None:
    pattern = rf"(?:function\s+)?{re.escape(subcmd)}\s*(?:\(\))?\s*\{{"
    m = re.search(pattern, text, re.MULTILINE)
    if m is not None:
        start = m.end() - 1
        depth = 0
        body_start = -1
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
                if body_start < 0:
                    body_start = i + 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    return text[body_start:i]
    case_pattern = rf"^\s*{re.escape(subcmd)}\s*\)"
    m = re.search(case_pattern, text, re.MULTILINE)
    if m is not None:
        body = text[m.end():]
        semi = body.find(";;")
        if semi >= 0:
            return body[:semi].strip()
        return body.strip()
    _read_only = {"show", "list", "status", "view", "get", "check", "diff", "log", "info", "help", "version"}
    if subcmd.casefold() in _read_only:
        cleaned = re.sub(
            r"(?:function\s+)?\w+\s*(?:\(\))?\s*\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}",
            "",
            text,
            flags=re.MULTILINE,
        )
        return cleaned if cleaned.strip() else ""
    return None
def checkpoint_reason(checkpoint: dict, session_id: str = "<session-id>") -> str:
    return reflection.recovery_message(_reflection_controller(), session_id, checkpoint)
def _reflection_controller() -> Path:
    return Path(__file__).resolve().with_name("reflection.py")
def _reflection_tool_controller() -> Path | None:
    base = _reflection_controller().parent.parent
    for candidate in (base / "tool.py", base.parent / "tool.py"):
        if candidate.is_file() and not candidate.is_symlink():
            return candidate
    return None
def _loads_same_reflection_controller(path: Path) -> bool:
    """True for the installed controller, canonical tool.py, or an adapter that loads it."""
    try:
        resolved = path.resolve()
    except OSError:
        return False
    controller = _reflection_controller()
    if resolved == controller:
        return True
    if resolved.name == "tool.py":
        tool_ctrl = _reflection_tool_controller()
        if tool_ctrl is not None and resolved == tool_ctrl.resolve():
            return True
        try:
            text = resolved.read_text(encoding="utf-8").replace("\\", "/")
        except OSError:
            return False
        return (
            '"reflection"' in text and "hooks/reflection.py" in text
        ) or 'harness" / "tool.py"' in text or "harness/tool.py" in text
    if resolved.name != "reflection.py":
        return False
    try:
        text = resolved.read_text(encoding="utf-8").replace("\\", "/")
    except OSError:
        return False
    return "chaos-engine/hooks/reflection.py" in text or ".chaos-engine/hooks/reflection.py" in text
def _safe_cd_target(segment: list[str]) -> str | None:
    """Return the directory argument if *segment* is a single safe cd/Set-Location, else None."""
    if not segment:
        return None
    cmd, args = _cd_command_tokens(segment)
    target = ""
    if cmd in {"cd", "chdir", "pushd"}:
        index = 0
        allowed_flags = {"-P", "-L", "-e", "-@"} if cmd == "cd" else ({"-n"} if cmd == "pushd" else set())
        while index < len(args):
            tok = args[index]
            if tok == "--":
                index += 1
                break
            if cmd in {"cd", "chdir"} and tok.casefold() == "/d":
                index += 1
                continue
            if tok in allowed_flags:
                index += 1
                continue
            if tok.startswith("-"):
                return None
            break
        if index + 1 != len(args):
            return None
        target = args[index]
        if target == "-":
            return None
    elif cmd == "set-location":
        if len(args) == 1 and not args[0].startswith("-"):
            target = args[0]
        elif len(args) == 2 and args[0].casefold() in {"-path", "-literalpath"}:
            target = args[1]
        else:
            return None
    else:
        return None
    if not target or any(ch in target for ch in ("$", "`", "(", ")", ">", "<")):
        return None
    return target
def _split_reflection_segments(arguments: list[str]) -> tuple[list[list[str]], list[str]] | None:
    """Split shell tokens on `&&` / `;` only; reject pipes, `||`, `&`, or trailing separators."""
    if not arguments:
        return None
    segments: list[list[str]] = []
    current: list[str] = []
    for token in arguments:
        if token in {"||", "|", "&"}:
            return None
        if token in {"&&", ";"}:
            if not current:
                return None
            segments.append(current)
            current = []
        else:
            current.append(token)
    if not current:
        return None
    return segments, current
def _reflection_invocation(command: str, *, cwd: Path | None = None) -> tuple[Path, str] | None:
    arguments = shell_tokens(command)
    split = _split_reflection_segments(arguments)
    if split is None:
        return None
    prefix_segments, final_segment = split
    base_dir = cwd if cwd is not None else Path.cwd()
    for seg in prefix_segments:
        target = _safe_cd_target(seg)
        if target is None:
            return None
        normalized_target = target.replace("\\", "/") if os.name != "nt" else target
        candidate = Path(normalized_target)
        base_dir = candidate if candidate.is_absolute() else (base_dir / candidate)
    if any(tok in {">", ">>", "<", "<<", "1>", "2>", "&>"} for tok in final_segment):
        return None
    head, remaining = command_head(final_segment)
    if not re.fullmatch(r"py|python(?:3(?:\.\d+)?)?", head):
        return None
    script_index = 0
    while script_index < len(remaining) and remaining[script_index] in {"-3", "-u", "-B"}:
        script_index += 1
    if script_index + 1 >= len(remaining):
        return None
    raw_script = remaining[script_index]
    if os.name != "nt":
        raw_script = raw_script.replace("\\", "/")
    supplied = Path(raw_script)
    if not supplied.is_absolute() and not re.match(r"^[A-Za-z]:/", raw_script):
        supplied = base_dir / supplied
    op_index = script_index + 1
    if supplied.name == "tool.py":
        if remaining[op_index].casefold() != "reflection" or op_index + 1 >= len(remaining):
            return None
        op_index += 1
    operation = remaining[op_index]
    tail = remaining[op_index + 1 :]
    has_session_id = any(arg == "--session-id" or arg.startswith("--session-id=") for arg in tail)
    if operation not in {"receipt", "trigger", "non-attempt", "research-preflight", "status"} or not has_session_id:
        return None
    return supplied, operation
def reflection_recovery(command: str, *, cwd: Path | None = None) -> str | None:
    invocation = _reflection_invocation(command, cwd=cwd)
    if invocation is None:
        return None
    supplied, operation = invocation
    if not _loads_same_reflection_controller(supplied):
        return None
    return operation
def denied_reflection_retry(command: str, *, cwd: Path | None = None) -> bool:
    """A reflection CLI attempt whose script is not the installed controller."""
    invocation = _reflection_invocation(command, cwd=cwd)
    return invocation is not None and reflection_recovery(command, cwd=cwd) is None
def reflection_only_commands(commands: tuple[str, ...], *, cwd: Path | None = None) -> bool:
    """True when every inspected command is the installed reflection controller.
    Proof text may name an HTTP route or a push. That text is not a second
    command. A joined shell, or any hidden process, still fails closed.
    """
    if not commands or _UNINSPECTED_PROCESS in commands:
        return False
    return all(reflection_recovery(command, cwd=cwd) for command in commands)
def tokens(command: str) -> list[str]:
    try:
        return shlex.split(command, posix=True)
    except ValueError:
        return []
_EXE_STEMS = {"gh", "git", "python", "python3", "env", "sudo", "timeout", "exec", "nohup", "nice", "time", "command"}
def command_head(arguments: list[str]) -> tuple[str, list[str]]:
    tokens_list = list(arguments)
    index = 0
    while index < len(tokens_list):
        item = tokens_list[index]
        if ENV_ASSIGNMENT.match(item):
            index += 1
            continue
        head = re.split(r"[/\\]", item.strip("\"'"))[-1].casefold()
        if head.endswith(".exe"):
            stem = head[:-4]
            if stem in SHELLS or stem in DOWNLOADERS or stem in _EXE_STEMS:
                head = stem
        if head in {"command", "builtin", "exec", "nohup", "nice", "time", "env", "sudo", "timeout"}:
            index += 1
            if head == "env":
                value_flags = {"-C", "--chdir", "-u", "--unset"}
                short_values = {"C", "u"}
            elif head == "sudo":
                value_flags = {"-u", "--user", "-g", "--group", "-h", "--host", "-C", "--close-from", "-D", "--chdir", "-p", "--prompt"}
                short_values = {"u", "g", "h", "C", "D", "p"}
            elif head == "timeout":
                value_flags = {"-k", "--kill-after", "-s", "--signal"}
                short_values = {"k", "s"}
            elif head == "exec":
                value_flags = {"-a"}
                short_values = {"a"}
            elif head == "nice":
                value_flags = {"-n", "--adjustment"}
                short_values = {"n"}
            else:
                value_flags = set()
                short_values = set()
            while index < len(tokens_list) and (
                tokens_list[index].startswith("-") or ENV_ASSIGNMENT.match(tokens_list[index])
            ):
                tok = tokens_list[index]
                if tok == "--":
                    index += 1
                    break
                if head == "env":
                    split_body: str | None = None
                    if tok == "--split-string" or tok == "-S":
                        if index + 1 < len(tokens_list):
                            split_body = tokens_list[index + 1]
                            index += 2
                        else:
                            index += 1
                    elif tok.startswith("--split-string="):
                        split_body = tok.partition("=")[2]
                        index += 1
                    elif tok.startswith("-") and not tok.startswith("--") and "S" in tok[1:]:
                        pos_s = tok.index("S", 1)
                        if pos_s + 1 < len(tok):
                            split_body = tok[pos_s + 1 :]
                            index += 1
                        elif index + 1 < len(tokens_list):
                            split_body = tokens_list[index + 1]
                            index += 2
                        else:
                            index += 1
                    if split_body is not None:
                        tokens_list = [*shell_tokens(split_body), *tokens_list[index:]]
                        index = 0
                        break
                index += 1
                if tok in value_flags:
                    if index < len(tokens_list):
                        index += 1
                    continue
                if short_values and tok.startswith("-") and not tok.startswith("--") and len(tok) > 1:
                    for pos in range(1, len(tok)):
                        if tok[pos] in short_values:
                            if pos + 1 >= len(tok) and index < len(tokens_list):
                                index += 1
                            break
            if head == "timeout" and index < len(tokens_list) and re.fullmatch(
                r"\d+[smhd]?", tokens_list[index]
            ):
                index += 1
            continue
        return head, tokens_list[index + 1 :]
    return "", []
def catastrophic_target(target: str) -> bool:
    normalized = posixpath.normpath(re.sub(r"/+", "/", target.replace("\\", "/")))
    if normalized in {"/", "/*", "~", "$home", "${home}"}:
        return True
    return bool(re.fullmatch(r"/(?:bin|boot|dev|etc|lib|sbin|usr|var)(?:/\*)?", normalized))
def broad_rm(command: str) -> bool:
    head, arguments = command_head(tokens(command))
    if head != "rm":
        return False
    recursive = False
    targets: list[str] = []
    for argument in arguments:
        lowered = argument.casefold()
        if lowered == "--recursive":
            recursive = True
        elif lowered.startswith("-") and not lowered.startswith("--"):
            recursive = recursive or "r" in lowered
        else:
            targets.append(lowered)
    return recursive and any(catastrophic_target(target) for target in targets)
_SEGMENT = _LazyPattern(r"[A-Za-z0-9_.-]+\Z")
_RAW_HOST = "raw.githubusercontent.com"
_INSTALL_DIR = "chaos-engine"
_INSTALL_SCRIPT = "install.sh"
def _installer_url(url: str) -> tuple[str, str] | None:
    """Owner and repo for a raw install.sh URL, else None.
    The longer ``/chaos-engine/install.sh`` marker wins so a nested script is
    not parsed as the repository-root ``install.sh`` one-liner.
    """
    prefix = "https://" + _RAW_HOST + "/"
    if not url.startswith(prefix):
        return None
    marker = ""
    for candidate in (
        "/" + _INSTALL_DIR + "/" + _INSTALL_SCRIPT,
        "/" + _INSTALL_SCRIPT,
    ):
        if url.endswith(candidate):
            marker = candidate
            break
    if not marker:
        return None
    parts = url[len(prefix) : -len(marker)].split("/")
    if len(parts) < 3:
        return None
    owner, repo, *ref = parts
    if _SEGMENT.fullmatch(owner) is None or _SEGMENT.fullmatch(repo) is None:
        return None
    if not ref or any(
        _SEGMENT.fullmatch(part) is None or part in {".", ".."} for part in ref
    ):
        return None
    return owner, repo
_FALLBACK_INSTALL_HOST_IDS = frozenset({
    "claude",
    "codex",
    "grok",
    "gemini",
    "copilot",
    "opencode",
    "cursor",
    "antigravity",
    "agy",
    "grok-bot",
    "openbot",
})
def _load_install_host_ids() -> frozenset[str]:
    """Derive host ids dynamically via AST from canonical ``runtime/install_options.py`` (#846)."""
    import ast
    from pathlib import Path
    candidates = []
    resolver = globals().get("_overlay_module")
    if callable(resolver):
        candidates.append(resolver("install_options.py"))
    here = Path(__file__).resolve()
    candidates.extend([
        here.parents[1] / "runtime" / "install_options.py",
        here.parents[2] / "runtime" / "install_options.py",
    ])
    for path in candidates:
        if path and path.is_file():
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
                host_ids: set[str] = set()
                for node in tree.body:
                    if isinstance(node, ast.Assign):
                        names = [t.id for t in node.targets if isinstance(t, ast.Name)]
                        val = node.value
                    elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
                        names = [node.target.id]
                        val = node.value
                    else:
                        continue
                    if "HOST_IDS" in names:
                        host_ids.update(ast.literal_eval(val))
                    elif "HOST_ALIASES" in names:
                        host_ids.update(ast.literal_eval(val).keys())
                if host_ids:
                    return frozenset(host_ids)
            except Exception:
                continue
    return _FALLBACK_INSTALL_HOST_IDS
_INSTALL_HOST_IDS = _load_install_host_ids()
_STDOUT_REDIRECT_OPS = frozenset({">", ">>", "1>", "1>>", "2>", "2>>", "&>", "&>>"})
_STDOUT_DUP = frozenset({"2>&1", "1>&2"})
_ATTACHED_STDOUT = _LazyPattern(r"(?:&>>?|[12]?>>?)[^$`<>()|&;\s]+\Z")
_PLAIN_REDIRECT_TARGET = _LazyPattern(r"[A-Za-z0-9_./~@+=,:-]+\Z")
def _without_trailing_stdout_redirects(argv: list[str]) -> list[str]:
    """Drop a trailing stdout redirect. Leave stdin and substitutions in place."""
    items = list(argv)
    while items:
        last = items[-1]
        if last in _STDOUT_DUP:
            items.pop()
            continue
        if _ATTACHED_STDOUT.fullmatch(last):
            items.pop()
            continue
        if (
            len(items) >= 2
            and items[-2] in _STDOUT_REDIRECT_OPS
            and _PLAIN_REDIRECT_TARGET.fullmatch(items[-1])
        ):
            items = items[:-2]
            continue
        break
    return items
def _installer_shell(shell: list[str], url: str) -> bool:
    """True for ``bash -s -- URL`` plus optional ``--hosts <id>`` and stdout redirects."""
    if len(shell) < 4 or shell[:4] != ["bash", "-s", "--", url]:
        return False
    extra = _without_trailing_stdout_redirects(shell[4:])
    if not extra:
        return True
    return len(extra) == 2 and extra[0] == "--hosts" and extra[1] in _INSTALL_HOST_IDS
def documented_installer_command(command: str) -> tuple[str, str] | None:
    """Owner and repo when one statement is ``curl -fsSL URL | bash -s -- URL``.
    The tail may be ``--hosts <install client id>`` and stdout redirects.
    Compounds are not one statement; the scope check walks those separately.
    """
    statements = [part.strip() for part in re.split(r"&&|\|\||;|\r?\n", command) if part.strip()]
    if len(statements) != 1:
        return None
    stages = [part.strip() for part in re.split(r"(?<!\|)\|(?!\|)", statements[0]) if part.strip()]
    if len(stages) != 2:
        return None
    try:
        download = shlex.split(stages[0], posix=True)
        shell = shlex.split(stages[1], posix=True)
    except ValueError:
        return None
    if len(download) != 3 or download[0] != "curl" or download[1] != "-fsSL":
        return None
    if not _installer_shell(shell, download[2]):
        return None
    return _installer_url(download[2])
def _origin_slug(project: Path) -> str:
    git = _which("git")
    if git is None:
        return ""
    try:
        completed = subprocess.run(  # nosec B603 - absolute git from which, fixed argv.
            [git, "remote", "get-url", "origin"],
            cwd=project,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return ""
    if completed.returncode != 0:
        return ""
    match = re.search(
        r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$",
        completed.stdout.strip(),
    )
    return match.group(1) if match else ""
_PUBLISHED_INSTALLERS = frozenset({
    "AutomatestHQ/shaft".casefold(),
    "AutomatestHQ/chaos-engine".casefold(),
    "ShaftHQ/shaft".casefold(),
    "ShaftHQ/SHAFT_ENGINE".casefold(),
    "ShaftHQ/chaos-engine".casefold(),
    "ShaftHQ/chaosengine-harness".casefold(),
})
_INSTALLER_ORIGIN_DENIAL = (
    "ChaosEngine rejected this install.sh pipe: the URL owner/repo is not "
    "this checkout's GitHub origin and is not the published consumer one-liner. "
    "Download the script, then run that file."
)
def documented_installer_for_project(command: str, project: Path) -> bool:
    """True for this checkout's GitHub origin installer, or the published consumer one-liner."""
    parsed = documented_installer_command(command)
    if parsed is None:
        return False
    owner, repo = parsed
    slug = f"{owner}/{repo}".casefold()
    if slug in _PUBLISHED_INSTALLERS:
        return True
    return slug == _origin_slug(project).casefold()
_DESTRUCTIVE_HEREDOC_OP = _LazyPattern(
    r"<<-?\s*(?P<quote>['\"]?)(?P<delim>[A-Za-z_][A-Za-z0-9_]*)(?P=quote)"
)
_SCRIPT_REDIRECT_EXTS = (
    ".sh",
    ".bash",
    ".zsh",
    ".ps1",
    ".psm1",
    ".bat",
    ".cmd",
    ".py",
    ".pyw",
    ".js",
    ".mjs",
    ".cjs",
    ".rb",
    ".pl",
    ".php",
)
_GIT_VALUE_FLAGS = frozenset(
    {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"}
)
def _unquoted_shell_spans(line: str) -> list[bool]:
    """Return per-character True where *line* is outside single/double quotes (unquoted inside $(...))."""
    n = len(line)
    flags = [False] * n
    stack: list[str] = []
    i = 0
    while i < n:
        ch = line[i]
        top = stack[-1] if stack else ""
        if top == "sq":
            if ch == "'":
                stack.pop()
            i += 1
            continue
        if top == "dq":
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "$" and i + 1 < n and line[i + 1] == "(":
                flags[i] = True
                flags[i + 1] = True
                stack.append("subst")
                i += 2
                continue
            if ch == '"':
                stack.pop()
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            flags[i] = True
            flags[i + 1] = True
            i += 2
            continue
        if ch == "'":
            stack.append("sq")
            i += 1
            continue
        if ch == '"':
            stack.append("dq")
            i += 1
            continue
        if ch == "$" and i + 1 < n and line[i + 1] == "(":
            flags[i] = True
            flags[i + 1] = True
            stack.append("subst")
            i += 2
            continue
        if top == "subst" and ch == ")":
            flags[i] = True
            stack.pop()
            i += 1
            continue
        flags[i] = True
        i += 1
    return flags
def _unquoted_heredoc_match(line: str, pattern=_DESTRUCTIVE_HEREDOC_OP):
    """Find a heredoc operator match whose `<<` begins outside plain quotes."""
    if "<<" not in line:
        return None
    flags = _unquoted_shell_spans(line)
    for match in pattern.finditer(line):
        pos = match.start()
        if 0 <= pos < len(flags) and flags[pos]:
            return match
    return None
def _pad_unquoted_shell_ops(line: str) -> str:
    """Space out unquoted shell separators/pipes/redirects (preserving << heredoc ops)."""
    flags = _unquoted_shell_spans(line)
    out: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        if not flags[i]:
            out.append(line[i])
            i += 1
            continue
        if line.startswith(("<<", "|&", "&&", "||", ">>", "$("), i) and flags[i + 1]:
            op = line[i : i + 2]
            out.append(op if op in {"<<", "$("} else f" {op} ")
            i += 2
            continue
        ch = line[i]
        if ch in {"|", ">", ";", "(", ")"}:
            out.append(f" {ch} ")
            i += 1
            continue
        if ch == "&" and (i == 0 or line[i - 1] != ">") and (i + 1 >= n or line[i + 1] != ">"):
            out.append(" & ")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)
def _heredoc_opener_targets(opener_line: str) -> tuple[str, list[str], list[str]]:
    """Return (head_lang, pipe_langs, redirect_targets) for the statement owning `<<`."""
    padded = _pad_unquoted_shell_ops(opener_line)
    if "<<" not in padded:
        return "", [], []
    before_all, after_all = padded.split("<<", 1)
    b_flags = _unquoted_shell_spans(before_all)
    last_sep_end = 0
    for match in re.finditer(r"(?:\$\(|&&|\|\||[;&(\{])", before_all):
        if match.start() < len(b_flags) and b_flags[match.start()]:
            last_sep_end = match.end()
    stmt_before = before_all[last_sep_end:]
    a_flags = _unquoted_shell_spans(after_all)
    stmt_after = after_all
    for match in re.finditer(r"(?:&&|\|\||[;&\)])", after_all):
        if match.start() < len(a_flags) and a_flags[match.start()]:
            stmt_after = after_all[: match.start()]
            break
    head_toks = tokens(stmt_before)
    head_lang = ""
    if head_toks:
        head, _ = command_head(head_toks)
        head_lang = head.removesuffix(".exe").casefold()
    scan_src = f"{stmt_before}<<{stmt_after}"
    full_toks = tokens(scan_src) or scan_src.split()
    pipe_langs: list[str] = []
    redirect_targets: list[str] = []
    for idx, tok in enumerate(full_toks):
        if tok in {"|", "|&"} and idx + 1 < len(full_toks):
            phead, _ = command_head(full_toks[idx + 1 :])
            if phead:
                pipe_langs.append(phead.removesuffix(".exe").casefold())
        cand = tok.rsplit(">", 1)[-1] if ">" in tok else tok
        if cand:
            redirect_targets.append(cand)
    return head_lang, pipe_langs, redirect_targets
def _split_unquoted_shell_segments(command: str) -> list[str]:
    """Split shell text on unquoted separators (nl, ;, &&, ||, |&, |, &) and strip outer parens."""
    segments: list[str] = []
    buf: list[str] = []
    quote = ""
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if quote:
            buf.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < n:
                buf.append(command[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in {"'", '"'}:
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            buf.append(ch)
            buf.append(command[i + 1])
            i += 2
            continue
        if command.startswith(("&&", "||", "|&"), i):
            seg = "".join(buf).strip().lstrip("(").rstrip(")").strip()
            if seg:
                segments.append(seg)
            buf.clear()
            i += 2
            continue
        if ch == "&" and (i == 0 or command[i - 1] != ">"):
            seg = "".join(buf).strip().lstrip("(").rstrip(")").strip()
            if seg:
                segments.append(seg)
            buf.clear()
            i += 1
            continue
        if ch in {"\n", "\r", ";", "|"}:
            seg = "".join(buf).strip().lstrip("(").rstrip(")").strip()
            if seg:
                segments.append(seg)
            buf.clear()
            i += 1
            continue
        buf.append(ch)
        i += 1
    seg = "".join(buf).strip().lstrip("(").rstrip(")").strip()
    if seg:
        segments.append(seg)
    return segments
def _heredoc_opener_needs_body(opener_line: str) -> bool:
    """True when heredoc executes as shell code or writes a script file (not Python/data heredocs)."""
    head_lang, pipe_langs, redirect_targets = _heredoc_opener_targets(opener_line)
    if not head_lang or head_lang in _SHELL_LANGS:
        return True
    if any(plang in _SHELL_LANGS for plang in pipe_langs):
        return True
    for cand in redirect_targets:
        if cand.casefold().startswith("of="):
            cand = cand[3:]
        if cand.casefold().endswith(_SCRIPT_REDIRECT_EXTS):
            return True
    return False
def _strip_heredoc_bodies_for_destructive(command: str) -> str:
    """Strip non-shell/data heredoc bodies before segment destructive matching (#862)."""
    if "<<" not in command or ("\n" not in command and "\r" not in command):
        return command
    lines = command.splitlines()
    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        out.append(line)
        match = _unquoted_heredoc_match(line, _DESTRUCTIVE_HEREDOC_OP)
        if match is None:
            index += 1
            continue
        delim = match.group("delim")
        unquoted = not match.group("quote")
        keep_body = _heredoc_opener_needs_body(line)
        index += 1
        while index < len(lines):
            body_line = lines[index]
            if body_line.strip() == delim:
                out.append(body_line)
                index += 1
                break
            if keep_body or (unquoted and ("$(" in body_line or "`" in body_line)):
                out.append(body_line)
            index += 1
    return "\n".join(out)
def _has_git_reset_hard(command: str) -> bool:
    """True only when a shell segment invokes git reset --hard as CLI tokens (#862)."""
    cleaned = _strip_heredoc_bodies_for_destructive(command)
    for segment in _split_unquoted_shell_segments(cleaned):
        head, arguments = command_head(tokens(segment))
        if head.casefold() not in {"git", "git.exe"}:
            continue
        idx = 0
        subcmd = ""
        while idx < len(arguments):
            arg = arguments[idx]
            if arg == "--":
                break
            if arg in _GIT_VALUE_FLAGS:
                idx += 2
                continue
            if arg.startswith("-"):
                idx += 1
                continue
            subcmd = arg.casefold()
            idx += 1
            break
        if subcmd != "reset":
            continue
        for rest in arguments[idx:]:
            if rest == "--":
                break
            if rest == "--hard":
                return True
    return False
def _has_broad_pwsh_remove(command: str) -> bool:
    """True only when a shell segment invokes recursive PowerShell remove targeting root/home."""
    cleaned = _strip_heredoc_bodies_for_destructive(command)
    for segment in _split_unquoted_shell_segments(cleaned):
        try:
            parsed = shlex.split(segment, posix=False)
        except ValueError:
            parsed = segment.split()
        stripped = [tok[1:-1] if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in {"'", '"'} else tok for tok in parsed]
        head, arguments = command_head(stripped)
        if head.casefold() not in {"remove-item", "ri", "rm", "del", "rd", "rmdir"}:
            continue
        folded_args = [arg.casefold() for arg in arguments]
        if not any(arg.startswith("-recurs") for arg in folded_args):
            continue
        for arg in arguments:
            low = arg.casefold()
            if ROOT_DRIVE.search(arg) is not None or "$home" in low or "~" in arg:
                return True
    return False
def catastrophic_posix(command: str) -> bool:
    command = _strip_heredoc_bodies_for_destructive(command)
    if any(
        command_head(tokens(stage))[0] in DOWNLOADERS
        and any(command_head(tokens(later))[0] in SHELLS for later in pipeline[index + 1 :])
        for pipeline in (re.split(r"(?<!\|)\|(?!\|)", statement) for statement in re.split(r"&&|\|\||;|\r?\n", command))
        for index, stage in enumerate(pipeline)
    ):
        return True
    for segment in _split_unquoted_shell_segments(command):
        head, arguments = command_head(tokens(segment))
        if head == "rm" and broad_rm(segment):
            return True
        if head == "find" and arguments and catastrophic_target(arguments[0]) and (
            "-delete" in arguments or "-exec" in arguments
        ):
            return True
        if head == "dd" and any(re.fullmatch(r"of=/dev/(?:disk|hd|mmcblk|nvme|sd|vd|xvd).+", item) for item in arguments):
            return True
        if re.fullmatch(r"mkfs(?:\.[a-z0-9]+)?", head) and any(item.startswith("/dev/") for item in arguments):
            return True
        if head == "chmod":
            values = [item for item in arguments if not item.startswith("-")]
            if len(values) >= 2 and re.fullmatch(r"[0-7]*777[0-7]*", values[0]) and catastrophic_target(values[1]):
                return True
    return bool(re.search(r": ?\(\)\s*\{", command))
def wrapped_exec_commands(source: str) -> tuple[str, ...]:
    commands: list[str] = []
    for match in re.finditer(
        r'''\btools\.exec_command\s*\(\s*\{.*?\b(?:cmd|command)\s*:\s*(?P<literal>"(?:\\.|[^"\\])*")''',
        source,
        re.DOTALL,
    ):
        try:
            command = json.loads(match.group("literal"))
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(command, str) and command:
            commands.append(command)
    return tuple(commands)
def wrapped_exec_call_count(source: str) -> int:
    return len(re.findall(r"\btools\s*\.\s*exec_command\s*\(", source))
_UNINSPECTED_PROCESS = "\x00uninspected-process"
_INDIRECTION_LIMIT = 4
_SCRIPT_CAP = 256 * 1024
_PY_LANGS = frozenset({"python", "python3", "py"})
_JS_LANGS = frozenset({"node", "deno", "nodejs"})
_SHELL_LANGS = frozenset({"bash", "sh", "zsh", "dash", "ksh", "ash", "mksh", "pwsh", "powershell"})
_PY_ARGV = frozenset({"run", "call", "check_call", "check_output", "Popen"})
_PY_STRING = frozenset({"system", "popen", "getoutput", "getstatusoutput"})
_PY_VECTOR = frozenset({"execv", "execve", "execvp", "execvpe"})
_PY_LISTARGS = frozenset({"execl", "execle", "execlp", "execlpe"})
_HEREDOC_START = _LazyPattern(
    r"(?P<lang>python3|python|py|node|deno|bash|sh|zsh|dash|pwsh|powershell)\b"
    r".*?<<-?\s*(?P<quote>['\"]?)(?P<delim>[A-Za-z_][A-Za-z0-9_]*)(?P=quote)\s*$"
)
_JS_CALL = _LazyPattern(
    r"\b(?:execFileSync|execSync|spawnSync|execFile|execaCommandSync|execaCommand|execaSync|execa|spawn|fork|exec)\s*\("
)
_DIRECT_TOOLS_CALL = _LazyPattern(r"\s*\.\s*[A-Za-z_$][\w$]*\s*\(")
def _mask_js_literals(source: str) -> str:
    """Blank strings and comments so an identifier scan sees code only."""
    out: list[str] = []
    index = 0
    length = len(source)
    while index < length:
        char = source[index]
        nxt = source[index + 1] if index + 1 < length else ""
        if char == "/" and nxt == "/":
            while index < length and source[index] != "\n":
                out.append(" ")
                index += 1
            continue
        if char == "/" and nxt == "*":
            while index + 1 < length and not (source[index] == "*" and source[index + 1] == "/"):
                out.append("\n" if source[index] == "\n" else " ")
                index += 1
            out.extend("  ")
            index = min(length, index + 2)
            continue
        if char in {"'", '"', "`"}:
            quote = char
            out.append(" ")
            index += 1
            while index < length:
                if source[index] == "\\":
                    out.append(" ")
                    index += 1
                    if index < length:
                        out.append(" ")
                        index += 1
                    continue
                if source[index] == quote:
                    out.append(" ")
                    index += 1
                    break
                out.append("\n" if source[index] == "\n" else " ")
                index += 1
            continue
        out.append(char)
        index += 1
    return "".join(out)
def _indirect_tools_use(source: str) -> bool:
    """True when ``tools`` or ``ALL_TOOLS`` is not a direct ``tools.name(`` call."""
    if not source:
        return False
    masked = _mask_js_literals(source)
    if re.search(r"\bALL_TOOLS\b", masked):
        return True
    for match in re.finditer(r"\btools\b", masked):
        if _DIRECT_TOOLS_CALL.match(masked[match.end() :]) is None:
            return True
    return False
def _literals_guarded(strings: list[str]) -> bool:
    return bool(_destructive_literals(strings))
def _filter_flag_value_pairs(strings: list[str]) -> list[str]:
    """Drop flag values like ('--mode', 'merge') so they don't synthesize 'git merge'."""
    filtered: list[str] = []
    skip_next = False
    for item in strings:
        if skip_next:
            skip_next = False
            continue
        if item.strip() in {"--mode", "--strategy", "-m"}:
            skip_next = True
            filtered.append(item)
            continue
        filtered.append(item)
    return filtered
def _destructive_literals(strings: list[str], *, head_hint: str = "") -> tuple[str, ...]:
    """Destructive text a dynamic process call could not be separated from."""
    found: list[str] = []
    cleaned = _filter_flag_value_pairs(strings)
    folded = {item.casefold() for item in cleaned}
    for item in cleaned:
        text = item.strip()
        low = text.casefold()
        if (
            re.search(r"\bgit\s+(?:push|reset|merge)\b", low)
            or re.search(r"\bgh\s+pr\s+merge\b", low)
            or re.search(r"\brm\s+(?:-r|-rf|-fr|--recursive)\b", low)
        ):
            found.append(text[:160])
    if found:
        return tuple(dict.fromkeys(found))
    allow_git_bow = not head_hint or head_hint in {"git"}
    allow_gh_bow = not head_hint or head_hint in {"gh"}
    allow_rm_bow = not head_hint or head_hint in {"rm"}
    if allow_git_bow and "git" in folded and folded & {"push", "reset", "merge"}:
        found.append("git " + " ".join(sorted(folded & {"push", "reset", "merge"})))
    if allow_gh_bow and "gh" in folded and "merge" in folded:
        found.append("gh merge")
    if allow_rm_bow and "rm" in folded and folded & {"-r", "-rf", "-fr", "--recursive"}:
        found.append("rm " + " ".join(sorted(folded & {"-r", "-rf", "-fr", "--recursive"})))
    return tuple(dict.fromkeys(found))
def _literal_str(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None
def _literal_argv(node: ast.AST) -> list[str] | None:
    if not isinstance(node, (ast.List, ast.Tuple)):
        return None
    items: list[str] = []
    for elt in node.elts:
        text = _literal_str(elt)
        if text is None:
            return None
        items.append(text)
    return items
def _py_call_kind(func: ast.AST) -> str | None:
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        owner, name = func.value.id, func.attr
        if owner == "subprocess" and name in _PY_ARGV:
            return "argv"
        if owner == "subprocess" and name in {"getoutput", "getstatusoutput"}:
            return "string"
        if owner == "os" and name in _PY_STRING:
            return "string"
        if owner == "os" and name in _PY_VECTOR:
            return "vector"
        if owner == "os" and name in _PY_LISTARGS:
            return "listargs"
        return None
    if isinstance(func, ast.Name) and func.id in _PY_ARGV:
        return "argv"
    return None
def _py_literal_command(node: ast.Call, kind: str) -> str | None:
    if not node.args:
        return None
    first = node.args[0]
    if kind == "string":
        return _literal_str(first)
    if kind == "argv":
        argv = _literal_argv(first)
        if argv is not None:
            return shlex.join(argv) if argv else ""
        return _literal_str(first)
    if kind == "vector" and len(node.args) >= 2:
        argv = _literal_argv(node.args[1])
        return shlex.join(argv) if argv else None
    if kind == "listargs":
        parts: list[str] = []
        for arg in node.args:
            text = _literal_str(arg)
            if text is None:
                return None
            parts.append(text)
        return shlex.join(parts) if parts else None
    return None
def _py_collect_bindings(tree: ast.AST) -> dict[str, list[ast.AST]]:
    bindings: dict[str, list[ast.AST]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    bindings.setdefault(target.id, []).append(node.value)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            bindings.setdefault(node.target.id, []).append(node.value)
    return bindings
def _py_call_literals_and_head(node: ast.Call, bindings: dict[str, list[ast.AST]]) -> tuple[list[str], str]:
    roots: list[ast.AST] = [*node.args, *(kw.value for kw in node.keywords)]
    visited: set[int] = set()
    queue: list[ast.AST] = list(roots)
    strings: list[str] = []
    while queue:
        cur = queue.pop(0)
        if id(cur) in visited:
            continue
        visited.add(id(cur))
        if isinstance(cur, ast.Constant) and isinstance(cur.value, str):
            strings.append(cur.value)
        elif isinstance(cur, ast.Name) and cur.id in bindings:
            queue.extend(bindings[cur.id])
        else:
            queue.extend(ast.iter_child_nodes(cur))
    head_hints: set[str] = set()
    if node.args:
        arg0 = node.args[0]
        candidates = bindings.get(arg0.id, []) if isinstance(arg0, ast.Name) else [arg0]
        for cand in candidates:
            if isinstance(cand, (ast.List, ast.Tuple)) and cand.elts:
                first_elt = cand.elts[0]
                lit = _literal_str(first_elt)
                if lit is not None:
                    head_hints.add(Path(lit).name.casefold())
                elif isinstance(first_elt, ast.Attribute) and isinstance(first_elt.value, ast.Name) and first_elt.value.id == "sys" and first_elt.attr == "executable":
                    head_hints.add("python")
    head_hint = next(iter(head_hints)) if len(head_hints) == 1 else ""
    return strings, head_hint
def _python_process_commands(source: str) -> tuple[tuple[str, ...], str]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return (), ""
    commands: list[str] = []
    hidden = ""
    literals = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]
    bindings = _py_collect_bindings(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        kind = _py_call_kind(node.func)
        if kind is None:
            continue
        command = _py_literal_command(node, kind)
        if command is None:
            call_literals, head_hint = _py_call_literals_and_head(node, bindings)
            matched = _destructive_literals(call_literals, head_hint=head_hint)
            if not matched and head_hint not in {"git", "gh", "rm"}:
                matched = _destructive_literals(literals, head_hint=head_hint)
            hidden = hidden or "; ".join(matched)
        elif command:
            call_cwd = next((_literal_str(kw.value) for kw in node.keywords if kw.arg == "cwd"), None)
            commands.append(f"cd {call_cwd} && {command}" if call_cwd else command)
    dest = next((_literal_str(n.args[0]) for n in ast.walk(tree) if isinstance(n, ast.Call) and n.args and getattr(n.func, "attr", getattr(n.func, "id", "")) == "chdir" and _literal_str(n.args[0])), "")
    if dest:
        commands = [f"cd {dest} && {c}" for c in commands]
    return tuple(commands), hidden
def _skip_js_ws(source: str, index: int) -> int:
    while index < len(source) and source[index] in " \t\r\n":
        index += 1
    return index
def _read_js_string(source: str, index: int) -> tuple[str | None, int]:
    quote = source[index]
    index += 1
    chars: list[str] = []
    while index < len(source):
        char = source[index]
        if char == "\\":
            if index + 1 >= len(source):
                return None, index + 1
            chars.append(source[index + 1])
            index += 2
            continue
        if char == quote:
            text = "".join(chars)
            if quote == "`" and "${" in text:
                return None, index + 1
            return text, index + 1
        chars.append(char)
        index += 1
    return None, index
def _read_js_array(source: str, index: int) -> tuple[list[str] | None, int]:
    index += 1
    items: list[str] = []
    while index < len(source):
        index = _skip_js_ws(source, index)
        if index < len(source) and source[index] == "]":
            return items, index + 1
        if index >= len(source) or source[index] not in "'\"`":
            return None, index
        text, index = _read_js_string(source, index)
        if text is None:
            return None, index
        items.append(text)
        index = _skip_js_ws(source, index)
        if index < len(source) and source[index] == ",":
            index += 1
    return None, index
def _read_js_value(source: str, index: int) -> tuple[object, int]:
    index = _skip_js_ws(source, index)
    if index >= len(source):
        return None, index
    char = source[index]
    if char in "'\"`":
        text, index = _read_js_string(source, index)
        return text, index
    if char == "[":
        return _read_js_array(source, index)
    return None, index
def _js_string_literals(source: str) -> list[str]:
    found: list[str] = []
    index = 0
    while index < len(source):
        if source[index] in "'\"`":
            text, index = _read_js_string(source, index)
            if text:
                found.append(text)
            continue
        index += 1
    return found
def _js_command_from(name: str, first: object, second: object, *, has_second_arg: bool = False) -> str | None:
    shell_names = {"execSync", "exec", "execaCommand", "execaCommandSync"}
    if name in shell_names and isinstance(first, str):
        return first
    if isinstance(first, list):
        return shlex.join(first) if first else ""
    if isinstance(first, str) and isinstance(second, list):
        return shlex.join([first, *second])
    if isinstance(first, str) and name in {"spawn", "spawnSync", "execFile", "execFileSync", "fork", "execa", "execaSync"}:
        if has_second_arg and second is None:
            return None
        return first
    return None
def _js_call_slice(source: str, open_paren_end: int) -> str:
    depth = 1
    index = open_paren_end
    quote = ""
    while index < len(source) and depth > 0:
        ch = source[index]
        if quote:
            if ch == "\\" and index + 1 < len(source):
                index += 2
                continue
            if ch == quote:
                quote = ""
            index += 1
            continue
        if ch in "'\"`":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return source[open_paren_end:index]
        index += 1
    return source[open_paren_end:]
def _script_process_commands(source: str) -> tuple[tuple[str, ...], str]:
    commands = [m.group(1) for m in re.finditer(r"""(?:system|exec)\s*\(?\s*['"]([^'"]+)['"]""", source)]
    dest = ""
    chdir = re.search(r"""(?:Dir\.)?chdir\s*\(?\s*['"]([^'"]+)['"]""", source)
    if chdir:
        dest = chdir.group(1)
    if dest:
        commands = [f"cd {dest} && {c}" for c in commands]
    return tuple(commands), ""
def _js_process_commands(source: str) -> tuple[tuple[str, ...], str]:
    commands: list[str] = []
    hidden = ""
    literals = _js_string_literals(source)
    for match in _JS_CALL.finditer(source):
        name = match.group(0).split("(", 1)[0]
        first, index = _read_js_value(source, match.end())
        second = None
        comma = _skip_js_ws(source, index)
        has_second_arg = comma < len(source) and source[comma] == ","
        if has_second_arg:
            second, _index = _read_js_value(source, comma + 1)
        command = _js_command_from(name, first, second, has_second_arg=has_second_arg)
        if command is None:
            call_slice = _js_call_slice(source, match.end())
            call_literals = _js_string_literals(call_slice)
            head_hint = Path(first).name.casefold() if isinstance(first, str) and first else ""
            matched = _destructive_literals(call_literals, head_hint=head_hint)
            if not matched and (first is None or not call_literals or (isinstance(first, str) and second is None and head_hint in {"git", "gh", "rm"})):
                matched = _destructive_literals(literals, head_hint=head_hint)
            hidden = hidden or "; ".join(matched)
        elif command:
            commands.append(command)
    dest = ""
    chdir = re.search(r"""process\.chdir\(\s*['"]([^'"]+)['"]""", source)
    if chdir:
        dest = chdir.group(1)
    cwd_opt = re.search(r"""\bcwd\s*:\s*['"]([^'"]+)['"]""", source)
    if cwd_opt:
        dest = cwd_opt.group(1)
    if dest:
        commands = [f"cd {dest} && {c}" for c in commands]
    return tuple(commands), hidden
def _python_test_module(arguments: list[str]) -> bool:
    """pytest, unittest, and nose files are fixtures, not commands to mine.
    ``-m`` counts only before the script path. ``python3 evil.py -mpytest`` runs the file.
    """
    module = None
    index = 0
    value_flags = {"-W", "-X", "-Q"}
    while index < len(arguments):
        arg = arguments[index]
        if arg == "--":
            break
        if arg == "-m":
            module = arguments[index + 1] if index + 1 < len(arguments) else None
            break
        if arg.startswith("-m") and len(arg) > 2 and not arg.startswith("--"):
            module = arg[2:]
            break
        if arg.startswith("-"):
            bare = arg.split("=", 1)[0]
            if bare in value_flags and "=" not in arg:
                index += 2
                continue
            index += 1
            continue
        return False
    if not module:
        return False
    return module.split(".", 1)[0] in {"pytest", "unittest", "nose", "nose2"}
def _flag_value(arguments: list[str], flags: tuple[str, ...]) -> str | None:
    short_c = "-c" in flags
    index = 0
    while index < len(arguments):
        arg = arguments[index]
        if arg in flags:
            return arguments[index + 1] if index + 1 < len(arguments) else None
        for flag in flags:
            if flag.startswith("--") and arg.startswith(flag + "="):
                return arg.split("=", 1)[1]
        if (
            short_c
            and arg.startswith("-")
            and not arg.startswith("--")
            and arg not in {"-", "-c"}
            and "c" in arg[1:]
        ):
            return arguments[index + 1] if index + 1 < len(arguments) else None
        index += 1
    return None
def _positional_script(arguments: list[str], value_flags: tuple[str, ...]) -> str | None:
    index = 0
    while index < len(arguments):
        arg = arguments[index]
        if arg == "--":
            nxt = arguments[index + 1] if index + 1 < len(arguments) else ""
            return nxt or None
        if arg == "-":
            return None
        if arg.startswith("-"):
            bare = arg.split("=", 1)[0]
            if bare in value_flags and "=" not in arg:
                index += 2
                continue
            index += 1
            continue
        return arg
    return None
def _path_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True
def _script_path(script: str, cwd: Path) -> Path | None:
    text = script.replace("\\", "/")
    path = Path(text)
    if not path.is_absolute():
        path = cwd / path
    try:
        return path.resolve()
    except OSError:
        return None
def _install_roots(cwd: Path) -> tuple[Path, ...]:
    """cwd up through the retrieve project root, and no further."""
    try:
        current = cwd.resolve()
    except OSError:
        return (cwd,)
    stop = current
    if justification is not None:
        try:
            stop = justification.project_root(cwd).resolve()
        except OSError:
            stop = current
    found: list[Path] = []
    seen: set[Path] = set()
    while current not in seen:
        seen.add(current)
        found.append(current)
        if current == stop or current.parent == current:
            break
        if stop != current and stop not in current.parents:
            break
        current = current.parent
    return tuple(found)
def _is_harness_source_tool(resolved: Path) -> bool:
    """True for this repository's root ``tool.py``, not a nested copy."""
    if resolved.name != "tool.py":
        return False
    parent = resolved.parent
    return (parent / "hooks" / "guard.py").is_file() and (parent / "runtime" / "hosts.py").is_file()
def _user_paths_module_g01():
    import importlib.util
    for parent_idx in (1, 2):
        parents = Path(__file__).resolve().parents
        if parent_idx < len(parents):
            cand = parents[parent_idx] / "runtime" / "user_paths.py"
            if cand.is_file():
                mod = _ce_load_module("_ce_user_paths_g01", cand)
                return mod
    return None
def _is_project_tool_py(script: str, cwd: Path) -> bool:
    """True for this checkout's tool.py, including a child overlay under a parent git root."""
    resolved = _script_path(script, cwd)
    if resolved is None:
        return False
    if _is_harness_source_tool(resolved):
        return True
    for root in _install_roots(cwd):
        try:
            if resolved == (root / ".chaos-engine" / "tool.py").resolve():
                return True
        except OSError:
            continue
    up = _user_paths_module_g01()
    if up is not None:
        try:
            if resolved == (up.data_dir() / "current" / "tool.py").resolve():
                return True
            active_payload = up.active_user_payload_dir()
            if active_payload is not None and resolved == (active_payload / "tool.py").resolve():
                return True
        except OSError:
            pass
    return False
_INSTALL_SH_DELETE_LINES = frozenset({
    'rm -rf "$work"',
    'rm -rf "${work:-}" "${ce_project_snap:-}"',
    'rm -rf "${work:-}" "${ce_project_snap:-}" "${ce_tmp_root:-${TMPDIR:-/tmp}}/ce-py-nonce.$$"',
    'rm -rf "${work:-}" "${ce_tmp_root:-${TMPDIR:-/tmp}}/ce-py-nonce.$$"',
    'rm -f "$_ce_nonce_file"',
    'rm -f "$_probe"',
    'rm -f "$_probe" 2>/dev/null || true',
    "path.unlink()",
})
def _is_verified_project_install_sh(script: str, cwd: Path) -> bool:
    """True for this tree's install.sh whose deletes are the temp dirs and the restore.
    The shell removes only the bootstrap work dir and the pre-install snapshot.
    ``path.unlink()`` is the restore helper dropping a file the snapshot does not
    contain. Any other delete line is not that script.
    A non-comment pipe into a shell (optional path prefix or ``.exe``), ``git clean``
    with global options before ``clean``, or ``find`` ``-delete``/``-exec``/``-execdir``
    is not that script.
    """
    raw = Path(script)
    if not raw.is_absolute():
        raw = cwd / raw
    try:
        if raw.is_symlink():
            return False
    except OSError:
        return False
    resolved = _script_path(script, cwd)
    if resolved is None:
        return False
    located = False
    for root in _install_roots(cwd):
        try:
            overlay = (root / ".chaos-engine" / "install.sh").resolve()
            source = (root / "install.sh").resolve()
        except OSError:
            continue
        if resolved == overlay and (root / ".chaos-engine" / "bootstrap.py").is_file():
            located = True
            break
        if (
            resolved == source
            and (root / "bootstrap.py").is_file()
            and (root / "hooks" / "guard.py").is_file()
        ):
            located = True
            break
    if not located:
        return False
    text = _read_script(script, cwd)
    if (
        not text
        or 'work="$(mktemp -d "${TMPDIR:-/tmp}/chaos-engine-bootstrap-XXXXXX")"' not in text
    ):
        return False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if re.search(r"\b(?:rm|unlink|shred|rmtree)\b", stripped) and stripped not in _INSTALL_SH_DELETE_LINES:
            return False
        if re.search(
            r"\|\s*(?:\S*[/\\])?(?:powershell|pwsh|bash|zsh|dash|sh)(?:\.exe)?\b"
            r"|\bgit\b(?:\s+\S+)*\s+clean\b"
            r"|\bfind\b.*(?:-delete|-execdir|-exec)\b",
            stripped,
        ):
            return False
    return True
def _read_script(script: str, cwd: Path) -> str | None:
    if not script or script == "-" or script.startswith("-"):
        return None
    path = Path(script)
    if not path.is_absolute():
        path = cwd / path
    try:
        resolved = path.resolve()
        import tempfile
        roots = [cwd.resolve(), Path(tempfile.gettempdir()).resolve()]
    except OSError:
        return None
    for key in ("TMPDIR", "TEMP", "TMP"):
        value = os.environ.get(key, "").strip()
        if not value:
            continue
        try:
            roots.append(Path(value).resolve())
        except OSError:
            continue
    if not resolved.is_file() or not any(_path_within(resolved, root) for root in roots):
        return None
    try:
        if resolved.stat().st_size > _SCRIPT_CAP:
            return None
        return resolved.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
def _heredoc_segments(command: str) -> list[tuple[str, str]]:
    lines = command.splitlines()
    found: list[tuple[str, str]] = []
    index = 0
    while index < len(lines):
        match = _HEREDOC_START.search(lines[index])
        if match is None:
            index += 1
            continue
        delim = match.group("delim")
        body: list[str] = []
        index += 1
        while index < len(lines) and lines[index].strip() != delim:
            body.append(lines[index])
            index += 1
        found.append((match.group("lang"), "\n".join(body)))
        index += 1
    return found
def _code_bodies(command: str, cwd: Path) -> list[tuple[str, str, str]]:
    if _is_gh_remote_post(command):
        return []
    bodies: list[tuple[str, str, str]] = []
    heredocs = _heredoc_segments(command)
    for lang, body in heredocs:
        kind = "shell" if lang in _SHELL_LANGS else "code"
        bodies.append((lang, body, kind))
    parsed = tokens(command)
    if not parsed:
        return bodies
    head, arguments = command_head(parsed)
    lang = head.removesuffix(".exe")
    if lang == "busybox" and arguments and arguments[0] in _SHELL_LANGS:
        code = _flag_value(arguments[1:], ("-c", "--command"))
        if code is not None:
            return [*bodies, (arguments[0], code, "shell")]
    if lang in {"perl", "ruby"}:
        code = _flag_value(arguments, ("-e",))
        if code is not None:
            return [*bodies, (lang, code, "code")]
    if lang == "eval" and arguments:
        return [*bodies, (lang, " ".join(arguments), "shell")]
    if lang not in _PY_LANGS | _JS_LANGS | _SHELL_LANGS:
        return bodies
    if lang in _PY_LANGS:
        code = _flag_value(arguments, ("-c",))
        if code is not None:
            return [*bodies, (lang, code, "code")]
        if heredocs:
            return bodies
        if _python_test_module(arguments):
            return bodies
        script = _positional_script(arguments, ("-W", "-X", "-m", "-Q"))
        if script and _is_project_tool_py(script, cwd):
            return bodies
        text = _read_script(script, cwd) if script else None
        if text is not None:
            bodies.append((lang, text, "code"))
        return bodies
    if lang == "deno":
        if arguments and arguments[0] == "eval":
            rest = arguments[2:] if len(arguments) > 1 and arguments[1] == "--" else arguments[1:]
            for arg in rest:
                if not arg.startswith("-"):
                    return [*bodies, (lang, arg, "code")]
        return bodies
    if lang in _JS_LANGS:
        code = _flag_value(arguments, ("-e", "--eval"))
        if code is not None:
            return [*bodies, (lang, code, "code")]
        if heredocs:
            return bodies
        if any(arg == "--test" or arg.startswith("--test=") for arg in arguments):
            return bodies
        script = _positional_script(arguments, ("-r", "--require"))
        text = _read_script(script, cwd) if script else None
        if text is not None:
            bodies.append(("node", text, "code"))
        return bodies
    code = _flag_value(arguments, ("-c", "--command", "-Command", "-C"))
    if code is not None:
        shells = [(lang, code, "shell")]
        if lang in {"pwsh", "powershell"}:
            shells.extend(
                (lang, form, "shell")
                for form in _powershell_delete_forms(code)
                if form != code
            )
        return [*bodies, *shells]
    if heredocs:
        return bodies
    script = _flag_value(arguments, ("-File", "-f")) if lang in {"pwsh", "powershell"} else None
    if script is None:
        script = _positional_script(arguments, ())
    if script and lang in SHELLS and _is_verified_project_install_sh(script, cwd):
        return bodies
    text = _read_script(script, cwd) if script else None
    if text is not None:
        subcmd = _script_subcommand(arguments, script) if script else ""
        if subcmd:
            scoped = _extract_shell_subcommand_body(text, subcmd)
            if scoped is not None:
                return [*bodies, (lang, scoped, "shell")] if scoped.strip() else bodies
        bodies.append((lang, text, "shell"))
    return bodies
def mid_cycle_guard(orchestrator_snapshot: dict) -> str:
    """Mid-cycle guard: block merge if review1 or ci_analyst are active.
    Returns empty string when merge is allowed. A denial when review1 or
    ci_analyst are running and the mid-cycle barrier is active.
    """
    review1 = orchestrator_snapshot.get("review1") or []
    ci_analyst = orchestrator_snapshot.get("ci_analyst") or []
    if review1 or ci_analyst:
        return "ChaosEngine refused gh pr merge: mid-cycle barrier active; review1={} ci_analyst={}".format(
            len(review1), len(ci_analyst),
        )
    return ""
