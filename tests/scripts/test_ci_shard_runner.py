"""Weighted LPT shard runner: exact partition, deterministic, balanced."""

import importlib.util
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "scripts/ci/run_test_shard.py"


def load_runner():
    spec = importlib.util.spec_from_file_location("ce_run_test_shard", RUNNER)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module


class CiShardRunnerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runner = load_runner()

    def test_partition_is_complete_and_disjoint(self):
        files = self.runner.discover_files(ROOT)
        self.assertTrue(files)
        shards = self.runner.partition(files, 4)
        flat = [path for shard in shards for path in shard]
        self.assertEqual(sorted(files), sorted(flat))
        self.assertEqual(len(flat), len(set(flat)))

    def test_partition_is_deterministic(self):
        files = self.runner.discover_files(ROOT)
        self.assertEqual(self.runner.partition(files, 4), self.runner.partition(list(reversed(files)), 4), )

    def test_heaviest_files_spread_across_shards(self):
        files = self.runner.discover_files(ROOT)
        heaviest = sorted(files, key=lambda p: -self.runner.file_weight(p))[:4]
        shards = self.runner.partition(files, 4)
        homes = {next(i for i, shard in enumerate(shards) if path in shard) for path in heaviest}
        self.assertEqual({0, 1, 2, 3}, homes)

    def test_shard_files_are_one_based_and_disjoint(self):
        picked = [set(self.runner.shard_files(ROOT, i, 4)) for i in (1, 2, 3, 4)]
        self.assertEqual(set().union(*picked), set(self.runner.discover_files(ROOT)))
        for left in range(4):
            for right in range(left + 1, 4):
                self.assertFalse(picked[left] & picked[right])

    def test_verify_partition_cli_exits_zero(self):
        done = subprocess.run([sys.executable, str(RUNNER), "--verify-partition", "--total", "6"], cwd=ROOT, capture_output=True, text=True, check=False, )
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertIn("shard 6/6:", done.stdout)

    def test_verify_no_stranded_tests_cli_exits_zero(self):
        done = subprocess.run([sys.executable, str(RUNNER), "--verify-no-stranded-tests", "--total", "6"], cwd=ROOT, capture_output=True, text=True, check=False, )
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertIn("zero stranded tests:", done.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "tests" / "test_alpha.py").write_text("def test_a(): pass\n", encoding="utf-8")
            self.assertEqual([], self.runner.verify_no_stranded_tests(root, 6))

    def test_synthetic_root_discovery_and_weights(self):
        runner = self.runner
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            heavy = root / "tests/sub/test_heavy.py"
            heavy.parent.mkdir(parents=True)
            heavy.write_text("import subprocess\n" + "x = 1\n" * 50, encoding="utf-8")
            (root / "tests/test_light.py").write_text("x = 1\n", encoding="utf-8")
            (root / "tests/not_a_test.py").write_text("x = 1\n", encoding="utf-8")
            files = runner.discover_files(root)
            self.assertEqual({heavy, root / "tests/test_light.py"}, set(files))
            light = root / "tests/test_light.py"
            self.assertGreater(runner.file_weight(heavy), runner.file_weight(light))
            shards = runner.partition(files, 2)
            self.assertIn(heavy, shards[0])  # heaviest first onto shard 1

    def test_affected_shards_maps_hook_and_test_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hook_test = root / "tests/test_entry_gate.py"
            other_test = root / "tests/test_alpha.py"
            hook_test.parent.mkdir(parents=True)
            hook_test.write_text("import entry_gate\ndef test_a(): pass\n", encoding="utf-8")
            other_test.write_text("def test_b(): pass\n", encoding="utf-8")
            mapped = self.runner.affected_shards(root, ["harness/hooks/entry_gate.py"], total=2)
            all_hits = {p for paths in mapped.values() for p in paths}
            self.assertEqual({hook_test}, all_hits)

    def test_fast_harness_helpers_and_core_shared_changed(self):
        from tests.support.fast_harness import (
            LazyOverlayProxy,
            invoke_cli_inproc,
            parse_junit_durations,
            select_fast_temp_and_pycache,
        )

        fast_env = select_fast_temp_and_pycache(min_free_bytes=1)
        self.assertTrue(Path(fast_env["TMPDIR"]).is_dir())
        self.assertTrue(Path(fast_env["PYTHONPYCACHEPREFIX"]).is_dir())

        built_calls = 0

        def builder():
            nonlocal built_calls
            built_calls += 1
            return Path(fast_env["TMPDIR"])

        proxy = LazyOverlayProxy(builder)
        sub = proxy / "nested" / "file.txt"
        self.assertEqual(0, built_calls)
        _ = str(sub)
        self.assertEqual(1, built_calls)

        def fake_main(argv):
            print("ok:" + ",".join(argv))
            return 0

        rc, out, err = invoke_cli_inproc(fake_main, ["a", "b"])
        self.assertEqual((0, "ok:a,b\n", ""), (rc, out, err))

        with tempfile.TemporaryDirectory() as tmp:
            xml = Path(tmp) / "junit.xml"
            xml.write_text(
                '<testsuite><testcase classname="tests.scripts.test_alpha" file="tests/scripts/test_alpha.py" time="1.25"/></testsuite>\n',
                encoding="utf-8",
            )
            self.assertEqual({"tests/scripts/test_alpha.py": 1.25}, parse_junit_durations([xml]))
            # Classname without file attr rolls up to the owning .py file on disk.
            fake_root = Path(tmp) / "repo"
            (fake_root / "tests" / "scripts").mkdir(parents=True)
            (fake_root / "tests" / "scripts" / "test_big.py").write_text("pass\n", encoding="utf-8")
            xml_cls = Path(tmp) / "junit_cls.xml"
            xml_cls.write_text(
                '<testsuite>'
                '<testcase classname="tests.scripts.test_big.PartA" time="2.0"/>'
                '<testcase classname="tests.scripts.test_big.PartB" time="3.5"/>'
                '</testsuite>\n',
                encoding="utf-8",
            )
            self.assertEqual({"tests/scripts/test_big.py": 5.5}, parse_junit_durations([xml_cls], root=fake_root))
            # _load_shard_timings rolls up legacy <file>/<Class>.py keys too.
            timings_file = fake_root / "scripts" / "ci" / "shard_timings.json"
            timings_file.parent.mkdir(parents=True)
            timings_file.write_text(
                '{"tests/scripts/test_big/PartA.py": 2.0, "tests/scripts/test_big/PartB.py": 3.5}\n',
                encoding="utf-8",
            )
            self.assertEqual({"tests/scripts/test_big.py": 5.5}, self.runner._load_shard_timings(fake_root))

        self.assertTrue(self.runner.core_shared_changed(["installer/install_parts/00.py"]))
        self.assertFalse(self.runner.core_shared_changed(["harness/hooks/entry_gate.py"]))
        import os
        with unittest.mock.patch.dict(os.environ, {"CHAOS_ENGINE_GRAPHIFY_OUT": "/tmp/x", "TMUX_PANE": "%9", "ANTIGRAVITY_CONVERSATION_ID": "c1"}, clear=False):
            child_env = self.runner._child_pytest_env()
        self.assertNotIn("PYTHONDONTWRITEBYTECODE", child_env)
        self.assertNotIn("CHAOS_ENGINE_GRAPHIFY_OUT", child_env)
        self.assertNotIn("TMUX_PANE", child_env)
        self.assertNotIn("ANTIGRAVITY_CONVERSATION_ID", child_env)

    def test_check_generator_drift_table(self):
        import json;from scripts.ci import check_generator_drift as g;from tests.support.fast_harness import invoke_cli_inproc as run
        rs,oj="raise SystemExit('x')",["--offline","--json"]
        for fl,ov,w,rc,e in ((oj,{5:rs},"",0,("roadmap","skip")),(oj[:1],{0:rs},"replay: python3 "+g.SPECS[0][1],1,0),(oj[1:],{5:rs},"",1,("roadmap","fail")),(oj,{3:None},"",1,("harness_map","fail"))):
            with self.subTest(fl=fl,ov=ov),tempfile.TemporaryDirectory() as t:
                for i,s in enumerate(g.SPECS):
                    if(b:=ov.get(i,"pass"))is not None:p=Path(t)/s[1];p.parent.mkdir(parents=True,exist_ok=True);p.write_text(b+"\n")
                got,out,err=run(g.main,["--root",t,*fl]);self.assertEqual(rc,got,out+err)
                if w:self.assertIn(w,out)
                if e:self.assertEqual(e[1],{r["name"]:r["status"]for r in json.loads(out)["results"]}[e[0]])
        self.assertEqual(2,run(g.main,["--root",str(ROOT/"no-dir")])[0])

    def test_concurrent_two_worktree_isolation(self):
        import os,shutil,site;py=sys.executable if importlib.util.find_spec("pytest") else shutil.which("python3");self.assertIsNotNone(py)
        ks=("CHAOS_ENGINE_STATE_DIR","XDG_STATE_HOME","HOME","TMPDIR");ub=site.getuserbase()
        with tempfile.TemporaryDirectory() as t:
            top,ps=Path(t).resolve(),[];src=top/"s";src.mkdir();(src/"k").write_text("0")
            for a,b in("ab","ba"):
                ds=[top/a/str(i)for i in range(5)];(ds[0]/"tests").mkdir(parents=True)
                (ds[0]/f"tests/test_{a}.py").write_text(f"import os,pathlib as P\ndef test_i():\n assert not any(k in os.environ for k in('CHAOS_ENGINE_GRAPHIFY_OUT','TMUX_PANE','ANTIGRAVITY_CONVERSATION_ID'))\n for k in {(*ks,'PYTHONPYCACHEPREFIX')!r}:\n  p=P.Path(os.environ[k]);p.mkdir(parents=True,exist_ok=True);assert not p.is_relative_to(P.Path({src.as_posix()!r}))and not p.is_relative_to(P.Path({(top/b).as_posix()!r}));(p/'{a}').write_text('{a}')\n")
                ps.append(subprocess.Popen([py,str(RUNNER),"--root",str(ds[0]),"--worktree-isolated","--shard","1","--total","1"],env={**os.environ,**dict(zip(ks,map(str,ds[1:]))),"PYTHONUSERBASE":ub,"PYTHONPYCACHEPREFIX":str(ds[4]/"r"),"CHAOS_ENGINE_GRAPHIFY_OUT":"/x","TMUX_PANE":"%1","ANTIGRAVITY_CONVERSATION_ID":"c"},stdout=-1,stderr=-1,text=True))
            for p in ps:o,e=p.communicate(30);self.assertEqual(0,p.returncode,o+e)
            self.assertEqual(["k"],[p.name for p in src.iterdir()])
            for a,b in("ab","ba"):
                for i in range(1,5):ns={p.name for p in(top/a/str(i)).iterdir()};self.assertIn(a,ns);self.assertNotIn(b,ns)


if __name__ == "__main__":
    unittest.main()
