#!/usr/bin/env python3
"""Regression tests for hardware-adaptive local-runtimes budgeting, 5-point wire gate, and GPU restore."""
from __future__ import annotations
import http.server
import json
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
_ROOT = Path(__file__).resolve().parents[2]
_HARNESS = _ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
  sys.path.insert(0, str(_HARNESS))
if str(_ROOT) not in sys.path:
  sys.path.insert(0, str(_ROOT))
from runtime.repo_layout import ensure_import_path, skills_root  # noqa: E402
ensure_import_path(_ROOT)
_LR = skills_root(_ROOT) / "local-runtimes" / "scripts"
for _p in (str(_LR), str(_LR / "local-openai-compat")):
  if _p not in sys.path:
    sys.path.insert(0, _p)
import budget, gpu_session_guard, verify  # noqa: E402
class _WireMockHandler(http.server.BaseHTTPRequestHandler):
  pass_counter = 0
  sse_ok = True
  def do_GET(self) -> None:  # noqa: N802
    body = {"status": "ok"} if self.path == "/health" else {"data": [{"id": "local-coder"}]}
    self.send_response(200)
    self.send_header("Content-Type", "application/json")
    self.end_headers()
    self.wfile.write(json.dumps(body).encode())
  def do_POST(self) -> None:  # noqa: N802
    raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
    payload = json.loads(raw.decode() if raw else "{}")
    if payload.get("stream"):
      self.send_response(200)
      self.send_header("Content-Type", "text/event-stream")
      self.end_headers()
      delta = (
        {"tool_calls": [{"index": 0, "id": "c1", "type": "function", "function": {"name": "smoke_echo", "arguments": '{"ok":true}'}}]}
        if _WireMockHandler.sse_ok else {"content": "text"}
      )
      self.wfile.write(f"data: {json.dumps({'choices': [{'delta': delta}]})}\n\ndata: [DONE]\n\n".encode())
      return
    if isinstance(payload.get("response_format"), dict):
      body = {"choices": [{"message": {"role": "assistant", "content": json.dumps({"ready": True})}}]}
    else:
      msgs = payload.get("messages") or []
      first = str((msgs[0] if msgs else {}).get("content", ""))
      if "Fibonacci" in first:
        _WireMockHandler.pass_counter += 1
        tps = 15.0 if _WireMockHandler.pass_counter == 1 else (28.5 if _WireMockHandler.pass_counter == 2 else 28.1)
        body = {
          "choices": [{"message": {"role": "assistant", "content": "def fib(n): return n"}}],
          "usage": {"prompt_tokens": 30, "completion_tokens": 48},
          "timings": {"prompt_per_second": 51.0, "predicted_per_second": tps, "draft_n": 90, "draft_n_accepted": 73},
        }
      elif any(isinstance(m, dict) and m.get("role") == "tool" for m in msgs):
        body = {"choices": [{"message": {"role": "assistant", "content": "done"}}], "timings": {"cache_n": 42}}
      else:
        body = {"choices": [{"message": {"role": "assistant", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "smoke_echo", "arguments": '{"ok":true}'}}]}}]}
    self.send_response(200)
    self.send_header("Content-Type", "application/json")
    self.end_headers()
    self.wfile.write(json.dumps(body).encode())
  def log_message(self, *_a):
    pass
class _ThreadedServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
  daemon_threads = True
  allow_reuse_address = True
class LocalRuntimesHardwareTuningTests(unittest.TestCase):
  def test_hybrid_kv_and_6gb_vram_tuning_plan(self) -> None:
    hw = {"total_ram_bytes": 24 * 1024**3, "usable_ram_bytes": int(22.8 * 1024**3), "vram_bytes": 6 * 1024**3, "free_disk_bytes": 68 * 1024**3, "logical_cpus": 16, "physical_cores": 8, "dimms": [{"size_bytes": 16 * 1024**3}, {"size_bytes": 8 * 1024**3}]}
    res = budget.analyze_memory_budget(hw, context=65536)
    self.assertEqual(res["budget"]["kv_cache_mib"], 680.0)
    plan = res["recommended"]["tuning_plan"]
    self.assertEqual(plan["decode_threads_t"], 8)
    self.assertEqual(plan["ubatch_ub"], 1024)
    self.assertEqual(plan["n_cpu_moe"], 38)
    self.assertNotIn(".ffn_.*_exps.=CPU", plan["offload_flags"])
    self.assertIn("--spec-draft-n-max 2", plan["speculative_mtp"]["unloaded_flags"])
    for ctx in (2048, 4096, 65536):
      p_ctx = budget.build_tuning_plan({"architecture": "moe", "moe_layers": 40}, quant="iq3_xxs", kv_mib=100.0, vram_mib=6144.0, hardware=hw, context=ctx)
      self.assertLessEqual(p_ctx["client_limits"]["client_context_limit"], ctx - p_ctx["client_limits"]["max_output_tokens"])
    dense = [r for r in res["recommendations"] if r["architecture"] == "dense"][0]
    self.assertEqual(dense["offload_strategy"], dense["tuning_plan"]["offload_flags"])
  def test_warmup_slot0_ipv6_and_invalid_port(self) -> None:
    self.assertFalse(gpu_session_guard._warmup_slot0("http://[::1]:bad/health", "m"))
    captured: list[str] = []
    class _Resp:
      status = 200
      def __enter__(self): return self
      def __exit__(self, *a): return False
    class _Opener:
      def open(self, req, timeout=15.0):
        captured.append(req.full_url)
        return _Resp()
    with mock.patch.object(gpu_session_guard.urllib.request, "build_opener", return_value=_Opener()):
      self.assertTrue(gpu_session_guard._warmup_slot0("http://[::1]:8080/health", "m"))
    self.assertEqual(captured, ["http://[::1]:8080/v1/chat/completions"])
  def test_verify_main_reports_wire_gate_fail(self) -> None:
    import contextlib, io
    with tempfile.TemporaryDirectory() as tmp:
      rpath = Path(tmp) / "r.json"
      fake = {"benchmark": {"status": "PASS"}, "tool_call": {"ok": True}, "wire_gate": {"ok": False}, "probe_ok": True}
      out = io.StringIO()
      with mock.patch.object(verify, "run_verify", return_value=fake), contextlib.redirect_stdout(out):
        rc = verify.main(["--receipt", str(rpath)])
      self.assertEqual(rc, 1)
      self.assertIn("wire_gate_fail", out.getvalue())
  def test_five_point_wire_gate_and_warm_three_pass_mean(self) -> None:
    _WireMockHandler.pass_counter = 0
    _WireMockHandler.sse_ok = True
    srv = _ThreadedServer(("127.0.0.1", 0), _WireMockHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    try:
      with tempfile.TemporaryDirectory() as tmp:
        rec = verify.run_verify(base, "local-coder", receipt_path=Path(tmp) / "r.json", passes=3, full_wire_gate=True)
        self.assertEqual(rec["status"], "PASS")
        self.assertEqual(rec["wire_gate"]["passed"], 5)
        self.assertAlmostEqual(rec["gen_tps"], 28.3, places=2)
        self.assertAlmostEqual(rec["benchmark"]["draft_acceptance_pct"], 81.11, places=2)
    finally:
      srv.shutdown()
      srv.server_close()
  def test_gpu_guard_linux_reset_failed_retry_and_slot0_warmup(self) -> None:
    srv = _ThreadedServer(("127.0.0.1", 0), _WireMockHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    hurl = f"http://127.0.0.1:{srv.server_port}/health"
    try:
      with tempfile.TemporaryDirectory() as tmp:
        calls: list[tuple[str, str]] = []
        reset_done = {"ok": False}
        def runner(act: str, name: str) -> int:
          calls.append((act, name))
          if act == "reset-failed":
            reset_done["ok"] = True
            return 0
          return 1 if (act == "start" and not reset_done["ok"]) else 0
        with mock.patch.object(gpu_session_guard.sys, "platform", "linux"):
          out = gpu_session_guard.run_guarded_session(["true"], lease_path=Path(tmp) / "lease.json", service_name="local-llm.service", health_url=hurl, warmup_model="local-coder", service_runner=runner, telemetry_probe=lambda: {"vram_free_mib": 4096.0, "temp_c": 51.0}, workload_runner=lambda _c: 0)
        self.assertTrue(out["health_ok"])
        self.assertTrue(out["warmed_slot0"])
        self.assertIn(("reset-failed", "local-llm.service"), calls)
    finally:
      srv.shutdown()
      srv.server_close()
if __name__ == "__main__":
  unittest.main()
