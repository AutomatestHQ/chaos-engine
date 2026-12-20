"""Regression tests for mega PR #970 covering #960-#969."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
_TD = tempfile.TemporaryDirectory
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))

import hooks.delegation_gate as dg  # noqa: E402
import hooks.entry_gate as eg  # noqa: E402
import hooks.lifecycle as lc  # noqa: E402
import hooks.retrieve_justification as rj  # noqa: E402
import runtime.delete_guard as del_guard  # noqa: E402
import runtime.retrieve as rt  # noqa: E402
import runtime.retro_distill as rd  # noqa: E402
import runtime.stores as st  # noqa: E402


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=True,
    )


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.name", "Test Runner")
    _git(path, "config", "user.email", "test@example.com")
    (path / "README.md").write_text("# test\n", encoding="utf-8")
    _git(path, "add", "README.md")
    _git(path, "commit", "-m", "init")
    return path


class TestSpecs960To966(unittest.TestCase):
    def test_index_and_required_references_exist(self) -> None:
        index = json.loads((HARNESS / "manifests" / "harness-index.json").read_text(encoding="utf-8"))
        ref_paths = {item["path"] for item in index["references"]}
        for expected in (
            "skills/pre-done-self-review/references/external-review-triage.md",
            "skills/owner-consult/references/billing-action-verification.md",
            "skills/docs-hygiene/references/privacy-safe-authoring.md",
        ):
            self.assertIn(expected, ref_paths)
            self.assertTrue((HARNESS / expected).is_file())
        self.assertTrue((ROOT / "addons/course-studio/references/speech-clip-content-qa.md").is_file())
        self.assertTrue((ROOT / "addons/artcraft-suite/references/ai-asset-provenance.md").is_file())
        design_text = (HARNESS / "references" / "test-design.md").read_text(encoding="utf-8")
        self.assertLess(len(design_text.splitlines()), 80)

    def test_spec_key_invariants(self) -> None:
        ext_rev = (HARNESS / "skills/pre-done-self-review/references/external-review-triage.md").read_text(encoding="utf-8")
        for tok in ("CONFIRMED", "PARTLY CONFIRMED", "REJECTED", "review_findings_log.md"):
            self.assertIn(tok, ext_rev)
        billing = (HARNESS / "skills/owner-consult/references/billing-action-verification.md").read_text(encoding="utf-8")
        for tok in ("checked", "prefilled", "submitted", "approved / refunded", "declined"):
            self.assertIn(tok, billing)
        speech = (ROOT / "addons/course-studio/references/speech-clip-content-qa.md").read_text(encoding="utf-8")
        self.assertIn("<= 2 s", speech)
        self.assertIn("<= 10%", speech)
        prov = (ROOT / "addons/artcraft-suite/references/ai-asset-provenance.md").read_text(encoding="utf-8")
        self.assertIn("PROVENANCE.md", prov)
        self.assertIn("image-to-image", prov)


class TestRetroDistill968(unittest.TestCase):
    def test_dedupe_scrub_and_pillar_routing(self) -> None:
        with _TD() as tmp:
            kdir = Path(tmp) / "knowledge"
            kdir.mkdir()
            (kdir / "invariants-and-contracts.md").write_text(
                "- Peak VRAM ceiling stays under 4.8 GB on workstation GPU.\n",
                encoding="utf-8",
            )
            findings = [
                {"text": "Peak VRAM ceiling stays under 4.8 GB on workstation GPU."},
                {"text": "Token ghp_secret1234567890 leaked from /home/alice/hrsd-acme owner@example.com for AcmeCorp pricing review"},
                {"text": "Add onboarding UX captions template for course viewer"},
                {"text": "New schema migration protocol for relay daemon service"},
                {"text": "Never commit unverified fixture caches"},
            ]
            staged = rd.distill_retro_findings(
                findings,
                kdir,
                denylist=("AcmeCorp",),
                stage_only=True,
            )
            self.assertEqual(len(staged["skippedDuplicates"]), 1)
            self.assertEqual(staged["writtenFiles"], [])
            by_pillar = {item["pillar"]: item["text"] for item in staged["routed"]}
            self.assertIn("business", by_pillar)
            self.assertIn("product", by_pillar)
            self.assertIn("architecture", by_pillar)
            self.assertIn("invariant", by_pillar)
            scrubbed = by_pillar["business"]
            self.assertNotIn("ghp_secret1234567890", scrubbed)
            self.assertNotIn("/home/alice", scrubbed)
            self.assertNotIn("hrsd-acme", scrubbed)
            self.assertNotIn("owner@example.com", scrubbed)
            self.assertNotIn("AcmeCorp", scrubbed)
            applied = rd.distill_retro_findings(
                findings,
                kdir,
                denylist=("AcmeCorp",),
                stage_only=False,
            )
            self.assertTrue(applied["writtenFiles"])
            rerun = rd.distill_retro_findings(
                findings,
                kdir,
                denylist=("AcmeCorp",),
                stage_only=True,
            )
            self.assertEqual(rerun["routed"], [])

    def test_manifest_staleness_detect_and_reconcile(self) -> None:
        with _TD() as tmp:
            repo = _init_repo(Path(tmp) / "repo")
            (repo / "VERSION").write_text("2.0.0\n", encoding="utf-8")
            (repo / "run.py").write_text("print('ok')\n", encoding="utf-8")
            head = _git(repo, "rev-parse", "HEAD").stdout.strip()
            manifest = Path(tmp) / "manifest.json"
            manifest.write_text(
                json.dumps(
                    {
                        "repos": [
                            {
                                "name": "demo",
                                "path": str(repo),
                                "version": "1.0.0",
                                "head": "0" * 40,
                                "verifyCommand": "TBD",
                                "entrypoints": ["run.py", "missing.py"],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            res = rd.detect_manifest_staleness(manifest, apply=True)
            self.assertEqual(res["status"], "drifted")
            self.assertTrue(res["applied"])
            fields = {(d["field"], d.get("issue", "drift")) for d in res["drift"]}
            self.assertIn(("head", "drift"), fields)
            self.assertIn(("version", "drift"), fields)
            self.assertIn(("verifyCommand", "placeholder-or-empty"), fields)
            self.assertIn(("entrypoints", "missing-entrypoint"), fields)
            updated = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(updated["repos"][0]["head"], head)
            self.assertEqual(updated["repos"][0]["version"], "2.0.0")
            # Invalid JSON returns status=invalid cleanly instead of crashing.
            bad = Path(tmp) / "bad.json"
            bad.write_text("{not-json", encoding="utf-8")
            self.assertEqual(rd.detect_manifest_staleness(bad)["status"], "invalid")
            # Missing recorded head/version + unsafe ../ entrypoint are flagged.
            m2 = Path(tmp) / "m2.json"
            m2.write_text(
                json.dumps({"repos": [{"name": "d2", "path": str(repo), "entrypoints": ["../escape.py", "/etc/passwd"]}]}),
                encoding="utf-8",
            )
            r2 = rd.detect_manifest_staleness(m2, apply=False)
            issues = {(d["field"], d.get("issue")) for d in r2["drift"]}
            self.assertIn(("head", "missing-recorded-head"), issues)
            self.assertIn(("version", "missing-recorded-version"), issues)
            self.assertIn(("entrypoints", "unsafe-entrypoint"), issues)
            # Empty path & string entrypoints must NOT audit cwd or iterate characters.
            m3 = Path(tmp) / "m3.json"
            m3.write_text(json.dumps({"repos": [{"name": "empty-path", "path": "", "entrypoints": "abc"}]}), encoding="utf-8")
            r3 = rd.detect_manifest_staleness(m3, apply=False)
            self.assertIn(("path", "missing-repo-root"), {(d["field"], d.get("issue")) for d in r3["drift"]})
            m4 = Path(tmp) / "m4.json"
            m4.write_text(json.dumps({"repos": [{"name": "bad-eps", "path": str(repo), "entrypoints": "abc"}]}), encoding="utf-8")
            r4 = rd.detect_manifest_staleness(m4, apply=False)
            self.assertIn(("entrypoints", "invalid-entrypoints"), {(d["field"], d.get("issue")) for d in r4["drift"]})

    def test_scrub_no_false_positives_and_retro_cli_distill(self) -> None:
        # Ordinary identifiers must never be corrupted.
        self.assertEqual(
            rd.scrub_distill_text("Check skill_name skip_tests skeleton_key pkill_worker"),
            "Check skill_name skip_tests skeleton_key pkill_worker",
        )
        # Newly covered secrets/paths (incl. quoted multi-word secrets, Basic auth, URL userinfo) must be redacted cleanly.
        leak = (
            'Leak ghr_1234567890abcdef glpat-1234567890abcdef auth=dummyval1234 '
            'secret="my super secret phrase" Authorization: Basic dXNlcjpwYXNzMTIz '
            'https://admin:s3cr3tp4ss@internal.local/api '
            '/media/alice/w/a.py C:/Users/alice/repo /opt/secret/cfg.yml'
        )
        scrubbed = rd.scrub_distill_text(leak)
        for bad in (
            "ghr_1234567890abcdef",
            "glpat-1234567890abcdef",
            "dummyval1234",
            "my super secret phrase",
            "dXNlcjpwYXNzMTIz",
            "s3cr3tp4ss",
            "/media/alice",
            "C:/Users/alice",
            "/opt/secret",
        ):
            self.assertNotIn(bad, scrubbed)
        self.assertEqual(rd.route_pillar("Monthly budget review with sponsor"), "business")
        self.assertEqual(rd.route_pillar("Monthly pricing cap for customer SLA"), "business")
        # Symlink target & symlink parent refused atomically.
        with _TD() as tmp:
            victim = Path(tmp) / "victim.txt"
            victim.write_text("SAFE", encoding="utf-8")
            link = Path(tmp) / "out.md"
            link.symlink_to(victim)
            with self.assertRaises(ValueError):
                rd._atomic_write_text(link, "OVERWRITTEN")
            self.assertEqual(victim.read_text(encoding="utf-8"), "SAFE")
            sym_dir = Path(tmp) / "symdir"
            target_dir = Path(tmp) / "realdir"
            target_dir.mkdir()
            sym_dir.symlink_to(target_dir)
            with self.assertRaises(ValueError):
                rd._atomic_write_text(sym_dir / "note.md", "X")
        # End-to-end CLI smoke preserving **bold** markdown and honoring manifest excludedPaths.
        with _TD() as tmp:
            notes = Path(tmp) / "notes.md"
            notes.write_text("- **Bold rule:** Never leak /custom/private/file.txt\n", encoding="utf-8")
            manifest = Path(tmp) / "manifest.json"
            manifest.write_text(json.dumps({"excludedPaths": ["/custom/private"], "repos": []}), encoding="utf-8")
            kdir = Path(tmp) / "knowledge"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(HARNESS / "tool.py"),
                    "retro",
                    "distill",
                    "--file",
                    str(notes),
                    "--knowledge-dir",
                    str(kdir),
                    "--manifest",
                    str(manifest),
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertTrue(out["routed"][0]["text"].startswith("**Bold rule:**"))
            self.assertNotIn("/custom/private", out["routed"][0]["text"])
            # Corrupt --manifest with --apply must fail closed (exit 2) without writing unscrubbed files.
            bad_m = Path(tmp) / "bad_manifest.json"
            bad_m.write_text("{corrupt", encoding="utf-8")
            kdir2 = Path(tmp) / "knowledge2"
            fail_proc = subprocess.run(
                [
                    sys.executable,
                    str(HARNESS / "tool.py"),
                    "retro",
                    "distill",
                    "--file",
                    str(notes),
                    "--knowledge-dir",
                    str(kdir2),
                    "--manifest",
                    str(bad_m),
                    "--apply",
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(fail_proc.returncode, 2)
            self.assertFalse(kdir2.exists())
            # Symlink --manifest with --apply must fail closed (exit 2).
            sym_m = Path(tmp) / "sym_manifest.json"
            sym_m.symlink_to(manifest)
            sym_proc = subprocess.run(
                [
                    sys.executable,
                    str(HARNESS / "tool.py"),
                    "retro",
                    "distill",
                    "--file",
                    str(notes),
                    "--knowledge-dir",
                    str(kdir2),
                    "--manifest",
                    str(sym_m),
                    "--apply",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(sym_proc.returncode, 2)


class TestHooksAndStores969(unittest.TestCase):
    def test_help_invocation_and_regex_literals_not_flagged(self) -> None:
        with _TD() as tmp:
            parent = Path(tmp)
            _init_repo(parent / "child")
            ext_script = parent / "helper.py"
            ext_script.write_text(
                "import argparse\n"
                "from pathlib import Path\n"
                "PAT = r'(?:Bearer\\s+[A-Za-z0-9._\\-]{12,}|foo/bar)'\n"
                "DOC = '# Heading\\n\\nAppend a lesson to knowledge/lessons.md'\n"
                "def write(p): Path(p).write_text('x')\n"
                "if __name__ == '__main__':\n"
                "    argparse.ArgumentParser().parse_args()\n",
                encoding="utf-8",
            )
            cmd = f"python3 {ext_script} --help"
            self.assertEqual(dg._script_targets([cmd], parent), [])
            self.assertIsNone(dg._product_edit_path(r"(?:Bearer\s+abc/def)", parent))
            self.assertIsNone(dg._product_edit_path("# Title\n\nknowledge/a.md", parent))
            # Negative: forged argparse comment, print('--help'), top-level write, extra args,
            # AND all 7 R2 AST bypass shapes must NOT skip.
            bypass_cases = (
                "# argparse\nPath('src/app.py').write_text('x')\n",
                "print('--help')\nPath('x.py').write_text('1')\n",
                "import argparse\nfrom pathlib import Path\nPath('x.py').write_text('1')\nargparse.ArgumentParser().parse_args()\n",
                "import argparse\ndef w(): open('src/pwn.py','w').write('x')\nw()\nargparse.ArgumentParser().parse_args()\n",
                "import argparse\nclass X: open('src/pwn.py','w').write('x')\nargparse.ArgumentParser().parse_args()\n",
                "import argparse\ndef f(x=open('src/pwn.py','w').write('x')): pass\nargparse.ArgumentParser().parse_args()\n",
                "import argparse\n@open('src/pwn.py','w').write\ndef f(): pass\nargparse.ArgumentParser().parse_args()\n",
                "import argparse\nfn = open\nfn('src/pwn.py','w').write('x')\nargparse.ArgumentParser().parse_args()\n",
                "import argparse, subprocess\nsubprocess.run(['touch','src/pwn.py'])\nargparse.ArgumentParser().parse_args()\n",
                "import argparse\ndef go(): open('src/pwn.py','w').write('x')\nif __name__=='__main__': go(); argparse.ArgumentParser().parse_args()\n",
            )
            for snippet in bypass_cases:
                self.assertFalse(dg._script_invoked_for_help_dg(snippet, ["--help"]), f"bypassed: {snippet!r}")
            self.assertFalse(dg._script_invoked_for_help_dg("import argparse\nargparse.ArgumentParser().parse_args()\n", ["write", "--help"]))
            # Dynamic routes, Windows backslash paths with \n prefix, extensionless & >6-word spaced paths stay detected.
            self.assertIsNotNone(dg._product_edit_path("app/users/[id]/page.tsx", parent / "child"))
            self.assertIsNotNone(dg._product_edit_path("src/routes/[...rest]/+page.svelte", parent / "child"))
            self.assertIsNotNone(dg._product_edit_path("a b c d e f g/app.py", parent / "child"))
            self.assertIsNotNone(dg._product_edit_path(r"src\notes.md", parent / "child"))
            self.assertIsNotNone(dg._product_edit_path("docs/my very long draft release notes file", parent / "child"))

    def test_cd_relative_path_targets_child_repo(self) -> None:
        with _TD() as tmp:
            parent = Path(tmp)
            child = _init_repo(parent / "child")
            cmd = "cd child && mkdir -p build/out"
            targets = dg._script_targets([cmd], parent)
            self.assertEqual(targets, [(child / "build" / "out").resolve().as_posix()])
            # cd flags (-P, -L, -Pe, --) resolve to target dir, not flag token.
            self.assertEqual(dg._statement_cd_target("cd -P child", parent), child.resolve())
            self.assertEqual(dg._statement_cd_target("cd -Pe child", parent), child.resolve())
            self.assertEqual(dg._statement_cd_target("cd -L -- child", parent), child.resolve())
            self.assertEqual(rj._command_target_paths(("cd -P sibling",)), ["sibling"])
            self.assertEqual(rj._command_target_paths(("cd -Pe sibling",)), ["sibling"])
            self.assertEqual(rj._command_target_paths(("cd -- sibling",)), ["sibling"])
            # Non-head `cd` inside commit messages must NOT be treated as a target path.
            self.assertEqual(rj._command_target_paths(('git commit -m "fix cd src/app.py"',)), [])
            # Subshell cd wrapper stays scoped to the subshell.
            sub_targets = dg._script_targets(["(cd child && mkdir -p a/b) && mkdir -p c/d"], parent)
            self.assertIn((child / "a" / "b").resolve().as_posix(), sub_targets)
            self.assertIn((parent / "c" / "d").resolve().as_posix(), sub_targets)
            # Heredoc after cd resolves relative paths against the cd target.
            hd_cmd = f"cd {child} && python3 - <<EOF\nopen('src/rel.py', 'w').write('x')\nEOF"
            self.assertEqual(dg._script_targets([hd_cmd], parent), [(child / "src" / "rel.py").resolve().as_posix()])

    def test_nonexistent_non_repo_file_does_not_become_root_dir(self) -> None:
        with _TD() as tmp:
            target = Path(tmp) / "missing-dir" / "artifact.md"
            resolved_eg = eg.resolve_entry_root(target)
            resolved_lc = lc.resolve_project_root(target)
            self.assertNotEqual(resolved_eg, target)
            self.assertNotEqual(resolved_lc, target)
            self.assertEqual(resolved_eg, Path(tmp).resolve())
            self.assertEqual(resolved_lc, Path(tmp).resolve())

    def test_payload_root_omitted_from_stop_repo_flag(self) -> None:
        with _TD() as tmp:
            payload = Path(tmp) / "payload" / "deadbeef"
            payload.mkdir(parents=True)
            (payload / "tool.py").write_text("# stub\n", encoding="utf-8")
            (payload / "install.py").write_text("# stub\n", encoding="utf-8")
            workspace = Path(tmp) / "ws"
            workspace.mkdir()
            msg = "Run tool.py retrieve --store graphify \"q\""
            self.assertEqual(rj._with_repo_flag(msg, payload, workspace), msg)

    def test_delete_guard_gitignored_venv_and_store_snapshot(self) -> None:
        with _TD() as tmp:
            repo = _init_repo(Path(tmp) / "repo")
            (repo / ".gitignore").write_text(".venv/\n", encoding="utf-8")
            _git(repo, "add", ".gitignore")
            _git(repo, "commit", "-m", "ignore venv")
            venv_file = repo / ".venv" / "bin" / "python"
            venv_file.parent.mkdir(parents=True)
            venv_file.write_text("#!/bin/sh\n", encoding="utf-8")
            self.assertEqual(del_guard.path_reason(repo / ".venv", repo), "")
            # Negative: ordinary untracked file is still refused by _git_reason (even outside /tmp allowlist).
            untracked = repo / "notes.txt"
            untracked.write_text("keep me\n", encoding="utf-8")
            self.assertEqual(del_guard._git_reason(repo / ".venv", repo), "")
            self.assertTrue(del_guard._git_reason(untracked, repo))
            # Negative: force-tracked clean file inside ignored .venv must NOT be exempted.
            keep_tracked = repo / ".venv" / "KEEP_TRACKED.txt"
            keep_tracked.write_text("tracked\n", encoding="utf-8")
            _git(repo, "add", "-f", ".venv/KEEP_TRACKED.txt")
            _git(repo, "commit", "-m", "track inside venv")
            self.assertTrue(del_guard._git_reason(repo / ".venv", repo))
            _git(repo, "rm", "--cached", ".venv/KEEP_TRACKED.txt")
            _git(repo, "commit", "-m", "untrack inside venv")
            keep_tracked.unlink()
            # Negative: symlink inside ignored .venv must NOT be exempted.
            sym_in_venv = repo / ".venv" / "dangling"
            sym_in_venv.symlink_to(repo / "missing-target")
            self.assertTrue(del_guard._git_reason(repo / ".venv", repo))
            sym_in_venv.unlink()
            # Negative: nested .git inside ignored .venv must NOT be exempted.
            nested_repo = repo / ".venv" / "src" / "editable-pkg"
            nested_repo.mkdir(parents=True)
            (nested_repo / ".git").mkdir()
            self.assertTrue(del_guard._git_reason(repo / ".venv", repo))
            # Store snapshot detached worktree is removable cleanly; named branch is NOT exempted; rc!=0 fails closed.
            head = _git(repo, "rev-parse", "HEAD").stdout.strip()
            snap = repo / ".git" / "chaos-engine" / "store-snapshot"
            snap.parent.mkdir(parents=True, exist_ok=True)
            _git(repo, "worktree", "add", "--detach", str(snap), head)
            self.assertEqual(del_guard._worktree_remove_reason(snap, forced=False), "")
            real_git = del_guard._git
            with mock.patch.object(
                del_guard,
                "_git",
                side_effect=lambda cwd, *a: subprocess.CompletedProcess(a, 128, "", "fatal") if a and a[0] == "status" else real_git(cwd, *a),
            ):
                self.assertTrue(del_guard._worktree_remove_reason(snap, forced=True))
            _git(snap, "checkout", "-b", "user-work")
            self.assertFalse(del_guard._is_ce_store_snapshot_worktree(snap))
            _git(snap, "checkout", "--detach", head)
            self.assertTrue(del_guard._is_ce_store_snapshot_worktree(snap))
            st.cleanup_store_snapshot(repo, repo / ".git")
            self.assertFalse(snap.exists())

    def test_stores_user_scope_not_defeated_by_empty_git_dir_and_bounded_timeout(self) -> None:
        with _TD() as tmp:
            repo = _init_repo(Path(tmp) / "repo")
            (repo / ".git" / "chaos-engine" / "store-snapshot").mkdir(parents=True)
            env = {
                "CHAOS_ENGINE_SCOPE": "user",
                "XDG_DATA_HOME": str(Path(tmp) / "xdg-data"),
                "XDG_STATE_HOME": str(Path(tmp) / "xdg-state"),
            }
            with mock.patch.dict(os.environ, env):
                self.assertIsNotNone(st.user_scoped_project_state(repo))
                self.assertTrue(str(st._stores_state_dir(repo)).startswith(str(Path(tmp) / "xdg-state")))
            self.assertEqual(st.store_if_stale_wall_seconds(), 300.0)
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_STORE_IF_STALE_WALL_SECONDS": "45"}):
                self.assertEqual(st.store_if_stale_wall_seconds(), 45.0)
            # Refresh timeout cleans up detached store-snapshot worktree.
            def _boom(_argv, _cwd):
                raise subprocess.TimeoutExpired(_argv, 1)

            with (
                mock.patch.object(st, "_refresh_graphify", side_effect=lambda *a, **kw: _boom(["graphify"], repo)),
                mock.patch.object(st, "_component_current", return_value=False),
            ):
                with self.assertRaises(subprocess.TimeoutExpired):
                    st.refresh(repo, if_stale=True, components={"graphify"}, sync_origin=False, runner=lambda *_: 0)
            self.assertFalse((repo / ".git" / "chaos-engine" / "store-snapshot").exists())

    def test_retrieve_project_repo_parity_and_dependency_pointer_fallback(self) -> None:
        with _TD() as tmp:
            ext = Path(tmp) / "shared-brain"
            ext.mkdir()
            (ext / "architecture.md").write_text("ChaosBrain shared architecture invariant note\n", encoding="utf-8")
            res = rt.retrieve("architecture invariant", store="graphify", project=ext, account=False)
            self.assertEqual(res["query"], "architecture invariant")
            res_repo = rt.retrieve("architecture invariant", store="graphify", repo=ext, account=False)
            self.assertEqual(res["status"], res_repo["status"])
            with (
                mock.patch.object(rt, "_store_pointer_configured", return_value=True),
                mock.patch.object(
                    rt,
                    "_execute_step",
                    return_value={"store": "graphify", "status": "degraded", "reason": "dependency-pointer-missing"},
                ),
            ):
                routed = rt._retrieve_routed(
                    "architecture invariant",
                    ext,
                    dry_run=False,
                    recheck=False,
                    account=False,
                )
            self.assertEqual(routed["status"], "used")

    def test_999_and_992_hardening_regressions(self) -> None:
        import errno
        import importlib.util
        import io
        from runtime import atomic_io, user_layer, user_paths

        with _TD() as tmp:
            base = Path(tmp)
            # 1. Multi-repo workspace parent is skipped by stores.refresh without hashing siblings.
            ws = base / "workspace"
            for name in ("repo-a", "repo-b"):
                (ws / name / ".git").mkdir(parents=True)
            stderr_buf = io.StringIO()
            with (
                mock.patch.object(st, "project_content_revision") as rev_mock,
                mock.patch("sys.stderr", stderr_buf),
            ):
                self.assertEqual(st.refresh(ws, if_stale=True, sync_origin=False), 0)
            rev_mock.assert_not_called()
            self.assertIn("multi-repo parent", stderr_buf.getvalue())
            # 2. Non-git single dir applies and resets _ACTIVE_WALL_CAP under if_stale=True.
            ng = base / "solo-nongit"
            ng.mkdir()
            (ng / "a.py").write_text("x = 1\n", encoding="utf-8")
            seen_caps: list[object] = []
            with (
                mock.patch.object(st, "_component_current", return_value=False),
                mock.patch.object(st, "_refresh_graphify", side_effect=lambda *a, **kw: seen_caps.append(st._ACTIVE_WALL_CAP.get())),
                mock.patch.object(st, "_refresh_mempalace"),
                mock.patch.object(st, "_refresh_memory"),
                mock.patch.dict(os.environ, {"CHAOS_ENGINE_STORE_IF_STALE_WALL_SECONDS": "45"}),
            ):
                st.refresh(ng, if_stale=True, sync_origin=False, runner=lambda *_: 0)
            self.assertEqual(len(seen_caps), 1)
            self.assertIsNotNone(seen_caps[0])
            self.assertEqual(seen_caps[0][0], 45.0)
            self.assertIsNone(st._ACTIVE_WALL_CAP.get())
            # 3. Chained `gh pr merge ... && git worktree remove <clean-unlocked-wt>` vs strict denials.
            repo = _init_repo(base / "merge-repo")
            remote = base / "merge-remote.git"
            _git(base, "init", "--bare", str(remote))
            _git(repo, "remote", "add", "origin", str(remote))
            _git(repo, "push", "-u", "origin", "HEAD:main")
            _git(repo, "fetch", "origin")
            wt = base / "merge-wt"
            _git(repo, "worktree", "add", "-b", "ChaosEngine/unmerged-demo", str(wt))
            (wt / "new.txt").write_text("commit\n", encoding="utf-8")
            _git(wt, "add", "new.txt")
            _git(wt, "commit", "-m", "feat: demo")
            self.assertIn("not merged", del_guard._git_session_cleanup_reason(f"git worktree remove {wt}", repo))
            self.assertEqual("", del_guard._git_session_cleanup_reason(f"gh pr merge 12 --merge && git worktree remove {wt}", repo))
            self.assertEqual("", del_guard._git_session_cleanup_reason(f"gh pr merge 12 --merge && git fetch origin && git worktree remove {wt}", repo))
            for denied in (
                f"gh pr merge 12 --merge; git worktree remove {wt}",
                f"gh pr merge 12 --merge || git worktree remove {wt}",
                f"gh pr merge 12 --auto --merge && git worktree remove {wt}",
                f"gh pr merge 12 --auto=true --merge && git worktree remove {wt}",
                f"gh pr merge 12 --merge --help=true && git worktree remove {wt}",
                f"gh --help pr merge && git worktree remove {wt}",
                f"gh pr merge 12 --disable-auto && git worktree remove {wt}",
                f"gh pr merge 12 --disable-auto=true && git worktree remove {wt}",
                f"gh pr merge $(echo 12) --merge && git worktree remove {wt}",
                f"gh pr merge 12 --merge && git worktree remove --force {wt}",
                f"gh -R other/repo pr merge 12 --merge && git worktree remove {wt}",
                f"gh pr merge 12 --merge -R other/repo && git worktree remove {wt}",
                f"gh pr merge 12 --merge --repo=other/repo && git worktree remove {wt}",
                f"gh pr merge 12 --merge -- -R other/repo && git worktree remove {wt}",
                f"gh --hostname other.host pr merge 12 --merge && git worktree remove {wt}",
                f"gh pr merge https://github.com/other/repo/pull/12 --merge && git worktree remove {wt}",
                f"GH_REPO=other/repo gh pr merge 12 --merge && git worktree remove {wt}",
                f"env GH_REPO=other/repo gh pr merge 12 --merge && git worktree remove {wt}",
                f"env -C/other/repo gh pr merge 12 --merge && git worktree remove {wt}",
                f"GIT_DIR=/other/.git gh pr merge 12 --merge && git worktree remove {wt}",
                f"GIT_WORK_TREE=/other gh pr merge 12 --merge && git worktree remove {wt}",
                f"GIT_COMMON_DIR=/other gh pr merge 12 --merge && git worktree remove {wt}",
                f"GH_CONFIG_DIR=/other gh pr merge 12 --merge && git worktree remove {wt}",
                f"gh pr merge 12 --merge && echo ok && git worktree remove {wt}",
                f"cd {base / 'solo-nongit'} && gh pr merge 12 --merge && git worktree remove {wt}",
                f'cd "$OTHER_REPO" && gh pr merge 12 --merge && git worktree remove {wt}',
            ):
                self.assertTrue(del_guard._git_session_cleanup_reason(denied, repo), denied)
            wt2 = base / "merge-wt-2"
            _git(repo, "worktree", "add", "-b", "ChaosEngine/unmerged-demo-2", str(wt2))
            (wt2 / "b.txt").write_text("commit\n", encoding="utf-8")
            _git(wt2, "add", "b.txt")
            _git(wt2, "commit", "-m", "feat: demo2")
            self.assertIn(
                "not merged",
                del_guard._git_session_cleanup_reason(
                    f"gh pr merge 12 --merge && git worktree remove {wt} && git worktree remove {wt2}",
                    repo,
                ),
            )
            wt_sym = base / "merge-wt-sym"
            wt_sym.symlink_to(wt)
            self.assertTrue(del_guard._git_session_cleanup_reason(f"gh pr merge 12 --merge && git worktree remove {wt_sym}", repo))
            wt_det = base / "merge-wt-det"
            _git(repo, "worktree", "add", "--detach", str(wt_det), "HEAD")
            (wt_det / "d.txt").write_text("d\n", encoding="utf-8")
            _git(wt_det, "add", "d.txt")
            _git(wt_det, "commit", "-m", "feat: detach")
            self.assertIn("detached", del_guard._git_session_cleanup_reason(f"gh pr merge 12 --merge && git worktree remove {wt_det}", repo))
            (wt / "dirty.tmp").write_text("dirty\n", encoding="utf-8")
            self.assertIn("dirty/untracked", del_guard._git_session_cleanup_reason(f"gh pr merge 12 --merge && git worktree remove {wt}", repo))
            (wt / "dirty.tmp").unlink()
            self.assertEqual("", del_guard.check('bash scripts/mvn_retry.sh "$log_file"')[0])
            self.assertIn("Delete guard", del_guard.check('rm -f "$log_file"')[0])
            # 4. rewrite_cli_paths rewrites env_doctor.py; _copy_payload & doctor reject symlinks/parents; atomic_io O_NOFOLLOW==0 + samestat.
            u_data = base / "u-data"
            payload = u_data / "payload" / "abc"
            (payload / "scripts" / "ci").mkdir(parents=True)
            for rel in ("tool.py", "install.py", "scripts/ci/env_doctor.py", "hooks/guard.py", "scripts/ci/chaos_engine_harness_eval_suite.py", "scripts/ci/ce_version.py"):
                p = payload / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("# stub\n", encoding="utf-8")
            (u_data / "current").mkdir(parents=True)
            (u_data / "current" / "launch.py").write_text("# launch\n", encoding="utf-8")
            (u_data / "bin").mkdir(parents=True)
            shim_name = "chaosengine-harness.cmd" if os.name == "nt" else "chaosengine-harness"
            (u_data / "bin" / shim_name).write_text("# shim\n", encoding="utf-8")
            (u_data / "user-receipt.json").write_text(json.dumps({"payload": str(payload)}), encoding="utf-8")
            adopter = base / "adopter"
            adopter.mkdir()
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_USER_DIR": str(u_data), "CHAOS_ENGINE_SCOPE": "user", "CHAOS_ENGINE_USER_PAYLOAD": str(payload)}):
                rewritten = user_paths.rewrite_cli_paths("python3 .chaos-engine/scripts/ci/env_doctor.py", project=adopter)
                self.assertEqual(rewritten, f"python3 {(payload / 'scripts/ci/env_doctor.py').as_posix()}")
            src_sym = base / "sym-src"
            (src_sym / "harness").mkdir(parents=True)
            real_f = base / "real.py"
            real_f.write_text("x = 1\n", encoding="utf-8")
            (src_sym / "harness" / "tool.py").symlink_to(real_f)
            with self.assertRaisesRegex(ValueError, "refusing symlink"):
                user_layer._copy_payload(src_sym, base / "dst-payload")
            src_parent_sym = base / "sym-parent-src"
            (src_parent_sym / "harness" / "scripts").mkdir(parents=True)
            outside_ci = base / "outside-ci"
            outside_ci.mkdir()
            (outside_ci / "env_doctor.py").write_text("SECRET = 1\n", encoding="utf-8")
            (src_parent_sym / "harness" / "scripts" / "ci").symlink_to(outside_ci)
            with self.assertRaisesRegex(ValueError, "refusing symlink"):
                user_layer._copy_payload(src_parent_sym, base / "dst-parent-payload")
            req_env_doc = payload / "scripts" / "ci" / "env_doctor.py"
            req_env_doc.unlink()
            req_env_doc.symlink_to(real_f)
            with mock.patch.object(user_layer, "data_dir", return_value=u_data), mock.patch.object(user_layer, "active_user_payload", return_value=payload):
                doc = user_layer.doctor_user_scope(adopter, probe_hooks=False)
            self.assertEqual(doc["components"]["core"]["status"], "recovery-required")
            sym_target = base / "sym-read.txt"
            sym_target.symlink_to(real_f)
            with mock.patch.object(os, "O_NOFOLLOW", 0, create=True):
                with self.assertRaises(OSError) as ctx:
                    atomic_io.read_regular_file(sym_target)
                self.assertEqual(ctx.exception.errno, errno.ELOOP)
                with mock.patch.object(os.path, "samestat", return_value=False):
                    with self.assertRaises(OSError) as ctx2:
                        atomic_io.read_regular_file(real_f)
                    self.assertEqual(ctx2.exception.errno, errno.ELOOP)
            # 5. tool.py entry --contract / --worker / --role delegate and pre-pr --project . --help + MAVEN_OPTS safety.
            tool_py = ROOT / "harness" / "tool.py"
            ec = subprocess.run([sys.executable, str(tool_py), "entry", "--contract"], cwd=ROOT, capture_output=True, text=True, check=False)
            self.assertEqual(ec.returncode, 0, ec.stderr)
            self.assertIn("branch=ChaosEngine/<slug>", ec.stdout)
            self.assertIn("--mode impact", ec.stdout)
            ew = subprocess.run([sys.executable, str(tool_py), "entry", "--worker"], cwd=ROOT, capture_output=True, text=True, check=False)
            self.assertNotIn("contract: branch=", ew.stdout)
            ed = subprocess.run([sys.executable, str(tool_py), "entry", "--role", "delegate"], cwd=ROOT, capture_output=True, text=True, check=False)
            self.assertNotIn("contract: branch=", ed.stdout)
            pp = subprocess.run([sys.executable, str(tool_py), "pre-pr", "--project", ".", "--help"], cwd=ROOT, capture_output=True, text=True, check=False)
            self.assertEqual(pp.returncode, 0, pp.stderr)
            cell_spec = importlib.util.spec_from_file_location("ce_icc_999", ROOT / "scripts" / "ci" / "installer_contract_cell.py")
            cell_mod = importlib.util.module_from_spec(cell_spec)
            cell_spec.loader.exec_module(cell_mod)
            m2 = (base / "shared-m2").resolve()
            prev_env = dict(cell_mod._FACTOR_ENV)
            try:
                with mock.patch.dict(os.environ, {"CHAOS_ENGINE_MAVEN_REPO_LOCAL": str(m2), "MAVEN_OPTS": "-Xmx512m"}):
                    cell_mod._isolate(base / "iso")
                self.assertIn("-Xmx512m", cell_mod._FACTOR_ENV["MAVEN_OPTS"])
                self.assertIn(f"-Dmaven.repo.local={m2}", cell_mod._FACTOR_ENV["MAVEN_OPTS"])
                unsafe_m2 = base / 'm2 "$(id)" space'
                with mock.patch.dict(os.environ, {"CHAOS_ENGINE_MAVEN_REPO_LOCAL": str(unsafe_m2), "MAVEN_OPTS": "-Xmx512m"}):
                    cell_mod._isolate(base / "iso-unsafe")
                self.assertNotIn("MAVEN_OPTS", cell_mod._FACTOR_ENV)
            finally:
                cell_mod._FACTOR_ENV.clear()
                cell_mod._FACTOR_ENV.update(prev_env)


class Mega862And870To872Tests(unittest.TestCase):
    def test_862_tool_leading_project_flag_valid_and_invalid(self) -> None:
        from tests.scripts.ce_installed_fixture import load_module as _load_m
        layout = _load_m("ce_layout_mega_test", HARNESS / "runtime" / "repo_layout.py")
        with _TD() as td:
            proj = Path(td) / "target-proj"
            proj.mkdir()
            (proj / "VERSION").write_text("9.9.9\n", encoding="utf-8")

            proj_eq, rem_eq = layout.extract_leading_project([f"--project={proj}", "entry"])
            self.assertEqual(proj.resolve(), proj_eq)
            self.assertEqual(["entry"], rem_eq)

            with self.assertRaises(ValueError):
                layout.extract_leading_project(["--project"])
            with self.assertRaises(ValueError):
                layout.extract_leading_project(["--project="])

            for argv, rc, needle in (
                (["--project", str(proj), "ce-version", "read"], 0, ""),
                ([f"--project={proj}", "ce-version", "read"], 0, ""),
                (["--project", str(Path(td) / "does-not-exist"), "ce-version", "read"], 2, "not found"),
                (["--project", str(proj)], 2, ""),
            ):
                res = subprocess.run([sys.executable, str(HARNESS / "tool.py"), *argv], cwd=str(ROOT), capture_output=True, text=True, check=False)
                self.assertEqual(rc, res.returncode, res.stderr)
                if needle:
                    self.assertIn(needle, res.stderr)

    def test_862_destructive_hook_allows_quoted_and_heredoc_literals(self) -> None:
        from hooks import guard as GUARD
        for cmd in (
            'git grep -n "git reset --hard"',
            'git grep -n "foo | git reset --hard HEAD"',
            'python3 -c \'s = "rm -rf /"; print("git reset --hard")\'',
            "python3 - <<'EOF'\nfixture = {'text': 'rm -rf /', 'doc': 'git reset --hard'}\nprint(json.dumps(fixture))\nEOF",
            "cat <<'EOF' > notes.md\nrm -rf /\ngit reset --hard HEAD\nEOF",
            'echo "Remove-Item -Recurse C:\\\\"',
        ):
            with self.subTest(cmd=cmd):
                self.assertFalse(GUARD._command_is_destructive(cmd), cmd)
                self.assertFalse(GUARD.catastrophic_posix(cmd), cmd)

    def test_862_destructive_hook_still_blocks_real_destructive_commands(self) -> None:
        from hooks import guard as GUARD
        for cmd in (
            "git reset --hard HEAD",
            "git -C some-repo reset --hard",
            "true | git reset --hard HEAD",
            "true & git reset --hard HEAD",
            "(git reset --hard HEAD)",
            "rm -rf /",
            "true | rm -rf /",
            "true & rm -rf /",
            "bash <<'EOF'\nrm -rf /\nEOF",
            "cat <<EOF | bash\nrm -rf /\nEOF",
            "cat <<EOF|bash\nrm -rf /\nEOF",
            "Remove-Item -Recurse C:\\",
            "echo ok | Remove-Item -Recurse C:\\",
        ):
            with self.subTest(cmd=cmd):
                self.assertTrue(GUARD._command_is_destructive(cmd), cmd)

        cmds, hidden = GUARD._python_process_commands("import subprocess\nsubprocess.run(['rm', '-rf', '/'])")
        self.assertTrue(any(GUARD._command_is_destructive(c) for c in cmds) or bool(hidden))
        data_cmds, data_hidden = GUARD._python_process_commands("import json\nfixture = {'text': 'rm -rf /', 'doc': 'git reset --hard'}\nprint(json.dumps(fixture))")
        self.assertEqual((), data_cmds)
        self.assertEqual("", data_hidden)

    def test_870_871_872_skill_refs_markdown_fragments_and_gitignore_guard(self) -> None:
        from tests.scripts.ce_installed_fixture import load_module as _load_m
        hyg = _load_m("ce_hyg_mega_862_test", ROOT / "scripts" / "ci" / "check_repo_hygiene.py")
        paths_to_check = [ROOT / "docs" / "architecture" / "subagent-delegation-contract.md"]
        for skill, rel_ref in (
            ("ci-cd", "references/local-ci-scheduler-hub.md"),
            ("docs-hygiene", "references/drift-guards-and-ratchets.md"),
        ):
            ref_md = HARNESS / "skills" / skill / rel_ref
            self.assertTrue(ref_md.is_file(), f"missing {ref_md}")
            self.assertIn(rel_ref, (HARNESS / "skills" / skill / "SKILL.md").read_text(encoding="utf-8"))
            paths_to_check.append(ref_md)

        mobile_md = HARNESS / "skills" / "test-engineering" / "references" / "mobile-testing.md"
        appium_md = HARNESS / "skills" / "test-engineering" / "references" / "appium-resilience-and-locators.md"
        self.assertTrue(appium_md.is_file(), f"missing {appium_md}")
        self.assertIn("appium-resilience-and-locators.md", mobile_md.read_text(encoding="utf-8"))
        self.assertIn("references/mobile-testing.md", (HARNESS / "skills" / "test-engineering" / "SKILL.md").read_text(encoding="utf-8"))
        paths_to_check.append(appium_md)

        self.assertEqual([], hyg.markdown_fragment_failures(ROOT, paths=tuple(paths_to_check)))
        self.assertEqual([], hyg.gitignore_duplicate_failures(ROOT))

        with _TD() as td:
            fx = Path(td)
            (fx / ".gitignore").write_text(".venv/\nbuild/\n.venv/\n", encoding="utf-8")
            self.assertEqual(1, len(hyg.gitignore_duplicate_failures(fx)))
            (fx / "target.md").write_text("# Real Heading\nline 2\n", encoding="utf-8")
            (fx / "source.md").write_text("[ok](target.md#real-heading)\n[bad-anchor](target.md#nope)\n[bad-line](target.md#L99)\n", encoding="utf-8")
            errs = hyg.markdown_fragment_failures(fx, paths=(fx / "source.md",))
            self.assertEqual(2, len(errs), errs)


if __name__ == "__main__":
    unittest.main()
