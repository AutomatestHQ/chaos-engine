"""#652: 5-pillar activation and the two-strike Architect escalation gate."""
from __future__ import annotations
from tests.support import ROOT, load_nr as _load, _mk, _rt, _wt
import json
import time
from pathlib import Path
HOOKS = ROOT / "harness" / "hooks"
RUNTIME = ROOT / "harness" / "runtime"
PILLARS = ("caveman=ultra", "ponytail=ultra", "graphify", "mempalace", "memory")
BARE_BRIEF = "goal: ship\nfile scope: a.py\npreserve: behavior\nacceptance: green\ntest command: pytest\nstop: done\n"
def _project(path: Path) -> Path:
 _mk(path)
 skill = path / "skills" / "chaos-engine"
 skill.mkdir(parents=True)
 _wt(skill / "SKILL.md", "x\n")
 (path / ".chaos-engine-state").mkdir()
 return path
def _receipt(root: Path, rung: str, brief: Path) -> None:
 moment = time.time()
 payload = {
 "rung": rung,
 "effort": "high" if rung == "free" else "low",
 "free": "selected" if rung == "free" else "too-complex",
 "why": "652 pillar stamp",
 "mechanical": False,
 "escalated": False,
 "prior": "",
 "tier": "cheapest",
 "brief_ok": True,
 "brief": brief.resolve().as_posix(),
 "root": root.resolve().as_posix(),
 "recorded_at": moment,
 "writer_tier": "low",
 "escalation_reason": "initial-low",
 }
 path = root / ".chaos-engine-state" / "delegation-receipt.json"
 _wt(path, json.dumps(payload))
def _assert_pillars(text: str, *, two_strike: bool = False) -> None:
 folded = text.casefold()
 for token in PILLARS:
  assert token in folded, token
 if two_strike:
  assert "two-strike" in folded
def test_session_and_subagent_start_keep_pillars(tmp_path: Path) -> None:
 life = _load("ce_life_652", HOOKS / "lifecycle.py")
 gate = _load("ce_entry_652", HOOKS / "entry_gate.py")
 for event in ("SessionStart", "SubagentStart"):
  for with_map, sid in ((False, "s652a"), (True, "s652b")):
   project = _project(tmp_path / f"{event}-{int(with_map)}")
   if with_map:
    _wt(project / ".chaos-engine-state" / "brain-map.md", "MAP\n" + ("x" * 8000) + "\n")
   text = life.session_start_context("tok", "activation", session_id=sid, project=project, hook_event=event)
   _assert_pillars(text)
   assert len(text.encode("utf-8")) <= life.SESSION_START_MAX_BYTES
   if not with_map:
    assert text.index("caveman=ultra") < text.index("no brain-map.md")
   state = gate.load_entry_state(project, sid)
   assert state["injected"] is True
   joined = " ".join(state["activePillars"])
   for token in PILLARS:
    assert token in joined
def test_dispatches_stamp_every_subagent_brief(tmp_path: Path) -> None:
 gate = _load("ce_gate_652", HOOKS / "delegation_gate.py")
 direct = _project(tmp_path / "direct")
 brief = direct / "brief.md"
 _wt(brief, "ship the parser\n")
 gate._stamp_companion_brief({"brief": brief.as_posix()})
 _assert_pillars(_rt(brief), two_strike=True)
 cases = (
 ("host-writer", "paid", "Task", {"prompt": "implement the parser\n{brief}"}, ()),
 ("fixer", "paid", "Task", {"prompt": "fix the parser\n{brief}"}, ()),
 ("explorer", "", "Task", {"prompt": "explore the module and report {brief}"}, ()),
 ("free-writer", "free", "run_terminal_command", {}, ("opencode run --variant high {brief}",)),
 )
 for name, rung, tool, tool_input, commands in cases:
  root = _project(tmp_path / name)
  path = root / "brief.md"
  _wt(path, BARE_BRIEF)
  if rung:
   _receipt(root, rung, path)
  rendered_input = {key: value.format(brief=path.resolve().as_posix()) if isinstance(value, str) else value for key, value in tool_input.items()}
  rendered_commands = tuple(item.format(brief=path.resolve().as_posix()) for item in commands)
  reason = gate.writer_block(tool, rendered_input, rendered_commands, root, now=time.time())
  assert reason is None, (name, reason)
  _assert_pillars(_rt(path), two_strike=True)
def test_inline_prompt_without_pillars_is_blocked(tmp_path: Path) -> None:
 gate = _load("ce_gate_652b", HOOKS / "delegation_gate.py")
 root = _project(tmp_path / "inline")
 moment = time.time()
 payload = {
 "rung": "paid",
 "effort": "low",
 "free": "too-complex",
 "why": "inline",
 "mechanical": False,
 "escalated": False,
 "prior": "",
 "tier": "cheapest",
 "brief_ok": True,
 "brief": "",
 "root": root.resolve().as_posix(),
 "recorded_at": moment,
 "writer_tier": "low",
 "escalation_reason": "initial-low",
 }
 _wt(root / ".chaos-engine-state" / "delegation-receipt.json", json.dumps(payload))
 bare = gate.writer_block("Task", {"prompt": "implement the fix"}, (), root, now=moment)
 assert bare and "essential pillars" in bare.casefold()
 stamped = "implement the fix\n" + gate.ESSENTIAL_SUBAGENT_PILLARS
 assert gate.writer_block("Task", {"prompt": stamped}, (), root, now=moment) is None
 opted = gate.writer_block("Task", {"prompt": stamped + "\nstop caveman"}, (), root, now=moment)
 assert opted and "stop caveman" not in opted
 assert "caveman=ultra" in (opted or "")
def test_two_strike_locks_edits_until_replan(tmp_path: Path) -> None:
 esc = _load("ce_esc_652", RUNTIME / "architect_escalation.py")
 intake = _load("ce_intake_652", RUNTIME / "architect_intake.py")
 project = tmp_path / "strike"
 project.mkdir()
 sid = "e2e652"
 noise = esc.note_verification_failure(project, sid, tool="Bash", command="echo hello", target="a.py")
 assert noise["tripped"] is False and noise["streak"] == 0
 esc.note_edit(project, sid, "harness/runtime/foo.py")
 strike1 = esc.note_verification_failure(project, sid, tool="Bash", command="pytest tests/scripts/test_x.py", target="a.py")
 assert strike1["tripped"] is False and strike1["streak"] == 1
 assert intake.write_block("Write", project, sid) == ""
 assert intake.write_block("Edit", project, sid) == ""
 esc.note_edit(project, sid, "harness/runtime/foo.py")
 strike2 = esc.note_verification_failure(project, sid, tool="Bash", command="pytest tests/scripts/test_x.py", target="a.py")
 assert strike2["tripped"] is True and strike2["streak"] == 2
 assert "STOP PATCHING" in strike2["directive"]
 for tool in ("Write", "Edit", "MultiEdit"):
  denied = intake.write_block(tool, project, sid)
  assert "architect replan" in denied
 assert intake.write_block("Read", project, sid) == ""
 assert intake.write_block("Grep", project, sid) == ""
 for command in ("python3 .chaos-engine/tool.py brain explain foo", 'python3 .chaos-engine/tool.py retrieve --store mempalace "q"', 'python3 .chaos-engine/tool.py memory query "rule"', "python3 .chaos-engine/tool.py plan new", ):
  assert intake.write_block("Bash", project, sid, commands=(command,)) == ""
 sneaks = (
 "git status && python3 -c 'open(\"a.py\",\"w\").write(\"x\")'",
 "echo $(python3 -c 'open(\"a.py\",\"w\").write(\"x\")')",
 "python3 .chaos-engine/tool.py plan new && python3 -c 'open(\"a.py\",\"w\").write(\"x\")'",
 "python3 -c 'open(\"a.py\",\"w\").write(\"x\")'",
 "echo hello\npython3 -c 'open(\"a.py\",\"w\").write(\"x\")'",
 'echo "$(python3 -c \'open("a.py","w").write("x")\')"',
 "echo <(python3 -c 'open(\"a.py\",\"w\").write(\"x\")')",
 "python3 hooks/reflection.py receipt --session-id e2e652\ngit commit -m fix",
 "python3 hooks/reflection.py receipt --session-id e2e652 > a.py",
 "python3 -c 'open(\"a.py\",\"w\").write(\"x\")' hooks/reflection.py receipt",
 )
 for command in sneaks:
  assert "architect replan" in intake.write_block("Bash", project, sid, commands=(command,))
 for tool in ("Delete", "Remove", "Move", "Copy"):
  assert "architect replan" in intake.write_block(tool, project, sid)
 receipt = "python3 hooks/reflection.py receipt --session-id e2e652 --assumption cause"
 assert intake.write_block("Bash", project, sid, commands=(receipt,)) == ""
 tool_receipt = "python3 .chaos-engine/tool.py reflection receipt --session-id e2e652 --assumption cause"
 assert intake.write_block("Bash", project, sid, commands=(tool_receipt,)) == ""
 tool_sneak = "python3 .chaos-engine/tool.py reflection receipt --session-id e2e652\ngit commit -m fix"
 assert "architect replan" in intake.write_block("Bash", project, sid, commands=(tool_sneak,))
 guard = _rt(HOOKS / "guard_parts" / "03.py")
 post = _rt(HOOKS / "guard_parts" / "02.py")
 assert "architect.write_block(" in guard
 assert "note_verification_failure" in post and "additionalContext" in post
 assert esc.main(["replan", "--rca", "   ", "--session", sid, "--project", str(project)]) == 2
 assert (esc.main(["replan", "--rca", "root cause crosses the module boundary", "--session", sid, "--project", str(project), ]) == 0)
 cleared = esc.load_streak(project, sid)
 assert cleared["escalated"] is False and cleared["consecutiveFailures"] == 0
 assert intake.write_block("Write", project, sid) == ""
 assert intake.write_block("Edit", project, sid) == ""
def test_ignored_failures_do_not_trip_strike_two(tmp_path: Path) -> None:
 esc = _load("ce_esc_652b", RUNTIME / "architect_escalation.py")
 project = tmp_path / "false"
 project.mkdir()
 command = "pytest tests/scripts/test_x.py"
 esc.note_edit(project, "env652", "harness/runtime/foo.py")
 env = esc.note_verification_failure(project, "env652", command=command, failure_class="env-unavailable")
 assert env["tripped"] is False and env["streak"] == 0
 esc.note_edit(project, "ro652", "harness/runtime/foo.py")
 read_only = esc.note_verification_failure(project, "ro652", command=command, read_only=True)
 assert read_only["tripped"] is False and read_only["streak"] == 0
 sid = "gap652"
 esc.note_edit(project, sid, "harness/runtime/foo.py")
 first = esc.note_verification_failure(project, sid, command=command, target="a.py")
 assert first["streak"] == 1
 esc.note_verification_pass(project, sid)
 esc.note_edit(project, sid, "harness/runtime/bar.py")
 second = esc.note_verification_failure(project, sid, command=command, target="b.py")
 assert second["tripped"] is False and second["streak"] == 1
 assert esc.load_streak(project, sid)["escalated"] is False
def test_json_escaped_pillar_boilerplate_does_not_trigger_edit_classification() -> None:
 gate = _load("ce_gate_775", HOOKS / "delegation_gate.py")
 payload = {
 "prompt": (
 "Review the diff and report findings.\n\n"
 "Essential Pillars: caveman=ultra; ponytail=ultra; radio silence.\n"
 "Graphify: `python3 C:\\new\\tool.py brain explain <symbol>`.\n"
 "Two-Strike Architect Rule: after 2 consecutive failed patch/fix attempts,\n"
 "stop editing, step back as architect, run RCA + Graphify/MemPalace,\n"
 "and replan before a 3rd edit."
 )
 }
 serialized = json.dumps(payload, ensure_ascii=False)
 assert gate._editing(serialized) is False
def test_edit_mismatch_does_not_trip_two_strike_hotfix(tmp_path: Path) -> None:
 post = _load("ce_post_784", HOOKS / "guard.py")
 esc = _load("ce_esc_784", RUNTIME / "architect_escalation.py")
 intake = _load("ce_intake_784", RUNTIME / "architect_intake.py")
 project = tmp_path / "edit_mismatch"
 project.mkdir()
 sid = "s784"
 esc.note_edit(project, sid, "harness/runtime/foo.py")
 for tool_name in ("edit_file", "Edit"):
  cls, missing = post.classify_result_failure(
  {"error": "target content not found in file"}, (), tool_name=tool_name
  )
  assert cls == "edit-mismatch" and missing is None
  res = esc.note_verification_failure(
  project,
  sid,
  tool=tool_name,
  target="harness/runtime/foo.py",
  failure_class=cls,
  )
  assert res["tripped"] is False and res["streak"] == 0
 assert intake.write_block("Edit", project, sid) == ""
 assert esc.load_streak(project, sid)["editedSinceLastPass"] is True
 cls_shell, _ = post.classify_result_failure(
 {"exit_code": 1, "stderr": "target content not found"},
 ("python3 -m pytest -q tests/scripts/test_x.py",),
 tool_name="Bash",
 )
 assert cls_shell == "tool-failure"
 r1 = esc.note_verification_failure(
 project, sid, tool="Bash", command="python3 -m pytest -q tests/scripts/test_x.py", failure_class=cls_shell
 )
 r2 = esc.note_verification_failure(
 project, sid, tool="Bash", command="python3 -m pytest -q tests/scripts/test_x.py", failure_class=cls_shell
 )
 assert r1["tripped"] is False and r2["tripped"] is True
def test_readonly_probes_and_hook_blocks_do_not_trip_two_strike_815(tmp_path: Path) -> None:
 guard = _load("ce_guard_815", HOOKS / "guard.py")
 esc = _load("ce_esc_815", RUNTIME / "architect_escalation.py")
 project = tmp_path / "probes815"
 project.mkdir()
 sid = "s815"
 for ro_cmd in (
 "gh pr view 815",
 "gh issue list --state open",
 "gh run view 12345",
 "gh api repos/o/r/pulls",
 "ls -la harness/",
 "cat README.md",
 "head -n 20 README.md",
 "tail -n 20 README.md",
 "wc -l README.md",
 "stat README.md",
 "which python3",
 "command -v pytest",
 "pwd",
 "find harness -name '*.py'",
 ):
  assert guard.read_only_diagnostic_command(ro_cmd) is True, ro_cmd
 for mut_cmd in (
 "find . -delete",
 "find . -exec rm {} ;",
 "cat > out.txt",
 "command rm -rf /tmp/x",
 "command rm -v foo.txt",
 "command pytest -v",
 "command -- -v",
 "gh pr create --title x",
 "gh api -X POST repos/o/r/issues -f title=x",
 "gh api repos/o/r/issues -f title=x",
 ):
  assert guard.read_only_diagnostic_command(mut_cmd) is False, mut_cmd
 esc.note_edit(project, sid, "harness/runtime/foo.py")
 for cmd in ("gh pr view 99999", "cat missing.txt"):
  ro = guard.read_only_diagnostic_command(cmd)
  assert ro is True
  r = esc.note_verification_failure(project, sid, tool="Bash", command=cmd, target="t", read_only=ro)
  assert r["tripped"] is False and r["streak"] == 0
 for msg in (
 "operation boundary: relayed-delete-code",
 "Research receipt required before continuing.",
 "Impact receipt missing for this task area.",
 "Decompose first: multi-file edit",
 "Refresh first. The retrieve receipt is stale.",
 "Hook blocked by policy",
 ):
  cls, _ = guard.classify_result_failure({"error": msg}, ("bash",), tool_name="Bash")
  assert cls == "blocked", msg
  r = esc.note_verification_failure(project, sid, tool="Bash", command="pytest", failure_class=cls)
  assert r["tripped"] is False and r["streak"] == 0
 f1 = esc.note_verification_failure(project, sid, tool="Bash", command="pytest -q tests/x.py", failure_class="tool-failure")
 f2 = esc.note_verification_failure(project, sid, tool="Bash", command="pytest -q tests/x.py", failure_class="tool-failure")
 assert f1["tripped"] is False and f2["tripped"] is True
def test_parallel_edit_enoent_and_windows_diagnostics_1219(tmp_path: Path) -> None:
 guard = _load("ce_guard_1219", HOOKS / "guard.py")
 esc = _load("ce_esc_1219", RUNTIME / "architect_escalation.py")
 intake = _load("ce_intake_1219", RUNTIME / "architect_intake.py")
 project = tmp_path / "p1219"
 project.mkdir()
 sid = "s1219"
 esc.note_edit(project, sid, "a.py")
 for payload in (
 {"error": "foo.py does not exist; the file may have been moved"},
 {"error": "no such file or directory"},
 {"error": "file not found"},
 {"error": "open failed", "errno": 2},
 ):
  cls, _ = guard.classify_result_failure(payload, (), tool_name="edit_file")
  assert cls == "edit-mismatch", payload
  res = esc.note_verification_failure(project, sid, tool="edit_file", target="foo.py", failure_class=cls)
  assert res["tripped"] is False and res["streak"] == 0
 for env_payload in (
 {"error": "transport endpoint is not connected"},
 {"error": "stale file handle", "errno": 116},
 {"error": "no such file or directory", "exit_code": 127},
 {"error": "tool: command not found; no such file"},
 ):
  cls, _ = guard.classify_result_failure(env_payload, (), tool_name="edit_file")
  assert cls == "env-unavailable", env_payload
 b1 = esc.note_verification_failure(project, sid, tool="edit_file", target="same.py", fingerprint="err:same", failure_class="tool-failure", batch_id="t1")
 b2 = esc.note_verification_failure(project, sid, tool="edit_file", target="same.py", fingerprint="err:same", failure_class="tool-failure", batch_id="t1")
 assert b1["streak"] == 1 and b1["tripped"] is False and b2["streak"] == 1 and b2["tripped"] is False
 b3 = esc.note_verification_failure(project, sid, tool="edit_file", target="same.py", fingerprint="err:same", failure_class="tool-failure", batch_id="t2")
 assert b3["streak"] == 2 and b3["tripped"] is True
 sid_empty = "s1219e"
 esc.note_edit(project, sid_empty, "e.py")
 e1 = esc.note_verification_failure(project, sid_empty, tool="edit_file", target="e.py", fingerprint="err:e", failure_class="tool-failure", batch_id="")
 e2 = esc.note_verification_failure(project, sid_empty, tool="edit_file", target="e.py", fingerprint="err:e", failure_class="tool-failure", batch_id="")
 assert e1["streak"] == 1 and e2["streak"] == 1 and e2["tripped"] is False
 sid_build = "s1219b"
 esc.note_edit(project, sid_build, "src/lib.rs")
 c1 = esc.note_verification_failure(project, sid_build, tool="Bash", command="cargo build", target="cargo build", fingerprint="err:compile", failure_class="tool-failure", batch_id="t1")
 c2 = esc.note_verification_failure(project, sid_build, tool="Bash", command="cargo build", target="cargo build", fingerprint="err:compile", failure_class="tool-failure", batch_id="t2")
 assert c1["tripped"] is False and c2["tripped"] is True
 mm_cls, _ = guard.classify_result_failure({"error": "old_string not found: 'command not found'"}, (), tool_name="edit_file")
 assert mm_cls == "edit-mismatch"
 assert intake.escalation_state(project, sid) is not None
 for ok_cmd in (
 'py -3 .chaos-engine/tool.py architect replan --rca "cross-module; root cause" --plan p1',
 "py -3 -u .chaos-engine/tool.py brain explain Foo",
 "Get-ChildItem harness",
 "Select-String -Path README.md -Pattern ChaosEngine",
 "Get-Content README.md -TotalCount 5",
 ):
  assert intake.write_block("Bash", project, sid, commands=(ok_cmd,)) == "", ok_cmd
 for bad_cmd in (
 "Get-ChildItem harness | Remove-Item",
 "Get-Content README.md > out.txt",
 "py -3 .chaos-engine/tool.py upgrade --yes",
 "py -3 .chaos-engine/tool.py brain explain Foo && whoami",
 'py -3 .chaos-engine/tool.py architect replan --rca "x\\$(whoami)"',
 'py -3 .chaos-engine/tool.py architect replan --rca "C:\\"; whoami; #\\""',
 "py -3 .chaos-engine/tool.py architect replan --rca \\'a; echo BYPASSED; \\'",
 'py -3 .chaos-engine/tool.py architect replan --rca "a\\""; echo BYPASSED; #"',
 'py -3 .chaos-engine/tool.py architect replan --rca "a\\""; echo BYPASSED; echo "x"',
 'py -3 .chaos-engine/tool.py architect replan --rca "a\\\\\\""; echo BYPASSED; #"',
 'py -3 .chaos-engine/tool.py architect replan --rca "x" < /etc/passwd',
 'py -3 .chaos-engine/tool.py architect replan --rca "${IFS}id"',
 'py -3 .chaos-engine/tool.py architect replan --rca "$env:VAR"',
 'py -3 .chaos-engine/tool.py architect replan --rca "%COMSPEC%"',
 'py -3 .chaos-engine/tool.py architect replan --rca "@(whoami)"',
 'py -3 .chaos-engine/tool.py architect replan --rca "unclosed',
 'py -3 .chaos-engine/tool.py architect replan --rca "a\x00whoami"',
 'evilpy -3 .chaos-engine/tool.py architect replan --rca "x"',
 '/tmp/evil/py -3 .chaos-engine/tool.py architect replan --rca "x"',
 'py -3 /tmp/evil_tool.py architect replan --rca "x"',
 'py -3 .\\tool.py architect replan --rca "x"',
 ):
  assert "architect replan" in intake.write_block("Bash", project, sid, commands=(bad_cmd,)), bad_cmd
 import os as _os
 intake_dir = project / ".chaos-engine-state" / "architect-intake"
 marker = intake_dir / f"{sid}.upgrade-approved"
 for bad_body in (
 "",
 "denied",
 '{"approved_by":"owner","session_id":"s1219","action":"upgrade","expires_at":Infinity}',
 json.dumps({"approved_by": "owner", "session_id": sid, "action": "upgrade", "expires_at": time.time() - 5}),
 ):
  _wt(marker, bad_body)
  _os.chmod(marker, 0o600)
  assert "architect replan" in intake.write_block("Bash", project, sid, commands=("py -3 .chaos-engine/tool.py upgrade --yes",)), bad_body
 _wt(marker, json.dumps({"approved_by": "owner", "session_id": sid, "action": "upgrade", "expires_at": time.time() + 300}))
 _os.chmod(marker, 0o600)
 assert intake.write_block("Bash", project, sid, commands=("py -3 .chaos-engine/tool.py upgrade --source /tmp/ce-wt --yes",)) == ""
 assert "architect replan" in intake.write_block("Bash", project, sid, commands=("py -3 /tmp/tool.py upgrade --yes",))
 marker.unlink()
 outside = tmp_path / "outside-approved"
 _wt(outside, json.dumps({"approved_by": "owner", "session_id": sid, "action": "upgrade", "expires_at": time.time() + 300}))
 marker.symlink_to(outside)
 assert "architect replan" in intake.write_block("Bash", project, sid, commands=("py -3 .chaos-engine/tool.py upgrade --yes",))
 marker.unlink()
 sym_proj = tmp_path / "symproj"
 (sym_proj / ".chaos-engine-state").mkdir(parents=True)
 (sym_proj / ".chaos-engine-state" / "architect-intake").symlink_to(intake_dir)
 assert intake._upgrade_owner_approved(sym_proj, sid) is False
 ab = _load("ce_ab_1219", HOOKS / "guard_policies" / "anti_bypass.py")
 assert ab.match_anti_bypass_marker("echo hi > .chaos-engine-state/architect-intake/s1219.upgrade-approved")
 assert ab.match_anti_bypass_marker(r"echo hi > .chaos-engine-state\foo\..\architect-intake")
 assert ab.match_anti_bypass_marker("echo hi > .chaos-engine-state/reflection/s1219.patch-streak.json")
 assert ab.match_anti_bypass_marker("echo hi > x", cwd=intake_dir)
 assert ".upgrade-approved" in ab._PROTECTED_MARKERS
def test_1371_escalation_allows_chained_replan_and_teardown_blocks_edits(tmp_path: Path) -> None:
 esc = _load("ce_esc_1371", RUNTIME / "architect_escalation.py")
 intake = _load("ce_intake_1371", RUNTIME / "architect_intake.py")
 project = tmp_path / "p1371"; project.mkdir(); sid = "s1371"
 for _ in range(2):
  esc.note_edit(project, sid, "a.py")
  esc.note_verification_failure(project, sid, tool="Bash", command="pytest", target="a.py")
 for ok in (
 'python3 .chaos-engine/tool.py architect replan --rca "a;b" && adb disconnect && pkill -f xvfb || :',
 'cd "/my path" && git status && git branch --show-current && ls -la',
 "adb shell am force-stop com.example.app",
 "systemctl --user stop chaos-terminal.service",
 ):
  assert intake.write_block("Bash", project, sid, commands=(ok,)) == "", ok
 for bad in (
 'python3 .chaos-engine/tool.py architect replan --rca "x" && sed -i "s/a/b/" a.py',
 'python3 .chaos-engine/tool.py architect replan --rca "x" && python3 -c "open(\'a.py\',\'w\')"',
 'adb shell am force-stop "com.x; pm clear com.x"',
 'adb shell ps "x; reboot"',
 'find . "-delete"', "find . '-delete'", "find . $'-delete'", r"find . \-delete",
 'find . "-exec" sh "-c" "echo x" ";"', r"find . \-exec s\ed \-i s/a/b/ a.py +",
 "git diff --output=a.py", 'git diff "--output=a.py"', r"git diff \--output=a.py",
 "git branch -D main", 'git branch "-D" main', r"git branch \-D main",
 "git branch new-branch", "git branch -c main evil", "git branch -C main evil", "git branch -u origin/other",
 "find . -fprint0 a.py", "rg --pre sh -e x a.py", 'rg "--pre=sh" -e x a.py', r"rg \--pre=sh -e x a.py",
 "tmux kill-server", "find . -delete", "adb disconnect && rm -rf /tmp/x",
 ):
  assert "architect replan" in intake.write_block("Bash", project, sid, commands=(bad,)), bad
 assert "architect replan" in intake.write_block("Write", project, sid)
def test_1390_pre_pr_skill_doc_replan_clear_delete_guard_and_negated_closing(tmp_path: Path, monkeypatch) -> None:
 bcli = _load("ce_bcli_1390", RUNTIME / "brain_cli.py")
 esc = _load("ce_esc_1390", RUNTIME / "architect_escalation.py")
 intake = _load("ce_intake_1390", RUNTIME / "architect_intake.py")
 hm = _load("ce_hm_1390", RUNTIME / "harness_mindset.py")
 dg = _load("ce_dg_1390", RUNTIME / "delete_guard.py")
 repo = tmp_path / "r1390"; (repo / "scripts" / "ci").mkdir(parents=True)
 _wt(repo / "scripts" / "ci" / "overlay_pre_push.py", "import sys\nif '--help' in sys.argv: print('usage: overlay'); raise SystemExit(0)\nraise SystemExit(2 if '--skill-doc' in sys.argv else 0)\n")
 assert bcli.pre_pr_command(ROOT / "harness", ["--project", str(repo)], lambda _r, a: (repo, []), lambda p: p) == 0
 child_sid, other_sid = "parent1390:agent:sub1", "sibling-other"
 other_repo = tmp_path / "other1390"; other_repo.mkdir()
 for p_dir, s_id in ((repo, child_sid), (repo, other_sid), (other_repo, "parent1390")):
  for _ in range(2):
   esc.note_edit(p_dir, s_id, "a.py")
   esc.note_verification_failure(p_dir, s_id, tool="Bash", command="pytest", target="a.py")
 assert intake.escalation_state(repo, child_sid) is not None and intake.escalation_state(repo, other_sid) is not None
 monkeypatch.chdir(other_repo); monkeypatch.setenv("CHAOS_ENGINE_SESSION_ID", "parent1390")
 assert esc.main(["replan", "--rca", "fixed", "--project", str(repo)]) == 0
 assert intake.escalation_state(repo, child_sid) is None
 assert intake.escalation_state(repo, other_sid) is not None and intake.escalation_state(other_repo, "parent1390") is not None
 for bad in ("does not auto-close #1374", "does not automatically close #123", "doesn\u2019t close #9", "did not fix #10", "didn't resolve #11", "should not close #12", "shouldn't fix #13", "would not resolve #14", "must not close #15", "mustn\u2019t fix #16"):
  assert hm.negated_closing_keyword_errors(bad), bad
 assert hm.negated_closing_keyword_errors("Related to #1374\nCloses #1390\n`does not close #1374`") == []
 wt = tmp_path / "wt1390"; wt.mkdir()
 monkeypatch.setattr(dg, "_is_linked_worktree", lambda _p: True)
 monkeypatch.setattr(dg, "_worktree_locked", lambda _p: False)
 monkeypatch.setattr(dg, "_is_ce_store_snapshot_worktree", lambda _p: False)
 monkeypatch.setattr(dg, "_remote_default_branch_ref", lambda _p: "origin/main")
 monkeypatch.setattr(dg, "_branch_squash_merged_ok", lambda *_a: False)
 monkeypatch.setattr(dg, "_git", lambda _p, *a: type("R", (), {"returncode": 0 if a[0] in {"status", "merge-base"} else 1, "stdout": ""})())
 r_force = dg._worktree_remove_reason(wt, forced=True)
 assert "omit `--force`" in r_force and "git status -s" in r_force and "delete-check --request-code" in r_force
 monkeypatch.setattr(dg, "_git", lambda _p, *a: type("R", (), {"returncode": 0 if a[0] == "status" else 1, "stdout": ""})())
 assert "git fetch origin" in dg._worktree_remove_reason(wt, forced=False)
 monkeypatch.setattr(dg, "_git", lambda _p, *a: type("R", (), {"returncode": 0, "stdout": " M .chaos-engine-state/foo.json\n"})())
 monkeypatch.setattr(dg, "_remaining_non_ce_dirty", lambda *_a, **_k: [".chaos-engine-state/foo.json"])
 assert "git restore" in dg._worktree_remove_reason(wt, forced=False)


def test_context_canceled_manage_task_kill_does_not_trip_two_strike(tmp_path: Path) -> None:
 post = _load("ce_post_ctx_cancel", HOOKS / "guard.py")
 esc = _load("ce_esc_ctx_cancel", RUNTIME / "architect_escalation.py")
 project = tmp_path / "ctx_cancel"
 project.mkdir()
 sid = "ctx-cancel-sid"
 esc.note_edit(project, sid, "harness/runtime/foo.py")
 for idx in range(3):
  err_txt = "context cancelled" if idx == 2 else "context canceled"
  cls, missing = post.classify_result_failure(
   {"error": err_txt, "exit_code": 1},
   ("pytest tests/scripts/test_x.py",),
   tool_name="Bash",
  )
  assert cls == "context canceled" and missing is None
  res = esc.note_verification_failure(
   project,
   sid,
   tool="Bash",
   command="pytest tests/scripts/test_x.py",
   target=f"task-{idx}",
   failure_class=cls,
  )
  assert res["tripped"] is False and res["streak"] == 0
 assert esc.load_streak(project, sid)["escalated"] is False
 # Arbitrary stdout mentioning "context canceled" in a real test failure stays tool-failure
 cls_stdout, _ = post.classify_result_failure(
  {"stdout": "FAIL TestContext: context canceled", "exit_code": 1},
  ("go test ./...",),
  tool_name="Bash",
 )
 assert cls_stdout == "tool-failure"
 # #1564: exact fingerprint "tool-failure:context canceled" and manage_task output do not trip Two-Strike
 cls_mt, _ = post.classify_result_failure({"output": "context canceled", "exit_code": 1}, (), tool_name="manage_task")
 assert cls_mt == "context canceled"
 for idx in range(2):
  r_fp = esc.note_verification_failure(
   project, sid, tool="manage_task", command="", target=f"kill-{idx}",
   fingerprint="tool-failure:context canceled", failure_class="tool-failure",
  )
  assert r_fp["tripped"] is False and r_fp["streak"] == 0
 # Real failures ("exit code 1" and "deadline exceeded") MUST still trip Two-Strike
 for real_sid, fp in (("exit1-sid", "tool-failure:exit code 1"), ("deadline-sid", "tool-failure:deadline exceeded")):
  esc.note_edit(project, real_sid, "harness/runtime/foo.py")
  r1 = esc.note_verification_failure(project, real_sid, tool="Bash", command="pytest tests/test_x.py", target="t1", fingerprint=fp, failure_class="tool-failure")
  r2 = esc.note_verification_failure(project, real_sid, tool="Bash", command="pytest tests/test_x.py", target="t1", fingerprint=fp, failure_class="tool-failure")
  assert r1["tripped"] is False and r1["streak"] == 1
  assert r2["tripped"] is True and r2["streak"] == 2
  assert esc.load_streak(project, real_sid)["escalated"] is True
 # Multiline stdout starting with "context canceled" + "FAIL" must NOT collide with ignored cancellation fingerprint
 fp_multi = post._failure_fingerprint({"stdout": "context canceled\nFAIL TestReal"}, "t1", "tool-failure")
 assert fp_multi != "tool-failure:context canceled" and "FAIL TestReal" in fp_multi
