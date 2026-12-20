#!/usr/bin/env python3
"""ChaosEngine delegate runner – worktree handoff, agent execution, scope check, acceptance tests, review gate, fallback ladder.

Stdlib only. Never installs OpenCode/runtimes, never starts servers, never writes
durable OpenCode or Grok configs, and never persists model/provider IDs in reports.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shlex
import signal
import subprocess  # nosec B404
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable

# Stable exit constants
EXIT_PASS = 0
EXIT_RUNTIME_DOWN = 10
EXIT_TEST_FAIL = 11
EXIT_NO_CHANGE = 12
EXIT_SCOPE_VIOLATION = 13
EXIT_AGENT_TIMEOUT = 14
EXIT_QUOTA_OR_AUTH = 15

EXIT_NAMES: dict[int, str] = {
    0: "PASS",
    10: "RUNTIME_DOWN",
    11: "TEST_FAIL",
    12: "NO_CHANGE",
    13: "SCOPE_VIOLATION",
    14: "AGENT_TIMEOUT",
    15: "QUOTA_OR_AUTH",
}


def _import_dispatch():
    """Import dispatch.py by path (stdlib only, avoids relative import issues)."""
    _script_dir = Path(__file__).resolve().parent
    _dispatch_path = _script_dir / "dispatch.py"
    spec = importlib.util.spec_from_file_location("ce_dispatch_helper", _dispatch_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {_dispatch_path}")
    mod = importlib.util.module_from_spec(spec)
    _had = spec.name in sys.modules
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        if _had:
            sys.modules[spec.name] = _prev
        else:
            sys.modules.pop(spec.name, None)
        raise
    return mod


def _run_configured_shell_check(command: str, *, cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
    """User-configured acceptance command. Shell syntax stays in this helper."""
    needs_shell = any(token in command for token in ("|", "&&", ";", ">", "<", "`"))
    if needs_shell:
        return subprocess.run(  # nosec B602 - configured acceptance command
            command,
            cwd=str(cwd),
            shell=True,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    argv = shlex.split(command, posix=(os.name != "nt"))
    return subprocess.run(
        argv,
        cwd=str(cwd),
        shell=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


# ---------------------------------------------------------------------------
# REQ-4 Worktree handoff
# ---------------------------------------------------------------------------

def prepare_worktree(
    repo_root: Path,
    *,
    base_ref: str = "HEAD",
    worktree_dir: Path | None = None,
) -> Path:
    """Create a detached git worktree for the delegate agent (REQ-4)."""
    repo_root = Path(repo_root).resolve()
    if worktree_dir is None:
        worktree_dir = Path(tempfile.mkdtemp(prefix="ce-worktree-", dir=repo_root))
    else:
        worktree_dir = Path(worktree_dir)
    subprocess.run(
        ["git", "-C", str(repo_root), "worktree", "add", "--detach", str(worktree_dir), base_ref],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return worktree_dir


def cleanup_worktree(repo_root: Path, worktree_dir: Path) -> None:
    """Remove a delegate worktree cleanly (REQ-4)."""
    repo_root = Path(repo_root).resolve()
    worktree_dir = Path(worktree_dir)
    try:
        subprocess.run(
            ["git", "-C", str(repo_root), "worktree", "remove", str(worktree_dir), "--force"],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        pass
    if worktree_dir.exists():
        import shutil
        shutil.rmtree(worktree_dir, ignore_errors=True)


def stage_brief(
    worktree_dir: Path,
    brief_text: str,
    filename: str = ".ce-brief.md",
) -> Path:
    """Write the bounded brief inside the worktree (REQ-4)."""
    path = Path(worktree_dir) / filename
    path.write_text(brief_text, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# REQ-9 Error classification
# ---------------------------------------------------------------------------

_SECRET_PATTERNS = [
    r"(?:sk-[a-zA-Z0-9]{20,})",
    r"(?:ghp_[a-zA-Z0-9]{36})",
    r"(?:Bearer\s+[a-zA-Z0-9\-._~+/]+=*)",
]


def _scrub_secrets(text: str) -> str:
    import re
    for pat in _SECRET_PATTERNS:
        text = re.sub(pat, "[REDACTED]", text)
    return text


def classify_cloud_error(
    status_code: int,
    body: str,
    *,
    retry_after: float | None = None,
) -> dict[str, object]:
    """Classify a cloud API error and return action metadata (REQ-9).

    Scrubs any secret patterns from the body before returning.
    """
    body = _scrub_secrets(body)
    if status_code == 429:
        lower_body = body.lower()
        if "quota" in lower_body or "daily" in lower_body or "rate limit" in lower_body and "rpd" in lower_body:
            return {"error_class": "quota-daily", "retry": False, "status_code": status_code, "message": body}
        if "resource_exhausted" in lower_body or "rolling" in lower_body:
            return {"error_class": "spend-rate", "retry": True, "retry_after": retry_after, "status_code": status_code, "message": body}
        return {"error_class": "rate-limit", "retry": True, "retry_after": retry_after, "status_code": status_code, "message": body}
    if status_code == 403:
        lower_body = body.lower()
        if "spend" in lower_body or "cap" in lower_body or "limit" in lower_body:
            return {"error_class": "spend-cap", "retry": False, "status_code": status_code, "message": body}
    if status_code == 503:
        return {"error_class": "capacity", "retry": True, "status_code": status_code, "message": body}
    if status_code in (401, 403):
        return {"error_class": "auth", "retry": False, "status_code": status_code, "message": body}
    return {"error_class": "unknown", "retry": True, "status_code": status_code, "message": body}


# ---------------------------------------------------------------------------
# REQ-8 Fallback ladder
# ---------------------------------------------------------------------------

def next_fallback_action(
    *,
    writer_mode: str,
    exit_code: int,
    local_attempts: int = 0,
    cloud_attempts: int = 0,
    error_class: str | None = None,
    cloud_authorized: bool = True,
) -> dict[str, object]:
    """Compute the next fallback action (REQ-8)."""
    if writer_mode == "local":
        if exit_code == EXIT_RUNTIME_DOWN:
            return {"action": "escalate_cloud", "skip_local_retry": True}
        if local_attempts < 2:
            return {"action": "retry_local", "skip_local_retry": False}
        if cloud_authorized:
            return {"action": "escalate_cloud", "skip_local_retry": True}
        return {"action": "orchestrator_takeover", "retry": False}

    # cloud mode
    if error_class in ("spend-cap", "quota-daily", "auth") or cloud_attempts >= 1:
        return {"action": "orchestrator_takeover", "retry": False}
    if error_class in ("rate-limit", "capacity") and cloud_attempts < 1:
        return {"action": "retry_cloud", "retry": True}
    return {"action": "orchestrator_takeover", "retry": False}


# ---------------------------------------------------------------------------
# REQ-6 Review gate
# ---------------------------------------------------------------------------

def record_review_receipt(
    report_dir: Path,
    *,
    approved: bool,
    reviewer: str,
    notes: str = "",
) -> Path:
    """Write a review-receipt.json (REQ-6)."""
    report_dir = Path(report_dir)
    receipt_path = report_dir / "review-receipt.json"
    receipt = {
        "approved": approved,
        "reviewer": reviewer,
        "notes": notes,
        "timestamp": time.time(),
    }
    report_dir.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt_path


def apply_reviewed_diff(repo_root: Path, report_dir: Path) -> dict[str, object]:
    """Apply diff.patch only after verifying review-receipt.json exists with approved=True (REQ-6)."""
    report_dir = Path(report_dir)
    receipt_path = report_dir / "review-receipt.json"
    if not receipt_path.exists():
        raise RuntimeError("apply_reviewed_diff refused: no review-receipt.json found")
    receipt_text = receipt_path.read_text(encoding="utf-8")
    receipt = json.loads(receipt_text)
    if not receipt.get("approved"):
        raise ValueError("apply_reviewed_diff refused: review-receipt.json approved is not True")
    diff_path = report_dir / "diff.patch"
    if not diff_path.exists():
        raise RuntimeError(f"apply_reviewed_diff refused: no diff.patch in {report_dir}")
    repo_root = Path(repo_root).resolve()
    result = subprocess.run(
        ["git", "apply", str(diff_path)],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        return {"applied": False, "error": result.stderr.strip()}
    return {"applied": True}


# ---------------------------------------------------------------------------
# REQ-5 & REQ-7 run_delegate + CLI
# ---------------------------------------------------------------------------

def _loopback_ready(url: str) -> bool:
    """Check if a loopback runtime is ready via /v1/models or /health."""
    from urllib.request import urlopen
    from urllib.error import URLError
    for endpoint in [url.rstrip("/") + "/v1/models", url.rstrip("/") + "/health"]:
        try:
            resp = urlopen(endpoint, timeout=3)
            if resp.status == 200:
                return True
        except (URLError, OSError, Exception):
            pass
    return False


def _strip_sensitive(report: dict[str, object]) -> dict[str, object]:
    """Strip model/provider IDs from report keys and values."""
    sensitive_keys = {"model", "provider_id", "model_id", "provider"}
    cleaned = {}
    for k, v in report.items():
        if k.lower() in sensitive_keys:
            continue
        if isinstance(v, dict):
            cleaned[k] = {sk: sv for sk, sv in v.items() if sk.lower() not in sensitive_keys}
        elif isinstance(v, str) and any(pat in v.lower() for pat in ["sk-", "ghp_", "bearer"]):
            cleaned[k] = "[REDACTED]"
        else:
            cleaned[k] = v
    return cleaned


def run_delegate(
    *,
    repo_root: Path,
    brief_text: str,
    writer_mode: str = "local",
    model_spec: str | None = None,
    prompt: str,
    workdir: str | None = None,
    agent_timeout: float = 300.0,
    kill_grace: float = 30.0,
    acceptance_cmd: str | None = None,
    acceptance_timeout: float = 60.0,
    allowed_files: list[str] | None = None,
    report_dir: Path | None = None,
    agent_runner: Callable[[Path], int] | None = None,
    custom_command: list[str] | None = None,
    loopback_url: str | None = None,
    auto: bool = False,
    pure: bool = True,
    variant: str | None = "high",
) -> dict[str, object]:
    """Run a delegate agent in an isolated worktree and produce report.json (REQ-5 & REQ-7).

    Returns a dict with result, exit_code, changed_files, scope_violations, etc.
    """
    repo_root = Path(repo_root).resolve()
    if report_dir is None:
        report_dir = Path(tempfile.mkdtemp(prefix="ce-report-"))
    report_dir.mkdir(parents=True, exist_ok=True)

    base_ref = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        timeout=10,
    ).stdout.strip()

    worktree_dir = prepare_worktree(repo_root, base_ref=base_ref)
    stage_brief(worktree_dir, brief_text)

    changed_files: list[str] = []
    scope_violations: list[str] = []
    result_name = "PASS"
    exit_code = EXIT_PASS
    agent_exit = None
    acceptance_exit = None
    error_class: str | None = None
    elapsed_seconds = 0.0
    retries = 0
    fallbacks = 0

    try:
        # Check target path readiness
        if writer_mode == "local":
            if loopback_url and not _loopback_ready(loopback_url):
                result_name = "RUNTIME_DOWN"
                exit_code = EXIT_RUNTIME_DOWN
                elapsed_seconds = time.time() - (time.time() - 0.001)
                report = {
                    "schema": "ce-delegate-report.v1",
                    "result": result_name,
                    "exit_code": exit_code,
                    "changed_files": [],
                    "scope_violations": [],
                    "agent_exit": agent_exit,
                    "acceptance_exit": acceptance_exit,
                    "elapsed_seconds": elapsed_seconds,
                    "retries": retries,
                    "fallbacks": fallbacks,
                    "error_class": error_class,
                    "usage": {},
                    "reviewed": False,
                }
                _write_report(report_dir, report)
                cleanup_worktree(repo_root, worktree_dir)
                return _strip_sensitive(report)

        start_time = time.time()

        # Run the agent
        if agent_runner is not None:
            # Wrap agent_runner in a subprocess so timeout works properly.
            import threading
            _agent_result: list[int] = []
            _agent_err: list[Exception] = []

            def _run():
                try:
                    _agent_result.append(agent_runner(worktree_dir))
                except Exception as exc:
                    _agent_err.append(exc)

            _t = threading.Thread(target=_run)
            _t.start()
            _t.join(timeout=float(agent_timeout))
            if _t.is_alive():
                # Thread is still running – treat as timeout.
                raise subprocess.TimeoutExpired(cmd="agent_runner", timeout=int(agent_timeout))
            if _agent_err:
                raise _agent_err[0]
            agent_exit = _agent_result[0] if _agent_result else 0
        elif custom_command is not None:
            proc = subprocess.run(
                custom_command,
                cwd=str(worktree_dir),
                capture_output=True,
                text=True,
                timeout=int(agent_timeout),
                env={**os.environ},
            )
            agent_exit = proc.returncode
        else:
            _dispatch_mod = _import_dispatch()
            if writer_mode == "cloud" and model_spec:
                argv = _dispatch_mod.cloud_opencode_argv(
                    model_spec, prompt=prompt, workdir=str(worktree_dir), auto=auto, pure=pure, variant=variant
                )
            else:
                chosen = {"opencode_model": model_spec or "local/example"}
                argv = _dispatch_mod.opencode_argv(chosen, prompt=prompt, workdir=str(worktree_dir), auto=auto, pure=pure, variant=variant)

            proc = subprocess.run(
                argv,
                cwd=str(worktree_dir),
                capture_output=True,
                text=True,
                timeout=int(agent_timeout),
                env={**os.environ},
            )
            agent_exit = proc.returncode

        elapsed_seconds = time.time() - start_time

    except subprocess.TimeoutExpired:
        # Kill process group (proc may not exist for agent_runner paths)
        elapsed_seconds = time.time() - start_time
        try:
            if 'proc' in locals():
                proc.kill()
                proc.wait(timeout=int(kill_grace))
        except (ProcessLookupError, OSError):
            pass
        result_name = "AGENT_TIMEOUT"
        exit_code = EXIT_AGENT_TIMEOUT
        error_class = "timeout"
        _write_diff_and_report(
            report_dir, repo_root, base_ref, worktree_dir,
            result_name, exit_code, agent_exit, acceptance_exit,
            elapsed_seconds, retries, fallbacks, error_class,
        )
        cleanup_worktree(repo_root, worktree_dir)
        return _strip_sensitive(_read_report(report_dir))

    # Collect changed files
    _INFRA_FILES = {".ce-brief.md"}
    try:
        diff_result = subprocess.run(
            ["git", "-C", str(worktree_dir), "diff", "--name-only", "HEAD"],
            capture_output=True, text=True, timeout=10,
        )
        changed_files = [f for f in diff_result.stdout.strip().split("\n") if f and f not in _INFRA_FILES]

        untracked = subprocess.run(
            ["git", "-C", str(worktree_dir), "ls-files", "--others", "--exclude-standard"],
            capture_output=True, text=True, timeout=10,
        )
        for uf in untracked.stdout.strip().split("\n"):
            uf = uf.strip()
            if uf and uf not in changed_files and uf not in _INFRA_FILES:
                changed_files.append(uf)
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
        pass

    # Generate diff.patch
    _generate_diff(worktree_dir, repo_root, base_ref, report_dir)

    # Scope check – allowed_files are relative paths inside the repo tree.
    # In a worktree, changed_files are already relative to the worktree root,
    # so we just check whether each path starts with one of the allowed prefixes.
    if allowed_files and changed_files:
        for cf in changed_files:
            cf_path = Path(cf)  # relative path inside worktree/repo
            matched = any(
                cf == af or cf.startswith(af + "/") or af == cf.rstrip("/")
                for af in allowed_files
            )
            if not matched:
                scope_violations.append(cf)

    if scope_violations:
        result_name = "SCOPE_VIOLATION"
        exit_code = EXIT_SCOPE_VIOLATION
    elif not changed_files:
        result_name = "NO_CHANGE"
        exit_code = EXIT_NO_CHANGE
    else:
        result_name = "PASS"
        exit_code = EXIT_PASS

    # Acceptance check
    if acceptance_cmd and exit_code == EXIT_PASS:
        try:
            acc_proc = _run_configured_shell_check(
                acceptance_cmd,
                cwd=worktree_dir,
                timeout=int(acceptance_timeout),
            )
            acceptance_exit = acc_proc.returncode
            if acceptance_exit != 0:
                result_name = "TEST_FAIL"
                exit_code = EXIT_TEST_FAIL
        except (subprocess.TimeoutExpired, OSError, ValueError):
            acceptance_exit = -1
            result_name = "TEST_FAIL"
            exit_code = EXIT_TEST_FAIL

    report = {
        "schema": "ce-delegate-report.v1",
        "result": result_name,
        "exit_code": exit_code,
        "changed_files": changed_files,
        "scope_violations": scope_violations,
        "agent_exit": agent_exit,
        "acceptance_exit": acceptance_exit,
        "elapsed_seconds": elapsed_seconds,
        "retries": retries,
        "fallbacks": fallbacks,
        "error_class": error_class,
        "usage": {},
        "reviewed": False,
    }
    _write_report(report_dir, report)
    cleanup_worktree(repo_root, worktree_dir)
    return _strip_sensitive(report)


def _write_report(report_dir: Path, report: dict[str, object]) -> None:
    path = Path(report_dir) / "report.json"
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def _read_report(report_dir: Path) -> dict[str, object]:
    path = Path(report_dir) / "report.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _write_diff_and_report(
    report_dir: Path, repo_root: Path, base_ref: str, worktree_dir: Path,
    result_name: str, exit_code: int, agent_exit: int | None, acceptance_exit: int | None,
    elapsed_seconds: float, retries: int, fallbacks: int, error_class: str | None,
) -> None:
    _generate_diff(worktree_dir, repo_root, base_ref, report_dir)
    report = {
        "schema": "ce-delegate-report.v1",
        "result": result_name,
        "exit_code": exit_code,
        "changed_files": [],
        "scope_violations": [],
        "agent_exit": agent_exit,
        "acceptance_exit": acceptance_exit,
        "elapsed_seconds": elapsed_seconds,
        "retries": retries,
        "fallbacks": fallbacks,
        "error_class": error_class,
        "usage": {},
        "reviewed": False,
    }
    _write_report(report_dir, report)


def _generate_diff(worktree_dir: Path, repo_root: Path, base_ref: str, report_dir: Path) -> None:
    diff_path = Path(report_dir) / "diff.patch"
    try:
        result = subprocess.run(
            ["git", "-C", str(worktree_dir), "diff", "HEAD"],
            capture_output=True, text=True, timeout=10,
        )
        # Also include untracked files
        untracked = subprocess.run(
            ["git", "-C", str(worktree_dir), "ls-files", "--others", "--exclude-standard"],
            capture_output=True, text=True, timeout=10,
        )
        diff_content = result.stdout
        for uf in untracked.stdout.strip().split("\n"):
            uf = uf.strip()
            if uf:
                uf_path = Path(worktree_dir) / uf
                if uf_path.exists():
                    diff_content += f"\n--- /dev/null\n+++ b/{uf}\n"
                    content = uf_path.read_text(encoding="utf-8", errors="replace")
                    for i, line in enumerate(content.split("\n")):
                        diff_content += f"+{line}\n"
        diff_path.write_text(diff_content, encoding="utf-8")
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError, OSError):
        diff_path.write_text("", encoding="utf-8")


# ---------------------------------------------------------------------------
# REQ-10 Sibling Gemini CLI helper
# ---------------------------------------------------------------------------

def build_gemini_headless_invocation(
    prompt: str,
    *,
    model: str,
    workdir: str | Path,
) -> tuple[list[str], dict[str, str]]:
    """Build a Gemini CLI headless invocation argv + env updates (REQ-10).

    Raises ValueError if model is blank or 'auto' or 'default'.
    """
    if not model or model.lower() in ("", "auto", "default"):
        raise ValueError(f"model must be pinned, not {model!r}")
    workdir_str = str(workdir)
    argv = ["gemini", "--model", model, "--yolo", "-p", prompt]
    env_updates: dict[str, str] = {"GEMINI_CLI_TRUST_WORKSPACE": "1"}
    return argv, env_updates


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    import argparse as _argparse
    parser = _argparse.ArgumentParser(description="ChaosEngine delegate runner")
    parser.add_argument("--mode", choices=["local", "cloud"], default="local", help="writer mode")
    parser.add_argument("--model-spec", default=None, help="provider/model for cloud mode")
    parser.add_argument("--prompt", required=True, help="agent prompt")
    parser.add_argument("--repo-root", default=str(Path.cwd()), help="git repo root")
    parser.add_argument("--workdir", default=None, help="workdir override")
    parser.add_argument("--agent-timeout", type=float, default=300.0, help="wall-clock timeout")
    parser.add_argument("--kill-grace", type=float, default=30.0, help="graceful kill period")
    parser.add_argument("--acceptance-cmd", default=None, help="acceptance test command")
    parser.add_argument("--acceptance-timeout", type=float, default=60.0, help="acceptance timeout")
    parser.add_argument("--allowed-files", nargs="*", default=None, help="allowed file paths for scope check")
    parser.add_argument("--report-dir", default=None, help="output directory for report.json")
    parser.add_argument("--loopback-url", default=None, help="loopback URL for readiness check")
    parser.add_argument("--auto", action="store_true", help="pass --auto to opencode")
    parser.add_argument("--no-pure", action="store_true", help="omit --pure from opencode argv")
    parser.add_argument("--variant", default="high", choices=["low", "medium", "high", "max"], help="OpenCode variant")
    args = parser.parse_args(argv)

    brief_text = ""
    report = run_delegate(
        repo_root=Path(args.repo_root),
        brief_text=brief_text,
        writer_mode=args.mode,
        model_spec=args.model_spec,
        prompt=args.prompt,
        workdir=args.workdir,
        agent_timeout=args.agent_timeout,
        kill_grace=args.kill_grace,
        acceptance_cmd=args.acceptance_cmd,
        acceptance_timeout=args.acceptance_timeout,
        allowed_files=args.allowed_files,
        report_dir=Path(args.report_dir) if args.report_dir else None,
        loopback_url=args.loopback_url,
        auto=args.auto,
        pure=not args.no_pure,
        variant=args.variant,
    )
    print(json.dumps(report, indent=2))
    return report.get("exit_code", 2)


if __name__ == "__main__":
    raise SystemExit(main())
