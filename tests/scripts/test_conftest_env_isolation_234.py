"""#234: harness env does not leak, and the ce_ui sync check is fast."""

from __future__ import annotations

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

def test_01_set_secret_guard():
    os.environ["CHAOS_ENGINE_SECRET_GUARD"] = "0"
    assert os.environ["CHAOS_ENGINE_SECRET_GUARD"] == "0"

def test_02_secret_guard_does_not_leak():
    assert os.environ.get("CHAOS_ENGINE_SECRET_GUARD") != "0"

def test_03_ambient_session_store_env_stripped_and_isolated():
    from tests.support.fast_harness import AMBIENT_ISOLATION_EXACT, strip_ambient_harness_env

    for key in ("ANTIGRAVITY_CONVERSATION_ID", "CHAOS_ENGINE_GRAPHIFY_OUT", "CHAOS_ENGINE_MEMPALACE", "TMUX", "TMUX_PANE"):
        assert key not in os.environ
    sample = {
        "PATH": "/usr/bin",
        "ANTIGRAVITY_CONVERSATION_ID": "conv-1",
        "ANTIGRAVITY_AGENT": "1",
        "CHAOS_ENGINE_GRAPHIFY_OUT": "/tmp/g",
        "CHAOS_ENGINE_MEMPALACE": "/tmp/m",
        "CHAOS_ENGINE_SESSION_ID": "s1",
        "CODEX_THREAD_ID": "t1",
        "OPENCODE_SESSION_ID": "o1",
        "TMUX": "/tmp/tmux-1000/default,1,0",
        "TMUX_PANE": "%1",
        "ZELLIJ": "0",
    }
    removed = strip_ambient_harness_env(sample)
    assert set(removed) >= {"ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_AGENT", "CHAOS_ENGINE_GRAPHIFY_OUT", "CHAOS_ENGINE_MEMPALACE", "TMUX", "TMUX_PANE", "ZELLIJ"}
    assert sample == {"PATH": "/usr/bin"}
    assert "CHAOS_ENGINE_GRAPHIFY_OUT" in AMBIENT_ISOLATION_EXACT
    os.environ["CHAOS_ENGINE_GRAPHIFY_OUT"] = "/tmp/test-leak"
    os.environ["TMUX_PANE"] = "%99"

def test_04_ambient_override_does_not_leak_across_tests():
    assert "CHAOS_ENGINE_GRAPHIFY_OUT" not in os.environ
    assert "TMUX_PANE" not in os.environ

def test_05_harness_env_key_tracks_xdg_state_and_tmpdir():
    import tests.conftest as ce_conftest

    for key in ("XDG_STATE_HOME", "CHAOS_ENGINE_STATE_DIR", "CHAOS_ENGINE_GRAPHIFY_OUT", "TMUX_PANE", "TMPDIR"):
        assert ce_conftest._harness_env_key(key)
    before = os.environ.get("XDG_STATE_HOME")
    gen = ce_conftest._isolate_harness_env.__wrapped__()
    next(gen)
    os.environ["XDG_STATE_HOME"] = "/tmp/leak-xdg"
    assert next(gen, "done") == "done"
    assert os.environ.get("XDG_STATE_HOME") == before

class CeUiSyncSpeedTest(unittest.TestCase):
    def test_fast_validator_detects_inline_drift(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("ce_overlay_234", ROOT / "scripts" / "ci" / "overlay_pre_push.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "runtime").mkdir()
            (root / "scripts" / "ci").mkdir(parents=True)
            shutil.copy(ROOT / "scripts" / "ci" / "sync_ce_ui.py", root / "scripts" / "ci" / "sync_ce_ui.py")
            source = root / "runtime" / "ce_ui.py"
            source.write_text("VALUE = 1\n", encoding="utf-8")
            bootstrap = root / "bootstrap.py"
            bootstrap.write_text("head\n# >>> generated: ce_ui\nVALUE = 0\n# <<< generated: ce_ui\ntail\n", encoding="utf-8", )
            started = time.perf_counter()
            failures = module.ce_ui_sync_failures(root)
            self.assertLess(time.perf_counter() - started, 1.0)
            self.assertTrue(any("ce_ui inline drift" in item for item in failures))
            hooked = module.overlay_pre_push_failures(root, ["runtime/ce_ui.py"])
            self.assertTrue(any("ce_ui inline drift" in item for item in hooked))

if __name__ == "__main__":
    unittest.main()
