"""#163 C1–C9: policy files must not contradict each other again."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
import sys
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import harness_root, manifest_path, references_root, skills_root  # noqa: E402


def _read(relative: str) -> str:
    parts = Path(relative).parts
    if parts and parts[0] == "references":
        return (references_root(ROOT).joinpath(*parts[1:])).read_text(encoding="utf-8")
    if parts and parts[0] == "skills":
        return (skills_root(ROOT).joinpath(*parts[1:])).read_text(encoding="utf-8")
    if relative == "identity.md" or (parts and parts[0] == "companions"):
        return (harness_root(ROOT).joinpath(*parts)).read_text(encoding="utf-8")
    return (ROOT / relative).read_text(encoding="utf-8")


def test_c1_routine_work_proceeds_and_irreversible_work_needs_approval():
    rules = _read("references/permanent-rules.md")
    assert "never for approval" not in rules
    assert "routine in-scope" in rules
    assert "plan approval" in rules
    assert "explicit owner approval" in rules
    for word in ("irreversible", "destructive", "paid-campaign", "externally visible"):
        assert word in rules
    for relative in ("references/delivery-cycle.md", "skills/chaos-engine/SKILL.md"):
        text = _read(relative)
        assert "never for approval" not in text


def test_c2_review_floor_is_one_or_two_not_both_always():
    cycle = _read("references/delivery-cycle.md")
    assert "one fresh-context adversarial review" in cycle
    assert "two independent adversarial reviews" in cycle
    assert "hard-to-reverse" in cycle or "hard to reverse" in cycle
    assert "before orchestrator sign-off" in cycle
    assert "Do not start both reviewers in one step" in cycle
    assert "Run two independent adversarial reviews before orchestrator sign-off." not in cycle
    assert "Review is the two adversarial" not in cycle
    assert "always two" not in cycle.casefold()
    assert "always one" not in cycle.casefold()
    skill = _read("skills/chaos-engine/SKILL.md")
    assert "one fresh-context adversarial review" in skill
    assert "hard-to-reverse: 2 sequential" in skill
    assert "review 1 with the self-accept push" in skill


def test_c3_one_file_fast_path_has_no_multi_page_spec():
    skill = _read("skills/chaos-engine/SKILL.md")
    identity = _read("identity.md")
    assert "measure thrice" in identity and "bigger picture" in identity
    assert "One file and reversible: one line" not in skill
    assert "No plan document" in skill
    assert "tool.py retrieve" in skill
    cycle = _read("references/delivery-cycle.md")
    assert "one-file reversible" in cycle
    assert "read/fix/prove" in cycle
    assert "No multi-page spec" in cycle
    card = _read("references/delegate-card.md")
    assert "One-file reversible" in card
    assert "No multi-page spec" in card
    assert "retrieve-first" in card


def test_c4_vertical_slice_allows_a_named_group_waiver():
    for relative in ("references/bot-entry.md", "references/permanent-rules.md", "skills/kanban/SKILL.md", ):
        text = _read(relative)
        assert "~90" in text
        assert "size_waiver" in text
        assert "vertical slice" in text
        assert "batch waiver" in text or "epic or batch waiver" in text
        folded = text.casefold()
        assert "never batch" not in folded
        assert "always one pr per ticket" not in folded
        assert "never one-pr-per-ticket" not in folded


def test_c5_failure_caps_and_pr_babysit_coexist():
    identity = _read("identity.md")
    assert "two failed attempts on one approach" in identity
    cycle = _read("references/delivery-cycle.md")
    assert "at most 3" in cycle
    assert "Two failed attempts on one approach" in cycle
    for relative in ("skills/chaos-engine/SKILL.md", "references/bot-entry.md"):
        text = _read(relative)
        assert "two failed" not in text.casefold()
        assert "3 local PDCA" in text or "at most 3" in text or "PDCA cap is 3" in text
        assert "blocking: unverifiable" in text
        assert "no retry cap" not in text


def test_c6_never_arm_auto_merge():
    for relative in ("references/delivery-cycle.md", "references/bot-entry.md", "references/permanent-rules.md", ):
        text = _read(relative)
        assert "Never arm `gh pr merge --auto`" in text
        assert "gh pr merge --merge" in text
        assert "gh pr merge --" + "squash" not in text
        assert "Arm `gh pr merge --auto`" not in text
    cycle = _read("references/delivery-cycle.md")
    assert "required checks" in cycle
    assert "review thread" in cycle


def test_c7_caveman_fragments_are_bot_to_bot_only():
    text = _read("companions/style-card.md")
    assert "short plain full sentences" in text
    assert "not telegraphic" in text
    fragment_lines = [line for line in text.splitlines() if "Fragments fine" in line]
    assert fragment_lines
    for line in fragment_lines:
        assert "bot-to-bot" in line
        assert "not for humans" in line


def test_c8_python_floor_and_managed_pin_are_both_stated():
    text = _read("AGENTS.md")
    assert "3.14+" in text
    assert "3.14.0" in text
    bot = _read("references/bot-entry.md")
    assert "3.14.0" not in bot
    assert "3.11" not in bot
    contributing = _read("CONTRIBUTING.md")
    assert "3.14" in contributing
    assert "3.14.0" in contributing


def test_c9_overlay_sync_compares_core_commit():
    for relative in ("AGENTS.md", "references/delegate-card.md"):
        text = _read(relative)
        assert ".chaos-engine/" in text
        assert "coreCommit" in text
        assert "tool.py maintain" in text
    card = _read("references/delegate-card.md")
    assert "prefer the source tree when both exist" not in card
    assert "chaos-engine/references/" not in card


def test_always_loaded_budget_matches_the_measured_sum_and_ceiling(tmp_path: Path):
    # A populated store registry says "ready" and is 32 bytes shorter than a
    # clean runner. Isolate the measurement so CI and a workstation match.
    isolated = os.environ.copy()
    isolated["CHAOS_ENGINE_MEMPALACE"] = str(tmp_path / "no-palace")
    isolated["CHAOS_ENGINE_GRAPHIFY_OUT"] = str(tmp_path / "no-graph")
    isolated["CHAOS_ENGINE_STORE_REGISTRY"] = str(tmp_path / "no-registry")
    isolated["CHAOS_ENGINE_TASKS_DIR"] = str(tmp_path / "no-tasks")
    isolated["CHAOS_ENGINE_USER_OVERLAY"] = str(tmp_path / "no-overlay")
    isolated["CHAOS_ENGINE_STORE_REFRESH"] = "0"
    entry = subprocess.check_output([sys.executable, "tool.py", "entry", "--full"], cwd=ROOT, env=isolated, )
    bot = (references_root(ROOT) / "bot-entry.md").read_bytes()
    agents = (ROOT / "AGENTS.md").read_bytes()
    measured = len(entry) + len(bot) + len(agents)
    budget = json.loads((manifest_path(ROOT, "always-loaded-budget.json")).read_text(encoding="utf-8"))
    assert budget["bytes"] == measured
    assert "not a target" in budget["note"]
    assert "26635" in (manifest_path(ROOT, "always-loaded-budget.json")).read_text(encoding="utf-8")


_AUTO_MERGE_PHRASES = ("arming auto-merge", "arm auto-merge", "auto-merges", "confirm auto-merge", )


def _negates_auto_merge(sentence: str) -> bool:
    """A sentence that forbids the arm, including 'not a reason to arm'."""
    lowered = sentence.casefold()
    return any(marker in lowered for marker in ("never", "do not", "does not", "must not", "is not"))


def test_auto_merge_arming_language_is_explicitly_negated():
    hits: list[str] = []
    for folder in ("references", "skills", "addons"):
        for path in (ROOT / folder).rglob("*.md"):
            flat = re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))
            for sentence in re.split(r"(?<=[.!?])\s+", flat):
                lowered = sentence.casefold()
                if not any(phrase in lowered for phrase in _AUTO_MERGE_PHRASES):
                    continue
                if _negates_auto_merge(sentence):
                    continue
                relative = path.relative_to(ROOT).as_posix()
                hits.append(f"{relative}: {sentence[:200]}")
    assert hits == []

def test_issue_740_conftest_warns_below_314_and_stays_silent_on_314(monkeypatch, tmp_path: Path):
    import types
    import warnings
    import tests.conftest as ce_conftest

    contributing = _read("CONTRIBUTING.md")
    assert "uv run --no-project --offline --python 3.14" in contributing

    dummy_cfg = types.SimpleNamespace()
    monkeypatch.setenv("GROK_HOME", str(tmp_path / "grok"))

    with warnings.catch_warnings(record=True) as caught_old:
        warnings.simplefilter("always")
        monkeypatch.setattr(ce_conftest.sys, "version_info", (3, 12, 3, "final", 0))
        ce_conftest.pytest_configure(dummy_cfg)
    assert any("Python 3.14+" in str(w.message) and "uv run" in str(w.message) for w in caught_old)

    with warnings.catch_warnings(record=True) as caught_current:
        warnings.simplefilter("always")
        monkeypatch.setattr(ce_conftest.sys, "version_info", (3, 14, 0, "final", 0))
        ce_conftest.pytest_configure(dummy_cfg)
    assert not any("Python 3.14+" in str(w.message) for w in caught_current)

    fake_stdlib = types.ModuleType("fake_stdlib_in_tmp")
    fake_stdlib.__file__ = str(Path(ce_conftest.sys.base_prefix) / "posixpath.py")
    assert not ce_conftest._module_from_temp(fake_stdlib, ("/tmp/",))


def test_user_overlay_env_isolates_domain_vault_line(tmp_path: Path, monkeypatch):
    import runtime.user_overlay as user_overlay

    proj = tmp_path / "proj"
    (proj / ".chaos-engine-user" / "wiki").mkdir(parents=True)
    (proj / ".chaos-engine-user" / "wiki" / "index.md").write_text("# Wiki\n", encoding="utf-8")
    monkeypatch.setenv("CHAOS_ENGINE_USER_OVERLAY", str(tmp_path / "isolated-empty-overlay"))
    assert "Domain vault:" not in user_overlay.entry_lines(proj)
