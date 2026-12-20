"""A missing remote manifest must not turn a dry-run upgrade into a no-op plan (#340)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import tempfile
import unittest
import unittest.mock as mock
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from tests.scripts import test_chaos_engine_bootstrap as bootstrap_tests

COMMIT = "3" * 40
RETIRED = "legacy/retired-skill.md"
SOURCE_SKILL = b"new core skill\n"
INSTALLED_SKILL = b"old core skill\n"
SOURCE_README = b"new readme\n"
INSTALLED_README = b"old readme\n"
ADDED = b"new only\n"
REMOVED = b"old only\n"
RETIRED_BYTES = b"retired shim\n"

def _sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()

@contextmanager
def _dry_run_env():
    keys = ("CHAOS_ENGINE_DRY_RUN", "CHAOS_ENGINE_QUIET", "CHAOS_ENGINE_OFFLINE", "CHAOS_ENGINE_KEEP_EDITS", "CHAOS_ENGINE_FORCE", "CHAOS_ENGINE_CONSUMER", "CHAOS_ENGINE_HOST", )
    saved = {key: os.environ.get(key) for key in keys}
    for key in keys:
        os.environ.pop(key, None)
    os.environ["CHAOS_ENGINE_DRY_RUN"] = "1"
    os.environ["CHAOS_ENGINE_QUIET"] = "1"
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

def _source_payload() -> dict[str, bytes]:
    return {"skills/chaos-engine/SKILL.md": SOURCE_SKILL, "README.md": SOURCE_README, "add-me.txt": ADDED, }

def _installed_project(project: Path) -> None:
    core = project / ".chaos-engine"
    (core / "skills/chaos-engine").mkdir(parents=True)
    (core / "skills/chaos-engine/SKILL.md").write_bytes(INSTALLED_SKILL)
    (core / "README.md").write_bytes(INSTALLED_README)
    (core / "retire-me.txt").write_bytes(REMOVED)
    files = {"skills/chaos-engine/SKILL.md": _sha(INSTALLED_SKILL), "README.md": _sha(INSTALLED_README), "retire-me.txt": _sha(REMOVED), }
    (core / "manifest.json").write_text(json.dumps({"files": files}), encoding="utf-8")
    target = project / RETIRED
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(RETIRED_BYTES)

def _hosts_module():
    return SimpleNamespace(read_receipt=lambda project: ({"after": {RETIRED: RETIRED_BYTES}}, b""), retired_receipt_paths=lambda previous_after: (RETIRED,), )

class BootstrapDryRunManifestTests(unittest.TestCase):
    def _run(self, module, project: Path, *, hosts_module=None):
        with (mock.patch.object(bootstrap_tests, "source_payload", return_value=_source_payload()), mock.patch.object(module, "_prepare_shaft_addons", return_value=None), _dry_run_env(), ):
            opener, _calls = bootstrap_tests.ChaosEngineBootstrapTest.opener(self, [(COMMIT, "")])
            if hosts_module is not None:
                with mock.patch.object(module, "_dry_run_hosts_module", return_value=hosts_module):
                    return self._install(module, project, opener)
            return self._install(module, project, opener)

    @staticmethod
    def _install(module, project: Path, opener):
        return module.install_latest(project, repository="ShaftHQ/SHAFT_ENGINE", branch="main", skip_tools=True, opener=opener, )

    def test_missing_manifest_reports_a_real_file_plan(self):
        module = bootstrap_tests.load()
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            project.mkdir()
            _installed_project(project)
            result = self._run(module, project)
            self.assertEqual("dry-run", result["status"])
            sync = result["sync"]
            self.assertGreater(sync["update"], 0)
            self.assertGreater(sync["add"], 0)
            self.assertGreater(sync["remove"], 0)
            actions = {str(row["path"]): str(row["action"]) for row in result["plan"]}
            self.assertEqual("update", actions["skills/chaos-engine/SKILL.md"])
            self.assertEqual("add", actions["add-me.txt"])
            self.assertEqual("remove", actions["retire-me.txt"])
            self.assertNotEqual("0 updated, 0 added, 0 unchanged", result["summary"])

    def test_retired_receipt_paths_are_planned_and_explained_without_unlinking(self):
        module = bootstrap_tests.load()
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            project.mkdir()
            _installed_project(project)
            result = self._run(module, project, hosts_module=_hosts_module())
            retired = [row for row in result["plan"] if row.get("retired")]
            self.assertEqual([RETIRED], [str(row["path"]) for row in retired])
            self.assertEqual("remove", str(retired[0]["action"]))
            self.assertIn(RETIRED, result["summary"])
            self.assertEqual(RETIRED_BYTES, (project / RETIRED).read_bytes())

    def test_base64_receipt_is_decoded_before_retired_paths(self):
        module = bootstrap_tests.load()
        encoded = base64.b64encode(RETIRED_BYTES).decode("ascii")
        seen: list[object] = []

        def retired_receipt_paths(previous_after):
            seen.append(previous_after.get(RETIRED))
            if isinstance(previous_after.get(RETIRED), bytes):
                return (RETIRED,)
            return ()

        hosts = SimpleNamespace(
            read_receipt=lambda project: ({"after": {RETIRED: encoded}}, b""),
            decode_images=lambda value, nullable=True: {key: base64.b64decode(content) for key, content in value.items()},
            retired_receipt_paths=retired_receipt_paths,
        )
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            project.mkdir()
            _installed_project(project)
            result = self._run(module, project, hosts_module=hosts)
        self.assertEqual([RETIRED_BYTES], seen)
        retired = [row for row in result["plan"] if row.get("retired")]
        self.assertEqual([RETIRED], [str(row["path"]) for row in retired])

    def test_uncomparable_download_returns_manifest_missing(self):
        module = bootstrap_tests.load()
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            project.mkdir()
            _installed_project(project)
            with (
                mock.patch.object(bootstrap_tests, "source_payload", return_value=_source_payload()),
                mock.patch.object(module, "_prepare_shaft_addons", return_value=None),
                mock.patch.object(module, "plan_dry_run_file_actions", return_value=([], "downloaded tree could not be compared"), ),
                _dry_run_env(),
            ):
                opener, _calls = bootstrap_tests.ChaosEngineBootstrapTest.opener(self, [(COMMIT, "")])
                result = module.install_latest(project, repository="ShaftHQ/SHAFT_ENGINE", branch="main", skip_tools=True, opener=opener, )
            self.assertEqual("manifest-missing", result["status"])
            self.assertIn("file plan was not produced", result["summary"].lower())
            self.assertNotIn("unchanged", result["summary"].lower())

if __name__ == "__main__":
    unittest.main()
