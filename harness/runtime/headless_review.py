"""Headless review wait. Does not spawn a model.
In headless mode the review step is a blocking wait whose timeout is the tier
budget. Interactive review stays background. A reviewer that exceeds the budget
is recorded timed-out, and that verdict is not a pass.
"""
from __future__ import annotations
import os
BUDGET_SECONDS = {"small": 300, "normal": 600, "high-risk": 1200}
WAIT_COMMAND = "get_command_or_subagent_output"
def is_headless(env: dict | None = None, argv: list[str] | None = None) -> bool:
    """True for CHAOS_ENGINE_HEADLESS=1 or a grok ``-p`` argv. No TTY guess."""
    source = os.environ if env is None else env
    flag = str(source.get("CHAOS_ENGINE_HEADLESS") or "").strip().casefold()
    if flag in {"1", "true", "yes", "on"}:
        return True
    if argv and ("-p" in argv or "--prompt" in argv):
        return True
    return False
def budget_seconds(tier: str) -> int:
    return BUDGET_SECONDS.get(str(tier or "normal"), BUDGET_SECONDS["normal"])
def review_step(tier: str, *, env: dict | None = None, argv: list[str] | None = None) -> dict:
    """Blocking wait at the tier budget when headless. Otherwise background."""
    seconds = budget_seconds(tier)
    if is_headless(env, argv):
        return {"mode": "blocking", "timeout": seconds, "wait": WAIT_COMMAND}
    return {"mode": "background", "timeout": None, "wait": None}
def stop_if_over_budget(reviewer: dict, elapsed: float) -> dict:
    """Copy a running reviewer to verdict timed-out when elapsed exceeds the budget."""
    recorded = dict(reviewer or {})
    if str(recorded.get("status") or "running") != "running":
        return recorded
    if float(elapsed) > float(budget_seconds(str(recorded.get("tier") or "normal"))):
        recorded["status"] = "stopped"
        recorded["verdict"] = "timed-out"
        recorded["stopped_for"] = "budget"
    return recorded
def pre_done_findings(obs: dict) -> list[str]:
    """Deny turn end while a harness reviewer is running. timed-out is not passed."""
    if not isinstance(obs, dict):
        return []
    reviewer = obs.get("harness_reviewer")
    if not isinstance(reviewer, dict) or not reviewer.get("harness_started"):
        return []
    status = str(reviewer.get("status") or "")
    verdict = str(reviewer.get("verdict") or "")
    if status == "running":
        tier = str(reviewer.get("tier") or obs.get("tier") or "normal")
        timeout = budget_seconds(tier)
        return [
            "reviewer still running; wait with get_command_or_subagent_output "
            f"before ending the turn (timeout {timeout}s)"
        ]
    if verdict == "timed-out" or status == "timed-out":
        return ["reviewer timed-out is not passed"]
    return []
def hermetic_subreviewer_cli_args(host: str) -> list[str]:
    """Return read-only, no-tool CLI flags for sub-reviewers run inside an empty TemporaryDirectory."""
    h = str(host or "").strip().casefold()
    if h == "claude":
        return ["--setting-sources", "", "--tools", "", "--strict-mcp-config"]
    if h == "codex":
        return ["--ephemeral", "--sandbox", "read-only"]
    return ["--sandbox", "read-only"]
