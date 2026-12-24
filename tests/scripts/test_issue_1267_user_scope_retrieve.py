"""Regression tests for #1267: user-scope .chaos-engine-state lockout, user-receipt store tool lookup, and Stop hook absent-cache degrade."""
from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    for argv in (
        ["git", "init", "-b", "main"],
        ["git", "config", "user.email", "dev@example.com"],
        ["git", "config", "user.name", "Dev"],
    ):
        subprocess.run(argv, cwd=repo, check=True, capture_output=True)
    (repo / "src").mkdir(exist_ok=True)
    (repo / "src" / "booking.py").write_text("def booking_total(n):\n    return n * 2\n", encoding="utf-8")
    subprocess.run(["git", "add", "src/booking.py"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)


def _write_user_receipt(user_dir: Path, commands: dict[str, str]) -> Path:
    user_dir.mkdir(parents=True, exist_ok=True)
    receipt = user_dir / ".chaos-engine-dependencies.json"
    receipt.write_text(
        json.dumps({"schemaVersion": 2, "scope": "user", "components": {}, "commands": commands}) + "\n",
        encoding="utf-8",
    )
    return receipt


class Issue1267UserScopeTests(unittest.TestCase):
    def test_consecutive_graphify_retrieves_survive_chaos_engine_state_dir(self) -> None:
        """First retrieve creates .chaos-engine-state; second retrieve still uses user receipt."""
        retrieve = _load("ce_1267_retrieve", HARNESS / "runtime" / "retrieve.py")
        stores = _load("ce_1267_stores", HARNESS / "runtime" / "stores.py")
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            repo = base / "repo"
            user_dir = base / "user-data"
            state_dir = base / "user-state"
            _init_repo(repo)
            fake_graphify = base / "bin" / "graphify"
            fake_graphify.parent.mkdir(parents=True, exist_ok=True)
            fake_graphify.write_text(
                "#!/bin/sh\n"
                "echo 'NODE booking_total [src=src/booking.py loc=L1]'\n",
                encoding="utf-8",
            )
            fake_graphify.chmod(0o755)
            _write_user_receipt(user_dir, {"graphify": str(fake_graphify)})
            (user_dir / "current").symlink_to(HARNESS)
            graph_out = repo / "graphify-out"
            graph_out.mkdir(parents=True, exist_ok=True)
            (graph_out / "graph.json").write_text(
                json.dumps({"nodes": [{"id": "src/booking.py::booking_total", "source_file": "src/booking.py"}]}) + "\n",
                encoding="utf-8",
            )
            (graph_out / "manifest.json").write_text(
                json.dumps({"files": {"src/booking.py": 1}}) + "\n",
                encoding="utf-8",
            )
            rev = stores.store_revision(repo)
            stores.write_marker(graph_out, rev)
            env = {
                "CHAOS_ENGINE_USER_DIR": str(user_dir),
                "CHAOS_ENGINE_STATE_DIR": str(state_dir),
                "CHAOS_ENGINE_STORE_REGISTRY": str(base / "registry"),
                "CHAOS_ENGINE_USER_PAYLOAD": str(HARNESS),
            }
            with mock.patch.dict(os.environ, env, clear=False):
                # First call (before .chaos-engine-state exists)
                buf1 = io.StringIO()
                with mock.patch("sys.stdout", buf1):
                    rc1 = retrieve.main(["--repo", str(repo), "--store", "graphify", "booking_total"])
                self.assertEqual(0, rc1)
                out1 = json.loads(buf1.getvalue())
                self.assertEqual("used", out1["status"])
                self.assertEqual("hits", out1["reason"])
                # Ensure .chaos-engine-state exists in project (as created by first retrieve/state write)
                (repo / ".chaos-engine-state").mkdir(exist_ok=True)
                # Second consecutive call MUST NOT fail with dependency-pointer-missing
                buf2 = io.StringIO()
                with mock.patch("sys.stdout", buf2):
                    rc2 = retrieve.main(["--repo", str(repo), "--store", "graphify", "booking_total"])
                self.assertEqual(0, rc2)
                out2 = json.loads(buf2.getvalue())
                self.assertEqual("used", out2["status"])
                self.assertEqual("hits", out2["reason"])
                self.assertNotEqual("dependency-pointer-missing", out2["reason"])

    def test_stores_tool_reads_user_receipt_binary_when_off_path(self) -> None:
        """stores refresh / _store_tool consults user receipt before PATH (including .exe)."""
        stores = _load("ce_1267_stores_tool", HARNESS / "runtime" / "stores.py")
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            proj = base / "proj"
            (proj / ".chaos-engine-state").mkdir(parents=True)
            user_dir = base / "user-data"
            local_bin = base / "off-path-bin"
            local_bin.mkdir()
            g_bin = local_bin / "graphify"
            g_bin.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            g_bin.chmod(0o755)
            g_exe = local_bin / "graphify.exe"
            g_exe.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            g_exe.chmod(0o755)
            _write_user_receipt(user_dir, {"graphify": str(g_bin)})
            env = {"CHAOS_ENGINE_USER_DIR": str(user_dir), "PATH": str(base / "empty-path")}
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(stores.shutil, "which", return_value=None):
                resolved = stores._store_tool("graphify", proj)
                self.assertEqual(str(g_bin), resolved)
            _write_user_receipt(user_dir, {"graphify": str(g_exe)})
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(stores.shutil, "which", return_value=None):
                resolved_exe = stores._store_tool("graphify", proj)
                self.assertEqual(str(g_exe), resolved_exe)

    def test_stop_hook_absent_cache_degrades_and_present_cache_uses_dynamic_tool_path(self) -> None:
        """Stop hook degrades to skipped(graphify-cache-absent) when unbuilt; uses dynamic tool.py when built."""
        guard = HARNESS / "hooks" / "guard.py"
        rj = _load("ce_1267_rj", HARNESS / "hooks" / "retrieve_justification.py")
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            user_dir = base / "user-data"
            state_dir = base / "user-state"
            current_tool = user_dir / "current" / "tool.py"
            current_tool.parent.mkdir(parents=True, exist_ok=True)
            current_tool.write_text("# user tool\n", encoding="utf-8")
            (user_dir / "user-receipt.json").write_text('{"schemaVersion":1}\n', encoding="utf-8")

            # 1) Absent Graphify cache under user-scope -> Stop hook does NOT block, records skipped(graphify-cache-absent)
            repo_absent = base / "repo-absent"
            _init_repo(repo_absent)
            (repo_absent / ".chaos-engine-state").mkdir(exist_ok=True)
            env_user = {
                **os.environ,
                "CHAOS_ENGINE_USER_DIR": str(user_dir),
                "CHAOS_ENGINE_STATE_DIR": str(state_dir),
                "CHAOS_ENGINE_HOOK_LAYER": "user",
                "CHAOS_ENGINE_PROJECT_DIR": str(repo_absent),
                "CHAOS_ENGINE_STORE_REGISTRY": str(base / "registry"),
                "TMPDIR": str(base / "tmp"),
                "TEMP": str(base / "tmp"),
                "TMP": str(base / "tmp"),
            }
            env_user.pop("CHAOS_ENGINE_TOOL_PY", None)
            (base / "tmp").mkdir(exist_ok=True)
            with mock.patch.dict(os.environ, env_user, clear=False):
                rj._mark_session(repo_absent, "s-absent-1267", owe=True)
            proc_absent = subprocess.run(
                [sys.executable, str(guard)],
                input=json.dumps({
                    "hook_event_name": "Stop",
                    "cwd": str(repo_absent),
                    "session_id": "s-absent-1267",
                    "stop_hook_active": False,
                }),
                text=True,
                capture_output=True,
                env=env_user,
                check=False,
                timeout=30,
            )
            self.assertEqual(0, proc_absent.returncode, proc_absent.stdout + proc_absent.stderr)
            self.assertNotIn("block", proc_absent.stdout)
            with mock.patch.dict(os.environ, env_user, clear=False):
                ledger = json.loads(rj.receipt_path(repo_absent).read_text(encoding="utf-8"))
            outcomes = ledger.get("outcomes") or []
            self.assertTrue(
                any(o.get("status") == "skipped" and o.get("reason") == "graphify-cache-absent" for o in outcomes),
                outcomes,
            )

            # 2) Present Graphify cache under user-scope -> Stop hook blocks naming user-scope tool.py (NOT .chaos-engine/tool.py)
            repo_present = base / "repo-present"
            _init_repo(repo_present)
            (repo_present / ".chaos-engine-state").mkdir(exist_ok=True)
            (repo_present / "graphify-out").mkdir(exist_ok=True)
            (repo_present / "graphify-out" / "graph.json").write_text(
                json.dumps({"nodes": [{"id": "booking.py::booking_total", "source_file": "booking.py"}]}) + "\n",
                encoding="utf-8",
            )
            env_present = {**env_user, "CHAOS_ENGINE_PROJECT_DIR": str(repo_present)}
            with mock.patch.dict(os.environ, env_present, clear=False):
                rj._mark_session(repo_present, "s-present-1267", owe=True)
            proc_present = subprocess.run(
                [sys.executable, str(guard)],
                input=json.dumps({
                    "hook_event_name": "Stop",
                    "cwd": str(repo_present),
                    "session_id": "s-present-1267",
                    "stop_hook_active": False,
                }),
                text=True,
                capture_output=True,
                env=env_present,
                check=False,
                timeout=30,
            )
            self.assertEqual(2, proc_present.returncode, proc_present.stdout + proc_present.stderr)
            self.assertIn(current_tool.as_posix(), proc_present.stdout)
            self.assertNotIn(".chaos-engine/tool.py", proc_present.stdout)

            # 3) Present Graphify cache under project-scope -> Stop hook blocks naming .chaos-engine/tool.py
            repo_proj = base / "repo-proj"
            _init_repo(repo_proj)
            (repo_proj / ".chaos-engine").mkdir(exist_ok=True)
            (repo_proj / ".chaos-engine" / "tool.py").write_text("# project tool\n", encoding="utf-8")
            (repo_proj / ".chaos-engine" / "install.py").write_text("# install\n", encoding="utf-8")
            (repo_proj / "graphify-out").mkdir(exist_ok=True)
            (repo_proj / "graphify-out" / "graph.json").write_text(
                json.dumps({"nodes": [{"id": "booking.py::booking_total", "source_file": "booking.py"}]}) + "\n",
                encoding="utf-8",
            )
            env_proj = {**env_user, "CHAOS_ENGINE_PROJECT_DIR": str(repo_proj)}
            with mock.patch.dict(os.environ, env_proj, clear=False):
                rj._mark_session(repo_proj, "s-proj-1267", owe=True)
            proc_proj = subprocess.run(
                [sys.executable, str(guard)],
                input=json.dumps({
                    "hook_event_name": "Stop",
                    "cwd": str(repo_proj),
                    "session_id": "s-proj-1267",
                    "stop_hook_active": False,
                }),
                text=True,
                capture_output=True,
                env=env_proj,
                check=False,
                timeout=30,
            )
            self.assertEqual(2, proc_proj.returncode, proc_proj.stdout + proc_proj.stderr)
            self.assertIn(".chaos-engine/tool.py", proc_proj.stdout)

    def test_linked_worktree_cache_discovery_and_corrupt_graph_fail_closed(self) -> None:
        """Stop hook finds primary worktree caches and fails closed on corrupt graph.json."""
        guard = HARNESS / "hooks" / "guard.py"
        rj = _load("ce_1267_rj_wt", HARNESS / "hooks" / "retrieve_justification.py")
        import hashlib
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            user_dir = base / "user-data"
            state_dir = base / "user-state"
            (user_dir / "current").mkdir(parents=True, exist_ok=True)
            (user_dir / "current" / "tool.py").write_text("# tool\n", encoding="utf-8")
            (user_dir / "user-receipt.json").write_text('{"schemaVersion":1}\n', encoding="utf-8")
            (base / "tmp").mkdir(exist_ok=True)

            # Primary repo + linked worktree
            primary = base / "primary"
            _init_repo(primary)
            wt = base / "linked-wt"
            subprocess.run(["git", "worktree", "add", "-b", "wt-branch", str(wt)], cwd=primary, check=True, capture_output=True)
            env_wt = {
                **os.environ,
                "CHAOS_ENGINE_USER_DIR": str(user_dir),
                "CHAOS_ENGINE_STATE_DIR": str(state_dir),
                "CHAOS_ENGINE_HOOK_LAYER": "user",
                "CHAOS_ENGINE_PROJECT_DIR": str(wt),
                "CHAOS_ENGINE_STORE_REGISTRY": str(base / "registry"),
                "TMPDIR": str(base / "tmp"), "TEMP": str(base / "tmp"), "TMP": str(base / "tmp"),
            }
            env_wt.pop("CHAOS_ENGINE_TOOL_PY", None)

            # 1) Cache under user data_dir for primary worktree
            digest = hashlib.sha256(os.path.normcase(str(primary.resolve())).encode()).hexdigest()[:12]
            data_graph = user_dir / "projects" / digest / "graphify-out" / "graph.json"
            data_graph.parent.mkdir(parents=True, exist_ok=True)
            data_graph.write_text(json.dumps({"nodes": [{"source_file": "src/booking.py"}]}) + "\n", encoding="utf-8")
            with mock.patch.dict(os.environ, env_wt, clear=False):
                self.assertEqual("ok", rj.project_index_state(wt))

            # 2) Cache under <primary>/graphify-out/graph.json also discovered & Stop blocks
            data_graph.unlink()
            prim_graph = primary / "graphify-out" / "graph.json"
            prim_graph.parent.mkdir(parents=True, exist_ok=True)
            prim_graph.write_text(json.dumps({"nodes": [{"source_file": "src/booking.py"}]}) + "\n", encoding="utf-8")
            with mock.patch.dict(os.environ, env_wt, clear=False):
                self.assertEqual("ok", rj.project_index_state(wt))
                rj._mark_session(wt, "s-wt-1267", owe=True)
            proc_wt = subprocess.run(
                [sys.executable, str(guard)],
                input=json.dumps({"hook_event_name": "Stop", "cwd": str(wt), "session_id": "s-wt-1267", "stop_hook_active": False}),
                text=True, capture_output=True, env=env_wt, check=False, timeout=30,
            )
            self.assertEqual(2, proc_wt.returncode, proc_wt.stdout + proc_wt.stderr)

            # 3) Corrupt graph.json -> state == "corrupt" and Stop fails closed (exit 2, no cache-absent skip)
            corrupt_repo = base / "repo-corrupt"
            _init_repo(corrupt_repo)
            (corrupt_repo / "graphify-out").mkdir(exist_ok=True)
            (corrupt_repo / "graphify-out" / "graph.json").write_text("{broken json", encoding="utf-8")
            env_c = {**env_wt, "CHAOS_ENGINE_PROJECT_DIR": str(corrupt_repo)}
            with mock.patch.dict(os.environ, env_c, clear=False):
                self.assertEqual("corrupt", rj.project_index_state(corrupt_repo))
                rj._mark_session(corrupt_repo, "s-corrupt-1267", owe=True)
            proc_c = subprocess.run(
                [sys.executable, str(guard)],
                input=json.dumps({"hook_event_name": "Stop", "cwd": str(corrupt_repo), "session_id": "s-corrupt-1267", "stop_hook_active": False}),
                text=True, capture_output=True, env=env_c, check=False, timeout=30,
            )
            self.assertEqual(2, proc_c.returncode, proc_c.stdout + proc_c.stderr)
            with mock.patch.dict(os.environ, env_c, clear=False):
                outcomes = json.loads(rj.receipt_path(corrupt_repo).read_text(encoding="utf-8")).get("outcomes") or []
            self.assertFalse(any(o.get("reason") == "graphify-cache-absent" for o in outcomes), outcomes)

    def test_receipt_tool_security_and_windows_shim_precedence(self) -> None:
        """_receipt_tool rejects stem mismatch, symlinks, UNC, metachars; checks shared receipt & prefers .exe on nt."""
        stores = _load("ce_1267_stores_sec", HARNESS / "runtime" / "stores.py")
        from runtime import dependencies as deps
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            proj = base / "proj"
            proj.mkdir()
            user_dir = base / "user-data"
            bin_dir = base / "bin"
            bin_dir.mkdir()
            real_g = bin_dir / "graphify"
            real_g.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            real_g.chmod(0o755)
            real_g_exe = bin_dir / "graphify.exe"
            real_g_exe.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            real_g_exe.chmod(0o755)
            wrong_bin = bin_dir / "sh"
            wrong_bin.write_text("#!/bin/sh\necho evil\n", encoding="utf-8")
            wrong_bin.chmod(0o755)
            sym_g = bin_dir / "sym" / "graphify"
            sym_g.parent.mkdir()
            sym_g.symlink_to(real_g)
            env = {"CHAOS_ENGINE_USER_DIR": str(user_dir)}
            for bad in (str(wrong_bin), str(sym_g), r"\\server\share\graphify.exe", str(bin_dir / "graphify&calc.cmd")):
                _write_user_receipt(user_dir, {"graphify": bad})
                with mock.patch.dict(os.environ, env, clear=False):
                    self.assertIsNone(stores._receipt_tool("graphify", proj), bad)
            # Shared account receipt fallback
            shared_dir = base / "shared"
            shared_receipt = _write_user_receipt(shared_dir, {"graphify": str(real_g)})
            (user_dir / ".chaos-engine-dependencies.json").unlink()
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(deps, "_shared_account_receipt", return_value=shared_receipt):
                self.assertEqual(str(real_g.resolve()), stores._receipt_tool("graphify", proj))
            # Windows extensionless shim order: .exe probed BEFORE extensionless shim
            _write_user_receipt(user_dir, {"graphify": f"  {real_g}  "})
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(stores, "_is_windows_platform", return_value=True):
                self.assertEqual(str(real_g_exe.resolve()), stores._receipt_tool("graphify", proj))


if __name__ == "__main__":
    unittest.main()
