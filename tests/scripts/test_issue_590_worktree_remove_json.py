"""A worktree-remove loop must name the delete-guard failure (#590)."""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from runtime.repo_layout import hooks_root  # noqa: E402

HOOK = hooks_root(ROOT) / "guard.py"
LIFECYCLE = hooks_root(ROOT) / "lifecycle.py"
GENERIC = "Lifecycle hook produced invalid JSON output."


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


class WorktreeRemoveJsonTest(unittest.TestCase):
    def setUp(self) -> None:
        self.guard = _load("ce_guard_590", HOOK)
        self.lifecycle = _load("ce_lifecycle_590", LIFECYCLE)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        origin = base / "origin.git"
        self.repo = base / "repo"
        subprocess.run(["git", "init", "--bare", str(origin)], check=True, capture_output=True)
        subprocess.run(["git", "clone", str(origin), str(self.repo)], check=True, capture_output=True)
        _git(self.repo, "checkout", "-B", "main")
        _git(self.repo, "config", "user.email", "t@example.invalid")
        _git(self.repo, "config", "user.name", "Test")
        (self.repo / "a.txt").write_text("base\n", encoding="utf-8")
        _git(self.repo, "add", "a.txt")
        _git(self.repo, "commit", "-m", "base")
        _git(self.repo, "push", "-u", "origin", "main")
        _git(self.repo, "remote", "set-head", "origin", "main")
        self.dirty = base / "wt-dirty"
        subprocess.run(["git", "-C", str(self.repo), "worktree", "add", "-b", "feat-dirty", str(self.dirty), "origin/main"], check=True, capture_output=True, )
        (self.dirty / "dirty.txt").write_text("wip\n", encoding="utf-8")

    def _decision(self, command: str) -> tuple[int, dict]:
        event = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(self.repo), "tool_input": {"command": command}, }
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = self.lifecycle.run_hook_protocol(json.dumps(event), {"PreToolUse": self.guard._guarded_event}, host_for_input=lambda _raw: "portable", )
        rendered = stdout.getvalue().strip()
        self.assertTrue(rendered, stderr.getvalue())
        payload = json.loads(rendered)
        self.assertIsInstance(payload, dict)
        return code, payload

    def test_single_remove_names_delete_guard(self) -> None:
        code, payload = self._decision(f"git worktree remove --force {self.dirty}")
        self.assertEqual(2, code)
        self.assertIn("dirty", payload["reason"])
        self.assertNotEqual(GENERIC, payload["reason"])

    def test_many_literal_removes_name_delete_guard(self) -> None:
        missing = [str(Path(self.temp.name) / f"missing-{index}") for index in range(12)]
        command = "\n".join([f"git worktree remove --force {path}" for path in missing] + [f"git worktree remove --force {self.dirty}", "git worktree list"])
        code, payload = self._decision(command)
        self.assertEqual(2, code)
        self.assertIn("dirty", payload["reason"])
        self.assertNotEqual(GENERIC, payload["reason"])

    def test_variable_remove_loop_names_the_failure(self) -> None:
        command = ("for path in /tmp/ce-wt-a /tmp/ce-wt-b; do\n" '  git worktree remove --force "$path"\n' "done\n")
        code, payload = self._decision(command)
        self.assertEqual(2, code)
        reason = payload["reason"]
        self.assertNotEqual(GENERIC, reason)
        self.assertIn("Delete guard (#489)", reason)
        self.assertNotIn(GENERIC, reason)

    def test_generic_callback_exception_stays_protocol_error(self) -> None:
        def boom(_event, _host):
            raise RuntimeError("boom")

        stdout = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
            code = self.lifecycle.run_hook_protocol(json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {}}), {"PreToolUse": boom}, host_for_input=lambda _raw: "portable", )
        self.assertEqual(2, code)
        self.assertEqual(GENERIC, json.loads(stdout.getvalue())["reason"])

    def test_overlay_checker_crash_stays_named(self) -> None:
        project = Path(self.temp.name) / "overlay-project"
        script = project / "scripts" / "ci" / "overlay_pre_push.py"
        script.parent.mkdir(parents=True)
        script.write_text("def overlay_pre_push_failures(project):\n    raise RuntimeError('boom overlay')\n", encoding="utf-8", )
        reason = self.guard._overlay_one_push([], None, [], project)
        self.assertTrue(reason.startswith("overlay pre-push contract failed:"))
        self.assertIn("boom overlay", reason)
        self.assertNotIn(GENERIC, reason)


class WorktreeOverlayUnadoptTests(unittest.TestCase):
    """Consolidated #667 Wave 1 worktree_overlay unadopt tests (#673)."""

    def _seed(self) -> tuple[Path, Path, object]:
        sys.path.insert(0, str(ROOT / "harness"))
        from runtime import worktree_overlay as wo

        base = Path(self.temp.name) if hasattr(self, "temp") else None
        if base is None:
            td = tempfile.TemporaryDirectory()
            self.addCleanup(td.cleanup)
            base = Path(td.name)
        origin = base / "origin-ov.git"
        primary = base / "repo-ov"
        subprocess.run(["git", "init", "--bare", str(origin)], check=True, capture_output=True)
        subprocess.run(["git", "clone", str(origin), str(primary)], check=True, capture_output=True)
        _git(primary, "checkout", "-B", "main")
        _git(primary, "config", "user.email", "t@example.invalid")
        _git(primary, "config", "user.name", "Test")
        (primary / "README.md").write_text("base\n", encoding="utf-8")
        _git(primary, "add", "README.md")
        _git(primary, "commit", "-m", "init")
        _git(primary, "push", "-u", "origin", "main")
        _git(primary, "remote", "set-head", "origin", "main")
        for rel, body in (
            (".chaos-engine/skills/chaos-engine/SKILL.md", "# CE\n"),
            (".chaos-engine/VERSION", "1.20261206.15\n"),
            (".grok/rules/companions.md", "# companions\n"),
            (".claude/skills/chaos-engine/SKILL.md", "# claude\n"),
            (".agents/skills/chaos-engine/SKILL.md", "# agents\n"),
        ):
            p = primary / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")
        wt = primary / ".chaos-engine-state" / "worktrees" / "epic-652"
        wt.parent.mkdir(parents=True)
        subprocess.run(["git", "-C", str(primary), "worktree", "add", "-b", "epic-652", str(wt), "origin/main"], check=True, capture_output=True)
        wo.materialize(primary, wt, transactional=True)
        return primary, wt, wo

    def test_materialize_records_adopted_paths_and_unadopt_cleans_unmodified(self) -> None:
        import hashlib

        primary, wt, wo = self._seed()
        manifest_path = wt / ".chaos-engine-state" / "adopted-paths.json"
        self.assertTrue(manifest_path.is_file())
        files = json.loads(manifest_path.read_text(encoding="utf-8"))["files"]
        for rel in (".grok/rules/companions.md", ".claude/skills/chaos-engine/SKILL.md", ".agents/skills/chaos-engine/SKILL.md"):
            self.assertIn(rel, files)
        self.assertEqual(hashlib.sha256((wt / ".grok/rules/companions.md").read_bytes()).hexdigest(), files[".grok/rules/companions.md"])
        removed = wo.unadopt(wt, primary=primary)
        self.assertIn(".grok/rules/companions.md", removed)
        self.assertFalse((wt / ".grok/rules/companions.md").exists())
        self.assertFalse(manifest_path.exists())

    def test_unadopt_refuses_fail_closed_on_user_edit_or_extra_file(self) -> None:
        primary, wt, wo = self._seed()
        companions = wt / ".grok" / "rules" / "companions.md"
        companions.write_text("# user edited\n", encoding="utf-8")
        with self.assertRaises(wo.OverlayLocalEditError) as ctx:
            wo.unadopt(wt, primary=primary)
        self.assertIn(".grok/rules/companions.md", str(ctx.exception))
        self.assertTrue(companions.is_file())
        companions.write_text("# companions\n", encoding="utf-8")
        extra = wt / ".grok" / "notes.txt"
        extra.write_text("user notes\n", encoding="utf-8")
        with self.assertRaises(wo.OverlayLocalEditError) as ctx2:
            wo.unadopt(wt, primary=primary)
        self.assertIn(".grok/notes.txt", str(ctx2.exception))
        self.assertTrue(extra.is_file() and companions.is_file())

    def test_unadopt_cli_returns_nonzero_on_modified_file(self) -> None:
        primary, wt, wo = self._seed()
        companions = wt / ".grok" / "rules" / "companions.md"
        companions.write_text("# modified\n", encoding="utf-8")
        self.assertEqual(2, wo.main(["unadopt", "--session", str(wt), "--primary", str(primary)]))
        companions.write_text("# companions\n", encoding="utf-8")
        self.assertEqual(0, wo.main(["unadopt", "--session", str(wt), "--primary", str(primary)]))

    def test_unadopt_without_manifest_cleans_unmodified_and_refuses_modified_or_unknown(self) -> None:
        primary, wt, wo = self._seed()
        manifest_path = wt / ".chaos-engine-state" / "adopted-paths.json"
        manifest_path.unlink()

        # Without manifest, locally edited adopted file must fail-closed before deleting anything.
        companions = wt / ".grok" / "rules" / "companions.md"
        companions.write_text("# user edit without manifest\n", encoding="utf-8")
        with self.assertRaises(wo.OverlayLocalEditError) as mod_ctx:
            wo.unadopt(wt, primary=primary)
        self.assertIn(".grok/rules/companions.md", str(mod_ctx.exception))
        self.assertTrue((wt / ".claude/skills/chaos-engine/SKILL.md").is_file())

        # Restore primary content; unknown file in adopted dir also refuses fail-closed.
        companions.write_text("# companions\n", encoding="utf-8")
        extra = wt / ".grok" / "user-extra.md"
        extra.write_text("custom\n", encoding="utf-8")
        with self.assertRaises(wo.OverlayLocalEditError) as unk_ctx:
            wo.unadopt(wt, primary=primary)
        self.assertIn(".grok/user-extra.md", str(unk_ctx.exception))
        self.assertTrue(extra.is_file() and companions.is_file())

        # With only primary-identical copies remaining and no manifest, unadopt cleans them.
        extra.unlink()
        removed = wo.unadopt(wt, primary=primary)
        self.assertIn(".grok/rules/companions.md", removed)
        self.assertIn(".claude/skills/chaos-engine/SKILL.md", removed)
        self.assertFalse(companions.exists())

    def test_ensure_delegate_hooks_records_adopted_manifest(self) -> None:
        primary, wt, wo = self._seed()
        manifest_path = wt / ".chaos-engine-state" / "adopted-paths.json"
        manifest_path.unlink()
        (primary / ".chaos-engine" / "hooks" / "launch.py").parent.mkdir(parents=True, exist_ok=True)
        for name in wo._REQUIRED_DELEGATE_HOOKS:
            src_hook = ROOT / "harness" / "hooks" / name
            dst_hook = primary / ".chaos-engine" / "hooks" / name
            if src_hook.is_file():
                dst_hook.write_bytes(src_hook.read_bytes())
            else:
                dst_hook.write_text(f"# real hook {name}\n" * 400, encoding="utf-8")
        for name in wo._REQUIRED_DELEGATE_ROOTS:
            (primary / ".chaos-engine" / name).write_text(f"# root {name}\n", encoding="utf-8")
        wo.ensure_delegate_hooks(primary, wt)
        self.assertTrue(manifest_path.is_file())
        recorded = json.loads(manifest_path.read_text(encoding="utf-8"))["files"]
        self.assertIn(".grok/rules/companions.md", recorded)
        self.assertIn(".claude/skills/chaos-engine/SKILL.md", recorded)

    def test_unadopt_without_manifest_fails_closed_on_ls_files_error_and_keeps_editable(self) -> None:
        from unittest import mock

        primary, wt, wo = self._seed()
        (wt / ".chaos-engine-state" / "adopted-paths.json").unlink()
        # Consumer-editable file inside .agents/ must not be deleted even if matching primary.
        for folder in (primary, wt):
            p = folder / ".agents" / "skills" / "README.md"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("# consumer doc\n", encoding="utf-8")
        with mock.patch.object(wo, "_git", return_value=None):
            with self.assertRaises(wo.OverlayLocalEditError):
                wo.unadopt(wt, primary=primary)
        wo.unadopt(wt, primary=primary)
        self.assertTrue((wt / ".agents" / "skills" / "README.md").is_file())
