"""ChaosEngine VERSION + upgrade broadcast string (ported from SHAFT #8057)."""
from __future__ import annotations
from tests.support import ROOT, _TD, load_mod, _mk, _rt, _wt
import os
import subprocess
import sys
import unittest
from pathlib import Path
from runtime.repo_layout import references_root, tool_entry  # noqa: E402
MOD = ROOT / "scripts/ci/ce_version.py"
def _load(): return load_mod('ce_version', MOD, register=False)
class CeVersionTest(unittest.TestCase):
 @classmethod
 def setUpClass(cls) -> None:
  cls.mod = _load()
 def test_repo_version_readable(self) -> None:
  value = self.mod.read_version()
  self.assertRegex(value, r"^(?:2\.0\.0|[1-9]\d*\.\d{8}\.\d+)$")
  self.assertEqual(f"CE upgrade {value}", self.mod.upgrade_broadcast())
  self.assertEqual(value, _rt(ROOT / "VERSION").strip())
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
  with _TD() as tmp:
   bad = Path(tmp) / "VERSION"
   _wt(bad, "not-a-version\n")
   with self.assertRaises(ValueError):
    self.mod.read_version(bad)
 def test_check_cli_against_real_version_file(self) -> None:
  self.assertEqual(0, self.mod.main(["check"]))
  completed = subprocess.run([sys.executable, str(tool_entry(ROOT)), "ce-version", "check"], cwd=ROOT, capture_output=True, text=True, check=False, )
  self.assertEqual(0, completed.returncode, completed.stderr)
  self.assertIn("ce_version: pass", completed.stdout)
  embedded = self.mod.embedded_version(ROOT)
  self.assertEqual(embedded, _rt(ROOT / "VERSION").strip())
 def test_derive_commit_version_indexes_same_utc_day(self) -> None:
  with _TD() as tmp:
   repo = Path(tmp)
   subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
   env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid", }
   def commit(stamp: str) -> None:
    _wt(repo / "f", stamp + "\n")
    subprocess.run(["git", "-C", str(repo), "add", "f"], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", stamp], check=True, env={**env, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}, )
   commit("2026-11-26T01:00:00Z")
   self.assertEqual("1.20261126.0", self.mod.derive_commit_version(repo))
   commit("2026-11-26T02:00:00Z")
   self.assertEqual("1.20261126.1", self.mod.derive_commit_version(repo))
 def test_concurrent_bump_rule_names_next_version(self) -> None:
  doc = _rt(references_root(ROOT) / "ce-upgrade-on-release.md")
  self.assertIn("Concurrent bumps", doc)
  self.assertIn("merges second", doc)
  self.assertIn("next_version", doc)
 def test_sync_and_build_bootstrap_round_trip_and_embed_drift(self) -> None:
  builder = load_mod('ce_build_bootstrap_774', ROOT / 'scripts/ci/build_bootstrap.py', register=False)
  with _TD() as tmp:
   root = Path(tmp)
   inst = root / "installer"
   parts = inst / "bootstrap_parts"
   rt = root / "harness" / "runtime"
   parts.mkdir(parents=True)
   rt.mkdir(parents=True)
   _wt(root / "harness" / "identity.md", "id\n")
   _wt(root / "VERSION", "1.20261209.0\n")
   _wt(parts / "00.py", "#!/usr/bin/env python3\n")
   _wt(parts / "01.py", '_EMBEDDED_VERSION = "1.20261209.0"\n')
   for mod in ("user_paths.py", "install_options.py", "install_config.py"):
    _wt(rt / mod, f"# {mod} v1\n")
   _wt(parts / "05.py", "# >>> generated: install_catalog\n_INSTALL_CATALOG_EMBED = {}\n# <<< generated: install_catalog\n")
   _wt(inst / "install.py", "# inst\n")
   _wt(inst / "bootstrap.py", '# GENERATED-BUNDLE-OK: scripts/ci/build_bootstrap.py\n_EMBEDDED_VERSION = "1.20261209.0"\n')
   self.assertEqual(["ce_user_paths", "ce_install_options", "ce_install_config"], builder.install_catalog_drift(parts))
   self.mod.sync_version_files(root, "1.20261210.0")
   self.assertIn("1.20261210.0", _rt(parts / "01.py"))
   builder.sync_install_catalog(parts)
   self.assertEqual([], builder.install_catalog_drift(parts))
   saved_parts, saved_target = builder.PARTS, builder.TARGET
   try:
    builder.PARTS, builder.TARGET = parts, inst / "bootstrap.py"
    self.assertEqual(0, builder.main([]))
    self.assertEqual(0, builder.main(["--check"]))
    self.assertEqual("1.20261210.0", self.mod.check_tree(root))
    _wt(rt / "user_paths.py", "# changed\n")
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
  with _TD() as tmp:
   root = Path(tmp)
   _wt(root / "VERSION", f"{v}\n")
   for rel, ok, _ in rows:
    p = root / rel
    _mk(p.parent)
    _wt(p, ok)
   self.assertEqual([], self.mod.version_mirror_defects(root, require_bootstrap=True))
   for rel, ok, bad in rows:
    with self.subTest(mirror=rel):
     p = root / rel
     _wt(p, bad)
     self.assertTrue(self.mod.version_mirror_defects(root, require_bootstrap=True))
     self.assertEqual(1, self.mod.main(["check", "--root", str(root)]))
     _wt(p, ok)
 def test_docs_sync_guardrail_and_pr_template(self) -> None:
  drift = load_mod('docs_drift_1092', ROOT / 'scripts/ci/docs_drift.py', register=False)
  self.assertEqual([], drift.gate_findings(ROOT, ["install.sh", "harness/runtime/install_options.py"]))
  self.assertEqual([], drift.host_parity_doc_findings(ROOT))
  self.assertIn("Install, platform, contract, or VERSION", _rt(ROOT / ".github/PULL_REQUEST_TEMPLATE.md"))
  with _TD() as tmp:
   root = Path(tmp)
   _wt(root / "install.sh", 'echo "${CHAOS_ENGINE_UNDOC_1092}"\n')
   self.assertTrue(drift.gate_findings(root, ["install.sh"]))
   self.assertEqual([], drift.gate_findings(root, ["README.md"]))
   p = root / "scripts/ci/agent_harness_parity.json"
   p.parent.mkdir(parents=True)
   _wt(p, '{"hosts":["claude"]}\n')
   self.assertTrue(drift.host_parity_doc_findings(root))
class ChaosEngineVersionFloorTest(unittest.TestCase):
 """Dependabot floor: harness VERSION stays at or above 2026.10.31.12."""
 def test_version_at_least_2026_10_31_12(self) -> None:
  version = _rt(ROOT / "VERSION").strip()
  mod = _load()
  self.assertGreaterEqual(mod.version_key(version), mod.version_key("2026.10.31.12"))
class CalVerTagParityAndCodeQL1458Test(unittest.TestCase):
 """#1458: CodeQL SAST SHA-pinned least-privilege workflow + deterministic VERSION-vs-tag CalVer parity."""
 @classmethod
 def setUpClass(cls) -> None:
  cls.mod = _load()
 def test_live_repo_passes_calver_tag_parity_cli(self) -> None:
  proc = subprocess.run([sys.executable, str(MOD), "check", "--check-tags", "--require-tags"], cwd=ROOT, capture_output=True, text=True, check=False, timeout=30)
  self.assertEqual(0, proc.returncode, f"stdout={proc.stdout!r} stderr={proc.stderr!r}")
  self.assertIn("ce_version: pass", proc.stdout)
 def test_synthetic_drifted_version_fixture_fails_deterministically(self) -> None:
  with _TD() as tmp:
   repo = Path(tmp)
   git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@e.invalid"]
   subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
   _mk(repo / "installer")
   _wt(repo / "VERSION", "2.20261226.20\n")
   _wt(repo / "installer" / "bootstrap.py", '_EMBEDDED_VERSION = "2.20261226.20"\n')
   subprocess.run([*git, "add", "-A"], check=True)
   subprocess.run([*git, "commit", "-qm", "init"], check=True)
   no_tags = subprocess.run([sys.executable, str(MOD), "check", "--root", str(repo), "--check-tags", "--require-tags"], capture_output=True, text=True, check=False, timeout=30)
   self.assertEqual(1, no_tags.returncode)
   self.assertIn("no published CalVer git tags", no_tags.stderr)
   subprocess.run([*git, "tag", "2.20261229.14"], check=True)
   drifted = subprocess.run([sys.executable, str(MOD), "check", "--root", str(repo), "--check-tags", "--require-tags"], capture_output=True, text=True, check=False, timeout=30)
   self.assertEqual(1, drifted.returncode)
   self.assertIn("lags latest published CalVer tag '2.20261229.14'", drifted.stderr)
   self.mod.sync_version_files(repo, "2.20261229.14", all_mirrors=True)
   aligned = subprocess.run([sys.executable, str(MOD), "check", "--root", str(repo), "--check-tags", "--require-tags"], capture_output=True, text=True, check=False, timeout=30)
   self.assertEqual(0, aligned.returncode, aligned.stderr)
   subprocess.run([*git, "tag", "2.20261229.20"], check=True)
   same_day = subprocess.run([sys.executable, str(MOD), "check", "--root", str(repo), "--check-tags", "--require-tags"], capture_output=True, text=True, check=False, timeout=30)
   self.assertEqual(0, same_day.returncode, same_day.stderr)
   self.assertIn("derive+1 (2.20261229.21)", same_day.stdout)
   self.assertIn("ce_version.py sync --version 2.20261229.21 --all-mirrors", same_day.stdout)
 def test_codeql_and_release_workflows_supply_chain_and_parity_contracts(self) -> None:
  import re as _re, yaml
  wf = ROOT / ".github" / "workflows" / "codeql.yml"
  self.assertTrue(wf.is_file(), "missing .github/workflows/codeql.yml")
  doc = yaml.safe_load(_rt(wf))
  self.assertEqual({"contents": "read"}, doc.get("permissions"))
  job = doc["jobs"]["codeql-sast"]
  self.assertEqual({"actions": "read", "contents": "read", "security-events": "write"}, job.get("permissions"))
  langs = {entry["language"] for entry in job["strategy"]["matrix"]["include"]}
  self.assertEqual({"python", "actions"}, langs)
  sha_pin = _re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)?@[0-9a-f]{40}$")
  for step in job["steps"]:
   uses = step.get("uses")
   if uses:
    self.assertRegex(uses, sha_pin, f"unpinned action in codeql.yml: {uses}")
    if uses.startswith("actions/checkout@"):
     self.assertIs(False, step.get("with", {}).get("persist-credentials"))
  self.assertIn("ce_version.py check --check-tags --require-tags", _rt(ROOT / ".github" / "workflows" / "ci.yml"))
  rel_path = ROOT / ".github" / "workflows" / "release-daily.yml"
  rel = _rt(rel_path)
  rel_doc = yaml.safe_load(rel)
  self.assertIs(False, rel_doc["jobs"]["release"]["steps"][0].get("with", {}).get("persist-credentials"))
  self.assertIn("version_lags_tag", rel)
  self.assertIn("ce_version.py sync --version \"$SYNC_VER\" --all-mirrors", rel)
if __name__ == "__main__":
 unittest.main()
