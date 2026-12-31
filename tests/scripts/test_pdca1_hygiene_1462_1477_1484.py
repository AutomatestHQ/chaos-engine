"""Regression & real E2E tests for #1462, #1477, #1478, #1479, #1482, #1483, #1484."""
from __future__ import annotations
import json, os, stat, subprocess, sys, unittest
from pathlib import Path
from unittest import mock
from tests.support import ROOT, hooks_root, load_path_mod, references_root, runtime_root, _TD, _wt

GUARD = load_path_mod(hooks_root(ROOT) / "guard.py", "ce_gd_hyg")
LRD = load_path_mod(ROOT / "harness/rules/large_read_deny.py", "ce_lrd_1478")
AE = load_path_mod(runtime_root(ROOT) / "architect_escalation.py", "ce_ae_1477")
AI = load_path_mod(runtime_root(ROOT) / "architect_intake.py", "ce_ai_1477")
LV = load_path_mod(runtime_root(ROOT) / "liveness.py", "ce_lv_1482")
DEP = load_path_mod(ROOT / "scripts/ci/check_dependabot_guardrail.py", "ce_dep_1479")
ED = load_path_mod(ROOT / "scripts/ci/env_doctor.py", "ce_ed_1483")


class TestPdca1HygieneBugs(unittest.TestCase):
 def test_1462_unexpanded_pr_var_hint_and_playbook_docs(self) -> None:
  for cmd in ('gh pr merge "$pr" --repo AutomatestHQ/shaft', 'gh pr merge "${pr}" -R AutomatestHQ/shaft', 'gh pr merge "%PR%" -R AutomatestHQ/shaft', 'gh pr merge 123 -R "$REPO"'):
   reason = GUARD.merge_before_ready_reason(cmd)
   self.assertIn("literal PR number", reason, cmd)
   self.assertNotIn("gh could not read the pull request.", reason, cmd)
  pb = (references_root(ROOT) / "work-github-playbook.md").read_text(encoding="utf-8")
  for tok in ("literal PR number", "mergeQueue(branch:", "automatest-shop-demo", "automatest-selenium-webdriver-course", "Samsung Galaxy S26 Ultra", "OnePlus 13"):
   self.assertIn(tok, pb, tok)

 def test_1477_and_1484_subagent_replan_and_worktree_subdir_isolation(self) -> None:
  with _TD() as td:
   base = Path(td)
   xdg = base / "xdg"
   repo = base / "repo"; repo.mkdir()
   subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
   subprocess.run(["git", "-C", str(repo), "config", "user.name", "T"], check=True, capture_output=True)
   subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@e.com"], check=True, capture_output=True)
   (repo / "e2e").mkdir(parents=True)
   _wt(repo / "e2e" / "spec.txt", "ok\n")
   subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
   subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)
   wt = base / "wt-clean"
   subprocess.run(["git", "-C", str(repo), "worktree", "add", "-b", "wt-b", str(wt), "main"], check=True, capture_output=True)
   nested = wt / "e2e"
   with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(xdg), "CHAOS_ENGINE_STATE_DIR": str(xdg), "ANTIGRAVITY_CONVERSATION_ID": "be5a8aaa-child"}, clear=False):
    # Hook triggers escalation on parent session ID from nested worktree subdir
    AE.note_edit(nested, "c56c8dc6-parent", "e2e/spec.txt")
    AE.note_verification_failure(nested, "c56c8dc6-parent", tool="Bash", command="pytest", target="e2e", fingerprint="fp1")
    AE.note_edit(nested, "c56c8dc6-parent", "e2e/spec.txt")
    res = AE.note_verification_failure(nested, "c56c8dc6-parent", tool="Bash", command="pytest", target="e2e", fingerprint="fp2")
    self.assertTrue(res["tripped"])
    self.assertIsNotNone(AI.escalation_state(nested, "c56c8dc6-parent"))
    # #1484: worktree AND nested subdir must stay completely git-clean!
    self.assertFalse((nested / ".chaos-engine-state").exists())
    self.assertFalse((wt / ".chaos-engine-state").exists())
    porcelain = subprocess.run(["git", "-C", str(wt), "status", "--porcelain"], capture_output=True, text=True, check=True).stdout.strip()
    self.assertEqual(porcelain, "")
    self.assertEqual(AE._state_dir(nested), AI._intake_state_dir(nested))
    # Unrelated agent without verified parent lineage MUST NOT clear c56c8dc6-parent or write spurious streak in primary (R2 P1 #1)
    old_cwd = Path.cwd()
    try:
     os.chdir(nested)
     self.assertEqual(AE.main(["replan", "--rca", "Unrelated"], installed_root=repo / "harness"), 2)
    finally:
     os.chdir(old_cwd)
    self.assertIsNotNone(AI.escalation_state(nested, "c56c8dc6-parent"))
    self.assertFalse((repo / ".chaos-engine-state").exists())
    # Sibling isolation (R2 P1 #2): child1 replan clears parent+child1 but keeps sibling child2 escalated
    AE.note_edit(nested, "c56c8dc6-parent:agent:child2", "e2e/spec.txt")
    AE.note_verification_failure(nested, "c56c8dc6-parent:agent:child2", tool="Bash", command="pytest", target="e2e", fingerprint="s1")
    AE.note_edit(nested, "c56c8dc6-parent:agent:child2", "e2e/spec.txt")
    AE.note_verification_failure(nested, "c56c8dc6-parent:agent:child2", tool="Bash", command="pytest", target="e2e", fingerprint="s2")
    self.assertIsNotNone(AI.escalation_state(nested, "c56c8dc6-parent:agent:child2"))
    try:
     os.chdir(nested)
     with mock.patch.dict(os.environ, {"CHAOS_ENGINE_PARENT_SESSION_ID": "c56c8dc6-parent"}, clear=False):
      rc = AE.main(["replan", "--rca", "Root cause fixed"], installed_root=repo / "harness")
    finally:
     os.chdir(old_cwd)
    self.assertEqual(rc, 0)
    self.assertIsNone(AI.escalation_state(nested, "c56c8dc6-parent"))
    self.assertFalse(AE.load_streak(nested, "c56c8dc6-parent")["escalated"])
    self.assertIsNotNone(AI.escalation_state(nested, "c56c8dc6-parent:agent:child2"))
    self.assertFalse(AE._matches_lineage("other-parent:agent:be5a8aaa-child", "be5a8aaa-child", ""))

 def test_1478_ranged_media_and_document_reads_allowed(self) -> None:
  with _TD() as td:
   mp4 = Path(td) / "demo.mp4"; mp4.write_bytes(b"\x00" * 300_000)
   mp3 = Path(td) / "clip.mp3"; mp3.write_bytes(b"\x00" * 300_000)
   pdf = Path(td) / "spec.pdf"; pdf.write_bytes(b"%PDF-1.4" + b"\x00" * 300_000)
   log = Path(td) / "app.log"; log.write_bytes(b"x" * 300_000)
   self.assertIsNotNone(LRD.deny_reason("read_file", {"Path": str(mp4)}))
   self.assertIsNotNone(LRD.deny_reason("read_file", {"Path": str(mp4), "VideoOptions": {}}))
   self.assertIsNotNone(LRD.deny_reason("read_file", {"Path": str(mp4), "VideoOptions": {"StartTime": -1, "EndTime": 1000}}))
   self.assertIsNotNone(LRD.deny_reason("read_file", {"Path": str(mp4), "VideoOptions": {"StartTime": True}}))
   self.assertIsNotNone(LRD.deny_reason("read_file", {"Path": str(mp4), "VideoOptions": {"StartTime": 0, "EndTime": 30000, "FPS": 0}}))
   self.assertIsNone(LRD.deny_reason("read_file", {"Path": str(mp4), "VideoOptions": {"StartTime": 0, "EndTime": 30000, "FPS": 2}}))
   self.assertIsNotNone(LRD.deny_reason("read_file", {"Path": str(log), "VideoOptions": {"StartTime": 0, "EndTime": 30000}}))
   self.assertIsNotNone(LRD.deny_reason("read_file", {"Path": str(mp3)}))
   self.assertIsNone(LRD.deny_reason("read_file", {"Path": str(mp3), "AudioOptions": {"StartTime": 0, "EndTime": 60000}}))
   self.assertIsNotNone(LRD.deny_reason("read_file", {"Path": str(pdf)}))
   self.assertIsNotNone(LRD.deny_reason("read_file", {"Path": str(pdf), "DocumentOptions": {"StartPage": 0}}))
   self.assertIsNotNone(LRD.deny_reason("read_file", {"Path": str(pdf), "DocumentOptions": {"StartPage": True}}))
   self.assertIsNone(LRD.deny_reason("read_file", {"Path": str(pdf), "DocumentOptions": {"StartPage": 1, "EndPage": 5}}))

 def test_1479_dependabot_guardrail_linter(self) -> None:
  bad_dep = "version: 2\nupdates:\n  - package-ecosystem: npm\n    directory: /\n    groups: {}\n"
  bad_f = DEP.lint_dependabot_config(bad_dep)
  self.assertEqual(len(bad_f), 2)
  ok_dep = "version: 2\nupdates:\n  - package-ecosystem: npm\n    directory: /\n    labels:\n      - dependencies\n    open-pull-requests-limit: 2\n    groups:\n      all:\n        patterns:\n          - '*'\n"
  self.assertEqual(DEP.lint_dependabot_config(ok_dep), [])
  self.assertEqual(len(DEP._parse_updates_fallback(ok_dep)), 1)
  self.assertTrue(DEP._parse_updates_fallback(ok_dep)[0]["groups"])
  for empty_g in ("null", "[]", "false", "~"):
   self.assertFalse(DEP._parse_updates_fallback(f"version: 2\nupdates:\n  - package-ecosystem: npm\n    groups: {empty_g}\n")[0]["groups"])
  self.assertTrue(DEP.lint_workflow_concurrency("name: CI\non: [pull_request]\njobs:\n  b:\n    concurrency:\n      group: g\n      cancel-in-progress: true\n"))
  self.assertTrue(DEP.lint_workflow_concurrency("name: CI\nconcurrency:\n  group: ci\n  cancel-in-progress: false\n"))
  self.assertTrue(DEP.lint_workflow_concurrency("name: CI\nconcurrency:\n  group: ci\n  cancel-in-progress: 0\n"))
  self.assertEqual(DEP.lint_workflow_concurrency("name: CI\nconcurrency: { group: ci, cancel-in-progress: true }\n"), [])
  self.assertEqual(DEP.lint_workflow_concurrency("name: CI\nconcurrency:\n  group: ci\n  cancel-in-progress: true\n"), [])

 def test_1482_expired_and_dead_subagent_stall_alert_auto_pruned(self) -> None:
  with _TD() as td:
   root = Path(td)
   LV.record_heartbeat(root, "p1:agent:dead1", parent_session_id="p1", host="antigravity", event="PreToolUse", in_flight_tool="run_command", status="running", now=10.0)
   first = LV.stall_alerts(root, stale_seconds=60.0, orphan_ttl_s=100.0, viewer_session="p1", now=14000.0)
   self.assertEqual(len(first), 1)
   self.assertIn("status=expired", first[0])
   # Subsequent turn and different viewer must NEVER see the retired expired alert again
   self.assertEqual(LV.stall_alerts(root, stale_seconds=60.0, orphan_ttl_s=100.0, viewer_session="p1", now=14060.0), [])
   self.assertEqual(LV.stall_alerts(root, stale_seconds=60.0, orphan_ttl_s=100.0, viewer_session="p2", now=14120.0), [])
   self.assertFalse(LV.liveness_path(root, "p1:agent:dead1").exists())
   # R2 P1 #3: unreadable/missing-timestamp record fails closed (not unlinked)
   corrupt = LV.liveness_path(root, "p1:agent:corrupt1")
   corrupt.parent.mkdir(parents=True, exist_ok=True)
   _wt(corrupt, "{not-json")
   LV._retire_expired_liveness(root, "p1:agent:corrupt1", expected_last_at=10.0)
   self.assertTrue(corrupt.exists())
   self.assertFalse(LV._row_has_dead_pid({"pid": 0}))
   self.assertFalse(LV._row_has_dead_pid({"pid": True}))
   self.assertFalse(LV._row_has_dead_pid({"pid": 999999999, "pgid": os.getpid()}))
   self.assertTrue(LV._row_has_dead_pid({"pid": 999999999}))

 def test_1483_systemd_discovery_vr_cut_and_release_cadence_parity(self) -> None:
  eng_ver = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
  eng_date = ED.parse_calver(eng_ver)[1]
  # Separate release-cadence SHAFT Engine from daily-daemon CalVer drift
  rows = [
   {"id": "chaos-engine", "product": "Chaos Engine", "state": "ready", "version": eng_ver, "calverDate": eng_date},
   {"id": "chaos-control", "product": "Chaos Control", "state": "ready", "version": f"4.{eng_date}.1", "calverDate": eng_date},
   {"id": "shaft-engine", "product": "SHAFT Engine", "state": "ready", "version": "10.4.20261227", "calverDate": "20261227"},
  ]
  par = ED.compute_calver_parity(rows)
  self.assertEqual(par["status"], "aligned")
  self.assertEqual(par["driftCount"], 0)
  self.assertEqual(rows[2]["calverParity"], "release-cadence")
  self.assertEqual(len(par["releaseCadenceNotes"]), 1)
  self.assertEqual(ED._version_from_execstart("./chaos-control", 1.0), ("", ""))
  self.assertEqual(ED._version_from_execstart("/usr/bin/env chaos-control", 1.0), ("", ""))
  # Systemd user-unit auto-discovery & Chaos VR/Cut probes via fake PATH shims (Linux/POSIX)
  if os.name != "nt":
   with _TD() as td:
    bdir = Path(td) / "bin"; bdir.mkdir(mode=0o755); os.chmod(td, 0o755)
    _wt(bdir / "VERSION", f"3.{eng_date}.2\n"); os.chmod(bdir / "VERSION", 0o644)
    sc = bdir / "systemctl"
    _wt(sc, f"#!/bin/sh\nif [ \"$2\" = \"is-active\" ]; then echo active; exit 0; fi\necho 'path=\"{bdir}/chaos-terminal\"'\n")
    sc.chmod(0o755)
    ww = Path(td) / "ww"; ww.mkdir(mode=0o777); os.chmod(ww, 0o777)
    wwb = ww / "chaos-terminal"; _wt(wwb, "#!/bin/sh\necho 9.20261231.9\n"); wwb.chmod(0o755)
    self.assertEqual(ED._version_from_execstart(f"path={wwb}", 1.0), ("", ""))
    cc = bdir / "chaos-control"
    _wt(cc, f"#!/bin/sh\nif [ \"$1\" = \"doctor\" ]; then echo '{{\"ok\":true}}'; exit 0; fi\necho 'chaos-control 4.{eng_date}.1'\n")
    cc.chmod(cc.stat().st_mode | stat.S_IXUSR)
    cut = bdir / "chaos-cut"
    _wt(cut, f"#!/bin/sh\necho 'chaos-cut 1.{eng_date}.0'\n")
    cut.chmod(cut.stat().st_mode | stat.S_IXUSR)
    sh = bdir / "shaft-cli"
    _wt(sh, "#!/bin/sh\necho 'shaft-cli 10.4.20261227'\n")
    sh.chmod(sh.stat().st_mode | stat.S_IXUSR)
    xt = bdir / "xtool"
    _wt(xt, "#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'xtool 1.27.0'; exit 0; fi\necho 'Logged in'\n")
    xt.chmod(xt.stat().st_mode | stat.S_IXUSR)
    for aux in ("zip", "unzip", "usbmuxd"):
     ap = bdir / aux; _wt(ap, "#!/bin/sh\nexit 0\n"); ap.chmod(ap.stat().st_mode | stat.S_IXUSR)
    with mock.patch.dict(os.environ, {"PATH": str(bdir)}, clear=False):
     rep = ED.build_ecosystem_report(timeout=2.0, repo_root=ROOT)
    by_id = {p["id"]: p for p in rep["products"]}
    self.assertEqual(rep["status"], "healthy", rep)
    self.assertEqual(by_id["chaos-control"]["version"], f"4.{eng_date}.1")
    self.assertEqual(by_id["chaos-terminal"]["source"], "systemd-user")
    self.assertEqual(by_id["chaos-hub"]["source"], "systemd-user")
    self.assertIn("chaos-vr", by_id)
    self.assertIn("chaos-cut", by_id)
    self.assertEqual(by_id["shaft-engine"]["calverParity"], "release-cadence")
    # R2 P2 #6: active systemd unit must NOT mask an HTTP-unhealthy local Chaos Hub backend
    with mock.patch.object(ED, "which", return_value=None), mock.patch.object(ED, "_probe_user_systemd_unit", return_value={"id": "chaos-hub", "state": "ready", "source": "systemd-user", "evidence": "systemd=chaos-hub-tunnel.service active"}), mock.patch.object(ED, "_probe_http_daemon", return_value={"id": "chaos-hub", "state": "unready", "source": "loopback-http", "evidence": "http=503 via https://127.0.0.1:8443/api/v1/health"}):
     self.assertEqual(ED._probe_chaos_hub("", 1.0)["state"], "unready")

 def test_pdca2_rsi_sha256_hashing_and_siblings_repo_slug(self) -> None:
  import hashlib
  pm = load_path_mod(runtime_root(ROOT) / "plan_model.py", "ce_pm_rsi")
  pp = load_path_mod(runtime_root(ROOT) / "plan_pane.py", "ce_pp_rsi")
  so = load_path_mod(runtime_root(ROOT) / "setup_optimizer.py", "ce_so_rsi")
  hm = load_path_mod(runtime_root(ROOT) / "harness_mindset.py", "ce_hm_rsi")
  self.assertTrue(pm._safe_session_token("s1").endswith(hashlib.sha256(b"s1").hexdigest()[:12]))
  self.assertEqual(pm._terminal_key_hash("tk1"), hashlib.sha256(b"tk1").hexdigest()[:16])
  self.assertEqual(pp._key_hash("tk1"), hashlib.sha256(b"tk1").hexdigest()[:16])
  long_ipc = "x" * 40
  self.assertEqual(pp._window_key({"VSCODE_IPC_HOOK_CLI": long_ipc}), "vscode-ipc:" + hashlib.sha256(long_ipc.encode()).hexdigest()[:12])
  with _TD() as td:
   base = Path(td)
   self.assertEqual(pp._repo_token(base), hashlib.sha256(str(base.resolve()).encode()).hexdigest()[:12])
   f, d = base / "a.txt", base / "dir"
   _wt(f, "ok\n"); d.mkdir(); _wt(d / "b.txt", "ok\n")
   bks: list[str] = []
   so._backup(base, f, bks, backup_dir=base / "bk")
   so._backup_dir(base, d, bks, backup_dir=base / "bk")
   self.assertEqual(Path(bks[0]).name, f"{hashlib.sha256(str(f).encode()).hexdigest()[:8]}-a.txt")
   self.assertEqual(Path(bks[1]).name, f"{hashlib.sha256(str(d).encode()).hexdigest()[:8]}-dir")
  for name in ("plan_model.py", "plan_pane.py", "setup_optimizer.py"):
   self.assertNotIn("hashlib.sha1(", (runtime_root(ROOT) / name).read_text(encoding="utf-8"))
  q = hm.sibling_tracker_query("nightly-failure:ci")
  self.assertIn("--repo AutomatestHQ/shaft", q)
  self.assertNotIn("SHAFT_ENGINE", q)


if __name__ == "__main__": unittest.main()
