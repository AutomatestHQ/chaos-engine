"""ChaosEngine VERSION + upgrade broadcast string (ported from SHAFT #8057)."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import references_root, tool_entry  # noqa: E402
MOD = ROOT / "scripts/ci/ce_version.py"


def _load():
    spec = importlib.util.spec_from_file_location("ce_version", MOD)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


class CeVersionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load()

    def test_repo_version_readable(self) -> None:
        value = self.mod.read_version()
        self.assertRegex(value, r"^[1-9]\d*\.\d{8}\.\d+$")
        self.assertEqual(f"CE upgrade {value}", self.mod.upgrade_broadcast())
        self.assertEqual(value, (ROOT / "VERSION").read_text(encoding="utf-8").strip())

    def test_scheme_keys_and_next(self) -> None:
        key = self.mod.version_key
        self.assertGreater(key("0.4.20261102.1"), key("2026.10.31.13"))
        self.assertGreater(key("0.4.20261102.2"), key("0.4.20261102.1"))
        self.assertEqual("1.20261102.0", self.mod.next_version("2026.10.31.13", "2026-11-02"))
        self.assertEqual("1.20261102.0", self.mod.next_version("0.4.20261102.1", "2026-11-02"))
        self.assertEqual("1.20261103.0", self.mod.next_version("0.4.20261102.5", "2026-11-03"))
        self.assertEqual((1, 20261126, 0), key("1.20261126.0"))
        self.assertGreater(key("1.20261126.1"), key("1.20261126.0"))
        self.assertGreater(key("1.20261126.0"), key("0.4.20261115.5"))
        self.assertGreater(key("0.4.20261115.5"), key("2026.10.31.13"))
        self.assertEqual("1.20261126.1", self.mod.next_version("1.20261126.0", "2026-11-26"))
        self.assertEqual("1.20261127.0", self.mod.next_version("1.20261126.1", "2026-11-27"))
        with self.assertRaises(ValueError):
            key("1.20261399.0")
        with self.assertRaises(ValueError):
            self.mod.next_version("0.4.20261102.1", "2026-11-01")

    def test_quarter_rollover_orders_by_date(self) -> None:
        """Q4 to Q1 and Q1 to Q2 compare by date, not by the quarter digit."""
        key = self.mod.version_key
        self.assertLess(key("0.4.20261231.1"), key("0.1.20270101.1"))
        self.assertLess(key("0.4.20261231.9"), key("0.1.20270101.1"))
        self.assertLess(key("0.1.20260331.1"), key("0.2.20260401.1"))
        self.assertEqual("1.20270101.0", self.mod.next_version("0.4.20261231.3", "2027-01-01"))
        self.assertEqual("1.20260401.0", self.mod.next_version("0.1.20260331.2", "2026-04-01"))
        with self.assertRaises(ValueError):
            key("0.1.20261231.1")

    def test_invalid_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "VERSION"
            bad.write_text("not-a-version\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                self.mod.read_version(bad)

    def test_check_cli_against_real_version_file(self) -> None:
        self.assertEqual(0, self.mod.main(["check"]))
        completed = subprocess.run([sys.executable, str(tool_entry(ROOT)), "ce-version", "check"], cwd=ROOT, capture_output=True, text=True, check=False, )
        self.assertEqual(0, completed.returncode, completed.stderr)
        self.assertIn("ce_version: pass", completed.stdout)
        embedded = self.mod.embedded_version(ROOT)
        self.assertEqual(embedded, (ROOT / "VERSION").read_text(encoding="utf-8").strip())

    def test_derive_commit_version_indexes_same_utc_day(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
            env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid", }
            def commit(stamp: str) -> None:
                (repo / "f").write_text(stamp + "\n", encoding="utf-8")
                subprocess.run(["git", "-C", str(repo), "add", "f"], check=True, env=env)
                subprocess.run(["git", "-C", str(repo), "commit", "-qm", stamp], check=True, env={**env, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}, )
            commit("2026-11-26T01:00:00Z")
            self.assertEqual("1.20261126.0", self.mod.derive_commit_version(repo))
            commit("2026-11-26T02:00:00Z")
            self.assertEqual("1.20261126.1", self.mod.derive_commit_version(repo))

    def test_concurrent_bump_rule_names_next_version(self) -> None:
        doc = (references_root(ROOT) / "ce-upgrade-on-release.md").read_text(encoding="utf-8")
        self.assertIn("Concurrent bumps", doc)
        self.assertIn("merges second", doc)
        self.assertIn("next_version", doc)

    def test_sync_and_build_bootstrap_round_trip_and_embed_drift(self) -> None:
        spec = importlib.util.spec_from_file_location("ce_build_bootstrap_774", ROOT / "scripts/ci/build_bootstrap.py")
        assert spec and spec.loader
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inst = root / "installer"
            parts = inst / "bootstrap_parts"
            rt = root / "harness" / "runtime"
            parts.mkdir(parents=True)
            rt.mkdir(parents=True)
            (root / "harness" / "identity.md").write_text("id\n", encoding="utf-8")
            (root / "VERSION").write_text("1.20261209.0\n", encoding="utf-8")
            (parts / "00.py").write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            (parts / "01.py").write_text('_EMBEDDED_VERSION = "1.20261209.0"\n', encoding="utf-8")
            for mod in ("user_paths.py", "install_options.py", "install_config.py"):
                (rt / mod).write_text(f"# {mod} v1\n", encoding="utf-8")
            (parts / "05.py").write_text("# >>> generated: install_catalog\n_INSTALL_CATALOG_EMBED = {}\n# <<< generated: install_catalog\n", encoding="utf-8")
            (inst / "install.py").write_text("# inst\n", encoding="utf-8")
            (inst / "bootstrap.py").write_text('# GENERATED-BUNDLE-OK: scripts/ci/build_bootstrap.py\n_EMBEDDED_VERSION = "1.20261209.0"\n', encoding="utf-8")
            # Initial _INSTALL_CATALOG_EMBED drift fails check
            self.assertEqual(["ce_user_paths", "ce_install_options", "ce_install_config"], builder.install_catalog_drift(parts))
            # ce_version sync -> build_bootstrap -> check round-trip is idempotent
            self.mod.sync_version_files(root, "1.20261210.0")
            self.assertIn("1.20261210.0", (parts / "01.py").read_text(encoding="utf-8"))
            builder.sync_install_catalog(parts)
            self.assertEqual([], builder.install_catalog_drift(parts))
            saved_parts, saved_target = builder.PARTS, builder.TARGET
            try:
                builder.PARTS, builder.TARGET = parts, inst / "bootstrap.py"
                self.assertEqual(0, builder.main([]))
                self.assertEqual(0, builder.main(["--check"]))
                self.assertEqual("1.20261210.0", self.mod.check_tree(root))
                (rt / "user_paths.py").write_text("# changed\n", encoding="utf-8")
                self.assertEqual(1, builder.main(["--check"]))
            finally:
                builder.PARTS, builder.TARGET = saved_parts, saved_target

    def test_version_mirrors_live_and_drift(self) -> None:
        self.assertEqual([], self.mod.version_mirror_defects(ROOT, require_bootstrap=True))
        v, o = "1.20260101.0", "1.20251231.0"
        rows = (
            ("installer/bootstrap.py", f'_EMBEDDED_VERSION = "{v}"\n', f'_EMBEDDED_VERSION = "{o}"\n'),
            ("installer/bootstrap_parts/01.py", f'_EMBEDDED_VERSION = "{v}"\n', f'_EMBEDDED_VERSION = "{o}"\n'),
            ("package.json", f'{{"version":"{v}"}}\n', f'{{"version":"{o}"}}\n'),
            (".claude-plugin/plugin.json", f'{{"version":"{v}"}}\n', f'{{"version":"{o}"}}\n'),
            (".codex-plugin/plugin.json", f'{{"version":"{v}"}}\n', "{bad"),
            (".agents/plugins/ce/plugin.json", f'{{"version":"{v}"}}\n', f'{{"version":"{o}"}}\n'),
            ("harness/agent-plugins/chaos-engine/CHANGELOG.md", f"## {v}\n", f"## {v}0\n"),
            ("harness/agent-plugins/chaos-engine/COMPATIBILITY.md", f"chaos-engine {v}.\n", f"chaos-engine {v}0.\n"),
            ("docs/agents/reference.md", f"Version {v}.\n", f"Version {o}.\n"),
            ("docs/reference/settings.md", f"Gen. Version {v}.\n", f"Gen. Version {o}.\n"),
            ("llms.txt", f"> Sum. Version {v}.\n", f"> Sum. Version {o}.\n"),
            ("docs/guides/overview.md", f"Tree version: `{v}`.\n", f"Tree version: `{o}`.\n"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "VERSION").write_text(f"{v}\n", encoding="utf-8")
            for rel, ok, _ in rows:
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(ok, encoding="utf-8")
            self.assertEqual([], self.mod.version_mirror_defects(root, require_bootstrap=True))
            for rel, ok, bad in rows:
                with self.subTest(mirror=rel):
                    p = root / rel
                    p.write_text(bad, encoding="utf-8")
                    self.assertTrue(self.mod.version_mirror_defects(root, require_bootstrap=True))
                    self.assertEqual(1, self.mod.main(["check", "--root", str(root)]))
                    p.write_text(ok, encoding="utf-8")

    def test_docs_sync_guardrail_and_pr_template(self) -> None:
        spec = importlib.util.spec_from_file_location("docs_drift_1092", ROOT / "scripts/ci/docs_drift.py")
        assert spec and spec.loader
        drift = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(drift)
        self.assertEqual([], drift.gate_findings(ROOT, ["install.sh", "harness/runtime/install_options.py"]))
        self.assertEqual([], drift.host_parity_doc_findings(ROOT))
        self.assertIn("Install, platform, contract, or VERSION", (ROOT / ".github/PULL_REQUEST_TEMPLATE.md").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "install.sh").write_text('echo "${CHAOS_ENGINE_UNDOC_1092}"\n', encoding="utf-8")
            self.assertTrue(drift.gate_findings(root, ["install.sh"]))
            self.assertEqual([], drift.gate_findings(root, ["README.md"]))
            p = root / "scripts/ci/agent_harness_parity.json"
            p.parent.mkdir(parents=True)
            p.write_text('{"hosts":["claude"]}\n', encoding="utf-8")
            self.assertTrue(drift.host_parity_doc_findings(root))


class ChaosEngineVersionFloorTest(unittest.TestCase):
    """Dependabot floor: harness VERSION stays at or above 2026.10.31.12."""

    def test_version_at_least_2026_10_31_12(self) -> None:
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        mod = _load()
        self.assertGreaterEqual(mod.version_key(version), mod.version_key("2026.10.31.12"))


if __name__ == "__main__":
    unittest.main()
