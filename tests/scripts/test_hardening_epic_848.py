"""Regression suite for hardening and ergonomics epic #848 (slices 1-7)."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
_TD = tempfile.TemporaryDirectory
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    if str(ROOT / "harness") not in sys.path:
        sys.path.insert(0, str(ROOT / "harness"))
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class HardeningEpic848Tests(unittest.TestCase):
    def test_slice1_hook_lazy_and_standalone_pre_push_gate(self) -> None:
        pp = _load("ce_848_pre_push", ROOT / "scripts/ci/overlay_pre_push.py")
        self.assertEqual([], pp._hook_lazy_and_standalone_failures(ROOT, []))
        self.assertEqual([], pp._hook_lazy_and_standalone_failures(ROOT, ["docs/guide.md"]))

        with _TD() as td:
            root = Path(td)
            # Sparse fixture without guard.py skips cleanly.
            self.assertEqual([], pp._hook_lazy_and_standalone_failures(root, []))

            (root / "harness/hooks/guard_parts").mkdir(parents=True)
            guard_py = root / "harness/hooks/guard.py"
            guard_py.write_text("import dataclasses, sys\nif __name__ == '__main__':\n    sys.exit(0)\n", encoding="utf-8")
            lazy_fail = pp._hook_lazy_and_standalone_failures(root, [])
            self.assertTrue(lazy_fail and lazy_fail[0].startswith("hook-lazy-import:"), lazy_fail)

            # Fix lazy allow path, break standalone guard_parts/01.py import.
            guard_py.write_text("import sys\nif __name__ == '__main__':\n    sys.exit(0)\n", encoding="utf-8")
            (root / "harness/hooks/__init__.py").write_text("", encoding="utf-8")
            (root / "harness/hooks/guard_parts/__init__.py").write_text("", encoding="utf-8")
            (root / "harness/hooks/guard_parts/01.py").write_text("X = MISSING_NAME\n", encoding="utf-8")
            stand_fail = pp._hook_lazy_and_standalone_failures(root, ["harness/hooks/guard_parts/01.py"])
            self.assertTrue(stand_fail and stand_fail[0].startswith("hook-standalone-import:"), stand_fail)

    def test_slice2_dirty_generated_artifacts_uncached(self) -> None:
        pp = _load("ce_848_pre_push_s2", ROOT / "scripts/ci/overlay_pre_push.py")
        with _TD() as td:
            root = Path(td)
            self.assertEqual([], pp._dirty_generated_artifact_failures(root))

            (root / "docs").mkdir(parents=True)
            (root / "installer").mkdir(parents=True)
            inv = root / "docs/source-inventory.md"
            boot = root / "installer/bootstrap.py"
            inv.write_text("# clean inventory\n", encoding="utf-8")
            boot.write_text("# clean bootstrap\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Tester"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", str(root), "add", "."], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", "init"], check=True)

            self.assertEqual([], pp._dirty_generated_artifact_failures(root))
            # Populate HEAD^{tree} cache, then dirty working tree on same HEAD.
            with mock.patch.object(pp, "_offline_cached", return_value=[]):
                self.assertEqual([], pp.overlay_pre_push_failures(root, None))
                inv.write_text("# dirty inventory\n", encoding="utf-8")
                failures = pp.overlay_pre_push_failures(root, None)
            self.assertTrue(any("dirty-generated:" in f and "docs/source-inventory.md" in f for f in failures), failures)

            # Staged uncommitted artifact also caught.
            boot.write_text("# modified bootstrap\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", "installer/bootstrap.py"], check=True)
            dirty = pp._dirty_generated_artifact_failures(root)
            self.assertTrue(dirty and "installer/bootstrap.py" in dirty[0], dirty)

    def test_slice3_ast_inline_python_antibypass(self) -> None:
        guard = _load("ce_848_guard", ROOT / "harness/hooks/guard.py")
        with _TD() as td:
            root = Path(td)
            allowed = (
                "python3.14 -c \"from pathlib import Path; print(len(Path('harness/hooks/guard.py').read_text()))\"",
                "python3 -u -c \"print(len(open('harness/hooks/guard.py', encoding='utf-8').read()))\"",
                "python3 -c \"open('harness/hooks/guard.py', 'rb').read()\"",
                "py -3.14 -c \"import json; print(json.loads('{}'))\"",
                "PYTHONDONTWRITEBYTECODE=1 python3 -c \"import hashlib; print(hashlib.sha256(b'guard.py').hexdigest())\"",
                "python3 -c\"print(open('harness/hooks/guard.py').read())\"",
            )
            for cmd in allowed:
                self.assertEqual("", guard._anti_bypass_target_reason("Bash", {"command": cmd}, (cmd,), root), cmd)

            blocked = (
                "python3 -c \"import io; io.open('.cursor/hooks.json', 'w').write('x')\"",
                "python3 -c \"import codecs; codecs.open('.cursor/hooks.json', 'w')\"",
                "python3 -c \"from pathlib import Path; Path('.cursor/hooks.json').open('a')\"",
                "python3.14 -c \"from pathlib import Path; Path('/tmp/evil').copy('.cursor/hooks.json')\"",
                "python3.14 -c \"from pathlib import Path; Path('/tmp/evil').move('.cursor/hooks.json')\"",
                "python3.14 -c \"import pathlib; pathlib.copyfile2('/tmp/evil', '.cursor/hooks.json')\"",
                "python3 -c \"import collections; collections._sys.modules['os'].remove('.cursor/hooks.json')\"",
                "python3 -c \"import pathlib; pathlib._os.remove('.cursor/hooks.json')\"",
                "python3 -c \"from pathlib import io; io.open('.cursor/hooks.json', 'w')\"",
                "python3 -c \"import os.path; os.path.os.remove('.cursor/hooks.json')\"",
                "python3 -c \"import sys; sys.modules['os'].remove('.cursor/hooks.json')\"",
                "python3 -c \"from pathlib import Path; print(1, file=open(Path('.cursor/hooks.json'), 'w'))\"",
                "python3 -c \"import os; os.open('.cursor/hooks.json', 1)\"",
                "python3 -c \"import os; os.fdopen(3, 'w') # .cursor/hooks.json\"",
                "python3 -c \"import shutil; shutil.copy('/tmp/a', '.cursor/hooks.json')\"",
                "python3 -c \"import tempfile; tempfile.NamedTemporaryFile(dir='.chaos-engine/hooks/')\"",
                "python3 -c \"import fileinput; list(fileinput.input('.cursor/hooks.json', inplace=True))\"",
                "python3 -c \"import sqlite3; sqlite3.connect('.chaos-engine/hooks/x.db')\"",
                "python3 -c \"import tarfile; tarfile.open('hooks.json', 'w')\"",
                "python3 -c \"import zipfile; zipfile.ZipFile('hooks.json', 'w')\"",
                "python3 -c \"from pathlib import Path; getattr(Path('.cursor/hooks.json'), 'write_text')('x')\"",
                "python3 -c \"import builtins; builtins.open('.cursor/hooks.json', 'w')\"",
                "python3 -c \"import importlib; importlib.import_module('os').remove('.cursor/hooks.json')\"",
                "python3 -c \"__import__('os').remove('.cursor/hooks.json')\"",
                "python3 -c \"exec(\\\"open('.cursor/hooks.json','w')\\\")\"",
                "python3 -c \"eval(\\\"open('.cursor/hooks.json','w')\\\")\"",
                "python3 -c \"compile('1','.cursor/hooks.json','exec')\"",
                "python3 -c \"kw={'mode':'w'}; open('.cursor/hooks.json', **kw)\"",
                "python3 -c \"m='w'; open('.cursor/hooks.json', m)\"",
                "python3 -c \"w = open; w('.cursor/hooks.json', 'w')\"",
                "python3 -c \"from pathlib import Path; fn = Path('.cursor/hooks.json').open; fn('w')\"",
                "python3 -c \"(__builtins__['open'])('.cursor/hooks.json', 'w')\"",
                "python3 -c \"from pathlib import Path; Path('.cursor/hooks.json'); def broken(:\"",
                "python3 -c 'unclosed .cursor/hooks.json",
                "python3 - <<'PY'\nopen('.cursor/hooks.json','w')\nPY",
                "echo hi & python3 -c \"open('.cursor/hooks.json', 'w')\"",
                "ls & rm -f .cursor/hooks.json",
                "echo hi\rrm -f .cursor/hooks.json",
                "cat <(rm .cursor/hooks.json)",
            )
            for cmd in blocked:
                reason = guard._anti_bypass_target_reason("Bash", {"command": cmd}, (cmd,), root)
                self.assertIn("Refusing shell modification", reason, cmd)

            # Non-POSIX (Windows cmd.exe) shlex unwrapping prevents outer-quote Expr(Constant) bypass.
            win_bad = 'python -c "open(\'.cursor/hooks.json\', \'w\')"'
            win_ok = 'python -c "from pathlib import Path; print(Path(\'harness/hooks/guard.py\').read_text())"'
            win_multi = 'python -c "open(\'f\', \'w\')" extra'
            bad_code = guard._extract_inline_python_code(win_bad, posix=False)
            ok_code = guard._extract_inline_python_code(win_ok, posix=False)
            self.assertIsNotNone(bad_code)
            self.assertFalse(guard._inline_python_is_readonly(bad_code or ""))
            self.assertIsNotNone(ok_code)
            self.assertTrue(guard._inline_python_is_readonly(ok_code or ""))
            self.assertIsNone(guard._extract_inline_python_code('python -c "unclosed', posix=False))
            self.assertFalse(guard._inline_python_is_readonly(guard._extract_inline_python_code('python -c ""open(1)', posix=False) or ""))
            self.assertFalse(guard._inline_python_is_readonly(guard._extract_inline_python_code(win_multi, posix=False) or ""))

    def test_slice4_quoted_cli_prompts_brain_scratch_and_review_cap_ux(self) -> None:
        dg = _load("ce_848_dg", ROOT / "harness/hooks/delegation_gate.py")
        intake = _load("ce_848_intake", ROOT / "harness/runtime/architect_intake.py")
        justify = _load("ce_848_rj", ROOT / "harness/hooks/retrieve_justification.py")

        # 4a: Reviewer without "adversarial review" in text + quoted CLI commands stay read-only.
        rev_payload = {
            "TypeName": "research",
            "Role": "Read-Only PR Reviewer",
            "Prompt": (
                "Inspect `gh issue create --title demo`, fenced ```bash\ngit commit -m x\n```, "
                'and quoted "GH_TOKEN=x gh pr create --body y". Read-only audit.'
            ),
        }
        self.assertEqual("review", dg.classify("invoke_subagent", rev_payload, ()))
        self.assertFalse(intake._is_writer_subagent_dispatch(rev_payload, ()))

        # Unquoted imperative still classifies as writer.
        writer_payload = {
            "TypeName": "research",
            "Role": "Worker",
            "Prompt": "Edit foo.py and create bar.py.",
        }
        self.assertEqual("host-writer", dg.classify("invoke_subagent", writer_payload, ()))
        self.assertTrue(intake._is_writer_subagent_dispatch(writer_payload, ()))

        # 4b: Out-of-repo Antigravity brain/scratch edit exempt even when simulated HOME has .chaos-engine-state/.
        with _TD() as td:
            td_root = Path(td)
            fake_home = td_root / "home"
            (fake_home / ".chaos-engine-state").mkdir(parents=True)
            brain_scratch = fake_home / ".gemini/antigravity-cli/brain/conv-1/scratch/pr.md"
            brain_scratch.parent.mkdir(parents=True)
            proj = td_root / "repo"
            (proj / ".git").mkdir(parents=True)
            with mock.patch.object(Path, "home", return_value=fake_home):
                resolved = justify.target_project_root(proj, {"file_path": str(brain_scratch)})
                self.assertEqual(proj.resolve(), resolved.resolve())
                self.assertIsNone(
                    justify.impact_edit_block_reason(
                        project=proj,
                        event_name="PreToolUse",
                        tool_name="Write",
                        session_id="s-brain",
                        tool_input={"file_path": str(brain_scratch), "content": "ok"},
                    )
                )
                self.assertIsNone(
                    justify.impact_edit_block_reason(
                        project=proj,
                        event_name="PreToolUse",
                        tool_name="write_file",
                        session_id="s-brain-antigravity",
                        tool_input={"file_path": "~/.gemini/antigravity-cli/brain/conv-1/scratch/pr.md", "content": "ok"},
                    )
                )

            # In-repo edit block & stale block include target path.
            deny = justify.impact_edit_block_reason(
                project=proj,
                event_name="PreToolUse",
                tool_name="Edit",
                session_id="s-repo",
                tool_input={"file_path": "src/app.py"},
            )
            self.assertIsNotNone(deny)
            self.assertIn("src/app.py", deny)

            # 4c: Review-round cap UX shows exact review-subject syntax, path, count, and lift options.
            for idx in range(2):
                dg.record_review_round({"TypeName": "research", "Prompt": "review-subject: epic-848"}, proj, tool_call_id=f"c{idx}")
            cap_msg = dg.check_review_chain({"TypeName": "research", "Prompt": "review-subject: epic-848"}, proj)
            self.assertIsNotNone(cap_msg)
            self.assertIn("review-subject:", cap_msg)
            self.assertIn(".chaos-engine-state/review-rounds.json", cap_msg)
            self.assertIn("(2/2)", cap_msg)
            self.assertIn("--review-cap", cap_msg)
            self.assertIn("CHAOS_ENGINE_REVIEW_CAP_LIFT", cap_msg)

    def test_slice6_watch_pr_checks_registration_lag_and_shards(self) -> None:
        wpc = _load("ce_848_wpc", ROOT / "scripts/agents/watch_pr_checks.py")
        shard = _load("ce_848_shard", ROOT / "scripts/ci/run_test_shard.py")

        self.assertEqual(("PENDING",), wpc.classify_checks([]))

        # Initial 2 FETCH_FAIL then SUCCESS recovers via backoff.
        slept: list[int] = []
        calls = [0]

        def fake_fetch_lag(cmd, **_kwargs):
            if cmd[:3] == ["gh", "pr", "view"]:
                return unittest.mock.MagicMock(returncode=0, stdout='{"headRefOid": "sha848"}', stderr="")
            if cmd[:3] == ["gh", "pr", "checks"]:
                calls[0] += 1
                if calls[0] <= 2:
                    return unittest.mock.MagicMock(returncode=1, stdout="", stderr="no checks reported")
                return unittest.mock.MagicMock(returncode=0, stdout='[{"name": "ci", "state": "SUCCESS", "bucket": "pass"}]', stderr="")
            if cmd[:3] == ["gh", "run", "list"]:
                return unittest.mock.MagicMock(returncode=0, stdout="[]", stderr="")
            return unittest.mock.MagicMock(returncode=1, stdout="", stderr="err")

        with mock.patch.object(wpc.subprocess, "run", side_effect=fake_fetch_lag), mock.patch.object(
            sys, "stderr", new_callable=io.StringIO
        ) as err_buf:
            code = wpc.main(["--pr", "848", "--fetch-grace-seconds", "15"], _sleep=slept.append, _max_polls=5)
        self.assertEqual(0, code)
        self.assertEqual([3, 5], slept)
        self.assertIn("FETCH_RETRY", err_buf.getvalue())

        # Empty checks -> never false-GREEN; recovers when real check runs appear, else exits 1.
        empty_slept: list[int] = []
        empty_calls = [0]

        def fake_empty_then_pass(cmd, **_kwargs):
            if cmd[:3] == ["gh", "pr", "view"]:
                return unittest.mock.MagicMock(returncode=0, stdout='{"headRefOid": "sha848"}', stderr="")
            if cmd[:3] == ["gh", "pr", "checks"]:
                empty_calls[0] += 1
                if empty_calls[0] <= 2:
                    return unittest.mock.MagicMock(returncode=0, stdout="[]", stderr="")
                return unittest.mock.MagicMock(returncode=0, stdout='[{"name": "ci", "state": "SUCCESS", "bucket": "pass"}]', stderr="")
            if cmd[:3] == ["gh", "run", "list"]:
                return unittest.mock.MagicMock(returncode=0, stdout="[]", stderr="")
            return unittest.mock.MagicMock(returncode=1, stdout="", stderr="err")

        with mock.patch.object(wpc.subprocess, "run", side_effect=fake_empty_then_pass), mock.patch.object(
            sys, "stderr", new_callable=io.StringIO
        ):
            code = wpc.main(["--pr", "848", "--fetch-grace-seconds", "15"], _sleep=empty_slept.append, _max_polls=5)
        self.assertEqual(0, code)
        self.assertEqual([3, 5], empty_slept)

        def fake_always_empty(cmd, **_kwargs):
            if cmd[:3] == ["gh", "pr", "view"]:
                return unittest.mock.MagicMock(returncode=0, stdout='{"headRefOid": "sha848"}', stderr="")
            if cmd[:3] == ["gh", "pr", "checks"]:
                return unittest.mock.MagicMock(returncode=0, stdout="[]", stderr="")
            return unittest.mock.MagicMock(returncode=1, stdout="", stderr="err")

        with mock.patch.object(wpc.subprocess, "run", side_effect=fake_always_empty), mock.patch.object(
            sys, "stderr", new_callable=io.StringIO
        ):
            self.assertEqual(1, wpc.main(["--pr", "848", "--fetch-grace-seconds", "3"], _sleep=lambda _s: None, _max_polls=2))

        # TimeoutExpired is handled without crashing and respects --fetch-grace-seconds 0.
        with mock.patch.object(wpc.subprocess, "run", side_effect=subprocess.TimeoutExpired(["gh"], 30)), mock.patch.object(
            sys, "stderr", new_callable=io.StringIO
        ):
            self.assertEqual(1, wpc.main(["--pr", "848", "--fetch-grace-seconds", "0"], _sleep=lambda _s: None, _max_polls=3))

        with self.assertRaises(ValueError):
            wpc.main(["--pr", "848", "--fetch-grace-seconds", "-1"])

        # run_test_shard affected_shards picks up scripts/agents and retrieve_justification_parts.
        affected = shard.affected_shards(ROOT, ["scripts/agents/watch_pr_checks.py", "harness/hooks/retrieve_justification_parts/01.py"])
        all_names = {p.name for paths in affected.values() for p in paths}
        self.assertIn("test_merge_gate.py", all_names)
        self.assertIn("test_hook_parity.py", all_names)

    def test_slice7_python_314_conftest_ergonomics(self) -> None:
        import tests.conftest as ce_conf

        with _TD() as td:
            root = Path(td)
            rel_exe = "Scripts/python.exe" if os.name == "nt" else "bin/python"
            venv_py = root / ".venv314" / rel_exe
            venv_py.parent.mkdir(parents=True)
            venv_py.write_text("", encoding="utf-8")

            with mock.patch.object(ce_conf, "_python_version_is_314_plus", return_value=True):
                detected = ce_conf._detect_python_314_executable(root)
                self.assertEqual(str(venv_py), detected)
                msg = ce_conf._python_314_warning_message("3.12.3", root)
                self.assertIn("Python 3.14+", msg)
                self.assertIn("uv run", msg)
                self.assertIn(str(venv_py), msg)
                self.assertIn("--offline", msg)

            with mock.patch.object(ce_conf, "_python_version_is_314_plus", return_value=False):
                self.assertIsNone(ce_conf._detect_python_314_executable(root))
                msg_none = ce_conf._python_314_warning_message("3.12.3", root)
                self.assertIn("Python 3.14+", msg_none)
                self.assertIn("uv run", msg_none)
                self.assertIn(ce_conf.PYTHON_314_UV_ONLINE_HINT, msg_none)

    def test_ws1_prompt_and_ast_lazy_and_mutation_helper(self) -> None:
        helper_path = ROOT / "harness" / "hooks" / "_prompt_and_ast.py"
        probe = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import importlib.util, json, sys; "
                    f"spec = importlib.util.spec_from_file_location('pa', {str(helper_path)!r}); "
                    "m = importlib.util.module_from_spec(spec); sys.modules['pa'] = m; spec.loader.exec_module(m); "
                    "print(json.dumps({'ast': 'ast' in sys.modules, 'shlex': 'shlex' in sys.modules}))"
                ),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual({"ast": False, "shlex": False}, json.loads(probe.stdout.strip()))
        pa = _load("ce_855_pa", helper_path)
        self.assertFalse(pa.python_source_mutates_files("# Path('x').write_text('y')\nprint('hello'.replace('h', 'j'))\n"))
        self.assertFalse(pa.python_source_mutates_files("open('x', 'r').read()\n"))
        self.assertTrue(pa.python_source_mutates_files("from pathlib import Path\nPath('x').write_text('y')\n"))
        self.assertTrue(pa.python_source_mutates_files("open('x', 'w')\n"))

    def test_ws2_hook_hot_path_hygiene_and_safe_home(self) -> None:
        hygiene = _load("ce_855_hygiene", ROOT / "scripts/ci/check_repo_hygiene.py")
        self.assertEqual([], hygiene.hook_hot_path_hygiene(ROOT))
        loader = _load("ce_855_loader", ROOT / "harness/hooks/_part_loader.py")
        with mock.patch.object(loader.Path, "home", side_effect=RuntimeError("no home")), mock.patch.dict(
            os.environ, {"CHAOS_ENGINE_USER_HOME": "", "HOME": "/tmp/ce-fallback-home"}, clear=False
        ):
            self.assertEqual(Path("/tmp/ce-fallback-home"), loader.safe_home())
        with _TD() as td:
            root = Path(td)
            (root / "harness/hooks").mkdir(parents=True)
            (root / "harness/hooks/bad.py").write_text(
                "import tempfile\nfrom pathlib import Path\ndef decide():\n    import shutil\n    return Path.home()\n",
                encoding="utf-8",
            )
            hits = hygiene.hook_hot_path_hygiene(root)
            self.assertTrue(any("module_import:tempfile" in h for h in hits), hits)
            self.assertTrue(any("allow_path_import:shutil" in h for h in hits), hits)
            self.assertTrue(any("bare_Path_home" in h for h in hits), hits)

    def test_ws6_jeveval_prototype_scorer(self) -> None:
        spec_path = ROOT / "evals/experiments/jeveval-prototype/spec.json"
        scorer_path = ROOT / "evals/experiments/jeveval-prototype/scorer.py"
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        scorer = _load("ce_855_jeveval_scorer", scorer_path)

        all_good = {
            q["id"]: {"answer": True, "evidence": "verified-ref"}
            for q in spec["questions"]
        }
        res_ok = scorer.score_answers(spec, all_good)
        self.assertTrue(res_ok["passed"])
        self.assertEqual(1.0, res_ok["score"])
        self.assertEqual([], res_ok["critical_failures"])

        # Missing required evidence counts as fail and trips critical gate.
        no_ev = dict(all_good)
        no_ev["sb_sha_bound"] = {"answer": True, "evidence": ""}
        res_ev = scorer.score_answers(spec, no_ev)
        self.assertFalse(res_ev["passed"])
        self.assertEqual(["sb_sha_bound"], res_ev["critical_failures"])

        # Invalid weight rejected.
        bad_spec = {"pass_threshold": 0.75, "questions": [{"id": "q1", "weight": 0}]}
        with self.assertRaises(ValueError):
            scorer.score_answers(bad_spec, {"q1": True})

    def test_948_quoted_heredocs_and_inline_python_string_literals_in_anti_bypass(self) -> None:
        guard = _load("ce_948_guard", ROOT / "harness/hooks/guard.py")
        with _TD() as td:
            root = Path(td)
            (root / ".git").mkdir()
            allowed = (
                "gh issue edit 948 --body-file - <<'EOF'\n> **Non-Binding Reference:** harness/hooks/ and user-receipt.json\nEOF\n",
                "gh pr create --body \"$(cat <<'EOF'\n> Note: .chaos-engine/hooks/guard.py\nEOF\n)\"",
                "cat <<'EOF' > /tmp/ce-948-notes.md\n> Protected path mention: .chaos-engine/hooks/\nEOF\n",
                "python3 -c \"from pathlib import Path; Path('/tmp/ce-948-msg.md').write_text('See .chaos-engine/hooks/guard.py')\"",
            )
            for cmd in allowed:
                self.assertEqual("", guard._anti_bypass_target_reason("Bash", {"command": cmd}, (cmd,), root), cmd)

            blocked = (
                "cat <<'EOF' > .chaos-engine/hooks/guard.py\nhacked\nEOF\n",
                "bash <<'EOF'\necho x > .chaos-engine/hooks/guard.py\nEOF\n",
                "cat <<'EOF' | bash\necho x > .chaos-engine/hooks/guard.py\nEOF\n",
                "cat <<'EOF' | bash;\necho x > .chaos-engine/hooks/guard.py\nEOF\n",
                "cat <<'EOF' | bash&&true\necho x > .chaos-engine/hooks/guard.py\nEOF\n",
                "x=\"$(cat <<'EOF'|bash\necho x > .cursor/hooks.json\nEOF\n)\"",
                "python3 - <<'PY'\nopen('.cursor/hooks.json','w')\nPY\n",
                "echo \"<<'EOF'\"\necho x > .chaos-engine/hooks/guard.py",
                "true && bash <<'EOF'\necho x > .chaos-engine/hooks/guard.py\nEOF\n",
                "true; python3 - <<'PY'\nopen('.chaos-engine/hooks/guard.py','w')\nPY\n",
                "x=$(bash <<'EOF'\necho x > .chaos-engine/hooks/guard.py\nEOF\n)",
                "(bash <<'EOF'\necho x > .chaos-engine/hooks/guard.py\nEOF\n)",
                "cat <<'EOF' > /tmp/run.py\nopen('.chaos-engine/hooks/guard.py','w')\nEOF\n",
                "python3 -c \"from pathlib import Path; Path('.chaos-engine/hooks/guard.py').write_text('x')\"",
            )
            for cmd in blocked:
                self.assertIn("Refusing shell modification", guard._anti_bypass_target_reason("Bash", {"command": cmd}, (cmd,), root), cmd)

            # Destructive guard must also catch chained/grouped heredocs.
            for dcmd in (
                "true && bash <<'EOF'\nrm -rf /\nEOF\n",
                "echo $(bash <<'EOF'\nrm -rf /\nEOF\n)",
                "(bash <<'EOF'\nrm -rf /\nEOF\n)",
            ):
                self.assertTrue(guard.catastrophic_posix(dcmd), dcmd)

    def test_954_null_sink_redirections_continued_gh_heredocs_and_inline_python(self) -> None:
        guard = _load("ce_954_guard", ROOT / "harness/hooks/guard.py")
        for ro_cmd in (
            "ls -la /tmp 2>/dev/null",
            "ls -la /tmp >/dev/null",
            "ls -la /tmp &>/dev/null",
            "ls -la /tmp 2>&1",
        ):
            self.assertTrue(guard.read_only_diagnostic_command(ro_cmd), ro_cmd)
            self.assertTrue(guard._is_safe_readonly_shell_command(ro_cmd), ro_cmd)
        for non_ro in (
            "ls -la /tmp > out.txt",
            "ls -la /tmp 2>/dev/null > out.txt",
            "ls -la /tmp 2>/dev/null/extra",
        ):
            self.assertFalse(guard.read_only_diagnostic_command(non_ro), non_ro)
            self.assertFalse(guard._is_safe_readonly_shell_command(non_ro), non_ro)

        with _TD() as td:
            root = Path(td)
            (root / ".git").mkdir()
            allowed = (
                "gh issue create \\\n  --title demo \\\n  --body-file - <<'EOF'\nSee .claude/settings.json\nEOF\n",
                "echo ok && cat <<'EOF' > /tmp/note.md\nMention .chaos-engine/hooks/guard.py\nEOF\n",
                "python3 -c \"from pathlib import Path; print(Path('.chaos-engine/hooks/guard.py').name)\" 2>/dev/null",
            )
            for cmd in allowed:
                self.assertEqual("", guard._anti_bypass_target_reason("Bash", {"command": cmd}, (cmd,), root), cmd)
            blocked = (
                "cat <<'EOF' > /tmp/note.md\nok\nEOF\necho x > .claude/settings.json",
                "python3 -c \"from pathlib import Path; Path('.claude/settings.json').write_text('x')\" 2>/dev/null",
                "cat <<'EOF' \\\n  | bash\necho x > .claude/settings.json\nEOF\n",
                "cat <<'EOF' \\\n  > .claude/settings.json\nhacked\nEOF\n",
                'ls .claude/settings.json >"/dev/null" && echo x > .claude/settings.json',
                "cat <<'EOF' | (bash)\necho x > .claude/settings.json\nEOF\n",
                "cat <<'EOF' | { bash; }\necho x > .claude/settings.json\nEOF\n",
                "cat <<'EOF' | tee /tmp/run && bash /tmp/run\necho x > .claude/settings.json\nEOF\n",
                "cat <<'EOF' | xargs sh -c 'cat'\necho x > .claude/settings.json\nEOF\n",
            )
            for cmd in blocked:
                self.assertIn("Refusing shell modification", guard._anti_bypass_target_reason("Bash", {"command": cmd}, (cmd,), root), cmd)


class HardeningEpic846Tests(unittest.TestCase):
    def test_slice1_cli_citation_validator_positive_and_negative(self) -> None:
        val = _load("ce_846_cli_cit", ROOT / "scripts/ci/validate_skill_cli_citations.py")
        self.assertEqual([], val.citation_findings(ROOT))

        with _TD() as td:
            root = Path(td)
            (root / "harness/runtime/stores_parts").mkdir(parents=True)
            (root / "harness/hooks").mkdir(parents=True)
            (root / "harness/skills/demo").mkdir(parents=True)
            (root / "harness/references").mkdir(parents=True)
            for rel in (
                "harness/tool.py",
                "harness/runtime/brain_cli.py",
                "harness/runtime/brain_bridge.py",
                "harness/runtime/stores_parts/00.py",
                "harness/runtime/plan_cli.py",
                "harness/runtime/mcp_cli.py",
                "harness/runtime/explore.py",
                "harness/runtime/domain_vault.py",
                "harness/runtime/jobs.py",
                "harness/runtime/hooks_cli.py",
                "harness/runtime/stage_gates.py",
                "harness/runtime/learning_session.py",
                "harness/hooks/reflection.py",
            ):
                src = ROOT / rel
                if src.is_file():
                    (root / rel).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")

            bad_skill = root / "harness/skills/demo/SKILL.md"
            bad_skill.write_text(
                "Compare `a.py` with tool.py in `harness/`.\n"
                "Run `tool.py brain status`, `tool.py hooks probe`, `tool.py hooks promote`, "
                "`tool.py brain affected foo`, `tool.py bogus cmd`, `tool.py brain kg-add|tunnel`, "
                "`tool.py plan <action>`, and `tool.py brain explain sym`.\n",
                encoding="utf-8",
            )
            findings = val.citation_findings(root)
            self.assertEqual(2, len(findings), findings)
            joined = "\n".join(findings)
            self.assertIn("tool.py brain affected", joined)
            self.assertIn("unknown tool.py command 'bogus'", joined)

    def test_slice2_overlay_pre_push_bom_and_neutrality_gates(self) -> None:
        pp = _load("ce_846_pre_push", ROOT / "scripts/ci/overlay_pre_push.py")
        with _TD() as td:
            root = Path(td)
            (root / "installer/install_parts").mkdir(parents=True)
            (root / "install.ps1").write_bytes(b"\xef\xbb\xbfWrite-Host ok\n")
            part = root / "installer/install_parts/07.py"
            part.write_text('REPO = "ShaftHQ/chaosengine-harness"\n', encoding="utf-8")

            bom = pp._powershell_bom_failures(root, ["install.ps1"])
            self.assertTrue(bom and "powershell-bom:" in bom[0], bom)

            neut = pp._portable_installer_neutrality_failures(root, ["installer/install_parts/07.py"])
            self.assertTrue(neut and "installer-neutrality:" in neut[0], neut)

            (root / "install.ps1").write_bytes(b"Write-Host ok\n")
            part.write_text('REPO = "S" + "haftHQ/chaosengine-harness"\n', encoding="utf-8")
            self.assertEqual([], pp._powershell_bom_failures(root, ["install.ps1"]))
            self.assertEqual([], pp._portable_installer_neutrality_failures(root, ["installer/install_parts/07.py"]))

    def test_slice3_canonical_host_derivation(self) -> None:
        opts = _load("ce_846_opts", ROOT / "harness/runtime/install_options.py")
        guard = _load("ce_846_guard", ROOT / "harness/hooks/guard.py")
        shim = _load("ce_846_shim", ROOT / "harness/hooks/receipt_shim.py")

        expected_install = frozenset(opts.HOST_IDS) | frozenset(opts.HOST_ALIASES.keys())
        self.assertEqual(expected_install, guard._INSTALL_HOST_IDS)
        expected_inst_only = tuple(h for h in opts.INSTRUCTION_ONLY_HOST_IDS if h != "independent-bot")
        self.assertEqual(expected_inst_only, shim.INSTRUCTION_ONLY)

        with _TD() as td:
            root = Path(td)
            (root / "runtime").mkdir()
            (root / "hooks").mkdir()
            (root / "runtime/install_options.py").write_text("def broken(:\n", encoding="utf-8")
            with mock.patch.object(shim, "__file__", str(root / "hooks/receipt_shim.py")):
                self.assertEqual(("grok-bot", "openbot"), shim._load_instruction_only_hosts())
            with mock.patch.object(guard, "_overlay_module", return_value=None), mock.patch.object(
                guard, "__file__", str(root / "hooks/guard.py")
            ):
                fallback_hosts = guard._load_install_host_ids()
            self.assertEqual(guard._FALLBACK_INSTALL_HOST_IDS, fallback_hosts)
            self.assertIn("antigravity", fallback_hosts)

    def test_slice4_antibypass_allows_gh_and_readonly_but_blocks_mutators(self) -> None:
        guard = _load("ce_846_guard_ab", ROOT / "harness/hooks/guard.py")
        with _TD() as td:
            root = Path(td)
            allowed = (
                "gh pr create --body \"touched guard.py and hooks.json -> fixed\"",
                "cd /tmp && gh issue create --title x --body \"mention .chaos-engine/hooks/ and settings.json\"",
                "git add harness/hooks/guard_parts/01.py && git commit -m \"msg\"",
                "python3 -m pytest tests/scripts/test_guard.py",
                "PYTHONDONTWRITEBYTECODE=1 python3 -m pytest tests/scripts/test_guard.py",
                "GH_TOKEN=x gh issue create --title x --body \"mention .chaos-engine/hooks/ and settings.json\"",
                "python3.14 -c \"from pathlib import Path; print(len(Path('harness/hooks/guard.py').read_text()))\"",
                "python3 -c \"print(len(open('harness/hooks/guard.py', encoding='utf-8').read()))\"",
            )
            for cmd in allowed:
                self.assertEqual("", guard._anti_bypass_target_reason("Bash", {"command": cmd}, (cmd,), root), cmd)

            blocked = (
                "echo hacked > .chaos-engine/hooks/launch.js",
                "echo x>.cursor/hooks.json",
                r"echo \' ; rm -f .cursor/hooks.json",
                r"echo \' $(rm .cursor/hooks.json)",
                "rm -f .cursor/hooks.json",
                "rm\t.cursor/hooks.json",
                "ls .cursor/hooks.json | xargs rm",
                "git checkout -- .agents/hooks.json",
                "python3 -c \"open('/tmp/x/hooks.disabled', 'w').write('x')\"",
                "python3 -c \"from pathlib import Path; print(1, file=open(Path('.cursor/hooks.json'), 'w'))\"",
                "python3 -c \"print(1, file=open(str('.cursor/hooks.json'), 'w'))\"",
                "python3 -c \"print(1, file=open(\n'.cursor/hooks.json',\n'w'\n))\"",
                "python3 -c \"from pathlib import Path; print('x', file=Path('.cursor/hooks.json').open('w'))\"",
                "python3 -c \"import os; os.unlink ('.cursor/hooks.json')\"",
                "python3 -c \"m='w'; open('.cursor/hooks.json', m)\"",
                "py -3 -c \"from pathlib import Path; Path('.cursor/hooks.json').write_text('x')\"",
                "py -3 -c \"import os; os.remove('.cursor/hooks.json')\"",
                "node -e 1 .opencode/plugins/x.js",
                "find . -name hooks.json -delete",
                'echo "$(rm .cursor/hooks.json)"',
                "python3 -c \"import os; os.system('rm .cursor/hooks.json')\"",
                "python3 -c \"from pathlib import Path; Path('hooks.disabled').touch()\"",
            )
            for cmd in blocked:
                reason = guard._anti_bypass_target_reason("Bash", {"command": cmd}, (cmd,), root)
                self.assertIn("Refusing shell modification", reason, cmd)
                self.assertIn("matched:", reason, cmd)
                self.assertIn("op:", reason, cmd)

            write_reason = guard._anti_bypass_target_reason(
                "Write", {"file_path": ".claude/settings.json", "content": "{}"}, (), root
            )
            self.assertIn("Refusing agent write", write_reason)
            self.assertIn(".claude/settings.json", write_reason)

    def test_slice4_compound_nouns_not_classified_as_writers_and_deny_actionable(self) -> None:
        intake = _load("ce_846_intake", ROOT / "harness/runtime/architect_intake.py")
        dg = _load("ce_846_dg", ROOT / "harness/hooks/delegation_gate.py")

        self.assertIn("tool.py plan new", intake.DENY)
        self.assertIn("skip plan", intake.DENY)

        readonly_payload = {
            "TypeName": "research",
            "Role": "Read-Only Reviewer",
            "Prompt": "Inspect the add-on manifest, write-back notes, fix-next text, and create-on-heal docs. Read-only.",
        }
        self.assertFalse(intake._is_writer_subagent_dispatch(readonly_payload, ()))
        self.assertNotIn(dg.classify("invoke_subagent", readonly_payload, ()), {"host-writer", "free-writer"})

        writer_payload = {
            "TypeName": "research",
            "Role": "Worker",
            "Prompt": "Edit foo.py and add a helper.",
        }
        self.assertTrue(intake._is_writer_subagent_dispatch(writer_payload, ()))
        self.assertEqual("host-writer", dg.classify("invoke_subagent", writer_payload, ()))

    def test_slice5_ce_brief_prefers_source_identity_in_source_checkout(self) -> None:
        cb = _load("ce_846_cb", ROOT / "harness/runtime/ce_brief.py")
        with _TD() as td:
            src_repo = Path(td) / "source"
            (src_repo / "harness").mkdir(parents=True)
            (src_repo / ".chaos-engine").mkdir(parents=True)
            (src_repo / "harness/identity.md").write_text("# src\n", encoding="utf-8")
            (src_repo / "harness/tool.py").write_text("# tool\n", encoding="utf-8")
            (src_repo / ".chaos-engine/identity.md").write_text("# installed\n", encoding="utf-8")

            src_brief = cb.build_brief(src_repo)
            self.assertIn("harness/identity.md", src_brief["used"])
            self.assertNotIn(".chaos-engine/identity.md", src_brief["used"])

            adopter = Path(td) / "adopter"
            (adopter / ".chaos-engine").mkdir(parents=True)
            (adopter / ".chaos-engine/identity.md").write_text("# adopter\n", encoding="utf-8")
            adopter_brief = cb.build_brief(adopter)
            self.assertIn(".chaos-engine/identity.md", adopter_brief["used"])


if __name__ == "__main__":
    unittest.main()
