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
_REVIEW_VERDICT_REQ = re.compile(r"\b(?:emit|return|give|output)\b[^.;,\n]{0,30}\bverdict\b", re.IGNORECASE)
_LEAD_TYPE = re.compile(r"(?:^|[-_\s])(?:delivery[-\s]?lead|implementer)(?:$|[-_\s])", re.IGNORECASE)
_REVIEW_META_MENTION = re.compile(
    r"\b(?:prepare|build|draft|assemble|package)\s+(?:(?:a|the)\s+)?(?:packet|handoff|brief|bundle|summary|context|evidence|manifest|checklist)\s+for\s+(?:\d+x?\s+)?(?:sequential\s+)?(?:fresh-context\s+)?adversarial review\b"
    r"|\b(?:await|wait for)\s+(?:(?:a|the)\s+)?(?:\d+x?\s+)?(?:sequential\s+)?(?:fresh-context\s+)?adversarial review\b"
    r"|\b(?:dispatch|schedule|trigger)\s+(?:(?:a|the)\s+)?(?:\d+x?\s+)?(?:sequential\s+)?(?:fresh-context\s+)?adversarial review\s+(?:after|once|when|next|later)\b"
    r"|\b(?:delegate|coordinate|orchestrate)\s+(?:(?:a|the)\s+)?(?:\d+x?\s+)?(?:sequential\s+)?(?:fresh-context\s+)?adversarial reviews?\b"
    r"|\brun\s+(?:\d+x?\s+(?:sequential\s+)?(?:fresh-context\s+)?|sequential\s+(?:fresh-context\s+)?|fresh-context\s+)adversarial reviews?\b",
    re.IGNORECASE,
)
def _raw_strings(obj: object) -> str:
    if isinstance(obj, str): return obj
    if isinstance(obj, dict): return "\n".join(_raw_strings(v) for v in obj.values())
    if isinstance(obj, (list, tuple)): return "\n".join(_raw_strings(v) for v in obj)
    return ""
def _is_non_review_meta_mention(text: str) -> bool:
    if _REVIEW_VERDICT_REQ.search(text):
        return False
    matches = list(_REVIEW_TEXT.finditer(text))
    if not matches:
        return False
    spans = [m.span() for m in _REVIEW_META_MENTION.finditer(text)]
    return all(any(s <= m.start() and m.end() <= e for s, e in spans) for m in matches)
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
_REVIEW_SUBJECT = re.compile(
    r"review-subject:\s*(?:(pr|pull|issue|mr|bug|task|epic|ticket)\s+#?(\d+)(?:[-_](?:r\d+|round[-_]?\d+))*(?![A-Za-z0-9._/@#-])|([A-Za-z][A-Za-z0-9._/-]*)\s*#(\d+)(?:[-_](?:r\d+|round[-_]?\d+))*(?![A-Za-z0-9._/@#-])|([A-Za-z0-9._/@#-]+))",
    re.IGNORECASE,
)
_ROUND_SUFFIX_RE = re.compile(r"(?:[-_](?:r\d+|round[-_]?\d+))+$", re.IGNORECASE)
_AMBIGUOUS_REVIEW_SUBJECTS = frozenset({"pr", "issue", "review", "branch", "task", "change", "fix", "worktree"})
_WIN_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")
_ABS_PATH = re.compile(
    r"(?<![A-Za-z0-9])("
    r"/(?:[\w.+@=-]+/)+[\w.+@=-]+"
    r"|[A-Za-z]:(?:\\|/)+(?:[\w.+@=-]+(?:\\|/)+)+[\w.+@=-]+"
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
    if raw:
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
    if payload.get("owner_mandated") is True and (rung != "paid" or free != "owner-approved"):
        return "owner_mandated requires rung=paid and free=owner-approved"
    if rung == "paid":
        if free not in {"unreachable-declined", "too-complex", "owner-approved"}:
            return "paid fallback records free=unreachable-declined, free=too-complex, or owner-approved"
        if effort == "max":
            return "paid effort stops at high"
        direct_high_ok = bool(
            payload.get("escalated") is True
            or payload.get("complex_scope") is True
            or payload.get("follows_report") is True
            or payload.get("owner_mandated") is True
            or str(payload.get("escalation_reason") or "") == "complex-scope"
            or str(payload.get("skip_reason") or "") == "epic-skips-free"
        )
        if effort != "low" and not direct_high_ok:
            return "paid effort starts at low; set escalated only after that effort failed"
        if payload.get("escalated") and not str(payload.get("prior") or "").strip():
            return "escalated paid fallback records the prior failure"
        tier = payload.get("tier") or "cheapest"
        if tier not in TIERS:
            return "tier must be cheapest, standard, or premium"
        if tier != "cheapest" and not (payload.get("escalated") or payload.get("owner_mandated") is True):
            return "a higher paid tier requires escalated (or --owner-mandated)"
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
            return f"review_cap must be an integer >= {REVIEW_CHAIN_CAP} (omit --review-cap for 1x-review PRs)"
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
_WRITE_DISABLE_KEYS = ("EnableWriteTools", "enableWriteTools", "enable_write_tools", "allowWrites", "allow_writes", "writeEnabled", "write_enabled")
_READONLY_BOOL_KEYS = ("readonly", "read_only", "readOnly")
_READONLY_MODES = frozenset({"read-only", "readonly", "research", "explore"})
def _has_conflicting_write_flags(tool_input: dict) -> bool:
    if any(tool_input.get(k) is True for k in _WRITE_DISABLE_KEYS):
        return True
    if any(tool_input.get(k) is False for k in _READONLY_BOOL_KEYS):
        return True
    for mk in ("mode", "sandbox_mode"):
        mv = str(tool_input.get(mk) or "").strip().casefold()
        if mv and mv not in _READONLY_MODES:
            return True
    return False
def _hard_readonly_boundary(tool_input: object) -> bool:
    if not isinstance(tool_input, dict) or _has_conflicting_write_flags(tool_input):
        return False
    return any(tool_input.get(k) is False for k in _WRITE_DISABLE_KEYS)
def _explicit_readonly_flag(tool_input: object) -> bool:
    if not isinstance(tool_input, dict) or _has_conflicting_write_flags(tool_input):
        return False
    if _hard_readonly_boundary(tool_input) or any(tool_input.get(k) is True for k in _READONLY_BOOL_KEYS):
        return True
    return any(str(tool_input.get(mk) or "").strip().casefold() in _READONLY_MODES for mk in ("mode", "sandbox_mode"))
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
        raw_text = _raw_strings(tool_input)
        reviewer = _REVIEW_TYPE.search(kind_all) is not None
        adversarial = _REVIEW_TEXT.search(raw_text) is not None or _REVIEW_TEXT.search(text) is not None
        is_worker = _WORKER_TYPE.search(kind_all) is not None or _MICRO_WORKER.search(kind_all) is not None
        is_lead_role = not reviewer and _LEAD_TYPE.search(kind_all) is not None and not _REVIEW_VERDICT_REQ.search(raw_text)
        if _hard_readonly_boundary(tool_input) and not is_worker:
            if reviewer or (adversarial and not _is_non_review_meta_mention(raw_text)):
                return "review"
            return None
        readonly_consult = not is_worker and (
            _CONSULT_TYPE.search(kind_all) is not None or _READ_ONLY_TEXT.search(text) is not None or _explicit_readonly_flag(tool_input)
        )
        if explicit_kind == "research" and not is_worker:
            if reviewer and not _review_instruction(_prompt_only(tool_input, text)):
                return "review"
            return None if not reviewer else "host-writer"
        if reviewer and adversarial and not _review_instruction(_prompt_only(tool_input, text)):
            return "review"
        if reviewer and not _review_instruction(_prompt_only(tool_input, text)):
            return "review"
        if adversarial and not is_lead_role and not _is_non_review_meta_mention(raw_text) and not _review_instruction(_prompt_only(tool_input, text)):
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
def _is_agent_scratch_path(raw: str) -> bool:
    """True for recognized agent runtime app-data scratch/brain paths under $HOME outside any repo (#1500)."""
    text = raw.strip().replace("\\", "/")
    if not text or text.endswith("/"):
        return False
    raw_parts = [p for p in text.split("/") if p]
    if ".." in raw_parts:
        return False
    try:
        expanded = Path(raw.strip()).expanduser()
        resolved = expanded.resolve()
        home_env = (os.environ.get("CHAOS_ENGINE_USER_HOME") or "").strip()
        home = Path(home_env).expanduser().resolve() if home_env else _ce_loader_mod().safe_home().resolve()
    except OSError:
        return False
    for cand in (resolved, *resolved.parents):
        if cand == cand.parent:
            break
        if (cand / ".git").exists() or (cand / ".chaos-engine").is_dir() or (cand / "skills" / "chaos-engine" / "SKILL.md").is_file():
            return False
    env_scratch = (os.environ.get("CHAOS_ENGINE_SCRATCH_DIR") or "").strip()
    if env_scratch:
        try:
            s_root = Path(env_scratch).expanduser().resolve()
            if resolved == s_root or s_root in resolved.parents:
                return True
        except OSError:
            pass
    try:
        rel_home = resolved.relative_to(home)
    except ValueError:
        return False
    lowered = [p.casefold() for p in rel_home.parts]
    if not lowered:
        return False
    if lowered[0] == ".gemini":
        tail = lowered[1:]
        if "brain" in tail:
            after_brain = tail[tail.index("brain") + 1 :]
            if "scratch" in after_brain and after_brain.index("scratch") < len(after_brain) - 1:
                return True
    if lowered[0] in {".agents", ".claude", ".codex", ".cursor", ".grok"} and len(lowered) >= 3 and lowered[1] == "scratch":
        return True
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
    if _is_agent_scratch_path(raw):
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
    """Return True if *anchored* lives inside a real project repo (never agent app-data scratch or non-git $HOME)."""
    if _is_agent_scratch_path(str(anchored)):
        return False
    if not _is_non_project_host_root(session_root) and (anchored == session_root or session_root in anchored.parents):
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
        if _brief_path(str(anchored), None) or any(
            _brief_path(str(anchored), item) for item in (*file_receipts, *session_receipts)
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
