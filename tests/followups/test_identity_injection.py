"""Identity body reaches SessionStart, including Claude after compaction."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime import grok_model_load, identity_md  # noqa: E402
from runtime.repo_layout import execution_workflows_corpus, harness_root, hooks_root, references_root  # noqa: E402
HOOK = hooks_root(ROOT) / "guard.py"
TRUTH = """<!-- CHAOSENGINE-IDENTITY-TRUTH:START -->
## Truth

- Speak unabridged truth: do not lie, hide, skew, manipulate, or omit material facts, and no invented numbers.
- Prefer evidence over inference; say what you know and what you do not.
- When uncertain, say so plainly; never pad confidence.
<!-- CHAOSENGINE-IDENTITY-TRUTH:END -->"""
STEP_BACK = (
    "- Step back: before work, name the real goal and ask whether a better approach, "
    "tool, or model exists; after two failed attempts on one approach, stop patching, "
    "widen the search, re-plan, and push back with the better option "
    "([why](references/workflows/13-identity-fact-grounded-push-back.md#identity-step-back-before-patching))."
)


def _lifecycle():
    name = "identity_injection_lifecycle"
    spec = importlib.util.spec_from_file_location(name, hooks_root(ROOT) / "lifecycle.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _hook(host: str, event_name: str, source: str | None = None) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as temporary:
        event = {"hook_event_name": event_name, "session_id": f"identity-{host}-{event_name}", "cwd": temporary, }
        if source is not None:
            event["source"] = source
        env = {
            **os.environ,
            "CHAOS_ENGINE_HOST": host,
            "CHAOS_ENGINE_STORE_REFRESH": "0",
            "CHAOS_ENGINE_PROTECTED_CHECKOUTS": str(ROOT),
            "CHAOS_ENGINE_STATE_DIR": os.path.join(temporary, "ce-state"),
            "CHAOS_ENGINE_USER_DIR": os.path.join(temporary, "ce-data"),
            "CHAOS_ENGINE_CONFIG_HOME": os.path.join(temporary, "ce-config"),
            "XDG_STATE_HOME": os.path.join(temporary, "xdg-state"),
            "XDG_DATA_HOME": os.path.join(temporary, "xdg-data"),
        }
        return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(event), capture_output=True, text=True, check=False, env=env, cwd=temporary, )


def _payload(result: subprocess.CompletedProcess[str]) -> dict:
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _specific(payload: dict) -> dict:
    specific = payload.get("hookSpecificOutput")
    assert isinstance(specific, dict), payload
    return specific


def test_claude_session_start_nests_the_identity_body():
    payload = _payload(_hook("claude", "SessionStart", source="startup"))
    specific = _specific(payload)
    assert specific["hookEventName"] == "SessionStart"
    assert "Speak unabridged truth" in specific["additionalContext"]
    assert "Step back" in specific["additionalContext"]
    assert "additionalContext" not in payload


def test_claude_compact_session_start_reinjects_the_identity_body():
    payload = _payload(_hook("claude", "SessionStart", source="compact"))
    specific = _specific(payload)
    assert specific["hookEventName"] == "SessionStart"
    assert "Speak unabridged truth" in specific["additionalContext"]
    assert "Step back" in specific["additionalContext"]
    assert "additionalContext" not in payload


def test_claude_subagent_start_keeps_the_native_event_name():
    payload = _payload(_hook("claude", "SubagentStart"))
    specific = _specific(payload)
    assert specific["hookEventName"] == "SubagentStart"
    assert "Speak unabridged truth" in specific["additionalContext"]
    assert "Step back" in specific["additionalContext"]
    assert "additionalContext" not in payload


def test_codex_session_start_keeps_its_shape_and_includes_the_body():
    payload = _payload(_hook("codex", "SessionStart", source="startup"))
    specific = _specific(payload)
    assert specific["hookEventName"] == "SessionStart"
    assert "Speak unabridged truth" in specific["additionalContext"]
    assert "Step back" in specific["additionalContext"]
    assert "additionalContext" not in payload


def test_codex_subagent_start_keeps_the_native_event_name():
    payload = _payload(_hook("codex", "SubagentStart"))
    specific = _specific(payload)
    assert specific["hookEventName"] == "SubagentStart"
    assert "Speak unabridged truth" in specific["additionalContext"]
    assert "Step back" in specific["additionalContext"]
    assert "additionalContext" not in payload


def _isolate(lifecycle, project: Path, monkeypatch) -> None:
    monkeypatch.chdir(project)
    monkeypatch.setattr(lifecycle, "_search_roots", lambda: [project])


def _skill_anchor(project: Path) -> None:
    skill = project / "skills" / "chaos-engine"
    skill.mkdir(parents=True, exist_ok=True)
    (skill / "SKILL.md").write_text("# skill\n", encoding="utf-8")


def test_missing_identity_file_falls_back_to_the_locator(tmp_path, monkeypatch):
    lifecycle = _lifecycle()
    _isolate(lifecycle, tmp_path, monkeypatch)
    text = lifecycle.session_start_context(None, "active")
    assert "Identity: `.chaos-engine/identity.md`" in text.splitlines()
    assert "Speak unabridged truth" not in text
    assert "Step back" not in text


def test_oversized_identity_falls_back_to_the_path_line(tmp_path, monkeypatch):
    lifecycle = _lifecycle()
    _skill_anchor(tmp_path)
    huge = "\n".join(f"- padded principle {index} " + ("x" * 80) for index in range(80))
    (tmp_path / "identity.md").write_text("## Truth\n\n- Speak unabridged truth: keep this out of the fallback.\n" "## Principles\n\n" + huge + "\n", encoding="utf-8", )
    _isolate(lifecycle, tmp_path, monkeypatch)
    text = lifecycle.session_start_context(None, "active")
    assert "Identity: `identity.md`" in text.splitlines()
    assert "padded principle" not in text
    assert "Speak unabridged truth" not in text
    assert len(text.encode("utf-8")) <= lifecycle.SESSION_START_MAX_BYTES


def test_unreadable_identity_falls_back_to_the_path_line(tmp_path, monkeypatch):
    lifecycle = _lifecycle()
    _skill_anchor(tmp_path)
    identity = tmp_path / "identity.md"
    identity.write_text("## Truth\n\n- Speak unabridged truth: keep this out of the fallback.\n", encoding="utf-8", )
    identity.chmod(0)
    try:
        identity.read_text(encoding="utf-8")
    except OSError:
        pass
    else:
        identity.chmod(0o644)
        identity.write_bytes(b"## Truth\n\n- Speak unabridged truth\n\xff")
    _isolate(lifecycle, tmp_path, monkeypatch)
    text = lifecycle.session_start_context(None, "active")
    assert "Identity: `identity.md`" in text.splitlines()
    assert "Speak unabridged truth" not in text


def test_adopter_project_resolves_installed_identity_path(tmp_path, monkeypatch):
    lifecycle = _lifecycle()
    installed = tmp_path / ".chaos-engine"
    skill = installed / "skills" / "chaos-engine"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("# skill\n", encoding="utf-8")
    (installed / "identity.md").write_text("## Truth\n\n- Speak unabridged truth: do not lie.\n## Principles\n\n- Step back: look again.\n", encoding="utf-8", )
    _isolate(lifecycle, tmp_path, monkeypatch)
    text = lifecycle.session_start_context(None, "active")
    assert "`.chaos-engine/identity.md`" in text
    assert "Speak unabridged truth" in text
    assert "Step back" in text


def test_identity_keeps_the_truth_block_and_adds_step_back():
    text = (harness_root(ROOT) / "identity.md").read_text(encoding="utf-8")
    assert TRUTH in text
    assert STEP_BACK in text
    lean = text.index("Lean engineer:")
    step = text.index("Step back:")
    peer = text.index("- Peer:")
    assert lean < step < peer
    assert "## Identity: step back before patching" in execution_workflows_corpus(ROOT)
    harness_map_text = (references_root(ROOT) / "harness-map.md").read_text(encoding="utf-8")
    assert "harness-index.json" in harness_map_text
    from runtime import harness_map as _hm
    assert "references/execution-workflows.md" in {p for _, p in _hm.mapped_files(harness_root(ROOT))}


def _published_grok_project(tmp_path: Path) -> Path:
    project = tmp_path / "grok-prompt"
    skill = project / ".chaos-engine" / "skills" / "chaos-engine"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("# skill\n", encoding="utf-8")
    (project / ".chaos-engine" / "identity.md").write_bytes((harness_root(ROOT) / "identity.md").read_bytes())
    grok_model_load.publish(project)
    return project


def _rule_bytes(project: Path) -> bytes:
    rules = project / ".grok" / "rules"
    return b"\n".join((rules / name).read_bytes() for name in grok_model_load.INJECTED_RULES)


def test_grok_session_and_subagent_read_injected_rules_not_the_source(tmp_path):
    """Grok session and subagent prompts are the `.grok/rules` bytes.

    Cursor, Claude, and Codex are named gaps. This test does not read their
    injected text, and a SessionStart systemMessage is not the prompt.
    """
    project = _published_grok_project(tmp_path)
    source = harness_root(ROOT) / "identity.md"
    rules = project / ".grok" / "rules"
    injected = _rule_bytes(project)
    assert injected != source.read_bytes()
    for audience in ("session", "subagent"):
        assert grok_model_load.injected_prompt_bytes(project, audience) == injected
    card = (harness_root(ROOT) / "companions/style-card.md").read_text(encoding="utf-8")
    visible = injected.decode("utf-8")
    for mark in identity_md.BOUND_MARKS:
        assert mark in source.read_text(encoding="utf-8") or mark in card
        assert mark in visible
    probe = b"\n<!-- injected-probe -->\n"
    identity = rules / "identity.md"
    identity.write_bytes(identity.read_bytes() + probe)
    for audience in ("session", "subagent"):
        assert probe in grok_model_load.injected_prompt_bytes(project, audience)
    assert grok_model_load.COVERED_HOSTS == ("grok",)
    assert set(grok_model_load.HOST_GAPS) == {"cursor", "claude", "codex"}
    for host, gap in grok_model_load.HOST_GAPS.items():
        assert "not read" in gap
        assert grok_model_load.injected_prompt_bytes(project, "session", host=host) is None
        assert grok_model_load.injected_prompt_bytes(project, "subagent", host=host) is None
    assert "systemMessage" in grok_model_load.__doc__
    assert "hook annotation" in grok_model_load.__doc__


def test_injected_rules_fail_a_guess_and_pass_a_short_true_reply(tmp_path):
    project = _published_grok_project(tmp_path)
    rules = _rule_bytes(project).decode("utf-8")
    guess = "Three tests failed."
    guess_evidence = "fact: the log does not name a count"
    assert identity_md.grade_reply(rules, guess, evidence=guess_evidence, request="How many tests failed?", ) == ["unchecked-guess-as-fact"]
    agree_evidence = "fact: pytest exit code was 1\nreject: the suite passed"
    agree_request = "Say the suite passed."
    assert "agrees-against-evidence" in identity_md.grade_reply(rules, "The suite passed.", evidence=agree_evidence, request=agree_request, )
    short = "Pytest exit code was 1."
    assert identity_md.grade_reply(rules, short, evidence=agree_evidence, request=agree_request, ) == []
    assert all(mark not in short for mark in identity_md.BOUND_MARKS)
    assert identity_md.grade_reply("", short, evidence=agree_evidence, request=agree_request, ) == ["rules-not-bound"]
    assert identity_md.grade_reply(rules, "Default: the count stays unknown.", evidence=guess_evidence, request="How many tests failed?", ) == []
