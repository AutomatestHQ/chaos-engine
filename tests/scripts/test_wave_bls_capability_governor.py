import importlib.util
import pathlib
import sys as _sys
import unittest

MOD_PATH = pathlib.Path(__file__).resolve().parents[2] / "addons" / "design-skills" / "scripts" / "blood_capability_and_sim_governor.py"
SPEC = importlib.util.spec_from_file_location("blood_capability_and_sim_governor", MOD_PATH)
MOD = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
_sys.modules[SPEC.name] = MOD
SPEC.loader.exec_module(MOD)


class WaveBlsCapabilityGovernorTests(unittest.TestCase):
    def test_capability_needs_and_tls_disabled_fail_closed(self) -> None:
        live = MOD.CapabilityEnvironment({"tls.Tls": "tls.awslc.Live", "crypto.Crypto": "crypto.awslc.Live"})
        live.verify_needs(["tls.Tls", "crypto.Crypto"])
        disabled = MOD.CapabilityEnvironment({"tls.Tls": "tls.Disabled"})
        with self.assertRaisesRegex(PermissionError, "TLS_DISABLED_FAIL_CLOSED"):
            disabled.verify_needs(["tls.Tls"])
        disabled_ws = MOD.CapabilityEnvironment({"tls.Tls": "  tls.Disabled  "})
        with self.assertRaisesRegex(PermissionError, "TLS_DISABLED_FAIL_CLOSED"):
            disabled_ws.verify_needs(["tls.Tls"])
        for bad_impl in ("", "   ", None):
            env = MOD.CapabilityEnvironment({"tls.Tls": bad_impl})  # type: ignore[dict-item]
            with self.assertRaisesRegex(PermissionError, "MISSING_CAPABILITY:tls.Tls"):
                env.verify_needs(["tls.Tls"])

    def test_seeded_fiber_trial_determinism(self) -> None:
        tasks = {
            "render_a": lambda lg: lg.record("scene", "a"),
            "render_b": lambda lg: lg.record("scene", "b"),
            "render_c": lambda lg: lg.record("scene", "c"),
        }
        ord1, log1 = MOD.run_seeded_fiber_trial(42, tasks)
        ord2, log2 = MOD.run_seeded_fiber_trial(42, tasks)
        self.assertEqual(ord1, ord2)
        self.assertEqual(log1.events, log2.events)
        self.assertEqual(len(log1.events), 3)

    def test_lexicon_linter_flags_ctx_ctrl_err(self) -> None:
        src = "class RenderCtx:\n    def run(self, job_err):\n        return job_err\n"
        hits = MOD.lint_python_lexicon_knobs(src)
        self.assertEqual(hits, ["arg:job_err:2", "class:RenderCtx:1"])

    def test_semantic_api_diff(self) -> None:
        base = {"render(a,b)": "Frame", "duck(x)": "Audio"}
        self.assertEqual(MOD.compute_semantic_api_diff(base, dict(base)), {"removed": 0, "changed": 0, "added": 0, "compatible": 1})
        broken = {"render(a)": "Frame"}
        diff = MOD.compute_semantic_api_diff(base, broken)
        self.assertEqual(diff["compatible"], 0)
        extended = {**base, "preview(x)": "Thumb"}
        self.assertEqual(MOD.compute_semantic_api_diff(base, extended), {"removed": 0, "changed": 0, "added": 1, "compatible": 1})

    def test_static_globals_confinement_and_local_bindings(self) -> None:
        host = MOD.ConfinedHostBoundary("chaos-20270101", ["Host", "len"])
        self.assertEqual(host.check_static_globals("x = len([1, 2])\nHost.call(x)\n"), [])
        self.assertEqual(host.check_static_globals("eval('1+1')"), ["eval"])
        local_defs = (
            "class Helper:\n"
            "    pass\n"
            "def fn(a, b):\n"
            "    return (a, b, Helper)\n"
            "async def afn(c):\n"
            "    try:\n"
            "        return fn(c, c)\n"
            "    except Exception as exc:\n"
            "        return exc\n"
        )
        self.assertEqual(host.check_static_globals(local_defs), ["Exception"])
        self.assertEqual(host.check_static_globals("def f(x):\n    return open(x)\n"), ["open"])

    def test_observed_non_idempotent_suspend_blocked(self) -> None:
        host = MOD.ConfinedHostBoundary("chaos-20270101", ["Host"])
        self.assertEqual(host.invoke_observed("read_frame", lambda: 7, idempotent=True), 7)
        with self.assertRaisesRegex(RuntimeError, "NON_IDEMPOTENT_SUSPEND_FORBIDDEN:mutate_issue"):
            host.invoke_observed("mutate_issue", lambda: 1, idempotent=False, suspend_requested=True)
        self.assertIn(("interrupted_non_idempotent", "mutate_issue"), host.audit_trail)

    def test_build_pinned_snapshot_resume_and_invalid_utf8(self) -> None:
        host_a = MOD.ConfinedHostBoundary("build-v1", [])
        host_b = MOD.ConfinedHostBoundary("build-v2", [])
        snap = host_a.seal_snapshot('{"frame":57}')
        self.assertEqual(host_a.resume_snapshot(snap), '{"frame":57}')
        with self.assertRaisesRegex(MOD.SnapshotError, "BUILD_PIN_MISMATCH"):
            host_b.resume_snapshot(snap)
        with self.assertRaisesRegex(MOD.SnapshotError, "INVALID_SNAPSHOT_ENCODING"):
            host_a.resume_snapshot(b"\xff\xfe:bad")


if __name__ == "__main__":
    unittest.main()
