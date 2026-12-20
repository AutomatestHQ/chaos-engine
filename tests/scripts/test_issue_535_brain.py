"""Issue 535: brain status, one fact bank, project scope, per-repo Graphify."""

from __future__ import annotations

import socket
import subprocess
import urllib.request
from pathlib import Path

import pytest

from runtime.brain_cli import main
from runtime import stores

def test_brain_cli_main_prints_off_without_a_socket(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    calls: list[str] = []

    def refuse(*_args: object, **_kwargs: object) -> None:
        calls.append("network")
        raise AssertionError("network")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    assert main([], home=tmp_path) == 0
    assert capsys.readouterr().out == "off\n"
    assert main(["status"], home=tmp_path) == 0
    captured = capsys.readouterr()
    assert captured.out == "off\n"
    assert captured.err == ""
    assert main(["other"], home=tmp_path) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "usage: brain map|kg-query|kg-add|tunnel|explain\n"
    assert calls == []

def test_two_projects_share_one_bank_and_project_scope_stays_put(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="localhost"):
        stores.serve_fact_bank(host="0.0.0.0")
    bank = stores.serve_fact_bank()
    try:
        assert bank.host == "127.0.0.1"
        alpha = tmp_path / "alpha"
        beta = tmp_path / "beta"
        alpha.mkdir()
        beta.mkdir()
        stores.fact_save(bank, alpha, "user", "shared-fact")
        stores.fact_save(bank, alpha, "project", "alpha-only")
        stores.fact_save(bank, beta, "project", "beta-only")
        assert stores.fact_retrieve(bank, beta, "shared-fact") == [{"project": str(alpha.resolve()), "scope": "user", "text": "shared-fact", }]
        assert stores.fact_retrieve(bank, beta, "alpha-only", scope="project") == []
        assert stores.fact_retrieve(bank, alpha, "alpha-only", scope="project") == [{"project": str(alpha.resolve()), "scope": "project", "text": "alpha-only", }]
        assert stores.fact_retrieve(bank, alpha, "beta-only", scope="project") == []
    finally:
        bank.close()

def test_graphify_edge_from_project_a_is_invisible_in_project_b(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GIT_DIR", "GIT_WORK_TREE", "CHAOS_ENGINE_GRAPHIFY_OUT", "SHAFT_GRAPHIFY_OUT"):
        monkeypatch.delenv(name, raising=False)
    alpha = tmp_path / "alpha"
    beta = tmp_path / "beta"
    alpha.mkdir()
    beta.mkdir()
    for repo in (alpha, beta):
        subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    edge = {"source": "alpha.py", "target": "helper.py", "relation": "calls"}
    stores.write_graph_edge(alpha, edge)
    assert stores.resolve_graph_out(alpha).resolve() != stores.resolve_graph_out(beta).resolve()
    assert stores.graph_edges(alpha) == [edge]
    assert stores.graph_edges(beta) == []
    assert not (stores.resolve_graph_out(beta) / "graph.json").exists()
