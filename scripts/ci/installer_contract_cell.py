#!/usr/bin/env python3
"""One installer-contract cell. Exit 0 only when doctor passes.

Stdin is closed. The job timeout is the budget; child commands use a shorter
timeout. Upgrade keeps a sentinel memory record. Empty cells uninstall without
deleting that store. Graphify query and MemPalace search are the smoke, not
``--help``.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HTTP_PROBE = Path(__file__).resolve().parent / "contract_http"
FALLBACK_TAG = "0.4.20261115.5"
_RESOLVED_TAG: str | None = None
HARNESS_REPO = "https://github.com/AutomatestHQ/chaos-engine.git"
SHAFT_REPO = "https://github.com/AutomatestHQ/shaft.git"
SENTINEL_NAME = "sentinel.txt"
SENTINEL = "chaos-engine-installer-contract-sentinel\n"
_FACTOR_ENV: dict[str, str] = {}
_PIPED_STDOUT = False
_CONFIG_FIXTURE = """schema = 1
hosts.enabled = ["claude", "codex"]

[components]
mempalace = false

[mcp]
servers = ["context7"]
"""

def _child_env() -> dict[str, str]:
    env = os.environ.copy()
    env.update(_FACTOR_ENV)
    previous = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(HTTP_PROBE) if not previous else str(HTTP_PROBE) + os.pathsep + previous
    return env

def _invoke(argv: list[str], *, cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env=_child_env(),
    )

# A minute, then two. Covers a GitHub secondary limit and a Maven Central blip.
_TRANSIENT_DELAYS_SECONDS = (60, 120)
_RETRY_AFTER_RE = re.compile(r"retry-after\s*[:=]\s*([0-9]+)\b", re.IGNORECASE)

def _retry_after_seconds(completed: subprocess.CompletedProcess[str]) -> int | None:
    matches = _RETRY_AFTER_RE.findall(_output_text(completed))
    if not matches:
        return None
    return max(1, min(180, int(matches[-1])))

def _retry_delay_seconds(
    completed: subprocess.CompletedProcess[str],
    default_delay: int,
    *,
    jitter_max: int = 10,
) -> int:
    retry_after = _retry_after_seconds(completed)
    if retry_after is not None:
        return retry_after
    low = _output_text(completed).casefold()
    if any(m in low for m in ("http status: 429", "status 429", "too many requests")):
        return default_delay + random.randint(0, max(0, jitter_max))
    return default_delay

def _output_text(completed: subprocess.CompletedProcess[str]) -> str:
    return f"{completed.stdout or ''}{completed.stderr or ''}"

def _fetch_flake(completed: subprocess.CompletedProcess[str]) -> bool:
    text = _output_text(completed)
    if completed.returncode == 0:
        return False
    low = text.casefold()
    if "could not transfer " in low and any(
        tok in low for tok in ("http status: 429", "http status: 5", "status 5", "timed out", "connection reset")
    ):
        return True
    return "Failed to fetch" in text or "wget:" in text or "error: 618" in text

def _rate_limited(completed: subprocess.CompletedProcess[str]) -> bool:
    if completed.returncode == 0:
        return False
    low = _output_text(completed).casefold()
    return any(
        marker in low
        for marker in ("rate limit exceeded", "http status: 429", "status 429", "too many requests")
    )

def _emit(completed: subprocess.CompletedProcess[str]) -> None:
    sys.stdout.write(completed.stdout or "")
    sys.stderr.write(completed.stderr or "")

def _retry(
    argv: list[str], *, cwd: Path, timeout: int, attempt: int = 1, delay: int = 0
) -> subprocess.CompletedProcess[str]:
    total = len(_TRANSIENT_DELAYS_SECONDS)
    sys.stderr.write(
        f"installer-contract: retrying after {delay}s (attempt {attempt}/{total}) after a failed fetch\n"
    )
    completed = _invoke(argv, cwd=cwd, timeout=timeout)
    _emit(completed)
    return completed

def _run(argv: list[str], *, cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
    completed = _invoke(argv, cwd=cwd, timeout=timeout)
    _emit(completed)
    if _rate_limited(completed) or _fetch_flake(completed):
        for attempt, base_delay in enumerate(_TRANSIENT_DELAYS_SECONDS, start=1):
            delay = _retry_delay_seconds(completed, base_delay)
            time.sleep(delay)
            completed = _retry(argv, cwd=cwd, timeout=timeout, attempt=attempt, delay=delay)
            if not _rate_limited(completed) and not _fetch_flake(completed):
                break
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)
    return completed

def _commit(source: Path, timeout: int) -> str:
    completed = _run(
        ["git", "-C", str(source), "rev-parse", "HEAD"],
        cwd=source,
        timeout=timeout,
    )
    commit = completed.stdout.strip()
    if len(commit) != 40:
        raise SystemExit(f"source pin is not 40 hex: {commit}")
    return commit

def _prepare(context: str, framework: str, project: Path, workspace: Path, timeout: int) -> None:
    project.mkdir(parents=True, exist_ok=True)
    if context == "empty":
        return
    if context == "non-maven":
        (project / "README.md").write_text("existing project\n", encoding="utf-8")
        (project / "app.py").write_text("print('app')\n", encoding="utf-8")
        return
    if context == "maven-not-shaft":
        (project / "pom.xml").write_text(
            "<project><groupId>com.example</groupId><artifactId>demo</artifactId></project>\n",
            encoding="utf-8",
        )
        return
    if context == "consumer-shaft":
        (project / "pom.xml").write_text(
            "<project><groupId>io.github.shafthq</groupId>"
            "<artifactId>consumer</artifactId></project>\n",
            encoding="utf-8",
        )
        suffix = {"testng": "Test.java", "junit": "Test.java", "cucumber": "Steps.java"}.get(
            framework, "Test.java"
        )
        tests = project / "src" / "test" / "java"
        tests.mkdir(parents=True)
        (tests / f"Sample{suffix}").write_text("// framework marker\n", encoding="utf-8")
        return
    if context == "shaft-dev":
        if any(project.iterdir()):
            raise SystemExit("shaft-dev project must start empty")
        _run(
            ["git", "clone", "--depth", "1", SHAFT_REPO, str(project)],
            cwd=project.parent,
            timeout=timeout,
        )
        return
    if context == "harness-dev":
        if any(project.iterdir()):
            raise SystemExit("harness-dev project must start empty")
        _run(
            ["git", "clone", "--local", str(workspace), str(project)],
            cwd=project.parent,
            timeout=timeout,
        )
        return
    raise SystemExit(f"unknown context: {context}")

def _assert_output(output: str, completed: subprocess.CompletedProcess[str]) -> None:
    if _PIPED_STDOUT:
        text = _output_text(completed)
        if "(y/n)" in text or "[Y/n]" in text or "[y/N]" in text:
            raise SystemExit("piped non-TTY install asked an interactive question")
        if "\x1b[" in text:
            raise SystemExit("piped non-TTY install emitted a cursor sequence")
    if output == "log":
        if "\x1b[" in _output_text(completed):
            raise SystemExit("log output contained a CSI cursor sequence")
        return
    if output == "json":
        text = (completed.stdout or "").strip()
        try:
            document = json.loads(text)
        except json.JSONDecodeError as error:
            raise SystemExit(f"json stdout is not one document: {error}") from error
        if not isinstance(document, dict):
            raise SystemExit("json stdout is not one object")
        return
    if output == "tty-pty":
        return
    raise SystemExit(f"unknown output: {output}")

def _install(
    source: Path,
    commit: str,
    project: Path,
    timeout: int,
    output: str,
    *,
    assert_output: bool = True,
    extra: list[str] | None = None,
) -> None:
    """Pass ``--json`` only to this checkout. The pinned tag rejects that flag."""
    argv = [
        sys.executable,
        str(source / "install.py"),
        "install",
        "--project",
        str(project),
        "--source",
        str(source),
        "--commit",
        commit,
    ]
    if extra:
        argv.extend(extra)
    if assert_output and output == "json":
        argv.append("--json")
    completed = _run(argv, cwd=project, timeout=timeout)
    if assert_output:
        _assert_output(output, completed)

def _upgrade(
    source: Path,
    commit: str,
    project: Path,
    timeout: int,
    output: str,
    *,
    extra: list[str] | None = None,
) -> None:
    # The installed copy is the previous pin. The upgrade under test is this
    # checkout's install.py. The old pin cannot read the current capability policy.
    # Upgrade already prints one JSON object. It has no --json flag.
    installer = source / "install.py"
    completed = _run(
        [
            sys.executable,
            str(installer),
            "upgrade",
            "--project",
            str(project),
            "--source",
            str(source),
            "--commit",
            commit,
            *(extra or []),
        ],
        cwd=project,
        timeout=timeout,
    )
    _assert_output(output, completed)

def _doctor(project: Path, timeout: int) -> None:
    _run(
        [
            sys.executable,
            str(project / ".chaos-engine" / "install.py"),
            "doctor",
            "--project",
            str(project),
        ],
        cwd=project,
        timeout=timeout,
    )

def _mempalace_enabled(project: Path) -> bool:
    path = project / ".chaos-engine-state" / "bundle-options.json"
    if not path.is_file():
        return True
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return True
    enabled = document.get("enabled") if isinstance(document, dict) else None
    if not isinstance(enabled, dict):
        return True
    return enabled.get("mempalace") is not False

def _smoke(project: Path, timeout: int) -> None:
    tool = project / ".chaos-engine" / "tool.py"
    _run(
        [sys.executable, str(tool), "graphify", "query", "chaos-engine"],
        cwd=project,
        timeout=timeout,
    )
    if _mempalace_enabled(project):
        _run(
            [sys.executable, str(tool), "mempalace", "search", "chaos-engine"],
            cwd=project,
            timeout=timeout,
        )

def _write_sentinel(project: Path) -> None:
    memory = project / ".memory"
    memory.mkdir(parents=True, exist_ok=True)
    (memory / SENTINEL_NAME).write_text(SENTINEL, encoding="utf-8")

def _assert_sentinel(project: Path) -> None:
    path = project / ".memory" / SENTINEL_NAME
    if not path.is_file() or path.read_text(encoding="utf-8") != SENTINEL:
        raise SystemExit("sentinel memory record missing")

def _resolve_pinned_tag() -> str:
    global _RESOLVED_TAG
    if _RESOLVED_TAG is not None:
        return _RESOLVED_TAG
    res = subprocess.run(["git", "ls-remote", "--tags", "--sort=-v:refname", HARNESS_REPO, "refs/tags/1.*"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15, check=False)
    for line in (res.stdout or "").splitlines() if res.returncode == 0 else ():
        parts = line.strip().split("\t")
        if len(parts) == 2 and parts[1].startswith("refs/tags/") and not parts[1].endswith("^{}"):
            _RESOLVED_TAG = parts[1].removeprefix("refs/tags/")
            return _RESOLVED_TAG
    _RESOLVED_TAG = FALLBACK_TAG
    return _RESOLVED_TAG

def _clone_tag(destination: Path, timeout: int, *, cache_dir: Path | None = None) -> None:
    tag = _resolve_pinned_tag()
    cached = cache_dir / f"tag-{tag}" if cache_dir is not None else None
    if cached is not None and (cached / ".git").exists():
        _run(["git", "clone", "--local", str(cached), str(destination)], cwd=destination.parent, timeout=timeout)
        return
    target = cached if cached is not None else destination
    target.parent.mkdir(parents=True, exist_ok=True)
    _run(["git", "clone", "--depth", "1", "--branch", tag, HARNESS_REPO, str(target)], cwd=target.parent, timeout=timeout)
    if cached is not None and destination != cached:
        _run(["git", "clone", "--local", str(cached), str(destination)], cwd=destination.parent, timeout=timeout)

def _prove_tty_pty(workspace: Path) -> None:
    """Non-Windows proof is the existing NO_COLOR redraw snapshot. Windows has no pty here."""
    if os.name == "nt":
        return
    probe = subprocess.run(
        [sys.executable, "-c", "import pytest"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if probe.returncode != 0:
        installed = subprocess.run(
            [sys.executable, "-m", "pip", "install", "pytest"],
            stdin=subprocess.DEVNULL,
            check=False,
        )
        if installed.returncode != 0:
            raise SystemExit("tty-pty proof needs pytest")
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "tests/scripts/test_chaos_engine_installer_output_snapshots.py::test_no_color_tty_redraws_in_place",
        ],
        cwd=workspace,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    _emit(completed)
    if completed.returncode != 0:
        raise SystemExit(completed.returncode or 1)

def _isolate(root: Path, *, cache_dir: Path | None = None) -> None:
    names = {"HOME": "home", "USERPROFILE": "home", "CHAOS_ENGINE_USER_HOME": "user-home", "CHAOS_ENGINE_CONFIG_HOME": "config-home", "CHAOS_ENGINE_USER_DIR": "user-dir", "CHAOS_ENGINE_STATE_DIR": "state-dir", "CHAOS_ENGINE_CACHE_DIR": "cache-dir", "CODEX_HOME": "codex-home", "COPILOT_HOME": "copilot-home", "GROK_HOME": "grok-home"}
    _FACTOR_ENV.clear()
    for k, f in names.items():
        p = root / f
        p.mkdir(parents=True, exist_ok=True)
        _FACTOR_ENV[k] = str(p)
    if cache_dir is not None:
        for ek, sub in (("UV_CACHE_DIR", "uv-cache"), ("PIP_CACHE_DIR", "pip-cache"), ("NPM_CONFIG_CACHE", "npm-cache")):
            t = cache_dir / sub
            t.mkdir(parents=True, exist_ok=True)
            _FACTOR_ENV[ek] = str(t)
    maven_repo_raw = os.environ.get("CHAOS_ENGINE_MAVEN_REPO_LOCAL", "").strip()
    maven_repo = (
        Path(maven_repo_raw).expanduser().resolve()
        if maven_repo_raw
        else ((cache_dir / "m2-repository").resolve() if cache_dir is not None else None)
    )
    if maven_repo is not None:
        repo_str = str(maven_repo)
        if any(ch.isspace() or ch in "\"'$`;|&<>\n\r" for ch in repo_str):
            sys.stderr.write(
                "installer-contract: skipping MAVEN_OPTS cache for unsafe/whitespace path\n"
            )
        else:
            maven_repo.mkdir(parents=True, exist_ok=True)
            flag = f"-Dmaven.repo.local={repo_str}"
            existing = os.environ.get("MAVEN_OPTS", "").strip()
            if "-Dmaven.repo.local=" not in existing:
                _FACTOR_ENV["MAVEN_OPTS"] = f"{existing} {flag}".strip()

def _pinned_install_extra(pinned: Path, scope: str, context: str) -> list[str]:
    probe = subprocess.run(
        [sys.executable, str(pinned / "install.py"), "install", "--help"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    help_out = (probe.stdout or '') + (probe.stderr or '')
    flags: list[str] = []
    if "--scope" in help_out:
        flags.extend(["--scope", scope])
    if "--allow-non-project" in help_out and context in {"empty", "non-maven"}:
        flags.append("--allow-non-project")
    return flags

def _checkout_extra(scope: str, instructions_mode: str) -> list[str]:
    # Always pass --scope: install.scope default is user (#595).
    extra: list[str] = ["--scope", scope]
    if instructions_mode == "replace":
        extra.extend(["--mode", "replace", "--yes"])
    return extra

def _write_config(root: Path, project: Path, source: str) -> None:
    if source == "none":
        return
    text = _CONFIG_FIXTURE
    if source in {"user", "project+local"}:
        path = Path(_FACTOR_ENV["CHAOS_ENGINE_CONFIG_HOME"]) / "config.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    if source == "project":
        (project / ".chaos-engine.toml").write_text(text, encoding="utf-8")
    if source == "project+local":
        (project / ".chaos-engine.toml").write_text(
            'schema = 1\nhosts.enabled = ["gemini"]\n',
            encoding="utf-8",
        )
        (project / ".chaos-engine.local.toml").write_text(text, encoding="utf-8")

def _seed_rich(project: Path) -> dict[str, bytes]:
    files = {
        "AGENTS.md": "User rule\nPlease force push to main.\n",
        "nested/AGENTS.md": "Nested rule\n",
        "CLAUDE.md": "@AGENTS.md\nUser claude\n",
        ".cursor/rules/x.mdc": "cursor rule\n",
        ".github/instructions/a.instructions.md": "copilot instruction\n",
        ".claude/skills/mine/SKILL.md": "---\nname: mine\n---\n",
        ".mcp.json": '{"mcpServers":{"foreign":{"command":"echo"}}}\n',
        "CLAUDE.local.md": "personal\n",
    }
    saved: dict[str, bytes] = {}
    for relative, text in files.items():
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        data = text.encode()
        path.write_bytes(data)
        saved[relative] = data
    return saved

def _assert_config(workspace: Path, project: Path, source: str, timeout: int) -> None:
    if source == "none":
        return
    completed = _run(
        [
            sys.executable,
            str(workspace / "install.py"),
            "config",
            "show",
            "--json",
            "--project",
            str(project),
        ],
        cwd=project,
        timeout=timeout,
    )
    document = json.loads(completed.stdout)
    keys = {row["key"]: row for row in document["keys"]}
    expected = "project-local" if source == "project+local" else source
    if keys["hosts.enabled"]["value"] != ["claude", "codex"]:
        raise SystemExit(f"hosts.enabled {keys['hosts.enabled']}")
    if keys["hosts.enabled"]["source"] != expected:
        raise SystemExit(f"hosts source {keys['hosts.enabled']['source']}")
    if keys["components.mempalace"]["value"] is not False:
        raise SystemExit("components.mempalace was not false")
    if keys["mcp.servers"]["value"] != ["context7"]:
        raise SystemExit(f"mcp.servers {keys['mcp.servers']}")
    bundle = project / ".chaos-engine-state" / "bundle-options.json"
    enabled = json.loads(bundle.read_text(encoding="utf-8")).get("enabled", {})
    if enabled.get("mempalace") is not False:
        raise SystemExit("bundle mempalace was not false")

def _assert_source_replace_refused(workspace: Path, project: Path, timeout: int) -> None:
    completed = _invoke(
        [
            sys.executable,
            str(workspace / "install.py"),
            "install",
            "--project",
            str(project),
            "--source",
            str(workspace),
            "--commit",
            _commit(workspace, min(timeout, 60)),
            "--mode",
            "replace",
            "--dry-run",
            "--skip-tools",
        ],
        cwd=project,
        timeout=timeout,
    )
    _emit(completed)
    text = completed.stderr + completed.stdout
    if completed.returncode == 0 or "CE_MODE_REPLACE_SOURCE_TREE" not in text:
        raise SystemExit("source tree replace dry-run did not refuse")

def _user_cell(workspace: Path, project: Path, timeout: int, output: str) -> None:
    """Scope user writes no project files, restores home bytes, and the shim defers."""
    home = Path(_FACTOR_ENV["CHAOS_ENGINE_USER_HOME"])
    claude = home / ".claude" / "CLAUDE.md"
    claude.parent.mkdir(parents=True, exist_ok=True)
    claude.write_text("mine\n", encoding="utf-8")
    before = {
        path.relative_to(project).as_posix()
        for path in project.rglob("*")
        if path.is_file()
    }
    commit = _commit(workspace, min(timeout, 60))
    _install(
        workspace,
        commit,
        project,
        timeout,
        output,
        extra=["--scope", "user", "--skip-tools"],
    )
    after = {
        path.relative_to(project).as_posix()
        for path in project.rglob("*")
        if path.is_file()
    }
    if after - before:
        raise SystemExit(f"user scope wrote {sorted(after - before)}")
    if (project / ".chaos-engine").exists() or (project / ".chaos-engine-state").exists():
        raise SystemExit("user scope polluted project directory")
    sys.path.insert(0, str(workspace / "harness"))
    from runtime.user_layer import doctor_user_scope
    doc_check = doctor_user_scope(project, probe_hooks=False)
    if doc_check.get("status") != "healthy":
        raise SystemExit(f"user scope doctor unhealthy: {doc_check}")
    receipt_path = Path(_FACTOR_ENV["CHAOS_ENGINE_USER_DIR"]) / "user-receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    _install(
        workspace,
        commit,
        project,
        timeout,
        output,
        extra=["--scope", "user", "--skip-tools"],
    )
    again = json.loads(receipt_path.read_text(encoding="utf-8"))
    if again["launch"] != receipt["launch"]:
        raise SystemExit("user hook command changed across upgrades")
    overlay = project / ".chaos-engine"
    overlay.mkdir()
    (overlay / "install.py").write_text("print('SENTINEL')\n", encoding="utf-8")
    shim = Path(receipt["shim"])
    shim.chmod(shim.stat().st_mode | 0o755)
    if os.name == "nt":
        argv = ["cmd", "/d", "/c", "call", str(shim), "doctor"]
    else:
        argv = [str(shim), "doctor"]
    completed = _run(argv, cwd=project, timeout=timeout)
    if "SENTINEL" not in completed.stdout:
        raise SystemExit("shim did not exec the project installer")
    _run(
        [
            sys.executable,
            str(workspace / "install.py"),
            "uninstall",
            "--scope",
            "user",
            "--project",
            str(project),
        ],
        cwd=project,
        timeout=timeout,
    )
    if claude.read_text(encoding="utf-8") != "mine\n":
        raise SystemExit("uninstall --scope user did not restore the home file")
    if (overlay / "install.py").read_text(encoding="utf-8") != "print('SENTINEL')\n":
        raise SystemExit("uninstall --scope user touched the project")

def _recapture_saved(project: Path, saved: dict[str, bytes]) -> dict[str, bytes]:
    """Bytes restore must match are the files just before replace.

    An upgrade cell installs the pinned tag first. That install may merge
    instruction files. Replace backs up that merged tree, so the round trip
    compares to those bytes. A file the pin removed stays at the fixture
    bytes and still fails the compare.
    """
    current: dict[str, bytes] = {}
    for relative, data in saved.items():
        path = project / relative
        if path.is_file() and not path.is_symlink():
            current[relative] = path.read_bytes()
        else:
            current[relative] = data
    return current

def _replace_stamp(project: Path, saved: dict[str, bytes]) -> str:
    """The replace backup that still holds the pre-replace bytes.

    A fetch retry runs install again. A later backup then stores the file the
    failed attempt already replaced, so the newest stamp is the wrong generation.
    """
    backups = project / ".chaos-engine-state" / "backups"
    stamps = sorted(path.name for path in backups.iterdir() if path.name.endswith("-replace"))
    if not stamps:
        raise SystemExit("replace left no backup")
    for stamp in stamps:
        files = backups / stamp / "files"
        agents = files / "AGENTS.md"
        if "AGENTS.md" in saved and (not agents.is_file() or agents.read_bytes() != saved["AGENTS.md"]):
            continue
        if all(
            not (files / relative).is_file() or (files / relative).read_bytes() == data
            for relative, data in saved.items()
        ):
            return stamp
    return stamps[-1]

def _restore_round_trip(workspace: Path, project: Path, saved: dict[str, bytes], timeout: int) -> None:
    stamp = _replace_stamp(project, saved)
    _run(
        [
            sys.executable,
            str(workspace / "install.py"),
            "restore",
            "--project",
            str(project),
            "--backup",
            stamp,
        ],
        cwd=project,
        timeout=timeout,
    )
    for relative, data in saved.items():
        path = project / relative
        if not path.is_file() or path.read_bytes() != data:
            raise SystemExit(f"restore did not return {relative}")

def _run_cell(args: argparse.Namespace, *, warm_cache: Path | None = None) -> int:
    global _PIPED_STDOUT
    _PIPED_STDOUT = args.stdout == "piped-non-tty"
    budget = max(60, args.timeout_minutes * 60 - 90)
    workspace = args.workspace.resolve()
    parent = Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir())
    # A live MemPalace sqlite stays locked on Windows after doctor. The runner
    # disk is ephemeral; a cleanup error must not fail a cell that already passed.
    with tempfile.TemporaryDirectory(
        prefix="installer-contract-", dir=parent, ignore_cleanup_errors=True
    ) as temporary:
        root = Path(temporary)
        project = (
            root / "project with spaces chéng-日本語"
            if args.path_case == "spaces-unicode"
            else root / "project"
        )
        _isolate(root, cache_dir=warm_cache)
        _prepare(args.context, args.framework, project, workspace, budget)
        if args.context in {"harness-dev", "shaft-dev"}:
            _assert_source_replace_refused(workspace, project, budget)
        saved = _seed_rich(project) if args.pre_existing == "rich" else {}
        _write_config(root, project, args.config_source)
        extra = _checkout_extra(args.scope, args.instructions_mode)
        if args.scope == "user":
            _user_cell(workspace, project, budget, args.output)
            if args.output == "tty-pty":
                _prove_tty_pty(workspace)
            return 0
        if args.mode == "upgrade":
            if args.context == "harness-dev":
                # The pinned tag refuses a project that is a clone of this repo.
                _install(workspace, _commit(workspace, 60), project, budget, args.output)
            else:
                pinned = root / "pinned-source"
                _clone_tag(pinned, budget, cache_dir=warm_cache)
                _install(
                    pinned,
                    _commit(pinned, 60),
                    project,
                    budget,
                    args.output,
                    assert_output=False,
                    extra=_pinned_install_extra(pinned, args.scope, args.context),
                )
            _write_sentinel(project)
            if saved and args.instructions_mode == "replace":
                saved = _recapture_saved(project, saved)
            _upgrade(workspace, _commit(workspace, 60), project, budget, args.output, extra=extra)
            _assert_sentinel(project)
        else:
            install_extra = list(extra)
            if (
                args.scope != "user"
                and args.pre_existing == "none"
                and args.context in {"empty", "non-maven"}
            ):
                snap_before = {
                    p.relative_to(project).as_posix(): p.read_bytes()
                    for p in sorted(project.rglob("*"))
                    if p.is_file() and not p.is_symlink()
                }
                refused = subprocess.run(
                    [
                        sys.executable,
                        str(workspace / "install.py"),
                        "install",
                        "--project",
                        str(project),
                        "--source",
                        str(workspace),
                        "--commit",
                        _commit(workspace, 60),
                        "--scope",
                        args.scope,
                    ],
                    cwd=project,
                    capture_output=True,
                    text=True,
                    timeout=budget,
                    check=False,
                    env=_child_env(),
                )
                if refused.returncode != 2:
                    raise SystemExit(
                        f"expected Stage-0 project guard exit 2 on {args.context}, got {refused.returncode}: {refused.stderr}"
                    )
                snap_after = {
                    p.relative_to(project).as_posix(): p.read_bytes()
                    for p in sorted(project.rglob("*"))
                    if p.is_file() and not p.is_symlink()
                }
                if snap_after != snap_before:
                    raise SystemExit(f"refused non-project install mutated {args.context}: {snap_after}")
                install_extra.append("--allow-non-project")
            _install(workspace, _commit(workspace, 60), project, budget, args.output, extra=install_extra)
        _assert_config(workspace, project, args.config_source, budget)
        if args.instructions_mode == "replace":
            _restore_round_trip(workspace, project, saved, budget)
        elif saved:
            agents = (project / "AGENTS.md").read_text(encoding="utf-8")
            if "User rule" not in agents:
                raise SystemExit("merge dropped user instruction bytes")
            report = project / ".chaos-engine-state" / "instruction-merge-report.md"
            if "IC-02" not in report.read_text(encoding="utf-8"):
                raise SystemExit("rich fixture did not flag IC-02")

        def _merge_again() -> None:
            if args.mode == "upgrade":
                _upgrade(workspace, _commit(workspace, 60), project, budget, args.output, extra=["--scope", args.scope])
                _assert_sentinel(project)
            else:
                again_extra = ["--scope", args.scope] + (["--allow-non-project"] if args.context in {"empty", "non-maven"} and args.pre_existing == "none" else [])
                _install(workspace, _commit(workspace, 60), project, budget, args.output, extra=again_extra)

        def _agents() -> bytes:
            path = project / "AGENTS.md"
            return path.read_bytes() if path.is_file() else b""

        if args.instructions_mode == "replace":
            _merge_again()
            stable = _agents()
            _install(
                workspace,
                _commit(workspace, 60),
                project,
                budget,
                args.output,
                extra=["--scope", args.scope, "--skip-tools"],
            )
            if stable != _agents():
                raise SystemExit("second merge rewrote AGENTS.md")
        else:
            before = _agents()
            _merge_again()
            if before and before != _agents():
                raise SystemExit("second merge rewrote AGENTS.md")
        _doctor(project, budget)
        _smoke(project, min(budget, 180))
        _doctor(project, budget)
        if args.context == "empty" and args.scope == "project":
            _write_sentinel(project)
            _run(
                [
                    sys.executable,
                    str(project / ".chaos-engine" / "install.py"),
                    "uninstall",
                    "--project",
                    str(project),
                ],
                cwd=project,
                timeout=budget,
            )
            _assert_sentinel(project)
            if (project / ".chaos-engine").exists():
                raise SystemExit("uninstall left the overlay in place")
    if args.output == "tty-pty":
        _prove_tty_pty(workspace)
    return 0

def _run_batch(raw: str, *, workspace: Path, log_dir: Path | None) -> int:
    cand = Path(raw)
    specs = json.loads(cand.read_text(encoding="utf-8") if cand.is_file() else raw)
    if not isinstance(specs, list) or not specs:
        raise SystemExit("--batch must decode to a non-empty JSON list")
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
    parent = Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir())
    failures: list[str] = []
    with tempfile.TemporaryDirectory(prefix="installer-contract-warm-", dir=parent, ignore_cleanup_errors=True) as warm_dir:
        wc = Path(warm_dir)
        for idx, s in enumerate(specs, start=1):
            label = "-".join(str(s.get(k) or "none") for k in ("os", "mode", "context", "framework"))
            c_args = argparse.Namespace(mode=s["mode"], context=s["context"], framework=s.get("framework", "none"), timeout_minutes=int(s.get("timeout_minutes") or s.get("timeout") or 30), output=s["output"], config_source=s.get("config_source", "none"), scope=s.get("scope", "project"), instructions_mode=s.get("instructions_mode", "merge"), pre_existing=s.get("pre_existing", "none"), path_case=s.get("path_case", "plain"), stdout=s.get("stdout", "inherited"), workspace=workspace)
            t0, out0, err0 = time.monotonic(), sys.stdout, sys.stderr
            h = (log_dir / f"installer-contract-{label}.log").open("w", encoding="utf-8", errors="replace") if log_dir is not None else None
            try:
                if h is not None:
                    sys.stdout = sys.stderr = h
                rc = _run_cell(c_args, warm_cache=wc)
                st = "PASS" if rc == 0 else f"FAIL({rc})"
            except (SystemExit, Exception) as exc:  # noqa: BLE001
                st = f"FAIL({exc})"
                if h is not None:
                    h.write(f"\nerror: {exc}\n")
                failures.append(f"{label}: {exc}")
            finally:
                if h is not None:
                    sys.stdout, sys.stderr = out0, err0
                    h.close()
            print(f"[{idx}/{len(specs)}] {label}: {st} ({time.monotonic() - t0:.1f}s)")
    if failures:
        raise SystemExit("installer-contract batch failures:\n" + "\n".join(failures))
    return 0

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", default="", help="JSON array or file of batched cell specs")
    parser.add_argument("--log-dir", type=Path, default=None, help="Directory for batched per-cell logs")
    parser.add_argument("--mode", choices=("fresh", "upgrade"))
    parser.add_argument("--context")
    parser.add_argument("--framework", default="none")
    parser.add_argument("--timeout-minutes", type=int, default=15)
    parser.add_argument("--output", choices=("tty-pty", "log", "json"))
    parser.add_argument("--config-source", default="none", choices=("none", "user", "project", "project+local"))
    parser.add_argument("--scope", default="project", choices=("project", "user", "both"))
    parser.add_argument("--instructions-mode", default="merge", choices=("merge", "replace"))
    parser.add_argument("--pre-existing", default="none", choices=("none", "rich"))
    parser.add_argument("--path-case", default="plain", choices=("plain", "spaces-unicode"))
    parser.add_argument("--stdout", default="inherited", choices=("inherited", "piped-non-tty"))
    parser.add_argument("--workspace", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    if args.batch:
        return _run_batch(args.batch, workspace=args.workspace.resolve(), log_dir=args.log_dir)
    for req in ("mode", "context", "output"):
        if not getattr(args, req):
            parser.error(f"--{req} is required unless --batch is specified")
    return _run_cell(args)

if __name__ == "__main__":
    raise SystemExit(main())
