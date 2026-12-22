"""Issue 595: hook repair, marketplace sweep, mcp-cli conversion, user scope."""
from __future__ import annotations
import json
import os
import subprocess
import sys
import unittest
import unittest.mock
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))
from runtime.install_options import CATALOG  # noqa: E402
from runtime.setup_optimizer import convert_host_mcps_to_cli, heal_upgrade_debris  # noqa: E402
from runtime.stores import resolve_graph_out, user_scoped_project_state  # noqa: E402
from runtime.task_ledger import tasks_root  # noqa: E402
from runtime.user_layer import install_user_layer  # noqa: E402
def _git(path: Path) -> None:
    subprocess.run(["git", "init"], cwd=path, check=True, capture_output=True)
class SetupOptimizerTests(unittest.TestCase):
    def test_broken_plugin_hooks_lose_status_message(self) -> None:
        with self._tmp() as (project, home):
            for name in ("caveman", "ponytail"):
                path = project / "plugins" / name / "plugin.json"
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps({"name": name, "hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "statusMessage": "x"}]}]}}) + "\n", encoding="utf-8", )
            heal_upgrade_debris(project, home=home)
            for name in ("caveman", "ponytail"):
                text = (project / "plugins" / name / "plugin.json").read_text(encoding="utf-8")
                self.assertNotIn("statusMessage", text)
                json.loads(text)
    def test_legacy_marketplace_and_skill_dedupe(self) -> None:
        with self._tmp() as (project, home):
            market = home / ".claude" / "plugins" / "marketplaces"
            (market / "chaos-engine-5c3cbffcf7ef").mkdir(parents=True)
            (market / "chaos-engine-project").mkdir()
            skill = project / ".claude" / "skills" / "chaos-engine"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("local\n", encoding="utf-8")
            plugin = project / "plugins" / "chaos-engine" / "skills" / "chaos-engine"
            plugin.mkdir(parents=True)
            (plugin / "SKILL.md").write_text("plugin\n", encoding="utf-8")
            heal_upgrade_debris(project, home=home)
            self.assertFalse((market / "chaos-engine-5c3cbffcf7ef").exists())
            self.assertTrue((market / "chaos-engine-project").is_dir())
            self.assertFalse(skill.exists())
            self.assertTrue((plugin / "SKILL.md").is_file())
    def test_plugin_cache_survives_hashed_marketplace_sweep(self):
        with self._tmp() as (project, home):
            hashed = "chaos-engine-5c3cbffcf7ef"
            market_hashed = home / ".claude" / "plugins" / "marketplaces" / hashed
            cache_root = home / ".claude" / "plugins" / "cache"
            cache_hashed = cache_root / hashed
            cache_project = cache_root / "chaos-engine-project"
            cache_other = cache_root / "other-plugin"
            for directory in (market_hashed, cache_hashed, cache_project, cache_other):
                directory.mkdir(parents=True)
            (cache_hashed / "plugin.json").write_text("{}\n", encoding="utf-8")
            (cache_project / "plugin.json").write_text("{}\n", encoding="utf-8")
            (cache_other / "plugin.json").write_text("{}\n", encoding="utf-8")
            known = home / ".claude" / "plugins" / "known_marketplaces.json"
            known.write_text(
                json.dumps({hashed: {"installLocation": str(market_hashed)}, "chaos-engine-project": {"installLocation": str(project)}, "claude-plugins-official": {"installLocation": "/tmp/official"}, })
                + "\n",
                encoding="utf-8",
            )
            installed = home / ".claude" / "plugins" / "installed_plugins.json"
            installed.write_text(
                json.dumps(
                    {
                        "version": 2,
                        "plugins": {
                            f"chaos-engine@{hashed}": [{"installPath": str(cache_hashed)}],
                            f"caveman@{hashed}": [{"installPath": str(cache_hashed)}],
                            "chaos-engine@chaos-engine-project": [{"installPath": str(cache_project)}],
                            "other@claude-plugins-official": [{"installPath": str(cache_other)}],
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            healed = heal_upgrade_debris(project, home=home)
            self.assertFalse(market_hashed.exists())
            self.assertFalse(cache_hashed.exists())
            self.assertTrue((cache_project / "plugin.json").is_file())
            self.assertTrue((cache_other / "plugin.json").is_file())
            self.assertEqual([f"marketplace:{hashed}"], [s for s in healed["fixed"] if s.startswith("marketplace:")])
            self.assertEqual([f"plugin-cache:{hashed}"], [s for s in healed["fixed"] if s.startswith("plugin-cache:")])
            known_after = json.loads(known.read_text(encoding="utf-8"))
            self.assertNotIn(hashed, known_after)
            self.assertIn("chaos-engine-project", known_after)
            self.assertIn("claude-plugins-official", known_after)
            installed_after = json.loads(installed.read_text(encoding="utf-8"))
            self.assertNotIn(f"chaos-engine@{hashed}", installed_after["plugins"])
            self.assertNotIn(f"caveman@{hashed}", installed_after["plugins"])
            self.assertIn("chaos-engine@chaos-engine-project", installed_after["plugins"])
            self.assertIn("other@claude-plugins-official", installed_after["plugins"])
    def test_legacy_global_hooks_pruned_and_symlinks_and_dry_run_respected(self) -> None:
        with self._tmp() as (project, home):
            legacy_files = (home / ".grok" / "hooks" / "chaos-engine.json", home / ".copilot" / "hooks" / "chaos-engine.json", home / ".config" / "opencode" / "plugins" / "chaos-engine-user.js", )
            for path in legacy_files:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}\n", encoding="utf-8")
            target_dir = home / "real-target"
            target_dir.mkdir()
            (target_dir / "keep.txt").write_text("keep\n", encoding="utf-8")
            symlink_cache = home / ".claude" / "plugins" / "cache" / "chaos-engine-abcdef123456"
            symlink_cache.parent.mkdir(parents=True, exist_ok=True)
            symlink_cache.symlink_to(target_dir, target_is_directory=True)
            dry = heal_upgrade_debris(project, home=home, dry_run=True)
            for path in legacy_files:
                self.assertTrue(path.is_file())
                self.assertIn(f"legacy-hook:{path.relative_to(home).as_posix()}", dry["fixed"])
            self.assertTrue(symlink_cache.is_symlink())
            real = heal_upgrade_debris(project, home=home, dry_run=False)
            for path in legacy_files:
                self.assertFalse(path.exists())
                self.assertIn(f"legacy-hook:{path.relative_to(home).as_posix()}", real["fixed"])
            self.assertTrue(symlink_cache.is_symlink())
            self.assertTrue((target_dir / "keep.txt").is_file())
    def test_install_user_layer_prunes_legacy_global_hook_files(self) -> None:
        with self._tmp() as (project, home):
            data = project.parent / "data"
            env = {k: v for k, v in os.environ.items() if not k.startswith("CHAOS_ENGINE_") and k not in {"CODEX_HOME", "COPILOT_HOME", "GROK_HOME"}}
            env.update({"CHAOS_ENGINE_USER_HOME": str(home), "CHAOS_ENGINE_USER_DIR": str(data), })
            grok_legacy = home / ".grok" / "hooks" / "chaos-engine.json"
            copilot_legacy = home / ".copilot" / "hooks" / "chaos-engine.json"
            opencode_legacy = home / ".config" / "opencode" / "plugins" / "chaos-engine-user.js"
            for path in (grok_legacy, copilot_legacy, opencode_legacy):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}\n", encoding="utf-8")
            with unittest.mock.patch.dict(os.environ, env, clear=True):
                install_user_layer(home=home, project=project, source=ROOT, commit="cd" * 20, hosts=("claude",), hooks=False)
            self.assertFalse(grok_legacy.exists())
            self.assertFalse(copilot_legacy.exists())
            self.assertFalse(opencode_legacy.exists())
    def test_receipt_owned_project_skills_survive_marketplace_heal(self):
     H=heal_upgrade_debris
     E='utf-8'
     with self._tmp()as(d,r):
      g=r/'.claude/plugins/marketplaces/chaos-engine-project'
      g.mkdir(parents=True)
      n=tuple((d/ab/'chaos-engine'for ab in('.claude/skills','.agents/skills','.grok/skills')))
      for o in n:
       o.mkdir(parents=True)
       (o/'SKILL.md').write_text('owned\n',encoding=E)
      l=d/'.codex/skills/chaos-engine'
      l.mkdir(parents=True)
      (l/'SKILL.md').write_text('copy\n',encoding=E)
      u=[t.relative_to(d).as_posix()for t in n]
      (d/'.chaos-engine-hosts.json').write_text(json.dumps({'createdDirectories':u,'after':{f'{ab}/SKILL.md':None for ab in u}}),encoding=E)
      h=H(d,home=r)
      assert'skills'not in h['skipped']
      for o in n:
       assert'owned\n'==(o/'SKILL.md').read_text(encoding=E)
      assert not l.exists();assert g.is_dir()
     with self._tmp()as(d,r):
      o=d/'.claude/skills/chaos-engine'
      o.mkdir(parents=True)
      (o/'SKILL.md').write_text('local\n',encoding=E)
      h=H(d,home=r)
      assert'skills'not in h['skipped'];assert'local\n'==(o/'SKILL.md').read_text(encoding=E);assert not any(('skills/chaos-engine'in s for s in h['fixed']))
    def _x(self,p,y,z,q=None):
     return subprocess.run(p,cwd=y,env=z,input=q,capture_output=True,text=True,check=False)
    def test_user_payload_stages_scope_paths_and_runs_outside_a_repo(self):
     i=('installer','VERSION','rules','schemas','manifests','profiles')
     with self._tmp()as(d,r):
      w,b,q=(d.parent,d.parent/'outside',d.parent/'data')
      b.mkdir()
      z={k:v for k,v in os.environ.items()if not k.startswith('CHAOS_ENGINE_')and k not in{'CODEX_HOME','COPILOT_HOME','GROK_HOME'}}
      z.update({'CHAOS_ENGINE_USER_HOME':str(r),'CHAOS_ENGINE_USER_DIR':str(q),'CHAOS_ENGINE_CONFIG_HOME':str(w/'config'),'CHAOS_ENGINE_STATE_DIR':str(w/'state'),'CHAOS_ENGINE_CACHE_DIR':str(w/'cache')})
      e='ab'*20
      with unittest.mock.patch.dict(os.environ,z,clear=True):
       h=install_user_layer(home=r,project=d,source=ROOT,commit=e,hosts=('claude',),hooks=False)
      assert'installed'==h['status']
      c=q/'payload'/e
      for a in i:
       assert(c/a).exists(),a
      assert not(b/'.chaos-engine').exists()
      x=self._x([sys.executable,str(c/'tool.py'),'--help'],b,z)
      assert 0==x.returncode,x.stderr;assert'Traceback'not in x.stderr
      m=json.dumps({'hook_event_name':'PreToolUse','tool_name':'Read','tool_input':{'file_path':'README.md'}})
      aa=self._x([sys.executable,str(q/'current/launch.py'),'claude','PreToolUse','--layer','user'],b,z,m)
      assert'Traceback'not in aa.stderr+aa.stdout;assert 0==aa.returncode,aa.stderr+aa.stdout
    def test_cross_host_mcp_conversion_keeps_native(self) -> None:
        with self._tmp() as (project, home):
            (project / ".chaos-engine.toml").write_text('schema = 1\n[mcp]\nkeep_native = ["leave-me"]\n', encoding="utf-8", )
            (project / ".mcp.json").write_text(json.dumps({"mcpServers": {"maven-tools-mcp": {"command": "npx", "args": ["maven-tools-mcp"]}, "leave-me": {"command": "keep"}, }}), encoding="utf-8", )
            cursor = home / ".cursor" / "mcp.json"
            cursor.parent.mkdir(parents=True)
            cursor.write_text(json.dumps({"mcpServers": {"custom-stdio": {"command": "tool", "args": ["run"]}}}), encoding="utf-8", )
            codex = home / ".codex" / "config.toml"
            codex.parent.mkdir(parents=True)
            codex.write_text('[mcp_servers.codex-one]\ncommand = "echo"\n', encoding="utf-8")
            result = convert_host_mcps_to_cli(project, home=home, scope="user")
            names = {item["server"] for item in result["converted"]}
            self.assertEqual(names, {"maven-tools-mcp", "custom-stdio", "codex-one"})
            self.assertIn("leave-me", result["kept_native"])
            saved = json.loads((project / ".chaos-engine-user" / "mcp-cli.json").read_text(encoding="utf-8"))
            self.assertEqual(set(saved["mcpServers"]), names)
            project_left = json.loads((project / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
            self.assertEqual(set(project_left), {"leave-me"})
            cursor_left = json.loads(cursor.read_text(encoding="utf-8"))["mcpServers"]
            self.assertEqual(cursor_left, {})
            self.assertNotIn("codex-one", codex.read_text(encoding="utf-8"))
            self.assertTrue(list((project / ".chaos-engine-state" / "backups").glob("*/*")))
    def test_receipt_owned_mcp(self):
     with self._tmp()as(d,r):
      b=b'{"mcpServers":{"maven-tools-mcp":{"command":"npx"}}}\n';(p:=d/'.mcp.json').write_bytes(b)
      (d/'.chaos-engine-hosts.json').write_text('{"after":{".mcp.json":"1"}}')
      (r/'.cursor').mkdir();c=r/'.cursor/mcp.json';c.write_text('{"mcpServers":{"x":{}}}')
      convert_host_mcps_to_cli(d,home=r);assert b==p.read_bytes()and{}==json.loads(c.read_text())['mcpServers']
    def test_default_user_scope_preserves_existing_project(self) -> None:
        scope = next(row for row in CATALOG if row.key == "install.scope")
        self.assertEqual(scope.default, "user")
        optimize = next(row for row in CATALOG if row.key == "install.optimize")
        self.assertTrue(optimize.default)
        self.assertIn("--no-optimize", optimize.flags)
        with self._tmp() as (project, home):
            _git(project)
            self.assertIsNone(user_scoped_project_state(project))
            self.assertEqual(project.resolve() / "graphify-out", resolve_graph_out(project))
            with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_SCOPE": "user", "XDG_DATA_HOME": str(home)}, ):
                state = user_scoped_project_state(project)
                self.assertIsNotNone(state)
                self.assertEqual(state / "graphify-out", resolve_graph_out(project))
                self.assertFalse(str(state).startswith(str(project.resolve())))
                (project / ".chaos-engine").mkdir()
                self.assertIsNone(user_scoped_project_state(project))
            with unittest.mock.patch.dict(os.environ):
                os.environ.pop("CHAOS_ENGINE_TASKS_DIR", None)
                root = tasks_root(project)
                self.assertTrue(str(root).endswith("chaos-engine/tasks") or "chaos-engine" in str(root))
    def test_restamp_user_hooks_and_drop_duplicate_user_skill(self) -> None:
        with self._tmp() as (project, home):
            hook = home / ".grok" / "hooks" / "chaos-engine-user.json"
            hook.parent.mkdir(parents=True)
            hook.write_text(json.dumps({"hooks": {"PreToolUse": [{"hooks": [{"command": "python3 launch.py grok PreToolUse"}]}]}}) + "\n", encoding="utf-8", )
            skill = project / ".chaos-engine" / "skills" / "chaos-engine"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("project\n", encoding="utf-8")
            user_skill = home / ".claude" / "skills" / "chaos-engine-user"
            user_skill.mkdir(parents=True)
            (user_skill / "SKILL.md").write_text("user\n", encoding="utf-8")
            unified = home / ".claude" / "skills" / "chaos-engine"
            unified.mkdir(parents=True)
            (unified / "SKILL.md").write_text("---\nname: chaos-engine\n---\n<!-- chaos-engine-layer: user -->\n", encoding="utf-8")
            heal_upgrade_debris(project, home=home)
            stamped = json.loads(hook.read_text(encoding="utf-8"))
            command = stamped["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
            self.assertIn("--layer user", command)
            self.assertFalse(user_skill.exists())
            self.assertTrue((unified / "SKILL.md").is_file())
    def test_active_and_live_multirepo_hashed_marketplaces_survive_heal(self) -> None:
        from runtime.hosts import activation_contract
        with self._tmp() as (project, home):
            manifest = project / "plugins" / "chaos-engine" / ".codex-plugin" / "plugin.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps({"name": "chaos-engine", "version": "1.2.3"}) + "\n", encoding="utf-8")
            _bundle, active_name, _plugin_id, _ver = activation_contract(project)
            repo_b = project.parent / "repo-b"
            manifest_b = repo_b / "plugins" / "chaos-engine" / ".codex-plugin" / "plugin.json"
            manifest_b.parent.mkdir(parents=True)
            manifest_b.write_text(json.dumps({"name": "chaos-engine", "version": "1.2.3"}) + "\n", encoding="utf-8")
            _bundle_b, repo_b_name, _pid_b, _ver_b = activation_contract(repo_b)
            orphan_name = "chaos-engine-deadbeef1234"
            cache_root = home / ".claude" / "plugins" / "cache"
            for mkt in (active_name, repo_b_name, orphan_name):
                d = cache_root / mkt / "chaos-engine" / "1.2.3"
                d.mkdir(parents=True)
                (d / "plugin.json").write_text("{}\n", encoding="utf-8")
            known = home / ".claude" / "plugins" / "known_marketplaces.json"
            known.parent.mkdir(parents=True, exist_ok=True)
            known.write_text(json.dumps({active_name: {"installLocation": str(project)}, repo_b_name: {"installLocation": str(repo_b)}, orphan_name: {"installLocation": str(project.parent / "deleted-repo")}, }) + "\n", encoding="utf-8", )
            installed = home / ".claude" / "plugins" / "installed_plugins.json"
            installed.write_text(
                json.dumps(
                    {
                        "version": 2,
                        "plugins": {
                            f"chaos-engine@{active_name}": [{"projectPath": str(project), "installPath": str(cache_root / active_name)}],
                            f"chaos-engine@{repo_b_name}": [{"projectPath": str(repo_b), "installPath": str(cache_root / repo_b_name)}],
                            f"chaos-engine@{orphan_name}": [{"projectPath": str(project.parent / "deleted-repo"), "installPath": str(cache_root / orphan_name)}],
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            healed = heal_upgrade_debris(project, home=home)
            self.assertTrue((cache_root / active_name / "chaos-engine" / "1.2.3" / "plugin.json").is_file())
            self.assertTrue((cache_root / repo_b_name / "chaos-engine" / "1.2.3" / "plugin.json").is_file())
            self.assertFalse((cache_root / orphan_name).exists())
            self.assertIn(f"plugin-cache:{orphan_name}", healed["fixed"])
            known_after = json.loads(known.read_text(encoding="utf-8"))
            self.assertIn(active_name, known_after)
            self.assertIn(repo_b_name, known_after)
            self.assertNotIn(orphan_name, known_after)
            installed_after = json.loads(installed.read_text(encoding="utf-8"))
            self.assertIn(f"chaos-engine@{active_name}", installed_after["plugins"])
            self.assertIn(f"chaos-engine@{repo_b_name}", installed_after["plugins"])
            self.assertNotIn(f"chaos-engine@{orphan_name}", installed_after["plugins"])
    def test_issue_748_user_scope_cli_paths_in_hooks_and_refresh_prompts(self) -> None:
        import importlib.util
        from runtime import user_paths
        def _load_mod(name: str, rel: str):
            target = ROOT / rel
            spec = importlib.util.spec_from_file_location(name, target)
            assert spec is not None and spec.loader is not None
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
        rj = _load_mod("ce_rj_748", "harness/hooks/retrieve_justification.py")
        lc = _load_mod("ce_lc_748", "harness/hooks/lifecycle.py")
        dg = _load_mod("ce_dg_748", "harness/hooks/delegation_gate.py")
        g03 = _load_mod("ce_guard_748", "harness/hooks/guard.py")
        rt = _load_mod("ce_rt_748", "harness/runtime/retrieve.py")
        st = _load_mod("ce_st_748", "harness/runtime/stores.py")
        with self._tmp() as (project, home):
            _git(project)
            data_root = home / "user-data"
            commit = "c" * 40
            payload = data_root / "payload" / commit
            payload.mkdir(parents=True)
            (payload / "tool.py").write_text("# user payload tool\n", encoding="utf-8")
            (payload / "install.py").write_text("# user payload install\n", encoding="utf-8")
            current = data_root / "current"
            current.mkdir(parents=True)
            current_tool = current / "tool.py"
            current_tool.write_text("# user current forwarder\n", encoding="utf-8")
            (data_root / "user-receipt.json").write_text(json.dumps({"commit": commit}), encoding="utf-8")
            state_dir = home / "user-state"
            user_env = {
                "CHAOS_ENGINE_USER_HOME": str(home),
                "CHAOS_ENGINE_USER_DIR": str(data_root),
                "CHAOS_ENGINE_STATE_DIR": str(state_dir),
                "CHAOS_ENGINE_USER_PAYLOAD": str(payload),
                "CHAOS_ENGINE_HOOK_LAYER": "user",
                "CHAOS_ENGINE_PROJECT_DIR": str(project),
            }
            expected_tool = current_tool.as_posix()
            expected_install = (payload / "install.py").as_posix()
            with unittest.mock.patch.dict(os.environ, user_env, clear=False):
                os.environ.pop("CHAOS_ENGINE_TOOL_PY", None)
                self.assertEqual(expected_tool, user_paths.tool_cli_for_root(project=project))
                self.assertEqual(expected_install, user_paths.install_cli_for_root(project=project))
                with unittest.mock.patch.object(rj, "project_index_state", return_value="ok"):
                    redir = rj.broad_grep_redirect(project, "s748", "ChaosDock")
                self.assertIsNotNone(redir)
                self.assertIn(expected_tool, redir)
                self.assertNotIn(".chaos-engine/tool.py", redir)
                gap = rj.session_retrieve_gap(project, "s748")
                self.assertIsNotNone(gap)
                self.assertIn(expected_tool, gap)
                self.assertNotIn(".chaos-engine/tool.py", gap)
                rewritten_block = rj._rewrite_cli_rj(rj.BLOCK_REASON, project)
                self.assertIn(expected_tool, rewritten_block)
                self.assertIn(expected_install, rewritten_block)
                self.assertNotIn(".chaos-engine/tool.py", rewritten_block)
                self.assertNotIn(".chaos-engine/install.py", rewritten_block)
                (project / ".chaos-engine-state").mkdir(exist_ok=True)
                pillars = lc._essential_pillars_block(frozenset(), project=project)
                self.assertIn(expected_tool, pillars)
                self.assertNotIn(".chaos-engine/tool.py", pillars)
                ctx = lc.session_start_context(None, "ready", session_id="s-lc-user", project=project)
                self.assertIn(expected_tool, ctx)
                self.assertNotIn("python3 .chaos-engine/tool.py", ctx)
                reminder = g03._opencode_entry_order_reminder(project)
                self.assertIn(expected_tool, reminder)
                self.assertNotIn(".chaos-engine/tool.py", reminder)
                stamped = dg.stamp_companion_inheritance("Read-only audit brief.", cwd=project)
                self.assertIn(expected_tool, stamped)
                self.assertNotIn(".chaos-engine/tool.py", stamped)
                self.assertFalse(dg._editing(stamped))
                denial = dg._micro_worker_entry_denial(
                    {"subagent_type": "worker", "prompt": "Fix bug"},
                    (),
                    cwd=project,
                )
                self.assertIsNotNone(denial)
                self.assertIn(expected_tool, denial)
                self.assertNotIn(".chaos-engine/tool.py", denial)
                fresh_info = rt.graph_freshness_field(project)
                if "refresh" in fresh_info:
                    self.assertIn(expected_tool, fresh_info["refresh"])
                    self.assertNotIn(".chaos-engine/tool.py", fresh_info["refresh"])
                self.assertEqual(expected_tool, st._tool_cli_st(project))
                self.assertEqual(expected_install, st._install_cli_st(project))
                local_tool = project / ".chaos-engine" / "tool.py"
                local_tool.parent.mkdir(parents=True, exist_ok=True)
                local_tool.write_text("# project tool\n", encoding="utf-8")
                self.assertEqual(".chaos-engine/tool.py", user_paths.tool_cli_for_root(project=project))
    def test_http_mcp_preserves_url_headers_and_mcp_cli_exempt_from_drift(self) -> None:
        with self._tmp() as (project, home):
            claude = home / ".claude.json"
            claude.write_text(json.dumps({"mcpServers": {
                "idea": {"url": "http://127.0.0.1:64342/sse", "headers": {"X-Test": "1"}},
                "blank": {"url": "   "},
                "secret": {"url": "http://127.0.0.1:9000", "headers": {"X-API-Key": "lit-key"}},
            }}), encoding="utf-8")
            res = convert_host_mcps_to_cli(project, home=home, scope="project")
            self.assertEqual([i["server"] for i in res["converted"]], ["idea"])
            self.assertEqual(set(res["kept_native"]), {"blank", "secret"})
            saved = json.loads((project / ".chaos-engine" / "mcp-cli.json").read_text(encoding="utf-8"))["mcpServers"]["idea"]
            self.assertEqual(saved["transport"], "http")
            self.assertEqual(saved["url"], "http://127.0.0.1:64342/sse")
            self.assertEqual(saved["headers"], {"X-Test": "1"})
            self.assertNotIn("command", saved)
        import importlib.util
        from runtime.repo_layout import installer_entry
        spec = importlib.util.spec_from_file_location("ce_inst_1211", installer_entry(ROOT, "install.py"))
        inst = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(inst)
        self.assertTrue(inst.is_generated_runtime_file(Path("mcp-cli.json")))
        self.assertNotIn("mcp-cli.json", inst.ownership_record({"tool.py": "aa", "mcp-cli.json": "bb"}))
        ps1 = (ROOT / "install.ps1").read_text(encoding="utf-8")
        sh = (ROOT / "install.sh").read_text(encoding="utf-8")
        self.assertIn("[switch]$NoStoreSchedule", ps1)
        self.assertIn("--no-store-schedule", sh)
        bspec = importlib.util.spec_from_file_location("ce_boot_1211", installer_entry(ROOT, "bootstrap.py"))
        boot = importlib.util.module_from_spec(bspec)
        bspec.loader.exec_module(boot)
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CHAOS_ENGINE_STORE_SCHEDULE", None)
            boot.apply_install_flags(type("A", (), {"no_store_schedule": True})())
            self.assertEqual(os.environ.get("CHAOS_ENGINE_STORE_SCHEDULE"), "0")
    def _tmp(self):
        import tempfile
        from contextlib import contextmanager
        @contextmanager
        def _inner():
            with tempfile.TemporaryDirectory() as raw:
                root = Path(raw)
                project = root / "project"
                home = root / "home"
                project.mkdir()
                home.mkdir()
                yield project, home
        return _inner()
if __name__ == "__main__":
    unittest.main()
