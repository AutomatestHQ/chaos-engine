"""Transactional standalone ChaosEngine installer tests (#4793)."""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess  # nosec B404 - tests run the fixed local installer only.
import sys
import tempfile
import unittest
import unittest.mock as mock
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import evals_experiments_root, install_doc, installer_entry, manifest_path, runtime_root  # noqa: E402
INSTALLER = installer_entry(ROOT, "install.py")
SOURCE = ROOT
TEST_COMMIT = "1" * 40

SPEC = importlib.util.spec_from_file_location("chaos_engine_installer", INSTALLER)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("installer test module could not be loaded")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
# setUpModule patches repair_component offline; #6225 tests need the real core branch.
REAL_REPAIR_COMPONENT = MODULE.repair_component

# Doctor self-heal reaches `repair_component`, which runs a live `uv tool
# install` (network, minutes). Tests that need it opt in explicitly (#6202).
LIVE_INSTALL_ENV = "CHAOS_ENGINE_LIVE_INSTALL_TESTS"
_LIVE_INSTALL_PATCH = None


def _offline_repair(project, component, **_kwargs):
    raise RuntimeError(f"live repair of {component!r} is disabled in unit tests; set {LIVE_INSTALL_ENV}=1")


def setUpModule():
    global _LIVE_INSTALL_PATCH
    if os.environ.get(LIVE_INSTALL_ENV) == "1":
        return
    _LIVE_INSTALL_PATCH = mock.patch.object(MODULE, "repair_component", _offline_repair)
    _LIVE_INSTALL_PATCH.start()


def tearDownModule():
    if _LIVE_INSTALL_PATCH is not None:
        _LIVE_INSTALL_PATCH.stop()


def load_module(path: Path):
    spec = importlib.util.spec_from_file_location("chaos_engine_test_dependency", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("installed controller test module could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LegacyDependencyController:
    """Expose an installed controller through the pre-generation test seam."""

    GENERATION_CAPABILITIES = frozenset({"active_generation", "generation_environment", "generation_install_plan", "pointer_records", "prepare_candidate", "publish_pointer", "remove_generation", "validated_previous", })

    def __init__(self, controller):
        """Wrap a controller while hiding generation-era capabilities."""
        self._controller = controller

    def __getattr__(self, name):
        """Delegate capabilities that existed before immutable generations."""
        if name in self.GENERATION_CAPABILITIES:
            raise AttributeError(name)
        return getattr(self._controller, name)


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
        project.joinpath(".chaos-engine-dependencies.json").write_text(json.dumps(receipt), encoding="utf-8")
        return receipt


def legacy_dependency_controller_fixture():
    load_controller = MODULE.load_dependency_controller

    def load_without_generation_capabilities(installed_root: Path):
        return LegacyDependencyController(load_controller(installed_root))

    return mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_without_generation_capabilities, )


class ChaosEngineDependenciesRunner:
    def __init__(self, runtime: Path):
        self.runtime = runtime

    def __call__(self, command, environment):
        del environment
        executable = Path(command[0])
        if not executable.exists() and executable.is_relative_to(self.runtime.parent):
            executable.parent.mkdir(parents=True, exist_ok=True)
            executable.write_text("tool\n", encoding="utf-8")
        return SimpleNamespace(stdout="tool 1.0\n", stderr="")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def module_source(path: Path) -> str:
    """Loader text plus ordered part files when the module is split."""
    parts = path.parent / f"{path.stem}_parts"
    chunks = [path.read_text(encoding="utf-8")]
    if parts.is_dir():
        chunks.extend(item.read_text(encoding="utf-8") for item in sorted(parts.glob("*.py")))
    return "".join(chunks)


def rewrite_split(path: Path, old: str, new: str) -> None:
    """Replace a phrase in a split module. The phrase may live in a part file."""
    targets = [path]
    part_dir = path.parent / f"{path.stem}_parts"
    if part_dir.is_dir():
        targets.extend(sorted(part_dir.glob("*.py")))
    changed = False
    for target in targets:
        text = target.read_text(encoding="utf-8")
        updated = text.replace(old, new)
        if updated != text:
            target.write_text(updated, encoding="utf-8")
            changed = True
    if not changed:
        raise AssertionError(f"{old!r} not found under {path}")


def copy_source(destination: Path) -> Path:
    patterns = shutil.ignore_patterns("__pycache__", "*.pyc")

    def ignored(directory, names):
        skipped = set(patterns(directory, names))
        if Path(directory).resolve() == SOURCE.resolve():
            skipped |= {".git", "tests", ".chaos-engine-state", ".chaos-engine"} & set(names)
            skipped.update(name for name in names if name.startswith("tmp"))
        return skipped

    copied = Path(shutil.copytree(SOURCE, destination, ignore=ignored))
    # CE-10: the project pack ships beside the core tree when running inside a sibling SHAFT workspace.
    ce_pack = SOURCE.parent / "shaft-skills/ce-pack"
    if ce_pack.is_dir():
        shutil.copytree(ce_pack, copied.parent / "shaft-skills/ce-pack", ignore=ignored, dirs_exist_ok=True, )
    return copied


def _harness_tree(root: Path) -> Path:
    return root / "harness" if (root / "harness").is_dir() else root


def tree_digest(root: Path) -> dict[str, str]:
    return {path.relative_to(root).as_posix(): sha256(path) for path in root.rglob("*") if path.is_file()}


def create_chroma_state(path: Path) -> None:
    database = sqlite3.connect(path)
    try:
        database.executescript(
            """
            CREATE TABLE collections (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, dimension INTEGER,
                database_id TEXT NOT NULL, config_json_str TEXT, schema_str TEXT
            );
            CREATE TABLE segments (
                id TEXT PRIMARY KEY, type TEXT NOT NULL, scope TEXT NOT NULL,
                collection TEXT NOT NULL
            );
            CREATE TABLE embeddings_queue (
                seq_id INTEGER PRIMARY KEY, created_at TIMESTAMP NOT NULL,
                operation INTEGER NOT NULL, topic TEXT NOT NULL, id TEXT NOT NULL,
                vector BLOB, encoding TEXT, metadata TEXT
            );
            """
        )
        database.commit()
    finally:
        database.close()


class ChaosEngineInstallerTest(unittest.TestCase):
    def symlink_or_skip(self, target: Path | str, link: Path) -> None:
        try:
            link.symlink_to(target)
        except OSError as error:
            if os.name == "nt" and getattr(error, "winerror", None) == 1314:
                self.skipTest("Windows symlink privilege is unavailable")
            raise

    def test_cache_commands_are_public_and_component_scoped(self):
        status = MODULE.parser().parse_args(["cache", "status", "--component", "maven-tools-mcp"])
        purge = MODULE.parser().parse_args(["cache", "purge", "--component", "maven-tools-mcp", "--version", "3.2.0", ])

        self.assertEqual(("cache", "status", "maven-tools-mcp"), (status.command, status.cache_command, status.component))
        self.assertEqual("3.2.0", purge.version)

    def test_default_install_uses_user_account_dependencies_not_private_generation(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            specification = json.loads((manifest_path(SOURCE, "dependencies.json")).read_text(encoding="utf-8"))
            controller = SimpleNamespace(
                load_specification=lambda _path: specification,
                install_account_dependencies=mock.Mock(
                    return_value={"schemaVersion": 2, "components": {}, "commands": {"memory-mcp": "/user/bin/memory-mcp", "mempalace-mcp": "/user/bin/mempalace-mcp", "node": "/user/bin/node", "python3": "/user/bin/python3.14", }, }
                ),
            )
            with mock.patch.object(MODULE, "load_dependency_controller", return_value=controller):
                installed = MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, with_maven_tools=False)

            self.assertEqual((project / ".chaos-engine").resolve(), installed)
            controller.install_account_dependencies.assert_called_once_with(project.resolve(), specification)
            self.assertFalse(project.joinpath(".chaos-engine-runtime-current.json").exists())
            mcp = json.loads(project.joinpath(".mcp.json").read_text(encoding="utf-8"))
            # #6199: CLI-equivalent servers (context7, memory, mempalace) are opt-in.
            self.assertNotIn("context7", mcp["mcpServers"])

    def test_successful_install_reconciles_only_stale_detected_client_plugins(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            activations = []
            load_controller = MODULE.load_installed_controller

            def load_with_activation_probe(root, name):
                controller = load_controller(root, name)
                if name == "hosts":
                    controller.activate_detected_plugins = mock.Mock(return_value={"clients": {}})
                    controller.detected_plugin_status = mock.Mock(return_value={"codex": {"plugin": "stale"}})
                    activations.append(controller.activate_detected_plugins)
                return controller

            with mock.patch.object(MODULE, "load_installed_controller", side_effect=load_with_activation_probe):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, with_maven_tools=False, )
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, with_maven_tools=False, )

            self.assertEqual(1, sum(item.call_count for item in activations))

    def test_successful_install_does_not_activate_absent_client_plugins(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            activations = []
            load_controller = MODULE.load_installed_controller

            def load_with_absent_client(root, name):
                controller = load_controller(root, name)
                if name == "hosts":
                    controller.activate_detected_plugins = mock.Mock(return_value={"clients": {}})
                    controller.detected_plugin_status = mock.Mock(return_value={"codex": {"plugin": "absent"}})
                    activations.append(controller.activate_detected_plugins)
                return controller

            with mock.patch.object(MODULE, "load_installed_controller", side_effect=load_with_absent_client):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, with_maven_tools=False, )
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, with_maven_tools=False, )

            self.assertEqual(0, sum(item.call_count for item in activations))

    def test_account_update_rollback_does_not_require_a_generation_pointer(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                return AccountDependencyController(load_controller(installed_root))

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "1" * 40)
                MODULE.install_with_dependencies(project, SOURCE, "2" * 40)
                MODULE.rollback(project)

            self.assertEqual("1" * 40, MODULE.status(project)["commit"])
            self.assertFalse(project.joinpath(".chaos-engine-runtime-current.json").exists())

    def test_account_rollback_accepts_a_host_route_added_by_the_candidate(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            base_source = copy_source(Path(temporary) / "base-source")
            base_hosts_py = _harness_tree(base_source) / "runtime" / "hosts.py"
            needle = '        "antigravity": "AGENTS.md",\n'
            targets = [base_hosts_py]
            part_dir = base_hosts_py.parent / "hosts_parts"
            if part_dir.is_dir():
                targets.extend(sorted(part_dir.glob("*.py")))
            before = "".join(path.read_text(encoding="utf-8") for path in targets)
            after = []
            for path in targets:
                updated = path.read_text(encoding="utf-8").replace(needle, "")
                after.append(updated)
                path.write_text(updated, encoding="utf-8")
            self.assertNotEqual(before, "".join(after))
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                return AccountDependencyController(load_controller(installed_root))

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, base_source, "1" * 40)
                base_controller = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
                self.assertNotIn("antigravity", base_controller.host_routes())
                MODULE.install_with_dependencies(project, SOURCE, "2" * 40)
                candidate = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
                self.assertIn("antigravity", candidate.read_receipt(project)[0]["hosts"])
                MODULE.rollback(project)

            restored = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            receipt, _raw = restored.read_receipt(project)
            self.assertNotIn("antigravity", receipt["hosts"])
            self.assertEqual("1" * 40, receipt["coreCommit"])

    def test_account_rollback_restores_exact_host_receipt_without_cross_journal(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                return AccountDependencyController(load_controller(installed_root))

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "1" * 40)
                base_hosts = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
                _base_receipt, base_raw = base_hosts.read_receipt(project)
                base_images = base_hosts.decode_images(_base_receipt["after"], nullable=True)
                base_account_receipt = project / ".chaos-engine-dependencies.json"
                base_account_raw = base_account_receipt.read_bytes() + b"\n"
                base_account_receipt.write_bytes(base_account_raw)
                MODULE.install_with_dependencies(project, SOURCE, "2" * 40)
                self.assertNotEqual(base_account_raw, base_account_receipt.read_bytes())
                with mock.patch.object(MODULE, "write_cross_rollback_journal") as journal:
                    MODULE.rollback(project)

            journal.assert_not_called()
            restored_hosts = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            _restored_receipt, restored_raw = restored_hosts.read_receipt(project)
            self.assertEqual(base_raw, restored_raw)
            self.assertEqual(base_images, restored_hosts.current_images(project))
            self.assertEqual(base_account_raw, base_account_receipt.read_bytes())

    def test_account_upgrade_failure_restores_core_after_account_journal_recovery(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            load_controller = MODULE.load_dependency_controller

            def account_controller(installed_root):
                return AccountDependencyController(load_controller(installed_root))

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "1" * 40)
            base_receipt = project.joinpath(".chaos-engine-dependencies.json").read_bytes()
            changed_source = copy_source(Path(temporary) / "changed")
            changed_hosts = _harness_tree(changed_source) / "runtime" / "hosts.py"
            changed_hosts.write_text(changed_hosts.read_text(encoding="utf-8") + "\n# changed fixture\n", encoding="utf-8", )

            class FailingController:
                def __init__(self, delegate):
                    self.delegate = delegate

                def __getattr__(self, name):
                    return getattr(self.delegate, name)

                def install_account_dependencies(self, target, _specification):
                    target.joinpath(".chaos-engine-dependencies.json").write_text("candidate\n", encoding="utf-8")
                    raise RuntimeError("dependency setup blocked: python")

            def failing_controller(installed_root):
                return FailingController(load_controller(installed_root))

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=failing_controller):
                with self.assertRaisesRegex(RuntimeError, "dependency setup blocked: python"):
                    MODULE.install_with_dependencies(project, changed_source, "2" * 40)

            self.assertEqual(base_receipt, project.joinpath(".chaos-engine-dependencies.json").read_bytes(), )
            self.assertFalse(project.joinpath(MODULE.CROSS_ROLLBACK_JOURNAL_NAME).exists())
            self.assertFalse(project.joinpath(MODULE.ACCOUNT_ROLLBACK_JOURNAL_NAME).exists())

    def test_repeated_account_upgrades_finalize_each_rollback_journal(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            load_controller = MODULE.load_dependency_controller

            def account_controller(installed_root):
                return AccountDependencyController(load_controller(installed_root))

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=account_controller):
                for commit in ("1" * 40, "2" * 40, "3" * 40):
                    MODULE.install_with_dependencies(project, SOURCE, commit)

            self.assertEqual("3" * 40, MODULE.status(project)["commit"])
            self.assertFalse(project.joinpath(MODULE.ACCOUNT_ROLLBACK_JOURNAL_NAME).exists())

    def test_incomplete_durable_host_receipt_falls_back_to_journal_recovery(self):
        controller = SimpleNamespace(
            ROLLBACK_PREVIOUS_RECEIPT="rollbackPreviousReceipt",
            ROLLBACK_PREVIOUS_ACCOUNT_RECEIPT="rollbackPreviousAccountReceipt",
            ROLLBACK_PREVIOUS_MEMPALACE_STATE="rollbackPreviousMempalaceState",
            read_receipt=lambda _project: ({"phase": "installed", "coreCommit": "1" * 40}, b"receipt"),
            validate_rollback_mempalace_state=lambda _value: (_ for _ in ()).throw(ValueError("ChaosEngine MemPalace rollback state is invalid")),
        )
        pending = {"priorCommit": "1" * 40, "priorHostReceipt": None, "priorAccountReceipt": None, "priorMempalaceState": {"before": {"exists": True, "files": {}}}, }

        self.assertFalse(MODULE._account_upgrade_host_receipt_is_durable(Path("."), controller, pending))

    def test_account_upgrade_crash_recovers_durable_pre_mutation_journal(self):
        """A process death after account mutation must restart from exact base data."""
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                return AccountDependencyController(load_controller(installed_root))

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "1" * 40)
            receipt_path = project / ".chaos-engine-dependencies.json"
            base_receipt = receipt_path.read_bytes()

            crash_script = """
import importlib.util
import json
import os
import sys
from pathlib import Path

installer_path = Path(sys.argv[1])
source = Path(sys.argv[2])
project = Path(sys.argv[3])
spec = importlib.util.spec_from_file_location("crash_installer", installer_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
original = module.load_dependency_controller

class Controller:
    def __init__(self, delegate):
        self.delegate = delegate
    def __getattr__(self, name):
        return getattr(self.delegate, name)
    def install_account_dependencies(self, target, _specification):
        journal = target / ".chaos-engine-account-rollback" / "journal.json"
        if not journal.is_file():
            os._exit(87)
        target.joinpath(".chaos-engine-dependencies.json").write_text(json.dumps({
            "schemaVersion": 2, "scope": "user", "components": {}, "commands": {}
        }), encoding="utf-8")
        palace = target / ".chaos-engine-state" / "mempalace"
        palace.mkdir(parents=True, exist_ok=True)
        palace.joinpath("sqlite_exact.sqlite3").write_bytes(b"candidate")
        os._exit(86)

module.load_dependency_controller = lambda root: Controller(original(root))
module.install_with_dependencies(project, source, "2" * 40)
"""
            crashed = subprocess.run([sys.executable, "-c", crash_script, str(INSTALLER), str(SOURCE), str(project)], capture_output=True, text=True, check=False, )
            self.assertEqual(86, crashed.returncode)
            self.assertTrue(project.joinpath(".chaos-engine-account-rollback/journal.json").is_file())

            seen_receipts = []

            def load_resuming_account_controller(installed_root):
                controller = AccountDependencyController(load_controller(installed_root))
                install_account = controller.install_account_dependencies

                def record_base_then_install(target, specification):
                    seen_receipts.append(target.joinpath(".chaos-engine-dependencies.json").read_bytes())
                    return install_account(target, specification)

                controller.install_account_dependencies = record_base_then_install
                return controller

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_resuming_account_controller, ):
                MODULE.install_with_dependencies(project, SOURCE, "2" * 40)

            self.assertEqual([base_receipt], seen_receipts)
            self.assertFalse(project.joinpath(".chaos-engine-state/mempalace").exists())
            self.assertFalse(project.joinpath(".chaos-engine-account-rollback").exists())
            self.assertEqual("2" * 40, MODULE.status(project)["commit"])

    def test_account_journal_recovers_format_only_prior_host_receipt(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                return AccountDependencyController(load_controller(installed_root))

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "1" * 40)
            host_receipt = project / ".chaos-engine-hosts.json"
            exact_raw = host_receipt.read_bytes() + b"\n"
            host_receipt.write_bytes(exact_raw)
            self.assertNotEqual(MODULE.load_installed_controller(project / ".chaos-engine", "hosts").receipt_bytes(json.loads(exact_raw.decode("utf-8")), project, ), exact_raw, )

            crash_script = """
import importlib.util
import json
import os
import sys
from pathlib import Path

installer_path = Path(sys.argv[1])
source = Path(sys.argv[2])
project = Path(sys.argv[3])
spec = importlib.util.spec_from_file_location("crash_installer", installer_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
original = module.load_dependency_controller

class Controller:
    def __init__(self, delegate):
        self.delegate = delegate
    def __getattr__(self, name):
        return getattr(self.delegate, name)
    def install_account_dependencies(self, target, _specification):
        journal = target / ".chaos-engine-account-rollback" / "journal.json"
        if not journal.is_file():
            os._exit(87)
        target.joinpath(".chaos-engine-dependencies.json").write_text(json.dumps({
            "schemaVersion": 2, "scope": "user", "components": {}, "commands": {}
        }), encoding="utf-8")
        os._exit(86)

module.load_dependency_controller = lambda root: Controller(original(root))
module.install_with_dependencies(project, source, "2" * 40)
"""
            crashed = subprocess.run([sys.executable, "-c", crash_script, str(INSTALLER), str(SOURCE), str(project)], capture_output=True, text=True, check=False, )
            self.assertEqual(86, crashed.returncode)
            self.assertTrue(project.joinpath(".chaos-engine-account-rollback/journal.json").is_file())

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "2" * 40)

            self.assertFalse(project.joinpath(".chaos-engine-account-rollback").exists())
            self.assertEqual("2" * 40, MODULE.status(project)["commit"])

    def test_status_and_doctor_report_recovery_for_interrupted_account_journal(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                return AccountDependencyController(load_controller(installed_root))

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "1" * 40)

            crash_script = """
import importlib.util
import json
import os
import sys
from pathlib import Path

installer_path = Path(sys.argv[1])
source = Path(sys.argv[2])
project = Path(sys.argv[3])
spec = importlib.util.spec_from_file_location("crash_installer", installer_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
original = module.load_dependency_controller

class Controller:
    def __init__(self, delegate):
        self.delegate = delegate
    def __getattr__(self, name):
        return getattr(self.delegate, name)
    def install_account_dependencies(self, target, _specification):
        journal = target / ".chaos-engine-account-rollback" / "journal.json"
        if not journal.is_file():
            os._exit(87)
        target.joinpath(".chaos-engine-dependencies.json").write_text(json.dumps({
            "schemaVersion": 2, "scope": "user", "components": {}, "commands": {}
        }), encoding="utf-8")
        os._exit(86)

module.load_dependency_controller = lambda root: Controller(original(root))
module.install_with_dependencies(project, source, "2" * 40)
"""
            crashed = subprocess.run([sys.executable, "-c", crash_script, str(INSTALLER), str(SOURCE), str(project)], capture_output=True, text=True, check=False, )
            self.assertEqual(86, crashed.returncode)
            self.assertTrue(project.joinpath(".chaos-engine-account-rollback/journal.json").is_file())

            status = MODULE.status_with_dependencies(project)
            doctor = MODULE.doctor_with_dependencies(project, verify_clients=False)
            rendered_status = MODULE.status_json(project)
            rendered_doctor = MODULE.status_json(project, active_probes=True)

            self.assertEqual("recovery-required", status["status"])
            self.assertEqual("recovery-required", doctor["status"])
            self.assertEqual(2, rendered_status["schemaVersion"])
            self.assertEqual(2, rendered_doctor["schemaVersion"])
            self.assertEqual("status", rendered_status["kind"])
            self.assertEqual("doctor", rendered_doctor["kind"])
            self.assertEqual("recovery-required", rendered_status["status"])
            self.assertEqual("recovery-required", rendered_doctor["status"])
            self.assertEqual(rendered_status, MODULE.validate_diagnostic_json(rendered_status), )
            self.assertEqual(rendered_doctor, MODULE.validate_diagnostic_json(rendered_doctor), )
            self.assertNotIn("diagnosticCode", rendered_status)
            self.assertNotIn("diagnosticCode", rendered_doctor)

    def test_restore_candidate_mempalace_allows_nested_dirs_with_matching_digests(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            palace = project / ".chaos-engine-state" / "mempalace"
            nested = palace / ".mempalace"
            nested.mkdir(parents=True)
            nested.joinpath("origin.json").write_text('{"wing":"exact"}\n', encoding="utf-8")
            palace.joinpath(".mined").write_bytes(b"mined\n")
            palace.joinpath("sqlite_exact.sqlite3").write_bytes(b"candidate sqlite")
            exists, files = MODULE.project_setup_output_files(project, MODULE.MEMPALACE_STATE_OUTPUT)
            self.assertTrue(exists)
            self.assertEqual({".mempalace/origin.json", ".mined", "sqlite_exact.sqlite3", }, set(files), )

            MODULE.restore_candidate_mempalace_state(project, {"before": {"exists": False, "files": {}}, "after": {"exists": True, "files": files}, }, )
            self.assertFalse(palace.exists())

    def test_restore_candidate_mempalace_refuses_extra_empty_nested_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            palace = project / ".chaos-engine-state" / "mempalace"
            nested = palace / ".mempalace"
            nested.mkdir(parents=True)
            origin = nested.joinpath("origin.json")
            origin.write_text('{"wing":"exact"}\n', encoding="utf-8")
            exists, files = MODULE.project_setup_output_files(project, MODULE.MEMPALACE_STATE_OUTPUT)
            self.assertTrue(exists)
            self.assertEqual({".mempalace/origin.json"}, set(files))
            rooms = nested / "rooms"
            rooms.mkdir()

            with self.assertRaises(ValueError) as raised:
                MODULE.restore_candidate_mempalace_state(project, {"before": {"exists": False, "files": {}}, "after": {"exists": True, "files": files}, }, )
            message = str(raised.exception)
            self.assertIn("candidate MemPalace state changed", message)
            payload = json.loads(message[message.index("{") :])
            self.assertEqual(".chaos-engine-state/mempalace/.mempalace/rooms", payload["path"], )
            self.assertIsNone(payload["expectedDigest"])
            self.assertIsNone(payload["actualDigest"])
            self.assertEqual("project", payload["owner"])
            self.assertEqual("blocked", payload["action"])
            self.assertTrue(rooms.is_dir())
            self.assertEqual('{"wing":"exact"}\n', origin.read_text(encoding="utf-8"))

    def test_restore_candidate_mempalace_refuses_extra_non_ancestor_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            palace = project / ".chaos-engine-state" / "mempalace"
            palace.mkdir(parents=True)
            palace.joinpath("sqlite_exact.sqlite3").write_bytes(b"candidate sqlite")
            palace.joinpath("foreign-dir").mkdir()
            exists, files = MODULE.project_setup_output_files(project, MODULE.MEMPALACE_STATE_OUTPUT)
            self.assertEqual({"sqlite_exact.sqlite3"}, set(files))

            with self.assertRaisesRegex(ValueError, "candidate MemPalace state changed"):
                MODULE.restore_candidate_mempalace_state(project, {"before": {"exists": False, "files": {}}, "after": {"exists": True, "files": files}, }, )
            self.assertTrue(palace.joinpath("foreign-dir").is_dir())
            self.assertEqual(b"candidate sqlite", palace.joinpath("sqlite_exact.sqlite3").read_bytes(), )

    def test_three_generation_failure_retry_restores_exact_generation_two_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                return AccountDependencyController(load_controller(installed_root))

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "1" * 40)
                MODULE.install_with_dependencies(project, SOURCE, "2" * 40)

            host_receipt = project / ".chaos-engine-hosts.json"
            account_receipt = project / ".chaos-engine-dependencies.json"
            generation_two_host = host_receipt.read_bytes()
            generation_two_account = account_receipt.read_bytes()
            format_only_host = generation_two_host + b"\n"
            host_receipt.write_bytes(format_only_host)
            hosts = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            self.assertNotEqual(hosts.receipt_bytes(json.loads(format_only_host.decode("utf-8")), project, ), format_only_host, )
            self.assertNotEqual(hosts.rollback_base_receipt(project, format_only_host), format_only_host, )

            crash_script = """
import importlib.util
import json
import os
import sys
from pathlib import Path

installer_path = Path(sys.argv[1])
source = Path(sys.argv[2])
project = Path(sys.argv[3])
spec = importlib.util.spec_from_file_location("crash_installer", installer_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
original = module.load_dependency_controller

class Controller:
    def __init__(self, delegate):
        self.delegate = delegate
    def __getattr__(self, name):
        return getattr(self.delegate, name)
    def install_account_dependencies(self, target, _specification):
        journal = target / ".chaos-engine-account-rollback" / "journal.json"
        if not journal.is_file():
            os._exit(87)
        target.joinpath(".chaos-engine-dependencies.json").write_text(json.dumps({
            "schemaVersion": 2, "scope": "user", "components": {}, "commands": {}
        }), encoding="utf-8")
        os._exit(86)

module.load_dependency_controller = lambda root: Controller(original(root))
module.install_with_dependencies(project, source, "3" * 40)
"""
            crashed = subprocess.run([sys.executable, "-c", crash_script, str(INSTALLER), str(SOURCE), str(project)], capture_output=True, text=True, check=False, )
            self.assertEqual(86, crashed.returncode)
            journal = json.loads(project.joinpath(".chaos-engine-account-rollback/journal.json").read_text(encoding="utf-8"))
            journal_host = base64.b64decode(journal["priorHostReceipt"])
            journal_account = base64.b64decode(journal["priorAccountReceipt"])
            self.assertEqual(format_only_host, journal_host)
            self.assertEqual(generation_two_account, journal_account)
            self.assertNotEqual(hosts.rollback_base_receipt(project, journal_host), journal_host, )

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.recover_account_rollback_journal(project)

            self.assertEqual("2" * 40, MODULE.status(project)["commit"])
            self.assertEqual(format_only_host, host_receipt.read_bytes())
            self.assertEqual(generation_two_account, account_receipt.read_bytes())
            self.assertFalse(project.joinpath(".chaos-engine-account-rollback").exists())

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "3" * 40)
            self.assertEqual("3" * 40, MODULE.status(project)["commit"])

    def test_validate_prior_host_receipt_requires_canonical_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                return AccountDependencyController(load_controller(installed_root))

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "1" * 40)

            hosts = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            raw = project.joinpath(".chaos-engine-hosts.json").read_bytes()
            format_only = raw + b"\n"
            self.assertNotEqual(hosts.receipt_bytes(json.loads(format_only.decode("utf-8")), project), format_only, )
            with self.assertRaisesRegex(ValueError, "cross-resource rollback journal is invalid"):
                MODULE.validate_prior_host_receipt(project, hosts, format_only, "1" * 40)
            MODULE.validate_prior_host_receipt(project, hosts, raw, "1" * 40)
            parsed = json.loads(raw.decode("utf-8"))
            parsed["before"] = hosts._hydrate_image_map(project, parsed["before"])
            parsed["after"] = hosts._hydrate_image_map(project, parsed["after"])
            inline = hosts.receipt_bytes(parsed, project)

            class _OldHosts:
                SCHEMA_VERSION = hosts.SCHEMA_VERSION

                def host_routes(self):
                    return hosts.host_routes()

                def receipt_bytes(self, receipt, project):
                    return hosts.receipt_bytes(receipt, project)

                def decode_images(self, value, *, nullable):
                    return hosts.decode_images(value, nullable=nullable)

            MODULE.validate_prior_host_receipt(project, _OldHosts(), inline, "1" * 40)

    def test_account_rollback_journal_syncs_directory_entries(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            state = {"before": {"exists": False, "files": {}}, "after": {"exists": False, "files": {}}}
            with mock.patch.object(MODULE, "fsync_directory") as sync:
                MODULE.write_account_rollback_journal(project, "1" * 40, "2" * 40, prior_host_receipt=None, prior_account_receipt=None, prior_mempalace_state=state, )
                self.assertEqual([mock.call(project), mock.call(project / MODULE.ACCOUNT_ROLLBACK_JOURNAL_NAME)], sync.call_args_list)
                sync.reset_mock()
                MODULE.remove_account_rollback_journal(project)
                self.assertEqual([mock.call(project), mock.call(project / MODULE.ACCOUNT_ROLLBACK_JOURNAL_NAME), mock.call(project)], sync.call_args_list)

    def test_account_rollback_removes_unchanged_candidate_mempalace_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            configuration = project / "mempalace.yaml"
            sentinel = project / "user-sentinel.txt"
            configuration.write_bytes(b"wing: preserve\nrooms:\n  - name: general\n    description: preserve\n")
            sentinel.write_bytes(b"preserve\n")
            calls = []
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                controller = AccountDependencyController(load_controller(installed_root))
                install_account = controller.install_account_dependencies

                def install_with_candidate_state(*args, **kwargs):
                    receipt = install_account(*args, **kwargs)
                    calls.append(args[0])
                    if len(calls) == 2:
                        palace = args[0] / ".chaos-engine-state/mempalace"
                        palace.mkdir(parents=True)
                        palace.joinpath("sqlite_exact.sqlite3").write_bytes(b"candidate sqlite")
                        palace.joinpath(".mined").write_bytes(b"current\n")
                    return receipt

                controller.install_account_dependencies = install_with_candidate_state
                return controller

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "1" * 40)
                MODULE.install_with_dependencies(project, SOURCE, "2" * 40)
                MODULE.rollback(project)

            self.assertFalse(project.joinpath(".chaos-engine-state/mempalace").exists())
            self.assertEqual(b"wing: preserve\nrooms:\n  - name: general\n    description: preserve\n", configuration.read_bytes(), )
            self.assertEqual(b"preserve\n", sentinel.read_bytes())

    def test_journal_recovery_keeps_live_rewritten_mempalace_files(self):
        # Designer wedge 2026-10-23: interrupted step-4 mine rewrote sqlite/WAL in place.
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            palace = project / ".chaos-engine-state/mempalace"
            palace.mkdir(parents=True)
            base = {"sqlite_exact.sqlite3": b"base", "sqlite_exact.sqlite3-wal": b"wal0"}
            for name, data in base.items():
                palace.joinpath(name).write_bytes(data)
            image = {"exists": True, "files": {n: hashlib.sha256(d).hexdigest() for n, d in base.items()}, }
            pending = {"priorMempalaceState": {"before": image, "after": image}}
            palace.joinpath("sqlite_exact.sqlite3").write_bytes(b"live rewrite")
            palace.joinpath("sqlite_exact.sqlite3-wal").write_bytes(b"wal1")
            palace.joinpath("candidate.tmp").write_bytes(b"candidate")
            MODULE._restore_account_mempalace_from_journal(project, pending)
            self.assertEqual(b"live rewrite", palace.joinpath("sqlite_exact.sqlite3").read_bytes())
            self.assertEqual(b"wal1", palace.joinpath("sqlite_exact.sqlite3-wal").read_bytes())
            self.assertFalse(palace.joinpath("candidate.tmp").exists())
            palace.joinpath("sqlite_exact.sqlite3-wal").unlink()
            with self.assertRaisesRegex(ValueError, "candidate MemPalace state changed"):
                MODULE._restore_account_mempalace_from_journal(project, pending)

    def test_account_rollback_refuses_changed_candidate_mempalace_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            calls = []
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                controller = AccountDependencyController(load_controller(installed_root))
                install_account = controller.install_account_dependencies

                def install_with_candidate_state(*args, **kwargs):
                    receipt = install_account(*args, **kwargs)
                    calls.append(args[0])
                    if len(calls) == 2:
                        palace = args[0] / ".chaos-engine-state/mempalace"
                        palace.mkdir(parents=True)
                        palace.joinpath("sqlite_exact.sqlite3").write_bytes(b"candidate sqlite")
                        palace.joinpath(".mined").write_bytes(b"current\n")
                    return receipt

                controller.install_account_dependencies = install_with_candidate_state
                return controller

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "1" * 40)
                MODULE.install_with_dependencies(project, SOURCE, "2" * 40)
                state = project / ".chaos-engine-state/mempalace/sqlite_exact.sqlite3"
                state.write_bytes(b"user changed")
                with self.assertRaisesRegex(ValueError, "candidate MemPalace state changed"):
                    MODULE.rollback(project)

            self.assertEqual(b"user changed", state.read_bytes())

    def test_mempalace_fail_closed_evidence_uses_safe_relative_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            calls = []
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                controller = AccountDependencyController(load_controller(installed_root))
                install_account = controller.install_account_dependencies

                def install_with_candidate_state(*args, **kwargs):
                    receipt = install_account(*args, **kwargs)
                    calls.append(args[0])
                    if len(calls) == 2:
                        palace = args[0] / ".chaos-engine-state/mempalace"
                        palace.mkdir(parents=True)
                        palace.joinpath("sqlite_exact.sqlite3").write_bytes(b"candidate sqlite")
                    return receipt

                controller.install_account_dependencies = install_with_candidate_state
                return controller

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "1" * 40)
                MODULE.install_with_dependencies(project, SOURCE, "2" * 40)
                state = project / ".chaos-engine-state/mempalace/sqlite_exact.sqlite3"
                state.write_bytes(b"user changed")
                with self.assertRaises(ValueError) as raised:
                    MODULE.rollback(project)

            message = str(raised.exception)
            self.assertIn("candidate MemPalace state changed", message)
            self.assertNotIn(str(project.resolve()), message)
            self.assertNotIn(str(state.resolve()), message)
            payload = json.loads(message[message.index("{") :])
            self.assertEqual(".chaos-engine-state/mempalace/sqlite_exact.sqlite3", payload["path"], )
            self.assertEqual(hashlib.sha256(b"candidate sqlite").hexdigest(), payload["expectedDigest"])
            self.assertEqual(hashlib.sha256(b"user changed").hexdigest(), payload["actualDigest"])
            self.assertEqual("project", payload["owner"])
            self.assertEqual("blocked", payload["action"])

    def test_account_rollback_restores_legacy_marker_without_candidate_sqlite(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            calls = []
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                controller = AccountDependencyController(load_controller(installed_root))
                install_account = controller.install_account_dependencies

                def install_with_legacy_marker(*args, **kwargs):
                    receipt = install_account(*args, **kwargs)
                    calls.append(args[0])
                    palace = args[0] / ".chaos-engine-state/mempalace"
                    palace.mkdir(parents=True, exist_ok=True)
                    if len(calls) == 1:
                        palace.joinpath(".mined").write_bytes(b"legacy base\n")
                    else:
                        palace.joinpath("sqlite_exact.sqlite3").write_bytes(b"candidate sqlite")
                    return receipt

                controller.install_account_dependencies = install_with_legacy_marker
                return controller

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "1" * 40)
                MODULE.install_with_dependencies(project, SOURCE, "2" * 40)
                MODULE.rollback(project)

            palace = project / ".chaos-engine-state/mempalace"
            self.assertEqual(b"legacy base\n", palace.joinpath(".mined").read_bytes())
            self.assertFalse(palace.joinpath("sqlite_exact.sqlite3").exists())

    def test_account_rollback_rejects_extra_candidate_state_after_legacy_marker(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            calls = []
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                controller = AccountDependencyController(load_controller(installed_root))
                install_account = controller.install_account_dependencies

                def install_with_legacy_marker(*args, **kwargs):
                    receipt = install_account(*args, **kwargs)
                    calls.append(args[0])
                    palace = args[0] / ".chaos-engine-state/mempalace"
                    palace.mkdir(parents=True, exist_ok=True)
                    if len(calls) == 1:
                        palace.joinpath(".mined").write_bytes(b"legacy base\n")
                    else:
                        palace.joinpath("sqlite_exact.sqlite3").write_bytes(b"candidate sqlite")
                    return receipt

                controller.install_account_dependencies = install_with_legacy_marker
                return controller

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "1" * 40)
                MODULE.install_with_dependencies(project, SOURCE, "2" * 40)
                project.joinpath(".chaos-engine-state/mempalace/unexpected.sqlite3").write_bytes(b"foreign")
                with self.assertRaisesRegex(ValueError, "candidate MemPalace state changed"):
                    MODULE.rollback(project)

            self.assertEqual(b"foreign", project.joinpath(".chaos-engine-state/mempalace/unexpected.sqlite3").read_bytes(), )

    def test_account_rollback_without_saved_raw_receipt_fails_without_a_journal(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                return AccountDependencyController(load_controller(installed_root))

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "1" * 40)
                MODULE.install_with_dependencies(project, SOURCE, "2" * 40)
                original_load_hosts = MODULE.load_installed_controller

                def load_hosts_without_receipt(installed_root, name):
                    controller = original_load_hosts(installed_root, name)
                    if name == "hosts" and installed_root.name == ".chaos-engine":
                        controller.rollback_previous_receipt = lambda *_args: None
                    return controller

                with mock.patch.object(MODULE, "load_installed_controller", side_effect=load_hosts_without_receipt, ), mock.patch.object(MODULE, "write_cross_rollback_journal") as journal:
                    with self.assertRaisesRegex(ValueError, "no exact prior host receipt"):
                        MODULE.rollback(project)

            journal.assert_not_called()

    def test_compensation_keeps_core_when_rollback_has_no_exact_prior(self):
        errors: list[BaseException] = []
        reporter = mock.Mock()
        inexact = ValueError("account rollback has no exact prior host receipt")
        MODULE.note_inexact_rollback_compensation(errors, inexact, reporter, core_unchanged=True)
        self.assertEqual([], errors)
        reporter.trace.assert_called_once()
        swapped = ValueError("account rollback has no exact prior dependency receipt")
        MODULE.note_inexact_rollback_compensation(errors, swapped, reporter, core_unchanged=False)
        self.assertEqual([swapped], errors)
        other = ValueError("host path changed before publication")
        MODULE.note_inexact_rollback_compensation(errors, other, reporter, core_unchanged=True)
        self.assertEqual([swapped, other], errors)

    def test_account_rollback_without_saved_raw_dependency_receipt_fails_without_journal(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                return AccountDependencyController(load_controller(installed_root))

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, "1" * 40)
                MODULE.install_with_dependencies(project, SOURCE, "2" * 40)
                original_load_hosts = MODULE.load_installed_controller

                def load_hosts_without_dependency_receipt(installed_root, name):
                    controller = original_load_hosts(installed_root, name)
                    if name == "hosts" and installed_root.name == ".chaos-engine":
                        controller.rollback_previous_account_receipt = lambda *_args: None
                    return controller

                with mock.patch.object(MODULE, "load_installed_controller", side_effect=load_hosts_without_dependency_receipt, ), mock.patch.object(MODULE, "write_cross_rollback_journal") as journal:
                    with self.assertRaisesRegex(ValueError, "no exact prior dependency receipt"):
                        MODULE.rollback(project)

            journal.assert_not_called()

    def test_status_reads_account_dependency_receipt_without_network_or_mutation(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, with_maven_tools=False, )
            receipt = {
                "schemaVersion": 2,
                "checkedAt": "2026-08-25T00:00:00+00:00",
                "scope": "user",
                "components": {name: {"status": "healthy", "action": "reused", "provider": "path", "latestVersionVerified": True, "probe": "passed", } for name in ("uv", "node", "java", "mempalace", "graphify", "memory", "context7")},
                "commands": {},
            }
            path = project / ".chaos-engine-dependencies.json"
            path.write_text(json.dumps(receipt), encoding="utf-8")
            before = path.read_bytes()

            host_controller = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            load_controller = MODULE.load_installed_controller
            with mock.patch.object(host_controller, "mempalace_runtime_status", return_value={"status": "recovery-required"}, ), mock.patch.object(
                MODULE,
                "load_installed_controller",
                side_effect=lambda target, name: (host_controller if name == "hosts" else load_controller(target, name)),
            ):
                result = MODULE.status_with_dependencies(project)

            self.assertEqual("healthy", result["status"], result)
            self.assertEqual("healthy", result["dependencies"]["status"])
            self.assertEqual("healthy", result["components"]["mempalace"]["status"])
            self.assertEqual(2, result["dependencies"]["schemaVersion"])
            self.assertEqual("reused", result["dependencies"]["components"]["node"]["action"])
            self.assertEqual(before, path.read_bytes())

    def test_maven_tools_uses_stable_tag_system_java_and_upstream_ci_build(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / ".chaos-engine"
            target.mkdir()
            java = root / "bin/java"
            git = root / "bin/git"
            java.parent.mkdir()
            java.write_text("java\n", encoding="utf-8")
            git.write_text("git\n", encoding="utf-8")
            cache = root / "cache"
            calls = []
            published = []

            def runner(command, **kwargs):
                calls.append(command)
                if "clone" in command:
                    source = Path(command[-1])
                    source.mkdir(parents=True)
                    wrapper = source / ("mvnw.cmd" if os.name == "nt" else "mvnw")
                    wrapper.write_text("wrapper\n", encoding="utf-8")
                if "package" in command:
                    source = Path(kwargs["cwd"])
                    built = source / "target/maven-tools-mcp-3.2.1.jar"
                    built.parent.mkdir()
                    built.write_bytes(b"jar")
                return SimpleNamespace(returncode=0, stdout=("a" * 40 + "\n") if "rev-parse" in command else "", stderr="", )

            hosts = SimpleNamespace(
                maven_tools_cache_status=lambda version: {"status": "absent", "version": version},
                java_major=lambda path: 25 if path == java.resolve() else None,
                java_compiler_present=lambda path: True,
                ensure_managed_temurin_jdk=lambda *_a, **_k: None,
                maven_tools_cache_root=lambda: cache,
                MAVEN_TOOLS_MCP_RECEIPT="install-receipt.json",
                publish_maven_tools_cache=lambda staging: published.append(staging),
                discover_maven_tools_runtime=lambda: (java.resolve(), root / "maven-tools-mcp-3.2.1.jar"),
                probe_maven_tools_runtime=lambda *_args: True,
            )
            dependencies = SimpleNamespace(resolve_stable_version=lambda *_args, **_kwargs: "3.2.1")
            specification = {"dependencies": {"maven-tools-mcp": {"stableChannel": "https://example.invalid"}}}
            with mock.patch.object(MODULE, "load_installed_controller", return_value=hosts, ), mock.patch.object(
                MODULE, "load_dependency_controller", return_value=dependencies
            ), mock.patch.object(MODULE.shutil, "which", side_effect=lambda name: str(git if name == "git" else java if name == "java" else ""), ):
                MODULE.ensure_maven_tools(target, specification, runner=runner)

            self.assertIn([str(git), "-c", "core.longpaths=true", "clone", "--branch", "v3.2.1", "--depth", "1", "https://github.com/arvindand/maven-tools-mcp.git", calls[0][-1]], calls, )
            self.assertTrue(any(command[-4:] == ["clean", "package", "-Pci", "-DskipTests"] for command in calls))
            self.assertEqual(1, len(published))

    def test_maven_tools_builds_allowlisted_pin_when_stable_channel_is_newer(self):
        """#62: do not build a stable tag the tool allowlist has not reviewed."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / ".chaos-engine"
            target.mkdir()
            java = root / "bin/java"
            git = root / "bin/git"
            java.parent.mkdir()
            java.write_text("java\n", encoding="utf-8")
            git.write_text("git\n", encoding="utf-8")
            cache = root / "cache"
            calls = []
            resolved = []

            def runner(command, **kwargs):
                calls.append(command)
                if "clone" in command:
                    source = Path(command[-1])
                    source.mkdir(parents=True)
                    wrapper = source / ("mvnw.cmd" if os.name == "nt" else "mvnw")
                    wrapper.write_text("wrapper\n", encoding="utf-8")
                if "package" in command:
                    source = Path(kwargs["cwd"])
                    built = source / "target/maven-tools-mcp-3.3.0.jar"
                    built.parent.mkdir()
                    built.write_bytes(b"jar")
                return SimpleNamespace(returncode=0, stdout=("b" * 40 + "\n") if "rev-parse" in command else "", stderr="", )

            def resolve_stable_version(*_args, **_kwargs):
                resolved.append(True)
                return "9.9.9"

            hosts = SimpleNamespace(
                MAVEN_TOOLS_MCP_VERSION="3.3.0",
                maven_tools_cache_status=lambda version: {"status": "absent", "version": version},
                java_major=lambda path: 25 if path == java.resolve() else None,
                java_compiler_present=lambda path: True,
                ensure_managed_temurin_jdk=lambda *_a, **_k: None,
                maven_tools_cache_root=lambda: cache,
                MAVEN_TOOLS_MCP_RECEIPT="install-receipt.json",
                publish_maven_tools_cache=lambda staging: None,
                discover_maven_tools_runtime=lambda: (java.resolve(), root / "maven-tools-mcp-3.3.0.jar"),
                probe_maven_tools_runtime=lambda *_args: True,
            )
            specification = {"dependencies": {"maven-tools-mcp": {"stableChannel": "https://example.invalid"}}}
            with mock.patch.object(MODULE, "load_installed_controller", return_value=hosts), mock.patch.object(
                MODULE, "load_dependency_controller",
                return_value=SimpleNamespace(resolve_stable_version=resolve_stable_version),
            ), mock.patch.object(MODULE.shutil, "which", side_effect=lambda name: str(git if name == "git" else java if name == "java" else ""), ):
                MODULE.ensure_maven_tools(target, specification, runner=runner)

            self.assertEqual([], resolved)
            self.assertIn([str(git), "-c", "core.longpaths=true", "clone", "--branch", "v3.3.0", "--depth", "1", "https://github.com/arvindand/maven-tools-mcp.git", calls[0][-1]], calls, )

    def test_ensure_maven_tools_reuses_healthy_cache_without_rebuild(self):
        """#6019: healthy Maven Tools cache is action:reused — no rebuild/publish."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "installed"
            target.mkdir()
            java = root / "bin" / ("java.exe" if os.name == "nt" else "java")
            java.parent.mkdir()
            java.write_text("java\n", encoding="utf-8")
            runtime = (java.resolve(), root / "maven-tools-mcp-3.2.1.jar")
            runner = mock.Mock(side_effect=AssertionError("rebuild must not run"))
            hosts = SimpleNamespace(
                maven_tools_cache_status=lambda version: {"status": "healthy", "version": version, },
                discover_maven_tools_runtime=lambda: runtime,
                probe_maven_tools_runtime=lambda *_args: False,
                publish_maven_tools_cache=mock.Mock(side_effect=AssertionError("publish must not run")),
            )
            dependencies = SimpleNamespace(resolve_stable_version=lambda *_args, **_kwargs: "3.2.1")
            specification = {"dependencies": {"maven-tools-mcp": {"stableChannel": "https://example.invalid"}}}
            with mock.patch.object(MODULE, "load_installed_controller", return_value=hosts), mock.patch.object(
                MODULE, "load_dependency_controller", return_value=dependencies
            ):
                result = MODULE.ensure_maven_tools(target, specification, runner=runner)
            self.assertEqual(runtime, result)
            runner.assert_not_called()

    def test_ensure_maven_tools_waits_on_busy_cache_then_reuses(self):
        """#6019: busy cache waits briefly, then reuses when healthy."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "installed"
            target.mkdir()
            runtime = (root / "java", root / "maven-tools-mcp-3.2.1.jar")
            statuses = iter([{"status": "busy", "version": "3.2.1"}, {"status": "healthy", "version": "3.2.1"}, ])
            hosts = SimpleNamespace(maven_tools_cache_status=lambda version: next(statuses), discover_maven_tools_runtime=lambda: runtime, probe_maven_tools_runtime=lambda *_args: True, )
            dependencies = SimpleNamespace(resolve_stable_version=lambda *_args, **_kwargs: "3.2.1")
            specification = {"dependencies": {"maven-tools-mcp": {"stableChannel": "https://example.invalid"}}}
            with mock.patch.object(MODULE, "load_installed_controller", return_value=hosts), mock.patch.object(
                MODULE, "load_dependency_controller", return_value=dependencies
            ), mock.patch.object(MODULE, "MAVEN_TOOLS_CACHE_BUSY_POLL_SECONDS", 0.01), mock.patch.object(
                MODULE, "MAVEN_TOOLS_CACHE_BUSY_WAIT_SECONDS", 2.0
            ):
                result = MODULE.ensure_maven_tools(target, specification)
            self.assertEqual(runtime, result)

    def test_explicit_maven_tools_docker_mode_requires_healthy_existing_docker(self):
        specification = {"dependencies": {"maven-tools-mcp": {"stableChannel": "https://example.invalid"}}}
        dependencies = SimpleNamespace(resolve_stable_version=lambda *_args, **_kwargs: "3.2.1")
        healthy = mock.Mock(returncode=0, stdout="27.0.0\n", stderr="")
        with mock.patch.object(MODULE, "load_installed_controller", return_value=SimpleNamespace()), mock.patch.object(
            MODULE, "load_dependency_controller", return_value=dependencies
        ), mock.patch.object(MODULE.shutil, "which", return_value="/usr/bin/docker"):
            result = MODULE.ensure_maven_tools(Path("."), specification, mode="docker", runner=mock.Mock(return_value=healthy))
        self.assertEqual("arvindand/maven-tools-mcp:3.2.1", result["image"])

    def test_status_and_explain_json_v2_are_deterministic_and_secret_free(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )

            with mock.patch.object(
                MODULE,
                "status_with_dependencies",
                return_value={
                    "status": "healthy",
                    "commit": TEST_COMMIT,
                    "distribution": "portable",
                    "policySha256": "a" * 64,
                    "path": str(project / "private"),
                    "apiToken": "do-not-render",
                    "kernel": {"url": "https://user:password@example.invalid/path"},
                    "hosts": {"status": "healthy"},
                    "dependencies": {"status": "healthy"},
                    "components": {},
                },
            ):
                first = MODULE.status_json(project)
                second = MODULE.status_json(project)
            explained = MODULE.explain_json(project, "Stop", host="codex", session_id="diagnostic", )

            self.assertEqual(first, second)
            self.assertEqual((2, "chaos-engine", "status"), (first["schemaVersion"], first["identity"], first["kind"]), )
            rendered = json.dumps(first, sort_keys=True)
            self.assertNotIn(str(project), rendered)
            self.assertNotIn("do-not-render", rendered)
            self.assertNotIn("user:password", rendered)
            self.assertEqual((2, "chaos-engine", "explain", "complete"), (explained["schemaVersion"], explained["identity"], explained["kind"], explained["terminalReason"], ), )
            removed = dict(first)
            removed["legacyStatus"] = "healthy"
            with self.assertRaisesRegex(ValueError, "removed fields"):
                MODULE.validate_diagnostic_json(removed)
            for document, field in ((first, "status"), (explained, "decision")):
                with self.subTest(kind=document["kind"], field=field):
                    missing = dict(document)
                    missing.pop(field)
                    with self.assertRaisesRegex(ValueError, "required fields"):
                        MODULE.validate_diagnostic_json(missing)

            parsed = MODULE.parser().parse_args(["explain", "Stop", "--project", str(project), "--host", "copilot", "--json", ])
            self.assertTrue(parsed.json)

    def test_status_exposes_validated_capability_metadata_for_every_component(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args: None)

            result = MODULE.status_with_dependencies(project)
            manifest = json.loads((project / ".chaos-engine/manifest.json").read_text(encoding="utf-8"))
            host_receipt = json.loads((project / ".chaos-engine-hosts.json").read_text(encoding="utf-8"))

            expected = {"core", "skills", "playbooks", "hooks", "plugins", "roles", "mcps", "retrieval-config", "projection-policy", "tools", "memory", "mempalace", "graphify", "maven-tools-mcp", }
            self.assertEqual(expected, set(result["components"]))
            for component in result["components"].values():
                self.assertIn(component["owner"], {"installer", "project", "user"})
                self.assertIn(component["scope"], {"project", "repository", "user"})
                self.assertIn(component["lifecycle"], {"receipt-owned", "persistent-data", "derived-single-writer", "user-managed-cache"})
                self.assertIn(component["taskImpact"], {"required", "required-when-indexed", "advisory", "optional"})
            for name in ("memory", "mempalace"):
                self.assertEqual("advisory", result["components"][name]["taskImpact"])
            # #6179: Graphify gates reads only once a project graph index exists.
            self.assertEqual("required-when-indexed", result["components"]["graphify"]["taskImpact"])
            self.assertEqual("optional", result["components"]["maven-tools-mcp"]["taskImpact"])
            self.assertEqual("receipt-owned", result["components"]["maven-tools-mcp"]["lifecycle"])
            self.assertEqual("recovery-required", result["status"])
            self.assertEqual(manifest["capabilityPolicySha256"], host_receipt["capabilityPolicySha256"])
            self.assertEqual(manifest["capabilities"], MODULE.legacy_capability_policy())

    def test_new_manifest_binds_capabilities_and_legacy_v1_upgrades_in_place(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            target = MODULE.install(project, SOURCE, TEST_COMMIT)
            manifest_path = target / MODULE.MANIFEST_NAME
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertRegex(manifest["capabilityPolicySha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(manifest["capabilities"])

            manifest.pop("capabilities")
            manifest.pop("capabilityPolicySha256")
            manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            MODULE.install(project, SOURCE, TEST_COMMIT)

            upgraded = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertTrue(upgraded["capabilities"])
            self.assertRegex(upgraded["capabilityPolicySha256"], r"^[0-9a-f]{64}$")

    def test_legacy_manifest_upgrade_failure_does_not_roll_back_the_core_generation(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            prior_commit = "0" * 40
            MODULE.install_with_dependencies(project, SOURCE, prior_commit, provisioner=lambda *_args: None)
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args: None)
            manifest_path = project / ".chaos-engine/manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest.pop("capabilities")
            manifest.pop("capabilityPolicySha256")
            manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

            with self.assertRaisesRegex(RuntimeError, "provision failed"):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args: (_ for _ in ()).throw(RuntimeError("provision failed")), )

            self.assertEqual(TEST_COMMIT, MODULE.status(project)["commit"])

    def test_public_status_reads_legacy_manifest_before_in_place_upgrade(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args: None)
            manifest_path = project / ".chaos-engine/manifest.json"
            legacy = json.loads(manifest_path.read_text(encoding="utf-8"))
            legacy.pop("capabilities")
            legacy.pop("capabilityPolicySha256")
            manifest_path.write_text(json.dumps(legacy, indent=2, sort_keys=True) + "\n", encoding="utf-8")

            observed = MODULE.status_with_dependencies(project)

            self.assertEqual("advisory", observed["components"]["memory"]["taskImpact"])
            self.assertEqual("optional", observed["components"]["maven-tools-mcp"]["taskImpact"])
            doctor = MODULE.doctor_with_dependencies(project, verify_clients=False)
            self.assertEqual("required-when-indexed", doctor["components"]["graphify"]["taskImpact"])
            self.assertNotIn("capabilities", json.loads(manifest_path.read_text(encoding="utf-8")))
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args: None)
            self.assertIn("capabilities", json.loads(manifest_path.read_text(encoding="utf-8")))

    def test_invalid_capability_descriptor_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = copy_source(Path(temporary) / "source")
            catalog_path = manifest_path(source, "distributions.json")
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
            catalog["distributions"]["portable"]["components"] = {"core": {"owner": "nobody", "scope": "project", "lifecycle": "receipt-owned", "taskImpact": "required"}}
            catalog_path.write_text(json.dumps(catalog), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "capability"):
                MODULE.load_capability_policy(source, "portable")

    def test_project_uninstall_preserves_user_managed_maven_cache(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            data = root / "data"
            cache = data / "ChaosEngine/tools/maven-tools-mcp/3.2.0"
            cache.mkdir(parents=True)
            jar = cache / "maven-tools-mcp-3.2.0.jar"
            jar.write_bytes(b"jar")
            receipt = cache / "install-receipt.json"
            receipt.write_text(json.dumps({"version": "3.2.0", "commit": "4475ff6c61f23ea9a93cb6d5665a63235ef2ef36", "jar": jar.name, "sha256": sha256(jar), }), encoding="utf-8")
            variable = "LOCALAPPDATA" if os.name == "nt" else "XDG_DATA_HOME"

            with mock.patch.dict(os.environ, {variable: str(data)}, clear=False):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args: None)
                MODULE.uninstall_with_dependencies(project)

            self.assertTrue(jar.is_file())
            self.assertTrue(receipt.is_file())

    def test_doctor_keeps_advisory_store_health_strict(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")

            def provision(runtime, specification):
                return dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))

            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=provision)
            controller = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            controller.mempalace_runtime_status = mock.Mock(return_value={"status": "recovery-required", "detail": "fixture"})
            controller.retrieval_runtime_healthy = mock.Mock(return_value=True)
            controller.retrieval_runtime_status = mock.Mock(return_value={"status": "healthy"})
            controller.mcp_runtime_status = mock.Mock(return_value={"status": "healthy"})
            original_load = MODULE.load_installed_controller

            def load_for_doctor(root, name):
                if name == "hosts":
                    return controller
                loaded = original_load(root, name)
                if name == "dependencies":
                    loaded.doctor = loaded.status
                return loaded

            with mock.patch.object(MODULE, "load_installed_controller", side_effect=load_for_doctor, ):
                result = MODULE.doctor_with_dependencies(project, verify_clients=False)

            self.assertEqual("recovery-required", result["status"])
            self.assertEqual("advisory", result["components"]["mempalace"]["taskImpact"])
            self.assertEqual("recovery-required", result["components"]["mempalace"]["status"])

    def test_optional_maven_cache_health_does_not_fail_status(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")

            def provision(runtime, specification):
                return dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))

            data = root / "data"
            invalid = data / "ChaosEngine/tools/maven-tools-mcp/3.2.0"
            invalid.mkdir(parents=True)
            (invalid / "unknown").write_text("user data", encoding="utf-8")
            variable = "LOCALAPPDATA" if os.name == "nt" else "XDG_DATA_HOME"
            with mock.patch.dict(os.environ, {variable: str(data)}, clear=False):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=provision)
                result = MODULE.status_with_dependencies(project)

            self.assertEqual("healthy", result["status"])
            self.assertEqual("invalid", result["components"]["maven-tools-mcp"]["status"])
            self.assertEqual("optional", result["components"]["maven-tools-mcp"]["taskImpact"])

    def test_doctor_command_uses_the_full_status_contract(self):
        arguments = MODULE.parser().parse_args(["doctor", "--project", "."])

        self.assertEqual("doctor", arguments.command)

    def test_doctor_uses_active_dependency_probes(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")

            def provision(runtime, specification):
                return dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime), )

            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=provision)
            controller = MODULE.load_dependency_controller(project / ".chaos-engine")
            with mock.patch.object(controller, "doctor", side_effect=RuntimeError("active probe failed"), ), mock.patch.object(MODULE, "load_dependency_controller", return_value=controller):
                with self.assertRaisesRegex(RuntimeError, "active probe failed"):
                    MODULE.doctor_with_dependencies(project)

    def test_install_initializes_fresh_mempalace_without_receipt_ownership(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary).resolve() / "consumer"
            project.mkdir()
            original_load = MODULE.load_installed_controller
            controllers = []

            def load_with_initializer(installed_root, name):
                controller = original_load(installed_root, name)
                if name == "hosts":
                    controller.initialize_mempalace_runtime = mock.Mock()
                    controllers.append(controller)
                return controller

            with mock.patch.object(MODULE, "load_installed_controller", side_effect=load_with_initializer, ):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )

            controller = controllers[-1]
            controller.initialize_mempalace_runtime.assert_called_once_with(project)
            receipt = json.loads((project / controller.RECEIPT_NAME).read_text(encoding="utf-8"))
            owned = json.dumps({"before": receipt["before"], "after": receipt["after"]})
            self.assertNotIn(".chaos-engine-state/mempalace", owned)

    def test_status_rejects_semantically_invalid_retrieval_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )
            controller = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            original_load = MODULE.load_installed_controller
            with mock.patch.object(controller, "retrieval_configs_healthy", return_value=False, ), mock.patch.object(
                MODULE,
                "load_installed_controller",
                side_effect=lambda root, name: (controller if name == "hosts" else original_load(root, name)),
            ):
                result = MODULE.status_with_dependencies(project)

            self.assertEqual("recovery-required", result["status"])
            self.assertEqual("absent", result["components"]["retrieval-config"]["status"])

    def test_doctor_rejects_a_memory_runtime_that_cannot_use_its_store(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )
            controller = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            original_load = MODULE.load_installed_controller
            with mock.patch.object(controller, "retrieval_runtime_status", return_value={"status": "recovery-required", "reason": "memory check reported invalid store", "code": "memory-check-invalid-store", }, ), mock.patch.object(
                MODULE,
                "load_installed_controller",
                side_effect=lambda root, name: (controller if name == "hosts" else original_load(root, name)),
            ):
                result = MODULE.doctor_with_dependencies(project, verify_clients=False)

            self.assertEqual("recovery-required", result["status"])
            self.assertEqual("recovery-required", result["components"]["memory"]["status"], )
            self.assertEqual("memory check reported invalid store", result["components"]["memory"]["reason"], )
            self.assertEqual("memory-check-invalid-store", result["components"]["memory"]["code"], )
            self.assertEqual("healthy", result["components"]["retrieval-config"]["status"], )

    def test_doctor_reports_known_legacy_memory_as_compatible_but_not_healthy(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )
            controller = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            original_load = MODULE.load_installed_controller
            legacy_reason = "installed Memory runtime rejects known legacy v5 storage"
            with mock.patch.object(controller, "retrieval_runtime_status", return_value={"status": "compatible-legacy", "compatibility": "legacy-v5-read-only", "reason": legacy_reason, }, ), mock.patch.object(
                MODULE,
                "load_installed_controller",
                side_effect=lambda root, name: (controller if name == "hosts" else original_load(root, name)),
            ):
                result = MODULE.doctor_with_dependencies(project, verify_clients=False)

            self.assertEqual("recovery-required", result["status"])
            self.assertEqual("compatible-legacy", result["components"]["memory"]["status"], )
            self.assertEqual(legacy_reason, result["components"]["memory"]["reason"])

    def test_doctor_rejects_an_mcp_runtime_that_cannot_initialize(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )
            controller = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            original_load = MODULE.load_installed_controller
            with mock.patch.object(controller, "retrieval_runtime_status", return_value={"status": "healthy"}, ), mock.patch.object(
                controller,
                "mcp_runtime_status",
                return_value={"status": "recovery-required", "detail": "mempalace-mcp-initialize", },
            ), mock.patch.object(MODULE, "load_installed_controller", side_effect=lambda root, name: (controller if name == "hosts" else original_load(root, name)), ):
                result = MODULE.doctor_with_dependencies(project, verify_clients=False)

            self.assertEqual("recovery-required", result["status"])
            self.assertEqual("recovery-required", result["components"]["mcps"]["status"])

    def test_doctor_uses_receipt_python_for_account_mcps_and_hooks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            account_python = root / "account/bin/python3"
            account_python.parent.mkdir(parents=True)
            account_python.write_text("fixture", encoding="utf-8")
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                controller = AccountDependencyController(load_controller(installed_root))
                install_account = controller.install_account_dependencies

                def install_with_account_python(*args, **kwargs):
                    receipt = install_account(*args, **kwargs)
                    receipt["commands"]["python3"] = str(account_python.resolve())
                    args[0].joinpath(".chaos-engine-dependencies.json").write_text(json.dumps(receipt), encoding="utf-8")
                    return receipt

                controller.install_account_dependencies = install_with_account_python
                return controller

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT)

            hosts = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            original_load = MODULE.load_installed_controller
            with mock.patch.object(hosts, "retrieval_runtime_status", return_value={"status": "healthy"}) as retrieval_probe, mock.patch.object(
                hosts,
                "mcp_runtime_status",
                return_value={"status": "recovery-required", "detail": "mempalace-mcp-initialize", },
            ) as mcp_probe, mock.patch.object(hosts, "hook_runtime_healthy", return_value=True) as hook_probe, mock.patch.object(
                MODULE,
                "load_installed_controller",
                side_effect=lambda root, name: (hosts if name == "hosts" else original_load(root, name)),
            ):
                result = MODULE.doctor_with_dependencies(project, verify_clients=False)

            self.assertEqual("recovery-required", result["status"])
            self.assertEqual("mempalace-mcp-initialize", result["components"]["mcps"]["detail"])
            self.assertEqual(str(account_python.resolve()), str(mcp_probe.call_args.args[1]), )
            self.assertEqual(str(account_python.resolve()), str(hook_probe.call_args.args[1]), )
            self.assertEqual(str(account_python.resolve()), str(retrieval_probe.call_args.args[1]["python3"]), )

    def test_doctor_names_missing_managed_python_on_hooks_and_mcps(self):
        """#5680 / #5667: never emit bare dual recovery-required without detail."""
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )
            hosts = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            original_load = MODULE.load_installed_controller
            with mock.patch.object(hosts, "retrieval_runtime_status", return_value={"status": "healthy"}), mock.patch.object(
                MODULE, "resolve_managed_python", return_value=None
            ), mock.patch.object(MODULE, "heal_managed_python", return_value=None), mock.patch.object(
                MODULE,
                "load_installed_controller",
                side_effect=lambda root, name: (hosts if name == "hosts" else original_load(root, name)),
            ):
                result = MODULE.doctor_with_dependencies(project, verify_clients=False)

            self.assertEqual("recovery-required", result["status"])
            for name in ("hooks", "mcps"):
                item = result["components"][name]
                self.assertEqual("recovery-required", item["status"], name)
                self.assertEqual("managed-python-missing", item.get("detail"), name)
                self.assertEqual("CE_MANAGED_PYTHON_MISSING", item.get("code"), name)
                fix = item.get("fixNext") or MODULE.component_fix_next(name, item)
                self.assertIsInstance(fix, str, name)
                self.assertTrue(fix.strip(), name)
                self.assertIn("repair", fix.casefold())

    def test_resolve_managed_python_falls_back_to_account_when_scripts_missing(self):
        """Generation path alone must not skip account python when Scripts\\python.exe is gone."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            generation = root / "generation"
            scripts = generation / "uv-tools/mempalace/Scripts"
            scripts.mkdir(parents=True)
            account_python = root / "account/python.exe"
            account_python.parent.mkdir(parents=True)
            account_python.write_text("fixture", encoding="utf-8")
            resolved = MODULE.resolve_managed_python(str(generation), {"python3": str(account_python)}, windows=True, )
            self.assertEqual(account_python.resolve(), resolved)

    def test_resolve_managed_python_prefers_existing_scripts_python_exe(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            generation = root / "generation"
            scripts = generation / "uv-tools/mempalace/Scripts"
            scripts.mkdir(parents=True)
            interpreter = scripts / "python.exe"
            interpreter.write_text("fixture", encoding="utf-8")
            resolved = MODULE.resolve_managed_python(str(generation), {"python3": str(root / "other/python.exe")}, windows=True, )
            self.assertEqual(interpreter.resolve(), resolved)

    def test_doctor_uses_account_python_when_generation_interpreter_missing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            account_python = root / "account/bin/python3"
            account_python.parent.mkdir(parents=True)
            account_python.write_text("fixture", encoding="utf-8")
            generation = root / "generation"
            (generation / "uv-tools/mempalace/bin").mkdir(parents=True)
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                controller = AccountDependencyController(load_controller(installed_root))
                install_account = controller.install_account_dependencies

                def install_with_account_python(*args, **kwargs):
                    receipt = install_account(*args, **kwargs)
                    receipt["commands"]["python3"] = str(account_python.resolve())
                    args[0].joinpath(".chaos-engine-dependencies.json").write_text(json.dumps(receipt), encoding="utf-8")
                    return receipt

                controller.install_account_dependencies = install_with_account_python
                return controller

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT)

            hosts = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            original_load = MODULE.load_installed_controller
            with mock.patch.object(hosts, "retrieval_runtime_status", return_value={"status": "healthy"}), mock.patch.object(
                hosts,
                "mcp_runtime_status",
                return_value={"status": "healthy"},
            ) as mcp_probe, mock.patch.object(hosts, "hook_runtime_healthy", return_value=True) as hook_probe, mock.patch.object(
                MODULE,
                "resolve_managed_python",
                wraps=MODULE.resolve_managed_python,
            ), mock.patch.object(MODULE, "load_installed_controller", side_effect=lambda root, name: (hosts if name == "hosts" else original_load(root, name)), ), mock.patch.object(
                MODULE,
                "status_with_dependencies",
                return_value={
                    "status": "healthy",
                    "commit": TEST_COMMIT,
                    "distribution": "repository",
                    "policySha256": "a" * 64,
                    "kernel": {"status": "healthy"},
                    "hosts": {"status": "healthy"},
                    "dependencies": {"status": "healthy", "path": str(generation), },
                    "components": {"hooks": {"status": "healthy", "taskImpact": "required"}, "mcps": {"status": "healthy", "taskImpact": "required"}, "memory": {"status": "healthy", "taskImpact": "required"}, },
                },
            ):
                # Re-read account commands from receipt written during install.
                result = MODULE.doctor_with_dependencies(project, verify_clients=False)

            self.assertNotEqual("managed-python-missing", (result.get("components") or {}).get("hooks", {}).get("detail"), )
            self.assertEqual(str(account_python.resolve()), str(mcp_probe.call_args.args[1]), )
            self.assertEqual(str(account_python.resolve()), str(hook_probe.call_args.args[1]), )

    def test_doctor_keeps_memory_origin_main_desync_as_compatible_legacy_mcps(self):
        """#5630 remains: Memory HEAD desync alone must not fail verify via mcps."""
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            account_python = Path(temporary) / "account/bin/python3"
            account_python.parent.mkdir(parents=True)
            account_python.write_text("fixture", encoding="utf-8")
            load_controller = MODULE.load_dependency_controller

            def load_account_controller(installed_root):
                controller = AccountDependencyController(load_controller(installed_root))
                install_account = controller.install_account_dependencies

                def install_with_account_python(*args, **kwargs):
                    receipt = install_account(*args, **kwargs)
                    receipt["commands"]["python3"] = str(account_python.resolve())
                    args[0].joinpath(".chaos-engine-dependencies.json").write_text(json.dumps(receipt), encoding="utf-8")
                    return receipt

                controller.install_account_dependencies = install_with_account_python
                return controller

            with mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_account_controller):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT)

            hosts = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            original_load = MODULE.load_installed_controller
            with mock.patch.object(hosts, "retrieval_runtime_status", return_value={"status": "healthy"}), mock.patch.object(
                hosts,
                "mcp_runtime_status",
                return_value={"status": "compatible-legacy", "detail": "memory-origin-main-desync", "code": "CE_MEMORY_ORIGIN_MAIN_DESYNC", "fixNext": "git fetch origin main && git merge --ff-only origin/main", },
            ), mock.patch.object(hosts, "hook_runtime_healthy", return_value=True), mock.patch.object(
                MODULE,
                "load_installed_controller",
                side_effect=lambda root, name: (hosts if name == "hosts" else original_load(root, name)),
            ):
                result = MODULE.doctor_with_dependencies(project, verify_clients=False)

            self.assertEqual("compatible-legacy", result["components"]["mcps"]["status"])
            self.assertEqual("CE_MEMORY_ORIGIN_MAIN_DESYNC", result["components"]["mcps"].get("code"))
            self.assertNotEqual("recovery-required", result["components"]["mcps"]["status"])
            self.assertNotEqual("recovery-required", result["components"]["hooks"].get("status"), )

    def test_doctor_heal_restores_managed_python_before_naming_failure(self):
        """Prefer one deterministic heal when the interpreter is missing (#5680)."""
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )
            healed = Path(temporary) / "healed/python"
            healed.parent.mkdir(parents=True)
            healed.write_text("fixture", encoding="utf-8")
            hosts = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            original_load = MODULE.load_installed_controller
            resolve_calls = {"n": 0}

            def resolve_side_effect(*_args, **_kwargs):
                resolve_calls["n"] += 1
                if resolve_calls["n"] == 1:
                    return None
                return healed.resolve()

            # #6197: doctor's official self-heal otherwise runs a live
            # `uv tool install` through repair_component; this test is about
            # the managed-Python heal only.
            with mock.patch.object(MODULE, "repair_component", return_value={"status": "repaired"}), mock.patch.object(
                hosts, "retrieval_runtime_status", return_value={"status": "healthy"}
            ), mock.patch.object(hosts, "mcp_runtime_status", return_value={"status": "healthy"}, ) as mcp_probe, mock.patch.object(
                hosts, "hook_runtime_healthy", return_value=True
            ) as hook_probe, mock.patch.object(MODULE, "resolve_managed_python", side_effect=resolve_side_effect), mock.patch.object(
                MODULE,
                "heal_managed_python",
                return_value=healed.resolve(),
            ) as heal, mock.patch.object(MODULE, "load_installed_controller", side_effect=lambda root, name: (hosts if name == "hosts" else original_load(root, name)), ):
                result = MODULE.doctor_with_dependencies(project, verify_clients=False)

            heal.assert_called_once()
            self.assertNotEqual("managed-python-missing", result["components"]["hooks"].get("detail"), )
            self.assertEqual(str(healed.resolve()), str(mcp_probe.call_args.args[1]))
            self.assertEqual(str(healed.resolve()), str(hook_probe.call_args.args[1]))

    def test_status_maps_legacy_mempalace_classifier_without_launching(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary).resolve() / "consumer"
            project.mkdir()
            original_load = MODULE.load_installed_controller
            controllers = []

            def load_with_initializer(installed_root, name):
                controller = original_load(installed_root, name)
                if name == "hosts":
                    controller.initialize_mempalace_runtime = mock.Mock()
                    controllers.append(controller)
                return controller

            with mock.patch.object(MODULE, "load_installed_controller", side_effect=load_with_initializer, ):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )
            palace = project / ".chaos-engine-state/mempalace"
            palace.mkdir(parents=True, exist_ok=True)
            create_chroma_state(palace / "chroma.sqlite3")
            palace.joinpath("00000000-0000-0000-0000-000000000001").mkdir()
            controller = controllers[-1]
            controller.mempalace_runtime_status = mock.Mock(return_value={"status": "migration-required", "detail": "Legacy Chroma state requires migration", })
            with mock.patch.object(MODULE, "load_installed_controller", side_effect=lambda root, name: (controller if name == "hosts" else original_load(root, name)), ):
                passive = MODULE.status_with_dependencies(project)

            self.assertEqual("recovery-required", passive["status"])
            self.assertEqual("migration-required", passive["components"]["mempalace"]["status"], )
            controller.mempalace_runtime_status.assert_called_once_with(project)

    def test_detect_distribution_stays_portable_without_matching_pom(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            self.assertEqual("portable", MODULE.detect_distribution(project, SOURCE))
            project.joinpath("pom.xml").write_text(
                """<project>
                  <modelVersion>4.0.0</modelVersion>
                  <groupId>example</groupId>
                  <artifactId>demo</artifactId>
                  <version>1.0.0</version>
                  <dependencies>
                    <dependency>
                      <groupId>org.junit.jupiter</groupId>
                      <artifactId>junit-jupiter</artifactId>
                      <version>5.11.0</version>
                    </dependency>
                  </dependencies>
                </project>
                """,
                encoding="utf-8",
            )
            self.assertEqual("portable", MODULE.detect_distribution(project, SOURCE))

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_detect_distribution_only_suggests_the_pack_for_a_matching_pom.

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_reactor_module_is_suggested_and_the_addon_flag_selects_repository.

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_maven_coordinate_ids_ignore_plugins_comments_and_broken_xml.

    def test_portable_installer_avoids_flagged_host_and_xml_parsers(self):
        installer = module_source(INSTALLER)
        self.assertNotIn("xml.etree", installer)
        self.assertNotIn("ElementTree", installer)
        self.assertNotIn("Write-Host", (SOURCE / "install.ps1").read_text(encoding="utf-8"))

    def test_one_liner_keeps_uv_managed_python_after_bootstrap_exits(self):
        # Wrappers exec the interpreter that installed them, so it must outlive the temp work dir.
        shell = (SOURCE / "install.sh").read_text(encoding="utf-8")
        powershell = (SOURCE / "install.ps1").read_text(encoding="utf-8")
        self.assertNotIn('UV_PYTHON_INSTALL_DIR="$work', shell)
        self.assertIn('UV_PYTHON_INSTALL_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/chaos-engine/python"', shell)
        self.assertNotIn('UV_PYTHON_INSTALL_DIR = Join-Path $work', powershell)
        self.assertIn('Join-Path $env:LOCALAPPDATA "chaos-engine\\python"', powershell)

    def test_portable_installer_source_does_not_name_the_repository_profile(self):
        text = module_source(INSTALLER).casefold()
        self.assertNotIn("shaft", text)

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_default_distribution_installs_only_neutral_portable_payload.

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_catalog_distribution_cross_upgrade_keeps_host_token.

    def test_distributionless_legacy_manifest_upgrades_in_place(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install(project, SOURCE, TEST_COMMIT)
            manifest_path = project / ".chaos-engine/manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest.pop("distribution")
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            self.assertEqual("legacy", MODULE.status(project)["distribution"])
            MODULE.install(project, SOURCE, "2" * 40)
            upgraded = MODULE.status(project)
            self.assertEqual("portable", upgraded["distribution"])
            self.assertEqual("2" * 40, upgraded["commit"])

    def test_repository_distribution_migrates_to_portable_7564(self):
        """#7564 riskiest assumption: retired repository rematerializes as portable.

        Red on main (distribution differs). Preserves hostToken; second run is idempotent.
        """
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install(project, SOURCE, TEST_COMMIT)
            manifest_path = project / ".chaos-engine/manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            host_token = manifest["hostToken"]
            manifest["distribution"] = {"id": "repository", "policySha256": "0" * 64}
            manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

            self.assertTrue(MODULE.migrates_to_default_distribution("repository", MODULE.DEFAULT_DISTRIBUTION, SOURCE))
            MODULE.install(project, SOURCE, "2" * 40, distribution=MODULE.DEFAULT_DISTRIBUTION)
            upgraded = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual("portable", upgraded["distribution"]["id"])
            self.assertEqual(host_token, upgraded["hostToken"])
            self.assertEqual("2" * 40, upgraded["source"]["commit"])

            MODULE.install(project, SOURCE, "2" * 40, distribution=MODULE.DEFAULT_DISTRIBUTION)
            again = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual("portable", again["distribution"]["id"])
            self.assertEqual(host_token, again["hostToken"])

    def test_unknown_retired_distribution_migrates_to_portable_7564(self):
        """Ids absent from the source catalog migrate like repository (#7564)."""
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install(project, SOURCE, TEST_COMMIT)
            manifest_path = project / ".chaos-engine/manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            host_token = manifest["hostToken"]
            manifest["distribution"] = {"id": "pre-ce10-gone", "policySha256": "0" * 64}
            manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

            MODULE.install(project, SOURCE, "3" * 40, distribution=MODULE.DEFAULT_DISTRIBUTION)
            upgraded = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual("portable", upgraded["distribution"]["id"])
            self.assertEqual(host_token, upgraded["hostToken"])

    def test_distribution_rejects_a_missing_profile_before_mutation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = copy_source(root / "source")
            project = root / "consumer"
            project.mkdir()
            catalog_path = manifest_path(source, "distributions.json")
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
            catalog["distributions"]["portable"]["profile"] = "missing"
            catalog_path.write_text(json.dumps(catalog), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "profile is incomplete"):
                MODULE.install(project, source, TEST_COMMIT)
            self.assertFalse(project.joinpath(".chaos-engine").exists())

    def test_distribution_rejects_profile_traversal_before_mutation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = copy_source(root / "source")
            outside = root / "outside"
            outside.mkdir()
            for name in ("entrypoint.md", "profile.json"):
                outside.joinpath(name).write_text("{}", encoding="utf-8")
            project = root / "consumer"
            project.mkdir()
            catalog_path = manifest_path(source, "distributions.json")
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
            catalog["distributions"]["portable"]["profile"] = "../../outside"
            catalog_path.write_text(json.dumps(catalog), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "policy is invalid"):
                MODULE.install(project, source, TEST_COMMIT)
            self.assertFalse(project.joinpath(".chaos-engine").exists())

    def test_new_commit_can_harden_policy_without_changing_distribution(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = copy_source(root / "source")
            project = root / "consumer"
            project.mkdir()
            MODULE.install(project, source, TEST_COMMIT)
            catalog_path = manifest_path(source, "distributions.json")
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
            catalog["distributions"]["portable"]["forbiddenTokens"].append("never-present-marker")
            catalog_path.write_text(json.dumps(catalog), encoding="utf-8")

            MODULE.install(project, source, "2" * 40)

            manifest = MODULE.verify_install(project / ".chaos-engine")
            self.assertEqual("portable", manifest["distribution"]["id"])
            self.assertEqual("2" * 40, manifest["source"]["commit"])

    def test_full_status_reports_distribution_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )

            self.assertEqual("portable", MODULE.status_with_dependencies(project)["distribution"])

    def test_full_status_is_not_healthy_when_runtime_is_absent(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )

            result = MODULE.status_with_dependencies(project)

            self.assertEqual("recovery-required", result["status"])
            self.assertEqual("absent", result["dependencies"]["status"])
            self.assertIn("components", result)
            self.assertEqual("absent", result["components"]["tools"]["status"])

    def test_project_lock_closes_descriptor_when_stream_creation_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            with mock.patch.object(MODULE.os, "fdopen", side_effect=OSError("stream failed")):
                with mock.patch.object(MODULE.os, "close", wraps=MODULE.os.close) as close:
                    with self.assertRaisesRegex(OSError, "stream failed"):
                        with MODULE.project_lock(project):
                            self.fail("lock unexpectedly acquired")
            close.assert_called_once()

    def test_clean_install_is_complete_and_manifest_bound(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer project"
            project.mkdir()

            completed = subprocess.run(  # nosec B603 - fixed interpreter and repository installer.
                [sys.executable, str(INSTALLER), "install", "--project", str(project), "--source", str(SOURCE), "--commit", TEST_COMMIT, "--skip-tools", ],
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(0, completed.returncode, completed.stderr)
            install_root = project / ".chaos-engine"
            manifest = json.loads((install_root / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(1, manifest["schemaVersion"])
            self.assertEqual(TEST_COMMIT, manifest["source"]["commit"])

            expected = {MODULE.payload_relative(SOURCE, path).as_posix(): sha256(path) for path in MODULE.source_files(SOURCE, "portable")}
            self.assertEqual(expected, manifest["files"])
            for relative, digest in manifest["files"].items():
                self.assertEqual(digest, sha256(install_root / relative), relative)

            self.assertFalse(any("__pycache__" in Path(relative).parts for relative in manifest["files"]))
            self.assertFalse(any(relative.endswith(".pyc") for relative in manifest["files"]))
            self.assertFalse(install_root.joinpath("__pycache__").exists())

    def test_portable_source_files_omit_origin_only_docs(self):
        relatives = [path.relative_to(SOURCE).as_posix() for path in MODULE.source_files(SOURCE, "portable")]

        self.assertFalse(any(relative == "assets/brand" or relative.startswith("assets/brand/") for relative in relatives))
        self.assertNotIn("docs/research.md", relatives)
        self.assertNotIn("docs/standalone.md", relatives)
        self.assertFalse(any(relative == "docs" or relative.startswith("docs/") for relative in relatives))
        self.assertNotIn("README.md", relatives)
        self.assertTrue((SOURCE / "README.md").is_file())
        self.assertTrue((SOURCE / "docs/standalone.md").is_file())
        self.assertTrue(any(relative.startswith("schemas/memory-v5/") or relative.startswith("harness/schemas/memory-v5/") for relative in relatives))
        self.assertNotIn("INSTALL.md", relatives)
        self.assertTrue(install_doc(SOURCE).is_file())
        self.assertFalse(any(relative.startswith("experiments/") for relative in relatives))
        self.assertTrue((evals_experiments_root(SOURCE) / "harness-ab/procedure.md").is_file())
        self.assertIn("LICENSE", relatives)

    def test_stage_loss_fails_before_publish(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            real_copy = MODULE.shutil.copy2

            def copy_then_remove(source, destination):
                result = real_copy(source, destination)
                if Path(source).name == "README.md":
                    Path(destination).unlink()
                return result

            with mock.patch.object(MODULE.shutil, "copy2", side_effect=copy_then_remove):
                with self.assertRaisesRegex(ValueError, "staged payload"):
                    MODULE.install(project, SOURCE, TEST_COMMIT)

            self.assertFalse(project.joinpath(".chaos-engine").exists())

    def test_installed_tree_is_rejected_as_a_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "first"
            second = root / "second"
            first.mkdir()
            second.mkdir()
            installed = MODULE.install(first, SOURCE, TEST_COMMIT)

            with self.assertRaisesRegex(ValueError, "reserved manifest"):
                MODULE.install(second, installed, TEST_COMMIT)

            self.assertFalse(second.joinpath(".chaos-engine").exists())

    def test_default_install_provisions_every_dependency_in_a_project_local_runtime(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary).resolve() / "consumer"
            project.mkdir()
            calls = []

            def provisioner(runtime, specification):
                calls.append((runtime, specification))
                return {"schemaVersion": 1}

            installed = MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=provisioner)

            self.assertEqual(project / ".chaos-engine", installed)
            self.assertEqual(project / ".chaos-engine-runtime", calls[0][0])
            self.assertEqual({"uv", "mempalace", "graphify", "memory"}, set(calls[0][1]["tools"]), )
            self.assertFalse(installed.joinpath("__pycache__").exists())
            self.assertEqual("healthy", MODULE.status(project)["status"])
            self.assertTrue(project.joinpath(".agents/skills/chaos-engine/SKILL.md").is_file())
            self.assertTrue(project.joinpath(".claude/skills/chaos-engine/SKILL.md").is_file())
            self.assertFalse(project.joinpath(".gemini/skills/chaos-engine/SKILL.md").is_file())
            self.assertTrue(project.joinpath(".github/skills/chaos-engine/SKILL.md").is_file())
            self.assertNotIn("chaosengine-memory", project.joinpath(".mcp.json").read_text())

    def test_public_install_repairs_a_missing_managed_tool_on_normal_upgrade(self):
        dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()

            def provision(runtime, specification):
                return dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime), )

            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=provision, distribution="repository", )
            graphify = Path(dependency_module.executable(project / ".chaos-engine-runtime/bin", "graphify"))
            graphify.unlink()

            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=provision, distribution="repository", )

            self.assertTrue(graphify.is_file())
            self.assertEqual("healthy", MODULE.status_with_dependencies(project)["dependencies"]["status"])

    def test_absent_core_recovery_removes_owned_links_without_following_targets(self):
        dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")
        specification = dependency_module.load_specification(manifest_path(SOURCE, "dependencies.json"))
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary) / ".chaos-engine-runtime"

            def runner(command, environment):
                del environment
                executable = Path(command[0])
                if command[1:3] == ["tool", "install"] and command[-1].startswith("graphifyy=="):
                    target = runtime / "uv-tools/graphifyy/bin/graphify"
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text("tool\n", encoding="utf-8")
                    link = runtime / "bin/graphify"
                    link.parent.mkdir(parents=True, exist_ok=True)
                    self.symlink_or_skip(target, link)
                if not executable.exists() and executable.is_relative_to(runtime.parent):
                    executable.parent.mkdir(parents=True, exist_ok=True)
                    executable.write_text("tool\n", encoding="utf-8")
                return SimpleNamespace(stdout="tool 1.0\n", stderr="")

            dependency_module.repair(runtime, specification, runner=runner)
            removing = runtime.with_name(f"{runtime.name}.removing")
            runtime.replace(removing)

            MODULE.finalize_dependency_tombstone(removing)

            self.assertFalse(removing.exists())

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_real_controller_rollback_accepts_new_runtime_receipt.

    def test_status_reports_dependency_freshness_without_mutating_it(self):
        dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            old = datetime(2026, 8, 10, tzinfo=timezone.utc)

            def provision(runtime, specification):
                return dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime), now=old, )

            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=provision)
            before = tree_digest(project / ".chaos-engine-runtime")
            result = MODULE.status_with_dependencies(project)

            self.assertEqual("stale", result["dependencies"]["freshness"])
            self.assertEqual(before, tree_digest(project / ".chaos-engine-runtime"))

    def test_status_rejects_missing_host_adapter(self):
        # 2026.10.31.4: doctor/status must not short-circuit on host-adapter drift;
        # report recovery-required with CE_HOST_ADAPTER_DRIFT so other rows still appear.
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )
            project.joinpath(".agents/skills/chaos-engine/SKILL.md").unlink()

            status = MODULE.status_with_dependencies(project)
            self.assertEqual("recovery-required", status["status"])
            self.assertEqual("recovery-required", status["hosts"]["status"])
            self.assertEqual("CE_HOST_ADAPTER_DRIFT", status["hosts"]["code"])
            self.assertIn("host adapter drift", status["hosts"]["detail"])
            self.assertEqual("CE_HOST_ADAPTER_DRIFT", status["components"]["hosts"]["code"], )

    def test_dependency_failure_compensates_only_a_core_published_by_this_call(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()

            def fail(*args):
                del args
                raise RuntimeError("offline")

            with self.assertRaisesRegex(RuntimeError, "offline"):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=fail)
            # #564: the core this call published stays so doctor can run.
            self.assertTrue(project.joinpath(".chaos-engine/install.py").is_file())
            self.assertEqual(TEST_COMMIT, MODULE.status(project)["commit"])

            MODULE.install(project, SOURCE, "1" * 40)
            MODULE.install(project, SOURCE, TEST_COMMIT)
            with self.assertRaisesRegex(RuntimeError, "offline"):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=fail)
            self.assertEqual(TEST_COMMIT, MODULE.status(project)["commit"])

    def test_first_project_provision_failure_keeps_install_py_for_doctor(self):
        # #564: first project bootstrap must keep `.chaos-engine/install.py`.
        dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()

            def provision(runtime, specification):
                dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime), )
                raise RuntimeError("provision failed")

            with self.assertRaisesRegex(RuntimeError, "provision failed"):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=provision)

            install_py = project / ".chaos-engine" / "install.py"
            self.assertTrue(install_py.is_file())
            self.assertFalse((project / ".chaos-engine-runtime").exists())
            doctor = MODULE.doctor_with_dependencies(project, verify_clients=False)
            self.assertIn("status", doctor)

    def test_nullable_legacy_receipt_preflight_blocks_before_core_or_account_setup(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args: None)
            hosts = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            receipt, _ = hosts.read_receipt(project)
            legacy_path = ".grok/hooks/lifecycle.json"
            receipt["before"][legacy_path] = None
            receipt["after"][legacy_path] = None
            project.joinpath(legacy_path).unlink()
            project.joinpath(legacy_path).write_text("unexpected\n", encoding="utf-8")
            project.joinpath(".chaos-engine-hosts.json").write_bytes(hosts.receipt_bytes(receipt, project))

            account_setup = mock.Mock()
            controller = SimpleNamespace(install_account_dependencies=account_setup, )
            with mock.patch.object(MODULE, "load_dependency_controller", return_value=controller):
                with mock.patch.object(MODULE, "install") as core_install:
                    with self.assertRaisesRegex(ValueError, "host adapter drift"):
                        MODULE.install_with_dependencies(project, SOURCE, "2" * 40)

            core_install.assert_not_called()
            account_setup.assert_not_called()
            self.assertFalse(project.joinpath("graphify-out").exists())
            self.assertFalse(project.joinpath(".agents/skills/graphify").exists())

    def test_receipt_preflight_allows_a_legacy_core_binding_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args: None)
            hosts = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            receipt, _ = hosts.read_receipt(project)
            receipt["coreCommit"] = "7" * 40
            project.joinpath(".chaos-engine-hosts.json").write_bytes(hosts.receipt_bytes(receipt, project))
            specification = json.loads((manifest_path(SOURCE, "dependencies.json")).read_text(encoding="utf-8"))
            account_setup = mock.Mock(return_value={"commands": {name: str(Path(sys.executable).resolve()) for name in ("python3", "node", "memory-mcp", "mempalace-mcp")}})
            controller = SimpleNamespace(load_specification=lambda _path: specification, install_account_dependencies=account_setup, )
            with mock.patch.object(MODULE, "load_dependency_controller", return_value=controller):
                with mock.patch.object(MODULE, "install", wraps=MODULE.install) as core_install:
                    MODULE.install_with_dependencies(project, SOURCE, "2" * 40)

            core_install.assert_called_once()
            account_setup.assert_called_once_with(project.resolve(), specification)
            repaired, _ = hosts.read_receipt(project)
            self.assertEqual("2" * 40, repaired["coreCommit"])

    def test_receipt_preflight_rejects_tampering_before_core_or_account_setup(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args: None)
            receipt_path = project / ".chaos-engine-hosts.json"
            receipt_path.write_bytes(receipt_path.read_bytes().replace(b"installed", b"tampered", 1))

            account_setup = mock.Mock()
            controller = SimpleNamespace(install_account_dependencies=account_setup, )
            with mock.patch.object(MODULE, "load_dependency_controller", return_value=controller):
                with mock.patch.object(MODULE, "install") as core_install:
                    with self.assertRaisesRegex(ValueError, "integrity drift"):
                        MODULE.install_with_dependencies(project, SOURCE, "2" * 40)

            core_install.assert_not_called()
            account_setup.assert_not_called()

    def test_post_setup_host_failure_restores_exact_project_setup_outputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            specification = json.loads((manifest_path(SOURCE, "dependencies.json")).read_text(encoding="utf-8"))
            project.joinpath(".agents/skills/graphify/user.txt").parent.mkdir(parents=True)
            project.joinpath(".agents/skills/graphify/user.txt").write_text("keep graphify\n", encoding="utf-8")
            project.joinpath("graphify-out/user.txt").parent.mkdir(parents=True)
            project.joinpath("graphify-out/user.txt").write_text("keep graph\n", encoding="utf-8")
            project.joinpath(".memory/config.json").parent.mkdir(parents=True)
            project.joinpath(".memory/config.json").write_text("keep memory\n", encoding="utf-8")
            project.joinpath(".chaos-engine-state/mempalace/user.txt").parent.mkdir(parents=True)
            project.joinpath(".chaos-engine-state/mempalace/user.txt").write_text("keep palace\n", encoding="utf-8")
            project.joinpath("mempalace.yaml").write_text("wing: keep\n", encoding="utf-8")

            def install_account_dependencies(target, _specification):
                target.joinpath(".chaos-engine-dependencies.json").write_text("new receipt\n", encoding="utf-8")
                target.joinpath(".agents/skills/graphify/SKILL.md").parent.mkdir(parents=True, exist_ok=True)
                target.joinpath(".agents/skills/graphify/SKILL.md").write_text("generated\n", encoding="utf-8")
                target.joinpath("graphify-out/graph.json").parent.mkdir(parents=True, exist_ok=True)
                target.joinpath("graphify-out/graph.json").write_text("{}\n", encoding="utf-8")
                target.joinpath(".memory/config.json").parent.mkdir(parents=True, exist_ok=True)
                target.joinpath(".memory/config.json").write_text("{}\n", encoding="utf-8")
                target.joinpath(".chaos-engine-state/mempalace").mkdir(parents=True, exist_ok=True)
                target.joinpath(".chaos-engine-state/mempalace/sqlite_exact.sqlite3").write_bytes(b"SQLite format 3\\x00")
                target.joinpath("mempalace.yaml").write_text("wing: generated\n", encoding="utf-8")
                return {"commands": {}}

            controller = SimpleNamespace(load_specification=lambda _path: specification, install_account_dependencies=install_account_dependencies, )
            original_load = MODULE.load_installed_controller
            fail_once = True

            def load_with_post_setup_failure(installed_root, name):
                nonlocal fail_once
                loaded = original_load(installed_root, name)
                if name == "hosts" and fail_once:
                    fail_once = False
                    def fail_after_foreign_graphify_update(*_args, **_kwargs):
                        project.joinpath("graphify-out/concurrent.json").write_text('{"user":true}\n', encoding="utf-8")
                        raise RuntimeError("host install failed")

                    loaded.install = mock.Mock(side_effect=fail_after_foreign_graphify_update)
                return loaded

            with mock.patch.object(MODULE, "load_dependency_controller", return_value=controller):
                with mock.patch.object(MODULE, "load_installed_controller", side_effect=load_with_post_setup_failure):
                    with self.assertRaisesRegex(RuntimeError, "host install failed"):
                        MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT)

            for relative in (".chaos-engine-dependencies.json", ".agents/skills/graphify/SKILL.md", "graphify-out/graph.json", ):
                self.assertFalse(project.joinpath(relative).exists(), relative)
            self.assertEqual("keep graphify\n", project.joinpath(".agents/skills/graphify/user.txt").read_text(encoding="utf-8"), )
            self.assertEqual("keep graph\n", project.joinpath("graphify-out/user.txt").read_text(encoding="utf-8"))
            self.assertEqual('{"user":true}\n', project.joinpath("graphify-out/concurrent.json").read_text(encoding="utf-8"), )
            self.assertEqual("{}\n", project.joinpath(".memory/config.json").read_text(encoding="utf-8"))
            self.assertEqual(b"SQLite format 3\\x00", project.joinpath(".chaos-engine-state/mempalace/sqlite_exact.sqlite3").read_bytes(), )
            # #7465: initialize_account_project_palace merges owned excludes into the
            # LIVE_PERSISTENT yaml; host-failure restore must leave that merge in place.
            yaml_text = project.joinpath("mempalace.yaml").read_text(encoding="utf-8")
            self.assertTrue(yaml_text.startswith("wing: generated\n"), yaml_text)
            self.assertIn("exclude_patterns:", yaml_text)
            self.assertIn(".chaos-engine/**", yaml_text)
            # First-install provision/host failure keeps portable core for self-heal (#5629/#5630).
            self.assertTrue(project.joinpath(".chaos-engine").exists())
            self.assertTrue(project.joinpath(".chaos-engine/install.py").is_file())

    def test_keyboard_interrupt_skips_install_compensation(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()

            def interrupt(*_args, **_kwargs):
                raise KeyboardInterrupt()

            with mock.patch.object(MODULE, "uninstall", wraps=MODULE.uninstall) as uninstall:
                with mock.patch.object(MODULE, "rollback", wraps=MODULE.rollback) as rollback:
                    with self.assertRaises(KeyboardInterrupt):
                        MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=interrupt, )
                    uninstall.assert_not_called()
                    rollback.assert_not_called()
            self.assertTrue((project / ".chaos-engine").is_dir())
            self.assertEqual(TEST_COMMIT, MODULE.status(project)["commit"])

    def test_keyboard_interrupt_skips_uninstall_compensation(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )
            original_hosts = MODULE.load_installed_controller
            cancelled = []

            def load_hosts(installed_root, name):
                controller = original_hosts(installed_root, name)
                if name == "hosts":
                    real_cancel = controller.cancel_uninstall

                    def cancel(target):
                        cancelled.append(True)
                        return real_cancel(target)

                    controller.cancel_uninstall = cancel
                return controller

            with mock.patch.object(MODULE, "load_installed_controller", side_effect=load_hosts):
                with mock.patch.object(MODULE, "uninstall", side_effect=KeyboardInterrupt()):
                    with self.assertRaises(KeyboardInterrupt):
                        MODULE.uninstall_with_dependencies(project)

            self.assertEqual([], cancelled)
            self.assertTrue((project / ".chaos-engine").is_dir())
            self.assertEqual(TEST_COMMIT, MODULE.status(project)["commit"])

    def test_initializer_failure_removes_only_runtime_created_by_install(self):
        dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            original_load = MODULE.load_installed_controller

            def provision(runtime, specification):
                return dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime), )

            def load_with_failure(installed_root, name):
                controller = original_load(installed_root, name)
                if name == "hosts":
                    controller.initialize_mempalace_runtime = mock.Mock(side_effect=RuntimeError("initialization failed"))
                return controller

            with mock.patch.object(MODULE, "load_installed_controller", side_effect=load_with_failure, ):
                with self.assertRaisesRegex(RuntimeError, "initialization failed"):
                    MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=provision, )

            self.assertFalse((project / ".chaos-engine-runtime").exists())

    def test_initializer_failure_preserves_preexisting_verified_runtime(self):
        dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            runtime = project / ".chaos-engine-runtime"
            specification = dependency_module.load_specification(manifest_path(SOURCE, "dependencies.json"))
            dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime), )
            before = tree_digest(runtime)
            original_load = MODULE.load_installed_controller

            def load_with_failure(installed_root, name):
                controller = original_load(installed_root, name)
                if name == "hosts":
                    controller.initialize_mempalace_runtime = mock.Mock(side_effect=RuntimeError("initialization failed"))
                return controller

            with mock.patch.object(MODULE, "load_installed_controller", side_effect=load_with_failure, ):
                with self.assertRaisesRegex(RuntimeError, "initialization failed"):
                    MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args: None, )

            self.assertEqual(before, tree_digest(runtime))

    def test_failed_update_restores_the_previous_host_generation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )
            before_receipt = project.joinpath(".chaos-engine-hosts.json").read_bytes()
            before_adapter = project.joinpath(".agents/skills/chaos-engine/SKILL.md").read_bytes()
            changed_source = copy_source(root / "changed")
            hosts = _harness_tree(changed_source) / "runtime" / "hosts.py"
            rewrite_split(hosts, "Load the canonical installed ChaosEngine before every task.", "UPDATED host generation.", )

            with self.assertRaisesRegex(RuntimeError, "offline"):
                MODULE.install_with_dependencies(project, changed_source, "2" * 40, provisioner=lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("offline")), )

            self.assertEqual(TEST_COMMIT, MODULE.status(project)["commit"])
            self.assertEqual(before_receipt, project.joinpath(".chaos-engine-hosts.json").read_bytes())
            self.assertEqual(before_adapter, project.joinpath(".agents/skills/chaos-engine/SKILL.md").read_bytes(), )

    def test_failed_host_compensation_does_not_skip_core_rollback(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )
            changed_source = copy_source(root / "changed")
            hosts = _harness_tree(changed_source) / "runtime" / "hosts.py"
            rewrite_split(hosts, "Load the canonical installed ChaosEngine before every task.", "UPDATED host generation.", )

            def fail_after_host_update(*_args, **_kwargs):
                project.joinpath("AGENTS.md").write_text("concurrent edit\n", encoding="utf-8")
                raise RuntimeError("offline")

            with self.assertRaisesRegex(ValueError, "host adapter drift"):
                MODULE.install_with_dependencies(project, changed_source, "2" * 40, provisioner=fail_after_host_update, )

            self.assertEqual(TEST_COMMIT, MODULE.status(project)["commit"])

    def test_public_rollback_restores_the_matching_host_generation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None)
            old_adapter = project.joinpath(".agents/skills/chaos-engine/SKILL.md").read_bytes()
            changed_source = copy_source(root / "changed")
            hosts = _harness_tree(changed_source) / "runtime" / "hosts.py"
            rewrite_split(hosts, "Load the canonical installed ChaosEngine before every task.", "UPDATED host generation.", )
            MODULE.install_with_dependencies(project, changed_source, "2" * 40, provisioner=lambda *_args, **_kwargs: None)

            with legacy_dependency_controller_fixture():
                MODULE.rollback(project, provisioner=lambda *_args, **_kwargs: None)

            self.assertEqual(TEST_COMMIT, MODULE.status_with_dependencies(project)["commit"])
            self.assertEqual(old_adapter, project.joinpath(".agents/skills/chaos-engine/SKILL.md").read_bytes(), )

    def test_public_rollback_resumes_the_recorded_target_generation_after_core_swap(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None)
            changed_source = copy_source(root / "changed")
            hosts = _harness_tree(changed_source) / "runtime" / "hosts.py"
            rewrite_split(hosts, "Load the canonical installed ChaosEngine before every task.", "UPDATED host generation.", )
            MODULE.install_with_dependencies(project, changed_source, "2" * 40, provisioner=lambda *_args, **_kwargs: None)
            MODULE.write_cross_rollback_journal(project, TEST_COMMIT, "2" * 40)
            MODULE.rollback(project, _locked=True)

            with legacy_dependency_controller_fixture():
                MODULE.rollback(project, provisioner=lambda *_args, **_kwargs: None)

            self.assertEqual(TEST_COMMIT, MODULE.status_with_dependencies(project)["commit"])
            self.assertFalse(project.joinpath(MODULE.CROSS_ROLLBACK_JOURNAL_NAME).exists())

    def test_status_reports_recovery_during_cross_resource_rollback(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None)
            changed_source = copy_source(root / "changed")
            MODULE.install_with_dependencies(project, changed_source, "2" * 40, provisioner=lambda *_args, **_kwargs: None)
            MODULE.write_cross_rollback_journal(project, TEST_COMMIT, "2" * 40)
            MODULE.rollback(project, _locked=True)

            result = MODULE.status_with_dependencies(project)

            self.assertEqual("recovery-required", result["status"])
            self.assertEqual("recovery-required", result["hosts"]["status"])

    def test_cross_rollback_journal_scratch_recovers_and_swapped_intent_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None)
            changed_source = copy_source(root / "changed")
            MODULE.install_with_dependencies(project, changed_source, "2" * 40, provisioner=lambda *_args, **_kwargs: None)
            journal = MODULE.write_cross_rollback_journal(project, TEST_COMMIT, "2" * 40)
            journal.write_bytes(journal.read_bytes()[:17])
            recovered = MODULE.read_cross_rollback_journal(project)
            self.assertEqual(TEST_COMMIT, recovered["desiredCommit"])
            self.assertTrue(journal.exists())

            value = json.loads(journal.read_text(encoding="utf-8"))
            value["desiredCommit"], value["priorCommit"] = value["priorCommit"], value["desiredCommit"]
            body = {key: item for key, item in value.items() if key != "integritySha256"}
            value["integritySha256"] = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            journal.write_text(json.dumps(value), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "not authenticated"):
                MODULE.rollback(project, provisioner=lambda *_args, **_kwargs: None)

    def test_cross_rollback_recovery_never_executes_a_drifted_controller(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None)
            MODULE.write_cross_rollback_journal(project, TEST_COMMIT, "2" * 40)
            marker = project / "controller-executed.txt"
            hosts = project / MODULE.INSTALL_DIRECTORY / "runtime" / "hosts.py"
            hosts.write_text(f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n", encoding="utf-8", )

            with self.assertRaisesRegex(ValueError, "ownership drift"):
                MODULE.read_cross_rollback_journal(project)

            self.assertFalse(marker.exists())

    def test_completed_rollback_with_only_receipt_intent_finishes_cleanup(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None)
            changed = copy_source(root / "changed")
            MODULE.install_with_dependencies(project, changed, "2" * 40, provisioner=lambda *_args, **_kwargs: None)
            MODULE.write_cross_rollback_journal(project, TEST_COMMIT, "2" * 40)
            MODULE.rollback(project, _locked=True)
            hosts = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            hosts.install(project, core_commit=TEST_COMMIT)
            transaction = project / MODULE.CROSS_ROLLBACK_JOURNAL_NAME
            transaction.joinpath("journal.json").unlink()
            transaction.rmdir()

            with legacy_dependency_controller_fixture():
                MODULE.rollback(project, provisioner=lambda *_args, **_kwargs: None)

            self.assertEqual(TEST_COMMIT, MODULE.status_with_dependencies(project)["commit"])

    def test_cross_rollback_journal_does_not_require_hard_links(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None)
            hosts = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            hosts.set_rollback_intent(project, "2" * 40, TEST_COMMIT)
            with mock.patch.object(MODULE.os, "link", side_effect=OSError("unsupported")):
                journal = MODULE.write_cross_rollback_journal(project, "2" * 40, TEST_COMMIT)

            self.assertTrue(journal.is_file())

    def test_dependency_failure_does_not_delete_a_concurrent_core_update(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            changed_source = copy_source(root / "changed")
            _harness_tree(changed_source).joinpath("references/roles.md").write_text("changed\n", encoding="utf-8")

            def interleave(runtime, specification):
                del runtime, specification
                MODULE.install(project, changed_source, "2" * 40)
                raise RuntimeError("offline")

            with mock.patch.object(MODULE, "PROJECT_LOCK_WAIT_SECONDS", 0):
                with self.assertRaisesRegex(RuntimeError, "already running"):
                    MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=interleave)

            # The locked concurrent install never published. #564 keeps this call's core.
            self.assertTrue(project.joinpath(".chaos-engine/install.py").is_file())
            self.assertEqual(TEST_COMMIT, MODULE.status(project)["commit"])

    def test_default_uninstall_removes_an_owned_dependency_runtime(self):
        dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()

            def provision(runtime, specification):
                return dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime), )

            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=provision)
            MODULE.uninstall_with_dependencies(project)

            self.assertFalse(project.joinpath(".chaos-engine").exists())
            self.assertFalse(project.joinpath(".chaos-engine-runtime").exists())

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_lifecycle_install_upgrade_uninstall_restores_the_exact_tree.

    def test_default_uninstall_restores_host_files_and_configs(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            project.joinpath("AGENTS.md").write_bytes(b"user instructions\r\n")
            project.joinpath(".mcp.json").write_text(json.dumps({"mcpServers": {"other": {"command": "other"}}}) + "\n", encoding="utf-8", )
            before_agents = project.joinpath("AGENTS.md").read_bytes()
            before_mcp = project.joinpath(".mcp.json").read_bytes()

            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )
            MODULE.uninstall_with_dependencies(project)

            self.assertEqual(before_agents, project.joinpath("AGENTS.md").read_bytes())
            self.assertEqual(before_mcp, project.joinpath(".mcp.json").read_bytes())
            self.assertFalse(project.joinpath(".chaos-engine-hosts.json").exists())
            self.assertFalse(project.joinpath(".agents/skills/chaos-engine/SKILL.md").exists())

    def test_uninstall_checks_restored_images_before_unwiring_chaos_only_hooks(self):
        # A chaos-only .agents/hooks.json recorded as the before image is restored
        # by prepare, then unlinked by unwire. The byte check must run first.
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=lambda *_args, **_kwargs: None, )
            hosts = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            receipt, raw = hosts.read_receipt(project)
            after = receipt["after"][".agents/hooks.json"]
            self.assertIsInstance(after, str)
            document = json.loads(base64.b64decode(after))
            self.assertEqual({"chaos-engine"}, set(document))
            receipt["before"][".agents/hooks.json"] = after
            hosts.write_receipt(project, receipt, raw)

            MODULE.uninstall_with_dependencies(project)

            self.assertFalse(project.joinpath(".chaos-engine").exists())
            self.assertFalse(project.joinpath(".chaos-engine-hosts.json").exists())

    def test_core_uninstall_collision_is_preflighted_before_runtime_removal(self):
        dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()

            def provision(runtime, specification):
                return dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))

            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=provision)
            (project / MODULE.UNINSTALL_ARCHIVE_NAME).write_text("mine", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "archive"):
                MODULE.uninstall_with_dependencies(project)

            self.assertTrue(project.joinpath(".chaos-engine").exists())
            self.assertTrue(project.joinpath(".chaos-engine-runtime").exists())

    def test_uninstall_never_executes_a_drifted_dependency_controller(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            installed = MODULE.install(project, SOURCE, TEST_COMMIT)
            sentinel = project / "executed.txt"
            controller = installed / "runtime" / "dependencies.py"
            controller.write_text(controller.read_text(encoding="utf-8") + f"\nfrom pathlib import Path\nPath({str(sentinel)!r}).write_text('executed')\n", encoding="utf-8", )

            with self.assertRaisesRegex(ValueError, "ownership drift"):
                MODULE.uninstall_with_dependencies(project)

            self.assertFalse(sentinel.exists())

    def test_late_core_uninstall_failure_restores_prepared_runtime(self):
        dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()

            def provision(runtime, specification):
                return dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))

            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=provision)
            with mock.patch.object(MODULE, "uninstall", side_effect=RuntimeError("changed")):
                with self.assertRaisesRegex(RuntimeError, "changed"):
                    MODULE.uninstall_with_dependencies(project)

            self.assertTrue(project.joinpath(".chaos-engine").exists())
            self.assertTrue(project.joinpath(".chaos-engine-runtime").exists())
            self.assertFalse(project.joinpath(".chaos-engine-runtime.removing").exists())

    def test_dependency_cancel_failure_does_not_skip_host_cancel(self):
        dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()

            def provision(runtime, specification):
                return dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))

            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=provision)
            real_controller = MODULE.load_dependency_controller(project / ".chaos-engine")
            real_controller.cancel_remove = mock.Mock(side_effect=RuntimeError("cancel failed"))
            with mock.patch.object(MODULE, "load_dependency_controller", return_value=real_controller):
                with mock.patch.object(MODULE, "uninstall", side_effect=RuntimeError("core failed")):
                    with self.assertRaises(Exception):
                        MODULE.uninstall_with_dependencies(project)

            host = MODULE.load_installed_controller(project / ".chaos-engine", "hosts")
            self.assertEqual("healthy", host.verify(project, core_commit=TEST_COMMIT)["status"])

    def test_absent_core_retry_finishes_owned_runtime_and_tombstone(self):
        dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            specification = dependency_module.load_specification(manifest_path(SOURCE, "dependencies.json"))
            runtime = project / ".chaos-engine-runtime"
            dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))
            removing = project / ".chaos-engine-runtime.removing"
            shutil.copytree(runtime, removing)

            MODULE.uninstall_with_dependencies(project)

            self.assertFalse(runtime.exists())
            self.assertFalse(removing.exists())

    def test_absent_core_retry_respects_the_dependency_runtime_lock(self):
        dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            specification = dependency_module.load_specification(manifest_path(SOURCE, "dependencies.json"))
            runtime = project / ".chaos-engine-runtime"
            dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))

            with dependency_module.runtime_lock(runtime):
                with self.assertRaisesRegex(RuntimeError, "already running"):
                    MODULE.uninstall_with_dependencies(project)

            self.assertTrue(runtime.exists())

    def test_absent_core_invalid_journal_fails_before_runtime_removal(self):
        dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            specification = dependency_module.load_specification(manifest_path(SOURCE, "dependencies.json"))
            runtime = project / ".chaos-engine-runtime"
            dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))
            (project / MODULE.JOURNAL_NAME).write_text("{invalid", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "journal"):
                MODULE.uninstall_with_dependencies(project)

            self.assertTrue(runtime.exists())

    def test_absent_core_with_unprepared_hosts_fails_before_runtime_removal(self):
        dependency_module = load_module(runtime_root(SOURCE) / "dependencies.py")
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            runtime = project / ".chaos-engine-runtime"

            def provision(path, specification):
                return dependency_module.repair(path, specification, runner=ChaosEngineDependenciesRunner(path), )

            MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, provisioner=provision)
            shutil.rmtree(project / ".chaos-engine")

            with self.assertRaisesRegex(ValueError, "host removal"):
                MODULE.uninstall_with_dependencies(project)

            self.assertTrue(runtime.exists())
            self.assertTrue(project.joinpath(".chaos-engine-hosts.json").exists())

    def test_source_and_project_trees_must_be_disjoint(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = copy_source(root / "source")
            nested_project = source / "consumer"
            nested_project.mkdir()
            with self.assertRaisesRegex(ValueError, "disjoint"):
                MODULE.install(nested_project, source, TEST_COMMIT)
            with self.assertRaisesRegex(ValueError, "disjoint"):
                MODULE.install(source, source, TEST_COMMIT)
            outer_project = root / "outer-project"
            outer_project.mkdir()
            nested_source = copy_source(outer_project / "portable-source")
            with self.assertRaisesRegex(ValueError, "disjoint"):
                MODULE.install(outer_project, nested_source, TEST_COMMIT)

    def test_status_and_same_commit_install_are_read_only(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "مشروع consumer"
            project.mkdir()
            installed = MODULE.install(project, SOURCE, TEST_COMMIT)
            before = tree_digest(project)

            status = MODULE.status(project)
            same = MODULE.install(project, SOURCE, TEST_COMMIT)

            self.assertEqual("healthy", status["status"])
            self.assertEqual(TEST_COMMIT, status["commit"])
            self.assertEqual(installed, same)
            self.assertEqual(before, tree_digest(project))
            self.assertFalse(project.joinpath(".chaos-engine.backup").exists())

    def test_update_and_rollback_swap_only_verified_trees(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            source = copy_source(root / "source")
            old = MODULE.install(project, source, TEST_COMMIT)
            old_digest = tree_digest(old)
            _harness_tree(source).joinpath("profiles/README.md").write_text("updated\n", encoding="utf-8")

            MODULE.install(project, source, "2" * 40)
            new_digest = tree_digest(project / ".chaos-engine")
            self.assertNotEqual(old_digest, new_digest)
            self.assertEqual("2" * 40, MODULE.status(project)["commit"])

            MODULE.rollback(project)
            self.assertEqual(old_digest, tree_digest(project / ".chaos-engine"))
            self.assertEqual(TEST_COMMIT, MODULE.status(project)["commit"])

    def test_content_drift_repairs_on_update_and_still_rejects_uninstall(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            source = copy_source(root / "source")
            installed = MODULE.install(project, source, TEST_COMMIT)
            installed.joinpath("profiles/README.md").write_text("user edit\n", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "drift"):
                MODULE.uninstall(project)

            MODULE.install(project, source, "2" * 40)

            repaired = project / ".chaos-engine"
            self.assertNotEqual("user edit\n", (repaired / "profiles/README.md").read_text(encoding="utf-8"))
            MODULE.verify_install(repaired)
            self.assertEqual("2" * 40, MODULE.status(project)["commit"])
            self.assertFalse(project.joinpath(".chaos-engine.backup").exists())
            self.assertFalse(project.joinpath(".chaos-engine.backup.next").exists())
            self.assertTrue(installed.exists())

    def test_crlf_drifted_install_upgrades_to_clean_payload(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            source = copy_source(root / "source")
            installed = MODULE.install(project, source, TEST_COMMIT)
            host_token = json.loads((installed / "manifest.json").read_text(encoding="utf-8"))["hostToken"]
            for path in installed.rglob("*"):
                if path.is_file():
                    path.chmod(path.stat().st_mode | 0o200)
                    data = path.read_bytes()
                    path.write_bytes(data.replace(b"\n", b"\r\n"))

            with self.assertRaisesRegex(ValueError, "ownership drift"):
                MODULE.verify_install(installed)

            MODULE.install(project, source, "2" * 40)

            repaired = project / ".chaos-engine"
            MODULE.verify_install(repaired)
            manifest = json.loads((repaired / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(host_token, manifest["hostToken"])
            self.assertEqual("2" * 40, manifest["source"]["commit"])
            self.assertNotIn(b"\r\n", (repaired / "profiles/README.md").read_bytes())
            self.assertFalse(project.joinpath(".chaos-engine.backup").exists())
            self.assertFalse(project.joinpath(".chaos-engine.backup.next").exists())

    def test_generated_python_cache_is_not_ownership_drift(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            installed = MODULE.install(project, SOURCE, TEST_COMMIT)
            cache = installed / "__pycache__"
            cache.mkdir()
            (cache / "hosts.cpython-314.pyc").write_bytes(b"generated")
            before = tree_digest(project)

            MODULE.verify_install(installed)
            same = MODULE.install(project, SOURCE, TEST_COMMIT)

            self.assertEqual(installed, same)
            self.assertEqual(before, tree_digest(project))
            self.assertTrue((cache / "hosts.cpython-314.pyc").is_file())

    def test_repair_install_never_executes_a_drifted_controller(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            installed = MODULE.install(project, SOURCE, TEST_COMMIT)
            sentinel = project / "executed.txt"
            for name in ("runtime/hosts.py", "runtime/dependencies.py"):
                controller = installed / name
                controller.write_text(controller.read_text(encoding="utf-8") + f"\nfrom pathlib import Path\nPath({str(sentinel)!r}).write_text('executed')\n", encoding="utf-8", )

            MODULE.install_with_dependencies(project, SOURCE, "2" * 40, provisioner=lambda *_args, **_kwargs: None)

            self.assertFalse(sentinel.exists())
            MODULE.verify_install(project / ".chaos-engine")
            self.assertEqual("2" * 40, MODULE.status(project)["commit"])
            self.assertFalse(project.joinpath(".chaos-engine.backup").exists())
            self.assertFalse(project.joinpath(".chaos-engine.backup.next").exists())

    def test_invalid_manifest_tree_is_replaced_on_install(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            leftover = project / ".chaos-engine"
            leftover.mkdir()
            leftover.joinpath("leftover.txt").write_text("junk\n", encoding="utf-8")

            MODULE.install(project, SOURCE, TEST_COMMIT)

            repaired = project / ".chaos-engine"
            self.assertFalse((repaired / "leftover.txt").exists())
            MODULE.verify_install(repaired)
            self.assertEqual(TEST_COMMIT, MODULE.status(project)["commit"])
            self.assertFalse(project.joinpath(".chaos-engine.backup").exists())
            self.assertFalse(project.joinpath(".chaos-engine.backup.next").exists())

    def test_content_drift_repair_ignores_link_in_the_project_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "linkage-app"
            project.mkdir()
            installed = MODULE.install(project, SOURCE, TEST_COMMIT)
            installed.joinpath("profiles/README.md").write_text("user edit\n", encoding="utf-8")

            MODULE.install(project, SOURCE, "2" * 40)

            MODULE.verify_install(project / ".chaos-engine")
            self.assertEqual("2" * 40, MODULE.status(project)["commit"])
            self.assertFalse(project.joinpath(".chaos-engine.backup").exists())
            self.assertFalse(project.joinpath(".chaos-engine.backup.next").exists())

    def test_rollback_never_executes_a_drifted_controller(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            installed = MODULE.install(project, SOURCE, TEST_COMMIT)
            sentinel = project / "executed.txt"
            controller = installed / "runtime" / "hosts.py"
            controller.write_text(controller.read_text(encoding="utf-8") + f"\nfrom pathlib import Path\nPath({str(sentinel)!r}).write_text('executed')\n", encoding="utf-8", )

            with self.assertRaisesRegex(ValueError, "ownership drift"):
                MODULE.rollback(project)

            self.assertFalse(sentinel.exists())
            self.assertTrue(installed.exists())

    def test_failed_repair_publish_is_retryable(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            source = copy_source(root / "source")
            installed = MODULE.install(project, source, TEST_COMMIT)
            installed.joinpath("profiles/README.md").write_text("user edit\n", encoding="utf-8")
            _harness_tree(source).joinpath("profiles/README.md").write_text("updated\n", encoding="utf-8")
            real_replace = os.replace

            def fail_stage_publish(path, destination):
                if Path(path).name.startswith(".chaos-engine-stage-") and Path(destination) == installed:
                    raise OSError("injected")
                return real_replace(path, destination)

            with mock.patch.object(os, "replace", side_effect=fail_stage_publish):
                with self.assertRaisesRegex(OSError, "injected"):
                    MODULE.install(project, source, "2" * 40)

            MODULE.install(project, source, "2" * 40)

            repaired = project / ".chaos-engine"
            MODULE.verify_install(repaired)
            self.assertEqual("2" * 40, MODULE.status(project)["commit"])
            self.assertFalse(project.joinpath(".chaos-engine.transaction.json").exists())
            self.assertFalse(project.joinpath(".chaos-engine.backup").exists())
            self.assertFalse(project.joinpath(".chaos-engine.backup.next").exists())

    def test_update_recovery_discards_a_drifted_displaced_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            other = root / "other"
            project.mkdir()
            other.mkdir()
            MODULE.install(project, SOURCE, TEST_COMMIT)
            MODULE.install(other, SOURCE, TEST_COMMIT)
            drifted = other / ".chaos-engine"
            drifted.joinpath("profiles/README.md").write_text("user edit\n", encoding="utf-8")
            MODULE.write_journal(project, "update", "2" * 40)
            drifted.replace(project / MODULE.NEXT_BACKUP_NAME)

            MODULE.recover_transaction(project)

            MODULE.verify_install(project / ".chaos-engine")
            self.assertFalse((project / MODULE.NEXT_BACKUP_NAME).exists())
            self.assertFalse((project / MODULE.BACKUP_NAME).exists())
            self.assertEqual(TEST_COMMIT, MODULE.status(project)["commit"])

    def test_update_recovery_restores_verified_displaced_over_drifted_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            other = root / "other"
            project.mkdir()
            other.mkdir()
            MODULE.install(project, SOURCE, TEST_COMMIT)
            MODULE.install(other, SOURCE, TEST_COMMIT)
            (project / ".chaos-engine" / "profiles/README.md").write_text("user edit\n", encoding="utf-8")
            MODULE.write_journal(project, "update", "2" * 40)
            (other / ".chaos-engine").replace(project / MODULE.NEXT_BACKUP_NAME)

            MODULE.recover_transaction(project)

            MODULE.verify_install(project / ".chaos-engine")
            self.assertFalse((project / MODULE.NEXT_BACKUP_NAME).exists())
            self.assertEqual(TEST_COMMIT, MODULE.status(project)["commit"])

    def test_failed_publish_restores_last_known_good(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            source = copy_source(root / "source")
            installed = MODULE.install(project, source, TEST_COMMIT)
            before = tree_digest(installed)
            _harness_tree(source).joinpath("profiles/README.md").write_text("updated\n", encoding="utf-8")

            real_replace = os.replace

            def fail_stage_publish(path, destination):
                if Path(path).name.startswith(".chaos-engine-stage-") and Path(destination) == installed:
                    raise OSError("injected")
                return real_replace(path, destination)

            with mock.patch.object(os, "replace", side_effect=fail_stage_publish):
                with self.assertRaisesRegex(OSError, "injected"):
                    MODULE.install(project, source, "2" * 40)

            self.assertEqual(before, tree_digest(installed))
            self.assertEqual(TEST_COMMIT, MODULE.status(project)["commit"])

    def test_exclusive_lock_rejects_a_concurrent_operation(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            with MODULE.project_lock(project):
                with self.assertRaisesRegex(RuntimeError, "already running") as raised:
                    with MODULE.project_lock(project, wait_seconds=0):
                        self.fail("contended lock was acquired")
            message = str(raised.exception)
            self.assertIn("fix-next:", message)
            self.assertIn("do not delete `.chaos-engine.lock`", message)
            if Path("/proc/locks").is_file():
                self.assertIn(f"pid={os.getpid()}", message)

    def test_lock_holders_match_overlayfs_device_mismatch_by_open_fd(self):
        """Containers on overlayfs: /proc/locks dev differs from st_dev; confirm via fd."""
        with tempfile.TemporaryDirectory() as temporary:
            lock = Path(temporary) / ".chaos-engine.lock"
            lock.write_text("", encoding="utf-8")
            inode = lock.stat().st_ino
            locks = (f"1: FLOCK  ADVISORY  WRITE 4242 ff:ff:{inode} 0 EOF\n" f"2: FLOCK  ADVISORY  WRITE 5151 ff:ff:{inode} 0 EOF\n")
            holders = MODULE.linux_flock_holders(lock, locks_text=locks, cmdline_by_pid={4242: "python3 install.py"}, fd_paths_by_pid={4242: [str(lock)], 5151: ["/elsewhere"]}, )
            self.assertEqual([4242], [pid for pid, _cmd, _elapsed in holders])

    def test_project_lock_waits_then_acquires_after_release(self):
        """#6019: transient dual-op lock should wait instead of failing Install core."""
        import threading
        import time as time_module

        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            held = threading.Event()
            released = threading.Event()
            acquired = threading.Event()
            errors = []

            def holder():
                with MODULE.project_lock(project, wait_seconds=0):
                    held.set()
                    released.wait(timeout=5)
                    time_module.sleep(0.05)

            def waiter():
                try:
                    with MODULE.project_lock(project, wait_seconds=5.0):
                        acquired.set()
                except Exception as error:  # noqa: BLE001 - collect for assertion
                    errors.append(error)

            thread_holder = threading.Thread(target=holder)
            thread_waiter = threading.Thread(target=waiter)
            thread_holder.start()
            # #6325: never start the waiter before the holder owns the lock; a
            # loaded runner can schedule the holder later than any fixed sleep.
            self.assertTrue(held.wait(timeout=5))
            thread_waiter.start()
            time_module.sleep(0.1)
            self.assertFalse(acquired.is_set())
            released.set()
            thread_holder.join(timeout=5)
            thread_waiter.join(timeout=5)
            self.assertEqual([], errors)
            self.assertTrue(acquired.is_set())

    def test_project_lock_waits_out_a_creator_still_writing_the_magic(self):
        """#6328: a reader racing the creator's write must not report a lock collision."""
        import threading

        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            lock = project / MODULE.LOCK_NAME
            lock.write_bytes(MODULE.LOCK_MAGIC[:5])  # creator mid-write
            acquired = False
            finished = threading.Timer(0.2, lambda: lock.write_bytes(MODULE.LOCK_MAGIC))
            finished.start()
            try:
                with MODULE.project_lock(project, wait_seconds=0):
                    acquired = True
            finally:
                finished.cancel()
            # Read after release: Windows byte-range locks are mandatory (#6205).
            self.assertTrue(acquired)
            self.assertEqual(MODULE.LOCK_MAGIC, lock.read_bytes())

    def test_project_lock_still_rejects_foreign_contents_at_once(self):
        """#6328: only an empty or partial magic is waited out; foreign bytes fail fast."""
        import time as time_module

        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            lock = project / MODULE.LOCK_NAME
            lock.write_bytes(b"someone-else\n")
            started = time_module.monotonic()
            with self.assertRaisesRegex(ValueError, "lock collision"):
                with MODULE.project_lock(project, wait_seconds=5):
                    pass
            self.assertLess(time_module.monotonic() - started, 1.0)
            self.assertEqual(b"someone-else\n", lock.read_bytes())

    def test_dependency_lock_waits_out_a_creator_still_writing_the_magic(self):
        """#6328: the dependency-runtime lock shares the same partial-magic window."""
        import threading

        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary) / "runtime"
            runtime.mkdir()
            lock = runtime.with_name(f"{runtime.name}.lock")
            lock.write_bytes(b"")
            acquired = False
            finished = threading.Timer(0.2, lambda: lock.write_bytes(MODULE.DEPENDENCY_LOCK_MAGIC))
            finished.start()
            try:
                with MODULE.dependency_runtime_lock(runtime):
                    acquired = True
            finally:
                finished.cancel()
            # Read after release: Windows byte-range locks are mandatory (#6205).
            self.assertTrue(acquired)
            self.assertEqual(MODULE.DEPENDENCY_LOCK_MAGIC, lock.read_bytes())

    def test_format_lock_holder_detail_includes_pid_and_truncates_cmdline(self):
        detail = MODULE.format_lock_holder_detail([(4242, "python3 " + ("x" * 200), "12s"), (7, "", None), ])
        self.assertIn("pid=4242", detail)
        self.assertIn("elapsed=12s", detail)
        self.assertIn("cmdline=", detail)
        self.assertIn("...", detail)
        self.assertLessEqual(len(detail), 400)
        self.assertIn("pid=7", detail)
        self.assertEqual("", MODULE.format_lock_holder_detail([]))

    @unittest.skipUnless(hasattr(os, "major"), "st_dev major/minor split is POSIX-only")
    def test_linux_flock_holders_parses_hex_maj_min_from_proc_locks(self):
        with tempfile.TemporaryDirectory() as temporary:
            lock_path = Path(temporary) / ".chaos-engine.lock"
            lock_path.write_bytes(MODULE.LOCK_MAGIC)
            named = os.stat(lock_path, follow_symlinks=False)
            identity = (f"{os.major(named.st_dev):x}:" f"{os.minor(named.st_dev):02x}:" f"{named.st_ino}")
            holders = MODULE.linux_flock_holders(
                lock_path,
                locks_text=(f"1: FLOCK  ADVISORY  WRITE 424242 {identity} 0 EOF\n" "2: FLOCK  ADVISORY  WRITE 7 0:0:1 0 EOF\n"),
                cmdline_by_pid={424242: "python3 .chaos-engine/install.py doctor"},
            )
            self.assertEqual([(424242, "python3 .chaos-engine/install.py doctor", None)], holders)
    def test_lock_busy_message_uses_injected_holders_and_empty_race_guidance(self):
        with tempfile.TemporaryDirectory() as temporary:
            lock_path = Path(temporary) / ".chaos-engine.lock"
            lock_path.write_bytes(MODULE.LOCK_MAGIC)
            with_holders = MODULE.lock_busy_message("ChaosEngine operation", lock_path, holders=[(99901, "python3 .chaos-engine/install.py doctor", "3s")], )
            self.assertIn("pid=99901", with_holders)
            self.assertIn("install.py doctor", with_holders)
            self.assertIn("fix-next:", with_holders)
            self.assertIn("do not delete `.chaos-engine.lock`", with_holders)
            empty = MODULE.lock_busy_message("ChaosEngine operation", lock_path, holders=[])
            self.assertIn("already running", empty)
            self.assertNotIn("holder(s):", empty)
            self.assertIn("fix-next:", empty)
            self.assertIn("do not run install one-liner in parallel", empty)

    def test_uninstall_removes_only_a_verified_install(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            keep = project / "keep.txt"
            keep.write_text("user\n", encoding="utf-8")
            MODULE.install(project, SOURCE, TEST_COMMIT)

            MODULE.uninstall(project)

            self.assertFalse(project.joinpath(".chaos-engine").exists())
            self.assertEqual("user\n", keep.read_text(encoding="utf-8"))

    def test_retry_recovers_a_crash_moved_tree_before_staging(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            installed = MODULE.install(project, SOURCE, TEST_COMMIT)
            before = tree_digest(installed)
            installed.replace(project / ".chaos-engine.backup")
            MODULE.write_journal(project, "update", "2" * 40)

            with mock.patch.object(MODULE.shutil, "copy2", side_effect=OSError("injected")):
                with self.assertRaisesRegex(OSError, "injected"):
                    MODULE.install(project, SOURCE, "2" * 40)

            self.assertEqual(before, tree_digest(project / ".chaos-engine"))

    def test_rollback_second_swap_failure_preserves_both_verified_trees(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            project = root / "consumer"
            project.mkdir()
            source = copy_source(root / "source")
            MODULE.install(project, source, TEST_COMMIT)
            _harness_tree(source).joinpath("profiles/README.md").write_text("updated\n", encoding="utf-8")
            MODULE.install(project, source, "2" * 40)
            real_replace = Path.replace
            def fail_second_swap(path, destination):
                if path == project / ".chaos-engine.backup" and destination == project / ".chaos-engine":
                    raise OSError("injected second swap")
                return real_replace(path, destination)

            with mock.patch.object(Path, "replace", autospec=True, side_effect=fail_second_swap):
                with self.assertRaisesRegex(OSError, "second swap"):
                    MODULE.rollback(project)

            MODULE.recover_transaction(project)
            self.assertEqual("2" * 40, MODULE.status(project)["commit"])
            self.assertTrue((project / ".chaos-engine.backup").exists())

    def test_uninstall_is_absent_noop_and_removes_recovery_after_success(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.uninstall(project)
            installed = MODULE.install(project, SOURCE, TEST_COMMIT)
            before = tree_digest(installed)

            MODULE.uninstall(project)

            self.assertFalse(installed.exists())
            self.assertFalse(project.joinpath(".chaos-engine.backup").exists())
            self.assertTrue(before)

    def test_failed_third_update_preserves_the_existing_rollback_point(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            source = copy_source(root / "source")
            MODULE.install(project, source, TEST_COMMIT)
            _harness_tree(source).joinpath("profiles/README.md").write_text("v2\n", encoding="utf-8")
            MODULE.install(project, source, "2" * 40)
            rollback_before = tree_digest(project / ".chaos-engine.backup")
            _harness_tree(source).joinpath("profiles/README.md").write_text("v3\n", encoding="utf-8")

            with mock.patch.object(MODULE, "publish_staged_tree", side_effect=OSError("injected")):
                with self.assertRaisesRegex(OSError, "injected"):
                    MODULE.install(project, source, "3" * 40)

            self.assertEqual("2" * 40, MODULE.status(project)["commit"])
            self.assertEqual(rollback_before, tree_digest(project / ".chaos-engine.backup"))

    def test_partial_obsolete_backup_cleanup_does_not_brick_recovery(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            source = copy_source(root / "source")
            MODULE.install(project, source, TEST_COMMIT)
            _harness_tree(source).joinpath("profiles/README.md").write_text("v2\n", encoding="utf-8")
            MODULE.install(project, source, "2" * 40)
            _harness_tree(source).joinpath("profiles/README.md").write_text("v3\n", encoding="utf-8")
            real_rmtree = MODULE.shutil.rmtree

            def fail_obsolete(path, *args, **kwargs):
                if Path(path).name == ".chaos-engine.backup.old":
                    raise OSError("obsolete cleanup")
                return real_rmtree(path, *args, **kwargs)

            with mock.patch.object(MODULE.shutil, "rmtree", side_effect=fail_obsolete):
                with self.assertRaisesRegex(OSError, "obsolete cleanup"):
                    MODULE.install(project, source, "3" * 40)

            MODULE.recover_transaction(project)
            self.assertEqual("3" * 40, MODULE.status(project)["commit"])
            MODULE.rollback(project)
            self.assertEqual("2" * 40, MODULE.status(project)["commit"])

    def test_update_rejects_obsolete_backup_collision_before_publish(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            source = copy_source(root / "source")
            MODULE.install(project, source, TEST_COMMIT)
            _harness_tree(source).joinpath("profiles/README.md").write_text("v2\n", encoding="utf-8")
            MODULE.install(project, source, "2" * 40)
            collision = project / ".chaos-engine.backup.old"
            collision.mkdir()
            collision.joinpath("mine.txt").write_text("mine\n", encoding="utf-8")
            before = tree_digest(project / ".chaos-engine")

            with self.assertRaisesRegex(ValueError, "collision"):
                MODULE.install(project, source, "3" * 40)

            self.assertEqual(before, tree_digest(project / ".chaos-engine"))
            self.assertFalse(project.joinpath(".chaos-engine.transaction.json").exists())

    def test_scratch_collision_fails_before_journal_mutation(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            source = copy_source(Path(temporary) / "source")
            MODULE.install(project, source, TEST_COMMIT)
            _harness_tree(source).joinpath("profiles/README.md").write_text("updated\n", encoding="utf-8")
            MODULE.install(project, source, "2" * 40)
            collision = project / ".chaos-engine-rollback"
            collision.mkdir()
            collision.joinpath("user.txt").write_text("mine\n", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "collision"):
                MODULE.rollback(project)

            self.assertFalse(project.joinpath(".chaos-engine.transaction.json").exists())
            self.assertEqual("mine\n", collision.joinpath("user.txt").read_text(encoding="utf-8"))

    def test_control_and_payload_symlinks_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            external = root / "external.txt"
            external.write_text("outside\n", encoding="utf-8")
            lock = project / ".chaos-engine.lock"
            try:
                lock.symlink_to(external)
            except OSError as error:
                self.skipTest(f"symlinks unavailable: {error}")
            with self.assertRaisesRegex(ValueError, "link or reparse"):
                MODULE.install(project, SOURCE, TEST_COMMIT)
            self.assertEqual("outside\n", external.read_text(encoding="utf-8"))
            lock.unlink()
            installed = MODULE.install(project, SOURCE, TEST_COMMIT)
            victim = installed / "profiles/README.md"
            victim.unlink()
            victim.symlink_to(external)
            with self.assertRaisesRegex(ValueError, "link or reparse"):
                MODULE.status(project)

    def test_unowned_regular_lock_file_is_rejected_without_mutation(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            lock = project / ".chaos-engine.lock"
            lock.write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "lock collision"):
                MODULE.install(project, SOURCE, TEST_COMMIT)
            self.assertEqual(b"", lock.read_bytes())

    def test_status_reports_an_outstanding_transaction(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install(project, SOURCE, TEST_COMMIT)
            MODULE.write_journal(project, "update", "2" * 40)
            self.assertEqual("recovery-required", MODULE.status(project)["status"])

    def test_failed_uninstall_restore_keeps_archive_for_later_recovery(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install(project, SOURCE, TEST_COMMIT)
            real_rmtree = MODULE.shutil.rmtree

            def partial_delete(path, *args, **kwargs):
                if Path(path).name == ".chaos-engine-uninstall-current":
                    victim = Path(path) / "profiles/README.md"
                    victim.unlink(missing_ok=True)
                    raise OSError("partial delete")
                return real_rmtree(path, *args, **kwargs)

            with mock.patch.object(MODULE.shutil, "rmtree", side_effect=partial_delete), mock.patch.object(MODULE, "restore_archive", side_effect=OSError("restore failed")):
                with self.assertRaisesRegex(OSError, "restore failed"):
                    MODULE.uninstall(project)

            self.assertTrue(project.joinpath(".chaos-engine-uninstall-recovery.zip").exists())
            MODULE.recover_transaction(project)
            self.assertEqual(TEST_COMMIT, MODULE.status(project)["commit"])

    def test_partial_archive_creation_recovers_from_verified_removed_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            MODULE.install(project, SOURCE, TEST_COMMIT)
            with mock.patch.object(MODULE.zipfile.ZipFile, "write", side_effect=OSError("zip failed")):
                with self.assertRaisesRegex(OSError, "zip failed"):
                    MODULE.uninstall(project)
            MODULE.recover_transaction(project)
            self.assertEqual(TEST_COMMIT, MODULE.status(project)["commit"])
            self.assertFalse(project.joinpath(".chaos-engine-uninstall-recovery.zip").exists())

    def test_uninstall_archive_survives_obsolete_backup_cleanup_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "consumer"
            project.mkdir()
            source = copy_source(root / "source")
            MODULE.install(project, source, TEST_COMMIT)
            _harness_tree(source).joinpath("profiles/README.md").write_text("v2\n", encoding="utf-8")
            MODULE.install(project, source, "2" * 40)
            real_rmtree = MODULE.shutil.rmtree

            def fail_old(path, *args, **kwargs):
                if Path(path).name == ".chaos-engine-uninstall-old-backup":
                    raise OSError("old cleanup")
                return real_rmtree(path, *args, **kwargs)

            with mock.patch.object(MODULE.shutil, "rmtree", side_effect=fail_old):
                with self.assertRaisesRegex(OSError, "old cleanup"):
                    MODULE.uninstall(project)
            self.assertTrue(project.joinpath(".chaos-engine-uninstall-recovery.zip").exists())
            MODULE.recover_transaction(project)
            self.assertEqual("2" * 40, MODULE.status(project)["commit"])
            self.assertFalse(project.joinpath(".chaos-engine-uninstall-old-backup").exists())
            MODULE.uninstall(project)
            self.assertFalse(project.joinpath(".chaos-engine").exists())

    def test_uninstall_archive_collision_fails_before_tree_mutation(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            installed = MODULE.install(project, SOURCE, TEST_COMMIT)
            before = tree_digest(installed)
            collision = project / ".chaos-engine-uninstall-recovery.zip"
            collision.write_text("mine\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "collision"):
                MODULE.uninstall(project)
            self.assertEqual(before, tree_digest(installed))
            self.assertEqual("mine\n", collision.read_text(encoding="utf-8"))

    def test_uninstall_archive_scratch_collision_fails_before_tree_mutation(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            installed = MODULE.install(project, SOURCE, TEST_COMMIT)
            before = tree_digest(installed)
            collision = project / ".chaos-engine-uninstall-recovery.zip.tmp"
            collision.write_text("mine\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "collision"):
                MODULE.uninstall(project)
            self.assertEqual(before, tree_digest(installed))
            self.assertFalse(project.joinpath(".chaos-engine.transaction.json").exists())
            self.assertFalse(project.joinpath(".chaos-engine-uninstall-current").exists())
            self.assertEqual("mine\n", collision.read_text(encoding="utf-8"))

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_installer_tests_are_reached_by_pull_request_gate.


def _plant_nested_install(root: Path) -> None:
    """Leave the project-level artifacts an install run inside ``root`` writes."""
    (root / ".chaos-engine/skills/chaos-engine").mkdir(parents=True)
    (root / ".chaos-engine/identity.md").write_text("stale identity\n", encoding="utf-8")
    (root / ".chaos-engine/skills/chaos-engine/SKILL.md").write_text("stale\n", encoding="utf-8")
    (root / ".chaos-engine/manifest.json").write_text("{}\n", encoding="utf-8")
    (root / ".claude").mkdir()
    (root / ".claude/settings.json").write_text("{}\n", encoding="utf-8")
    (root / ".chaos-engine-state").mkdir()
    (root / ".chaos-engine-state/install-trace.json").write_text("{}\n", encoding="utf-8")
    (root / ".chaos-engine-hosts.json").write_text("{}\n", encoding="utf-8")


class NestedOverlayTree6225Test(unittest.TestCase):
    """#6225: no nested .chaos-engine/.chaos-engine; repair clears it; digest == doctor."""

    def test_source_files_skip_install_artifacts_left_inside_the_source_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = copy_source(Path(temporary) / "source")
            _plant_nested_install(source)
            packaged = [path.relative_to(source) for path in MODULE.source_files(source)]
            leaked = sorted(relative.as_posix() for relative in packaged if relative.parts[0].startswith("."))
            self.assertEqual([], leaked)

    def test_repository_selected_addon_may_name_the_owner(self):
        """A SHAFT checkout's repository add-on may name the owner; portable may not."""
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "source"
            patterns = shutil.ignore_patterns("__pycache__", "*.pyc")

            def ignored(directory, names):
                skipped = set(patterns(directory, names))
                if Path(directory).resolve() == SOURCE.resolve():
                    skipped |= {".git", "tests", ".chaos-engine-state", "graphify-out", ".agents", ".grok"} & set(names)
                    skipped.update(name for name in names if name.startswith("tmp"))
                return skipped

            source = Path(shutil.copytree(SOURCE, destination, ignore=ignored))
            relative = Path("addons/shaft-core-developers/ce-pack/references/self-improve-master-plan.md")
            addon = source / relative
            addon.parent.mkdir(parents=True, exist_ok=True)
            addon.write_text("Owner: Mohab Mohie\n", encoding="utf-8")
            (source / "addons/shaft-core-developers/addon.json").write_text(
                json.dumps({"schemaVersion": 1, "kind": "addon", "name": "shaft-core-developers", "description": "Repository facts for this checkout.", "useWhen": "changing this repository", "requires": [], "distribution": "repository", })
                + "\n",
                encoding="utf-8",
            )
            selected = ("shaft-core-developers",)
            packaged = {path.relative_to(source).as_posix() for path in MODULE.source_files(source, "repository", selected)}
            self.assertIn(relative.as_posix(), packaged)
            probe_dir = source / "references"
            if not probe_dir.is_dir():
                probe_dir = source / "harness" / "references"
            probe = probe_dir / "identity-probe.md"
            probe.write_text("mohab\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "identity-probe.md"):
                MODULE.source_files(source, "repository", selected)
            probe.unlink()
            with self.assertRaisesRegex(ValueError, "self-improve-master-plan.md"):
                MODULE.source_files(source, "portable", selected)

    def test_install_stays_in_the_given_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = (Path(temporary) / "consumer").resolve()
            overlay = parent / ".chaos-engine"
            overlay.mkdir(parents=True)
            self.assertEqual(overlay, MODULE.lift_consumer_project(overlay))
            with self.assertRaisesRegex(ValueError, "refusing to install inside"):
                MODULE.install(overlay, SOURCE, TEST_COMMIT)
            self.assertFalse((overlay / ".chaos-engine").exists())
            portable = (Path(temporary) / "portable-copy").resolve()
            skill = portable / "skills" / "chaos-engine"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("router\n", encoding="utf-8")
            self.assertEqual(portable, MODULE.lift_consumer_project(portable))
            MODULE.reject_nested_project(portable)
            prepared, _source, _record = MODULE._prepare_install_inputs(portable, SOURCE, TEST_COMMIT, None)
            self.assertEqual(portable, prepared)
            self.assertFalse((portable.parent / ".chaos-engine").exists())
            consumer = (Path(temporary) / "plain-consumer").resolve()
            consumer.mkdir()
            self.assertEqual(consumer, MODULE.lift_consumer_project(consumer))

    def _polluted_install(self, temporary: str) -> Path:
        project = Path(temporary) / "consumer"
        project.mkdir()
        target = MODULE.install(project, SOURCE, TEST_COMMIT)
        _plant_nested_install(target)
        manifest = json.loads((target / MODULE.MANIFEST_NAME).read_text(encoding="utf-8"))
        manifest["files"] = MODULE.installed_payload(target)
        (target / MODULE.MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")
        MODULE.verify_install(target)
        return project

    def test_repair_core_removes_the_nested_overlay_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self._polluted_install(temporary)
            target = project / ".chaos-engine"
            result = REAL_REPAIR_COMPONENT(project, "core")
            self.assertEqual("removed-nested-overlay", result["action"])
            self.assertIn(".chaos-engine", result["removed"])
            self.assertFalse((target / ".chaos-engine").exists())
            self.assertFalse((target / ".claude").exists())
            self.assertFalse((target / ".chaos-engine-state").exists())
            MODULE.verify_install(target)
            again = REAL_REPAIR_COMPONENT(project, "core")
            self.assertEqual("verified", again["action"])

    def test_reinstall_at_the_same_commit_heals_a_polluted_overlay(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self._polluted_install(temporary)
            target = MODULE.install(project, SOURCE, TEST_COMMIT)
            self.assertFalse((target / ".chaos-engine").exists())
            self.assertFalse((target / ".chaos-engine-hosts.json").exists())
            MODULE.verify_install(target)

    def test_status_digest_carries_the_doctor_policy_overlay_row(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for tree in (root / "chaos-engine", root / ".chaos-engine"):
                (tree / "skills/chaos-engine").mkdir(parents=True)
                (tree / "identity.md").write_text("identity\n", encoding="utf-8")
                (tree / "skills/chaos-engine/SKILL.md").write_text("router\n", encoding="utf-8")
            nested = root / ".chaos-engine/.chaos-engine/skills/chaos-engine"
            nested.mkdir(parents=True)
            (nested / "SKILL.md").write_text("old router\n", encoding="utf-8")
            healthy = {"status": "healthy", "components": {"core": {"status": "healthy"}}}
            with (
                mock.patch.object(MODULE, "status_with_dependencies", return_value=healthy),
                mock.patch.object(MODULE, "load_installed_controller", side_effect=OSError),
                mock.patch.object(MODULE, "validate_diagnostic_json", side_effect=lambda d: d),
            ):
                status = MODULE.status_json(root)
            self.assertEqual("recovery-required", status["status"])
            row = status["components"]["policy-overlay"]
            self.assertIn("skills/chaos-engine/SKILL.md", row["nestedDrift"])
            self.assertIn("repair --project . --component policy-overlay", row["fixNext"])


class ReceiptShimWiring6230Test(unittest.TestCase):
    """#6230: the installer wires the Cursor/OpenCode receipt shims it detects."""

    def project(self, temporary: str) -> Path:
        project = Path(temporary) / "consumer"
        project.mkdir()
        return project

    def test_detection_uses_project_markers_or_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.project(temporary)
            self.assertEqual((), MODULE.receipt_shim_hosts(project, which=lambda _name: None))
            (project / ".cursor").mkdir()
            self.assertEqual(("cursor",), MODULE.receipt_shim_hosts(project, which=lambda _name: None))
            on_path = {"opencode": "/bin/opencode"}
            self.assertEqual(("cursor", "opencode"), MODULE.receipt_shim_hosts(project, which=on_path.get))

    def test_wire_then_unwire_keeps_foreign_hooks(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.project(temporary)
            hooks = project / ".cursor/hooks.json"
            hooks.parent.mkdir()
            foreign = {"command": "./format.sh"}
            hooks.write_text(json.dumps({"version": 1, "hooks": {"afterFileEdit": [foreign]}}), encoding="utf-8")
            (project / "opencode.json").write_text("{}", encoding="utf-8")
            wired = MODULE.wire_receipt_shims(project, which=lambda _name: None)
            self.assertEqual({"cursor": "wired", "opencode": "wired", "antigravity": "wired"}, wired, )
            config = json.loads(hooks.read_text(encoding="utf-8"))
            self.assertIn("hooks/launch.py", config["hooks"]["preToolUse"][0]["command"])
            self.assertIn("afterFileEdit", config["hooks"])
            plugin = project / ".opencode/plugins/chaos-engine/index.js"
            plugin_text = plugin.read_text(encoding="utf-8")
            self.assertIn("Plugin.define", plugin_text)
            self.assertIn('ctx.tool.hook("execute.before"', plugin_text)
            self.assertNotIn("tool.execute.before", plugin_text)
            self.assertFalse((project / ".opencode/plugins/chaos-engine-receipt.js").exists())
            MODULE.unwire_receipt_shims(project)
            self.assertEqual({"version": 1, "hooks": {"afterFileEdit": [foreign]}}, json.loads(hooks.read_text(encoding="utf-8")), )
            self.assertFalse(plugin.exists())

    def test_unwire_deletes_a_hooks_file_only_the_shim_owned(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.project(temporary)
            (project / ".cursor").mkdir()
            MODULE.wire_receipt_shims(project, which=lambda _name: None)
            self.assertTrue((project / ".cursor/hooks.json").is_file())
            MODULE.unwire_receipt_shims(project)
            self.assertFalse((project / ".cursor/hooks.json").exists())
            self.assertTrue((project / ".cursor").is_dir())

    def test_install_wires_detected_hosts_and_uninstall_removes_them(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.project(temporary)
            (project / ".cursor").mkdir()
            specification = json.loads((manifest_path(SOURCE, "dependencies.json")).read_text(encoding="utf-8"))
            controller = SimpleNamespace(
                load_specification=lambda _path: specification,
                install_account_dependencies=mock.Mock(
                    return_value={"schemaVersion": 2, "components": {}, "commands": {"memory-mcp": "/user/bin/memory-mcp", "mempalace-mcp": "/user/bin/mempalace-mcp", "node": "/user/bin/node", "python3": "/user/bin/python3.14", }, }
                ),
            )
            with (mock.patch.object(MODULE, "load_dependency_controller", return_value=controller), mock.patch.object(MODULE.shutil, "which", return_value=None), ):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, with_maven_tools=False)
            config = json.loads((project / ".cursor/hooks.json").read_text(encoding="utf-8"))
            self.assertIn("hooks/launch.py", config["hooks"]["preToolUse"][0]["command"])
            self.assertTrue((project / ".opencode/plugins/chaos-engine/index.js").is_file())
            self.assertFalse((project / ".opencode/plugins/chaos-engine-receipt.js").exists())
            self.assertTrue((project / ".agents/hooks.json").is_file())
            MODULE.unwire_receipt_shims(project)
            self.assertFalse((project / ".cursor/hooks.json").exists())

    def test_codex_completion_keeps_receipt_owned_antigravity_hooks(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = self.project(temporary)
            specification = json.loads((manifest_path(SOURCE, "dependencies.json")).read_text(encoding="utf-8"))
            controller = SimpleNamespace(
                load_specification=lambda _path: specification,
                install_account_dependencies=mock.Mock(
                    return_value={"schemaVersion": 2, "components": {}, "commands": {"memory-mcp": "/user/bin/memory-mcp", "mempalace-mcp": "/user/bin/mempalace-mcp", "node": "/user/bin/node", "python3": "/user/bin/python3.14", }, }
                ),
            )
            with (mock.patch.object(MODULE, "load_dependency_controller", return_value=controller), mock.patch.object(MODULE.shutil, "which", return_value=None), ):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, with_maven_tools=False)
            MODULE.reconcile_locked_host_completion(project, ("codex",))
            hosts = MODULE.load_source_controller("hosts")
            receipt, _raw = hosts.read_receipt(project)
            wanted = hosts.decode_images(receipt["after"], nullable=True)[".agents/hooks.json"]
            hooks = project / ".agents/hooks.json"
            self.assertTrue(hooks.is_file())
            self.assertEqual(wanted, hooks.read_bytes())
            self.assertFalse((project / ".cursor/hooks.json").exists())
            self.assertEqual(("codex",), MODULE.read_completion_targets(project))

    def test_origin_overlay_ignores_the_generated_shim_files(self):
        hosts = MODULE.load_source_controller("hosts")
        for pattern in (".cursor/hooks.json", ".opencode/plugins/chaos-engine/index.js"):
            self.assertIn(pattern, hosts.ORIGIN_OVERLAY_PATTERNS)

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_checked_in_ignore_files_match_the_generators.


class StaleGraphRefreshOnInstall6234Test(unittest.TestCase):
    """#6234: an update + reinstall refreshes a stale shared graph instead of leaving 17/18."""

    def stores(self, row):
        calls = []
        return calls, {"graphify_doctor_row": lambda _project: row, "refresh": lambda project, **kwargs: calls.append(kwargs), }

    def test_stale_graph_is_refreshed(self):
        # Degraded → force refresh (if_stale=False). When the row heals, report refreshed
        # without the auto-repair path (that path is covered by the 2026.10.31.1 suite).
        calls = []
        rows = iter(({"status": "degraded", "detail": "stale"}, {"status": "healthy", "detail": "ok"}, ))
        stores = {"graphify_doctor_row": lambda _project: next(rows), "refresh": lambda project, **kwargs: calls.append(kwargs), }
        self.assertEqual("refreshed", MODULE.refresh_stale_graph(Path("."), stores=stores))
        self.assertEqual([{"if_stale": False, "components": frozenset({"graphify"})}], calls, )

    def test_fresh_or_absent_graph_is_left_alone(self):
        for row, expected in (({"status": "healthy"}, "current"), (None, "absent")):
            with self.subTest(expected=expected):
                calls, stores = self.stores(row)
                self.assertEqual(expected, MODULE.refresh_stale_graph(Path("."), stores=stores))
                self.assertEqual([], calls)

    def test_refresh_failure_never_fails_the_install(self):
        def boom(_project, **_kwargs):
            raise RuntimeError("graphify unavailable")

        stores = {"graphify_doctor_row": lambda _p: {"status": "degraded"}, "refresh": boom}
        self.assertTrue(MODULE.refresh_stale_graph(Path("."), stores=stores).startswith("skipped"))

    def test_install_refreshes_a_stale_graph_after_wiring(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "consumer"
            project.mkdir()
            specification = json.loads((manifest_path(SOURCE, "dependencies.json")).read_text(encoding="utf-8"))
            controller = SimpleNamespace(
                load_specification=lambda _path: specification,
                install_account_dependencies=mock.Mock(
                    return_value={"schemaVersion": 2, "components": {}, "commands": {"memory-mcp": "/user/bin/memory-mcp", "mempalace-mcp": "/user/bin/mempalace-mcp", "node": "/user/bin/node", "python3": "/user/bin/python3.14", }, }
                ),
            )
            order = []
            with (
                mock.patch.object(MODULE, "load_dependency_controller", return_value=controller),
                mock.patch.object(MODULE.shutil, "which", return_value=None),
                mock.patch.object(MODULE, "_running_under_tests", return_value=False),
                mock.patch.object(MODULE, "wire_receipt_shims", side_effect=lambda *_a, **_k: order.append("shims")),
                mock.patch.object(MODULE, "refresh_stale_graph", side_effect=lambda p: order.append(("graph", p))),
            ):
                MODULE.install_with_dependencies(project, SOURCE, TEST_COMMIT, with_maven_tools=False)
            self.assertEqual("shims", order[0])
            self.assertEqual("graph", order[1][0])
            self.assertTrue(MODULE.same_consumer_location(project, order[1][1]))

    def test_consumer_location_accepts_ci_path_aliases(self):
        # Run 36557240639: resolve() rewrote the temp dir on windows-2025 and macos-15.
        windows_short = r"C:\Users\RUNNER~1\AppData\Local\Temp\tmp7qwco8q8\consumer"
        windows_long = r"C:\Users\runneradmin\AppData\Local\Temp\tmp7qwco8q8\consumer"
        mac_alias = "/var/folders/nj/vtw8zd2j31d1gdrtntc5y4600000gn/T/tmp/consumer"
        mac_resolved = "/private/var/folders/nj/vtw8zd2j31d1gdrtntc5y4600000gn/T/tmp/consumer"
        self.assertTrue(MODULE.same_consumer_location(windows_short, windows_long))
        self.assertTrue(MODULE.same_consumer_location(mac_alias, mac_resolved))
        self.assertFalse(MODULE.same_consumer_location(windows_short, r"C:\Users\RUNNER~1\AppData\Local\Temp\tmpOTHER\consumer", ))
        self.assertFalse(MODULE.same_consumer_location(mac_alias, "/private/var/folders/nj/vtw8zd2j31d1gdrtntc5y4600000gn/T/other/consumer", ))
        self.assertFalse(MODULE.same_consumer_location(windows_long, r"C:\Users\someoneelse\AppData\Local\Temp\tmp7qwco8q8\consumer", ))

class GrokBotRulesTest(unittest.TestCase):
    def test_grok_bot_doctor_row_is_not_hook_health(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            target = project / ".chaos-engine"
            target.mkdir()
            MODULE.record_completion_targets(project, ("grok-bot",))
            components: dict = {"hooks": {"status": "healthy"}}
            MODULE._apply_completion_hook_health(project, target, components)
        hooks = components["hooks"]
        self.assertNotEqual("healthy", hooks["status"])
        row = hooks["instructionOnly"][0]
        self.assertEqual("grok-bot", row["host"])
        self.assertEqual("instruction-plus-custom-rules", row["enforcement"])
        self.assertEqual("blocking: unverifiable", row["customRules"])
        self.assertIs(False, row["claimsHookHealth"])
        self.assertIs(False, row["claimsRulesInstalled"])
        detail = str(hooks["detail"])
        self.assertIn("instruction-plus-custom-rules", detail)
        self.assertIn("blocking: unverifiable", detail)
        self.assertIn("does not report hook health", detail)
        self.assertNotIn("rules are installed", detail)
        self.assertNotIn("hooks are healthy", detail)
        openbot_rows = MODULE._instruction_only_rows(("openbot",))
        self.assertNotIn("enforcement", openbot_rows[0])

    def test_grok_bot_private_skill_is_written_once(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            project = home / "project"
            project.mkdir()
            env = {"GROK_HOME": str(home / "grok-home")}
            with mock.patch.dict(os.environ, env, clear=False):
                self.assertEqual("written", MODULE.write_grok_bot_private_skill())
                destination = home / "grok-home" / "bot" / "skills" / MODULE.GROK_BOT_PRIVATE_SKILL_NAME / "SKILL.md"
                body = destination.read_text(encoding="utf-8")
                self.assertIn("skills/chaos-engine/SKILL.md", body)
                self.assertIn("references/bot-entry.md", body)
                self.assertNotIn("Ask first", body)
                destination.write_text("owner copy\n", encoding="utf-8")
                self.assertEqual("present", MODULE.write_grok_bot_private_skill())
                self.assertEqual("owner copy\n", destination.read_text(encoding="utf-8"))
                other = home / "other"
                other.mkdir()
                with mock.patch.dict(os.environ, {"GROK_HOME": str(other)}, clear=False):
                    MODULE.apply_install_host_completion(project, ("cursor",))
                    self.assertFalse((other / "bot" / "skills").exists())
                    MODULE.apply_install_host_completion(project, ("grok-bot",))
                    written = other / "bot" / "skills" / MODULE.GROK_BOT_PRIVATE_SKILL_NAME / "SKILL.md"
                    self.assertTrue(written.is_file())




# --- Consolidated from test_issue_448_installer.py (#715) ---
import contextlib, inspect, io, socket, stat, urllib.request
import pytest
from runtime.installer_ux import corners, errors, preview, wizard

def _labeled_line(text: str, label: str) -> bool:
    needle = label.lower()
    for line in text.splitlines():
        stripped = line.strip().lower()
        if stripped.startswith(needle) or stripped.startswith(f"{needle}:"):
            return True
    return False


def _load_install_module():
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("ce_issue_458_repair_text", root / "install.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _emit_repair(module, result, *, json_mode: bool = False):
    args = SimpleNamespace(command="repair", json=json_mode)
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = module._emit_result(args, result)
    return code, stdout.getvalue(), stderr.getvalue()


def test_install_entry_point_refuses_a_linked_worktree(tmp_path, monkeypatch):
    module = _load_install_module()
    root = Path(__file__).resolve().parents[2]
    main_repo = tmp_path / "main"
    main_repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=main_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=main_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=main_repo, check=True, capture_output=True)
    (main_repo / "README.md").write_text("x", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=main_repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=main_repo, check=True, capture_output=True)
    linked = tmp_path / "linked"
    subprocess.run(["git", "worktree", "add", str(linked), "HEAD"], cwd=main_repo, check=True, capture_output=True)

    monkeypatch.setenv("CI", "1")
    monkeypatch.setenv("CHAOS_ENGINE_NO_INPUT", "1")
    monkeypatch.setenv("CHAOS_ENGINE_STORE_REFRESH", "0")

    def run(argv: list[str]):
        stdout, stderr = io.StringIO(), io.StringIO()
        patches = [mock.patch.object(module.sys, "argv", ["install.py", *argv]), mock.patch.object(module.sys, "stdout", stdout), mock.patch.object(module.sys, "stderr", stderr), ]
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            code = module.main()
        return code, stdout.getvalue(), stderr.getvalue()

    code, stdout, stderr = run(["install", "--project", str(linked), "--source", str(root), "--commit", "c004ac1b8bf3ba39bd752b22bfd57f5f402eae18", "--skip-tools", ])
    transcript = stdout + stderr
    assert code == 1
    assert "linked git worktree" in transcript


def test_roles_exact():
    assert wizard.ROLES == ("Developer", "Tester", "Product Owner", "Scrum Master", "Full-SDLC Team", )


def test_os_ci_true_and_one():
    assert wizard.os_ci({"CI": "true"}) is True
    assert wizard.os_ci({"CI": "1"}) is True
    assert wizard.os_ci({}) is False
    assert wizard.os_ci({"CI": ""}) is False
    assert wizard.os_ci({"CI": "false"}) is False


def test_prompt_skipped_yes_tty_and_environ_ci(monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    assert wizard.prompt_skipped(yes=True, ci=False, tty=True) is True
    assert wizard.prompt_skipped(yes=False, ci=False, tty=False) is True
    assert wizard.prompt_skipped(yes=False, ci=False, tty=True) is False

    monkeypatch.setenv("CI", "true")
    assert wizard.os_ci(os.environ) is True
    assert wizard.prompt_skipped(yes=False, ci=wizard.os_ci(dict(os.environ)), tty=True) is True


def test_run_wizard_question_count_when_skipped(monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("CI", "true")

    def _no_input(*_args, **_kwargs):
        raise AssertionError("wizard prompted despite skip")

    monkeypatch.setattr("builtins.input", _no_input)
    sig = inspect.signature(wizard.run_wizard)
    kwargs = {}
    for name in sig.parameters:
        if name in {"yes", "assume_yes"}:
            kwargs[name] = True
        elif name in {"ci", "noninteractive"}:
            kwargs[name] = True
        elif name in {"tty", "is_tty"}:
            kwargs[name] = False
        elif name in {"environ", "env"}:
            kwargs[name] = dict(os.environ)
    result = wizard.run_wizard(**kwargs)
    assert isinstance(result, wizard.WizardResult)
    assert isinstance(result.question_count, int)
    assert result.question_count == 0


def test_preview_merge_line_contains_merge_and_backup():
    backup = "/var/tmp/chaos-engine-backup"
    line = preview.diff_line("merge", "chaos-engine.yaml", backup=backup)
    rendered_line = str(line)
    assert "merge" in rendered_line.lower()
    assert backup in rendered_line
    rendered = preview.preview_diff([line])
    text = rendered if isinstance(rendered, str) else "\n".join(str(part) for part in rendered)
    assert "merge" in text.lower()
    assert backup in text


def test_format_failure_lines_and_traceback():
    try:
        raise RuntimeError("installer exploded")
    except RuntimeError as exc:
        quiet = errors.format_failure("CODE", what="Install failed", why="installer exploded", fix="Re-run the installer", verbose=False, error=exc, )
        loud = errors.format_failure("CODE", what="Install failed", why="installer exploded", fix="Re-run the installer", verbose=True, error=exc, )
    assert "[CODE]" in quiet
    assert _labeled_line(quiet, "what")
    assert _labeled_line(quiet, "why")
    assert _labeled_line(quiet, "fix")
    assert "Traceback" not in quiet
    assert "Traceback" in loud


def test_antivirus_retry_and_hint():
    assert corners.antivirus_retry_delays() == (0.1, 0.2, 0.4, 0.8, 1.6)
    hint = corners.antivirus_exclusion_hint()
    assert isinstance(hint, str) and hint.strip()


def test_windows_store_python_and_prefer_managed():
    store_fwd = "C:/Users/dev/AppData/Local/Microsoft/WindowsApps/python3.exe"
    store_back = r"C:\Users\dev\AppData\Local\Microsoft\WindowsApps\python3.exe"
    managed = "/usr/bin/python3"
    assert corners.is_windows_store_python(store_fwd) is True
    assert corners.is_windows_store_python(store_back) is True
    assert corners.is_windows_store_python(managed) is False
    chosen = corners.prefer_managed_python_over_store([store_back, managed])
    assert "WindowsApps" not in str(chosen).replace("/", "\\")
    assert "python3" in str(chosen)


def test_wsl_mnt_and_hints():
    assert corners.is_wsl_mnt_path("/mnt/c/repo") is True
    assert corners.is_wsl_mnt_path("/home/user/repo") is False
    cache_hint = corners.wsl_cache_path_hint("/mnt/c/repo")
    assert isinstance(cache_hint, str) and cache_hint.strip()
    long_paths = corners.long_paths_enabled_message()
    assert isinstance(long_paths, str) and long_paths.strip()
    musl = corners.musl_warning()
    assert isinstance(musl, str) and musl.strip()


def test_fallback_bin_dir_when_home_not_writable(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    home.chmod(stat.S_IREAD | stat.S_IEXEC)
    real_access = os.access

    def _access(path, mode, *, follow_symlinks=True, dir_fd=None, effective_ids=False):
        target = Path(path)
        if target == home and mode & os.W_OK:
            return False
        kwargs = {}
        if follow_symlinks is not None:
            kwargs["follow_symlinks"] = follow_symlinks
        if dir_fd is not None:
            kwargs["dir_fd"] = dir_fd
        if effective_ids:
            kwargs["effective_ids"] = effective_ids
        return real_access(path, mode, **kwargs)

    monkeypatch.setattr(os, "access", _access)
    try:
        sig = inspect.signature(corners.fallback_bin_dir)
        if any(name in sig.parameters for name in ("home", "home_dir", "path", "root")):
            result = corners.fallback_bin_dir(home)
        elif len(sig.parameters) >= 1:
            result = corners.fallback_bin_dir(home)
        else:
            monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
            result = corners.fallback_bin_dir()
    finally:
        home.chmod(stat.S_IRWXU)
    assert str(result).replace("\\", "/").endswith(".chaos-engine/bin")


def _symlink_refuser():
    names = ("refuse_escaped_symlink", "symlink_escapes_repo", "escaped_symlink", "refuse_symlink", "symlink_refused", "check_symlink_target", )
    for module in (corners, preview):
        for name in names:
            fn = getattr(module, name, None)
            if callable(fn):
                return fn
    pytest.fail("shipped symlink check missing; add corners.refuse_escaped_symlink")


def test_refuse_symlink_whose_target_escapes_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    inside = repo / "inside"
    inside.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    escaped = repo / "escaped"
    escaped.symlink_to(outside)
    stayed = repo / "stayed"
    stayed.symlink_to(inside)
    refuse = _symlink_refuser()
    assert refuse(repo, escaped) is True
    assert refuse(repo, stayed) is False


def test_install_entry_point_refuses_a_symlink_escaping_project(tmp_path, monkeypatch):
    module = _load_install_module()
    root = Path(__file__).resolve().parents[2]
    main_repo = tmp_path / "main"
    main_repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=main_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=main_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=main_repo, check=True, capture_output=True)
    (main_repo / "README.md").write_text("x", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=main_repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=main_repo, check=True, capture_output=True)
    project = tmp_path / "project"
    project.mkdir()
    escaped = project / "escaped"
    escaped.symlink_to("/outside")
    (project / "README.md").write_text("y", encoding="utf-8")

    monkeypatch.setenv("CI", "1")
    monkeypatch.setenv("CHAOS_ENGINE_NO_INPUT", "1")
    monkeypatch.setenv("CHAOS_ENGINE_STORE_REFRESH", "0")

    def run(argv: list[str]):
        stdout, stderr = io.StringIO(), io.StringIO()
        patches = [mock.patch.object(module.sys, "argv", ["install.py", *argv]), mock.patch.object(module.sys, "stdout", stdout), mock.patch.object(module.sys, "stderr", stderr), ]
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            code = module.main()
        return code, stdout.getvalue(), stderr.getvalue()

    code, stdout, stderr = run(["install", "--project", str(project), "--source", str(root), "--commit", "c004ac1b8bf3ba39bd752b22bfd57f5f402eae18", "--skip-tools", ])
    transcript = stdout + stderr
    assert code == 1
    assert "symlink escapes the project" in transcript


def test_install_dirty_git_tree_warning(tmp_path, monkeypatch):
    """Install warns about a dirty git tree and does not stash or clean."""
    module = _load_install_module()
    root = Path(__file__).resolve().parents[2]
    main_repo = tmp_path / "main"
    main_repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=main_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=main_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=main_repo, check=True, capture_output=True)
    (main_repo / "README.md").write_text("x", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=main_repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=main_repo, check=True, capture_output=True)
    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=str(project), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(project), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=str(project), check=True, capture_output=True)
    (project / "README.md").write_text("y", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=str(project), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(project), check=True, capture_output=True)
    # Make an unstaged change to README.md in the project
    (project / "README.md").write_text("z", encoding="utf-8")

    monkeypatch.setenv("CI", "1")
    monkeypatch.setenv("CHAOS_ENGINE_NO_INPUT", "1")
    monkeypatch.setenv("CHAOS_ENGINE_STORE_REFRESH", "0")

    def run(argv: list[str]):
        stdout, stderr = io.StringIO(), io.StringIO()
        patches = [mock.patch.object(module.sys, "argv", ["install.py", *argv]), mock.patch.object(module.sys, "stdout", stdout), mock.patch.object(module.sys, "stderr", stderr), ]
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            code = module.main()
        return code, stdout.getvalue(), stderr.getvalue()

    code, stdout, stderr = run(["install", "--project", str(project), "--source", str(root), "--commit", "c004ac1b8bf3ba39bd752b22bfd57f5f402eae18", "--skip-tools", ])
    transcript = stdout + stderr
    assert "dirty git tree" in transcript, f"Expected 'dirty git tree' in transcript, got: {transcript}"
    assert code == 1 or "dirty git tree" in transcript
    # README.md should still have the dirty bytes
    assert (project / "README.md").read_text(encoding="utf-8") == "z"
    # git status --porcelain should still show the change
    proc = subprocess.run(  # nosec B603 B607 - fixed git argv, no shell.
        ["git", "status", "--porcelain"],
        cwd=str(project),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.stdout.strip(), "Expected git status --porcelain to show unstaged change"
    # git stash list should be empty
    proc2 = subprocess.run(  # nosec B603 B607 - fixed git argv, no shell.
        ["git", "stash", "list"],
        cwd=str(project),
        capture_output=True,
        text=True,
        check=False,
    )
    assert "stash list is empty" in proc2.stderr or not proc2.stdout.strip(), f"Expected empty stash list, got: {proc2.stdout.strip()}"


def test_host_uninstall_restores_bytes_after_removal_stays_prepared(tmp_path, monkeypatch):
    """A second install's receipt must not rewrite phase removing before host finalize."""
    module = _load_install_module()
    project = tmp_path / "project"
    core = project / module.INSTALL_DIRECTORY
    core.mkdir(parents=True)
    hosts = project / ".chaos-engine-hosts.json"
    removing = b'{"phase":"removing"}\n'
    installed = b'{"phase":"installed"}\n'
    hosts.write_bytes(installed)
    state = project / ".chaos-engine-state"
    state.mkdir()
    receipt = state / "pre-install-bytes.json"
    receipt.write_text(json.dumps({"schemaVersion": 1, "created": [], "created_dirs": [], "changed": {".chaos-engine-hosts.json": base64.b64encode(installed).decode("ascii"), }, }) + "\n", encoding="utf-8", )
    seen: list[str] = []

    def prepare_uninstall(bound):
        seen.append("prepare")
        hosts.write_bytes(removing)

    def assert_host_removal_images(bound):
        seen.append("assert")
        if hosts.read_bytes() != removing:
            raise ValueError("ChaosEngine host removal is not prepared")

    def finalize_uninstall(bound, images_confirmed=False):
        seen.append("finalize")
        if hosts.read_bytes() != removing:
            raise ValueError("ChaosEngine host removal is not prepared")
        hosts.unlink()

    host = SimpleNamespace(
        RECEIPT_NAME=".chaos-engine-hosts.json",
        prepare_uninstall=prepare_uninstall,
        assert_host_removal_images=assert_host_removal_images,
        finalize_uninstall=finalize_uninstall,
        cancel_uninstall=lambda bound: seen.append("cancel"),
    )
    controller = SimpleNamespace(POINTER_NAME=".chaos-engine-generation", POINTER_REMOVING_NAME=".chaos-engine-generation.removing", load_specification=lambda path: {}, )

    def unavailable():
        raise ImportError

    monkeypatch.setattr(module, "read_account_rollback_journal", lambda bound: None)
    monkeypatch.setattr(module, "read_cross_rollback_journal", lambda bound: None)
    monkeypatch.setattr(module, "_receipt_shim_module", unavailable)
    monkeypatch.setattr(module, "_consumer_mode_module", unavailable)
    monkeypatch.setattr(module, "preserve_owned_edits", lambda bound: None)
    monkeypatch.setattr(module, "content_edits_allow_uninstall", lambda bound: True)
    monkeypatch.setattr(module, "installed_payload", lambda target: None)
    monkeypatch.setattr(module, "load_dependency_controller", lambda target: controller)
    monkeypatch.setattr(module, "load_installed_controller", lambda target, name: host)
    monkeypatch.setattr(module, "preflight_uninstall", lambda bound, allow_content_edits=False: None)
    monkeypatch.setattr(module, "_manifest_for_removal", lambda target, allow_content_edits=False: {"source": {"commit": "abc"}}, )

    module._uninstall_with_dependencies(project)

    assert seen == ["prepare", "assert", "finalize"]
    assert not hosts.exists()
    assert not receipt.exists()


def test_tty_install_reads_answers_previews_card_and_restores_bytes(tmp_path, monkeypatch):
    """Issue 452: a fresh TTY install reads three answers, previews, and is byte-reversible."""
    for process_ci in ("1", "true"):
        monkeypatch.setenv("CI", process_ci)
        direct = wizard.run_wizard(tty=True, detected=[], environ={}, input_stream=io.StringIO("grok\nProduct Owner\nshaft-engine-users\n"), output=io.StringIO(), )
        assert direct.question_count == 3
        assert direct.answers["hosts"]["selected"] == ["grok"]
        assert direct.answers["role"]["selected"] == "Product Owner"
        assert direct.answers["packs"]["selected"] == ["shaft-engine-users"]
    monkeypatch.delenv("CI", raising=False)

    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("ce_issue_452_installer", root / "install.py")
    assert spec is not None and spec.loader is not None
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)

    project = tmp_path / "project"
    project.mkdir()
    (project / "AGENTS.md").write_bytes(b"# Team rules\r\nkeep me\r\n")
    (project / "README.md").write_bytes(b"# Repo\nuser readme\n")
    (project / "src").mkdir()
    (project / "src" / "App.java").write_bytes(b"class App {}\n")

    def snapshot(folder: Path) -> dict[str, bytes]:
        return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}

    before = snapshot(project)

    class Tty(io.StringIO):
        encoding = "utf-8"

        def isatty(self) -> bool:
            return True

    def no_network(*_args, **_kwargs):
        raise AssertionError("the installer opened a socket")

    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("CHAOS_ENGINE_NO_INPUT", raising=False)
    monkeypatch.setenv("CHAOS_ENGINE_STORE_REFRESH", "0")
    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(urllib.request, "urlopen", no_network)

    real_install_with_dependencies = installer.install_with_dependencies

    def offline_install_with_dependencies(target, source, commit, **kwargs):
        kwargs["provisioner"] = lambda *_args, **_kwargs: None
        return real_install_with_dependencies(target, source, commit, **kwargs)

    monkeypatch.setattr(installer, "install_with_dependencies", offline_install_with_dependencies)
    monkeypatch.setattr(installer, "repair_component", lambda *_args, **_kwargs: {"status": "skipped", "component": "core"}, )

    answers = ("claude", "Tester", "design-skills")
    flags = [
        "install",
        "--project",
        str(project),
        "--source",
        str(root),
        "--commit",
        "c004ac1b8bf3ba39bd752b22bfd57f5f402eae18",
        "--skip-tools",
        "--without-memory",
        "--without-mempalace",
        "--without-graphify",
        "--without-ponytail",
        "--without-caveman",
        "--without-icm-architect",
    ]

    def run(argv: list[str], *, stdin: Tty | None = None, stderr: io.StringIO | None = None):
        stdout = io.StringIO()
        if stderr is None:
            stderr = io.StringIO()
        patches = [mock.patch.object(installer.sys, "argv", ["install.py", *argv]), mock.patch.object(installer.sys, "stdout", stdout), mock.patch.object(installer.sys, "stderr", stderr), ]
        if stdin is not None:
            patches.append(mock.patch.object(installer.sys, "stdin", stdin))
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            code = installer.main()
        return code, stdout.getvalue(), stderr.getvalue()

    dry_stdout, dry_stderr = "", ""
    code, dry_stdout, dry_stderr = run([*flags, "--dry-run"], stdin=Tty("\n".join(answers) + "\n"))
    assert code == 0
    dry_text = dry_stdout + dry_stderr
    assert [line for line in dry_text.splitlines() if line.startswith("Q: ")] == ["Q: Which hosts should ChaosEngine complete?", "Q: What is your role on this team?", "Q: Which optional packs should be installed?", ]
    for answer in answers:
        assert answer in dry_text
    assert "Dry-run: no files will be written." in dry_stderr
    assert "Planned mutations:" in dry_stderr
    assert ".chaos-engine/skills/chaos-engine/SKILL.md" in dry_stderr
    assert len([line for line in dry_stderr.splitlines() if line.startswith("  create ")]) > 3
    assert snapshot(project) == before, "dry-run wrote to the project"

    preview_snapshots: list[dict[str, bytes]] = []

    class PreviewStderr(io.StringIO):
        def write(self, text: str) -> int:
            if "Dry-run: no files will be written." in text and not preview_snapshots:
                preview_snapshots.append(snapshot(project))
            return super().write(text)

    live_stderr = PreviewStderr()
    code, stdout, stderr = run(flags, stdin=Tty("\n".join(answers) + "\n"), stderr=live_stderr)
    assert code == 0, stderr
    transcript = stdout + stderr
    assert [line for line in transcript.splitlines() if line.startswith("Q: ")][:3] == ["Q: Which hosts should ChaosEngine complete?", "Q: What is your role on this team?", "Q: Which optional packs should be installed?", ]
    assert preview_snapshots == [before], "planned diff was emitted after a project write"
    assert "Planned mutations:" in stderr
    assert "Next 60 seconds (Claude Code)" in stderr
    assert "Activate:" in stderr
    assert "Run a quick ChaosEngine health check and summarize this repo's architecture" in stderr
    for command in ("doctor --project", "upgrade --project", "uninstall --project"):
        assert command in stderr
    assert '"status":"installed"' in stdout

    healthy = {
        "schemaVersion": 2,
        "identity": installer.CANONICAL_IDENTITY,
        "kind": "doctor",
        "status": "healthy",
        "commit": "c004ac1b8bf3ba39bd752b22bfd57f5f402eae18",
        "distribution": "portable",
        "policySha256": "0" * 64,
        "kernel": {"status": "healthy"},
        "hosts": {"status": "healthy"},
        "dependencies": {"status": "healthy"},
        "components": {"core": {"status": "healthy", "taskImpact": "required"}},
        "clients": {},
    }
    with mock.patch.object(installer, "status_json", return_value=healthy):
        code, doctor_stdout, doctor_stderr = run(["doctor", "--project", str(project)])
    assert code == 0, doctor_stderr
    assert "ChaosEngine doctor: healthy" in doctor_stdout

    code, uninstall_stdout, uninstall_stderr = run(["uninstall", "--project", str(project)])
    assert code == 0, uninstall_stderr
    assert snapshot(project) == before, "uninstall left or removed files"
    assert not (project / ".chaos-engine").exists()


def test_repair_text_printer_prints_reason_and_exits_non_zero_for_skipped():
    module = _load_install_module()
    result = {"status": "skipped", "component": "mempalace", "action": "config-write", "reason": "config-write-failed: OSError", }
    code, stdout, stderr = _emit_repair(module, result)
    assert code == 1
    assert "ChaosEngine repair: skipped" in stdout
    assert "reason: config-write-failed: OSError" in stderr


def test_repair_text_printer_exits_non_zero_for_blocked_without_inventing_a_reason():
    module = _load_install_module()
    code, stdout, stderr_text = _emit_repair(module, {"status": "blocked", "component": "core"})
    assert code == 1
    assert "ChaosEngine repair: blocked" in stdout
    assert stderr_text == ""


def test_repair_text_printer_repaired_exits_zero_without_a_reason():
    module = _load_install_module()
    result = {"status": "repaired", "component": "core", "action": "restored-tool.py"}
    code, stdout, stderr_text = _emit_repair(module, result)
    assert code == 0
    assert "ChaosEngine repair: repaired" in stdout
    assert "reason" not in stderr_text


def test_install_python_probe_skips_windows_store_python3(tmp_path):
    root = Path(__file__).resolve().parents[2]
    stub_dir = tmp_path / "bin"
    stub_dir.mkdir()
    (stub_dir / "python3").write_text('#!/usr/bin/env sh\necho "Windows Store"\nexit 0\n', encoding="utf-8")
    (stub_dir / "python").write_text('#!/usr/bin/env sh\necho "CEPY"\nexit 0\n', encoding="utf-8")
    os.chmod(stub_dir / "python3", 0o755)
    os.chmod(stub_dir / "python", 0o755)

    env = {"PATH": f"{stub_dir}{os.pathsep}{os.environ.get('PATH', '')}", "CHAOS_ENGINE_PYTHON_PROBE_ONLY": "1"}
    result = subprocess.run(["sh", str(root / "install.sh")], env=env, capture_output=True, text=True, cwd=root, check=False, )
    stdout = result.stdout.strip()
    assert stdout == "python", f"Expected 'python', got '{stdout}' stderr={result.stderr}"


if __name__ == "__main__":
    unittest.main()
