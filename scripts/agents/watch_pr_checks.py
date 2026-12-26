#!/usr/bin/env python3
"""Classify pull-request checks without treating a grace-period cancel as red."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

SLOWEST_REQUIRED_CHECK_MINUTES = 45
# GitHub secondary rate-limit floor for any gh poll. Event wake sleeps 0.
RATE_LIMIT_FLOOR_SECONDS = 15
STATIC_DEFAULT_SECONDS = 30
ADAPTIVE_IN_PROGRESS_SECONDS = 15
ADAPTIVE_QUEUED_SECONDS = 30
ADAPTIVE_BACKOFF_SECONDS = 60
DEFAULT_RERUN_GRACE_SECONDS = 30
DEFAULT_FETCH_GRACE_SECONDS = 30
FETCH_RETRY_BACKOFF_SECONDS = (3, 5, 5, 5, 6, 6)

_SETTLED = {"SUCCESS", "NEUTRAL", "SKIPPED", "FAILURE", "CANCELLED", "TIMED_OUT", "ERROR", "ACTION_REQUIRED", "STARTUP_FAILURE", "STALE"}
_TERMINAL_FAILURE_STATES = {"FAILURE", "TIMED_OUT", "ERROR", "ACTION_REQUIRED", "STARTUP_FAILURE", "STALE"}
_ACTIVE_RUN_STATES = {"queued", "in_progress", "waiting", "pending", "requested", "expected"}
_FAILED_RUN_CONCLUSIONS = {"failure", "cancelled", "timed_out", "action_required", "startup_failure"}

STRUCTURED_FAILURE = {
    "event": "full-scope-failure",
    "spawned_agents": False,
    "detail": "CI checks failed across full scope; no agents spawned.",
}

def check_phase(checks: list[dict]) -> str:
    """queued, in_progress, or idle from check state/bucket. No network."""
    active = False
    queued_only = True
    for item in checks:
        state = str(item.get("state") or "").upper()
        bucket = str(item.get("bucket") or "").lower()
        if bucket in {"pass", "fail", "failing", "skipping", "cancel"}:
            continue
        if state in _SETTLED and bucket not in {"pending", "queued"}:
            continue
        if bucket in {"pending", "queued"} or state in {"PENDING", "QUEUED", "IN_PROGRESS", "WAITING"}:
            active = True
            if bucket != "queued" and state != "QUEUED":
                queued_only = False
    if not active:
        return "idle"
    return "queued" if queued_only else "in_progress"

def wait_policy(
    *,
    phase: str,
    adaptive: bool,
    static_interval: int,
    wake_ready: bool,
) -> tuple[int, str]:
    """Event wake, else adaptive phase interval, else static. Floor is 15s unless wake."""
    if static_interval <= 0:
        raise ValueError("interval must be positive")
    if wake_ready:
        return 0, "event-wake"
    if adaptive:
        if phase == "in_progress":
            seconds = ADAPTIVE_IN_PROGRESS_SECONDS
        elif phase == "queued":
            seconds = ADAPTIVE_QUEUED_SECONDS
        else:
            seconds = ADAPTIVE_BACKOFF_SECONDS
        return max(seconds, RATE_LIMIT_FLOOR_SECONDS), "adaptive"
    return max(static_interval, RATE_LIMIT_FLOOR_SECONDS), "static"

def wake_file_token(path: Path | None) -> tuple[int, int] | None:
    """mtime_ns and size, or None when the wake file is absent."""
    if path is None or not path.is_file():
        return None
    stat = path.stat()
    return (stat.st_mtime_ns, stat.st_size)

def default_max_polls(interval: int) -> int:
    """Polls that still cover the slowest required check at this interval."""
    if interval <= 0:
        raise ValueError("interval must be positive")
    needed = SLOWEST_REQUIRED_CHECK_MINUTES * 60
    return max(1, (needed + interval - 1) // interval)

def _has_terminal_failure(checks: list[dict[str, str]]) -> bool:
    """True when at least one check has reached a non-CANCELLED terminal failure state."""
    return any(str(item.get("state") or "") in _TERMINAL_FAILURE_STATES for item in checks)

def classify_checks(
    checks: list[dict[str, str]],
    *,
    registration_grace: bool = False,
) -> tuple[str, ...]:
    """RED on terminal failure (or non-grace cancel); PENDING when empty or registering; else GREEN."""
    if not checks:
        return ("PENDING",)
    states = [str(item.get("state") or "") for item in checks]
    if any(state in _TERMINAL_FAILURE_STATES for state in states):
        return ("RED",)
    if any(state == "CANCELLED" for state in states):
        if registration_grace:
            return ("PENDING",)
        return ("RED",)
    if any(state not in {"SUCCESS", "NEUTRAL", "SKIPPED"} for state in states):
        return ("PENDING",)
    return ("GREEN",)

def _gh_json(args: list[str], *, json_flag: bool = True) -> tuple[dict | None, str]:
    """Run ``gh <args>`` and return (parsed_dict, stderr).

    When *json_flag* is True the caller controls whether ``--json`` is already
    in *args; when False no ``--json`` flag is appended.
    """
    if json_flag:
        # Append --json only if the caller did not already include it.
        if "--json" not in args:
            args = list(args) + ["--json"]
    try:
        result = subprocess.run(
            ["gh"] + args,
            capture_output=True, text=True, timeout=30,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return None, str(exc)
    if result.returncode != 0:
        return None, result.stderr
    try:
        return json.loads(result.stdout), ""
    except (json.JSONDecodeError, TypeError):
        return None, result.stdout

def _fetch_head_sha(pr_number: str, *, repo: str = "") -> str | None:
    """Return the current head SHA for the given PR number."""
    args = ["pr", "view", pr_number, *(["--repo", repo] if repo else []), "--json", "headRefOid"]
    data, err = _gh_json(args)
    if data is None or err:
        return None
    return data.get("headRefOid")

def _fetch_checks(pr_number: str, *, repo: str = "") -> list[dict] | None:
    """Return the check-run list for the PR's current head, or ``None`` on fetch failure."""
    args = ["pr", "checks", pr_number, *(["--repo", repo] if repo else []), "--json", "name,state,bucket"]
    data, err = _gh_json(
        args,
        json_flag=False,
    )
    if data is None or err:
        return None
    if not isinstance(data, list):
        return None
    checks: list[dict] = []
    for item in data:
        checks.append({
            "name": item.get("name", ""),
            "state": item.get("state", ""),
            "conclusion": "",
            "bucket": item.get("bucket", ""),
        })
    return checks

def _is_merged(pr_number: str, *, repo: str = "") -> bool:
    """Return True when the PR has been merged."""
    args = ["pr", "view", pr_number, *(["--repo", repo] if repo else []), "--json", "isMerged"]
    data, err = _gh_json(args)
    if data is None or err:
        return False
    return bool(data.get("isMerged"))

def _fetch_run_state(run_id: str, *, repo: str = "") -> dict | None:
    """Return ``{status, conclusion, headSha}`` for a workflow run ID, or None on error."""
    args = ["run", "view", str(run_id), *(["--repo", repo] if repo else []), "--json", "status,conclusion,headSha"]
    data, err = _gh_json(args)
    if not isinstance(data, dict) or err:
        return None
    return data

def _fetch_active_runs_for_sha(head_sha: str | None, *, repo: str = "") -> list[dict]:
    """Return active workflow runs matching ``head_sha`` (empty list if unavailable)."""
    if not head_sha:
        return []
    args = ["run", "list", *(["--repo", repo] if repo else []), "--commit", str(head_sha), "--json", "databaseId,status,conclusion"]
    data, err = _gh_json(args)
    if not isinstance(data, list) or err:
        return []
    return [
        item for item in data
        if isinstance(item, dict)
        and str(item.get("status") or "").strip().casefold() in _ACTIVE_RUN_STATES
    ]

def _evaluate_rerun_gate(
    rerun_ids: list[str],
    rerun_seen_active: dict[str, bool],
    waited_seconds: int,
    grace_seconds: int,
    head_sha: str | None = None,
    *,
    repo: str = "",
) -> tuple[bool, str | None, bool]:
    """Check whether any watched rerun is still propagating, active, or failed.

    Returns ``(still_waiting, phase_override, rerun_failed)``.
    """
    still_waiting = False
    phase_override: str | None = None
    rerun_failed = False
    for rid in rerun_ids:
        info = _fetch_run_state(rid, repo=repo)
        if info is None:
            if waited_seconds < grace_seconds:
                still_waiting = True
                phase_override = phase_override or "queued"
            continue
        run_head = str(info.get("headSha") or "").strip()
        if run_head and head_sha and run_head != head_sha:
            # Rerun belongs to an older commit; do not block the new head on it.
            continue
        status = str(info.get("status") or "").strip().casefold()
        conclusion = str(info.get("conclusion") or "").strip().casefold()
        if status in _ACTIVE_RUN_STATES:
            rerun_seen_active[rid] = True
            still_waiting = True
            if status == "in_progress":
                phase_override = "in_progress"
            elif phase_override is None:
                phase_override = "queued"
        elif not rerun_seen_active.get(rid) and waited_seconds < grace_seconds:
            still_waiting = True
            phase_override = phase_override or "queued"
        elif conclusion in _FAILED_RUN_CONCLUSIONS:
            rerun_failed = True
    return still_waiting, phase_override, rerun_failed

def main(
    argv: list[str] | None = None,
    *,
    _sleep: callable | None = None,
    _max_polls: int | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        description="Watch a PR's required checks until they go green.",
    )
    parser.add_argument("--pr", required=True, help="Pull-request number")
    parser.add_argument("--repo", default="", help="Optional OWNER/REPO passed through to gh commands.")
    parser.add_argument(
        "--until-merged", action="store_true", default=False,
        help="Exit 0 only when the PR is merged (after checks go green).",
    )
    parser.add_argument(
        "--digest", action="store_true", default=False,
        help="Print a one-line digest with the head SHA on first green.",
    )
    parser.add_argument(
        "--interval", type=int, default=STATIC_DEFAULT_SECONDS,
        help="Static seconds between polls when --no-adaptive (default: 30, floor 15).",
    )
    parser.add_argument(
        "--adaptive", action=argparse.BooleanOptionalAction, default=True,
        help="Phase intervals: in_progress 15s, queued 30s, idle 60s (default).",
    )
    parser.add_argument(
        "--wake-file", default="",
        help="Path a hook updates on check_suite/check_run. A change skips the poll sleep.",
    )
    parser.add_argument(
        "--after-rerun", action="append", default=[],
        help=(
            "Workflow run ID just triggered by `gh run rerun`; wait past GitHub's "
            "propagation window until the rerun enters queued/in_progress and settles before GREEN."
        ),
    )
    parser.add_argument(
        "--rerun-grace-seconds", type=int, default=DEFAULT_RERUN_GRACE_SECONDS,
        help=(
            "Propagation wait window (seconds) for --after-rerun before assuming a "
            f"completed run already settled (default: {DEFAULT_RERUN_GRACE_SECONDS})."
        ),
    )
    parser.add_argument(
        "--fetch-grace-seconds", type=int, default=DEFAULT_FETCH_GRACE_SECONDS,
        help=(
            "Bounded backoff window (seconds) to retry transient post-push FETCH_FAIL or "
            f"empty check lists while GitHub registers check-runs (default: {DEFAULT_FETCH_GRACE_SECONDS})."
        ),
    )
    parser.add_argument(
        "--fail-fast", action="store_true", default=False,
        help="Exit 1 immediately when any check reaches a terminal failure or non-grace cancelled state.",
    )
    parser.add_argument(
        "--fast-red-polls", type=int, default=2,
        help=(
            "Consecutive terminal-failure polls before exiting 1 while slower jobs remain active "
            "(default: 2; 0 disables)."
        ),
    )
    args = parser.parse_args(argv)

    if args.interval <= 0:
        raise ValueError("interval must be positive")
    if args.rerun_grace_seconds < 0:
        raise ValueError("rerun-grace-seconds must be non-negative")
    if args.fetch_grace_seconds < 0:
        raise ValueError("fetch-grace-seconds must be non-negative")
    if args.fast_red_polls < 0:
        raise ValueError("fast-red-polls must be non-negative")

    deadline_seconds = SLOWEST_REQUIRED_CHECK_MINUTES * 60
    adaptive_deadline = _max_polls is None and bool(args.adaptive)
    max_polls = (
        _max_polls
        if _max_polls is not None
        else (10000 if adaptive_deadline else default_max_polls(args.interval))
    )
    pr_number = str(args.pr)
    repo = str(args.repo or "").strip()
    if repo:
        parts = repo.split("/")
        if (
            len(parts) != 2
            or any(seg in {".", ".."} or re.fullmatch(r"[A-Za-z0-9._][A-Za-z0-9._-]*", seg) is None for seg in parts)
        ):
            raise ValueError(f"invalid --repo {repo!r}; expected OWNER/REPO")
    start_mono = time.monotonic()
    elapsed_sleep = 0.0
    seen_sha: str | None = None
    last_nonempty_sha: str | None = None
    was_green = False
    settled_red_polls = 0
    terminal_red_polls = 0
    fetch_retry_elapsed = 0
    fetch_retry_attempt = 0
    sleep_fn = _sleep or time.sleep
    wake_path = Path(args.wake_file) if args.wake_file else None
    seen_wake = wake_file_token(wake_path)
    mode = "adaptive" if args.adaptive else "static"
    rerun_ids = [str(rid).strip() for rid in (args.after_rerun or []) if str(rid).strip()]
    rerun_seen_active: dict[str, bool] = {rid: False for rid in rerun_ids}
    waited_after_rerun_seconds = 0

    for _poll in range(1, max_polls + 1):
        # Check merge status first when --until-merged is set
        if args.until_merged and _is_merged(pr_number, repo=repo):
            return 0

        head_sha = _fetch_head_sha(pr_number, repo=repo)
        if head_sha != seen_sha:
            settled_red_polls = 0
            terminal_red_polls = 0
        if head_sha and head_sha != last_nonempty_sha:
            last_nonempty_sha = head_sha
            fetch_retry_elapsed = 0
            fetch_retry_attempt = 0
        checks = _fetch_checks(pr_number, repo=repo)

        # Retry transient gh fetch errors/timeouts and initial empty check lists within grace.
        if checks is None or checks == []:
            reason_tag = "" if checks is None else " reason=empty_checks"
            if _poll < max_polls and fetch_retry_elapsed < args.fetch_grace_seconds:
                delay = min(
                    FETCH_RETRY_BACKOFF_SECONDS[min(fetch_retry_attempt, len(FETCH_RETRY_BACKOFF_SECONDS) - 1)],
                    args.fetch_grace_seconds - fetch_retry_elapsed,
                )
                fetch_retry_attempt += 1
                fetch_retry_elapsed += delay
                seen_sha = head_sha
                print(
                    f"FETCH_RETRY pr={pr_number} head={head_sha}{reason_tag} attempt={fetch_retry_attempt} wait={delay}s",
                    file=sys.stderr,
                )
                if adaptive_deadline:
                    rem = deadline_seconds - max(time.monotonic() - start_mono, elapsed_sleep)
                    if rem <= 0:
                        if checks is None:
                            print(f"FETCH_FAIL pr={pr_number} head={head_sha}", file=sys.stderr)
                            return 1
                        break
                    delay = min(delay, rem)
                sleep_fn(delay)
                elapsed_sleep += delay
                if adaptive_deadline and max(time.monotonic() - start_mono, elapsed_sleep) >= deadline_seconds:
                    if checks is None:
                        print(f"FETCH_FAIL pr={pr_number} head={head_sha}", file=sys.stderr)
                        return 1
                    break
                continue
            if checks is None:
                print(f"FETCH_FAIL pr={pr_number} head={head_sha}", file=sys.stderr)
                return 1

        if checks:
            fetch_retry_elapsed = 0
            fetch_retry_attempt = 0

        classification = classify_checks(checks)

        is_green = classification == ("GREEN",)
        is_red = classification == ("RED",)

        # Adopt the head SHA from every poll and classify its checks.
        seen_sha = head_sha

        phase = check_phase(checks)
        rerun_waiting = False
        if rerun_ids:
            rerun_waiting, rerun_phase, rerun_failed = _evaluate_rerun_gate(
                rerun_ids,
                rerun_seen_active,
                waited_after_rerun_seconds,
                args.rerun_grace_seconds,
                head_sha=head_sha,
                repo=repo,
            )
            if rerun_failed:
                print(
                    f"RED head={head_sha} pr={pr_number} rerun_failed=true",
                    file=sys.stderr,
                )
                return 1
            if rerun_waiting:
                is_green = False
                if rerun_phase == "in_progress" or phase == "idle":
                    phase = rerun_phase or phase
        if is_green:
            settled_red_polls = 0
            terminal_red_polls = 0
            if head_sha is None:
                is_green = False
                phase = "queued"
            else:
                active_runs = _fetch_active_runs_for_sha(head_sha, repo=repo)
                if active_runs:
                    is_green = False
                    statuses = {str(r.get("status") or "").strip().casefold() for r in active_runs}
                    phase = "in_progress" if "in_progress" in statuses else "queued"
        elif is_red and not rerun_waiting and not args.until_merged:
            if args.fail_fast:
                print(
                    f"RED head={head_sha} pr={pr_number} fail_fast=true",
                    file=sys.stderr,
                )
                return 1
            terminal_failure = _has_terminal_failure(checks)
            active_pending = phase != "idle"
            if phase == "idle" and head_sha is not None:
                active_runs = _fetch_active_runs_for_sha(head_sha, repo=repo)
                if active_runs:
                    settled_red_polls = 0
                    active_pending = True
                    statuses = {str(r.get("status") or "").strip().casefold() for r in active_runs}
                    phase = "in_progress" if "in_progress" in statuses else "queued"
                else:
                    settled_red_polls += 1
                    if settled_red_polls >= 2:
                        print(
                            f"RED head={head_sha} pr={pr_number} settled=true",
                            file=sys.stderr,
                        )
                        return 1
            else:
                settled_red_polls = 0
            if args.fast_red_polls > 0 and head_sha is not None and terminal_failure and (active_pending or args.fast_red_polls == 1):
                terminal_red_polls += 1
                if terminal_red_polls >= args.fast_red_polls:
                    print(
                        f"RED head={head_sha} pr={pr_number} fast_red=true",
                        file=sys.stderr,
                    )
                    return 1
            else:
                terminal_red_polls = 0
        else:
            settled_red_polls = 0
            terminal_red_polls = 0

        token = wake_file_token(wake_path)
        wake_ready = token is not None and token != seen_wake
        seen_wake = token
        seconds, mode = wait_policy(
            phase=phase,
            adaptive=args.adaptive,
            static_interval=args.interval,
            wake_ready=wake_ready,
        )

        if is_green:
            if not was_green and args.digest:
                print(
                    f"GREEN head={head_sha} pr={pr_number} mode={mode} interval={seconds}"
                )
            was_green = True
            if args.until_merged:
                if adaptive_deadline:
                    rem = deadline_seconds - max(time.monotonic() - start_mono, elapsed_sleep)
                    if rem <= 0:
                        break
                    seconds = min(seconds, rem)
                sleep_fn(seconds)
                elapsed_sleep += seconds
                if adaptive_deadline and max(time.monotonic() - start_mono, elapsed_sleep) >= deadline_seconds:
                    break
                continue
            return 0
        else:
            was_green = False

        if adaptive_deadline:
            rem = deadline_seconds - max(time.monotonic() - start_mono, elapsed_sleep)
            if rem <= 0:
                break
            seconds = min(seconds, rem)
        sleep_fn(seconds)
        elapsed_sleep += seconds
        if rerun_waiting:
            waited_after_rerun_seconds += seconds
        if adaptive_deadline and max(time.monotonic() - start_mono, elapsed_sleep) >= deadline_seconds:
            break

    # Exhausted polls without going green
    if args.until_merged:
        print(f"TIMEOUT pr={pr_number} not merged mode={mode}", file=sys.stderr)
        print(json.dumps(STRUCTURED_FAILURE))
        return 1
    print(f"TIMEOUT pr={pr_number} checks red/pending mode={mode}", file=sys.stderr)
    print(json.dumps(STRUCTURED_FAILURE))
    return 1

if __name__ == "__main__":
    sys.exit(main())
