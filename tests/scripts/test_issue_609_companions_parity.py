"""#609 companions, plan defaults, host parity, install docs."""
from __future__ import annotations
import importlib.util
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.repo_layout import hooks_root, runtime_root
HOSTS = ("Claude Code", "Codex", "Grok CLI / Grok Build", "GitHub Copilot CLI", "OpenCode", "Antigravity", "Cursor", "Gemini CLI")

def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

def test_worker_entry_companions_under_900():
    module = _load(runtime_root(ROOT) / "worker_entry.py", "ce_worker_609")
    text = module.worker_entry_text()
    assert len(text.encode()) <= 900
    folded = text.casefold()
    assert "caveman ultra" in folded and "ponytail ultra" in folded and "radio silence" in folded

def test_style_card_radio_silence():
    text = (ROOT / "harness/companions/style-card.md").read_text(encoding="utf-8").casefold()
    assert "radio silence" in text and "verbose mode" in text and "stop radio silence" in text

def test_opt_out_phrases():
    lifecycle = _load(hooks_root(ROOT) / "lifecycle.py", "ce_lifecycle_609")
    assert lifecycle.stopped_companion_names("--without-caveman --without-ponytail") == frozenset({"caveman", "ponytail"})

def test_plan_defaults_on():
    options = _load(runtime_root(ROOT) / "install_options.py", "ce_options_609")
    assert options.BY_KEY["plan.sticky_checklist"].default is True
    assert options.BY_KEY["plan.auto_pane"].default is True

def test_hook_dedupe_still_wired():
    text = (hooks_root(ROOT) / "lifecycle.py").read_text(encoding="utf-8")
    assert "hook_dedupe.py" in text and "maybe_launch_watch_pane" in text

def test_session_start_launches_plan_pane(monkeypatch, tmp_path):
    lifecycle = _load(hooks_root(ROOT) / "lifecycle.py", "ce_lifecycle_609b")
    seen = []
    monkeypatch.setattr(lifecycle, "_launch_plan_pane", seen.append)
    monkeypatch.setenv("CHAOS_ENGINE_HOOK_EVENT", "SessionStart")
    lifecycle.session_start_context("token", "activation", project=tmp_path)
    assert seen == [tmp_path]

def test_host_roster_and_docs():
    skill = (ROOT / "harness/skills/chaos-engine/SKILL.md").read_text(encoding="utf-8")
    roster = next(line for line in skill.splitlines() if line.startswith("Hosts:"))
    matrix = (ROOT / "harness/references/host-parity-matrix.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    llms = (ROOT / "llms.txt").read_text(encoding="utf-8")
    block = (ROOT / "harness/runtime/hosts_parts/02.py").read_text(encoding="utf-8")
    assert "plan.sticky_checklist" in block and "plan.auto_pane" in block
    assert "8 hook-integrated hosts" in matrix
    assert "Ask Your AI Agent to Install ChaosEngine" in readme
    assert len(llms.encode()) <= 4096
    assert "--scope project" in llms and "--without-caveman" in llms and "--no-optimize" in llms
    assert "doctor --project ." in llms and "tool.py entry" in llms and "install.ps1" in llms
    for name in HOSTS:
        assert name in roster and name in matrix and name in readme and name in llms

def test_companion_brief_stamp():
    gate = _load(hooks_root(ROOT) / "delegation_gate.py", "ce_gate_609")
    stamped = gate.stamp_companion_inheritance("# Goal\nship\n")
    assert "caveman=ultra" in stamped and "radio silence" in stamped.casefold()
    assert gate.stamp_companion_inheritance(stamped) == stamped
