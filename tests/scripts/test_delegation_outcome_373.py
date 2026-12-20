"""Outcome ledger for a delegation receipt. The ledger records; it does not gate."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import execution_workflows_corpus, hooks_root, references_root  # noqa: E402

def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

GATE = load("ce_delegation_outcome_373", hooks_root(ROOT) / "delegation_gate.py")

BRIEF = "\n".join(
    [
        "goal: land the outcome row",
        "file scope: hooks/delegation_gate.py",
        "preserve: the ladder text",
        "acceptance: one jsonl row",
        "test command: python3 -m pytest -q tests/scripts/test_delegation_outcome_373.py",
        "stop: stop after the ledger tests pass",
    ]
)

def _project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "skills" / "chaos-engine").mkdir(parents=True)
    (root / "skills" / "chaos-engine" / "SKILL.md").write_text("x", encoding="utf-8")
    return root

def _brief(root: Path, name: str = "brief.md", text: str = BRIEF) -> Path:
    path = root / name
    path.write_text(text, encoding="utf-8")
    return path

def _record(root: Path, brief: Path, **extra: str) -> int:
    argv = ["record", "--rung", extra.get("rung", "free"), "--effort", extra.get("effort", "high"), "--free", extra.get("free", "selected"), "--why", extra.get("why", "reachable free writer"), "--brief", str(brief), "--root", str(root), ]
    if "prior" in extra:
        argv.extend(["--prior", extra["prior"]])
    if extra.get("mechanical") == "1":
        argv.append("--mechanical")
    return GATE.main(argv)

def _rows(root: Path) -> list[dict]:
    path = root / GATE.OUTCOMES_NAME
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows

def _outcome(root: Path, *args: str) -> tuple[int, str, str]:
    err = io.StringIO()
    out = io.StringIO()
    argv = ["outcome", *args, "--root", str(root)]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "stdout", out)
        patch.setattr(sys, "stderr", err)
        code = GATE.main(argv)
    return code, out.getvalue(), err.getvalue()

def test_miss_appends_one_row_with_rung_and_brief_hash(tmp_path: Path) -> None:
    root = _project(tmp_path)
    brief = _brief(root)
    assert _record(root, brief) == 0
    code, _out, err = _outcome(root, "--verdict", "miss", "--task", "t1", "--divergence", "stalled at step 4", )
    assert code == 0, err
    rows = _rows(root)
    assert len(rows) == 1
    assert rows[0]["rung"] == "free"
    assert rows[0]["brief_sha256"] == hashlib.sha256(brief.read_bytes()).hexdigest()
    assert rows[0]["effort"] == "high"
    assert rows[0]["free"] == "selected"
    assert rows[0]["mechanical"] is False
    assert rows[0]["tier"] == "cheapest"
    assert rows[0]["brief"]
    assert isinstance(rows[0]["recorded_at"], (int, float))
    assert rows[0]["divergence"] == "stalled at step 4"
    assert rows[0]["task"] == "t1"
    assert rows[0]["verdict"] == "miss"

def test_missing_receipt_exits_2(tmp_path: Path) -> None:
    root = _project(tmp_path)
    code, _out, err = _outcome(root, "--verdict", "miss", "--task", "t1", "--divergence", "none")
    assert code == 2
    assert "no receipt" in err

def test_expired_receipt_exits_2(tmp_path: Path) -> None:
    root = _project(tmp_path)
    brief = _brief(root)
    assert _record(root, brief) == 0
    path = GATE.receipt_path(root)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["recorded_at"] = time.time() - GATE.TTL_SECONDS - 5
    path.write_text(json.dumps(payload), encoding="utf-8")
    code, _out, err = _outcome(root, "--verdict", "miss", "--task", "t1", "--divergence", "late")
    assert code == 2
    assert "TTL" in err or "older" in err

def test_unknown_verdict_exits_2(tmp_path: Path) -> None:
    root = _project(tmp_path)
    brief = _brief(root)
    assert _record(root, brief) == 0
    code, _out, err = _outcome(root, "--verdict", "almost", "--task", "t1")
    assert code == 2
    assert "verdict" in err.casefold()

def test_match_without_evidence_names_the_delegate_report(tmp_path: Path) -> None:
    root = _project(tmp_path)
    brief = _brief(root)
    assert _record(root, brief) == 0
    code, _out, err = _outcome(root, "--verdict", "match", "--task", "t1")
    assert code == 2
    assert "delegate" in err.casefold()
    assert "not evidence" in err.casefold()
    assert _rows(root) == []

def test_missing_wall_and_tokens_are_null(tmp_path: Path) -> None:
    root = _project(tmp_path)
    brief = _brief(root)
    assert _record(root, brief) == 0
    code, _out, err = _outcome(root, "--verdict", "close", "--task", "t1", "--head", "abc")
    assert code == 0, err
    row = _rows(root)[0]
    assert row["wall_s"] is None
    assert row["tokens"] is None

def test_two_records_and_two_outcomes_keep_one_receipt(tmp_path: Path) -> None:
    root = _project(tmp_path)
    first = _brief(root, "one.md", BRIEF + "\nfirst\n")
    assert _record(root, first) == 0
    code, _out, err = _outcome(root, "--verdict", "miss", "--task", "t1", "--divergence", "one")
    assert code == 0, err
    second = _brief(root, "two.md", BRIEF + "\nsecond\n")
    assert _record(root, second, effort="max") == 0
    code, _out, err = _outcome(root, "--verdict", "match", "--task", "t1", "--evidence", "test:tests/scripts/test_delegation_outcome_373.py", "--wall-s", "3", "--tokens", "12", )
    assert code == 0, err
    rows = _rows(root)
    assert len(rows) == 2
    assert rows[0]["brief_sha256"] == hashlib.sha256(first.read_bytes()).hexdigest()
    assert rows[1]["brief_sha256"] == hashlib.sha256(second.read_bytes()).hexdigest()
    assert rows[1]["effort"] == "max"
    assert rows[1]["tokens"] == 12
    receipt_text = GATE.receipt_path(root).read_text(encoding="utf-8")
    receipt = json.loads(receipt_text)
    assert receipt["brief"].endswith("two.md")
    assert "verdict" not in receipt

def test_summary_counts_groups_and_unknown_tokens(tmp_path: Path) -> None:
    root = _project(tmp_path)
    brief = _brief(root)
    assert _record(root, brief) == 0
    assert _outcome(root, "--verdict", "miss", "--task", "t1", "--divergence", "a")[0] == 0
    assert (_outcome(root, "--verdict", "match", "--task", "t1", "--evidence", "log:delegate.log", "--tokens", "4", )[0] == 0)
    code, out, err = _outcome(root, "--summary")
    assert code == 0, err
    assert "rung=free effort=high mechanical=false count=2" in out
    assert "verdict=miss count=1" in out
    assert "verdict=match count=1" in out
    assert "tokens: unknown" in out
    assert len(_rows(root)) == 2

def test_prior_outcome_resolves_and_other_prior_is_unchanged(tmp_path: Path) -> None:
    root = _project(tmp_path)
    brief = _brief(root)
    assert _record(root, brief) == 0
    assert _outcome(root, "--verdict", "miss", "--task", "t1", "--divergence", "stalled")[0] == 0
    assert _record(root, brief, prior="outcome:1") == 0
    receipt = json.loads(GATE.receipt_path(root).read_text(encoding="utf-8"))
    assert "miss" in receipt["prior"]
    assert receipt["prior"] != "outcome:1"
    assert _record(root, brief, prior="stall at step 2") == 0
    receipt = json.loads(GATE.receipt_path(root).read_text(encoding="utf-8"))
    assert receipt["prior"] == "stall at step 2"
    assert _record(root, brief, prior="outcome:9") == 2

def test_free_text_fields_stay_within_200(tmp_path: Path) -> None:
    root = _project(tmp_path)
    brief = _brief(root)
    assert _record(root, brief) == 0
    code, _out, err = _outcome(root, "--verdict", "miss", "--task", "t1", "--divergence", "x" * 201, )
    assert code == 2
    assert "200" in err
    assert _outcome(root, "--verdict", "miss", "--task", "t1", "--divergence", "y" * 200)[0] == 0
    for row in _rows(root):
        for key, value in row.items():
            if isinstance(value, str) and key not in {"brief", "brief_sha256"}:
                assert len(value) <= 200

def test_ledger_path_stays_under_untracked_state(tmp_path: Path) -> None:
    assert GATE.OUTCOMES_NAME == ".chaos-engine-state/delegation-outcomes.jsonl"
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".chaos-engine-state/" in gitignore
    root = _project(tmp_path)
    brief = _brief(root)
    assert _record(root, brief) == 0
    assert _outcome(root, "--verdict", "broken", "--task", "t1")[0] == 0
    assert (root / ".chaos-engine-state" / "delegation-outcomes.jsonl").is_file()

def test_outcome_class_is_closed_and_other_needs_a_note(tmp_path: Path) -> None:
    root = _project(tmp_path)
    brief = _brief(root)
    assert _record(root, brief) == 0
    code, _out, err = _outcome(root, "--verdict", "miss", "--task", "t1", "--class", "invented")
    assert code == 2
    assert _rows(root) == []
    code, _out, err = _outcome(root, "--verdict", "miss", "--task", "t1", "--class", "other")
    assert code == 2
    assert "note" in err.casefold()
    code, _out, err = _outcome(root, "--verdict", "miss", "--task", "t1", "--class", "other", "--note", "parser split the flag", )
    assert code == 0, err
    assert _rows(root)[-1]["class"] == "other"
    assert _rows(root)[-1]["note"] == "parser split the flag"
    for name in ("skipped-step", "misread-step", "tool-misuse", "hard-part", "declared-done-unchecked", "lost-thread", "env-broken", ):
        code, _out, err = _outcome(root, "--verdict", "miss", "--task", "t1", "--class", name)
        assert code == 0, err
        assert _rows(root)[-1]["class"] == name

def test_class_table_maps_each_class_to_a_brief_fix() -> None:
    text = execution_workflows_corpus(ROOT)
    for name in ("skipped-step", "misread-step", "tool-misuse", "hard-part", "declared-done-unchecked", "lost-thread", "env-broken", "other", ):
        assert name in text
    assert "brief fix" in text.casefold()
