"""Installer self-heal for host adapter drift with deps+core present (#5633)."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import ensure_import_path, installer_entry  # noqa: E402
from tests.scripts.ce_installed_fixture import load_unregistered  # noqa: E402
from tests.support.io_helpers import _TD  # noqa: E402
ensure_import_path(ROOT)
INSTALL = installer_entry(ROOT, "install.py")
SOURCE = ROOT
_HOSTS = ".chaos-engine-hosts.json"
_DEPS = ".chaos-engine-dependencies.json"
_CE = ".chaos-engine"
_MCP = ".mcp.json"
_MKT = ".claude-plugin/marketplace.json"
_A40, _B40, _C1, _C2 = "a" * 40, "b" * 40, "1" * 40, "2" * 40
_C64, _D64, _Z64 = "c" * 64, "d" * 64, "0" * 64
_EMPTY_MEM = {"before": {"exists": False, "files": {}}, "after": {"exists": False, "files": {}}}


def _src(r): return r / "chaos-engine-source"
def _iwd1(m, p, s): return m.install_with_dependencies(p, s, _C1)
def _patch_acct(m, f): return mock.patch.object(m, "load_dependency_controller", side_effect=f)
def _rj(p: Path): return json.loads(p.read_text(encoding="utf-8"))
def _wj(p: Path, data, pretty: bool = False): p.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n" if pretty else json.dumps(data), encoding="utf-8")
def _inst(tag: str): return load(INSTALL, f"chaos_engine_install_{tag}")
def _acct(install):
    lc = install.load_dependency_controller
    return lambda root_p: AccountDependencyController(lc(root_p))
def _setup_proj(install, root: Path):
    project = root / "project"
    project.mkdir()
    source = _src(root)
    _copy_checkout(source)
    loader = _acct(install)
    with _patch_acct(install, loader):
        _iwd1(install, project, source)
    return project, source, loader
def _seed_drift(project: Path, receipt_commit=_B40, active_token=_C64):
    (project / _CE).mkdir()
    _wj(project / _DEPS, {"schemaVersion": 2, "components": {}, "commands": {}})
    _wj(project / _HOSTS, {"schemaVersion": 1, "phase": "installed", "coreCommit": receipt_commit})
    (project / f".chaos-engine-hosts.active-{active_token}").write_bytes(b"")
    return {"source": {"commit": _B40}, "distribution": {"id": "repository", "policySha256": _Z64}}
def _drift_mkt(project: Path, name: str):
    mkt = project / _MKT
    drifted = _rj(mkt)
    drifted["name"] = name
    _wj(mkt, drifted, pretty=True)
    return mkt
def _add_foreign_mcp(project: Path, key: str, command="keep-me", args=("--foreign",)):
    mcp_path = project / _MCP
    raw = mcp_path.read_text(encoding="utf-8") if mcp_path.is_file() else "{}\n"
    payload = json.loads(raw) if raw.strip() else {}
    if not isinstance(payload, dict):
        payload = {}
    servers = payload.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
        payload["mcpServers"] = servers
    servers[key] = {"command": command, "args": list(args)}
    _wj(mcp_path, payload, pretty=True)
    return mcp_path
def _pending(desired, prior):
    return {"desiredCommit": desired, "priorCommit": prior, "priorHostReceipt": None, "priorAccountReceipt": None, "priorMempalaceState": _EMPTY_MEM}
def _install_fail_once(install, project: Path, source: Path, loader, message: str) -> bool:
    real_load = install.load_installed_controller
    raised = {"done": False}
    def load_hosts(installed_root, name):
        controller = real_load(installed_root, name)
        if name != "hosts" or installed_root.name != _CE:
            return controller
        original = controller.install
        def wrapped(*args, **kwargs):
            if not raised["done"] and kwargs.get("core_commit") == _C2 and "upgrade_snapshot" in kwargs:
                raised["done"] = True
                raise ValueError(message)
            return original(*args, **kwargs)
        controller.install = wrapped
        return controller
    with _patch_acct(install, loader), mock.patch.object(install, "load_installed_controller", side_effect=load_hosts):
        install.install_with_dependencies(project, source, _C2)
    return raised["done"]


def _ignore_checkout(directory, names):
    skipped = set(shutil.ignore_patterns("__pycache__", "*.pyc")(directory, names))
    if Path(directory).resolve() == SOURCE.resolve():
        skipped.update(name for name in names if name.startswith(("tmp", ".chaos-engine")))
        skipped.update({".agents", ".grok", ".git", "graphify-out", "tests", "docs", "addons", "scripts"} & set(names))
    return skipped


_CACHED_SOURCE: Path | None = None


def _copy_checkout(destination: Path) -> None:
    if _CACHED_SOURCE is not None and _CACHED_SOURCE.is_dir():
        shutil.copytree(_CACHED_SOURCE, destination)
        return
    try:
        shutil.copytree(SOURCE, destination, ignore=_ignore_checkout)
    except shutil.Error as error:
        rows = error.args[0] if error.args else []
        if not rows or any(not (isinstance(row, tuple) and len(row) >= 3 and Path(str(row[0])).name.startswith("tmp") and "No such file or directory" in str(row[2])) for row in rows):
            raise


_HERMETIC_HOST_CLIS = frozenset({"claude", "codex", "cursor", "opencode", "grok", "copilot", "gemini", "antigravity", "memory", "mempalace", "graphify", "code", "uv"})
_ORIG_SHUTIL_WHICH = shutil.which
_HERMETIC_HOME_DIR: tempfile.TemporaryDirectory[str] | None = None
_HERMETIC_ENV_PATCH = None
_HERMETIC_WHICH_PATCH = None


def setUpModule() -> None:  # noqa: N802 - unittest hook for hermetic #714 isolation.
    global _HERMETIC_HOME_DIR, _HERMETIC_ENV_PATCH, _HERMETIC_WHICH_PATCH, _CACHED_SOURCE
    import os

    _HERMETIC_HOME_DIR = tempfile.TemporaryDirectory()
    home = Path(_HERMETIC_HOME_DIR.name)
    cached = Path(_HERMETIC_HOME_DIR.name) / "_src_template"
    shutil.copytree(SOURCE, cached, ignore=_ignore_checkout)
    _CACHED_SOURCE = cached
    _HERMETIC_ENV_PATCH = mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home), "XDG_DATA_HOME": str(home / ".local" / "share"), "XDG_CONFIG_HOME": str(home / ".config"), "XDG_STATE_HOME": str(home / ".local" / "state"), "LOCALAPPDATA": str(home / "AppData" / "Local")})
    _HERMETIC_ENV_PATCH.start()
    _HERMETIC_WHICH_PATCH = mock.patch("shutil.which", side_effect=lambda cmd, *a, **kw: None if cmd in _HERMETIC_HOST_CLIS else _ORIG_SHUTIL_WHICH(cmd, *a, **kw))
    _HERMETIC_WHICH_PATCH.start()


def tearDownModule() -> None:  # noqa: N802 - unittest hook cleanup.
    global _CACHED_SOURCE
    _CACHED_SOURCE = None
    if _HERMETIC_WHICH_PATCH is not None:
        _HERMETIC_WHICH_PATCH.stop()
    if _HERMETIC_ENV_PATCH is not None:
        _HERMETIC_ENV_PATCH.stop()
    if _HERMETIC_HOME_DIR is not None:
        _HERMETIC_HOME_DIR.cleanup()


def load(path: Path, name: str):
    module = load_unregistered(name, path)
    if path == INSTALL:
        module.receipt_shim_hosts = lambda *_a, **_kw: ()
        if hasattr(module, "shutil"):
            module.shutil.which = lambda cmd, *a, **kw: None if cmd in _HERMETIC_HOST_CLIS else _ORIG_SHUTIL_WHICH(cmd, *a, **kw)
    return module


class AccountDependencyController:
    """Retain generation helpers while replacing only account provisioning."""

    def __init__(self, controller):
        self._controller = controller

    def __getattr__(self, name):
        return getattr(self._controller, name)

    def install_account_dependencies(self, project, _specification, **_kwargs):
        receipt = {
            "schemaVersion": 2,
            "scope": "user",
            "components": {name: {"status": "healthy", "action": "reused"} for name in ("uv", "python", "node", "java", "mempalace", "graphify", "memory", "context7")},
            "commands": {name: str(Path(sys.executable).resolve()) for name in ("python3", "node", "memory-mcp", "mempalace-mcp")},
        }
        _wj(project / _DEPS, receipt)
        return receipt


class HostAdapterDrift5633Test(unittest.TestCase):

    def test_invalid_full_snapshot_falls_back_to_receipt_bytes(self):
        """#6127: an image-map mismatch must not hide the original failure."""
        install = _inst("6127_invalid_full")
        with _TD() as temporary:
            project = Path(temporary)
            raw = b'{"phase":"installed"}\n'

            class Controller:
                def restore_snapshot(self, project, saved):
                    raise ValueError("ChaosEngine host snapshot is invalid")

            install._restore_captured_host_snapshot(project, Controller(), {"raw": raw, "receipt": {"phase": "installed"}, "images": {"AGENTS.md": b""}})
            self.assertEqual((project / _HOSTS).read_bytes(), raw)


    def test_receipt_only_snapshot_is_written_back_without_restore(self):
        """#6127: compensation must not call restore_snapshot for a raw receipt."""
        install = _inst("6127_restore_bytes")
        with _TD() as temporary:
            project = Path(temporary)
            raw = b'{"schemaVersion":1,"phase":"installed"}\n'
            calls = []

            class Controller:
                def restore_snapshot(self, project, saved):
                    calls.append(saved)

            install._restore_captured_host_snapshot(project, Controller(), {"raw": raw, "receipt": {"phase": "installed"}})
            self.assertEqual((project / _HOSTS).read_bytes(), raw)
            self.assertEqual(calls, [])


    def test_prior_host_receipt_image_keeps_parsed_receipt(self):
        """#6127: restore_snapshot needs the receipt dict, not raw bytes alone."""
        install = _inst("6127_prior_image")
        with _TD() as temporary:
            path = Path(temporary) / _HOSTS
            _wj(path, {"schemaVersion": 1, "phase": "installed", "coreCommit": _A40})
            image = install._prior_host_receipt_image(path)
        self.assertIsInstance(image, dict)
        self.assertIsInstance(image["raw"], bytes)
        self.assertEqual(image["receipt"]["phase"], "installed")

    def test_corecommit_mismatch_with_deps_quarantines(self):
        install = _inst("5633_corecommit")
        with _TD() as temporary:
            project = Path(temporary)
            manifest = _seed_drift(project, receipt_commit=_A40, active_token=_C64)
            with mock.patch.object(install, "try_verify_install", return_value=manifest), mock.patch.object(
                install, "peek_host_token", return_value=_C64
            ), mock.patch.object(install, "load_installed_controller") as loaded:
                self.assertTrue(install.upgrade_host_receipt_drift_needed(project))
                self.assertTrue(install.wiped_runtime_recovery_needed(project))
                moved = install.quarantine_orphaned_host_receipt(project)
            loaded.assert_not_called()
            self.assertIsNotNone(moved)
            self.assertFalse((project / _HOSTS).exists())
            self.assertFalse((project / f".chaos-engine-hosts.active-{_C64}").exists())
            self.assertTrue((project / ".chaos-engine-state" / "orphaned-hosts-receipt.json").exists())

    def test_token_mismatch_with_deps_quarantines_without_receipt_commit_check(self):
        install = _inst("5633_token")
        with _TD() as temporary:
            project = Path(temporary)
            manifest = _seed_drift(project, active_token=_D64)
            with mock.patch.object(install, "try_verify_install", return_value=manifest), mock.patch.object(
                install, "peek_host_token", return_value=_C64
            ):
                self.assertTrue(install.upgrade_host_receipt_drift_needed(project))
                moved = install.quarantine_orphaned_host_receipt(project)
            self.assertIsNotNone(moved)
            self.assertFalse((project / f".chaos-engine-hosts.active-{_D64}").exists())

    def test_healthy_matching_deps_core_not_quarantined(self):
        install = _inst("5633_healthy")
        with _TD() as temporary:
            project = Path(temporary)
            manifest = _seed_drift(project)
            controller = SimpleNamespace(verify=mock.Mock(return_value={"status": "healthy"}))
            with mock.patch.object(install, "try_verify_install", return_value=manifest), mock.patch.object(
                install, "peek_host_token", return_value=_C64
            ), mock.patch.object(install, "load_installed_controller", return_value=controller):
                self.assertFalse(install.upgrade_host_receipt_drift_needed(project))
                self.assertIsNone(install.quarantine_orphaned_host_receipt(project))
            self.assertTrue((project / _HOSTS).exists())
            self.assertTrue((project / f".chaos-engine-hosts.active-{_C64}").exists())

    def test_adapter_verify_drift_with_deps_quarantines(self):
        install = _inst("5633_verify")
        with _TD() as temporary:
            project = Path(temporary)
            manifest = _seed_drift(project)

            def boom(project_arg, core_commit=None):
                del project_arg, core_commit
                raise ValueError(f"ChaosEngine host adapter drift detected: {project / 'x'}")

            with mock.patch.object(install, "try_verify_install", return_value=manifest), mock.patch.object(
                install, "peek_host_token", return_value=_C64
            ), mock.patch.object(install, "load_installed_controller", return_value=SimpleNamespace(verify=boom)):
                self.assertTrue(install.upgrade_host_receipt_drift_needed(project))
                moved = install.quarantine_orphaned_host_receipt(project)
            self.assertIsNotNone(moved)
            self.assertFalse((project / _HOSTS).exists())

    def test_repair_hosts_heals_live_adapter_drift_preserving_foreign_mcp(self):
        install = _inst("5633_repair")
        with _TD() as temporary:
            project, _source, loader = _setup_proj(install, Path(temporary))
            mcp_path = _add_foreign_mcp(project, "user-foreign-5633")
            # Rebind once so receipt after images include the foreign MCP server.
            with _patch_acct(install, loader):
                repaired = install.repair_component(project, "hosts")
            self.assertEqual("repaired", repaired["status"])

            self.assertTrue((project / _MKT).is_file())
            _drift_mkt(project, "drifted-by-git-restore-5633")

            self.assertTrue(install.upgrade_host_receipt_drift_needed(project))
            # Pre-heal repair path used to fail closed; must succeed now.
            with _patch_acct(install, loader):
                result = install.repair_component(project, "hosts")
            self.assertEqual("repaired", result["status"])
            self.assertEqual("rebind", result["action"])
            self.assertFalse(install.upgrade_host_receipt_drift_needed(project))
            self.assertTrue((project / _HOSTS).exists())
            healed_mcp = _rj(mcp_path)
            self.assertIn("user-foreign-5633", healed_mcp.get("mcpServers", {}))
            self.assertEqual("keep-me", healed_mcp["mcpServers"]["user-foreign-5633"]["command"])

    def test_reinstall_heals_drift_without_manual_quarantine(self):
        install = _inst("5633_reinstall")
        with _TD() as temporary:
            project, source, loader = _setup_proj(install, Path(temporary))
            _drift_mkt(project, "drifted-upgrade-5633")
            self.assertTrue(install.upgrade_host_receipt_drift_needed(project))

            with _patch_acct(install, loader):
                install.install_with_dependencies(project, source, _C2)

            self.assertFalse(install.upgrade_host_receipt_drift_needed(project))
            self.assertEqual(_C2, _rj(project / _HOSTS).get("coreCommit"))

    def test_rematerialize_preflight_drift_self_heals_without_fail_close(self):
        """#5685: provision-path preflight drift after core rematerialize must not CE-INSTALL-FAILED."""
        install = _inst("5685_provision_drift")
        with _TD() as temporary:
            project, source, loader = _setup_proj(install, Path(temporary))
            mcp_path = _add_foreign_mcp(project, "user-foreign-5685")
            _drift_mkt(project, "drifted-provision-5685")
            self.assertTrue((project / _HOSTS).is_file())
            self.assertTrue((project / _CE).is_dir())

            with mock.patch.object(install, "upgrade_host_receipt_drift_needed", return_value=False), _patch_acct(install, loader):
                install.install_with_dependencies(project, source, _C2)

            self.assertEqual(_C2, _rj(project / _HOSTS).get("coreCommit"))
            self.assertEqual("keep-me", _rj(mcp_path)["mcpServers"]["user-foreign-5685"]["command"])
            self.assertTrue((project / _CE).is_dir())

    def test_preflight_snapshot_invalid_self_heals_on_upgrade_bind(self):
        """#7463: upgrade_snapshot validation failure must quarantine+rebind, not CE-INSTALL-FAILED."""
        install = _inst("7463_snapshot_invalid")
        msg = "ChaosEngine host preflight snapshot is invalid"
        with _TD() as temporary:
            project, source, loader = _setup_proj(install, Path(temporary))
            self.assertTrue(_install_fail_once(install, project, source, loader, msg))
            self.assertEqual(_C2, _rj(project / _HOSTS).get("coreCommit"))
            self.assertTrue((project / _CE).is_dir())
            self.assertTrue(install._is_healable_host_drift(ValueError(msg)))

    def test_live_bind_drift_rebind_keeps_exact_prior_receipt(self):
        """#6126: quarantine+rebind must keep upgrade_snapshot for a real rollback."""
        install = _inst("6126_rebind")
        with _TD() as temporary:
            project, source, loader = _setup_proj(install, Path(temporary))
            self.assertTrue(_install_fail_once(install, project, source, loader, "ChaosEngine host adapter drift detected: .claude/settings.json"))
            receipt = _rj(project / _HOSTS)
            self.assertEqual(_C2, receipt.get("coreCommit"))
            self.assertIsInstance(receipt.get("rollbackPreviousReceipt"), str)
            self.assertTrue(receipt["rollbackPreviousReceipt"])
            self.assertEqual(_C2, install.verify_install(project / _CE)["source"]["commit"])
            with _patch_acct(install, loader):
                install.rollback(project)
            self.assertEqual(_C1, install.verify_install(project / _CE)["source"]["commit"])


class OrphanCoreMissingHosts5636Test(unittest.TestCase):
    def test_recover_clears_account_journal_when_hosts_receipt_absent(self):
        install = _inst("5636_journal")
        with _TD() as temporary:
            project = Path(temporary)
            core = project / _CE
            core.mkdir()
            _wj(core / "manifest.json", {"schemaVersion": 1, "source": {"commit": _B40, "kind": "local"}, "distribution": {"id": "portable", "policySha256": _Z64}, "files": {}, "hostToken": _C64})
            journal_dir = project / ".chaos-engine-account-rollback"
            journal_dir.mkdir()
            pending = _pending(_A40, _B40)
            _wj(journal_dir / "journal.json", {"schemaVersion": 1, **pending, "integritySha256": _Z64})
            # Bypass integrity of journal via patching read
            with mock.patch.object(install, "read_account_rollback_journal", return_value=pending), mock.patch.object(
                install, "remove_account_rollback_journal"
            ) as removed, mock.patch.object(install, "try_verify_install", return_value={"source": {"commit": _B40}, "distribution": {"id": "portable", "policySha256": _Z64}}):
                install.recover_account_rollback_journal(project)
            removed.assert_called_once_with(project)

    def test_orphan_core_gate_and_repair_writes_hosts_receipt(self):
        install = _inst("5636_repair")
        with _TD() as temporary:
            project, _source, loader = _setup_proj(install, Path(temporary))
            # Simulate #5631 keep-core + lost hosts receipt + stale account journal.
            hosts = project / _HOSTS
            self.assertTrue(hosts.is_file())
            hosts.unlink()
            for anchor in project.glob(".chaos-engine-hosts.active-*"):
                anchor.unlink()
            journal_dir = project / ".chaos-engine-account-rollback"
            journal_dir.mkdir(exist_ok=True)
            (journal_dir / "journal.json").write_text("{}", encoding="utf-8")
            self.assertTrue(install.orphan_core_without_hosts_receipt(project))

            with _patch_acct(install, loader), mock.patch.object(
                install, "read_account_rollback_journal", return_value=_pending(_C2, _C1)
            ):
                result = install.repair_component(project, "hosts")
            self.assertEqual("repaired", result["status"])
            self.assertTrue(hosts.is_file())
            self.assertFalse(install.orphan_core_without_hosts_receipt(project))
            receipt = _rj(hosts)
            self.assertEqual("installed", receipt.get("phase"))
            self.assertEqual(_C1, receipt.get("coreCommit"))

    def test_issue_692_missing_anchor_self_heals_crlf_and_state_anchor(self):
        install = _inst("692")
        hosts = load(ROOT / "harness" / "runtime" / "hosts.py", "chaos_engine_hosts_692")
        with _TD() as temporary:
            project, _source, loader = _setup_proj(install, Path(temporary))
            # Newly created anchors live under .chaos-engine-state/hosts.active-*
            state_anchors = list((project / ".chaos-engine-state").glob("hosts.active-*"))
            self.assertEqual(1, len(state_anchors))
            self.assertEqual([], list(project.glob(".chaos-engine-hosts.active-*")))
            # Preserve foreign MCP server and simulate CRLF checkout + deleted anchor (#692).
            mcp_path = _add_foreign_mcp(project, "custom-foreign", command="echo", args=("ok",))
            agents = project / "AGENTS.md"
            if agents.is_file():
                agents.write_bytes(agents.read_bytes().replace(b"\n", b"\r\n"))
            state_anchors[0].unlink()
            self.assertTrue(install.upgrade_host_receipt_drift_needed(project))
            self.assertTrue(install._is_healable_host_drift(ValueError("ChaosEngine host anchor is missing")))
            with _patch_acct(install, loader):
                result = install.repair_component(project, "hosts")
            self.assertEqual("repaired", result["status"])
            self.assertEqual(1, len(list((project / ".chaos-engine-state").glob("hosts.active-*"))))
            self.assertIn("custom-foreign", _rj(mcp_path).get("mcpServers", {}))
            # CRLF on AGENTS.md does not trigger false host adapter drift.
            if agents.is_file():
                agents.write_bytes(agents.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
                self.assertEqual("healthy", hosts.verify(project)["status"])


if __name__ == "__main__":
    unittest.main()
