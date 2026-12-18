#!/usr/bin/env python3
"""Test dispatch probe paths: import cleanliness + llamacpp loopback server."""

import http.server
import importlib.util
import json
import socketserver
import threading
import unittest
from types import ModuleType
from unittest.mock import patch, PropertyMock
from pathlib import Path

# Helpers

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, skills_root  # noqa: E402
ensure_import_path(ROOT)
_SKILLS_ROOT = skills_root(ROOT)
_DISPATCH_PATH = _SKILLS_ROOT / "local-agency/scripts/dispatch.py"


def _load_dispatch() -> ModuleType:
    spec = importlib.util.spec_from_file_location("dispatch", _DISPATCH_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"unable to load {_DISPATCH_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _ModelsHandler(http.server.BaseHTTPRequestHandler):
    """Return a minimal /v1/models response."""

    def do_GET(self):  # noqa: N802
        if self.path == "/v1/models":
            body = b'{"data": [{"id": "qwen-coder"}]}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, fmt, *args):  # noqa: N802
        pass  # silence logging


# Tests

class TestProbeHelpersImportCleanly(unittest.TestCase):
    """Verify the three probe helpers load and expose expected attributes."""

    def test_local_openai_probe_exposes_probe_backend(self):
        dispatch = _load_dispatch()
        loc = dispatch.local_openai_probe()
        self.assertTrue(hasattr(loc, "probe_backend"), "local_openai_probe must expose probe_backend")

    def test_freetoken_probe_exposes_probe(self):
        dispatch = _load_dispatch()
        ft = dispatch.freetoken_probe()
        self.assertTrue(hasattr(ft, "probe"), "freetoken_probe must expose probe")

    def test_colibri_probe_exposes_probe(self):
        dispatch = _load_dispatch()
        coli = dispatch.colibri_probe()
        self.assertTrue(hasattr(coli, "probe"), "colibri_probe must expose probe")

    def test_require_rog_freetoken_probe_path_exists(self):
        """Verify the new probe path in require_rog_freetoken resolves correctly."""
        req_path = _SKILLS_ROOT / "local-agency/scripts/require_rog_freetoken.py"
        self.assertTrue(req_path.is_file(), f"{req_path} must exist")

        spec = importlib.util.spec_from_file_location("require_rog_freetoken", req_path)
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        # Patch FREETOKEN_MODELS_URL to point at localhost so probe returns ABSENT
        # without raising FileNotFoundError or hitting a real server
        test_url = "http://127.0.0.1:1/v1/models"
        mod.FREETOKEN_MODELS_URL = test_url

        # Verify the probe file path is correct (should not raise FileNotFoundError)
        probe_check = (skills_root(ROOT) / "local-runtimes/scripts/freetoken/probe.py").is_file()
        self.assertTrue(probe_check, "local-runtimes/scripts/freetoken/probe.py must exist")

        # Call _probe_freetoken_state with patched URL — should return ABSENT/UNHEALTHY/READY
        state = mod._probe_freetoken_state()
        self.assertIn(state, ["ABSENT", "UNHEALTHY", "READY"])


class TestPreferLlamacppProbesLoopbackServer(unittest.TestCase):
    """End-to-end: ephemeral server -> local_openai_probe -> resolve_local."""

    def setUp(self):
        self.server = socketserver.TCPServer(("127.0.0.1", 0), _ModelsHandler)
        self.port = self.server.socket.getsockname()[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_prefer_llamacpp_probes_loopback_server(self):
        dispatch = _load_dispatch()

        loc = dispatch.local_openai_probe()

        # Point llamacpp backend at our ephemeral server
        llamacpp_backend = loc.BACKENDS["llamacpp"]
        orig_default_url = llamacpp_backend["default_url"]

        patched_base = f"http://127.0.0.1:{self.port}/v1"
        patched_models = f"http://127.0.0.1:{self.port}/v1/models"

        # Patch loc.BACKENDS["llamacpp"]["default_url"] so probe_backend hits our server
        llamacpp_backend["default_url"] = patched_models

        # Also patch dispatch.OPENAI_COMPAT_BASES["llamacpp"] for the final payload
        orig_openai_base = dispatch.OPENAI_COMPAT_BASES["llamacpp"]
        dispatch.OPENAI_COMPAT_BASES["llamacpp"] = patched_base

        # Patch probe_runtime so non-llamacpp backends return ABSENT immediately
        # without trying to hit live ports
        real_probe_runtime = dispatch.probe_runtime

        def fake_probe_runtime(rt):
            if rt == "llamacpp":
                return real_probe_runtime(rt)
            return {"runtime": rt, "state": "ABSENT", "openai_base_url": "http://127.0.0.1:1/v1", "models": [], "provider_id": rt, }

        # Patch local_openai_probe to return our loc (already patched)
        with patch.object(dispatch, "probe_runtime", side_effect=fake_probe_runtime):
            with patch.object(dispatch, "local_openai_probe", return_value=loc):
                payload = dispatch.resolve_local(prefer="llamacpp")

        # Restore originals
        llamacpp_backend["default_url"] = orig_default_url
        dispatch.OPENAI_COMPAT_BASES["llamacpp"] = orig_openai_base

        # Assertions
        self.assertEqual(payload["state"], "READY")
        self.assertIsNotNone(payload.get("chosen"))
        self.assertEqual(payload["chosen"]["runtime"], "llamacpp")
        self.assertEqual(payload["chosen"]["model"], "qwen-coder")


if __name__ == "__main__":
    unittest.main()
