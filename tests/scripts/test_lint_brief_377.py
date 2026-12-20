"""lint-brief is advisory. It does not change brief_ok and it does not block record."""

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

GATE = load("ce_delegation_lint_brief_377", hooks_root(ROOT) / "delegation_gate.py")

MARKERS = "\n".join(
    ["goal: lint the brief", "file scope: hooks/delegation_gate.py", "preserve: brief_ok", "acceptance: warnings only", "test command: python3 -m pytest -q tests/scripts/test_lint_brief_377.py", "stop: stop when lint stays advisory", ]
)

HEADING = "# Don't traps and known failure\n"
FENCE = "```\npytest -q\n```\nexpect exit 0\n"
SERVER = "Run the dev server in the background.\n"
VERIFY = "# verify-before-done\n`pytest -q tests/scripts/test_lint_brief_377.py`\n"

NO_HEADING = "no heading containing don't, traps, or known failure"
NO_EXPECT = "fenced command with no expect, should see, or exit 0 within the next 3 lines"
NO_BACKGROUND = "serve, dev server, watch, or npm start mentioned with no background instruction"
NO_VERIFY = "no verify-before-done block naming a command"

def _project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "skills" / "chaos-engine").mkdir(parents=True)
    (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
    return root

def _lint(path: Path) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "stdout", out)
        patch.setattr(sys, "stderr", err)
        code = GATE.main(["lint-brief", str(path)])
    return code, out.getvalue(), err.getvalue()

def test_each_fixture_emits_only_its_warning(tmp_path: Path) -> None:
    fixtures = {
        NO_HEADING: "# Notes\n" + FENCE + SERVER + VERIFY,
        NO_EXPECT: HEADING + "```\npytest -q\n```\nthen continue later\n\n\n" + SERVER + VERIFY,
        NO_BACKGROUND: HEADING + FENCE + "Start npm start before the checks.\n" + VERIFY,
        NO_VERIFY: HEADING + FENCE + SERVER + "# done\nLook at the diff.\n",
    }
    for warning, text in fixtures.items():
        path = tmp_path / "brief.md"
        path.write_text(text, encoding="utf-8")
        code, out, err = _lint(path)
        assert code == 0, err
        assert out.strip() == warning

def test_complete_brief_is_silent(tmp_path: Path) -> None:
    path = tmp_path / "brief.md"
    path.write_text(HEADING + FENCE + SERVER + VERIFY, encoding="utf-8")
    code, out, err = _lint(path)
    assert code == 0, err
    assert out.strip() == ""
    assert err.strip() == ""

def test_record_and_brief_ok_ignore_lint(tmp_path: Path) -> None:
    root = _project(tmp_path)
    path = root / "brief.md"
    path.write_text(MARKERS + "\n# Notes\n", encoding="utf-8")
    assert GATE.brief_ok(path.read_text(encoding="utf-8")) is True
    out = io.StringIO()
    err = io.StringIO()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "stdout", out)
        patch.setattr(sys, "stderr", err)
        code = GATE.main(["record", "--rung", "free", "--effort", "high", "--free", "selected", "--why", "reachable free writer", "--brief", str(path), "--root", str(root), ])
    assert code == 0
    assert err.getvalue().strip() == ""
    assert out.getvalue().strip().endswith("delegation-receipt.json")
    receipt = json.loads(GATE.receipt_path(root).read_text(encoding="utf-8"))
    assert receipt["brief_ok"] is True
    lint_code, lint_out, _lint_err = _lint(path)
    assert lint_code == 0
    assert NO_HEADING in lint_out
