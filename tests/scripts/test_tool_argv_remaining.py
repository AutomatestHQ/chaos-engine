"""Argv surface for brain, pr watch, and delegation report."""

from __future__ import annotations

import importlib
import json
import socket
import sys
import urllib.request
from pathlib import Path

import pytest

import tool

ROOT = Path(__file__).resolve().parents[2]

def test_brain_and_status_print_off_without_a_socket(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    calls: list[str] = []

    def refuse(*_args: object, **_kwargs: object) -> None:
        calls.append("network")
        raise AssertionError("network")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["tool.py", "brain"])
    assert tool.main() == 0
    assert capsys.readouterr().out == "off\n"
    monkeypatch.setattr(sys, "argv", ["tool.py", "brain", "status"])
    assert tool.main() == 0
    assert capsys.readouterr().out == "off\n"
    assert calls == []

def test_pr_watch_passes_parser_argv_and_help_skips_network(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    pr_watch = importlib.import_module("runtime.pr_watch")
    monkeypatch.setitem(sys.modules, "runtime.pr_watch", pr_watch)
    seen: list[int] = []

    def fetch(number: int) -> str:
        seen.append(number)
        return "green"

    def explode(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network")

    monkeypatch.setattr(pr_watch, "_gh_fetch", fetch)
    monkeypatch.setattr(pr_watch.subprocess, "run", explode)
    monkeypatch.setattr(pr_watch.time, "sleep", explode)
    monkeypatch.setattr(sys, "argv", ["tool.py", "pr", "watch", "42", "--until", "green"])
    assert tool.main() == 0
    assert seen == [42]
    assert capsys.readouterr().out == "pr 42 green\n"
    monkeypatch.setattr(pr_watch, "_gh_fetch", explode)
    monkeypatch.setattr(sys, "argv", ["tool.py", "pr", "watch", "--help"])
    with pytest.raises(SystemExit) as caught:
        tool.main()
    assert caught.value.code == 0
    assert "--until" in capsys.readouterr().out

def test_delegation_report_prints_receipt_fields(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    record = tmp_path / "run.json"
    record.write_text(json.dumps({"wall_time": 1998, "requests": 113, "prompt_tokens": 174260, "generated_tokens": 12772, "generation_tok_s": [14, 15, 16], "max_context": 52000, "outcome": "budget-stop", }), encoding="utf-8", )
    monkeypatch.setattr(sys, "argv", ["tool.py", "delegation", "report", str(record)])
    assert tool.main() == 0
    text = capsys.readouterr().out
    for label in ("wall time", "requests", "prompt tokens", "generated tokens", "median tok/s", "max context", "outcome", ):
        assert label in text
    assert "median tok/s: 15" in text
    assert "outcome: budget-stop" in text

def test_harness_tool_py_stays_at_or_under_1700_lines() -> None:
    path = ROOT / "harness" / "tool.py"
    assert len(path.read_text(encoding="utf-8").splitlines()) <= 1700
