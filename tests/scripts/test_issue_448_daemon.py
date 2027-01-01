"""Issue 448: opt-in hook daemon, idle cutoff, and the safe Read fast path."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import ROOT, hooks_root, _mk, _wt  # noqa: E402
import os
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path
from hooks.fast_path import safe_read  # noqa: E402
from hooks.hook_daemon import Worker, ask, idle_expired, serve  # noqa: E402
def test_idle_cutoff_uses_the_clock() -> None:
 now = [0.0]
 worker = Worker(lambda: now[0])
 assert worker.poll() is True
 now[0] = 299.999
 assert idle_expired(0.0, now[0]) is False
 assert worker.poll() is True
 now[0] = 300.0
 assert idle_expired(0.0, now[0]) is True
 assert worker.poll() is False
 assert worker.alive is False
def test_missing_worker_falls_back_to_cold_start(tmp_path: Path) -> None:
 env = os.environ.copy()
 env["CE_HOOK_DAEMON"] = "1"
 env["CE_HOOK_DAEMON_SOCK"] = str(tmp_path / "absent.sock")
 payload = '{"hook_event_name":"PreToolUse","tool_name":"Read","tool_input":{"file_path":"missing.txt"}}'
 completed = subprocess.run([sys.executable, str(hooks_root(ROOT) / "kernel.py")], input=payload, capture_output=True, text=True, cwd=tmp_path, env=env, check=False, )
 assert completed.returncode == 0, completed.stderr
def test_worker_round_trip_median_is_under_3ms(tmp_path: Path) -> None:
 path = tmp_path / "hook.sock"
 ready = threading.Event()
 thread = threading.Thread(target=serve, args=(path,), kwargs={"ready_event": ready}, daemon=True)
 thread.start()
 assert ready.wait(timeout=2.0)
 assert path.exists()
 assert ask(path, "warmup") == "warmup"
 samples = []
 for index in range(20):
  started = time.perf_counter()
  answer = ask(path, f"ping-{index}")
  samples.append((time.perf_counter() - started) * 1000)
  assert answer == f"ping-{index}"
 assert statistics.median(samples) < 3
def test_safe_read_skips_the_heavy_stacks(tmp_path: Path) -> None:
 target = tmp_path / "notes.txt"
 _wt(target, "hello\n")
 payload = ('{"hook_event_name":"PreToolUse","tool_name":"Read",' '"tool_input":{"file_path":"notes.txt"}}')
 assert safe_read({"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": "notes.txt"}}, tmp_path, )
 assert not safe_read({"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": ".env"}}, tmp_path, )
 completed = subprocess.run([sys.executable, "-X", "importtime", str(hooks_root(ROOT) / "kernel.py")], input=payload, capture_output=True, text=True, cwd=tmp_path, env=os.environ.copy(), check=False, )
 assert completed.returncode == 0, completed.stderr
 trace = completed.stderr
 for banned in ("runtime/stores.py", "runtime/hosts.py", "hooks/guard_parts", "retrieve_justification"):
  assert banned not in trace, banned
def test_daemon_dispatches_hooks_invalidates_mtime_and_auth_loopback(tmp_path: Path, monkeypatch) -> None:
 import json
 import shutil
 from hooks import hook_daemon
 hooks_dir = tmp_path / "hooks"
 hooks_dir.mkdir()
 _wt(hooks_dir / "guard.py", 'import json, sys\n' 'ev = json.loads(sys.stdin.read() or "{}")\n' 'print(json.dumps({"decision": "allow", "tool": ev.get("tool_name")}))\n')
 _wt(tmp_path / "note.txt", "hi\n")
 shutil.copy2(hooks_root(ROOT) / "fast_path.py", hooks_dir / "fast_path.py")
 ep = tmp_path / "hook-daemon.json"
 ready = threading.Event()
 thread = threading.Thread(target=hook_daemon.serve, args=(ep,), kwargs={"token": "secret-tok", "use_tcp": True, "hooks_dir": hooks_dir, "ready_event": ready}, daemon=True, )
 thread.start()
 assert ready.wait(timeout=2.0)
 assert ep.is_file()
 assert hook_daemon.worker_up(ep)
 bad = json.loads(hook_daemon.ask(ep, json.dumps({"__ce_daemon_v1__": True, "token": "wrong", "payload": "{}"})) or "{}")
 assert bad["exit_code"] == 2
 assert "unauthorized" in bad["stderr"]
 monkeypatch.setenv("CE_HOOK_DAEMON", "1")
 monkeypatch.setenv("CE_HOOK_DAEMON_SOCK", str(ep))
 samples = []
 for _ in range(20):
  t0 = time.perf_counter()
  res = hook_daemon.dispatch_via_daemon(json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "echo ok"}}), cwd=tmp_path, )
  samples.append((time.perf_counter() - t0) * 1000)
  assert res is not None and res[0] == 0
  assert json.loads(res[1])["decision"] == "allow"
 assert statistics.median(samples) < 15.0
 w = hook_daemon.Worker(time.monotonic, hooks_dir=hooks_dir)
 w.dispatcher._ensure_loaded(tmp_path)
 assert not w.dispatcher.is_stale(tmp_path)
 stat_ns = (hooks_dir / "guard.py").stat().st_mtime_ns + 1_000_000_000
 os.utime(hooks_dir / "guard.py", ns=(stat_ns, stat_ns))
 assert w.dispatcher.is_stale(tmp_path)
def test_daemon_forwards_lineage_env_and_inherits_parent_receipt(tmp_path: Path, monkeypatch) -> None:
 import json
 from hooks import delegation_gate, hook_daemon
 lineage = {
  "ANTIGRAVITY_SOURCE_METADATA": json.dumps({"conversationId": "agy-child-1031", "rootConversationId": "agy-parent-1031"}),
  "ANTIGRAVITY_CONVERSATION_ID": "agy-child-1031",
  "ANTIGRAVITY_ROOT_CONVERSATION_ID": "agy-parent-1031",
  "CHAOS_ENGINE_PARENT_SESSION_ID": "agy-parent-1031",
 }
 captured = hook_daemon._caller_terminal_env({**lineage, "UNRELATED_SECRET": "nope"})
 assert captured == lineage
 repo = tmp_path / "repo"
 (repo / ".git").mkdir(parents=True)
 (repo / ".chaos-engine").mkdir()
 script = repo / "scripts" / "ci" / "sync_ce_ui.py"
 script.parent.mkdir(parents=True)
 _wt(script, '"""Inline runtime/ce_ui.py."""\nfrom pathlib import Path\ndef w(p):\n    Path(p).write_text("x")\n')
 delegation_gate.set_execution_mode(repo, "orchestrate-only")
 sp = delegation_gate.receipt_path(repo, "agy-parent-1031")
 _mk(sp.parent)
 sp.write_text(
  json.dumps({"rung": "paid", "effort": "low", "free": "unreachable-declined", "why": "test", "tier": "cheapest", "brief_ok": True, "root": repo.as_posix(), "recorded_at": time.time()}),
  encoding="utf-8",
 )
 hooks_dir = tmp_path / "hooks"
 hooks_dir.mkdir()
 (hooks_dir / "guard.py").write_text(
  "import json, os, sys\n"
  f"sys.path.insert(0, {str(ROOT / 'harness')!r})\n"
  "from pathlib import Path\n"
  "from hooks import delegation_gate\n"
  "ev = json.loads(sys.stdin.read() or '{}')\n"
  "denial = delegation_gate.writer_block('run_terminal_command', {}, (ev['cmd'],), Path(ev['cwd']), session_id=ev['sid'])\n"
  "print(json.dumps({'denial': denial, 'has_meta': 'ANTIGRAVITY_SOURCE_METADATA' in os.environ, 'has_parent': 'CHAOS_ENGINE_PARENT_SESSION_ID' in os.environ, 'conv': os.environ.get('ANTIGRAVITY_CONVERSATION_ID', ''), 'root_conv': os.environ.get('ANTIGRAVITY_ROOT_CONVERSATION_ID', '')}))\n",
  encoding="utf-8",
 )
 ep = tmp_path / "lineage-daemon.json"
 srv_env = {k: v for k, v in os.environ.items() if k not in lineage}
 srv_code = (
  f"import sys, threading; sys.path.insert(0, {str(ROOT / 'harness')!r}); "
  "from pathlib import Path; from hooks import hook_daemon; "
  "ready = threading.Event(); "
  f"t = threading.Thread(target=hook_daemon.serve, args=(Path({str(ep)!r}),), kwargs={{'token': 'tok-1031', 'use_tcp': True, 'hooks_dir': Path({str(hooks_dir)!r}), 'ready_event': ready}}, daemon=True); "
  "t.start(); assert ready.wait(15.0); print('READY', flush=True); sys.stdin.readline()"
 )
 proc = subprocess.Popen([sys.executable, "-c", srv_code], env=srv_env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
 try:
  ready_box = [""]
  rt = threading.Thread(target=lambda: ready_box.__setitem__(0, proc.stdout.readline().strip() if proc.stdout is not None else ""), daemon=True)
  rt.start(); rt.join(timeout=20.0)
  ready_line = ready_box[0]
  assert ready_line == "READY", f"daemon failed ready={ready_line!r} rc={proc.poll()} err={proc.stderr.read() if proc.stderr and proc.poll() is not None else ''}"
  deadline = time.monotonic() + 5.0
  while not hook_daemon.worker_up(ep) and time.monotonic() < deadline:
   time.sleep(0.05)
  assert hook_daemon.worker_up(ep)
  monkeypatch.setenv("CE_HOOK_DAEMON", "1")
  monkeypatch.setenv("CE_HOOK_DAEMON_SOCK", str(ep))
  for key, val in lineage.items():
   monkeypatch.setenv(key, val)
  payload = json.dumps({"cmd": f"python3 {script}", "cwd": str(repo), "sid": "agy-child-1031"})
  res = hook_daemon.dispatch_via_daemon(payload, cwd=repo)
  if res is None:
   time.sleep(0.1)
   res = hook_daemon.dispatch_via_daemon(payload, cwd=repo)
  assert res is not None and res[0] == 0, f"res={res!r} poll={proc.poll()}"
  assert json.loads(res[1]) == {"denial": None, "has_meta": True, "has_parent": True, "conv": "agy-child-1031", "root_conv": "agy-parent-1031"}
  for key in lineage:
   monkeypatch.delenv(key, raising=False)
  res2 = hook_daemon.dispatch_via_daemon(payload, cwd=repo)
  assert res2 is not None and res2[0] == 0, f"res2={res2!r} poll={proc.poll()}"
  out2 = json.loads(res2[1])
  assert out2["has_meta"] is False and out2["has_parent"] is False and out2["denial"] is not None
  assert out2["conv"] == "" and out2["root_conv"] == ""
 finally:
  import contextlib
  if proc.stdin is not None:
   with contextlib.suppress(OSError):
    proc.stdin.write("\n")
    proc.stdin.flush()
   with contextlib.suppress(OSError):
    proc.stdin.close()
  for stream in (proc.stdout, proc.stderr):
   if stream is not None:
    with contextlib.suppress(OSError):
     stream.close()
  try:
   proc.wait(timeout=10)
  except subprocess.TimeoutExpired:
   proc.terminate()
   proc.wait(timeout=5)
 worker = hook_daemon.Worker(time.monotonic, hooks_dir=hooks_dir)
 for key, val in lineage.items():
  monkeypatch.setenv(key, val)
 for env_arg in ({}, None, {"TMUX": "1"}):
  code, stdout, stderr = worker.dispatcher.run(
   json.dumps({"cmd": f"python3 {script}", "cwd": str(repo), "sid": "agy-child-1031"}),
   cwd=str(repo),
   env_overrides=env_arg,
  )
  assert code == 0, stderr
  isolated = json.loads(stdout)
  assert isolated["has_meta"] is False and isolated["has_parent"] is False
  assert isolated["conv"] == "" and isolated["root_conv"] == ""
  assert isolated["denial"] is not None
  assert os.environ.get("ANTIGRAVITY_SOURCE_METADATA") == lineage["ANTIGRAVITY_SOURCE_METADATA"]
 code_n, stdout_n, stderr_n = worker.dispatcher.run(
  json.dumps({"cmd": f"python3 {script}", "cwd": str(repo), "sid": "agy-child-1031"}),
  cwd=str(repo),
  env_overrides={"ANTIGRAVITY_SOURCE_METADATA": None, "ANTIGRAVITY_CONVERSATION_ID": 123, "CHAOS_ENGINE_PARENT_SESSION_ID": None},
 )
 assert code_n == 0, stderr_n
 none_out = json.loads(stdout_n)
 assert none_out["has_meta"] is False and none_out["has_parent"] is False and none_out["conv"] == ""
 authed = hook_daemon.Worker(time.monotonic, token="tok-1031", hooks_dir=hooks_dir)
 denied_raw = json.loads(authed.handle(json.dumps({"hook_event_name": "PreToolUse", "cmd": f"python3 {script}"})))
 assert denied_raw["exit_code"] == 2 and "unauthorized" in denied_raw["stderr"]
 unauthed = hook_daemon.Worker(time.monotonic, hooks_dir=hooks_dir)
 raw_resp = json.loads(unauthed.handle(json.dumps({"hook_event_name": "PreToolUse", "cmd": f"python3 {script}", "cwd": str(repo), "sid": "agy-child-1031"})))
 assert raw_resp["exit_code"] == 0 and json.loads(raw_resp["stdout"])["has_meta"] is False
 no_env_resp = json.loads(authed.handle(json.dumps({"__ce_daemon_v1__": True, "token": "tok-1031", "payload": json.dumps({"cmd": f"python3 {script}", "cwd": str(repo), "sid": "agy-child-1031"}), "cwd": str(repo)})))
 assert no_env_resp["exit_code"] == 0 and json.loads(no_env_resp["stdout"])["has_parent"] is False
 for key in lineage:
  monkeypatch.delenv(key, raising=False)
 code_p, stdout_p, stderr_p = worker.dispatcher.run(
  json.dumps({"cmd": f"python3 {script}", "cwd": str(repo), "sid": "agy-other:agent:child"}),
  cwd=str(repo),
  env_overrides={"CHAOS_ENGINE_PARENT_SESSION_ID": "agy-parent-1031"},
 )
 assert code_p == 0, stderr_p
 parent_ok = json.loads(stdout_p)
 assert parent_ok["has_meta"] is False and parent_ok["has_parent"] is True and parent_ok["denial"] is None
def test_worker_up_probes_safe(tmp_path: Path, monkeypatch) -> None:
 from hooks import hook_daemon
 hd, ep, rdy = tmp_path / "h", tmp_path / "p.json", threading.Event()
 hd.mkdir(); _wt(hd / "guard.py", 'print("{}")\n')
 threading.Thread(target=hook_daemon.serve, args=(ep,), kwargs={"token": "t", "use_tcp": True, "hooks_dir": hd, "ready_event": rdy}, daemon=True).start()
 assert rdy.wait(5.0)
 before_ep = ep.read_text(encoding="utf-8")
 assert hook_daemon.serve(ep, use_tcp=True) is None
 assert ep.read_text(encoding="utf-8") == before_ep
 assert all(hook_daemon.worker_up(ep) for _ in range(10))
 monkeypatch.setenv("CE_HOOK_DAEMON", "1"); monkeypatch.setenv("CE_HOOK_DAEMON_SOCK", str(ep))
 assert hook_daemon.dispatch_via_daemon('{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{}}', cwd=tmp_path)[:2] == (0, "{}\n")
def test_ask_bounds_decode_and_serve_umask(tmp_path: Path, monkeypatch) -> None:
 import contextlib, socket, stat
 from hooks import hook_daemon
 for payload in (b"x" * (2_097_152 + 1), b"\xff\xfe"):
  srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
  srv.bind(("127.0.0.1", 0)); srv.listen(1)
  port = int(srv.getsockname()[1])
  def _send(s=srv, body=payload):
   try:
    conn, _ = s.accept()
    with conn:
     conn.recv(4096)
     with contextlib.suppress(OSError):
      conn.sendall(body)
   finally: s.close()
  t = threading.Thread(target=_send, daemon=True); t.start()
  assert hook_daemon.ask(tmp_path / "unused.json", "hi", tcp_port=port) is None
  t.join(timeout=2.0)
 if hasattr(socket, "AF_UNIX") and hasattr(os, "umask"):
  sock = tmp_path / "u.sock"; rdy = threading.Event(); seen_umask = []
  real_umask = os.umask
  def _spy_umask(val: int) -> int:
   seen_umask.append(val)
   return real_umask(val)
  monkeypatch.setattr(os, "umask", _spy_umask)
  stop_flag = [0.0]
  t = threading.Thread(target=hook_daemon.serve, args=(sock,), kwargs={"clock": lambda: stop_flag[0], "ready_event": rdy}, daemon=True)
  t.start(); assert rdy.wait(2.0)
  assert stat.S_IMODE(sock.stat().st_mode) == 0o600
  assert seen_umask == []
  assert hook_daemon.serve(sock) is None
  assert hook_daemon.ask(sock, "alive") == "alive"
  sentinel = tmp_path / "sentinel.sock"; sentinel.write_text("keep")
  os.replace(sentinel, sock)
  stop_flag[0] = 400.0; t.join(timeout=2.0)
  assert sock.exists() and sock.read_text() == "keep"
  sock.unlink()
  sock.symlink_to(tmp_path / "dangling-target")
  rdy2 = threading.Event(); stop2 = [0.0]
  t2 = threading.Thread(target=hook_daemon.serve, args=(sock,), kwargs={"clock": lambda: stop2[0], "ready_event": rdy2}, daemon=True)
  t2.start(); assert rdy2.wait(2.0)
  assert not sock.is_symlink() and stat.S_IMODE(sock.stat().st_mode) == 0o600
  stop2[0] = 400.0; t2.join(timeout=2.0)
  assert not os.path.lexists(sock)
def test_socket_path_0700_and_short_write(tmp_path:Path,monkeypatch)->None:
 import pytest,stat,tempfile;from hooks import hook_daemon as hd
 if os.name=="posix" and hasattr(os,"getuid"):
  monkeypatch.delenv("XDG_RUNTIME_DIR",raising=False);monkeypatch.setattr(tempfile,"tempdir",str(tmp_path))
  ud=tmp_path/f"ce-uid-{os.getuid()}";assert hd.socket_path("s1").parent==ud and stat.S_IMODE(ud.lstat().st_mode)==0o700
  monkeypatch.setenv("XDG_RUNTIME_DIR","   ");assert hd.socket_path("s1").parent==ud and hd.endpoint_path("s1").parent==ud
  bt,rd=tmp_path/"sym",tmp_path/"r";bt.mkdir();rd.mkdir();(bt/f"ce-uid-{os.getuid()}").symlink_to(rd);monkeypatch.setattr(tempfile,"tempdir",str(bt))
  with pytest.raises(PermissionError):hd.socket_path("s1")
 ep,calls,rw=tmp_path/"ep.json",[0],os.write
 monkeypatch.setattr(os,"write",lambda fd,d:(calls.__setitem__(0,calls[0]+1),rw(fd,bytes(d)[:5]))[1])
 hd._write_endpoint(ep,port=1234,token="t",pid=os.getpid())
 assert calls[0]>1 and hd._read_endpoint(ep)["port"]==1234
 assert not list(tmp_path.glob("ep.json.*.tmp"))
 monkeypatch.setattr(os,"write",lambda fd,d:(_ for _ in ()).throw(OSError("full")))
 with pytest.raises(OSError):hd._write_endpoint(tmp_path/"e2.json",port=1,token="t",pid=os.getpid())
 assert not list(tmp_path.glob("e2.json.*.tmp"))
