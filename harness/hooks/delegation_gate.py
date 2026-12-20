#!/usr/bin/env python3
"""Delegation ladder receipt and the PreToolUse writer gate.

The ladder text lives in the router. This module refuses a writer dispatch
that does not match a receipt for that rule.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import json
import math
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path, PurePosixPath

def _ce_loader_mod():
    try:
        from hooks import _part_loader
        return _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        try:
            from hooks import _part_loader
            return _part_loader
        except ImportError:
            _h = str(Path(__file__).resolve().parent)
            if _h not in sys.path:
                sys.path.insert(0, _h)
            import _part_loader
            return _part_loader


def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    return _ce_loader_mod().load_module(module_name, path, cache=cache, check_mtime=check_mtime)

_ATOMIC_IO_MOD: object | None = None

def _get_atomic_io():
    global _ATOMIC_IO_MOD
    if _ATOMIC_IO_MOD is not None:
        return _ATOMIC_IO_MOD
    helper = Path(__file__).resolve().parents[1] / "runtime" / "atomic_io.py"
    module = _ce_load_module("ce_atomic_io", helper)
    _ATOMIC_IO_MOD = module
    return module

def _atomic_write_text(path: Path, text: str, *, fsync: bool = True) -> None:
    _get_atomic_io().atomic_write_text(path, text, fsync=fsync)


_DG_RUNTIME_MODS: dict[str, object] = {}
def _load_dg_runtime(name: str, filename: str):
    if (cached := _DG_RUNTIME_MODS.get(name)) is not None:
        return cached
    parents = Path(__file__).resolve().parents
    for idx in (1, 2):
        if idx < len(parents) and (cand := parents[idx] / "runtime" / filename).is_file():
            mod = _ce_load_module(name, cand)
            if mod is not None:
                _DG_RUNTIME_MODS[name] = mod
            return mod
    return None
def _user_paths_dg():
    return _load_dg_runtime("_ce_user_paths_dg", "user_paths.py")
def _session_identity_dg():
    return _load_dg_runtime("_ce_session_identity_dg", "session_identity.py")


def _rewrite_cli_dg(text: str, cwd: Path | None = None) -> str:
    mod = _user_paths_dg()
    if mod is not None and hasattr(mod, "rewrite_cli_paths"):
        return mod.rewrite_cli_paths(text, project=cwd)
    return text

RECEIPT_NAME = ".chaos-engine-state/delegation-receipt.json"
OUTCOMES_NAME = ".chaos-engine-state/delegation-outcomes.jsonl"
VERDICTS = ("match", "close", "miss", "broken", "env-broken")
OUTCOME_CLASSES = (
    "skipped-step",
    "misread-step",
    "tool-misuse",
    "hard-part",
    "declared-done-unchecked",
    "lost-thread",
    "env-broken",
    "other",
)
_FREE_TEXT_LIMIT = 200
_PRIOR_OUTCOME = re.compile(r"^outcome:(\d+)$")
_EVIDENCE = re.compile(r"^[^:\s]+:[^:\s].*$")
REVIEW_ROUNDS_NAME = ".chaos-engine-state/review-rounds.json"
REVIEW_ROUNDS_LOG = ".chaos-engine-state/review-rounds.jsonl"
DIRECT_EDITS_NAME = ".chaos-engine-state/direct-edits.jsonl"
WRITER_ATTRIBUTION_NAME = ".chaos-engine-state/writer-attributions.jsonl"
DIFF_SNAPSHOT_NAME = ".chaos-engine-state/diff-snapshot.json"
REVIEW_CHAIN_CAP = 2
REVIEW_CAP_LIFT_ENV = "CHAOS_ENGINE_REVIEW_CAP_LIFT"
TTL_SECONDS = 2 * 60 * 60
BRIEF_MARKERS = ("goal", "file scope", "preserve", "acceptance", "test command", "stop")
RUNGS = ("free", "ask", "paid", "direct")
EFFORTS = ("low", "medium", "high", "max")
FREE_STATES = ("selected", "unreachable-declined", "too-complex", "owner-approved", "not-applicable")
TIERS = ("cheapest", "standard", "premium")

_WRITER_TOOL = re.compile(
    r"^(?:task|agent|spawn_agent|spawn_subagent|invoke_subagent|collaboration\.spawn_agent)$|subagent",
    re.IGNORECASE,
)
_SHELL_TOOL = re.compile(
    r"bash|shell|powershell|exec_command|execcommand|run_command|runcommand|run_terminal_command|runterminalcommand",
    re.IGNORECASE,
)
_REVIEW_TYPE = re.compile(r"reviewer", re.IGNORECASE)
_FREE_COMMAND = re.compile(
    r"\bopencode\b[^\n]{0,160}\brun\b|\bdispatch\.py\b[^\n]{0,160}\bargv\b",
    re.IGNORECASE,
)
_REVIEW_TEXT = re.compile(r"adversarial review", re.IGNORECASE)
_EDIT_ACTION = r"(?:implement|edit|fix|change|write|update|add|modify|refactor|create|delete|mutate|touch|commit|push|post)"
_NEGATED_EDIT = re.compile(
    rf"\b(?:do not|don't|does not|never)\s+{_EDIT_ACTION}\b"
    rf"(?:(?:\s*,\s*{_EDIT_ACTION}\b)+\s*,?\s+(?:or|and|nor)\s+{_EDIT_ACTION}\b"
    rf"|(?:\s*,\s*{_EDIT_ACTION}\b)*\s*,?\s+(?:or|nor)\s+{_EDIT_ACTION}\b"
    rf"|\s+and\s+{_EDIT_ACTION}\b)?"
    r"|\b(?:edit|modify|change|write|touch|delete|mutate)\s+nothing(?![\w/\\-])(?!\.[/\w\\])(?!\s+(?:but|except|other\s+than)\b)",
    re.IGNORECASE,
)
_CONSULT_TYPE = re.compile(r"research|owner[-_\s]?consult|consultant|explore", re.IGNORECASE)
_READ_ONLY_TEXT = re.compile(r"\bread[-\s]?only\b|\bowner[-\s]?consult\b", re.IGNORECASE)
_EDIT_VERB = re.compile(
    r"(?<![A-Za-z0-9_-])(?:implement|edit|fix|change|write|update|add|modify|refactor|create)(?![A-Za-z0-9_-])",
    re.IGNORECASE,
)
_CLAUSE_END = frozenset(".!?\n;:")
_CLAUSE_QUOTE = frozenset("\"`")
_INTRODUCER = frozenset(
    {
        "and",
        "or",
        "then",
        "please",
        "just",
        "also",
        "now",
        "instead",
        "still",
        "must",
        "should",
        "shall",
    }
)
_OBJECT_AFTER = re.compile(
    r"\s+(?:the|a|an|this|that|these|those|unrelated|all|every|some|my|our|your|its|their|it|them)\b"
    r"|\s+\S*(?:/|\\)\S*"
    r"|\s+\S+\.\w+\b",
    re.IGNORECASE,
)
_FOLLOW_OBJECT = re.compile(
    r"\s+(?!is\b|are\b|was\b|were\b|be\b|of\b)[A-Za-z0-9_./\\-]+",
    re.IGNORECASE,
)
_PREV_WORD = re.compile(r"([A-Za-z]+)\W*$")
# "to edit" / "help me edit" are imperatives. "the impact edit" / "Proposed Fix" stay nouns.
_IMPERATIVE_PREVIOUS = frozenset({"to", "me", "you", "us"})
_NOUN_MODIFIER_PREVIOUS = frozenset(
    {
        "the",
        "a",
        "an",
        "this",
        "that",
        "these",
        "those",
        "any",
        "no",
        "some",
        "each",
        "every",
        "its",
        "their",
        "your",
        "our",
        "my",
        "proposed",
        "candidate",
        "suggested",
        "recommended",
        "draft",
        "existing",
        "current",
        "previous",
        "next",
        "final",
        "pending",
        "open",
    }
)
_COMMA_OBJECT = re.compile(
    r"\s*,\s+(?!is\b|are\b|was\b|were\b|be\b|of\b)[A-Za-z0-9_./\\-]+",
    re.IGNORECASE,
)
_DIRECT_TOOL = re.compile(
    r"^(?:write|edit|strreplace|multiedit|apply_?patch|notebookedit|search_replace|"
    r"write_file|writefile|write_to_file|writetofile|create_file|createfile|"
    r"edit_file|editfile|replace|replace_string_in_file|replacestringinfile|"
    r"multi_replace_string_in_file|multireplacestringinfile|"
    r"replace_file_content|replacefilecontent|"
    r"multi_replace_file_content|multireplacefilecontent)$",
    re.IGNORECASE,
)
_VARIANT = re.compile(r"--variant(?:=|\s+)(low|medium|high|max)\b", re.IGNORECASE)
_VARIANT_RANK = {"low": 0, "medium": 1, "high": 2, "max": 3}
_REVIEW_SUBJECT = re.compile(r"review-subject:\s*([A-Za-z0-9._/@-]+)", re.IGNORECASE)
_WIN_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")
_ABS_PATH = re.compile(
    r"(?<![A-Za-z0-9])("
    r"/(?:[\w.+@=-]+/)+[\w.+@=-]+"
    r"|[A-Za-z]:(?:\\\\|\\|/)+(?:[\w.+@=-]+(?:\\\\|\\|/))+[\w.+@=-]+"
    r")"
)
_ENV_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def _is_non_project_host_root(candidate: Path) -> bool:
    try:
        resolved = candidate.resolve()
    except OSError:
        resolved = candidate
    return resolved in _ce_loader_mod().non_project_host_roots()


def _is_non_temp_state_dir(candidate: Path) -> bool:
    if not (candidate / ".chaos-engine-state").is_dir():
        return False
    if _is_non_project_host_root(candidate):
        return False
    # tempfile imports shutil. Keep it off the PreToolUse allow path.
    import tempfile
    try:
        return candidate.resolve() != Path(tempfile.gettempdir()).resolve()
    except OSError:
        return False


def _resolve_existing_ancestor(path: Path) -> Path:
    if path.exists():
        try:
            return path.resolve()
        except OSError:
            return path
    probe = path
    tail: list[str] = []
    while not probe.exists():
        parent = probe.parent
        if parent == probe:
            break
        tail.append(probe.name)
        probe = parent
    try:
        base = probe.resolve()
    except OSError:
        base = probe
    for part in reversed(tail):
        base = base / part
    return base


def project_root(start: Path) -> Path:
    """Resolve the governing ChaosEngine root for *start*.

    Priority order walking upward from *start*: ``.chaos-engine/`` > ``.git``
    (stopping the walk so an outer checkout never claims a nested repo or
    linked worktree) > standalone ``skills/chaos-engine/SKILL.md`` (so
    ``~/.chaos-engine-state`` cannot shadow a payload bundle) > non-temp
    ``.chaos-engine-state/`` > *start* directory.
    """
    current = _resolve_existing_ancestor(start)
    while not current.exists() and current != current.parent:
        current = current.parent
    if current.is_file():
        current = current.parent
    for part_name in (".chaos-engine", ".chaos-engine-state"):
        if part_name in current.parts:
            idx = current.parts.index(part_name)
            if idx > 0:
                current = Path(*current.parts[:idx])
                break
    git_root = None
    skill_root = None
    state_root = None
    for candidate in (current, *current.parents):
        if (candidate / ".chaos-engine").is_dir():
            return candidate
        if (candidate / ".git").exists():
            git_root = candidate
            break
        if (
            skill_root is None
            and not _is_non_project_host_root(candidate)
            and (candidate / "skills" / "chaos-engine" / "SKILL.md").is_file()
        ):
            skill_root = candidate
        if state_root is None and _is_non_temp_state_dir(candidate):
            state_root = candidate
    return git_root or skill_root or state_root or current


def _env_session_id() -> str:
    mod = _session_identity_dg()
    if mod is None:
        sys.stderr.write("warning: session_identity.py unavailable; session scope unset\n")
        return ""
    return mod.resolve_strong_session_id() if hasattr(mod, "resolve_strong_session_id") else ""


def _parent_session_candidates(session_id: str = "", parent_session_id: str = "", *, is_subagent: bool = False) -> list[str]:  # Governance-Approved: #1021
    raw, out, explicit = str(session_id or "").strip(), [], str(parent_session_id or "").strip()
    if explicit and explicit != raw:
        out.append(explicit)
    if ":agent:" in raw:
        parent = raw.split(":agent:", 1)[0].strip()
        if parent and parent != raw and parent not in out:
            out.append(parent)
    if is_subagent or ":agent:" in raw:
        env_parent = os.environ.get("CHAOS_ENGINE_PARENT_SESSION_ID", "").strip()
        if env_parent and env_parent != raw and env_parent not in out:
            out.append(env_parent)
    agy_parent = _prompt_ast().antigravity_parent_session_id(raw)
    if agy_parent and agy_parent != raw and agy_parent not in out:
        out.append(agy_parent)
    return out


def _has_subagent_lineage(
    session_id: str = "",
    *,
    is_subagent: bool = False,
    parent_session_id: str = "",
) -> bool:
    if is_subagent:
        return True
    raw = str(session_id or "").strip()
    return ":agent:" in raw or bool(
        _parent_session_candidates(raw, parent_session_id=parent_session_id, is_subagent=False)
    )


def _safe_session_key(session_id: str | None) -> str:
    raw = str(session_id or "").strip()
    if not raw:
        return ""
    safe = re.sub(r"[^A-Za-z0-9._-]", "-", raw).strip(".-")[:64]
    if not safe:
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return safe


def receipt_path(root: Path, session_id: str = "") -> Path:
    state = _state_dir_dg(root)
    safe = _safe_session_key(session_id)
    if safe:
        return state / "sessions" / f"{safe}.delegation-receipt.json"
    return state / "delegation-receipt.json"


def brief_ok(text: str) -> bool:
    folded = text.casefold()
    return all(marker in folded for marker in BRIEF_MARKERS)


def load_receipt(root: Path, now: float | None = None, *, session_id: str = "") -> dict | None:
    if session_id:
        if not _safe_session_key(session_id):
            return None
        return _read_receipt_file(receipt_path(root, session_id), root, now)
    return _read_receipt_file(receipt_path(root), root, now)


def _parse_receipt_dict(path: Path) -> dict | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _receipt_ts(payload: dict) -> float | None:
    recorded = payload.get("recorded_at")
    if not isinstance(recorded, (int, float)) or isinstance(recorded, bool):
        return None
    try:
        rec_f = float(recorded)
    except OverflowError:
        return None
    return rec_f if math.isfinite(rec_f) else None


def _norm_root_key(path: str | Path) -> str:
    """Normalize slash direction and Windows drive-letter casing without folding POSIX paths."""
    text = str(path).replace("\\", "/")
    if len(text) >= 2 and text[1] == ":" and text[0].isascii() and text[0].isalpha() and (len(text) == 2 or text[2] == "/"):
        return text[0].lower() + text[1:]
    if text.startswith("//?/") and len(text) >= 6 and text[5] == ":" and text[4].isascii() and text[4].isalpha() and (len(text) == 6 or text[6] == "/"):
        return text[:4] + text[4].lower() + text[5:]
    return text


def _read_receipt_file(path: Path, root: Path, now: float | None) -> dict | None:
    payload = _parse_receipt_dict(path)
    if payload is None:
        return None
    rec_f = _receipt_ts(payload)
    if rec_f is None:
        return None
    moment = time.time() if now is None else now
    if moment - rec_f > TTL_SECONDS:
        return None
    raw_root = payload.get("root")
    if not isinstance(raw_root, str) or _norm_root_key(raw_root) != _norm_root_key(root.resolve().as_posix()):
        return None
    return payload


RECEIPTS_DIR = ".chaos-engine-state/delegation-receipts"


def delegate_receipt_path(root: Path, rung: str, session_id: str = "") -> Path:
    state = _state_dir_dg(root)
    safe_rung = re.sub(r"[^A-Za-z0-9._-]", "-", str(rung))[:64] or "unknown"
    safe_sid = _safe_session_key(session_id)
    if safe_sid:
        return state / "delegation-receipts" / safe_sid / f"{safe_rung}.json"
    return state / "delegation-receipts" / f"{safe_rung}.json"


def _scoped_receipts_for(
    root: Path, session_id: str, now: float | None = None
) -> tuple[bool, list[dict]]:
    safe_sid = _safe_session_key(session_id)
    if not safe_sid:
        return False, []
    s_dir = _state_dir_dg(root) / "delegation-receipts" / safe_sid
    s_paths = sorted(s_dir.glob("*.json")) if s_dir.is_dir() else []
    if s_paths:
        found: list[dict] = []
        for path in s_paths:
            item = _read_receipt_file(path, root, now)
            if item is not None:
                found.append(item)
        return True, found
    s_primary_path = receipt_path(root, session_id)
    if s_primary_path.is_file():
        s_primary = _read_receipt_file(s_primary_path, root, now)
        return True, ([s_primary] if s_primary is not None else [])
    return False, []


def live_receipts(
    root: Path,
    now: float | None = None,
    *,
    session_id: str = "",
    parent_session_id: str = "",
    is_subagent: bool = False,
) -> list[dict]:
    """One live receipt per delegate rung, scoped by *session_id* when present.

    Session-scoped files win over legacy root-level receipts. Delegate files
    win over the primary receipt file so an expired delegate file cannot be
    revived by that shared copy. Scoped subagents inherit their parent
    session's scoped receipts when they have none of their own.
    """
    if session_id:
        if not _safe_session_key(session_id):
            return []
        own_present, own = _scoped_receipts_for(root, session_id, now)
        if own_present:
            return own
    for parent_sid in _parent_session_candidates(
        session_id, parent_session_id=parent_session_id, is_subagent=is_subagent
    ):
        parent_present, inherited = _scoped_receipts_for(root, parent_sid, now)
        if parent_present:
            return inherited
    if session_id and os.environ.get("CHAOS_ENGINE_ALLOW_LEGACY_RECEIPT") != "1":
        return []
    directory = _state_dir_dg(root) / "delegation-receipts"
    paths = sorted(directory.glob("*.json")) if directory.is_dir() else []
    if not paths:
        primary = _read_receipt_file(receipt_path(root), root, now)
        return [primary] if primary is not None else []
    found = []
    for path in paths:
        item = _read_receipt_file(path, root, now)
        if item is not None:
            found.append(item)
    return found


def validate(payload: dict) -> str | None:
    rung = payload.get("rung")
    effort = payload.get("effort")
    free = payload.get("free")
    why = str(payload.get("why") or "").strip()
    if rung not in RUNGS:
        return "rung must be free, ask, paid, or direct"
    if effort not in EFFORTS:
        return "effort must be low, medium, high, or max"
    if free not in FREE_STATES:
        return "free must be selected, unreachable-declined, too-complex, owner-approved, or not-applicable"
    if not why:
        return "why is required"
    if rung == "free":
        if free != "selected":
            return "a free writer records free=selected"
        if payload.get("mechanical"):
            if effort not in EFFORTS:
                return "a mechanical free writer uses low, medium, high, or max"
        elif effort not in {"high", "max"}:
            return "a free writer uses high or max"
        if not payload.get("brief_ok"):
            return "the brief is missing goal, file scope, preserve, acceptance, test command, or stop"
    if rung == "paid":
        if free not in {"unreachable-declined", "too-complex", "owner-approved"}:
            return "paid fallback records free=unreachable-declined, free=too-complex, or owner-approved"
        if effort == "max":
            return "paid effort stops at high"
        if effort != "low" and not payload.get("escalated"):
            return "paid effort starts at low; set escalated only after that effort failed"
        if payload.get("escalated") and not str(payload.get("prior") or "").strip():
            return "escalated paid fallback records the prior failure"
        tier = payload.get("tier") or "cheapest"
        if tier not in TIERS:
            return "tier must be cheapest, standard, or premium"
        if tier != "cheapest" and not payload.get("escalated"):
            return "a higher paid tier requires escalated"
        if not payload.get("brief_ok"):
            return "the brief is missing goal, file scope, preserve, acceptance, test command, or stop"
    writer_tier = str(payload.get("writer_tier") or "")
    if writer_tier and writer_tier not in {"low", "medium", "high"}:
        return "writer_tier must be low, medium, or high"
    reason = str(payload.get("escalation_reason") or "")
    follows_report = bool(payload.get("follows_report"))
    if follows_report:
        if rung != "paid":
            return "a post-report fixer records rung=paid"
        if writer_tier != "high":
            return "a post-report fixer records writer_tier high"
        if reason != "follows-adv-or-ci-report":
            return "a post-report fixer records escalation_reason follows-adv-or-ci-report"
    elif reason and reason not in {"initial-low", "escalated-after-fail", "complex-scope"}:
        return "escalation_reason must be initial-low, escalated-after-fail, or complex-scope"
    if rung in {"ask", "direct"} and free != "not-applicable":
        return "ask and direct record free=not-applicable"
    review_cap = payload.get("review_cap")
    if review_cap is not None:
        if isinstance(review_cap, bool) or not isinstance(review_cap, int) or review_cap < REVIEW_CHAIN_CAP:
            return f"review_cap must be an integer >= {REVIEW_CHAIN_CAP}"
    return None


def _blob(tool_input: object) -> str:
    if isinstance(tool_input, dict):
        return json.dumps(tool_input, ensure_ascii=False)
    return str(tool_input or "")


_SUBAGENT_TYPE_KEYS = ("subagent_type", "subagentType", "agent_type", "agentType", "TypeName", "typeName", "Role", "role")
_INTERROGATIVE_TO_PREVIOUS = frozenset({"how", "what", "whether", "where", "when", "why", "which", "who"})


def _subagent_type(tool_input: object) -> str:
    if not isinstance(tool_input, dict):
        return ""
    for key in _SUBAGENT_TYPE_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _subagent_type_blob(tool_input: object) -> str:
    if not isinstance(tool_input, dict):
        return ""
    return " ".join(
        value.strip()
        for key in _SUBAGENT_TYPE_KEYS
        if isinstance((value := tool_input.get(key)), str) and value.strip()
    )


def _explicit_readonly_flag(tool_input: object) -> bool:
    if not isinstance(tool_input, dict):
        return False
    for key in ("readonly", "read_only", "readOnly"):
        if tool_input.get(key) is True:
            return True
    mode = str(tool_input.get("mode") or tool_input.get("sandbox_mode") or "").strip().casefold()
    return mode in {"read-only", "readonly", "research", "explore"}


def _unquoted(text: str) -> str:
    """Drop quoted spans so a mention inside a string is not a dispatch."""
    out: list[str] = []
    quote = ""
    for char in text:
        if quote:
            if char == quote:
                quote = ""
            continue
        if char in {"'", '"'}:
            quote = char
            continue
        out.append(char)
    return "".join(out)


_TWO_STRIKE_BOILERPLATE_RE = re.compile(
    r"two-strike architect rule:(?:\\n|\s)*after 2 consecutive failed patch/fix attempts,(?:\\n|\s)*"
    r"stop editing,(?:\\n|\s)*step back as architect,(?:\\n|\s)*run rca \+ graphify/mempalace,(?:\\n|\s)*"
    r"and replan before a 3rd edit\.?",
    re.IGNORECASE,
)


_PILLAR_CLI_BOILERPLATE_RE = re.compile(
    r"Essential Pillars:\s*caveman=ultra;\s*ponytail=ultra;\s*radio silence"
    r"(?:[^\n\\]|\\\\|\\(?!n))*(?:\\n|\n)"
    r"Graphify:\s*`python3\s+(?:[^\n\\]|\\\\|\\(?!n))+?\s+brain explain <symbol>`"
    r"(?:[^\n\\]|\\\\|\\(?!n))*(?:\\n|\n)?",
    re.IGNORECASE,
)


def _strip_pillar_boilerplate(text: str) -> str:
    cleaned = text.replace(ESSENTIAL_SUBAGENT_PILLARS, " ")
    cleaned = cleaned.replace(_ESSENTIAL_SUBAGENT_PILLARS_JSON, " ")
    cleaned = _PILLAR_CLI_BOILERPLATE_RE.sub(" ", cleaned)
    return _TWO_STRIKE_BOILERPLATE_RE.sub(" ", cleaned)


def _editing(text: str) -> bool:
    """True when a change verb remains after a negated instruction is removed."""
    return _EDIT_VERB.search(_NEGATED_EDIT.sub(" ", _strip_pillar_boilerplate(text))) is not None


_NOUN_AFTER = re.compile(
    r"^\s+(?:details?|notes?|summary|summaries|hints?|options?|packs?|checks?)\b",
    re.IGNORECASE,
)
_STRICT_SUBAGENT_TYPE_KEYS = ("subagent_type", "subagentType", "agent_type", "agentType", "TypeName", "typeName")


def _explicit_subagent_type(tool_input: object) -> str:
    if not isinstance(tool_input, dict):
        return ""
    for key in _STRICT_SUBAGENT_TYPE_KEYS:
        val = tool_input.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _verb_is_instruction(text: str, match: re.Match[str]) -> bool:
    """True when the verb tells the spawn to change something, not a title or noun."""
    # Keep the newline. rstrip() would glue the verb to the previous field.
    before = text[: match.start()].rstrip(" \t")
    if before.endswith(("/", "\\")):
        return False
    if not before or before[-1] in _CLAUSE_END or before[-1] in _CLAUSE_QUOTE:
        return True
    previous = _PREV_WORD.search(before)
    if previous is not None and previous.group(1).casefold() in _INTRODUCER:
        return True
    if previous is not None and previous.group(1).casefold().endswith("ly"):
        return True
    if previous is not None and previous.group(1).casefold() in _IMPERATIVE_PREVIOUS:
        if previous.group(1).casefold() == "to":
            prior_prefix = before[: previous.start()].rstrip(" \t")
            prior_word = _PREV_WORD.search(prior_prefix)
            if prior_word is not None and prior_word.group(1).casefold() in _INTERROGATIVE_TO_PREVIOUS:
                return False
        return True
    if previous is not None and previous.group(1).casefold() in _NOUN_MODIFIER_PREVIOUS:
        return False
    after = text[match.end() :]
    if _NOUN_AFTER.match(after) is not None:
        return False
    if _OBJECT_AFTER.match(after) is not None:
        return True
    if _COMMA_OBJECT.match(after) is not None:
        return True
    return _FOLLOW_OBJECT.match(after) is not None


def _prompt_only(tool_input: object, text: str) -> str:
    """Reviewer/research titles live in description/role unless description is the sole prompt (invoke_subagent)."""
    if not isinstance(tool_input, dict):
        return text
    has_explicit_prompt = any(
        isinstance(tool_input.get(k), str) and tool_input.get(k, "").strip()
        for k in ("prompt", "Prompt", "task", "instructions", "message", "query")
    )
    skip = {"title", "subagent_type", "subagentType", "agent_type", "agentType", "TypeName", "typeName", "Role", "role", "explanation"}
    if has_explicit_prompt:
        skip.add("description")
    parts: list[str] = []
    for key, value in tool_input.items():
        if key in skip:
            continue
        if isinstance(value, str):
            parts.append(value)
    return "\n".join(parts)


_PROMPT_AST_MOD: object | None = None


def _prompt_ast():
    global _PROMPT_AST_MOD
    if _PROMPT_AST_MOD is not None:
        return _PROMPT_AST_MOD
    helper = Path(__file__).resolve().with_name("_prompt_and_ast.py")
    module = _ce_load_module("ce_prompt_and_ast", helper)
    _PROMPT_AST_MOD = module
    return module


def _strip_quoted_examples(text: str) -> str:
    """Remove fenced/backticked snippets and quoted CLI command examples before verb checks (#848)."""
    return _prompt_ast().strip_quoted_cli_examples(text)


def _review_instruction(text: str) -> bool:
    """True when a reviewer prompt still contains a change instruction."""
    cleaned = _NEGATED_EDIT.sub(" ", _strip_quoted_examples(_strip_pillar_boilerplate(text)))
    return any(_verb_is_instruction(cleaned, match) for match in _EDIT_VERB.finditer(cleaned))


def _split_statements(text: str) -> list[str]:
    """Split shell command text on unquoted ``&&``, ``||``, ``;``, ``|``, and newlines."""
    parts: list[str] = []
    buf: list[str] = []
    quote = ""
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            buf.append(char)
            if char == quote and text[index - 1] != "\\":
                quote = ""
            index += 1
            continue
        if char in {"'", '"'}:
            quote = char
            buf.append(char)
            index += 1
            continue
        if text.startswith("&&", index) or text.startswith("||", index):
            parts.append("".join(buf))
            buf = []
            index += 2
            continue
        if char in {";", "|", "\n", "\r"}:
            parts.append("".join(buf))
            buf = []
            index += 1
            continue
        buf.append(char)
        index += 1
    parts.append("".join(buf))
    return [part.strip() for part in parts if part.strip()]


def _is_opencode_help(statement: str) -> bool:
    """True only when the command head is ``opencode`` and that run is help."""
    if "$(" in statement or "`" in statement:
        return False
    if any(mark in statement for mark in (";", "&&", "||")):
        return False
    try:
        parts = shlex.split(statement, posix=True)
    except ValueError:
        parts = statement.split()
    cleaned: list[str] = []
    skip_next = False
    for token in parts:
        if skip_next:
            skip_next = False
            continue
        if token in {">", ">>", "<", "2>", "&>", "1>", "2>>"}:
            skip_next = True
            continue
        if re.match(r"^(?:\d*>&\d+|\d*>>?\S+|<\S+)$", token):
            continue
        cleaned.append(token)
    index = 0
    while index < len(cleaned) and _ENV_ASSIGN.match(cleaned[index]):
        index += 1
    if index >= len(cleaned):
        return False
    head = cleaned[index].rsplit("/", 1)[-1].casefold()
    if head != "opencode":
        return False
    rest = cleaned[index + 1 :]
    for run_idx, tok in enumerate(rest):
        if not tok.startswith("-") and tok.casefold() != "run":
            return False
        if tok.casefold() != "run":
            continue
        tail = rest[run_idx + 1 :]
        return bool(tail) and tail[0] in {"--help", "-h"} and all(
            item in {"--help", "-h"} for item in tail
        )
    return False


def _has_real_free_command(raw_text: str) -> bool:
    """True when at least one unquoted statement is a non-help free-writer dispatch."""
    matched = False
    for statement in _split_statements(raw_text):
        if not _FREE_COMMAND.search(_unquoted(statement)):
            continue
        if _is_opencode_help(statement):
            continue
        matched = True
        break
    return matched


def classify(tool_name: str, tool_input: object, commands: tuple[str, ...]) -> str | None:
    raw_commands = "\n".join(commands)
    command_text = _unquoted(raw_commands)
    if _FREE_COMMAND.search(command_text) and _has_real_free_command(raw_commands):
        return "free-writer"
    if _SHELL_TOOL.search(tool_name or "") and _FREE_COMMAND.search(_unquoted(_blob(tool_input))):
        raw_input = (
            str(tool_input.get("command") or "")
            if isinstance(tool_input, dict) and isinstance(tool_input.get("command"), str)
            else _blob(tool_input)
        )
        if _has_real_free_command(raw_input):
            return "free-writer"
    if _WRITER_TOOL.search(tool_name or ""):
        kind = _subagent_type(tool_input)
        explicit_kind = _explicit_subagent_type(tool_input).casefold()
        kind_all = _subagent_type_blob(tool_input)
        text = _blob(tool_input)
        reviewer = _REVIEW_TYPE.search(kind_all) is not None
        adversarial = _REVIEW_TEXT.search(text) is not None
        is_worker = _WORKER_TYPE.search(kind_all) is not None or _MICRO_WORKER.search(kind_all) is not None
        readonly_consult = not is_worker and (
            _CONSULT_TYPE.search(kind_all) is not None or _READ_ONLY_TEXT.search(text) is not None or _explicit_readonly_flag(tool_input)
        )
        if explicit_kind == "research" and not is_worker:
            if reviewer and not _review_instruction(_prompt_only(tool_input, text)):
                return "review"
            return None if not reviewer else "host-writer"
        # A title or a noun keeps an edit verb. Ignore that for an adversarial reviewer
        # or a read-only research / owner-consult subagent when no change instruction remains.
        if reviewer and adversarial and not _review_instruction(_prompt_only(tool_input, text)):
            return "review"
        if reviewer and not _review_instruction(_prompt_only(tool_input, text)):
            return "review"
        if adversarial and not _review_instruction(_prompt_only(tool_input, text)):
            return "review"
        if readonly_consult and not _review_instruction(_prompt_only(tool_input, text)):
            return None
        if not _editing(text):
            return None
        return "host-writer"
    if _DIRECT_TOOL.match(tool_name or ""):
        return "direct-edit"
    return None


def _brief_text(receipt: dict) -> str:
    path = str(receipt.get("brief") or "")
    if not path:
        return ""
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""


def _brief_named(receipt: dict, command_text: str) -> bool:
    brief_path = str(receipt.get("brief") or "").strip()
    if not brief_path:
        return False
    normalized_cmd = command_text.replace("\\", "/")
    brief_posix = brief_path.replace("\\", "/")
    if brief_posix in normalized_cmd:
        return True
    try:
        brief_resolved = Path(brief_path).expanduser().resolve()
    except OSError:
        brief_resolved = None
    root_str = str(receipt.get("root") or "").strip()
    root_resolved = Path(root_str).expanduser().resolve() if root_str else None
    for token in normalized_cmd.split():
        cand = token.strip("\"'`,;()[]")
        if "=" in cand:
            cand = cand.split("=", 1)[1].strip("\"'`,;()[]")
        if not cand:
            continue
        if "/" not in cand and not cand.endswith(".md"):
            continue
        p = Path(cand).expanduser()
        if p.is_absolute():
            resolved = p.resolve()
        elif root_resolved is not None:
            resolved = (root_resolved / cand).resolve()
        else:
            resolved = None
        if resolved is not None and brief_resolved is not None and resolved == brief_resolved:
            return True
    return False


def _free_problem(receipt: dict, command_text: str) -> str | None:
    brief = _brief_text(receipt)
    if not _brief_named(receipt, command_text) or not brief_ok(brief):
        return "delegation ladder: the free writer command must name the brief file."
    mechanical = bool(receipt.get("mechanical"))
    if mechanical and "mechanical" not in brief.casefold():
        return "delegation ladder: a mechanical receipt needs the word mechanical in the brief."
    found = _VARIANT.findall(command_text)
    variant = found[-1].lower() if found else None
    if variant is None and re.search(r"\bopencode\b", command_text, re.IGNORECASE) and re.search(
        r"\brun\b", command_text, re.IGNORECASE
    ):
        return "delegation ladder: free opencode dispatch must pass --variant high or max."
    if variant is None:
        variant = "high"
    effort = str(receipt.get("effort") or "high")
    floor = effort if (mechanical and effort in {"low", "medium"}) else "high"
    if _VARIANT_RANK[variant] < _VARIANT_RANK[floor]:
        return "delegation ladder: free opencode dispatch must pass --variant high or max."
    return None


def _git_branch(path: Path) -> str:
    env = os.environ.copy()
    env.pop("GIT_DIR", None)
    env.pop("GIT_WORK_TREE", None)
    try:
        completed = subprocess.run(  # nosec B603 B607
            ["git", "-C", os.fspath(path), "symbolic-ref", "--short", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if completed.returncode != 0:
        return ""
    return completed.stdout.strip()


def _explicit_cwd(tool_input: object) -> Path | None:
    if not isinstance(tool_input, dict):
        return None
    for key in ("cwd", "directory", "dir", "workdir"):
        value = tool_input.get(key)
        if isinstance(value, str) and (value.startswith("/") or _WIN_DRIVE.match(value)):
            path = Path(value)
            if path.is_dir():
                return path
    return None


_EDIT_PATH_KEYS = (
    "file_path",
    "filePath",
    "path",
    "Path",
    "AbsolutePath",
    "target_file",
    "targetFile",
    "TargetFile",
    "notebook_path",
    "notebookPath",
)


def _edit_targets(tool_input: object) -> list[str]:
    """Paths a direct-edit tool names. Unknown shapes fail closed."""
    found: list[str] = []
    if not isinstance(tool_input, dict):
        return found
    for key in _EDIT_PATH_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            found.append(value.strip())
    for key in ("edits", "changes", "files"):
        items = tool_input.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            found.extend(_edit_targets(item))
    return found


def _same_path(left: str, right: str) -> bool:
    if left.replace("\\", "/") == right.replace("\\", "/"):
        return True
    try:
        return Path(left).expanduser().resolve() == Path(right).expanduser().resolve()
    except OSError:
        return False


def _brief_path(raw: str, receipt: dict | None) -> bool:
    """True for an orchestrator brief, not for a product file that mentions one.

    The path is normalized first. ``.chaos-engine-state/../docs/api-brief.md``
    is ``docs/api-brief.md`` and stays a product edit.
    """
    text = raw.strip().replace("\\", "/")
    if not text or text.endswith("/"):
        return False
    text = PurePosixPath(text).as_posix()
    if text in {".", ""}:
        return False
    name = text.rsplit("/", 1)[-1]
    if name == ".ce-brief.md":
        return True
    parts = text.split("/")
    in_state = ".chaos-engine-state" in parts[:-1]
    if in_state and ".." not in parts and name.endswith(".md") and "brief" in name.casefold():
        return True
    brief = str((receipt or {}).get("brief") or "")
    return bool(brief) and _same_path(text, brief)


def _brief_only_edit(tool_input: object, receipt: dict | None) -> bool:
    """An edit whose every target is a brief. A missing path is not a brief."""
    targets = _edit_targets(tool_input)
    return bool(targets) and all(_brief_path(item, receipt) for item in targets)


def _briefs_only(tool_input: object, receipts: list[dict]) -> bool:
    if not receipts:
        return _brief_only_edit(tool_input, None)
    targets = _edit_targets(tool_input)
    if not targets:
        return False
    return all(any(_brief_path(item, receipt) for receipt in receipts) for item in targets)


def _anchored_edit_path(raw: str, cwd: Path) -> Path:
    """Relative edit paths are relative to the hook cwd, not the process cwd."""
    path = Path(raw.strip())
    if not path.is_absolute():
        path = Path(cwd) / path
    try:
        return path.resolve()
    except OSError:
        return path


def _repair_files_allow(edit_path: str, receipt: dict) -> bool:
    """Return True when the receipt is a path-scoped repair for *edit_path*."""
    files = receipt.get("files")
    if not isinstance(files, list) or not files:
        return False
    normalized = edit_path.replace("\\", "/").strip("/")
    for entry in files:
        if not isinstance(entry, str):
            continue
        normalized_entry = entry.replace("\\", "/").strip("/")
        if normalized == normalized_entry or _same_path(edit_path, entry):
            return True
    return False


def _direct_edit_denial(
    receipt: dict | None,
    edit_path: str | None = None,
) -> str | None:
    paid_brief = (
        receipt is not None
        and receipt.get("rung") == "paid"
        and bool(receipt.get("brief_ok"))
    )
    if receipt is None or (receipt.get("rung") != "direct" and not paid_brief):
        return "delegation ladder: a direct host edit needs rung=direct. Run tool.py entry --direct."
    problem = validate(receipt)
    if problem:
        return f"delegation ladder: receipt is not valid ({problem})."
    if isinstance(edit_path, str):
        files = receipt.get("files")
        if isinstance(files, list) and files:
            repair_files = _repair_files_allow(edit_path, receipt)
            if not repair_files:
                return f"delegation ladder: rung=direct repair allows only paths in files ({', '.join(str(f) for f in files)})."
    return None


def _path_in_repo(anchored: Path, session_root: Path) -> bool:
    """Return True if *anchored* lives inside the session repo."""
    if anchored == session_root or session_root in anchored.parents:
        return True
    for cand in (anchored, *anchored.parents):
        if (cand / ".git").exists():
            return True
        if not _is_non_project_host_root(cand):
            if (cand / ".chaos-engine").is_dir():
                return True
            try:
                if (cand / "skills" / "chaos-engine" / "SKILL.md").is_file():
                    return True
            except (ValueError, OSError):
                pass
    return False


def _edit_denial(receipts: list[dict], edit_path: str | None) -> str | None:
    """Allow the edit when any live receipt on that root allows it."""
    if not receipts:
        return _direct_edit_denial(None, edit_path)
    denials: list[str] = []
    for receipt in receipts:
        denied = _direct_edit_denial(receipt, edit_path)
        if denied is None:
            return None
        denials.append(denied)
    for denial in denials:
        if "allows only paths" in denial:
            return denial
    return denials[0]


def _direct_edit_block(
    tool_input: object,
    cwd: Path,
    session_root: Path,
    now: float | None,
    *,
    session_id: str = "",
    parent_session_id: str = "",
    is_subagent: bool = False,
) -> str | None:
    """Allow a product edit in single mode or when that file's project root receipt is direct.

    In ``orchestrated`` mode, a direct receipt does not authorize an edit in another root.
    A repair receipt with rung=direct and files permits only paths in that list even in single mode.
    """
    session_receipts = live_receipts(
        session_root,
        now,
        session_id=session_id,
        parent_session_id=parent_session_id,
        is_subagent=is_subagent,
    )
    targets = _edit_targets(tool_input)
    if not targets:
        if not session_receipts and execution_mode(
            session_root,
            session_id=session_id,
            parent_session_id=parent_session_id,
            is_subagent=is_subagent,
        ) == "single":
            return None
        return _edit_denial(session_receipts, None)
    for raw in targets:
        anchored = _anchored_edit_path(raw, cwd)
        if not _path_in_repo(anchored, session_root):
            continue
        edit_root = project_root(anchored)
        file_receipts = (
            session_receipts
            if edit_root == session_root
            else live_receipts(
                edit_root,
                now,
                session_id=session_id,
                parent_session_id=parent_session_id,
                is_subagent=is_subagent,
            )
        )
        if _brief_path(raw, None) or any(
            _brief_path(raw, item) for item in (*file_receipts, *session_receipts)
        ):
            continue
        if not file_receipts and execution_mode(
            edit_root,
            session_id=session_id,
            parent_session_id=parent_session_id,
            is_subagent=is_subagent,
        ) == "single":
            _log_direct(edit_root, [raw], session_id=session_id)
            continue
        denied = _edit_denial(file_receipts, raw)
        if denied:
            return denied
    return None


def review_subject(tool_input: object, cwd: Path) -> str:
    """Branch key for one review chain. The session checkout is not a subject."""
    blob = _blob(tool_input)
    marker = _REVIEW_SUBJECT.search(blob)
    if marker:
        # `.` is a legal subject character; a trailing sentence period is not the key.
        subject = marker.group(1).rstrip(".")
        if subject:
            return subject
    explicit = _explicit_cwd(tool_input)
    if explicit is not None:
        branch = _git_branch(explicit)
        if branch:
            return branch
    root = project_root(cwd).resolve()
    for raw in _ABS_PATH.findall(blob)[:8]:
        path = Path(raw)
        if not path.is_dir() or not (path / ".git").exists():
            continue
        if path.resolve() == root:
            continue
        branch = _git_branch(path)
        if branch:
            return branch
    return "unscoped"


def _review_cap(root: Path, now: float | None = None, *, session_id: str = "") -> int:
    """Default 2; explicit owner lift via receipt ``review_cap`` or ``CHAOS_ENGINE_REVIEW_CAP_LIFT``."""
    cap = REVIEW_CHAIN_CAP
    receipt = load_receipt(root, now, session_id=session_id)
    if receipt is not None:
        lifted = receipt.get("review_cap")
        if isinstance(lifted, int) and not isinstance(lifted, bool) and lifted > cap:
            cap = lifted
    raw_env = os.environ.get(REVIEW_CAP_LIFT_ENV, "").strip()
    if raw_env.isdigit():
        env_cap = int(raw_env)
        if env_cap > cap:
            cap = env_cap
    return cap


def _review_rounds_denial(reason: str) -> str:
    """Name the counter file and the append-only recovery step."""
    return (
        "delegation ladder: "
        f"{REVIEW_ROUNDS_NAME} {reason}. "
        f"Restore each subject count to the number of lines for that subject in {REVIEW_ROUNDS_LOG}. "
        "One JSON object per recorded round. Do not lower a count."
    )


def _review_lock(state_dir: Path):
    """Advisory lock serializing review-round JSON/JSONL mutations."""
    return _get_atomic_io().file_lock(state_dir / "review-rounds.json")


def _session_matches(existing_sid: str, sid: str) -> bool:
    return not existing_sid or existing_sid == sid


def _read_review_log(path: Path) -> tuple[dict[str, int], dict[str, list[tuple[str, str]]]] | str:
    """Replay append-only review rounds and idempotent rollbacks. A bad line denies."""
    if not path.is_file():
        return {}, {}
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return _review_rounds_denial(f"cannot read {REVIEW_ROUNDS_LOG}")
    counts: dict[str, int] = {}
    active_calls: dict[str, list[tuple[str, str]]] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            return _review_rounds_denial(f"{REVIEW_ROUNDS_LOG} has a corrupt line")
        if not isinstance(row, dict):
            return _review_rounds_denial(f"{REVIEW_ROUNDS_LOG} has a foreign line")
        subject = row.get("subject")
        if not isinstance(subject, str) or not subject:
            return _review_rounds_denial(f"{REVIEW_ROUNDS_LOG} has a foreign line")
        action = row.get("action")
        call_id = str(row.get("tool_call_id") or "").strip()
        row_sid = str(row.get("session_id") or "").strip()
        if action == "rollback":
            active = active_calls.get(call_id)
            if not call_id or not active:
                return _review_rounds_denial(f"{REVIEW_ROUNDS_LOG} has a foreign line")
            # Pop the latest matching active commit so reused call_ids stay balanced.
            match_idx = next(
                (
                    idx
                    for idx in range(len(active) - 1, -1, -1)
                    if active[idx][0] == subject and _session_matches(active[idx][1], row_sid)
                ),
                None,
            )
            if match_idx is None:
                return _review_rounds_denial(f"{REVIEW_ROUNDS_LOG} has a foreign line")
            active.pop(match_idx)
            counts[subject] = max(0, counts.get(subject, 0) - 1)
            continue
        if action is not None:
            return _review_rounds_denial(f"{REVIEW_ROUNDS_LOG} has a foreign line")
        counts[subject] = counts.get(subject, 0) + 1
        if call_id:
            active_calls.setdefault(call_id, []).append((subject, row_sid))
    return counts, active_calls


def _review_log_counts(path: Path) -> dict[str, int] | str:
    """Count append-only review rounds minus idempotent rollbacks. A bad line denies."""
    replayed = _read_review_log(path)
    return replayed if isinstance(replayed, str) else replayed[0]


def _merge_review_counts(
    json_counts: dict[str, int] | None,
    log_counts: dict[str, int],
) -> dict[str, int] | str:
    recorded = json_counts or {}
    for subject, logged in log_counts.items():
        if recorded.get(subject, 0) < logged:
            return _review_rounds_denial(
                f"lowered {subject} below {REVIEW_ROUNDS_LOG}"
            )
    used = dict(recorded)
    for subject, logged in log_counts.items():
        used[subject] = max(used.get(subject, 0), logged)
    return used


def _review_json_counts(path: Path) -> dict[str, int] | str | None:
    """Load the counter. ``None`` means the file is absent. A bad file denies."""
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return _review_rounds_denial("is corrupt")
    subjects = payload.get("subjects") if isinstance(payload, dict) else None
    if not isinstance(subjects, dict):
        return _review_rounds_denial("is foreign")
    counts: dict[str, int] = {}
    for key, value in subjects.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return _review_rounds_denial("is foreign")
        counts[str(key)] = value
    return counts


def _review_subjects(root: Path) -> dict[str, int] | str:
    """Counter checked against the append-only log. A lowered count denies."""
    state = _state_dir_dg(root)
    json_counts = _review_json_counts(state / "review-rounds.json")
    if isinstance(json_counts, str):
        return json_counts
    log_counts = _review_log_counts(state / "review-rounds.jsonl")
    if isinstance(log_counts, str):
        return log_counts
    return _merge_review_counts(json_counts, log_counts)


def check_review_chain(
    tool_input: object,
    cwd: Path,
    now: float | None = None,
    *,
    session_id: str = "",
) -> str | None:
    """Check the review chain cap without incrementing ``review-rounds.json``."""
    root = project_root(cwd)
    subject = review_subject(tool_input, cwd)
    cap = _review_cap(root, now, session_id=session_id)
    subjects = _review_subjects(root)
    if isinstance(subjects, str):
        return subjects
    used = subjects.get(subject, 0)
    if used >= cap:
        count_label = "two" if cap == 2 else str(cap)
        return (
            "delegation ladder: subject "
            f"{subject} used its {count_label} adversarial reviews ({used}/{cap}). "
            "Name review-subject for a different change by adding `review-subject: <branch-or-slug>` "
            "to the prompt, inspect `.chaos-engine-state/review-rounds.json`, or lift with "
            "`--review-cap N` / `CHAOS_ENGINE_REVIEW_CAP_LIFT=N`. "
            "Close the class in the edit and prove that class with the test. "
            "Do not open another reviewer for a further example."
        )
    return None


def record_review_round(
    tool_input: object,
    cwd: Path,
    *,
    tool_call_id: str = "",
    session_id: str = "",
) -> str | None:
    """Increment ``review-rounds.json`` for the review subject after all PreToolUse gates pass."""
    root = project_root(cwd)
    state = _state_dir_dg(root)
    subject = review_subject(tool_input, cwd)
    call_id = str(tool_call_id or "").strip()
    sid = str(session_id or "").strip()
    log_path = state / "review-rounds.jsonl"
    path = state / "review-rounds.json"
    try:
        with _review_lock(state):
            replayed = _read_review_log(log_path)
            if isinstance(replayed, str):
                return replayed
            log_counts, active_calls = replayed
            if call_id and any(
                s == subject and entry_sid == sid
                for s, entry_sid in active_calls.get(call_id, ())
            ):
                return None
            json_counts = _review_json_counts(path)
            if isinstance(json_counts, str):
                return json_counts
            subjects = _merge_review_counts(json_counts, log_counts)
            if isinstance(subjects, str):
                return subjects
            subjects[subject] = subjects.get(subject, 0) + 1
            row: dict[str, str] = {"subject": subject}
            if call_id:
                row["tool_call_id"] = call_id
            if sid:
                row["session_id"] = sid
            line = json.dumps(row, separators=(",", ":")) + "\n"
            path.parent.mkdir(parents=True, exist_ok=True)
            prev_json = path.read_bytes() if path.is_file() else None
            # Write JSON counter first so a crash before JSONL append keeps recorded >= logged.
            _atomic_write_text(path, json.dumps({"subjects": subjects}, indent=2) + "\n")
            try:
                with log_path.open("a", encoding="utf-8") as handle:
                    handle.write(line)
            except OSError:
                with contextlib.suppress(OSError):
                    if prev_json is None:
                        path.unlink(missing_ok=True)
                    else:
                        _atomic_write_text(path, prev_json.decode("utf-8"))
                raise
    except (OSError, TimeoutError):
        return "delegation ladder: cannot record the review round."
    return None


def rollback_review_round(cwd: Path, *, tool_call_id: str, session_id: str = "") -> bool:
    """Idempotently roll back a recorded review round when a host rejects/fails the call.

    Empty ``tool_call_id`` is refused so unattributed failures cannot bypass the review cap.
    """
    call_id = str(tool_call_id or "").strip()
    if not call_id:
        return False
    sid = str(session_id or "").strip()
    root = project_root(cwd)
    state = _state_dir_dg(root)
    log_path = state / "review-rounds.jsonl"
    if not log_path.is_file():
        return False
    path = state / "review-rounds.json"
    try:
        with _review_lock(state):
            if not log_path.is_file():
                return False
            replayed = _read_review_log(log_path)
            if isinstance(replayed, str):
                return False
            log_counts, active_calls = replayed
            active = active_calls.get(call_id, ())
            matched_subject = next(
                (s for s, entry_sid in reversed(active) if _session_matches(entry_sid, sid)),
                None,
            )
            if not matched_subject:
                return False
            json_counts = _review_json_counts(path)
            if isinstance(json_counts, str):
                return False
            subjects = _merge_review_counts(json_counts, log_counts)
            if isinstance(subjects, str):
                return False
            subjects[matched_subject] = max(0, subjects.get(matched_subject, 0) - 1)
            rb_payload: dict[str, str] = {
                "subject": matched_subject,
                "tool_call_id": call_id,
                "action": "rollback",
            }
            if sid:
                rb_payload["session_id"] = sid
            rollback_row = json.dumps(rb_payload, separators=(",", ":")) + "\n"
            path.parent.mkdir(parents=True, exist_ok=True)
            # Append rollback line first so a crash before JSON write keeps recorded >= logged.
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(rollback_row)
            _atomic_write_text(path, json.dumps({"subjects": subjects}, indent=2) + "\n")
    except (OSError, TimeoutError):
        return False
    return True


def _review_chain_block(
    tool_input: object,
    cwd: Path,
    *,
    commit: bool = True,
    now: float | None = None,
    session_id: str = "",
) -> str | None:
    """Refuse a review past the cap. Count only when ``commit`` is true."""
    denied = check_review_chain(tool_input, cwd, now=now, session_id=session_id)
    if denied is not None:
        return denied
    if not commit:
        return None
    return record_review_round(tool_input, cwd, session_id=session_id)


_SMALL_REVIEWER_EDIT = (
    "delegation ladder: a reviewer prompt that changes product files needs a paid receipt. "
    "Fields: rung, free, effort, brief, why. "
    "Command: python3 .chaos-engine/tool.py delegation record "
    "--rung paid --free too-complex --effort low --brief BRIEF.md "
    '--why "reviewer edits product files".'
)


def _recorded_tier(cwd: Path) -> str:
    path = _state_dir_dg(project_root(cwd)) / "tier.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return ""
    if not isinstance(payload, dict):
        return ""
    tier = str(payload.get("tier") or "")
    return tier if tier in {"small", "normal", "high-risk"} else ""


def _reviewer_changes_product(tool_input: object) -> bool:
    """Reviewer subagent whose prompt instructs a product-file change."""
    if _REVIEW_TYPE.search(_subagent_type(tool_input) or "") is None:
        return False
    return _review_instruction(_prompt_only(tool_input, _blob(tool_input)))


def _readonly_same_host_reviewer(tool_input: object) -> bool:
    """Subagent type contains reviewer, the text is an adversarial review, and nothing edits a product file."""
    if _REVIEW_TYPE.search(_subagent_type(tool_input) or "") is None:
        return False
    if _REVIEW_TEXT.search(_blob(tool_input)) is None:
        return False
    return not _reviewer_changes_product(tool_input)


def _small_product_reviewer_denial(tool_input: object, cwd: Path) -> str | None:
    if _recorded_tier(cwd) != "small" or not _reviewer_changes_product(tool_input):
        return None
    return _SMALL_REVIEWER_EDIT


_SCRIPT_READ_MAX = 262144
_PY_BIN = re.compile(r"^python(?:3(?:\.\d+)?)?(?:\.exe)?$", re.IGNORECASE)
_PY_SHORT_C = re.compile(r"^-[BEqsSuv]*c(.*)$")
_QUOTED_PATH = re.compile(r"""(?P<q>['"])(?P<path>(?:\\.|(?!\1).){1,500})\1""")


SESSION_MODE_NAME = ".chaos-engine-state/session-mode.json"
EXECUTION_MODES = ("single", "orchestrated")


def session_mode_path(root: Path, session_id: str = "") -> Path:
    state = _state_dir_dg(root)
    safe = _safe_session_key(session_id)
    if safe:
        return state / "sessions" / f"{safe}.execution-mode.json"
    return state / "session-mode.json"


def _read_mode_file(path: Path) -> str:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    if not isinstance(payload, dict):
        return ""
    return str(payload.get("mode") or "").strip().casefold()


def _raw_session_mode(
    root: Path, *, session_id: str = "", parent_session_id: str = "", is_subagent: bool = False
) -> str:
    if session_id:
        scoped = _read_mode_file(session_mode_path(root, session_id))
        if scoped:
            return scoped
    for parent_sid in _parent_session_candidates(
        session_id, parent_session_id=parent_session_id, is_subagent=is_subagent
    ):
        parent_scoped = _read_mode_file(session_mode_path(root, parent_sid))
        if parent_scoped:
            return parent_scoped
    return _read_mode_file(session_mode_path(root))


def _config_execution_mode(root: Path) -> str:
    for candidate in (root / ".chaos-engine.toml", root / ".chaos-engine" / "config.toml"):
        if not candidate.is_file():
            continue
        try:
            import tomllib

            with candidate.open("rb") as handle:
                doc = tomllib.load(handle)
        except Exception:
            continue
        sec = doc.get("execution") if isinstance(doc, dict) else None
        if isinstance(sec, dict):
            raw = str(sec.get("mode") or "").strip().casefold()
            if raw in {"single", "orchestrated"}:
                return raw
    return ""


def execution_mode(
    root: Path, *, session_id: str = "", parent_session_id: str = "", is_subagent: bool = False
) -> str:
    """Return ``single`` (default) or ``orchestrated`` for *root*."""
    env_mode = os.environ.get("CHAOS_ENGINE_EXECUTION_MODE", "").strip().casefold()
    if env_mode in {"single", "orchestrated"}:
        return env_mode
    session_mode = _raw_session_mode(
        root, session_id=session_id, parent_session_id=parent_session_id, is_subagent=is_subagent
    )
    if session_mode in {"orchestrated", "orchestrate-only"}:
        return "orchestrated"
    if session_mode == "single":
        return "single"
    cfg_mode = _config_execution_mode(root)
    if cfg_mode:
        return cfg_mode
    return "single"


def set_execution_mode(root: Path, mode: str, *, session_id: str = "") -> Path:
    """Persist ``single``, ``orchestrated``, or ``orchestrate-only`` mode atomically."""
    normalized = str(mode or "").strip().casefold()
    if normalized not in {"single", "orchestrated", "orchestrate-only"}:
        raise ValueError(f"unsupported execution mode: {mode!r}")
    target = session_mode_path(project_root(root), session_id)
    _atomic_write_text(target, json.dumps({"mode": normalized}) + "\n")
    return target


def _orchestrate_only(
    root: Path, *, session_id: str = "", parent_session_id: str = "", is_subagent: bool = False
) -> bool:
    return _raw_session_mode(
        root, session_id=session_id, parent_session_id=parent_session_id, is_subagent=is_subagent
    ) in {"orchestrate-only", "orchestrated"} or execution_mode(
        root, session_id=session_id, parent_session_id=parent_session_id, is_subagent=is_subagent
    ) == "orchestrated"


def _is_harness_script(resolved_script: Path) -> bool:
    try:
        harness_root = Path(__file__).resolve().parents[1]
        rel_self = resolved_script.relative_to(harness_root).parts
        if rel_self and (
            rel_self[0] in {"hooks", "runtime"} or rel_self == ("tool.py",)
        ):
            return True
    except (ValueError, OSError):
        pass
    try:
        repo_top = Path(__file__).resolve().parents[2]
        rel_top = resolved_script.relative_to(repo_top).parts
        if rel_top in {("tool.py",), ("scripts", "agents", "reflection.py")}:
            return True
    except (ValueError, OSError):
        pass
    if resolved_script.name == "tool.py" and (
        (resolved_script.parent / "hooks" / "guard.py").is_file()
        or (
            (resolved_script.parent / "harness" / "tool.py").is_file()
            and (resolved_script.parent / "harness" / "hooks" / "guard.py").is_file()
        )
    ):
        return True
    if resolved_script.name == "reflection.py" and (
        (
            resolved_script.parent.name == "hooks"
            and (resolved_script.parent / "guard.py").is_file()
            and (resolved_script.parent.parent / "tool.py").is_file()
        )
        or (
            resolved_script.parent.name == "agents"
            and resolved_script.parent.parent.name == "scripts"
            and (resolved_script.parent.parent.parent / "harness" / "hooks" / "guard.py").is_file()
        )
    ):
        return True
    up_mod = _user_paths_dg()
    if up_mod is not None:
        try:
            user_data = up_mod.data_dir().resolve()
            for sub in ("payload", "current"):
                base = user_data / sub
                if resolved_script == base or base in resolved_script.parents:
                    return True
        except (OSError, RuntimeError, AttributeError):
            pass
    return False


_CD_FLAG_CHARS_DG = frozenset({"P", "L", "e", "@"})


def _is_cd_flag_dg(tok: str) -> bool:
    return tok.startswith("-") and len(tok) > 1 and tok != "--" and set(tok[1:]) <= _CD_FLAG_CHARS_DG


def _statement_cd_target(statement: str, cwd: Path) -> Path | None:
    stripped = statement.strip().lstrip("(").rstrip(")").strip()
    try:
        words = shlex.split(stripped)
    except ValueError:
        return None
    if not words or words[0] not in {"cd", "chdir", "pushd"}:
        return None
    args = words[1:]
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--":
            idx += 1
            break
        if _is_cd_flag_dg(tok):
            idx += 1
            continue
        break
    if idx >= len(args):
        return None
    raw = args[idx]
    if not raw or raw in {"-", "~"} or raw.startswith("$"):
        return None
    target = Path(raw).expanduser()
    if not target.is_absolute():
        target = Path(cwd) / target
    return _resolve_existing_ancestor(target)


def _iter_statements_with_cwd_dg(command: str, cwd: Path) -> list[tuple[str, Path]]:
    cur = Path(cwd)
    out: list[tuple[str, Path]] = []
    cleaned = _strip_quoted_heredocs_dg(command)
    for statement in _split_shell_statements_dg(cleaned):
        stripped = statement.strip()
        # Handle simple single-level subshell wrappers like `(cd child && mkdir -p a/b) && mkdir -p c/d`.
        if stripped.startswith("(") and not stripped.endswith(")"):
            out.append((stripped.lstrip("(").strip(), cur))
            nxt = _statement_cd_target(stripped.lstrip("(").strip(), cur)
            if nxt is not None:
                cur = nxt
            continue
        if stripped.endswith(")") and not stripped.startswith("("):
            inner = stripped.rstrip(")").strip()
            out.append((inner, cur))
            cur = Path(cwd)
            continue
        out.append((stripped, cur))
        next_dir = _statement_cd_target(stripped, cur)
        if next_dir is not None:
            cur = next_dir
    return out


_READONLY_SCRIPT_FLAGS_DG = frozenset({"-h", "--help", "-V", "--version"})
_HELP_MODULES_DG = frozenset({"argparse", "optparse", "click", "typer"})
_DANGEROUS_HELP_NAMES_DG = frozenset({"open", "exec", "eval", "__import__", "compile", "system", "popen", "subprocess", "shutil", "os"})


def _has_real_help_cli_ast(tree) -> bool:
    import ast

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".", 1)[0] in _HELP_MODULES_DG:
                    return True
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".", 1)[0] in _HELP_MODULES_DG:
                return True
    return False


def _expr_is_safe_help_expr(node, pa, local_funcs: set[str]) -> bool:
    import ast

    if node is None:
        return True
    # Reject any expression that mutates files, executes subprocesses, aliases builtins, or calls local helpers.
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id in _DANGEROUS_HELP_NAMES_DG:
            return False
        if isinstance(sub, ast.Call):
            if isinstance(sub.func, ast.Name) and (
                sub.func.id in local_funcs or sub.func.id in _DANGEROUS_HELP_NAMES_DG
            ):
                return False
            if isinstance(sub.func, ast.Attribute) and isinstance(sub.func.value, ast.Name) and sub.func.value.id in _DANGEROUS_HELP_NAMES_DG:
                return False
            try:
                if pa.python_source_mutates_files(ast.unparse(sub)):
                    return False
            except Exception:
                return False
    return True


def _is_main_guard_if(stmt) -> bool:
    import ast

    return (
        isinstance(stmt, ast.If)
        and isinstance(stmt.test, ast.Compare)
        and isinstance(stmt.test.left, ast.Name)
        and stmt.test.left.id == "__name__"
        and len(stmt.test.ops) == 1
        and isinstance(stmt.test.ops[0], ast.Eq)
        and len(stmt.test.comparators) == 1
        and isinstance(stmt.test.comparators[0], ast.Constant)
        and stmt.test.comparators[0].value == "__main__"
    )


def _is_parse_args_stmt(stmt) -> bool:
    import ast

    for sub in ast.walk(stmt):
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "parse_args":
            return True
    return False


def _top_level_has_mutation(tree, pa) -> bool:
    import ast

    local_funcs: set[str] = {
        n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }

    def _alias_unsafe(stmt) -> bool:
        targets = []
        val = None
        if isinstance(stmt, ast.Assign):
            targets, val = stmt.targets, stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            targets, val = [stmt.target], stmt.value
        if val is not None and not _expr_is_safe_help_expr(val, pa, local_funcs):
            return True
        if targets and isinstance(val, ast.Name) and val.id in _DANGEROUS_HELP_NAMES_DG:
            return True
        return False

    def _def_header_or_class_mutates(stmt) -> bool:
        for dec in getattr(stmt, "decorator_list", ()):
            if not _expr_is_safe_help_expr(dec, pa, local_funcs):
                return True
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in list(stmt.args.defaults) + [x for x in stmt.args.kw_defaults if x is not None]:
                if not _expr_is_safe_help_expr(d, pa, local_funcs):
                    return True
            return False
        if isinstance(stmt, ast.ClassDef):
            for base in list(stmt.bases) + [kw.value for kw in stmt.keywords]:
                if not _expr_is_safe_help_expr(base, pa, local_funcs):
                    return True
            for member in stmt.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    if _def_header_or_class_mutates(member):
                        return True
                elif _stmts_mutate([member], stop_on_parse_args=False):
                    return True
            return False
        return False

    def _stmts_mutate(stmts: list, *, stop_on_parse_args: bool) -> bool:
        for stmt in stmts:
            if isinstance(stmt, (ast.Import, ast.ImportFrom, ast.Pass)):
                continue
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
                continue
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if _def_header_or_class_mutates(stmt):
                    return True
                continue
            if _is_main_guard_if(stmt):
                if _stmts_mutate(stmt.body, stop_on_parse_args=True):
                    return True
                continue
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                if _alias_unsafe(stmt):
                    return True
                if stop_on_parse_args and _is_parse_args_stmt(stmt):
                    return False
                continue
            if stop_on_parse_args and _is_parse_args_stmt(stmt):
                # Ensure no dangerous/local call executes inside the parse_args expression itself before parse_args.
                if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                    for arg in list(stmt.value.args) + [kw.value for kw in stmt.value.keywords]:
                        if not _expr_is_safe_help_expr(arg, pa, local_funcs):
                            return True
                    return False
            if isinstance(stmt, ast.If):
                if not _expr_is_safe_help_expr(stmt.test, pa, local_funcs):
                    return True
                if _stmts_mutate(stmt.body, stop_on_parse_args=stop_on_parse_args) or _stmts_mutate(
                    stmt.orelse, stop_on_parse_args=stop_on_parse_args
                ):
                    return True
                continue
            try:
                src = ast.unparse(stmt)
            except Exception:
                return True
            if pa.python_source_mutates_files(src):
                return True
            for sub in ast.walk(stmt):
                if isinstance(sub, ast.Call) and not _expr_is_safe_help_expr(sub, pa, local_funcs):
                    return True
        return False

    return _stmts_mutate(tree.body, stop_on_parse_args=True)


def _script_invoked_for_help_dg(script_text: str, trailing_args: list[str]) -> bool:
    """True only for standalone ``-h/--help/-V/--version`` on an AST-verified CLI with zero pre-parse mutations."""
    import ast

    if len(trailing_args) != 1 or trailing_args[0] not in _READONLY_SCRIPT_FLAGS_DG:
        return False
    try:
        tree = ast.parse(script_text)
    except SyntaxError:
        return False
    if not _has_real_help_cli_ast(tree):
        return False
    return not _top_level_has_mutation(tree, _prompt_ast())


def _python_sources_for_statement(statement: str, cwd: Path) -> list[str]:
    try:
        words = shlex.split(statement)
    except ValueError:
        return []
    sources: list[str] = []
    index = 0
    while index < len(words):
        if _PY_BIN.fullmatch(Path(words[index]).name) is None:
            index += 1
            continue
        index += 1
        seen_module = False
        seen_code = False
        while index < len(words) and words[index].startswith("-") and words[index] != "-":
            flag = words[index]
            index += 1
            if flag == "-m" and index < len(words):
                seen_module = True
                index += 1
                break
            if flag == "-c" and index < len(words):
                sources.append(words[index])
                index += 1
                seen_code = True
                break
            c_match = _PY_SHORT_C.fullmatch(flag)
            if c_match is not None:
                inline_tail = c_match.group(1)
                if inline_tail:
                    sources.append(inline_tail)
                    seen_code = True
                    break
                if index < len(words):
                    sources.append(words[index])
                    index += 1
                    seen_code = True
                    break
            if flag in {"-W", "-X"} and index < len(words):
                index += 1
        if not seen_module and not seen_code and index < len(words) and not words[index].startswith("-"):
            script = Path(words[index])
            trailing_args = words[index + 1 :]
            if not script.is_absolute():
                script = Path(cwd) / script
            try:
                resolved_script = script.resolve()
                skip = _is_harness_script(resolved_script) or _prompt_ast().is_readonly_ci_script_call(resolved_script, trailing_args, project_root(resolved_script))
                if not skip:
                    for root_cand in (project_root(cwd).resolve(), project_root(resolved_script).resolve()):
                        try:
                            rel_parts = resolved_script.relative_to(root_cand).parts
                            if rel_parts and rel_parts[0] in {".chaos-engine", ".chaos-engine-state"}:
                                skip = True
                                break
                        except ValueError:
                            continue
                if skip:
                    index += 1
                    continue
            except OSError:
                pass
            try:
                script_text = script.read_text(encoding="utf-8")[:_SCRIPT_READ_MAX]
                if not _script_invoked_for_help_dg(script_text, trailing_args):
                    sources.append(script_text)
            except (OSError, UnicodeError):
                pass
            index += 1
    return sources


def _python_sources(command: str, cwd: Path) -> list[str]:
    sources: list[str] = []
    for statement, eff_cwd in _iter_statements_with_cwd_dg(command, cwd):
        sources.extend(_python_sources_for_statement(statement, eff_cwd))
    for body_text, _eff_cwd in _python_heredoc_sources(command, cwd):
        sources.append(body_text)
    return sources


_NON_PATH_CHARS_DG = frozenset("\n\r\t|*?\0")


def _product_edit_path(raw: str, cwd: Path) -> str | None:
    text = raw.strip()
    if not text or text.startswith(("http://", "https://", "#", "(?:", "^(", "\\")):
        return None
    if "/" not in text and "\\" not in text:
        return None
    if any(ch in _NON_PATH_CHARS_DG for ch in text) or "(?:" in text or "^(" in text:
        return None
    if " " in text and len(text.split()) > 6 and (": " in text or ". " in text):
        return None
    path = Path(text)
    if not path.is_absolute():
        path = Path(cwd) / path
    try:
        resolved = path.resolve()
        root = project_root(cwd).resolve()
    except OSError:
        return None
    for root_cand in (root, project_root(resolved).resolve()):
        try:
            rel = resolved.relative_to(root_cand)
            if rel.parts and rel.parts[0] in {".chaos-engine", ".chaos-engine-state"}:
                return None
        except ValueError:
            pass
    if resolved == root or root in resolved.parents:
        return resolved.as_posix()
    for cand in (resolved, *resolved.parents):
        if cand == cand.parent:
            break
        if (cand / ".git").exists():
            return resolved.as_posix()
    return None


def _ast_const_path(
    node,
    env: dict[str, str],
    mod_aliases: dict[str, str] | None = None,
    from_aliases: dict[str, tuple[str, str]] | None = None,
    path_names: frozenset[str] = frozenset({"Path", "PosixPath", "WindowsPath", "PurePath"}),
) -> str | None:
    import ast

    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return env.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = _ast_const_path(node.left, env, mod_aliases, from_aliases, path_names)
        right = _ast_const_path(node.right, env, mod_aliases, from_aliases, path_names)
        if left and right:
            return f"{left.rstrip('/')}/{right.lstrip('/')}"
    if isinstance(node, ast.Call) and not node.keywords:
        func = node.func
        is_path_ctor = (isinstance(func, ast.Name) and func.id in path_names) or (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and (mod_aliases or {}).get(func.value.id, func.value.id) == "pathlib"
            and func.attr in {"Path", "PosixPath", "WindowsPath", "PurePath"}
        )
        is_os_path_join = (
            (
                isinstance(func, ast.Attribute)
                and func.attr == "join"
                and (
                    (
                        isinstance(func.value, ast.Attribute)
                        and func.value.attr == "path"
                        and isinstance(func.value.value, ast.Name)
                        and (mod_aliases or {}).get(func.value.value.id, func.value.value.id) == "os"
                    )
                    or (
                        isinstance(func.value, ast.Name)
                        and (mod_aliases or {}).get(func.value.id, func.value.id) in {"os.path", "posixpath", "ntpath"}
                    )
                )
            )
            or (
                isinstance(func, ast.Name)
                and (from_aliases or {}).get(func.id) in {("os.path", "join"), ("posixpath", "join"), ("ntpath", "join")}
            )
        )
        if is_path_ctor or is_os_path_join:
            parts: list[str] = []
            for arg in node.args:
                part = _ast_const_path(arg, env, mod_aliases, from_aliases, path_names)
                if not part:
                    return None
                parts.append(part)
            return "/".join(p.rstrip("/") if i < len(parts) - 1 else p for i, p in enumerate(parts)) if parts else None
    return None


def _kw_call_arg(node, name: str, pos: int):
    for kw in node.keywords:
        if kw.arg == name:
            return kw.value
    if len(node.args) > pos:
        return node.args[pos]
    return None


def _ast_mutating_paths(source: str) -> list[str] | None:
    import ast

    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, TypeError):
        return None
    pa = _prompt_ast()
    mod_aliases: dict[str, str] = {}
    from_aliases: dict[str, tuple[str, str]] = {}
    path_names_set = {"Path", "PosixPath", "WindowsPath", "PurePath"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mod_aliases[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom):
            mod = str(node.module or "")
            for alias in node.names:
                local = alias.asname or alias.name
                from_aliases[local] = (mod, alias.name)
                if mod == "pathlib" and alias.name in path_names_set:
                    path_names_set.add(local)
    path_names = frozenset(path_names_set)
    env: dict[str, list[str]] = {}
    ambiguous_vars: set[str] = set()

    def _invalidate(target_node) -> None:
        if target_node is None:
            return
        for sub in ast.walk(target_node):
            if isinstance(sub, ast.Name):
                ambiguous_vars.add(sub.id)
                env.pop(sub.id, None)

    def _add_const(target_id: str, val: str | None) -> None:
        if not val or target_id in ambiguous_vars:
            ambiguous_vars.add(target_id)
            env.pop(target_id, None)
            return
        vals = env.setdefault(target_id, [])
        if val not in vals:
            vals.append(val)

    # Walk in source order so top-level `p = '/tmp/'; p += '../...'` evaluates against current constant(s),
    # while function args, loops, unpacking, and any dynamic RHS invalidate `p` (fail-closed to _QUOTED_PATH).
    def _scan_stmt(stmt) -> None:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args_obj = stmt.args
            for arg_node in (
                *getattr(args_obj, "posonlyargs", ()),
                *args_obj.args,
                *args_obj.kwonlyargs,
                *(a for a in (args_obj.vararg, args_obj.kwarg) if a is not None),
            ):
                ambiguous_vars.add(arg_node.arg)
                env.pop(arg_node.arg, None)
            for child in stmt.body:
                _scan_stmt(child)
            return
        if isinstance(stmt, ast.Assign):
            if len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name):
                for target in stmt.targets:
                    _invalidate(target)
                return
            target_id = stmt.targets[0].id
            first_env = {k: v[-1] for k, v in env.items() if v}
            _add_const(target_id, _ast_const_path(stmt.value, first_env, mod_aliases, from_aliases, path_names))
            return
        if isinstance(stmt, ast.AugAssign):
            if isinstance(stmt.target, ast.Name) and isinstance(stmt.op, ast.Add):
                target_id = stmt.target.id
                first_env = {k: v[-1] for k, v in env.items() if v}
                rhs = _ast_const_path(stmt.value, first_env, mod_aliases, from_aliases, path_names)
                if rhs and target_id not in ambiguous_vars and target_id in env:
                    base = env[target_id][-1]
                    _add_const(target_id, base + rhs)
                    return
            _invalidate(stmt.target)
            return
        if isinstance(stmt, ast.AnnAssign):
            if isinstance(stmt.target, ast.Name) and stmt.value is not None:
                first_env = {k: v[-1] for k, v in env.items() if v}
                _add_const(stmt.target.id, _ast_const_path(stmt.value, first_env, mod_aliases, from_aliases, path_names))
                return
            _invalidate(stmt.target)
            return
        if isinstance(stmt, ast.Delete):
            for target in stmt.targets:
                _invalidate(target)
            return
        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            _invalidate(stmt.target)
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                _invalidate(item.optional_vars)
        elif isinstance(stmt, ast.ExceptHandler) and stmt.name:
            ambiguous_vars.add(stmt.name)
            env.pop(stmt.name, None)
        for child in ast.iter_child_nodes(stmt):
            if isinstance(child, (ast.Lambda, ast.comprehension)):
                if isinstance(child, ast.Lambda):
                    args_obj = child.args
                    for arg_node in (
                        *getattr(args_obj, "posonlyargs", ()),
                        *args_obj.args,
                        *args_obj.kwonlyargs,
                        *(a for a in (args_obj.vararg, args_obj.kwarg) if a is not None),
                    ):
                        ambiguous_vars.add(arg_node.arg)
                        env.pop(arg_node.arg, None)
                else:
                    _invalidate(child.target)
            elif isinstance(child, ast.NamedExpr):
                _invalidate(child.target)
            else:
                _scan_stmt(child)

    _scan_stmt(tree)
    single_env = {k: v[0] for k, v in env.items() if len(v) == 1}
    multi_env = {k: v for k, v in env.items() if len(v) > 1}
    raw_paths: list[str] = []

    def _resolve_all(arg_node) -> list[str] | None:
        if arg_node is None:
            return None
        if isinstance(arg_node, ast.Name) and arg_node.id in multi_env:
            return list(multi_env[arg_node.id])
        if (
            isinstance(arg_node, ast.Call)
            and isinstance(arg_node.func, ast.Name)
            and arg_node.func.id in path_names
            and not arg_node.keywords
            and len(arg_node.args) == 1
            and isinstance(arg_node.args[0], ast.Name)
            and arg_node.args[0].id in multi_env
        ):
            return list(multi_env[arg_node.args[0].id])
        val = _ast_const_path(arg_node, single_env, mod_aliases, from_aliases, path_names)
        return [val] if val else None

    def _record_target(arg_node) -> bool:
        vals = _resolve_all(arg_node)
        if not vals:
            return False
        raw_paths.extend(vals)
        return True

    _OS_ONE_ARG = {"remove", "removedirs", "rmdir", "unlink", "chmod", "chown", "mkdir", "makedirs", "rmtree"}
    _TWO_ARG_BOTH = {"rename", "renames", "replace", "link", "symlink", "move", "move_into", "copy", "copy2", "copyfile", "copytree", "copy_into"}
    _PATH_TWO_ARG = {"rename", "replace", "symlink_to", "hardlink_to", "copy", "copy_into", "move", "move_into"}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name):
            if func.id in {"exec", "eval", "compile", "__import__"}:
                return None
            if func.id == "open":
                if not pa.is_readonly_open_call(node) and not _record_target(_kw_call_arg(node, "file", 0)):
                    return None
            elif func.id in from_aliases:
                mod, orig = from_aliases[func.id]
                if mod in {"os", "shutil"}:
                    if orig == "open" or orig in _OS_ONE_ARG:
                        if not _record_target(_kw_call_arg(node, "path", 0)):
                            return None
                    elif orig in _TWO_ARG_BOTH:
                        if not (
                            _record_target(_kw_call_arg(node, "src", 0))
                            and _record_target(_kw_call_arg(node, "dst", 1))
                        ):
                            return None
                    elif orig in pa._OS_SHUTIL_MUTATE or orig in pa._SCRIPT_MUTATE_METHODS:
                        return None
        elif isinstance(func, ast.Attribute):
            attr = func.attr
            mod_name = mod_aliases.get(func.value.id, func.value.id) if isinstance(func.value, ast.Name) else ""
            if mod_name in {"os", "shutil"}:
                if attr == "open" or attr in _OS_ONE_ARG:
                    if not _record_target(_kw_call_arg(node, "path", 0)):
                        return None
                elif attr in _TWO_ARG_BOTH:
                    if not (
                        _record_target(_kw_call_arg(node, "src", 0))
                        and _record_target(_kw_call_arg(node, "dst", 1))
                    ):
                        return None
                elif attr in pa._OS_SHUTIL_MUTATE or attr in pa._SCRIPT_MUTATE_METHODS:
                    return None
            elif attr == "open":
                if not pa.is_readonly_open_call(node) and not _record_target(func.value):
                    return None
            elif attr in _PATH_TWO_ARG:
                if not (_record_target(func.value) and _record_target(_kw_call_arg(node, "target", 0))):
                    return None
            elif attr == "dump" and mod_name == "ast":
                continue
            elif attr in pa._SCRIPT_MUTATE_METHODS:
                if not _record_target(func.value):
                    return None
            elif attr in pa._OS_SHUTIL_MUTATE:
                return None
    return raw_paths


_CONTENT_WRITE_METHODS = frozenset({"write", "write_text", "write_bytes", "writelines"})
_READONLY_PATH_METHODS = frozenset({
    "read_text", "read_bytes", "exists", "is_file", "is_dir", "is_symlink",
    "stat", "lstat", "samefile",
})


def _mask_non_target_py_literals(source: str) -> str:
    """Blank `#` comments and literal strings passed purely as print(), .write*() content, or readonly path probes."""
    masked, _tree, _masked_ids = _mask_non_target_py_literals_info(source)
    return masked


def _mask_non_target_py_literals_info(source: str) -> tuple[str, object | None, set[int]]:
    """Return (masked_source, ast_tree, masked_constant_node_ids); docstrings stay unmasked for fail-closed fallback."""
    import ast

    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, TypeError):
        return source, None, set()
    if any(ch in source for ch in "\f\v\x1c\x1d\x1e\x85\u2028\u2029"):
        return source, tree, set()
    lines = source.splitlines(keepends=True)
    if not lines:
        return source, tree, set()
    line_bytes = [ln.encode("utf-8") for ln in lines]
    offsets = [0]
    for ln in lines:
        offsets.append(offsets[-1] + len(ln))

    def _byte_col_to_char(row: int, col: int) -> int:
        raw_bytes = line_bytes[row]
        if col <= 0:
            return 0
        if col >= len(raw_bytes):
            return len(lines[row])
        return len(raw_bytes[:col].decode("utf-8", errors="ignore"))

    def _span(node) -> tuple[int, int] | None:
        lineno = getattr(node, "lineno", None)
        col = getattr(node, "col_offset", None)
        end_lineno = getattr(node, "end_lineno", None)
        end_col = getattr(node, "end_col_offset", None)
        if None in (lineno, col, end_lineno, end_col):
            return None
        if lineno < 1 or end_lineno > len(lines):
            return None
        start = offsets[lineno - 1] + _byte_col_to_char(lineno - 1, col)
        end = offsets[end_lineno - 1] + _byte_col_to_char(end_lineno - 1, end_col)
        return (start, end) if 0 <= start < end <= len(source) else None

    masked_ids: set[int] = set()

    def _collect_literal_arg(node, out_spans: list[tuple[int, int]]) -> None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if sp := _span(node):
                out_spans.append(sp)
                masked_ids.add(id(node))
        elif isinstance(node, ast.JoinedStr):
            parent_span = _span(node)
            has_fv = any(isinstance(part, ast.FormattedValue) for part in node.values)
            for part in node.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    if sp := _span(part):
                        # CPython < 3.12 assigns JoinedStr's full span to Constant segments.
                        if has_fv and parent_span is not None and sp == parent_span:
                            continue
                        out_spans.append(sp)
                        masked_ids.add(id(part))

    def _collect_path_ctor_literals(node, out_spans: list[tuple[int, int]]) -> None:
        if isinstance(node, (ast.Constant, ast.JoinedStr)):
            _collect_literal_arg(node, out_spans)
        elif isinstance(node, ast.Call):
            ctor = node.func
            is_path_ctor = (
                (isinstance(ctor, ast.Name) and ctor.id in {"Path", "PurePath", "PosixPath", "WindowsPath"})
                or (
                    isinstance(ctor, ast.Attribute)
                    and ctor.attr in {"Path", "PurePath", "PosixPath", "WindowsPath"}
                    and isinstance(ctor.value, ast.Name)
                    and ctor.value.id == "pathlib"
                )
            )
            if is_path_ctor:
                for arg in node.args:
                    _collect_literal_arg(arg, out_spans)

    rebound: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            rebound.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
            rebound.add(node.attr)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            rebound.add(node.name)
        elif isinstance(node, ast.arg):
            rebound.add(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            rebound.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            mod = getattr(node, "module", None) or ""
            for alias in node.names:
                bound = alias.asname or alias.name.split(".", 1)[0]
                if (
                    isinstance(node, ast.ImportFrom)
                    and mod == "pathlib"
                    and not alias.asname
                    and bound in {"Path", "PurePath", "PosixPath", "WindowsPath"}
                ):
                    continue
                if isinstance(node, ast.Import) and mod == "" and alias.name == "pathlib" and not alias.asname:
                    continue
                rebound.add(bound)
        elif (
            isinstance(node, ast.Call)
            and (
                (isinstance(node.func, ast.Name) and node.func.id in {"setattr", "globals", "locals", "vars"})
                or (isinstance(node.func, ast.Attribute) and node.func.attr in {"setattr", "globals", "locals", "vars"})
            )
        ):
            return source, tree, set()

    pa = _prompt_ast()
    spans: list[tuple[int, int]] = []
    import io as _io
    import tokenize as _tokenize

    try:
        for tok in _tokenize.generate_tokens(_io.StringIO(source, newline="").readline):
            if tok.type == _tokenize.COMMENT:
                r1, c1 = tok.start
                r2, c2 = tok.end
                if 1 <= r1 <= len(lines) and 1 <= r2 <= len(lines):
                    s_off, e_off = offsets[r1 - 1] + c1, offsets[r2 - 1] + c2
                    if 0 <= s_off < e_off <= len(source) and source[s_off:e_off].startswith("#"):
                        spans.append((s_off, e_off))
    except (_tokenize.TokenError, IndentationError):
        pass
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id == "print" and "print" not in rebound:
            for arg in node.args:
                _collect_literal_arg(arg, spans)
            continue
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == "open"
            and "open" not in rebound
            and pa.is_readonly_open_call(node)
        ):
            for arg in node.args[:1]:
                _collect_path_ctor_literals(arg, spans)
            for kw in node.keywords:
                if kw.arg == "file":
                    _collect_path_ctor_literals(kw.value, spans)
            continue
        if isinstance(node.func, ast.Attribute):
            attr = node.func.attr
            if attr in _CONTENT_WRITE_METHODS:
                content_nodes = list(node.args[:1]) + [
                    kw.value for kw in node.keywords if kw.arg in {"data", "text", "lines"}
                ]
                for arg in content_nodes:
                    _collect_literal_arg(arg, spans)
            elif attr == "open" and "open" not in rebound and "Path" not in rebound and "pathlib" not in rebound and pa.is_readonly_open_call(node):
                _collect_path_ctor_literals(node.func.value, spans)
            elif attr in _READONLY_PATH_METHODS and attr not in rebound and "Path" not in rebound and "pathlib" not in rebound:
                _collect_path_ctor_literals(node.func.value, spans)
                for arg in node.args:
                    _collect_literal_arg(arg, spans)
    if not spans:
        return source, tree, masked_ids
    buf = list(source)
    for start, end in spans:
        for i in range(start, end):
            if buf[i] != "\n":
                buf[i] = " "
    return "".join(buf), tree, masked_ids


def _ast_constant_paths(tree: object | None, masked_ids: set[int]) -> list[str]:
    """Extract unmasked AST string constants (implicit concat and escape-decoded paths)."""
    import ast

    if tree is None:
        return []
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in masked_ids:
            val = node.value
            if ("/" in val or "\\" in val) and len(val) <= 512:
                cand = val.strip()
                if cand and "\n" not in cand and "\r" not in cand and cand not in found:
                    found.append(cand)
    return found


def _script_product_paths(source: str, cwd: Path) -> list[str]:
    pa = _prompt_ast()
    if pa.inline_python_is_readonly(source) or not pa.python_source_mutates_files(source):
        return []
    ast_paths = _ast_mutating_paths(source)
    if ast_paths is not None:
        candidates = ast_paths
    else:
        masked, tree, masked_ids = _mask_non_target_py_literals_info(source)
        extra_ids = pa.non_target_literal_ids(tree)
        if extra_ids:
            # Skip raw regex over docstrings when reflection-free (#1021).
            candidates = _ast_constant_paths(tree, masked_ids | extra_ids)
        else:
            candidates = [m.group("path") for m in _QUOTED_PATH.finditer(masked)]
            candidates.extend(x for x in _ast_constant_paths(tree, masked_ids) if x not in candidates)
    found: list[str] = []
    for raw in candidates:
        named = _product_edit_path(raw, cwd)
        if named and named not in found:
            found.append(named)
    return found


def _redirect_targets(statement: str) -> list[str]:
    found: list[str] = []
    index = 0
    length = len(statement)
    while index < length:
        if statement[index] == ">" and (index == 0 or statement[index - 1] not in "0123456789&"):
            index += 2 if index + 1 < length and statement[index + 1] == ">" else 1
            while index < length and statement[index].isspace():
                index += 1
            if index >= length or statement[index] == "&":
                continue
            if statement[index] in {"'", '"'}:
                quote = statement[index]
                index += 1
                start = index
                while index < length and statement[index] != quote:
                    index += 1
                found.append(statement[start:index])
                if index < length:
                    index += 1
                continue
            start = index
            while index < length and statement[index] not in " \t|&;<>":
                index += 1
            token = statement[start:index]
            if token:
                found.append(token)
            continue
        index += 1
    return found


def _shell_path(raw: str, cwd: Path) -> str | None:
    text = raw.strip().strip("\"'")
    if not text or text.startswith(("-", "&")):
        return None
    probe = text if ("/" in text or "\\" in text) else (Path(cwd) / text).as_posix()
    return _product_edit_path(probe, cwd)


_HEREDOC_OP_DG = re.compile(
    r"<<-?\s*(?P<quote>['\"]?)(?P<delim>[A-Za-z_][A-Za-z0-9_]*)(?P=quote)"
)


def _unquoted_heredoc_match_dg(line: str):
    """Match <<DELIM or <<'DELIM' only when `<<` begins outside plain single/double quotes."""
    if "<<" not in line:
        return None
    n = len(line)
    flags = [False] * n
    stack: list[str] = []
    i = 0
    while i < n:
        ch = line[i]
        top = stack[-1] if stack else ""
        if top == "sq":
            if ch == "'":
                stack.pop()
            i += 1
            continue
        if top == "dq":
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "$" and i + 1 < n and line[i + 1] == "(":
                flags[i] = True
                flags[i + 1] = True
                stack.append("subst")
                i += 2
                continue
            if ch == '"':
                stack.pop()
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            flags[i] = True
            flags[i + 1] = True
            i += 2
            continue
        if ch == "'":
            stack.append("sq")
            i += 1
            continue
        if ch == '"':
            stack.append("dq")
            i += 1
            continue
        if ch == "$" and i + 1 < n and line[i + 1] == "(":
            flags[i] = True
            flags[i + 1] = True
            stack.append("subst")
            i += 2
            continue
        if top == "subst" and ch == ")":
            flags[i] = True
            stack.pop()
            i += 1
            continue
        flags[i] = True
        i += 1
    for match in _HEREDOC_OP_DG.finditer(line):
        pos = match.start()
        if 0 <= pos < n and flags[pos]:
            return match
    return None


_SHELL_LANGS_DG = frozenset({"sh", "bash", "zsh", "dash", "ash", "ksh", "fish"})
_SAFE_DATA_HEREDOC_DG = frozenset({"cat", "gh", "git"})
_SCRIPT_EXTS_DG = (".sh", ".bash", ".zsh", ".ps1", ".py")


def _heredoc_pipeline_tokens_dg(before_op: str, after_op: str) -> list[str]:
    """Return shell tokens belonging to the statement owning `<<` (before `<<` + after until separator)."""
    stmt_before = re.split(r"(?:\$\(|&&|\|\||[;&(\{])", before_op)[-1]
    stmt_after = re.split(r"(?:&&|\|\||[;&\)])", after_op)[0]
    padded_after = re.sub(r"(\|&|\||>>|>)", r" \1 ", stmt_after)
    combined = f"{stmt_before} {padded_after}".strip()
    try:
        return shlex.split(combined)
    except ValueError:
        return combined.split()


def _heredoc_needs_body_dg(opener: str, match) -> bool:
    before_op = opener[: match.start()]
    after_op = opener[match.end() :]
    stmt_before = re.split(r"(?:\$\(|&&|\|\||[;&(\{])", before_op)[-1]
    try:
        head_toks = shlex.split(stmt_before)
    except ValueError:
        head_toks = stmt_before.split()
    head_lang = Path(head_toks[0]).name.removesuffix(".exe").casefold() if head_toks else ""
    if head_lang not in _SAFE_DATA_HEREDOC_DG:
        return True
    toks = _heredoc_pipeline_tokens_dg(before_op, after_op)
    for idx, tok in enumerate(toks):
        if tok in {"|", "|&"} and idx + 1 < len(toks):
            plang = Path(toks[idx + 1]).name.removesuffix(".exe").casefold()
            if plang in _SHELL_LANGS_DG or _PY_BIN.fullmatch(plang) is not None:
                return True
        cand = tok.rsplit(">", 1)[-1] if ">" in tok else tok
        if cand.casefold().endswith(_SCRIPT_EXTS_DG):
            return True
    return False


def _strip_quoted_heredocs_dg(command: str) -> str:
    """Drop quoted non-shell/data heredoc bodies while preserving shell-executed heredocs."""
    if "<<" not in command or ("\n" not in command and "\r" not in command):
        return command
    lines = command.splitlines()
    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        out.append(line)
        match = _unquoted_heredoc_match_dg(line)
        if match is None or not match.group("quote"):
            index += 1
            continue
        keep_body = _heredoc_needs_body_dg(line, match)
        delim = match.group("delim")
        index += 1
        while index < len(lines):
            body_line = lines[index]
            index += 1
            if body_line.strip() == delim:
                out.append(body_line)
                break
            if keep_body:
                out.append(body_line)
    return "\n".join(out)


def _split_shell_statements_dg(command: str) -> list[str]:
    """Split shell statements on unquoted &&, ||, ;, or newlines."""
    statements: list[str] = []
    buf: list[str] = []
    quote = ""
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if quote:
            buf.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < n:
                buf.append(command[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            buf.append(ch)
            buf.append(command[i + 1])
            i += 2
            continue
        if ch in {"'", '"'}:
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if command.startswith("&&", i) or command.startswith("||", i):
            seg = "".join(buf).strip()
            if seg:
                statements.append(seg)
            buf = []
            i += 2
            continue
        if ch in {";", "\n", "\r"}:
            seg = "".join(buf).strip()
            if seg:
                statements.append(seg)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def _shell_product_paths(command: str, cwd: Path) -> list[str]:
    found: list[str] = []
    for statement, eff_cwd in _iter_statements_with_cwd_dg(command, cwd):
        try:
            words = shlex.split(statement)
        except ValueError:
            words = statement.split()
        if not words:
            continue
        head = Path(words[0]).name
        if head == "mkdir":
            skip_next = False
            after_dash = False
            for word in words[1:]:
                if skip_next:
                    skip_next = False
                    continue
                if not after_dash:
                    if word == "--":
                        after_dash = True
                        continue
                    if word in {"-m", "--mode", "--context"}:
                        skip_next = True
                        continue
                    if word.startswith("-"):
                        if not word.startswith("--") and word.endswith("m"):
                            skip_next = True
                        continue
                named = _shell_path(word, eff_cwd)
                if named and named not in found:
                    found.append(named)
        if head != "printf":
            continue
        for raw in _redirect_targets(statement):
            named = _shell_path(raw, eff_cwd)
            if named and named not in found:
                found.append(named)
    return found


def _append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _read_json(path: Path) -> dict | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _write_snapshot(root: Path, payload: dict) -> None:
    if _is_non_project_host_root(root):
        return
    path = _state_dir_dg(root) / "diff-snapshot.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(path, json.dumps(payload, separators=(",", ":")), fsync=False)


def _mark_logged(root: Path, paths: list[str]) -> None:
    snap_root = _diff_root(root)
    path = _state_dir_dg(snap_root) / "diff-snapshot.json"
    payload = _read_json(path)
    if payload is None:
        return
    logged = payload.get("logged")
    if not isinstance(logged, list):
        logged = []
    logged.extend(paths)
    payload["logged"] = logged
    try:
        _write_snapshot(snap_root, payload)
    except OSError:
        return


def _log_direct(root: Path, paths: list[str], *, session_id: str = "") -> None:
    if not paths or _is_non_project_host_root(root):
        return
    moment = time.time()
    for item in paths:
        entry = {
            "rung": "direct",
            "line": f"rung=direct {item}",
            "paths": [item],
            "root": root.resolve().as_posix(),
            "recorded_at": moment,
            "free": "not-applicable",
            "why": "script write outside a writer",
        }
        if session_id:
            entry["session_id"] = session_id
        _append_jsonl(_state_dir_dg(root) / "direct-edits.jsonl", entry)
    _mark_logged(root, paths)


def _command_text(tool_input: object, commands: tuple[str, ...]) -> str:
    chunks = [item for item in commands if isinstance(item, str)]
    if isinstance(tool_input, dict):
        for key in ("command", "cmd"):
            value = tool_input.get(key)
            if isinstance(value, str) and value not in chunks:
                chunks.append(value)
    return "\n".join(chunks)


def _writer_name(tool_name: str, tool_input: object, commands: tuple[str, ...]) -> str:
    text = _command_text(tool_input, commands)
    if "dispatch.py" in text and re.search(r"\bargv\b", text):
        return "dispatch.py"
    kind = classify(tool_name, tool_input, commands)
    if kind in {"free-writer", "host-writer"}:
        return kind
    return ""


def _diff_root(start: Path) -> Path:
    current = _resolve_existing_ancestor(start)
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return candidate
        if (candidate / ".chaos-engine").is_dir() or (
            not _is_non_project_host_root(candidate)
            and (candidate / "skills" / "chaos-engine" / "SKILL.md").is_file()
        ):
            return candidate
    return current


_TRACKED: dict[str, tuple[int, tuple[str, ...]]] = {}


def _index_stamp(root: Path) -> int:
    git = root / ".git"
    if git.is_file():
        try:
            line = git.read_text(encoding="utf-8").strip()
        except OSError:
            return 0
        if line.startswith("gitdir:"):
            linked = Path(line.split(":", 1)[1].strip())
            git = linked if linked.is_absolute() else (root / linked).resolve()
    try:
        return (git / "index").stat().st_mtime_ns
    except OSError:
        return 0


def _tracked_names(root: Path) -> tuple[str, ...]:
    # shortcut: misses mode-only and untracked edits, upgrade when porcelain fits the 30 ms p95
    key = root.resolve().as_posix()
    stamp = _index_stamp(root)
    cached = _TRACKED.get(key)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    names: tuple[str, ...] = ()
    try:
        proc = subprocess.run(
            ["git", "-C", key, "ls-files", "-z"],
            capture_output=True,
            check=False,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        proc = None
    if proc is not None and proc.returncode == 0:
        names = tuple(
            item for item in proc.stdout.decode("utf-8", "surrogateescape").split("\0") if item
        )
    _TRACKED[key] = (stamp, names)
    return names


def _stat_map(root: Path, names: tuple[str, ...]) -> dict[str, int]:
    prefix = str(root.resolve()) + os.sep
    found: dict[str, int] = {}
    stat = os.stat
    for name in names:
        try:
            found[name] = stat(prefix + name).st_mtime_ns
        except OSError:
            found[name] = -1
    return found


def begin_diff(
    cwd: Path,
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...],
) -> None:
    root = _diff_root(cwd)
    names = _tracked_names(root)
    path = _state_dir_dg(root) / "diff-snapshot.json"
    if not names:
        writer = _writer_name(tool_name, tool_input, commands)
        if writer:
            _write_snapshot(root, {"writer": writer, "times": {}, "logged": []})
        else:
            try:
                path.unlink()
            except OSError:
                pass
        return
    _write_snapshot(
        root,
        {
            "writer": _writer_name(tool_name, tool_input, commands),
            "times": _stat_map(root, names),
            "logged": [],
        },
    )


def finish_diff(
    cwd: Path,
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...],
    *,
    session_id: str = "",
) -> list[str]:
    root = _diff_root(cwd)
    payload = _read_json(_state_dir_dg(root) / "diff-snapshot.json")
    if payload is None:
        return []
    if str(payload.get("writer") or ""):
        _close_delegation(cwd, "done")
    times = payload.get("times")
    if not isinstance(times, dict):
        return []
    names = tuple(name for name in times if isinstance(name, str))
    after = _stat_map(root, names)
    logged = {str(item) for item in payload.get("logged") or [] if isinstance(item, str)}
    changed: list[str] = []
    for name, stamp in after.items():
        if times.get(name) == stamp:
            continue
        resolved = (root / name).resolve().as_posix()
        if resolved in logged or name in logged:
            continue
        changed.append(resolved)
    if not changed:
        return []
    writer = str(payload.get("writer") or "") or _writer_name(tool_name, tool_input, commands)
    project = project_root(cwd)
    if writer:
        _append_jsonl(_state_dir_dg(project) / "writer-attributions.jsonl", {"writer": writer, "paths": changed})
        return []
    _log_direct(project, changed, session_id=session_id)
    return changed


def _diff_bench_lock():
    import contextlib
    import tempfile

    @contextlib.contextmanager
    def _locked():
        if not os.environ.get("PYTEST_XDIST_WORKER") or os.name == "nt":
            yield
            return
        import fcntl

        lock_path = Path(tempfile.gettempdir()) / f"ce-diff-budget-lock-{os.getuid() if hasattr(os, 'getuid') else 'u'}"
        with lock_path.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    return _locked()

def diff_budget_p95_ms(cwd: Path, samples: int = 20) -> float:
    if samples < 1:
        return 0.0
    _get_atomic_io()
    clock = time.process_time if os.environ.get("PYTEST_XDIST_WORKER") else time.perf_counter
    with _diff_bench_lock():
        begin_diff(cwd, "run_terminal_command", {}, ("true",))
        finish_diff(cwd, "run_terminal_command", {}, ("true",))
        timings: list[float] = []
        for _ in range(samples):
            started = clock()
            begin_diff(cwd, "run_terminal_command", {}, ("true",))
            finish_diff(cwd, "run_terminal_command", {}, ("true",))
            timings.append((clock() - started) * 1000.0)
    timings.sort()
    rank = math.ceil(0.95 * len(timings))
    return timings[rank - 1]


def session_mode_line(cwd: Path, *, session_id: str = "") -> str:
    root = project_root(cwd)
    raw = _raw_session_mode(root, session_id=session_id)
    if raw == "orchestrate-only":
        return "mode: orchestrate-only"
    if execution_mode(root, session_id=session_id) == "orchestrated":
        return "mode: orchestrated"
    return ""


def _direct_rows(root: Path) -> list[dict]:
    path = _state_dir_dg(root) / "direct-edits.jsonl"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    rows: list[dict] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def stop_summary(cwd: Path, *, session_id: str = "") -> str:
    root = project_root(cwd)
    now = time.time()
    rows = []
    for row in _direct_rows(root):
        recorded = row.get("recorded_at")
        if isinstance(recorded, (int, float)) and not isinstance(recorded, bool):
            if now - float(recorded) > TTL_SECONDS:
                continue
        if session_id and str(row.get("session_id") or "") != session_id:
            continue
        rows.append(row)
    if not rows and not _orchestrate_only(root, session_id=session_id):
        return ""
    lines: list[str] = []
    mode_line = session_mode_line(root, session_id=session_id)
    if mode_line:
        lines.append(mode_line)
    lines.append(f"direct edits: {len(rows)}")
    for row in rows:
        line = str(row.get("line") or "")
        if line:
            lines.append(line)
    return "\n".join(lines)


def _script_targets(blobs: list[str], cwd: Path) -> list[str]:
    targets: list[str] = []
    for blob in blobs:
        for statement, eff_cwd in _iter_statements_with_cwd_dg(blob, cwd):
            for source in _python_sources_for_statement(statement, eff_cwd):
                for path in _script_product_paths(source, eff_cwd):
                    if path not in targets:
                        targets.append(path)
        if "<<" in blob and ("\n" in blob or "\r" in blob):
            for source, eff_cwd in _python_heredoc_sources(blob, cwd):
                for path in _script_product_paths(source, eff_cwd):
                    if path not in targets:
                        targets.append(path)
        for path in _shell_product_paths(blob, cwd):
            if path not in targets:
                targets.append(path)
    return targets


def _python_heredoc_sources(command: str, cwd: Path | None = None) -> list[tuple[str, Path]]:
    sources: list[tuple[str, Path]] = []
    if "<<" not in command or ("\n" not in command and "\r" not in command):
        return sources
    eff_cwd = Path(cwd) if cwd is not None else Path.cwd()
    lines = command.splitlines()
    li = 0
    while li < len(lines):
        opener = lines[li]
        match = _unquoted_heredoc_match_dg(opener)
        if match is None:
            for stmt in _split_shell_statements_dg(opener):
                nxt = _statement_cd_target(stmt, eff_cwd)
                if nxt is not None:
                    eff_cwd = nxt
            li += 1
            continue
        delim = match.group("delim")
        before_op, _, after_op = opener.partition(match.group(0))
        opener_cwd = eff_cwd
        for stmt in _split_shell_statements_dg(before_op):
            nxt = _statement_cd_target(stmt, opener_cwd)
            if nxt is not None:
                opener_cwd = nxt
        li += 1
        body_lines: list[str] = []
        while li < len(lines):
            body_line = lines[li]
            li += 1
            if body_line.strip() == delim:
                break
            body_lines.append(body_line)
        head_toks = _heredoc_pipeline_tokens_dg(before_op, after_op)
        if any(_PY_BIN.fullmatch(Path(tok).name) is not None for tok in head_toks):
            body_text = "\n".join(body_lines).strip()
            if body_text:
                sources.append((body_text[:_SCRIPT_READ_MAX], opener_cwd))
        eff_cwd = opener_cwd
    return sources


def _orchestrate_script_denial(
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...],
    cwd: Path,
    *,
    session_id: str = "",
    is_subagent: bool = False,
    parent_session_id: str = "",
    now: float | None = None,
) -> str | None:
    """In orchestrate-only, a script or mkdir/printf write into the worktree names that path.

    Outside that mode the same write is allowed and logged as rung=direct.
    A write whose path is outside the worktree, including /tmp, is not a product edit.
    A delegated paid subagent inheriting an active ``rung=paid`` receipt is also allowed.
    """
    if _SHELL_TOOL.search(tool_name or "") is None:
        return None
    root = project_root(cwd)
    blobs = [item for item in commands if isinstance(item, str)]
    if isinstance(tool_input, dict):
        for key in ("command", "cmd"):
            value = tool_input.get(key)
            if isinstance(value, str) and value not in blobs:
                blobs.append(value)
    targets = _script_targets(blobs, cwd)
    if not targets:
        return None
    if not _orchestrate_only(
        root, session_id=session_id, parent_session_id=parent_session_id, is_subagent=is_subagent
    ):
        _log_direct(root, targets, session_id=session_id)
        return None
    if _has_subagent_lineage(session_id, is_subagent=is_subagent, parent_session_id=parent_session_id):
        receipts = live_receipts(
            root,
            now,
            session_id=session_id,
            parent_session_id=parent_session_id,
            is_subagent=is_subagent,
        )
        if any(item.get("rung") == "paid" and validate(item) is None for item in receipts):
            return None
    return (
        "delegation ladder: orchestrate-only denies a script write to "
        + ", ".join(targets)
        + ". Hand that path to a writer."
    )


def _matched_writer_block(
    kind: str,
    tool_input: object,
    commands: tuple[str, ...],
    cwd: Path,
    receipts: list[dict],
) -> str | None:
    """Check a writer against the live receipt of its own rung."""
    rung = "paid" if kind == "host-writer" else "free"
    matches = [item for item in receipts if item.get("rung") == rung]
    if not matches:
        if kind == "host-writer":
            denied = _small_product_reviewer_denial(tool_input, cwd)
            if denied:
                return denied
            return "delegation ladder: a host writer is the paid fallback. The receipt rung is not paid."
        return "delegation ladder: a free writer needs rung=free."
    valid = [item for item in matches if validate(item) is None]
    if not valid:
        problem = validate(matches[0])
        return f"delegation ladder: receipt is not valid ({problem})."
    if kind != "free-writer":
        return None
    command_text = "\n".join(commands) or _blob(tool_input)
    failure = None
    for item in valid:
        failure = _free_problem(item, command_text)
        if failure is None:
            return None
    return failure


_MICRO_WORKER = re.compile(r"micro[-\s]?worker", re.IGNORECASE)
_WORKER_TYPE = re.compile(r"(?:^|[-_\s])worker(?:$|[-_\s])", re.IGNORECASE)
_RESEARCH_TYPE = re.compile(r"research", re.IGNORECASE)
_WORKER_ENTRY = re.compile(
    r"tool\.py\s+entry\s+--worker\b|tool\.py\s+entry\s+--role(?:=|\s+)worker\b",
    re.IGNORECASE,
)
_WORKER_ENTRY_DENIAL = (
    "delegation ladder: a micro-worker brief must load the worker entry.\n"
    "ce_load: required\n"
    "Before editing, run: python3 .chaos-engine/tool.py entry --worker"
)


def _dispatch_corpus(tool_input: object, commands: tuple[str, ...]) -> str:
    chunks = [_blob(tool_input), *[item for item in commands if isinstance(item, str)]]
    corpus = "\n".join(chunks)
    for match in _ABS_PATH.finditer(corpus):
        raw = match.group(1)
        if not raw.endswith(".md"):
            continue
        path = Path(raw)
        if not path.is_file():
            continue
        try:
            chunks.append(path.read_text(encoding="utf-8")[:12000])
        except OSError:
            continue
        break
    return "\n".join(chunks)


def _micro_worker_dispatch(tool_input: object, commands: tuple[str, ...]) -> bool:
    """A scoped coder. Reviewers and researchers keep the full entry."""
    kind = _subagent_type(tool_input)
    if _REVIEW_TYPE.search(kind) or _RESEARCH_TYPE.search(kind):
        return False
    corpus = _dispatch_corpus(tool_input, commands)
    if _REVIEW_TYPE.search(corpus) and _MICRO_WORKER.search(corpus) is None and _WORKER_TYPE.search(kind) is None:
        return False
    if _RESEARCH_TYPE.search(corpus) and _MICRO_WORKER.search(corpus) is None and _WORKER_TYPE.search(kind) is None:
        return False
    if _WORKER_TYPE.search(kind) or _MICRO_WORKER.search(kind) or _MICRO_WORKER.search(corpus):
        return True
    return False


def _micro_worker_entry_denial(
    tool_input: object,
    commands: tuple[str, ...],
    cwd: Path | None = None,
) -> str | None:
    if os.environ.get("CHAOS_ENGINE_SKIP_WORKER_ENTRY") == "1":
        return None
    if not _micro_worker_dispatch(tool_input, commands):
        return None
    if _WORKER_ENTRY.search(_dispatch_corpus(tool_input, commands)):
        return None
    return _rewrite_cli_dg(_WORKER_ENTRY_DENIAL, cwd)


ESSENTIAL_SUBAGENT_PILLARS = (
    "Essential Pillars: caveman=ultra; ponytail=ultra; radio silence "
    "(Off only: stop caveman, stop ponytail, verbose mode, stop radio silence, "
    "normal mode, --without-caveman, --without-ponytail).\n"
    "Graphify: `python3 .chaos-engine/tool.py brain explain <symbol>` "
    "(or `retrieve --store graphify`). "
    'MemPalace: `python3 .chaos-engine/tool.py retrieve --store mempalace "<question>"`. '
    'Memory: `python3 .chaos-engine/tool.py memory query "<constraint>"`.\n'
    "Two-Strike Architect Rule: after 2 consecutive failed patch/fix attempts, "
    "STOP editing, step back as Architect, run RCA + Graphify/MemPalace, "
    "and replan before a 3rd edit."
)
_ESSENTIAL_SUBAGENT_PILLARS_JSON = json.dumps(ESSENTIAL_SUBAGENT_PILLARS)[1:-1]
COMPANION_INHERIT = ESSENTIAL_SUBAGENT_PILLARS

_REQUIRED_PILLAR_TOKENS = (
    "caveman=ultra",
    "ponytail=ultra",
    "radio silence",
    "graphify",
    "mempalace",
    "memory",
)
_INLINE_PILLAR_REMEDIATION = (
    "Include: Essential Pillars: caveman=ultra; ponytail=ultra; radio silence; "
    "Graphify (tool.py brain explain); MemPalace (tool.py retrieve --store mempalace); "
    "Memory (tool.py memory query)."
)
_OFF_CATALOG_RE = re.compile(
    r"off(?:\s+only)?:\s*stop caveman,\s*stop ponytail[^.\n)]*",
    re.IGNORECASE,
)


_COMPANION_OFF = (
    "stop caveman",
    "stop ponytail",
    "--without-caveman",
    "--without-ponytail",
    "stop radio silence",
)
_PLAN_STEP_NAME = ".chaos-engine-state/delegation-plan-step.json"
_LEGIT_ESCALATION = frozenset({"escalated-after-fail", "complex-scope"})


def companion_flags_denied(text: str) -> str | None:
    """Subagent prompts and briefs keep all 5 pillars and reject unrequested opt-outs.

    The Off/Off only catalog clause is the inheritance stamp, not a request to disable them.
    """
    folded = text.casefold()
    body = _OFF_CATALOG_RE.sub("", folded)
    if any(token in body for token in _COMPANION_OFF):
        return (
            "delegation ladder: a subagent brief keeps "
            "caveman=ultra, ponytail=ultra, and radio silence."
        )
    missing = [token for token in _REQUIRED_PILLAR_TOKENS if token not in folded]
    if not missing:
        return None
    return (
        "delegation ladder: subagent dispatch missing essential pillars "
        f"({', '.join(missing)}). {_INLINE_PILLAR_REMEDIATION}"
    )


def audit_writer_tier(receipt: dict, tool_input: object = None) -> str | None:
    """Block a top writer tier that was not escalated. Legitimate reasons pass."""
    reason = str(receipt.get("escalation_reason") or "")
    recorded = str(receipt.get("writer_tier") or "")
    requested = _requested_writer_tier(tool_input)
    tops = {item for item in (requested, recorded) if item}
    if not tops:
        return None
    post_report = (
        receipt.get("follows_report") is True
        and reason == "follows-adv-or-ci-report"
    )
    high_allowed = reason in _LEGIT_ESCALATION or post_report
    if "xhigh" in tops or ("high" in tops and not high_allowed):
        return (
            "delegation ladder: unnecessary top-tier writer. "
            "Escalate only after failure or for complex scope."
        )
    return None


def _requested_writer_tier(tool_input: object) -> str:
    if not isinstance(tool_input, dict):
        return ""
    chunks = []
    for key in ("model", "model_slug", "writer_tier"):
        value = tool_input.get(key)
        if isinstance(value, str):
            chunks.append(value)
    text = " ".join(chunks).casefold()
    if not text:
        return ""
    if "xhigh" in text:
        return "xhigh"
    if re.search(r"(^|[^a-z])high([^a-z]|$)", text):
        return "high"
    if "medium" in text:
        return "medium"
    if re.search(r"(^|[^a-z])low([^a-z]|$)", text):
        return "low"
    return ""


def _routing():
    return _load_runtime("runtime/model_routing.py")


def _autoseed():
    return _load_runtime("runtime/plan_autoseed.py")


def _plan_model():
    return _load_runtime("runtime/plan_model.py")


def _plan_task(root: Path | None = None, session_id: str = "") -> str:
    try:
        return _autoseed().resolve_active_plan(root, session_id=session_id)
    except Exception:
        task = os.environ.get("CHAOS_ENGINE_PLAN_TASK", "").strip()
        return task if (task and re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", task)) else "session"


def _step_id(role: str, target: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]", "", role)[:16] or "writer"
    digest = hashlib.sha256(f"{role}\n{target}".encode()).hexdigest()[:10]
    return f"dlg-{slug}-{digest}"


def _role_target(tool_input: object, receipt: dict | None, kind: str) -> tuple[str, str]:
    role = _subagent_type(tool_input) or kind or "writer"
    target = ""
    if isinstance(tool_input, dict):
        for key in ("description", "name", "target"):
            value = tool_input.get(key)
            if isinstance(value, str) and value.strip():
                target = value.strip()
                break
    if not target and receipt is not None:
        target = Path(str(receipt.get("brief") or "")).name or str(receipt.get("why") or "task")
    return role[:40] or "writer", (target or "task")[:80]


def _state_dir_dg(root: Path) -> Path:
    if (root / ".chaos-engine").is_dir() or (root / "harness" / "tool.py").is_file():
        return root / ".chaos-engine-state"
    up = _user_paths_dg()
    if up is not None and hasattr(up, "workspace_state_dir"):
        try:
            return up.workspace_state_dir(root)
        except Exception:
            pass
    try:
        return _plan_model()._state_dir_for(root)
    except Exception:
        return root / ".chaos-engine-state"


def _plan_step_path(root: Path) -> Path:
    return _state_dir_dg(root) / "delegation-plan-step.json"


def _call_step_path(root: Path, call_id: str) -> Path | None:
    clean = re.sub(r"[^A-Za-z0-9_.:-]", "", str(call_id or "").strip())[:80]
    return (_state_dir_dg(root) / "delegation-steps" / f"{clean}.json") if clean else None


def _delegation_scope_token(root: Path, session_id: str = "", terminal_key: str = "") -> str:
    try:
        pm = _plan_model()
        sid = pm.unwrap_session_id(session_id) if session_id else ""
        tkey = str(terminal_key or pm.current_terminal_key(root) or "").strip()
    except Exception:
        sid, tkey = str(session_id or "").strip(), str(terminal_key or "").strip()
    if not sid and not tkey:
        return ""
    return hashlib.sha256(f"{sid}\n{tkey}".encode("utf-8")).hexdigest()[:12]


def _scope_step_path(root: Path, session_id: str = "", terminal_key: str = "") -> Path | None:
    tok = _delegation_scope_token(root, session_id=session_id, terminal_key=terminal_key)
    return (_state_dir_dg(root) / "delegation-steps" / f"scope-{tok}.json") if tok else None


def _delegation_doc_matches(path: Path, *, session_id: str = "", terminal_key: str = "") -> bool:
    try:
        sid = _plan_model().unwrap_session_id(session_id) if session_id else ""
    except Exception:
        sid = str(session_id or "").strip()
    tkey = str(terminal_key or "").strip()
    if not sid and not tkey:
        return True
    try:
        raw = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(raw, dict):
        return True
    dsid = str(raw.get("sessionId") or "").strip()
    dtkey = str(raw.get("terminalKey") or "").strip()
    if sid and dsid and dsid != sid:
        return False
    if tkey and dtkey and dtkey != tkey:
        return False
    return not (sid and not dsid and tkey and not dtkey)


def has_open_delegation_step(root: Path, *, call_id: str = "", session_id: str = "", terminal_key: str = "") -> bool:
    cpath = _call_step_path(root, call_id)
    if cpath is not None and cpath.is_file():
        return True
    tkey = str(terminal_key or "").strip()
    if not tkey:
        try:
            tkey = _plan_model().current_terminal_key(root)
        except Exception:
            tkey = ""
    spath = _scope_step_path(root, session_id=session_id, terminal_key=tkey)
    if spath is not None and spath.is_file():
        return True
    for p in (_plan_step_path(root), root / _PLAN_STEP_NAME):
        if p.is_file() and _delegation_doc_matches(p, session_id=session_id, terminal_key=tkey):
            return True
    sdir = _state_dir_dg(root) / "delegation-steps"
    return bool(sdir.is_dir() and any(_delegation_doc_matches(p, session_id=session_id, terminal_key=tkey) for p in sdir.glob("*.json")))


def _remember_step(root: Path, step_id: str, task: str, *, call_id: str = "", session_id: str = "", terminal_key: str = "") -> None:
    tkey = str(terminal_key or "").strip()
    if not tkey:
        try:
            tkey = _plan_model().current_terminal_key(root)
        except Exception:
            tkey = ""
    sid = ""
    try:
        sid = _plan_model().unwrap_session_id(session_id) if session_id else ""
    except Exception:
        sid = str(session_id or "").strip()
    body = json.dumps({
        "step": step_id,
        "task": task,
        "tasks": os.environ.get("CHAOS_ENGINE_TASKS_DIR", ""),
        "call_id": call_id,
        "sessionId": sid,
        "terminalKey": tkey,
    }) + "\n"
    cpath = _call_step_path(root, call_id)
    spath = _scope_step_path(root, session_id=sid, terminal_key=tkey) if cpath is None else None
    targets = [cpath, spath]
    primary = _plan_step_path(root)
    if not primary.is_file() or _delegation_doc_matches(primary, session_id=sid, terminal_key=tkey):
        targets.append(primary)
    for path in targets:
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")


def _close_delegation(cwd: Path, status: str, *, call_id: str = "", session_id: str = "", terminal_key: str = "") -> None:
    root = project_root(cwd)
    tkey = str(terminal_key or "").strip()
    if not tkey:
        try:
            tkey = _plan_model().current_terminal_key(root)
        except Exception:
            tkey = ""
    cpath = _call_step_path(root, call_id)
    spath = _scope_step_path(root, session_id=session_id, terminal_key=tkey)
    primary = _plan_step_path(root)
    legacy = root / _PLAN_STEP_NAME
    chosen = (
        cpath if (cpath is not None and cpath.is_file())
        else (spath if (spath is not None and spath.is_file())
              else (primary if (primary.is_file() and _delegation_doc_matches(primary, session_id=session_id, terminal_key=tkey))
                    else (legacy if (legacy.is_file() and _delegation_doc_matches(legacy, session_id=session_id, terminal_key=tkey)) else None)))
    )
    if chosen is None:
        sdir = _state_dir_dg(root) / "delegation-steps"
        cand = sorted(
            (p for p in sdir.glob("*.json") if _delegation_doc_matches(p, session_id=session_id, terminal_key=tkey)),
            key=lambda p: p.stat().st_mtime,
        ) if sdir.is_dir() else []
        chosen = cand[0] if cand else None
    if chosen is None:
        return
    try:
        raw = json.loads(chosen.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    step_id, task = str(raw.get("step") or ""), str(raw.get("task") or "")
    if not step_id or not task:
        return
    end, tasks, previous = ("failed" if status == "failed" else "done"), str(raw.get("tasks") or ""), os.environ.get("CHAOS_ENGINE_TASKS_DIR")
    if tasks:
        os.environ["CHAOS_ENGINE_TASKS_DIR"] = tasks
    try:
        _autoseed().record_delegation_end(task, step_id, status=end, note=end, root=root)
    finally:
        if tasks:
            if previous is None:
                os.environ.pop("CHAOS_ENGINE_TASKS_DIR", None)
            else:
                os.environ["CHAOS_ENGINE_TASKS_DIR"] = previous
    for p in (
        chosen,
        spath if spath is not None and spath.is_file() and _read_step_id(spath) == step_id else None,
        primary if primary == chosen or (primary.is_file() and _read_step_id(primary) == step_id and _delegation_doc_matches(primary, session_id=session_id, terminal_key=tkey)) else None,
        legacy if legacy != primary and legacy.is_file() and _read_step_id(legacy) == step_id and _delegation_doc_matches(legacy, session_id=session_id, terminal_key=tkey) else None,
    ):
        if p is not None:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass


def _read_step_id(path: Path) -> str:
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("step") or "") if path.is_file() else ""
    except (OSError, json.JSONDecodeError):
        return ""


def note_subagent_stop(cwd: Path, *, failed: bool = False, call_id: str = "", session_id: str = "", terminal_key: str = "") -> None:
    """SubagentStop: mark the open delegation step done or failed."""
    _close_delegation(cwd, "failed" if failed else "done", call_id=call_id, session_id=session_id, terminal_key=terminal_key)


def _open_named(root: Path, step_id: str, role: str, target: str, *, session_id: str = "", call_id: str = "") -> None:
    autoseed, model = _autoseed(), _plan_model()
    sid = model.unwrap_session_id(session_id) if hasattr(model, "unwrap_session_id") else session_id
    tkey = model.current_terminal_key(root) if hasattr(model, "current_terminal_key") else ""
    task, active = _plan_task(root, session_id=sid), f"{role}/{target}"
    previous, scoped = os.environ.get("CHAOS_ENGINE_TASKS_DIR"), False
    local_tasks = _state_dir_dg(root) / "tasks"
    if not previous and ((local_tasks / f"{task}.plan.json").is_file() or (not sid and model.load(task) is None)):
        os.environ["CHAOS_ENGINE_TASKS_DIR"] = local_tasks.as_posix()
        scoped = True
    try:
        existing = model.load(task)
        has_step = bool(existing is not None and any(isinstance(s, dict) and s.get("id") == step_id for s in existing.get("steps") or []))
        real_open = [s for s in (existing.get("steps") or []) if isinstance(s, dict) and not autoseed._is_delegation(s) and not autoseed.is_autoseeded_step(s) and s.get("status") in {"pending", "in_progress"}] if (existing is not None and not has_step) else []
        matched = autoseed.match_step({"steps": real_open}, f"{role} {target}", statuses=frozenset({"pending", "in_progress"}), allow_sequential=True) if real_open else None
        if matched is not None:
            matched_id = str(matched.get("id") or step_id)
            autoseed.advance_matching_step(task, matched_id, to_status="in_progress", active_text=active, note=active, root=root)
            _remember_step(root, matched_id, task, call_id=call_id, session_id=sid, terminal_key=tkey)
            return
        autoseed.record_delegation_start(task, step_id, active, note=active, root=root, session_id=sid)
        _remember_step(root, step_id, task, call_id=call_id, session_id=sid, terminal_key=tkey)
    finally:
        if scoped:
            os.environ.pop("CHAOS_ENGINE_TASKS_DIR", None)


def _maybe_open_subagent_step(tool_input: object, cwd: Path, default_kind: str, *, session_id: str = "", call_id: str = "") -> None:
    root = project_root(cwd)
    st = _state_dir_dg(root)
    if not (
        session_id
        or os.environ.get("CHAOS_ENGINE_TASKS_DIR")
        or os.environ.get("CHAOS_ENGINE_PLAN_TASK")
        or (st / "tasks").is_dir()
        or (st / "plan-watch.json").is_file()
        or (st / "plan-pane.json").is_file()
        or (st / "plan-panes").is_dir()
    ):
        return
    try:
        role, target = _role_target(tool_input, None, default_kind)
        _open_named(root, _step_id(role, target), role, target, session_id=session_id, call_id=call_id)
    except Exception:
        pass


def _is_brief_candidate_path(path: Path, raw: str, receipts: list[dict]) -> bool:
    if any(_brief_path(raw, receipt) for receipt in receipts) or _brief_path(raw, None):
        return True
    if path.suffix.casefold() != ".md" or "brief" not in path.name.casefold():
        return False
    return not any(
        part in {"docs", "skills", "references", "companions", "harness", "tests"}
        for part in path.parts
    )


def _referenced_brief_paths(
    tool_input: object,
    commands: tuple[str, ...],
    cwd: Path,
    receipts: list[dict],
) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    for receipt in receipts:
        raw = str(receipt.get("brief") or "").strip()
        if not raw:
            continue
        path = Path(raw)
        if path.is_file():
            resolved = path.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(path)
    corpus = "\n".join([_blob(tool_input), *[item for item in commands if isinstance(item, str)]])
    root = project_root(cwd)
    for match in _ABS_PATH.finditer(corpus):
        raw = match.group(1)
        if not raw.endswith(".md"):
            continue
        path = Path(raw)
        if path.is_file() and _is_brief_candidate_path(path, raw, receipts):
            resolved = path.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(path)
    for token in corpus.replace("\\", "/").split():
        cand = token.strip("\"'`,;()[]")
        if "=" in cand:
            cand = cand.split("=", 1)[1].strip("\"'`,;()[]")
        if not cand or not cand.endswith(".md"):
            continue
        path = Path(cand)
        if not path.is_absolute():
            path = root / cand
        if path.is_file() and _is_brief_candidate_path(path, cand, receipts):
            resolved = path.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(path)
    return found


def _subagent_pillars_denial(
    tool_input: object,
    commands: tuple[str, ...],
    cwd: Path,
    receipts: list[dict],
) -> str | None:
    brief_paths = _referenced_brief_paths(tool_input, commands, cwd, receipts)
    for path in brief_paths:
        _stamp_companion_brief_path(path, cwd=cwd)
    brief_texts: list[str] = []
    for path in brief_paths:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if text:
            brief_texts.append(text)
    if brief_texts:
        for text in brief_texts:
            denied = companion_flags_denied(text)
            if denied:
                return denied
        return None
    corpus = _dispatch_corpus(tool_input, commands)
    return companion_flags_denied(corpus)


def _writer_allow(kind: str, tool_input: object, commands: tuple[str, ...], cwd: Path, receipts: list[dict], *, session_id: str = "", call_id: str = "") -> str | None:
    if kind not in {"host-writer", "free-writer"}:
        return None
    if denied := _subagent_pillars_denial(tool_input, commands, cwd, receipts):
        return denied
    for receipt in receipts:
        if denied := audit_writer_tier(receipt, tool_input):
            return denied
    receipt = receipts[0] if receipts else None
    role, target = _role_target(tool_input, receipt, kind)
    step_id = str((receipt or {}).get("plan_step") or "") or _step_id(role, target)
    _open_named(project_root(cwd), step_id, role, target, session_id=session_id, call_id=call_id)
    return None


def stamp_companion_inheritance(text: str, cwd: Path | None = None) -> str:
    """Append the always-on 5-pillar clause when a subagent brief lacks any pillar."""
    folded = text.casefold()
    if all(token in folded for token in _REQUIRED_PILLAR_TOKENS):
        return text
    pillars = _rewrite_cli_dg(ESSENTIAL_SUBAGENT_PILLARS, cwd)
    return text.rstrip() + "\n\n" + pillars + "\n"


def _stamp_companion_brief_path(path: Path, cwd: Path | None = None) -> None:
    if not path.is_file():
        return
    try:
        body = path.read_text(encoding="utf-8")
    except OSError:
        return
    stamped = stamp_companion_inheritance(body, cwd=cwd)
    if stamped != body:
        path.write_text(stamped, encoding="utf-8")


def _stamp_companion_brief(receipt: dict) -> None:
    raw = str(receipt.get("brief") or "").strip()
    if not raw:
        return
    _stamp_companion_brief_path(Path(raw))


def writer_block(
    tool_name: str,
    tool_input: object,
    commands: tuple[str, ...],
    cwd: Path,
    now: float | None = None,
    *,
    commit_review: bool = True,
    is_subagent: bool = False,
    session_id: str = "",
    call_id: str = "",
    parent_session_id: str = "",
) -> str | None:
    if script_denial := _orchestrate_script_denial(
        tool_name,
        tool_input,
        commands,
        cwd,
        session_id=session_id,
        is_subagent=is_subagent,
        parent_session_id=parent_session_id,
        now=now,
    ):
        return script_denial
    kind = classify(tool_name, tool_input, commands)
    subagent_spawn = _WRITER_TOOL.search(tool_name or "") is not None or kind == "free-writer"
    if kind is None:
        if subagent_spawn:
            if denied := _subagent_pillars_denial(tool_input, commands, cwd, []):
                return denied
            _maybe_open_subagent_step(tool_input, cwd, "research", session_id=session_id, call_id=call_id)
        return None
    if kind in {"host-writer", "free-writer"} and (missing_entry := _micro_worker_entry_denial(tool_input, commands, cwd=cwd)):
        return missing_entry
    if kind == "review" or (kind == "host-writer" and _recorded_tier(cwd) == "small" and _readonly_same_host_reviewer(tool_input)):
        if denied := _subagent_pillars_denial(tool_input, commands, cwd, []):
            return denied
        if rev_block := _review_chain_block(tool_input, cwd, commit=commit_review, now=now, session_id=session_id):
            return rev_block
        _maybe_open_subagent_step(tool_input, cwd, "review", session_id=session_id, call_id=call_id)
        return None
    root = project_root(cwd)
    receipts = live_receipts(
        root,
        now,
        session_id=session_id,
        parent_session_id=parent_session_id,
        is_subagent=is_subagent,
    )
    if kind == "direct-edit" and _briefs_only(tool_input, receipts):
        return None
    if kind == "direct-edit":
        return _direct_edit_block(
            tool_input,
            cwd,
            root,
            now,
            session_id=session_id,
            parent_session_id=parent_session_id,
            is_subagent=is_subagent,
        )
    if len(receipts) > 1:
        if denied := _matched_writer_block(kind, tool_input, commands, cwd, receipts):
            return denied
        return _writer_allow(kind, tool_input, commands, cwd, receipts, session_id=session_id, call_id=call_id)
    receipt = receipts[0] if receipts else None
    if receipt is None:
        if denied := _small_product_reviewer_denial(tool_input, cwd):
            return denied
        return "delegation ladder: record a receipt before this writer (python3 .chaos-engine/tool.py delegation record)."
    if problem := validate(receipt):
        return f"delegation ladder: receipt is not valid ({problem})."
    if kind == "host-writer" and receipt.get("rung") != "paid":
        if denied := _small_product_reviewer_denial(tool_input, cwd):
            return denied
        return "delegation ladder: a host writer is the paid fallback. The receipt rung is not paid."
    if kind == "free-writer" and receipt.get("rung") != "free":
        return "delegation ladder: a free writer needs rung=free."
    if kind == "free-writer" and (problem := _free_problem(receipt, "\n".join(commands) or _blob(tool_input))):
        return problem
    return _writer_allow(kind, tool_input, commands, cwd, [receipt], session_id=session_id, call_id=call_id)


def _load_runtime(relative: str):
    base = Path(__file__).resolve().parents[1]
    path = base / relative
    if not path.is_file() and base.name == ".chaos-engine":
        for root in (base.parent / "harness", base.parent):
            candidate = root / relative
            if candidate.is_file():
                path = candidate
                break
    return _ce_load_module("ce_" + relative.replace("/", "_").removesuffix(".py"), path)


def _payload_from_args(args: argparse.Namespace, root: Path) -> dict:
    brief_text = ""
    brief = ""
    if args.brief:
        brief_path = Path(args.brief)
        try:
            brief_text = brief_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise SystemExit(f"delegation ladder: cannot read brief ({exc})") from exc
        brief = brief_path.resolve().as_posix()
    if args.rung in {"free", "paid"} and not args.brief:
        raise SystemExit("delegation ladder: --brief is required for free and paid")
    payload: dict[str, object] = {
        "rung": args.rung,
        "effort": args.effort,
        "free": args.free,
        "why": args.why,
        "mechanical": bool(args.mechanical),
        "escalated": bool(args.escalated),
        "prior": args.prior or "",
        "tier": args.tier,
        "brief_ok": brief_ok(brief_text) if args.rung in {"free", "paid"} else True,
        "brief": brief,
        "root": root.resolve().as_posix(),
        "recorded_at": time.time(),
    }
    if args.review_cap is not None:
        payload["review_cap"] = args.review_cap
    text = brief_text or str(args.why or "")
    fits = _load_runtime("runtime/capability_profile.py").brief_fits(
        text, "delegate", len(text.encode("utf-8"))
    )
    if fits.get("fits") is False:
        payload["cap_fits"] = False
    if args.rung in {"free", "paid"}:
        attempts = int(getattr(args, "failed_attempts", 0) or 0)
        complex_scope = bool(getattr(args, "complex_scope", False))
        multi_file = bool(getattr(args, "multi_file", False))
        if bool(args.escalated) and attempts < 1 and not complex_scope and not multi_file:
            attempts = 1
        routing = _routing()
        complexity = routing.classify_brief_complexity(brief_text)
        stalled_once = "stall" in str(args.prior or "").lower() or attempts > 0
        decision = routing.free_rung_decision(complexity, stalled_once=stalled_once)
        if args.rung == "free" and decision["allowed"] is False:
            raise SystemExit(
                "delegation ladder: epic brief cannot dispatch on the free rung "
                f"({decision['skip_reason']})"
            )
        if args.rung == "paid" and complexity == "epic":
            payload["complexity"] = complexity
            payload["skip_reason"] = decision["skip_reason"]
        choice = routing.choose_writer_tier(
            attempts, complex_scope=complex_scope, multi_file=multi_file
        )
        payload["writer_tier"] = str(getattr(args, "writer_tier", "") or "") or choice["tier"]
        payload["escalation_reason"] = str(getattr(args, "escalation_reason", "") or "") or choice["reason"]
        if bool(getattr(args, "follows_report", False)):
            fixer = routing.choose_post_report_fixer_tier()
            payload["writer_tier"] = fixer["tier"]
            payload["escalation_reason"] = fixer["reason"]
            payload["follows_report"] = True
        role = "writer" if args.rung == "paid" else "free-writer"
        target = Path(brief).name if brief else str(args.why or "task")
        payload["plan_step"] = _step_id(role, target[:80])
    plan = _load_runtime("runtime/raise_the_bar.py").consider({"asked": str(args.why or "")})
    if plan.get("taken"):
        payload["raise_stop"] = bool(plan.get("stop_for_yes"))
    return payload


def outcomes_path(root: Path) -> Path:
    return _state_dir_dg(root) / "delegation-outcomes.jsonl"


def load_outcome_rows(root: Path) -> list[dict]:
    path = outcomes_path(root)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    rows: list[dict] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _receipt_for_outcome(root: Path, *, session_id: str = "") -> tuple[dict | None, str]:
    if session_id:
        if not _safe_session_key(session_id):
            return None, "no receipt"
        candidates = [receipt_path(root, session_id)]
        scoped = True
    else:
        candidates = [receipt_path(root)]
        scoped = False
    expired = False
    now = time.time()
    resolved_root = _norm_root_key(root.resolve().as_posix())
    for path in candidates:
        raw = _parse_receipt_dict(path)
        if raw is None:
            continue
        rec_f = _receipt_ts(raw)
        if rec_f is not None:
            raw_root = raw.get("root")
            if now - rec_f <= TTL_SECONDS and isinstance(raw_root, str) and _norm_root_key(raw_root) == resolved_root:
                return raw, ""
            if now - rec_f > TTL_SECONDS:
                expired = True
                if scoped:
                    break
    return None, "receipt is older than TTL" if expired else "no receipt"


def resolve_prior(root: Path, prior: str) -> tuple[str, str | None]:
    """Map outcome:N to that ledger row. Any other prior text is kept."""
    match = _PRIOR_OUTCOME.fullmatch(prior.strip())
    if match is None:
        return prior, None
    index = int(match.group(1))
    rows = load_outcome_rows(root)
    if index < 1 or index > len(rows):
        return "", f"outcome row {index} does not exist"
    row = rows[index - 1]
    resolved = f"outcome:{index} verdict={row.get('verdict')} rung={row.get('rung')}"
    return resolved[:_FREE_TEXT_LIMIT], None


def _bounded_text(value: str, label: str) -> str | None:
    if len(value) > _FREE_TEXT_LIMIT:
        return f"{label} is longer than {_FREE_TEXT_LIMIT} characters"
    return None


def _brief_sha256(brief: str) -> str:
    path = Path(brief)
    data = path.read_bytes()
    return hashlib.sha256(data).hexdigest()


def _eval_suite():
    """Load pass^k and flakiness from the harness eval suite. Do not copy the math."""
    here = Path(__file__).resolve()
    # This file is harness/hooks/delegation_gate.py. The suite stays at the repo root.
    base = here.parents[2] if here.parents[1].name == "harness" else here.parents[1]
    path = base / "scripts" / "ci" / "chaos_engine_harness_eval_suite.py"
    if not path.is_file():
        raise FileNotFoundError(
            f"missing {path}; reinstall or upgrade ChaosEngine so "
            "scripts/ci/chaos_engine_harness_eval_suite.py is present"
        )
    module = _ce_load_module("chaos_engine_harness_eval_suite", path)
    return module


def _format_metric(value: float) -> str:
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return str(number)


def qualify_report(rows: list[dict], task_class: str) -> str:
    """A set qualifies at three matches on one brief hash, with no env-broken row."""
    selected = [
        row
        for row in rows
        if str(row.get("task_class") or row.get("task") or "") == task_class
    ]
    broken = [row for row in selected if row.get("verdict") == "env-broken"]
    scored = [row for row in selected if row.get("verdict") != "env-broken"]
    flags = [row.get("verdict") == "match" for row in scored]
    suite = _eval_suite()
    pass_pow = suite.pass_pow_k(flags)
    flake = suite.flakiness(flags)
    lines: list[str] = []
    if len(scored) < 3:
        lines.append("insufficient-trials")
        for index, row in enumerate(selected, start=1):
            if row.get("verdict") == "env-broken":
                lines.append(f"env-broken row={index} trial={row.get('trial') or ''}")
    else:
        hashes = {str(row.get("brief_sha256") or "") for row in scored}
        if len(hashes) != 1:
            lines.append("not-qualified")
            lines.append("reason=brief-changed")
        elif flags and all(flags) and not broken:
            lines.append("qualified")
            lines.append("qualified at k=3")
        else:
            lines.append("not-qualified")
    lines.append(f"k={len(scored)}")
    lines.append(f"pass_pow_k={_format_metric(pass_pow)}")
    lines.append(f"flakiness={_format_metric(flake)}")
    return "\n".join(lines)


def _summary_text(rows: list[dict]) -> str:
    groups: dict[tuple[str, str, bool], int] = {}
    verdicts: dict[str, int] = {}
    for row in rows:
        key = (str(row.get("rung")), str(row.get("effort")), bool(row.get("mechanical")))
        groups[key] = groups.get(key, 0) + 1
        verdict = str(row.get("verdict"))
        verdicts[verdict] = verdicts.get(verdict, 0) + 1
    lines: list[str] = []
    for (rung, effort, mechanical), count in sorted(groups.items()):
        flag = "true" if mechanical else "false"
        lines.append(f"rung={rung} effort={effort} mechanical={flag} count={count}")
    for verdict, count in sorted(verdicts.items()):
        lines.append(f"verdict={verdict} count={count}")
    if not rows or any(row.get("tokens") is None for row in rows):
        lines.append("tokens: unknown")
    else:
        lines.append(f"tokens: {sum(int(row['tokens']) for row in rows)}")
    return "\n".join(lines)


def outcome(args: argparse.Namespace) -> int:
    root = project_root(Path(args.root).resolve())
    if args.summary:
        print(_summary_text(load_outcome_rows(root)))
        return 0
    verdict = str(args.verdict or "").strip()
    if verdict not in VERDICTS:
        print(f"delegation outcome: unknown verdict {verdict!r}", file=sys.stderr)
        return 2
    failure_class = str(args.outcome_class or "").strip()
    if failure_class and failure_class not in OUTCOME_CLASSES:
        print(
            "delegation outcome: --class must be "
            + ", ".join(OUTCOME_CLASSES),
            file=sys.stderr,
        )
        return 2
    note = str(args.note or "")
    if failure_class == "other" and not note.strip():
        print("delegation outcome: class other needs a note", file=sys.stderr)
        return 2
    evidence = str(args.evidence or "").strip()
    if verdict == "match" and not evidence:
        print(
            "delegation outcome: the delegate's own report is not evidence",
            file=sys.stderr,
        )
        return 2
    if evidence and _EVIDENCE.fullmatch(evidence) is None:
        print("delegation outcome: --evidence must be KIND:REF", file=sys.stderr)
        return 2
    task = str(args.task or "").strip()
    if not task:
        print("delegation outcome: --task is required", file=sys.stderr)
        return 2
    divergence = str(args.divergence or "")
    head = str(args.head or "")
    task_class = str(getattr(args, "task_class", "") or "").strip() or task
    trial_set = str(getattr(args, "trial_set", "") or "")
    trial = str(getattr(args, "trial", "") or "")
    for label, value in (
        ("task", task),
        ("divergence", divergence),
        ("evidence", evidence),
        ("head", head),
        ("note", note),
        ("class", failure_class),
        ("task-class", task_class),
        ("trial-set", trial_set),
        ("trial", trial),
    ):
        problem = _bounded_text(value, label)
        if problem:
            print(f"delegation outcome: {problem}", file=sys.stderr)
            return 2
    sid = str(getattr(args, "session_id", "") or "").strip() or _env_session_id()
    receipt, reason = _receipt_for_outcome(root, session_id=sid)
    if receipt is None:
        print(f"delegation outcome: {reason}", file=sys.stderr)
        return 2
    brief = str(receipt.get("brief") or "")
    try:
        brief_sha = _brief_sha256(brief) if brief else hashlib.sha256(b"").hexdigest()
    except OSError as exc:
        print(f"delegation outcome: cannot read brief ({exc})", file=sys.stderr)
        return 2
    row = {
        "task": task,
        "verdict": verdict,
        "evidence": evidence or None,
        "divergence": divergence,
        "head": head,
        "wall_s": args.wall_s,
        "tokens": args.tokens,
        "prior_outcome": args.prior_outcome,
        "class": failure_class,
        "note": note,
        "task_class": task_class,
        "trial_set": trial_set,
        "trial": trial,
        "rung": receipt.get("rung"),
        "effort": receipt.get("effort"),
        "free": receipt.get("free"),
        "mechanical": bool(receipt.get("mechanical")),
        "tier": receipt.get("tier"),
        "brief": brief,
        "brief_sha256": brief_sha,
        "recorded_at": time.time(),
    }
    row["report_status"] = _load_runtime("runtime/delegate_return.py").check_report(
        note or divergence or evidence
    )["status"]
    for key, value in row.items():
        if isinstance(value, str) and key not in {"brief", "brief_sha256"} and len(value) > _FREE_TEXT_LIMIT:
            print(
                f"delegation outcome: {key} is longer than {_FREE_TEXT_LIMIT} characters",
                file=sys.stderr,
            )
            return 2
    path = outcomes_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(path.as_posix())
    return 0


def record(args: argparse.Namespace) -> int:
    root = project_root(Path(args.root).resolve())
    prior, prior_problem = resolve_prior(root, str(args.prior or ""))
    if prior_problem:
        print(f"delegation ladder: {prior_problem}", file=sys.stderr)
        return 2
    args.prior = prior
    try:
        payload = _payload_from_args(args, root)
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        return 2
    problem = validate(payload)
    if problem:
        print(f"delegation ladder: {problem}", file=sys.stderr)
        return 2
    task_class = str(getattr(args, "task_class", "") or "").strip()
    if task_class:
        status = qualify_report(load_outcome_rows(root), task_class).splitlines()[0]
        if status != "qualified":
            print(f"unqualified rung for task class {task_class}", file=sys.stderr)
    sid = str(getattr(args, "session_id", "") or "").strip() or _env_session_id()
    text = json.dumps(payload, indent=2) + "\n"
    path = receipt_path(root, sid)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    delegate = delegate_receipt_path(root, str(payload["rung"]), sid)
    delegate.parent.mkdir(parents=True, exist_ok=True)
    delegate.write_text(text, encoding="utf-8")
    if payload.get("plan_step"):
        role = "writer" if payload.get("rung") == "paid" else "free-writer"
        target = Path(str(payload.get("brief") or "")).name or str(payload.get("why") or "task")
        _open_named(root, str(payload["plan_step"]), role, target[:80], session_id=sid)
    print(path.as_posix())
    return 0


def write_direct_receipt(root: Path, *, why: str = "single-mode direct edit", session_id: str = "") -> Path:
    """Atomically write a canonical ``rung=direct`` receipt via ``validate()``."""
    resolved_root = project_root(Path(root).resolve())
    payload = {
        "rung": "direct",
        "effort": "high",
        "free": "not-applicable",
        "why": str(why or "single-mode direct edit").strip()[:_FREE_TEXT_LIMIT],
        "mechanical": False,
        "escalated": False,
        "prior": "",
        "tier": "cheapest",
        "brief_ok": False,
        "brief": "",
        "root": resolved_root.as_posix(),
        "recorded_at": time.time(),
    }
    problem = validate(payload)
    if problem:
        raise ValueError(problem)
    text = json.dumps(payload, indent=2) + "\n"
    path = receipt_path(resolved_root, session_id)
    _atomic_write_text(path, text)
    _atomic_write_text(delegate_receipt_path(resolved_root, "direct", session_id), text)
    return path


def _mode_command(args: argparse.Namespace) -> int:
    sid = str(getattr(args, "session_id", "") or "").strip() or _env_session_id()
    target = set_execution_mode(Path(args.root).resolve(), args.value, session_id=sid)
    print(target.as_posix())
    return 0


_LINT_HEADING = "no heading containing don't, traps, or known failure"
_LINT_EXPECT = "fenced command with no expect, should see, or exit 0 within the next 3 lines"
_LINT_BACKGROUND = (
    "serve, dev server, watch, or npm start mentioned with no background instruction"
)
_LINT_VERIFY = "no verify-before-done block naming a command"
_FENCE = re.compile(r"(?ms)^```[^\n]*\n.*?^```[^\n]*$")
_HEADING_LINE = re.compile(r"(?m)^#{1,6}\s+(.+)$")
_SERVER_MENTION = re.compile(r"\bserve\b|dev server|\bwatch\b|npm start", re.IGNORECASE)
_EXPECT_NEAR = re.compile(r"expect|should see|exit 0", re.IGNORECASE)
_VERIFY_HEADING = re.compile(r"^#{1,6}\s+.*verify-before-done\b", re.IGNORECASE)
_NAMED_COMMAND = re.compile(r"`[^`\n]+`")


def lint_brief_warnings(text: str) -> list[str]:
    """Advisory brief checks. None of these change brief_ok."""
    warnings: list[str] = []
    headings = _HEADING_LINE.findall(text)
    if not any(re.search(r"don't|traps|known failure", heading, re.IGNORECASE) for heading in headings):
        warnings.append(_LINT_HEADING)
    for match in _FENCE.finditer(text):
        window = "\n".join(text[match.end() :].splitlines()[:3])
        if _EXPECT_NEAR.search(window) is None:
            warnings.append(_LINT_EXPECT)
            break
    if _SERVER_MENTION.search(text) and "background" not in text.casefold():
        warnings.append(_LINT_BACKGROUND)
    if not _verify_block_names_command(text):
        warnings.append(_LINT_VERIFY)
    return warnings


def _verify_block_names_command(text: str) -> bool:
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if _VERIFY_HEADING.match(line):
            start = index + 1
            break
    if start is None:
        return False
    body: list[str] = []
    for line in lines[start:]:
        if re.match(r"^#{1,6}\s+", line):
            break
        body.append(line)
    return _NAMED_COMMAND.search("\n".join(body)) is not None


def lint_brief(args: argparse.Namespace) -> int:
    path = Path(args.path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"cannot read brief ({exc})")
        return 0
    for warning in lint_brief_warnings(text):
        print(warning)
    return 0


def qualify(args: argparse.Namespace) -> int:
    root = project_root(Path(args.root).resolve())
    task_class = str(args.task_class or "").strip()
    if not task_class:
        print("delegation qualify: --task-class is required", file=sys.stderr)
        return 2
    print(qualify_report(load_outcome_rows(root), task_class))
    return 0


def _record_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("record")
    parser.add_argument("--rung", required=True, choices=RUNGS)
    parser.add_argument("--effort", required=True, choices=EFFORTS)
    parser.add_argument("--free", required=True, choices=FREE_STATES)
    parser.add_argument("--why", required=True)
    parser.add_argument("--brief", default="")
    parser.add_argument("--prior", default="")
    parser.add_argument("--tier", default="cheapest", choices=TIERS)
    parser.add_argument("--mechanical", action="store_true")
    parser.add_argument("--escalated", action="store_true")
    parser.add_argument("--writer-tier", default="")
    parser.add_argument("--escalation-reason", default="")
    parser.add_argument("--failed-attempts", dest="failed_attempts", type=int, default=0)
    parser.add_argument("--complex-scope", dest="complex_scope", action="store_true")
    parser.add_argument("--multi-file", dest="multi_file", action="store_true")
    parser.add_argument("--follows-report", dest="follows_report", action="store_true")
    parser.add_argument("--review-cap", type=int, default=None)
    parser.add_argument("--task-class", dest="task_class", default="")
    parser.add_argument("--session-id", dest="session_id", default="")
    parser.add_argument("--root", default=".")


def _outcome_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("outcome")
    parser.add_argument("--task", default="")
    parser.add_argument("--verdict", default="")
    parser.add_argument("--evidence", default="")
    parser.add_argument("--divergence", default="")
    parser.add_argument("--head", default="")
    parser.add_argument("--wall-s", dest="wall_s", type=float, default=None)
    parser.add_argument("--tokens", type=int, default=None)
    parser.add_argument("--prior-outcome", dest="prior_outcome", type=int, default=None)
    parser.add_argument("--class", dest="outcome_class", default="")
    parser.add_argument("--note", default="")
    parser.add_argument("--task-class", dest="task_class", default="")
    parser.add_argument("--trial-set", dest="trial_set", default="")
    parser.add_argument("--trial", default="")
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--session-id", dest="session_id", default="")
    parser.add_argument("--root", default=".")


def _lint_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("lint-brief")
    parser.add_argument("path")


def _qualify_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("qualify")
    parser.add_argument("--task-class", dest="task_class", default="")
    parser.add_argument("--session-id", dest="session_id", default="")
    parser.add_argument("--root", default=".")


def _mode_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("mode")
    parser.add_argument("value", choices=("single", "orchestrated", "orchestrate-only"))
    parser.add_argument("--session-id", dest="session_id", default="")
    parser.add_argument("--root", default=".")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Record a delegation-ladder receipt")
    sub = parser.add_subparsers(dest="command", required=True)
    _record_parser(sub)
    _outcome_parser(sub)
    _qualify_parser(sub)
    _lint_parser(sub)
    _mode_parser(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "outcome":
        return outcome(args)
    if args.command == "qualify":
        return qualify(args)
    if args.command == "lint-brief":
        return lint_brief(args)
    if args.command == "mode":
        return _mode_command(args)
    return record(args)


if __name__ == "__main__":
    raise SystemExit(main())
