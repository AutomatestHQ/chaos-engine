"""Unit & real E2E tests for PDCA-2 issues #1438, #1439, #1440, #1431, #1432."""
from __future__ import annotations
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT), str(ROOT / "harness"), str(ROOT / "scripts" / "ci")):
 if _p not in sys.path: sys.path.insert(0, _p)
from tests.support import HARNESS, load_path_mod
import hygiene_checks as HC
import installer_contract_cell as ICC
from runtime import review_packet as RP
SG = load_path_mod(HARNESS / "runtime" / "spawn_gate.py", "sg_pdca2")
DG = load_path_mod(HARNESS / "hooks" / "delegation_gate.py", "dg_pdca2")
QG = load_path_mod(HARNESS / "hooks" / "guard_policies" / "quality_gate.py", "qg_pdca2")
RJ = load_path_mod(HARNESS / "hooks" / "retrieve_justification.py", "rj_pdca2")
RT = load_path_mod(HARNESS / "runtime" / "retrieve.py", "rt_pdca2")
TOOL = load_path_mod(HARNESS / "tool.py", "tool_pdca2")
_OK_SENSORS = {"cpu_c": 55.0, "gpu_c": 50.0, "gpu_probe_error": False, "loadavg_1m": 1.1, "mem_avail_gib": 22.0, "disk_free_gib": 90.0, "platform_profile": "quiet", "custom_fan_curve": True}

class TestPDCA2Suite(unittest.TestCase):
 def test_1438_guard_policies_lazy_runtime_enforcement(self):
  self.assertEqual([], [f for f in HC.hook_hot_path_hygiene(ROOT) if "guard_policy_direct_runtime_import" in f])
  with tempfile.TemporaryDirectory(prefix="ce-1438-") as td:
   gp = Path(td) / "harness" / "hooks" / "guard_policies"
   gp.mkdir(parents=True)
   (gp / "bad_eager.py").write_text("from runtime import review_packet\nimport runtime.stores\nfrom harness.runtime import spawn_gate\nimport importlib\nimportlib.import_module('runtime.stores')\n", encoding="utf-8")
   (gp / "good_lazy.py").write_text("def load(_G, p):\n return _G['_ce_load_module']('m', p, cache=True)\n", encoding="utf-8")
   hits = HC.hook_hot_path_hygiene(Path(td))
   self.assertTrue(any("bad_eager.py:1:guard_policy_direct_runtime_import:runtime" in h for h in hits), hits)
   self.assertTrue(any("bad_eager.py:2:guard_policy_direct_runtime_import:runtime.stores" in h for h in hits), hits)
   self.assertTrue(any("bad_eager.py:3:guard_policy_direct_runtime_import:harness.runtime" in h for h in hits), hits)
   self.assertTrue(any("bad_eager.py:5:guard_policy_direct_runtime_import:runtime.stores" in h for h in hits), hits)
   self.assertFalse(any("good_lazy.py" in h for h in hits), hits)

 def test_1439_spawn_gate_advisories_and_thresholds(self):
  clean = SG.evaluate_spawn_gate(_OK_SENSORS)
  self.assertEqual("OK", clean["status"])
  self.assertEqual([], clean["reasons"])
  self.assertEqual({"status", "max_concurrent", "cloud_max_concurrent", "stagger_s", "heavy_build_mutex", "reasons", "sensors"}, set(clean))
  adv = SG.evaluate_spawn_gate({**_OK_SENSORS, "runner_worker_count": 2, "docker_cache_reclaimable_gib": 58.4, "identity_health_mb": 312.5})
  self.assertEqual("OK", adv["status"])
  self.assertEqual(4, adv["max_concurrent"])
  self.assertTrue(any("advisory:runner_worker_count=2" in r for r in adv["reasons"]), adv["reasons"])
  self.assertTrue(any("advisory:docker_buildkit_cache_reclaimable_gib=58.4>=20" in r for r in adv["reasons"]), adv["reasons"])
  self.assertTrue(any("advisory:identity_health_mb=312.5>250" in r for r in adv["reasons"]), adv["reasons"])
  below = SG.evaluate_spawn_gate({**_OK_SENSORS, "runner_worker_count": 0, "docker_cache_reclaimable_gib": 19.9, "identity_health_mb": 250.0})
  self.assertEqual("OK", below["status"])
  self.assertEqual([], below["reasons"])
  self.assertEqual("THROTTLE", SG.evaluate_spawn_gate({**_OK_SENSORS, "cpu_c": 76.0, "runner_worker_count": 1})["status"])
  self.assertEqual("PAUSE", SG.evaluate_spawn_gate({**_OK_SENSORS, "cpu_c": 84.0, "runner_worker_count": 1})["status"])
  self.assertAlmostEqual(58.4, SG._parse_sz_gib("58.4GiB (95%)"))
  self.assertAlmostEqual(0.5, SG._parse_sz_gib("512MiB"))
  with tempfile.TemporaryDirectory(prefix="ce-1439-ih-") as td:
   ih = Path(td) / "identity-health.jsonl"
   with ih.open("wb") as fh:
    fh.seek(260 * 1024 * 1024 - 1)
    fh.write(b"\n")
   with mock.patch.dict(os.environ, {"CHAOS_ENGINE_STATE_DIR": td}, clear=False):
    mb = SG._ih()
    self.assertIsNotNone(mb)
    self.assertGreater(mb, 250.0)
   win_root = Path(td) / "localapp"
   win_st = win_root / "chaos-engine" / "state"
   win_st.mkdir(parents=True)
   (win_st / "identity-health.jsonl").write_bytes(b"x" * (2 * 1024 * 1024))
   with mock.patch.object(SG, "P", type(win_root)), mock.patch.object(SG.os, "name", "nt"), mock.patch.dict(os.environ, {"CHAOS_ENGINE_STATE_DIR": "", "LOCALAPPDATA": str(win_root)}, clear=False):
    self.assertAlmostEqual(2.0, SG._ih())
   fake_proc = Path(td) / "p1" / "cmdline"
   fake_proc.parent.mkdir()
   fake_proc.write_bytes(b"/usr/bin/rg\x00Runner.Worker\x00")
   real_proc = Path(td) / "p2" / "cmdline"
   real_proc.parent.mkdir()
   real_proc.write_bytes(b"/opt/runner/bin/Runner.Worker\x00spawnclient\x00")
   with mock.patch.object(SG.sys, "platform", "linux"), mock.patch.object(SG.glob, "glob", return_value=[str(fake_proc), str(real_proc)]):
    self.assertEqual(1, SG._rw())
  fake_df = mock.Mock(returncode=0, stdout='{"Type":"Images","Reclaimable":"1GB"}\n{"Type":"Build Cache","Reclaimable":"42.5GiB (100%)"}\n')
  with mock.patch.object(SG.shutil, "which", return_value="/usr/bin/docker"), mock.patch.object(SG.S, "run", return_value=fake_df):
   self.assertAlmostEqual(42.5, SG._dc())

 def test_1439_bootstrap_user_scope_allowed_in_orchestrated_mode(self):
  with tempfile.TemporaryDirectory(prefix="ce-1439-bs-") as td:
   repo = Path(td)
   (repo / ".git").mkdir()
   inst = repo / "installer"
   inst.mkdir()
   (repo / "src").mkdir()
   (repo / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
   bs = inst / "bootstrap.py"
   bs.write_text('from pathlib import Path\ndef x(p):\n Path(p).write_text("hi", encoding="utf-8")\nx("src/app.py")\n', encoding="utf-8")
   DG.set_execution_mode(repo, "orchestrated")
   self.assertTrue(DG._script_targets(["python3 installer/bootstrap.py --scope project"], repo))
   self.assertIsNone(DG._orchestrate_script_denial("Bash", {"command": "python3 installer/bootstrap.py --scope user --yes"}, ("python3 installer/bootstrap.py --scope user --yes",), repo))
   self.assertIsNone(DG._orchestrate_script_denial("Bash", {"command": "py -3 installer/bootstrap.py --scope user"}, ("py -3 installer/bootstrap.py --scope user",), repo))
   for bad_cmd in (
    "python3 installer/bootstrap.py --scope project",
    "python3 installer/bootstrap.py --scope user --scope project",
    "python3 installer/bootstrap.py --scope=user --scope=both",
    "python3 installer/bootstrap.py --scope user --source /tmp/evil",
    "python3 installer/bootstrap.py --scope user --repository attacker/evil",
    "python3 installer/bootstrap.py --scope user --branch pwn",
    "python3 installer/bootstrap.py --scope user --commit abcdef1234",
    "python3 installer/bootstrap.py --scope user --no-hooks",
    "python3 installer/bootstrap.py --scope user --project /tmp/other",
    "python3 installer/bootstrap.py --scope user && echo x > a.py",
   ):
    self.assertIsNotNone(DG._orchestrate_script_denial("Bash", {"command": bad_cmd}, (bad_cmd,), repo), bad_cmd)
   self.assertFalse(DG._is_builtin_maintenance_command(["python3 scripts/ci/hygiene_shrink.py --limit \u00b2"], cwd=repo, root=repo))

 def test_1440_installer_contract_retry_help_and_review_packet_edge_cases(self):
  for err in (
   "<urlopen error [Errno 104] Connection reset by peer>",
   "<urlopen error [WinError 10060] A connection attempt failed>",
   "urllib.error.URLError: <urlopen error [WinError 10054] forcibly closed>",
   "http.client.RemoteDisconnected: Remote end closed connection",
  ):
   cp = subprocess.CompletedProcess(["py"], 1, "", err)
   self.assertTrue(ICC._fetch_flake(cp), err)
  self.assertFalse(ICC._fetch_flake(subprocess.CompletedProcess(["py"], 1, "", "SyntaxError: invalid syntax")))
  calls = []
  def fake_invoke(argv, *, cwd, timeout):
   calls.append(1)
   if len(calls) < 2:
    return subprocess.CompletedProcess(argv, 1, "", "<urlopen error [Errno 104] Connection reset by peer>")
   return subprocess.CompletedProcess(argv, 0, "ok", "")
  with mock.patch.object(ICC, "_invoke", side_effect=fake_invoke), mock.patch.object(ICC.time, "sleep"):
   res = ICC._run(["echo", "hi"], cwd=ROOT, timeout=10)
   self.assertEqual(0, res.returncode)
   self.assertEqual(2, len(calls))
  exhaust = []
  def always_reset(argv, *, cwd, timeout):
   exhaust.append(1)
   return subprocess.CompletedProcess(argv, 1, "", "<urlopen error [WinError 10060] timed out>")
  with mock.patch.object(ICC, "_invoke", side_effect=always_reset), mock.patch.object(ICC.time, "sleep"):
   with self.assertRaises(SystemExit) as cm:
    ICC._run(["echo", "hi"], cwd=ROOT, timeout=10)
   self.assertEqual(1, cm.exception.code)
   self.assertEqual(1 + len(ICC._TRANSIENT_DELAYS_SECONDS), len(exhaust))
  help_txt = TOOL.tool_help_text()
  self.assertIn("release", help_txt)
  self.assertIn("tool.py release", help_txt)
  for negated in ("missing: e2e (abc1234)", "missing:e2e abc1234", "no-e2e abc1234", "not yet verified live abc1234", "no real playwright abc1234", "skipping e2e abc1234", "todo: playwright verified abc1234", "skipped: live-surface abc1234", "no: decoded frames abc1234"):
   self.assertFalse(RP.check_issue_close_evidence(negated)["ok"], negated)
  self.assertTrue(RP.check_issue_close_evidence("No, e2e passed cleanly on abc1234")["ok"])
  for cmd in (
   'env -S "gh issue close 99 -c \'fixed in abc1234\'"',
   'env --split-string="gh issue close 99 -c \'fixed in abc1234\'"',
   'env -iS "gh issue close 99 -c \'fixed in abc1234\'"',
   'env -uMY_SECRET gh issue close 99 -c "fixed in abc1234"',
   'env -CSubdir gh issue close 99 -c "fixed in abc1234"',
   'GH.EXE issue close 99 -c "fixed in abc1234"',
  ):
   msg = RP.check_gh_issue_close_command([cmd])
   self.assertIn("CE-E2E-CLOSURE-001", msg, cmd)
  self.assertEqual(".github/workflows/ci.yml", RP._strip_dot_slash("./.github/workflows/ci.yml"))

 def test_1431_e2e_chaosengine_harness_pre_done_ui_brand_gate(self):
  harness_cli = str(ROOT / "chaosengine_harness.py")
  with tempfile.TemporaryDirectory(prefix="ce-1431-e2e-") as td:
   base = Path(td)
   def _run_gate(name: str, files: dict[str, str], *, audit_rc: int | None = None) -> subprocess.CompletedProcess[str]:
    proj = base / name
    proj.mkdir(parents=True)
    for rel, content in files.items():
     p = proj / rel
     p.parent.mkdir(parents=True, exist_ok=True)
     p.write_text(content, encoding="utf-8")
    if audit_rc is not None:
     aud = proj / "scripts" / "ci" / "audit_brand_surfaces.py"
     aud.parent.mkdir(parents=True, exist_ok=True)
     aud.write_text(f"import sys\nif {audit_rc} != 0: print('brand audit failed', file=sys.stderr)\nsys.exit({audit_rc})\n", encoding="utf-8")
    obs = {
     "proof_required": True,
     "proofs": [{"id": "ui-e2e", "ran": True}],
     "ui_brand_gate": True,
     "project_root": str(proj),
     "changed_files": list(files.keys()),
    }
    obs_path = proj / "obs.json"
    obs_path.write_text(json.dumps(obs), encoding="utf-8")
    env = {**os.environ, "CHAOS_ENGINE_TOOL_PY": str(HARNESS / "tool.py")}
    return subprocess.run([sys.executable, harness_cli, "tool", "pre-done", "--gate", str(obs_path)], cwd=proj, env=env, capture_output=True, text=True, timeout=60, check=False)

   neg_sapphire = _run_gate("neg_sapphire", {"ui/chaos-hub.svg": '<svg data-geometry="caliber-v1"><rect fill="#005596"/></svg>\n'})
   self.assertEqual(1, neg_sapphire.returncode, neg_sapphire.stdout + neg_sapphire.stderr)
   self.assertIn("CE-CALIBER-V21-COLOR-001", neg_sapphire.stdout)

   neg_launcher = _run_gate("neg_launcher", {"android/res/values/strings.xml": '<resources><string name="app_name">ChaosControl</string></resources>\n'})
   self.assertEqual(1, neg_launcher.returncode, neg_launcher.stdout + neg_launcher.stderr)
   self.assertIn("CE-CALIBER-V21-NAME-001", neg_launcher.stdout)

   neg_vr_icon = _run_gate("neg_vr_icon", {"vr/icon_spec.json": '{"app": "Chaos VR", "max_allowed_radius_dp": 34.5}\n'})
   self.assertEqual(1, neg_vr_icon.returncode, neg_vr_icon.stdout + neg_vr_icon.stderr)
   self.assertIn("CE-CALIBER-V21-ICON-001", neg_vr_icon.stdout)

   neg_audit = _run_gate("neg_audit", {"ui/app.css": ":root { --bg: #0F172A; }\n"}, audit_rc=1)
   self.assertEqual(1, neg_audit.returncode, neg_audit.stdout + neg_audit.stderr)
   self.assertIn("CE-CALIBER-V21-AUDIT-001", neg_audit.stdout)

   pos = _run_gate(
    "pos_caliber_v21",
    {
     "ui/chaos-hub.svg": '<svg data-geometry="caliber-v1" aria-label="Chaos Hub"><rect fill="#0F172A"/><path d="M0 0L10 10Z" fill="#C4162A"/></svg>\n',
     "android/res/values/strings.xml": '<resources><string name="app_name">Chaos Control</string></resources>\n',
     "vr/icon_spec.json": '{"app": "Chaos VR", "max_allowed_radius_dp": 31.0}\n',
    },
    audit_rc=0,
   )
   self.assertEqual(0, pos.returncode, pos.stdout + pos.stderr)
   self.assertIn("pre-done: pass", pos.stdout)

   # Security & edge-case checks on check_ui_brand_governance
   from types import MappingProxyType
   trav = RP.check_ui_brand_governance(project_root=base / "pos_caliber_v21", changed_files=["../escape.css"], run_audit_script=False)
   self.assertFalse(trav["ok"])
   self.assertTrue(any("CE-CALIBER-V21-PATH-001" in f for f in trav["findings"]))
   sym_out = base / "outside-brand.svg"
   sym_out.write_text('<svg><rect fill="#005596"/></svg>', encoding="utf-8")
   sym_proj = base / "sym_proj"
   (sym_proj / "ui").mkdir(parents=True)
   (sym_proj / "ui" / "chaos-hub.svg").symlink_to(sym_out)
   sym_res = RP.check_ui_brand_governance(project_root=sym_proj, changed_files=["ui/chaos-hub.svg"], run_audit_script=False)
   self.assertFalse(sym_res["ok"])
   self.assertTrue(any("CE-CALIBER-V21-PATH-001" in f and "symlink" in f for f in sym_res["findings"]))
   shaft_bad = RP.check_ui_brand_governance(sources=MappingProxyType({"docs/brand/shaft/logo.svg": '<svg><rect fill="#C4162A"/></svg>'}), run_audit_script=False)
   self.assertFalse(shaft_bad["ok"])
   shaft_ok = RP.check_ui_brand_governance(sources={"web/shaft-docs.css": ".btn{color:#005596;}"}, run_audit_script=False)
   self.assertTrue(shaft_ok["ok"], shaft_ok)
   multi_rad = RP.check_ui_brand_governance(sources={"vr/icons.json": '{"a":{"max_allowed_radius_dp":31.0},"b":{"max_allowed_radius_dp":36.0}}'}, run_audit_script=False)
   self.assertFalse(multi_rad["ok"])
   ml_title = RP.check_ui_brand_governance(sources={"ui/index.html": "<title>\nChaosControl\n</title>"}, run_audit_script=False)
   self.assertFalse(ml_title["ok"])
   req_miss = RP.check_ui_brand_governance(project_root=base / "neg_sapphire", changed_files=[], require_brand_audit=True, run_audit_script=True)
   self.assertFalse(req_miss["ok"])
   ws_proj = base / "ws_audit"
   (ws_proj / "scripts" / "ci").mkdir(parents=True)
   (ws_proj / "scripts" / "ci" / "audit_brand_surfaces.py").write_text("import sys; sys.stderr.write('\\n  \\n'); sys.exit(1)\n", encoding="utf-8")
   ws_res = RP.check_ui_brand_governance(project_root=ws_proj, changed_files=[], run_audit_script=True)
   self.assertFalse(ws_res["ok"])
   self.assertTrue(any("exit 1" in f for f in ws_res["findings"]))

 def test_1432_e2e_resilient_retrieve_failover_sub_200ms_and_doctor(self):
  with tempfile.TemporaryDirectory(prefix="ce-1432-e2e-") as td:
   proj = Path(td) / "workspace"
   (proj / ".chaos-engine" / "manifests").mkdir(parents=True)
   (proj / ".chaos-engine-user" / "wiki").mkdir(parents=True)
   (proj / ".chaos-engine" / "manifests" / "harness-index.json").write_text(
    json.dumps({
     "schemaVersion": 1,
     "entries": [
      {"name": "chaos-engine", "kind": "skill", "path": "skills/chaos-engine/SKILL.md", "description": "ChaosEngine router and retrieve failover diagnostics"},
     ],
     "references": [
      {"title": "Retrieve First Failover", "parent_skill": "chaos-engine", "path": "references/retrieve-first.md", "keywords": ["mempalace", "graphify", "local-index", "failover"]},
     ],
    }),
    encoding="utf-8",
   )
   (proj / ".chaos-engine-user" / "wiki" / "retrieve-guide.md").write_text("# Retrieve Failover Guide\nMemPalace and Graphify fail over cleanly to local-index under 200ms.\n", encoding="utf-8")
   env = {
    **os.environ,
    "CHAOS_ENGINE_SESSION_ID": "sess-1432-e2e",
    "CHAOS_ENGINE_MEMPALACE": str(Path(td) / "absent-mp"),
    "CHAOS_ENGINE_GRAPHIFY_OUT": str(Path(td) / "absent-gf"),
    "CHAOS_ENGINE_STORE_REGISTRY": str(Path(td) / "absent-reg"),
    "CHAOS_ENGINE_STATE_DIR": str(Path(td) / "state"),
    "CHAOS_ENGINE_USER_HOME": str(Path(td) / "home"),
   }
   RJ._mark_session(proj, "sess-1432-e2e", owe=True)
   for store in ("mempalace", "graphify"):
    proc = subprocess.run(
     [sys.executable, str(HARNESS / "tool.py"), "retrieve", "--store", store, "--project", str(proj), "retrieve failover local-index"],
     cwd=proj, env=env, capture_output=True, text=True, timeout=30, check=False,
    )
    self.assertEqual(0, proc.returncode, proc.stderr)
    receipt = json.loads(proc.stdout)
    self.assertEqual("used", receipt["status"], receipt)
    self.assertEqual("local-index", receipt["store"], receipt)
    self.assertTrue(receipt.get("degraded_external"), receipt)
    self.assertEqual(store, (receipt.get("degraded_store") or {}).get("store"), receipt)
    self.assertIn(f"--component {store}", receipt.get("repair") or "", receipt)
    self.assertLessEqual(float(receipt.get("latency_ms", 9999)), 200.0, receipt)
    self.assertTrue(receipt.get("within_budget"), receipt)
   rj_doc = json.loads((proj / ".chaos-engine-state" / "retrieve-justification.json").read_text(encoding="utf-8"))
   self.assertTrue(rj_doc["sessions"]["sess-1432-e2e"]["retrieved"], rj_doc)
   self.assertFalse(rj_doc["sessions"]["sess-1432-e2e"].get("retrieveOwed"), rj_doc)
   doc_proc = subprocess.run(
    [sys.executable, str(HARNESS / "tool.py"), "doctor", "--project", str(proj), "--retrieve-health", "--json"],
    cwd=proj, env=env, capture_output=True, text=True, timeout=30, check=False,
   )
   self.assertEqual(0, doc_proc.returncode, doc_proc.stderr)
   health = json.loads(doc_proc.stdout)
   self.assertEqual("degraded", health["status"], health)
   strict_deg = subprocess.run(
    [sys.executable, str(HARNESS / "tool.py"), "doctor", "--project", str(proj), "--retrieve-health", "--strict", "--json"],
    cwd=proj, env=env, capture_output=True, text=True, timeout=30, check=False,
   )
   self.assertEqual(1, strict_deg.returncode, strict_deg.stdout)
   self.assertTrue(health["local_index"]["available"], health)
   self.assertTrue(health["local_index"]["within_budget"], health)
   self.assertLessEqual(float(health["local_index"]["latency_ms"]), 200.0, health)
   self.assertEqual({"mempalace", "graphify"}, {d["store"] for d in health["degraded_stores"]}, health)
   self.assertTrue(all("--component" in r for r in health["repairs"]), health)
   # Symlink escape in wiki must not leak outside files
   outside = Path(td) / "secret-outside.md"
   outside.write_text("# SecretLeak\nTOP_SECRET_LEAK_TOKEN_1432\n", encoding="utf-8")
   (proj / ".chaos-engine-user" / "wiki" / "evil-link.md").symlink_to(outside)
   leak_res = RT.local_lexical_retrieve(proj, "TOP_SECRET_LEAK_TOKEN_1432")
   self.assertIsNone(leak_res)
   # Recovery clears stale degraded outcomes so doctor --retrieve-health --strict passes when configured
   RJ.record_store_outcome(proj, "mempalace", "used", "recover", "", "")
   RJ.record_store_outcome(proj, "graphify", "used", "recover", "", "")
   mp_dir = Path(td) / "ok-mp"
   gf_dir = Path(td) / "ok-gf"
   mp_dir.mkdir(); (mp_dir / "sqlite_exact.sqlite3").write_bytes(b"ok")
   gf_dir.mkdir(); (gf_dir / "graph.json").write_text("{}", encoding="utf-8")
   ok_env = {**env, "CHAOS_ENGINE_MEMPALACE": str(mp_dir), "CHAOS_ENGINE_GRAPHIFY_OUT": str(gf_dir)}
   strict_doc = subprocess.run(
    [sys.executable, str(HARNESS / "tool.py"), "doctor", "--project", str(proj), "--retrieve-health", "--strict", "--json"],
    cwd=proj, env=ok_env, capture_output=True, text=True, timeout=30, check=False,
   )
   self.assertEqual(0, strict_doc.returncode, strict_doc.stdout + strict_doc.stderr)
   self.assertEqual("healthy", json.loads(strict_doc.stdout)["status"])
   # Healthy-store miss fallback sets degraded_external=False; malformed ledger JSON does not crash doctor
   with mock.patch.object(RT, "_run_store", return_value={"store": "mempalace", "status": "skipped", "reason": "no-relevant-hits", "hits": [], "query": "retrieve failover"}), mock.patch.object(RT, "_store_pointer_configured", return_value=True):
    miss_rec = RT.retrieve("retrieve failover", store="mempalace", project=proj, account=False)
    self.assertEqual("local-index", miss_rec["store"])
    self.assertFalse(miss_rec.get("degraded_external", True))
   (proj / ".chaos-engine-state" / "retrieve-justification.json").write_text('["not-a-dict"]', encoding="utf-8")
   corrupt_health = RT.retrieve_health_diagnostics(proj)
   self.assertIn("local_index", corrupt_health)
   # Cold-cache empty workspace + healthy external store recovery unit checks
   cold = Path(td) / "cold-empty"
   cold.mkdir()
   with mock.patch.object(RT, "_run_store", return_value={"store": "mempalace", "status": "degraded", "reason": "cli-missing", "query": "zzzznonexistent99999"}), mock.patch.object(RT, "_store_pointer_configured", return_value=True):
    cold_rec = RT.retrieve("zzzznonexistent99999", store="mempalace", project=cold, account=False)
    self.assertEqual("degraded", cold_rec["status"])
    self.assertIn("--component mempalace", cold_rec.get("repair") or "")
   with mock.patch.object(RT, "_run_store", return_value={"store": "mempalace", "status": "used", "reason": "hits", "hits": [{"path": "wiki/retrieve-guide.md"}], "excerpt": "ok", "bytes": 2}), mock.patch.object(RT, "_store_pointer_configured", return_value=True):
    ok_rec = RT.retrieve("retrieve failover", store="mempalace", project=proj, account=False)
    self.assertEqual("used", ok_rec["status"])
    self.assertEqual("mempalace", ok_rec["store"])
    self.assertFalse(ok_rec.get("degraded_external", False))
    self.assertIn("latency_ms", ok_rec)

if __name__ == "__main__":
 unittest.main()
