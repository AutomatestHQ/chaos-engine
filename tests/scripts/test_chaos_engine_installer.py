"""Transactional standalone ChaosEngine installer tests (#4793)."""

from __future__ import annotations

import base64
import hashlib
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


class ChaosEngineInstallerTest(unittest.TestCase):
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

    def test_doctor_uses_receipt_python_for_account_mcps_and_hooks(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            account_python = root / "account/bin/python3"
            _acct_py_install(project, account_python)

            hosts = _hosts(project)
            with mock.patch.object(hosts, "retrieval_runtime_status", return_value={"status": "healthy"}) as retrieval_probe, mock.patch.object(
                hosts, "mcp_runtime_status", return_value={"status": "recovery-required", "detail": "mempalace-mcp-initialize", },
            ) as mcp_probe, mock.patch.object(hosts, "hook_runtime_healthy", return_value=True) as hook_probe, _patch_hosts(hosts):
                result = _dwd(project)

            self._eq("recovery-required", result["status"])
            self._eq("mempalace-mcp-initialize", result["components"]["mcps"]["detail"])
            self._eq(str(account_python.resolve()), str(mcp_probe.call_args.args[1]))
            self._eq(str(account_python.resolve()), str(hook_probe.call_args.args[1]))
            self._eq(str(account_python.resolve()), str(retrieval_probe.call_args.args[1]["python3"]))

    def test_doctor_names_missing_managed_python_on_hooks_and_mcps(self):
        """#5680 / #5667: never emit bare dual recovery-required without detail."""
        with _TmpConsumer() as project:
            _iwd_noop(project)
            hosts = _hosts(project)
            with mock.patch.object(hosts, "retrieval_runtime_status", return_value={"status": "healthy"}), _pm("resolve_managed_python", return_value=None), _pm("heal_managed_python", return_value=None), _patch_hosts(hosts):
                result = _dwd(project)

            self._eq("recovery-required", result["status"])
            for name in ("hooks", "mcps"):
                item = result["components"][name]
                self._eq("recovery-required", item["status"], name)
                self._eq("managed-python-missing", item.get("detail"), name)
                self._eq("CE_MANAGED_PYTHON_MISSING", item.get("code"), name)
                fix = item.get("fixNext") or MODULE.component_fix_next(name, item)
                self.assertIsInstance(fix, str, name)
                self._ok(fix.strip(), name)
                self._in("repair", fix.casefold())

    def test_resolve_managed_python_falls_back_to_account_when_scripts_missing(self):
        """Generation path alone must not skip account python when Scripts\\python.exe is gone."""
        with _TDP() as root:
            generation = root / "generation"
            (generation / "uv-tools/mempalace/Scripts").mkdir(parents=True)
            account_python = root / "account/python.exe"
            account_python.parent.mkdir(parents=True)
            _wt(account_python, "fixture")
            resolved = MODULE.resolve_managed_python(str(generation), {"python3": str(account_python)}, windows=True)
            self._eq(account_python.resolve(), resolved)

    def test_resolve_managed_python_prefers_existing_scripts_python_exe(self):
        with _TDP() as root:
            generation = root / "generation"
            scripts = generation / "uv-tools/mempalace/Scripts"
            scripts.mkdir(parents=True)
            interpreter = scripts / "python.exe"
            _wt(interpreter, "fixture")
            resolved = MODULE.resolve_managed_python(str(generation), {"python3": str(root / "other/python.exe")}, windows=True)
            self._eq(interpreter.resolve(), resolved)

    def test_doctor_uses_account_python_when_generation_interpreter_missing(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            account_python = root / "account/bin/python3"
            generation = root / "generation"
            (generation / "uv-tools/mempalace/bin").mkdir(parents=True)
            _acct_py_install(project, account_python)

            hosts = _hosts(project)
            with mock.patch.object(hosts, "retrieval_runtime_status", return_value={"status": "healthy"}), mock.patch.object(
                hosts, "mcp_runtime_status", return_value={"status": "healthy"},
            ) as mcp_probe, mock.patch.object(hosts, "hook_runtime_healthy", return_value=True) as hook_probe, _pm(
                "resolve_managed_python", wraps=MODULE.resolve_managed_python,
            ), _patch_hosts(hosts), _pm(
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
                result = _dwd(project)

            self._ne("managed-python-missing", (result.get("components") or {}).get("hooks", {}).get("detail"))
            self._eq(str(account_python.resolve()), str(mcp_probe.call_args.args[1]))
            self._eq(str(account_python.resolve()), str(hook_probe.call_args.args[1]))

    def test_doctor_keeps_memory_origin_main_desync_as_compatible_legacy_mcps(self):
        """#5630 remains: Memory HEAD desync alone must not fail verify via mcps."""
        with _TD() as temporary:
            project = _consumer(temporary)
            account_python = Path(temporary) / "account/bin/python3"
            _acct_py_install(project, account_python)

            hosts = _hosts(project)
            with mock.patch.object(hosts, "retrieval_runtime_status", return_value={"status": "healthy"}), mock.patch.object(
                hosts,
                "mcp_runtime_status",
                return_value={"status": "compatible-legacy", "detail": "memory-origin-main-desync", "code": "CE_MEMORY_ORIGIN_MAIN_DESYNC", "fixNext": "git fetch origin main && git merge --ff-only origin/main", },
            ), mock.patch.object(hosts, "hook_runtime_healthy", return_value=True), _patch_hosts(hosts):
                result = _dwd(project)

            self._eq("compatible-legacy", result["components"]["mcps"]["status"])
            self._eq("CE_MEMORY_ORIGIN_MAIN_DESYNC", result["components"]["mcps"].get("code"))
            self._ne("recovery-required", result["components"]["mcps"]["status"])
            self._ne("recovery-required", result["components"]["hooks"].get("status"))

    def test_doctor_heal_restores_managed_python_before_naming_failure(self):
        """Prefer one deterministic heal when the interpreter is missing (#5680)."""
        with _TD() as temporary:
            project = _consumer(temporary)
            _iwd_noop(project)
            healed = Path(temporary) / "healed/python"
            healed.parent.mkdir(parents=True)
            _wt(healed, "fixture")
            hosts = _hosts(project)
            resolve_calls = {"n": 0}

            def resolve_side_effect(*_args, **_kwargs):
                resolve_calls["n"] += 1
                return None if resolve_calls["n"] == 1 else healed.resolve()

            # #6197: doctor's official self-heal otherwise runs a live
            # `uv tool install` through repair_component; this test is about
            # the managed-Python heal only.
            with _pm("repair_component", return_value={"status": "repaired"}), mock.patch.object(
                hosts, "retrieval_runtime_status", return_value={"status": "healthy"}
            ), mock.patch.object(hosts, "mcp_runtime_status", return_value={"status": "healthy"}) as mcp_probe, mock.patch.object(
                hosts, "hook_runtime_healthy", return_value=True
            ) as hook_probe, _pm("resolve_managed_python", side_effect=resolve_side_effect), _pm("heal_managed_python", return_value=healed.resolve()) as heal, _patch_hosts(hosts):
                result = _dwd(project)

            heal.assert_called_once()
            self._ne("managed-python-missing", result["components"]["hooks"].get("detail"))
            self._eq(str(healed.resolve()), str(mcp_probe.call_args.args[1]))
            self._eq(str(healed.resolve()), str(hook_probe.call_args.args[1]))

    def test_status_maps_legacy_mempalace_classifier_without_launching(self):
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
            palace = project / _PAL
            _mk(palace)
            create_chroma_state(palace / "chroma.sqlite3")
            (palace / "00000000-0000-0000-0000-000000000001").mkdir()
            controller = controllers[-1]
            controller.mempalace_runtime_status = mock.Mock(return_value={"status": "migration-required", "detail": "Legacy Chroma state requires migration", })
            with _patch_hosts(controller):
                passive = _swd(project)

            self._eq("recovery-required", passive["status"])
            self._eq("migration-required", passive["components"]["mempalace"]["status"])
            controller.mempalace_runtime_status.assert_called_once_with(project)

    def test_detect_distribution_stays_portable_without_matching_pom(self):
        with _TmpConsumer() as project:
            self._eq("portable", MODULE.detect_distribution(project, SOURCE))
            _wt(
                project / "pom.xml",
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
            )
            self._eq("portable", MODULE.detect_distribution(project, SOURCE))

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_detect_distribution_only_suggests_the_pack_for_a_matching_pom.

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_reactor_module_is_suggested_and_the_addon_flag_selects_repository.

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_maven_coordinate_ids_ignore_plugins_comments_and_broken_xml.

    def test_portable_installer_avoids_flagged_host_and_xml_parsers(self):
        installer = module_source(INSTALLER)
        self._ni("xml.etree", installer)
        self._ni("ElementTree", installer)
        self._ni("Write-Host", _rt(SOURCE / "install.ps1"))

    def test_one_liner_keeps_uv_managed_python_after_bootstrap_exits(self):
        # Wrappers exec the interpreter that installed them, so it must outlive the temp work dir.
        shell = _rt(SOURCE / "install.sh")
        powershell = _rt(SOURCE / "install.ps1")
        self._ni('UV_PYTHON_INSTALL_DIR="$work', shell)
        self._in('UV_PYTHON_INSTALL_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/chaos-engine/python"', shell)
        self._ni('UV_PYTHON_INSTALL_DIR = Join-Path $work', powershell)
        self._in('Join-Path $env:LOCALAPPDATA "chaos-engine\\python"', powershell)

    def test_portable_installer_source_does_not_name_the_repository_profile(self):
        self._ni("shaft", module_source(INSTALLER).casefold())

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_default_distribution_installs_only_neutral_portable_payload.

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_catalog_distribution_cross_upgrade_keeps_host_token.

    def test_distributionless_legacy_manifest_upgrades_in_place(self):
        with _TmpConsumer() as project:
            _inst(project)
            manifest_file = project / _MAN_J
            manifest = _rj(manifest_file)
            manifest.pop("distribution")
            _wj(manifest_file, manifest)

            self._eq("legacy", _st(project)["distribution"])
            _inst(project, C2)
            upgraded = _st(project)
            self._eq("portable", upgraded["distribution"])
            self._eq(C2, upgraded["commit"])

    def test_repository_distribution_migrates_to_portable_7564(self):
        """#7564 riskiest assumption: retired repository rematerializes as portable.

        Red on main (distribution differs). Preserves hostToken; second run is idempotent.
        """
        with _TmpConsumer() as project:
            _inst(project)
            manifest_file = project / _MAN_J
            manifest = _rj(manifest_file)
            host_token = manifest["hostToken"]
            manifest["distribution"] = {"id": "repository", "policySha256": "0" * 64}
            _wt(manifest_file, json.dumps(manifest, indent=2, sort_keys=True) + "\n")

            self._ok(MODULE.migrates_to_default_distribution("repository", MODULE.DEFAULT_DISTRIBUTION, SOURCE))
            MODULE.install(project, SOURCE, C2, distribution=MODULE.DEFAULT_DISTRIBUTION)
            upgraded = _rj(manifest_file)
            self._eq("portable", upgraded["distribution"]["id"])
            self._eq(host_token, upgraded["hostToken"])
            self._eq(C2, upgraded["source"]["commit"])

            MODULE.install(project, SOURCE, C2, distribution=MODULE.DEFAULT_DISTRIBUTION)
            again = _rj(manifest_file)
            self._eq("portable", again["distribution"]["id"])
            self._eq(host_token, again["hostToken"])

    def test_unknown_retired_distribution_migrates_to_portable_7564(self):
        """Ids absent from the source catalog migrate like repository (#7564)."""
        with _TmpConsumer() as project:
            _inst(project)
            manifest_file = project / _MAN_J
            manifest = _rj(manifest_file)
            host_token = manifest["hostToken"]
            manifest["distribution"] = {"id": "pre-ce10-gone", "policySha256": "0" * 64}
            _wt(manifest_file, json.dumps(manifest, indent=2, sort_keys=True) + "\n")

            MODULE.install(project, SOURCE, C3, distribution=MODULE.DEFAULT_DISTRIBUTION)
            upgraded = _rj(manifest_file)
            self._eq("portable", upgraded["distribution"]["id"])
            self._eq(host_token, upgraded["hostToken"])

    def test_distribution_rejects_a_missing_profile_before_mutation(self):
        with _TDP() as root:
            source = _cs(root)
            project = root / "consumer"
            project.mkdir()
            catalog_path = manifest_path(source, "distributions.json")
            catalog = _rj(catalog_path)
            catalog["distributions"]["portable"]["profile"] = "missing"
            _wj(catalog_path, catalog)

            with self._rr(ValueError, "profile is incomplete"):
                MODULE.install(project, source, TEST_COMMIT)
            self._no((project / _CE).exists())

    def test_distribution_rejects_profile_traversal_before_mutation(self):
        with _TDP() as root:
            source = _cs(root)
            outside = root / "outside"
            outside.mkdir()
            for name in ("entrypoint.md", "profile.json"):
                _wt(outside / name, "{}")
            project = root / "consumer"
            project.mkdir()
            catalog_path = manifest_path(source, "distributions.json")
            catalog = _rj(catalog_path)
            catalog["distributions"]["portable"]["profile"] = "../../outside"
            _wj(catalog_path, catalog)

            with self._rr(ValueError, "policy is invalid"):
                MODULE.install(project, source, TEST_COMMIT)
            self._no((project / _CE).exists())

    def test_new_commit_can_harden_policy_without_changing_distribution(self):
        with _TDP() as root:
            source = _cs(root)
            project = root / "consumer"
            project.mkdir()
            MODULE.install(project, source, TEST_COMMIT)
            catalog_path = manifest_path(source, "distributions.json")
            catalog = _rj(catalog_path)
            catalog["distributions"]["portable"]["forbiddenTokens"].append("never-present-marker")
            _wj(catalog_path, catalog)

            MODULE.install(project, source, C2)

            manifest = _vi(project / _CE)
            self._eq("portable", manifest["distribution"]["id"])
            self._eq(C2, manifest["source"]["commit"])

    def test_full_status_reports_distribution_identity(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            self._eq("portable", _swd(project)["distribution"])

    def test_full_status_is_not_healthy_when_runtime_is_absent(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            result = _swd(project)

            self._eq("recovery-required", result["status"])
            self._eq("absent", result["dependencies"]["status"])
            self._in("components", result)
            self._eq("absent", result["components"]["tools"]["status"])

    def test_project_lock_closes_descriptor_when_stream_creation_fails(self):
        with _TDP() as project:
            with mock.patch.object(MODULE.os, "fdopen", side_effect=OSError("stream failed")):
                with mock.patch.object(MODULE.os, "close", wraps=MODULE.os.close) as close:
                    with self._rr(OSError, "stream failed"):
                        with MODULE.project_lock(project):
                            self.fail("lock unexpectedly acquired")
            close.assert_called_once()

    def test_clean_install_is_complete_and_manifest_bound(self):
        with _TD() as temporary:
            project = Path(temporary) / "consumer project"
            project.mkdir()

            completed = subprocess.run(  # nosec B603 - fixed interpreter and repository installer.
                [sys.executable, str(INSTALLER), "install", "--project", str(project), "--source", str(SOURCE), "--commit", TEST_COMMIT, "--skip-tools", ],
                capture_output=True, text=True, check=False,
            )

            self._eq(0, completed.returncode, completed.stderr)
            install_root = project / _CE
            manifest = _rj(install_root / "manifest.json")
            self._eq(1, manifest["schemaVersion"])
            self._eq(TEST_COMMIT, manifest["source"]["commit"])

            expected = {MODULE.payload_relative(SOURCE, path).as_posix(): sha256(path) for path in MODULE.source_files(SOURCE, "portable")}
            self._eq(expected, manifest["files"])
            for relative, digest in manifest["files"].items():
                self._eq(digest, sha256(install_root / relative), relative)

            self._no(any("__pycache__" in Path(relative).parts for relative in manifest["files"]))
            self._no(any(relative.endswith(".pyc") for relative in manifest["files"]))
            self._no((install_root / "__pycache__").exists())

    def test_portable_source_files_omit_origin_only_docs(self):
        relatives = [path.relative_to(SOURCE).as_posix() for path in MODULE.source_files(SOURCE, "portable")]

        self._no(any(relative == "assets/brand" or relative.startswith("assets/brand/") for relative in relatives))
        self._ni("docs/research.md", relatives)
        self._ni("docs/standalone.md", relatives)
        self._no(any(relative == "docs" or relative.startswith("docs/") for relative in relatives))
        self._ni("README.md", relatives)
        self._ok((SOURCE / "README.md").is_file())
        self._ok((SOURCE / "docs/standalone.md").is_file())
        self._ok(any(relative.startswith("schemas/memory-v5/") or relative.startswith("harness/schemas/memory-v5/") for relative in relatives))
        self._ni("INSTALL.md", relatives)
        self._ok(install_doc(SOURCE).is_file())
        self._no(any(relative.startswith("experiments/") for relative in relatives))
        self._ok((evals_experiments_root(SOURCE) / "harness-ab/procedure.md").is_file())
        self._in("LICENSE", relatives)

    def test_stage_loss_fails_before_publish(self):
        with _TmpConsumer() as project:
            real_copy = MODULE.shutil.copy2

            def copy_then_remove(source, destination):
                result = real_copy(source, destination)
                if Path(source).name == "README.md":
                    Path(destination).unlink()
                return result

            with mock.patch.object(MODULE.shutil, "copy2", side_effect=copy_then_remove):
                with self._rr(ValueError, "staged payload"):
                    _inst(project)

            self._no((project / _CE).exists())

    def test_installed_tree_is_rejected_as_a_source(self):
        with _TDP() as root:
            first, second = root / "first", root / "second"
            first.mkdir()
            second.mkdir()
            installed = MODULE.install(first, SOURCE, TEST_COMMIT)

            with self._rr(ValueError, "reserved manifest"):
                MODULE.install(second, installed, TEST_COMMIT)

            self._no((second / _CE).exists())

    def test_default_install_provisions_every_dependency_in_a_project_local_runtime(self):
        with _TD() as temporary:
            project = Path(temporary).resolve() / "consumer"
            project.mkdir()
            calls = []

            def provisioner(runtime, specification):
                calls.append((runtime, specification))
                return {"schemaVersion": 1}

            installed = _iwd(project, provisioner=provisioner)

            self._eq(project / _CE, installed)
            self._eq(project / _RT_DIR, calls[0][0])
            self._eq({"uv", "mempalace", "graphify", "memory"}, set(calls[0][1]["tools"]))
            self._no((installed / "__pycache__").exists())
            self._eq("healthy", _st(project)["status"])
            self._ok((project / _SK).is_file())
            self._ok((project / ".claude/skills/chaos-engine/SKILL.md").is_file())
            self._no((project / ".gemini/skills/chaos-engine/SKILL.md").is_file())
            self._ok((project / ".github/skills/chaos-engine/SKILL.md").is_file())
            self._ni("chaosengine-memory", (project / ".mcp.json").read_text())

    def test_public_install_repairs_a_missing_managed_tool_on_normal_upgrade(self):
        dependency_module = _load_dep()
        with _TmpConsumer() as project:
            provision = _dep_provision()
            _iwd(project, provisioner=provision, distribution="repository")
            graphify = Path(dependency_module.executable(project / f"{_RT_DIR}/bin", "graphify"))
            graphify.unlink()

            _iwd(project, provisioner=provision, distribution="repository")

            self._ok(graphify.is_file())
            self._eq("healthy", _swd(project)["dependencies"]["status"])

    def test_absent_core_recovery_removes_owned_links_without_following_targets(self):
        dependency_module = _load_dep()
        specification = dependency_module.load_specification(manifest_path(SOURCE, "dependencies.json"))
        with _TD() as temporary:
            runtime = Path(temporary) / _RT_DIR

            def runner(command, environment):
                del environment
                executable = Path(command[0])
                if command[1:3] == ["tool", "install"] and command[-1].startswith("graphifyy=="):
                    target = runtime / "uv-tools/graphifyy/bin/graphify"
                    _mk(target.parent)
                    _wt(target, "tool\n")
                    link = runtime / "bin/graphify"
                    _mk(link.parent)
                    self.symlink_or_skip(target, link)
                if not executable.exists() and executable.is_relative_to(runtime.parent):
                    _mk(executable.parent)
                    _wt(executable, "tool\n")
                return SimpleNamespace(stdout="tool 1.0\n", stderr="")

            dependency_module.repair(runtime, specification, runner=runner)
            removing = runtime.with_name(f"{runtime.name}.removing")
            runtime.replace(removing)

            MODULE.finalize_dependency_tombstone(removing)

            self._no(removing.exists())

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_real_controller_rollback_accepts_new_runtime_receipt.

    def test_status_reports_dependency_freshness_without_mutating_it(self):
        with _TmpConsumer() as project:
            old = datetime(2026, 8, 10, tzinfo=timezone.utc)
            _iwd(project, provisioner=_dep_provision(now=old))
            before = tree_digest(project / _RT_DIR)
            result = _swd(project)

            self._eq("stale", result["dependencies"]["freshness"])
            self._eq(before, tree_digest(project / _RT_DIR))

    def test_status_rejects_missing_host_adapter(self):
        # 2026.10.31.4: doctor/status must not short-circuit on host-adapter drift;
        # report recovery-required with CE_HOST_ADAPTER_DRIFT so other rows still appear.
        with _TmpConsumer() as project:
            _iwd_noop(project)
            (project / _SK).unlink()

            status = _swd(project)
            self._eq("recovery-required", status["status"])
            self._eq("recovery-required", status["hosts"]["status"])
            self._eq("CE_HOST_ADAPTER_DRIFT", status["hosts"]["code"])
            self._in("host adapter drift", status["hosts"]["detail"])
            self._eq("CE_HOST_ADAPTER_DRIFT", status["components"]["hosts"]["code"])

    def test_dependency_failure_compensates_only_a_core_published_by_this_call(self):
        with _TmpConsumer() as project:
            def fail(*args):
                del args
                raise RuntimeError("offline")

            with self._rr(RuntimeError, "offline"):
                _iwd(project, provisioner=fail)
            # #564: the core this call published stays so doctor can run.
            self._ok((project / f"{_CE}/install.py").is_file())
            self._eq(TEST_COMMIT, _st_c(project))

            _inst(project, C1)
            _inst(project)
            with self._rr(RuntimeError, "offline"):
                _iwd(project, provisioner=fail)
            self._eq(TEST_COMMIT, _st_c(project))

    def test_first_project_provision_failure_keeps_install_py_for_doctor(self):
        # #564: first project bootstrap must keep `.chaos-engine/install.py`.
        dependency_module = _load_dep()
        with _TmpConsumer() as project:
            def provision(runtime, specification):
                dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))
                raise RuntimeError("provision failed")

            with self._rr(RuntimeError, "provision failed"):
                _iwd(project, provisioner=provision)

            self._ok((project / _CE / "install.py").is_file())
            self._no((project / _RT_DIR).exists())
            self._in("status", _dwd(project))

    def test_nullable_legacy_receipt_preflight_blocks_before_core_or_account_setup(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            hosts = _hosts(project)
            receipt, _ = hosts.read_receipt(project)
            legacy_path = ".grok/hooks/lifecycle.json"
            receipt["before"][legacy_path] = None
            receipt["after"][legacy_path] = None
            (project / legacy_path).unlink()
            _wt(project / legacy_path, "unexpected\n")
            (project / _HST_J).write_bytes(hosts.receipt_bytes(receipt, project))

            account_setup = mock.Mock()
            controller = SimpleNamespace(install_account_dependencies=account_setup)
            with _pm("load_dependency_controller", return_value=controller):
                with _pm("install") as core_install:
                    with self._rr(ValueError, "host adapter drift"):
                        _iwd(project, C2)

            core_install.assert_not_called()
            account_setup.assert_not_called()
            self._no((project / "graphify-out").exists())
            self._no((project / ".agents/skills/graphify").exists())

    def test_receipt_preflight_allows_a_legacy_core_binding_mismatch(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            hosts = _hosts(project)
            receipt, _ = hosts.read_receipt(project)
            receipt["coreCommit"] = "7" * 40
            (project / _HST_J).write_bytes(hosts.receipt_bytes(receipt, project))
            specification = _dep_spec()
            account_setup = mock.Mock(return_value={"commands": {name: str(Path(sys.executable).resolve()) for name in ("python3", "node", "memory-mcp", "mempalace-mcp")}})
            controller = SimpleNamespace(load_specification=lambda _path: specification, install_account_dependencies=account_setup)
            with _pm("load_dependency_controller", return_value=controller):
                with _pm("install", wraps=MODULE.install) as core_install:
                    _iwd(project, C2)

            core_install.assert_called_once()
            account_setup.assert_called_once_with(project.resolve(), specification)
            repaired, _ = hosts.read_receipt(project)
            self._eq(C2, repaired["coreCommit"])

    def test_receipt_preflight_rejects_tampering_before_core_or_account_setup(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            receipt_path = project / _HST_J
            receipt_path.write_bytes(receipt_path.read_bytes().replace(b"installed", b"tampered", 1))

            account_setup = mock.Mock()
            controller = SimpleNamespace(install_account_dependencies=account_setup)
            with _pm("load_dependency_controller", return_value=controller):
                with _pm("install") as core_install:
                    with self._rr(ValueError, "integrity drift"):
                        _iwd(project, C2)

            core_install.assert_not_called()
            account_setup.assert_not_called()

    def test_post_setup_host_failure_restores_exact_project_setup_outputs(self):
        with _TmpConsumer() as project:
            specification = _dep_spec()
            for rel, body in (
                (".agents/skills/graphify/user.txt", "keep graphify\n"),
                ("graphify-out/user.txt", "keep graph\n"),
                (".memory/config.json", "keep memory\n"),
                (f"{_PAL}/user.txt", "keep palace\n"),
            ):
                _mk((project / rel).parent)
                _wt(project / rel, body)
            _wt(project / "mempalace.yaml", "wing: keep\n")

            def install_account_dependencies(target, _specification):
                _wt(target / _DEP_J, "new receipt\n")
                for rel, body in (
                    (".agents/skills/graphify/SKILL.md", "generated\n"),
                    ("graphify-out/graph.json", "{}\n"),
                    (".memory/config.json", "{}\n"),
                ):
                    _mk((target / rel).parent)
                    _wt(target / rel, body)
                _mk(target / _PAL)
                (target / _PAL / "sqlite_exact.sqlite3").write_bytes(b"SQLite format 3\\x00")
                _wt(target / "mempalace.yaml", "wing: generated\n")
                return {"commands": {}}

            controller = SimpleNamespace(load_specification=lambda _path: specification, install_account_dependencies=install_account_dependencies)
            original_load = _lic()
            fail_once = True

            def load_with_post_setup_failure(installed_root, name):
                nonlocal fail_once
                loaded = original_load(installed_root, name)
                if name == "hosts" and fail_once:
                    fail_once = False
                    def fail_after_foreign_graphify_update(*_args, **_kwargs):
                        _wt(project / "graphify-out/concurrent.json", '{"user":true}\n')
                        raise RuntimeError("host install failed")

                    loaded.install = mock.Mock(side_effect=fail_after_foreign_graphify_update)
                return loaded

            with _pm("load_dependency_controller", return_value=controller):
                with _pm("load_installed_controller", side_effect=load_with_post_setup_failure):
                    with self._rr(RuntimeError, "host install failed"):
                        _iwd(project)

            for relative in (_DEP_J, ".agents/skills/graphify/SKILL.md", "graphify-out/graph.json"):
                self._no((project / relative).exists(), relative)
            self._eq("keep graphify\n", _rt(project / ".agents/skills/graphify/user.txt"))
            self._eq("keep graph\n", _rt(project / "graphify-out/user.txt"))
            self._eq('{"user":true}\n', _rt(project / "graphify-out/concurrent.json"))
            self._eq("{}\n", _rt(project / ".memory/config.json"))
            self._eq(b"SQLite format 3\\x00", (project / _PAL / "sqlite_exact.sqlite3").read_bytes())
            # #7465: initialize_account_project_palace merges owned excludes into the
            # LIVE_PERSISTENT yaml; host-failure restore must leave that merge in place.
            yaml_text = _rt(project / "mempalace.yaml")
            self._ok(yaml_text.startswith("wing: generated\n"), yaml_text)
            self._in("exclude_patterns:", yaml_text)
            self._in(".chaos-engine/**", yaml_text)
            # First-install provision/host failure keeps portable core for self-heal (#5629/#5630).
            self._ok((project / _CE).exists())
            self._ok((project / f"{_CE}/install.py").is_file())

    def test_keyboard_interrupt_skips_install_compensation(self):
        with _TmpConsumer() as project:
            def interrupt(*_args, **_kwargs):
                raise KeyboardInterrupt()

            with _pm("uninstall", wraps=MODULE.uninstall) as uninstall:
                with _pm("rollback", wraps=MODULE.rollback) as rollback:
                    with self.assertRaises(KeyboardInterrupt):
                        _iwd(project, provisioner=interrupt)
                    uninstall.assert_not_called()
                    rollback.assert_not_called()
            self._ok((project / _CE).is_dir())
            self._eq(TEST_COMMIT, _st_c(project))

    def test_keyboard_interrupt_skips_uninstall_compensation(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            original_hosts = _lic()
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

            with _pm("load_installed_controller", side_effect=load_hosts):
                with _pm("uninstall", side_effect=KeyboardInterrupt()):
                    with self.assertRaises(KeyboardInterrupt):
                        _uwd(project)

            self._eq([], cancelled)
            self._ok((project / _CE).is_dir())
            self._eq(TEST_COMMIT, _st_c(project))

    def test_initializer_failure_removes_only_runtime_created_by_install(self):
        with _TmpConsumer() as project:
            original_load = _lic()

            def load_with_failure(installed_root, name):
                controller = original_load(installed_root, name)
                if name == "hosts":
                    controller.initialize_mempalace_runtime = mock.Mock(side_effect=RuntimeError("initialization failed"))
                return controller

            with _pm("load_installed_controller", side_effect=load_with_failure):
                with self._rr(RuntimeError, "initialization failed"):
                    _iwd(project, provisioner=_dep_provision())

            self._no((project / _RT_DIR).exists())

    def test_initializer_failure_preserves_preexisting_verified_runtime(self):
        dependency_module = _load_dep()
        with _TmpConsumer() as project:
            runtime = project / _RT_DIR
            specification = dependency_module.load_specification(manifest_path(SOURCE, "dependencies.json"))
            dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))
            before = tree_digest(runtime)
            original_load = _lic()

            def load_with_failure(installed_root, name):
                controller = original_load(installed_root, name)
                if name == "hosts":
                    controller.initialize_mempalace_runtime = mock.Mock(side_effect=RuntimeError("initialization failed"))
                return controller

            with _pm("load_installed_controller", side_effect=load_with_failure):
                with self._rr(RuntimeError, "initialization failed"):
                    _iwd_noop(project)

            self._eq(before, tree_digest(runtime))

    def test_failed_update_restores_the_previous_host_generation(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            _iwd_noop(project)
            before_receipt = (project / _HST_J).read_bytes()
            before_adapter = (project / _SK).read_bytes()
            changed_source = _changed_hosts_src(Path(temporary))

            with self._rr(RuntimeError, "offline"):
                _iwd(project, C2, changed_source, provisioner=lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("offline")))

            self._eq(TEST_COMMIT, _st_c(project))
            self._eq(before_receipt, (project / _HST_J).read_bytes())
            self._eq(before_adapter, (project / _SK).read_bytes())

    def test_failed_host_compensation_does_not_skip_core_rollback(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            _iwd_noop(project)
            changed_source = _changed_hosts_src(Path(temporary))

            def fail_after_host_update(*_args, **_kwargs):
                _wt(project / "AGENTS.md", "concurrent edit\n")
                raise RuntimeError("offline")

            with self._rr(ValueError, "host adapter drift"):
                _iwd(project, C2, changed_source, provisioner=fail_after_host_update)

            self._eq(TEST_COMMIT, _st_c(project))

    def test_public_rollback_restores_the_matching_host_generation(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            _iwd_noop(project)
            old_adapter = (project / _SK).read_bytes()
            _iwd_noop(project, C2, _changed_hosts_src(Path(temporary)))

            with legacy_dependency_controller_fixture():
                _rb(project, provisioner=_noop)

            self._eq(TEST_COMMIT, _swd(project)["commit"])
            self._eq(old_adapter, (project / _SK).read_bytes())

    def test_public_rollback_resumes_the_recorded_target_generation_after_core_swap(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            _cross_rb_setup(project, Path(temporary), rewrite=True)

            with legacy_dependency_controller_fixture():
                _rb(project, provisioner=_noop)

            self._eq(TEST_COMMIT, _swd(project)["commit"])
            self._no(project.joinpath(MODULE.CROSS_ROLLBACK_JOURNAL_NAME).exists())

    def test_status_reports_recovery_during_cross_resource_rollback(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            _cross_rb_setup(project, Path(temporary))

            result = _swd(project)

            self._eq("recovery-required", result["status"])
            self._eq("recovery-required", result["hosts"]["status"])

    def test_cross_rollback_journal_scratch_recovers_and_swapped_intent_is_rejected(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            _iwd_noop(project)
            changed_source = copy_source(Path(temporary) / "changed")
            _iwd_noop(project, C2, changed_source)
            journal = MODULE.write_cross_rollback_journal(project, TEST_COMMIT, C2)
            journal.write_bytes(journal.read_bytes()[:17])
            recovered = MODULE.read_cross_rollback_journal(project)
            self._eq(TEST_COMMIT, recovered["desiredCommit"])
            self._ok(journal.exists())

            value = _rj(journal)
            value["desiredCommit"], value["priorCommit"] = value["priorCommit"], value["desiredCommit"]
            body = {key: item for key, item in value.items() if key != "integritySha256"}
            value["integritySha256"] = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            _wj(journal, value)

            with self._rr(ValueError, "not authenticated"):
                _rb(project, provisioner=_noop)

    def test_cross_rollback_recovery_never_executes_a_drifted_controller(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            MODULE.write_cross_rollback_journal(project, TEST_COMMIT, C2)
            marker = project / "controller-executed.txt"
            hosts = project / MODULE.INSTALL_DIRECTORY / "runtime/hosts.py"
            _wt(hosts, f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n")

            with self._rr(ValueError, "ownership drift"):
                MODULE.read_cross_rollback_journal(project)

            self._no(marker.exists())

    def test_completed_rollback_with_only_receipt_intent_finishes_cleanup(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            _cross_rb_setup(project, Path(temporary))
            _hosts(project).install(project, core_commit=TEST_COMMIT)
            transaction = project / MODULE.CROSS_ROLLBACK_JOURNAL_NAME
            (transaction / "journal.json").unlink()
            transaction.rmdir()

            with legacy_dependency_controller_fixture():
                _rb(project, provisioner=_noop)

            self._eq(TEST_COMMIT, _swd(project)["commit"])

    def test_cross_rollback_journal_does_not_require_hard_links(self):
        with _TmpConsumer() as project:
            _iwd_noop(project)
            _hosts(project).set_rollback_intent(project, C2, TEST_COMMIT)
            with mock.patch.object(MODULE.os, "link", side_effect=OSError("unsupported")):
                journal = MODULE.write_cross_rollback_journal(project, C2, TEST_COMMIT)

            self._ok(journal.is_file())

    def test_dependency_failure_does_not_delete_a_concurrent_core_update(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            changed_source = copy_source(Path(temporary) / "changed")
            _wt(_harness_tree(changed_source) / "references/roles.md", "changed\n")

            def interleave(runtime, specification):
                del runtime, specification
                MODULE.install(project, changed_source, C2)
                raise RuntimeError("offline")

            with _pm("PROJECT_LOCK_WAIT_SECONDS", 0):
                with self._rr(RuntimeError, "already running"):
                    _iwd(project, provisioner=interleave)

            # The locked concurrent install never published. #564 keeps this call's core.
            self._ok((project / f"{_CE}/install.py").is_file())
            self._eq(TEST_COMMIT, _st_c(project))

    def test_default_uninstall_removes_an_owned_dependency_runtime(self):
        with _TmpConsumer() as project:
            _iwd(project, provisioner=_dep_provision())
            _uwd(project)

            self._no((project / _CE).exists())
            self._no((project / _RT_DIR).exists())

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_lifecycle_install_upgrade_uninstall_restores_the_exact_tree.

    def test_default_uninstall_restores_host_files_and_configs(self):
        with _TmpConsumer() as project:
            (project / "AGENTS.md").write_bytes(b"user instructions\r\n")
            _wt(project / ".mcp.json", json.dumps({"mcpServers": {"other": {"command": "other"}}}) + "\n")
            before_agents = (project / "AGENTS.md").read_bytes()
            before_mcp = (project / ".mcp.json").read_bytes()

            _iwd_noop(project)
            _uwd(project)

            self._eq(before_agents, (project / "AGENTS.md").read_bytes())
            self._eq(before_mcp, (project / ".mcp.json").read_bytes())
            self._no((project / _HST_J).exists())
            self._no((project / _SK).exists())

    def test_uninstall_checks_restored_images_before_unwiring_chaos_only_hooks(self):
        # A chaos-only .agents/hooks.json recorded as the before image is restored
        # by prepare, then unlinked by unwire. The byte check must run first.
        with _TmpConsumer() as project:
            _iwd_noop(project)
            hosts = _hosts(project)
            receipt, raw = hosts.read_receipt(project)
            after = receipt["after"][".agents/hooks.json"]
            self.assertIsInstance(after, str)
            document = json.loads(base64.b64decode(after))
            self._eq({"chaos-engine"}, set(document))
            receipt["before"][".agents/hooks.json"] = after
            hosts.write_receipt(project, receipt, raw)

            _uwd(project)

            self._no((project / _CE).exists())
            self._no((project / _HST_J).exists())

    def test_core_uninstall_collision_is_preflighted_before_runtime_removal(self):
        with _TmpConsumer() as project:
            _iwd(project, provisioner=_dep_provision())
            _wt(project / MODULE.UNINSTALL_ARCHIVE_NAME, "mine")
            with self._rr(ValueError, "archive"):
                _uwd(project)

            self._ok((project / _CE).exists())
            self._ok((project / _RT_DIR).exists())

    def test_uninstall_never_executes_a_drifted_dependency_controller(self):
        with _TmpConsumer() as project:
            installed = _inst(project)
            sentinel = project / "executed.txt"
            controller = installed / "runtime/dependencies.py"
            _wt(controller, _rt(controller) + f"\nfrom pathlib import Path\nPath({str(sentinel)!r}).write_text('executed')\n")

            with self._rr(ValueError, "ownership drift"):
                _uwd(project)

            self._no(sentinel.exists())

    def test_late_core_uninstall_failure_restores_prepared_runtime(self):
        with _TmpConsumer() as project:
            _iwd(project, provisioner=_dep_provision())
            with _pm("uninstall", side_effect=RuntimeError("changed")):
                with self._rr(RuntimeError, "changed"):
                    _uwd(project)

            self._ok((project / _CE).exists())
            self._ok((project / _RT_DIR).exists())
            self._no((project / f"{_RT_DIR}.removing").exists())

    def test_dependency_cancel_failure_does_not_skip_host_cancel(self):
        with _TmpConsumer() as project:
            _iwd(project, provisioner=_dep_provision())
            real_controller = MODULE.load_dependency_controller(project / _CE)
            real_controller.cancel_remove = mock.Mock(side_effect=RuntimeError("cancel failed"))
            with _pm("load_dependency_controller", return_value=real_controller):
                with _pm("uninstall", side_effect=RuntimeError("core failed")):
                    with self.assertRaises(Exception):
                        _uwd(project)

            self._eq("healthy", _hosts(project).verify(project, core_commit=TEST_COMMIT)["status"])

    def test_absent_core_retry_finishes_owned_runtime_and_tombstone(self):
        dependency_module = _load_dep()
        with _TmpConsumer() as project:
            specification = dependency_module.load_specification(manifest_path(SOURCE, "dependencies.json"))
            runtime = project / _RT_DIR
            dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))
            removing = project / f"{_RT_DIR}.removing"
            shutil.copytree(runtime, removing)

            _uwd(project)

            self._no(runtime.exists())
            self._no(removing.exists())

    def test_absent_core_retry_respects_the_dependency_runtime_lock(self):
        dependency_module = _load_dep()
        with _TmpConsumer() as project:
            specification = dependency_module.load_specification(manifest_path(SOURCE, "dependencies.json"))
            runtime = project / _RT_DIR
            dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))

            with dependency_module.runtime_lock(runtime):
                with self._rr(RuntimeError, "already running"):
                    _uwd(project)

            self._ok(runtime.exists())

    def test_absent_core_invalid_journal_fails_before_runtime_removal(self):
        dependency_module = _load_dep()
        with _TmpConsumer() as project:
            specification = dependency_module.load_specification(manifest_path(SOURCE, "dependencies.json"))
            runtime = project / _RT_DIR
            dependency_module.repair(runtime, specification, runner=ChaosEngineDependenciesRunner(runtime))
            _wt(project / MODULE.JOURNAL_NAME, "{invalid")

            with self._rr(ValueError, "journal"):
                _uwd(project)

            self._ok(runtime.exists())

    def test_absent_core_with_unprepared_hosts_fails_before_runtime_removal(self):
        with _TmpConsumer() as project:
            runtime = project / _RT_DIR
            _iwd(project, provisioner=_dep_provision())
            shutil.rmtree(project / _CE)

            with self._rr(ValueError, "host removal"):
                _uwd(project)

            self._ok(runtime.exists())
            self._ok((project / _HST_J).exists())

    def test_source_and_project_trees_must_be_disjoint(self):
        with _TDP() as root:
            source = _cs(root)
            nested_project = source / "consumer"
            nested_project.mkdir()
            with self._rr(ValueError, "disjoint"):
                MODULE.install(nested_project, source, TEST_COMMIT)
            with self._rr(ValueError, "disjoint"):
                MODULE.install(source, source, TEST_COMMIT)
            outer_project = root / "outer-project"
            outer_project.mkdir()
            nested_source = copy_source(outer_project / "portable-source")
            with self._rr(ValueError, "disjoint"):
                MODULE.install(outer_project, nested_source, TEST_COMMIT)

    def test_status_and_same_commit_install_are_read_only(self):
        with _TD() as temporary:
            project = Path(temporary) / "مشروع consumer"
            project.mkdir()
            installed = _inst(project)
            before = tree_digest(project)

            status = _st(project)
            same = _inst(project)

            self._eq("healthy", status["status"])
            self._eq(TEST_COMMIT, status["commit"])
            self._eq(installed, same)
            self._eq(before, tree_digest(project))
            self._no((project / _BK).exists())

    def test_update_and_rollback_swap_only_verified_trees(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            old_digest = tree_digest(MODULE.install(project, source, TEST_COMMIT))
            _wt(_harness_tree(source) / "profiles/README.md", "updated\n")

            MODULE.install(project, source, C2)
            self._ne(old_digest, tree_digest(project / _CE))
            self._eq(C2, _st_c(project))

            _rb(project)
            self._eq(old_digest, tree_digest(project / _CE))
            self._eq(TEST_COMMIT, _st_c(project))

    def test_content_drift_repairs_on_update_and_still_rejects_uninstall(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            installed = MODULE.install(project, source, TEST_COMMIT)
            _wt(installed / "profiles/README.md", "user edit\n")

            with self._rr(ValueError, "drift"):
                _un(project)

            MODULE.install(project, source, C2)

            repaired = project / _CE
            self._ne("user edit\n", _rt(repaired / "profiles/README.md"))
            _vi(repaired)
            self._eq(C2, _st_c(project))
            self._no_bk(project)
            self._ok(installed.exists())

    def test_crlf_drifted_install_upgrades_to_clean_payload(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            installed = MODULE.install(project, source, TEST_COMMIT)
            host_token = _rj(installed / "manifest.json")["hostToken"]
            for path in installed.rglob("*"):
                if path.is_file():
                    path.chmod(path.stat().st_mode | 0o200)
                    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))

            with self._rr(ValueError, "ownership drift"):
                _vi(installed)

            MODULE.install(project, source, C2)

            repaired = project / _CE
            _vi(repaired)
            manifest = _rj(repaired / "manifest.json")
            self._eq(host_token, manifest["hostToken"])
            self._eq(C2, manifest["source"]["commit"])
            self._ni(b"\r\n", (repaired / "profiles/README.md").read_bytes())
            self._no_bk(project)

    def test_generated_python_cache_is_not_ownership_drift(self):
        with _TmpConsumer() as project:
            installed = _inst(project)
            cache = installed / "__pycache__"
            cache.mkdir()
            (cache / "hosts.cpython-314.pyc").write_bytes(b"generated")
            before = tree_digest(project)

            _vi(installed)
            same = _inst(project)

            self._eq(installed, same)
            self._eq(before, tree_digest(project))
            self._ok((cache / "hosts.cpython-314.pyc").is_file())

    def test_repair_install_never_executes_a_drifted_controller(self):
        with _TmpConsumer() as project:
            installed = _inst(project)
            sentinel = project / "executed.txt"
            for name in ("runtime/hosts.py", "runtime/dependencies.py"):
                controller = installed / name
                _wt(controller, _rt(controller) + f"\nfrom pathlib import Path\nPath({str(sentinel)!r}).write_text('executed')\n")

            _iwd_noop(project, C2)

            self._no(sentinel.exists())
            _vi(project / _CE)
            self._eq(C2, _st_c(project))
            self._no_bk(project)

    def test_invalid_manifest_tree_is_replaced_on_install(self):
        with _TmpConsumer() as project:
            leftover = project / _CE
            leftover.mkdir()
            _wt(leftover / "leftover.txt", "junk\n")

            _inst(project)

            repaired = project / _CE
            self._no((repaired / "leftover.txt").exists())
            _vi(repaired)
            self._eq(TEST_COMMIT, _st_c(project))
            self._no_bk(project)

    def test_content_drift_repair_ignores_link_in_the_project_path(self):
        with _TD() as temporary:
            project = Path(temporary) / "linkage-app"
            project.mkdir()
            installed = _inst(project)
            _wt(installed / "profiles/README.md", "user edit\n")

            _inst(project, C2)

            _vi(project / _CE)
            self._eq(C2, _st_c(project))
            self._no_bk(project)

    def test_rollback_never_executes_a_drifted_controller(self):
        with _TmpConsumer() as project:
            installed = _inst(project)
            sentinel = project / "executed.txt"
            controller = installed / "runtime/hosts.py"
            _wt(controller, _rt(controller) + f"\nfrom pathlib import Path\nPath({str(sentinel)!r}).write_text('executed')\n")

            with self._rr(ValueError, "ownership drift"):
                _rb(project)

            self._no(sentinel.exists())
            self._ok(installed.exists())

    def test_failed_repair_publish_is_retryable(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            installed = MODULE.install(project, source, TEST_COMMIT)
            _wt(installed / "profiles/README.md", "user edit\n")
            _wt(_harness_tree(source) / "profiles/README.md", "updated\n")
            real_replace = os.replace

            def fail_stage_publish(path, destination):
                if Path(path).name.startswith(".chaos-engine-stage-") and Path(destination) == installed:
                    raise OSError("injected")
                return real_replace(path, destination)

            with mock.patch.object(os, "replace", side_effect=fail_stage_publish):
                with self._rr(OSError, "injected"):
                    MODULE.install(project, source, C2)

            MODULE.install(project, source, C2)

            _vi(project / _CE)
            self._eq(C2, _st_c(project))
            self._no((project / _TX).exists())
            self._no_bk(project)

    def test_update_recovery_discards_a_drifted_displaced_tree(self):
        with _TDP() as root:
            project, other = root / "consumer", root / "other"
            project.mkdir()
            other.mkdir()
            _inst(project)
            _inst(other)
            drifted = other / _CE
            _wt(drifted / "profiles/README.md", "user edit\n")
            MODULE.write_journal(project, "update", C2)
            drifted.replace(project / MODULE.NEXT_BACKUP_NAME)

            MODULE.recover_transaction(project)

            _vi(project / _CE)
            self._no((project / MODULE.NEXT_BACKUP_NAME).exists())
            self._no((project / MODULE.BACKUP_NAME).exists())
            self._eq(TEST_COMMIT, _st_c(project))

    def test_update_recovery_restores_verified_displaced_over_drifted_target(self):
        with _TDP() as root:
            project, other = root / "consumer", root / "other"
            project.mkdir()
            other.mkdir()
            _inst(project)
            _inst(other)
            _wt(project / _CE / "profiles/README.md", "user edit\n")
            MODULE.write_journal(project, "update", C2)
            (other / _CE).replace(project / MODULE.NEXT_BACKUP_NAME)

            MODULE.recover_transaction(project)

            _vi(project / _CE)
            self._no((project / MODULE.NEXT_BACKUP_NAME).exists())
            self._eq(TEST_COMMIT, _st_c(project))

    def test_failed_publish_restores_last_known_good(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            installed = MODULE.install(project, source, TEST_COMMIT)
            before = tree_digest(installed)
            _wt(_harness_tree(source) / "profiles/README.md", "updated\n")

            real_replace = os.replace

            def fail_stage_publish(path, destination):
                if Path(path).name.startswith(".chaos-engine-stage-") and Path(destination) == installed:
                    raise OSError("injected")
                return real_replace(path, destination)

            with mock.patch.object(os, "replace", side_effect=fail_stage_publish):
                with self._rr(OSError, "injected"):
                    MODULE.install(project, source, C2)

            self._eq(before, tree_digest(installed))
            self._eq(TEST_COMMIT, _st_c(project))

    def test_exclusive_lock_rejects_a_concurrent_operation(self):
        with _TmpConsumer() as project:
            with MODULE.project_lock(project):
                with self._rr(RuntimeError, "already running") as raised:
                    with MODULE.project_lock(project, wait_seconds=0):
                        self.fail("contended lock was acquired")
            message = str(raised.exception)
            self._in("fix-next:", message)
            self._in("do not delete `.chaos-engine.lock`", message)
            if Path("/proc/locks").is_file():
                self._in(f"pid={os.getpid()}", message)

    def test_lock_holders_match_overlayfs_device_mismatch_by_open_fd(self):
        """Containers on overlayfs: /proc/locks dev differs from st_dev; confirm via fd."""
        with _TD() as temporary:
            lock = Path(temporary) / ".chaos-engine.lock"
            _wt(lock, "")
            inode = lock.stat().st_ino
            locks = f"1: FLOCK  ADVISORY  WRITE 4242 ff:ff:{inode} 0 EOF\n2: FLOCK  ADVISORY  WRITE 5151 ff:ff:{inode} 0 EOF\n"
            holders = MODULE.linux_flock_holders(lock, locks_text=locks, cmdline_by_pid={4242: "python3 install.py"}, fd_paths_by_pid={4242: [str(lock)], 5151: ["/elsewhere"]})
            self._eq([4242], [pid for pid, _cmd, _elapsed in holders])

    def test_project_lock_waits_then_acquires_after_release(self):
        """#6019: transient dual-op lock should wait instead of failing Install core."""
        import threading
        import time as time_module

        with _TmpConsumer() as project:
            held, released, acquired, errors = threading.Event(), threading.Event(), threading.Event(), []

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

            thread_holder, thread_waiter = threading.Thread(target=holder), threading.Thread(target=waiter)
            thread_holder.start()
            # #6325: never start the waiter before the holder owns the lock; a
            # loaded runner can schedule the holder later than any fixed sleep.
            self._ok(held.wait(timeout=5))
            thread_waiter.start()
            time_module.sleep(0.1)
            self._no(acquired.is_set())
            released.set()
            thread_holder.join(timeout=5)
            thread_waiter.join(timeout=5)
            self._eq([], errors)
            self._ok(acquired.is_set())

    def test_project_lock_waits_out_a_creator_still_writing_the_magic(self):
        """#6328: a reader racing the creator's write must not report a lock collision."""
        import threading

        with _TmpConsumer() as project:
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
            self._ok(acquired)
            self._eq(MODULE.LOCK_MAGIC, lock.read_bytes())

    def test_project_lock_still_rejects_foreign_contents_at_once(self):
        """#6328: only an empty or partial magic is waited out; foreign bytes fail fast."""
        import time as time_module

        with _TmpConsumer() as project:
            lock = project / MODULE.LOCK_NAME
            lock.write_bytes(b"someone-else\n")
            started = time_module.monotonic()
            with self._rr(ValueError, "lock collision"):
                with MODULE.project_lock(project, wait_seconds=5):
                    pass
            self.assertLess(time_module.monotonic() - started, 1.0)
            self._eq(b"someone-else\n", lock.read_bytes())

    def test_dependency_lock_waits_out_a_creator_still_writing_the_magic(self):
        """#6328: the dependency-runtime lock shares the same partial-magic window."""
        import threading

        with _TD() as temporary:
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
            self._ok(acquired)
            self._eq(MODULE.DEPENDENCY_LOCK_MAGIC, lock.read_bytes())

    def test_format_lock_holder_detail_includes_pid_and_truncates_cmdline(self):
        detail = MODULE.format_lock_holder_detail([(4242, "python3 " + ("x" * 200), "12s"), (7, "", None), ])
        self._in("pid=4242", detail)
        self._in("elapsed=12s", detail)
        self._in("cmdline=", detail)
        self._in("...", detail)
        self.assertLessEqual(len(detail), 400)
        self._in("pid=7", detail)
        self._eq("", MODULE.format_lock_holder_detail([]))

    @unittest.skipUnless(hasattr(os, "major"), "st_dev major/minor split is POSIX-only")
    def test_linux_flock_holders_parses_hex_maj_min_from_proc_locks(self):
        with _TD() as temporary:
            lock_path = Path(temporary) / ".chaos-engine.lock"
            lock_path.write_bytes(MODULE.LOCK_MAGIC)
            named = os.stat(lock_path, follow_symlinks=False)
            identity = f"{os.major(named.st_dev):x}:{os.minor(named.st_dev):02x}:{named.st_ino}"
            holders = MODULE.linux_flock_holders(
                lock_path,
                locks_text=f"1: FLOCK  ADVISORY  WRITE 424242 {identity} 0 EOF\n2: FLOCK  ADVISORY  WRITE 7 0:0:1 0 EOF\n",
                cmdline_by_pid={424242: "python3 .chaos-engine/install.py doctor"},
            )
            self._eq([(424242, "python3 .chaos-engine/install.py doctor", None)], holders)

    def test_lock_busy_message_uses_injected_holders_and_empty_race_guidance(self):
        with _TD() as temporary:
            lock_path = Path(temporary) / ".chaos-engine.lock"
            lock_path.write_bytes(MODULE.LOCK_MAGIC)
            with_holders = MODULE.lock_busy_message("ChaosEngine operation", lock_path, holders=[(99901, "python3 .chaos-engine/install.py doctor", "3s")])
            self._in("pid=99901", with_holders)
            self._in("install.py doctor", with_holders)
            self._in("fix-next:", with_holders)
            self._in("do not delete `.chaos-engine.lock`", with_holders)
            empty = MODULE.lock_busy_message("ChaosEngine operation", lock_path, holders=[])
            self._in("already running", empty)
            self._ni("holder(s):", empty)
            self._in("fix-next:", empty)
            self._in("do not run install one-liner in parallel", empty)

    def test_uninstall_removes_only_a_verified_install(self):
        with _TmpConsumer() as project:
            keep = project / "keep.txt"
            _wt(keep, "user\n")
            _inst(project)

            _un(project)

            self._no((project / _CE).exists())
            self._eq("user\n", _rt(keep))

    def test_retry_recovers_a_crash_moved_tree_before_staging(self):
        with _TmpConsumer() as project:
            installed = _inst(project)
            before = tree_digest(installed)
            installed.replace(project / _BK)
            MODULE.write_journal(project, "update", C2)

            with mock.patch.object(MODULE.shutil, "copy2", side_effect=OSError("injected")):
                with self._rr(OSError, "injected"):
                    _inst(project, C2)

            self._eq(before, tree_digest(project / _CE))

    def test_rollback_second_swap_failure_preserves_both_verified_trees(self):
        with _TD() as temporary:
            root = Path(temporary).resolve()
            project = root / "consumer"
            project.mkdir()
            source = _cs(root)
            MODULE.install(project, source, TEST_COMMIT)
            _wt(_harness_tree(source) / "profiles/README.md", "updated\n")
            MODULE.install(project, source, C2)
            real_replace = Path.replace
            def fail_second_swap(path, destination):
                if path == project / _BK and destination == project / _CE:
                    raise OSError("injected second swap")
                return real_replace(path, destination)

            with mock.patch.object(Path, "replace", autospec=True, side_effect=fail_second_swap):
                with self._rr(OSError, "second swap"):
                    _rb(project)

            MODULE.recover_transaction(project)
            self._eq(C2, _st_c(project))
            self._ok((project / _BK).exists())

    def test_uninstall_is_absent_noop_and_removes_recovery_after_success(self):
        with _TmpConsumer() as project:
            _un(project)
            installed = _inst(project)
            before = tree_digest(installed)

            _un(project)

            self._no(installed.exists())
            self._no((project / _BK).exists())
            self._ok(before)

    def test_failed_third_update_preserves_the_existing_rollback_point(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            MODULE.install(project, source, TEST_COMMIT)
            _wt(_harness_tree(source) / "profiles/README.md", "v2\n")
            MODULE.install(project, source, C2)
            rollback_before = tree_digest(project / _BK)
            _wt(_harness_tree(source) / "profiles/README.md", "v3\n")

            with _pm("publish_staged_tree", side_effect=OSError("injected")):
                with self._rr(OSError, "injected"):
                    MODULE.install(project, source, C3)

            self._eq(C2, _st_c(project))
            self._eq(rollback_before, tree_digest(project / _BK))

    def test_partial_obsolete_backup_cleanup_does_not_brick_recovery(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            MODULE.install(project, source, TEST_COMMIT)
            _wt(_harness_tree(source) / "profiles/README.md", "v2\n")
            MODULE.install(project, source, C2)
            _wt(_harness_tree(source) / "profiles/README.md", "v3\n")
            real_rmtree = MODULE.shutil.rmtree

            def fail_obsolete(path, *args, **kwargs):
                if Path(path).name == ".chaos-engine.backup.old":
                    raise OSError("obsolete cleanup")
                return real_rmtree(path, *args, **kwargs)

            with mock.patch.object(MODULE.shutil, "rmtree", side_effect=fail_obsolete):
                with self._rr(OSError, "obsolete cleanup"):
                    MODULE.install(project, source, C3)

            MODULE.recover_transaction(project)
            self._eq(C3, _st_c(project))
            _rb(project)
            self._eq(C2, _st_c(project))

    def test_update_rejects_obsolete_backup_collision_before_publish(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            MODULE.install(project, source, TEST_COMMIT)
            _wt(_harness_tree(source) / "profiles/README.md", "v2\n")
            MODULE.install(project, source, C2)
            collision = project / ".chaos-engine.backup.old"
            collision.mkdir()
            _wt(collision / "mine.txt", "mine\n")
            before = tree_digest(project / _CE)

            with self._rr(ValueError, "collision"):
                MODULE.install(project, source, C3)

            self._eq(before, tree_digest(project / _CE))
            self._no((project / _TX).exists())

    def test_scratch_collision_fails_before_journal_mutation(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            source = _cs(Path(temporary))
            MODULE.install(project, source, TEST_COMMIT)
            _wt(_harness_tree(source) / "profiles/README.md", "updated\n")
            MODULE.install(project, source, C2)
            collision = project / ".chaos-engine-rollback"
            collision.mkdir()
            _wt(collision / "user.txt", "mine\n")

            with self._rr(ValueError, "collision"):
                _rb(project)

            self._no((project / _TX).exists())
            self._eq("mine\n", _rt(collision / "user.txt"))

    def test_control_and_payload_symlinks_are_rejected(self):
        with _TD() as temporary:
            project = _consumer(temporary)
            external = Path(temporary) / "external.txt"
            _wt(external, "outside\n")
            lock = project / ".chaos-engine.lock"
            try:
                lock.symlink_to(external)
            except OSError as error:
                self.skipTest(f"symlinks unavailable: {error}")
            with self._rr(ValueError, "link or reparse"):
                _inst(project)
            self._eq("outside\n", _rt(external))
            lock.unlink()
            victim = _inst(project) / "profiles/README.md"
            victim.unlink()
            victim.symlink_to(external)
            with self._rr(ValueError, "link or reparse"):
                _st(project)

    def test_unowned_regular_lock_file_is_rejected_without_mutation(self):
        with _TmpConsumer() as project:
            lock = project / ".chaos-engine.lock"
            lock.write_bytes(b"")
            with self._rr(ValueError, "lock collision"):
                _inst(project)
            self._eq(b"", lock.read_bytes())

    def test_status_reports_an_outstanding_transaction(self):
        with _TmpConsumer() as project:
            _inst(project)
            MODULE.write_journal(project, "update", C2)
            self._eq("recovery-required", _st(project)["status"])

    def test_failed_uninstall_restore_keeps_archive_for_later_recovery(self):
        with _TmpConsumer() as project:
            _inst(project)
            real_rmtree = MODULE.shutil.rmtree

            def partial_delete(path, *args, **kwargs):
                if Path(path).name == ".chaos-engine-uninstall-current":
                    (Path(path) / "profiles/README.md").unlink(missing_ok=True)
                    raise OSError("partial delete")
                return real_rmtree(path, *args, **kwargs)

            with mock.patch.object(MODULE.shutil, "rmtree", side_effect=partial_delete), _pm("restore_archive", side_effect=OSError("restore failed")):
                with self._rr(OSError, "restore failed"):
                    _un(project)

            self._ok((project / ".chaos-engine-uninstall-recovery.zip").exists())
            MODULE.recover_transaction(project)
            self._eq(TEST_COMMIT, _st_c(project))

    def test_partial_archive_creation_recovers_from_verified_removed_tree(self):
        with _TmpConsumer() as project:
            _inst(project)
            with mock.patch.object(MODULE.zipfile.ZipFile, "write", side_effect=OSError("zip failed")):
                with self._rr(OSError, "zip failed"):
                    _un(project)
            MODULE.recover_transaction(project)
            self._eq(TEST_COMMIT, _st_c(project))
            self._no((project / ".chaos-engine-uninstall-recovery.zip").exists())

    def test_uninstall_archive_survives_obsolete_backup_cleanup_failure(self):
        with _TD() as temporary:
            root = Path(temporary)
            project = _consumer(temporary)
            source = _cs(root)
            MODULE.install(project, source, TEST_COMMIT)
            _wt(_harness_tree(source) / "profiles/README.md", "v2\n")
            MODULE.install(project, source, C2)
            real_rmtree = MODULE.shutil.rmtree

            def fail_old(path, *args, **kwargs):
                if Path(path).name == ".chaos-engine-uninstall-old-backup":
                    raise OSError("old cleanup")
                return real_rmtree(path, *args, **kwargs)

            with mock.patch.object(MODULE.shutil, "rmtree", side_effect=fail_old):
                with self._rr(OSError, "old cleanup"):
                    _un(project)
            self._ok((project / ".chaos-engine-uninstall-recovery.zip").exists())
            MODULE.recover_transaction(project)
            self._eq(C2, _st_c(project))
            self._no((project / ".chaos-engine-uninstall-old-backup").exists())
            _un(project)
            self._no((project / _CE).exists())

    def test_uninstall_archive_collision_fails_before_tree_mutation(self):
        with _TmpConsumer() as project:
            installed = _inst(project)
            before = tree_digest(installed)
            collision = project / ".chaos-engine-uninstall-recovery.zip"
            _wt(collision, "mine\n")
            with self._rr(ValueError, "collision"):
                _un(project)
            self._eq(before, tree_digest(installed))
            self._eq("mine\n", _rt(collision))

    def test_uninstall_archive_scratch_collision_fails_before_tree_mutation(self):
        with _TmpConsumer() as project:
            installed = _inst(project)
            before = tree_digest(installed)
            collision = project / ".chaos-engine-uninstall-recovery.zip.tmp"
            _wt(collision, "mine\n")
            with self._rr(ValueError, "collision"):
                _un(project)
            self._eq(before, tree_digest(installed))
            self._no((project / _TX).exists())
            self._no((project / ".chaos-engine-uninstall-current").exists())
            self._eq("mine\n", _rt(collision))

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_installer_tests_are_reached_by_pull_request_gate.


def _plant_nested_install(root: Path) -> None:
    """Leave the project-level artifacts an install run inside ``root`` writes."""
    for rel, body in (
        (".chaos-engine/skills/chaos-engine/SKILL.md", "stale\n"),
        (".chaos-engine/identity.md", "stale identity\n"),
        (".chaos-engine/manifest.json", "{}\n"),
        (".claude/settings.json", "{}\n"),
        (".chaos-engine-state/install-trace.json", "{}\n"),
        (".chaos-engine-hosts.json", "{}\n"),
    ):
        _mk((root / rel).parent)
        _wt(root / rel, body)


class NestedOverlayTree6225Test(unittest.TestCase):
    """#6225: no nested .chaos-engine/.chaos-engine; repair clears it; digest == doctor."""

    def test_source_files_skip_install_artifacts_left_inside_the_source_tree(self):
        with _TD() as temporary:
            source = copy_source(Path(temporary) / "source")
            _plant_nested_install(source)
            packaged = [path.relative_to(source) for path in MODULE.source_files(source)]
            leaked = sorted(relative.as_posix() for relative in packaged if relative.parts[0].startswith("."))
            self.assertEqual([], leaked)

    def test_repository_selected_addon_may_name_the_owner(self):
        """A SHAFT checkout's repository add-on may name the owner; portable may not."""
        with _TD() as temporary:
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
            _wt(addon, "Owner: Mohab Mohie\n")
            _wt(
                source / "addons/shaft-core-developers/addon.json",
                json.dumps({"schemaVersion": 1, "kind": "addon", "name": "shaft-core-developers", "description": "Repository facts for this checkout.", "useWhen": "changing this repository", "requires": [], "distribution": "repository", }) + "\n",
            )
            selected = ("shaft-core-developers",)
            packaged = {path.relative_to(source).as_posix() for path in MODULE.source_files(source, "repository", selected)}
            self.assertIn(relative.as_posix(), packaged)
            probe_dir = source / "references"
            if not probe_dir.is_dir():
                probe_dir = source / "harness/references"
            probe = probe_dir / "identity-probe.md"
            _wt(probe, "mohab\n")
            with self.assertRaisesRegex(ValueError, "identity-probe.md"):
                MODULE.source_files(source, "repository", selected)
            probe.unlink()
            with self.assertRaisesRegex(ValueError, "self-improve-master-plan.md"):
                MODULE.source_files(source, "portable", selected)

    def test_install_stays_in_the_given_directory(self):
        with _TD() as temporary:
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
        target = _inst(project)
        _plant_nested_install(target)
        manifest = _rj(target / MODULE.MANIFEST_NAME)
        manifest["files"] = MODULE.installed_payload(target)
        _wj(target / MODULE.MANIFEST_NAME, manifest)
        _vi(target)
        return project

    def test_repair_core_removes_the_nested_overlay_tree(self):
        with _TD() as temporary:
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
        with _TD() as temporary:
            project = self._polluted_install(temporary)
            target = _inst(project)
            self.assertFalse((target / ".chaos-engine").exists())
            self.assertFalse((target / ".chaos-engine-hosts.json").exists())
            MODULE.verify_install(target)

    def test_status_digest_carries_the_doctor_policy_overlay_row(self):
        with _TDP() as root:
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
        with _TD() as temporary:
            project = self.project(temporary)
            self.assertEqual((), MODULE.receipt_shim_hosts(project, which=lambda _name: None))
            (project / ".cursor").mkdir()
            self.assertEqual(("cursor",), MODULE.receipt_shim_hosts(project, which=lambda _name: None))
            on_path = {"opencode": "/bin/opencode"}
            self.assertEqual(("cursor", "opencode"), MODULE.receipt_shim_hosts(project, which=on_path.get))

    def test_wire_then_unwire_keeps_foreign_hooks(self):
        with _TD() as temporary:
            project = self.project(temporary)
            hooks = project / ".cursor/hooks.json"
            hooks.parent.mkdir()
            foreign = {"command": "./format.sh"}
            hooks.write_text(json.dumps({"version": 1, "hooks": {"afterFileEdit": [foreign]}}), encoding="utf-8")
            (project / "opencode.json").write_text("{}", encoding="utf-8")
            wired = MODULE.wire_receipt_shims(project, which=lambda _name: None)
            self.assertEqual({"cursor": "wired", "opencode": "wired", "antigravity": "wired"}, wired)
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
            self.assertEqual({"version": 1, "hooks": {"afterFileEdit": [foreign]}}, json.loads(hooks.read_text(encoding="utf-8")))
            self.assertFalse(plugin.exists())

    def test_unwire_deletes_a_hooks_file_only_the_shim_owned(self):
        with _TD() as temporary:
            project = self.project(temporary)
            (project / ".cursor").mkdir()
            MODULE.wire_receipt_shims(project, which=lambda _name: None)
            self.assertTrue((project / ".cursor/hooks.json").is_file())
            MODULE.unwire_receipt_shims(project)
            self.assertFalse((project / ".cursor/hooks.json").exists())
            self.assertTrue((project / ".cursor").is_dir())

    def test_install_wires_detected_hosts_and_uninstall_removes_them(self):
        with _TD() as temporary:
            project = self.project(temporary)
            (project / ".cursor").mkdir()
            with (_pm("load_dependency_controller", return_value=_fake_dep_ctrl()), mock.patch.object(MODULE.shutil, "which", return_value=None)):
                _iwd(project, with_maven_tools=False)
            config = _rj(project / ".cursor/hooks.json")
            self.assertIn("hooks/launch.py", config["hooks"]["preToolUse"][0]["command"])
            self.assertTrue((project / ".opencode/plugins/chaos-engine/index.js").is_file())
            self.assertFalse((project / ".opencode/plugins/chaos-engine-receipt.js").exists())
            self.assertTrue((project / ".agents/hooks.json").is_file())
            MODULE.unwire_receipt_shims(project)
            self.assertFalse((project / ".cursor/hooks.json").exists())

    def test_codex_completion_keeps_receipt_owned_antigravity_hooks(self):
        with _TD() as temporary:
            project = self.project(temporary)
            with (_pm("load_dependency_controller", return_value=_fake_dep_ctrl()), mock.patch.object(MODULE.shutil, "which", return_value=None)):
                _iwd(project, with_maven_tools=False)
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
        rows = iter(({"status": "degraded", "detail": "stale"}, {"status": "healthy", "detail": "ok"}))
        stores = {"graphify_doctor_row": lambda _project: next(rows), "refresh": lambda project, **kwargs: calls.append(kwargs), }
        self.assertEqual("refreshed", MODULE.refresh_stale_graph(Path("."), stores=stores))
        self.assertEqual([{"if_stale": False, "components": frozenset({"graphify"})}], calls)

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
        with _TmpConsumer() as project:
            order = []
            with (
                _pm("load_dependency_controller", return_value=_fake_dep_ctrl()),
                mock.patch.object(MODULE.shutil, "which", return_value=None),
                _pm("_running_under_tests", return_value=False),
                _pm("wire_receipt_shims", side_effect=lambda *_a, **_k: order.append("shims")),
                _pm("refresh_stale_graph", side_effect=lambda p: order.append(("graph", p))),
            ):
                _iwd(project, with_maven_tools=False)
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
        self.assertFalse(MODULE.same_consumer_location(windows_short, r"C:\Users\RUNNER~1\AppData\Local\Temp\tmpOTHER\consumer"))
        self.assertFalse(MODULE.same_consumer_location(mac_alias, "/private/var/folders/nj/vtw8zd2j31d1gdrtntc5y4600000gn/T/other/consumer"))
        self.assertFalse(MODULE.same_consumer_location(windows_long, r"C:\Users\someoneelse\AppData\Local\Temp\tmp7qwco8q8\consumer"))

class GrokBotRulesTest(unittest.TestCase):
    def test_grok_bot_doctor_row_is_not_hook_health(self) -> None:
        with _TDP() as project:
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
        with _TD() as temporary:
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
    return load_unregistered("ce_issue_458_repair_text", INSTALLER)


def _emit_repair(module, result, *, json_mode: bool = False):
    args = SimpleNamespace(command="repair", json=json_mode)
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = module._emit_result(args, result)
    return code, stdout.getvalue(), stderr.getvalue()


def test_install_entry_point_refuses_a_linked_worktree(tmp_path, monkeypatch):
    module = _load_install_module()
    main_repo = tmp_path / "main"
    _git_init(main_repo)
    linked = tmp_path / "linked"
    subprocess.run(["git", "worktree", "add", str(linked), "HEAD"], cwd=main_repo, check=True, capture_output=True)
    _set_ci_env(monkeypatch)
    code, stdout, stderr = _run_cli(module, ["install", "--project", str(linked), "--source", str(ROOT), "--commit", "c004ac1b8bf3ba39bd752b22bfd57f5f402eae18", "--skip-tools", ])
    assert code == 1
    assert "linked git worktree" in stdout + stderr


def test_roles_exact():
    assert wizard.ROLES == ("Developer", "Tester", "Product Owner", "Scrum Master", "Full-SDLC Team")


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
        quiet = errors.format_failure("CODE", what="Install failed", why="installer exploded", fix="Re-run the installer", verbose=False, error=exc)
        loud = errors.format_failure("CODE", what="Install failed", why="installer exploded", fix="Re-run the installer", verbose=True, error=exc)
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
    names = ("refuse_escaped_symlink", "symlink_escapes_repo", "escaped_symlink", "refuse_symlink", "symlink_refused", "check_symlink_target")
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
    _git_init(tmp_path / "main")
    project = tmp_path / "project"
    project.mkdir()
    (project / "escaped").symlink_to("/outside")
    _wt(project / "README.md", "y")
    _set_ci_env(monkeypatch)
    code, stdout, stderr = _run_cli(module, ["install", "--project", str(project), "--source", str(ROOT), "--commit", "c004ac1b8bf3ba39bd752b22bfd57f5f402eae18", "--skip-tools", ])
    assert code == 1
    assert "symlink escapes the project" in stdout + stderr


def test_install_dirty_git_tree_warning(tmp_path, monkeypatch):
    """Install warns about a dirty git tree and does not stash or clean."""
    module = _load_install_module()
    _git_init(tmp_path / "main")
    project = tmp_path / "project"
    _git_init(project, "y")
    # Make an unstaged change to README.md in the project
    _wt(project / "README.md", "z")
    _set_ci_env(monkeypatch)
    code, stdout, stderr = _run_cli(module, ["install", "--project", str(project), "--source", str(ROOT), "--commit", "c004ac1b8bf3ba39bd752b22bfd57f5f402eae18", "--skip-tools", ])
    transcript = stdout + stderr
    assert "dirty git tree" in transcript, f"Expected 'dirty git tree' in transcript, got: {transcript}"
    assert code == 1 or "dirty git tree" in transcript
    # README.md should still have the dirty bytes
    assert _rt(project / "README.md") == "z"
    # git status --porcelain should still show the change
    proc = subprocess.run(  # nosec B603 B607 - fixed git argv, no shell.
        ["git", "status", "--porcelain"], cwd=str(project), capture_output=True, text=True, check=False,
    )
    assert proc.stdout.strip(), "Expected git status --porcelain to show unstaged change"
    # git stash list should be empty
    proc2 = subprocess.run(  # nosec B603 B607 - fixed git argv, no shell.
        ["git", "stash", "list"], cwd=str(project), capture_output=True, text=True, check=False,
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
    receipt.write_text(json.dumps({"schemaVersion": 1, "created": [], "created_dirs": [], "changed": {".chaos-engine-hosts.json": base64.b64encode(installed).decode("ascii"), }, }) + "\n", encoding="utf-8")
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
    controller = SimpleNamespace(POINTER_NAME=".chaos-engine-generation", POINTER_REMOVING_NAME=".chaos-engine-generation.removing", load_specification=lambda path: {})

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
    monkeypatch.setattr(module, "_manifest_for_removal", lambda target, allow_content_edits=False: {"source": {"commit": "abc"}})

    module._uninstall_with_dependencies(project)

    assert seen == ["prepare", "assert", "finalize"]
    assert not hosts.exists()
    assert not receipt.exists()


def test_tty_install_reads_answers_previews_card_and_restores_bytes(tmp_path, monkeypatch):
    """Issue 452: a fresh TTY install reads three answers, previews, and is byte-reversible."""
    for process_ci in ("1", "true"):
        monkeypatch.setenv("CI", process_ci)
        direct = wizard.run_wizard(tty=True, detected=[], environ={}, input_stream=io.StringIO("grok\nProduct Owner\nshaft-engine-users\n"), output=io.StringIO())
        assert direct.question_count == 3
        assert direct.answers["hosts"]["selected"] == ["grok"]
        assert direct.answers["role"]["selected"] == "Product Owner"
        assert direct.answers["packs"]["selected"] == ["shaft-engine-users"]
    monkeypatch.delenv("CI", raising=False)

    installer = load_unregistered("ce_issue_452_installer", INSTALLER)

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
    monkeypatch.setattr(installer, "repair_component", lambda *_args, **_kwargs: {"status": "skipped", "component": "core"})

    answers = ("claude", "Tester", "design-skills")
    flags = [
        "install", "--project", str(project), "--source", str(ROOT),
        "--commit", "c004ac1b8bf3ba39bd752b22bfd57f5f402eae18",
        "--skip-tools", "--without-memory", "--without-mempalace", "--without-graphify",
        "--without-ponytail", "--without-caveman", "--without-icm-architect",
    ]

    code, dry_stdout, dry_stderr = _run_cli(installer, [*flags, "--dry-run"], stdin=Tty("\n".join(answers) + "\n"))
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
    code, stdout, stderr = _run_cli(installer, flags, stdin=Tty("\n".join(answers) + "\n"), stderr=live_stderr)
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
        code, doctor_stdout, doctor_stderr = _run_cli(installer, ["doctor", "--project", str(project)])
    assert code == 0, doctor_stderr
    assert "ChaosEngine doctor: healthy" in doctor_stdout

    code, uninstall_stdout, uninstall_stderr = _run_cli(installer, ["uninstall", "--project", str(project)])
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
    result = subprocess.run(["sh", str(root / "install.sh")], env=env, capture_output=True, text=True, cwd=root, check=False)
    stdout = result.stdout.strip()
    assert stdout == "python", f"Expected 'python', got '{stdout}' stderr={result.stderr}"


if __name__ == "__main__":
    unittest.main()
