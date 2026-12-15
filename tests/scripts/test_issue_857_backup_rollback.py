"""Tests for #857: project guard, scoped backup/rollback, shell parity, and AST coverage."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime import install_backup, upgrade_manifest  # noqa: E402
from runtime.hosts import managed_paths  # noqa: E402


def _load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _isolated_env(tmp_path: Path) -> dict[str, str]:
    home = tmp_path / "home"
    state = tmp_path / "state"
    data = tmp_path / "data"
    cfg = tmp_path / "config"
    for p in (home, state, data, cfg):
        p.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({
        "HOME": str(home),
        "USERPROFILE": str(home),
        "CHAOS_ENGINE_USER_HOME": str(home),
        "CHAOS_ENGINE_STATE_DIR": str(state),
        "CHAOS_ENGINE_USER_DIR": str(data),
        "CHAOS_ENGINE_CONFIG_HOME": str(cfg),
        "XDG_STATE_HOME": str(home / ".local" / "state"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "XDG_CONFIG_HOME": str(home / ".config"),
    })
    return env


def test_project_guard_refuses_unsafe_targets_and_warns_git_subdir(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("CHAOS_ENGINE_USER_HOME", str(home))
    empty = tmp_path / "empty-dir"
    empty.mkdir()

    for bad in (Path("/"), home, Path("/usr"), Path("/etc"), empty):
        if not bad.exists():
            continue
        with pytest.raises(install_backup.ProjectCheckError) as exc:
            install_backup.check_project_target(bad, scope="project", home=home, data_root=tmp_path / "data")
        assert exc.value.exit_code == 2
        assert "--allow-non-project" in exc.value.fix_next
        if bad == empty:
            assert list(empty.iterdir()) == []

    # Allowed via --allow-non-project or --scope user
    assert install_backup.check_project_target(empty, scope="project", allow_non_project=True, home=home, data_root=tmp_path / "data").scope == "project"
    assert install_backup.check_project_target(empty, scope="user", home=home, data_root=tmp_path / "data").scope == "user"

    # Markers work
    for idx, marker in enumerate(("package.json", "pom.xml", "build.gradle.kts", ".chaos-engine-user")):
        proj = tmp_path / f"marked-{idx}"
        proj.mkdir()
        (proj / marker).mkdir() if marker.startswith(".") else (proj / marker).write_text("{}", encoding="utf-8")
        res = install_backup.check_project_target(proj, scope="project", home=home, data_root=tmp_path / "data")
        assert marker in res.markers

    # Git subdir warns without refusing
    repo = tmp_path / "repo"
    sub = repo / "packages" / "sub"
    sub.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    res = install_backup.check_project_target(sub, scope="project", home=home, data_root=tmp_path / "data")
    assert "not at git top-level" in res.warning


def test_stage0_install_sh_and_ps1_guard_and_removed_whole_tree_snapshots(tmp_path):
    sh_text = (ROOT / "install.sh").read_text(encoding="utf-8")
    ps1_bytes = (ROOT / "install.ps1").read_bytes()
    assert not ps1_bytes.startswith(b"\xef\xbb\xbf")
    assert b"\xef\xbb\xbf" not in ps1_bytes
    ps1_text = ps1_bytes.decode("utf-8")

    for forbidden in ("snapshot_rollback_bytes", "restore_rollback_bytes"):
        assert forbidden not in sh_text
    for forbidden in ("Save-ChaosEngineRollbackBytes", "Restore-ChaosEngineRollbackBytes", "Test-ChaosEngineRollbackLeave"):
        assert forbidden not in ps1_text
    for flag in ("--allow-non-project", "--allow-downgrade", "--keep-backup", "--overwrite-edits"):
        assert flag in sh_text
        assert flag in ps1_text

    # Stage-0 install.sh refuses empty dir before curl or temp dir creation (zero writes)
    empty = tmp_path / "not-a-project"
    empty.mkdir()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    curl_log = tmp_path / "curl.log"
    curl = fake_bin / "curl"
    curl.write_text(f"#!/bin/sh\necho CALLED > {curl_log}\nexit 99\n", encoding="utf-8")
    curl.chmod(0o755)
    env = _isolated_env(tmp_path)
    env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
    proc = subprocess.run(
        ["sh", str(ROOT / "install.sh"), "--scope", "project"],
        cwd=empty,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    assert "fix-next:" in proc.stderr
    assert "--allow-non-project" in proc.stderr
    assert list(empty.iterdir()) == []
    assert not curl_log.exists()

    # Stage-0 bootstrap.py main also refuses empty dir with zero writes
    boot_proc = subprocess.run(
        [sys.executable, str(ROOT / "installer" / "bootstrap.py"), "--project", str(empty), "--repository", "ShaftHQ/chaosengine-harness", "--scope", "project"],
        cwd=empty,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert boot_proc.returncode == 2
    assert "fix-next:" in boot_proc.stderr
    assert list(empty.iterdir()) == []

    pwsh = shutil.which("pwsh")
    if pwsh:
        ps_proc = subprocess.run(
            [pwsh, "-NoProfile", "-File", str(ROOT / "install.ps1"), "-Scope", "project"],
            cwd=empty,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert ps_proc.returncode == 2
        assert list(empty.iterdir()) == []


def test_scoped_backup_skips_1gb_sparse_file_and_enforces_cap_and_space(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAOS_ENGINE_STATE_DIR", str(tmp_path / "state"))
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "package.json").write_text("{}\n", encoding="utf-8")
    (proj / "AGENTS.md").write_text("# user\n", encoding="utf-8")
    big = proj / "big.bin"
    with open(big, "wb") as fh:
        os.truncate(fh.fileno(), 1024 * 1024 * 1024)  # 1 GiB sparse

    src = ROOT
    plan = install_backup.plan_install_changes(proj, src, {"scope": "project", "commit": "a" * 40})
    assert all("big.bin" not in entry.path for entry in plan.entries)
    rows = plan.dry_run_rows()
    candidate_paths = {e.path for e in plan.backup_candidates()}
    assert candidate_paths <= {r["path"] for r in rows}

    backup = install_backup.create_install_backup(plan, state_root=tmp_path / "state")
    assert backup.backup_dir.is_dir()
    assert not any("big.bin" in str(p) for p in backup.backup_dir.rglob("*"))

    # Cap failure (tiny cap)
    with pytest.raises(install_backup.BackupGuardError) as cap_err:
        install_backup.create_install_backup(plan, backup_dir=tmp_path / "bcap", max_mb=0.000001)
    assert "CHAOS_ENGINE_BACKUP_MAX_MB" in cap_err.value.fix_next

    # Free space failure
    fake_du = shutil.disk_usage(tmp_path)._replace(free=1024)
    with mock.patch("shutil.disk_usage", return_value=fake_du):
        with pytest.raises(install_backup.BackupGuardError):
            install_backup.create_install_backup(plan, backup_dir=tmp_path / "bspace")

    # cleanup vs --keep-backup
    assert not install_backup.cleanup_install_backup(backup.backup_dir, keep_backup=True)
    assert backup.backup_dir.is_dir()
    assert install_backup.cleanup_install_backup(backup.backup_dir, keep_backup=False)
    assert not backup.backup_dir.exists()


def test_rollback_matrix_restores_modified_removes_created_preserves_foreign_and_concurrent(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAOS_ENGINE_STATE_DIR", str(tmp_path / "state"))
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "package.json").write_text('{"name":"demo"}\n', encoding="utf-8")
    (proj / "AGENTS.md").write_text("# my agents\n", encoding="utf-8")
    (proj / "foreign.txt").write_text("keep-me\n", encoding="utf-8")
    py_dir = tmp_path / "managed-python"
    py_dir.mkdir()
    (py_dir / "python3").write_text("3.14", encoding="utf-8")

    plan = install_backup.InstallPlan(
        project=proj,
        scope="project",
        entries=[
            install_backup.PlanEntry(path="AGENTS.md", scope="project", op="modify", kind="merged-block", existed=True, size_before=12),
            install_backup.PlanEntry(path=".chaos-engine/new.txt", scope="project", op="create", kind="owned-file", existed=False),
            install_backup.PlanEntry(path=".chaos-engine/edited_later.txt", scope="project", op="create", kind="owned-file", existed=False),
        ],
    )
    backup = install_backup.create_install_backup(plan, state_root=tmp_path / "state")

    # Simulate partial install mutations + concurrent foreign file + modified created file
    (proj / "AGENTS.md").write_text("# overwritten\n", encoding="utf-8")
    (proj / ".chaos-engine").mkdir()
    (proj / ".chaos-engine" / "new.txt").write_text("created\n", encoding="utf-8")
    (proj / ".chaos-engine" / "edited_later.txt").write_text("v1\n", encoding="utf-8")
    install_backup.record_created_hashes(backup.backup_dir, proj)
    (proj / ".chaos-engine" / "edited_later.txt").write_text("user-concurrent-edit\n", encoding="utf-8")
    (proj / "concurrent-foreign.txt").write_text("do-not-delete\n", encoding="utf-8")

    report = install_backup.restore_install_backup(backup.backup_dir)
    assert report.restored >= 1
    assert (proj / "AGENTS.md").read_text(encoding="utf-8") == "# my agents\n"
    assert not (proj / ".chaos-engine" / "new.txt").exists()
    assert ".chaos-engine/edited_later.txt" in report.kept_changed
    assert (proj / ".chaos-engine" / "edited_later.txt").read_text(encoding="utf-8") == "user-concurrent-edit\n"
    assert (proj / "foreign.txt").read_text(encoding="utf-8") == "keep-me\n"
    assert (proj / "concurrent-foreign.txt").read_text(encoding="utf-8") == "do-not-delete\n"
    assert (py_dir / "python3").is_file()

    # Manual rollback --backup CLI on a fresh backup
    (proj / "AGENTS.md").write_text("# my agents\n", encoding="utf-8")
    bak2 = install_backup.create_install_backup(
        install_backup.InstallPlan(
            project=proj,
            scope="project",
            entries=[install_backup.PlanEntry(path="AGENTS.md", scope="project", op="modify", kind="merged-block", existed=True, size_before=12)],
        ),
        backup_dir=tmp_path / "manual-bak",
    )
    (proj / "AGENTS.md").write_text("dirty-again\n", encoding="utf-8")
    inst_proc = subprocess.run(
        [sys.executable, str(ROOT / "installer" / "install.py"), "rollback", "--project", str(proj), "--backup", str(bak2.backup_dir)],
        cwd=proj,
        capture_output=True,
        text=True,
        check=False,
    )
    assert inst_proc.returncode == 0, inst_proc.stderr + inst_proc.stdout
    assert (proj / "AGENTS.md").read_text(encoding="utf-8") == "# my agents\n"
    miss_proc = subprocess.run(
        [sys.executable, str(ROOT / "installer" / "install.py"), "rollback", "--project", str(proj), "--backup", str(tmp_path / "no-such-bak")],
        cwd=proj,
        capture_output=True,
        text=True,
        check=False,
    )
    assert miss_proc.returncode != 0


def test_rollback_runs_on_every_phase_failure_and_signals(tmp_path):
    boot = _load_mod("ce_boot_rb_857", ROOT / "installer" / "bootstrap.py")
    for fail_stage in ("install_core", "verify", "sigint", "sigterm"):
        proj = tmp_path / f"case-{fail_stage}"
        proj.mkdir()
        (proj / "package.json").write_text("{}\n", encoding="utf-8")
        agents = proj / "AGENTS.md"
        agents.write_text("# original\n", encoding="utf-8")
        (tmp_path / f"state-{fail_stage}").mkdir(exist_ok=True)
        os.environ["CHAOS_ENGINE_STATE_DIR"] = str(tmp_path / f"state-{fail_stage}")

        installer = mock.Mock()
        def do_install(p, *_a, **_k):
            (Path(p) / "AGENTS.md").write_text("# mutated\n", encoding="utf-8")
            if fail_stage == "install_core":
                raise RuntimeError("boom during core")
            if fail_stage == "sigint":
                raise KeyboardInterrupt()
            if fail_stage == "sigterm":
                raise boot._SigTermAbort("terminated by SIGTERM")
            return Path(p) / ".chaos-engine"

        installer.install_with_dependencies.side_effect = do_install
        installer.doctor_with_dependencies.side_effect = RuntimeError("boom verify")
        (proj / ".chaos-engine").mkdir()
        (proj / ".chaos-engine" / "install.py").write_text("# prior\n", encoding="utf-8")
        (proj / ".chaos-engine.backup").mkdir()
        (proj / ".chaos-engine.backup" / "install.py").write_text("# prior\n", encoding="utf-8")

        args = mock.Mock(_resolved_scope="project", allow_non_project=False, allow_downgrade=False, keep_backup=False, overwrite_edits=False, skip_pack_post_install=True, _resolved_hosts=("grok",), _user_scope=False)
        with (
            mock.patch.object(boot, "resolve_latest", return_value=("a" * 40, "main")),
            mock.patch.object(boot, "download_source", return_value=ROOT),
            mock.patch.object(boot, "load_installer", return_value=installer),
            mock.patch.object(boot, "install_user_layer", create=True),
        ):
            with pytest.raises(BaseException):
                boot.install_latest(proj, repository="ShaftHQ/chaosengine-harness", branch="main", opener=mock.Mock(), reporter=boot.InstallReporter(stream=mock.MagicMock()), install_args=args, check_project=True)
        assert agents.read_text(encoding="utf-8") == "# original\n"


def test_ast_writer_inventory_covered_by_plan(tmp_path):
    writer_funcs = set()
    for folder in (HARNESS / "runtime" / "hosts_parts", ROOT / "installer" / "install_parts"):
        for py_file in sorted(folder.glob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name in {
                    "write_if_changed", "_write", "install", "_install_core", "_write_git_hooks"
                }:
                    writer_funcs.add(node.name)
    assert "install" in writer_funcs
    assert len(managed_paths()) > 50
    proj = tmp_path / "inv"
    proj.mkdir()
    (proj / "package.json").write_text("{}\n", encoding="utf-8")
    plan = install_backup.plan_install_changes(proj, ROOT, {"scope": "project", "commit": "a" * 40})
    planned_paths = {entry.path for entry in plan.entries}
    for rel in ("AGENTS.md", ".gitignore", ".gitattributes", ".chaos-engine/tool.py", ".chaos-engine-hosts.json"):
        assert rel in planned_paths
    (proj / ".chaos-engine").mkdir()
    (proj / ".chaos-engine" / "manifest.json").write_text("{}", encoding="utf-8")
    plan2 = install_backup.plan_install_changes(proj, ROOT, {"scope": "project", "commit": "a" * 40})
    assert ".chaos-engine" in {entry.path for entry in plan2.entries}
    # --hosts filters selective host surface entries
    claude_plan = install_backup.plan_install_changes(proj, ROOT, {"scope": "project", "commit": "a" * 40, "hosts": ("claude",)})
    claude_paths = {entry.path for entry in claude_plan.entries}
    assert ".cursor/hooks.json" not in claude_paths
    assert ".opencode/plugins/chaos-engine/index.js" not in claude_paths


def test_backup_security_traversal_low_disk_scheduled_job_and_real_sigterm(tmp_path, monkeypatch):
    monkeypatch.setenv("CHAOS_ENGINE_STATE_DIR", str(tmp_path / "state"))
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "package.json").write_text("{}\n", encoding="utf-8")
    (proj / "AGENTS.md").write_text("# orig\n", encoding="utf-8")

    # 1. Path traversal & backupRel escape are rejected
    with pytest.raises(ValueError, match="traversal"):
        install_backup._resolve_entry_path(proj, "../outside.txt", scope="project")
    outside = tmp_path / "outside-dir"
    outside.mkdir()
    sym = proj / "sym-escape"
    sym.symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        install_backup._resolve_entry_path(proj, "sym-escape/secret.txt", scope="project")

    bad_bak = tmp_path / "bad-bak"
    (bad_bak / "files").mkdir(parents=True)
    (bad_bak / "manifest.json").write_text(json.dumps({"schemaVersion": 1, "project": str(proj), "scope": "project", "entries": [{"path": "AGENTS.md", "scope": "project", "op": "modify", "kind": "merged-block", "existed": True, "backupRel": "../../etc/passwd"}]}), encoding="utf-8")
    rep_bad = install_backup.restore_install_backup(bad_bak)
    assert rep_bad.failed and "unsafe backupRel" in rep_bad.failed[0]

    fresh_state = tmp_path / "fresh-state"
    fresh_state.mkdir()
    plan_small = install_backup.InstallPlan(project=proj, scope="project", entries=[install_backup.PlanEntry(path="AGENTS.md", scope="project", op="modify", kind="merged-block", existed=True, size_before=7)])
    with mock.patch("shutil.disk_usage", return_value=shutil.disk_usage(tmp_path)._replace(free=1024)):
        with pytest.raises(install_backup.BackupGuardError):
            install_backup.create_install_backup(plan_small, state_root=fresh_state)
    assert not (fresh_state / "backups").exists()

    # 3. scheduled-job entries are backed up & restored
    sched = tmp_path / "home" / "sched.service"
    sched.parent.mkdir(parents=True)
    sched.write_text("old-service\n", encoding="utf-8")
    sched_plan = install_backup.InstallPlan(
        project=proj,
        scope="user",
        entries=[install_backup.PlanEntry(path=str(sched), scope="user", op="modify", kind="scheduled-job", existed=True, size_before=12)],
    )
    assert len(sched_plan.backup_candidates()) == 1
    sched_bak = install_backup.create_install_backup(sched_plan, backup_dir=tmp_path / "sched-bak")
    sched.write_text("mutated-service\n", encoding="utf-8")
    sched_rep = install_backup.restore_install_backup(sched_bak.backup_dir)
    assert not sched_rep.failed
    assert sched.read_text(encoding="utf-8") == "old-service\n"

    # 4. Real subprocess SIGTERM invokes _SigTermAbort rollback & exits 143
    sig_proj = tmp_path / "sigterm-proj"
    sig_proj.mkdir()
    (sig_proj / "package.json").write_text("{}\n", encoding="utf-8")
    (sig_proj / "AGENTS.md").write_text("# sig-orig\n", encoding="utf-8")
    ready_flag, script = tmp_path / "sig-ready", tmp_path / "sig_driver.py"
    script.write_text(f"import importlib.util,io,pathlib,sys,threading\nfrom unittest import mock\nsys.path.insert(0,{str(ROOT)!r})\nspec=importlib.util.spec_from_file_location('ce_boot_sig',{str(ROOT/'installer'/'bootstrap.py')!r})\nboot=importlib.util.module_from_spec(spec);spec.loader.exec_module(boot)\nproj=pathlib.Path({str(sig_proj)!r})\ninstaller=mock.Mock()\ndef slow_install(p,*_a,**_k):\n    (pathlib.Path(p)/'AGENTS.md').write_text('# mutated-sigterm\\n',encoding='utf-8')\n    pathlib.Path({str(ready_flag)!r}).write_text('1',encoding='utf-8')\n    threading.Event().wait(30)\ninstaller.install_with_dependencies.side_effect=slow_install\nargs=mock.Mock(_resolved_scope='project',allow_non_project=False,allow_downgrade=False,keep_backup=False,overwrite_edits=False,skip_pack_post_install=True,_resolved_hosts=('grok',),_user_scope=False)\nwith mock.patch.object(boot,'resolve_latest',return_value=('a'*40,'main')),mock.patch.object(boot,'download_source',return_value=pathlib.Path({str(ROOT)!r})),mock.patch.object(boot,'load_installer',return_value=installer),mock.patch.object(boot,'install_user_layer',create=True):\n    try: boot.install_latest(proj,repository='ShaftHQ/chaosengine-harness',branch='main',opener=mock.Mock(),reporter=boot.InstallReporter(stream=io.StringIO()),install_args=args,check_project=True)\n    except KeyboardInterrupt as exc: raise SystemExit(getattr(exc,'signal_exit_code',130))\n", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        import threading
        import time as _t
        waiter = threading.Event()
        deadline = _t.time() + 15
        while _t.time() < deadline and not ready_flag.is_file():
            if proc.poll() is not None:
                break
            waiter.wait(0.05)
        assert ready_flag.is_file(), proc.communicate(timeout=5)
        os.kill(proc.pid, signal.SIGTERM)
        out, err = proc.communicate(timeout=15)
        assert proc.returncode == 143, (out, err)
        assert (sig_proj / "AGENTS.md").read_text(encoding="utf-8") == "# sig-orig\n"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
    # 5. Broken symlink traversal escaping project must be rejected
    outside = tmp_path / "outside-target"
    (sig_proj / "broken-esc").symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        install_backup._resolve_entry_path(sig_proj, "broken-esc/sub/file.txt", scope="project")
