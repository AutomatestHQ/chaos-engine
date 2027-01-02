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
        for variant in ("tls.Disabled", "  tls.Disabled  ", "tls.disabled", "TLS.DISABLED", " tls.DiSaBlEd "):
            disabled = MOD.CapabilityEnvironment({"tls.Tls": variant})
            with self.assertRaisesRegex(PermissionError, "TLS_DISABLED_FAIL_CLOSED"):
                disabled.verify_needs(["tls.Tls"])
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
        src = (
            "class RenderCtx:\n"
            "    def run(self, job_err, err, parse_err, stderr=None):\n"
            "        return (job_err, err, parse_err, stderr)\n"
        )
        hits = MOD.lint_python_lexicon_knobs(src)
        self.assertEqual(
            hits,
            ["arg:err:2", "arg:job_err:2", "arg:parse_err:2", "class:RenderCtx:1"],
        )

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
        self.assertEqual(host.check_static_globals("def f(a): return len([a])"), [])

    def test_static_globals_lexical_scoping_and_escapes_blocked(self) -> None:
        host = MOD.ConfinedHostBoundary("chaos-20270101", ["Host", "len"])
        self.assertEqual(host.check_static_globals("def d(eval): pass\neval('1')"), ["eval"])
        self.assertEqual(host.check_static_globals("try: pass\nexcept Exception as exec: pass\nexec('1')"), ["Exception", "exec"])
        self.assertEqual(host.check_static_globals("[__builtins__ for __builtins__ in ()]\n__builtins__"), ["__builtins__"])
        self.assertIn("__builtins__", host.check_static_globals("[x for __builtins__ in ()]\n__builtins__"))
        self.assertEqual(host.check_static_globals("def f(): open=1\nopen('/etc/passwd')"), ["open"])
        self.assertEqual(
            host.check_static_globals("class C:\n    open = 1\n    def m(self):\n        return open('/etc/passwd')\n"),
            ["open"],
        )
        self.assertEqual(host.check_static_globals("[x for x in bad]"), ["bad"])
        self.assertEqual(host.check_static_globals("fn = lambda z: z\nz"), ["z"])
        self.assertEqual(
            host.check_static_globals("def outer():\n    try:\n        pass\n    except Host as exc:\n        pass\n    return exc\n"),
            ["exc"],
        )
        self.assertEqual(
            host.check_static_globals("import os\nimport urllib.request as u\nfrom sys import path\nfrom . import x\n"),
            ["import:.", "import:os", "import:sys", "import:urllib"],
        )
        self.assertEqual(
            host.check_static_globals("def f():\n    global g\n    nonlocal n\n    return 1\n"),
            ["global:g", "nonlocal:n"],
        )
        self.assertEqual(
            host.check_static_globals("().__class__.__bases__[0].__subclasses__()"),
            ["attr:__bases__", "attr:__class__", "attr:__subclasses__"],
        )
        self.assertEqual(
            host.check_static_globals("Host.__init__.__globals__"),
            ["attr:__globals__", "attr:__init__"],
        )
        self.assertEqual(host.check_static_globals("Host._secret"), ["attr:_secret"])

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
        with self.assertRaisesRegex(MOD.SnapshotError, "BUILD_PIN_MISMATCH"):
            host_a.resume_snapshot(b"\xc3\xa9:payload")


if __name__ == "__main__":
    unittest.main()
