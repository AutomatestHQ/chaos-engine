"""Trial-set qualification reads the outcome ledger. It does not run a model."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root  # noqa: E402


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


GATE = load("ce_delegation_qualify_374", hooks_root(ROOT) / "delegation_gate.py")

BRIEF = "\n".join(
    [
        "goal: qualify the trial set",
        "file scope: hooks/delegation_gate.py",
        "preserve: rung order",
        "acceptance: qualified at k=3",
        "test command: python3 -m pytest -q tests/scripts/test_delegation_qualify_374.py",
        "stop: stop when the qualify tests pass",
    ]
)


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "skills" / "chaos-engine").mkdir(parents=True)
    (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
    return root


def _call(argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "stdout", out)
        patch.setattr(sys, "stderr", err)
        code = GATE.main(argv)
    return code, out.getvalue(), err.getvalue()


def _record(root: Path, brief: Path, **extra: str) -> tuple[int, str, str]:
    argv = ["record", "--rung", extra.get("rung", "free"), "--effort", "high", "--free", "selected", "--why", "reachable free writer", "--brief", str(brief), "--root", str(root), ]
    if extra.get("task_class"):
        argv.extend(["--task-class", extra["task_class"]])
    return _call(argv)


def _seed(root: Path, brief: Path, verdict: str, *, task_class: str, trial: str, evidence: str = "") -> None:
    code, _out, err = _record(root, brief)
    assert code == 0, err
    argv = ["outcome", "--verdict", verdict, "--task", task_class, "--task-class", task_class, "--trial-set", "fresh-workspace", "--trial", trial, "--root", str(root), ]
    if evidence:
        argv.extend(["--evidence", evidence])
    code, _out, err = _call(argv)
    assert code == 0, err


def _qualify(root: Path, task_class: str) -> tuple[int, str, str]:
    return _call(["qualify", "--task-class", task_class, "--root", str(root)])


def test_three_matches_on_one_brief_are_qualified(tmp_path: Path) -> None:
    root = _project(tmp_path)
    brief = root / "brief.md"
    brief.write_text(BRIEF, encoding="utf-8")
    for index in range(3):
        _seed(root, brief, "match", task_class="parser", trial=f"t{index}", evidence="test:ok")
    code, out, err = _qualify(root, "parser")
    assert code == 0, err
    assert out.splitlines()[0] == "qualified"
    assert "qualified at k=3" in out
    assert "reliable" not in out.casefold()
    assert "pass_pow_k=1" in out
    assert "flakiness=0" in out
    assert "k=3" in out


def test_two_of_three_matches_are_not_qualified(tmp_path: Path) -> None:
    root = _project(tmp_path)
    brief = root / "brief.md"
    brief.write_text(BRIEF, encoding="utf-8")
    _seed(root, brief, "match", task_class="parser", trial="a", evidence="test:ok")
    _seed(root, brief, "match", task_class="parser", trial="b", evidence="test:ok")
    _seed(root, brief, "close", task_class="parser", trial="c")
    code, out, err = _qualify(root, "parser")
    assert code == 0, err
    assert out.splitlines()[0] == "not-qualified"
    assert "pass_pow_k=0" in out
    assert "flakiness=1" in out


def test_two_matches_are_insufficient(tmp_path: Path) -> None:
    root = _project(tmp_path)
    brief = root / "brief.md"
    brief.write_text(BRIEF, encoding="utf-8")
    _seed(root, brief, "match", task_class="parser", trial="a", evidence="test:ok")
    _seed(root, brief, "match", task_class="parser", trial="b", evidence="test:ok")
    code, out, err = _qualify(root, "parser")
    assert code == 0, err
    assert out.splitlines()[0] == "insufficient-trials"
    assert "k=2" in out


def test_changed_brief_is_not_qualified(tmp_path: Path) -> None:
    root = _project(tmp_path)
    brief = root / "brief.md"
    for index, extra in enumerate(("one", "one", "two")):
        brief.write_text(BRIEF + "\n" + extra + "\n", encoding="utf-8")
        _seed(root, brief, "match", task_class="parser", trial=f"t{index}", evidence="test:ok")
    code, out, err = _qualify(root, "parser")
    assert code == 0, err
    assert out.splitlines()[0] == "not-qualified"
    assert "brief-changed" in out


def test_env_broken_row_is_listed_and_not_a_full_set(tmp_path: Path) -> None:
    root = _project(tmp_path)
    brief = root / "brief.md"
    brief.write_text(BRIEF, encoding="utf-8")
    _seed(root, brief, "match", task_class="parser", trial="a", evidence="test:ok")
    _seed(root, brief, "env-broken", task_class="parser", trial="broken-workspace")
    _seed(root, brief, "match", task_class="parser", trial="c", evidence="test:ok")
    code, out, err = _qualify(root, "parser")
    assert code == 0, err
    assert out.splitlines()[0] == "insufficient-trials"
    assert "broken-workspace" in out
    assert "env-broken" in out


def test_record_warns_once_when_the_class_is_unqualified(tmp_path: Path) -> None:
    root = _project(tmp_path)
    brief = root / "brief.md"
    brief.write_text(BRIEF, encoding="utf-8")
    code, out, err = _record(root, brief, task_class="parser")
    assert code == 0, err
    assert err.strip().count("\n") == 0
    assert "unqualified rung" in err
    receipt = json.loads(GATE.receipt_path(root).read_text(encoding="utf-8"))
    assert receipt["rung"] == "free"
    for index in range(3):
        _seed(root, brief, "match", task_class="parser", trial=f"q{index}", evidence="test:ok")
    code, _out, err = _record(root, brief, task_class="parser")
    assert code == 0
    assert "unqualified rung" not in err
    assert GATE.RUNGS == ("free", "ask", "paid", "direct")


def test_qualify_uses_the_eval_suite_metrics() -> None:
    gate_path = hooks_root(ROOT) / "delegation_gate.py"
    parts_dir = gate_path.parent / "delegation_gate_parts"
    source = "".join([gate_path.read_text(encoding="utf-8"), *(p.read_text(encoding="utf-8") for p in (sorted(parts_dir.glob("*.py")) if parts_dir.is_dir() else ()))])
    assert "chaos_engine_harness_eval_suite" in source
    assert "pass_pow_k" in source
    assert "flakiness" in source


def test_user_payload_ships_runtime_ci_scripts_and_runs_qualify_and_ce_version(tmp_path: Path) -> None:
    """Installed user-layer payload includes scripts/ci helpers needed at runtime."""
    import os
    import subprocess
    from runtime import user_layer

    payload = tmp_path / "payload" / "deadbeef"
    user_layer._copy_payload(ROOT, payload)
    for rel in ("scripts/ci/chaos_engine_harness_eval_suite.py", "scripts/ci/ce_version.py", "scripts/ci/env_doctor.py"):
        assert (payload / rel).is_file(), rel

    proj, home = tmp_path / "proj", tmp_path / "home"
    (proj / ".git").mkdir(parents=True)
    home.mkdir()
    strip = {"PYTHONPATH", "CHAOS_ENGINE_DERIVED_VERSION", "CHAOS_ENGINE_USER_PAYLOAD"}
    env = {
        **{k: v for k, v in os.environ.items() if k not in strip},
        "HOME": str(home), "XDG_DATA_HOME": str(home / "data"), "XDG_STATE_HOME": str(home / "state"),
        "CHAOS_ENGINE_USER_DIR": str(home / "data"), "CHAOS_ENGINE_STATE_DIR": str(home / "state"),
        "CHAOS_ENGINE_USER_HOME": str(home), "CHAOS_ENGINE_SHAFT_AUTO_TOOLS": "0", "CHAOS_ENGINE_OFFLINE": "1",
    }
    tool = str(payload / "tool.py")
    run = lambda *a: subprocess.run([sys.executable, *a], cwd=proj, env=env, capture_output=True, text=True, check=False)
    qualify = run(tool, "delegation", "qualify", "--task-class", "epic", "--root", str(proj))
    assert qualify.returncode == 0, qualify.stderr + qualify.stdout
    assert qualify.stdout.splitlines()[0] == "insufficient-trials"
    ce_ver = run(tool, "ce-version", "read")
    assert ce_ver.returncode == 0, ce_ver.stderr + ce_ver.stdout
    assert ce_ver.stdout.strip() == (payload / "VERSION").read_text(encoding="utf-8").strip()
    ce_chk = run(tool, "ce-version", "check", "--root", str(payload))
    assert ce_chk.returncode == 0, ce_chk.stderr + ce_chk.stdout
    assert "ce_version: pass" in ce_chk.stdout
    env_doc = run(str(payload / "scripts/ci/env_doctor.py"), "--help")
    assert env_doc.returncode == 0, env_doc.stderr + env_doc.stdout


def test_missing_eval_suite_gives_actionable_error(tmp_path: Path) -> None:
    import shutil

    hooks_dir = tmp_path / "overlay" / "hooks"
    shutil.copytree(hooks_root(ROOT), hooks_dir)
    mod = load("ce_dg_missing_eval", hooks_dir / "delegation_gate.py")
    with pytest.raises(FileNotFoundError, match="reinstall or upgrade ChaosEngine"):
        mod.qualify_report([], "epic")
