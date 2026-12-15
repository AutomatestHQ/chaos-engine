"""#6236: account-mode install and `repair --component mempalace` initialize MemPalace.

On a consumer repository (AhmedZoOoM/portfolio#39) doctor stayed
`recovery-required` / `mempalace-state` forever: account-mode install skipped
`initialize_mempalace_runtime`, repair never called it, and the doctor row did
not name a command that fixes it.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess  # nosec B404 - git init on a temp fixture.
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # noqa: E402 - self-locating under python3 -I (#7197)
from tests.scripts.test_chaos_engine_installer import (MODULE, REAL_REPAIR_COMPONENT, SOURCE, AccountDependencyController, )

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402
PALACE = ".chaos-engine-state/mempalace"


def load_hosts():
    spec = importlib.util.spec_from_file_location("ce_hosts_6236", runtime_root(SOURCE) / "hosts.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MemPalaceInitializationTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.project = Path(self.temporary.name).resolve() / "consumer"
        self.project.mkdir()
        # The portfolio#39 shape: a Git consumer repository, where the account
        # flow's shared palace is not the project palace doctor checks.
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)  # nosec B603 B607
        self.hosts = load_hosts()
        load_controller = MODULE.load_dependency_controller
        patcher = mock.patch.object(MODULE, "load_dependency_controller", side_effect=lambda root: AccountDependencyController(load_controller(root)), )
        patcher.start()
        self.addCleanup(patcher.stop)

    def account_install(self):
        MODULE.install_with_dependencies(self.project, SOURCE, "1" * 40)

    def palace_status(self):
        return self.hosts.mempalace_directory_status(self.project / PALACE)["status"]

    def mcp_status(self):
        with mock.patch.dict(os.environ, {self.hosts.WITH_MCP_ENV: "1"}):
            return self.hosts.mcp_runtime_status(self.project, None, {})

    def repair(self):
        with mock.patch.object(MODULE, "_refresh_shared_store", return_value="skipped"), mock.patch.object(MODULE, "_install_store_schedule"):
            return REAL_REPAIR_COMPONENT(self.project, "mempalace", runner=mock.Mock())

    def test_uninitialized_palace_is_named_with_a_working_fix_next(self):
        status = self.mcp_status()
        self.assertEqual("recovery-required", status["status"])
        self.assertEqual("mempalace-state", status["detail"])
        self.assertEqual("CE_MEMPALACE_UNINITIALIZED", status["code"])
        fix_next = MODULE.component_fix_next("mcps", {"status": "recovery-required", **status})
        self.assertIn("install.py repair --project . --component mempalace", fix_next)

    def test_account_mode_install_initializes_the_project_palace(self):
        self.account_install()
        self.assertEqual("healthy", self.palace_status())
        self.assertNotEqual("mempalace-state", self.mcp_status().get("detail"))

    def test_repair_initializes_a_missing_palace_and_doctor_leaves_mempalace_state(self):
        self.account_install()
        shutil.rmtree(self.project / PALACE, ignore_errors=True)
        self.assertEqual("mempalace-state", self.mcp_status().get("detail"))
        result = self.repair()
        self.assertEqual("repaired", result["status"])
        self.assertEqual("healthy", result["palace"])
        self.assertEqual("healthy", self.palace_status())
        self.assertNotEqual("mempalace-state", self.mcp_status().get("detail"))

    def test_repair_never_creates_a_checkout_palace_when_the_resolver_is_present(self):
        self.account_install()
        shutil.rmtree(self.project / PALACE, ignore_errors=True)
        resolver = self.project / "tools/repository-map/resolve_mempalace.py"
        resolver.parent.mkdir(parents=True)
        resolver.write_text("print('')\n", encoding="utf-8")
        self.repair()
        self.assertFalse((self.project / PALACE).exists())

    def test_account_mode_outside_git_leaves_the_palace_to_the_account_flow(self):
        plain = Path(self.temporary.name).resolve() / "plain"
        plain.mkdir()
        host = mock.Mock()
        controller = mock.Mock(mempalace_project_palace=lambda project: project / PALACE)
        self.assertFalse(MODULE.initialize_account_project_palace(plain, controller, host))
        host.initialize_mempalace_runtime.assert_not_called()
        shared = mock.Mock(mempalace_project_palace=lambda project: project / ".git/chaos-engine/mempalace")
        self.assertTrue(MODULE.initialize_account_project_palace(plain, shared, host))
        host.initialize_mempalace_runtime.assert_called_once_with(plain)

    def test_legacy_chroma_state_stays_recovery_required_without_the_init_code(self):
        palace = self.project / PALACE
        palace.mkdir(parents=True)
        (palace / "chroma.sqlite3").write_bytes(b"not sqlite")
        status = self.mcp_status()
        self.assertEqual("recovery-required", status["status"])
        self.assertNotIn("code", status)


    def test_quarantined_palace_without_sqlite_is_recovery_required_7431(self):
        """#7431: quarantine leftovers without live sqlite must not look fresh."""
        palace = self.project / PALACE
        palace.mkdir(parents=True)
        quarantine = palace / ".chaos-engine-quarantine" / "corrupt-20261027T191436Z"
        quarantine.mkdir(parents=True)
        (quarantine / "sqlite_exact.sqlite3").write_bytes(b"broken")
        status = self.hosts.mempalace_directory_status(palace)
        self.assertEqual("recovery-required", status["status"])
        self.assertIn("quarantined", status.get("detail", "").casefold())
        # Fresh empty palace without quarantine stays initialization-required.
        fresh = self.project / ".chaos-engine-state" / "mempalace-fresh"
        fresh.mkdir(parents=True)
        self.assertEqual("initialization-required", self.hosts.mempalace_directory_status(fresh)["status"], )

    def test_repair_creates_sqlite_in_the_resolved_palace(self):
        """An external palace directory without sqlite is not active, and repair writes it there."""
        import sqlite3

        external = Path(self.temporary.name).resolve() / "central-palace"
        external.mkdir()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CHAOS_ENGINE_MEMPALACE", None)
            os.environ.pop("SHAFT_MEMPALACE", None)
            self.account_install()
            shutil.rmtree(self.project / PALACE, ignore_errors=True)
            os.environ["CHAOS_ENGINE_MEMPALACE"] = str(external)
            self.assertFalse(MODULE._central_palace_active(self.project))
            missing = MODULE._mempalace_sqlite_missing_finding(self.project)
            self.assertIsNotNone(missing)
            self.assertIn("sqlite_exact.sqlite3", missing["detail"])
            self.assertIn("repair --project . --component mempalace", missing["fixNext"])
            result = self.repair()
        self.assertEqual("repaired", result["status"])
        database = external / "sqlite_exact.sqlite3"
        self.assertTrue(database.is_file())
        self.assertFalse((self.project / PALACE).exists())
        connection = sqlite3.connect(database)
        try:
            name = connection.execute("select name from collections").fetchone()
        finally:
            connection.close()
        self.assertEqual(("mempalace_drawers",), name)
        with mock.patch.dict(os.environ, {"CHAOS_ENGINE_MEMPALACE": str(external)}):
            self.assertTrue(MODULE._central_palace_active(self.project))
            self.assertIsNone(MODULE._mempalace_sqlite_missing_finding(self.project))

    def test_opted_out_mcp_is_unchanged(self):
        with mock.patch.dict(os.environ, {self.hosts.WITH_MCP_ENV: "0"}):
            self.assertEqual("mcp-opted-out", self.hosts.mcp_runtime_status(self.project, None, {})["detail"])

    def test_full_mine_sets_aside_chroma_kg_quarantine_and_reports_specific_causes(self):
        import sqlite3
        from runtime.repo_layout import runtime_root

        deps_spec = importlib.util.spec_from_file_location("ce_deps_890", runtime_root(ROOT) / "dependencies.py")
        deps = importlib.util.module_from_spec(deps_spec)
        deps_spec.loader.exec_module(deps)
        palace = deps.mempalace_project_palace(self.project)
        palace.mkdir(parents=True, exist_ok=True)
        (palace / ".mined").mkdir()
        (palace / ".mined" / "stamp").write_text("old\n", encoding="utf-8")
        (palace / "chroma.sqlite3").write_bytes(b"legacy-chroma")
        uuid_dir = palace / "11111111-2222-3333-4444-555555555555"
        uuid_dir.mkdir()
        (uuid_dir / "data_level0.bin").write_bytes(b"vec")
        (palace / "knowledge_graph.sqlite3").write_bytes(b"kg")
        quarantine = palace / ".chaos-engine-quarantine" / "corrupt-20261215T004657Z"
        quarantine.mkdir(parents=True)
        (quarantine / "sqlite_exact.sqlite3").write_bytes(b"bad")
        (palace / ".mempalace").mkdir()
        (palace / ".mempalace" / "origin.json").write_text("{}", encoding="utf-8")

        aside = deps.set_aside_mempalace_index(self.project)
        self.assertIsNotNone(aside)
        assert aside is not None
        self.assertTrue((aside / "chroma.sqlite3").is_file())
        self.assertTrue((aside / "11111111-2222-3333-4444-555555555555" / "data_level0.bin").is_file())
        self.assertTrue((aside / "knowledge_graph.sqlite3").is_file())
        self.assertTrue((aside / ".chaos-engine-quarantine" / "corrupt-20261215T004657Z").is_dir())
        self.assertTrue((aside / ".mined" / "stamp").is_file())
        self.assertTrue((palace / ".mempalace" / "origin.json").is_file())

        prepared = deps.prepare_mempalace_project_target(self.project)
        db = prepared / "sqlite_exact.sqlite3"
        self.assertTrue(db.is_file())
        conn = sqlite3.connect(db)
        try:
            self.assertEqual(("mempalace_drawers",), conn.execute("select name from collections").fetchone())
        finally:
            conn.close()

        # Quarantined palace without sqlite heals cleanly via ensure_mempalace_exact_target (#895).
        db.unlink()
        (palace / ".chaos-engine-quarantine" / "corrupt-2").mkdir(parents=True)
        healed = deps.ensure_mempalace_exact_target(self.project)
        self.assertTrue(healed.is_file())

        # Unexpected leftover entry emits specific error cause.
        healed.unlink()
        (palace / "unexpected_blob.bin").write_bytes(b"x")
        with self.assertRaises(RuntimeError) as ctx:
            deps.ensure_mempalace_exact_target(self.project)
        self.assertIn("MemPalace init did not create the exact target:", str(ctx.exception))
        self.assertIn("unexpected_blob.bin", str(ctx.exception))

        # Non-directory or broken symlink palace emits specific cause.
        shutil.rmtree(palace)
        palace.write_text("not a dir", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx_nondir:
            deps.ensure_mempalace_exact_target(self.project)
        self.assertIn("symlink or non-directory", str(ctx_nondir.exception))
        if os.name != "nt" and hasattr(os, "symlink"):
            palace.unlink()
            os.symlink(self.project / "missing-target", palace)
            with self.assertRaises(RuntimeError) as ctx_broken_sym:
                deps.ensure_mempalace_exact_target(self.project)
            self.assertIn("symlink or non-directory", str(ctx_broken_sym.exception))


if __name__ == "__main__":
    unittest.main()
