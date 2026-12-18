"""Regression tests for mega PR #970 covering #960-#969."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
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
        with tempfile.TemporaryDirectory() as tmp:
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
        with tempfile.TemporaryDirectory() as tmp:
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

    def test_scrub_no_false_positives_and_retro_cli_distill(self) -> None:
        # Ordinary identifiers must never be corrupted.
        self.assertEqual(
            rd.scrub_distill_text("Check skill_name skip_tests skeleton_key pkill_worker"),
            "Check skill_name skip_tests skeleton_key pkill_worker",
        )
        # Newly covered secrets/paths must be redacted cleanly.
        leak = "Leak ghr_1234567890abcdef glpat-1234567890abcdef auth=dummyval1234 /media/alice/w/a.py C:/Users/alice/repo /opt/secret/cfg.yml"
        scrubbed = rd.scrub_distill_text(leak)
        for bad in ("ghr_1234567890abcdef", "glpat-1234567890abcdef", "dummyval1234", "/media/alice", "C:/Users/alice", "/opt/secret"):
            self.assertNotIn(bad, scrubbed)
        self.assertEqual(rd.route_pillar("Monthly budget review with sponsor"), "business")
        # End-to-end CLI smoke preserving **bold** markdown and honoring manifest excludedPaths.
        with tempfile.TemporaryDirectory() as tmp:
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


class TestHooksAndStores969(unittest.TestCase):
    def test_help_invocation_and_regex_literals_not_flagged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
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
            # Negative: forged argparse comment, print('--help'), top-level write, or extra args must NOT skip.
            self.assertFalse(dg._script_invoked_for_help_dg("# argparse\nPath('src/app.py').write_text('x')\n", ["--help"]))
            self.assertFalse(dg._script_invoked_for_help_dg("print('--help')\nPath('x.py').write_text('1')\n", ["--help"]))
            self.assertFalse(dg._script_invoked_for_help_dg("import argparse\nfrom pathlib import Path\nPath('x.py').write_text('1')\nargparse.ArgumentParser().parse_args()\n", ["--help"]))
            self.assertFalse(dg._script_invoked_for_help_dg("import argparse\nargparse.ArgumentParser().parse_args()\n", ["write", "--help"]))
            # Dynamic routes & >6-word spaced paths must stay detected.
            self.assertIsNotNone(dg._product_edit_path("app/users/[id]/page.tsx", parent / "child"))
            self.assertIsNotNone(dg._product_edit_path("src/routes/[...rest]/+page.svelte", parent / "child"))
            self.assertIsNotNone(dg._product_edit_path("a b c d e f g/app.py", parent / "child"))

    def test_cd_relative_path_targets_child_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            child = _init_repo(parent / "child")
            cmd = "cd child && mkdir -p build/out"
            targets = dg._script_targets([cmd], parent)
            self.assertEqual(targets, [(child / "build" / "out").resolve().as_posix()])
            # cd flags (-P, -L, --) resolve to target dir, not flag token.
            self.assertEqual(dg._statement_cd_target("cd -P child", parent), child.resolve())
            self.assertEqual(dg._statement_cd_target("cd -L -- child", parent), child.resolve())
            self.assertEqual(rj._command_target_paths(("cd -P sibling",)), ["sibling"])
            self.assertEqual(rj._command_target_paths(("cd -- sibling",)), ["sibling"])
            # Heredoc after cd resolves relative paths against the cd target.
            hd_cmd = f"cd {child} && python3 - <<EOF\nopen('src/rel.py', 'w').write('x')\nEOF"
            self.assertEqual(dg._script_targets([hd_cmd], parent), [(child / "src" / "rel.py").resolve().as_posix()])

    def test_nonexistent_non_repo_file_does_not_become_root_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "missing-dir" / "artifact.md"
            resolved_eg = eg.resolve_entry_root(target)
            resolved_lc = lc.resolve_project_root(target)
            self.assertNotEqual(resolved_eg, target)
            self.assertNotEqual(resolved_lc, target)
            self.assertEqual(resolved_eg, Path(tmp).resolve())
            self.assertEqual(resolved_lc, Path(tmp).resolve())

    def test_payload_root_omitted_from_stop_repo_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            payload = Path(tmp) / "payload" / "deadbeef"
            payload.mkdir(parents=True)
            (payload / "tool.py").write_text("# stub\n", encoding="utf-8")
            (payload / "install.py").write_text("# stub\n", encoding="utf-8")
            workspace = Path(tmp) / "ws"
            workspace.mkdir()
            msg = "Run tool.py retrieve --store graphify \"q\""
            self.assertEqual(rj._with_repo_flag(msg, payload, workspace), msg)

    def test_delete_guard_gitignored_venv_and_store_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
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
            # Negative: nested .git inside ignored .venv must NOT be exempted.
            nested_repo = repo / ".venv" / "src" / "editable-pkg"
            nested_repo.mkdir(parents=True)
            (nested_repo / ".git").mkdir()
            self.assertTrue(del_guard._git_reason(repo / ".venv", repo))
            # Store snapshot detached worktree is removable cleanly; named branch is NOT exempted.
            head = _git(repo, "rev-parse", "HEAD").stdout.strip()
            snap = repo / ".git" / "chaos-engine" / "store-snapshot"
            snap.parent.mkdir(parents=True, exist_ok=True)
            _git(repo, "worktree", "add", "--detach", str(snap), head)
            self.assertEqual(del_guard._worktree_remove_reason(snap, forced=False), "")
            _git(snap, "checkout", "-b", "user-work")
            self.assertFalse(del_guard._is_ce_store_snapshot_worktree(snap))
            _git(snap, "checkout", "--detach", head)
            self.assertTrue(del_guard._is_ce_store_snapshot_worktree(snap))
            st.cleanup_store_snapshot(repo, repo / ".git")
            self.assertFalse(snap.exists())

    def test_stores_user_scope_not_defeated_by_empty_git_dir_and_bounded_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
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
        with tempfile.TemporaryDirectory() as tmp:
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


if __name__ == "__main__":
    unittest.main()
