"""Issue 181: install leaves a harness tree doctor-clean without a later repair."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import installer_entry, manifest_path  # noqa: E402
COMMIT = "1" * 40

def load_install():
    spec = importlib.util.spec_from_file_location("ce_install_converge_181", installer_entry(ROOT, "install.py"))
    module = importlib.util.module_from_spec(spec)
    if spec.loader is None:
        raise RuntimeError("install.py has no loader")
    spec.loader.exec_module(module)
    return module

INSTALL = load_install()

def _account_controller(specification: dict):
    def install_account(project, _specification, **_kwargs):
        receipt = {"schemaVersion": 2, "scope": "user", "components": {}, "commands": {"memory-mcp": sys.executable, "mempalace-mcp": sys.executable, "node": sys.executable, "python3": sys.executable, }, }
        project.joinpath(".chaos-engine-dependencies.json").write_text(json.dumps(receipt), encoding="utf-8")
        return receipt

    return SimpleNamespace(load_specification=lambda _path: specification, install_account_dependencies=install_account, )

class InstallConverges181Tests(unittest.TestCase):
    def _install_mocked(self, project: Path, specification: dict, reporter=None):
        def _refuse(*_a, **_kw):
            raise AssertionError("install_with_dependencies called activate_detected_plugins under pytest")

        real_load = INSTALL.load_installed_controller

        def _load_ctrl(installed_root, name):
            ctrl = real_load(installed_root, name)
            if name == "hosts":
                ctrl.activate_detected_plugins = _refuse
            return ctrl

        with mock.patch.object(INSTALL, "load_dependency_controller", return_value=_account_controller(specification)), \
                mock.patch.object(INSTALL.shutil, "which", return_value=None), \
                mock.patch.object(INSTALL, "load_installed_controller", side_effect=_load_ctrl):
            INSTALL.install_with_dependencies(project, ROOT, COMMIT, with_maven_tools=False, reporter=reporter)

    def test_selected_completion_keeps_receipt_owned_hooks(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "checkout"
            project.mkdir()
            specification = json.loads((manifest_path(ROOT, "dependencies.json")).read_text(encoding="utf-8"))
            self._install_mocked(project, specification)
            INSTALL.unwire_receipt_shims(project)
            INSTALL.apply_install_host_completion(project, ("cursor",))
            hosts = INSTALL.load_installed_controller(project / ".chaos-engine", "hosts")
            verified = hosts.verify(project, core_commit=COMMIT)
            self.assertEqual("healthy", verified["status"])
            self.assertEqual([], verified.get("mismatches") or [])
            self.assertNotIn("CE_HOST_ADAPTER_DRIFT", json.dumps(verified))
            hooks = project / ".agents" / "hooks.json"
            self.assertTrue(hooks.is_file())
            receipt, _raw = hosts.read_receipt(project)
            self.assertEqual(hosts.decode_images(receipt["after"], nullable=True)[".agents/hooks.json"], hooks.read_bytes())

    def test_rebind_clears_windows_shim_path_before_verify(self):
        """#192: quarantine and rebind must leave hosts healthy after a Windows shim rewrite."""
        launch = ".chaos-engine/hooks/launch.py"
        windows_launch = str(PureWindowsPath(*launch.split("/")))
        json_windows = json.dumps(windows_launch)[1:-1]
        self.assertNotEqual(launch, windows_launch)
        self.assertIn("\\", json_windows)

        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "checkout"
            project.mkdir()
            specification = json.loads((manifest_path(ROOT, "dependencies.json")).read_text(encoding="utf-8"))
            self._install_mocked(project, specification)
            hooks = project / ".agents" / "hooks.json"
            original_hooks = hooks.read_text(encoding="utf-8")
            self.assertIn(launch, original_hooks)
            hooks.write_text(original_hooks.replace(launch, json_windows), encoding="utf-8")
            self.assertTrue(INSTALL.upgrade_host_receipt_drift_needed(project))

            mcp_path = project / ".mcp.json"
            payload = json.loads(mcp_path.read_text(encoding="utf-8"))
            payload.setdefault("mcpServers", {})["user-foreign-192"] = {"command": "keep-me", "args": ["--foreign"]}
            mcp_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

            seen, orig_wt = {"hooks": 0}, Path.write_text

            def windows_write_text(self, data, encoding=None, errors=None, newline=None):
                if isinstance(data, str) and self.parent.name == ".agents" and self.name.startswith("hooks.json") and launch in data:
                    seen["hooks"] += 1
                    data = data.replace(launch, json_windows)
                return orig_wt(self, data, encoding=encoding, errors=errors, newline=newline)

            class _Trace:
                def __init__(self): self.lines = []
                def trace(self, msg): self.lines.append(str(msg))
                def start(self, *_a, **_kw): return None
                def complete(self, *_a, **_kw): return None

            reporter = _Trace()
            with mock.patch.object(Path, "write_text", windows_write_text):
                self._install_mocked(project, specification, reporter=reporter)
            self.assertGreater(seen["hooks"], 0)
            self.assertTrue(any("quarantined drifted host receipt (upgrade adapter drift)" in l for l in reporter.lines), reporter.lines)
            self.assertFalse(INSTALL.upgrade_host_receipt_drift_needed(project))
            verified = INSTALL.load_installed_controller(project / ".chaos-engine", "hosts").verify(project, core_commit=COMMIT)
            self.assertEqual("healthy", verified["status"])
            status = INSTALL.status_with_dependencies(project)
            self.assertEqual("healthy", status["hosts"]["status"])
            self.assertNotEqual("CE_HOST_ADAPTER_DRIFT", status["hosts"].get("code"))
            self.assertNotEqual("CE_HOST_ADAPTER_DRIFT", ((status.get("components") or {}).get("hosts") or {}).get("code"))
            self.assertEqual("keep-me", json.loads(mcp_path.read_text(encoding="utf-8"))["mcpServers"]["user-foreign-192"]["command"])

    def test_user_visible_commands_use_doctor_python_cli(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            overlay = project / ".chaos-engine"
            overlay.mkdir()
            (overlay / "VERSION").write_text("1\n", encoding="utf-8")
            pin = project / "chaos-engine"
            pin.mkdir()
            (pin / "VERSION").write_text("2\n", encoding="utf-8")
            palace = project / ".chaos-engine-state" / "mempalace"
            palace.mkdir(parents=True)
            with mock.patch.object(INSTALL.os, "name", "nt"):
                self.assertEqual("py -3", INSTALL._doctor_python_cli())
            with mock.patch.object(INSTALL, "_doctor_python_cli", return_value="py -3"):
                needle = "py -3 .chaos-engine/install.py"
                drift = INSTALL.upgrade_host_receipt_drift_status(project)
                self.assertIn(needle, drift["components"]["hosts"]["detail"])
                missing = INSTALL.missing_hosts_receipt_recovery_status(project)
                self.assertIn(needle, missing["components"]["hosts"]["detail"])
                wiped = INSTALL.wiped_runtime_recovery_status(project)
                self.assertIn(needle, json.dumps(wiped))
                result: dict = {}
                INSTALL._require_overlay_tool(result, project)
                self.assertIn(needle, result["components"][".chaos-engine/tool.py"]["fixNext"])
                sqlite_missing = INSTALL._mempalace_sqlite_missing_finding(project)
                self.assertIsNotNone(sqlite_missing)
                self.assertIn(needle, sqlite_missing["fixNext"])
                previous = project / ".chaos-engine-state" / "mempalace.previous-192"
                previous.mkdir()
                empty_previous = INSTALL._mempalace_empty_previous_finding(project)
                self.assertIsNotNone(empty_previous)
                self.assertIn(needle, empty_previous["fixNext"])
                version = INSTALL._ce_version_after_upgrade_finding(project, overlay)
                self.assertIsNotNone(version)
                self.assertIn(needle, version["fixNext"])
                with mock.patch.object(INSTALL, "_load_stores_module", return_value={"palace_drawer_count": lambda _palace: 0, "resolve_palace": lambda _project: project, }, ):
                    empty_drawers = INSTALL._mempalace_empty_finding(project, {"status": "finished"})
                self.assertIsNotNone(empty_drawers)
                self.assertIn(needle, empty_drawers["fixNext"])
                health: dict = {"components": {"plugins": {}}}
                INSTALL.apply_plugin_client_health(health, project, SimpleNamespace(detected_plugin_status=lambda _project: {"codex": {"status": "absent"}}), )
                self.assertIn(needle, health["components"]["plugins"]["detail"])
                with mock.patch.object(INSTALL, "runtime_module", return_value=project / "missing-hosts.py"):
                    INSTALL.apply_companion_and_identity_doctor({"components": {}}, project)
                handoff = (project / ".chaos-engine-state" / "companion-handoff.md").read_text(encoding="utf-8")
                self.assertIn(needle, handoff)

    def test_harness_checkout_doctor_passes_without_repair(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "harness"
            project.mkdir()
            archive = subprocess.run(["git", "-C", str(ROOT), "archive", "--format=tar", "HEAD"], check=True, capture_output=True, )
            subprocess.run(["tar", "-x", "-C", str(project)], check=True, input=archive.stdout)
            subprocess.run(["git", "-C", str(project), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(project), "-c", "user.email=test@example.com", "-c", "user.name=Test User", "add", "-A", ], check=True, capture_output=True, )
            payload = (project / "VERSION").read_text(encoding="utf-8").strip()
            pin_parts = payload.split(".")
            if len(pin_parts) == 3 and len(pin_parts[1]) == 8 and pin_parts[1].isdigit():
                day = pin_parts[1]
                seed_stamp = f"{day[:4]}-{day[4:6]}-{day[6:8]}T12:00:00Z"
            else:
                stamped = subprocess.run(["git", "-C", str(ROOT), "show", "-s", "--format=%cI", "HEAD"], check=True, capture_output=True, text=True, )
                seed_stamp = stamped.stdout.strip()
            # One commit on the payload pin's UTC day derives an older index than
            # that pin, so L92 stays a checkout-drift advisory. A later HEAD day
            # makes the intended version newer than the installed release label.
            seed_env = os.environ.copy()
            seed_env["GIT_AUTHOR_DATE"] = seed_stamp
            seed_env["GIT_COMMITTER_DATE"] = seed_stamp
            subprocess.run(["git", "-C", str(project), "-c", "user.email=test@example.com", "-c", "user.name=Test User", "commit", "-q", "-m", "seed", ], check=True, capture_output=True, env=seed_env, )
            home = Path(temporary) / "home"
            data = Path(temporary) / "data"
            bin_dir = Path(temporary) / "bin"
            home.mkdir()
            data.mkdir()
            bin_dir.mkdir()
            state = data / "client-state.json"
            state.write_text('{"marketplaces":[],"plugins":[]}\n', encoding="utf-8")
            client = bin_dir / "fake-client.py"
            client.write_text(_FAKE_CLIENT, encoding="utf-8")
            client.chmod(0o755)
            for name in ("claude", "codex"):
                (bin_dir / name).symlink_to(client)
            memory = bin_dir / "memory"
            memory.write_text(_FAKE_MEMORY, encoding="utf-8")
            memory.chmod(0o755)
            env = os.environ.copy()
            env["PATH"] = f"{bin_dir}:/usr/bin:/bin"
            env["HOME"] = str(home)
            env["USERPROFILE"] = str(home)
            env["XDG_DATA_HOME"] = str(data)
            env["XDG_CONFIG_HOME"] = str(home / ".config")
            for key in ("CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PLUGIN_ROOT", "CODEX_HOME", "GROK_HOOK_EVENT", "CURSOR_AGENT", "CURSOR_CONVERSATION_ID", "PYTEST_CURRENT_TEST", "PYTEST_XDIST_WORKER", ):
                env.pop(key, None)
            env["CE_FAKE_CLIENT_STATE"] = str(state)
            env["CE_FAKE_MEMORY"] = str(memory)
            completed = subprocess.run([sys.executable, "-c", _CHILD, str(project), str(ROOT), COMMIT], check=False, capture_output=True, text=True, env=env, )
            self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
            document = json.loads(completed.stdout)
            self.assertEqual("healthy", document["status"], json.dumps(document, sort_keys=True)[:4000])
            self.assertEqual("healthy", document["hosts"]["status"])
            self.assertNotEqual("CE_HOST_ADAPTER_DRIFT", document["hosts"].get("code"))
            self.assertEqual("healthy", document["plugins"])

_FAKE_MEMORY = r'''#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
if args[:2] == ["status", "--json"]:
    json.dump({"ok": True}, sys.stdout)
elif args[:2] == ["check", "--json"]:
    json.dump({"ok": True, "data": {"valid": True}}, sys.stdout)
raise SystemExit(0)
'''

_FAKE_CLIENT = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
state_path = Path(os.environ["CE_FAKE_CLIENT_STATE"])
client = Path(sys.argv[0]).name
args = sys.argv[1:]
state = json.loads(state_path.read_text(encoding="utf-8"))

def emit(payload):
    json.dump(payload, sys.stdout)
    raise SystemExit(0)

def paths():
    return [item for item in args if item.startswith("/")]

if args[:1] != ["plugin"]:
    emit({})
kind = args[1] if len(args) > 1 else ""
if kind == "marketplace" and len(args) > 2 and args[2] == "list":
    rows = [item for item in state["marketplaces"] if item["client"] == client]
    if client == "codex":
        emit({"marketplaces": [{"name": item["name"], "root": item["root"]} for item in rows]})
    emit([{"name": item["name"], "path": item["root"]} for item in rows])
if kind == "marketplace" and len(args) > 2 and args[2] == "add":
    root = paths()[-1]
    state["marketplaces"].append({"client": client, "name": Path(root).name, "root": root})
    state_path.write_text(json.dumps(state), encoding="utf-8")
    emit({})
if kind == "list":
    rows = []
    for item in state["plugins"]:
        if item["client"] != client:
            continue
        if client == "codex":
            rows.append({
                "pluginId": item["id"],
                "installed": True,
                "enabled": True,
                "version": item["version"],
                "source": {"path": item["source"]},
            })
        else:
            rows.append({
                "id": item["id"],
                "enabled": True,
                "version": item["version"],
                "projectPath": item["project"],
                "installPath": item["source"],
            })
    emit({"installed": rows})
if kind in {"add", "install"}:
    plugin_id = next(item for item in args[2:] if not item.startswith("-"))
    name = plugin_id.split("@", 1)[0]
    root = state["marketplaces"][-1]["root"]
    manifest = json.loads(
        (Path(root) / "plugins" / name / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8")
    )
    state["plugins"].append({
        "client": client,
        "id": plugin_id,
        "version": manifest["version"],
        "source": str(Path(root) / "plugins" / name),
        "project": os.getcwd(),
    })
    state_path.write_text(json.dumps(state), encoding="utf-8")
    emit({})
emit({})
'''

_CHILD = r'''
import importlib.util, json, os, sys
from pathlib import Path
project, source, commit = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
spec = importlib.util.spec_from_file_location("ce_install_child_181", source / "install.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
_dep = source / "harness" / "manifests" / "dependencies.json"
if not _dep.is_file():
    _dep = source / "dependencies.json"
specification = json.loads(_dep.read_text(encoding="utf-8"))

def install_account(target, _specification, **_kwargs):
    receipt = {
        "schemaVersion": 2,
        "scope": "user",
        "components": {},
        "commands": {
            "memory": os.environ["CE_FAKE_MEMORY"],
            "memory-mcp": sys.executable,
            "mempalace-mcp": sys.executable,
            "node": sys.executable,
            "python3": sys.executable,
        },
    }
    target.joinpath(".chaos-engine-dependencies.json").write_text(json.dumps(receipt), encoding="utf-8")
    return receipt

controller = type("Controller", (), {
    "load_specification": staticmethod(lambda _path: specification),
    "install_account_dependencies": staticmethod(install_account),
})()
original_load = module.load_dependency_controller
module.load_dependency_controller = lambda _root: controller
module.install_with_dependencies(project, source, commit, with_maven_tools=False)
module.load_dependency_controller = original_load
module.unwire_receipt_shims(project)
module.apply_install_host_completion(project, ("cursor",))
if "repair_component" in module.__dict__:
    def _refuse(*_args, **_kwargs):
        raise AssertionError("repair is not a second install step")
    module.repair_component = _refuse
doctor = module.doctor_with_dependencies(project)
hosts = doctor.get("hosts") if isinstance(doctor.get("hosts"), dict) else {}
components = doctor.get("components") if isinstance(doctor.get("components"), dict) else {}
plugins = components.get("plugins") if isinstance(components.get("plugins"), dict) else {}
print(json.dumps({
    "status": doctor.get("status"),
    "hosts": {"status": hosts.get("status"), "code": hosts.get("code"), "detail": hosts.get("detail")},
    "components": {
        name: {"status": row.get("status"), "detail": row.get("detail"), "code": row.get("code")}
        for name, row in components.items()
        if isinstance(row, dict) and row.get("status") not in {"healthy", "compatible-legacy", "sync-advisory", "degraded"}
    },
    "plugins": plugins.get("status"),
}))
'''

if __name__ == "__main__":
    unittest.main()
