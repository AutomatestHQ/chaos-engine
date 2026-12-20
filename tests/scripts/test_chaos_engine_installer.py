"""Transactional standalone ChaosEngine installer tests (#4793)."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess  # nosec B404 - tests run the fixed local installer only.
import sys
import unittest
import unittest.mock as mock
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import evals_experiments_root, install_doc, installer_entry, manifest_path, runtime_root  # noqa: E402
from tests.scripts.ce_installed_fixture import load_unregistered  # noqa: E402
from tests.support.io_helpers import _TD, _TDP, _mk, _rt, _wt  # noqa: E402
INSTALLER = installer_entry(ROOT, "install.py")
SOURCE = ROOT
C1, C2, C3 = "1" * 40, "2" * 40, "3" * 40
TEST_COMMIT = C1
_CE = ".chaos-engine"
_BK = ".chaos-engine.backup"
_BKN = ".chaos-engine.backup.next"
_TX = ".chaos-engine.transaction.json"
_DEP_J = ".chaos-engine-dependencies.json"
_HST_J = ".chaos-engine-hosts.json"
_MAN_J = ".chaos-engine/manifest.json"
_PAL = ".chaos-engine-state/mempalace"
_ACT_DIR = ".chaos-engine-account-rollback"
_RT_DIR = ".chaos-engine-runtime"
_SK = ".agents/skills/chaos-engine/SKILL.md"
_FAKE_CMDS = {"memory-mcp": "/user/bin/memory-mcp", "mempalace-mcp": "/user/bin/mempalace-mcp", "node": "/user/bin/node", "python3": "/user/bin/python3.14"}
_HOST_UPD_OLD = "Load the canonical installed ChaosEngine before every task."
_HOST_UPD_NEW = "UPDATED host generation."
_MVN_SPEC = {"dependencies": {"maven-tools-mcp": {"stableChannel": "https://example.invalid"}}}
_CLI_ENV = {"CI": "1", "CHAOS_ENGINE_NO_INPUT": "1", "CHAOS_ENGINE_STORE_REFRESH": "0"}
_CRASH_SCRIPT = """
import importlib.util, json, os, sys
from pathlib import Path
installer_path, source, project, commit, write_palace = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], sys.argv[5] == "1"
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
        if not (target / ".chaos-engine-account-rollback/journal.json").is_file():
            os._exit(87)
        target.joinpath(".chaos-engine-dependencies.json").write_text(json.dumps({"schemaVersion": 2, "scope": "user", "components": {}, "commands": {}}), encoding="utf-8")
        if write_palace:
            palace = target / ".chaos-engine-state/mempalace"
            palace.mkdir(parents=True, exist_ok=True)
            palace.joinpath("sqlite_exact.sqlite3").write_bytes(b"candidate")
        os._exit(86)
module.load_dependency_controller = lambda root: Controller(original(root))
module.install_with_dependencies(project, source, commit)
"""

MODULE = load_unregistered("chaos_engine_installer", INSTALLER)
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
    return load_unregistered("chaos_engine_test_dependency", path)


def _consumer(tmp: str) -> Path:
    p = Path(tmp) / 'consumer'
    p.mkdir()
    return p


class _TmpConsumer:
    def __init__(self):
        self._t = _TD()
    def __enter__(self) -> Path:
        root = self._t.__enter__()
        try:
            return _consumer(root)
        except BaseException:
            self._t.__exit__(*sys.exc_info())
            raise
    def __exit__(self, *exc):
        return self._t.__exit__(*exc)


def _noop(*_a, **_k): return None
def _rj(path: Path): return json.loads(_rt(path))
def _wj(path: Path, data, **kw): return _wt(path, json.dumps(data, **kw))
def _dep_spec(): return _rj(manifest_path(SOURCE, "dependencies.json"))
def _pm(attr: str, *args, **kwargs): return mock.patch.object(MODULE, attr, *args, **kwargs)
def _acct(fn): return lambda installed_root: AccountDependencyController(fn(installed_root))
def _pa(fn): return _pm("load_dependency_controller", side_effect=fn)
def _acct_patch(): return _pa(_acct(_lc()))
def _lc(): return MODULE.load_dependency_controller
def _lic(): return MODULE.load_installed_controller
def _cs(r): return copy_source(r / "source")
def _uwd(p): return MODULE.uninstall_with_dependencies(p)
def _st(p): return MODULE.status(p)
def _st_c(p): return _st(p)["commit"]
def _swd(p): return MODULE.status_with_dependencies(p)
def _dwd(p, verify_clients=False): return MODULE.doctor_with_dependencies(p, verify_clients=verify_clients)
def _rb(p, **kw): return MODULE.rollback(p, **kw)
def _un(p): return MODULE.uninstall(p)
def _vi(p): return MODULE.verify_install(p)
def _hosts(p): return MODULE.load_installed_controller(p / _CE, "hosts")
def _inst(p, c=TEST_COMMIT): return MODULE.install(p, SOURCE, c)
def _iwd(p, c=TEST_COMMIT, src=SOURCE, **kw): return MODULE.install_with_dependencies(p, src, c, **kw)
def _iwd_noop(p, c=TEST_COMMIT, src=SOURCE, **kw): return _iwd(p, c, src, provisioner=_noop, **kw)
def _load_dep(): return load_module(runtime_root(SOURCE) / "dependencies.py")


def _dep_provision(now=None):
    dep = _load_dep()
    kw = {} if now is None else {"now": now}
    return lambda rt, spec: dep.repair(rt, spec, runner=ChaosEngineDependenciesRunner(rt), **kw)


def _wrap_acct(after=None, before=None):
    base, calls = _lc(), []
    def load(installed_root):
        ctrl = AccountDependencyController(base(installed_root))
        orig = ctrl.install_account_dependencies
        def install(*args, **kwargs):
            if before is not None:
                before(args[0], len(calls))
            receipt = orig(*args, **kwargs)
            calls.append(args[0])
            if after is not None:
                after(args[0], receipt, len(calls))
            return receipt
        ctrl.install_account_dependencies = install
        return ctrl
    return load


def _patch_hosts(controller):
    orig = _lic()
    return _pm("load_installed_controller", side_effect=lambda r, n: controller if n == "hosts" else orig(r, n))


def _fake_dep_ctrl(spec=None):
    loaded = _dep_spec() if spec is None else spec
    return SimpleNamespace(
        load_specification=lambda _p: loaded,
        install_account_dependencies=mock.Mock(return_value={"schemaVersion": 2, "components": {}, "commands": dict(_FAKE_CMDS)}),
    )


def _run_crash(project: Path, commit: str, *, write_palace: bool = False):
    return subprocess.run(
        [sys.executable, "-c", _CRASH_SCRIPT, str(INSTALLER), str(SOURCE), str(project), commit, "1" if write_palace else "0"],
        capture_output=True, text=True, check=False,
    )


def _pop_caps(path: Path) -> None:
    data = _rj(path)
    data.pop("capabilities")
    data.pop("capabilityPolicySha256")
    _wt(path, json.dumps(data, indent=2, sort_keys=True) + "\n")


def _changed_hosts_src(root: Path, old: str = _HOST_UPD_OLD, new: str = _HOST_UPD_NEW) -> Path:
    src = copy_source(root / "changed")
    rewrite_split(_harness_tree(src) / "runtime/hosts.py", old, new)
    return src


def _acct_py_install(project: Path, account_python: Path) -> None:
    _mk(account_python.parent)
    _wt(account_python, "fixture")
    def set_py(target, receipt, _n):
        receipt["commands"]["python3"] = str(account_python.resolve())
        _wj(target / _DEP_J, receipt)
    with _pa(_wrap_acct(after=set_py)):
        _iwd(project)


def _cross_rb_setup(project: Path, root: Path, *, rewrite: bool = False) -> None:
    _iwd_noop(project)
    changed = _changed_hosts_src(root) if rewrite else copy_source(root / "changed")
    _iwd_noop(project, C2, changed)
    MODULE.write_cross_rollback_journal(project, TEST_COMMIT, C2)
    _rb(project, _locked=True)


def _maven_fx(root: Path, version: str = "3.2.1", rev: str = "a" * 40, *, pin: str | None = None):
    target, java, git = root / _CE, root / "bin/java", root / "bin/git"
    _mk(target)
    _mk(java.parent)
    _wt(java, "java\n")
    _wt(git, "git\n")
    calls, published, resolved = [], [], []
    def runner(command, **kwargs):
        calls.append(command)
        if "clone" in command:
            src = Path(command[-1])
            _mk(src)
            _wt(src / ("mvnw.cmd" if os.name == "nt" else "mvnw"), "wrapper\n")
        if "package" in command:
            built = Path(kwargs["cwd"]) / f"target/maven-tools-mcp-{version}.jar"
            _mk(built.parent)
            built.write_bytes(b"jar")
        return SimpleNamespace(returncode=0, stdout=(rev + "\n") if "rev-parse" in command else "", stderr="")
    extra = {} if pin is None else {"MAVEN_TOOLS_MCP_VERSION": pin}
    hosts = SimpleNamespace(
        maven_tools_cache_status=lambda v: {"status": "absent", "version": v},
        java_major=lambda p: 25 if p == java.resolve() else None,
        java_compiler_present=lambda _p: True,
        ensure_managed_temurin_jdk=_noop,
        maven_tools_cache_root=lambda: root / "cache",
        MAVEN_TOOLS_MCP_RECEIPT="install-receipt.json",
        publish_maven_tools_cache=published.append,
        discover_maven_tools_runtime=lambda: (java.resolve(), root / f"maven-tools-mcp-{version}.jar"),
        probe_maven_tools_runtime=lambda *_a: True,
        **extra,
    )
    def resolve(*_a, **_k):
        resolved.append(True)
        return "9.9.9" if pin is not None else version
    deps = SimpleNamespace(resolve_stable_version=resolve)
    which = lambda name: str(git if name == "git" else java if name == "java" else "")
    return target, git, calls, published, resolved, hosts, deps, which, runner


def _git_init(repo: Path, text: str = "x") -> None:
    _mk(repo)
    for args in (["init", "-q"], ["config", "user.email", "t@example.com"], ["config", "user.name", "T"]):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    _wt(repo / "README.md", text)
    for args in (["add", "."], ["commit", "-q", "-m", "init"]):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def _run_cli(module, argv: list[str], *, stdin=None, stderr=None):
    stdout = io.StringIO()
    err = io.StringIO() if stderr is None else stderr
    patches = [mock.patch.object(module.sys, "argv", ["install.py", *argv]), mock.patch.object(module.sys, "stdout", stdout), mock.patch.object(module.sys, "stderr", err)]
    if stdin is not None:
        patches.append(mock.patch.object(module.sys, "stdin", stdin))
    with contextlib.ExitStack() as stack:
        for patch in patches:
            stack.enter_context(patch)
        code = module.main()
    return code, stdout.getvalue(), err.getvalue()


def _set_ci_env(monkeypatch) -> None:
    for key, val in _CLI_ENV.items():
        monkeypatch.setenv(key, val)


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
        project.joinpath(_DEP_J).write_text(json.dumps(receipt), encoding="utf-8")
        return receipt


def legacy_dependency_controller_fixture():
    load_controller = _lc()

    def load_without_generation_capabilities(installed_root: Path):
        return LegacyDependencyController(load_controller(installed_root))

    return mock.patch.object(MODULE, "load_dependency_controller", side_effect=load_without_generation_capabilities)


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
        shutil.copytree(ce_pack, copied.parent / "shaft-skills/ce-pack", ignore=ignored, dirs_exist_ok=True)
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


class ChaosEngineInstallerBase(unittest.TestCase):
    _eq = unittest.TestCase.assertEqual
    _ne = unittest.TestCase.assertNotEqual
    _ok = unittest.TestCase.assertTrue
    _no = unittest.TestCase.assertFalse
    _in = unittest.TestCase.assertIn
    _ni = unittest.TestCase.assertNotIn
    _rr = unittest.TestCase.assertRaisesRegex

    def _no_bk(self, project: Path) -> None:
        self._no((project / _BK).exists())
        self._no((project / _BKN).exists())

    def _assert_plugin_activations(self, project: Path, state: str, expected: int) -> None:
        activations, orig = [], _lic()
        def load(root, name):
            ctrl = orig(root, name)
            if name == "hosts":
                ctrl.activate_detected_plugins = mock.Mock(return_value={"clients": {}})
                ctrl.detected_plugin_status = mock.Mock(return_value={"codex": {"plugin": state}})
                activations.append(ctrl.activate_detected_plugins)
            return ctrl
        with _pm("load_installed_controller", side_effect=load):
            _iwd_noop(project, with_maven_tools=False)
            _iwd_noop(project, with_maven_tools=False)
        self._eq(expected, sum(item.call_count for item in activations))

    def _assert_rollback_no_receipt(self, project: Path, attr: str, regex: str) -> None:
        with _acct_patch():
            _iwd(project, C1)
            _iwd(project, C2)
            orig = _lic()
            def load(root, name):
                ctrl = orig(root, name)
                if name == "hosts" and root.name == _CE:
                    setattr(ctrl, attr, lambda *_a: None)
                return ctrl
            with _pm("load_installed_controller", side_effect=load), _pm("write_cross_rollback_journal") as journal:
                with self._rr(ValueError, regex):
                    _rb(project)
        journal.assert_not_called()

    def symlink_or_skip(self, target: Path | str, link: Path) -> None:
        try:
            link.symlink_to(target)
        except OSError as error:
            if os.name == "nt" and getattr(error, "winerror", None) == 1314:
                self.skipTest("Windows symlink privilege is unavailable")
            raise


    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        if os.environ.get(LIVE_INSTALL_ENV) != '1' and MODULE.repair_component is not _offline_repair:
            patcher = mock.patch.object(MODULE, 'repair_component', _offline_repair)
            patcher.start()
            cls.addClassCleanup(patcher.stop)


class ChaosEngineInstallerTest(ChaosEngineInstallerBase):
    def test_cache_commands_are_public_and_component_scoped(self):
        status = MODULE.parser().parse_args(["cache", "status", "--component", "maven-tools-mcp"])
        purge = MODULE.parser().parse_args(["cache", "purge", "--component", "maven-tools-mcp", "--version", "3.2.0", ])

        self._eq(("cache", "status", "maven-tools-mcp"), (status.command, status.cache_command, status.component))
        self._eq("3.2.0", purge.version)

    def test_default_install_uses_user_account_dependencies_not_private_generation(self):
        with _TmpConsumer() as project:
            specification = _dep_spec()
            controller = _fake_dep_ctrl(specification)
            with _pm("load_dependency_controller", return_value=controller):
                installed = _iwd(project, with_maven_tools=False)

            self._eq((project / _CE).resolve(), installed)
            controller.install_account_dependencies.assert_called_once_with(project.resolve(), specification)
            self._no(project.joinpath(".chaos-engine-runtime-current.json").exists())
            mcp = _rj(project / ".mcp.json")
            # #6199: CLI-equivalent servers (context7, memory, mempalace) are opt-in.
            self._ni("context7", mcp["mcpServers"])

    def test_successful_install_reconciles_only_stale_detected_client_plugins(self):
        with _TmpConsumer() as project:
            self._assert_plugin_activations(project, "stale", 1)

    def test_successful_install_does_not_activate_absent_client_plugins(self):
        with _TmpConsumer() as project:
            self._assert_plugin_activations(project, "absent", 0)

    def test_account_update_rollback_does_not_require_a_generation_pointer(self):
        with _TmpConsumer() as project:
            with _acct_patch():
                _iwd(project, C1)
                _iwd(project, C2)
                _rb(project)

            self._eq(C1, _st_c(project))
            self._no(project.joinpath(".chaos-engine-runtime-current.json").exists())

    def test_account_rollback_accepts_a_host_route_added_by_the_candidate(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            base_source = copy_source(Path(temporary) / "base-source")
            base_hosts_py = _harness_tree(base_source) / "runtime/hosts.py"
            needle = '        "antigravity": "AGENTS.md",\n'
            targets = [base_hosts_py]
            part_dir = base_hosts_py.parent / "hosts_parts"
            if part_dir.is_dir():
                targets.extend(sorted(part_dir.glob("*.py")))
            before = "".join(_rt(path) for path in targets)
            after = []
            for path in targets:
                updated = _rt(path).replace(needle, "")
                after.append(updated)
                _wt(path, updated)
            self._ne(before, "".join(after))
            with _acct_patch():
                _iwd(project, C1, base_source)
                self._ni("antigravity", _hosts(project).host_routes())
                _iwd(project, C2)
                self._in("antigravity", _hosts(project).read_receipt(project)[0]["hosts"])
                _rb(project)

            receipt, _raw = _hosts(project).read_receipt(project)
            self._ni("antigravity", receipt["hosts"])
            self._eq(C1, receipt["coreCommit"])

    def test_account_rollback_restores_exact_host_receipt_without_cross_journal(self):
        with _TmpConsumer() as project:
            with _acct_patch():
                _iwd(project, C1)
                base_hosts = _hosts(project)
                _base_receipt, base_raw = base_hosts.read_receipt(project)
                base_images = base_hosts.decode_images(_base_receipt["after"], nullable=True)
                base_account_receipt = project / _DEP_J
                base_account_raw = base_account_receipt.read_bytes() + b"\n"
                base_account_receipt.write_bytes(base_account_raw)
                _iwd(project, C2)
                self._ne(base_account_raw, base_account_receipt.read_bytes())
                with _pm("write_cross_rollback_journal") as journal:
                    _rb(project)

            journal.assert_not_called()
            restored_hosts = _hosts(project)
            _restored_receipt, restored_raw = restored_hosts.read_receipt(project)
            self._eq(base_raw, restored_raw)
            self._eq(base_images, restored_hosts.current_images(project))
            self._eq(base_account_raw, base_account_receipt.read_bytes())

    def test_account_upgrade_failure_restores_core_after_account_journal_recovery(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            load_controller = _lc()

            with _acct_patch():
                _iwd(project, C1)
            base_receipt = (project / _DEP_J).read_bytes()
            changed_source = copy_source(Path(temporary) / "changed")
            changed_hosts = _harness_tree(changed_source) / "runtime/hosts.py"
            _wt(changed_hosts, _rt(changed_hosts) + "\n# changed fixture\n")

            class FailingController:
                def __init__(self, delegate):
                    self.delegate = delegate

                def __getattr__(self, name):
                    return getattr(self.delegate, name)

                def install_account_dependencies(self, target, _specification):
                    _wt(target / _DEP_J, "candidate\n")
                    raise RuntimeError("dependency setup blocked: python")

            with _pa(lambda root: FailingController(load_controller(root))):
                with self._rr(RuntimeError, "dependency setup blocked: python"):
                    _iwd(project, C2, changed_source)

            self._eq(base_receipt, (project / _DEP_J).read_bytes())
            self._no(project.joinpath(MODULE.CROSS_ROLLBACK_JOURNAL_NAME).exists())
            self._no(project.joinpath(MODULE.ACCOUNT_ROLLBACK_JOURNAL_NAME).exists())

    def test_repeated_account_upgrades_finalize_each_rollback_journal(self):
        with _TmpConsumer() as project:
            with _acct_patch():
                for commit in (C1, C2, C3):
                    _iwd(project, commit)

            self._eq(C3, _st_c(project))
            self._no(project.joinpath(MODULE.ACCOUNT_ROLLBACK_JOURNAL_NAME).exists())

    def test_incomplete_durable_host_receipt_falls_back_to_journal_recovery(self):
        controller = SimpleNamespace(
            ROLLBACK_PREVIOUS_RECEIPT="rollbackPreviousReceipt",
            ROLLBACK_PREVIOUS_ACCOUNT_RECEIPT="rollbackPreviousAccountReceipt",
            ROLLBACK_PREVIOUS_MEMPALACE_STATE="rollbackPreviousMempalaceState",
            read_receipt=lambda _project: ({"phase": "installed", "coreCommit": C1}, b"receipt"),
            validate_rollback_mempalace_state=lambda _value: (_ for _ in ()).throw(ValueError("ChaosEngine MemPalace rollback state is invalid")),
        )
        pending = {"priorCommit": C1, "priorHostReceipt": None, "priorAccountReceipt": None, "priorMempalaceState": {"before": {"exists": True, "files": {}}}, }

        self._no(MODULE._account_upgrade_host_receipt_is_durable(Path("."), controller, pending))

    def test_account_upgrade_crash_recovers_durable_pre_mutation_journal(self):
        """A process death after account mutation must restart from exact base data."""
        with _TmpConsumer() as project:
            with _acct_patch():
                _iwd(project, C1)
            base_receipt = (project / _DEP_J).read_bytes()

            crashed = _run_crash(project, C2, write_palace=True)
            self._eq(86, crashed.returncode)
            self._ok((project / _ACT_DIR / "journal.json").is_file())

            seen_receipts = []
            with _pa(_wrap_acct(before=lambda t, _n: seen_receipts.append((t / _DEP_J).read_bytes()))):
                _iwd(project, C2)

            self._eq([base_receipt], seen_receipts)
            self._no((project / _PAL).exists())
            self._no((project / _ACT_DIR).exists())
            self._eq(C2, _st_c(project))

    def test_account_journal_recovers_format_only_prior_host_receipt(self):
        with _TmpConsumer() as project:
            acct = _acct(_lc())
            with _pa(acct):
                _iwd(project, C1)
            host_receipt = project / _HST_J
            exact_raw = host_receipt.read_bytes() + b"\n"
            host_receipt.write_bytes(exact_raw)
            self._ne(_hosts(project).receipt_bytes(json.loads(exact_raw.decode("utf-8")), project), exact_raw)

            crashed = _run_crash(project, C2)
            self._eq(86, crashed.returncode)
            self._ok((project / _ACT_DIR / "journal.json").is_file())

            with _pa(acct):
                _iwd(project, C2)

            self._no((project / _ACT_DIR).exists())
            self._eq(C2, _st_c(project))

    def test_status_and_doctor_report_recovery_for_interrupted_account_journal(self):
        with _TmpConsumer() as project:
            with _acct_patch():
                _iwd(project, C1)

            crashed = _run_crash(project, C2)
            self._eq(86, crashed.returncode)
            self._ok((project / _ACT_DIR / "journal.json").is_file())

            status = _swd(project)
            doctor = _dwd(project)
            rendered_status = MODULE.status_json(project)
            rendered_doctor = MODULE.status_json(project, active_probes=True)

            self._eq("recovery-required", status["status"])
            self._eq("recovery-required", doctor["status"])
            self._eq(2, rendered_status["schemaVersion"])
            self._eq(2, rendered_doctor["schemaVersion"])
            self._eq("status", rendered_status["kind"])
            self._eq("doctor", rendered_doctor["kind"])
            self._eq("recovery-required", rendered_status["status"])
            self._eq("recovery-required", rendered_doctor["status"])
            self._eq(rendered_status, MODULE.validate_diagnostic_json(rendered_status))
            self._eq(rendered_doctor, MODULE.validate_diagnostic_json(rendered_doctor))
            self._ni("diagnosticCode", rendered_status)
            self._ni("diagnosticCode", rendered_doctor)

    def test_restore_candidate_mempalace_allows_nested_dirs_with_matching_digests(self):
        with _TmpConsumer() as project:
            palace = project / _PAL
            nested = palace / ".mempalace"
            nested.mkdir(parents=True)
            _wt(nested / "origin.json", '{"wing":"exact"}\n')
            (palace / ".mined").write_bytes(b"mined\n")
            (palace / "sqlite_exact.sqlite3").write_bytes(b"candidate sqlite")
            exists, files = MODULE.project_setup_output_files(project, MODULE.MEMPALACE_STATE_OUTPUT)
            self._ok(exists)
            self._eq({".mempalace/origin.json", ".mined", "sqlite_exact.sqlite3", }, set(files))

            MODULE.restore_candidate_mempalace_state(project, {"before": {"exists": False, "files": {}}, "after": {"exists": True, "files": files}, })
            self._no(palace.exists())

    def test_restore_candidate_mempalace_refuses_extra_empty_nested_directory(self):
        with _TmpConsumer() as project:
            nested = project / _PAL / ".mempalace"
            nested.mkdir(parents=True)
            origin = nested / "origin.json"
            _wt(origin, '{"wing":"exact"}\n')
            exists, files = MODULE.project_setup_output_files(project, MODULE.MEMPALACE_STATE_OUTPUT)
            self._ok(exists)
            self._eq({".mempalace/origin.json"}, set(files))
            rooms = nested / "rooms"
            rooms.mkdir()

            with self.assertRaises(ValueError) as raised:
                MODULE.restore_candidate_mempalace_state(project, {"before": {"exists": False, "files": {}}, "after": {"exists": True, "files": files}, })
            message = str(raised.exception)
            self._in("candidate MemPalace state changed", message)
            payload = json.loads(message[message.index("{") :])
            self._eq(f"{_PAL}/.mempalace/rooms", payload["path"])
            self.assertIsNone(payload["expectedDigest"])
            self.assertIsNone(payload["actualDigest"])
            self._eq("project", payload["owner"])
            self._eq("blocked", payload["action"])
            self._ok(rooms.is_dir())
            self._eq('{"wing":"exact"}\n', _rt(origin))

    def test_restore_candidate_mempalace_refuses_extra_non_ancestor_directory(self):
        with _TmpConsumer() as project:
            palace = project / _PAL
            palace.mkdir(parents=True)
            (palace / "sqlite_exact.sqlite3").write_bytes(b"candidate sqlite")
            (palace / "foreign-dir").mkdir()
            exists, files = MODULE.project_setup_output_files(project, MODULE.MEMPALACE_STATE_OUTPUT)
            self._eq({"sqlite_exact.sqlite3"}, set(files))

            with self._rr(ValueError, "candidate MemPalace state changed"):
                MODULE.restore_candidate_mempalace_state(project, {"before": {"exists": False, "files": {}}, "after": {"exists": True, "files": files}, })
            self._ok((palace / "foreign-dir").is_dir())
            self._eq(b"candidate sqlite", (palace / "sqlite_exact.sqlite3").read_bytes())

    def test_three_generation_failure_retry_restores_exact_generation_two_bytes(self):
        with _TmpConsumer() as project:
            acct = _acct(_lc())
            with _pa(acct):
                _iwd(project, C1)
                _iwd(project, C2)

            host_receipt, account_receipt = project / _HST_J, project / _DEP_J
            generation_two_host = host_receipt.read_bytes()
            generation_two_account = account_receipt.read_bytes()
            format_only_host = generation_two_host + b"\n"
            host_receipt.write_bytes(format_only_host)
            hosts = _hosts(project)
            self._ne(hosts.receipt_bytes(json.loads(format_only_host.decode("utf-8")), project), format_only_host)
            self._ne(hosts.rollback_base_receipt(project, format_only_host), format_only_host)

            crashed = _run_crash(project, C3)
            self._eq(86, crashed.returncode)
            journal = _rj(project / _ACT_DIR / "journal.json")
            journal_host = base64.b64decode(journal["priorHostReceipt"])
            journal_account = base64.b64decode(journal["priorAccountReceipt"])
            self._eq(format_only_host, journal_host)
            self._eq(generation_two_account, journal_account)
            self._ne(hosts.rollback_base_receipt(project, journal_host), journal_host)

            with _pa(acct):
                MODULE.recover_account_rollback_journal(project)

            self._eq(C2, _st_c(project))
            self._eq(format_only_host, host_receipt.read_bytes())
            self._eq(generation_two_account, account_receipt.read_bytes())
            self._no((project / _ACT_DIR).exists())

            with _pa(acct):
                _iwd(project, C3)
            self._eq(C3, _st_c(project))

    def test_validate_prior_host_receipt_requires_canonical_bytes(self):
        with _TmpConsumer() as project:
            with _acct_patch():
                _iwd(project, C1)

            hosts = _hosts(project)
            raw = (project / _HST_J).read_bytes()
            format_only = raw + b"\n"
            self._ne(hosts.receipt_bytes(json.loads(format_only.decode("utf-8")), project), format_only)
            with self._rr(ValueError, "cross-resource rollback journal is invalid"):
                MODULE.validate_prior_host_receipt(project, hosts, format_only, C1)
            MODULE.validate_prior_host_receipt(project, hosts, raw, C1)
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

            MODULE.validate_prior_host_receipt(project, _OldHosts(), inline, C1)

    def test_account_rollback_journal_syncs_directory_entries(self):
        with _TDP() as project:
            state = {"before": {"exists": False, "files": {}}, "after": {"exists": False, "files": {}}}
            with _pm("fsync_directory") as sync:
                MODULE.write_account_rollback_journal(project, C1, C2, prior_host_receipt=None, prior_account_receipt=None, prior_mempalace_state=state)
                self._eq([mock.call(project), mock.call(project / MODULE.ACCOUNT_ROLLBACK_JOURNAL_NAME)], sync.call_args_list)
                sync.reset_mock()
                MODULE.remove_account_rollback_journal(project)
                self._eq([mock.call(project), mock.call(project / MODULE.ACCOUNT_ROLLBACK_JOURNAL_NAME), mock.call(project)], sync.call_args_list)

    def test_account_rollback_removes_unchanged_candidate_mempalace_state(self):
        with _TmpConsumer() as project:
            configuration, sentinel = project / "mempalace.yaml", project / "user-sentinel.txt"
            configuration.write_bytes(b"wing: preserve\nrooms:\n  - name: general\n    description: preserve\n")
            sentinel.write_bytes(b"preserve\n")
            def plant(target, _receipt, n):
                if n == 2:
                    palace = target / _PAL
                    palace.mkdir(parents=True)
                    (palace / "sqlite_exact.sqlite3").write_bytes(b"candidate sqlite")
                    (palace / ".mined").write_bytes(b"current\n")
            with _pa(_wrap_acct(after=plant)):
                _iwd(project, C1)
                _iwd(project, C2)
                _rb(project)

            self._no((project / _PAL).exists())
            self._eq(b"wing: preserve\nrooms:\n  - name: general\n    description: preserve\n", configuration.read_bytes())
            self._eq(b"preserve\n", sentinel.read_bytes())

    def test_journal_recovery_keeps_live_rewritten_mempalace_files(self):
        # Designer wedge 2026-10-23: interrupted step-4 mine rewrote sqlite/WAL in place.
        with _TDP() as project:
            palace = project / _PAL
            palace.mkdir(parents=True)
            base = {"sqlite_exact.sqlite3": b"base", "sqlite_exact.sqlite3-wal": b"wal0"}
            for name, data in base.items():
                (palace / name).write_bytes(data)
            image = {"exists": True, "files": {n: hashlib.sha256(d).hexdigest() for n, d in base.items()}, }
            pending = {"priorMempalaceState": {"before": image, "after": image}}
            (palace / "sqlite_exact.sqlite3").write_bytes(b"live rewrite")
            (palace / "sqlite_exact.sqlite3-wal").write_bytes(b"wal1")
            (palace / "candidate.tmp").write_bytes(b"candidate")
            MODULE._restore_account_mempalace_from_journal(project, pending)
            self._eq(b"live rewrite", (palace / "sqlite_exact.sqlite3").read_bytes())
            self._eq(b"wal1", (palace / "sqlite_exact.sqlite3-wal").read_bytes())
            self._no((palace / "candidate.tmp").exists())
            (palace / "sqlite_exact.sqlite3-wal").unlink()
            with self._rr(ValueError, "candidate MemPalace state changed"):
                MODULE._restore_account_mempalace_from_journal(project, pending)

    def test_account_rollback_refuses_changed_candidate_mempalace_state(self):
        with _TmpConsumer() as project:
            def plant(target, _receipt, n):
                if n == 2:
                    palace = target / _PAL
                    palace.mkdir(parents=True)
                    (palace / "sqlite_exact.sqlite3").write_bytes(b"candidate sqlite")
                    (palace / ".mined").write_bytes(b"current\n")
            with _pa(_wrap_acct(after=plant)):
                _iwd(project, C1)
                _iwd(project, C2)
                state = project / _PAL / "sqlite_exact.sqlite3"
                state.write_bytes(b"user changed")
                with self._rr(ValueError, "candidate MemPalace state changed"):
                    _rb(project)

            self._eq(b"user changed", state.read_bytes())

    def test_mempalace_fail_closed_evidence_uses_safe_relative_paths(self):
        with _TmpConsumer() as project:
            def plant(target, _receipt, n):
                if n == 2:
                    palace = target / _PAL
                    palace.mkdir(parents=True)
                    (palace / "sqlite_exact.sqlite3").write_bytes(b"candidate sqlite")
            with _pa(_wrap_acct(after=plant)):
                _iwd(project, C1)
                _iwd(project, C2)
                state = project / _PAL / "sqlite_exact.sqlite3"
                state.write_bytes(b"user changed")
                with self.assertRaises(ValueError) as raised:
                    _rb(project)

            message = str(raised.exception)
            self._in("candidate MemPalace state changed", message)
            self._ni(str(project.resolve()), message)
            self._ni(str(state.resolve()), message)
            payload = json.loads(message[message.index("{") :])
            self._eq(f"{_PAL}/sqlite_exact.sqlite3", payload["path"])
            self._eq(hashlib.sha256(b"candidate sqlite").hexdigest(), payload["expectedDigest"])
            self._eq(hashlib.sha256(b"user changed").hexdigest(), payload["actualDigest"])
            self._eq("project", payload["owner"])
            self._eq("blocked", payload["action"])

    def test_account_rollback_restores_legacy_marker_without_candidate_sqlite(self):
        with _TmpConsumer() as project:
            def plant(target, _receipt, n):
                palace = target / _PAL
                _mk(palace)
                if n == 1:
                    (palace / ".mined").write_bytes(b"legacy base\n")
                else:
                    (palace / "sqlite_exact.sqlite3").write_bytes(b"candidate sqlite")
            with _pa(_wrap_acct(after=plant)):
                _iwd(project, C1)
                _iwd(project, C2)
                _rb(project)

            palace = project / _PAL
            self._eq(b"legacy base\n", (palace / ".mined").read_bytes())
            self._no((palace / "sqlite_exact.sqlite3").exists())

    def test_account_rollback_rejects_extra_candidate_state_after_legacy_marker(self):
        with _TmpConsumer() as project:
            def plant(target, _receipt, n):
                palace = target / _PAL
                _mk(palace)
                if n == 1:
                    (palace / ".mined").write_bytes(b"legacy base\n")
                else:
                    (palace / "sqlite_exact.sqlite3").write_bytes(b"candidate sqlite")
            with _pa(_wrap_acct(after=plant)):
                _iwd(project, C1)
                _iwd(project, C2)
                (project / _PAL / "unexpected.sqlite3").write_bytes(b"foreign")
                with self._rr(ValueError, "candidate MemPalace state changed"):
                    _rb(project)

            self._eq(b"foreign", (project / _PAL / "unexpected.sqlite3").read_bytes())

    def test_account_rollback_without_saved_raw_receipt_fails_without_a_journal(self):
        with _TmpConsumer() as project:
            self._assert_rollback_no_receipt(project, "rollback_previous_receipt", "no exact prior host receipt")

    def test_compensation_keeps_core_when_rollback_has_no_exact_prior(self):
        errors: list[BaseException] = []
        reporter = mock.Mock()
        inexact = ValueError("account rollback has no exact prior host receipt")
        MODULE.note_inexact_rollback_compensation(errors, inexact, reporter, core_unchanged=True)
        self._eq([], errors)
        reporter.trace.assert_called_once()
        swapped = ValueError("account rollback has no exact prior dependency receipt")
        MODULE.note_inexact_rollback_compensation(errors, swapped, reporter, core_unchanged=False)
        self._eq([swapped], errors)
        other = ValueError("host path changed before publication")
        MODULE.note_inexact_rollback_compensation(errors, other, reporter, core_unchanged=True)
        self._eq([swapped, other], errors)

    def test_account_rollback_without_saved_raw_dependency_receipt_fails_without_journal(self):
        with _TmpConsumer() as project:
            self._assert_rollback_no_receipt(project, "rollback_previous_account_receipt", "no exact prior dependency receipt")

    def test_status_reads_account_dependency_receipt_without_network_or_mutation(self):
        with _TmpConsumer() as project:
            _iwd_noop(project, with_maven_tools=False)
            receipt = {
                "schemaVersion": 2,
                "checkedAt": "2026-08-25T00:00:00+00:00",
                "scope": "user",
                "components": {name: {"status": "healthy", "action": "reused", "provider": "path", "latestVersionVerified": True, "probe": "passed", } for name in ("uv", "node", "java", "mempalace", "graphify", "memory", "context7")},
                "commands": {},
            }
            path = project / _DEP_J
            _wj(path, receipt)
            before = path.read_bytes()

            host_controller = _hosts(project)
            with mock.patch.object(host_controller, "mempalace_runtime_status", return_value={"status": "recovery-required"}), _patch_hosts(host_controller):
                result = _swd(project)

            self._eq("healthy", result["status"], result)
            self._eq("healthy", result["dependencies"]["status"])
            self._eq("healthy", result["components"]["mempalace"]["status"])
            self._eq(2, result["dependencies"]["schemaVersion"])
            self._eq("reused", result["dependencies"]["components"]["node"]["action"])
            self._eq(before, path.read_bytes())

    def test_maven_tools_uses_stable_tag_system_java_and_upstream_ci_build(self):
        with _TDP() as root:
            target, git, calls, published, _resolved, hosts, deps, which, runner = _maven_fx(root)
            with _pm("load_installed_controller", return_value=hosts), _pm("load_dependency_controller", return_value=deps), mock.patch.object(MODULE.shutil, "which", side_effect=which):
                MODULE.ensure_maven_tools(target, _MVN_SPEC, runner=runner)

            self._in([str(git), "-c", "core.longpaths=true", "clone", "--branch", "v3.2.1", "--depth", "1", "https://github.com/arvindand/maven-tools-mcp.git", calls[0][-1]], calls)
            self._ok(any(command[-4:] == ["clean", "package", "-Pci", "-DskipTests"] for command in calls))
            self._eq(1, len(published))

    def test_maven_tools_builds_allowlisted_pin_when_stable_channel_is_newer(self):
        """#62: do not build a stable tag the tool allowlist has not reviewed."""
        with _TDP() as root:
            target, git, calls, _published, resolved, hosts, deps, which, runner = _maven_fx(root, "3.3.0", "b" * 40, pin="3.3.0")
            with _pm("load_installed_controller", return_value=hosts), _pm("load_dependency_controller", return_value=deps), mock.patch.object(MODULE.shutil, "which", side_effect=which):
                MODULE.ensure_maven_tools(target, _MVN_SPEC, runner=runner)

            self._eq([], resolved)
            self._in([str(git), "-c", "core.longpaths=true", "clone", "--branch", "v3.3.0", "--depth", "1", "https://github.com/arvindand/maven-tools-mcp.git", calls[0][-1]], calls)

    def test_ensure_maven_tools_reuses_healthy_cache_without_rebuild(self):
        """#6019: healthy Maven Tools cache is action:reused — no rebuild/publish."""
        with _TDP() as root:
            target = root / "installed"
            target.mkdir()
            java = root / "bin" / ("java.exe" if os.name == "nt" else "java")
            java.parent.mkdir()
            _wt(java, "java\n")
            runtime = (java.resolve(), root / "maven-tools-mcp-3.2.1.jar")
            runner = mock.Mock(side_effect=AssertionError("rebuild must not run"))
            hosts = SimpleNamespace(
                maven_tools_cache_status=lambda version: {"status": "healthy", "version": version, },
                discover_maven_tools_runtime=lambda: runtime,
                probe_maven_tools_runtime=lambda *_args: False,
                publish_maven_tools_cache=mock.Mock(side_effect=AssertionError("publish must not run")),
            )
            dependencies = SimpleNamespace(resolve_stable_version=lambda *_args, **_kwargs: "3.2.1")
            with _pm("load_installed_controller", return_value=hosts), _pm("load_dependency_controller", return_value=dependencies):
                result = MODULE.ensure_maven_tools(target, _MVN_SPEC, runner=runner)
            self._eq(runtime, result)
            runner.assert_not_called()

    def test_ensure_maven_tools_waits_on_busy_cache_then_reuses(self):
        """#6019: busy cache waits briefly, then reuses when healthy."""
        with _TDP() as root:
            target = root / "installed"
            target.mkdir()
            runtime = (root / "java", root / "maven-tools-mcp-3.2.1.jar")
            statuses = iter([{"status": "busy", "version": "3.2.1"}, {"status": "healthy", "version": "3.2.1"}, ])
            hosts = SimpleNamespace(maven_tools_cache_status=lambda version: next(statuses), discover_maven_tools_runtime=lambda: runtime, probe_maven_tools_runtime=lambda *_args: True)
            dependencies = SimpleNamespace(resolve_stable_version=lambda *_args, **_kwargs: "3.2.1")
            with _pm("load_installed_controller", return_value=hosts), _pm("load_dependency_controller", return_value=dependencies), _pm("MAVEN_TOOLS_CACHE_BUSY_POLL_SECONDS", 0.01), _pm("MAVEN_TOOLS_CACHE_BUSY_WAIT_SECONDS", 2.0):
                result = MODULE.ensure_maven_tools(target, _MVN_SPEC)
            self._eq(runtime, result)

    def test_explicit_maven_tools_docker_mode_requires_healthy_existing_docker(self):
        dependencies = SimpleNamespace(resolve_stable_version=lambda *_args, **_kwargs: "3.2.1")
        healthy = mock.Mock(returncode=0, stdout="27.0.0\n", stderr="")
        with _pm("load_installed_controller", return_value=SimpleNamespace()), _pm("load_dependency_controller", return_value=dependencies), mock.patch.object(MODULE.shutil, "which", return_value="/usr/bin/docker"):
            result = MODULE.ensure_maven_tools(Path("."), _MVN_SPEC, mode="docker", runner=mock.Mock(return_value=healthy))
        self._eq("arvindand/maven-tools-mcp:3.2.1", result["image"])

    def test_status_and_explain_json_v2_are_deterministic_and_secret_free(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)

            with _pm(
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
            explained = MODULE.explain_json(project, "Stop", host="codex", session_id="diagnostic")

            self._eq(first, second)
            self._eq((2, "chaos-engine", "status"), (first["schemaVersion"], first["identity"], first["kind"]))
            rendered = json.dumps(first, sort_keys=True)
            self._ni(str(project), rendered)
            self._ni("do-not-render", rendered)
            self._ni("user:password", rendered)
            self._eq((2, "chaos-engine", "explain", "complete"), (explained["schemaVersion"], explained["identity"], explained["kind"], explained["terminalReason"]), )
            removed = dict(first)
            removed["legacyStatus"] = "healthy"
            with self._rr(ValueError, "removed fields"):
                MODULE.validate_diagnostic_json(removed)
            for document, field in ((first, "status"), (explained, "decision")):
                with self.subTest(kind=document["kind"], field=field):
                    missing = dict(document)
                    missing.pop(field)
                    with self._rr(ValueError, "required fields"):
                        MODULE.validate_diagnostic_json(missing)

            parsed = MODULE.parser().parse_args(["explain", "Stop", "--project", str(project), "--host", "copilot", "--json", ])
            self._ok(parsed.json)

    def test_status_exposes_validated_capability_metadata_for_every_component(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)

            result = _swd(project)
            manifest = _rj(project / _MAN_J)
            host_receipt = _rj(project / _HST_J)

            expected = {"core", "skills", "playbooks", "hooks", "plugins", "roles", "mcps", "retrieval-config", "projection-policy", "tools", "memory", "mempalace", "graphify", "maven-tools-mcp", }
            self._eq(expected, set(result["components"]))
            for component in result["components"].values():
                self._in(component["owner"], {"installer", "project", "user"})
                self._in(component["scope"], {"project", "repository", "user"})
                self._in(component["lifecycle"], {"receipt-owned", "persistent-data", "derived-single-writer", "user-managed-cache"})
                self._in(component["taskImpact"], {"required", "required-when-indexed", "advisory", "optional"})
            for name in ("memory", "mempalace"):
                self._eq("advisory", result["components"][name]["taskImpact"])
            # #6179: Graphify gates reads only once a project graph index exists.
            self._eq("required-when-indexed", result["components"]["graphify"]["taskImpact"])
            self._eq("optional", result["components"]["maven-tools-mcp"]["taskImpact"])
            self._eq("receipt-owned", result["components"]["maven-tools-mcp"]["lifecycle"])
            self._eq("recovery-required", result["status"])
            self._eq(manifest["capabilityPolicySha256"], host_receipt["capabilityPolicySha256"])
            self._eq(manifest["capabilities"], MODULE.legacy_capability_policy())

    def test_new_manifest_binds_capabilities_and_legacy_v1_upgrades_in_place(self):
        with _TmpConsumer() as project:
            manifest_file = _inst(project) / MODULE.MANIFEST_NAME
            manifest = _rj(manifest_file)
            self.assertRegex(manifest["capabilityPolicySha256"], r"^[0-9a-f]{64}$")
            self._ok(manifest["capabilities"])

            _pop_caps(manifest_file)
            _inst(project)

            upgraded = _rj(manifest_file)
            self._ok(upgraded["capabilities"])
            self.assertRegex(upgraded["capabilityPolicySha256"], r"^[0-9a-f]{64}$")

    def test_legacy_manifest_upgrade_failure_does_not_roll_back_the_core_generation(self):
        with _TmpConsumer() as project:
            _iwd_noop(project, "0" * 40)
            _iwd_noop(project)
            _pop_caps(project / _MAN_J)

            with self._rr(RuntimeError, "provision failed"):
                _iwd(project, provisioner=lambda *_args: (_ for _ in ()).throw(RuntimeError("provision failed")))

            self._eq(TEST_COMMIT, _st_c(project))

    def test_public_status_reads_legacy_manifest_before_in_place_upgrade(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            manifest_file = project / _MAN_J
            _pop_caps(manifest_file)

            observed = _swd(project)

            self._eq("advisory", observed["components"]["memory"]["taskImpact"])
            self._eq("optional", observed["components"]["maven-tools-mcp"]["taskImpact"])
            self._eq("required-when-indexed", _dwd(project)["components"]["graphify"]["taskImpact"])
            self._ni("capabilities", _rj(manifest_file))
            _iwd_noop(project)
            self._in("capabilities", _rj(manifest_file))

    def test_invalid_capability_descriptor_is_rejected(self):
        with _TD() as temporary:
            source = copy_source(Path(temporary) / "source")
            catalog_path = manifest_path(source, "distributions.json")
            catalog = _rj(catalog_path)
            catalog["distributions"]["portable"]["components"] = {"core": {"owner": "nobody", "scope": "project", "lifecycle": "receipt-owned", "taskImpact": "required"}}
            _wj(catalog_path, catalog)

            with self._rr(ValueError, "capability"):
                MODULE.load_capability_policy(source, "portable")

    def test_project_uninstall_preserves_user_managed_maven_cache(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            data = root / "data"
            cache = data / "ChaosEngine/tools/maven-tools-mcp/3.2.0"
            cache.mkdir(parents=True)
            jar = cache / "maven-tools-mcp-3.2.0.jar"
            jar.write_bytes(b"jar")
            receipt = cache / "install-receipt.json"
            _wj(receipt, {"version": "3.2.0", "commit": "4475ff6c61f23ea9a93cb6d5665a63235ef2ef36", "jar": jar.name, "sha256": sha256(jar)})
            variable = "LOCALAPPDATA" if os.name == "nt" else "XDG_DATA_HOME"

            with mock.patch.dict(os.environ, {variable: str(data)}, clear=False):
                _iwd_noop(project)
                _uwd(project)

            self._ok(jar.is_file())
            self._ok(receipt.is_file())

    def test_doctor_keeps_advisory_store_health_strict(self):
        with _TmpConsumer() as project:
            _iwd(project, provisioner=_dep_provision())
            controller = _hosts(project)
            controller.mempalace_runtime_status = mock.Mock(return_value={"status": "recovery-required", "detail": "fixture"})
            controller.retrieval_runtime_healthy = mock.Mock(return_value=True)
            controller.retrieval_runtime_status = mock.Mock(return_value={"status": "healthy"})
            controller.mcp_runtime_status = mock.Mock(return_value={"status": "healthy"})
            original_load = _lic()

            def load_for_doctor(root, name):
                if name == "hosts":
                    return controller
                loaded = original_load(root, name)
                if name == "dependencies":
                    loaded.doctor = loaded.status
                return loaded

            with _pm("load_installed_controller", side_effect=load_for_doctor):
                result = _dwd(project)

            self._eq("recovery-required", result["status"])
            self._eq("advisory", result["components"]["mempalace"]["taskImpact"])
            self._eq("recovery-required", result["components"]["mempalace"]["status"])

    def test_optional_maven_cache_health_does_not_fail_status(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            data = root / "data"
            invalid = data / "ChaosEngine/tools/maven-tools-mcp/3.2.0"
            invalid.mkdir(parents=True)
            _wt(invalid / "unknown", "user data")
            variable = "LOCALAPPDATA" if os.name == "nt" else "XDG_DATA_HOME"
            with mock.patch.dict(os.environ, {variable: str(data)}, clear=False):
                _iwd(project, provisioner=_dep_provision())
                result = _swd(project)

            self._eq("healthy", result["status"])
            self._eq("invalid", result["components"]["maven-tools-mcp"]["status"])
            self._eq("optional", result["components"]["maven-tools-mcp"]["taskImpact"])

    def test_doctor_command_uses_the_full_status_contract(self):
        self._eq("doctor", MODULE.parser().parse_args(["doctor", "--project", "."]).command)

    def test_doctor_uses_active_dependency_probes(self):
        with _TmpConsumer() as project:
            _iwd(project, provisioner=_dep_provision())
            controller = MODULE.load_dependency_controller(project / _CE)
            with mock.patch.object(controller, "doctor", side_effect=RuntimeError("active probe failed")), _pm("load_dependency_controller", return_value=controller):
                with self._rr(RuntimeError, "active probe failed"):
                    MODULE.doctor_with_dependencies(project)

    def test_install_initializes_fresh_mempalace_without_receipt_ownership(self):
        with _TD() as temporary:
            project = Path(temporary).resolve() / "consumer"
            project.mkdir()
            original_load = _lic()
            controllers = []

            def load_with_initializer(installed_root, name):
                controller = original_load(installed_root, name)
                if name == "hosts":
                    controller.initialize_mempalace_runtime = mock.Mock()
                    controllers.append(controller)
                return controller

            with _pm("load_installed_controller", side_effect=load_with_initializer):
                _iwd_noop(project)

            controller = controllers[-1]
            controller.initialize_mempalace_runtime.assert_called_once_with(project)
            receipt = _rj(project / controller.RECEIPT_NAME)
            owned = json.dumps({"before": receipt["before"], "after": receipt["after"]})
            self._ni(_PAL, owned)

    def test_status_rejects_semantically_invalid_retrieval_configuration(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            controller = _hosts(project)
            with mock.patch.object(controller, "retrieval_configs_healthy", return_value=False), _patch_hosts(controller):
                result = _swd(project)

            self._eq("recovery-required", result["status"])
            self._eq("absent", result["components"]["retrieval-config"]["status"])

    def test_doctor_rejects_a_memory_runtime_that_cannot_use_its_store(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            controller = _hosts(project)
            with mock.patch.object(controller, "retrieval_runtime_status", return_value={"status": "recovery-required", "reason": "memory check reported invalid store", "code": "memory-check-invalid-store", }), _patch_hosts(controller):
                result = _dwd(project)

            self._eq("recovery-required", result["status"])
            self._eq("recovery-required", result["components"]["memory"]["status"])
            self._eq("memory check reported invalid store", result["components"]["memory"]["reason"])
            self._eq("memory-check-invalid-store", result["components"]["memory"]["code"])
            self._eq("healthy", result["components"]["retrieval-config"]["status"])

    def test_doctor_reports_known_legacy_memory_as_compatible_but_not_healthy(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            controller = _hosts(project)
            legacy_reason = "installed Memory runtime rejects known legacy v5 storage"
            with mock.patch.object(controller, "retrieval_runtime_status", return_value={"status": "compatible-legacy", "compatibility": "legacy-v5-read-only", "reason": legacy_reason, }), _patch_hosts(controller):
                result = _dwd(project)

            self._eq("recovery-required", result["status"])
            self._eq("compatible-legacy", result["components"]["memory"]["status"])
            self._eq(legacy_reason, result["components"]["memory"]["reason"])

    def test_doctor_rejects_an_mcp_runtime_that_cannot_initialize(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            controller = _hosts(project)
            with mock.patch.object(controller, "retrieval_runtime_status", return_value={"status": "healthy"}), mock.patch.object(
                controller, "mcp_runtime_status", return_value={"status": "recovery-required", "detail": "mempalace-mcp-initialize", },
            ), _patch_hosts(controller):
                result = _dwd(project)

            self._eq("recovery-required", result["status"])
            self._eq("recovery-required", result["components"]["mcps"]["status"])



if __name__ == "__main__":
    unittest.main()
