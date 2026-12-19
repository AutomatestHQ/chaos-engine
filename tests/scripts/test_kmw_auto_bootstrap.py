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
from runtime.repo_layout import ensure_import_path, manifest_path, references_root, tool_entry  # noqa: E402

ensure_import_path(ROOT)
import runtime.hosts as hosts  # noqa: E402
import runtime.stores as stores  # noqa: E402

REQUIRED_EXCLUDES = ("/.chaos-engine-user/", "/.chaos-engine-state/", "/.memory/", "/.mempalace/", "/graphify-out/", "/.agents/")
_CLEAR = (
    "CHAOS_ENGINE_MEMPALACE", "SHAFT_MEMPALACE", "CHAOS_ENGINE_GRAPHIFY_OUT", "CHAOS_ENGINE_USER_OVERLAY",
    "CHAOS_ENGINE_SCOPE", "CHAOS_ENGINE_HOOK_LAYER", "CHAOS_ENGINE_USER_PAYLOAD",
    "CHAOS_ENGINE_PROTECTED_CHECKOUTS", "GIT_DIR", "GIT_WORK_TREE",
)


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout  # nosec B603 B607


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


def _clear_env(monkeypatch) -> None:
    for k in _CLEAR:
        monkeypatch.delenv(k, raising=False)


def _clean_env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in _CLEAR}
    env.update({"HOME": str(home), "USERPROFILE": str(home), "CHAOS_ENGINE_STORE_REFRESH": "0"})
    return env


def test_first_run_creates_kmw_and_excludes_under_one_second(tmp_path: Path, monkeypatch) -> None:
    repo = _init_repo(tmp_path / "repo")
    _clear_env(monkeypatch)
    nested = repo / "sub" / ".memory"
    nested.mkdir(parents=True)
    (nested / "keep.txt").write_text("x\n", encoding="utf-8")
    gi_before = (repo / ".gitignore").read_bytes()
    t0 = time.monotonic()
    res = stores.ensure_kmw_bootstrap(repo)
    assert res["status"] == "ok" and (time.monotonic() - t0) < 1.0
    assert (repo / ".gitignore").read_bytes() == gi_before
    assert "sub/.memory/keep.txt" in _git(repo, "status", "--porcelain", "--untracked-files=all")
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
    hosts.validate_memory_config((repo / ".memory" / "config.json").read_bytes())
    hosts.validate_memory_storage(repo)
    assert (repo / ".chaos-engine-user" / "wiki" / "index.md").is_file()
    assert not (repo / "graphify-out" / "graph.json").exists()
    assert not (kg.parent / "sqlite_exact.sqlite3").exists()
    assert hosts.mempalace_directory_status(kg.parent)["status"] == "initialization-required"
    import runtime.dependencies as deps
    assert deps._project_palace_accepts_home_adopt(kg.parent) is True
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_MEMPALACE": str(kg.parent)}):
        assert deps.ensure_mempalace_exact_target(repo).is_file()
    assert kg.is_file()
    (kg.parent / "sqlite_exact.sqlite3").unlink()
    hosts.initialize_mempalace_runtime(repo)
    assert hosts.mempalace_runtime_status(repo)["status"] == "healthy" and kg.is_file()
    with mock.patch.dict(os.environ, {"CHAOS_ENGINE_MEMPALACE": str(kg.parent)}):
        hosts.initialize_mempalace_runtime(repo)
        assert hosts.mempalace_directory_status(kg.parent)["status"] == "healthy"
    assert kg.is_file()


def test_idempotent_preserves_existing_data_and_dedupes_exclude(tmp_path: Path, monkeypatch) -> None:
    repo = _init_repo(tmp_path / "repo")
    _clear_env(monkeypatch)
    stores.ensure_kmw_bootstrap(repo)
    kg = repo / ".git" / "chaos-engine" / "mempalace" / "knowledge_graph.sqlite3"
    conn = sqlite3.connect(kg)
    try:
        conn.execute("INSERT INTO triples VALUES ('a', 'uses', 'b', 'w', 'r', NULL)")
        conn.commit()
    finally:
        conn.close()
    mem_cfg = repo / ".memory" / "config.json"
    custom_mem = json.dumps({"version": 5, "project": {"id": "project.custom", "name": "Custom"}, "memory": {"autoIndex": False, "defaultTokenBudget": 4096}}) + "\n"
    mem_cfg.write_text(custom_mem, encoding="utf-8")
    wiki_idx = repo / ".chaos-engine-user" / "wiki" / "index.md"
    wiki_idx.write_text("# Custom Wiki\n", encoding="utf-8")
    excl = repo / ".git" / "info" / "exclude"
    first_excl = excl.read_text(encoding="utf-8")
    second = stores.ensure_kmw_bootstrap(repo)
    assert all(second[k]["wrote"] is False for k in ("exclude", "knowledgeGraph", "memory", "wiki"))
    assert excl.read_text(encoding="utf-8") == first_excl
    for pat in REQUIRED_EXCLUDES:
        assert excl.read_text(encoding="utf-8").splitlines().count(pat) == 1
    assert mem_cfg.read_text(encoding="utf-8") == custom_mem and wiki_idx.read_text(encoding="utf-8") == "# Custom Wiki\n"
    conn = sqlite3.connect(kg)
    try:
        assert conn.execute("SELECT subject, predicate, object FROM triples").fetchall() == [("a", "uses", "b")]
    finally:
        conn.close()
    assert stores.remove_kmw_exclude(repo) is True
    assert excl.read_text(encoding="utf-8") == "# user rule\n*.local\n"
    assert stores.remove_kmw_exclude(repo) is False
    # Orphan/nested START, prefix collision, CRLF, negation, non-UTF-8.
    excl.write_text("# CHAOSENGINE-KMW:START\n.memory/\n# keep\n*.secret\n", encoding="utf-8")
    assert stores.ensure_kmw_exclude(repo)["reason"] == "malformed-block" and stores.remove_kmw_exclude(repo) is False
    assert "*.secret" in excl.read_text(encoding="utf-8")
    excl.write_text("# CHAOSENGINE-KMW:START\n# CHAOSENGINE-KMW:START\n.memory/\n# CHAOSENGINE-KMW:END\n", encoding="utf-8")
    assert stores.ensure_kmw_exclude(repo)["reason"] == "malformed-block"
    excl.write_bytes(b"# note: # CHAOSENGINE-KMW:START\r\n!.memory/\r\n# CHAOSENGINE-KMW:END_OLD\r\n")
    res = stores.ensure_kmw_exclude(repo)
    out = excl.read_bytes().decode("utf-8")
    assert res["wrote"] is True and "\r\n" in out and "\n" not in out.replace("\r\n", "") and "/.memory/" not in out.splitlines()
    assert stores.remove_kmw_exclude(repo) is True
    assert excl.read_bytes() == b"# note: # CHAOSENGINE-KMW:START\r\n!.memory/\r\n# CHAOSENGINE-KMW:END_OLD\r\n"
    excl.write_bytes(b"\xff\xfe")
    assert stores.ensure_kmw_exclude(repo)["reason"] == "encoding" and stores.remove_kmw_exclude(repo) is False


def test_linked_worktree_uses_git_common_dir(tmp_path: Path, monkeypatch) -> None:
    _clear_env(monkeypatch)
    primary = _init_repo(tmp_path / "primary")
    linked = tmp_path / "linked"
    _git(primary, "worktree", "add", "-q", "--detach", str(linked), "HEAD")
    assert (linked / ".git").is_file()
    monkeypatch.setenv("CHAOS_ENGINE_PROTECTED_CHECKOUTS", str(primary))
    assert stores.ensure_kmw_bootstrap(linked)["reason"] == "protected" and not (primary / ".git" / "chaos-engine").exists()
    monkeypatch.delenv("CHAOS_ENGINE_PROTECTED_CHECKOUTS", raising=False)
    sub = linked / "src"
    sub.mkdir()
    assert stores.ensure_kmw_bootstrap(sub)["status"] == "ok"
    assert (linked / ".memory" / "config.json").is_file() and not (sub / ".memory").exists()
    assert (primary / ".git" / "chaos-engine" / "mempalace" / "knowledge_graph.sqlite3").is_file()
    for pat in REQUIRED_EXCLUDES:
        assert pat in (primary / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines()
    assert _git(primary, "status", "--porcelain", "--untracked-files=all") == ""
    assert _git(linked, "status", "--porcelain", "--untracked-files=all") == ""
    assert stores.ensure_kmw_bootstrap(linked / "nope")["reason"] == "missing"
    bare = tmp_path / "bare.git"
    _git(tmp_path, "init", "--bare", "-q", str(bare))
    assert stores.ensure_kmw_bootstrap(bare)["reason"] == "bare"
    spoof = _init_repo(tmp_path / "spoof")
    fake_kg = spoof / ".git" / "chaos-engine" / "mempalace" / "knowledge_graph.sqlite3"
    fake_kg.mkdir(parents=True)
    assert hosts._status_palace(spoof) == fake_kg.parent


def test_fail_open_nongit_protected_and_readonly(tmp_path: Path, monkeypatch) -> None:
    _clear_env(monkeypatch)
    non_git = tmp_path / "plain"
    non_git.mkdir()
    assert stores.ensure_kmw_bootstrap(non_git)["reason"] == "not-git" and list(non_git.iterdir()) == []
    prot = _init_repo(tmp_path / "prot")
    monkeypatch.setenv("CHAOS_ENGINE_PROTECTED_CHECKOUTS", str(prot))
    assert stores.ensure_kmw_bootstrap(prot)["reason"] == "protected" and not (prot / ".memory").exists()
    assert stores.remove_kmw_exclude(prot) is False
    monkeypatch.setenv("CHAOS_ENGINE_PROTECTED_CHECKOUTS", str(prot / ".git"))
    assert stores.ensure_kmw_bootstrap(prot)["reason"] == "protected" and not (prot / ".memory").exists()
    monkeypatch.delenv("CHAOS_ENGINE_PROTECTED_CHECKOUTS", raising=False)
    with mock.patch.dict(os.environ, {"GIT_DIR": str(prot / ".git")}):
        assert stores.ensure_kmw_bootstrap(non_git)["reason"] == "git-env" and list(non_git.iterdir()) == []
        assert stores.remove_kmw_exclude(prot) is False
    ro = _init_repo(tmp_path / "ro")
    (ro / ".memory" / "memory").mkdir(parents=True)
    (ro / ".memory" / "memory").rmdir()
    (ro / ".memory").mkdir(exist_ok=True)
    (ro / ".memory" / "memory").write_text("blocker", encoding="utf-8")
    assert stores._ensure_kmw_memory_config(ro)["reason"] == "invalid-entry"
    assert not (ro / ".memory" / "schema").exists()
    (ro / ".memory" / "memory").unlink()
    (ro / ".memory" / "events.jsonl").mkdir()
    assert stores._ensure_kmw_memory_config(ro)["reason"] == "invalid-entry"
    (ro / ".memory" / "events.jsonl").rmdir()
    (ro / ".git" / "info" / "exclude").chmod(0o444)
    assert stores.ensure_kmw_exclude(ro)["reason"] == "readonly"
    (ro / ".git" / "info" / "exclude").chmod(0o644)
    with mock.patch.object(os, "open", side_effect=PermissionError("ro")):
        res = stores.ensure_kmw_bootstrap(ro)
    assert res["status"] == "ok" and res["exclude"]["reason"] == "readonly" and res["memory"]["reason"] == "readonly" and res["knowledgeGraph"]["reason"] == "error"
    ext_p, ext_o = tmp_path / "ext-p", tmp_path / "ext-o"
    ext_p.mkdir()
    ext_o.mkdir()
    monkeypatch.setenv("CHAOS_ENGINE_PROTECTED_CHECKOUTS", os.pathsep.join([str(ext_p), str(ext_o)]))
    monkeypatch.setenv("CHAOS_ENGINE_MEMPALACE", str(ext_p))
    monkeypatch.setenv("CHAOS_ENGINE_USER_OVERLAY", str(ext_o))
    r2 = stores.ensure_kmw_bootstrap(ro)
    assert r2["knowledgeGraph"]["reason"] == "protected" and r2["wiki"]["reason"] == "protected"
    assert list(ext_p.iterdir()) == [] and list(ext_o.iterdir()) == []


def test_entry_bootstraps_kmw_and_preserves_byte_caps(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "entry-repo")
    env = _clean_env(tmp_path / "home")
    tool = str(tool_entry(ROOT))
    p1 = subprocess.run([sys.executable, tool, "entry", "--project", str(repo), "--worker"], cwd=repo, env=env, capture_output=True, check=False)  # nosec B603
    p2 = subprocess.run([sys.executable, tool, "entry", "--project", str(repo), "--worker"], cwd=repo, env=env, capture_output=True, check=False)  # nosec B603
    pd = subprocess.run([sys.executable, tool, "entry", "--project", str(repo), "--role", "delegate"], cwd=repo, env=env, capture_output=True, check=False)  # nosec B603
    pd2 = subprocess.run([sys.executable, tool, "entry", "--project", str(repo), "--role", "delegate"], cwd=repo, env=env, capture_output=True, check=False)  # nosec B603
    pf = subprocess.run([sys.executable, tool, "entry", "--project", str(repo), "--full"], cwd=repo, env=env, capture_output=True, check=False)  # nosec B603
    assert all(p.returncode == 0 for p in (p1, p2, pd, pd2, pf))
    assert p1.stdout == p2.stdout and pd.stdout == pd2.stdout and len(p1.stdout) <= 900 and len(pd.stdout) <= 2048
    budget = json.loads(manifest_path(ROOT, "always-loaded-budget.json").read_text(encoding="utf-8"))["bytes"]
    assert len(pf.stdout) + len((references_root(ROOT) / "bot-entry.md").read_bytes()) + len((ROOT / "AGENTS.md").read_bytes()) == budget
    assert (repo / ".git" / "chaos-engine" / "mempalace" / "knowledge_graph.sqlite3").is_file()
    assert (repo / ".memory" / "config.json").is_file() and (repo / ".chaos-engine-user" / "wiki" / "index.md").is_file()
    assert _git(repo, "status", "--porcelain", "--untracked-files=all") == ""


def test_kmw_helpers_mode_prefs_and_exclude_guards(tmp_path: Path, monkeypatch) -> None:
    import runtime.brain_cli as brain_cli
    import runtime.common as common

    _clear_env(monkeypatch)
    # Canonical KG companion check ignores empty, missing, symlink, and mixed dirs.
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    assert common.is_kg_only_palace(empty_dir) is False
    assert common.is_kg_only_palace(tmp_path / "missing") is False
    kg_dir = tmp_path / "kg-only"
    kg_dir.mkdir()
    (kg_dir / "knowledge_graph.sqlite3").write_bytes(b"db")
    assert common.is_kg_only_palace(kg_dir) is True
    (kg_dir / "extra.txt").write_text("x", encoding="utf-8")
    assert common.is_kg_only_palace(kg_dir) is False
    sym_dir = tmp_path / "sym-kg"
    sym_dir.symlink_to(kg_dir)
    assert common.is_kg_only_palace(sym_dir) is False

    # Orphan WAL without DB is not a KG-only palace.
    wal_only = tmp_path / "wal-only"
    wal_only.mkdir()
    (wal_only / "knowledge_graph.sqlite3-wal").write_bytes(b"wal")
    assert common.is_kg_only_palace(wal_only) is False

    # ensure_kmw_exclude / remove_kmw_exclude reject bare repos, empty GIT_DIR, and symlinked .git/ancestors/exclude.
    bare = tmp_path / "bare2.git"
    _git(tmp_path, "init", "--bare", "-q", str(bare))
    assert stores.ensure_kmw_exclude(bare)["reason"] == "bare"
    assert stores.remove_kmw_exclude(bare) is False
    real_repo = _init_repo(tmp_path / "real-repo")
    with mock.patch.dict(os.environ, {"GIT_DIR": ""}):
        assert stores.ensure_kmw_exclude(real_repo)["reason"] == "git-env"
        assert stores.remove_kmw_exclude(real_repo) is False
    sym_repo = tmp_path / "sym-repo"
    sym_repo.symlink_to(real_repo)
    assert stores.ensure_kmw_exclude(sym_repo)["reason"] == "symlink"
    assert stores.remove_kmw_exclude(sym_repo) is False
    sub_real = real_repo / "sub_real"
    sub_real.mkdir()
    sym_mid = real_repo / "sym_mid"
    sym_mid.symlink_to(sub_real)
    assert stores.ensure_kmw_exclude(sym_mid)["reason"] == "symlink"
    assert stores.remove_kmw_exclude(sym_mid) is False
    excl_real = real_repo / ".git" / "info" / "exclude"
    excl_bak = tmp_path / "exclude.bak"
    excl_bak.write_bytes(excl_real.read_bytes())
    excl_real.unlink()
    excl_real.symlink_to(excl_bak)
    assert stores.ensure_kmw_exclude(real_repo)["reason"] == "symlink"
    assert stores.remove_kmw_exclude(real_repo) is False
    excl_real.unlink()
    excl_real.write_bytes(excl_bak.read_bytes())
    git_target = tmp_path / "git-target"
    git_target.mkdir()
    sym_git_repo = tmp_path / "sym-git-repo"
    sym_git_repo.mkdir()
    (sym_git_repo / ".git").symlink_to(git_target)
    assert stores.ensure_kmw_exclude(sym_git_repo)["reason"] == "symlink"
    assert stores.remove_kmw_exclude(sym_git_repo) is False

    # Existing POSIX mode (0o600) is preserved across atomic info/exclude rewrite.
    if os.name == "posix":
        excl = real_repo / ".git" / "info" / "exclude"
        excl.chmod(0o600)
        res = stores.ensure_kmw_exclude(real_repo)
        assert res["wrote"] is True
        assert (excl.stat().st_mode & 0o777) == 0o600
        assert stores.remove_kmw_exclude(real_repo) is True
        assert (excl.stat().st_mode & 0o777) == 0o600

    # entry_command honors persisted kmw-prefs.json opt-outs (including from subdirs).
    opt_repo = _init_repo(tmp_path / "opt-out-repo")
    prefs = opt_repo / ".chaos-engine-state" / "kmw-prefs.json"
    prefs.parent.mkdir(parents=True)
    prefs.write_text(json.dumps({"mempalace": False, "memory": False}), encoding="utf-8")
    opt_sub = opt_repo / "sub"
    opt_sub.mkdir()
    env = _clean_env(tmp_path / "opt-home")
    tool = str(tool_entry(ROOT))
    p = subprocess.run([sys.executable, tool, "entry", "--project", str(opt_sub), "--worker"], cwd=opt_sub, env=env, capture_output=True, text=True, check=False)  # nosec B603
    assert p.returncode == 0
    assert not (opt_repo / ".git" / "chaos-engine" / "mempalace" / "knowledge_graph.sqlite3").exists()
    assert not (opt_repo / ".memory" / "config.json").exists()
    assert (opt_repo / ".chaos-engine-user" / "wiki" / "index.md").is_file()

    # Non-bool, non-dict, corrupt JSON, and symlink prefs warn on stderr and default to True.
    import io
    from contextlib import redirect_stderr
    bad_repo = _init_repo(tmp_path / "bad-prefs-repo")
    bad_prefs = bad_repo / ".chaos-engine-state" / "kmw-prefs.json"
    bad_prefs.parent.mkdir(parents=True)
    for raw, want in (
        (json.dumps({"mempalace": "false", "memory": None}), (True, True)),
        (json.dumps(["not", "a", "dict"]), (True, True)),
        ("{broken", (True, True)),
    ):
        bad_prefs.write_text(raw, encoding="utf-8")
        err = io.StringIO()
        with redirect_stderr(err):
            assert brain_cli._read_kmw_prefs(bad_repo) == want
        assert "warning: kmw prefs" in err.getvalue()
    bad_target = tmp_path / "prefs-target.json"
    bad_target.write_text(json.dumps({"mempalace": False, "memory": False}), encoding="utf-8")
    bad_prefs.unlink()
    bad_prefs.symlink_to(bad_target)
    err = io.StringIO()
    with redirect_stderr(err):
        assert brain_cli._read_kmw_prefs(bad_repo) == (True, True)
    assert "warning: kmw prefs" in err.getvalue()
    # Oversized (> 4096 bytes) prefs file warns and defaults to (True, True).
    bad_prefs.unlink()
    bad_prefs.write_text(json.dumps({"mempalace": False, "memory": False, "pad": "x" * 4100}), encoding="utf-8")
    err = io.StringIO()
    with redirect_stderr(err):
        assert brain_cli._read_kmw_prefs(bad_repo) == (True, True)
    assert "warning: kmw prefs" in err.getvalue()
    # FIFO at kmw-prefs.json is rejected non-blockingly without hanging.
    if hasattr(os, "mkfifo"):
        bad_prefs.unlink()
        os.mkfifo(bad_prefs)
        err = io.StringIO()
        with redirect_stderr(err):
            assert brain_cli._read_kmw_prefs(bad_repo) == (True, True)
        assert "warning: kmw prefs" in err.getvalue()
        pf_fifo = subprocess.run([sys.executable, tool, "entry", "--project", str(bad_repo), "--worker"], cwd=bad_repo, env=env, capture_output=True, text=True, timeout=5, check=False)  # nosec B603
        assert pf_fifo.returncode == 0 and "warning: kmw prefs" in pf_fifo.stderr
    # entry_command warns on stderr when load_stores fails.
    err = io.StringIO()
    with redirect_stderr(err):
        rc = brain_cli.entry_command(
            ROOT,
            ["--project", str(bad_repo), "--worker"],
            lambda *_a, **_k: {},
            lambda *_a, **_k: Path("missing"),
            lambda _r: (_ for _ in ()).throw(RuntimeError("boom-stores")),
            lambda _a: (False, str(bad_repo), "", "", "", "worker"),
            lambda *_a, **_k: "ok\n",
        )
    assert rc == 0 and "warning: stores load skipped: boom-stores" in err.getvalue()

    # _write_kmw_prefs preserves 0o600 (POSIX) and uninstall_with_dependencies removes kmw-prefs.json.
    import installer.install as inst
    pref_repo = _init_repo(tmp_path / "pref-mode-repo")
    pref_file = pref_repo / ".chaos-engine-state" / "kmw-prefs.json"
    pref_file.parent.mkdir(parents=True)
    pref_file.write_text(json.dumps({"mempalace": True, "memory": True}), encoding="utf-8")
    if os.name == "posix":
        pref_file.chmod(0o600)
    inst._write_kmw_prefs(pref_repo, init_kg=False, init_memory=True)
    if os.name == "posix":
        assert (pref_file.stat().st_mode & 0o777) == 0o600
    assert json.loads(pref_file.read_text(encoding="utf-8")) == {"mempalace": False, "memory": True}
    inst.uninstall_with_dependencies(pref_repo)
    assert not pref_file.exists()

    # search_local_tools default root=None resolves repo root cleanly (not harness/).
    assert isinstance(brain_cli.search_local_tools("brain", limit=2), list)
    assert brain_cli.search_local_tools("brain", limit=2)
