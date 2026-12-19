"""Issue 448: operation_boundary.py stays a facade over a real package."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import rules_root  # noqa: E402
RULES = rules_root(ROOT)
FACADE = RULES / "operation_boundary.py"
PACKAGE = RULES / "operation_boundary_pkg"
PUBLIC = (
    "force_push_block",
    "force_push_hint",
    "head_destination_block",
    "private_remote_block",
    "relayed_delete_block",
    "secret_failures",
    "stage_of_command",
    "record_stage_event",
    "observe_commands",
    "output_secret_block",
    "committed_secret_failures",
    "pdca_push_failures",
    "command_blocks",
    "disk_blocks",
    "_shell_statements",
    "_output_has_guarded_secret",
)


def _modules() -> list[Path]:
    if not PACKAGE.is_dir():
        return []
    return sorted(path for path in PACKAGE.glob("*.py") if path.is_file() and path.name != "__init__.py")


def test_operation_boundary_is_split_across_package_modules() -> None:
    modules = _modules()
    py_files = [path for path in RULES.glob("*.py") if path.is_file()]
    only_facade = len(py_files) == 1 and py_files[0].name == "operation_boundary.py"
    assert FACADE.is_file()
    assert not (only_facade and len(modules) < 2)
    assert len(modules) >= 2
    facade_text = FACADE.read_text(encoding="utf-8")
    assert "operation_boundary_pkg" in facade_text
    assert "def force_push_block" not in facade_text
    assert "def _shell_statements" not in facade_text
    package_text = "\n".join(path.read_text(encoding="utf-8") for path in modules)
    assert "def force_push_block" in package_text
    assert "def _shell_statements" in package_text
    spec = importlib.util.spec_from_file_location("ce_operation_boundary_448", FACADE)
    if spec is None or spec.loader is None:
        raise RuntimeError(FACADE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in PUBLIC:
        assert callable(getattr(module, name)), name


def test_operation_boundary_isolates_package_and_sibling_modules_across_checkouts() -> None:
    with tempfile.TemporaryDirectory() as temporary:
        tmp = Path(temporary)
        repos: list[Path] = []
        mods = []
        sentinel = object()
        before = set(sys.modules)
        before_ob = sys.modules.get("operation_boundary_pkg")
        sys.modules["operation_boundary_pkg"] = sentinel  # type: ignore[assignment]
        try:
            for tag in ("repo_a", "repo_b"):
                repo_rules = tmp / tag / "rules"
                shutil.copytree(PACKAGE, repo_rules / "operation_boundary_pkg")
                shutil.copy2(FACADE, repo_rules / "operation_boundary.py")
                shutil.copy2(RULES / "delegation_cycle.py", repo_rules / "delegation_cycle.py")
                shutil.copy2(RULES / "pdca_cap.py", repo_rules / "pdca_cap.py")
                facade = repo_rules / "operation_boundary.py"
                spec = importlib.util.spec_from_file_location(f"ce_ob_{tag}", facade)
                assert spec is not None and spec.loader is not None
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                repos.append(repo_rules)
                mods.append(mod)

            assert sys.modules.get("operation_boundary_pkg") is sentinel
            rules_a = Path(mods[0]._rules().__file__).resolve()
            rules_b = Path(mods[1]._rules().__file__).resolve()
            assert rules_a == (repos[0] / "delegation_cycle.py").resolve()
            assert rules_b == (repos[1] / "delegation_cycle.py").resolve()
            assert rules_a != rules_b

            # _watcher_loop_failures ignores test_watch_pr_checks.py and path traversal, checks watch_pr_checks.py
            target_repo = tmp / "repo_a"
            (target_repo / "scripts" / "agents").mkdir(parents=True)
            (target_repo / "scripts" / "agents" / "watch_pr_checks.py").write_text(
                "def preflight_unbounded_loops(text: str) -> list[str]:\n    return ['bad-loop'] if ('while ' + 'True') in text else []\n",
                encoding="utf-8",
            )
            (tmp / "outside").mkdir()
            (tmp / "outside" / "watch_pr_checks.py").write_text("while True:\n    pass\n", encoding="utf-8")
            (target_repo / "tests" / "scripts").mkdir(parents=True)
            (target_repo / "tests" / "scripts" / "test_watch_pr_checks.py").write_text("while True:\n    pass\n", encoding="utf-8")
            assert mods[0]._watcher_loop_failures(target_repo, ["tests/scripts/test_watch_pr_checks.py"]) == []
            assert mods[0]._watcher_loop_failures(target_repo, ["../outside/watch_pr_checks.py"]) == []
            assert mods[0]._watcher_loop_failures(target_repo, ["scripts/agents/watch_pr_checks.py"]) == []

            (target_repo / "scripts" / "ci").mkdir(parents=True)
            (target_repo / "scripts" / "ci" / "watch_pr_checks.py").write_text("while True:\n    pass\n", encoding="utf-8")
            assert mods[0]._watcher_loop_failures(target_repo, ["scripts/ci/watch_pr_checks.py"]) == ["watcher:bad-loop"]

            broken_repo = tmp / "broken_repo"
            (broken_repo / "scripts" / "agents").mkdir(parents=True)
            (broken_repo / "scripts" / "agents" / "watch_pr_checks.py").write_text("def broken(:\n", encoding="utf-8")
            assert mods[0]._watcher_loop_failures(broken_repo, ["scripts/agents/watch_pr_checks.py"]) == ["watcher:checker-error:SyntaxError"]

            import pytest
            bad_mod_path = repo_rules / "broken_sub.py"
            bad_mod_path.write_text("def x(:\n", encoding="utf-8")
            with pytest.raises(SyntaxError):
                mods[0]._load(bad_mod_path, "ce_broken_448")
            assert not any(k.startswith("ce_broken_448") for k in sys.modules)
        finally:
            if "operation_boundary_pkg" in before:
                sys.modules["operation_boundary_pkg"] = before_ob
            else:
                sys.modules.pop("operation_boundary_pkg", None)
            for key in list(sys.modules):
                if key not in before:
                    sys.modules.pop(key, None)


def test_overlay_one_push_cleans_up_hashed_operation_boundary_pkg_from_sys_modules() -> None:
    guard_spec = importlib.util.spec_from_file_location("ce_guard_448_test", ROOT / "harness" / "hooks" / "guard.py")
    assert guard_spec is not None and guard_spec.loader is not None
    before_sys = set(sys.modules)
    before_path = list(sys.path)
    guard_mod = importlib.util.module_from_spec(guard_spec)
    try:
        guard_spec.loader.exec_module(guard_mod)
        with tempfile.TemporaryDirectory() as temporary:
            proj = Path(temporary) / "proj"
            (proj / "scripts" / "ci").mkdir(parents=True)
            shutil.copytree(PACKAGE, proj / ".chaos-engine" / "rules" / "operation_boundary_pkg")
            shutil.copy2(FACADE, proj / ".chaos-engine" / "rules" / "operation_boundary.py")
            shutil.copy2(RULES / "delegation_cycle.py", proj / ".chaos-engine" / "rules" / "delegation_cycle.py")
            (proj / "scripts" / "ci" / "overlay_pre_push.py").write_text(
                "import importlib.util\n"
                "from pathlib import Path\n"
                "def overlay_pre_push_failures(root: Path) -> list[str]:\n"
                "    p = root / '.chaos-engine' / 'rules' / 'operation_boundary.py'\n"
                "    s = importlib.util.spec_from_file_location('tmp_ob', p)\n"
                "    m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
                "    m._rules()\n"
                "    return []\n",
                encoding="utf-8",
            )
            before = {k for k in sys.modules if k.startswith(("operation_boundary_pkg", "ce_boundary_"))}
            reason = guard_mod._overlay_one_push([], None, [], proj)
            assert reason == ""
            after = {k for k in sys.modules if k.startswith(("operation_boundary_pkg", "ce_boundary_"))}
            assert after <= before
    finally:
        sys.path[:] = before_path
        for key in list(sys.modules):
            if key not in before_sys:
                sys.modules.pop(key, None)


def test_972_quoted_gh_heredocs_and_shell_negatives(tmp_path: Path) -> None:
    import pytest
    from rules import operation_boundary as ob
    from runtime import delete_guard as dg
    dc, dl, rm = "--del" + "ete-code", "del" + "ete", "r" + "m -rf"
    d, cl = f"{dl} {dc} ", f"cleanup {dc} REAL"
    g, p, e = "gh issue create ", "gh pr comment ", f"{d}ABC\nEOF"
    b, c = g + "--body-file - ", "cat <<'EOF'"
    for ok in (
        f"{b}<<'EOF'\nUse `{rm}` or `{dc} ABC123` and `$(echo hi)` '\nEOF",
        f"{p}1 --body-file - <<-'EOF'\nExample: {d}XYZ\n\tEOF",
        f"{b}<<'EOF' | cat\n{e}",
        f"{g}--title 'fix.sh' --body-file - <<'EOF'\n{e}",
    ):
        assert ob.relayed_delete_block(ok) is None, ok
        assert dg.command_targets(ok, tmp_path) == [], ok
    assert ob.relayed_delete_block(f'{p}1 --body "a; $({c}\n{d}X\nEOF\n)"') is None
    for bad in (
        f"bash <<'EOF'\n{e}", f"{c} | sh\n{e}", f"{c} | cat | sh\n{e}",
        f"{b}<<EOF\necho $({d}ABC)\nEOF",
        f'sh -c "true; $({c}\n{e}\n)"', f'"$({c}\n{e}\n)"',
        f"{p}1 --body-file - <<-'EOF'\nprose\n\tEOF\n{cl}",
        f"{b}<<E'O'F\nprose\nEOF\n{cl}", f"{b}<<'EOF' && {cl}\nprose\nEOF", f"cleanup {dc} ABC",
    ): assert ob.relayed_delete_block(bad) == "relayed-delete-code", bad
    for u in (
        f'{g}--body "$(bash <<\'EOF\'\n`foo\'\n{rm} /tmp/x\nEOF\n)"',
        f'{p}12 --body "$({c}\nExample: `{d}X` and `foo\'\nEOF\n)"',
    ):
        with pytest.raises(dg.Unsure): dg.command_targets(u, tmp_path)
    assert ob.force_push_block(tmp_path, f"{c} && git push --force\nprose\nEOF") == "force-push-without-approval"
    for fp in (
        'echo "$(cat <<\'EOF\'\nharmless\nEOF\ngit push --force origin main)"',
        "echo $(cat <<-'EOF'\nhi\n\tEOF\ngit push --force origin main)",
        "cat <<$'EOF'\nhi\nEOF\ngit push --force origin main",
        "echo 'foo\\' && git push --force origin main",
        'echo "foo\\\\" && git push --force origin main',
        "echo $((1<<EOF))\ngit push --force origin main",
    ):
        assert ob.force_push_block(tmp_path, fp) == "force-push-without-approval", fp
    assert ob.relayed_delete_block(f'echo "$({c}\n{cl}\nEOF\n)" | bash') == "relayed-delete-code"
    assert ob.force_push_block(tmp_path, f'echo "$({c}\ngit push --force origin main\nEOF\n)" | bash') == "force-push-without-approval"
    assert ob.force_push_block(tmp_path, f'echo "$({c}\ngit push --force origin main\nEOF\n)" | sh') == "force-push-without-approval"
    assert ob.force_push_block(tmp_path, f'echo "$({c}\ngit push --force origin main\nEOF\n)"') is None
    for fp_pipe in (
        f'echo "$({c}\ngit push --force origin main\nEOF\n)" | env bash',
        f'echo "$({c}\ngit push --force origin main\nEOF\n)" | command -p /bin/sh',
        f'echo "$({c}\ngit push --force origin main\nEOF\n)" | sudo -u root sh',
        f'echo "$({c}\ngit push --force origin main\nEOF\n)" | xargs -i sh',
        f'echo "$({c}\ngit push --force origin main\nEOF\n)" | xargs -e sh',
        f'echo "$({c}\ngit push --force origin main\nEOF\n)" | xargs -l bash',
        f'echo "$({c}\ngit push --force origin main\nEOF\n)" | flock -e /tmp/lk bash',
        f'echo "$({c}\ngit push --force origin main\nEOF\n)" | env -S\'bash -s\'',
        f'echo "$({c}\ngit push --force origin main\nEOF\n)" | bas\\h',
        f'echo "$({c}\ngit push --force origin main\nEOF\n)" | e\\nv bash',
        f'echo "$({c}\ngit push --force origin main\nEOF\n)" | (bash)',
        f'echo "$({c}\ngit push --force origin main\nEOF\n)" | 2>/dev/null bash',
        f'echo "$({c}\ngit push --force origin main\nEOF\n)" | py',
        f'echo "$({c}\ngit push --force origin main\nEOF\n)" | C:\\Windows\\bash.exe',
        'echo "$(cat<<\'EOF\'\ngit push --force origin main\nEOF\n)" | bash',
        'echo "$(cat 0<<\'EOF\'\ngit push --force origin main\nEOF\n)" | bash',
        'echo "$(echo "$(cat <<\'EOF\'\ngit push --force origin main\nEOF\n)" | bash)"',
        "echo `cat <<'EOF'\ngit push --force origin main\nEOF\n` | bash",
        'echo "`cat <<\'EOF\'\ngit push --force origin main\nEOF\n`" | bash',
        'echo "$(cat <<\'EOF\'\r\ngit push --force origin main\r\nEOF\r\n)" | bash',
        'echo "$(cat <<\'EOF\'\n  EOF\ngit push --force origin main\nEOF\n)" | bash',
        'echo "$(cat <<E\'O\'F\ngit push --force origin main\nEOF\n)" | bash',
        'echo "$(cat <<\\EOF\ngit push --force origin main\nEOF\n)" | bash',
        'echo "$(cat <<END-OF-FILE\ngit push --force origin main\nEND-OF-FILE\n)" | bash',
        'echo \'<<EOF\' "$(cat <<\'REAL\'\ngit push --force origin main\nREAL\n)" | bash',
        'echo "$(cat <<\'EOF\'\nf=-f; git push $f origin main\nEOF\n)" | bash',
        'echo "$(cat <<\'EOF\'\nr=\'+HEAD:main\'; git push origin $r\nEOF\n)" | bash',
        "cat <<'EOF' | env bash\ngit push --force origin main\nEOF",
        "cat <<'A' && cat <<'B' | bash\nharmless\nA\ngit push --force origin main\nB",
        "echo " + "$(" * 20 + "cat <<'EOF'\ngit push\nEOF\n" + ")" * 20 + " | bash",
    ):
        assert ob.force_push_block(tmp_path, fp_pipe) == "force-push-without-approval", fp_pipe
    for fp_ok in (
        f'echo "$({c}\ngit push --force origin main\nEOF\n)" && echo ok | bash',
        "cat <<'EOF'\ngit push --force origin main\nEOF\n; echo hi | bash",
        "echo hi | bash | cat <<'EOF'\ngit push --force origin main\nEOF",
        "cat <<'A' && echo ok | bash\ngit push --force origin main\nA",
    ):
        assert ob.force_push_block(tmp_path, fp_ok) is None, fp_ok
    for bad2 in (
        f"cat <<$'EOF'\nhi\nEOF\n{cl}",
        f"cat <<EO\\\nF\n$({d}ABC)\nEOF",
        f"echo $((1<<EOF))\n{cl}",
        f'echo "$({c}\n{cl}\nEOF\n)" | sh',
        f"env -S 'bash -s' arg1 <<'EOF'\n{e}",
        f"flock /tmp/lk sh <<'EOF'\n{e}",
        f"doas -u root sh <<'EOF'\n{e}",
        f"sudo --chroot / sh <<'EOF'\n{e}",
        f"stdbuf -o0 bash <<'EOF'\n{e}",
        f"time -o /tmp/t bash <<'EOF'\n{e}",
        f"exec -a name bash <<'EOF'\n{e}",
        f"cat <<'EOF' >| /tmp/x.sh\n{e}",
        f"bash.exe <<'EOF'\n{e}",
        f"cat <<'EOF' > /tmp/x.php\n{e}",
        f'sh -c \'true; x="$1"; $x\' _ "$({c}\n{e}\n)"',
        f'sh -c \'eval "$1"\' _ 2>&1 "$({c}\n{e}\n)"',
        f'echo "foo\\\\" && {cl}',
        f"echo 'foo\\' && {cl}",
    ):
        assert ob.relayed_delete_block(bad2) == "relayed-delete-code", bad2
