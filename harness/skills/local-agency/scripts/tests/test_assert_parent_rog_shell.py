"""Smoke tests for assert_parent_rog_shell (#6051)."""

from __future__ import annotations

import importlib.util
import json
import socket
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
ASSERT = SCRIPTS / "assert_parent_rog_shell.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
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


def test_script_runs_and_emits_json():
    proc = subprocess.run(
        [sys.executable, str(ASSERT), "--json-only"],
        check=False,
        capture_output=True,
        text=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["gate"] == "rog-freetoken"
    assert "platform_gap" in payload
    assert payload["issue"] == "#6051"
    # On ROG expect 0; on box expect 2
    host = socket.gethostname().lower()
    if "rog" in host:
        assert proc.returncode == 0
        assert payload.get("state") == "READY"
    else:
        assert proc.returncode == 2
        assert payload.get("parent_required") is True


DISPATCH = SCRIPTS / "dispatch.py"
_MARKERS = (
    "goal: touch a file",
    "file scope: out.txt",
    "preserve: tests",
    "acceptance: file exists",
    "test command: the check",
    "stop: after the check",
)


def _load_dispatch():
    return _load("dispatch_543", DISPATCH)


def _brief(files: str, verify: str) -> str:
    return "\n".join((*_MARKERS, files, f"VERIFY: {verify}")) + "\n"


def _launch(brief: Path, worktree: Path, writer: str, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(DISPATCH),
            "launch",
            "--brief",
            str(brief),
            "--worktree",
            str(worktree),
            "--writer",
            writer,
            *extra,
        ],
        check=False,
        capture_output=True,
        text=True,
    )


def test_launch_missing_field_exits_2_before_writer(tmp_path: Path) -> None:
    marker = tmp_path / "spawned"
    writer = f"{sys.executable} -c \"from pathlib import Path; Path({str(marker)!r}).write_text('1')\""
    brief = tmp_path / "brief.md"
    brief.write_text(_brief("FILES out.txt", "python3 -c \"print(1)\"") .replace("FILES out.txt\n", ""), encoding="utf-8")
    missing_files = _launch(brief, tmp_path, writer)
    assert missing_files.returncode == 2
    assert "FILES" in missing_files.stderr
    assert "VERIFY" not in missing_files.stderr
    assert not marker.exists()
    assert not (tmp_path / ".chaos-engine-state" / "delegation-receipt.json").exists()

    brief.write_text("\n".join(_MARKERS) + "\nFILES out.txt\n", encoding="utf-8")
    missing_verify = _launch(brief, tmp_path, writer)
    assert missing_verify.returncode == 2
    assert "VERIFY" in missing_verify.stderr
    assert "FILES" not in missing_verify.stderr

    brief.write_text("do the work\n", encoding="utf-8")
    missing_both = _launch(brief, tmp_path, writer)
    assert missing_both.returncode == 2
    assert "FILES" in missing_both.stderr
    assert "VERIFY" in missing_both.stderr
    assert not marker.exists()


def test_launch_missing_fields_does_not_resolve_a_model(tmp_path: Path, monkeypatch) -> None:
    dispatch = _load_dispatch()

    def boom(*_args, **_kwargs):
        raise AssertionError("model")

    monkeypatch.setattr(dispatch, "resolve_local", boom)
    monkeypatch.setattr(dispatch, "urlopen", boom)
    brief = tmp_path / "brief.md"
    brief.write_text("VERIFY: true\n", encoding="utf-8")
    assert dispatch.main(["launch", "--brief", str(brief), "--worktree", str(tmp_path), "--writer", "true"]) == 2
    assert dispatch.main(["chat", "--prompt", "do the work"]) == 2


def test_launch_then_wait_is_the_round(tmp_path: Path) -> None:
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True, text=True)
    verify = f'{sys.executable} -c "print(1)"'
    writer = (
        f"{sys.executable} -c \"from pathlib import Path; Path('out.txt').write_text('x')\""
    )
    brief = tmp_path / "brief.md"
    brief.write_text(_brief("FILES out.txt", verify), encoding="utf-8")
    before = set(Path("/tmp").glob("ce-launch*")) | set(Path("/tmp").glob("ce-watch*"))
    calls = ["launch"]
    launched = _launch(brief, tmp_path, writer)
    assert launched.returncode == 0, launched.stderr
    writer_id = launched.stdout.strip()
    assert writer_id
    calls.append("wait")
    waited = subprocess.run(
        [
            sys.executable,
            str(DISPATCH),
            "wait",
            writer_id,
            "--worktree",
            str(tmp_path),
            "--stall-seconds",
            "5",
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert calls == ["launch", "wait"]
    assert waited.returncode == 0, waited.stderr
    verdict = json.loads(waited.stdout)
    assert verdict["exit"] == 0
    assert verdict["stalled"] is False
    assert verdict["verify_rc"] == 0
    assert "out.txt" in verdict["files_changed"]
    assert "diffstat" in verdict
    receipt = json.loads((tmp_path / ".chaos-engine-state" / "delegation-receipt.json").read_text(encoding="utf-8"))
    assert receipt["rung"] == "free"
    assert receipt["free"] == "selected"
    state = tmp_path / ".chaos-engine-state" / "writers" / writer_id
    assert (state / "brief.md").is_file()
    assert (state / "log").is_file()
    assert (state / "pid").is_file()
    assert (state / "verdict.json").is_file()
    after = set(Path("/tmp").glob("ce-launch*")) | set(Path("/tmp").glob("ce-watch*"))
    assert before == after
    assert not any("watch" in path.name for path in state.rglob("*"))


def test_writer_crash_fails_and_stall_completes(tmp_path: Path) -> None:
    brief = tmp_path / "brief.md"
    brief.write_text(_brief("FILES out.txt", f'{sys.executable} -c "print(1)"'), encoding="utf-8")
    crashed = _launch(brief, tmp_path, f'{sys.executable} -c "import sys; sys.exit(3)"')
    assert crashed.returncode == 0, crashed.stderr
    crash_id = crashed.stdout.strip()
    crash_wait = subprocess.run(
        [sys.executable, str(DISPATCH), "wait", crash_id, "--worktree", str(tmp_path), "--stall-seconds", "5"],
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert crash_wait.returncode == 3
    assert json.loads(crash_wait.stdout)["stalled"] is False

    stalled = _launch(brief, tmp_path, f'{sys.executable} -c "import time; time.sleep(30)"')
    assert stalled.returncode == 0, stalled.stderr
    stall_id = stalled.stdout.strip()
    stall_wait = subprocess.run(
        [sys.executable, str(DISPATCH), "wait", stall_id, "--worktree", str(tmp_path), "--stall-seconds", "1"],
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert stall_wait.returncode == 0, stall_wait.stderr
    body = json.loads(stall_wait.stdout)
    assert body["stalled"] is True
    assert body["exit"] is None


def test_launch_rejects_whole_long_file_before_spawn(tmp_path: Path) -> None:
    long_file = tmp_path / "big.py"
    long_file.write_text("x = 1\n" * 501, encoding="utf-8")
    marker = tmp_path / "spawned"
    writer = f"{sys.executable} -c \"from pathlib import Path; Path({str(marker)!r}).write_text('1')\""
    brief = tmp_path / "brief.md"
    brief.write_text(_brief("FILES big.py", f'{sys.executable} -c "print(1)"'), encoding="utf-8")
    result = _launch(brief, tmp_path, writer)
    assert result.returncode == 2
    assert "whole file" in result.stderr
    assert not marker.exists()


if __name__ == "__main__":
    test_script_runs_and_emits_json()
    print("ok")
