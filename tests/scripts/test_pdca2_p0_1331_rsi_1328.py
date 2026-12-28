"""Regression tests for #1331 (user upgrade source/commit pin) and #1328 (PDCA-1 RSI fixes)."""
from __future__ import annotations
from tests.support import HARNESS, ROOT, load_mod, _mk, _rt, _wt

import argparse
import io
import json
import subprocess
import sys
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

import pytest



from runtime import liveness  # noqa: E402

INSTALL = load_mod("ce_install_1331", ROOT / "installer" / "install.py")
USER_LAYER = load_mod("ce_user_layer_1331", HARNESS / "runtime" / "user_layer.py")
WPC = load_mod("ce_wpc_1328", ROOT / "scripts" / "agents" / "watch_pr_checks.py", register=False)
BRAIN_CLI = load_mod("ce_brain_cli_1328", HARNESS / "runtime" / "brain_cli.py", register=False)
LIFECYCLE = load_mod("ce_lifecycle_1328", HARNESS / "hooks" / "lifecycle.py", register=False)

SHA_A = "a" * 40
SHA_B = "b" * 40


def _make_minimal_tree(dest: Path, marker: str) -> Path:
 _mk(dest)
 _wt(dest / "tool.py", f"# marker={marker}\n")
 _wt(dest / "install.py", "# stub\n")
 (dest / "installer").mkdir(exist_ok=True)
 _wt(dest / "VERSION", "2.0.0\n")
 (dest / "hooks").mkdir(exist_ok=True)
 _wt(dest / "hooks" / "launch.py", "# launch\n")
 _wt(dest / "hooks" / "guard.py", "# guard\n")
 _mk(dest / "scripts" / "ci")
 for _f in ("chaos_engine_harness_eval_suite.py", "ce_version.py", "env_doctor.py"):
  _wt(dest / "scripts" / "ci" / _f, "#\n")
 _mk(dest / "skills" / "chaos-engine")
 _wt(dest / "skills" / "chaos-engine" / "SKILL.md", "---\nname: chaos-engine\ndescription: x\n---\n")
 return dest


def test_1331_upgrade_without_source_and_mismatched_payload_fail_closed(tmp_path: Path) -> None:
 proj = tmp_path / "proj"
 proj.mkdir()
 data = tmp_path / "data"
 pay_a = _make_minimal_tree(data / "payload" / SHA_A, "old-A")
 # (a) non-git installed payload dir as checkout_root, no --source
 args_no_src = argparse.Namespace(command="upgrade", project=proj, source=None, commit=SHA_B, dry_run=False)
 with mock.patch.object(INSTALL, "checkout_root", return_value=pay_a):
  with pytest.raises(ValueError, match="source-required"):
   INSTALL._install_user_scope(args_no_src)
 # (b) git checkout at SHA_A, no --source, --commit SHA_B
 git_dir = tmp_path / "git-src"
 _make_minimal_tree(git_dir, "git-A")
 subprocess.run(["git", "init", str(git_dir)], check=True, capture_output=True)
 subprocess.run(["git", "-C", str(git_dir), "config", "user.email", "t@example.com"], check=True, capture_output=True)
 subprocess.run(["git", "-C", str(git_dir), "config", "user.name", "T"], check=True, capture_output=True)
 subprocess.run(["git", "-C", str(git_dir), "add", "."], check=True, capture_output=True)
 subprocess.run(["git", "-C", str(git_dir), "commit", "-m", "init"], check=True, capture_output=True)
 with mock.patch.object(INSTALL, "checkout_root", return_value=git_dir):
  with pytest.raises(ValueError, match="source-commit-mismatch"):
   INSTALL._install_user_scope(args_no_src)
 # (c) explicit --source pointing at payload/<A> with --commit <B>
 args_bad_pay = argparse.Namespace(command="upgrade", project=proj, source=pay_a, commit=SHA_B, dry_run=False)
 with pytest.raises(ValueError, match="source-commit-mismatch"):
  INSTALL._install_user_scope(args_bad_pay)
 # Direct install_user_layer call also refuses payload/<A> -> <B>, short-prefix "a", empty "", and whitespace source
 with mock.patch.object(USER_LAYER, "data_dir", return_value=data):
  for bad_c in (SHA_B, "a"):
   with pytest.raises(ValueError, match="source-commit-mismatch"):
    USER_LAYER.install_user_layer(home=tmp_path / "home", project=proj, source=pay_a, commit=bad_c, hooks=False)
  with pytest.raises(ValueError, match="invalid user-layer commit sha"):
   USER_LAYER.install_user_layer(home=tmp_path / "home", project=proj, source=pay_a, commit="", hooks=False)
 with pytest.raises(ValueError, match="source-commit-mismatch"):
  USER_LAYER.check_payload_source_commit(pay_a, "")
 args_ws = argparse.Namespace(command="upgrade", project=proj, source="   ", commit=SHA_B, dry_run=False)
 with mock.patch.object(INSTALL, "checkout_root", return_value=pay_a):
  with pytest.raises(ValueError, match="source-required"):
   INSTALL._install_user_scope(args_ws)
 # payload/<A>/harness also refused
 with pytest.raises(ValueError, match="source-commit-mismatch"):
  USER_LAYER.check_payload_source_commit(pay_a / "harness", SHA_B)
 # R2 P1 #1: _guided_pin rejects non-git payload/<A> -> <B> before project overlay mutation
 with pytest.raises(ValueError, match="source-commit-mismatch"):
  INSTALL._guided_pin(argparse.Namespace(command="upgrade", project=proj, source=pay_a, commit=SHA_B))
 # R2 P2 #2: omitted --commit on non-git --source fails closed instead of falling back to checkout_root()
 with pytest.raises(ValueError, match="pin-required"):
  INSTALL._install_user_scope(argparse.Namespace(command="upgrade", project=proj, source=tmp_path / "non-git-no-commit", commit=None, dry_run=False))
 # R2 P2 #3: _guided_pin strips whitespace source even when checkout_root() is a git repo
 with mock.patch.object(INSTALL, "checkout_root", return_value=git_dir):
  with pytest.raises(ValueError, match="source-commit-mismatch"):
   INSTALL._guided_pin(argparse.Namespace(command="upgrade", project=proj, source="   ", commit=SHA_B))
 # --scope both passes already-pinned (source, commit) into _install_user_scope
 args_both = argparse.Namespace(command="upgrade", project=proj, source=git_dir, commit=SHA_A, _user_scope=False, _user_scope_also=True)
 with (
  mock.patch.object(INSTALL, "_apply_install_config"),
  mock.patch.object(INSTALL, "_instruction_replace", return_value=None),
  mock.patch.object(INSTALL, "_bundle_flags_set", return_value=False),
  mock.patch.object(INSTALL, "_guided_pin", return_value=(git_dir, SHA_A)),
  mock.patch.object(INSTALL, "_publish_guided_overlay", return_value=proj / ".chaos-engine"),
  mock.patch.object(INSTALL, "_strip_retired_mcp"),
  mock.patch.object(INSTALL, "_repair_graphify_extra_after_upgrade"),
  mock.patch.object(INSTALL, "migrate_legacy_paths"),
  mock.patch.object(INSTALL, "_rebind_contract_drift"),
  mock.patch.object(INSTALL, "_consumer_mode_module", return_value=None),
  mock.patch.object(INSTALL, "_contract_blockers", return_value=[]),
  mock.patch.object(INSTALL, "_attach_stale_watchers"),
  mock.patch.object(INSTALL, "_install_user_scope", return_value={"status": "installed"}) as us_mock,
 ):
  INSTALL._run_guided_upgrade(args_both)
 assert us_mock.call_args.kwargs.get("_pinned") == (git_dir, SHA_A)
 # (d) positive: --source <non-git tree-at-B> --commit <B> serves B's bytes
 tree_b = _make_minimal_tree(tmp_path / "tree-at-B", "fresh-B")
 home = tmp_path / "home"
 home.mkdir(exist_ok=True)
 args_ok = argparse.Namespace(command="upgrade", project=proj, source=tree_b, commit=SHA_B, dry_run=False, no_user_hooks=True, user_hosts=["claude"])
 with (
  mock.patch("runtime.user_layer.data_dir", return_value=data),
  mock.patch("runtime.user_layer.user_home", return_value=home),
  mock.patch("runtime.user_layer.state_dir", return_value=tmp_path / "state"),
  mock.patch("runtime.user_layer.probe_user_hooks", return_value={"passed": True}),
 ):
  res = INSTALL._install_user_scope(args_ok)
 assert res["status"] == "installed" and res["commit"] == SHA_B
 assert "marker=fresh-B" in _rt(data / "payload" / SHA_B / "tool.py")


def test_1331_doctor_user_scope_detects_receipt_source_commit_mismatch(tmp_path: Path) -> None:
 data = tmp_path / "data"
 pay = data / "payload" / SHA_B
 for rel in ("hooks/guard.py", "tool.py", "scripts/ci/chaos_engine_harness_eval_suite.py", "scripts/ci/ce_version.py", "scripts/ci/env_doctor.py", "skills/chaos-engine/SKILL.md", "skills/other/SKILL.md"):
  p = pay / rel
  _mk(p.parent)
  _wt(p, "# ok\n")
 _mk(data / "current")
 _wt(data / "current" / "launch.py", "# l\n")
 _mk(data / "bin")
 shim = data / "bin" / ("chaosengine-harness.cmd" if sys.platform == "win32" else "chaosengine-harness")
 _wt(shim, "# s\n")
 receipt = data / "user-receipt.json"
 with mock.patch.object(USER_LAYER, "data_dir", return_value=data), mock.patch.object(USER_LAYER, "state_dir", return_value=tmp_path / "state"):
  for bad_src in (str(data / "payload" / SHA_A), f"C:\\Users\\x\\chaos-engine\\payload\\{SHA_A}"):
   _wt(receipt, json.dumps({"commit": SHA_B, "source": bad_src, "files": []}))
   doc = USER_LAYER.doctor_user_scope(probe_hooks=False)
   assert doc["status"] == "recovery-required"
   assert doc["components"]["core"]["status"] == "recovery-required"
   assert SHA_A[:12] in str(doc["components"]["core"]["detail"])
   # heal_user_scope refuses to re-probe mismatched payload, and --fast fails closed too
   assert USER_LAYER.heal_user_scope(re_probe=True)["status"] == "recovery-required"
   assert USER_LAYER._verify_fast_hooks_probe({"commit": SHA_B, "source": bad_src}, payload=pay, data=data, probe_hosts=("claude",))[0] is False
  # Short 7-hex SHA mismatch caught too
  assert "!= receipt commit" in USER_LAYER.receipt_source_commit_mismatch({"commit": SHA_B, "source": f"/x/payload/{SHA_A[:7]}"})
  assert "!= receipt commit" in USER_LAYER.receipt_source_commit_mismatch({"commit": SHA_B[:7], "source": f"/x/payload/{SHA_A}"})
  _wt(receipt, json.dumps({"commit": SHA_B, "source": str(tmp_path / "tree-at-B"), "files": []}))
  doc_ok = USER_LAYER.doctor_user_scope(probe_hooks=False)
  assert doc_ok["components"]["core"]["status"] == "healthy"


def test_1328_watch_pr_checks_repo_passthrough_and_adaptive_deadline() -> None:
 calls: list[list[str]] = []
 def fake_run_repo(cmd, **_kwargs):
  calls.append(list(cmd))
  if cmd[:3] == ["gh", "pr", "view"] and "isMerged" in cmd:
   return mock.MagicMock(returncode=0, stdout='{"isMerged": false}', stderr="")
  if cmd[:3] == ["gh", "pr", "view"] and "headRefOid" in cmd:
   return mock.MagicMock(returncode=0, stdout='{"headRefOid": "deadbeef"}', stderr="")
  if cmd[:3] == ["gh", "pr", "checks"]:
   return mock.MagicMock(returncode=0, stdout='[{"name": "ci", "state": "SUCCESS", "bucket": "pass"}]', stderr="")
  if cmd[:3] == ["gh", "run", "view"]:
   return mock.MagicMock(returncode=0, stdout='{"status": "completed", "conclusion": "success", "headSha": "deadbeef"}', stderr="")
  if cmd[:3] == ["gh", "run", "list"]:
   return mock.MagicMock(returncode=0, stdout="[]", stderr="")
  return mock.MagicMock(returncode=1, stdout="", stderr="unexpected")
 for bad_repo in ("--evil", "bad repo", "o/r/extra", "../foo", "owner/.."):
  with pytest.raises(ValueError, match="OWNER/REPO"):
   WPC.main(["--pr", "42", f"--repo={bad_repo}"])
 with mock.patch.object(WPC.subprocess, "run", side_effect=fake_run_repo):
  rc = WPC.main(["--pr", "42", "--repo", "AutomatestHQ/shaft", "--after-rerun", "99", "--adaptive"], _sleep=lambda _s: None, _max_polls=2)
 assert rc == 0
 assert calls and all("--repo" in c and "AutomatestHQ/shaft" in c for c in calls)
 # Adaptive wall-clock deadline covers full SLOWEST_REQUIRED_CHECK_MINUTES * 60 (not 90 * 15s = 1350s)
 slept: list[int] = []
 def fake_in_progress(cmd, **_kwargs):
  if cmd[:3] == ["gh", "pr", "view"]:
   return mock.MagicMock(returncode=0, stdout='{"headRefOid": "abc"}', stderr="")
  if cmd[:3] == ["gh", "pr", "checks"]:
   return mock.MagicMock(returncode=0, stdout='[{"name": "macos", "state": "IN_PROGRESS", "bucket": "pending"}]', stderr="")
  return mock.MagicMock(returncode=1, stdout="", stderr="")
 with (
  mock.patch.object(WPC.subprocess, "run", side_effect=fake_in_progress),
  mock.patch.object(WPC.time, "monotonic", return_value=100.0),
 ):
  rc_to = WPC.main(["--pr", "42", "--adaptive"], _sleep=slept.append)
 assert rc_to == 1
 assert sum(slept) == WPC.SLOWEST_REQUIRED_CHECK_MINUTES * 60
 assert len(slept) >= (WPC.SLOWEST_REQUIRED_CHECK_MINUTES * 60) // WPC.ADAPTIVE_IN_PROGRESS_SECONDS
 # R2 P2 #4: interleaved IN_PROGRESS (15s) + transient FETCH_RETRY (3s) still reaches full 2700s deadline
 slept_mix: list[int] = []
 call_n = {"i": 0}
 def fake_interleaved(cmd, **_kwargs):
  if cmd[:3] == ["gh", "pr", "view"]:
   return mock.MagicMock(returncode=0, stdout='{"headRefOid": "abc"}', stderr="")
  if cmd[:3] == ["gh", "pr", "checks"]:
   call_n["i"] += 1
   if call_n["i"] % 2 == 0:
    return mock.MagicMock(returncode=1, stdout="", stderr="transient")
   return mock.MagicMock(returncode=0, stdout='[{"name": "macos", "state": "IN_PROGRESS", "bucket": "pending"}]', stderr="")
  return mock.MagicMock(returncode=1, stdout="", stderr="")
 with (
  mock.patch.object(WPC.subprocess, "run", side_effect=fake_interleaved),
  mock.patch.object(WPC.time, "monotonic", return_value=100.0),
 ):
  assert WPC.main(["--pr", "42", "--adaptive"], _sleep=slept_mix.append) == 1
 assert sum(slept_mix) == WPC.SLOWEST_REQUIRED_CHECK_MINUTES * 60


def test_1328_pre_pr_includes_readme_and_skill_doc_checks_and_warns_when_absent(tmp_path: Path) -> None:
 assert ("scripts/ci/validate_chaos_engine_readme.py", "--check") in BRAIN_CLI._PRE_PR_CHECKS
 assert ("scripts/ci/overlay_pre_push.py", "--skill-doc") in BRAIN_CLI._PRE_PR_CHECKS
 ci = tmp_path / "scripts" / "ci"
 ci.mkdir(parents=True)
 _wt(ci / "check_repo_hygiene.py", "raise SystemExit(0)\n")
 err = io.StringIO()
 with redirect_stderr(err):
  rc = BRAIN_CLI.pre_pr_command(HARNESS, [], lambda _r, _a: (tmp_path, []), lambda p: p)
 assert rc == 0
 assert "validate_chaos_engine_readme.py --check" in err.getvalue()
 assert "overlay_pre_push.py --skill-doc" in err.getvalue()
 _wt(ci / "validate_chaos_engine_readme.py", "import sys; raise SystemExit(0 if '--check' in sys.argv else 2)\n")
 _wt(ci / "overlay_pre_push.py", "import sys; raise SystemExit(1 if '--skill-doc' in sys.argv else 0)\n")
 assert BRAIN_CLI.pre_pr_command(HARNESS, [], lambda _r, _a: (tmp_path, []), lambda p: p) == 1
 _wt(ci / "overlay_pre_push.py", "raise SystemExit(0)\n")
 sk, hi = tmp_path / "harness/skills/chaos-engine/SKILL.md", tmp_path / "harness/runtime/harness_index.py"
 _mk(sk.parent); _mk(hi.parent)
 _wt(hi, 'X=("chaos-engine","a","b","foo \\"b\\" \\\\z")\n')
 for d, w in (('"foo \\"b\\" \\\\z"', False), ('"foo \\"x\\""', True), ("'foo \"b\" \\z'", False), ("'it''s'", True)):
  _wt(sk, f"---\nname: chaos-engine\ndescription: {d}\n---\n"); e2 = io.StringIO()
  with redirect_stderr(e2):
   assert BRAIN_CLI.pre_pr_command(HARNESS, [], lambda _r, _a: (tmp_path, []), lambda p: p) == 0
  assert ("SKILL.md description" in e2.getvalue()) is w, d
 _wt(hi, 'X=("chaos-engine","a","b","it\'s")\n'); _wt(sk, "---\nname: chaos-engine\ndescription: 'it''s'\n---\n"); e3 = io.StringIO()
 with redirect_stderr(e3):
  assert BRAIN_CLI.pre_pr_command(HARNESS, [], lambda _r, _a: (tmp_path, []), lambda p: p) == 0
 assert "SKILL.md description" not in e3.getvalue()
 _wt(hi, 'X=("chaos-engine","a\\"1","b\\\\2","foo \\"b\\" \\\\z")\n')
 for d, w in (('"foo \\"b\\" \\\\z" # note', False), ('"foo \\"x\\"" # note', True), ("'foo \"b\" \\z' # tail", False), ("'it''s' # tail", True)):
  _wt(sk, f"---\nname: chaos-engine\ndescription: {d}\n---\n"); e4 = io.StringIO()
  with redirect_stderr(e4):
   assert BRAIN_CLI.pre_pr_command(HARNESS, [], lambda _r, _a: (tmp_path, []), lambda p: p) == 0
  assert ("SKILL.md description" in e4.getvalue()) is w, d
 _wt(hi,"X=('chaos-engine','a','b','it\\'s ok')\n")
 for d,w in (("it's ok # c",False),("it's bad # c",True)):
  _wt(sk,f"---\nname: chaos-engine\ndescription: {d}\n---\n");e5=io.StringIO()
  with redirect_stderr(e5):assert BRAIN_CLI.pre_pr_command(HARNESS,[],lambda _r,_a:(tmp_path,[]),lambda p:p)==0
  assert ("SKILL.md description" in e5.getvalue()) is w,d


def test_1328_keywords_code_refs_match_live_lifecycle_lines() -> None:
 data = json.loads(_rt(HARNESS / "references" / "keywords.json"))
 by_id = {row["id"]: row for row in data["keywords"]}
 lines = _rt(HARNESS / "hooks" / "lifecycle.py").splitlines()
 expectations = {
  "stop-caveman": [(237, 'stop caveman')],
  "stop-ponytail": [(239, 'stop ponytail')],
  "normal-mode": [(234, 'normal mode')],
  "triage-depth": [(50, 'ultra-lean'), (92, 'token budget mode'), (95, 'aliases'), (111, 'one-file')],
  "work-github": [(251, 'def work_github_directive')],
 }
 for kid, checks in expectations.items():
  expected_refs = [f"hooks/lifecycle.py:{ln}" for ln, _ in checks]
  assert by_id[kid]["code_refs"] == expected_refs, kid
  for ln, needle in checks:
   assert needle in lines[ln - 1], f"{kid} line {ln}: {lines[ln - 1]!r}"


def test_1328_work_github_re_residuals_and_companions_main_guard() -> None:
 for hit in ("work github", "Work-GitHub", "should we work github?", "do not merge, work github instead", "do not work github, work github now", "why not work github?", "not only work github"):
  assert LIFECYCLE.work_github_directive(hit) != "", hit
 for miss in (
  r"C:\Users\me\work-github",
  r"C:\proj\work-github\README.md",
  "https://example.com/search?q=work-github",
  "https://example.com?work-github&x=1",
  "https://example.com/docs#work-github",
  "do not work github",
  "don't work-github today",
  "don\u2019t work github",
  "do not try to work github",
  "stop work github",
  "never work github",
  "not work github",
  "don't run `work-github`",
  "don't run (work-github)",
  "do not run work github",
 ):
  assert LIFECYCLE.work_github_directive(miss) == "", miss
 src = _rt(ROOT / "tests" / "scripts" / "test_chaos_engine_identity_companions_5803.py")
 assert src.index("class CompanionHealTests") < src.index('if __name__ == "__main__":')


def test_1328_stall_alert_expired_sibling_deduped_by_tree_root(tmp_path: Path) -> None:
 liveness.record_heartbeat(tmp_path, "p1:agent:orph", parent_session_id="p1", host="antigravity", event="PreToolUse", in_flight_tool="PowerShell", status="running", now=100.0)
 first = liveness.stall_alerts(tmp_path, stale_seconds=300.0, orphan_ttl_s=3600.0, viewer_session="p1:agent:sib1", exclude_session="p1:agent:sib1", cooldown_s=60.0, now=5000.0)
 assert len(first) == 1 and "status=expired" in first[0]
 # New sibling and parent must NOT be re-spammed with the same expired tombstone
 assert liveness.stall_alerts(tmp_path, stale_seconds=300.0, orphan_ttl_s=3600.0, viewer_session="p1:agent:sib2", exclude_session="p1:agent:sib2", cooldown_s=60.0, now=5010.0) == []
 assert liveness.stall_alerts(tmp_path, stale_seconds=300.0, orphan_ttl_s=3600.0, viewer_session="p1", exclude_session="p1", cooldown_s=60.0, now=9000.0) == []
 # Non-expired parent view at larger orphan_ttl must NOT collide with or wipe expired tombstone
 assert len(liveness.stall_alerts(tmp_path, stale_seconds=300.0, orphan_ttl_s=10000.0, viewer_session="p1", exclude_session="p1", cooldown_s=60.0, now=5020.0)) == 1
 assert len(liveness.stall_alerts(tmp_path, stale_seconds=300.0, orphan_ttl_s=10000.0, viewer_session="p1", exclude_session="p1", cooldown_s=60.0, now=5090.0)) == 1
 assert liveness.stall_alerts(tmp_path, stale_seconds=300.0, orphan_ttl_s=3600.0, viewer_session="p1:agent:sib2", exclude_session="p1:agent:sib2", cooldown_s=60.0, now=5100.0) == []
 # Re-heartbeat arms a new expiry event
 liveness.record_heartbeat(tmp_path, "p1:agent:orph", parent_session_id="p1", host="antigravity", event="PreToolUse", in_flight_tool="PowerShell", status="running", now=9100.0)
 again = liveness.stall_alerts(tmp_path, stale_seconds=300.0, orphan_ttl_s=3600.0, viewer_session="p1:agent:sib3", exclude_session="p1:agent:sib3", cooldown_s=60.0, now=13000.0)
 assert len(again) == 1 and "status=expired" in again[0]


def test_1362_upgrade_manifest_user_layer_delete_guard_and_stall_ttl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
 import os, stat
 from runtime import delete_guard, upgrade_manifest as um
 # 1. _strip_path_block roundtrip removes inserted separator blank line; new rc file respects umask.
 orig = "export USER_A=1\n"
 blk = um._render_path_block(tmp_path / "bin", tmp_path, fish=False)
 stripped, changed = um._strip_path_block(um._replace_path_block(orig, blk))
 assert changed is True and stripped == orig
 home = tmp_path / "h"; home.mkdir(); data = tmp_path / "d"; data.mkdir()
 if os.name == "posix":
  old_u = os.umask(0o077)
  try:
   um.wire_user_bin_path(home, tmp_path / "bin", data_root=data, shell="/bin/bash", os_name="posix")
  finally:
   os.umask(old_u)
  assert stat.S_IMODE((home / ".profile").stat().st_mode) == 0o600
 # 2. install_parts/07.py reports exact CHAOS_ENGINE_MODIFY_PATH value and generic skip wording.
 monkeypatch.setenv("CHAOS_ENGINE_MODIFY_PATH", "false")
 INSTALL._publish_user_shim(str(tmp_path / "bin" / "chaosengine-harness"), argparse.Namespace(quiet=False, json=False, no_modify_path=False), home=home, data_root=data)
 assert "CHAOS_ENGINE_MODIFY_PATH=false" in capsys.readouterr().out
 monkeypatch.delenv("CHAOS_ENGINE_MODIFY_PATH", raising=False)
 h2 = tmp_path / "h2"; h2.mkdir(); (h2 / ".profile").mkdir()
 with mock.patch.object(um, "wire_user_bin_path", return_value={"modified": [], "unchanged": [], "skipped": [str(h2 / ".profile")], "manual": "export PATH=x"}):
  INSTALL._publish_user_shim(str(tmp_path / "bin" / "chaosengine-harness"), argparse.Namespace(quiet=False, json=False, no_modify_path=False), home=h2, data_root=data)
 out2 = capsys.readouterr().out
 assert "Skipped shell profile(s):" in out2 and "Skipped symlink" not in out2
 # 3. uninstall_user_layer(explicit_home) honors explicit home without touching caller data_dir.
 exp_home = tmp_path / "explicit_home"
 if os.name == "nt":
  exp_data = exp_home / "AppData" / "Local" / "chaos-engine"
 elif sys.platform == "darwin":
  exp_data = exp_home / "Library" / "Application Support" / "chaos-engine"
 else:
  exp_data = exp_home / ".local" / "share" / "chaos-engine"
 exp_data.mkdir(parents=True)
 caller_data = tmp_path / "caller_data"; caller_data.mkdir()
 _wt(caller_data / "user-receipt.json", json.dumps({"scope": "user", "commit": "", "files": []}))
 _wt(exp_data / "user-receipt.json", json.dumps({"scope": "user", "commit": "", "files": []}))
 monkeypatch.delenv("CHAOS_ENGINE_USER_DIR", raising=False)
 monkeypatch.delenv("CHAOS_ENGINE_STATE_DIR", raising=False)
 seen_homes: list[Path] = []
 with (
  mock.patch.object(USER_LAYER, "data_dir", return_value=caller_data),
  mock.patch.object(USER_LAYER, "state_dir", return_value=tmp_path / "caller_st"),
  mock.patch.object(USER_LAYER, "remove_user_bin_path", side_effect=lambda h, **_k: seen_homes.append(h) or []),
 ):
  USER_LAYER.uninstall_user_layer(exp_home)
 assert seen_homes == [exp_home]
 assert not (exp_data / "user-receipt.json").exists()
 assert (caller_data / "user-receipt.json").exists()
 # 4. _is_safe_mktemp_dir rejects relative dirs / bare --tmpdir / .. / TMPDIR=/etc; accepts safe abs temp dirs.
 dg = delete_guard
 assert dg._is_safe_mktemp_dir("$(mktemp -d)") is True
 assert dg._is_safe_mktemp_dir("$(mktemp -d /tmp/ce.XXXXXX)") is True
 assert dg._is_safe_mktemp_dir("$(mktemp -d -t ce.XXXXXX)") is True
 for bad in ("$(mktemp -d -p .)", "$(mktemp -d --tmpdir=sub)", "$(mktemp -d --tmpdir foo.XXXXXX)", "$(mktemp -d -p /tmp ..)", "$(mktemp -d -t ..)", "$(mktemp -d -p /etc)", "$(mktemp -d foo.XXXXXX)", "$(mktemp -d ./x.XXXXXX)", "$(mktemp -d -u)"):
  assert dg._is_safe_mktemp_dir(bad) is False, bad
 for bad_env_cmd in (
  'TMPDIR=/etc\nd=$(mktemp -d)\nrm -rf "$d"\n',
  'TMPDIR=/etc\nd=$(mktemp -d -t foo-p.XXXXXX)\nrm -rf "$d"\n',
  'TMPDIR=/etc\nd=$(mktemp -d --suffix=-p)\nrm -rf "$d"\n',
  'TMPDIR=/etc\nd=$(mktemp -d --suffix=--tmpdir=)\nrm -rf "$d"\n',
  'TMPDIR=/etc\nd=$(mktemp -d -t -- -p)\nrm -rf "$d"\n',
  'export TMPDIR=/etc\nd=$(mktemp -d -t my-prefix-XXXXXX)\nrm -rf "$d"\n',
 ):
  with pytest.raises(dg.Unsure):
   dg._command_targets(bad_env_cmd, tmp_path, clean_tracked=True)
 assert dg._command_targets('TMPDIR=/etc\nd=$(mktemp -d -p /tmp)\nrm -rf "$d"\n', tmp_path, clean_tracked=True)[0] == []
 # 5. New WRAPPERS unwrap cleanly (including ionice --class 3) and chroot / sudo -R fail closed.
 for cmd in (
  "setsid rm -rf /etc/passwd",
  "chrt -f 10 rm -rf /etc/passwd",
  "ionice -c 3 rm -rf /etc/passwd",
  "ionice --class 3 rm -rf /etc/passwd",
  "taskset -c 0 rm -rf /etc/passwd",
  "taskset 0x1 rm -rf /etc/passwd",
  "caffeinate -d rm -rf /etc/passwd",
  "doas -u root rm -rf /etc/passwd",
  "chroot /other rm -rf /tmp/x",
  "sudo -R /other rm -rf /tmp/x",
  "sudo --chroot /other rm -rf /tmp/x",
 ):
  assert dg.block_reason(cmd, cwd=tmp_path), cmd
 for safe in ("setsid echo hi", "chrt -f 10 echo hi", "ionice -c 3 echo hi", "ionice --class 3 echo hi", "ionice --class=3 echo hi", "taskset -c 0 echo hi", "caffeinate -d echo hi", "doas -u root echo hi"):
  assert dg.block_reason(safe, cwd=tmp_path) == "", safe
 # 6. guard_parts/04.py expires passive sibling [ce-stall-alert] rows at 600s TTL.
 gp4 = _rt(HARNESS / "hooks" / "guard_parts" / "04.py")
 assert "orphan_ttl_s=600.0" in gp4


def test_1377_cross_repo_recorded_after_denies_and_resolve_oserror(tmp_path: Path) -> None:
 guard = load_mod("ce_pdca2_guard_1377", HARNESS / "hooks" / "guard.py", register=False)
 ws, sib = tmp_path / "ws", tmp_path / "sib"
 ws.mkdir(); sib.mkdir()
 ev = {"hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {"file_path": str(sib / "a.py")}, "cwd": str(ws), "session_id": "s-1377"}
 for rr, ir, exp in (("need-read", "", 0), ("", "need-impact", 0), ("", "", 1)):
  calls = []
  fj = type("_J", (), {
   "project_root": staticmethod(lambda _p: ws),
   "record_cross_repo": staticmethod(lambda w, t, **k: calls.append((w, t, k))),
   "_impact_edit": staticmethod(lambda _t, _ti: True),
   "_scratch_edit": staticmethod(lambda _p, _ti: False),
   "file_read_block_reason": staticmethod(lambda **_k: rr),
   "impact_edit_block_reason": staticmethod(lambda **_k: ir),
  })()
  with mock.patch.object(guard, "justification", fj), mock.patch.object(guard, "_target_project_for_event", return_value=sib), mock.patch.object(guard, "_deny", return_value=2), mock.patch.object(guard, "_research_before_mutation_reason", return_value=""):
   res, _ = guard._kernel_block(ev, "PreToolUse", "Write", ev["tool_input"], (), "s-1377", "claude")
  assert res == (2 if (rr or ir) else None)
  assert len(calls) == exp
  if exp:
   assert calls[0] == (ws, sib, {"session_id": "s-1377", "mutated": True})
 calls_err = []
 fj_ok = type("_J2", (), {
  "project_root": staticmethod(lambda _p: ws),
  "record_cross_repo": staticmethod(lambda w, t, **k: calls_err.append((w, t, k))),
  "_impact_edit": staticmethod(lambda _t, _ti: True),
  "_scratch_edit": staticmethod(lambda _p, _ti: False),
  "file_read_block_reason": staticmethod(lambda **_k: ""),
  "impact_edit_block_reason": staticmethod(lambda **_k: ""),
 })()
 bad_target = mock.MagicMock(spec=Path); bad_target.resolve.side_effect = OSError("boom")
 with mock.patch.object(guard, "justification", fj_ok), mock.patch.object(guard, "_target_project_for_event", return_value=bad_target), mock.patch.object(guard, "_research_before_mutation_reason", return_value=""):
  res, _ = guard._kernel_block(ev, "PreToolUse", "Write", ev["tool_input"], (), "s-1377", "claude")
 assert res is None and calls_err == []
