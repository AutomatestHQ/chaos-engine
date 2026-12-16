"""Issue 448 phase 1: prompt bytes, style card, delegate entry, architect intake."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import ensure_import_path, harness_root, hooks_root, manifest_path, references_root, runtime_root, skills_root, tool_entry  # noqa: E402
ensure_import_path(ROOT)
HOOK = hooks_root(ROOT) / "guard.py"
DIRECTIVE = "Rephrase → Respec → Replan → Confirm"
ROUTES = (
    "../local-runtimes/SKILL.md",
    "../local-agency/SKILL.md",
    "../work-item/SKILL.md",
    "../self-improve/SKILL.md",
    "../kanban/SKILL.md",
    "../architect/SKILL.md",
    "../git-cleanup/SKILL.md",
    "../ci-cd/SKILL.md",
    "../security-audit/SKILL.md",
    "../../references/level-1-catalog.md",
    "../../references/catalog.md",
    "../../references/harness-map.md",
    "../../references/router-contract.md",
    "route-table.md",
    "../../references/design-loop.md",
    "../../references/docs-follow-change.md",
)


def _load(name: str, relative: str):
    path = ROOT / relative
    if relative.startswith("runtime/"):
        path = runtime_root(ROOT) / relative.split("/", 1)[1]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _isolated_env(tmp: Path) -> dict[str, str]:
    env = os.environ.copy()
    for name in ("mempalace", "graphify", "registry", "tasks"):
        (tmp / name).mkdir()
    env["CHAOS_ENGINE_MEMPALACE"] = str(tmp / "mempalace")
    env["CHAOS_ENGINE_GRAPHIFY_OUT"] = str(tmp / "graphify")
    env["CHAOS_ENGINE_STORE_REGISTRY"] = str(tmp / "registry")
    env["CHAOS_ENGINE_TASKS_DIR"] = str(tmp / "tasks")
    env["CHAOS_ENGINE_HOST"] = "claude"
    env["CHAOS_ENGINE_USER_OVERLAY"] = str(tmp / "user-overlay-absent")
    env.pop("CHAOS_ENGINE_CONTEXT_WINDOW", None)
    env.pop("CHAOS_ENGINE_HOST_CONFIG", None)
    env["TMPDIR"] = str(tmp)
    return env


def _entry(*args: str, env: dict[str, str]) -> str:
    completed = subprocess.run([sys.executable, str(tool_entry(ROOT)), "entry", *args], cwd=ROOT, env=env, capture_output=True, text=True, check=False, )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout


def _seed(project: Path) -> None:
    (project / ".chaos-engine").mkdir()
    (project / ".chaos-engine" / "install.py").write_text("# marker\n", encoding="utf-8")
    state = project / ".chaos-engine-state"
    state.mkdir()
    (state / "research-receipt.md").write_text("retrieve: used\n", encoding="utf-8")
    payload = {
        "rung": "direct",
        "effort": "low",
        "free": "not-applicable",
        "why": "Issue 448 intake fixture.",
        "mechanical": False,
        "escalated": False,
        "prior": "",
        "tier": "cheapest",
        "brief_ok": True,
        "brief": "",
        "root": project.resolve().as_posix(),
        "recorded_at": time.time(),
    }
    (state / "delegation-receipt.json").write_text(json.dumps(payload) + "\n", encoding="utf-8")


def _hook(env: dict[str, str], project: Path, event: dict) -> subprocess.CompletedProcess[str]:
    payload = {"cwd": str(project), **event}
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), text=True, capture_output=True, cwd=project, env=env, check=False, )


def _prompt(env: dict[str, str], project: Path, prompt: str, session: str) -> subprocess.CompletedProcess[str]:
    return _hook(env, project, {"hook_event_name": "UserPromptSubmit", "prompt": prompt, "session_id": session}, )


def _rendered(completed: subprocess.CompletedProcess[str]) -> str:
    chunks: list[str] = []
    for blob in (completed.stdout, completed.stderr):
        text = blob.strip()
        if not text:
            continue
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            chunks.append(text)
            continue
        chunks.append(json.dumps(payload, ensure_ascii=False))
    return "\n".join(chunks)


def _entry_gate():
    module = getattr(_entry_gate, "mod", None)
    if module is None:
        spec = importlib.util.spec_from_file_location("ce_entry_stamp_448", hooks_root(ROOT) / "entry_gate.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _entry_gate.mod = module
    return module


def _stamp_entry(project: Path, session: str) -> None:
    _entry_gate().mark_entrypoint_acked(session, root=project)


def _tool(env: dict[str, str], project: Path, tool: str, session: str) -> subprocess.CompletedProcess[str]:
    _stamp_entry(project, session)
    return _hook(env, project, {"hook_event_name": "PreToolUse", "tool_name": tool, "session_id": session, "tool_input": {"file_path": "billing.py", "content": "x = 1\n"}, }, )


def _approve(env: dict[str, str], session: str) -> None:
    os.environ["CHAOS_ENGINE_TASKS_DIR"] = env["CHAOS_ENGINE_TASKS_DIR"]
    model = _load("ce_plan_448", "runtime/plan_model.py")
    plan = model.fresh_plan("billing-intake", [model.blank_step("s1", "Rephrase billing")])
    plan["approval"]["ref"] = session
    plan["approval"]["state"] = "approved"
    plan["approval"]["required"] = True
    plan["approval"]["revision"] = plan["revision"]
    model.save(plan)
    stored = model.load("billing-intake")
    assert stored["approval"]["state"] == "approved"
    assert stored["approval"]["ref"] == session
    assert model.blocks(stored) is False


def test_always_loaded_sum_routes_and_self_accept(tmp_path: Path) -> None:
    env = _isolated_env(tmp_path)
    entry = _entry("--full", env=env).encode("utf-8")
    bot = (references_root(ROOT) / "bot-entry.md").read_bytes()
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    measured = len(entry) + len(bot) + len(agents.encode("utf-8"))
    budget = json.loads((manifest_path(ROOT, "always-loaded-budget.json")).read_text(encoding="utf-8"))
    # 9500 matches BUNDLE_CAP. It holds the hookless bot-entry rules and the
    # issue 570 reply marks that did not fit in the previous 8000 ceiling.
    assert measured <= 7200
    assert budget["bytes"] == measured
    assert "not a target" in budget["note"]
    assert "26635" in (manifest_path(ROOT, "always-loaded-budget.json")).read_text(encoding="utf-8")
    skill = (skills_root(ROOT) / "chaos-engine/SKILL.md").read_text(encoding="utf-8")
    assert "HARNESS-ROUTES" not in skill
    assert "brain skill" in skill
    assert "brain catalog" in skill
    from runtime import harness_index as hi
    body = hi.render_brain_catalog(json.loads((manifest_path(ROOT, "harness-index.json")).read_text(encoding="utf-8")))
    for target in ROUTES:
        resolved = (skills_root(ROOT) / "chaos-engine" / target).resolve()
        assert resolved.is_file()
        assert (
            resolved.relative_to(harness_root(ROOT)).as_posix() in body
            or len(resolved.read_bytes()) <= 600
        )
    assert re.search(r"\[[a-r]\]", skill) is None
    assert skill.count("review 1 with the self-accept push") == 1
    assert "(review 1 with the self-accept push)" not in skill
    assert "Read one of those" not in agents
    assert "Read one, never both." in agents
    assert ".chaos-engine/skills/chaos-engine/SKILL.md" in agents
    assert "or `harness/skills/chaos-engine/SKILL.md`" in agents
    assert "companions/ethics-card.md" in bot.decode("utf-8")


def test_style_card_stop_phrases_precedence_and_delegate(tmp_path: Path) -> None:
    card = (harness_root(ROOT) / "companions/style-card.md").read_bytes()
    assert len(card) <= 450
    env = _isolated_env(tmp_path)
    full = _entry("--full", env=env)
    assert "<!-- companions/caveman-ultra.md -->" in full
    assert "<!-- companions/ponytail-ultra.md -->" in full
    assert full.count("Fragments fine") == 1
    assert "bot-to-bot" in full
    stopped = _entry("stop", "caveman", env=env)
    assert "<!-- companions/caveman-ultra.md -->" not in stopped
    assert "<!-- companions/ponytail-ultra.md -->" in stopped
    other = _entry("stop", "ponytail", env=env)
    assert "<!-- companions/ponytail-ultra.md -->" not in other
    assert "<!-- companions/caveman-ultra.md -->" in other
    both = _entry("normal", "mode", env=env)
    assert "<!-- companions/caveman-ultra.md -->" not in both
    assert "<!-- companions/ponytail-ultra.md -->" not in both
    for sentence in (
        "Architect sets design boundary;",
        "Ponytail minimizes inside it;",
        "Caveman fragments stay between bots.",
        "Briefs, respec/replan, owner questions stay full prose.",
        "Authority: ethics/safety, fact-grounded push-back, owner on reversible trade-offs.",
    ):
        assert sentence in full
    delegate = _entry("--role", "delegate", env=env).encode("utf-8")
    text = delegate.decode("utf-8")
    assert len(delegate) <= 2048
    assert "Speak unabridged truth" in text
    assert "No unrun checks" in text
    assert "one duty" in text
    assert "### Delegation ladder" not in text
    assert "## Triage" not in text
    assert "Learning Session" not in text


def test_job_search_checkers_are_not_copies_and_channels_stay_split() -> None:
    addon = ROOT / "addons/job-search"
    checkers = sorted(addon.rglob("check_abstraction.py")) + sorted(addon.rglob("check_abstraction.sh"))
    assert checkers == [addon / "scripts" / "check_abstraction.py"]
    shared = checkers[0].read_text(encoding="utf-8")
    assert "ISO_DATE" in shared
    assert "CE_NEUTRAL_TERMS_FILE" in shared
    for name in ("gate.md", "lessons.md"):
        copies = sorted(addon.rglob(name))
        assert copies == [addon / "references" / name]
    skill = (addon / "SKILL.md").read_text(encoding="utf-8")
    folded = skill.casefold()
    for word in ("email", "linkedin", "ats"):
        assert word in folded
    assert "cv attached" in folded
    assert "easy apply" in folded
    assert "prefer not to say" in folded
    assert "applying to jobs for the user" not in folded
    assert not (addon / "job-apply" / "SKILL.md").exists()
    assert not (addon / "job-applications" / "SKILL.md").exists()
    assert not (addon / "job-search" / "SKILL.md").exists()


def test_intake_boundary_is_a_pure_function_of_the_prompt() -> None:
    intake = _load("ce_intake_448", "runtime/architect_intake.py")
    broad = "build a billing system"
    assert intake.intake_required(broad) is True
    assert intake.intake_required(broad) is True
    assert intake.intake_required("refactor auth to be faster") is True
    assert intake.intake_required(broad + " path/to/file.py:42") is False
    assert intake.intake_required(broad + " skip plan") is False
    assert intake.intake_required("fix typo in skills/chaos-engine/SKILL.md") is False
    assert intake.intake_required(broad + " just patch") is False
    assert intake.intake_required(broad + " --fast-track") is False


BLOCKING_PROMPTS = (
    "build a billing system",
    "refactor auth",
    "improve performance",
    "redesign the database schema",
    "migrate the API",
    "overhaul security",
    "build a CLI installer",
    "integrate multi-host support",
    "architect the CI pipeline",
    "rewrite the OS adapter",
)
NON_BLOCKING_PROMPTS = (
    "fix typo in README.md",
    "rename foo to bar in src/app.py",
    "bump version in VERSION:1",
    "path/to/file.py:42",
    "fix typo in skills/chaos-engine/SKILL.md",
    "rename the function in hooks/kernel.py:10",
    "bump version",
    "adjust spacing in src/main.py:3",
    "just patch the title in docs/readme.md:2",
    "skip plan and fix typo in a.py:1",
)


def test_weighted_score_blocks_the_ten_vague_prompts() -> None:
    intake = _load("ce_weighted_448", "runtime/architect_intake.py")
    for prompt in BLOCKING_PROMPTS:
        assert intake.score(prompt) >= 5, prompt
        assert intake.intake_required(prompt) is True, prompt


def test_weighted_score_allows_the_ten_scoped_prompts() -> None:
    intake = _load("ce_weighted_448", "runtime/architect_intake.py")
    for prompt in NON_BLOCKING_PROMPTS:
        assert intake.score(prompt) <= 4, prompt
        assert intake.intake_required(prompt) is False, prompt


def test_weighted_score_exact_boundary_prompts() -> None:
    intake = _load("ce_weighted_448", "runtime/architect_intake.py")
    four = "auth keeps timing out"
    five = "refactor the load function"
    assert intake.score(four) == 4
    assert intake.intake_required(four) is False
    assert intake.score(five) == 5
    assert intake.intake_required(five) is True


def test_tier1_scoped_prompt_is_logged_and_does_not_block(tmp_path: Path) -> None:
    env = _isolated_env(tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    _seed(project)
    session = "tier1-session"
    prompt = ("rename the load function in `runtime/plan_model.py` and `runtime/stores.py`, " "acceptance is `tests/scripts/test_issue_448_phase1.py` exits 0")
    first = _prompt(env, project, prompt, session)
    second = _prompt(env, project, prompt, session)
    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    assert DIRECTIVE not in _rendered(first)
    assert DIRECTIVE not in _rendered(second)
    write = _tool(env, project, "Write", session)
    assert write.returncode == 0, write.stdout + write.stderr
    assert "Architect intake" not in write.stderr
    tree = project / ".chaos-engine-state" / "architect-intake"
    lines = [line for path in tree.rglob("*") if path.is_file() for line in path.read_text(encoding="utf-8").splitlines() if "tier1" in line]
    assert len(lines) == 1


def test_hook_denies_a_vague_write_until_the_stored_plan_is_approved(tmp_path: Path) -> None:
    env = _isolated_env(tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    _seed(project)
    session = "billing-session"
    first = _prompt(env, project, "build a billing system", session)
    second = _prompt(env, project, "build a billing system", session)
    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    assert DIRECTIVE in _rendered(first)
    assert DIRECTIVE in _rendered(second)
    denied = _tool(env, project, "Write", session)
    denied_again = _tool(env, project, "Edit", session)
    assert denied.returncode == 2
    assert denied_again.returncode == 2
    assert denied.stdout == ""
    assert DIRECTIVE in _rendered(denied)
    assert DIRECTIVE in _rendered(denied_again)
    reading = _tool(env, project, "Read", session)
    assert reading.returncode == 0, reading.stderr
    assert "Architect intake" not in reading.stderr
    _approve(env, session)
    allowed = _tool(env, project, "Write", session)
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    assert "Architect intake" not in allowed.stderr
    multi = _tool(env, project, "MultiEdit", session)
    assert multi.returncode == 0, multi.stderr


def test_typo_and_bypass_do_not_deny_the_write(tmp_path: Path) -> None:
    env = _isolated_env(tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    _seed(project)
    typo = "fix typo in skills/chaos-engine/SKILL.md"
    first = _prompt(env, project, typo, "typo-session")
    second = _prompt(env, project, typo, "typo-session")
    assert DIRECTIVE not in _rendered(first)
    assert DIRECTIVE not in _rendered(second)
    assert first.returncode == second.returncode == 0
    write = _tool(env, project, "Write", "typo-session")
    assert write.returncode == 0, write.stdout + write.stderr
    assert "Architect intake" not in write.stderr
    for phrase, session in (
        ("build a billing system skip plan", "skip-session"),
        ("build a billing system just patch", "patch-session"),
        ("refactor auth to be faster --fast-track", "fast-session"),
        ("build a billing system path/to/file.py:42", "anchor-session"),
    ):
        prompted = _prompt(env, project, phrase, session)
        assert prompted.returncode == 0, prompted.stderr
        assert DIRECTIVE not in _rendered(prompted)
        allowed = _tool(env, project, "Write", session)
        assert allowed.returncode == 0, phrase + allowed.stdout + allowed.stderr
        assert "Architect intake" not in allowed.stderr


def test_refactor_prompt_is_intake_required(tmp_path: Path) -> None:
    env = _isolated_env(tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    _seed(project)
    prompted = _prompt(env, project, "refactor auth to be faster", "refactor-session")
    assert prompted.returncode == 0, prompted.stderr
    assert DIRECTIVE in _rendered(prompted)
    denied = _tool(env, project, "MultiEdit", "refactor-session")
    assert denied.returncode == 2
    assert denied.stdout == ""
    assert DIRECTIVE in _rendered(denied)
