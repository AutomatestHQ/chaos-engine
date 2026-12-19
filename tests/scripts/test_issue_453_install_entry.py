"""Issue 453: corner cases must run from install.py, install.sh, or install.ps1.

Already executing an entry point on this tree (left in place):

- dirty git warn, no stash or clean: test_issue_448_installer.py::test_install_dirty_git_tree_warning
- linked worktree refusal: test_issue_448_installer.py::test_install_entry_point_refuses_a_linked_worktree
- symlink escape refusal: test_issue_448_installer.py::test_install_entry_point_refuses_a_symlink_escaping_project
- nonce stub named python3: test_issue_448_installer.py::test_install_python_probe_skips_windows_store_python3

The WindowsApps\\python3.exe path skip is asserted here. Helper-only checks are not.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import textwrap
import time
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import installer_entry  # noqa: E402
COMMIT = "c004ac1b8bf3ba39bd752b22bfd57f5f402eae18"
INSTALL_SH = ROOT / "install.sh"
INSTALL_PS1 = ROOT / "install.ps1"


def _which(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    candidate = Path.home() / ".local" / "bin" / name
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    return None


PWSH = _which("pwsh")


def _git_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=path, check=True, capture_output=True, )
    subprocess.run(["git", "config", "user.name", "T"], cwd=path, check=True, capture_output=True, )


def _commit_file(repo: Path, name: str, data: bytes) -> None:
    target = repo / name
    target.write_bytes(data)
    subprocess.run(["git", "add", name], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True, capture_output=True)


def _tree_bytes(root: Path) -> dict[str, bytes]:
    found: dict[str, bytes] = {}
    if not root.exists():
        return found
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if ".git" in relative.parts:
            continue
        if path.is_symlink() or not path.is_file():
            continue
        found[relative.as_posix()] = path.read_bytes()
    return found


def _copy_script(source: Path, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / source.name
    target.write_bytes(source.read_bytes())
    target.chmod(target.stat().st_mode | stat.S_IEXEC)
    return target


def _fake_curl(directory: Path, log: Path, *, body: str = "raise SystemExit(0)\n") -> None:
    directory.mkdir(parents=True, exist_ok=True)
    script = directory / "curl"
    quoted_log = shlex.quote(str(log))
    script.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\n' \"$*\" >> {quoted_log}\n"
        "prev=\n"
        "out=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"-o\" ]; then\n"
        "    out=$arg\n"
        "  fi\n"
        "  prev=$arg\n"
        "done\n"
        "if [ -n \"$out\" ]; then\n"
        "  cat > \"$out\" << 'CE_CURL_BODY'\n"
        f"{body}"
        "CE_CURL_BODY\n"
        "fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    script.chmod(0o755)


def _failing_curl(directory: Path, log: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    script = directory / "curl"
    script.write_text("#!/bin/sh\n" f"printf '%s\\n' \"$*\" >> {shlex.quote(str(log))}\n" "exit 99\n", encoding="utf-8", )
    script.chmod(0o755)


def _bundle(path: Path, files: dict[str, bytes], *, corrupt: str | None = None) -> None:
    digests = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    if corrupt is not None:
        digests[corrupt] = "0" * 64
    manifest = json.dumps({"commit": COMMIT, "files": digests}, indent=2, sort_keys=True, ).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
        archive.writestr("chaos-engine-bundle.json", manifest)


def _base_env(path_prefix: Path | None = None) -> dict[str, str]:
    env = os.environ.copy()
    for key in (
        "HTTPS_PROXY",
        "https_proxy",
        "HTTP_PROXY",
        "http_proxy",
        "ALL_PROXY",
        "all_proxy",
        "SSL_CERT_FILE",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
        "CHAOS_ENGINE_CA_BUNDLE",
        "CHAOS_ENGINE_FROM_BUNDLE",
        "CHAOS_ENGINE_RESOLVE_ONLY",
        "CHAOS_ENGINE_ARGV_ONLY",
        "CHAOS_ENGINE_PYTHON_PROBE_ONLY",
        "JAVA_HOME",
    ):
        env.pop(key, None)
    env["CI"] = "1"
    env["CHAOS_ENGINE_NO_INPUT"] = "1"
    env["POWERSHELL_TELEMETRY_OPTOUT"] = "1"
    env["POWERSHELL_UPDATECHECK"] = "Off"
    env["DOTNET_CLI_TELEMETRY_OPTOUT"] = "1"
    env["DOTNET_SKIP_FIRST_TIME_EXPERIENCE"] = "1"
    if path_prefix is not None:
        env["PATH"] = str(path_prefix) + os.pathsep + env.get("PATH", "")
    return env


def _inet_lines(trace: Path) -> list[str]:
    if not trace.is_file():
        return []
    lines = []
    for line in trace.read_text(encoding="utf-8", errors="replace").splitlines():
        if "AF_INET" in line or "AF_INET6" in line:
            lines.append(line)
    return lines


def _trace_body(line: str) -> str:
    text = line.strip()
    if text.startswith("[pid ") and "]" in text:
        text = text.split("]", 1)[1].strip()
    else:
        head, sep, tail = text.partition(" ")
        if sep and head.isdigit():
            text = tail
    return text


def _net_io_calls(trace: Path) -> list[str]:
    """connect, sendto, and sendmsg lines. socket() datagram opens are not included."""
    found = []
    for line in _inet_lines(trace):
        body = _trace_body(line)
        for name in ("connect(", "sendto(", "sendmsg("):
            index = body.find(name)
            if index == -1:
                continue
            call = body[index:]
            if " = " in call:
                call = call.rsplit(" = ", 1)[0]
            call = call.removesuffix(" <unfinished ...>")
            found.append(call)
            break
    return found


def _calls_beyond(seen: list[str], allowed: list[str]) -> list[str]:
    pool = list(allowed)
    extra = []
    for call in seen:
        if call in pool:
            pool.remove(call)
        else:
            extra.append(call)
    return extra


def _require_pwsh() -> str:
    if not PWSH or not Path(PWSH).is_file():
        pytest.fail("pwsh is required to execute install.ps1")
    return PWSH


def test_download_uses_corporate_proxy_and_custom_ca(tmp_path: Path) -> None:
    """install.sh's bootstrap download passes the proxy and the custom CA to curl."""
    project = tmp_path / "project"
    _git_repo(project)
    _commit_file(project, "README.md", b"before\n")
    log = tmp_path / "curl.log"
    bindir = tmp_path / "bin"
    _fake_curl(bindir, log)
    ca = tmp_path / "corp-ca.pem"
    ca.write_text("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n", encoding="utf-8")
    script = _copy_script(INSTALL_SH, tmp_path / "wrapper")
    env = _base_env(bindir)
    env["HTTPS_PROXY"] = "http://corp-proxy.example:3128"
    env["SSL_CERT_FILE"] = str(ca)
    completed = subprocess.run(["sh", str(script)], cwd=project, env=env, capture_output=True, text=True, timeout=60, check=False, )
    recorded = log.read_text(encoding="utf-8") if log.is_file() else ""
    assert completed.returncode == 0, completed.stderr + completed.stdout
    assert "--proxy" in recorded and "http://corp-proxy.example:3128" in recorded, recorded
    assert "--cacert" in recorded and str(ca) in recorded, recorded


def test_from_bundle_sh_checks_sha256_and_opens_no_sockets(tmp_path: Path) -> None:
    project = tmp_path / "project"
    _git_repo(project)
    _commit_file(project, "README.md", b"before\n")
    good = tmp_path / "good.zip"
    payload = b"import sys\nsys.stdout.write('BUNDLE-OK\\n')\nraise SystemExit(0)\n"
    _bundle(good, {"bootstrap.py": payload})
    bad = tmp_path / "bad.zip"
    _bundle(bad, {"bootstrap.py": payload}, corrupt="bootstrap.py")
    log = tmp_path / "curl.log"
    bindir = tmp_path / "bin"
    _failing_curl(bindir, log)
    script = _copy_script(INSTALL_SH, tmp_path / "wrapper")
    env = _base_env(bindir)
    trace = tmp_path / "strace.log"
    completed = subprocess.run(
        ["strace", "-f", "-e", "trace=connect,sendto,sendmsg,socket", "-o", str(trace), "sh", str(script), "--from-bundle", str(good), ],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout
    assert "BUNDLE-OK" in completed.stdout
    assert not log.is_file() or log.read_text(encoding="utf-8") == ""
    assert _inet_lines(trace) == []
    log.unlink(missing_ok=True)
    refused = subprocess.run(["sh", str(script), "--from-bundle", str(bad)], cwd=project, env=env, capture_output=True, text=True, timeout=60, check=False, )
    assert refused.returncode != 0
    assert "checksum" in (refused.stderr + refused.stdout).lower()
    assert "BUNDLE-OK" not in refused.stdout
    assert not log.is_file() or log.read_text(encoding="utf-8") == ""


def test_from_bundle_ps1_checks_sha256_and_opens_no_sockets(tmp_path: Path) -> None:
    pwsh = _require_pwsh()
    project = tmp_path / "project"
    _git_repo(project)
    _commit_file(project, "README.md", b"before\n")
    good = tmp_path / "good.zip"
    payload = b"import sys\nsys.stdout.write('BUNDLE-OK\\n')\nraise SystemExit(0)\n"
    _bundle(good, {"bootstrap.py": payload})
    bad = tmp_path / "bad.zip"
    _bundle(bad, {"bootstrap.py": payload}, corrupt="bootstrap.py")
    log = tmp_path / "curl.log"
    bindir = tmp_path / "bin"
    _failing_curl(bindir, log)
    script = _copy_script(INSTALL_PS1, tmp_path / "wrapper")
    env = _base_env(bindir)
    trace = tmp_path / "strace.log"
    completed = subprocess.run(
        ["strace", "-f", "-e", "trace=connect,sendto,sendmsg,socket", "-o", str(trace), pwsh, "-NoProfile", "-File", str(script), "-FromBundle", str(good), ],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout
    assert "BUNDLE-OK" in completed.stdout
    assert not log.is_file() or log.read_text(encoding="utf-8") == ""
    idle_trace = tmp_path / "pwsh-idle.strace"
    idle = subprocess.run(["strace", "-f", "-e", "trace=connect,sendto,sendmsg,socket", "-o", str(idle_trace), pwsh, "-NoProfile", "-Command", "exit 0", ], cwd=project, env=env, capture_output=True, text=True, timeout=60, check=False, )
    assert idle.returncode == 0, idle.stderr
    extras = _calls_beyond(_net_io_calls(trace), _net_io_calls(idle_trace))
    assert extras == [], extras
    log.unlink(missing_ok=True)
    refused = subprocess.run([pwsh, "-NoProfile", "-File", str(script), "-FromBundle", str(bad)], cwd=project, env=env, capture_output=True, text=True, timeout=60, check=False, )
    assert refused.returncode != 0
    assert "checksum" in (refused.stderr + refused.stdout).lower()
    assert "BUNDLE-OK" not in refused.stdout
    assert not log.is_file() or log.read_text(encoding="utf-8") == ""


def test_install_sh_skips_windows_store_python3_exe(tmp_path: Path) -> None:
    store = tmp_path / "Microsoft" / "WindowsApps"
    store.mkdir(parents=True)
    exe = store / "python3.exe"
    exe.write_text(f"#!/bin/sh\nexec {sys.executable} \"$@\"\n", encoding="utf-8")
    exe.chmod(0o755)
    linkdir = tmp_path / "bin"
    linkdir.mkdir()
    py_stub = linkdir / "py"
    py_stub.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    py_stub.chmod(0o755)
    (linkdir / "python3").symlink_to(exe)
    managed = tmp_path / "managed"
    managed.mkdir()
    managed_python = managed / "python"
    managed_python.write_text(f"#!/bin/sh\nexec {sys.executable} \"$@\"\n", encoding="utf-8")
    managed_python.chmod(0o755)
    env = _base_env(linkdir)
    env["PATH"] = str(linkdir) + os.pathsep + str(managed) + os.pathsep + env.get("PATH", "")
    env["CHAOS_ENGINE_PYTHON_PROBE_ONLY"] = "1"
    completed = subprocess.run(["sh", str(INSTALL_SH)], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60, check=False, )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "python"


def test_install_ps1_skips_windows_store_python3_exe(tmp_path: Path) -> None:
    pwsh = _require_pwsh()
    store = tmp_path / "Microsoft" / "WindowsApps"
    store.mkdir(parents=True)
    exe = store / "python3.exe"
    exe.write_text(f"#!/bin/sh\nexec {sys.executable} \"$@\"\n", encoding="utf-8")
    exe.chmod(0o755)
    linkdir = tmp_path / "bin"
    linkdir.mkdir()
    py_stub = linkdir / "py"
    py_stub.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    py_stub.chmod(0o755)
    (linkdir / "python3").symlink_to(exe)
    managed = tmp_path / "managed"
    managed.mkdir()
    managed_python = managed / "python"
    managed_python.write_text(f"#!/bin/sh\nexec {sys.executable} \"$@\"\n", encoding="utf-8")
    managed_python.chmod(0o755)
    script = _copy_script(INSTALL_PS1, tmp_path / "wrapper")
    env = _base_env(linkdir)
    env["PATH"] = str(linkdir) + os.pathsep + str(managed) + os.pathsep + env.get("PATH", "")
    env["CHAOS_ENGINE_PYTHON_PROBE_ONLY"] = "1"
    completed = subprocess.run([pwsh, "-NoProfile", "-File", str(script)], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=40, check=False, )
    assert completed.returncode == 0, completed.stderr + completed.stdout
    assert completed.stdout.strip() == "python"


def test_antivirus_file_lock_retries_at_the_corner_delays(tmp_path, monkeypatch) -> None:
    import importlib.util
    import io
    import contextlib
    import unittest.mock as mock

    spec = importlib.util.spec_from_file_location("ce_issue_453_install", installer_entry(ROOT, "install.py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    project = tmp_path / "project"
    _git_repo(project)
    _commit_file(project, "README.md", b"before\n")
    delays: list[float] = []
    real_replace = os.replace

    def flaky(src, dst):
        if Path(dst).name == ".chaos-engine" and flaky.left:
            flaky.left -= 1
            error = PermissionError(13, "The process cannot access the file because it is being used by another process", )
            error.winerror = 32  # type: ignore[attr-defined]
            raise error
        return real_replace(src, dst)

    flaky.left = 5

    def record_sleep(seconds):
        delays.append(float(seconds))

    monkeypatch.setattr(os, "replace", flaky)
    monkeypatch.setattr(time, "sleep", record_sleep)
    monkeypatch.setenv("CI", "1")
    monkeypatch.setenv("CHAOS_ENGINE_NO_INPUT", "1")
    monkeypatch.setenv("CHAOS_ENGINE_STORE_REFRESH", "0")
    stdout, stderr = io.StringIO(), io.StringIO()
    argv = ["install.py", "install", "--project", str(project), "--source", str(ROOT), "--commit", COMMIT, "--skip-tools", ]
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.object(module.sys, "argv", argv))
        stack.enter_context(mock.patch.object(module.sys, "stdout", stdout))
        stack.enter_context(mock.patch.object(module.sys, "stderr", stderr))
        code = module.main()
    # Doctor's retrieve probe polls at 0.5s after the publish retries.
    expected = [0.1, 0.2, 0.4, 0.8, 1.6]
    found = any(delays[index : index + len(expected)] == expected for index in range(0, max(0, len(delays) - len(expected) + 1)))
    assert found, (delays, code, stderr.getvalue()[-2000:])
    assert flaky.left == 0
    assert code == 0, stderr.getvalue()[-2000:]


def _assert_wsl_mnt_project_relocates_cache(tmp_path: Path, project_arg: str) -> None:
    probe = subprocess.run(["unshare", "-rm", "true"], capture_output=True, text=True, timeout=30, check=False, )
    if probe.returncode != 0:
        pytest.skip("user namespace is not permitted: " + (probe.stderr or probe.stdout).strip())
    marker = f"ce-s453-{os.getpid()}.bin"
    payload = b"heavy-cache-bytes"
    native_root = tmp_path / "native-cache"
    native = native_root / "chaos-engine" / marker
    result = tmp_path / "wsl-result.txt"
    stderr_path = tmp_path / "wsl-stderr.txt"
    script = textwrap.dedent(
        f"""\
        set -eu
        mount -t tmpfs tmpfs /mnt
        mkdir -p /mnt/c/home/.cache/chaos-engine /mnt/c/proj
        printf '%s' '{payload.decode()}' > "/mnt/c/home/.cache/chaos-engine/{marker}"
        export HOME=/mnt/c/home
        export XDG_CACHE_HOME="{native_root}"
        unset CHAOS_ENGINE_CACHE_DIR
        cd /mnt/c/proj
        git init -q
        git config user.email t@example.com
        git config user.name T
        set +e
        "{sys.executable}" "{installer_entry(ROOT, "install.py")}" install --dry-run --project {project_arg} --source "{ROOT}" --commit "{COMMIT}" --skip-tools > "{result}.out" 2> "{stderr_path}"
        code=$?
        set -e
        if [ -f "/mnt/c/home/.cache/chaos-engine/{marker}" ]; then
          echo SOURCE-REMAINS > "{result}"
        else
          echo SOURCE-GONE > "{result}"
        fi
        echo "$code" > "{result}.code"
        """
    )
    runner = tmp_path / "wsl.sh"
    runner.write_text(script, encoding="utf-8")
    env = _base_env()
    env["CHAOS_ENGINE_STORE_REFRESH"] = "0"
    completed = subprocess.run(["unshare", "-rm", "bash", str(runner)], env=env, capture_output=True, text=True, timeout=180, check=False, )
    detail = completed.stderr + completed.stdout
    if stderr_path.is_file():
        detail += "\n" + stderr_path.read_text(encoding="utf-8", errors="replace")[-2000:]
    assert completed.returncode == 0, detail
    assert result.read_text(encoding="utf-8").strip() == "SOURCE-GONE", detail
    assert native.is_file() and native.read_bytes() == payload, detail
    assert (tmp_path / "wsl-result.txt.code").read_text(encoding="utf-8").strip() == "0", detail
    native.unlink(missing_ok=True)


def test_wsl_mnt_project_relocates_cache_off_the_mount(tmp_path: Path) -> None:
    _assert_wsl_mnt_project_relocates_cache(tmp_path, "/mnt/c/proj")


def test_wsl_mnt_dot_project_relocates_cache_off_the_mount(tmp_path: Path) -> None:
    _assert_wsl_mnt_project_relocates_cache(tmp_path, ".")


def _interrupt_bundle_payload() -> bytes:
    # Issue #857 replaced Stage-0 whole-tree shell snapshots with scoped Python
    # install_backup + signal rollback inside bootstrap.py; foreign & concurrent files
    # outside the backup plan stay untouched on SIGINT.
    return textwrap.dedent(
        f"""\
        import pathlib, sys, threading
        sys.path.insert(0, {str(ROOT / "harness")!r})
        from runtime import install_backup

        args = sys.argv[1:]
        project = pathlib.Path.cwd()
        if "--project" in args:
            project = pathlib.Path(args[args.index("--project") + 1]).resolve()
        agents_before = (project / "AGENTS.md").read_bytes() if (project / "AGENTS.md").is_file() else b""
        plan = install_backup.InstallPlan(
            project=project,
            scope="project",
            entries=[
                install_backup.PlanEntry(
                    path="AGENTS.md",
                    scope="project",
                    op="modify",
                    kind="merged-block",
                    existed=True,
                    size_before=len(agents_before),
                    sha256_before=install_backup.upgrade_manifest.sha256_bytes(agents_before) if hasattr(install_backup, "upgrade_manifest") else "",
                ),
                install_backup.PlanEntry(
                    path=".chaos-engine/created.txt",
                    scope="project",
                    op="create",
                    kind="owned-file",
                    existed=False,
                ),
            ],
        )
        backup = install_backup.create_install_backup(plan)
        try:
            (project / "AGENTS.md").write_bytes(b"during-install\\n")
            (project / ".chaos-engine").mkdir(parents=True, exist_ok=True)
            (project / ".chaos-engine" / "created.txt").write_bytes(b"created\\n")
            (project / "CONCURRENT.txt").write_bytes(b"keep-concurrent\\n")
            sys.stdout.write("MUTATED\\n")
            sys.stdout.flush()
            threading.Event().wait(60)
        except (KeyboardInterrupt, SystemExit):
            install_backup.restore_install_backup(backup.backup_dir)
            raise SystemExit(130)
        """
    ).encode("utf-8")


def _wait_for_mutation(project: Path, proc: subprocess.Popen) -> None:
    import threading

    waiter = threading.Event()
    deadline = time.time() + 20
    while time.time() < deadline:
        if (project / ".chaos-engine" / "created.txt").is_file() and (project / "CONCURRENT.txt").is_file():
            return
        if proc.poll() is not None:
            break
        waiter.wait(0.05)
    stdout = stderr = ""
    if proc.poll() is not None:
        out, err = proc.communicate(timeout=5)
        stdout = out or ""
        stderr = err or ""
    pytest.fail(f"install never mutated the project\nstdout={stdout}\nstderr={stderr}")


def _wait_for_rollback(project: Path, expected_agents: bytes) -> None:
    import threading

    waiter = threading.Event()
    deadline = time.time() + 5
    while time.time() < deadline:
        if (
            not (project / ".chaos-engine" / "created.txt").exists()
            and (project / "AGENTS.md").read_bytes() == expected_agents
        ):
            return
        waiter.wait(0.05)


def test_interrupted_install_sh_restores_pre_install_bytes(tmp_path: Path) -> None:
    project = tmp_path / "project"
    _git_repo(project)
    _commit_file(project, "README.md", b"before\n")
    (project / "AGENTS.md").write_bytes(b"# before-agents\n")
    (project / "FOREIGN.txt").write_bytes(b"keep-foreign\n")
    bundle = tmp_path / "bundle.zip"
    _bundle(bundle, {"bootstrap.py": _interrupt_bundle_payload()})
    log = tmp_path / "curl.log"
    bindir = tmp_path / "bin"
    _failing_curl(bindir, log)
    script = _copy_script(INSTALL_SH, tmp_path / "wrapper")
    env = _base_env(bindir)
    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    env["HOME"] = str(tmp_path / "home")
    env["CHAOS_ENGINE_USER_HOME"] = str(tmp_path / "home")
    env["CHAOS_ENGINE_STATE_DIR"] = str(state_dir)
    proc = subprocess.Popen(["sh", str(script), "--from-bundle", str(bundle)], cwd=project, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True, )
    try:
        _wait_for_mutation(project, proc)
        os.killpg(proc.pid, signal.SIGINT)
        out, err = proc.communicate(timeout=20)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=10)
    _wait_for_rollback(project, b"# before-agents\n")
    assert (project / "AGENTS.md").read_bytes() == b"# before-agents\n", (out, err)
    assert not (project / ".chaos-engine").exists()
    assert (project / "README.md").read_bytes() == b"before\n"
    assert (project / "FOREIGN.txt").read_bytes() == b"keep-foreign\n"
    assert (project / "CONCURRENT.txt").read_bytes() == b"keep-concurrent\n"
    assert not any((state_dir / "backups").glob("*")) if (state_dir / "backups").exists() else True
    assert not log.is_file() or log.read_text(encoding="utf-8") == ""


def test_interrupted_install_ps1_restores_pre_install_bytes(tmp_path: Path) -> None:
    pwsh = _require_pwsh()
    project = tmp_path / "project"
    _git_repo(project)
    _commit_file(project, "README.md", b"before\n")
    (project / "AGENTS.md").write_bytes(b"# before-agents\n")
    (project / "FOREIGN.txt").write_bytes(b"keep-foreign\n")
    bundle = tmp_path / "bundle.zip"
    _bundle(bundle, {"bootstrap.py": _interrupt_bundle_payload()})
    log = tmp_path / "curl.log"
    bindir = tmp_path / "bin"
    _failing_curl(bindir, log)
    script = _copy_script(INSTALL_PS1, tmp_path / "wrapper")
    env = _base_env(bindir)
    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    env["HOME"] = str(tmp_path / "home")
    env["CHAOS_ENGINE_USER_HOME"] = str(tmp_path / "home")
    env["CHAOS_ENGINE_STATE_DIR"] = str(state_dir)
    proc = subprocess.Popen([pwsh, "-NoProfile", "-File", str(script), "-FromBundle", str(bundle)], cwd=project, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True, )
    try:
        _wait_for_mutation(project, proc)
        os.killpg(proc.pid, signal.SIGINT)
        proc.communicate(timeout=30)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=10)
    _wait_for_rollback(project, b"# before-agents\n")
    assert (project / "AGENTS.md").read_bytes() == b"# before-agents\n"
    assert not (project / ".chaos-engine").exists()
    assert (project / "README.md").read_bytes() == b"before\n"
    assert (project / "FOREIGN.txt").read_bytes() == b"keep-foreign\n"
    assert (project / "CONCURRENT.txt").read_bytes() == b"keep-concurrent\n"
    assert not any((state_dir / "backups").glob("*")) if (state_dir / "backups").exists() else True
    assert not log.is_file() or log.read_text(encoding="utf-8") == ""


def test_interrupted_install_ps1_main_path_restores_pre_install_bytes(tmp_path: Path) -> None:
    pwsh = _require_pwsh()
    project = tmp_path / "project"
    _git_repo(project)
    _commit_file(project, "README.md", b"before\n")
    (project / "AGENTS.md").write_bytes(b"# before-agents\n")
    (project / "FOREIGN.txt").write_bytes(b"keep-foreign\n")
    source = tmp_path / "source"
    script = _copy_script(INSTALL_PS1, source)
    skill = source / "skills" / "chaos-engine"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("skill\n", encoding="utf-8")
    (source / "bootstrap.py").write_bytes(_interrupt_bundle_payload())
    env = _base_env()
    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    env["HOME"] = str(tmp_path / "home")
    env["CHAOS_ENGINE_USER_HOME"] = str(tmp_path / "home")
    env["CHAOS_ENGINE_STATE_DIR"] = str(state_dir)
    proc = subprocess.Popen([pwsh, "-NoProfile", "-File", str(script), "-Scope", "project"], cwd=project, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True, )
    try:
        _wait_for_mutation(project, proc)
        os.killpg(proc.pid, signal.SIGINT)
        proc.communicate(timeout=30)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=10)
    _wait_for_rollback(project, b"# before-agents\n")
    assert (project / "AGENTS.md").read_bytes() == b"# before-agents\n"
    assert not (project / ".chaos-engine").exists()
    assert (project / "README.md").read_bytes() == b"before\n"
    assert (project / "FOREIGN.txt").read_bytes() == b"keep-foreign\n"
    assert (project / "CONCURRENT.txt").read_bytes() == b"keep-concurrent\n"
    assert not any((state_dir / "backups").glob("*")) if (state_dir / "backups").exists() else True
