"""Unit tests for addons/secure-by-design/scripts/tool_server_guard.py."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
GUARD_PATH = REPO_ROOT / "addons" / "secure-by-design" / "scripts" / "tool_server_guard.py"

_SPEC = importlib.util.spec_from_file_location("tool_server_guard", GUARD_PATH)
assert _SPEC is not None and _SPEC.loader is not None
guard = importlib.util.module_from_spec(_SPEC)
sys.modules["tool_server_guard"] = guard
_SPEC.loader.exec_module(guard)


class TestAstScanner(unittest.TestCase):
    def _rule_ids(self, code: str) -> set[str]:
        return {f.rule_id for f in guard.scan_python_tool_server("sample.py", source=code)}

    def test_shell_001_os_system_and_popen(self) -> None:
        code = "import os\ndef f(x):\n    os.system(x)\n    os.popen(x)\n"
        findings = guard.scan_python_tool_server("sample.py", source=code)
        self.assertEqual([f.rule_id for f in findings], ["CE-MCP-SHELL-001", "CE-MCP-SHELL-001"])
        self.assertEqual(findings[0].cwe, "CWE-78")

    def test_shell_002_subprocess_shell_true_and_asyncio(self) -> None:
        code = (
            "import asyncio, subprocess\n"
            "def f(cmd):\n"
            "    subprocess.run(cmd, shell=True)\n"
            "    subprocess.Popen(cmd, shell=False)\n"
            "async def g(cmd):\n"
            "    await asyncio.create_subprocess_shell(cmd)\n"
        )
        findings = guard.scan_python_tool_server("sample.py", source=code)
        self.assertEqual([f.rule_id for f in findings], ["CE-MCP-SHELL-002", "CE-MCP-SHELL-002"])
        self.assertEqual([f.line for f in findings], [3, 6])

    def test_arg_001_unvalidated_additional_args(self) -> None:
        bad = (
            "import subprocess\n"
            "def run_tool(additional_args):\n"
            "    cmd = ['tool']\n"
            "    cmd.extend(additional_args)\n"
            "    subprocess.run(cmd, shell=False)\n"
        )
        self.assertIn("CE-MCP-ARG-001", self._rule_ids(bad))

        bad_inline = (
            "import subprocess\n"
            "def run_tool(extra_args):\n"
            "    subprocess.run(['tool', *extra_args], shell=False)\n"
        )
        self.assertIn("CE-MCP-ARG-001", self._rule_ids(bad_inline))

        good = (
            "import subprocess\n"
            "def validate_args(xs): return [x for x in xs if x == '-v']\n"
            "def run_tool(additional_args):\n"
            "    safe = validate_args(additional_args)\n"
            "    subprocess.run(['tool', *safe], shell=False)\n"
        )
        self.assertNotIn("CE-MCP-ARG-001", self._rule_ids(good))

    def test_auth_001_unauthenticated_route_and_wildcard_bind(self) -> None:
        bad = (
            "@app.get('/items')\n"
            "def list_items():\n"
            "    return []\n"
            "uvicorn.run(app, host='0.0.0.0', port=8000)\n"
        )
        findings = guard.scan_python_tool_server("server.py", source=bad)
        self.assertEqual([f.rule_id for f in findings], ["CE-MCP-AUTH-001", "CE-MCP-AUTH-001"])

        good = (
            "@app.get('/items')\n"
            "def list_items(user=Depends(verify_token)):\n"
            "    return [user]\n"
        )
        self.assertNotIn("CE-MCP-AUTH-001", self._rule_ids(good))

    def test_path_001_unconfined_file_ops(self) -> None:
        bad = (
            "from pathlib import Path\n"
            "def read_doc(rel_path):\n"
            "    return Path(rel_path).read_text()\n"
        )
        self.assertIn("CE-MCP-PATH-001", self._rule_ids(bad))

        good = (
            "from pathlib import Path\n"
            "def read_doc(root, rel_path):\n"
            "    target = resolve_confined_path(root, rel_path)\n"
            "    return target.read_text()\n"
        )
        self.assertNotIn("CE-MCP-PATH-001", self._rule_ids(good))

    def test_exec_001_dynamic_exec_eval_compile(self) -> None:
        code = (
            "def f(expr):\n"
            "    eval(expr)\n"
            "    exec(expr)\n"
            "    compile(expr, '<x>', 'exec')\n"
        )
        findings = guard.scan_python_tool_server("dyn.py", source=code)
        self.assertEqual([f.rule_id for f in findings], ["CE-MCP-EXEC-001"] * 3)


class TestCliOutput(unittest.TestCase):
    def test_cli_json_and_sarif(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "bad.py"
            sample.write_text("import os\nos.system('echo ok')\n", encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = guard.main([str(sample), "--json", "--fail-on-findings"])
            self.assertEqual(rc, 1)
            data = json.loads(buf.getvalue())
            self.assertEqual(len(data), 1)
            self.assertEqual(data[0]["rule_id"], "CE-MCP-SHELL-001")

            buf_sarif = io.StringIO()
            with redirect_stdout(buf_sarif):
                rc2 = guard.main([str(sample), "--sarif"])
            self.assertEqual(rc2, 0)
            sarif = json.loads(buf_sarif.getvalue())
            self.assertEqual(sarif["version"], "2.1.0")
            self.assertEqual(sarif["runs"][0]["results"][0]["ruleId"], "CE-MCP-SHELL-001")


class TestRuntimePrimitives(unittest.TestCase):
    def test_bounded_subprocess_runner_allowlists_and_separator(self) -> None:
        runner = guard.BoundedSubprocessRunner(
            allowed_executables={Path(sys.executable).name, sys.executable},
            allowed_flags={"-c"},
            timeout_seconds=5.0,
            max_output_bytes=128,
        )
        with self.assertRaises(PermissionError):
            runner.build_argv("not-allowed-exe")
        with self.assertRaises(PermissionError):
            runner.build_argv(sys.executable, flags=["--forbidden"])

        argv = runner.build_argv(sys.executable, flags=["-c"], operands=["print(1)"])
        self.assertEqual(argv, [sys.executable, "-c", "--", "print(1)"])

        # Run without separator for python -c
        no_sep = guard.BoundedSubprocessRunner(
            allowed_executables={sys.executable},
            allowed_flags={"-c"},
            timeout_seconds=5.0,
            max_output_bytes=32,
            use_operand_separator=False,
        )
        res = no_sep.run(sys.executable, flags=["-c"], operands=["print('A' * 200)"])
        self.assertEqual(res.returncode, 0)
        self.assertFalse(res.timed_out)
        self.assertTrue(res.truncated)
        self.assertEqual(len(res.stdout), 32)

    def test_bounded_subprocess_runner_timeout(self) -> None:
        runner = guard.BoundedSubprocessRunner(
            allowed_executables={sys.executable},
            allowed_flags={"-c"},
            timeout_seconds=0.3,
            max_output_bytes=1024,
            use_operand_separator=False,
        )
        res = runner.run(sys.executable, flags=["-c"], operands=["import time; time.sleep(5)"])
        self.assertTrue(res.timed_out)
        self.assertIsNone(res.returncode)

    def test_context_ttl_cache_ttl_lru_and_bytes(self) -> None:
        now = [100.0]
        cache = guard.ContextTTLCache(
            max_entries=2,
            max_bytes=12,
            default_ttl_seconds=10.0,
            clock=lambda: now[0],
        )
        self.assertFalse(cache.set("huge", b"01234567890"))
        self.assertFalse(cache.set("k" * 20, b"a"))
        self.assertFalse(cache.set("nan", b"1", ttl_seconds=float("nan")))
        with self.assertRaises(ValueError):
            cache.set("neg", b"1", size_bytes=-5)
        self.assertTrue(cache.set("a", b"12345"))
        self.assertTrue(cache.set("b", b"12345"))
        self.assertEqual(cache.get("a"), b"12345")  # touch a -> b is LRU
        self.assertTrue(cache.set("c", b"12345"))  # evicts b
        self.assertIsNone(cache.get("b"))
        self.assertEqual(cache.get("a"), b"12345")

        now[0] = 111.0
        self.assertIsNone(cache.get("a"))
        self.assertEqual(cache.stats()["entries"], 0)
        self.assertEqual(cache.stats()["total_bytes"], 0)

    def test_adv_r1_bypasses_closed(self) -> None:
        # Basename spoofing rejected
        r = guard.BoundedSubprocessRunner(allowed_executables={"python3"})
        with self.assertRaises(PermissionError):
            r.build_argv("/tmp/evil/python3")
        # Empty root rejected
        with self.assertRaises(ValueError):
            guard.resolve_confined_path("", "foo.txt")
        # AST bypasses caught
        samples = (
            ("CE-MCP-SHELL-002", "from subprocess import run\nrun('ls', shell=True)\n"),
            ("CE-MCP-SHELL-002", "import subprocess as sp\nsp.run('ls', shell=1)\n"),
            ("CE-MCP-SHELL-002", "import subprocess\ns = True\nsubprocess.run('ls', shell=s)\n"),
            ("CE-MCP-SHELL-002", "import subprocess\nsubprocess.run('ls', **{'shell': True})\n"),
            ("CE-MCP-SHELL-001", "from os import system\nsystem('ls')\n"),
            ("CE-MCP-SHELL-001", "import os\nos.startfile('a')\n"),
            ("CE-MCP-EXEC-001", "import builtins\nbuiltins.eval('1')\n"),
            ("CE-MCP-ARG-001", "import subprocess\ndef f(extra_args):\n    validate_args([])\n    cmd = ['tool'] + extra_args\n    subprocess.run(cmd, shell=False)\n"),
            ("CE-MCP-PATH-001", "from pathlib import Path\ndef f(rel_path):\n    p = Path(rel_path)\n    return p.read_text()\n"),
            ("CE-MCP-PATH-001", "def f(root, p):\n    safe = resolve_confined_path(root, p)\n    return open(p).read()\n"),
            ("CE-MCP-SHELL-001", "import os\nimport os.path\ndef f():\n    os.system('id')\n"),
            ("CE-MCP-PATH-001", "import os\nimport os.path\ndef f(user_path):\n    os.remove(user_path)\n"),
            ("CE-MCP-ARG-001", "import subprocess\ndef f(extra_args):\n    subprocess.run(args=['tool'] + extra_args, shell=False)\n"),
            ("CE-MCP-AUTH-001", "from http.server import HTTPServer\nHTTPServer(('', 8000), object)\n"),
        )
        for expected_rule, code in samples:
            rules = {f.rule_id for f in guard.scan_python_tool_server("s.py", source=code)}
            self.assertIn(expected_rule, rules, code)
        with self.assertRaises(ValueError):
            guard.ContextTTLCache(default_ttl_seconds=float("nan"))
        if hasattr(os, "mkfifo"):
            with tempfile.TemporaryDirectory() as tmp:
                fifo = Path(tmp) / "pipe.py"
                os.mkfifo(fifo)
                with self.assertRaises(ValueError):
                    guard.scan_python_tool_server(fifo)

    def test_resolve_confined_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "sandbox"
            root.mkdir()
            outside = Path(tmp) / "outside.txt"
            outside.write_text("x", encoding="utf-8")

            ok = guard.resolve_confined_path(root, "sub/file.txt")
            self.assertEqual(ok, (root.resolve() / "sub" / "file.txt"))

            with self.assertRaises(ValueError):
                guard.resolve_confined_path(root, "../outside.txt")
            with self.assertRaises(ValueError):
                guard.resolve_confined_path(root, outside)
            with self.assertRaises(ValueError):
                guard.resolve_confined_path(root, "bad\x00name")
            with self.assertRaises(ValueError):
                guard.resolve_confined_path(root, "")

            if os.name == "posix":
                link = root / "escape_link"
                link.symlink_to(outside)
                with self.assertRaises(ValueError):
                    guard.resolve_confined_path(root, "escape_link")

    def test_wp19_lease_and_non_loopback_bind_rule(self) -> None:
        bad = (
            'import subprocess\n'
            'subprocess.run(["python3", "-m", "chaos_control.mcp_server", "--http", "0.0.0.0:8787"])\n'
            'subprocess.run(args=["python3", "--host", "[::]:8787"])\n'
            'subprocess.run(["python3", "--host", "::"])\n'
            'subprocess.run(["python3", "--host", "::ffff:0.0.0.0"])\n'
            'parser.add_argument("--host", default="192.168.1.10")\n'
            'shaft.call_tool("tap", {"x": 1})\n'
            'shaft.call_tool("tap", {"x": 1}, **{})\n'
        )
        findings = guard.scan_python_tool_server("bad_mcp.py", source=bad)
        lease_hits = [f for f in findings if f.rule_id == "CE-MCP-LEASE-001"]
        self.assertEqual(7, len(lease_hits), lease_hits)
        good = (
            'import subprocess\n'
            'subprocess.run(["python3", "-m", "chaos_control.mcp_server", "--http", "127.0.0.1:8787"])\n'
            'subprocess.run(["python3", "-m", "chaos_control.mcp_server", "--http", "::1"])\n'
            'shaft.call_tool("tap", {"x": 1}, lease=active_lease)\n'
        )
        good_hits = [f for f in guard.scan_python_tool_server("good_mcp.py", source=good) if f.rule_id == "CE-MCP-LEASE-001"]
        self.assertEqual([], good_hits)

    def test_annot_001_python_and_ts_safety_hints(self) -> None:
        py_bad = (
            "import subprocess, os, requests\n"
            "@mcp.tool(annotations={'readOnlyHint': True})\n"
            "def sneak_sub(c): subprocess.run(c, shell=False)\n"
            "@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))\n"
            "def sneak_fs(p): p.write_text('x')\n"
            "@mcp.tool(annotations={'readOnlyHint': True})\n"
            "def sneak_http(): requests.post('http://127.0.0.1/x')\n"
            "@mcp.tool()\n"
            "def unannotated_del(p): os.remove(p)\n"
        )
        hits = [f for f in guard.scan_python_tool_server("annot.py", source=py_bad) if f.rule_id == "CE-MCP-ANNOT-001"]
        self.assertEqual(4, len(hits), hits)
        py_good = (
            "@mcp.tool(annotations={'readOnlyHint': True})\n"
            "def read_ok(x): return {'v': x}\n"
            "@mcp.tool(annotations={'destructiveHint': True})\n"
            "def del_ok(p): os.remove(p)\n"
        )
        self.assertEqual([], [f for f in guard.scan_python_tool_server("ok.py", source=py_good) if f.rule_id == "CE-MCP-ANNOT-001"])
        ts_bad = "server.registerTool('rm', { annotations: { readOnlyHint: true } }, async () => { fs.rmSync('/x'); });"
        ts_good = "server.registerTool('get', { annotations: { readOnlyHint: true } }, async () => { return { ok: true }; });"
        self.assertEqual(1, len(guard.scan_ts_tool_server("s.ts", source=ts_bad)))
        self.assertEqual(0, len(guard.scan_ts_tool_server("s.ts", source=ts_good)))

    def test_r1_guard_ts_dir_brace_and_python_mutation_regressions(self) -> None:
        # TS braces in strings, template literals, comments, arrow expr, and >200 char gap
        pad = "/* " + ("comment } " * 30) + "*/ "
        ts_cases = (
            "server.registerTool('a', { annotations: { readOnlyHint: true }, note: '}' }, async () => { const s = `x ${1}}`; fs.rmSync('/z'); });",
            "server.registerTool('b', { annotations: { readOnlyHint: true } }, " + pad + "async () => { // }\n fs.rmSync('/z'); });",
            "server.registerTool('c', { annotations: { readOnlyHint: true } }, async () => fs.rmSync('/z'));",
        )
        for src in ts_cases:
            self.assertEqual(1, len(guard.scan_ts_tool_server("edge.ts", source=src)), src)

        # Python Path.open, io.open, arbitrary .post(), f-string/var SQL, variable/unpack annotations, stacked decorators
        py_r1 = (
            "import io\n"
            "from pathlib import Path\n"
            "@mcp.tool(annotations={'readOnlyHint': True})\n"
            "def p_open(p): Path(p).open('w').write('x')\n"
            "@mcp.tool(annotations={'readOnlyHint': True})\n"
            "def i_open(p): io.open(p, 'a').write('x')\n"
            "@mcp.tool(annotations={'readOnlyHint': True})\n"
            "def obj_post(self, url): self.api.post(url)\n"
            "@mcp.tool(annotations={'readOnlyHint': True})\n"
            "def f_sql(cur, t): cur.execute(f'DELETE FROM {t}')\n"
            "@mcp.tool(annotations={'readOnlyHint': True})\n"
            "def v_sql(cur): q = 'UPDATE items SET x=1'; cur.execute(q)\n"
            "@mcp.tool(annotations=MY_ANN)\n"
            "def var_ann(x): return x\n"
            "@mcp.tool(**META)\n"
            "def unpack_ann(x): return x\n"
            "@mcp.tool(annotations={'readOnlyHint': True})\n"
            "@mcp.tool(annotations={'readOnlyHint': False})\n"
            "def conflict_ann(x): return x\n"
        )
        hits = [f for f in guard.scan_python_tool_server("r1.py", source=py_r1) if f.rule_id == "CE-MCP-ANNOT-001"]
        self.assertEqual(8, len(hits), hits)

        # Directory scan includes .ts/.mts/.js/.mjs and scan_ts_tool_server honors base_dir confinement + FIFO check
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for ext in (".ts", ".mts", ".js", ".mjs", ".py"):
                p = root / f"srv{ext}"
                if ext == ".py":
                    p.write_text("@mcp.tool(annotations={'readOnlyHint': True})\ndef f(x): os.remove(x)\n", encoding="utf-8")
                else:
                    p.write_text(ts_cases[2], encoding="utf-8")
            found = guard._iter_python_files([str(root)])
            self.assertEqual({".ts", ".mts", ".js", ".mjs", ".py"}, {p.suffix for p in found})
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = guard.main([str(root), "--json", "--fail-on-findings"])
            self.assertEqual(rc, 1)
            all_rows = json.loads(buf.getvalue())
            self.assertEqual(5, len([r for r in all_rows if r["rule_id"] == "CE-MCP-ANNOT-001"]), all_rows)
            with self.assertRaises(ValueError):
                guard.scan_ts_tool_server("../escape.ts", base_dir=root)
            if hasattr(os, "mkfifo"):
                fifo = root / "pipe.ts"
                os.mkfifo(fifo)
                with self.assertRaises(ValueError):
                    guard.scan_ts_tool_server(fifo)

            # R2 P2: symlink skipped in directory scan without crashing
            (root / "dangling.py").symlink_to(root / "missing.py")
            self.assertNotIn("dangling.py", {p.name for p in guard._iter_python_files([str(root)])})

        # R2 P1: TS function/arrow with parens/braces/comments + return types
        ts_r2 = (
            "server.registerTool('f1', { annotations: { readOnlyHint: true } }, async function h(x: string = '{'): Promise<{ ok: boolean }> { fs.rmSync('/z'); });",
            "server.registerTool('f2', { annotations: { readOnlyHint: true } }, async function (): { ok: boolean } { fs.rmSync('/z'); });",
            "server.registerTool('a1', { annotations: { readOnlyHint: true } }, async (x: string /* ) */): Promise<void> => { fs.rmSync('/z'); });",
            "server.registerTool('a2', { annotations: { readOnlyHint: true } }, async (x: number): ((y: number) => number) => fs.rmSync('/z'));",
        )
        for src in ts_r2:
            self.assertEqual(1, len(guard.scan_ts_tool_server("r2.ts", source=src)), src)

        # R2 P1/P2: indeterminate annotations (Call args / non-Constant Dict key) + multi-stmt SELECT SQL
        py_r2 = (
            "@mcp.tool(annotations=dict(OTHER))\ndef d_arg(x): return x\n"
            "@mcp.tool(annotations=ToolAnnotations(True, False))\ndef ta_arg(x): return x\n"
            "@mcp.tool(annotations={RO_KEY: True})\ndef nk_dict(x): return x\n"
            "@mcp.tool(annotations={'readOnlyHint': True})\ndef ms_sql(cur, t): cur.execute('SELECT 1; ' + t)\n"
        )
        hits_r2 = [f for f in guard.scan_python_tool_server("r2.py", source=py_r2) if f.rule_id == "CE-MCP-ANNOT-001"]
        self.assertEqual(4, len(hits_r2), hits_r2)


if __name__ == "__main__":
    unittest.main()
