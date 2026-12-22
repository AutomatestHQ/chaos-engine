"""Model routing - tiers, templates, overlays, data-use gate, prompts, CLI.
Stdlib-only. No vendor SDKs or network calls.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any
TASK_TIERS = ("plan", "review", "execute", "routine", "bulk")
ROLE_TO_TIER = {
    "orchestrator": "plan", "architect": "plan",
    "reviewer": "review",
    "implementer": "execute", "writer": "execute",
    "routine": "routine", "helper": "routine",
    "mechanical": "routine",
    "eval": "bulk", "evaluator": "bulk",
    "lesson-miner": "bulk", "bulk": "bulk",
}
VALID_CANDIDATE_KEYS = frozenset((
    "alias", "transport", "model", "service_tier", "data_use",
    "max_concurrency", "cache_min_tokens", "cost_class",
    "price_ref", "cooldown_s", "qualified",
))
REQUIRED_CANDIDATE_KEYS = frozenset((
    "alias", "transport", "model", "service_tier",
    "data_use", "max_concurrency", "cache_min_tokens", "cost_class",
))
VALID_TRANSPORT = {"host", "opencode", "omniroute", "openai-compat", "api"}
VALID_SERVICE_TIER = {"standard", "flex", "batch", "priority"}
VALID_DATA_USE = {"no-training", "may-train"}
VALID_COST_CLASS = {"free", "cheap", "strong"}
def tier_for_role(role: str) -> str:
    if role in ROLE_TO_TIER:
        return ROLE_TO_TIER[role]
    raise ValueError(f"unknown role: {role!r}")
WRITER_TIER_LADDER = ("low", "medium", "high")
WRITER_TIER_REASONS = ("initial-low", "escalated-after-fail", "complex-scope")
def choose_writer_tier(
    failed_attempts: int = 0,
    *,
    complex_scope: bool = False,
    multi_file: bool = False,
) -> dict[str, str]:
    """Lowest viable writer/fixer tier, with a receipt escalation reason (#634).
    Defaults to ``low`` for a bounded edit. One failed attempt or a multi-file
    coordination escalates to ``medium``; a complex multi-subsystem scope or a
    second failure goes to ``high``. ``xhigh`` is never a writer tier.
    """
    if isinstance(failed_attempts, bool) or not isinstance(failed_attempts, int):
        raise ValueError("failed_attempts must be an integer >= 0")
    if failed_attempts < 0:
        raise ValueError("failed_attempts must be an integer >= 0")
    if complex_scope:
        return {"tier": "high", "reason": "complex-scope"}
    if failed_attempts >= 2:
        return {"tier": "high", "reason": "escalated-after-fail"}
    if failed_attempts == 1:
        return {"tier": "medium", "reason": "escalated-after-fail"}
    if multi_file:
        return {"tier": "medium", "reason": "complex-scope"}
    return {"tier": "low", "reason": "initial-low"}
POST_REPORT_FIXER_REASON = "follows-adv-or-ci-report"
EPIC_SKIP_REASON = "epic-skips-free"
EPIC_NO_RETRY_REASON = "epic-no-second-free"
REVIEWER_TIER = "high"
_COMPLEXITY_MARK = re.compile(
    r"(?im)^[ \t]*complexity:[ \t]*(?:epic|high(?:-| )complexity)[ \t]*$"
)
_PATH_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_./-])([A-Za-z0-9_./-]+/[A-Za-z0-9_./-]+\.(?:py|md|yml|yaml|json|sh|ps1))\b"
)
_MECHANICAL_WORD = re.compile(r"(?i)\bmechanical\b")
_CONTRACT_NAMES = frozenset({"install.py", "install.sh", "install.ps1"})
def paths_in_brief(text: str) -> list[str]:
    """Unique slash paths in brief text that end in a source or doc suffix."""
    seen: list[str] = []
    for match in _PATH_TOKEN.finditer(text or ""):
        token = match.group(1)
        if token not in seen:
            seen.append(token)
    return seen
def _contract_path(path: str) -> bool:
    normalized = str(path or "").replace("\\", "/")
    parts = [part for part in normalized.split("/") if part and part != "."]
    name = parts[-1] if parts else ""
    if name in _CONTRACT_NAMES:
        return True
    if "hooks" in parts or "installer" in parts:
        return True
    return "scripts/ci/" in normalized or ".github/workflows/" in normalized
def classify_brief_complexity(text: str, *, paths: tuple[str, ...] | list[str] = ()) -> str:
    """epic, mechanical, or scoped. Prose that merely says epic is not a mark."""
    body = text or ""
    found: list[str] = []
    for token in (*paths_in_brief(body), *(paths or ())):
        if token not in found:
            found.append(token)
    contracts = [token for token in found if _contract_path(token)]
    if _COMPLEXITY_MARK.search(body) or len(contracts) >= 2:
        return "epic"
    if _MECHANICAL_WORD.search(body) and len(found) <= 1:
        return "mechanical"
    return "scoped"
def free_rung_decision(complexity: str, *, stalled_once: bool = False) -> dict[str, Any]:
    """Epic briefs never dispatch on the free rung, including a second try."""
    if complexity == "epic":
        return {
            "allowed": False,
            "free": "too-complex",
            "skip_reason": EPIC_NO_RETRY_REASON if stalled_once else EPIC_SKIP_REASON,
        }
    return {"allowed": True, "free": "selected", "skip_reason": ""}
def choose_post_report_fixer_tier() -> dict[str, str]:
    """A fixer that follows an adversarial or CI report is always tier high."""
    return {"tier": "high", "reason": POST_REPORT_FIXER_REASON}
def reviewer_or_ci_tier(*, quota_miss: bool = False) -> str:
    """Review and CI stay on the high tier (quota miss stays at `high`)."""
    del quota_miss
    return REVIEWER_TIER
OVERLAY_TEMPLATES: dict[str, dict[str, Any]] = {
    "strong-plus-free": {
        "plan": [
            {"alias": "<strong-model>", "transport": "api", "model": "<strong-model>",
             "service_tier": "priority", "data_use": "no-training",
             "max_concurrency": 2, "cache_min_tokens": 0, "cost_class": "strong"},
        ],
        "review": [
            {"alias": "<strong-model>", "transport": "api", "model": "<strong-model>",
             "service_tier": "priority", "data_use": "no-training",
             "max_concurrency": 2, "cache_min_tokens": 0, "cost_class": "strong"},
        ],
        "execute": [
            {"alias": "<strong-model>", "transport": "api", "model": "<strong-model>",
             "service_tier": "standard", "data_use": "no-training",
             "max_concurrency": 4, "cache_min_tokens": 0, "cost_class": "strong"},
            {"alias": "<free-model>", "transport": "openai-compat", "model": "<free-model>",
             "service_tier": "standard", "data_use": "may-train",
             "max_concurrency": 8, "cache_min_tokens": 0, "cost_class": "free"},
        ],
        "routine": [
            {"alias": "<strong-model>", "transport": "api", "model": "<strong-model>",
             "service_tier": "standard", "data_use": "no-training",
             "max_concurrency": 4, "cache_min_tokens": 0, "cost_class": "strong"},
            {"alias": "<free-model>", "transport": "openai-compat", "model": "<free-model>",
             "service_tier": "standard", "data_use": "may-train",
             "max_concurrency": 8, "cache_min_tokens": 0, "cost_class": "free"},
        ],
        "bulk": [
            {"alias": "<free-model>", "transport": "api", "model": "<free-model>",
             "service_tier": "batch", "data_use": "may-train",
             "max_concurrency": 16, "cache_min_tokens": 0, "cost_class": "free"},
        ],
    },
    "strong-plus-local": {
        "plan": [
            {"alias": "<strong-model>", "transport": "api", "model": "<strong-model>",
             "service_tier": "priority", "data_use": "no-training",
             "max_concurrency": 2, "cache_min_tokens": 0, "cost_class": "strong"},
        ],
        "review": [
            {"alias": "<strong-model>", "transport": "api", "model": "<strong-model>",
             "service_tier": "priority", "data_use": "no-training",
             "max_concurrency": 2, "cache_min_tokens": 0, "cost_class": "strong"},
        ],
        "execute": [
            {"alias": "<strong-model>", "transport": "api", "model": "<strong-model>",
             "service_tier": "standard", "data_use": "no-training",
             "max_concurrency": 4, "cache_min_tokens": 0, "cost_class": "strong"},
            {"alias": "<local-model>", "transport": "host", "model": "<local-model>",
             "service_tier": "standard", "data_use": "no-training",
             "max_concurrency": 8, "cache_min_tokens": 0, "cost_class": "free"},
        ],
        "routine": [
            {"alias": "<strong-model>", "transport": "api", "model": "<strong-model>",
             "service_tier": "standard", "data_use": "no-training",
             "max_concurrency": 4, "cache_min_tokens": 0, "cost_class": "strong"},
            {"alias": "<local-model>", "transport": "host", "model": "<local-model>",
             "service_tier": "standard", "data_use": "no-training",
             "max_concurrency": 8, "cache_min_tokens": 0, "cost_class": "free"},
        ],
        "bulk": [
            {"alias": "<local-model>", "transport": "host", "model": "<local-model>",
             "service_tier": "standard", "data_use": "no-training",
             "max_concurrency": 16, "cache_min_tokens": 0, "cost_class": "free"},
        ],
    },
    "single-model": {
        "plan": [
            {"alias": "<strong-model>", "transport": "api", "model": "<strong-model>",
             "service_tier": "priority", "data_use": "no-training",
             "max_concurrency": 2, "cache_min_tokens": 0, "cost_class": "strong"},
        ],
        "review": [
            {"alias": "<strong-model>", "transport": "api", "model": "<strong-model>",
             "service_tier": "priority", "data_use": "no-training",
             "max_concurrency": 2, "cache_min_tokens": 0, "cost_class": "strong"},
        ],
        "execute": [
            {"alias": "<strong-model>", "transport": "api", "model": "<strong-model>",
             "service_tier": "standard", "data_use": "no-training",
             "max_concurrency": 4, "cache_min_tokens": 0, "cost_class": "strong"},
        ],
        "routine": [
            {"alias": "<strong-model>", "transport": "api", "model": "<strong-model>",
             "service_tier": "standard", "data_use": "no-training",
             "max_concurrency": 4, "cache_min_tokens": 0, "cost_class": "strong"},
        ],
        "bulk": [
            {"alias": "<strong-model>", "transport": "api", "model": "<strong-model>",
             "service_tier": "standard", "data_use": "no-training",
             "max_concurrency": 8, "cache_min_tokens": 0, "cost_class": "strong"},
        ],
    },
}
def _validate_candidate(candidate: dict[str, Any], tier_name: str) -> list[str]:
    errors: list[str] = []
    missing = REQUIRED_CANDIDATE_KEYS - set(candidate.keys())
    if missing:
        errors.append(f"tier={tier_name}: candidate {candidate.get('alias', '?')} missing keys: {sorted(missing)}")
    extra = set(candidate.keys()) - VALID_CANDIDATE_KEYS
    if extra:
        errors.append(f"tier={tier_name}: candidate {candidate.get('alias', '?')} has unexpected keys: {sorted(extra)}")
    transport = candidate.get("transport", "")
    if transport not in VALID_TRANSPORT:
        errors.append(f"tier={tier_name}: candidate {candidate.get('alias', '?')} invalid transport={transport!r}")
    service_tier = candidate.get("service_tier", "")
    if service_tier not in VALID_SERVICE_TIER:
        errors.append(f"tier={tier_name}: candidate {candidate.get('alias', '?')} invalid service_tier={service_tier!r}")
    data_use = candidate.get("data_use", "")
    if data_use not in VALID_DATA_USE:
        errors.append(f"tier={tier_name}: candidate {candidate.get('alias', '?')} invalid data_use={data_use!r}")
    cost_class = candidate.get("cost_class", "")
    if cost_class not in VALID_COST_CLASS:
        errors.append(f"tier={tier_name}: candidate {candidate.get('alias', '?')} invalid cost_class={cost_class!r}")
    max_conc = candidate.get("max_concurrency")
    if not isinstance(max_conc, int) or max_conc < 1:
        errors.append(f"tier={tier_name}: candidate {candidate.get('alias', '?')} max_concurrency must be integer >= 1")
    cache_min = candidate.get("cache_min_tokens")
    if not isinstance(cache_min, int) or cache_min < 0:
        errors.append(f"tier={tier_name}: candidate {candidate.get('alias', '?')} cache_min_tokens must be integer >= 0")
    cooldown = candidate.get("cooldown_s")
    if cooldown is not None and (not isinstance(cooldown, (int, float)) or cooldown < 0):
        errors.append(f"tier={tier_name}: candidate {candidate.get('alias', '?')} invalid cooldown_s")
    return errors
def validate_routing_profile(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if data.get("schema") != "ce-model-routing.v1":
        errors.append(f"invalid schema={data.get('schema')!r}, expected 'ce-model-routing.v1'")
    tiers = data.get("tiers")
    if not isinstance(tiers, dict):
        errors.append("tiers must be an object with at least one tier key")
        return errors
    for tier_name in TASK_TIERS:
        candidates = tiers.get(tier_name)
        if candidates is None:
            continue
        if not isinstance(candidates, list):
            errors.append(f"tier={tier_name}: must be an array or absent")
            continue
        aliases_seen: set[str] = set()
        for idx, candidate in enumerate(candidates):
            if not isinstance(candidate, dict):
                errors.append(f"tier={tier_name}[{idx}]: must be an object")
                continue
            errors.extend(_validate_candidate(candidate, tier_name))
            alias = candidate.get("alias", "")
            if alias in aliases_seen:
                errors.append(f"tier={tier_name}: duplicate alias {alias!r}")
            aliases_seen.add(alias)
    for key in ("routing", "rates"):
        val = data.get(key)
        if val is not None and not isinstance(val, dict):
            errors.append(f"{key} must be an object or absent")
    rates = data.get("rates")
    if isinstance(rates, dict):
        for key, val in rates.items():
            if isinstance(val, dict):
                pass
            elif not isinstance(val, (int, float)):
                errors.append(f"rates.{key} must be a number or object")
    routing = data.get("routing")
    if isinstance(routing, dict):
        for rk in ("private", "allow_may_train"):
            v = routing.get(rk)
            if v is not None and not isinstance(v, bool):
                errors.append(f"routing.{rk} must be boolean or absent")
    for tier_name in TASK_TIERS:
        candidates = tiers.get(tier_name)
        if not isinstance(candidates, list):
            continue
        if tier_name == "review" and candidates:
            has_strong = any(
                c.get("cost_class") in ("strong", "cheap") for c in candidates
                if isinstance(c, dict)
            )
            all_free_or_missing = all(
                not isinstance(c, dict) or c.get("cost_class") == "free"
                for c in candidates
            )
            if all_free_or_missing and not has_strong:
                errors.append("tier=review: no strong/cheap candidate present (all free)")
    return errors
def ensure_valid_routing_profile(data: dict[str, Any]) -> None:
    errs = validate_routing_profile(data)
    if errs:
        raise ValueError("; ".join(errs))
def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file() or path.is_symlink():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        return json.loads(text)
    except (json.JSONDecodeError, UnicodeError):
        return None
def load_routing_profile(project: Path | None = None) -> dict[str, Any] | None:
    user_overlay_path: Path | None = None
    try:
        import runtime.user_overlay as user_overlay_mod
        user_overlay_path = user_overlay_mod.user_scope_overlay()
    except (OSError, ImportError):
        user_overlay_path = None
    user_file = user_overlay_path / "model-routing.json" if user_overlay_path else None
    user_data = _load_json(user_file)
    if user_data is not None:
        return user_data
    if project is not None:
        proj = Path(project)
        for candidate_dir in (proj / ".chaos-engine-user", proj):
            overlay_file = candidate_dir / "model-routing.json"
            data = _load_json(overlay_file)
            if data is not None:
                return data
    return None
def init_routing_profile(
    overlay_dir: Path, *, template: str = "strong-plus-free", overwrite: bool = False,
) -> Path:
    target = Path(overlay_dir) / "model-routing.json"
    if target.exists() and not overwrite:
        return target
    tpl = OVERLAY_TEMPLATES.get(template)
    if tpl is None:
        tpl = OVERLAY_TEMPLATES["strong-plus-free"]
    profile: dict[str, Any] = {
        "schema": "ce-model-routing.v1",
        "tiers": tpl,
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
    return target
_refusal_log: dict[tuple[str, str], bool] = {}
def _log_refusal(task_id: str | None, alias: str, reason: str, log_dir: Path | None) -> None:
    if task_id is None or log_dir is None:
        return
    dedup_key = (task_id, alias)
    if dedup_key in _refusal_log:
        return
    _refusal_log[dedup_key] = True
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "data-use-refusals.log").write_text(
            f"{task_id}\t{alias}\t{reason}\n", encoding="utf-8"
        )
    except OSError:
        pass
def check_data_use(
    candidate: dict[str, Any],
    *,
    project_private: bool = False,
    secret_or_client_hit: bool = False,
    allow_may_train: bool = False,
    profile_configured: bool = True,
    task_id: str | None = None,
    log_dir: Path | None = None,
) -> tuple[bool, str]:
    data_use = candidate.get("data_use", "")
    if data_use == "may-train":
        if project_private or secret_or_client_hit or (not profile_configured) or (not allow_may_train):
            reason = "may-train refused"
            _log_refusal(task_id, candidate.get("alias", ""), reason, log_dir)
            return False, reason
    return True, ""
def assemble_prompt(
    *,
    identity_card: str,
    role_card: str,
    repo_context: dict[str, str] | str,
    tool_schemas: list[dict] | dict,
    volatile_tail: str = "",
) -> dict[str, str]:
    s1 = identity_card
    s2 = role_card
    if isinstance(repo_context, dict):
        s3 = "\n".join(f"{k}: {v}" for k, v in sorted(repo_context.items()))
    else:
        s3 = repo_context
    if isinstance(tool_schemas, list):
        s4 = "\n".join(json.dumps(t, sort_keys=True) for t in sorted(tool_schemas, key=lambda x: x.get("name", "")))
    else:
        s4 = "\n".join(
            json.dumps(tool_schemas[k], sort_keys=True)
            for k in sorted(tool_schemas.keys())
        )
    prefix = "\n\n".join((s1, s2, s3, s4))
    full_prompt = prefix + "\n\n" + volatile_tail if volatile_tail else prefix
    return {"prefix": prefix, "full_prompt": full_prompt}
def prefix_lint_errors(prefix_text: str) -> list[str]:
    errors: list[str] = []
    if re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", prefix_text):
        errors.append("ISO timestamp found in prefix")
    if re.search(
        r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
        prefix_text,
    ):
        errors.append("UUID found in prefix")
    if "/home/" in prefix_text:
        errors.append("/home/ path found in prefix")
    if "C:\\Users" in prefix_text:
        errors.append("Windows user path found in prefix")
    return errors
def prefix_hash_report(prefix_text: str) -> dict[str, Any]:
    errs = prefix_lint_errors(prefix_text)
    if errs:
        raise ValueError("; ".join(errs))
    raw = prefix_text.encode("utf-8")
    return {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
def build_default_prefix_for_kind(
    kind: str, *, project: Path | None = None, role_card: str = "", tools: list[dict] | None = None,
) -> str:
    root = Path(project) if project else None
    parts: list[str] = []
    files_to_try = [
        "identity.md",
        "companions/ethics-card.md",
        "companions/style-card.md",
        "AGENTS.md",
    ]
    for fname in files_to_try:
        loc = root / fname if root is not None else Path(fname)
        if loc is not None and loc.is_file():
            try:
                parts.append(loc.read_text(encoding="utf-8"))
            except OSError:
                pass
    segments = [role_card] + parts if role_card else parts
    return "\n\n".join(segments)
def probe_service_tier(
    candidate: dict[str, Any],
    *,
    supported_transports: set[str] | None = None,
    response_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    st = candidate.get("service_tier", "")
    if st in ("flex", "batch"):
        transport = candidate.get("transport", "")
        has_header = False
        if response_headers is not None:
            for hk in response_headers:
                low = hk.lower().replace("-", "_").replace(" ", "_")
                if low in ("x_service_tier", "service_tier"):
                    hv = response_headers[hk].lower()
                    if hv == st:
                        has_header = True
        if supported_transports is not None and transport not in supported_transports:
            return {"status": "unavailable(service-tier)", "allow_fallback_to_standard": False}
        if response_headers is not None and not has_header:
            return {"status": "unavailable(service-tier)", "allow_fallback_to_standard": False}
    return {"status": "available", "service_tier": st}
def run_bulk_lane(
    items: list[dict[str, Any]],
    dispatch_fn,
    *,
    state_dir: Path,
    candidate: dict[str, Any],
    fallback_candidates: list[dict[str, Any]] | None = None,
    timeout_s: float = 600.0,
) -> dict[str, Any]:
    state_file = Path(state_dir) / "bulk-state.json"
    completed_keys: set[str] = set()
    fallbacks: list[str] = []
    if state_file.is_file():
        try:
            saved = json.loads(state_file.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                completed_keys = set(saved.get("completed_keys", []))
        except (json.JSONDecodeError, OSError):
            pass
    results: list[dict[str, Any]] = []
    remaining = [item for item in items if item.get("key") not in completed_keys]
    candidates_to_try: list[dict[str, Any]] = [candidate]
    if fallback_candidates:
        candidates_to_try.extend(fallback_candidates)
    for item in remaining:
        key = item.get("key", "")
        placed = False
        for c in candidates_to_try:
            try:
                result = dispatch_fn(item, c)
                results.append(result)
                completed_keys.add(key)
                placed = True
                break
            except Exception as exc:
                err_str = str(exc).lower()
                cls_result = classify_error(
                    503 if "503" in err_str or "service unavailable" in err_str else 0,
                    str(exc),
                )
                if cls_result.get("max_retries", 0) > 0 and cls_result.get("category") == "capacity":
                    continue
                fallbacks.append(c.get("alias", ""))
        if not placed:
            results.append({"key": key, "error": "unrecoverable"})
    state_dir.mkdir(parents=True, exist_ok=True)
    state_file.write_text(
        json.dumps({"completed_keys": sorted(completed_keys)}, indent=2),
        encoding="utf-8",
    )
    return {"results": results, "completed_keys": sorted(completed_keys), "fallbacks": fallbacks}
def classify_error(
    status_code: int, body: str = "", *, retry_after: float | None = None,
) -> dict[str, Any]:
    low_body = body.lower() if body else ""
    if status_code == 429 and ("rate-limit" in low_body or "rate limit" in low_body):
        return {"category": "rate-limit", "max_retries": 3}
    if status_code == 429 and ("spend-rate" in low_body or "spend rate" in low_body):
        return {"category": "spend-rate", "max_retries": 3}
    if status_code == 402 and ("spend-cap" in low_body or "spend cap" in low_body):
        return {"category": "spend-cap", "max_retries": 0, "exhausted_until_reset": True}
    if status_code == 429 and ("quota-daily" in low_body or "quota daily" in low_body):
        return {"category": "quota-daily", "max_retries": 0, "exhausted_until_reset": True}
    if status_code == 503:
        return {"category": "capacity", "max_retries": 2}
    if status_code in (401, 403):
        return {"category": "auth", "max_retries": 0, "stop": "needs-auth"}
    return {"category": "unknown", "max_retries": 0}
_exhausted: dict[str, float] = {}
_cooldowns: dict[str, float] = {}
def mark_exhausted_until_reset(alias: str, reset_at: float | None = None) -> None:
    now = time.monotonic()
    _exhausted[alias] = reset_at or (now + 3600.0)
def is_exhausted(alias: str) -> bool:
    reset = _exhausted.get(alias)
    if reset is None:
        return False
    return time.monotonic() < reset
def record_canary_failure(alias: str, cooldown_s: float = 600.0, *, now: float | None = None) -> None:
    t = now if now is not None else time.monotonic()
    _cooldowns[alias] = t + cooldown_s
def is_in_cooldown(alias: str, *, now: float | None = None) -> bool:
    end = _cooldowns.get(alias)
    if end is None:
        return False
    check = now if now is not None else time.monotonic()
    return check < end
def acquire_endpoint_slot(endpoint_key: str, max_concurrency: int, lock_dir: Path) -> bool:
    try:
        lock_dir.mkdir(parents=True, exist_ok=True)
        fpath = lock_dir / (hashlib.sha256(endpoint_key.encode()).hexdigest() + ".lock")
        if fpath.is_file():
            count = 0
            try:
                count = int(fpath.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                pass
            if count >= max_concurrency:
                return False
            fpath.write_text(str(count + 1), encoding="utf-8")
        else:
            fpath.write_text("1", encoding="utf-8")
        return True
    except OSError:
        return False
def release_endpoint_slot(endpoint_key: str, lock_dir: Path) -> None:
    try:
        fpath = lock_dir / (hashlib.sha256(endpoint_key.encode()).hexdigest() + ".lock")
        if not fpath.is_file():
            return
        count = 0
        try:
            count = int(fpath.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            count = 1
        count -= 1
        if count <= 0:
            fpath.unlink()
        else:
            fpath.write_text(str(count), encoding="utf-8")
    except OSError:
        pass
def select_candidate(
    candidates: list[dict[str, Any]],
    *,
    paid_receipt: bool = False,
    project_private: bool = False,
    secret_or_client_hit: bool = False,
    allow_may_train: bool = False,
    now: float | None = None,
) -> dict[str, Any] | None:
    now = now or time.time()
    for c in candidates:
        alias = c.get("alias", "")
        if is_exhausted(alias):
            continue
        if is_in_cooldown(alias, now=now):
            continue
        du_ok, _reason = check_data_use(c, project_private=project_private, secret_or_client_hit=secret_or_client_hit, allow_may_train=allow_may_train)
        if not du_ok:
            continue
        cost = c.get("cost_class", "")
        if cost in ("cheap", "strong") and not paid_receipt:
            continue
        picked = dict(c)
        picked["call_route"] = route_for(str(c.get("auth_kind") or c.get("sign_in") or ""), str(c.get("endpoint_host") or c.get("host") or ""), str(c.get("model_id") or c.get("alias") or ""))
        return picked
    return None
def qualify_candidate(
    alias: str, trials: int | list[bool] | tuple[bool, ...], min_k: int = 3, ledger_path: Path | None = None,
) -> dict[str, Any]:
    if isinstance(trials, (list, tuple)):
        passed = sum(1 for x in trials if x)
        total = len(trials)
    else:
        passed = int(trials)
        total = passed
    status = "advisory" if passed < min_k else "qualified"
    result = {"alias": alias, "trials": passed, "status": status}
    if status == "qualified" and ledger_path is not None:
        try:
            ledger_path.parent.mkdir(parents=True, exist_ok=True)
            with open(ledger_path, "a", encoding="utf-8") as f:
                f.write(f"{alias}\t{passed}\t{status}\n")
        except OSError:
            pass
    return result
def doctor_routing_summary(project: Path | None = None, *, state_dir: Path | None = None) -> dict[str, Any]:
    profile = load_routing_profile(project) if project is not None else None
    if profile is None:
        return {"status": "off", "summary": "off (no profile)", "profile": None, "valid": False, "aliases": [], "exhausted": []}
    try:
        from jsonschema import validate, ValidationError
    except ImportError:
        valid: bool = True
    else:
        try:
            from repo_layout import harness_root as _harness_root
        except ImportError:
            from runtime.repo_layout import harness_root as _harness_root
        schema_path = _harness_root(Path(__file__).resolve().parent.parent) / "schemas" / "model-routing.v1.json"
        if schema_path.is_file():
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            try:
                validate(instance=profile, schema=schema)
                valid = True
            except ValidationError:
                valid = False
        else:
            valid = True
    aliases: list[str] = []
    exhausted: list[str] = []
    tiers = profile.get("tiers")
    if isinstance(tiers, dict):
        for tier_name in TASK_TIERS:
            candidates = tiers.get(tier_name)
            if not isinstance(candidates, list):
                continue
            for c in candidates:
                alias = c.get("alias", "")
                if alias and alias not in aliases:
                    aliases.append(alias)
                if is_exhausted(alias):
                    if alias not in exhausted:
                        exhausted.append(alias)
    return {"status": "ok" if valid else "invalid", "summary": "routing profile loaded" if valid else "routing profile invalid", "profile": "loaded", "valid": valid, "aliases": aliases, "exhausted": exhausted}
def doctor_routing_row(project: Path | None = None, state_dir: Path | None = None) -> list[tuple[str, str]]:
    profile = load_routing_profile(project) if project is not None else None
    rows: list[tuple[str, str]] = []
    if profile is None:
        return [("status", "no-profile")]
    tiers = profile.get("tiers")
    if not isinstance(tiers, dict):
        return [("status", "invalid-tier-structure")]
    for tier_name in TASK_TIERS:
        candidates = tiers.get(tier_name)
        if not isinstance(candidates, list):
            continue
        rows.append((f"tier:{tier_name}:count", str(len(candidates))))
        for c in candidates:
            alias = c.get("alias", "?")
            cost = c.get("cost_class", "?")
            data = c.get("data_use", "?")
            rows.append((f"tier:{tier_name}:candidate:{alias}", f"{cost}/{data}"))
    routing = profile.get("routing")
    if isinstance(routing, dict):
        priv = routing.get("private")
        if priv is not None:
            rows.append(("routing.private", str(priv)))
        amt = routing.get("allow_may_train")
        if amt is not None:
            rows.append(("routing.allow_may_train", str(amt)))
    return rows
def main_routing(arguments: list[str], installed_root: Path) -> int:
    parser = argparse.ArgumentParser(prog="tool.py routing")
    sub = parser.add_subparsers(dest="command")
    explain_p = sub.add_parser("explain", help="Show tier routing info")
    explain_p.add_argument("tier", nargs="?", default="execute")
    explain_p.add_argument("--project", type=Path, default=None)
    explain_p.add_argument("--json", action="store_true", default=False)
    init_p = sub.add_parser("init", help="Initialize a routing profile")
    init_p.add_argument("--template", default="strong-plus-free")
    init_p.add_argument("--overlay", type=Path, required=True)
    validate_p = sub.add_parser("validate", help="Validate a routing file")
    validate_p.add_argument("path", type=Path)
    doctor_p = sub.add_parser("doctor", help="Show diagnostic rows")
    doctor_p.add_argument("--project", type=Path, default=None)
    doctor_p.add_argument("--json", action="store_true", default=False)
    args = parser.parse_args(arguments)
    cmd = args.command
    if cmd == "explain":
        tier = args.tier or "execute"
        profile = load_routing_profile(args.project)
        candidates_raw: list[dict[str, Any]] | None = None
        if profile and isinstance(profile.get("tiers"), dict):
            candidates_raw = profile["tiers"].get(tier)
        result: dict[str, Any] = {
            "tier": tier,
            "profile": str(args.project) if args.project else None,
            "candidates": [],
        }
        if isinstance(candidates_raw, list):
            for c in candidates_raw:
                result["candidates"].append({
                    "alias": c.get("alias", ""),
                    "transport": c.get("transport", ""),
                    "service_tier": c.get("service_tier", ""),
                    "data_use": c.get("data_use", ""),
                    "cost_class": c.get("cost_class", ""),
                })
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(f"tier: {tier}")
            print(f"profile: {result['profile']}")
            for cand in result["candidates"]:
                print(f"  {cand['alias']} transport={cand['transport']} service_tier={cand['service_tier']} data_use={cand['data_use']} cost_class={cand['cost_class']}")
        return 0
    elif cmd == "init":
        p = init_routing_profile(args.overlay, template=args.template)
        print(f"created: {p}")
        return 0
    elif cmd == "validate":
        path = args.path
        if not path.is_file():
            print(f"file not found: {path}")
            return 1
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeError) as exc:
            print(f"invalid JSON: {exc}")
            return 1
        errors = validate_routing_profile(data)
        if errors:
            for e in errors:
                print(f"ERROR: {e}")
            return 1
        print("VALID")
        return 0
    elif cmd == "doctor":
        rows = doctor_routing_row(args.project)
        for key, value in rows:
            if args.json:
                pass
            print(f"{key}={value}")
        return 0
    else:
        parser.print_help()
        return 2
def main_prompt(arguments: list[str], installed_root: Path) -> int:
    parser = argparse.ArgumentParser(prog="tool.py prompt")
    sub = parser.add_subparsers(dest="command")
    ph_p = sub.add_parser("prefix-hash", help="Hash a prefix")
    ph_p.add_argument("--kind", required=True, choices=["brief", "review", "entry"])
    ph_p.add_argument("--project", type=Path, default=None)
    ph_p.add_argument("--json", action="store_true", default=False)
    args = parser.parse_args(arguments)
    cmd = args.command
    if cmd == "prefix-hash":
        role_card = ""
        prefix_text = build_default_prefix_for_kind(
            args.kind, project=args.project, role_card=role_card,
        )
        report = prefix_hash_report(prefix_text)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(f"sha256: {report['sha256']}")
            print(f"bytes: {report['bytes']}")
        return 0
    else:
        parser.print_help()
        return 2
def route_for(auth_kind, endpoint_host, model_id):
    from runtime.cob_openbot import load_policy, route_for as _route
    return _route(auth_kind, endpoint_host, model_id, load_policy())
