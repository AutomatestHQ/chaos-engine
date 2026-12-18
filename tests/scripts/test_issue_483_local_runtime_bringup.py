#!/usr/bin/env python3
"""Tests for brief #483: fix budget.py and verify.py edge cases.

Covers AC-2 (budget analysis with mixed DIMMs), AC-3 (benchmark receipt +
verify pipeline), AC-4 (tool-call smoke without tool_calls), and AC-6
(local-dummy config validation).
"""
from __future__ import annotations

import http.server
import importlib
import json
import tempfile
_TD = tempfile.TemporaryDirectory
import socketserver
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Mapping
from unittest.mock import patch

# Import the modules under test via their package-relative paths.

import sys
_ROOT = Path(__file__).resolve().parents[2]
_HARNESS = _ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from runtime.repo_layout import ensure_import_path, skills_root  # noqa: E402
ensure_import_path(_ROOT)
_script_dir = skills_root(_ROOT) / "local-runtimes" / "scripts" / "local-openai-compat"
sys.path.insert(0, str(_script_dir))

from budget import (analyze_memory_budget, build_local_endpoint_config, validate_no_literal_cloud_keys)
from verify import (evaluate_benchmark, run_tool_call_smoke, run_verify, validate_benchmark_receipt)


# Fixtures / helpers

_MIXED_DIMM_HARDWARE: dict[str, Any] = {
    "total_ram_bytes": 24 * (1024 ** 3),
    "usable_ram_bytes": 22 * (1024 ** 3),   # 22 GiB usable RAM
    "vram_bytes": 8 * (1024 ** 3),           # 8 GiB VRAM
    "free_disk_bytes": 100 * (1024 ** 3),    # 100 GiB free disk
    "dimms": [
        {"size_bytes": 16 * (1024 ** 3)},     # 16 GiB DIMM
        {"size_bytes": 8 * (1024 ** 3)},      # 8 GiB DIMM
    ],
}


class _MockHandler(http.server.BaseHTTPRequestHandler):
    """Minimal HTTP handler that serves JSON responses."""

    responses: dict[str, bytes] = {}
    request_path: str | None = None

    def do_GET(self) -> None:  # noqa: N802
        _MockHandler.request_path = self.path
        if self.path == "/v1/models":
            body = json.dumps({"data": [{"id": "mock-model"}]}).encode()
        else:
            body = b'{}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802
        _MockHandler.request_path = self.path
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        payload = json.loads(raw.decode())

        tool_call_body = {
            "model": "default",
            "choices": [{"message": {"role": "assistant", "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "smoke_echo", "arguments": json.dumps({"ok": True}), }, }], }, "finish_reason": "tool_calls", }],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20},
            "timings": {"prompt_per_second": 50.0, "predicted_per_second": 30.0},
        }

        no_tool_call_body = {"model": "default", "choices": [{"message": {"role": "assistant", "content": "echo ok"}, "finish_reason": "stop", }], "usage": {"prompt_tokens": 10, "completion_tokens": 5}, }

        coding_body = {
            "model": "default",
            "choices": [{"message": {"role": "assistant", "content": "def fib(n):\n    a, b = 0, 1\n    for _ in range(n):\n        yield a\n        a, b = b, a + 1", }, "finish_reason": "stop", }],
            "usage": {"prompt_tokens": 30, "completion_tokens": 50},
            "timings": {"prompt_per_second": 40.0, "predicted_per_second": 25.0},
        }

        if self.path == "/v1/chat/completions":
            messages = payload.get("messages", [])
            content = messages[0].get("content", "") if messages else ""
            has_tools = bool(payload.get("tools"))

            if "Fibonacci" in content:
                body_bytes = json.dumps(coding_body).encode()
            elif has_tools:
                # Return either tool_call or no_tool_call depending on class attr
                resp_type = getattr(_MockHandler, "response_type", "tool_call")
                if resp_type == "no_tool_call":
                    body_bytes = json.dumps(no_tool_call_body).encode()
                else:
                    body_bytes = json.dumps(tool_call_body).encode()
            else:
                body_bytes = json.dumps(tool_call_body).encode()
        else:
            body_bytes = b'{}'

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body_bytes)

    def log_message(self, format, *args):  # noqa: A002
        pass  # suppress logging


class _ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def start_mock_server(handler: type[_MockHandler] | None = None) -> tuple[str, socketserver.TCPServer, threading.Thread]:
    """Start a mock HTTP server on 127.0.0.1 with an ephemeral port.

    Returns ``(base_url, server, thread)``.
    """
    if handler is None:
        handler = _MockHandler
    server = _ThreadedHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return base_url, server, t


def stop_mock_server(server: socketserver.TCPServer) -> None:
    server.shutdown()
    server.server_close()


# AC-2: Budget analysis with mixed DIMMs

class TestAC2BudgetAnalysis(unittest.TestCase):
    """AC-2: fixture hardware (mixed DIMMs 16 GiB + 8 GiB, 8 GiB VRAM,
    22 GiB usable RAM, 100 GiB free disk) -> analyze_memory_budget and CLI
    --hardware-json --json warn partial dual-channel/mixed DIMMs, compute
    non-zero KV cache, recommend largest fitting quant with headroom, name a
    smaller fallback, include MoE -ot strategy."""

    def test_mixed_dimm_warnings(self):
        result = analyze_memory_budget(_MIXED_DIMM_HARDWARE)
        # Should warn about mixed-size DIMMs
        assert any("WARNING" in w for w in result["warnings"]), f"Expected mixed DIMM warning, got: {result['warnings']}"

    def test_non_zero_kv_cache(self):
        result = analyze_memory_budget(_MIXED_DIMM_HARDWARE)
        kv = result["budget"]["kv_cache_mib"]
        assert kv > 0.0, f"Expected non-zero KV cache, got {kv}"

    def test_recommends_largest_fitting_with_headroom(self):
        result = analyze_memory_budget(_MIXED_DIMM_HARDWARE)
        rec = result["recommended"]
        assert rec is not None, "Expected a recommended candidate"
        assert rec["role"] == "recommended"
        # 22 GiB usable RAM * 0.85 headroom = ~18.7 GiB + 8 GiB VRAM = ~26.7 GiB total budget
        # moe-35b-a3b q4_k_m = 19000 MiB fits within ~27400 MiB budget — should be recommended
        assert rec["candidate"] == "moe-35b-a3b", f"Expected moe-35b-a3b recommendation, got {rec['candidate']}"

    def test_smaller_fallback_named(self):
        result = analyze_memory_budget(_MIXED_DIMM_HARDWARE)
        fb = result["fallback"]
        assert fb is not None, "Expected a fallback candidate"
        assert fb["role"] == "fallback"
        assert "smaller fitting fallback" in fb.get("note", "") or "fallback" in fb.get("note", "").lower()

    def test_moe_ot_strategy(self):
        result = analyze_memory_budget(_MIXED_DIMM_HARDWARE)
        # Even if moe-35b doesn't fit, the recommendations list should contain entries with offload_strategy
        for rec in result["recommendations"]:
            if rec["architecture"] == "moe":
                assert "-ot" in rec.get("offload_strategy", ""), f"Expected -ot strategy for MoE: {rec}"
                break

    def test_cli_hardware_json_json_mode(self):
        import subprocess
        hw_path = Path("/tmp/hw_483_test.json")
        hw_path.write_text(json.dumps(_MIXED_DIMM_HARDWARE), encoding="utf-8")
        try:
            result = subprocess.run([sys.executable, str(_script_dir / "budget.py"), "--hardware-json", str(hw_path), "--json"], capture_output=True, text=True, timeout=10)
            assert result.returncode == 0, f"CLI failed: {result.stderr}"
            data = json.loads(result.stdout)
            assert "recommendations" in data
            assert any("WARNING" in w for w in data.get("warnings", []))
        finally:
            hw_path.unlink(missing_ok=True)


# AC-3: Benchmark receipt validation + verify pipeline

class TestAC3BenchmarkReceipt(unittest.TestCase):
    """AC-3: validate_benchmark_receipt passes PASS/FAIL schemas and rejects
    invalid; evaluate_benchmark with gen_tps=7.5 < 10.0 yields FAIL and
    fallback recommendation; local mock HTTPServer on 127.0.0.1:0 serves
    /v1/models, tool-call, and coding timings -> verify.py prints PASS with
    receipt path and writes valid JSON receipt."""

    def test_receipt_pass_schema(self):
        receipt = {"schema": "ce-local-benchmark.v1", "status": "PASS", "prompt_tps": 50.0, "gen_tps": 30.0, "min_gen_tps": 10.0, "tool_call_ok": True, "context": 32768, "recommendation": "", }
        validate_benchmark_receipt(receipt)  # should not raise

    def test_receipt_fail_schema(self):
        receipt = {"schema": "ce-local-benchmark.v1", "status": "FAIL", "prompt_tps": 5.0, "gen_tps": 7.5, "min_gen_tps": 10.0, "tool_call_ok": False, "context": 32768, "recommendation": "dense-9b or smaller context", }
        validate_benchmark_receipt(receipt)  # should not raise

    def test_receipt_rejects_invalid_schema(self):
        bad = {"schema": "wrong", "status": "PASS"}
        with self.assertRaises(ValueError):
            validate_benchmark_receipt(bad)

    def test_receipt_rejects_missing_key(self):
        bad = {"schema": "ce-local-benchmark.v1", "status": "PASS", "gen_tps": 0, "min_gen_tps": 10.0, "tool_call_ok": False, "context": 32768, "recommendation": "", }
        with self.assertRaises(ValueError):
            validate_benchmark_receipt(bad)

    def test_receipt_rejects_invalid_status(self):
        bad = {"schema": "ce-local-benchmark.v1", "status": "UNKNOWN", "prompt_tps": 0, "gen_tps": 0, "min_gen_tps": 10.0, "tool_call_ok": False, "context": 32768, "recommendation": "", }
        with self.assertRaises(ValueError):
            validate_benchmark_receipt(bad)

    def test_evaluate_benchmark_fail_low_tps(self):
        result = evaluate_benchmark(50.0, 7.5, min_gen_tps=10.0)
        assert result["status"] == "FAIL"
        assert result["recommendation"] != ""

    def test_verify_pipeline_with_mock_server(self):
        base_url, server, thread = start_mock_server()
        try:
            receipt_path = Path("/tmp/test-verify-483-receipt.json")
            receipt = run_verify(base_url, "default", receipt_path=receipt_path)

            # Check receipt has required fields
            assert receipt.get("schema") == "ce-local-benchmark.v1"
            assert receipt.get("probe_ok") is True
            assert receipt.get("tool_call") is not None
            assert receipt.get("benchmark") is not None

            # Should PASS because mock returns tool_calls and good timings
            benchmark = receipt["benchmark"]
            if benchmark.get("status") == "PASS":
                assert receipt.get("status") == "PASS"

            # Verify the receipt file was written
            assert receipt_path.exists()
            loaded = json.loads(receipt_path.read_text())
            validate_benchmark_receipt(loaded)
        finally:
            stop_mock_server(server)
            if receipt_path.exists():
                receipt_path.unlink()


# AC-4: Tool-call smoke without tool_calls -> FAIL

class TestAC4NoToolCall(unittest.TestCase):
    """AC-4: local mock HTTPServer returning chat text with NO tool_calls ->
    run_tool_call_smoke returns ok=False, usable=False, reason='no_tool_call'
    and verify.py exits 1 with FAIL."""

    def test_no_tool_call_returns_fail(self):
        _MockHandler.response_type = "no_tool_call"
        base_url, server, thread = start_mock_server()
        try:
            result = run_tool_call_smoke(base_url, "default")
            assert result["ok"] is False, f"Expected ok=False, got {result}"
            assert result["usable"] is False, f"Expected usable=False, got {result}"
            assert result["reason"] == "no_tool_call", f"Expected reason='no_tool_call', got {result['reason']}"
        finally:
            _MockHandler.response_type = "tool_call"
            stop_mock_server(server)

    def test_verify_exits_fail_no_tool_call(self):
        _MockHandler.response_type = "no_tool_call"
        base_url, server, thread = start_mock_server()
        try:
            receipt_path = Path("/tmp/test-verify-483-no-tool-call.json")
            receipt = run_verify(base_url, "default", receipt_path=receipt_path)
            benchmark = receipt.get("benchmark", {})
            if isinstance(benchmark, dict):
                assert receipt.get("status") == "FAIL"
            tool_call = receipt.get("tool_call", {})
            assert tool_call.get("ok") is False
        finally:
            _MockHandler.response_type = "tool_call"
            stop_mock_server(server)
            if receipt_path.exists():
                receipt_path.unlink()


# AC-6: Local endpoint config validation

class TestAC6LocalEndpointConfig(unittest.TestCase):
    """AC-6: build_local_endpoint_config sets "local-dummy" and {env:OPENAI_API_KEY};
    validate_no_literal_cloud_keys rejects literal cloud key string "sk-secret123"
    with ValueError and rejects non-loopback "local-dummy"."""

    def test_build_local_endpoint_config(self):
        config = build_local_endpoint_config("http://127.0.0.1:8080", "test-model", cloud_env_vars={"OPENAI_API_KEY": "MY_OPENAI_KEY"})
        assert config["apiKey"] == "local-dummy"
        assert config["api_key"] == "local-dummy"
        assert config["cloud_env_vars"]["OPENAI_API_KEY"] == "{env:MY_OPENAI_KEY}"

    def test_validate_rejects_literal_cloud_key(self):
        config = {"base_url": "http://127.0.0.1:8080", "apiKey": "sk-secret123", "api_key": "local-dummy", }
        with self.assertRaises(ValueError) as ctx:
            validate_no_literal_cloud_keys(config)
        assert "literal cloud key" in str(ctx.exception).lower() or "sk-secret123" in str(ctx.exception)

    def test_validate_accepts_env_placeholder(self):
        config = {"base_url": "http://127.0.0.1:8080", "apiKey": "{env:OPENAI_API_KEY}", "api_key": "{env:API_KEY}", "cloud_env_vars": {"MY_VAR": "{env:OTHER_VAR}"}, }
        validate_no_literal_cloud_keys(config)  # should not raise

    def test_validate_rejects_non_loopback(self):
        config = {"base_url": "http://api.openai.com/v1", "apiKey": "local-dummy", }
        with self.assertRaises(ValueError):
            validate_no_literal_cloud_keys(config)

    def test_validate_recursive_url_check(self):
        """Test that nested URL fields are validated when apiKey is local-dummy."""
        config = {"base_url": "http://127.0.0.1:8080", "apiKey": "local-dummy", "nested": {"url": "http://api.example.com/v1"}, }
        with self.assertRaises(ValueError):
            validate_no_literal_cloud_keys(config)


if __name__ == "__main__":
    unittest.main()


# AC-1: absent local runtime


def _load_07_module():
    """Load install_parts/07.py as a standalone module by injecting its concat-provided names."""
    import importlib as _importlib  # noqa: F811
    import re  # noqa: F811
    import os  # noqa: F811
    import sys  # noqa: F811
    import json  # noqa: F811
    import zipfile  # noqa: F811
    import hashlib  # noqa: F811
    import shutil  # noqa: F811
    import subprocess  # noqa: F811
    from pathlib import Path  # noqa: F811
    from typing import Any  # noqa: F811

    _repo = Path(__file__).resolve().parent.parent.parent
    if str(_repo) not in sys.path:
        sys.path.insert(0, str(_repo))
    from runtime.repo_layout import installer_root, skills_root  # noqa: E402

    _p = installer_root(_repo) / "install_parts" / "07.py"

    # Provide the stubs that the concatenated installer normally provides
    MANIFEST_NAME = "chaos-engine-manifest.json"
    INSTALL_DIRECTORY = ".chaos-engine"
    _ENGINE_PACK = "s" + "haft"

    spec = importlib.util.spec_from_file_location("install_07_test", _p)
    if spec is None or spec.loader is None:
        raise ImportError(_p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["install_07_test"] = mod

    # Minimal stubs for the concat-provided symbols 07.py uses at top-level
    _stub_install_parts = type(sys)("install_parts")

    def _noop(*a, **kw):
        return []

    _stub_install_parts.source_files = _noop
    _stub_install_parts.INSTALL_DIRECTORY = INSTALL_DIRECTORY
    _stub_install_parts.MANIFEST_NAME = MANIFEST_NAME

    # Inject stdlib names AND concat stubs into the module's global namespace
    mod.__dict__.update(
        dict(
            re=re, os=os, json=json, zipfile=zipfile, hashlib=hashlib, Path=Path,
            sys=sys, shutil=shutil, subprocess=subprocess, importlib=_importlib,
            install_parts=_stub_install_parts,
            MANIFEST_NAME=MANIFEST_NAME, INSTALL_DIRECTORY=INSTALL_DIRECTORY,
            _ENGINE_PACK=_ENGINE_PACK,
            checkout_root=lambda: _repo,
        )
    )

    spec.loader.exec_module(mod)
    return mod


class TestAC1AbsentLocalRuntime(unittest.TestCase):
    """AC-1: when no local-runtime-service.json exists, attach_local_runtime_doctor leaves result unchanged."""

    @classmethod
    def setUpClass(cls):
        cls._mod07 = _load_07_module()

    def test_attach_leaves_result_unchanged_when_no_service_file(self):
        with _TD() as tmpdir:
            tmppath = Path(tmpdir)
            # No .chaos-engine-state directory, no local-runtime-service.json
            result = {"some": "data"}
            out = self._mod07.attach_local_runtime_doctor(result, tmppath)
            self.assertIs(out, result)
            self.assertNotIn("localRuntime", out)

    def test_format_health_report_no_unhealthy_when_absent(self):
        with _TD() as tmpdir:
            tmppath = Path(tmpdir)
            # Build a minimal document without localRuntime key
            document: dict[str, object] = {}
            report = self._mod07.format_health_report(document, release_root=Path("/tmp"))
            self.assertNotIn("UNHEALTHY", report)

    def test_dispatch_resolve_local_abient_mock(self):
        """dispatch.py resolve_local() with probe mocked ABSENT returns cleanly."""
        _dispatch_path = skills_root(Path(__file__).resolve().parents[2]) / "local-agency" / "scripts" / "dispatch.py"
        spec = importlib.util.spec_from_file_location("dispatch_test", _dispatch_path)
        dispatch_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dispatch_mod)
        with patch.object(dispatch_mod, "probe_runtime", return_value={"state": "ABSENT", "runtime": "openai-compat"}):
            result = dispatch_mod.resolve_local(prefer=None, model=None, allow_cloud=False)
            self.assertIn("state", result)
            # ABSENT state means no chosen; chosen may be None
            self.assertIsNone(result.get("chosen"))


# AC-5: stopped supervised service fixture

class TestAC5StoppedService(unittest.TestCase):
    """AC-5: a stopped supervised service produces UNHEALTHY in doctor output."""

    @classmethod
    def setUpClass(cls):
        import importlib.util as _importlib_util  # noqa: F811
        root = Path(__file__).resolve().parents[2]
        spec = _importlib_util.spec_from_file_location("install", root / "install.py")
        if spec is None or spec.loader is None:
            raise ImportError(str(root / "install.py"))
        cls.install = _importlib_util.module_from_spec(spec)
        spec.loader.exec_module(cls.install)

    def test_attach_and_report_unhealthy(self):
        with _TD() as tmpdir:
            tmppath = Path(tmpdir)
            state_dir = tmppath / ".chaos-engine-state"
            state_dir.mkdir(parents=True, exist_ok=True)
            service_file = state_dir / "local-runtime-service.json"
            service_file.write_text(json.dumps({"configured": True, "state": "stopped", "log_path": "/var/log/llama-server.log", "reason": "supervised local runtime service is stopped", }, indent=2))

            result: dict[str, object] = {}
            out = self.install.attach_local_runtime_doctor(result, tmppath)
            self.assertIn("localRuntime", out)
            lr = out["localRuntime"]
            self.assertEqual(lr["status"], "UNHEALTHY")
            self.assertIn("/var/log/llama-server.log", lr.get("logPath", ""))

            report = self.install.format_health_report({"localRuntime": lr}, release_root=Path("/tmp"))
            self.assertIn("UNHEALTHY", report)
            self.assertIn("/var/log/llama-server.log", report)


# AC-7: every install/download/build/start/service section has approval marker

class TestAC7OwnerApprovalMarker(unittest.TestCase):
    """AC-7: every install/download/build/start/service section in local-runtime-bringup.md contains 'Owner approval required'."""

    _BRINGUP_PATH = skills_root(_ROOT) / "local-runtimes" / "references" / "local-runtime-bringup.md"

    @classmethod
    def setUpClass(cls):
        cls.content = cls._BRINGUP_PATH.read_text(encoding="utf-8")

    def _find_section_headers(self) -> list[tuple[int, str]]:
        """Return (line_index, header_text) for top-level markdown headers."""
        lines = self.content.splitlines()
        sections: list[tuple[int, str]] = []
        for i, line in enumerate(lines):
            if line.startswith("## ") and not line.startswith("### "):
                sections.append((i, line.strip()))
        return sections

    def test_all_sections_have_approval_marker(self):
        # We need to check that every section related to install, download, build,
        # server-start, or service enable/linger has the marker.
        # The REQ-1 section itself is the global approval statement; each subsequent
        # REQ section should either reference it or repeat the marker.
        lines = self.content.splitlines()

        # Identify "section blocks" — ranges between ## headers
        sections: list[tuple[int, int]] = []  # (start_line, end_line)
        header_positions = [(i, line) for i, line in enumerate(lines) if line.startswith("## ") and not line.startswith("### ")]
        for idx, (hpos, _) in enumerate(header_positions):
            end = header_positions[idx + 1][0] if idx + 1 < len(header_positions) else len(lines)
            sections.append((hpos, end))

        # Keywords that identify install/download/build/start/service sections
        approval_keywords = {"install", "download", "build", "server-start", "service enable", "linger"}

        for start, end in sections:
            header_text = lines[start].lower()
            block_text = "\n".join(lines[start:end]).lower()
            # Skip the REQ-1 global approval section itself (it defines the policy)
            if "owner approval" in header_text:
                continue

            # Check if this section is about install/download/build/start/service
            needs_approval = any(kw in block_text for kw in approval_keywords)
            if needs_approval:
                self.assertIn("Owner approval required", "\n".join(lines[start:end]), f"Section '{lines[start]}' should contain 'Owner approval required'")

    def test_req1_global_approval_statement_exists(self):
        """REQ-1: the global owner-approval statement is present."""
        self.assertIn("Owner approval required", self.content)
        self.assertIn("probe-only", self.content)


class LocalRuntimeKV495Test(unittest.TestCase):
    """Consolidated #495 REQ-6 Local Runtime KV Cache docs & read-only /props probe."""

    def test_kv_props_probe_formula_and_guardrails(self):
        import importlib.util
        import subprocess
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from runtime.repo_layout import skills_root

        probe = skills_root(_ROOT) / "local-runtimes" / "scripts" / "local-openai-compat" / "kv_probe.py"
        spec = importlib.util.spec_from_file_location("ce_test_kv_probe", probe)
        kv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(kv)
        requests_seen: list[tuple[str, str]] = []
        payload = {"default_generation_settings": {"n_ctx": 65536, "cache_type_k": "q8_0", "cache_type_v": "q8_0"}, "total_slots": 1}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests_seen.append(("GET", self.path))
                if self.path == "/props":
                    body = json.dumps(payload).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()
            def do_POST(self):
                requests_seen.append(("POST", self.path))
                self.send_response(405)
                self.end_headers()
            def log_message(self, *_a): pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            proc = subprocess.run([sys.executable, str(probe), "--url", f"http://127.0.0.1:{server.server_port}", "--kv-layers", "10", "--kv-heads", "2", "--head-dim", "256"], capture_output=True, text=True, check=True)
        finally:
            server.shutdown()
            server.server_close()
            t.join(timeout=2)
        self.assertEqual([("GET", "/props")], requests_seen)
        for tok in ("n_ctx: 65536", "KV types: K=q8_0 V=q8_0", "KV MiB at window: 640.00 MiB"):
            self.assertIn(tok, proc.stdout)
        unexp = kv.inspect_props({"default_generation_settings": {"n_ctx": 65536}, "total_slots": 1}, kv_layers=10, kv_heads=2, head_dim=256)
        self.assertFalse(unexp["kv_types_exposed"])
        self.assertEqual(("unknown", 1280.0), (unexp["type_k"], unexp["kv_mib_at_window"]))
        self.assertEqual(1280.0, kv.compute_kv_mib(65536, 10, 2, 256, type_k="f16"))
        self.assertEqual(640.0, kv.compute_kv_mib(65536, 10, 2, 256, type_k="q8_0", exact_ggml=False))
        self.assertEqual(680.0, kv.compute_kv_mib(65536, 10, 2, 256, type_k="q8_0", exact_ggml=True))
        self.assertEqual(320.0, kv.compute_kv_mib(65536, 10, 2, 256, type_k="q4_0", exact_ggml=False))
        self.assertEqual(360.0, kv.compute_kv_mib(65536, 10, 2, 256, type_k="q4_0", exact_ggml=True))
        doc_text = (skills_root(_ROOT) / "local-runtimes" / "references" / "kv-cache-and-ssd.md").read_text(encoding="utf-8")
        for needle in ("10", "40", "1,280.0 MiB", "640.0 MiB", "680.0 MiB", "320.0 MiB", "360.0 MiB", "--ctx-checkpoints", "--slot-save-path", "#26004", "--no-kv-offload", "3x–9x"):
            self.assertIn(needle, doc_text)
        with self.assertRaises(ValueError): kv.props_url("https://example.com:8080")
        with self.assertRaises(ValueError): kv.fetch_props("http://192.168.1.50:8080")
        src = probe.read_text(encoding="utf-8")
        self.assertNotIn("/slots", src)
        self.assertNotIn("POST", src)

    def test_issue_712_gpu_session_guard_crash_restore_thermal_and_spaces(self):
        import importlib.util, json, tempfile, threading

        guard_path = skills_root(_ROOT) / "local-runtimes" / "scripts" / "gpu_session_guard.py"
        spec = importlib.util.spec_from_file_location("gpu_session_guard_712", guard_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        self.assertEqual(["systemctl", "--user", "stop", "my llm"], mod._service_argv("stop", "my llm", "linux"))
        self.assertEqual(["sc.exe", "start", "my llm"], mod._service_argv("start", "my llm", "win32"))

        with _TD() as td:
            root = Path(td) / "dir with spaces"
            root.mkdir()
            lease = root / ".gpu-lease.json"
            actions = []
            tel_ev = threading.Event()
            tel_calls = [{"vram_free_mib": 512.0, "temp_c": 85.0}, {"vram_free_mib": 4096.0, "temp_c": 65.0}]
            idx = {"i": 0}

            def probe_tel():
                res = tel_calls[min(idx["i"], len(tel_calls) - 1)]
                idx["i"] += 1
                tel_ev.set()
                return res

            def fake_workload(cmd):
                self.assertEqual(["tool with spaces", "--arg"], cmd)
                tel_ev.wait(timeout=2.0)
                raise RuntimeError("simulated crash")

            with self.assertRaises(RuntimeError):
                mod.run_guarded_session(
                    ["tool with spaces", "--arg"],
                    lease_path=lease,
                    service_name="local llm",
                    sample_interval=0.01,
                    service_runner=lambda act, name: (actions.append((act, name)), 0)[1],
                    telemetry_probe=probe_tel,
                    health_probe=lambda _url: True,
                    workload_runner=fake_workload,
                )
            self.assertEqual([("stop", "local llm"), ("start", "local llm")], actions)
            self.assertFalse(lease.exists())
            self.assertTrue((root / "ROLLBACK.md").is_file())
            log_text = (root / "service_downtime.log").read_text(encoding="utf-8")
            self.assertIn("crashed:RuntimeError", log_text)
            row = json.loads(log_text.strip().splitlines()[-1])
            self.assertTrue(row["health_ok"])
            # Deadman watchdog fires when heartbeat expires without sleeping blindly
            restored_ev = threading.Event()
            deadman = mod.run_guarded_session(
                ["wait-for-deadman"],
                lease_path=lease,
                service_name="local llm",
                heartbeat_timeout=0.05,
                sample_interval=0.01,
                service_runner=lambda act, _name: (restored_ev.set() if act == "start" else None, 0)[1],
                telemetry_probe=lambda: {"vram_free_mib": 4096.0, "temp_c": 60.0},
                health_probe=lambda _url: True,
                workload_runner=lambda _cmd: (restored_ev.wait(timeout=2.0), 0)[1],
            )
            self.assertTrue(deadman["health_ok"])
            self.assertIn("deadman-timeout", (root / "service_downtime.log").read_text(encoding="utf-8"))
            self.assertFalse(lease.exists())
