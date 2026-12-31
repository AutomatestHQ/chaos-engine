"""Real loopback HTTP & missing-binary E2E tests for ecosystem doctor (#1459)."""
from __future__ import annotations
import http.server
import json
import os
import stat
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO))  # noqa: E402
from tests.support import ROOT, _TD, _wt  # noqa: E402
from scripts.ci import env_doctor as mod  # noqa: E402

TOOL = ROOT / "harness" / "tool.py"
ENGINE_VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
ENGINE_DATE = mod.parse_calver(ENGINE_VERSION)[1]

_PEM_HDR = "-----BEGIN PRIVATE " + "KEY-----"
_PEM_FTR = "-----END PRIVATE " + "KEY-----"
_REDACT_FIXTURES = (
 "ghp_" + "SECRET12345678901234567890",
 "sk-" + "supersecretkey1234567890",
 ".".join(("eyJhbGciOiJIUzI1NiJ9", "eyJzdWIiOiJ1c2VyIn0", "sig1234567890")),
 "ops@secret-client.example",
 "my-secret-value-999",
 "ghp_" + "ENVSECRET98765432109876543210",
 "env-top-secret-42",
 "AcmeCorpSecret",
 "00008110-001234567890001E",
 "192.168.55.99",
)

def _start_fixture_server():
 state = {"slow_event": threading.Event()}
 class _Handler(http.server.BaseHTTPRequestHandler):
  def log_message(self, _fmt, *_args): return None
  def do_GET(self):
   routes = {
    "/control/healthz": (200, {"status": "ok", "healthy": True, "version": f"4.{ENGINE_DATE}.2", "token": _REDACT_FIXTURES[0], "email": _REDACT_FIXTURES[3], "api_key": _REDACT_FIXTURES[1]}),
    "/control/drift": (200, {"status": "ok", "healthy": True, "version": "4.20261229.1"}),
    "/terminal/health": (200, {"status": "ok", "healthy": True, "version": f"3.{ENGINE_DATE}.5", "authorization": f"Bearer {_REDACT_FIXTURES[2]}"}),
    "/shaft/health": (200, {"status": "healthy", "version": f"10.4.{ENGINE_DATE}", "private_key": f"{_PEM_HDR}abc{_PEM_FTR}"}),
    "/api/v1/health": (200, {"status": "ok", "version": f"1.{ENGINE_DATE}.4", "license_mode": "ENTERPRISE", "active_policy_version": 7, "secret": _REDACT_FIXTURES[4]}),
    "/unhealthy": (503, {"status": "unhealthy", "healthy": False, "token": _REDACT_FIXTURES[0]}),
    "/empty-dict": (200, {}),
    "/list-json": (200, [1, 2, 3]),
   }
   if self.path == "/redirect":
    self.send_response(302); self.send_header("Location", "http://169.254.169.254/latest/meta-data/"); self.end_headers(); return
   if self.path == "/slow":
    state["slow_event"].wait(3.5)
    body = json.dumps({"status": "ok"}).encode("utf-8")
    try:
     self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    except (BrokenPipeError, ConnectionResetError, OSError):
     return
    return
   if self.path in routes:
    code, payload = routes[self.path]
    body = json.dumps(payload).encode("utf-8")
    self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    return
   self.send_response(404); self.end_headers()
 srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
 t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
 return srv, srv.server_address[1], state

def _write_exec(path: Path, body: str) -> None:
 _wt(path, body)
 if os.name != "nt":
  path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

def _clean_env(path_dir: str, extra: dict[str, str] | None = None) -> dict[str, str]:
 env = {k: v for k, v in os.environ.items() if k in {"HOME", "USERPROFILE", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "PATHEXT", "LANG", "LC_ALL"}}
 env["PATH"] = path_dir
 if extra: env.update(extra)
 return env

def _run_tool(args: list[str], *, env: dict[str, str], timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
 return subprocess.run([sys.executable, str(TOOL), *args], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)

class EcosystemDoctorE2ETest(unittest.TestCase):
 @classmethod
 def setUpClass(cls) -> None:
  cls.srv, cls.port, cls.srv_state = _start_fixture_server()
  cls.base = f"http://127.0.0.1:{cls.port}"

 @classmethod
 def tearDownClass(cls) -> None:
  cls.srv_state["slow_event"].set()
  cls.srv.shutdown(); cls.srv.server_close()

 def test_real_loopback_fixtures_aligned_and_zero_secret_leakage(self) -> None:
  with _TD() as td:
   bdir = Path(td) / "bin"; bdir.mkdir()
   if os.name == "nt":
    _wt(bdir / "xtool.cmd", f"@echo off\r\nif \"%1\"==\"--version\" echo xtool 1.27.0 ({_REDACT_FIXTURES[3]})\r\nif \"%1\"==\"auth\" echo Logged in: {_REDACT_FIXTURES[3]} {_REDACT_FIXTURES[0]}\r\nif \"%1\"==\"devices\" echo {_REDACT_FIXTURES[8]} MyPhone\r\n")
    _wt(bdir / "zip.cmd", "@echo off\r\n"); _wt(bdir / "unzip.cmd", "@echo off\r\n")
   else:
    _write_exec(bdir / "xtool", f"#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'xtool 1.27.0 ({_REDACT_FIXTURES[3]})'; exit 0; fi\nif [ \"$1\" = \"auth\" ]; then echo 'Logged in: {_REDACT_FIXTURES[3]} {_REDACT_FIXTURES[0]}'; exit 0; fi\necho '{_REDACT_FIXTURES[8]} MyPhone'\n")
    _write_exec(bdir / "zip", "#!/bin/sh\nexit 0\n"); _write_exec(bdir / "unzip", "#!/bin/sh\nexit 0\n"); _write_exec(bdir / "usbmuxd", "#!/bin/sh\nexit 0\n")
   env = _clean_env(str(bdir), {"GITHUB_TOKEN": _REDACT_FIXTURES[5], "CHAOSHUB_SECRET": _REDACT_FIXTURES[6], "CHAOS_ENGINE_CLIENT_NAME_DENYLIST": _REDACT_FIXTURES[7], "USBMUXD_SOCKET_ADDRESS": f"{_REDACT_FIXTURES[9]}:27015"})
   args = ["doctor", "--ecosystem", "--strict", "--json", "--chaos-control-url", f"{self.base}/control/health", "--chaos-terminal-url", f"{self.base}/terminal/health", "--shaft-mcp-url", f"{self.base}/shaft/health", "--chaos-hub-url", self.base, "--timeout", "2.0"]
   proc = _run_tool(args, env=env)
   self.assertEqual(0, proc.returncode, proc.stderr + proc.stdout)
   combined = proc.stdout + proc.stderr
   for sec in _REDACT_FIXTURES:
    self.assertNotIn(sec, combined, sec)
   self.assertNotIn("PRIVATE KEY", combined)
   doc = json.loads(proc.stdout)
   self.assertEqual(1, doc["schemaVersion"])
   self.assertEqual("ecosystem-doctor", doc["kind"])
   self.assertEqual("Chaos Engine", doc["product"])
   self.assertEqual("strict", doc["mode"])
   self.assertEqual("healthy", doc["status"])
   self.assertEqual("aligned", doc["calverParity"]["status"])
   self.assertEqual(4, doc["calverParity"]["checkedCount"])
   self.assertEqual(4, doc["calverParity"]["alignedCount"])
   self.assertEqual(0, doc["calverParity"]["driftCount"])
   self.assertEqual("automatest-only", doc["workspaceExclusion"]["policy"])
   self.assertEqual(0, doc["workspaceExclusion"]["nonAutomatestWorkspacesScanned"])
   by_id = {p["id"]: p for p in doc["products"]}
   self.assertEqual(["Chaos Engine", "Chaos Control", "Chaos Terminal", "SHAFT Engine", "xtool", "Chaos Hub"], [p["product"] for p in doc["products"]])
   for pid in ("chaos-engine", "chaos-control", "chaos-terminal", "shaft-engine", "xtool", "chaos-hub"):
    self.assertEqual("ready", by_id[pid]["state"], by_id[pid])
   self.assertIn("authenticated=true", by_id["xtool"]["evidence"])
   self.assertIn("license_mode=ENTERPRISE", by_id["chaos-hub"]["evidence"])
   self.assertIn("policy_v=7", by_id["chaos-hub"]["evidence"])
   t_proc = _run_tool(["doctor", "--ecosystem", "--text", "--chaos-control-url", f"{self.base}/control/healthz", "--chaos-terminal-url", f"{self.base}/terminal/health", "--shaft-mcp-url", f"{self.base}/shaft/health", "--chaos-hub-url", self.base, "--timeout", "2.0"], env=env)
   self.assertEqual(0, t_proc.returncode, t_proc.stderr)
   for title in ("Chaos Engine", "Chaos Control", "Chaos Terminal", "SHAFT Engine", "xtool", "Chaos Hub", "CalVer Parity: aligned", "automatest-only"):
    self.assertIn(title, t_proc.stdout)
   for sec in _REDACT_FIXTURES:
    self.assertNotIn(sec, t_proc.stdout + t_proc.stderr)

 def test_calver_drift_and_strict_parity_exit_code(self) -> None:
  with _TD() as td:
   env = _clean_env(td)
   p0 = _run_tool(["doctor", "--ecosystem", "--json", "--chaos-control-url", f"{self.base}/control/drift", "--timeout", "2.0"], env=env)
   self.assertEqual(0, p0.returncode, p0.stderr)
   doc = json.loads(p0.stdout)
   self.assertEqual("drift", doc["calverParity"]["status"])
   self.assertEqual(1, doc["calverParity"]["driftCount"])
   self.assertIn(f"Chaos Control (20261229 vs {ENGINE_DATE})", doc["calverParity"]["drifted"])
   p1 = _run_tool(["doctor", "--strict-parity", "--json", "--chaos-control-url", f"{self.base}/control/drift", "--timeout", "2.0"], env=env)
   self.assertEqual(1, p1.returncode, p1.stderr)
   hp = _run_tool(["doctor", "--ecosystem", "--help"], env=env)
   self.assertEqual(0, hp.returncode, hp.stderr)
   self.assertIn("--ecosystem", hp.stdout)
   bp = _run_tool(["doctor", "--ecosystem", "--bogus-flag", "--json"], env=env)
   self.assertEqual(2, bp.returncode, bp.stderr)

 def test_missing_binary_environment_report_vs_strict_and_env_doctor(self) -> None:
  with _TD() as td:
   env = _clean_env(td)
   for cmd in (["doctor", "--ecosystem", "--json"], ["env-doctor", "--ecosystem", "--json"]):
    proc = _run_tool(cmd, env=env)
    self.assertEqual(0, proc.returncode, proc.stderr)
    doc = json.loads(proc.stdout)
    by_id = {p["id"]: p for p in doc["products"]}
    self.assertEqual("ready", by_id["chaos-engine"]["state"])
    for absent_id in ("chaos-control", "chaos-terminal", "shaft-engine", "xtool"):
     self.assertEqual("absent", by_id[absent_id]["state"], absent_id)
    self.assertEqual("skipped", by_id["chaos-hub"]["state"])
   strict_proc = _run_tool(["doctor", "--ecosystem", "--strict", "--json"], env=env)
   self.assertEqual(1, strict_proc.returncode)
   strict_env = _run_tool(["env-doctor", "--strict", "ecosystem", "--json"], env=env)
   self.assertEqual(1, strict_env.returncode)

 def test_bounded_timeout_and_fail_closed_validation_ce_cmd_bound_001(self) -> None:
  with _TD() as td:
   env = _clean_env(td)
   t0 = time.monotonic()
   proc = _run_tool(["doctor", "--ecosystem", "--json", "--chaos-control-url", f"{self.base}/slow", "--timeout", "0.3"], env=env, timeout=10.0)
   elapsed = time.monotonic() - t0
   self.assertEqual(0, proc.returncode, proc.stderr)
   self.assertLess(elapsed, 2.8, f"timeout probe hung: {elapsed:.2f}s")
   by_id = {p["id"]: p for p in json.loads(proc.stdout)["products"]}
   self.assertEqual("unready", by_id["chaos-control"]["state"])
   self.assertIn("timeout after 0.3s", by_id["chaos-control"]["evidence"])
   uproc = _run_tool(["doctor", "--ecosystem", "--json", "--chaos-control-url", f"{self.base}/unhealthy", "--timeout", "1.0"], env=env)
   self.assertEqual(0, uproc.returncode)
   self.assertEqual("unready", {p["id"]: p for p in json.loads(uproc.stdout)["products"]}["chaos-control"]["state"])
   self.assertNotIn(_REDACT_FIXTURES[0], uproc.stdout + uproc.stderr)
   rproc = _run_tool(["doctor", "--ecosystem", "--json", "--chaos-control-url", f"{self.base}/redirect", "--chaos-terminal-url", f"{self.base}/empty-dict", "--shaft-mcp-url", f"{self.base}/list-json", "--timeout", "1.0"], env=_clean_env(td, {"HTTP_PROXY": "http://127.0.0.1:1"}))
   self.assertEqual(0, rproc.returncode, rproc.stderr)
   rby = {p["id"]: p for p in json.loads(rproc.stdout)["products"]}
   self.assertEqual("unready", rby["chaos-control"]["state"])
   self.assertIn("http=302", rby["chaos-control"]["evidence"])
   self.assertEqual("unready", rby["chaos-terminal"]["state"])
   self.assertEqual("unready", rby["shaft-engine"]["state"])
   for bad_args in (
    ["doctor", "--ecosystem", "--timeout", "0.05", "--json"],
    ["doctor", "--ecosystem", "--timeout", "60", "--json"],
    ["doctor", "--ecosystem", "--timeout", "nan", "--json"],
    ["doctor", "--ecosystem", "--timeout", "abc", "--json"],
    ["doctor", "--ecosystem", "--json", "--text"],
    ["doctor", "--ecosystem", "--chaos-control-url", "http://10.1.2.3:8080/health", "--json"],
    ["doctor", "--ecosystem", "--chaos-hub-url", "http://user:topsecret99@127.0.0.1:8080/api/v1/health", "--json"],
   ):
    bp = _run_tool(bad_args, env=env)
    self.assertEqual(2, bp.returncode, (bad_args, bp.stdout, bp.stderr))
    self.assertNotIn("topsecret99", bp.stdout + bp.stderr)

 def test_non_automatest_client_workspace_exclusion(self) -> None:
  with _TD() as td:
   client_dir = Path(td) / "client-zenith-private-99"
   (client_dir / ".git").mkdir(parents=True)
   _wt(client_dir / ".git" / "config", '[remote "origin"]\n\turl = https://github.com/zenith-corp/client-zenith-private-99.git\n')
   _wt(client_dir / "VERSION", "9.20200101.0\n")
   env = _clean_env(td)
   proc = _run_tool(["doctor", "--ecosystem", "--project", str(client_dir), "--json"], env=env)
   self.assertEqual(0, proc.returncode, proc.stderr)
   doc = json.loads(proc.stdout)
   ws = doc["workspaceExclusion"]
   self.assertEqual("automatest-only", ws["policy"])
   self.assertEqual(0, ws["nonAutomatestWorkspacesScanned"])
   self.assertFalse(ws["currentWorkspaceAllowed"])
   self.assertEqual("non-automatest-remote", ws["excludedReason"])
   by_id = {p["id"]: p for p in doc["products"]}
   self.assertEqual(ENGINE_VERSION, by_id["chaos-engine"]["version"])
   self.assertNotIn("client-zenith-private-99", proc.stdout + proc.stderr)
   self.assertNotIn("zenith-corp", proc.stdout + proc.stderr)
   deny_dir = Path(td) / "zenith-sandbox"
   deny_dir.mkdir()
   dproc = _run_tool(["doctor", "--ecosystem", "--project", str(deny_dir), "--json"], env=_clean_env(td, {"CHAOS_ENGINE_CLIENT_NAME_DENYLIST": "zenith"}))
   self.assertEqual(0, dproc.returncode)
   dws = json.loads(dproc.stdout)["workspaceExclusion"]
   self.assertFalse(dws["currentWorkspaceAllowed"])
   self.assertEqual("client-denylist", dws["excludedReason"])
   self.assertNotIn("zenith", dproc.stdout + dproc.stderr)
   evil_dir = Path(td) / "spoofed-host-repo"
   (evil_dir / ".git").mkdir(parents=True)
   _wt(evil_dir / ".git" / "config", '[remote "origin"]\n\turl = https://evil.com/github.com/automatesthq/fake.git\n')
   eproc = _run_tool(["doctor", "--ecosystem", "--project", str(evil_dir), "--json"], env=env)
   self.assertEqual(0, eproc.returncode)
   self.assertFalse(json.loads(eproc.stdout)["workspaceExclusion"]["currentWorkspaceAllowed"])
   self.assertNotIn("spoofed-host-repo", eproc.stdout + eproc.stderr)
   ssh_dir = Path(td) / "ce-ssh-port"
   (ssh_dir / ".git").mkdir(parents=True)
   _wt(ssh_dir / ".git" / "config", '[remote "origin"]\n\turl = ssh://git@github.com:22/AutomatestHQ/chaos-engine.git\n')
   self.assertTrue(mod.check_workspace_exclusion(ssh_dir)[0]["currentWorkspaceAllowed"])
   red = mod.redact_ecosystem_text(f"{_PEM_HDR}\nMIIEvTRUNCATED\nCookie: a=1; b=2\n\"api_key\": \"shortsec\"\nC:/Users/alice/app 169.254.169.254 fe80::1")
   for leak in ("MIIEvTRUNCATED", "b=2", "shortsec", "alice", "169.254.169.254", "fe80::1"):
    self.assertNotIn(leak, red, leak)

 def test_real_cli_shims_all_ecosystem_binaries(self) -> None:
  with _TD() as td:
   bdir = Path(td) / "bin"; bdir.mkdir()
   if os.name == "nt":
    _wt(bdir / "chaos-control.cmd", f'@echo off\r\necho {{"ok":true,"status":"ok","version":"4.{ENGINE_DATE}.1","token":"{_REDACT_FIXTURES[0]}"}}\r\n')
    _wt(bdir / "chaos-terminal.cmd", f"@echo off\r\necho chaos-terminal 3.{ENGINE_DATE}.2\r\n")
    _wt(bdir / "shaft-mcp.cmd", f"@echo off\r\necho shaft-mcp 10.4.{ENGINE_DATE}\r\n")
    _wt(bdir / "mit-client.cmd", f"@echo off\r\necho mit-client 1.{ENGINE_DATE}.3\r\n")
   else:
    _write_exec(bdir / "chaos-control", f"#!/bin/sh\necho '[warn] stderr noise' >&2\necho '{{\"ok\":true,\"status\":\"ok\",\"version\":\"4.{ENGINE_DATE}.1\",\"token\":\"{_REDACT_FIXTURES[0]}\"}}'\n")
    _write_exec(bdir / "chaos-terminal", f"#!/bin/sh\necho 'chaos-terminal 3.{ENGINE_DATE}.2'\n")
    _write_exec(bdir / "shaft-mcp", f"#!/bin/sh\necho 'shaft-mcp 10.4.{ENGINE_DATE}'\n")
    _write_exec(bdir / "mit-client", f"#!/bin/sh\necho 'mit-client 1.{ENGINE_DATE}.3'\n")
   proc = _run_tool(["doctor", "--ecosystem", "--json", "--timeout", "2.0"], env=_clean_env(str(bdir)))
   self.assertEqual(0, proc.returncode, proc.stderr)
   self.assertNotIn(_REDACT_FIXTURES[0], proc.stdout + proc.stderr)
   doc = json.loads(proc.stdout)
   by_id = {p["id"]: p for p in doc["products"]}
   for pid in ("chaos-control", "chaos-terminal", "shaft-engine", "chaos-hub"):
    self.assertEqual("ready", by_id[pid]["state"], by_id[pid])
    self.assertEqual("cli", by_id[pid]["source"], by_id[pid])
    self.assertEqual("aligned", by_id[pid]["calverParity"], by_id[pid])

 def test_plain_tool_doctor_json_attaches_advisory_ecosystem_component(self) -> None:
  with _TD() as td:
   proj = Path(td) / "proj"; proj.mkdir()
   env = _clean_env(td, {"HOME": td, "USERPROFILE": td, "GITHUB_TOKEN": _REDACT_FIXTURES[5]})
   proc = _run_tool(["doctor", "--project", str(proj), "--fast", "--json", "--chaos-control-url", f"{self.base}/control/healthz", "--chaos-hub-url", self.base, "--timeout", "2.0"], env=env, timeout=45.0)
   self.assertIn(proc.returncode, (0, 1), proc.stderr)
   doc = json.loads(proc.stdout)
   eco = doc["components"]["ecosystem"]
   self.assertEqual("advisory", eco["taskImpact"])
   self.assertEqual("Chaos Engine", eco["product"])
   self.assertEqual("automatest-only", eco["workspaceExclusion"]["policy"])
   by_id = {p["id"]: p for p in eco["products"]}
   self.assertEqual("ready", by_id["chaos-control"]["state"])
   self.assertEqual("ready", by_id["chaos-hub"]["state"])
   for sec in _REDACT_FIXTURES:
    self.assertNotIn(sec, proc.stdout + proc.stderr)

 def test_caliber_title_case_registry_and_readonly_allowlist(self) -> None:
  for key, title in (
   ("chaos-engine", "Chaos Engine"),
   ("chaos-control", "Chaos Control"),
   ("chaos-terminal", "Chaos Terminal"),
   ("chaos-vr", "Chaos VR"),
   ("chaos-cut", "Chaos Cut"),
   ("chaos-hub", "Chaos Hub"),
   ("shaft-engine", "SHAFT Engine"),
  ):
   self.assertEqual(title, mod.ECOSYSTEM_PRODUCT_NAMES[key])
  for ok_cmd in (["chaos-control", "doctor", "--skip-systemd", "--json"], ["chaos-terminal", "--version"], ["shaft-mcp", "--version"], ["shaft-cli", "--version"], ["mit-client", "--version"]):
   self.assertTrue(mod.command_allowed(ok_cmd), ok_cmd)
  for bad_cmd in (["chaos-control", "dispatch", "x"], ["chaos-control", "seal-task"], ["chaos-terminal", "start"], ["mit-client", "login"], ["shaft-cli", "run"]):
   self.assertFalse(mod.command_allowed(bad_cmd), bad_cmd)

if __name__ == "__main__":
 unittest.main()
