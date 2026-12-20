"""#811: unified dynamic importlib loader, sys.modules rollback, CE_HOOK_TRACE diagnostics, and bare_exec_module AST check."""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


PART_LOADER = _load("ce_test_part_loader_811", ROOT / "harness" / "hooks" / "_part_loader.py")
RUNTIME_LOADER = _load("ce_test_runtime_loader_811", ROOT / "harness" / "runtime" / "_loader.py")
HYGIENE = _load("ce_test_hygiene_811", ROOT / "scripts" / "ci" / "check_repo_hygiene.py")


def test_dataclass_modules_load_cleanly_811() -> None:
    targets = (
        ("ce_811_session_id", ROOT / "harness" / "runtime" / "session_identity.py"),
        ("ce_811_install_cfg", ROOT / "harness" / "runtime" / "install_config.py"),
        ("ce_811_mobile_retro", ROOT / "harness" / "runtime" / "mobile_retro.py"),
        ("ce_811_mem_dump", ROOT / "harness" / "rules" / "memory_full_dump.py"),
    )
    try:
        for mod_name, path in targets:
            loaded = PART_LOADER.load_module(mod_name, path)
            assert sys.modules.get(mod_name) is loaded
        cached = RUNTIME_LOADER.load_cached("ce_811_cached_cfg", ROOT / "harness" / "runtime" / "install_config.py")
        assert RUNTIME_LOADER.load_cached("ce_811_cached_cfg", ROOT / "harness" / "runtime" / "install_config.py") is cached
    finally:
        for mod_name, _ in targets:
            sys.modules.pop(mod_name, None)
        sys.modules.pop("ce_811_cached_cfg", None)


def test_failure_rollback_and_ce_hook_trace_811(tmp_path: Path, monkeypatch, capsys) -> None:
    broken = tmp_path / "broken_mod.py"
    broken.write_text("def boom():\n    raise RuntimeError('secret_value')\nboom()\n", encoding="utf-8")
    mod_name = "ce_811_broken_test"
    sys.modules.pop(mod_name, None)

    monkeypatch.delenv("CE_HOOK_TRACE", raising=False)
    with pytest.raises(RuntimeError):
        PART_LOADER.load_module(mod_name, broken)
    assert mod_name not in sys.modules
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""

    trace = tmp_path / "hook-trace.log"
    monkeypatch.setenv("CE_HOOK_TRACE", str(trace))
    sentinel = object()
    sys.modules[mod_name] = sentinel  # type: ignore[assignment]
    try:
        assert PART_LOADER.load_optional(mod_name, broken, cache=False) is None
        assert sys.modules.get(mod_name) is sentinel
        assert PART_LOADER.load_optional(mod_name, tmp_path / "absent.py") is None
    finally:
        sys.modules.pop(mod_name, None)

    lines = trace.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert "load_error" in lines[0] and mod_name in lines[0] and "RuntimeError" in lines[0]


def test_mtime_cache_reloads_when_updated_811(tmp_path: Path) -> None:
    mod_file = tmp_path / "dynamic_ver.py"
    mod_name = "ce_811_mtime_mod"
    try:
        mod_file.write_text("VALUE = 1\n", encoding="utf-8")
        first = PART_LOADER.load_module(mod_name, mod_file, cache=True, check_mtime=True)
        assert first.VALUE == 1
        assert PART_LOADER.load_module(mod_name, mod_file, cache=True, check_mtime=True) is first

        mod_file.write_text("VALUE = 2\n", encoding="utf-8")
        st = mod_file.stat()
        os.utime(mod_file, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))
        second = PART_LOADER.load_module(mod_name, mod_file, cache=True, check_mtime=True)
        assert second is not first and second.VALUE == 2
        # Same-second cache=False reload (hook_daemon pattern) also bypasses stale .pyc.
        mod_file.write_text("VALUE = 3\n", encoding="utf-8")
        os.utime(mod_file, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
        third = PART_LOADER.load_module(mod_name, mod_file, cache=False, check_mtime=False)
        assert third is not second and third.VALUE == 3
    finally:
        sys.modules.pop(mod_name, None)


def test_bare_exec_module_ast_check_811(tmp_path: Path) -> None:
    assert HYGIENE.bare_exec_module(ROOT) == []

    bad = tmp_path / "harness" / "hooks" / "bad_loader.py"
    bad.parent.mkdir(parents=True)
    bad.write_text(
        "import importlib.util\n"
        "def load(p):\n"
        "    s = importlib.util.spec_from_file_location('x', p)\n"
        "    m = importlib.util.module_from_spec(s)\n"
        "    s.loader.exec_module(m)\n"
        "    return m\n",
        encoding="utf-8",
    )
    flagged = HYGIENE.bare_exec_module(tmp_path)
    assert flagged == ["harness/hooks/bad_loader.py:5:exec_module"]

    good = tmp_path / "harness" / "hooks" / "good_loader.py"
    good.write_text(
        "import importlib.util, sys\n"
        "def load(p):\n"
        "    s = importlib.util.spec_from_file_location('x', p)\n"
        "    m = importlib.util.module_from_spec(s)\n"
        "    _had = s.name in sys.modules\n"
        "    _prev = sys.modules.get(s.name)\n"
        "    sys.modules[s.name] = m\n"
        "    try:\n"
        "        s.loader.exec_module(m)\n"
        "    except BaseException:\n"
        "        if _had:\n"
        "            sys.modules[s.name] = _prev\n"
        "        else:\n"
        "            sys.modules.pop(s.name, None)\n"
        "        raise\n"
        "    return m\n",
        encoding="utf-8",
    )
    bad.unlink()
    dead_branch = tmp_path / "harness" / "hooks" / "dead_branch.py"
    dead_branch.write_text(
        "import importlib.util, sys\n"
        "def helper():\n"
        "    sys.modules['x'] = object()\n"
        "def load(p):\n"
        "    if False:\n"
        "        sys.modules['x'] = object()\n"
        "    s = importlib.util.spec_from_file_location('x', p)\n"
        "    m = importlib.util.module_from_spec(s)\n"
        "    s.loader.exec_module(m)\n"
        "    return m\n",
        encoding="utf-8",
    )
    assert HYGIENE.bare_exec_module(tmp_path) == ["harness/hooks/dead_branch.py:9:exec_module"]
    dead_branch.unlink()

    alias_good = tmp_path / "harness" / "hooks" / "alias_good.py"
    alias_good.write_text(
        "import importlib.util, sys as _sys\n"
        "def load(p):\n"
        "    s = importlib.util.spec_from_file_location('x', p)\n"
        "    m = importlib.util.module_from_spec(s)\n"
        "    _had = s.name in _sys.modules\n"
        "    _prev = _sys.modules.get(s.name)\n"
        "    _sys.modules.setdefault(s.name, m)\n"
        "    try:\n"
        "        s.loader.exec_module(m)\n"
        "    except BaseException:\n"
        "        if _had:\n"
        "            _sys.modules[s.name] = _prev\n"
        "        else:\n"
        "            _sys.modules.pop(s.name, None)\n"
        "        raise\n"
        "    return m\n",
        encoding="utf-8",
    )
    assert HYGIENE.bare_exec_module(tmp_path) == []


def test_tool_bundle_and_loop_runner_shim_811(tmp_path: Path) -> None:
    tool_mod = _load("ce_test_tool_811", ROOT / "harness" / "tool.py")
    loop_mod = _load("ce_test_loop_811", ROOT / "harness" / "runtime" / "loop_runner.py")
    bundle = tool_mod.entry_bundle(ROOT / "harness")
    assert "token" in bundle.casefold() and "receipt" in bundle.casefold() or "retrieve" in bundle.casefold()
    loop_mod._install_git_boundary_shim(tmp_path, "/usr/bin/git")
    shim_text = (tmp_path / "git").read_text(encoding="utf-8")
    assert str((ROOT / "harness").resolve()) in shim_text
    assert "parents[1]" not in shim_text


def test_ce_ui_standalone_fallback_without_hooks_811(tmp_path: Path, monkeypatch) -> None:
    isolated = tmp_path / "ce_ui_isolated.py"
    isolated.write_text((ROOT / "harness" / "runtime" / "ce_ui.py").read_text(encoding="utf-8"), encoding="utf-8")
    helper = tmp_path / "helper_mod.py"
    helper.write_text("VALUE = 42\n", encoding="utf-8")
    monkeypatch.setattr(sys, "path", [str(tmp_path)])
    for key in [k for k in sys.modules if k == "hooks" or k.startswith("hooks.")]:
        monkeypatch.delitem(sys.modules, key, raising=False)
    ui_mod = _load("ce_test_isolated_ui_811", isolated)
    loaded = ui_mod._ce_load_module("ce_isolated_helper_811", helper)
    try:
        assert loaded.VALUE == 42 and sys.modules.get("ce_isolated_helper_811") is loaded
    finally:
        sys.modules.pop("ce_isolated_helper_811", None)
        sys.modules.pop("ce_test_isolated_ui_811", None)
