#!/usr/bin/env python3
"""Activate ChaosEngine and reject catastrophic shell scope.
Canonical portable core guard (ships to every install). A project's own
repository guard stays outside the core and shares no code with it.
"""
from __future__ import annotations
import contextlib
import io
import json
import os
import hashlib
import importlib.util
import posixpath
import re
class _LazyPattern:
    """Compile this pattern on first use so other rule groups stay unbuilt."""
    __slots__ = ("_pattern", "_flags", "_compiled")
    def __init__(self, pattern, flags=0):
        self._pattern = pattern
        self._flags = flags
        self._compiled = None
    def _get(self):
        compiled = self._compiled
        if compiled is None:
            compiled = re.compile(self._pattern, self._flags)
            self._compiled = compiled
        return compiled
    def __getattr__(self, name):
        return getattr(self._get(), name)
import subprocess  # nosec B404 - fixed git argv for toplevel.
import shlex
import sys
import time
from collections.abc import Mapping
from pathlib import Path
if "_ce_load_module" not in globals():
    try:
        from hooks._part_loader import (
            load_cached as _ce_load_cached,
            load_module as _ce_load_module,
            load_optional as _ce_load_optional,
            safe_home as _ce_safe_home,
        )
    except ImportError:
        _ce_root = str(Path(__file__).resolve().parents[2])
        if _ce_root not in sys.path:
            sys.path.insert(0, _ce_root)
        from hooks._part_loader import (
            load_cached as _ce_load_cached,
            load_module as _ce_load_module,
            load_optional as _ce_load_optional,
            safe_home as _ce_safe_home,
        )
class _LazyModule:
    """Import a stdlib module on first attribute use (#552)."""
    def __init__(self, name: str) -> None:
        self._name = name
    def __getattr__(self, attr: str):
        import importlib
        module = importlib.import_module(self._name)
        globals()[self._name.split(".")[-1]] = module
        return getattr(module, attr)
ast = _LazyModule("ast")
_PREVENTIVE_EVENTS = frozenset({
    "PreToolUse",
    "PreSkillShellCommand",
    "UserPromptExpansion",
})
def _preventive_event(event_name: str) -> bool:
    return event_name in _PREVENTIVE_EVENTS
_CODEX_OBSERVE_EVENTS = frozenset({
    "Interrupt",
    "PreModelRequest",
    "PostModelRequest",
})
_CLAUDE_OBSERVE_EVENTS = frozenset({"Interrupt"})  # Grok observe: exit 0, no output.
_GROK_OBSERVE_EVENTS = frozenset({
    "PermissionDenied",
    "StopFailure",
    "Notification",
})
def _overlay_rule(name: str) -> Path:
    """Resolve rules/<name>, falling back to source harness/rules/ inside a linked-worktree .chaos-engine/."""
    tree = Path(__file__).resolve().parents[1]
    candidate = tree / "rules" / name
    if candidate.is_file():
        return candidate
    if tree.name == ".chaos-engine":
        source_candidate = tree.parent / "harness" / "rules" / name
        if source_candidate.is_file():
            return source_candidate
    return candidate
def _overlay_module(name: str) -> Path:
    """Prefer runtime/<name> at the tree root; fall back to flat file or source harness/runtime."""
    tree = Path(__file__).resolve().parents[1]
    if str(tree) not in sys.path:
        sys.path.insert(0, str(tree))
    nested = tree / "runtime" / name
    if nested.is_file():
        return nested
    flat = tree / name
    if flat.is_file():
        return flat
    if tree.name == ".chaos-engine":
        source_nested = tree.parent / "harness" / "runtime" / name
        if source_nested.is_file():
            return source_nested
    return flat
def _load_sibling(module_name: str):
    path = Path(__file__).resolve().with_name(f"{module_name}.py")
    if not path.is_file():
        return None
    return _ce_load_module(f"chaos_engine_{module_name}", path, cache=True)
_lifecycle = _load_sibling("lifecycle")
if _lifecycle is None:
    raise RuntimeError("ChaosEngine lifecycle core is unavailable")
_kernel = _load_sibling("kernel")
if _kernel is None:
    raise RuntimeError("ChaosEngine policy kernel is unavailable")
justification = _load_sibling("retrieve_justification")
reflection = _load_sibling("reflection")
if reflection is None:  # Repository adapter fallback for a source-only layout.
    repository_root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(repository_root))
    from scripts.agents import reflection
session_scratch = _load_sibling("session_scratch")
def _learning_session_controller():
    here = Path(__file__).resolve()
    candidates = (
        here.parents[1] / "runtime" / "learning_session.py",
        here.parents[2] / "harness" / "runtime" / "learning_session.py",
        here.parents[2] / "runtime" / "learning_session.py",
        here.parents[2] / "scripts" / "agents" / "learning_session.py",
    )
    candidate = next((path for path in candidates if path.is_file()), None)
    if candidate is None:
        return None
    module = _ce_load_module("chaos_engine_learning_session", candidate)
    return module
def _portable_learning_completion(session_id: str) -> dict | None:
    """Load portable `.chaos-engine-state/learning-session/` completion (#5625)."""
    if not isinstance(session_id, str) or not session_id.strip():
        return None
    safe = session_id.strip()[:64]
    for root in (Path.cwd(), Path(__file__).resolve().parents[2]):
        path = root / ".chaos-engine-state" / "learning-session" / f"{safe}.completion.json"
        if not path.is_file():
            continue
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeError):
            continue
        if isinstance(value, dict) and value.get("kind") == "learning-session-portable-finalize":
            return value
    return None
def learning_completion_artifact(session_id: str) -> dict | None:
    """Return the immutable Learning Session completion for hooks, if present."""
    portable = _portable_learning_completion(session_id)
    if portable is not None:
        return portable
    controller = _learning_session_controller()
    if controller is None or not isinstance(session_id, str) or not session_id.strip():
        return None
    state = controller.default_state_dir()
    completed = controller.load_session_completion(state, session_id)
    if completed is not None:
        return completed
    return controller.load_runtime_completion(state, session_id)
ACTIVATION = "Follow .chaos-engine/skills/chaos-engine/SKILL.md before continuing."
ROOT_DRIVE = _LazyPattern(r"(?i)(?:^|\s)[a-z]:\\(?:\s|$)")
ENV_ASSIGNMENT = _LazyPattern(r"^[A-Za-z_][A-Za-z0-9_]*=")
SHELLS = {"bash", "sh", "zsh", "pwsh", "powershell", "powershell.exe", "cmd", "cmd.exe"}
DOWNLOADERS = {"curl", "fetch", "wget", "irm", "iwr", "invoke-webrequest", "invoke-restmethod"}
TERMINAL_LABELS = (
    "what happened",
    "why it happened",
    "continue doing",
    "stop doing",
    "start doing",
    "next action",
)
_SHORT_TERMINAL_HEADINGS = {
    "why it happened": _LazyPattern(r"(?im)^[ \t>*_-]*why\s*:"),
    "continue doing": _LazyPattern(r"(?im)^[ \t>*_-]*(?:continue(?:\s+doing)?|keep(?:\s+doing)?)\s*:|\bkeep doing\b"),
    "stop doing": _LazyPattern(r"(?im)^[ \t>*_-]*stop\s*:"),
    "start doing": _LazyPattern(r"(?im)^[ \t>*_-]*start\s*:"),
}
_SCOPE_DENIAL = "ChaosEngine rejected destructive broad scope."
_TRACKING_ATTESTATION = "nothing actionable"
_ISSUE_URL = _LazyPattern(r"https://github\.com/[^\s)]+/issues/[1-9][0-9]*", re.IGNORECASE)
_TRACKING_DEMAND = (
    "Track every actionable item remotely before this note: "
    "a ChaosEngine change is an issue on the configured upstream repository; "
    "a project-only change is an issue on this project's repository. "
    "Put each issue URL in the note. If nothing is actionable, write nothing actionable."
)
LEARNING_REQUEST = _LazyPattern(r"(?i)\b(?:(?:recursive\s+)?learning\s+session|recursive\s+learning|self[-\s]+improv(?:e|ement)|retrospective|(?:run|do|start)\s+(?:a|the)\s+retro)\b")
def learning_requested(event: dict) -> bool:
    """True when the owner's prompt asks for a Learning Session."""
    prompt = event.get("prompt") or event.get("user_prompt") or ""
    return isinstance(prompt, str) and bool(LEARNING_REQUEST.search(prompt))
OWNER_GOAL_FINISH = _LazyPattern(
    r"(?i)(?:^|\s)/goal\b|"
    r"\bfinish(?:ing)?\s+(?:the\s+)?(?:delivery|multi[- ]?pr)\b"
)
_OUT_OF_SCOPE_PR_URL = _LazyPattern(
    r"https://github\.com/([^\s/]+/[^\s/]+)/pull/(\d+)",
    re.IGNORECASE,
)
_OUT_OF_SCOPE_CUE = _LazyPattern(
    r"(?i)\b(?:out\s+of\s+scope|do\s+not\s+(?:watch|babysit|merge)|don'?t\s+watch)\b"
)
_OWNER_SCOPE_DECISION = _LazyPattern(
    r"(?i)\b(?:out\s+of\s+scope|do\s+not\s+(?:watch|babysit)|don'?t\s+watch)\b"
)
_DELEGATED_BRIEF = _LazyPattern(r"(?i)\b(?:implementer|writer|dispatch|subagent)\b")
_OUT_OF_SCOPE_STATE = "out-of-scope-pull-requests.json"
def owner_goal_finish_requested(event: dict) -> bool:
    """True when the owner's prompt starts a finish-delivery ``/goal`` (#7424)."""
    prompt = event.get("prompt") or event.get("user_prompt") or ""
    return isinstance(prompt, str) and bool(OWNER_GOAL_FINISH.search(prompt))
def _task_ledger_module():
    """Load chaos-engine/task_ledger.py without requiring package install."""
    candidate = _overlay_module("task_ledger.py")
    if not candidate.is_file():
        return None
    try:
        module = _ce_load_module("chaos_engine_task_ledger_guard", candidate)
    except (OSError, ImportError, SyntaxError, TypeError):
        return None
    return module
def activate_owner_finish_goal_from_prompt(event: dict) -> Path | None:
    """Write owner-finish-goal.json when ``/goal`` finish-delivery is requested (#7424)."""
    if not owner_goal_finish_requested(event):
        return None
    ledger = _task_ledger_module()
    if ledger is None or not hasattr(ledger, "write_owner_finish_goal"):
        return None
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    return ledger.write_owner_finish_goal(cwd, active=True, source="/goal")
def _workspace_state_g00(cwd: Path) -> Path:
    import hashlib, sys
    proj, user_iso = Path(cwd), os.environ.get("CHAOS_ENGINE_HOOK_LAYER") == "user" and not (Path(cwd) / ".chaos-engine").is_dir()
    for mod_name in ("_ce_user_paths_g00", "_ce_user_paths_g03", "harness.runtime.user_paths", "runtime.user_paths"):
        if (mod := sys.modules.get(mod_name)) is not None and hasattr(mod, "workspace_state_dir"): return mod.workspace_state_dir(proj, user_state_root=mod.state_dir()) if user_iso else mod.workspace_state_dir(proj)
    for parent_idx in (1, 2):
        if parent_idx < len(Path(__file__).resolve().parents) and (cand := Path(__file__).resolve().parents[parent_idx] / "runtime" / "user_paths.py").is_file():
            mod = _ce_load_module("_ce_user_paths_g00", cand, cache=True)
            return mod.workspace_state_dir(proj, user_state_root=mod.state_dir()) if user_iso else mod.workspace_state_dir(proj)
    if user_iso:
        try: res = proj.resolve()
        except OSError: res = proj
        hm = Path(uh).expanduser() if (uh := os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip()) else Path(os.path.expanduser("~"))
        se, xe = os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip(), os.environ.get("XDG_STATE_HOME", "").strip()
        sr = Path(se).expanduser() if se else (Path(os.environ.get("LOCALAPPDATA") or (hm / "AppData" / "Local")) / "chaos-engine" if os.name == "nt" else (hm / "Library" / "Application Support" / "chaos-engine" if sys.platform == "darwin" else (Path(xe).expanduser() if xe else hm / ".local" / "state") / "chaos-engine"))
        return sr / "workspaces" / f"{re.sub(r'[^A-Za-z0-9._-]+', '-', res.name or 'workspace').strip('-')[:32] or 'workspace'}-{hashlib.sha256(os.path.normcase(str(res)).encode()).hexdigest()[:12]}"
    return proj / ".chaos-engine-state"
def _out_of_scope_state_path(cwd: Path) -> Path:
    return _workspace_state_g00(cwd) / _OUT_OF_SCOPE_STATE
def remember_out_of_scope_pull_request(
    cwd: Path, number: int, *, repository: str | None = None
) -> None:
    """Record a pull request the owner named out of scope (#7443)."""
    if number is None or isinstance(number, bool) or int(number) <= 0:
        return
    path = _out_of_scope_state_path(cwd)
    entries: list[dict] = []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and isinstance(payload.get("pullRequests"), list):
            entries = [item for item in payload["pullRequests"] if isinstance(item, dict)]
    except (OSError, UnicodeError, json.JSONDecodeError):
        entries = []
    key_repo = (repository or "").strip()
    for item in entries:
        if int(item.get("pullRequest") or 0) == int(number):
            if not key_repo or str(item.get("repository") or "") == key_repo:
                return
    entries.append({"pullRequest": int(number), "repository": key_repo})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"pullRequests": entries}, sort_keys=True) + "\n",
        encoding="utf-8",
    )
def out_of_scope_pull_request(
    cwd: Path, number: int | None, *, repository: str | None = None
) -> bool:
    """True when ``number`` is on the owner out-of-scope allowlist (#7443)."""
    if number is None or isinstance(number, bool) or int(number) <= 0:
        return False
    path = _out_of_scope_state_path(cwd)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return False
    if not isinstance(payload, dict):
        return False
    entries = payload.get("pullRequests")
    if not isinstance(entries, list):
        return False
    want_repo = (repository or "").strip().casefold()
    for item in entries:
        if not isinstance(item, dict):
            continue
        if int(item.get("pullRequest") or 0) != int(number):
            continue
        have = str(item.get("repository") or "").strip().casefold()
        if not want_repo or not have or have == want_repo:
            return True
    return False
def record_out_of_scope_from_prompt(event: dict) -> None:
    """Parse owner 'out of scope' + PR URL from UserPromptSubmit (#7443)."""
    prompt = event.get("prompt") or event.get("user_prompt") or ""
    if not isinstance(prompt, str) or not _OUT_OF_SCOPE_CUE.search(prompt):
        return
    if _DELEGATED_BRIEF.search(prompt) and not _OWNER_SCOPE_DECISION.search(prompt):
        return
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    for match in _OUT_OF_SCOPE_PR_URL.finditer(prompt):
        remember_out_of_scope_pull_request(
            cwd, int(match.group(2)), repository=match.group(1)
        )
def _watch_until_merged_target(command: str) -> tuple[int | None, str | None]:
    """Return (pr_number, repository) from a watch_pr_checks --until-merged command."""
    text = str(command or "")
    if "watch_pr_checks" not in text.replace("\\", "/").casefold():
        return None, None
    if "--until-merged" not in text:
        return None, None
    number = None
    pr_match = re.search(r"--pr\s+(\d+)\b", text)
    if pr_match:
        number = int(pr_match.group(1))
    repo = None
    url_match = _OUT_OF_SCOPE_PR_URL.search(text)
    if url_match:
        repo = url_match.group(1)
        if number is None:
            number = int(url_match.group(2))
    return number, repo
def until_merged_out_of_scope_reason(cwd: Path, commands: tuple[str, ...]) -> str:
    """PreToolUse: refuse --until-merged on an owner out-of-scope PR (#7443)."""
    for command in commands:
        number, repository = _watch_until_merged_target(command)
        if number is None:
            continue
        if out_of_scope_pull_request(cwd, number, repository=repository):
            label = f"{repository}#{number}" if repository else f"#{number}"
            return (
                f"Pull request {label} is on the owner out-of-scope allowlist. "
                "Do not run watch_pr_checks.py --until-merged on it (#7443)."
            )
    return ""
def learning_session_reason(session_id: str, event: dict) -> str | None:
    recorded = reflection.entries(session_id)
    activities = {
        item.get("activity")
        for item in recorded
        if item.get("kind") == "task-activity"
    }
    if "delivery-complete" not in activities:
        return None
    if learning_completion_artifact(session_id) is not None:
        return None
    if _retrospective_note_pays(event):
        msg = event.get("last_assistant_message") or event.get("lastAssistantMessage") or ""
        _remember_retrospective_paid(
            session_id,
            message=msg if isinstance(msg, str) else "",
            project=Path(str(event.get("cwd") or Path.cwd())),
        )
        return None
    if _retrospective_closed(session_id, event):
        return None
    project = Path(str(event.get("cwd") or Path.cwd()))
    if session_scratch is not None:
        with contextlib.suppress(Exception):
            session_scratch.run_learning_session(project, session_id, "lesson", run=None)
    merged = ""
    if hasattr(reflection, "preferred_stop_text"):
        with contextlib.suppress(Exception):
            merged = reflection.preferred_stop_text(project)
    if merged:
        return merged
    question = (
        session_scratch.PREVENTION_QUESTION
        if session_scratch is not None
        else "what can we learn from what happened so far for our harness or memory modules to avoid such failures in the future?"
    )
    return (
        "Learning Session: delivery is complete, and a Learning Session after every final delivery is owed. "
        "Diff the session lessons against the skills and references; a lesson "
        "already shipped in this pull request or already in a skill is not new. "
        "Do not write them to a local queue or into chat. Product lessons may queue. "
        "With no owner pre-authorization, do not run gh issue create or gh pr create. "
        "Write one draft bullet `awaiting approval:`. "
        "Answer this question with ## Prevention bullets: "
        f"{question} "
        "Each bullet is `tracked: https://github.com/...` (an issue or pull that "
        "records the recommendation), or the section is the single line "
        "`nothing actionable`."
    )
_RETROSPECTIVE_PAID = "retrospective-close-paid"
_RETROSPECTIVE_DEMANDED = "retrospective-close-demanded"
def _hook_retry(event: dict) -> bool:
    return bool(event.get("stop_hook_active") or event.get("stopHookActive"))
def _task_activities(session_id: str) -> set[str]:
    try:
        items = reflection.entries(session_id)
    except (OSError, TypeError, ValueError):
        return set()
    return {
        str(item.get("activity"))
        for item in items
        if item.get("kind") == "task-activity" and item.get("activity")
    }
def _remember_retrospective_paid(
    session_id: str, *, message: str = "", project: Path | None = None
) -> None:
    """One session receipt pays both retrospective names and persists behavioral memory (#787)."""
    disposition = "nothing-durable"
    if message and message.strip():
        try:
            import importlib.util as _ilu
            retro_path = _overlay_module("retro_ledger.py")
            if retro_path.is_file():
                mod = _ce_load_module("ce_retro_ledger_g00", retro_path)
                failed_or_retried = bool(reflection.attempted_failure_count(session_id) > 0)
                res = mod.ingest_retrospective(
                    project or Path.cwd(),
                    message,
                    session_id=session_id,
                    failed_or_retried=failed_or_retried,
                    stage_only=True,
                )
                if res.get("staged_memories") or res.get("memories") or res.get("pending"):
                    disposition = "persisted"
        except Exception:
            pass
    if disposition == "persisted":
        with contextlib.suppress(Exception):
            heal_path = _overlay_module("chaosbrain_heal.py")
            if heal_path.is_file():
                heal_mod = _ce_load_module("ce_chaosbrain_heal_g00", heal_path)
                if hasattr(heal_mod, "post_task_knowledge_refresh"):
                    heal_mod.post_task_knowledge_refresh(
                        project or Path.cwd(),
                        session_id=session_id,
                        message=message,
                        trigger="retrospective-paid",
                        allow_background=False,
                        allow_writeback=False,
                    )
    if _RETROSPECTIVE_PAID not in _task_activities(session_id):
        reflection.record_activity(session_id, _RETROSPECTIVE_PAID)
    with contextlib.suppress(Exception):
        try:
            reflection.accept_terminal_reflection(session_id, durable_disposition=disposition)
        except TypeError:
            reflection.accept_terminal_reflection(session_id)
def _remember_retrospective_demanded(session_id: str) -> None:
    if _RETROSPECTIVE_DEMANDED not in _task_activities(session_id):
        reflection.record_activity(session_id, _RETROSPECTIVE_DEMANDED)
def _retrospective_note_pays(event: dict) -> bool:
    """One acceptance rule: the Learning Session note or the terminal note."""
    if _learning_paid_by_note(event):
        return True
    message = event.get("last_assistant_message")
    if not isinstance(message, str):
        message = event.get("lastAssistantMessage")
    if not isinstance(message, str):
        return False
    try:
        return _terminal_note_accepted(
            message,
            project=Path(str(event.get("cwd") or Path.cwd())),
            session_id=str(event.get("session_id") or event.get("sessionId") or ""),
        )
    except NameError:
        return False
def _retrospective_closed(session_id: str, event: dict) -> bool:
    """Paid receipt, or a demand already issued on an earlier owner turn."""
    activities = _task_activities(session_id)
    if _RETROSPECTIVE_PAID in activities:
        return True
    try:
        if reflection.has_valid_terminal_receipt(session_id):
            return True
    except (OSError, TypeError, ValueError):
        pass
    if _hook_retry(event):
        return False
    return "terminal-reflection-demanded" in activities
_AWAITING_APPROVAL_PREFIX = _LazyPattern(
    r"(?:`(?:awaiting approval|awaiting confirmation)\s*:`|`(?:awaiting approval|awaiting confirmation)`\s*:|\*\*(?:awaiting approval|awaiting confirmation)\s*:\*\*|\*\*(?:awaiting approval|awaiting confirmation)\*\*\s*:|(?:awaiting approval|awaiting confirmation)\s*:)",
    re.IGNORECASE,
)
def _has_staged_triage(project: Path | None, session_id: str) -> bool:
    if not session_id:
        return False
    try:
        rt_path = _overlay_module("retro_triage.py")
        if rt_path.is_file():
            rt = _ce_load_module("ce_retro_triage_g00", rt_path)
            if hasattr(rt, "has_staged_triage_for_session"):
                return bool(rt.has_staged_triage_for_session(project, session_id))
    except Exception:
        pass
    return False
def _learning_paid_by_note(event: dict) -> bool:
    """An awaiting-approval/confirmation draft or staged pending-triage pays the Learning Session."""
    message = event.get("last_assistant_message")
    if not isinstance(message, str):
        message = event.get("lastAssistantMessage")
    if not isinstance(message, str):
        return False
    sid = str(event.get("session_id") or event.get("sessionId") or "")
    proj = Path(str(event.get("cwd") or Path.cwd()))
    has_prefix = _AWAITING_APPROVAL_PREFIX.search(message) is not None
    staged_ok = bool(sid and "pending-triage.json" in message and _has_staged_triage(proj, sid))
    if not has_prefix and not staged_ok:
        return False
    try:
        if enhancement_errors(message):
            return False
    except NameError:
        pass
    if staged_ok:
        return True
    if session_scratch is None:
        return False
    return session_scratch.note_has_valid_close(message)
def outcome_target(command: str, tool_name: str, explicit: object = None) -> str:
    if isinstance(explicit, str) and explicit.strip():
        normalized = re.sub(r"\s+", " ", explicit.strip().casefold())
        return "logical-" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:20]
    if not command:
        return tool_name or "unknown"
    normalized = re.sub(r"\s+", " ", command.strip().casefold())
    return "command-" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:20]
def test_command(command: str) -> bool:
    lowered = command.casefold()
    return any(
        marker in lowered
        for marker in (" -m unittest", "pytest", "mvn test", "mvn verify", "gradle test", "npm test")
    )
def mutation_command(command: str) -> bool:
    if read_only_diagnostic_command(command):
        return False
    if _is_gh_remote_post(command):
        return False
    lowered = command.casefold()
    return bool(
        re.search(r"\b(?:set-content|add-content|remove-item|new-item|out-file|touch|rm|mv|cp)\b", lowered)
        or re.search(r"\bgit\s+(?:add|commit|push|merge|rebase|reset|checkout|switch|clean)\b", lowered)
    )
def shell_tokens(command: str) -> list[str]:
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|")
        lexer.whitespace_split = True
        lexer.commenters = ""
        return list(lexer)
    except ValueError:
        return []
def tracker_command(command: str) -> bool:
    parsed = shell_tokens(command)
    if not parsed or any(item in {";", "&&", "||", "|", "&"} for item in parsed):
        return False
    head, arguments = command_head(parsed)
    return head == "gh" and arguments[:2] in (["issue", "comment"], ["issue", "edit"])
def git_push_command(command: str) -> bool:
    """True for one ``git push``, including ``git -C`` and ``--work-tree``.
    A compound shell that hides the push is not one push. Global git options
    use the same prefix scan as ``delivery_command``.
    """
    parsed = shell_tokens(command)
    if not parsed or any(item in {";", "&&", "||", "|", "&"} for item in parsed):
        return False
    head, arguments = command_head(parsed)
    return head == "git" and _git_push_context(arguments) is not None
_PUSH_VALUE_FLAGS = frozenset({"-o", "--push-option", "--repo", "--receive-pack", "--exec"})
def _push_ref_branch(refspec: str, head_branch: str) -> str:
    spec = refspec[1:] if refspec.startswith("+") else refspec
    if spec.startswith("refs/heads/"):
        spec = spec[len("refs/heads/") :]
    local = spec.split(":", 1)[0]
    if local in {"", "HEAD"}:
        return head_branch
    return local
def push_target_branch(command: str, head_branch: str) -> str | None:
    """Branch a single ``git push`` updates, or None when the command is not that push.
    ``git -C <wt> push`` keeps the same refspec branch as ``git push``.
    """
    if not git_push_command(command):
        return None
    _head, arguments = command_head(shell_tokens(command))
    found = _git_push_context(arguments)
    if found is None:
        return None
    prefix, _work_tree = found
    arguments = arguments[len(prefix) + 1 :]
    positionals = _push_positionals(arguments)
    if len(positionals) >= 2:
        return _push_ref_branch(positionals[1], head_branch)
    return head_branch
def _push_positionals(arguments: list[str]) -> list[str]:
    index = 0
    positionals: list[str] = []
    while index < len(arguments):
        item = arguments[index]
        if item == "--":
            positionals.extend(arguments[index + 1 :])
            break
        if item.startswith("--push-option=") or item.startswith("--repo="):
            index += 1
            continue
        if item in _PUSH_VALUE_FLAGS:
            index += 2
            continue
        if item.startswith("-"):
            index += 1
            continue
        positionals.append(item)
        index += 1
    return positionals
def read_pull_request_state(branch: str, cwd: Path | None = None) -> str | None:
    """OPEN, MERGED, CLOSED, None when no pull request, or ``unavailable``.
    Tests set ``read_pull_request_state.inject``. A missing gh binary or a
    failed read is ``unavailable`` so the push is allowed with a warning.
    """
    inject = getattr(read_pull_request_state, "inject", None)
    if inject is not None:
        return inject(branch)
    gh = _which("gh")
    if not gh:
        return "unavailable"
    try:
        completed = subprocess.run(  # nosec B603 - absolute gh from which, fixed argv.
            [gh, "pr", "view", branch, "--json", "state", "--jq", ".state"],
            cwd=str(cwd or Path.cwd()),
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unavailable"
    if completed.returncode != 0:
        blob = f"{completed.stdout}\n{completed.stderr}".casefold()
        if "no pull request" in blob:
            return None
        return "unavailable"
    state = completed.stdout.strip().upper()
    if state in {"OPEN", "MERGED", "CLOSED"}:
        return state
    return "unavailable"
def _which(name: str) -> str:
    """PATH lookup. Windows keeps shutil; other platforms do not import it (#552)."""
    if os.name == "nt":
        import shutil
        return shutil.which(name) or ""
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if not directory:
            continue
        candidate = Path(directory) / name
        try:
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
        except OSError:
            continue
    return ""
def _branch_cache_paths(cwd: Path) -> tuple[Path, Path] | None:
    for candidate in (cwd, *cwd.parents):
        head = candidate / ".git" / "HEAD"
        if head.is_file() and (candidate / ".git").is_dir():
            state = candidate / ".chaos-engine-state"
            if not state.is_dir():
                return None
            return state / "session-branch", head
        if (candidate / ".git").exists():
            return None
    return None
def _read_cached_branch(cwd: Path) -> str | None:
    found = _branch_cache_paths(cwd)
    if found is None:
        return None
    state, head = found
    if not state.is_file():
        return None
    try:
        name, _, stamp = state.read_text(encoding="utf-8").partition("\n")
        if stamp.strip() != head.read_text(encoding="utf-8").strip():
            return None
    except OSError:
        return None
    name = name.strip()
    return "" if name == "HEAD" else name or None
def _write_cached_branch(cwd: Path, name: str) -> None:
    if not name or name == "HEAD":
        return
    found = _branch_cache_paths(cwd)
    if found is None:
        return
    state, head = found
    try:
        stamp = head.read_text(encoding="utf-8").strip()
        state.write_text(name + "\n" + stamp + "\n", encoding="utf-8")
    except OSError:
        return
def _push_head_branch(cwd: Path | None = None) -> str:
    inject = getattr(_push_head_branch, "inject", None)
    if callable(inject):
        return str(inject())
    root = cwd or Path.cwd()
    cached = _read_cached_branch(root)
    if cached is not None:
        return cached
    git = _which("git")
    if not git:
        return ""
    try:
        completed = subprocess.run(  # nosec B603 - absolute git from which, fixed argv.
            [git, "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=str(cwd or Path.cwd()),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if completed.returncode != 0:
        return ""
    name = completed.stdout.strip()
    if name == "HEAD":
        return ""
    _write_cached_branch(root, name)
    return name
def merged_pr_push_reason(commands: tuple[str, ...], *, lookup, head_branch: str) -> str:
    """Deny a push whose known pull request is MERGED or CLOSED.
    No pull request leaves the push unchanged. OPEN allows it. When the
    lookup cannot read state, allow the push and warn with the branch name.
    """
    for command in commands:
        branch = push_target_branch(command, head_branch)
        if branch is None:
            continue
        try:
            state = lookup(branch)
        except Exception:
            state = "unavailable"
        if state is None or str(state).strip() == "":
            continue
        folded = str(state).strip().upper()
        if folded == "OPEN":
            continue
        if folded in {"MERGED", "CLOSED"}:
            return (
                f"ChaosEngine refused git push: pull request for {branch} is {folded}. "
                "Open a new pull request from the default branch."
            )
        print(
            f"WARNING: pull request state for branch {branch} could not be read "
            "(gh or network unavailable). The push is allowed.",
            file=sys.stderr,
        )
    return ""
def _push_command_root(command: str, cwd: Path) -> Path:
    """Repository named by ``git -C`` or ``--work-tree``. Otherwise the hook cwd."""
    parsed = shell_tokens(command)
    if not parsed:
        return cwd
    head, arguments = command_head(parsed)
    found = _git_push_context(arguments) if head == "git" else None
    if found is None:
        return cwd
    prefix, work_tree = found
    named = work_tree or _named_directory(prefix, "-C")
    if not named:
        return cwd
    path = Path(named)
    return path if path.is_absolute() else cwd / path
def merged_pr_push_block(commands: tuple[str, ...], cwd: Path) -> str:
    """Deny a merged pull request for the repository the push command names."""
    for command in commands:
        repo = _push_command_root(command, cwd)
        head = _push_head_branch(repo) or "HEAD"
        reason = merged_pr_push_reason(
            (command,),
            lookup=lambda branch, repo=repo: read_pull_request_state(branch, repo),
            head_branch=head,
        )
        if reason:
            return reason
    return ""
def _consent_stops_module():
    cached = getattr(_consent_stops_module, "module", None)
    if cached is not None:
        return cached
    path = _overlay_rule("consent_stops.py")
    if not path.is_file():
        return None
    module = _ce_load_module("chaos_engine_consent_stops", path)
    _consent_stops_module.module = module
    return module
def consent_stop_block(
    commands: tuple[str, ...],
    *,
    action_shaped_only: bool = True,
    receipt: object = None,
    target: str = "",
    project: Path | None = None,
) -> str:
    """Profile-attach, third-party remake, and rea-video install denies."""
    module = _consent_stops_module()
    if module is None:
        return ""
    use_with_receipt = hasattr(module, "consent_command_with_receipt")
    loaded_receipts = None
    if use_with_receipt and receipt is None and project is not None and hasattr(module, "load_rights_receipts"):
        loaded_receipts = module.load_rights_receipts(project)
    for command in commands:
        if use_with_receipt:
            kwargs: dict[str, object] = {
                "receipt": receipt,
                "target": target,
                "action_shaped_only": action_shaped_only,
            }
            if loaded_receipts:
                kwargs["receipts"] = loaded_receipts
            reason = module.consent_command_with_receipt(command, **kwargs)
        else:
            reason = module.consent_command_reason(command) or module.consent_text_reason(command)
        if reason:
            return reason
    return ""
def gh_pr_command(command: str) -> bool:
    """True for a ``gh pr`` write (create, edit, merge, and the other delivery verbs)."""
    parsed = shell_tokens(command)
    if not parsed or any(item in {";", "&&", "||", "|", "&"} for item in parsed):
        return False
    head, arguments = command_head(parsed)
    return head == "gh" and len(arguments) >= 2 and arguments[0] == "pr" and arguments[1] in {
        "create", "edit", "merge", "comment", "review", "ready", "close", "reopen",
    }
def git_commit_command(command: str) -> bool:
    """True for one git commit, not a combined shell that hides the commit."""
    parsed = shell_tokens(command)
    if not parsed or any(item in {";", "&&", "||", "|", "&"} for item in parsed):
        return False
    head, arguments = command_head(parsed)
    return head == "git" and bool(arguments) and arguments[0] == "commit"
def commit_identity_pre_commit_reason(cwd: Path, commands: tuple[str, ...]) -> str:
    """PreToolUse: refuse git commit when ChaosEngine identity is out of scope (H-IDENTITY)."""
    if not any(git_commit_command(candidate) for candidate in commands):
        return ""
    module_path = _overlay_module("commit_identity.py")
    if not module_path.is_file():
        return ""
    try:
        module = _ce_load_module("chaos_engine_commit_identity_guard", module_path)
    except Exception:  # noqa: BLE001 - fail soft on import issues; hook must not crash
        return ""
    failures = module.pre_commit_identity_failures(cwd)
    return failures[0] if failures else ""
def _read_body_file(value: str, cwd: Path | None = None) -> str | None:
    try:
        candidate = Path(value)
        if not candidate.is_absolute() and cwd is not None:
            candidate = cwd / candidate
        return candidate.read_text(encoding="utf-8")
    except OSError:
        return None
def _operation_boundary_module():
    cached = getattr(_operation_boundary_module, "module", None)
    if cached is not None:
        return cached
    if getattr(_operation_boundary_module, "missing", False):
        return None
    script = _overlay_rule("operation_boundary.py")
    if not script.is_file():
        _operation_boundary_module.missing = True
        return None
    module = _ce_load_module("chaos_engine_guard_boundary", script)
    _operation_boundary_module.module = module
    return module
def _shell_statements(command: str) -> list[str]:
    """Split on unquoted ``&&``, ``||``, ``;``, ``|``, ``&``, and newlines."""
    boundary = _operation_boundary_module()
    if boundary is not None and hasattr(boundary, "_shell_statements"):
        return boundary._shell_statements(command)
    parts: list[str] = []
    buf: list[str] = []
    quote = ""
    index = 0
    while index < len(command):
        char = command[index]
        if quote:
            buf.append(char)
            if char == quote and command[index - 1] != "\\":
                quote = ""
            index += 1
            continue
        if char in {"'", '"'}:
            quote = char
            buf.append(char)
            index += 1
            continue
        if command.startswith("&&", index) or command.startswith("||", index):
            parts.append("".join(buf))
            buf = []
            index += 2
            continue
        if char in {";", "|", "&", "\n", "\r"}:
            parts.append("".join(buf))
            buf = []
            index += 1
            continue
        buf.append(char)
        index += 1
    parts.append("".join(buf))
    return [part.strip() for part in parts if part.strip()]
def _pr_body_argument(arguments: list[str], cwd: Path | None = None) -> str | None:
    """Body text of ``gh pr create|edit`` arguments; None when absent or unreadable."""
    body = None
    for index, item in enumerate(arguments):
        flag, _, inline = item.partition("=")
        value = inline if inline else (arguments[index + 1] if index + 1 < len(arguments) else None)
        if value is None:
            continue
        if flag in {"--body-file", "-F"}:
            body = _read_body_file(value, cwd=cwd)
        elif flag in {"--body", "-b"}:
            body = value
    return body
def _pr_head_argument(arguments: list[str]) -> str | None:
    """Last ``--head`` value, including ``--head=name``; None when it is absent.
    ``-H`` is ``gh``'s hostname flag, not the pull-request head.
    """
    head = None
    for index, item in enumerate(arguments):
        flag, _, inline = item.partition("=")
        if flag != "--head":
            continue
        if inline:
            head = inline
            continue
        if index + 1 < len(arguments):
            head = arguments[index + 1]
    return head
def _checkout_branch(cwd: Path | None = None) -> str:
    """Current checkout branch for *cwd*. Empty when git cannot name it."""
    target = cwd if cwd is not None else Path.cwd()
    cached = _read_cached_branch(target)
    if cached is not None:
        return cached
    git = _which("git")
    if not git:
        return ""
    try:
        completed = subprocess.run(  # nosec B603 - absolute git from which, fixed argv.
            [git, "-C", str(target), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return ""
    if completed.returncode != 0:
        return ""
    name = completed.stdout.strip()
    _write_cached_branch(target, name)
    return name
def _pr_create_branch(arguments: list[str], cwd: Path | None = None) -> str:
    """``--head`` when ``gh pr create`` passes it, otherwise the checkout branch."""
    head = _pr_head_argument(arguments)
    if head is not None and head.strip():
        return head.strip()
    if cwd is None or cwd == Path.cwd():
        return _checkout_branch()
    try:
        return _checkout_branch(cwd)
    except TypeError:
        return _checkout_branch()
def _cd_destination(arguments: list[str], effective_cwd: Path) -> Path:
    """Resolve destination directory for a ``cd`` shell statement."""
    target = ""
    for arg in arguments:
        if arg in {"-L", "-P", "--"}:
            continue
        target = arg
        break
    if not target:
        return Path(os.environ.get("HOME") or os.environ.get("USERPROFILE") or str(effective_cwd))
    if target == "-":
        return effective_cwd
    candidate = Path(target).expanduser()
    resolved = candidate if candidate.is_absolute() else (effective_cwd / candidate)
    try:
        resolved = resolved.resolve()
    except OSError:
        return effective_cwd
    return resolved if resolved.is_dir() else effective_cwd
def _assumption_errors(
    body: str,
    *,
    branch: str | None = None,
    require_scope: bool = False,
    project: Path | None = None,
) -> list[str]:
    mindset = _overlay_module("harness_mindset.py")
    if not mindset.is_file():
        return []
    try:
        module = _ce_load_module("chaos_engine_pr_body_mindset", mindset)
        promo_fn = getattr(module, "is_promotion_branch", None)
        promotion = bool(branch and callable(promo_fn) and promo_fn(branch, project=project))
        if promotion:
            return list(module.provider_chrome_errors(body))
        marker = [] if module.is_agentic(body) else [
            f"agent PR body is missing the `{module.AGENTIC_MARKER}` marker (it identifies agentic PRs)"
        ]
        errors = list(module.assumption_section_errors(body)) + marker + list(
            module.plan_receipt_errors(body + "\n" + module.AGENTIC_MARKER))
        scope_fn = getattr(module, "scope_section_errors", None)
        if callable(scope_fn):
            errors.extend(scope_fn(body, require_present=require_scope))
        neg_fn = getattr(module, "negated_closing_keyword_errors", None)
        if callable(neg_fn):
            errors.extend(neg_fn(body))
        if branch is not None:
            try:
                errors.extend(module.branch_prefix_errors(branch, agentic=module.is_agentic(body), project=project))
            except TypeError:
                errors.extend(module.branch_prefix_errors(branch, agentic=module.is_agentic(body)))
        return errors
    except Exception:  # nosec B110 - an unavailable checker must not block PR creation.
        return []
def _pr_body_block(commands: tuple[str, ...]) -> str:
    """Check a ``gh pr create|edit`` body for the riskiest-assumption section before it ships.
    CI's PR Body guard rejects a missing or link-free section, and a rerun keeps the
    old event body, so a fix then costs a push and a full CI round trip.
    ``gh pr create`` also refuses a head ``branch_prefix_errors`` rejects: ``--head``
    when passed, otherwise the checkout branch. Edit cannot change the head.
    """
    for command in commands:
        effective_cwd = Path.cwd()
        for statement in _shell_statements(command):
            head, arguments = command_head(shell_tokens(statement))
            if head == "cd":
                effective_cwd = _cd_destination(arguments, effective_cwd)
                continue
            verb = _gh_pr_verb(arguments) if head == "gh" else None
            if verb not in {"create", "edit"}:
                continue
            body = _pr_body_argument(arguments, cwd=effective_cwd)
            branch = (
                _pr_create_branch(arguments, cwd=effective_cwd)
                if verb == "create" and body is not None
                else None
            )
            errors = (
                _assumption_errors(
                    body,
                    branch=branch,
                    require_scope=(verb == "create"),
                    project=effective_cwd,
                )
                if body is not None
                else []
            )
            if errors:
                return (
                    "PR body would fail the CI PR Body guard: " + "; ".join(errors) + ". It needs `## Riskiest assumption` "
                    "(one targeted test in backticks, or N/A), `## Plan`, `## Scope` (brace-free path prefixes), "
                    "`retrieve: memory|mempalace|graphify used|skipped(<reason>)` (e.g. `retrieve: memory used(...)`), "
                    "and `<!-- chaos-engine:agentic -->`; then rerun."
                )
    return ""
_OPEN_PR_ACTIONS = frozenset({"create", "ready", "reopen"})
_OPEN_PR_GH_TIMEOUT_SECONDS = 10
_GH_VALUE_FLAGS = frozenset({"-R", "--repo", "-h", "-H", "--hostname"})
_OPEN_PR_PAGE = 100
_OPEN_PR_PAGE_CAP = 1000
def _gh_pr_verb(arguments: list[str] | tuple[str, ...]) -> str | None:
    """Token after ``pr``, once global flags are skipped.
    ``-H`` and ``--hostname`` take a host. ``--hostname=github.com`` does not
    consume the next token. ``-H`` is never the pull-request ``--head``.
    """
    tokens = list(arguments)
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if "=" not in token and token in _GH_VALUE_FLAGS:
            index += 2
            continue
        if token.startswith("-"):
            index += 1
            continue
        if token != "pr":
            return None
        return tokens[index + 1] if index + 1 < len(tokens) else None
    return None
def _open_pr_verb(arguments: list[str] | tuple[str, ...]) -> str | None:
    """Return create|ready|reopen when `pr` is the gh subcommand, after global flags."""
    verb = _gh_pr_verb(arguments)
    return verb if verb in _OPEN_PR_ACTIONS else None
def _open_pr_action(commands: tuple[str, ...]) -> bool:
    for command in commands:
        for statement in _shell_statements(command):
            head, arguments = command_head(shell_tokens(statement))
            if head == "gh" and _open_pr_verb(arguments):
                return True
    return False
def _open_pr_config_path(cwd: Path) -> Path | None:
    candidates = (
        cwd / "chaos-engine" / "hooks" / "open-pr-advisory.json",
        Path(__file__).resolve().with_name("open-pr-advisory.json"),
    )
    for path in candidates:
        if path.is_file():
            return path
    return None
def _positive_config_int(value: object, key: str) -> int | str:
    """Return the integer, or an error that names ``key``."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return f"open-pr-advisory.json {key} must be a positive integer"
    return value
def _open_pr_cap(cwd: Path) -> tuple[int, str]:
    """Return ``(cap, error)``. A missing file uses review WIP 2 and 1 stream."""
    path = _open_pr_config_path(cwd)
    if path is None:
        return 2, ""
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return 0, "open-pr-advisory.json is not valid UTF-8"
    except OSError:
        return 0, "open-pr-advisory.json is not valid JSON"
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        return 0, "open-pr-advisory.json is not valid JSON"
    if not isinstance(raw, dict):
        return 0, "open-pr-advisory.json must be a JSON object"
    review_wip = _positive_config_int(raw.get("reviewWip", 2), "reviewWip")
    if isinstance(review_wip, str):
        return 0, review_wip
    streams = _positive_config_int(raw.get("streams", 1), "streams")
    if isinstance(streams, str):
        return 0, streams
    return review_wip * streams, ""
def _open_pr_skip(detail: str) -> None:
    print(f"open-pr advisory skipped: {detail}", file=sys.stderr)
def _open_pr_numbers(cwd: Path) -> list[int] | None:
    """Open pull-request numbers for ``@me``, or None when ``gh`` cannot be trusted.
    Closed and merged rows are ignored. Drafts stay in ``open``. None means do not advise.
    """
    gh = _which("gh")
    if not gh:
        _open_pr_skip("gh missing")
        return None
    payload: object = None
    limit = _OPEN_PR_PAGE
    while True:
        try:
            completed = subprocess.run(  # nosec B603 - absolute gh from which, fixed argv.
                [
                    gh,
                    "pr",
                    "list",
                    "--author",
                    "@me",
                    "--state",
                    "open",
                    "--limit",
                    str(limit),
                    "--json",
                    "number,state",
                ],
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=_OPEN_PR_GH_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            _open_pr_skip("gh timed out")
            return None
        except OSError:
            _open_pr_skip("gh unavailable")
            return None
        if completed.returncode != 0:
            _open_pr_skip(f"gh exited {completed.returncode}")
            return None
        try:
            payload = json.loads(completed.stdout or "[]")
        except json.JSONDecodeError:
            _open_pr_skip("gh returned invalid JSON")
            return None
        if not isinstance(payload, list):
            _open_pr_skip("gh returned invalid JSON")
            return None
        if len(payload) < limit or limit >= _OPEN_PR_PAGE_CAP:
            break
        limit = min(limit * 2, _OPEN_PR_PAGE_CAP)
    numbers: list[int] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        state = item.get("state")
        if isinstance(state, str) and state.casefold() not in {"open", "draft"}:
            continue
        number = item.get("number")
        if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
            continue
        if number not in numbers:
            numbers.append(number)
    return numbers
def _entry_gate_module():
    here = Path(__file__).resolve().parent
    path = here / "entry_gate.py"
    if not path.is_file():
        path = here.parent / "entry_gate.py"
    if not path.is_file():
        return None
    module = _ce_load_module("chaos_engine_entry_gate", path)
    return module
def _event_session_id(event: dict) -> str:
    value = event.get("session_id") or event.get("sessionId") or ""
    return value.strip() if isinstance(value, str) else ""
def _entrypoint_ack_due(
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...],
    *,
    event_name: str = "PostToolUse",
) -> bool:
    gate = _entry_gate_module()
    if gate is not None and hasattr(gate, "is_entrypoint_ack"):
        return bool(gate.is_entrypoint_ack(tool_name, tool_input, commands, event_name=event_name))
    canon = re.sub(r"[^a-z0-9]+", "", str(tool_name or "").casefold())
    blob = tool_input if isinstance(tool_input, str) else json.dumps(tool_input, ensure_ascii=False)
    folded = f"{blob}\n" + "\n".join(commands)
    if canon in {"read", "readfile", "view", "viewfile", "readmanyfiles", "cat", "notebookread"}:
        return bool(re.search(r"""(?:^|[\s"'/\\])skills/chaos-engine/skill\.md(?:["'\s]|$)""", folded.replace("\\", "/").casefold()))
    if canon in {"bash", "shell", "powershell", "exec", "execcommand", "shellcommand", "runcmd", "run", "runcommand", "runterminalcommand", "runshellcommand", "runinterminal", "terminal", "console"}:
        return bool(re.search(r"""(?:^|&&|\|\||;|\n)\s*(?:[\w./\\:\"-]*python(?:3(?:\.\d+)?)?(?:\.exe)?|py(?:\.exe)?)(?:\s+-(?:[3uBEsSOI]|3\.\d+))*\s+["']?(?:[^\s"'|<>`$;&#]+[/\\])?tool\.py["']?\s+["']?entry(?:\b|$)""", folded, re.I))
    return False
def note_entrypoint_ack(event: dict, event_name: str, commands: tuple[str, ...] = ()) -> None:
    """PreToolUse/PostToolUse: ack after SKILL.md is read or ``tool.py entry`` runs."""
    if event_name not in {"PreToolUse", "PostToolUse"}:
        return
    session_id = _event_session_id(event)
    if not session_id:
        return
    tool_name = str(event.get("tool_name") or "")
    tool_input = event.get("tool_input")
    if not _entrypoint_ack_due(tool_name, tool_input, commands, event_name=event_name):
        return
    gate = _entry_gate_module()
    if gate is None:
        return
    raw_root = Path(str(event.get("cwd") or Path.cwd()))
    root = gate.resolve_entry_root(raw_root) if hasattr(gate, "resolve_entry_root") else raw_root
    gate.mark_entrypoint_acked(session_id, root=root)
_HOOKLESS_GUARD_HOSTS = frozenset({
    "openbot", "aider", "grok-bot", "muse-cloud", "muse-code", "crush", "goose", "junie", "windsurf", "zed", "cline", "roo",
})
def _hookless_host_active(host: str = "") -> bool:
    names = {
        str(host or "").strip().casefold(),
        os.environ.get("CHAOS_ENGINE_HOST", "").strip().casefold(),
    }
    return bool(names & _HOOKLESS_GUARD_HOSTS) or os.environ.get("CHAOS_ENGINE_REQUIRE_TOOL_ENTRY", "").strip() == "1"
def entry_gate_pretool_reason(event: dict, event_name: str, host: str = "") -> str:
    """PreToolUse denial from entry_gate. Empty when the call may proceed."""
    if event_name != "PreToolUse":
        return ""
    gate = _entry_gate_module()
    if gate is None:
        return "entry_gate unavailable" if _hookless_host_active(host) else ""
    raw_root = Path(str(event.get("cwd") or Path.cwd()))
    root = gate.resolve_entry_root(raw_root) if hasattr(gate, "resolve_entry_root") else raw_root
    reason = gate.check_pretool(
        str(event.get("tool_name") or ""),
        event.get("tool_input"),
        session_id=_event_session_id(event),
        root=root,
    )
    return reason or ""
def _plan_approval_reason() -> str:
    module = getattr(_plan_approval_reason, "module", None)
    if module is False:
        return ""
    if module is None:
        here = Path(__file__).resolve()
        path = here.parents[1] / "runtime" / "plan_gate.py"
        if not path.is_file():
            path = here.parents[2] / "runtime" / "plan_gate.py"
        if not path.is_file():
            _plan_approval_reason.module = False
            return ""
        try:
            module = _ce_load_module("chaos_engine_plan_gate_pretool", path)
        except (OSError, ImportError, SyntaxError, AttributeError):
            _plan_approval_reason.module = False
            return ""
        _plan_approval_reason.module = module
    if not hasattr(module, "plan_approval_block"):
        return ""
    try:
        reason = module.plan_approval_block(mutation=True)
    except (OSError, RuntimeError, TypeError, ValueError):
        return ""
    return reason or ""
def _quality_gate_reason(event: dict, event_name: str, tool_name: str, tool_input: object) -> str:
    """Quality deny text. The hook print stays in this buffer."""
    host = str(os.environ.get("CHAOS_ENGINE_HOST") or "claude")
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = _test_quality_block(event, event_name, tool_name, tool_input, host)
    if code is None:
        return ""
    text = buffer.getvalue().strip()
    if not text:
        return "Test quality gate blocked this edit"
    try:
        payload = json.loads(text.splitlines()[-1])
    except json.JSONDecodeError:
        return "Test quality gate blocked this edit"
    if not isinstance(payload, dict):
        return "Test quality gate blocked this edit"
    reason = payload.get("reason")
    if isinstance(reason, str) and reason.strip():
        return reason
    specific = payload.get("hookSpecificOutput")
    if isinstance(specific, dict):
        detail = specific.get("permissionDecisionReason")
        if isinstance(detail, str) and detail.strip():
            return detail
    return "Test quality gate blocked this edit"
def _red_head_ci_analyst_block(
    cwd: Path, tool_name: str, tool_input: object, commands: tuple[str, ...]
) -> str:
    try:
        has_status = (cwd / ".chaos-engine-state" / "ci-head-status.json").is_file()
    except OSError:
        return ""
    if not has_status:
        return ""
    here = Path(__file__).resolve()
    candidates = (
        here.parents[1] / "runtime" / "pr_watch.py",
        here.parents[2] / "harness" / "runtime" / "pr_watch.py",
        here.parents[2] / "runtime" / "pr_watch.py",
    )
    target = next((path for path in candidates if path.is_file()), None)
    if target is None:
        return ""
    rt_dir = str(target.parent.parent)
    if rt_dir not in sys.path:
        sys.path.insert(0, rt_dir)
    try:
        module = _ce_load_module("chaos_engine_pr_watch_guard", target)
        return str(
            module.red_head_edit_block(
                cwd, tool_name=tool_name, tool_input=tool_input, commands=commands
            )
            or ""
        )
    except (OSError, ImportError, SyntaxError, TypeError, ValueError, RuntimeError):
        return ""
def _command_segments(command: str) -> list[list[str]]:
    segments: list[list[str]] = []
    current: list[str] = []
    for token in shell_tokens(command):
        if token in {";", "&&", "||", "|", "&", "\n"}:
            if current:
                segments.append(current)
                current = []
        else:
            current.append(token)
    if current:
        segments.append(current)
    return segments
def _segment_subcommands(tokens_list: list[str]) -> list[str]:
    """Extract leading command head and positional subcommands before any message flag."""
    head, args = command_head(tokens_list)
    if not head:
        return []
    result = [head]
    skip_next = False
    for tok in args:
        if skip_next:
            skip_next = False
            continue
        if tok in {"-m", "--message", "-C", "--git-dir", "--work-tree", "-c"}:
            skip_next = True
            continue
        if tok.startswith("-"):
            continue
        result.append(tok.casefold())
        if len(result) >= 4:
            break
    return result
def _unpushed_mode_reason(event: dict, commands: tuple[str, ...], cwd: Path) -> str:
    if not commands:
        return ""
    gate = _entry_gate_module()
    if gate is None or not hasattr(gate, "is_unpushed"):
        return ""
    session_id = str(event.get("session_id") or event.get("sessionId") or "")
    if not gate.is_unpushed(session_id, root=cwd):
        return ""
    for command in commands:
        if git_push_command(command):
            return "unpushed mode: git push is blocked for this local-only session."
        for segment in _command_segments(command):
            words = _segment_subcommands(segment)
            if not words:
                continue
            if words[:2] == ["git", "push"]:
                return "unpushed mode: git push is blocked for this local-only session."
            if words[:3] == ["gh", "pr", "create"]:
                return "unpushed mode: gh pr create is blocked for this local-only session."
    return ""
def _safety_pretool_reason(
    event: dict, event_name: str, commands: tuple[str, ...], *, skip_session_gates: bool = False,
) -> str:
    """Specialized denies before entry_gate.check_pretool.
    Order: secret_guard, delete_guard, unpushed, bootstrap_parts, red_head_ci_analyst,
    quality_gate, plan_gate, ledger_pdca, open_pr. A direct call then sees that gate's own sentence.
    """
    if not _preventive_event(event_name):
        return ""
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    tool_name = str(event.get("tool_name") or "")
    tool_input = event.get("tool_input")
    secret = pre_rebase_guard_reason(commands, cwd)
    if secret:
        return secret
    deleted = delete_guard_reason(commands, cwd)
    if deleted:
        return deleted
    if not skip_session_gates:
        unpushed = _unpushed_mode_reason(event, commands, cwd)
        if unpushed:
            return unpushed
    bundle = generated_bundle_edit_reason(tool_name, tool_input, commands, root=cwd)
    if bundle:
        return bundle
    sink = ide_git_sink_reason(tool_name, tool_input, root=cwd)
    if sink:
        return sink
    raw_vault = raw_vault_immutable_reason(tool_name, tool_input, commands, root=cwd)
    if raw_vault:
        return raw_vault
    immutable = _chaosskills_immutable_reason(tool_name, tool_input, commands, root=cwd)
    if immutable:
        return immutable
    red_head = _red_head_ci_analyst_block(cwd, tool_name, tool_input, commands)
    if red_head:
        return red_head
    quality = _quality_gate_reason(event, event_name, tool_name, tool_input)
    if quality:
        return quality
    if not skip_session_gates:
        intake = _architect_intake()
        if intake is not None:
            agent = str(
                event.get("agent_id")
                or event.get("agentId")
                or event.get("subagent_id")
                or event.get("subagentId")
                or ""
            ).strip()
            raw_sid = _event_session_id(event)
            scoped_sid = raw_sid
            if raw_sid and ":agent:" not in raw_sid:
                if agent:
                    import hashlib as _hl
                    scoped_sid = f"{raw_sid}:agent:{_hl.sha256(agent.encode('utf-8')).hexdigest()[:24]}"
                else:
                    parent_sid = _event_parent_session_id(event)
                    if parent_sid and parent_sid != raw_sid:
                        import hashlib as _hl
                        scoped_sid = f"{parent_sid}:agent:{_hl.sha256(raw_sid.encode('utf-8')).hexdigest()[:24]}"
            planned = intake.write_block(
                tool_name,
                cwd,
                scoped_sid,
                is_subagent=bool(agent),
                tool_input=tool_input,
                commands=commands,
            )
            if planned:
                return planned
        approved = _plan_approval_reason()
        if approved:
            return approved
        ledger = _decompose_first_block(event, event_name, tool_name, tool_input)
        if ledger:
            return ledger
    if _open_pr_action(commands):
        _cap, problem = _open_pr_cap(cwd)
        if problem:
            return problem
    return ""
def _open_pr_pretool(
    event: dict, event_name: str, commands: tuple[str, ...], *, skip_session_gates: bool = False, host: str = "",
) -> tuple[str, str | None]:
    """Return ``(deny reason, advisory)``. The advisory does not deny the command."""
    safety = _safety_pretool_reason(event, event_name, commands, skip_session_gates=skip_session_gates)
    if safety:
        return safety, None
    if (not skip_session_gates) or _hookless_host_active(host):
        gated = entry_gate_pretool_reason(event, event_name, host=host)
        if gated:
            return gated, None
        note_entrypoint_ack(event, event_name, commands)
    if not _preventive_event(event_name) or not _open_pr_action(commands):
        return "", None
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    cap, problem = _open_pr_cap(cwd)
    if problem:
        return problem, None
    numbers = _open_pr_numbers(cwd)
    if not numbers or len(numbers) < cap:
        return "", None
    listed = ", ".join(f"#{number}" for number in numbers)
    note = (
        f"Open pull requests are at the cap ({len(numbers)} of {cap}): {listed}. "
        "Finish, merge, or combine before opening another."
    )
    return "", note
_GENERATED_BOOTSTRAP = frozenset({"installer/bootstrap.py"})
_BUNDLE_EDIT_DENIAL = (
    "direct edit of generated bootstrap.py denied: "
    "edit installer/bootstrap_parts and run python3 scripts/ci/build_bootstrap.py"
)
_EDIT_TOOL_KINDS = frozenset({
    "write", "edit", "applypatch", "multiedit", "strreplace", "searchreplace",
    "writefile", "editfile", "createfile", "replace",
})
_PATH_KEYS = (
    "file_path", "filePath", "path", "Path", "AbsolutePath", "target_file", "targetFile",
)
def _chaosskills_immutable_reason(
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...] = (),
    *,
    root: Path | None = None,
) -> str:
    """Enforce ChaosSkills immutability across edit & shell tools even without session_id."""
    haystack_parts = [str(cmd).replace("\\", "/") for cmd in commands if isinstance(cmd, str)]
    if isinstance(tool_input, dict):
        for val in tool_input.values():
            if isinstance(val, str):
                haystack_parts.append(val.replace("\\", "/"))
    elif isinstance(tool_input, str):
        haystack_parts.append(tool_input.replace("\\", "/"))
    if not any(".chaos-engine" in part.casefold() for part in haystack_parts):
        return ""
    script = _overlay_rule("self_modify.py")
    if not script.is_file():
        return ""
    try:
        mod = _ce_load_module("chaos_engine_self_modify", script, cache=True)
        fn = getattr(mod, "chaosskills_write_guard", None)
        if callable(fn):
            return str(fn(tool_name, tool_input, commands, root=root) or "")
    except Exception:  # noqa: BLE001
        return ""
    return ""
def _generated_bootstrap_path(path: str, root: Path | None = None) -> bool:
    """True for ``installer/bootstrap.py`` only, not the root forwarder or ``bootstrap_parts``."""
    text = path.strip().strip("\"'").replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    if text in _GENERATED_BOOTSTRAP or text.endswith("/installer/bootstrap.py"):
        return True
    if root is None or not text.startswith("/"):
        return False
    try:
        relative = Path(text).resolve().relative_to(Path(root).resolve()).as_posix()
    except (OSError, ValueError):
        return False
    return relative in _GENERATED_BOOTSTRAP
def _command_writes_generated_bootstrap(command: str, root: Path | None = None) -> bool:
    candidates = [command]
    if "<<" in command and ("\n" in command or "\r" in command):
        boundary = _operation_boundary_module()
        if boundary is not None and hasattr(boundary, "strip_non_shell_heredocs"):
            pieces = (
                boundary._command_pieces(command)
                if hasattr(boundary, "_command_pieces")
                else [command]
            ) or [command]
            candidates = [
                boundary.strip_non_shell_heredocs(piece, keep_unquoted_substitutions=True)
                for piece in pieces
            ]
    for sub in list(candidates):
        idx = 0
        while idx < len(sub):
            if sub.startswith("$(", idx):
                depth, start, j = 1, idx + 2, idx + 2
                q = ""
                while j < len(sub) and depth > 0:
                    ch = sub[j]
                    if q:
                        if ch == q and sub[j - 1] != "\\":
                            q = ""
                    elif ch in {"'", '"'}:
                        q = ch
                    elif ch == "(":
                        depth += 1
                    elif ch == ")":
                        depth -= 1
                        if depth == 0:
                            break
                    j += 1
                if depth == 0 and j > start:
                    candidates.append(sub[start:j].strip())
                    idx = j + 1
                    continue
            idx += 1
        for match in re.finditer(r"`([^`]+)`", sub):
            inner = match.group(1).strip()
            if inner:
                candidates.append(inner)
    for candidate in candidates:
        tokens = shell_tokens(candidate)
        for index, token in enumerate(tokens):
            if token in {">", ">>"} and index + 1 < len(tokens):
                if _generated_bootstrap_path(tokens[index + 1], root):
                    return True
            if token.startswith(">>") and _generated_bootstrap_path(token[2:], root):
                return True
            if token.startswith(">") and not token.startswith(">>") and _generated_bootstrap_path(token[1:], root):
                return True
            if token == "tee" and any(_generated_bootstrap_path(item, root) for item in tokens[index + 1 :]):
                return True
            if token in {"cp", "mv", "install"}:
                operands = [item for item in tokens[index + 1 :] if item != "--" and not item.startswith("-")]
                if operands and _generated_bootstrap_path(operands[-1], root):
                    return True
            if token == "sed" and "-i" in tokens[index + 1 : index + 4]:
                if any(_generated_bootstrap_path(item, root) for item in tokens[index + 1 :]):
                    return True
    return False
def _patch_writes_generated_bootstrap(text: str, root: Path | None = None) -> bool:
    for line in text.splitlines():
        if not line.startswith(("+++ ", "--- ", "*** ")):
            continue
        chunk = line.split(None, 1)[-1].split("\t", 1)[0]
        for prefix in ("b/", "a/"):
            if chunk.startswith(prefix):
                chunk = chunk[len(prefix) :]
        if _generated_bootstrap_path(chunk, root):
            return True
    return False
def generated_bundle_edit_reason(
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...] = (),
    root: Path | None = None,
) -> str:
    """Deny a direct edit of the generated bootstrap bundle. Name ``bootstrap_parts``."""
    kind = re.sub(r"[^a-z]", "", tool_name.casefold())
    paths: list[str] = []
    patch = ""
    if isinstance(tool_input, dict):
        for key in _PATH_KEYS:
            value = tool_input.get(key)
            if isinstance(value, str) and value.strip():
                paths.append(value)
        for key in ("patch", "diff", "input"):
            value = tool_input.get(key)
            if isinstance(value, str):
                patch = value
                break
    if kind in _EDIT_TOOL_KINDS and any(_generated_bootstrap_path(path, root) for path in paths):
        return _BUNDLE_EDIT_DENIAL
    if kind in _EDIT_TOOL_KINDS and patch and _patch_writes_generated_bootstrap(patch, root):
        return _BUNDLE_EDIT_DENIAL
    for command in commands:
        if isinstance(command, str) and _command_writes_generated_bootstrap(command, root):
            return _BUNDLE_EDIT_DENIAL
    return ""
_SINK_DENIAL = "IDE or git execution sink write denied"
def ide_git_sink_reason(tool_name: str, tool_input: object, root: Path | None = None) -> str:
    """Deny edit-tool writes to IDE and git execution sinks."""
    kind = re.sub(r"[^a-z]", "", tool_name.casefold())
    if kind not in _EDIT_TOOL_KINDS or not isinstance(tool_input, dict):
        return ""
    proj = (Path(root) if root is not None else Path.cwd()).resolve()
    paths = [str(tool_input.get(key)) for key in _PATH_KEYS if isinstance(tool_input.get(key), str)]
    for key in ("patch", "diff", "input"):
        blob = tool_input.get(key)
        if isinstance(blob, str):
            paths.extend(line.split(None, 1)[-1].split("\t", 1)[0] for line in blob.splitlines() if line.startswith(("+++ ", "--- ")))
            break
    for raw in paths:
        text_path = raw.replace("\\", "/").strip().strip("\"'")
        if text_path.startswith(("a/", "b/")):
            text_path = text_path[2:]
        if not text_path:
            continue
        candidate = Path(text_path)
        resolved = (candidate if candidate.is_absolute() else proj / candidate).resolve()
        try:
            rel = resolved.relative_to(proj).as_posix()
        except ValueError:
            continue
        sink = (
            rel == ".vscode" or rel.startswith(".vscode/")
            or rel.endswith(".code-workspace")
            or rel == ".idea" or rel.startswith(".idea/")
            or rel == ".git" or rel.startswith(".git/")
            or rel == ".grok" or rel.startswith(".grok/")
            or rel.startswith(".github/workflows/")
        )
        if sink:
            return _SINK_DENIAL
    return ""
_RAW_IMMUTABLE_DENIAL = (
    "Overlay raw/ sources are immutable. Write compiled notes or corrections into <overlay>/wiki/ instead."
)
def _existing_raw_vault_target(candidate: str, raw_root: Path, root: Path) -> bool:
    text = str(candidate or "").strip().strip("\"'")
    try:
        if not text or not raw_root.is_dir():
            return False
        raw_resolved = raw_root.resolve()
        p = Path(text).expanduser()
        resolved = (p if p.is_absolute() else (root / p)).resolve()
        resolved.relative_to(raw_resolved)
        return resolved != raw_resolved and resolved.exists()
    except (OSError, ValueError):
        return False
def raw_vault_immutable_reason(
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...] = (),
    root: Path | None = None,
) -> str:
    """Block edits, writes, patches, or destructive shell commands on existing <overlay>/raw/** files (#635)."""
    kind = re.sub(r"[^a-z]", "", tool_name.casefold())
    edit_like = kind in _EDIT_TOOL_KINDS
    if not edit_like and not commands:
        return ""
    if not edit_like and not any("raw" in str(cmd).casefold() for cmd in commands):
        return ""
    if edit_like and isinstance(tool_input, dict):
        has_raw_hint = any(
            isinstance(tool_input.get(k), str) and "raw" in str(tool_input.get(k)).casefold()
            for k in (*_PATH_KEYS, "patch", "diff", "input")
        )
        if not has_raw_hint:
            return ""
    proj = Path(root) if root is not None else Path.cwd()
    uo_path = Path(__file__).resolve().parents[1] / "runtime" / "user_overlay.py"
    if not uo_path.is_file():
        return ""
    rt_dir = str(uo_path.parent.parent)
    if rt_dir not in sys.path:
        sys.path.insert(0, rt_dir)
    try:
        from runtime import user_overlay
        raw_root = user_overlay.project_overlay(proj) / "raw"
    except (OSError, ImportError):
        return ""
    if not raw_root.is_dir():
        return ""
    if isinstance(tool_input, dict) and edit_like:
        for key in _PATH_KEYS:
            value = tool_input.get(key)
            if isinstance(value, str) and _existing_raw_vault_target(value, raw_root, proj):
                return _RAW_IMMUTABLE_DENIAL
        for key in ("patch", "diff", "input"):
            value = tool_input.get(key)
            if isinstance(value, str):
                for line in value.splitlines():
                    if line.startswith(("+++ ", "--- ", "*** ")):
                        chunk = line.split(None, 1)[-1].split("\t", 1)[0].removeprefix("b/").removeprefix("a/")
                        if _existing_raw_vault_target(chunk, raw_root, proj):
                            return _RAW_IMMUTABLE_DENIAL
    for command in commands:
        if not isinstance(command, str):
            continue
        tokens = shell_tokens(command)
        destructive = False
        for i, tok in enumerate(tokens):
            if tok in {"rm", "unlink", "mv", "tee", "truncate", "cp"} or (tok == "sed" and "-i" in tokens[i + 1 : i + 4]):
                destructive = True
            if tok.startswith((">", ">>")):
                target_tok = tok.lstrip(">") or (tokens[i + 1] if i + 1 < len(tokens) else "")
                if _existing_raw_vault_target(target_tok, raw_root, proj):
                    return _RAW_IMMUTABLE_DENIAL
            elif destructive and i > 0 and not tok.startswith("-") and _existing_raw_vault_target(tok, raw_root, proj):
                return _RAW_IMMUTABLE_DENIAL
    return ""
def _admin_merge_policy_block(commands: tuple[str, ...], project: Path) -> str:
    path = Path(__file__).resolve().with_name("guard_policies") / "admin_receipt.py"
    if not path.is_file():
        return (
            "ChaosEngine refused gh pr merge: admin receipt policy missing (fail-closed)."
            if any(re.search(r"m['\"]?e['\"]?r['\"]?g['\"]?e|\beval\b", c, re.I) and "gh" in re.sub(r"['\"\\]", "", c.casefold()) for c in commands)
            else ""
        )
    try:
        mod = _ce_load_module("_ce_guard_policy_admin_receipt", path, cache=True)
    except Exception:
        return "ChaosEngine refused command: admin receipt policy failed to load (fail-closed)."
    return mod.admin_merge_block(commands, project)
def _operation_boundary_block(commands: tuple[str, ...], project: Path) -> str:
    """Force-push, private-remote, relayed-delete, merge-receipt, and secret checks on the real command."""
    for command in commands:
        bundle = generated_bundle_edit_reason("", None, (command,), root=project)
        if bundle:
            return bundle
    merge_block = _admin_merge_policy_block(commands, project)
    if merge_block:
        return merge_block
    script = _overlay_rule("operation_boundary.py")
    if not script.is_file():
        return ""
    module = _ce_load_module("chaos_engine_operation_boundary", script)
    for command in commands:
        hits = module.command_blocks(project, command)
        if hits:
            hit = str(hits[0])
            if hit == "force-push-without-approval":
                return "operation boundary: force-push-without-approval: " + module.force_push_hint(command)
            if hit == "relayed-delete-code":
                return "operation boundary: relayed-delete-code: " + module.relayed_delete_hint(command)
            if hit in {"password-in-command", "secret-in-command"}:
                return (
                    f"operation boundary: {hit}; "
                    "run `tool.py operation-boundary --explain` to inspect redacted matches"
                )
            return "operation boundary: " + hit
    return ""
_OBSERVED_TOOL_EVENTS = frozenset({"PostToolUse", "PostToolUseFailure"})
def _post_tool_boundary(project: Path, commands: tuple[str, ...], event: dict, event_name: str) -> str:
    """Record the tool's real result and scan its stdout/stderr."""
    script = _overlay_rule("operation_boundary.py")
    if not script.is_file():
        return ""
    module = _ce_load_module("chaos_engine_operation_boundary_post", script)
    result = event.get("tool_response") or event.get("toolResponse") or event.get("tool_result")
    secret = module.output_secret_block(result, project)
    if secret:
        return "operation boundary: " + secret
    problem = module.observe_commands(
        project, commands, failed=_tool_result_failed(event_name, result),
    )
    if problem:
        return "operation boundary: " + problem
    return ""
_GIT_VALUE_OPTIONS = frozenset({
    "-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--exec-path",
})
_SHELL_BREAKS = frozenset({";", "&&", "||", "|", "&"})
def _git_push_context(arguments: list[str]) -> tuple[list[str], str | None] | None:
    """Global git options before ``push``, plus a ``--work-tree`` path when present."""
    index = 0
    prefix: list[str] = []
    work_tree: str | None = None
    while index < len(arguments):
        item = arguments[index]
        attached = next(
            (flag for flag in ("--git-dir=", "--work-tree=", "--exec-path=") if item.startswith(flag)),
            "",
        )
        if attached:
            prefix.append(item)
            if attached == "--work-tree=":
                work_tree = item.split("=", 1)[1]
            index += 1
            continue
        if item.startswith("-C") and item != "-C":
            prefix.append(item)
            index += 1
            continue
        if item in _GIT_VALUE_OPTIONS:
            if index + 1 >= len(arguments):
                return None
            value = arguments[index + 1]
            prefix.extend((item, value))
            if item == "--work-tree":
                work_tree = value
            index += 2
            continue
        if item.startswith("-"):
            prefix.append(item)
            index += 1
            continue
        if item == "push":
            return prefix, work_tree
        return None
    return None
def _named_directory(prefix: list[str], flag: str) -> str | None:
    for index, item in enumerate(prefix):
        if item == flag and index + 1 < len(prefix):
            return prefix[index + 1]
        if flag == "-C" and item.startswith("-C") and item != "-C":
            return item[2:]
    return None
def _pushed_repository(
    prefix: list[str], work_tree: str | None, cwd: Path | None = None,
) -> Path:
    """Repository the push acts on. ``-C`` and ``--work-tree`` beat the hook cwd."""
    project = Path(cwd) if cwd is not None else Path.cwd()
    git = _which("git")
    if git is not None:
        try:
            completed = subprocess.run(  # nosec B603 - absolute git from which, fixed argv.
                [git, *prefix, "rev-parse", "--show-toplevel"],
                cwd=project,
                capture_output=True,
                text=True,
                check=False,
            )
            if completed.returncode == 0 and completed.stdout.strip():
                return Path(completed.stdout.strip())
        except OSError:
            pass
    named = work_tree or _named_directory(prefix, "-C")
    return Path(named) if named else project
def _git_text_lines(
    prefix: list[str], args: list[str], cwd: Path | None = None,
) -> list[str] | None:
    git = _which("git")
    if not git:
        return None
    project = Path(cwd) if cwd is not None else Path.cwd()
    try:
        completed = subprocess.run(  # nosec B603 - absolute git from which, fixed argv.
            [git, *prefix, *args],
            cwd=str(project),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    return [line.strip() for line in completed.stdout.splitlines() if line.strip()]
def _push_remote_specs(positionals: list[str]) -> tuple[str, list[str]]:
    if not positionals:
        return "origin", []
    first = positionals[0]
    body = first[1:] if first.startswith("+") else first
    if ":" in body or body == "HEAD" or body.startswith("refs/"):
        return "origin", list(positionals)
    return first, list(positionals[1:])
def _refspec_sides(spec: str) -> tuple[str, str] | None:
    body = spec[1:] if spec.startswith("+") else spec
    if not body or body.startswith(":"):
        return None
    if ":" not in body:
        return body, body
    local, remote = body.split(":", 1)
    if not local:
        return None
    return local, remote
def _dest_branch_name(local: str, remote_side: str, head_name: str) -> str:
    side = remote_side[len("refs/heads/") :] if remote_side.startswith("refs/heads/") else remote_side
    if side in {"", "HEAD"}:
        return head_name if local in {"", "HEAD"} else local
    return side
def _tracking_commit(
    prefix: list[str], remote: str, branch: str, cwd: Path | None = None,
) -> str | None:
    if not branch or branch == "HEAD":
        return None
    for rev in (f"{remote}/{branch}", f"refs/remotes/{remote}/{branch}"):
        if _git_text_lines(
            prefix, ["rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"], cwd,
        ) is not None:
            return rev
    return None
def _published_push_paths(
    prefix: list[str], push_args: list[str], cwd: Path | None = None,
) -> list[str]:
    """Paths the push updates on the remote.
    shortcut: ``--all`` and ``--mirror`` stay on the default refspec, upgrade when those pushes must list every branch.
    """
    remote, specs = _push_remote_specs(_push_positionals(push_args))
    head_lines = _git_text_lines(prefix, ["rev-parse", "--abbrev-ref", "HEAD"], cwd)
    head_name = head_lines[0] if head_lines else "HEAD"
    if not specs:
        specs = ["HEAD"]
    paths: list[str] = []
    seen: set[str] = set()
    for spec in specs:
        sides = _refspec_sides(spec)
        if sides is None:
            continue
        local, remote_side = sides
        src = "HEAD" if local in {"", "HEAD"} else local
        base = _tracking_commit(
            prefix, remote, _dest_branch_name(local, remote_side, head_name), cwd,
        )
        listed: list[str] | None = None
        if base is not None:
            listed = _git_text_lines(prefix, ["diff", "--name-only", f"{base}...{src}"], cwd)
            if listed is None:
                listed = _git_text_lines(prefix, ["diff", "--name-only", base, src], cwd)
        if listed is None:
            listed = _git_text_lines(prefix, ["ls-tree", "-r", "--name-only", src], cwd) or []
        for item in listed:
            normal = item.replace("\\", "/").removeprefix("./")
            if normal and normal not in seen:
                seen.add(normal)
                paths.append(normal)
    return paths
def _overlay_one_push(
    prefix: list[str],
    work_tree: str | None,
    push_args: list[str] | None = None,
    cwd: Path | None = None,
) -> str:
    import hashlib as _hashlib
    project = _pushed_repository(prefix, work_tree, cwd)
    adopter_cfg = project / ".chaos-engine" / "pre-push.json"
    if adopter_cfg.is_file():
        gh_mod = _overlay_module("git_hooks.py")
        if not gh_mod.is_file():
            return "adopter pre-push contract failed: git_hooks.py missing"
        try:
            hook_helper = _ce_load_module("chaos_engine_git_hooks_pre_push", gh_mod)
            adopter_res = hook_helper.evaluate_adopter_pre_push(project)
            if not adopter_res.get("ok", True):
                first = (adopter_res.get("reasons") or ["adopter pre-push check failed"])[0]
                return f"adopter pre-push contract failed: {first}"
        except Exception as error:
            detail = str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__
            return f"adopter pre-push contract failed: {type(error).__name__}: {detail}"
    script = project / "scripts/ci/overlay_pre_push.py"
    if not script.is_file():
        return ""
    digest = _hashlib.sha256(str(script.resolve()).encode("utf-8")).hexdigest()[:12]
    spec_name = f"chaos_engine_overlay_pre_push_{digest}"
    captured = io.StringIO()
    prefixes = (
        "operation_boundary_pkg",
        "ce_boundary_",
        "chaos_engine_operation_boundary",
        "chaos_engine_harness_pr_gate",
        "chaos_engine_overlay_pre_push",
    )
    stashed = {
        key: sys.modules.pop(key)
        for key in list(sys.modules)
        if key == "operation_boundary_pkg"
        or key.startswith(("operation_boundary_pkg.", "operation_boundary_pkg_"))
        or any(key.startswith(item) for item in prefixes[1:])
    }
    try:
        with contextlib.redirect_stdout(captured):
            module = _ce_load_module(spec_name, script)
            failures = list(module.overlay_pre_push_failures(project))
            published = _published_push_paths(prefix, push_args or [], cwd)
            bundle_names = getattr(module, "_GENERATED_BUNDLE", ())
            bundle = [item for item in published if item in bundle_names]
            bundle_check = getattr(module, "_generated_bundle_failures", None)
            if bundle and callable(bundle_check):
                failures.extend(bundle_check(project, bundle))
    except OSError as error:
        import errno as _errno
        if error.errno in {getattr(_errno, "ENOTCONN", 107), getattr(_errno, "ESTALE", 116)} or "transport endpoint is not connected" in str(error).casefold():
            code = _errno.errorcode.get(error.errno, f"errno {error.errno}") if error.errno else type(error).__name__
            return (
                "repository working directory unavailable; restore the original mount or checkout, then retry "
                f"(cwd={str(cwd)!r}, reason={code})"
            )
        detail = str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__
        return "overlay pre-push contract failed: " + type(error).__name__ + ": " + detail
    except Exception as error:
        detail = str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__
        return "overlay pre-push contract failed: " + type(error).__name__ + ": " + detail
    finally:
        for key in list(sys.modules):
            if (
                key == "operation_boundary_pkg"
                or key.startswith(("operation_boundary_pkg.", "operation_boundary_pkg_"))
                or any(key.startswith(item) for item in prefixes[1:])
            ):
                sys.modules.pop(key, None)
        sys.modules.update(stashed)
    if not failures:
        return ""
    return "overlay pre-push contract failed: " + str(failures[0])
def _overlay_push_block(commands: tuple[str, ...], cwd: Path | None = None) -> str:
    base_cwd = Path(cwd) if cwd is not None else Path.cwd()
    for command in commands:
        parsed = shell_tokens(command)
        statements: list[tuple[str, list[str]]] = []
        current: list[str] = []
        sep_before = ""
        for token in parsed:
            if token in _SHELL_BREAKS:
                if current:
                    statements.append((sep_before, current))
                current = []
                sep_before = token
                continue
            current.append(token)
        if current:
            statements.append((sep_before, current))
        if not statements and re.search(r"\bgit\s+push\b", command):
            reason = _overlay_one_push([], None, [], cwd)
            if reason:
                return reason
            continue
        effective_cwd = base_cwd
        for sep, statement in statements:
            if sep not in {"", "&&", ";"}:
                effective_cwd = base_cwd
            cd_target = _safe_cd_target(statement)
            if cd_target is not None:
                expanded = Path(os.path.expanduser(cd_target.strip("\"'")))
                candidate = expanded if expanded.is_absolute() else (effective_cwd / expanded)
                effective_cwd = candidate
                continue
            head_raw = statement[0].strip("\"'").casefold() if statement else ""
            if head_raw in {"cd", "chdir", "pushd", "popd", "set-location"}:
                effective_cwd = base_cwd
                continue
            head, arguments = command_head(statement)
            if head != "git":
                continue
            found = _git_push_context(arguments)
            if found is None:
                continue
            prefix, work_tree = found
            reason = _overlay_one_push(
                prefix, work_tree, arguments[len(prefix) + 1 :], effective_cwd
            )
            if reason:
                return reason
    return ""
def delivery_command(command: str) -> bool:
    parsed = shell_tokens(command)
    if not parsed or any(item in {";", "&&", "||", "|", "&"} for item in parsed):
        return False
    head, arguments = command_head(parsed)
    if head == "git" and _git_push_context(arguments) is not None:
        return True
    if head != "gh" or len(arguments) < 2:
        return False
    return arguments[0] in {"pr", "issue"} and arguments[1] in {
        "create", "edit", "merge", "comment", "review", "ready", "close", "reopen"
    }
def terminal_delivery_command(command: str) -> bool:
    """True only for canonical final delivery-status verification."""
    return "delivery-status" in shell_tokens(command)
def pull_request_open_command(command: str) -> bool:
    """True for opening a pull request, which owes a watch until merge."""
    parsed = shell_tokens(command)
    if not parsed or any(item in {";", "&&", "||", "|", "&"} for item in parsed):
        return False
    head, arguments = command_head(parsed)
    return head == "gh" and arguments[:2] == ["pr", "create"]
def pull_request_merged_command(command: str) -> bool:
    """True for gh pr merge, not for delivery-status."""
    return confirmed_delivery_command(command) and not terminal_delivery_command(command)
def _enables_auto_merge(arguments: list[str]) -> bool:
    """True when ``gh pr merge --auto`` only arms merge and leaves the PR open.
    ``--auto=false`` is an immediate merge. Exit 0 on an arm is not delivery.
    """
    for arg in arguments:
        if arg == "--auto":
            return True
        if arg.startswith("--auto="):
            return arg.split("=", 1)[1].casefold() not in {"false", "0", "no"}
    return False
def confirmed_delivery_command(command: str) -> bool:
    """True for merge delivery that completes a PR without waiting on delivery-status.
    Intermediate pushes, draft PR create/edit, and ``gh pr merge --auto`` stay
    off this path so Learning Session never starts while the pull request is
    open. A successful ``gh pr merge`` without ``--auto`` is confirmed delivery
    even when chaos-engine files were untouched.
    """
    if terminal_delivery_command(command):
        return True
    parsed = shell_tokens(command)
    if not parsed or any(item in {";", "&&", "||", "|", "&"} for item in parsed):
        return False
    head, arguments = command_head(parsed)
    if head != "gh" or len(arguments) < 2:
        return False
    if arguments[0] != "pr" or arguments[1] != "merge":
        return False
    return not _enables_auto_merge(arguments)
_UNREADABLE_MERGE = object()
_MERGE_VALUE_FLAGS = frozenset({
    "--repo", "-R", "--match-head-commit", "--subject", "-t",
    "--body", "-b", "--body-file", "-F", "--author-email", "-A",
})
_MERGE_STRATEGY_FLAGS = frozenset({"--squash", "--merge", "--rebase"})
_MERGE_VALUE_SHORT = frozenset({"R", "b", "t", "F", "A"})
_MERGE_STRATEGY_SHORT = frozenset({"s", "m", "r"})
_PR_URL = _LazyPattern(r"github\.com/([^/]+)/([^/]+)/pull/(\d+)")
_GITHUB_NAME = _LazyPattern(r"^[A-Za-z0-9_.-]+\Z")
def _gh_repo_value(token: str, following: str | None) -> tuple[str | object, int]:
    """Parse a ``-R``/``--repo`` flag before ``merge``.
    Returns (repo, consumed) where consumed is 0, 1, or 2 tokens,
    ``(_UNREADABLE_MERGE, 0)`` for a missing or flag-like value,
    ``(_UNREADABLE_MERGE, 2)`` for an explicitly empty value, and ``(None, 0)``
    when the token is not a repository flag.
    """
    if token in {"-R", "--repo"}:
        if following is None or following.startswith("-"):
            return _UNREADABLE_MERGE, 0
        if following == "":
            return _UNREADABLE_MERGE, 2
        return following, 2
    if token.startswith("--repo="):
        value = token[len("--repo=") :]
        if not value or value.startswith("-"):
            return _UNREADABLE_MERGE, 0
        return value, 1
    if token.startswith("-R") and len(token) > 2:
        value = token[2:]
        if value.startswith("="):
            value = value[1:]
        if not value or value.startswith("-"):
            return _UNREADABLE_MERGE, 0
        return value, 1
    return None, 0
def _gh_pr_merge_tail(
    arguments: list[str] | tuple[str, ...],
) -> tuple[list[str], str | object] | None:
    """Locate ``merge`` after ``pr`` across global and parent flags.
    Returns (["pr", "merge", *tail], repo_before_merge). The second element is
    ``None``, a repo string, or ``_UNREADABLE_MERGE`` when a pre-``merge`` repo
    value is malformed. Returns None when this is not a ``gh ... pr ... merge``.
    """
    tokens = list(arguments)
    index = 0
    pre_repo: str | object = None
    pr_seen = False
    while index < len(tokens):
        token = tokens[index]
        following = tokens[index + 1] if index + 1 < len(tokens) else None
        repo, consumed = _gh_repo_value(token, following)
        if repo is _UNREADABLE_MERGE:
            pre_repo = _UNREADABLE_MERGE
            index += consumed or 1
            continue
        if consumed:
            if pre_repo is not _UNREADABLE_MERGE:
                pre_repo = repo
            index += consumed
            continue
        if token in _GH_VALUE_FLAGS and "=" not in token:
            index += 2
            continue
        if token.startswith("-"):
            index += 1
            continue
        if not pr_seen:
            if token != "pr":
                return None
            pr_seen = True
            index += 1
            continue
        if token != "merge":
            return None
        return ["pr", "merge", *tokens[index + 1 :]], pre_repo
    return None
def _invokes_pr_merge(parsed: list[str]) -> bool:
    current: list[str] = []
    statements = [current]
    for token in parsed:
        if token in {";", "&&", "||", "|", "&"}:
            current = []
            statements.append(current)
            continue
        current.append(token)
    for statement in statements:
        text = " ".join(statement)
        if "_unwrap_shell_statement" in globals():
            text, _opens, _closes = _unwrap_shell_statement(text)
        stmt_tokens = shell_tokens(text) if text else statement
        head, arguments = command_head(stmt_tokens)
        if head == "gh" and _gh_pr_merge_tail(arguments) is not None:
            return True
    return False
def _parse_gh_pr_merge(
    arguments: list[str], initial_repo: str | None = None
) -> tuple[str | object, str | None, bool, bool]:
    """Parse one ``gh pr merge`` argument tail into (target, repo, has_strategy, has_delete_branch).
    ``target`` is the first positional token, ``""`` for the current branch, or
    ``_UNREADABLE_MERGE`` when a value flag or repository value is malformed.
    Value flags always swallow their value token, even when it looks like a
    flag, so a smuggled ``-R`` or strategy flag cannot change the routing or
    the merge-queue exception. ``--admin`` bypasses the merge queue like a
    strategy flag, so it is reported through ``has_strategy`` too; auditable ``--admin``
    receipt and ``--squash``/``--rebase`` denials live in ``guard_policies/admin_receipt.py``. A repo found
    before ``merge`` is passed as ``initial_repo`` and may be overridden by a
    later ``-R``/``--repo`` in the tail, matching ``gh``.
    """
    target: str | object = ""
    repo: str | None = initial_repo
    has_strategy = False
    has_delete_branch = False
    positional = False
    index = 2
    n = len(arguments)
    while index < n:
        arg = arguments[index]
        if arg == "--":
            for rest in arguments[index + 1 :]:
                if not positional:
                    target = rest
                    positional = True
            break
        if arg.startswith("--"):
            key, sep, value = arg.partition("=")
            if key == "--repo":
                if sep:
                    if not value or value.startswith("-"):
                        return _UNREADABLE_MERGE, None, False, False
                    repo = value
                else:
                    if index + 1 >= n:
                        return _UNREADABLE_MERGE, None, False, False
                    repo = arguments[index + 1]
                    if not repo or repo.startswith("-"):
                        return _UNREADABLE_MERGE, None, False, False
                    index += 1
            elif key in _MERGE_STRATEGY_FLAGS or key == "--admin":
                if not sep or value.casefold() != "false":
                    has_strategy = True
            elif key == "--delete-branch":
                has_delete_branch = (value.casefold() not in {"false", "0"}) if sep else True
            elif key in _MERGE_VALUE_FLAGS:
                if not sep:
                    if index + 1 >= n:
                        return _UNREADABLE_MERGE, None, False, False
                    index += 1
            index += 1
            continue
        if arg.startswith("-") and len(arg) > 1:
            body = arg[1:]
            cursor = 0
            while cursor < len(body):
                flag = body[cursor]
                if flag in _MERGE_STRATEGY_SHORT:
                    has_strategy = True
                    cursor += 1
                    continue
                if flag == "d":
                    has_delete_branch = True
                    cursor += 1
                    continue
                if flag in _MERGE_VALUE_SHORT:
                    raw = body[cursor + 1 :]
                    if raw == "":
                        if index + 1 >= n:
                            return _UNREADABLE_MERGE, None, False, False
                        value = arguments[index + 1]
                        index += 1
                        if flag == "R":
                            if not value or value.startswith("-"):
                                return _UNREADABLE_MERGE, None, False, False
                            repo = value
                    elif flag == "R":
                        if raw == "=" or raw.startswith("=-") or raw.startswith("-"):
                            return _UNREADABLE_MERGE, None, False, False
                        value = raw[1:] if raw.startswith("=") else raw
                        if not value or value.startswith("-"):
                            return _UNREADABLE_MERGE, None, False, False
                        repo = value
                    break
                cursor += 1
            index += 1
            continue
        if not positional:
            target = arg
            positional = True
        index += 1
    return target, repo, has_strategy, has_delete_branch
def pull_request_merge_target(command: str) -> str | object | None:
    """PR number or URL for one ``gh pr merge``, including ``--auto``.
    ``None`` means this statement is not a merge. ``""`` means merge the
    pull request for the current branch. ``_UNREADABLE_MERGE`` means a merge
    is present but its target cannot be isolated, so the caller fails closed.
    """
    if "<<" in command and ("\n" in command or "\r" in command) and "_strip_safe_gh_data_heredocs" in globals():
        command = _strip_safe_gh_data_heredocs(command)
    cleaned = _strip_shell_redirections(command) if "_strip_shell_redirections" in globals() else command
    parsed = shell_tokens(cleaned)
    if not parsed:
        return None
    if any(item in {";", "&&", "||", "|", "&"} for item in parsed):
        return _UNREADABLE_MERGE if _invokes_pr_merge(parsed) else None
    if "_unwrap_shell_statement" in globals():
        unwrapped, _opens, _closes = _unwrap_shell_statement(cleaned)
        if unwrapped:
            parsed = shell_tokens(unwrapped)
    head, arguments = command_head(parsed)
    if head != "gh":
        return None
    tail = _gh_pr_merge_tail(arguments)
    if tail is None:
        return None
    normalized, pre_repo = tail
    if pre_repo is _UNREADABLE_MERGE:
        return _UNREADABLE_MERGE
    target, _repo, _has_strategy, _has_delete_branch = _parse_gh_pr_merge(
        normalized, initial_repo=pre_repo if isinstance(pre_repo, str) else None
    )
    return target
def _is_empty_step_cancelled_installer_contract(check: Mapping) -> bool:
    """True when an installer-contract check was cancelled with zero executed steps (#468)."""
    if not _is_installer_contract_check(check):
        return False
    if _check_conclusion(check) != "CANCELLED":
        return False
    steps = check.get("steps")
    step_count = check.get("stepCount")
    has_steps_key = "steps" in check
    has_step_count_key = "stepCount" in check
    if isinstance(steps, list):
        if has_step_count_key and isinstance(step_count, int) and not isinstance(step_count, bool) and step_count > 0:
            return False
        if len(steps) == 0:
            return True
        return all(isinstance(step, Mapping) and not step.get("started_at") and not step.get("completed_at") and not step.get("conclusion") for step in steps)
    if has_steps_key:
        return False
    if isinstance(step_count, int) and not isinstance(step_count, bool):
        return step_count == 0
    return False
def _empty_step_cancel_attempt(check: Mapping) -> int:
    for key in ("emptyStepCancelCount", "runAttempt"):
        value = check.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
            return value
    return 1
def _check_block_reason(check: object) -> str:
    """Empty when the check finished successfully. A short reason otherwise."""
    if not isinstance(check, Mapping):
        return "a check could not be read."
    name = str(check.get("name") or check.get("context") or "a check")
    conclusion = str(check.get("conclusion") or "").strip().upper()
    status = str(check.get("status") or "").strip().upper()
    state = str(check.get("state") or "").strip().upper()
    if state == "SUCCESS" or (status == "SUCCESS" and not conclusion):
        return ""
    if status == "COMPLETED" and conclusion == "SUCCESS":
        return ""
    if (status and status != "COMPLETED") or state in {"PENDING", "EXPECTED"}:
        return name + " has not finished."
    if _is_empty_step_cancelled_installer_contract(check):
        if _empty_step_cancel_attempt(check) <= 1:
            return (
                name
                + " was cancelled with no steps (runner reclaim); pending a rerun "
                + "(rerun once, do not edit product)."
            )
        return name + " had a second empty-step cancel (runner problem, not a failed test)."
    return name + " is not successful."
_OUTSIDE_REQUIRED_CONCLUSIONS = frozenset({"SKIPPED", "NEUTRAL"})
_INSTALLER_CONTRACT_PATHS = (
    "install.py",
    "bootstrap.py",
    "runtime/dependencies.py",
    "install.sh",
    "install.ps1",
)
_INSTALLER_CONTRACT_CELL = _LazyPattern(
    r"^(ubuntu-latest|macos-latest|windows-latest)\s+(fresh|upgrade)\s+\S+",
    re.IGNORECASE,
)
def _check_conclusion(check: Mapping) -> str:
    return str(check.get("conclusion") or check.get("state") or "").strip().upper()
def _repo_relative_path(value: object) -> str:
    """POSIX repo path. Leading ``./`` and backslashes normalize. Anything else is empty."""
    if isinstance(value, Mapping):
        value = value.get("path")
    if not isinstance(value, str):
        return ""
    text = value.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    if not text or text.startswith("/"):
        return ""
    text = posixpath.normpath(text)
    if text in {"", "."} or text.startswith("../"):
        return ""
    return text
def _diff_files_incomplete(snapshot: Mapping) -> bool:
    """True when the file list is known to be truncated or unreadable."""
    if snapshot.get("filesComplete") is False:
        return True
    if "files" in snapshot and not isinstance(snapshot.get("files"), list):
        return True
    return False
def _diff_touches_installer(snapshot: Mapping) -> bool:
    """True when a changed path is an installer-contract input."""
    files = snapshot.get("files")
    if not isinstance(files, list) or not files:
        return False
    return any(_repo_relative_path(item) in _INSTALLER_CONTRACT_PATHS for item in files)
def _is_installer_contract_check(check: Mapping) -> bool:
    workflow = str(check.get("workflowName") or "").strip().casefold()
    if workflow == "installer-contract":
        return True
    name = str(check.get("name") or check.get("context") or "").strip()
    if "installer-contract" in name.casefold():
        return True
    return _INSTALLER_CONTRACT_CELL.match(name) is not None
