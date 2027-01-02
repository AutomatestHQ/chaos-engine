"""E2E and unit verification for #1426, #1427, #1428, #1429, and #1430."""
from __future__ import annotations
from tests.support import ROOT, hooks_root, load_path_mod, references_root, runtime_root, skills_root, _wt
import json, os, subprocess, sys
from pathlib import Path
LIFECYCLE = load_path_mod(hooks_root(ROOT) / "lifecycle.py", "ce_lif_1429")
QG = load_path_mod(hooks_root(ROOT) / "guard_policies" / "quality_gate.py", "ce_qg_1426")
DG = load_path_mod(hooks_root(ROOT) / "delegation_gate.py", "ce_dg_1428")
WL = load_path_mod(runtime_root(ROOT) / "worktree_lease.py", "ce_wl_1427")
RP = load_path_mod(runtime_root(ROOT) / "review_packet.py", "ce_rp_1426")
def _git(cwd: Path, *args: str) -> str:
 r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True)
 return r.stdout.strip()
def test_1429_orchestrator_mode_triggers_negations_and_e2e_hook(tmp_path: Path) -> None:
 for hit in ("act as orchestrator", "Act as an orchestrator", "orchestrator in parallel", "parallel implementation mode", "orchestrator mode", "please run in parallel-implementation mode now"):
  out = LIFECYCLE.orchestrator_mode_directive(hit)
  assert "orchestrator-mode:" in out and "default=single" in out and "work-github-playbook.md#orchestrator-parallel-implementation-protocol" in out, hit
 for miss in ("", "fix ci", "single mode", "do not act as orchestrator", "don't act as orchestrator", "never use orchestrator mode", "avoid parallel implementation mode", "not orchestrator mode", "no orchestrator mode", "don't want orchestrator mode", "docs/orchestrator-mode.md"):
  assert LIFECYCLE.orchestrator_mode_directive(miss) == "", miss
 proj = tmp_path / "proj"
 (proj / ".git").mkdir(parents=True)
 (proj / ".chaos-engine").mkdir()
 env = {**os.environ, "TMPDIR": str(tmp_path), "TEMP": str(tmp_path), "CHAOS_ENGINE_HOST": "claude"}
 def _run_hook(prompt: str, sid: str) -> str:
  ev = {"hook_event_name": "UserPromptSubmit", "session_id": sid, "cwd": str(proj), "prompt": prompt}
  p = subprocess.run([sys.executable, str(hooks_root(ROOT) / "guard.py")], input=json.dumps(ev), capture_output=True, text=True, cwd=proj, env=env, check=False)
  assert p.returncode == 0, p.stderr
  doc = json.loads(p.stdout) if p.stdout.strip() else {}
  return str((doc.get("hookSpecificOutput") or doc).get("additionalContext") or "")
 first = _run_hook("act as orchestrator for this wave", "s-1429-pos")
 assert "orchestrator-mode:" in first
 assert DG.execution_mode(proj, session_id="s-1429-pos") == "orchestrated"
 neg = _run_hook("do not act as orchestrator, keep single mode", "s-1429-neg")
 assert "orchestrator-mode:" not in neg
 assert DG.execution_mode(proj, session_id="s-1429-neg") == "single"
 neg2 = _run_hook("do not use orchestrate-only and skip orchestrator mode", "s-1429-neg2")
 assert "orchestrator-mode:" not in neg2 and DG.execution_mode(proj, session_id="s-1429-neg2") == "single"
 override = _run_hook("do not use subagents, actually act as orchestrator", "s-1429-ovr")
 assert "orchestrator-mode:" in override and DG.execution_mode(proj, session_id="s-1429-ovr") == "orchestrated"
 plain = _run_hook("fix a typo in README", "s-1429-def")
 assert "orchestrator-mode:" not in plain
 assert DG.execution_mode(proj, session_id="s-1429-def") == "single"
 kw = {row["id"]: row for row in json.loads((references_root(ROOT) / "keywords.json").read_text(encoding="utf-8"))["keywords"]}
 assert "orchestrator-mode" in kw and kw["orchestrator-mode"]["opposite"] == "single mode"
 line_no = int(kw["orchestrator-mode"]["code_refs"][0].split(":")[1])
 assert "def orchestrator_mode_directive" in (hooks_root(ROOT) / "lifecycle.py").read_text(encoding="utf-8").splitlines()[line_no - 1]
 assert '"orchestrator mode"' in (skills_root(ROOT) / "chaos-engine" / "SKILL.md").read_text(encoding="utf-8")
 assert '"orchestrator mode"' in (references_root(ROOT) / "bot-entry.md").read_text(encoding="utf-8")
 parity = json.loads((ROOT / "scripts" / "ci" / "agent_harness_parity.json").read_text(encoding="utf-8"))
 assert len(parity["hosts"]) == 10 and {"grok-bot", "openbot"} <= set(parity["hosts"])
def test_1426_anti_contract_theater_and_live_guard_closure(tmp_path: Path) -> None:
 r259 = QG.check_vertical_slice_entrypoint("[CC-UI-KMP-E4] Write-Once Compose Multiplatform Shell", ["ui", "mobile"], ["core/kmp_shared_ui_shell_contract.py"])
 assert not r259["ok"] and r259["code"] == "CE-CONTRACT-THEATER-001"
 r338 = QG.check_vertical_slice_entrypoint("Desktop Tray & Window Kit", ["desktop"], ["desktop-agent/caliber_desktop_kit.py"])
 assert not r338["ok"] and r338["code"] == "CE-CONTRACT-THEATER-001"
 assert QG.check_vertical_slice_entrypoint("[CC-UI-KMP-E4] Write-Once Compose Multiplatform Shell", ["architecture-spec"], ["core/kmp_shared_ui_shell_contract.py"])["ok"]
 assert QG.check_vertical_slice_entrypoint("[CC-UI-KMP-E4] Write-Once Compose Multiplatform Shell", ["deferred-by-owner"], ["core/kmp_shared_ui_shell_contract.py"])["ok"]
 assert QG.check_vertical_slice_entrypoint("[CC-UI-KMP-E4] Compose Shell", ["mobile"], ["core/kmp_shared_ui_shell_contract.py", "android/app/src/MainActivity.java"])["ok"]
 stub_daemon = (
  "def handle_mirror_command(action, payload):\n"
  " if action == 'frame':\n"
  "  return {'ok': True, 'width': 1920, 'height': 1080}\n"
  " return {'ok': True, 'action': action}\n"
 )
 r_stub = QG.check_anti_stub_rpc_ast(stub_daemon, "desktop-agent/chaos_desktop_daemon.py")
 assert not r_stub["ok"] and r_stub["code"] == "CE-ANTI-STUB-001"
 real_daemon = (
  "import subprocess\n"
  "def handle_mirror_command(action, payload):\n"
  " subprocess.run(['xdotool', 'mousemove', '10', '20'], check=True)\n"
  " return {'ok': True, 'action': action}\n"
 )
 assert QG.check_anti_stub_rpc_ast(real_daemon, "desktop-agent/chaos_desktop_daemon.py")["ok"]
 assert QG.check_anti_stub_rpc_ast("def handle_pkt(self):\n self.send_packet(b'x')\n return {'ok': True}\n")["ok"]
 assert not QG.check_anti_stub_rpc_ast("def handle_fake():\n if False:\n  subprocess.run(['x'])\n res = {'ok': True}\n return res\n")["ok"]
 assert QG.check_anti_stub_rpc_ast("# test_only\n" + stub_daemon, "t.py")["ok"]
 hops = ["mobile/LiveScreenMirrorActivity.java", "relay-server/chaos_control_relay.py", "desktop-agent/chaos_desktop_daemon.py"]
 assert QG.check_wire_schema_parity(["tests/test_relay_daemon.py"])["code"] == "NOT_APPLICABLE"
 assert QG.check_wire_schema_parity(hops, test_files=["tests/test_unit.py"])["code"] == "CE-WIRE-PARITY-001"
 assert QG.check_wire_schema_parity(hops, test_sources={"tests/test_wire.py": "client stream.start -> relay validator -> daemon host verify"})["ok"]
 assert QG.check_issue_close_evidence("Closed by #265 + abc1234", title="Mirror & Control")["code"] == "CE-E2E-CLOSURE-001"
 assert QG.check_issue_close_evidence("Duplicate of #99")["ok"] and QG.check_issue_close_evidence("Fixed README typo")["ok"]
 assert QG.check_issue_close_evidence("Verified live E2E: decoded frames + actuated UI screenshot")["ok"]
 assert QG.check_issue_close_evidence("Merged in #265", labels=["deferred-by-owner"])["ok"]
 assert QG.check_gh_issue_close_command(['gh issue close 1 -c "Fixed; pytest passed"']) == ""
 assert QG.check_gh_issue_close_command(['gh issue close 123 -c "Duplicate of #99"']) == ""
 assert "CE-E2E-CLOSURE-001" in QG.check_gh_issue_close_command(["bash -c 'gh -R AutomatestHQ/x issue close 259 -c \"Merged in #265 (not deferred-by-owner)\"'"])
 assert "CE-E2E-CLOSURE-001" in QG.check_gh_issue_close_command(["bash -lc 'gh issue close 259 -c=\"Merged in #265\"'"])
 assert "CE-E2E-CLOSURE-001" in QG.check_gh_issue_close_command(["env FOO=1 timeout 30 bash -c 'gh issue close 259 -c\"Merged in #265 (no E2E tested, no screenshot)\"'"])
 assert "CE-E2E-CLOSURE-001" in QG.check_gh_issue_close_command(["echo ok | bash -c 'gh issue close 259 -c \"Merged in #265\"'"])
 assert "CE-E2E-CLOSURE-001" in QG.check_gh_issue_close_command(['gh issue close 259 -c "Merged in #265"'], ev={}, d={"issue_labels": ["deferred-by-owner"]})
 assert QG.check_gh_issue_close_command(['echo gh issue close 259 -c "Merged in #265"']) == ""
 assert QG.check_cloud_deployment_parity("v2.20261229.1", "9673ec7c", {"relay_version": "1.3.0", "fleet": None}, required_keys=("fleet",))["code"] == "CE-CLOUD-PARITY-001"
 assert QG.check_cloud_deployment_parity("v2.20261229.1", "9673ec7c", {"relay_version": "v2.20261229.1", "git_sha": "9", "fleet": []}, required_keys=("fleet",))["code"] == "CE-CLOUD-PARITY-001"
 assert QG.check_cloud_deployment_parity("v2.20261229.1", "9673ec7c", {"relay_version": "v2.20261229.1", "git_sha": "9673ec7c0780", "fleet": []}, required_keys=("fleet",))["ok"]
 assert not RP.evaluate_semantic_review_gates(title="Compose Shell", labels=["ui"], changed_files=["core/kmp_shared_ui_shell_contract.py"], sources={"daemon.py": stub_daemon})["ok"]
 # Real PreToolUse guard.py E2E block on SHA-only gh issue close
 proj = tmp_path / "gproj"
 (proj / ".git").mkdir(parents=True)
 (proj / ".chaos-engine").mkdir()
 ev_bad = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(proj), "tool_input": {"command": 'gh issue close 259 -c "Merged in #265"'}}
 p_bad = subprocess.run([sys.executable, str(hooks_root(ROOT) / "guard.py")], input=json.dumps(ev_bad), capture_output=True, text=True, cwd=proj, env={**os.environ, "CHAOS_ENGINE_HOST": "claude"}, check=False)
 assert p_bad.returncode == 2 and "CE-E2E-CLOSURE-001" in (p_bad.stdout + p_bad.stderr)
 ev_ok = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(proj), "tool_input": {"command": 'gh issue close 259 -c "Verified live E2E: decoded frames and actuated UI"'}}
 p_ok = subprocess.run([sys.executable, str(hooks_root(ROOT) / "guard.py")], input=json.dumps(ev_ok), capture_output=True, text=True, cwd=proj, env={**os.environ, "CHAOS_ENGINE_HOST": "claude"}, check=False)
 assert "CE-E2E-CLOSURE-001" not in (p_ok.stdout + p_ok.stderr)
def test_1427_calver_release_and_stale_worktree_pruner_real_bare_repo(tmp_path: Path) -> None:
 bare = tmp_path / "remote.git"
 clone = tmp_path / "clone"
 subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)
 subprocess.run(["git", "clone", str(bare), str(clone)], check=True, capture_output=True)
 _git(clone, "config", "user.name", "Test")
 _git(clone, "config", "user.email", "test@example.com")
 _git(clone, "config", "commit.gpgsign", "false")
 _git(clone, "config", "tag.gpgsign", "false")
 _git(clone, "checkout", "-b", "main")
 _wt(clone / "README.md", "v1\n")
 _git(clone, "add", "README.md")
 _git(clone, "commit", "-m", "init")
 _git(clone, "push", "-u", "origin", "main")
 main_sha = _git(clone, "rev-parse", "HEAD")
 # 1) Atomic CalVer release writes RELEASE_META.json BEFORE upload_fn
 seen: list[dict] = []
 meta_file = tmp_path / "out" / "RELEASE_META.json"
 def _upload(meta: dict) -> None:
  assert meta_file.is_file()
  on_disk = json.loads(meta_file.read_text(encoding="utf-8"))
  assert on_disk["tag"] == "v1.20261229.1" and on_disk["tag_sha"] == meta["tag_sha"]
  seen.append(on_disk)
 ok_rel = WL.calver_atomic_release(clone, "v1.20261229.1", main_sha, meta_path=meta_file, upload_fn=_upload, allow_local_remote=True)
 assert ok_rel["ok"] and ok_rel["uploaded"] and len(seen) == 1, ok_rel
 assert "v1.20261229.1" in _git(bare, "tag", "-l")
 # 2) Duplicate-tag refusal
 dup = WL.calver_atomic_release(clone, "v1.20261229.1", main_sha, upload_fn=lambda _m: (_ for _ in ()).throw(AssertionError("must not upload")), allow_local_remote=True)
 assert not dup["ok"] and dup["reason"] == "duplicate-tag"
 # 3) Upload failure rolls back local + remote tag and restores prior meta
 meta_fail = tmp_path / "out" / "FAIL_META.json"
 _wt(meta_fail, '{"prior": true}\n')
 fail_rel = WL.calver_atomic_release(clone, "v1.20261229.2", main_sha, meta_path=meta_fail, upload_fn=lambda _m: (_ for _ in ()).throw(RuntimeError("drive 503")), allow_local_remote=True)
 assert not fail_rel["ok"] and fail_rel["rolled_back"] is True and json.loads(meta_fail.read_text(encoding="utf-8")) == {"prior": True}
 assert "v1.20261229.2" not in _git(bare, "tag", "-l") and "v1.20261229.2" not in _git(clone, "tag", "-l")
 # 4) Backfill helper idempotent
 bf = WL.backfill_calver_tags([{"repo": "demo", "repo_path": str(clone), "tag": "v1.20261229.1", "commit": main_sha}], dry_run=False, allow_local_remote=True)
 assert bf["ok"] and bf["results"][0]["skipped"] == "already-tagged"
 # 5) Safe non-force stale merged worktree pruner (incl. prefix boundary & linked-worktree primary guard)
 wt_clean = tmp_path / "wt-clean"
 wt_sibling = tmp_path / "wt-clean-keep"
 wt_dirty = tmp_path / "wt-dirty"
 wt_unmerged = tmp_path / "wt-unmerged"
 _git(clone, "worktree", "add", "-b", "b-clean", str(wt_clean), "origin/main")
 _git(clone, "worktree", "add", "-b", "b-sib", str(wt_sibling), "origin/main")
 _git(clone, "worktree", "add", "-b", "b-dirty", str(wt_dirty), "origin/main")
 _wt(wt_dirty / "user.txt", "keep me\n")
 _git(clone, "worktree", "add", "-b", "b-unmerged", str(wt_unmerged), "origin/main")
 _wt(wt_unmerged / "new.txt", "wip\n")
 _git(wt_unmerged, "add", "new.txt")
 _git(wt_unmerged, "commit", "-m", "unmerged")
 wt_internal = clone / ".git" / "chaos-engine" / "store-snapshot"
 wt_internal.parent.mkdir(parents=True, exist_ok=True)
 _git(clone, "worktree", "add", "--detach", str(wt_internal), "origin/main")
 rep_pfx = WL.prune_stale_merged_worktrees(wt_dirty, "origin/main", include_prefixes=(str(wt_clean),))
 assert rep_pfx["ok"] and len(rep_pfx["pruned"]) == 1 and not wt_clean.exists() and wt_sibling.is_dir() and wt_internal.is_dir() and clone.is_dir()
 rep_parent = WL.prune_stale_merged_worktrees(clone, "origin/main", dry_run=True, include_prefixes=(str(clone),))
 assert {Path(x["path"]).resolve(): x["reason"] for x in rep_parent["skipped"]}[wt_internal.resolve()] == "internal-chaos-engine-worktree"
 rep = WL.prune_stale_merged_worktrees(clone, "origin/main")
 assert rep["ok"] and len(rep["pruned"]) == 1 and not wt_sibling.exists() and wt_internal.is_dir()
 by_path = {Path(x["path"]).resolve(): x["reason"] for x in rep["skipped"]}
 assert by_path[wt_internal.resolve()] == "internal-chaos-engine-worktree"
 assert by_path[wt_dirty.resolve()] == "dirty-worktree" and (wt_dirty / "user.txt").is_file()
 assert by_path[wt_unmerged.resolve()] == "unmerged-head" and (wt_unmerged / "new.txt").is_file()
 rep_int = WL.prune_stale_merged_worktrees(clone, "origin/main", include_prefixes=(str(clone / ".git" / "chaos-engine"),))
 assert rep_int["ok"] and len(rep_int["pruned"]) == 1 and not wt_internal.exists()
 assert clone.is_dir()
def test_1428_asr_qa_fallback_and_pillars_template() -> None:
 silent = (
  "import numpy as np\n"
  "def score(dur):\n"
  " try:\n"
  "  return run_asr()\n"
  " except Exception:\n"
  "  wer = 0.500\n"
  "  m = np.median([dur])\n"
  "  return {'wer': wer, 'qa_pass': True, 'm': m}\n"
 )
 bad = QG.check_asr_qa_placeholder_fallback(silent, "synth_voice.py")
 assert not bad["ok"] and bad["code"] == "CE-SILENT-QA-FALLBACK-001"
 cond_bypass = "def f():\n try:\n  run()\n except Exception as error:\n  if False:\n   raise\n  return {'wer': 0.5, 'qa_pass': True}\n"
 assert not QG.check_asr_qa_placeholder_fallback(cond_bypass, "qa.py")["ok"]
 inv_guard = "import logging\ndef f(args):\n try:\n  run()\n except Exception as exc:\n  if args.allow_fallback:\n   raise\n  logging.warning('x')  # allow-fallback: fake\n  return {'wer': 0.5}\n"
 assert not QG.check_asr_qa_placeholder_fallback(inv_guard, "qa.py")["ok"]
 str_cmt = "import logging\ndef f(args):\n try:\n  run()\n except Exception as exc:\n  if not args.allow_fallback:\n   raise\n  logging.warning('note: # allow-fallback: fake', exc)\n  return {'wer': 0.5}\n"
 assert not QG.check_asr_qa_placeholder_fallback(str_cmt, "qa.py")["ok"]
 assert QG.check_asr_qa_placeholder_fallback("def g():\n try:\n  load()\n except FileNotFoundError:\n  return {'ok': True, 'status': 'ok', 'wer': True}\n", "api.py")["ok"]
 tr = subprocess.run([sys.executable, str(ROOT / "harness" / "tool.py"), "release", "--help"], capture_output=True, text=True, check=False)
 assert tr.returncode == 0 and "--tag" in tr.stdout
 allowed = (
  "import logging\n"
  "def score(args):\n"
  " try:\n"
  "  return run_asr()\n"
  " except Exception as exc:\n"
  "  if not args.allow_fallback:\n"
  "   raise\n"
  "  logging.warning('fallback enabled: %s', exc)  # allow-fallback: offline smoke\n"
  "  return {'wer': 0.500}\n"
 )
 assert QG.check_asr_qa_placeholder_fallback(allowed, "synth_voice.py")["ok"]
 denial = DG.companion_flags_denied("research the repo")
 assert denial is not None and DG.ESSENTIAL_PILLARS_TEMPLATE in denial
 assert DG.companion_flags_denied(DG.ESSENTIAL_PILLARS_TEMPLATE) is None
 wf = (ROOT / ".github" / "workflows" / "installer-contract.yml").read_text(encoding="utf-8")
 assert "cancel-in-progress: ${{ github.event_name == 'pull_request' }}" in wf
