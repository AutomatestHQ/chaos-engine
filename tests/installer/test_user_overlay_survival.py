"""REQ-2: overlay bytes survive install.sh / install.ps1 lifecycle steps."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "installer"))
from bash_path import posix_bash  # noqa: E402


def _script(project: Path, args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    env = dict(env)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if os.name == "nt":
        command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "install.ps1"), *args, ]
    else:
        command = [posix_bash(), str(ROOT / "install.sh"), *args]
    # Default install.scope is user (#595); bootstrap installs need project
    # overlay. Lifecycle subcommands (doctor/rollback/…) reject --scope.
    subcommands = {"install", "repair", "status", "doctor", "rollback", "uninstall", "addons", "explain", "bundle", "cache", "init", "upgrade", "verify", "restore-edits", "config", "restore", "instructions", }
    if "--scope" not in args and not (args and args[0] in subcommands):
        command.extend(["--scope", "project"])
    return subprocess.run(command, cwd=project, env=env, capture_output=True, encoding="utf-8", timeout=300, check=False, )


def _env(cache: Path, source: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "CI": "1",
            "CHAOS_ENGINE_SKIP_TOOLS": "1",
            "CHAOS_ENGINE_NO_INPUT": "1",
            "CHAOS_ENGINE_LOCAL_CLONE": str(source),
            "CHAOS_ENGINE_FIXTURE_ORIGIN": "http://127.0.0.1:1",
            "CHAOS_ENGINE_CACHE_DIR": str(cache),
            "CHAOS_ENGINE_USER_HOME": str(cache / "home"),
        }
    )
    return env


def _stage_source(tmp_path: Path) -> Path:
    destination = tmp_path / "source"
    shutil.copytree(ROOT, destination, ignore=shutil.ignore_patterns(".git", "__pycache__", ".chaos-engine-state", ".pytest_cache"), symlinks=True, )
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=destination, check=True)
    subprocess.run(["git", "config", "user.email", "overlay@example.invalid"], cwd=destination, check=True)
    subprocess.run(["git", "config", "user.name", "Overlay"], cwd=destination, check=True)
    subprocess.run(["git", "add", "-A"], cwd=destination, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=destination, check=True)
    return destination


def _commit(source: Path, message: str) -> str:
    subprocess.run(["git", "add", "-A"], cwd=source, check=True)
    subprocess.run(["git", "commit", "-qm", message], cwd=source, check=True)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=source, check=True, capture_output=True, text=True).stdout.strip()


def _manifest(root: Path) -> list[tuple[str, str, str]]:
    import runtime.user_overlay as user_overlay

    return user_overlay.hash_manifest(root)


def _fill(root: Path) -> str:
    """50 files, mixed line endings, and a symlink when the OS allows one."""
    note = ""
    for index in range(49):
        path = root / "knowledge" / "app" / f"file-{index}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        ending = b"\r\n" if index % 2 else b"\n"
        path.write_bytes(f"fact {index}".encode() + ending)
    link = root / "skills" / "linked.md"
    link.parent.mkdir(parents=True, exist_ok=True)
    target = root / "knowledge" / "app" / "file-0.md"
    try:
        if link.exists() or link.is_symlink():
            link.unlink()
        link.symlink_to(target)
    except OSError:
        note = "skipped: symlink-unsupported"
        link.write_bytes(b"regular\n")
    return note


def _write_sha(root: Path, checksum_file: Path) -> None:
    lines = []
    for path in sorted(item for item in root.rglob("*") if item.is_file() and not item.is_symlink()):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.relative_to(root).as_posix()}")
    checksum_file.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _check_sha(root: Path, checksum_file: Path) -> None:
    if shutil.which("sha256sum") is None:
        for line in checksum_file.read_text(encoding="utf-8").splitlines():
            digest, relative = line.split("  ", 1)
            assert hashlib.sha256((root / relative).read_bytes()).hexdigest() == digest
        return
    completed = subprocess.run(["sha256sum", "-c", str(checksum_file)], cwd=root, capture_output=True, text=True, check=False, )
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_org_hub_config_and_lessons_survive_lifecycle(tmp_path: Path):
    """#474 REQ-11 (#465 carve-out): org-hub.json byte-identical; org-lessons/ preserved."""
    import runtime.user_overlay as user_overlay

    source = _stage_source(tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    env = _env(tmp_path / "cache", source)
    overlay = project / ".chaos-engine-user"
    overlay.mkdir()
    org_hub = overlay / "org-hub.json"
    org_hub_bytes = (
        b'{\n  "schema": 1,\n  "hubId": "myorg",\n  "url": "https://github.com/myorg/lessons-hub.git",\n'
        b'  "branch": "main",\n  "packRef": "latest-tag",\n  "contribute": true,\n  "consume": true,\n'
        b'  "requireSigned": false,\n  "allowEnforce": false,\n  "syncOnUpgrade": true,\n  "allowedHosts": []\n}\n'
    )
    org_hub.write_bytes(org_hub_bytes)
    # prefilled synced org-lessons pack
    lessons = overlay / "org-lessons" / "myorg" / "lessons"
    lessons.mkdir(parents=True)
    lesson = lessons / "ol-0123abcd.md"
    lesson.write_text("---\nschema: 1\nid: \"ol-0123abcd\"\n---\nSynced org lesson body.\n", encoding="utf-8", )
    pack = overlay / "org-lessons" / "myorg" / "PACK.json"
    pack.write_text('{"schema": 1, "packVersion": "1", "harnessMinVersion": "0.0.0", "active": [], "retired": []}\n', encoding="utf-8")
    baseline = _manifest(overlay)
    org_lessons_baseline = _manifest(overlay / "org-lessons")

    def assert_org_intact(stage: str) -> None:
        assert org_hub.is_file() and org_hub.read_bytes() == org_hub_bytes, stage
        assert lesson.is_file(), stage
        assert _manifest(overlay / "org-lessons") == org_lessons_baseline, stage
        assert user_overlay.receipt_overlay_hits(project) == [], stage
        for path in project.rglob("*receipt*.json"):
            if path.is_file():
                assert ".chaos-engine-user" not in path.read_text(encoding="utf-8"), (stage, path)

    installed = _script(project, ["--hosts", "grok"], env)
    assert installed.returncode == 0, installed.stderr[-2000:]
    assert_org_intact("install")

    (source / "VERSION").write_text((source / "VERSION").read_text(encoding="utf-8") + "\n", encoding="utf-8")
    _commit(source, "newer")
    upgraded = _script(project, ["--hosts", "grok"], env)
    assert upgraded.returncode == 0, upgraded.stderr[-2000:]
    assert_org_intact("upgrade")

    rolled = _script(project, ["rollback"], env)
    assert rolled.returncode == 0, rolled.stderr[-2000:]
    assert_org_intact("rollback")

    removed = _script(project, ["uninstall"], env)
    assert removed.returncode == 0, removed.stderr[-2000:]
    assert_org_intact("uninstall")

    reinstalled = _script(project, ["--hosts", "grok"], env)
    assert reinstalled.returncode == 0, reinstalled.stderr[-2000:]
    assert_org_intact("reinstall")
    assert user_overlay.receipt_overlay_hits(project) == []


def test_user_overlay_survives_lifecycle(tmp_path: Path):
    source = _stage_source(tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    env = _env(tmp_path / "cache", source)
    overlay = project / ".chaos-engine-user"
    overlay.mkdir()
    (overlay / "README.md").write_bytes(b"prefilled\n")
    (overlay / "instructions").mkdir()
    (overlay / "instructions" / "local.md").write_text("marker: overlay-rule-465\nkeep this instruction\n", encoding="utf-8", )
    checksum = tmp_path / "overlay.sha256"
    _write_sha(overlay, checksum)
    installed = _script(project, ["--hosts", "grok"], env)
    assert installed.returncode == 0, installed.stderr[-2000:] + installed.stdout[-2000:]
    _check_sha(overlay, checksum)
    assert (overlay / "README.md").read_bytes() == b"prefilled\n"
    receipt_paths = [path for path in project.rglob("*receipt*.json") if path.is_file()]
    hosts_receipt = project / ".chaos-engine-hosts.json"
    if hosts_receipt.is_file():
        receipt_paths.append(hosts_receipt)
    assert receipt_paths
    for path in receipt_paths:
        assert ".chaos-engine-user" not in path.read_text(encoding="utf-8"), path
    note = _fill(overlay)
    if note:
        assert note == "skipped: symlink-unsupported"
    baseline = _manifest(overlay)
    skill = project / ".chaos-engine" / "skills" / "chaos-engine" / "SKILL.md"
    original = skill.read_bytes()
    skill.chmod(skill.stat().st_mode | 0o200)
    skill.write_bytes(original + b"\nlocal edit\n")
    doctor = _script(project, ["doctor"], env)
    assert "core-edited:" in doctor.stdout
    assert ".chaos-engine-user/instructions/" in doctor.stdout
    assert "warn" in doctor.stdout
    assert doctor.returncode == 0, doctor.stdout[-1500:] + doctor.stderr[-1500:]
    # A drifted core is not kept as a rollback generation. Restore it before upgrade.
    skill.chmod(skill.stat().st_mode | 0o200)
    skill.write_bytes(original)
    (source / "VERSION").write_text((source / "VERSION").read_text(encoding="utf-8") + "\n", encoding="utf-8")
    _commit(source, "newer")
    upgraded = _script(project, ["--hosts", "grok"], env)
    assert upgraded.returncode == 0, upgraded.stderr[-2000:]
    assert skill.read_bytes() == original or b"local edit" not in skill.read_bytes()
    manifest = json.loads((project / ".chaos-engine" / "manifest.json").read_text(encoding="utf-8"))
    relative = "skills/chaos-engine/SKILL.md"
    assert manifest["files"][relative] == hashlib.sha256(skill.read_bytes()).hexdigest()
    assert _manifest(overlay) == baseline
    entry = subprocess.run([sys.executable, str(project / ".chaos-engine" / "tool.py"), "entry", "--project", str(project)], cwd=project, env=env, capture_output=True, text=True, check=False, )
    assert "marker: overlay-rule-465" in entry.stdout
    assert "keep this instruction" not in entry.stdout
    rolled = _script(project, ["rollback"], env)
    assert rolled.returncode == 0, rolled.stderr[-2000:]
    assert _manifest(overlay) == baseline
    pointer = project / ".chaos-engine-state" / "user-overlay-pointer.md"
    removed = _script(project, ["uninstall"], env)
    assert removed.returncode == 0, removed.stderr[-2000:]
    assert _manifest(overlay) == baseline
    assert not pointer.exists()
    reinstalled = _script(project, ["--hosts", "grok"], env)
    assert reinstalled.returncode == 0, reinstalled.stderr[-2000:]
    assert _manifest(overlay) == baseline
    repaired = _script(project, ["repair", "--component", "skills"], env)
    assert repaired.returncode == 0, repaired.stderr[-2000:] + repaired.stdout[-1500:]
    assert _manifest(overlay) == baseline
