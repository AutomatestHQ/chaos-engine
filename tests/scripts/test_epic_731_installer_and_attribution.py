#!/usr/bin/env python3
"""Regression tests for Epic #731: installer self-heal, migration UX, #730 bulk credits, #729 DAG attribution, and pins."""
from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestEpic731InstallerSelfHeal(unittest.TestCase):
    def test_memory_timeout_lock_sweep_and_inprocess_fallback(self):
        hosts = _load(ROOT / "harness" / "runtime" / "hosts.py", "ce_hosts_731")
        with tempfile.TemporaryDirectory() as td:
            project = Path(td)
            mem = project / ".memory"
            (mem / "objects").mkdir(parents=True)
            (mem / "objects" / "ok.json").write_text('{"id": "1"}\n', encoding="utf-8")
            stale_lock = mem / "index.lock"
            stale_lock.write_text("123", encoding="utf-8")
            old = time.time() - 120
            os.utime(stale_lock, (old, old))
            (project / ".chaos-engine").mkdir()
            (project / ".chaos-engine" / "tool.py").write_text("# stub\n", encoding="utf-8")

            hosts._MEMORY_PROBE_CACHE.clear()
            with mock.patch.object(
                hosts.subprocess,
                "run",
                side_effect=subprocess.TimeoutExpired(cmd=["memory"], timeout=45),
            ) as run_mock:
                res = hosts.retrieval_runtime_status(project)
            self.assertEqual(2, run_mock.call_count)
            self.assertFalse(stale_lock.exists())
            self.assertEqual("degraded", res["status"])
            self.assertEqual("memory-check-timeout-self-healed", res["code"])

            # Dynamic timeout scales 45..120
            self.assertEqual(45, hosts._dynamic_memory_timeout(0))
            self.assertEqual(120, hosts._dynamic_memory_timeout(2000))

            # Cache hit on healthy probe with identical store fingerprint
            hosts._MEMORY_PROBE_CACHE.clear()
            ok_pair = [
                mock.Mock(returncode=0, stdout=json.dumps({"ok": True}), stderr=""),
                mock.Mock(returncode=0, stdout=json.dumps({"ok": True, "data": {"valid": True}}), stderr=""),
            ]
            with mock.patch.object(hosts.subprocess, "run", side_effect=ok_pair) as run_mock:
                first = hosts.retrieval_runtime_status(project)
                second = hosts.retrieval_runtime_status(project)
            self.assertEqual("healthy", first["status"])
            self.assertEqual("healthy", second["status"])
            self.assertEqual(2, run_mock.call_count)

    def test_final_install_doctor_catches_subprocess_error_and_headline_styling(self):
        boot = _load(ROOT / "installer" / "bootstrap.py", "ce_boot_731")
        with tempfile.TemporaryDirectory() as td:
            project = Path(td)
            fallback = {"status": "healthy", "components": {"core": {"status": "healthy"}}}

            def raise_timeout(_project, **_kw):
                raise subprocess.TimeoutExpired(cmd=["memory", "check"], timeout=30)

            with mock.patch.object(boot, "installed_core_doctor", return_value=raise_timeout):
                res = boot.final_install_doctor(project / ".chaos-engine", project, fallback)
            self.assertEqual(fallback, res)

        panel = boot.format_install_failure_panel(
            step_index=1,
            step_total=2,
            step_name="Verify installation",
            cause="boom",
            cause_on_checklist=False,
            issue_url="https://github.com/ShaftHQ/chaos-engine/issues/new?template=chaos-engine-installer.yml",
            repository="ShaftHQ/chaos-engine",
            project=None,
            prompt="fix",
            unicode=True,
            color=True,
            intensity=True,
            hyperlinks=False,
            copied=False,
        )
        self.assertIn("\x1b[1;91m", panel)
        self.assertIn("--copy-prompt", panel)
        self.assertIn("CHAOS_ENGINE_COPY_PROMPT=1", panel)

    def test_setup_optimizer_aligns_git_mempalace_via_resolve_palace(self):
        opt = _load(ROOT / "harness" / "runtime" / "setup_optimizer.py", "ce_opt_731")
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            palace = repo / ".git" / "chaos-engine" / "mempalace"
            palace.mkdir(parents=True)
            with mock.patch("runtime.stores.ensure_mempalace_project_config") as ensure_cfg:
                out = opt.optimize_setup(repo, dry_run=False)
            ensure_cfg.assert_called_once_with(repo)
            self.assertIn("mempalace-config", out["heal"]["fixed"])

    def test_quiet_pack_post_install_and_migrate_to_user_pipe_ux(self):
        boot = _load(ROOT / "installer" / "bootstrap.py", "ce_boot_731_ux")
        with mock.patch.object(boot.shutil, "which", return_value=None):
            hint = boot._format_migrate_to_user_hint("ShaftHQ/chaos-engine")
        if os.name == "nt":
            self.assertIn("$env:CHAOS_ENGINE_MIGRATE_TO_USER=1", hint)
        else:
            self.assertIn("bash -s -- --migrate-to-user", hint)

        with tempfile.TemporaryDirectory() as td:
            project = Path(td)
            script = project / "scripts" / "mcp" / "install_shaft_agentic_tools.py"
            script.parent.mkdir(parents=True)
            script.write_text(
                "import json, os, sys\n"
                "# supports --ensure-up-to-date\n"
                "assert '--ensure-up-to-date' in sys.argv and '--json' in sys.argv\n"
                "assert os.environ.get('SHAFT_MCP_BOOTSTRAP_BANNER_SHOWN') == '1'\n"
                "print(json.dumps({'status': 'noop'}))\n",
                encoding="utf-8",
            )
            entry = {
                "pack": "shaft",
                "script": "scripts/mcp/install_shaft_agentic_tools.py",
                "args": ["--install-shaft-skills", "--install-shaft-cli"],
            }
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                code = boot.run_pack_post_install(
                    project,
                    "ShaftHQ/chaos-engine",
                    "a" * 40,
                    entry,
                    capture=True,
                    verbose=False,
                )
            self.assertEqual(0, code)
            log_file = project / ".chaos-engine-state" / "logs" / "pack-post-install-shaft.log"
            self.assertTrue(log_file.is_file())
            self.assertIn("noop", log_file.read_text(encoding="utf-8"))

        # install_options + install.sh + install.ps1 honor CHAOS_ENGINE_MIGRATE_TO_USER
        from runtime import install_config, install_options

        opt = install_options.BY_KEY["install.migrate_to_user"]
        self.assertEqual(("CHAOS_ENGINE_MIGRATE_TO_USER",), opt.env)
        self.assertFalse(opt.cli_only)
        with tempfile.TemporaryDirectory() as td:
            resolved = install_config.resolve_config(Path(td), environ={"CHAOS_ENGINE_MIGRATE_TO_USER": "1"})
            self.assertTrue(resolved.values["install.migrate_to_user"])
        self.assertIn("CHAOS_ENGINE_MIGRATE_TO_USER", (ROOT / "install.sh").read_text(encoding="utf-8"))
        self.assertIn("CHAOS_ENGINE_MIGRATE_TO_USER", (ROOT / "install.ps1").read_text(encoding="utf-8"))


class TestEpic731CreditsAndAttribution(unittest.TestCase):
    def test_bulk_issue_pagination_early_stop_and_pr_exclusion_730(self):
        from runtime import credits

        self.assertEqual(12, credits.BULK_ISSUE_THRESHOLD)
        calls: list[str] = []

        def fake_gh(argv, **_kw):
            ep = argv[-1]
            calls.append(ep)
            if "issues?state=all" in ep and "page=1" in ep:
                rows = [
                    {"number": 200 - i, **({"pull_request": {}} if i % 2 else {}), "user": {"login": f"u{i}", "id": 1000 + i, "type": "User"}}
                    for i in range(100)
                ]
                return subprocess.CompletedProcess(argv, 0, json.dumps(rows), "")
            if "issues?state=all" in ep and "page=2" in ep:
                # min(page_numbers) = 50 < min_target(180) -> early stop without page 3
                rows = [{"number": 99 - i, "user": {"login": "old", "id": 99, "type": "User"}} for i in range(50)]
                return subprocess.CompletedProcess(argv, 0, json.dumps(rows), "")
            if "issues/comments" in ep:
                return subprocess.CompletedProcess(
                    argv,
                    0,
                    json.dumps([{"issue_url": "https://api.github.com/repos/x/y/issues/200", "user": {"login": "commenter1", "id": 77, "type": "User"}}]),
                    "",
                )
            if ep.startswith("users/"):
                return subprocess.CompletedProcess(argv, 0, json.dumps({"id": 77, "name": "Commenter One"}), "")
            return subprocess.CompletedProcess(argv, 1, "", "err")

        targets = list(range(180, 195))  # 15 >= BULK_ISSUE_THRESHOLD
        doc = credits.collect_issue_credits("ShaftHQ/chaos-engine", targets, root=ROOT, runner=fake_gh)
        logins = {c["login"] for c in doc["contributors"]}
        self.assertIn("u6", logins)  # issue 194
        self.assertNotIn("u7", logins)  # PR 193 excluded
        self.assertFalse(any("page=3" in c for c in calls))

    def test_collect_issue_credits_uses_chunked_graphql_and_caches_rest_pages(self):
        import unittest.mock
        from runtime import credits

        gql_calls: list[str] = []

        def fake_subproc(argv, **_kw):
            if "graphql" in argv:
                q = argv[-1]
                gql_calls.append(q)
                import re as _re
                nums = [int(m.group(1)) for m in _re.finditer(r"i(\d+):", q)]
                repo_node = {
                    f"i{n}": {
                        "__typename": "Issue",
                        "number": n,
                        "title": f"Issue {n}",
                        "body": "",
                        "author": {"login": "MohabMohie", "__typename": "User", "databaseId": 19201898, "name": "Mohab Mohie"},
                        "comments": {"nodes": []},
                    }
                    for n in nums
                }
                return subprocess.CompletedProcess(argv, 0, json.dumps({"data": {"repository": repo_node}}), "")
            raise AssertionError(f"unexpected REST fallback call: {argv}")

        targets = list(range(800, 830))  # 30 >= BULK_ISSUE_THRESHOLD -> 2 GraphQL chunks
        with unittest.mock.patch("subprocess.run", side_effect=fake_subproc):
            doc = credits.collect_issue_credits("ShaftHQ/chaos-engine", targets, root=ROOT)
        self.assertEqual(2, len(gql_calls))
        self.assertEqual(["MohabMohie"], [c["login"] for c in doc["contributors"]])

        rest_calls: list[str] = []

        def fake_rest(argv, **_kw):
            ep = argv[-1]
            rest_calls.append(ep)
            if "issues?state=all" in ep:
                return subprocess.CompletedProcess(
                    argv,
                    0,
                    json.dumps([
                        {"number": 644, "title": "Epic", "body": "Consolidates #636", "user": {"login": "MohabMohie", "id": 19201898, "type": "User"}},
                        {"number": 636, "title": "Child", "body": "", "user": {"login": "Abdelrahman984", "id": 136010526, "type": "User"}},
                    ]),
                    "",
                )
            if "issues/comments" in ep:
                return subprocess.CompletedProcess(argv, 0, "[]", "")
            return subprocess.CompletedProcess(argv, 1, "", "err")

        doc2 = credits.collect_issue_credits("ShaftHQ/chaos-engine", [644], root=ROOT, runner=fake_rest)
        self.assertEqual({"MohabMohie", "Abdelrahman984"}, {c["login"] for c in doc2["contributors"]})
        self.assertEqual(1, sum("issues?state=all" in c for c in rest_calls))
        self.assertEqual(1, sum("issues/comments" in c for c in rest_calls))

    def test_rewrite_attribution_dag_preserves_trees_timezones_and_github_committer_729(self):
        prune = _load(ROOT / "scripts" / "maint" / "prune_parent_repo_history.py", "ce_prune_731")
        mm = prune.parse_mailmap(
            "Mohab Mohie <19201898+MohabMohie@users.noreply.github.com> ChaosEngine <chaosengine@mail.grokbot.com>\n"
            "Omar Elsheikh <115443056+OmarElsheikh1@users.noreply.github.com> <247170555+OmarElsheikh-QA@users.noreply.github.com>\n"
        )
        aliases = json.loads((ROOT / ".github" / "contributor-aliases.json").read_text(encoding="utf-8"))
        self.assertEqual(
            ("Mohab Mohie", "19201898+MohabMohie@users.noreply.github.com"),
            prune.normalize_git_identity("ChaosEngine", "chaosengine@mail.grokbot.com", mailmap=mm, aliases=aliases),
        )
        self.assertEqual(
            ("GitHub", "noreply@github.com"),
            prune.normalize_git_identity("GitHub", "noreply@github.com", mailmap=mm, aliases=aliases, is_committer=True),
        )

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
            (repo / ".github").mkdir()
            (repo / ".github" / "contributor-aliases.json").write_text(
                (ROOT / ".github" / "contributor-aliases.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            (repo / ".mailmap").write_text((ROOT / ".mailmap").read_text(encoding="utf-8"), encoding="utf-8")
            (repo / "f.txt").write_text("v1\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            env1 = {
                **os.environ,
                "GIT_AUTHOR_NAME": "ChaosEngine",
                "GIT_AUTHOR_EMAIL": "chaosengine@mail.grokbot.com",
                "GIT_AUTHOR_DATE": "1700000000 +0200",
                "GIT_COMMITTER_NAME": "GitHub",
                "GIT_COMMITTER_EMAIL": "noreply@github.com",
                "GIT_COMMITTER_DATE": "1700000100 -0500",
            }
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "feat: legacy commit"], cwd=repo, env=env1, check=True)
            old_tree = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD^{tree}"], text=True).strip()

            rc = prune.main(["--repo", str(repo), "--rewrite-attribution", "--offline", "--apply", "--json"])
            self.assertEqual(0, rc)
            self.assertEqual(old_tree, subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD^{tree}"], text=True).strip())
            fmt = subprocess.check_output(["git", "-C", str(repo), "log", "-n", "1", "--date=raw", "--format=%an|%ae|%ad|%cn|%ce|%cd"], text=True).strip()
            self.assertEqual(
                "Mohab Mohie|19201898+MohabMohie@users.noreply.github.com|1700000000 +0200|GitHub|noreply@github.com|1700000100 -0500",
                fmt,
            )

    def test_transitive_epic_consolidation_tier0_and_strict_4key_uniqueness(self):
        from runtime import credits

        prune = _load(ROOT / "scripts" / "maint" / "prune_parent_repo_history.py", "ce_prune_731_t0")

        # Strict 4-key deduplication & primary-author exclusion
        raw_recs = [
            {"login": "OmarElsheikh1", "id": 115443056, "name": "Omar Elsheikh", "email": "115443056+OmarElsheikh1@users.noreply.github.com", "issues": [697], "roles": ["opener"], "trailer": "Co-authored-by: Omar Elsheikh <115443056+OmarElsheikh1@users.noreply.github.com>"},
            {"login": "OmarElsheikh1", "id": 115443056, "name": "Omar Elsheikh", "email": "115443056+OmarElsheikh1@users.noreply.github.com", "issues": [703], "roles": ["commenter"], "trailer": "Co-authored-by: Omar Elsheikh <115443056+OmarElsheikh1@users.noreply.github.com>"},
            {"login": "MohabMohie", "id": 19201898, "name": "Mohab Mohie", "email": "19201898+MohabMohie@users.noreply.github.com", "issues": [731], "roles": ["opener"], "trailer": "Co-authored-by: Mohab Mohie <19201898+MohabMohie@users.noreply.github.com>"},
        ]
        deduped = credits.deduplicate_contributors(raw_recs, exclude_logins={"MohabMohie"})
        self.assertEqual(1, len(deduped))
        self.assertEqual([697, 703], deduped[0]["issues"])

        # Transitive expansion in collect_issue_credits (Epic #644 -> #636, #639)
        def fake_gh(argv, **_kw):
            ep = argv[-1]
            if "issues?state=all" in ep:
                return subprocess.CompletedProcess(
                    argv,
                    0,
                    json.dumps([
                        {"number": 644, "title": "Epic: Consolidation", "body": "Consolidates #636, #639", "user": {"login": "MohabMohie", "id": 19201898, "type": "User"}},
                        {"number": 636, "title": "Child 1", "body": "Consolidated into #644", "user": {"login": "Abdelrahman984", "id": 136010526, "type": "User"}},
                        {"number": 639, "title": "Child 2", "body": "Superseded by #644", "user": {"login": "AfnanElnomrosy", "id": 11061082, "type": "User"}},
                    ]),
                    "",
                )
            return subprocess.CompletedProcess(argv, 0, "[]", "")

        doc = credits.collect_issue_credits("ShaftHQ/chaos-engine", [644], root=ROOT, runner=fake_gh)
        logins = {c["login"] for c in doc["contributors"]}
        self.assertEqual({"Abdelrahman984", "AfnanElnomrosy", "MohabMohie"}, logins)
        trailers = credits.render_coauthor_trailers(doc, exclude_logins={"MohabMohie"})
        self.assertEqual(2, len(trailers))

        # Tier 0 Epic-to-child propagation including state_reason="not_planned" consolidated children
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Mohab Mohie"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "19201898+MohabMohie@users.noreply.github.com"], check=True)
            (repo / ".github").mkdir()
            (repo / ".github" / "contributor-aliases.json").write_text(
                (ROOT / ".github" / "contributor-aliases.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            (repo / "a.txt").write_text("x\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(
                ["git", "-C", str(repo), "commit", "-q", "-m", "feat: ship epic (#644)\n\nCo-authored-by: Mohab Mohie <19201898+MohabMohie@users.noreply.github.com>\nCo-authored-by: Abdelrahman <136010526+Abdelrahman984@users.noreply.github.com>"],
                check=True,
            )
            plan = prune.plan_retroactive_attribution(
                repo,
                issues_data=[
                    {"number": 644, "state": "closed", "state_reason": "completed", "title": "Epic", "body": "Consolidates #636, #639", "user": {"login": "MohabMohie", "id": 19201898, "type": "User"}},
                    {"number": 636, "state": "closed", "state_reason": "not_planned", "title": "Child", "body": "Consolidated into #644", "user": {"login": "Abdelrahman984", "id": 136010526, "type": "User"}},
                    {"number": 639, "state": "closed", "state_reason": "not_planned", "title": "Child 2", "body": "Consolidated into #644", "user": {"login": "AfnanElnomrosy", "id": 11061082, "type": "User"}},
                ],
                comments_data=[],
            )
            self.assertEqual([], plan["uncreditedClosedIssueContributors"])
            self.assertGreaterEqual(plan["tierHits"]["tier0_consolidated"], 2)
            msg = next(iter(plan["plannedMessages"].values()))
            self.assertEqual(1, msg.count("136010526+Abdelrahman984@users.noreply.github.com"))
            self.assertEqual(1, msg.count("11061082+AfnanElnomrosy@users.noreply.github.com"))
            self.assertNotIn("19201898+MohabMohie@users.noreply.github.com", msg)



class TestPost733LiveInstallerAndDoctorFixes(unittest.TestCase):
    def test_migrate_to_user_routing_across_cli_user_layer_install_and_hint(self):
        cli = _load(ROOT / "installer" / "cli.py", "ce_cli_mig_fix")
        self.assertEqual("bootstrap.py", cli.target_for(["--migrate-to-user"]))
        self.assertEqual("bootstrap.py", cli.target_for(["install", "--migrate-to-user"]))
        self.assertEqual("install.py", cli.target_for(["install", "--project", "."]))
        b_args = cli.bootstrap_args(["install", "--migrate-to-user"], "/tmp/proj")
        self.assertNotIn("install", b_args)
        self.assertIn("--migrate-to-user", b_args)
        self.assertIn("--project", b_args)

        ul = _load(ROOT / "harness" / "runtime" / "user_layer.py", "ce_ul_mig_fix")
        self.assertIn("bootstrap.py", ul._PAYLOAD_PATHS)
        win_shim = ul._windows_shim_py()
        self.assertIn("--migrate-to-user", win_shim)
        self.assertIn("bootstrap.py", win_shim)
        with tempfile.TemporaryDirectory() as td:
            shim_path = ul._write_shim(Path(td))
            shim_txt = shim_path.read_text(encoding="utf-8")
            self.assertIn("--migrate-to-user", shim_txt)
            self.assertIn("bootstrap.py", shim_txt)

        boot = _load(ROOT / "installer" / "bootstrap.py", "ce_boot_mig_hint_fix")
        with mock.patch.object(boot.shutil, "which", return_value="/usr/local/bin/chaosengine-harness"):
            both_hint = boot._format_migrate_to_user_hint("ShaftHQ/chaos-engine")
        self.assertIn("chaosengine-harness --migrate-to-user", both_hint)
        self.assertNotIn("chaosengine-harness install --migrate-to-user", both_hint)
        if os.name != "nt":
            self.assertIn("bash -s -- --migrate-to-user", both_hint)

        inst = _load(ROOT / "installer" / "install.py", "ce_inst_mig_delegate")
        with mock.patch.object(inst.subprocess, "run") as fake_run:
            fake_run.return_value = subprocess.CompletedProcess(["python"], 0)
            rc = inst._delegate_migrate_to_bootstrap(["install", "--migrate-to-user", "--project", "/tmp/demo"])
        self.assertEqual(0, rc)
        called_argv = fake_run.call_args[0][0]
        self.assertTrue(str(called_argv[1]).endswith("bootstrap.py"))
        self.assertNotIn("install", called_argv[2:])
        self.assertIn("--migrate-to-user", called_argv)

    def test_consumer_mode_marker_migrates_to_state_config_json_silently(self):
        opt = _load(ROOT / "harness" / "runtime" / "setup_optimizer.py", "ce_opt_consumer_mig")
        cfg = _load(ROOT / "harness" / "runtime" / "install_config.py", "ce_cfg_consumer_mig")
        cm = _load(ROOT / "harness" / "runtime" / "consumer_mode.py", "ce_cm_consumer_mig")
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            marker = proj / ".chaos-engine-state" / "consumer-mode"
            marker.parent.mkdir(parents=True)
            marker.write_text("consumer\n", encoding="utf-8")
            res = opt.heal_upgrade_debris(proj, home=proj / "home", dry_run=False)
            self.assertIn("config:install.git_visibility", res["fixed"])
            self.assertFalse(marker.exists())
            state_cfg = proj / ".chaos-engine-state" / "config.json"
            self.assertTrue(state_cfg.is_file())
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_CONFIG_HOME": str(proj / "cfg")}, clear=False):
                os.environ.pop("CHAOS_ENGINE_CONSUMER", None)
                resolved = cfg.resolve_config(proj)
                buf = io.StringIO()
                cfg.announce(resolved, stream=buf)
                self.assertEqual("excluded", resolved.values["install.git_visibility"])
                self.assertEqual("project-state", resolved.sources["install.git_visibility"])
                self.assertEqual("", buf.getvalue())
                self.assertTrue(cm.enabled(proj))

    def test_stale_graphify_auto_refreshes_in_optimizer_and_worktree_advisory_counts_healthy(self):
        opt = _load(ROOT / "harness" / "runtime" / "setup_optimizer.py", "ce_opt_graphify_fix")
        boot = _load(ROOT / "installer" / "bootstrap.py", "ce_boot_counts_fix")
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            with (
                mock.patch.dict(os.environ, {"CHAOS_ENGINE_SKIP_TOOLS": "0"}, clear=False),
                mock.patch("runtime.stores.graphify_doctor_row", return_value={"status": "sync-advisory", "detail": "stale - indexed=" + "a" * 40 + " requested=" + "b" * 40}),
                mock.patch("runtime.stores.refresh") as fake_refresh,
                mock.patch("runtime.stores.graph_freshness", return_value=(True, "ok")),
            ):
                res = opt.heal_upgrade_debris(proj, home=proj / "home", dry_run=False)
            fake_refresh.assert_called_once()
            self.assertIn("graphify-refresh", res["fixed"])

        healthy, total, attention = boot.doctor_component_counts(
            {
                "core": {"status": "healthy", "taskImpact": "required"},
                "graphify": {
                    "status": "sync-advisory",
                    "taskImpact": "required-when-indexed",
                    "detail": "index is the default-branch snapshot; not current for this worktree",
                },
            }
        )
        self.assertEqual((2, 2, ()), (healthy, total, attention))

        h2, t2, att2 = boot.doctor_component_counts(
            {
                "core": {"status": "healthy", "taskImpact": "required"},
                "graphify": {
                    "status": "sync-advisory",
                    "taskImpact": "required-when-indexed",
                    "detail": "stale - indexed=" + "a" * 40 + " requested=" + "b" * 40,
                },
            }
        )
        self.assertEqual((1, 2, ("graphify sync-advisory",)), (h2, t2, att2))

    def test_keyboard_interrupt_returns_130_without_traceback_in_install_and_bootstrap(self):
        inst = _load(ROOT / "installer" / "install.py", "ce_inst_sigint_130")
        stderr = io.StringIO()
        with (
            mock.patch.object(sys, "argv", ["install.py", "doctor", "--project", "."]),
            mock.patch.object(inst, "_command_result", side_effect=KeyboardInterrupt()),
            redirect_stderr(stderr),
        ):
            rc = inst.main()
        self.assertEqual(130, rc)
        self.assertIn("ChaosEngine: interrupted (exit 130).", stderr.getvalue())
        self.assertNotIn("Traceback", stderr.getvalue())


class TestIssues742To744SelectiveHostsDryRunAndWindowsStoreStub(unittest.TestCase):
    def test_issues_742_to_744(self):
        boot = _load(ROOT / "installer/bootstrap.py", "ce_boot_742")
        hosts = _load(ROOT / "harness/runtime/hosts.py", "ce_hosts_742")
        self.assertIn("; updated files: ", (ROOT / "installer/bootstrap_parts/05.py").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            (proj / ".claude").mkdir()
            (proj / ".claude/settings.json").write_text("{}\n", encoding="utf-8")
            (proj / ".grok/hooks").mkdir(parents=True)
            (proj / ".grok/hooks/lifecycle.json").write_text("{}\n", encoding="utf-8")
            rows = boot.dry_run_host_surface_actions(proj, ROOT, ("grok",))
            self.assertEqual([(".grok/hooks/lifecycle.json", "update")], [(r["path"], r["action"]) for r in rows])
            self.assertGreaterEqual(len(boot.dry_run_host_surface_actions(proj, ROOT, None)), 5)
            (proj / ".chaos-engine-state").mkdir()
            (proj / ".chaos-engine-state/host-completion.json").write_text('{"schemaVersion":1,"targets":["grok"]}\n', encoding="utf-8")
            after = hosts.desired_content(hosts.current_images(proj), maven_runtime=None, project=proj)
            self.assertIsNotNone(after[".grok/hooks/lifecycle.json"])
            self.assertIsNone(after[".codex/hooks.json"])
            self.assertEqual(b"{}\n", after[".claude/settings.json"])
            self.assertFalse(any(d.startswith((".codex", ".gemini", ".agents")) for d in hosts.created_directories(proj, after)))
        for h, evt in (("grok", "Stop"), ("claude", "Stop"), ("cursor", "sessionStart")):
            cmd = hosts.chaos_guard_locator_command(windows=False, host=h, event=evt)
            self.assertLessEqual(len(cmd), hosts.HOOK_COMMAND_MAX_CHARS)
            self.assertIn("9009", cmd)
            self.assertIsNone(hosts.powershell_hook_parse_error(cmd))

if __name__ == "__main__":
    unittest.main()
