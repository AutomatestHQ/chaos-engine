#!/usr/bin/env python3
"""Deterministic architect intake. No LLM and no network.
A vague build or refactor prompt is scored from the prompt alone. A score at
or above BIG_OR_VAGUE marks the session. A later process denies Write, Edit,
and MultiEdit until a ce-plan/v1 plan for that session is approved.
"""
from __future__ import annotations
import hashlib
import importlib.util
import json
import os
import re
import time
from collections.abc import Mapping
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
from pathlib import Path
import sys
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
DIRECTIVE = (
    "Architect intake: Rephrase → Respec → Replan → Confirm. "
    "Load codebase-onboarding, architect, and product-discovery before edits. "
    "This session is intake-required until an approved ce-plan/v1 plan."
)
DENY = (
    "Architect intake: Rephrase → Respec → Replan → Confirm. "
    "Load codebase-onboarding, architect, and product-discovery before edits. "
    "Write is denied until a ce-plan/v1 plan for this session has approval.state approved "
    "(run `tool.py plan new <task>` + `tool.py plan approve <task> --ref <session_id>`, "
    "or have the owner reply with `skip plan` / `--fast-track`)."
)
BIG_OR_VAGUE = 5
_BYPASS = ("skip plan", "just patch", "--fast-track")
_BROAD_VERB = _LazyPattern(
    r"\b(?:design|architect|build|rewrite|migrate|overhaul|integrate|"
    r"redesign|refactor|improve|optimize)(?:s|d|es|ed|ing)?\b",
    re.IGNORECASE,
)
_NARROW = _LazyPattern(
    r"\bfix typo\b|\btypo\b|\brename\b|\bbump version\b", re.IGNORECASE
)
_DOMAIN = _LazyPattern(
    r"\b(?:auth|billing|database|schema|api|security|cli|installer|ci|multi-host|os)\b",
    re.IGNORECASE,
)
_FILE_PATH = _LazyPattern(
    r"[\w./-]+\.(?:py|pyi|md|json|jsonc|toml|ya?ml|txt|cfg|ini|conf|rst|sh|bash|"
    r"zsh|js|jsx|ts|tsx|mjs|cjs|go|rs|java|kt|rb|php|c|h|cc|cpp|hpp|cs|swift|"
    r"html?|css|scss|sql|bat|ps1|vue|svelte|lock|env)\b",
    re.IGNORECASE,
)
_PATH_LINE = _LazyPattern(r"\b[\w./-]+:\d+\b")
_SYMBOL = _LazyPattern(
    r"`[^`]+`|\b\w+\(\)|\b\w*[a-z]\w*_[a-z0-9]+\b|\b[a-z]+[A-Z][A-Za-z0-9]*\b"
)
_MEASURABLE = _LazyPattern(
    r"\b(?:test|tests|pytest|unittest|spec|acceptance|returncode|exit\s*code|"
    r"exits?|pass(?:es|ed|ing)?|fail(?:s|ed|ing)?|green|deliverable|"
    r"definition of done|done when)\b"
    r"|\b\d+(?:\.\d+)?\s*(?:ms|milliseconds?|s|secs?|seconds?|minutes?|mins?|"
    r"hours?|%|percent|x|kb|mb|gb|tb|rps|qps|fps|req/s|requests?)\b",
    re.IGNORECASE,
)
_SPEC_REF = _LazyPattern(
    r"\b(?:issue|spec|specification|adr|rfc)\s*#?\s*\d+"
    r"|\b(?:issue|spec|specification|adr|rfc)\b[^.\n]{0,40}\b(?:approved|reference|ref)\b"
    r"|\bapproved\s+(?:spec|specification|issue|adr|rfc|plan)\b"
    r"|#\d+\b",
    re.IGNORECASE,
)
_GOAL = _LazyPattern(
    r"\b(?:goal|so that|to make|deliverable|acceptance|definition of done|done when)\b",
    re.IGNORECASE,
)
_BROAD_NOUNS = frozenset(
    {
        "system",
        "systems",
        "service",
        "services",
        "module",
        "modules",
        "component",
        "components",
        "pipeline",
        "pipelines",
        "platform",
        "platforms",
        "application",
        "applications",
        "app",
        "apps",
        "feature",
        "features",
        "support",
        "adapter",
        "adapters",
        "layer",
        "layers",
        "backend",
        "frontend",
        "architecture",
        "performance",
        "codebase",
        "framework",
        "integration",
        "integrations",
        "workflow",
        "workflows",
        "process",
        "processes",
        "tool",
        "tools",
        "tooling",
        "infrastructure",
        "interface",
        "interfaces",
        "engine",
        "library",
        "libraries",
        "program",
        "software",
        "product",
        "project",
    }
)
_WRITE = frozenset({"write", "edit", "multiedit"})
_ESCALATION_MUTATION_TOOLS = frozenset(
    {
        "write",
        "edit",
        "multiedit",
        "applypatch",
        "patch",
        "writefile",
        "writetofile",
        "editfile",
        "createfile",
        "replace",
        "strreplace",
        "searchreplace",
        "notebookedit",
        "replacefilecontent",
        "multireplacefilecontent",
        "replacestringinfile",
        "multireplacestringinfile",
        "delete",
        "remove",
        "move",
        "copy",
    }
)
_ESCALATION_READ_ONLY_TOOLS = frozenset(
    {
        "read",
        "readfile",
        "view",
        "viewfile",
        "viewfileoutline",
        "viewcodeitem",
        "grep",
        "grepsearch",
        "glob",
        "findbyname",
        "listdir",
        "ls",
        "websearch",
        "webfetch",
        "skill",
    }
)
_ESCALATION_SHELL_TOOLS = frozenset(
    {
        "bash",
        "shell",
        "powershell",
        "exec",
        "execcommand",
        "runcommand",
        "runterminalcommand",
        "executecommand",
        "terminal",
    }
)
_ESCALATION_SUBAGENT_TOOLS = frozenset(
    {
        "task",
        "agent",
        "spawnagent",
        "spawnsubagent",
        "invokesubagent",
        "collaborationspawnagent",
    }
)
_PY_LAUNCHER = r"(?:(?:py(?:\.exe)?(?:\s+(?:-3|-u|-B))*|python(?:3(?:\.\d+)?)?(?:\.exe)?(?:\s+(?:-u|-B))*)\s+)?"
_RECEIPT_PY = rf"(?:{re.escape(sys.executable)}(?:\s+(?:-u|-B))*\s+|{_PY_LAUNCHER})"
_ACTIVE_TOOL_PATHS = [str(Path(__file__).resolve().parents[1] / "tool.py")]
_CE_RT_PARENTS = Path(__file__).resolve().parents
if len(_CE_RT_PARENTS) >= 4 and _CE_RT_PARENTS[2].name == "payload":
    _ACTIVE_TOOL_PATHS.append(str(_CE_RT_PARENTS[3] / "current" / "tool.py"))
_ACTIVE_TOOL_PAT = "|".join(r"[/\\]".join(re.escape(seg) for seg in re.split(r"[/\\]+", p)) for p in dict.fromkeys(_ACTIVE_TOOL_PATHS))
_TOOL_SCRIPT = rf"(?:(?:\.[/\\])?(?:\.chaos-engine|harness)[/\\](?:tool\.py|runtime[/\\]architect_escalation\.py)|{_ACTIVE_TOOL_PAT})\s+"
_ARCHITECT_ALLOWED_CMD = _LazyPattern(
    rf"^{_PY_LAUNCHER}"
    rf"{_TOOL_SCRIPT}"
    r"(?:brain|retrieve|memory|plan|entry|env-memory|doctor|ce-version|reflection\s+(?:receipt|trigger|non-attempt|research-preflight|status))\b",
    re.IGNORECASE,
)
_ARCHITECT_UPGRADE_CMD = _LazyPattern(
    rf"^{_PY_LAUNCHER}(?:\.[/\\])?(?:\.chaos-engine|harness)[/\\]tool\.py\s+upgrade\b",
    re.IGNORECASE,
)
_ARCHITECT_REPLAN_CMD = _LazyPattern(
    rf"^{_PY_LAUNCHER}"
    rf"{_TOOL_SCRIPT}architect\s+replan\b",
    re.IGNORECASE,
)
_SHELL_COMPOSITION = _LazyPattern(
    r"&&|\|\||[;&|]|\r|\n|\$\(|`|<\(|>\(|<|\$\{|\$env:|@\(|%[^%\s]+%|\x00",
    re.IGNORECASE,
)
_REFLECTION_RECEIPT = _LazyPattern(
    r"^(?:(?:cd(?:\s+/d)?|chdir|Set-Location(?:\s+-Path)?)\s+(?:\"[^\"\r\n;&|`$()<>]+\"|[^\s;&|<>`$()]+)\s*(?:&&|;)\s*)?"
    rf"{_RECEIPT_PY}(?:hooks[/\\]reflection\.py|(?!.*\.\.[/\\])(?:[^\s;&|<>\"']*[/\\])?(?:\.chaos-engine|harness)[/\\](?:hooks[/\\]reflection\.py|tool\.py\s+reflection))\s+(?:receipt|research-preflight)(?:\s+[^;&|`$()\r\n<>]*)?$",
    re.IGNORECASE,
)
_READ_ONLY_DIAGNOSTIC_CMD = _LazyPattern(
    r"^\s*(?:git\s+(?:status|diff|log|show|branch|rev-parse|ls-files)\b|(?:ls|pwd|rg|grep|ag|cat|head|tail|wc|which|echo|find|Get-ChildItem|Select-String|Get-Content)\b)",
    re.IGNORECASE,
)
_UNSAFE_SHELL_META = _LazyPattern(
    r"\r|\n|\x00|\$\(|`|\$'|<\(|>\(|[<>]|\$\{|\$env:|@\(|%[^%\s]+%|(?<!&)&(?!&)|&&&",
    re.IGNORECASE,
)
_SAFE_TEARDOWN_CMD = _LazyPattern(
    r"^\s*(?:(?:kill|pkill|killall|taskkill|Stop-Process)\b"
    r"|systemctl\s+--user\s+(?:stop|status|is-active)\b"
    r"|tmux\s+(?:kill-session|kill-window|ls|list-sessions)\b"
    r"|(?:pgrep|ps|ss|lsof|free|df|uname|date|stat|true)\b)",
    re.IGNORECASE,
)
_GIT_BRANCH_RO = frozenset({"-l", "--list", "-a", "--all", "-r", "--remotes", "-v", "-vv", "--verbose", "--show-current", "--merged", "--no-merged", "--contains", "--no-contains", "--no-color", "--color", "--abbrev", "--no-abbrev"})
_SAFE_ADB_RAW_CMD = _LazyPattern(
    r"^\s*adb\s+(?:devices|disconnect(?:\s+[A-Za-z0-9._:-]+)?|emu\s+kill|shell\s+(?:am\s+force-stop\s+[A-Za-z0-9._-]+|wm\s+(?:size|density)\s+reset))\s*$",
    re.IGNORECASE,
)
_SHELL_MUTATION_MARKER = _LazyPattern(
    r"(?:>>?|\b(?:rm|mv|cp|tee|touch|mkdir|chmod|chown|sed\s+-i|git\s+(?:add|commit|push|merge|rebase|reset|checkout|switch|clean)|apply_patch)\b|\bgit\s+branch\b.*\s(?:-[dDfMm]|--(?:delete|force|move|copy|set-upstream|unset-upstream))\b|\s--(?:output|pre)(?:=|\s)|\s-(?:delete|exec|execdir|ok|okdir|fprint0?|fprintf|fls)\b)",
    re.IGNORECASE,
)
_SUBAGENT_READONLY_ROLE = _LazyPattern(
    r"\b(?:reviewer|adversarial review|research|researcher|explore|explorer|architect)\b",
    re.IGNORECASE,
)
_SUBAGENT_WRITER_HINT = _LazyPattern(
    r"(?<![A-Za-z0-9_-])(?:worker|implementer|coder|fixer|implement|fix|edit|write|patch|modify|refactor|create)(?![A-Za-z0-9_-])",
    re.IGNORECASE,
)
ESCALATION_DENY = (
    "Architect escalation active (two-strike-hotfix): code edits and blind writer/fixer dispatches are blocked. "
    "Step back into Architect mode (Graphify/MemPalace/Memory + RCA) and run "
    '`python3 .chaos-engine/tool.py architect replan --rca "<root cause>"` before resuming edits.'
)
ESCALATION_SUBAGENT_DENY = (
    "architect-escalation-required: Two-strike Architect escalation is active. "
    "Stop patching and return `architect-escalation-required` status to the orchestrator "
    "with the 2 failed attempt summaries if root cause crosses file scope, or run "
    '`python3 .chaos-engine/tool.py architect replan --rca "<root cause>"`.'
)
def _has_broad_noun(text: str) -> bool:
    return any(
        token.casefold() in _BROAD_NOUNS
        for token in re.findall(r"[A-Za-z][A-Za-z0-9-]*", text)
    )
def score(prompt: str) -> int:
    """Pure weighted score for a prompt. No LLM, no network, no state."""
    text = str(prompt or "")
    folded = text.casefold()
    has_path = _FILE_PATH.search(text) is not None
    total = 0
    if _BROAD_VERB.search(text) and not has_path:
        total += 3
    if _MEASURABLE.search(text) is None:
        total += 2
    if _DOMAIN.search(text):
        total += 2
    if (
        len(re.findall(r"\S+", text)) < 25
        and _has_broad_noun(text)
        and not has_path
        and _SYMBOL.search(text) is None
    ):
        total += 2
    if _PATH_LINE.search(text) or _NARROW.search(text):
        total -= 3
    if any(token in folded for token in _BYPASS) or _SPEC_REF.search(text):
        total -= 4
    return total
def intake_required(prompt: str) -> bool:
    """True when the score is big or vague and no bypass phrase overrides it."""
    text = str(prompt or "")
    if any(token in text.casefold() for token in _BYPASS):
        return False
    return score(text) >= BIG_OR_VAGUE
def classify_tier(prompt: str) -> str:
    """Classify a prompt as TRIVIAL, SCOPED, or BIG_OR_VAGUE."""
    text = str(prompt or "")
    folded = text.casefold()
    if any(token in folded for token in _BYPASS) or _SPEC_REF.search(text):
        return "TRIVIAL"
    if intake_required(text):
        return "BIG_OR_VAGUE"
    if tier1(text):
        return "SCOPED"
    return "TRIVIAL"
def tier1(prompt: str) -> bool:
    """True for a scoped prompt naming 2-5 files and a concrete goal."""
    text = str(prompt or "")
    paths = {match.group(0).casefold() for match in _FILE_PATH.finditer(text)}
    if not 2 <= len(paths) <= 5:
        return False
    return bool(_MEASURABLE.search(text) or _GOAL.search(text) or _NARROW.search(text))
def _safe(session_id: str) -> str:
    cleaned = "".join(char for char in str(session_id) if char.isalnum() or char in "-_")
    if not cleaned:
        return "session"
    if len(cleaned) > 80:
        digest = hashlib.sha256(str(session_id).encode("utf-8")).hexdigest()[:16]
        return f"{cleaned[:63]}_{digest}"
    return cleaned
def marker_path(project: Path, session_id: str) -> Path:
    return Path(project) / ".chaos-engine-state" / "architect-intake" / _safe(session_id)
def tier1_path(project: Path, session_id: str) -> Path:
    return (
        Path(project)
        / ".chaos-engine-state"
        / "architect-intake"
        / f"{_safe(session_id)}.tier1"
    )
def log_tier1(project: Path, session_id: str) -> None:
    """Append one tier1 line for the session, at most once."""
    if not str(session_id or "").strip():
        return
    path = tier1_path(project, session_id)
    if path.is_file():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"tier1 {session_id}\n", encoding="utf-8")
def mark(project: Path, session_id: str) -> None:
    if not str(session_id or "").strip():
        return
    path = marker_path(project, session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("required\n", encoding="utf-8")
def marked(project: Path, session_id: str) -> bool:
    if not str(session_id or "").strip():
        return False
    return marker_path(project, session_id).is_file()
def _plan_model():
    path = Path(__file__).resolve().parent / "plan_model.py"
    import importlib.util
    module = _ce_load_module("_ce_architect_plan_model", path)
    return module
def _session_plan_slug(model, session_id: str) -> str:
    clean_sid = model.unwrap_session_id(session_id)
    if not clean_sid:
        return ""
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "-", f"session-{clean_sid[:12]}")[:96].strip(".-")
    return cleaned if model.task_ledger.NAME_RE.match(cleaned) else ""
def _session_matching_targets(model, session_id: str, project: Path | None = None) -> tuple[str, str, str, set[str], list[Path]]:
    raw_sid = str(session_id or "").strip()
    clean_sid = model.unwrap_session_id(raw_sid)
    expected_slug = _session_plan_slug(model, clean_sid or raw_sid)
    expected_sid = clean_sid or raw_sid
    active = model.read_active_session(root=project, session_id=expected_sid)
    active_sid = model.unwrap_session_id(str((active or {}).get("sessionId") or "").strip()) if isinstance(active, dict) else ""
    bound_task = str((active or {}).get("task") or "").strip() if isinstance(active, dict) and active_sid == expected_sid else ""
    valid_tasks = {t for t in (raw_sid, clean_sid, expected_slug, bound_task) if t}
    dirs: list[Path] = []
    seen: set[Path] = set()
    for candidate in (*model._candidate_tasks_dirs(root=project), model.task_ledger.tasks_root()):
        try:
            resolved = Path(candidate).resolve()
        except OSError:
            continue
        if resolved not in seen and Path(candidate).is_dir():
            seen.add(resolved)
            dirs.append(Path(candidate))
    return raw_sid, clean_sid, expected_slug, valid_tasks, dirs
def approved_for_session(session_id: str, project: Path | None = None) -> bool:
    """True when a stored ce-plan/v1 plan for this session is approved at its revision."""
    if not str(session_id or "").strip():
        return False
    model = _plan_model()
    raw_sid, clean_sid, _slug, valid_tasks, dirs = _session_matching_targets(model, session_id, project=project)
    valid_refs = {r for r in (raw_sid, clean_sid) if r}
    for root in dirs:
        for path in sorted(root.glob("*.plan.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                plan = model.normalize(payload)
            except (OSError, UnicodeError, json.JSONDecodeError, model.PlanError, TypeError, ValueError):
                continue
            approval = plan.get("approval") or {}
            ref_val = str(approval.get("ref") or "").strip()
            task_val = str(plan.get("task") or "").strip()
            if ref_val not in valid_refs and task_val not in valid_tasks:
                continue
            steps = [s for s in (plan.get("steps") or []) if isinstance(s, dict)]
            if steps and all(str(s.get("intent") or "") in {"autoseeded", "prompt-autoseed"} for s in steps):
                continue
            if approval.get("state") == "approved" and not model.blocks(plan):
                return True
    return False
def intake_mismatch_detail(session_id: str, project: Path | None = None) -> str:
    """Return diagnostic suffix when stored plans exist but none satisfies this session's intake marker."""
    if not str(session_id or "").strip():
        return ""
    try:
        model = _plan_model()
        raw_sid, clean_sid, expected_slug, _valid_tasks, _dirs = _session_matching_targets(model, session_id, project=project)
    except Exception:
        return ""
    scoped_dirs = [model._active_tasks_dir(root=project)]
    plan_files = [p for d in scoped_dirs if d.is_dir() for p in sorted(d.glob("*.plan.json"))]
    if not plan_files:
        return ""
    sid_label = clean_sid or raw_sid
    active = model.read_active_session(root=project, session_id=sid_label)
    active_sid = model.unwrap_session_id(str((active or {}).get("sessionId") or "").strip()) if isinstance(active, dict) else ""
    bound_task = str((active or {}).get("task") or "").strip() if isinstance(active, dict) and active_sid == sid_label else ""
    target_hint = bound_task or expected_slug or sid_label
    return (
        f" (session={sid_label}, expected task={expected_slug or sid_label}, "
        f"bound={bound_task or 'none'}; approve `{target_hint}` with zero open blocks)"
    )
def escalation_path(project: Path, session_id: str) -> Path:
    return (
        Path(project)
        / ".chaos-engine-state"
        / "architect-intake"
        / f"{_safe(session_id)}.escalation.json"
    )
def _atomic_write_json(path: Path, payload: dict) -> None:
    from runtime import atomic_io
    atomic_io.atomic_write_json(path, payload)
def mark_escalation(
    project: Path,
    session_id: str,
    *,
    reason: str = "two-strike-hotfix",
    failures: list[dict] | None = None,
) -> dict | None:
    if not str(session_id or "").strip():
        return None
    payload = {
        "schemaVersion": 1,
        "sessionId": str(session_id),
        "reason": str(reason or "two-strike-hotfix"),
        "failures": list(failures or []),
        "active": True,
        "markedAt": time.time(),
    }
    _atomic_write_json(escalation_path(project, session_id), payload)
    return payload
def clear_escalation(project: Path, session_id: str) -> None:
    if not str(session_id or "").strip():
        return
    path = escalation_path(project, session_id)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return
def escalation_state(project: Path, session_id: str) -> dict | None:
    if not str(session_id or "").strip():
        return None
    path = escalation_path(project, session_id)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or not payload.get("active", True):
        return None
    return payload
_UNSAFE_QUOTED_ENV_RE = _LazyPattern(r"%[^%\s]+%|\$env:", re.IGNORECASE)
def _strip_quoted_literals(text: str, *, strip_safe_double: bool) -> str | None:
    """Single strict lexer: no backslash escaping of quotes; rejects unclosed quotes and unsafe bodies."""
    out: list[str] = []
    idx = 0
    n = len(text)
    while idx < n:
        ch = text[idx]
        if ch == "\\" and idx + 1 < n and text[idx + 1] in {"'", '"'}:
            return None
        if ch == "'":
            end = idx + 1
            while end < n and text[end] != "'":
                end += 1
            if end >= n:
                return None
            body = text[idx + 1 : end]
            if any(bad in body for bad in ("\\", "<", "\r", "\n", "\x00")) or _UNSAFE_QUOTED_ENV_RE.search(body):
                return None
            out.append(" ")
            idx = end + 1
            continue
        if ch == '"':
            end = idx + 1
            while end < n and text[end] != '"':
                end += 1
            if end >= n:
                return None
            body = text[idx + 1 : end]
            if strip_safe_double:
                if _has_unescaped_dquote_expansion(body):
                    return None
                out.append(" ")
            else:
                out.append(text[idx : end + 1])
            idx = end + 1
            continue
        out.append(ch)
        idx += 1
    return "".join(out)
def _single_quoted_stripped(text: str) -> str:
    res = _strip_quoted_literals(text, strip_safe_double=False)
    return text if res is None else res
def _has_unescaped_dquote_expansion(body: str) -> bool:
    if any(ch in body for ch in ("\\", "<", "'", "`", "\r", "\n", "\x00")):
        return True
    if any(tok in body for tok in ("$(", "${", "@(")):
        return True
    return _UNSAFE_QUOTED_ENV_RE.search(body) is not None
def _strip_safe_double_quotes(text: str) -> str | None:
    """Strip single-quoted and strictly validated double-quoted literals."""
    return _strip_quoted_literals(text, strip_safe_double=True)
def _upgrade_owner_approved(project: Path, session_id: str) -> bool:
    sid = str(session_id or "").strip()
    if not sid:
        return False
    base = Path(project)
    state_dir = base / ".chaos-engine-state"
    intake_dir = state_dir / "architect-intake"
    marker = intake_dir / f"{_safe(sid)}.upgrade-approved"
    if any(p.is_symlink() for p in (state_dir, intake_dir, marker)) or not marker.is_file():
        return False
    import math as _math
    import stat as _stat
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(str(marker), flags)
        try:
            st = os.fstat(fd)
            if not _stat.S_ISREG(st.st_mode):
                return False
            if os.name != "nt":
                if st.st_mode & 0o022:
                    return False
                if hasattr(os, "getuid") and st.st_uid != os.getuid():
                    return False
            raw = os.read(fd, 8193)
        finally:
            os.close(fd)
    except OSError:
        return False
    if not raw or len(raw) > 8192:
        return False
    def _reject_const(tok: str):
        raise ValueError(tok)
    try:
        doc = json.loads(raw.decode("utf-8"), parse_constant=_reject_const)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return False
    if not isinstance(doc, dict):
        return False
    exp = doc.get("expires_at")
    if type(exp) not in (int, float) or not _math.isfinite(exp) or exp <= time.time():
        return False
    return (
        doc.get("approved_by") == "owner"
        and doc.get("session_id") == sid
        and doc.get("action") == "upgrade"
    )
def _split_shell_segs(text: str) -> list[str] | None:
    out, buf, q, i, n = [], [], "", 0, len(text)
    while i < n:
        ch = text[i]
        if q:
            buf.append(ch)
            if ch == q:
                q = ""
            i += 1
            continue
        if ch in ("'", '"'):
            q = ch
            buf.append(ch)
            i += 1
            continue
        if text[i : i + 2] in ("&&", "||"):
            out.append("".join(buf).strip()); buf = []; i += 2; continue
        if ch in (";", "|"):
            out.append("".join(buf).strip()); buf = []; i += 1; continue
        buf.append(ch); i += 1
    if q:
        return None
    out.append("".join(buf).strip())
    return [s for s in out if s]
def _architect_diagnostic_command(command: str, *, allow_upgrade: bool = False) -> bool:
    import shlex
    text = str(command or "").strip()
    if not text:
        return True
    if any(ch in text for ch in ("\r", "\n", "\x00")) or "$'" in text:
        return False
    visible = _strip_safe_double_quotes(text)
    if visible is None or _SHELL_MUTATION_MARKER.search(visible) or _UNSAFE_SHELL_META.search(visible):
        return False
    if _REFLECTION_RECEIPT.match(visible):
        return True
    raw_segs = _split_shell_segs(text)
    if not raw_segs:
        return False
    for raw in raw_segs:
        vis = _strip_safe_double_quotes(raw)
        if vis is None or _SHELL_MUTATION_MARKER.search(vis) or _UNSAFE_SHELL_META.search(vis):
            return False
        if _ARCHITECT_ALLOWED_CMD.match(vis) or _ARCHITECT_REPLAN_CMD.match(vis) or (allow_upgrade and _ARCHITECT_UPGRADE_CMD.match(vis)) or _REFLECTION_RECEIPT.match(vis):
            continue
        if vis.lstrip().casefold().startswith("adb"):
            if _SAFE_ADB_RAW_CMD.match(raw) is None:
                return False
            continue
        try:
            toks = shlex.split(raw, posix=True)
        except ValueError:
            return False
        if not toks:
            return False
        if toks == [":"]:
            continue
        head = toks[0].casefold()
        joined = " ".join(toks)
        if _SHELL_MUTATION_MARKER.search(joined):
            return False
        if head in {"cd", "chdir", "set-location"}:
            if len(toks) > 3:
                return False
            continue
        if head == "git" and len(toks) > 1:
            sub = toks[1].casefold()
            if any(t == "--output" or t.startswith("--output=") for t in toks[2:]):
                return False
            if sub == "branch" and not all(t in _GIT_BRANCH_RO or t.startswith(("--format=", "--sort=", "--color=", "--abbrev=")) for t in toks[2:]):
                return False
        if head == "find" and any(t.startswith(("-delete", "-exec", "-ok", "-fprint", "-fls")) for t in toks[1:]):
            return False
        if head == "rg" and any(t == "--pre" or t.startswith("--pre=") for t in toks[1:]):
            return False
        if not (_READ_ONLY_DIAGNOSTIC_CMD.match(joined) or _SAFE_TEARDOWN_CMD.match(joined)):
            return False
    return True
_SUBAGENT_NEGATED_EDIT = _LazyPattern(
    r"\b(?:do not|don't|does not|never)\s+"
    r"(?:implement|edit|fix|change|write|update|add|modify|refactor|create)\b",
    re.IGNORECASE,
)
_PROMPT_AST_MOD: object | None = None
def _prompt_ast():
    global _PROMPT_AST_MOD
    if _PROMPT_AST_MOD is not None:
        return _PROMPT_AST_MOD
    helper = Path(__file__).resolve().parents[1] / "hooks" / "_prompt_and_ast.py"
    module = _ce_load_module("ce_prompt_and_ast", helper, cache=True)
    _PROMPT_AST_MOD = module
    return module
_SUBAGENT_SKIP_META_KEYS = frozenset({
    "subagent_type", "subagentType", "agent_type", "agentType",
    "TypeName", "typeName", "Role", "role", "title", "explanation",
})
def _collect_prompt_strings(value: object, *, skip_meta: bool = False) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, Mapping):
        out: list[str] = []
        skip = set(_SUBAGENT_SKIP_META_KEYS) if skip_meta else set()
        if skip_meta and any(
            isinstance(value.get(k), str) and str(value.get(k)).strip()
            for k in ("prompt", "Prompt", "task", "instructions", "message", "query")
        ):
            skip.add("description")
        for key, item in value.items():
            if skip_meta and str(key) in skip:
                continue
            out.extend(_collect_prompt_strings(item, skip_meta=skip_meta))
        return out
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            out.extend(_collect_prompt_strings(item, skip_meta=skip_meta))
        return out
    return [str(value)] if value is not None else []
def _is_writer_subagent_dispatch(tool_input: object, commands: tuple[str, ...]) -> bool:
    blob_parts = [item for item in commands if isinstance(item, str)]
    prompt_parts = [item for item in commands if isinstance(item, str)]
    role = ""
    if isinstance(tool_input, Mapping):
        for key in ("subagent_type", "subagentType", "agent_type", "agentType"):
            val = tool_input.get(key)
            if isinstance(val, str) and val.strip():
                role = val.strip()
                break
        blob_parts.extend(_collect_prompt_strings(tool_input, skip_meta=False))
        prompt_parts.extend(_collect_prompt_strings(tool_input, skip_meta=True))
    elif tool_input is not None:
        text = str(tool_input)
        blob_parts.append(text)
        prompt_parts.append(text)
    blob = "\n".join(blob_parts)
    prompt_blob = "\n".join(prompt_parts)
    no_examples = _prompt_ast().strip_quoted_cli_examples(prompt_blob)
    cleaned = _SUBAGENT_NEGATED_EDIT.sub(" ", no_examples)
    if _SUBAGENT_READONLY_ROLE.search(role) and not _SUBAGENT_WRITER_HINT.search(cleaned):
        return False
    if _SUBAGENT_READONLY_ROLE.search(blob) and not _SUBAGENT_WRITER_HINT.search(cleaned):
        return False
    return True
def _escalation_block_reason(
    kind: str,
    *,
    is_subagent: bool = False,
    tool_input: object = None,
    commands: tuple[str, ...] = (),
    allow_upgrade: bool = False,
) -> str:
    if not kind or kind in _ESCALATION_READ_ONLY_TOOLS:
        return ""
    denial = ESCALATION_SUBAGENT_DENY if is_subagent else ESCALATION_DENY
    if kind in _ESCALATION_MUTATION_TOOLS:
        return denial
    if kind in _ESCALATION_SUBAGENT_TOOLS or "subagent" in kind:
        if _is_writer_subagent_dispatch(tool_input, commands):
            return denial
        return ""
    if kind in _ESCALATION_SHELL_TOOLS:
        cmds = [str(c).strip() for c in commands if str(c).strip()]
        if not cmds and isinstance(tool_input, Mapping):
            for key in ("command", "cmd", "CommandLine"):
                val = tool_input.get(key)
                if isinstance(val, str) and val.strip():
                    cmds.append(val.strip())
        if cmds and all(_architect_diagnostic_command(cmd, allow_upgrade=allow_upgrade) for cmd in cmds):
            return ""
        return denial
    return ""
def write_block(
    tool_name: str,
    project: Path,
    session_id: str,
    *,
    is_subagent: bool = False,
    tool_input: object = None,
    commands: tuple[str, ...] = (),
) -> str:
    kind = re.sub(r"[^a-z]", "", str(tool_name or "").casefold())
    if escalation_state(project, session_id) is not None:
        blocked = _escalation_block_reason(
            kind,
            is_subagent=is_subagent,
            tool_input=tool_input,
            commands=commands,
            allow_upgrade=_upgrade_owner_approved(project, session_id),
        )
        if blocked:
            up_path = Path(__file__).resolve().parent / "user_paths.py"
            if up_path.is_file():
                import importlib.util as _ilu
                mod = _ce_load_module("_ce_arch_intake_user_paths", up_path)
                return mod.rewrite_cli_paths(blocked, project=project)
            return blocked
    if kind not in _WRITE:
        return ""
    if not marked(project, session_id):
        return ""
    if approved_for_session(session_id, project=project):
        return ""
    return DENY + intake_mismatch_detail(session_id, project=project)
