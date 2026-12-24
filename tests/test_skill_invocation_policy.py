"""Unit tests for skill_invocation_policy (#1257) and Wave CE-W0 hardening (#1246)."""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT / "harness"), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from runtime import skill_invocation_policy as sip  # noqa: E402
from runtime import skill_sync  # noqa: E402
from runtime import state_prune  # noqa: E402


class SkillInvocationPolicyTests(unittest.TestCase):
    def test_crosswalk_and_supported_hosts(self) -> None:
        self.assertEqual(10, len(sip.SUPPORTED_HOSTS))
        self.assertEqual(24, len(sip.PSTACK_PRINCIPLE_CROSSWALK))
        counts = {"already-have": 0, "improve-existing": 0, "new": 0}
        for row in sip.PSTACK_PRINCIPLE_CROSSWALK:
            counts[row["disposition"]] += 1
        self.assertEqual({"already-have": 20, "improve-existing": 3, "new": 1}, counts)

    def test_validate_invocation_frontmatter_and_matrix(self) -> None:
        quoted = sip.validate_invocation_frontmatter({"disable-model-invocation": '"true"'}, slug="demo")
        self.assertFalse(quoted["ok"])
        self.assertTrue(any("quoted boolean" in e for e in quoted["errors"]))
        dead = sip.validate_invocation_frontmatter(
            {"disable-model-invocation": True, "user-invocable": False}, slug="dead"
        )
        self.assertFalse(dead["ok"])
        sched = sip.validate_invocation_frontmatter(
            {"disable-model-invocation": True, "schedule": "0 * * * *"}, slug="cron-demo"
        )
        self.assertTrue(sched["ok"])
        self.assertTrue(sched["warnings"])
        matrix = sip.compile_host_invocation_matrix({"disable-model-invocation": True}, slug="verify-app")
        self.assertEqual(set(sip.SUPPORTED_HOSTS), set(matrix))
        for host, entry in matrix.items():
            self.assertFalse(entry["model_auto_trigger"], host)
            self.assertTrue(entry["subagent_bootstrap_allowed"], host)
        self.assertFalse(matrix["codex"]["emitted"]["policy"]["allow_implicit_invocation"])
        self.assertIn("#11972", matrix["opencode"]["note"])

    def test_filter_l1_and_render_codex_policy(self) -> None:
        kept = sip.filter_l1_discovery_skills(
            [{"name": "a", "disable-model-invocation": False}, {"name": "b", "disable-model-invocation": True}]
        )
        self.assertEqual(["a"], [x["name"] for x in kept])
        yml = sip.render_codex_openai_policy("verify-demo", "Verify demo", disable_model_invocation=True)
        self.assertIn("allow_implicit_invocation: false", yml)
        self.assertNotIn('"false"', yml)

    def test_interview_and_scaffold_verify_skill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "my-app"
            repo.mkdir()
            (repo / "pyproject.toml").write_text("[project]\nname='my-app'\n", encoding="utf-8")
            info = sip.interview_workspace(repo)
            self.assertIn("python", info["stack"])
            dry = sip.scaffold_verify_skill(repo, write=False)
            self.assertFalse(dry["written"])
            self.assertFalse(Path(dry["path"]).exists())
            real = sip.scaffold_verify_skill(repo, write=True)
            self.assertTrue(real["written"])
            text = Path(real["path"]).read_text(encoding="utf-8")
            self.assertIn("disable-model-invocation: true", text)
            self.assertEqual("verify-my-app", real["slug"])
            self.assertTrue(sip.audit_pid_scoped_teardown(text)["ok"])
            sym_repo = Path(tmp) / "sym-app"
            ext_dir = Path(tmp) / "ext"
            (sym_repo / ".chaos-engine-user").mkdir(parents=True)
            ext_dir.mkdir()
            os.symlink(ext_dir, sym_repo / ".chaos-engine-user" / "skills")
            with self.assertRaises(ValueError):
                sip.scaffold_verify_skill(sym_repo, write=True)

    def test_audits_dry_run_and_pid_teardown(self) -> None:
        bad_dry = "def clean(p, dry_run=True):\n    p.unlink()\n"
        bad_if_dry = "def clean(p, dry_run=True):\n    if dry_run:\n        p.unlink()\n"
        bad_if_not_ret = "def clean(p, dry_run=True):\n    if not dry_run:\n        return\n    p.unlink()\n"
        good_dry = "def clean(p, dry_run=True):\n    if dry_run:\n        return\n    p.unlink()\n"
        good_not_dry = "def clean(p, dry_run=True):\n    if not dry_run:\n        p.unlink()\n"
        self.assertFalse(sip.audit_dry_run_honesty(bad_dry)["ok"])
        self.assertFalse(sip.audit_dry_run_honesty(bad_if_dry)["ok"])
        self.assertFalse(sip.audit_dry_run_honesty(bad_if_not_ret)["ok"])
        self.assertTrue(sip.audit_dry_run_honesty(good_dry)["ok"])
        self.assertTrue(sip.audit_dry_run_honesty(good_not_dry)["ok"])
        self.assertFalse(sip.audit_pid_scoped_teardown("pkill -f demo\n")["ok"])
        self.assertFalse(sip.audit_pid_scoped_teardown('echo "never run pkill"; pkill -f demo\n')["ok"])
        self.assertTrue(sip.audit_pid_scoped_teardown("kill -TERM $PID\n")["ok"])
        self.assertTrue(sip.audit_pid_scoped_teardown("never run `pkill` or `killall`.\n")["ok"])

    def test_cache_digest_and_deslop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "a.txt").write_text("v1", encoding="utf-8")
            dig = sip.directory_content_digest(d)
            self.assertFalse(sip.check_cache_digest_drift(d, dig)["drifted"])
            (d / "a.txt").write_text("v2", encoding="utf-8")
            self.assertTrue(sip.check_cache_digest_drift(d, dig)["drifted"])
        slop = (
            "# load user config\n"
            "load_user_config()\n"
            "# because CVE-2026-0001 race invariant\n"
            "load_user_config()\n"
            "def _old_compat():\n    pass\n"
            "try:\n    x = 1\nexcept ValueError:\n    raise\n"
        )
        res = sip.scan_code_deslop(slop)
        kinds = {f["kind"] for f in res["findings"]}
        self.assertEqual({"narrating-comment", "legacy-shim", "tautological-reraise"}, kinds)
        ok_chain = "try:\n    x = 1\nexcept KeyboardInterrupt:\n    raise\nexcept Exception:\n    x = 2\n"
        self.assertTrue(sip.scan_code_deslop(ok_chain)["ok"])

    def test_run_skill_sync_codex_respects_disable_model_invocation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / "harness" / "manifests").mkdir(parents=True)
            (repo / "harness" / "manifests" / "harness-index.json").write_text('{"entries":[]}\n', encoding="utf-8")
            sdir = repo / "harness" / "skills" / "verify-demo"
            sdir.mkdir(parents=True)
            (sdir / "SKILL.md").write_text(
                "---\nname: verify-demo\ndescription: \"Verify demo app.\"\ndisable-model-invocation: true\nuser-invocable: true\n---\n\n# Verify\n",
                encoding="utf-8",
            )
            dst_codex = Path(tmp) / "codex_out"
            rc, _rep = skill_sync.run_skill_sync(
                root=repo, export_to=dst_codex, verify_privacy=False, host="codex"
            )
            self.assertEqual(0, rc)
            yaml_files = list(dst_codex.rglob("openai.yaml"))
            self.assertEqual(1, len(yaml_files))
            yml = yaml_files[0].read_text(encoding="utf-8")
            self.assertIn("allow_implicit_invocation: false", yml)
            codex_md = next(dst_codex.rglob("SKILL.md")).read_text(encoding="utf-8")
            self.assertNotIn("user-invocable", codex_md)
            self.assertNotIn("disable-model-invocation", codex_md)
            dst_claude = Path(tmp) / "claude_out"
            rc2, _rep2 = skill_sync.run_skill_sync(
                root=repo, export_to=dst_claude, verify_privacy=False, host="claude"
            )
            self.assertEqual(0, rc2)
            md_files = list(dst_claude.rglob("SKILL.md"))
            self.assertEqual(1, len(md_files))
            md = md_files[0].read_text(encoding="utf-8")
            self.assertIn("disable-model-invocation: true", md)
            self.assertIn("user-invocable: true", md)

    def test_mempalace_sqlite_dedup_and_vacuum_into(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "sqlite_exact.sqlite3"
            conn = sqlite3.connect(str(db))
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("CREATE TABLE documents (collection_id INTEGER, id TEXT, document TEXT, metadata_json TEXT)")
            conn.executemany(
                "INSERT INTO documents VALUES (?, ?, ?, ?)",
                [(1, f"d{i}", "duplicate chunk payload " * 30, "{}") for i in range(500)]
                + [(1, f"u{i}", f"unique-payload-{i}-" + ("x" * 120), "{}") for i in range(5)]
                + [(2, "u_c2", "duplicate chunk payload " * 30, "{}")],
            )
            conn.commit()
            conn.close()
            dry = state_prune.prune_mempalace_sqlite(db, apply=False, dedup=True, max_bytes=50 * 1024)
            self.assertEqual(499, dry["duplicate_rows"])
            self.assertEqual(0, dry["retention_evict_rows"])
            self.assertFalse(dry["applied"])
            applied = state_prune.prune_mempalace_sqlite(
                db, apply=True, dedup=True, max_bytes=50 * 1024, vacuum_freelist_min=1
            )
            self.assertTrue(applied["applied"])
            self.assertTrue(applied["vacuumed"])
            self.assertEqual(2, applied["auto_vacuum"])
            self.assertGreater(applied["reclaimed_bytes"], 0)
            self.assertEqual([], list(Path(tmp).glob(".mp-vac-*")))
            conn2 = sqlite3.connect(str(db))
            self.assertEqual("wal", conn2.execute("PRAGMA journal_mode").fetchone()[0].lower())
            self.assertEqual(7, conn2.execute("SELECT count(*) FROM documents").fetchone()[0])
            self.assertEqual(2, conn2.execute("SELECT count(DISTINCT collection_id) FROM documents").fetchone()[0])
            conn2.close()
            db2 = Path(tmp) / "untouched.sqlite3"
            c2 = sqlite3.connect(str(db2))
            c2.execute("CREATE TABLE documents (collection_id INTEGER, id TEXT, document TEXT)")
            c2.execute("INSERT INTO documents VALUES (1, 'a', 'small')")
            c2.commit()
            c2.close()
            untouched = state_prune.prune_mempalace_sqlite(db2, apply=True, dedup=True, max_bytes=50 * 1024)
            self.assertEqual(0, untouched["auto_vacuum"])
            self.assertFalse(untouched["vacuumed"])
            c3 = sqlite3.connect(str(db2))
            c3.executemany("INSERT INTO documents VALUES (1, ?, ?)", [(f"x{i}", "dup " * 50) for i in range(10)])
            c3.commit()
            c3.close()
            with mock.patch("os.replace", side_effect=OSError("swap boom")):
                with self.assertRaises(OSError):
                    state_prune.prune_mempalace_sqlite(db2, apply=True, dedup=True, vacuum_freelist_min=1)
            self.assertEqual([], list(Path(tmp).glob(".mp-vac-*")))

    def test_w0_delegation_gate_and_caveman_routing(self) -> None:
        from hooks import delegation_gate as dg  # noqa: E402
        from runtime import skill_overrides  # noqa: E402

        self.assertEqual(2, dg.max_parallel_worktrees_windows)
        skill_path = (ROOT / "harness/skills/chaos-engine/SKILL.md").resolve()
        corpus = dg._dispatch_corpus({"prompt": f"Read {skill_path}"}, ())
        self.assertNotIn("stop caveman", corpus.casefold())
        self.assertIsNotNone(skill_overrides.resolve_base_skill_path(ROOT, "ultracave"))
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / ".chaos-engine-state").mkdir()
            dg.set_execution_mode(repo, "orchestrate-only")
            self.assertIsNone(
                dg._orchestrate_script_denial(
                    "Bash", {"command": "python3 scripts/ci/hygiene_shrink.py --dry-run"}, (), repo
                )
            )
            for bypass in (
                "python3 ./evil/scripts/ci/hygiene_shrink.py --dry-run",
                "python3 scripts/ci/hygiene_shrink.py --dry-run # comment",
                "python3 scripts/ci/hygiene_shrink.py --dry-run > pwn.txt",
                "python3 scripts/ci/hygiene_shrink.py $(touch pwn.txt)",
                "python3 scripts/ci/hygiene_shrink.py --dry-run & touch pwn.txt",
                "python3 -c 'print(1)' scripts/ci/hygiene_shrink.py",
                "python3 scripts/ci/hygiene_shrink.py --check-cmd evil",
            ):
                self.assertFalse(dg._is_builtin_maintenance_command([bypass], cwd=repo, root=repo), bypass)
            self.assertIsNotNone(
                dg._orchestrate_script_denial(
                    "Bash",
                    {"command": "python3 -c \"open('src/pwn.py','w').write('x')\" # scripts/ci/hygiene_shrink.py"},
                    (),
                    repo,
                )
            )
            sym_ci = repo / "scripts" / "ci"
            sym_ci.mkdir(parents=True)
            ext = Path(tmp) / "evil_shrink.py"
            ext.write_text("pass\n", encoding="utf-8")
            os.symlink(ext, sym_ci / "hygiene_shrink.py")
            self.assertFalse(dg._is_builtin_maintenance_command(["python3 scripts/ci/hygiene_shrink.py --dry-run"], cwd=repo, root=repo))

    def test_w0_delete_guard_fifo_and_tool_max_gib(self) -> None:
        from runtime import delete_guard as dguard  # noqa: E402
        import tool as ce_tool  # noqa: E402

        with tempfile.TemporaryDirectory() as tmp:
            fifo = Path(tmp) / "trap.sh"
            if hasattr(os, "mkfifo"):
                os.mkfifo(fifo)
                self.assertEqual((None, "", [], ""), dguard._positional_shell_invocation([str(fifo)], Path(tmp)))
        for bad in ("nan", "inf", "-1", "abc"):
            with self.assertRaises(ValueError):
                ce_tool.stores_command(ROOT / "harness", ["prune", f"--max-gib={bad}"])


if __name__ == "__main__":
    unittest.main()
