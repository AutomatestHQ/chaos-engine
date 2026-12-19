"""Lightweight, sub-second, idempotent [KMW] + .git/info/exclude auto-bootstrap."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess  # nosec B404 - fixed git/python argv on temp fixtures.
import sys
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "harness"))
from runtime.repo_layout import ensure_import_path, runtime_root, tool_entry  # noqa: E402

ensure_import_path(ROOT)
import runtime.hosts as hosts  # noqa: E402
import runtime.stores as stores  # noqa: E402

REQUIRED_EXCLUDES = (
    ".chaos-engine-user/",
    ".chaos-engine-state/",
    ".memory/",
    ".mempalace/",
    "graphify-out/",
    ".agents/",
)


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(  # nosec B603 B607 - fixed git argv on temp fixture.
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "user.email", "kmw@example.invalid")
    _git(path, "config", "user.name", "KMW")
    (path / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    (path / "README.md").write_text("demo\n", encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-qm", "init")
    excl = path / ".git" / "info" / "exclude"
    excl.parent.mkdir(parents=True, exist_ok=True)
    excl.write_text("# user rule\n*.local\n", encoding="utf-8")
    return path


def _clean_env(home: Path) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {
            "CHAOS_ENGINE_MEMPALACE",
            "SHAFT_MEMPALACE",
            "CHAOS_ENGINE_GRAPHIFY_OUT",
            "CHAOS_ENGINE_USER_OVERLAY",
            "CHAOS_ENGINE_SCOPE",
            "CHAOS_ENGINE_HOOK_LAYER",
            "CHAOS_ENGINE_USER_PAYLOAD",
            "CHAOS_ENGINE_PROTECTED_CHECKOUTS",
            "GIT_DIR",
            "GIT_WORK_TREE",
        }
    }
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env["CHAOS_ENGINE_STORE_REFRESH"] = "0"
    return env


def test_first_run_creates_kmw_and_excludes_under_one_second(tmp_path: Path, monkeypatch) -> None:
    repo = _init_repo(tmp_path / "repo")
    monkeypatch.delenv("CHAOS_ENGINE_MEMPALACE", raising=False)
    monkeypatch.delenv("SHAFT_MEMPALACE", raising=False)
    monkeypatch.delenv("CHAOS_ENGINE_USER_OVERLAY", raising=False)
    monkeypatch.delenv("CHAOS_ENGINE_SCOPE", raising=False)
    monkeypatch.delenv("CHAOS_ENGINE_PROTECTED_CHECKOUTS", raising=False)
    gi_before = (repo / ".gitignore").read_bytes()

    t0 = time.monotonic()
    res = stores.ensure_kmw_bootstrap(repo)
    elapsed = time.monotonic() - t0

    assert res["status"] == "ok"
    assert elapsed < 1.0
    assert (repo / ".gitignore").read_bytes() == gi_before
    assert _git(repo, "status", "--porcelain", "--untracked-files=all") == ""

    excl_text = (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert excl_text.startswith("# user rule\n*.local\n")
    for pat in REQUIRED_EXCLUDES:
        assert pat in excl_text.splitlines()

    kg = repo / ".git" / "chaos-engine" / "mempalace" / "knowledge_graph.sqlite3"
    assert kg.is_file()
    conn = sqlite3.connect(kg)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    assert {"triples", "tunnels", "nodes"}.issubset(tables)

    mem_cfg = repo / ".memory" / "config.json"
    assert mem_cfg.is_file()
    hosts.validate_memory_config(mem_cfg.read_bytes())

    wiki_idx = repo / ".chaos-engine-user" / "wiki" / "index.md"
    assert wiki_idx.is_file()

    # Heavy G and P stores are intentionally skipped on first run.
    assert not (repo / "graphify-out" / "graph.json").exists()
    assert not (repo / ".git" / "chaos-engine" / "mempalace" / "sqlite_exact.sqlite3").exists()
    assert hosts.mempalace_directory_status(kg.parent)["status"] == "initialization-required"

    # Subsequent MemPalace runtime init must succeed cleanly alongside knowledge_graph.sqlite3.
    hosts.initialize_mempalace_runtime(repo)
    assert hosts.mempalace_runtime_status(repo)["status"] == "healthy"
    assert kg.is_file()
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_MEMPALACE": str(kg.parent)}):
        hosts.initialize_mempalace_runtime(repo)
        assert hosts.mempalace_directory_status(kg.parent)["status"] == "healthy"
    assert kg.is_file()


def test_idempotent_preserves_existing_data_and_dedupes_exclude(tmp_path: Path, monkeypatch) -> None:
    repo = _init_repo(tmp_path / "repo")
    for key in ("CHAOS_ENGINE_MEMPALACE", "SHAFT_MEMPALACE", "CHAOS_ENGINE_USER_OVERLAY", "CHAOS_ENGINE_SCOPE", "CHAOS_ENGINE_PROTECTED_CHECKOUTS"):
        monkeypatch.delenv(key, raising=False)

    stores.ensure_kmw_bootstrap(repo)
    kg = repo / ".git" / "chaos-engine" / "mempalace" / "knowledge_graph.sqlite3"
    conn = sqlite3.connect(kg)
    try:
        conn.execute("INSERT INTO triples VALUES ('a', 'uses', 'b', 'w', 'r', NULL)")
        conn.commit()
    finally:
        conn.close()
    mem_cfg = repo / ".memory" / "config.json"
    custom_mem = json.dumps({"version": 5, "project": {"id": "project.custom", "name": "Custom"}, "memory": {"autoIndex": False, "defaultTokenBudget": 4096}}, indent=2) + "\n"
    mem_cfg.write_text(custom_mem, encoding="utf-8")
    wiki_idx = repo / ".chaos-engine-user" / "wiki" / "index.md"
    wiki_idx.write_text("# Custom Wiki\n", encoding="utf-8")

    excl = repo / ".git" / "info" / "exclude"
    first_excl = excl.read_text(encoding="utf-8")

    second = stores.ensure_kmw_bootstrap(repo)
    assert second["exclude"]["wrote"] is False
    assert second["knowledgeGraph"]["wrote"] is False
    assert second["memory"]["wrote"] is False
    assert second["wiki"]["wrote"] is False
    assert excl.read_text(encoding="utf-8") == first_excl
    for pat in REQUIRED_EXCLUDES:
        assert excl.read_text(encoding="utf-8").splitlines().count(pat) == 1
    assert mem_cfg.read_text(encoding="utf-8") == custom_mem
    assert wiki_idx.read_text(encoding="utf-8") == "# Custom Wiki\n"
    conn = sqlite3.connect(kg)
    try:
        rows = conn.execute("SELECT subject, predicate, object FROM triples").fetchall()
    finally:
        conn.close()
    assert rows == [("a", "uses", "b")]

    assert stores.remove_kmw_exclude(repo) is True
    assert excl.read_text(encoding="utf-8") == "# user rule\n*.local\n"
    assert stores.remove_kmw_exclude(repo) is False


def test_linked_worktree_uses_git_common_dir(tmp_path: Path, monkeypatch) -> None:
    primary = _init_repo(tmp_path / "primary")
    linked = tmp_path / "linked"
    _git(primary, "worktree", "add", "-q", "--detach", str(linked), "HEAD")
    assert (linked / ".git").is_file()
    for key in ("CHAOS_ENGINE_MEMPALACE", "SHAFT_MEMPALACE", "CHAOS_ENGINE_USER_OVERLAY", "CHAOS_ENGINE_SCOPE", "CHAOS_ENGINE_PROTECTED_CHECKOUTS"):
        monkeypatch.delenv(key, raising=False)

    res = stores.ensure_kmw_bootstrap(linked)
    assert res["status"] == "ok"
    assert (primary / ".git" / "chaos-engine" / "mempalace" / "knowledge_graph.sqlite3").is_file()
    excl = (primary / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    for pat in REQUIRED_EXCLUDES:
        assert pat in excl.splitlines()
    assert _git(primary, "status", "--porcelain", "--untracked-files=all") == ""
    assert _git(linked, "status", "--porcelain", "--untracked-files=all") == ""


def test_fail_open_nongit_protected_and_readonly(tmp_path: Path, monkeypatch) -> None:
    non_git = tmp_path / "plain"
    non_git.mkdir()
    assert stores.ensure_kmw_bootstrap(non_git)["reason"] == "not-git"
    assert list(non_git.iterdir()) == []

    prot = _init_repo(tmp_path / "prot")
    monkeypatch.setenv("CHAOS_ENGINE_PROTECTED_CHECKOUTS", str(prot))
    assert stores.ensure_kmw_bootstrap(prot)["reason"] == "protected"
    assert not (prot / ".memory").exists()
    monkeypatch.delenv("CHAOS_ENGINE_PROTECTED_CHECKOUTS", raising=False)

    ro = _init_repo(tmp_path / "ro")
    with mock.patch.object(Path, "write_text", side_effect=PermissionError("ro")):
        res = stores.ensure_kmw_bootstrap(ro)
    assert res["status"] == "ok"
    assert res["exclude"]["reason"] == "readonly"
    assert res["memory"]["reason"] == "readonly"


def test_entry_bootstraps_kmw_and_preserves_byte_caps(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "entry-repo")
    env = _clean_env(tmp_path / "home")
    tool = str(tool_entry(ROOT))
    p1 = subprocess.run([sys.executable, tool, "entry", "--project", str(repo), "--worker"], cwd=repo, env=env, capture_output=True, check=False)  # nosec B603
    p2 = subprocess.run([sys.executable, tool, "entry", "--project", str(repo), "--worker"], cwd=repo, env=env, capture_output=True, check=False)  # nosec B603
    pd = subprocess.run([sys.executable, tool, "entry", "--project", str(repo), "--role", "delegate"], cwd=repo, env=env, capture_output=True, check=False)  # nosec B603
    assert p1.returncode == 0 and p2.returncode == 0 and pd.returncode == 0
    assert p1.stdout == p2.stdout
    assert len(p1.stdout) <= 900
    assert len(pd.stdout) <= 2048
    pd2 = subprocess.run([sys.executable, tool, "entry", "--project", str(repo), "--role", "delegate"], cwd=repo, env=env, capture_output=True, check=False)  # nosec B603
    assert pd2.stdout == pd.stdout
    assert (repo / ".git" / "chaos-engine" / "mempalace" / "knowledge_graph.sqlite3").is_file()
    assert (repo / ".memory" / "config.json").is_file()
    assert (repo / ".chaos-engine-user" / "wiki" / "index.md").is_file()
    assert _git(repo, "status", "--porcelain", "--untracked-files=all") == ""
