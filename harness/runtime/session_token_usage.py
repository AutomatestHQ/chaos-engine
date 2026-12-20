#!/usr/bin/env python3
"""Session token usage ledger for local dispatch (#5981).

Stdlib only. Records coarse local vs cloud token counts and a ballpark USD
estimate. Never stores model ids, provider names, routes, prompts, or paths.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

def _atomic_io():
    try:
        from runtime import atomic_io as _aio
    except ImportError:
        import atomic_io as _aio  # type: ignore[no-redef]
    return _aio

SCHEMA_VERSION = 2
CACHE_WRITE_5M_MULT = 1.25
CACHE_WRITE_1H_MULT = 2.0
CACHE_READ_MULT = 0.10
RECORD_MODEL_ID_ENV = "CHAOSHUB_RECORD_MODEL_ID"
MODEL_TIERS = frozenset({"frontier", "strong", "balanced", "fast", "local", "unknown"})
INPUT_IS_TOTAL_HOSTS = frozenset({"codex", "openai", "gemini", "opencode", "copilot", "cursor", "antigravity"})
INPUT_IS_UNCACHED_HOSTS = frozenset({"claude", "anthropic"})
TIER_RATES_USD_PER_M: dict[str, tuple[float, float]] = {"frontier": (15.0, 75.0), "strong": (3.0, 15.0), "balanced": (1.5, 7.5), "fast": (0.8, 4.0), "local": (0.0, 0.0)}
CHANNELS = frozenset({"local", "cloud"})
# Coarse enums only — never persist vendor/model identifiers.
RUNTIME_CLASSES = frozenset(
    {
        "freetoken",
        "colibri",
        "openai-compat",
        "omniroute",
        "host-session",
        "other",
        "unknown",
    }
)
# Ballpark composite cloud rates (USD per 1M tokens). Not a quote; for
# retrospective comparison only. Local API cost is treated as $0.
DEFAULT_CLOUD_INPUT_USD_PER_M = 3.0
DEFAULT_CLOUD_OUTPUT_USD_PER_M = 15.0
DEFAULT_LOCAL_USD_PER_M = 0.0
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
MAX_TOKENS_PER_EVENT = 50_000_000
_OPEN_TOOL_CALLS: dict[tuple[str, str], tuple[str, float]] = {}
_TOKEN_FIELDS = (
    ("localPrompt", "localPromptTokens"),
    ("localCompletion", "localCompletionTokens"),
    ("cloudPrompt", "cloudPromptTokens"),
    ("cloudCompletion", "cloudCompletionTokens"),
)


def _state_dir(project: Path | None = None) -> Path:
    root = project if project is not None else Path.cwd()
    return root / ".chaos-engine-state" / "session-token-usage"


def _safe_session_id(session_id: str) -> str:
    if not isinstance(session_id, str) or not SESSION_ID_RE.fullmatch(session_id.strip()):
        raise ValueError("session id must be 1..128 safe characters")
    return session_id.strip()


def _ledger_path(session_id: str, project: Path | None = None) -> Path:
    safe = _safe_session_id(session_id)
    # Avoid path separators; session ids are already constrained.
    return _state_dir(project) / f"{safe}.json"


def record_model_id_enabled() -> bool: return os.environ.get(RECORD_MODEL_ID_ENV) == "1"


def classify_model_tier(model_id: str | None = None, explicit_tier: str | None = None) -> str:
    if explicit_tier and explicit_tier in MODEL_TIERS and explicit_tier != "unknown": return explicit_tier
    m = str(model_id or "").strip().casefold()
    if not m: return "unknown"
    for tier, keys in (("frontier", ("opus", "o1", "o3", "gpt-5", "pro")), ("strong", ("sonnet", "codex", "gpt-4o", "gemini-2.5", "gemini-2.0")), ("fast", ("haiku", "mini", "flash", "lite", "small")), ("local", ("local", "qwen", "llama", "ollama", "gemma", "deepseek-r1"))):
        if any(k in m for k in keys): return tier
    return "balanced" if "-" in m else "unknown"


def normalize_input_tokens(raw_input: int, *, cache_read: int = 0, cache_write_5m: int = 0, cache_write_1h: int = 0, host: str = "", input_mode: str = "") -> int:
    mode = (input_mode or "").upper()
    tot = mode == "INPUT_IS_TOTAL" or (not mode and host.casefold() in INPUT_IS_TOTAL_HOSTS)
    v = max(0, int(raw_input))
    return max(0, v - max(0, int(cache_read)) - max(0, int(cache_write_5m)) - max(0, int(cache_write_1h))) if tot else v


def compute_event_cost(*, channel: str, prompt_tokens: int, completion_tokens: int, cache_write_5m_tokens: int = 0, cache_write_1h_tokens: int = 0, cache_read_tokens: int = 0, reasoning_tokens: int = 0, model_tier: str = "unknown", input_usd_per_m: float | None = None, output_usd_per_m: float | None = None, subscription: bool = False) -> tuple[float | None, float | None]:
    if channel == "local" and input_usd_per_m is None and output_usd_per_m is None: return 0.0, 0.0
    rate = (input_usd_per_m, output_usd_per_m) if (input_usd_per_m is not None and output_usd_per_m is not None) else TIER_RATES_USD_PER_M.get(model_tier)
    if rate is None: return None, None
    shadow = round(((prompt_tokens + cache_write_5m_tokens * CACHE_WRITE_5M_MULT + cache_write_1h_tokens * CACHE_WRITE_1H_MULT + cache_read_tokens * CACHE_READ_MULT) * float(rate[0]) + (completion_tokens + reasoning_tokens) * float(rate[1])) / 1e6, 8)
    return (0.0 if subscription else shadow), shadow


def _empty_ledger(session_id: str) -> dict[str, object]:
    return {"schemaVersion": SCHEMA_VERSION, "sessionId": session_id, "rev": 0, "synced_rev": 0, "events": [], "totals": {"localPromptTokens": 0, "localCompletionTokens": 0, "cloudPromptTokens": 0, "cloudCompletionTokens": 0, "cacheWrite5mTokens": 0, "cacheWrite1hTokens": 0, "cacheReadTokens": 0, "reasoningTokens": 0, "shadowCostUsd": 0.0, "costUsd": None}}


def _load(session_id: str, project: Path | None = None) -> dict[str, object]:
    path = _ledger_path(session_id, project)
    if not path.is_file(): return _empty_ledger(_safe_session_id(session_id))
    try: raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e: raise ValueError(f"session token ledger unreadable: {e}") from e
    if not isinstance(raw, dict) or raw.get("schemaVersion") not in (1, SCHEMA_VERSION): raise ValueError("session token ledger schema mismatch")
    if not isinstance(raw.get("events"), list): raise ValueError("session token ledger events must be a list")
    raw["schemaVersion"] = SCHEMA_VERSION; raw.setdefault("rev", 0); raw.setdefault("synced_rev", 0); return raw


def _write(ledger: dict[str, object], project: Path | None = None) -> Path:
    session_id = str(ledger["sessionId"])
    path = _ledger_path(session_id, project)
    _atomic_io().atomic_write_json(path, ledger, indent=2, sort_keys=True)
    return path


def _as_nonneg_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an int")
    if value < 0 or value > MAX_TOKENS_PER_EVENT:
        raise ValueError(f"{field} out of range")
    return value


_TC = ("promptTokens", "completionTokens", "cache_write_5m_tokens", "cache_write_1h_tokens", "cache_read_tokens", "reasoning_tokens")
_TMAP = (("cache_write_5m_tokens", "cacheWrite5mTokens"), ("cache_write_1h_tokens", "cacheWrite1hTokens"), ("cache_read_tokens", "cacheReadTokens"), ("reasoning_tokens", "reasoningTokens"))


def _recompute_totals(events: list[object]) -> dict[str, object]:
    t: dict[str, object] = {"localPromptTokens": 0, "localCompletionTokens": 0, "cloudPromptTokens": 0, "cloudCompletionTokens": 0, **{v: 0 for _, v in _TMAP}, "shadowCostUsd": 0.0, "costUsd": None}
    cs, hc = 0.0, False
    for e in events:
        if not isinstance(e, dict): continue
        ch, pt, ct = e.get("channel"), e.get("promptTokens"), e.get("completionTokens")
        if isinstance(pt, int) and isinstance(ct, int) and ch in CHANNELS:
            t[f"{ch}PromptTokens"] = int(t[f"{ch}PromptTokens"]) + pt; t[f"{ch}CompletionTokens"] = int(t[f"{ch}CompletionTokens"]) + ct
        for ek, tk in _TMAP:
            if isinstance((v := e.get(ek)), int) and not isinstance(v, bool): t[tk] = int(t[tk]) + v
        if isinstance((sc := e.get("shadow_cost_usd")), (int, float)) and not isinstance(sc, bool): t["shadowCostUsd"] = round(float(t["shadowCostUsd"]) + float(sc), 8)
        if isinstance((cu := e.get("cost_usd")), (int, float)) and not isinstance(cu, bool): cs += float(cu); hc = True
    t["costUsd"] = round(cs, 8) if hc else None; return t


def record(session_id: str, *, channel: str, prompt_tokens: int, completion_tokens: int, runtime_class: str = "unknown", ticket_key: str = "UNTRACKED", cache_write_5m_tokens: int = 0, cache_write_1h_tokens: int = 0, cache_read_tokens: int = 0, reasoning_tokens: int = 0, model_id: str | None = None, model_tier: str | None = None, subscription: bool = False, is_subagent: bool = False, input_usd_per_m: float | None = None, output_usd_per_m: float | None = None, dedupe_key: str = "", project: Path | None = None) -> dict[str, object]:
    if channel not in CHANNELS: raise ValueError("channel must be local or cloud")
    if runtime_class not in RUNTIME_CLASSES: raise ValueError("unsupported runtime class")
    cnt = dict(zip(_TC, (_as_nonneg_int(v, k) for k, v in (("prompt_tokens", prompt_tokens), ("completion_tokens", completion_tokens), ("cache_write_5m_tokens", cache_write_5m_tokens), ("cache_write_1h_tokens", cache_write_1h_tokens), ("cache_read_tokens", cache_read_tokens), ("reasoning_tokens", reasoning_tokens)))))
    if not sum(cnt.values()): raise ValueError("at least one token counter must be > 0")
    tier = classify_model_tier(model_id, model_tier)
    ckw = dict(channel=channel, model_tier=tier, input_usd_per_m=input_usd_per_m, output_usd_per_m=output_usd_per_m, subscription=subscription)
    cu, su = compute_event_cost(**{k: cnt[k] for k in _TC[2:]}, prompt_tokens=cnt["promptTokens"], completion_tokens=cnt["completionTokens"], **ckw)
    ev: dict[str, object] = {"channel": channel, "runtimeClass": runtime_class, **cnt, "ticket_key": str(ticket_key or "UNTRACKED").strip() or "UNTRACKED", "model_tier": tier, "subscription": bool(subscription), "cost_usd": cu, "shadow_cost_usd": su, "is_subagent": bool(is_subagent)}
    if record_model_id_enabled() and model_id: ev["model_id"] = str(model_id).strip()[:96]
    if dedupe_key: ev["dedupe_key"] = str(dedupe_key)[:128]
    lpath = _ledger_path(session_id, project)
    with _atomic_io().file_lock(lpath):
        ledger = _load(session_id, project); events = ledger.get("events")
        if not isinstance(events, list): raise TypeError("ledger events must be a list")
        changed, prev = True, next((i for i in events if dedupe_key and isinstance(i, dict) and i.get("dedupe_key") == ev["dedupe_key"]), None)
        if prev is not None:
            m = {**prev, **{k: max(int(prev.get(k) or 0), cnt[k]) for k in _TC}}
            prev_sub = bool(prev["subscription"]) if "subscription" in prev else (prev.get("cost_usd") == 0.0 and isinstance(prev.get("shadow_cost_usd"), (int, float)) and prev["shadow_cost_usd"] > 0)
            prev_ckw = dict(channel=str(prev.get("channel") or channel), model_tier=str(prev.get("model_tier") or tier), input_usd_per_m=input_usd_per_m, output_usd_per_m=output_usd_per_m, subscription=prev_sub)
            m["cost_usd"], m["shadow_cost_usd"] = compute_event_cost(**{k: int(m[k]) for k in _TC[2:]}, prompt_tokens=int(m["promptTokens"]), completion_tokens=int(m["completionTokens"]), **prev_ckw)
            changed = any(m.get(k) != prev.get(k) for k in (*_TC, "cost_usd", "shadow_cost_usd"))
            prev.update(m)
            if changed: ledger["rev"] = int(ledger.get("rev") or 0) + 1; prev["rev"] = ledger["rev"]
        else:
            ledger["rev"] = int(ledger.get("rev") or 0) + 1; ev["rev"] = ledger["rev"]; events.append(ev)
        ledger["totals"] = _recompute_totals(events)
        ledger["path"] = str(_write(ledger, project) if changed else lpath)
    if changed and os.environ.get("CHAOSHUB_URL", "").strip():
        try:
            try: import runtime.chaoshub_sync as _cs
            except ImportError: import chaoshub_sync as _cs  # type: ignore[no-redef]
            _cs.request_sync(project)
        except Exception: pass
    return ledger


def unsynced_ledgers(project: Path | None = None, *, limit: int = 500) -> list[dict[str, object]]:
    cap, folder, allow_mid, batch = max(1, min(int(limit), 500)), _state_dir(project), record_model_id_enabled(), []
    if not folder.is_dir(): return []
    for path in sorted(folder.glob("*.json")):
        if path.name.endswith((".tool-receipt.json", ".tmp")): continue
        try: doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError): continue
        if not isinstance(doc, dict) or (rev := int(doc.get("rev") or 0)) <= (sy := int(doc.get("synced_rev") or 0)): continue
        evs = [{k: v for k, v in e.items() if allow_mid or k not in ("model_id", "modelId")} for e in (doc.get("events") if isinstance(doc.get("events"), list) else []) if isinstance(e, dict) and int(e.get("rev") or 0) > sy]
        batch.append({"sessionId": str(doc.get("sessionId") or path.stem), "schemaVersion": SCHEMA_VERSION, "rev": rev, "synced_rev": sy, "totals": doc.get("totals") or {}, "events": evs})
        if len(batch) >= cap: break
    return batch


def mark_synced(session_id: str, synced_rev: int, *, project: Path | None = None) -> dict[str, object]:
    with _atomic_io().file_lock(_ledger_path(session_id, project)):
        ledger = _load(session_id, project)
        ledger["synced_rev"] = max(int(ledger.get("synced_rev") or 0), min(int(synced_rev), int(ledger.get("rev") or 0)))
        _write(ledger, project)
    return ledger


def estimate_cost_usd(
    totals: dict[str, object],
    *,
    cloud_input_usd_per_m: float = DEFAULT_CLOUD_INPUT_USD_PER_M,
    cloud_output_usd_per_m: float = DEFAULT_CLOUD_OUTPUT_USD_PER_M,
    local_usd_per_m: float = DEFAULT_LOCAL_USD_PER_M,
) -> dict[str, object]:
    """Ballpark USD from totals. Local defaults to $0 API cost."""
    def _get(key: str) -> int:
        value = totals.get(key, 0)
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    local_prompt = _get("localPromptTokens")
    local_completion = _get("localCompletionTokens")
    cloud_prompt = _get("cloudPromptTokens")
    cloud_completion = _get("cloudCompletionTokens")
    local_tokens = local_prompt + local_completion
    cloud_tokens = cloud_prompt + cloud_completion
    local_cost = (local_tokens / 1_000_000.0) * local_usd_per_m
    cloud_cost = (
        (cloud_prompt / 1_000_000.0) * cloud_input_usd_per_m
        + (cloud_completion / 1_000_000.0) * cloud_output_usd_per_m
    )
    return {
        "localTokens": local_tokens,
        "cloudTokens": cloud_tokens,
        "localEstimatedUsd": round(local_cost, 6),
        "cloudEstimatedUsd": round(cloud_cost, 6),
        "totalEstimatedUsd": round(local_cost + cloud_cost, 6),
        "rateNote": "ballpark composite; not a vendor invoice",
        "cloudInputUsdPerMillion": cloud_input_usd_per_m,
        "cloudOutputUsdPerMillion": cloud_output_usd_per_m,
        "localUsdPerMillion": local_usd_per_m,
    }


def summarize(session_id: str, project: Path | None = None) -> dict[str, object]:
    """Return privacy-safe totals + cost estimate for Learning Session."""
    ledger = _load(session_id, project)
    raw_totals = ledger.get("totals")
    totals = raw_totals if isinstance(raw_totals, dict) else {}
    cost = estimate_cost_usd(totals)
    events = ledger.get("events") if isinstance(ledger.get("events"), list) else []
    runtime_classes = sorted(
        {
            str(event.get("runtimeClass"))
            for event in events
            if isinstance(event, dict) and event.get("runtimeClass") in RUNTIME_CLASSES
        }
    )
    return {
        "schemaVersion": SCHEMA_VERSION,
        "sessionId": _safe_session_id(session_id),
        "rev": int(ledger.get("rev") or 0),
        "synced_rev": int(ledger.get("synced_rev") or 0),
        "eventCount": len(events) if isinstance(events, list) else 0,
        "totals": totals,
        "cost": cost,
        "runtimeClasses": runtime_classes,
        "modelTiers": sorted({str(e.get("model_tier")) for e in events if isinstance(e, dict) and e.get("model_tier") in MODEL_TIERS}),
        "privacy": {
            "storesModelIds": record_model_id_enabled(),
            "storesProviderNames": False,
            "storesPrompts": False,
            "storesPaths": False,
        },
    }


def format_retrospective(summary: dict[str, object]) -> str:
    """Short retrospective paragraph for the Learning Session user summary."""
    cost = summary.get("cost") if isinstance(summary.get("cost"), dict) else {}
    local_tokens = int(cost.get("localTokens") or 0)
    cloud_tokens = int(cost.get("cloudTokens") or 0)
    local_usd = float(cost.get("localEstimatedUsd") or 0.0)
    cloud_usd = float(cost.get("cloudEstimatedUsd") or 0.0)
    total_usd = float(cost.get("totalEstimatedUsd") or 0.0)
    if local_tokens == 0 and cloud_tokens == 0:
        return (
            "Token retrospective: no local or cloud usage events were recorded. "
            "Missing events do not mean the work was free."
        )
    classes = summary.get("runtimeClasses") if isinstance(summary.get("runtimeClasses"), list) else []
    class_note = f" Runtime classes: {', '.join(classes)}." if classes else ""
    return (
        f"Token retrospective: local={local_tokens} tokens (~${local_usd:.4f} API), "
        f"cloud={cloud_tokens} tokens (~${cloud_usd:.4f} ballpark), "
        f"combined~${total_usd:.4f}.{class_note}"
    )



def receipt_enabled() -> bool:
    """True only when the opt-in tool receipt is explicitly requested."""
    return os.environ.get("CHAOS_ENGINE_RUN_RECEIPT") == "1"


def _receipt_path(session_id: str, project: Path | None = None) -> Path:
    return _state_dir(project) / f"{_safe_session_id(session_id)}.tool-receipt.json"


def _numeric_seconds(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _load_receipt_tools(session_id: str, project: Path | None) -> dict[str, dict[str, object]]:
    path = _receipt_path(session_id, project)
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("tool receipt must be a JSON object")
    found: dict[str, dict[str, object]] = {}
    tools = raw.get("tools")
    if not isinstance(tools, list):
        return found
    for item in tools:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            continue
        count = item.get("count")
        found[str(item["name"])] = {
            "count": count if isinstance(count, int) and not isinstance(count, bool) else 0,
            "totalSeconds": item.get("totalSeconds", "unknown"),
        }
    return found


def _accumulate_tool(tools: dict[str, dict[str, object]], name: str, duration: float | None) -> None:
    current = tools.get(name)
    if current is None:
        tools[name] = {"count": 1, "totalSeconds": "unknown" if duration is None else duration}
        return
    count = current.get("count")
    current["count"] = (count if isinstance(count, int) and not isinstance(count, bool) else 0) + 1
    if duration is None:
        current["totalSeconds"] = "unknown"
        return
    previous = _numeric_seconds(current.get("totalSeconds"))
    current["totalSeconds"] = "unknown" if previous is None else previous + duration


def _slowest_tool(tools: list[dict[str, object]]) -> str:
    best_name = "unknown"
    best_total: float | None = None
    for item in tools:
        total = _numeric_seconds(item.get("totalSeconds"))
        name = item.get("name")
        if total is None or not isinstance(name, str):
            continue
        if best_total is None or total > best_total:
            best_total = total
            best_name = name
    return best_name


def _unknown_tokens() -> dict[str, str]:
    return {
        "localPrompt": "unknown",
        "localCompletion": "unknown",
        "cloudPrompt": "unknown",
        "cloudCompletion": "unknown",
        "cache": "unknown",
        "reasoning": "unknown",
    }


def _tokens_and_cost(session_id: str, project: Path | None) -> tuple[dict[str, object], object]:
    path = _ledger_path(session_id, project)
    if not path.is_file():
        return _unknown_tokens(), "unknown"
    raw = json.loads(path.read_text(encoding="utf-8"))
    totals = raw.get("totals") if isinstance(raw, dict) else None
    if not isinstance(totals, dict):
        return _unknown_tokens(), "unknown"
    values: list[int] = []
    for _label, source in _TOKEN_FIELDS:
        value = totals.get(source)
        if isinstance(value, bool) or not isinstance(value, int):
            return _unknown_tokens(), "unknown"
        values.append(value)
    tokens: dict[str, object] = {
        "localPrompt": values[0],
        "localCompletion": values[1],
        "cloudPrompt": values[2],
        "cloudCompletion": values[3],
        "cache": "unknown",
        "reasoning": "unknown",
    }
    cost = estimate_cost_usd(
        {
            "localPromptTokens": values[0],
            "localCompletionTokens": values[1],
            "cloudPromptTokens": values[2],
            "cloudCompletionTokens": values[3],
        }
    )
    return tokens, cost


def _tree_root(module_file: Path) -> Path:
    """Harness tree that contains hooks/.

    A runtime/ module sits one level under that tree. A flat copy sits in it,
    which is where delegate adopt places this file.
    """
    if module_file.parent.name == "runtime":
        return module_file.parents[1]
    return module_file.parent


def _elapsed_seconds(session_id: str) -> object:
    root = str(_tree_root(Path(__file__).resolve()))
    if root not in sys.path:
        sys.path.insert(0, root)
    import hooks.reflection as reflection

    value = reflection.session_elapsed_seconds(session_id)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "unknown"
    return value


def _receipt_payload(
    session_id: str, project: Path | None, tools: dict[str, dict[str, object]]
) -> dict[str, object]:
    rows = [
        {"name": name, "count": tools[name]["count"], "totalSeconds": tools[name]["totalSeconds"]}
        for name in sorted(tools)
    ]
    tokens, cost = _tokens_and_cost(session_id, project)
    return {
        "schemaVersion": 1,
        "sessionId": _safe_session_id(session_id),
        "elapsedSeconds": _elapsed_seconds(session_id),
        "tokens": tokens,
        "tools": rows,
        "slowestTool": _slowest_tool(rows),
        "cost": cost,
    }


def _write_receipt(payload: dict[str, object], project: Path | None) -> Path:
    path = _receipt_path(str(payload["sessionId"]), project)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)
    return path


def note_tool_boundary(
    session_id: str,
    event_name: str,
    tool_call_id: str,
    tool_name: str,
    *,
    now: float | None = None,
    project: Path | None = None,
) -> None:
    """Record one tool boundary. Off mode touches neither memory nor disk."""
    if not receipt_enabled():
        return
    safe = _safe_session_id(session_id)
    stamp = time.monotonic() if now is None else now
    key = (safe, tool_call_id)
    if event_name == "PreToolUse":
        _OPEN_TOOL_CALLS[key] = (tool_name, stamp)
        return
    if event_name not in {"PostToolUse", "PostToolUseFailure"}:
        return
    remembered = _OPEN_TOOL_CALLS.pop(key, None)
    if remembered is None:
        recorded_name = tool_name
        duration = None
    else:
        recorded_name, started = remembered
        duration = stamp - started
    tools = _load_receipt_tools(safe, project)
    _accumulate_tool(tools, recorded_name, _numeric_seconds(duration) if duration is not None else None)
    _write_receipt(_receipt_payload(safe, project, tools), project)


def _render_receipt(payload: dict[str, object]) -> str:
    tokens = payload.get("tokens")
    token_map = tokens if isinstance(tokens, dict) else {}
    tool_rows = payload.get("tools")
    lines = [
        (
            f"Tool receipt {payload.get('sessionId')}: "
            f"elapsed {payload.get('elapsedSeconds')}s; "
            f"slowest {payload.get('slowestTool')}; "
            f"cost {json.dumps(payload.get('cost'), sort_keys=True)}"
        ),
        "tokens "
        + " ".join(
            f"{key}={token_map.get(key, 'unknown')}"
            for key in (
                "localPrompt",
                "localCompletion",
                "cloudPrompt",
                "cloudCompletion",
                "cache",
                "reasoning",
            )
        ),
    ]
    if isinstance(tool_rows, list):
        for tool in tool_rows:
            if not isinstance(tool, dict):
                continue
            lines.append(
                f"{tool.get('name')} count={tool.get('count')} totalSeconds={tool.get('totalSeconds')}"
            )
    return "\n".join(lines) + "\n"


def format_tool_receipt(session_id: str, *, project: Path | None = None) -> str:
    """Usage text for one persisted tool receipt. Missing file prints nothing."""
    path = _receipt_path(session_id, project)
    if not path.is_file():
        return ""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return ""
    return _render_receipt(payload)


def _receipt_section(directory: Path | None) -> str:
    folder = directory if directory is not None else _state_dir()
    if not folder.is_dir():
        return ""
    paths = sorted(path for path in folder.glob("*.tool-receipt.json") if path.is_file())
    if not paths:
        return ""
    owning: Path | None = None
    canonical = directory is None
    if (
        directory is not None
        and folder.name == "session-token-usage"
        and folder.parent.name == ".chaos-engine-state"
    ):
        owning = folder.parent.parent
        canonical = True
    blocks: list[str] = []
    for path in paths:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict) or not isinstance(payload.get("sessionId"), str):
            continue
        if canonical:
            rendered = format_tool_receipt(str(payload["sessionId"]), project=owning)
        else:
            rendered = _render_receipt(payload)
        rendered = rendered.strip("\n")
        if rendered:
            blocks.append(rendered)
    if not blocks:
        return ""
    return "\n".join(blocks) + "\n"


SOFTWARE_WASTES = (
    "partially-done-work",
    "extra-processes",
    "extra-features",
    "task-switching",
    "waiting",
    "motion",
    "defects",
)


def _task_state_dir(project: Path | None = None) -> Path:
    root = project if project is not None else Path.cwd()
    return root / ".chaos-engine-state" / "task-routing-usage"


def _task_ledger_path(task_id: str, project: Path | None = None) -> Path:
    safe = task_id.replace("/", "_").replace("\\", "_")
    return _task_state_dir(project) / f"{safe}.json"


def record_task_usage(
    task_id: str,
    *,
    task_tier: str,
    alias: str,
    cost_class: str,
    service_tier: str = "standard",
    input_tokens: int | str = "unknown",
    cached_input_tokens: int | str = "unknown",
    output_tokens: int | str = "unknown",
    retries: int = 0,
    fallbacks: list[dict] | None = None,
    latency_ms: float | str = "unknown",
    cache_min_tokens: int = 0,
    prefix_tokens: int | None = None,
    rates: dict | None = None,
    project: Path | None = None,
) -> dict:
    """Record per-task routing usage. Never stores model or provider fields."""
    stripped_fallbacks: list[dict] = []
    if fallbacks:
        for fb in fallbacks:
            if not isinstance(fb, dict):
                continue
            clean = {k: v for k, v in fb.items() if k not in ("model", "provider")}
            stripped_fallbacks.append(clean)
    def _tok(val: int | str | None) -> int | str:
        if val is None or val == "unknown":
            return "unknown"
        if isinstance(val, bool):
            return "unknown"
        try:
            v = int(val)
            return max(v, 0)
        except (ValueError, TypeError):
            return "unknown"
    input_t = _tok(input_tokens)
    cached_t = _tok(cached_input_tokens)
    output_t = _tok(output_tokens)
    estimated_cost_usd: float | str = "unknown"
    if rates and isinstance(rates, dict):
        numeric_input = input_t if isinstance(input_t, int) else None
        numeric_output = output_t if isinstance(output_t, int) else None
        numeric_cached = cached_t if isinstance(cached_t, int) else None
        rate_input = rates.get("input")
        rate_output = rates.get("output")
        rate_cached = rates.get("cached_input")
        if (numeric_input is not None and rate_input is not None
                and numeric_output is not None and rate_output is not None):
            try:
                cost = 0.0
                cost += (numeric_input / 1_000_000.0) * float(rate_input)
                if numeric_cached is not None and numeric_cached > 0 and rate_cached is not None:
                    cost -= (numeric_cached / 1_000_000.0) * float(rate_input)
                    cost += (numeric_cached / 1_000_000.0) * float(rate_cached)
                cost += (numeric_output / 1_000_000.0) * float(rate_output)
                estimated_cost_usd = round(cost, 8)
            except (ValueError, TypeError, ZeroDivisionError):
                estimated_cost_usd = "unknown"
    cache_advisory: str | None = None
    if prefix_tokens is not None and cache_min_tokens > 0 and prefix_tokens < cache_min_tokens:
        cache_advisory = f"prefix_tokens ({prefix_tokens}) below cache_min_tokens ({cache_min_tokens}); consider increasing context or using caching"
    record = {
        "task_id": task_id,
        "task_tier": task_tier,
        "alias": alias,
        "cost_class": cost_class,
        "service_tier": service_tier,
        "input_tokens": input_t,
        "cached_input_tokens": cached_t,
        "output_tokens": output_t,
        "retries": retries,
        "fallbacks": stripped_fallbacks,
        "latency_ms": latency_ms if latency_ms == "unknown" else (float(latency_ms) if not isinstance(latency_ms, bool) else "unknown"),
        "cache_min_tokens": cache_min_tokens,
        "prefix_tokens": prefix_tokens,
        "estimated_cost_usd": estimated_cost_usd,
        "cache_advisory": cache_advisory,
    }
    path = _task_ledger_path(task_id, project)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)
    return record


def format_task_usage_report(
    task_id: str | None = None,
    *,
    fixture_dir: Path | None = None,
    project: Path | None = None,
) -> str:
    """Per-task or aggregate routing usage report."""
    folder = fixture_dir if fixture_dir is not None else _task_state_dir(project)
    if not folder.is_dir():
        return "No task-routing-usage data found.\n"
    paths = sorted(p for p in folder.glob("*.json") if p.is_file() and not p.name.endswith(".tmp"))
    if task_id:
        safe_id = task_id.replace("/", "_").replace("\\", "_")
        specific = folder / f"{safe_id}.json"
        if specific.is_file():
            paths = [specific]
        else:
            return f"No usage data found for task: {task_id}\n"
    if not paths:
        return "No task-routing-usage records found.\n"
    tiers: dict[str, list[dict]] = {}
    total_estimated_cost: float = 0.0
    free_cheap_count = 0
    total_records = 0
    cache_advisories: list[str] = []
    saw_cached_int = False
    for path in paths:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(record, dict):
            continue
        tier = record.get("task_tier", "unknown")
        tiers.setdefault(tier, []).append(record)
        total_records += 1
        ec = record.get("estimated_cost_usd")
        if isinstance(ec, (int, float)) and not isinstance(ec, bool):
            total_estimated_cost += float(ec)
        cc = record.get("cost_class", "")
        if cc in ("free", "cheap"):
            free_cheap_count += 1
        ca = record.get("cache_advisory")
        if ca:
            cache_advisories.append(ca)
        ct = record.get("cached_input_tokens")
        if isinstance(ct, int) and not isinstance(ct, bool):
            saw_cached_int = True
    free_cheap_share = free_cheap_count / total_records if total_records > 0 else 0.0
    lines = ["=== Task Routing Usage Report ==="]
    lines.append(f"Total records: {total_records}")
    for tier_name in sorted(tiers):
        recs = tiers[tier_name]
        total_input = 0
        total_cached = 0
        total_output = 0
        retries_sum = 0
        fallback_count = 0
        cost_for_tier: float = 0.0
        for r in recs:
            it = r.get("input_tokens")
            ct = r.get("cached_input_tokens")
            ot = r.get("output_tokens")
            if isinstance(it, int) and not isinstance(it, bool):
                total_input += it
            if isinstance(ct, int) and not isinstance(ct, bool):
                total_cached += ct
            if isinstance(ot, int) and not isinstance(ot, bool):
                total_output += ot
            retries_sum += r.get("retries", 0) if isinstance(r.get("retries"), int) and not isinstance(r.get("retries"), bool) else 0
            fb = r.get("fallbacks")
            if isinstance(fb, list):
                fallback_count += len(fb)
            ec = r.get("estimated_cost_usd")
            if isinstance(ec, (int, float)) and not isinstance(ec, bool):
                cost_for_tier += float(ec)
        lines.append(f"\n--- Tier: {tier_name} ({len(recs)} tasks) ---")
        lines.append(f"  Total input tokens:   {total_input}")
        if not saw_cached_int:
            lines.append("  Total cached tokens:  unknown")
        else:
            lines.append(f"  Total cached tokens:  {total_cached}")
        if total_input > 0 and isinstance(total_cached, int):
            cached_share = f"{(total_cached / total_input) * 100:.1f}%"
        elif total_input > 0:
            cached_share = "unknown"
        else:
            cached_share = "unknown"
        if not saw_cached_int:
            cached_share_display = "unknown"
        else:
            cached_share_display = cached_share
        lines.append(f"  Cached share:         {cached_share_display}")
        lines.append(f"  Total output tokens:  {total_output}")
        lines.append(f"  Total retries:        {retries_sum}")
        lines.append(f"  Total fallbacks:      {fallback_count}")
        if cost_for_tier > 0 or any(isinstance(r.get("estimated_cost_usd"), (int, float)) and not isinstance(r.get("estimated_cost_usd"), bool) for r in recs):
            lines.append(f"  Estimated cost (USD): {round(cost_for_tier, 8)}")
        else:
            lines.append("  Estimated cost (USD): unknown")
    if total_estimated_cost > 0 or any(
        isinstance(r.get("estimated_cost_usd"), (int, float)) and not isinstance(r.get("estimated_cost_usd"), bool)
        for recs in tiers.values() for r in recs
    ):
        lines.append(f"\n--- Summary ---")
        lines.append(f"  Total estimated cost: {round(total_estimated_cost, 8)} USD")
    if free_cheap_share > 0:
        lines.append(f"  Share served by free/cheap candidates: {free_cheap_share * 100:.1f}%")
    for ca in cache_advisories:
        lines.append(f"  Cache advisory: {ca}")
    return "\n".join(lines) + "\n"


def normalize_software_wastes(value: object) -> dict | str:
    """Tag or waive Poppendieck's seven software wastes. Unknown names are dropped."""
    if value is None or value == "unmeasured":
        return "unmeasured"
    tagged: list[str] = []
    waived: list[str] = []
    if isinstance(value, dict):
        pairs = value.items()
    elif isinstance(value, list):
        pairs = ((item, "tagged") for item in value)
    else:
        pairs = ()
    for name, state in pairs:
        key = str(name).strip()
        if key not in SOFTWARE_WASTES:
            continue
        mark = state.strip().casefold() if isinstance(state, str) else state
        if mark in {"waived", "waive"}:
            if key not in waived:
                waived.append(key)
            continue
        if key not in tagged:
            tagged.append(key)
    return {"tagged": tagged, "waived": waived}


def feedback_receipt(value: object) -> dict | str:
    """Id, accepted, and at. Prompt and transcript text are not a receipt."""
    if not isinstance(value, dict):
        return "unmeasured"
    kept: dict[str, object] = {}
    for key in ("id", "accepted", "at"):
        if key in value:
            kept[key] = value[key]
    return kept or "unmeasured"


def _digest_field(value: object) -> int | str:
    """A waste number, or unmeasured. Never a transcript."""
    if value is None or value == "unmeasured":
        return "unmeasured"
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return "unmeasured"
    return value


def waste_digest(
    *,
    token_waste: int | None = None,
    context_waste: int | None = None,
    rework_waste: int | None = None,
    wip_items: int | None = None,
    wip_branches: int | None = None,
    wip_open_prs: int | None = None,
    pr_size: int | None = None,
    cycle_time_seconds: int | None = None,
    source: str = "unmeasured",
) -> dict[str, object]:
    """Digest fields for tool.py usage and the handoff. No prompt or transcript text."""
    return {
        "tokenWaste": _digest_field(token_waste),
        "contextWaste": _digest_field(context_waste),
        "reworkWaste": _digest_field(rework_waste),
        "wip": {
            "items": _digest_field(wip_items),
            "branches": _digest_field(wip_branches),
            "openPrs": _digest_field(wip_open_prs),
        },
        "prSize": _digest_field(pr_size),
        "cycleTimeSeconds": _digest_field(cycle_time_seconds),
        "source": source if source in {"unmeasured", "digest", "fixture"} else "unmeasured",
    }


def fixture_scorecard() -> dict[str, object]:
    """Synthetic scorecard. Not a measured n>=5 campaign."""
    card = waste_digest(
        token_waste=120,
        context_waste=400,
        rework_waste=2,
        wip_items=1,
        wip_branches=1,
        wip_open_prs=4,
        pr_size=90,
        cycle_time_seconds=86400,
        source="fixture",
    )
    card["label"] = "fixture, not a measured n>=5 campaign"
    return card


def _row_digests(document: dict) -> dict[str, object]:
    waste = document.get("waste") if isinstance(document.get("waste"), dict) else {}
    wip = document.get("wip") if isinstance(document.get("wip"), dict) else {}
    digest = waste_digest(
        token_waste=waste.get("tokenWaste") if "tokenWaste" in waste else None,
        context_waste=waste.get("contextWaste") if "contextWaste" in waste else None,
        rework_waste=waste.get("reworkWaste") if "reworkWaste" in waste else None,
        wip_items=wip.get("items") if "items" in wip else None,
        wip_branches=wip.get("branches") if "branches" in wip else None,
        wip_open_prs=wip.get("openPrs") if "openPrs" in wip else None,
        pr_size=document.get("prSize") if "prSize" in document else None,
        cycle_time_seconds=document.get("cycleTimeSeconds") if "cycleTimeSeconds" in document else None,
        source=str(waste.get("source") or ("digest" if waste or wip else "unmeasured")),
    )
    if "softwareWastes" in waste or "software_wastes" in waste:
        digest["softwareWastes"] = normalize_software_wastes(
            waste.get("softwareWastes", waste.get("software_wastes"))
        )
    else:
        digest["softwareWastes"] = "unmeasured"
    if "feedbackReceipt" in document:
        raw_feedback = document.get("feedbackReceipt")
    elif "feedback_receipt" in document:
        raw_feedback = document.get("feedback_receipt")
    else:
        raw_feedback = None
    digest["feedbackReceipt"] = feedback_receipt(raw_feedback) if raw_feedback is not None else "unmeasured"
    return digest


def usage_rows(directory: Path | None = None) -> list[dict[str, object]]:
    """One row per recorded task ledger (#6414): tokens in and out plus ballpark cost."""
    folder = directory if directory is not None else _state_dir()
    rows = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        if path.name.endswith(".tool-receipt.json"):
            continue
        document = json.loads(path.read_text(encoding="utf-8"))
        totals = document.get("totals", {}) if isinstance(document, dict) else {}
        if not isinstance(totals, dict):
            totals = {}
        tokens_in = int(totals.get("localPromptTokens", 0)) + int(totals.get("cloudPromptTokens", 0))
        tokens_out = int(totals.get("localCompletionTokens", 0)) + int(totals.get("cloudCompletionTokens", 0))
        cost = float(estimate_cost_usd(totals)["totalEstimatedUsd"])
        digests = _row_digests(document if isinstance(document, dict) else {})
        rows.append({
            "task": path.stem,
            "tokensIn": tokens_in,
            "tokensOut": tokens_out,
            "estimatedUsd": cost,
            "tokenWaste": digests["tokenWaste"],
            "contextWaste": digests["contextWaste"],
            "reworkWaste": digests["reworkWaste"],
            "wip": digests["wip"],
            "prSize": digests["prSize"],
            "cycleTimeSeconds": digests["cycleTimeSeconds"],
            "wasteSource": digests["source"],
            "softwareWastes": digests["softwareWastes"],
            "feedbackReceipt": digests["feedbackReceipt"],
        })
    return rows


def usage_json(directory: Path | None = None) -> str:
    """JSON passthrough of the usage rows."""
    return json.dumps(usage_rows(directory), sort_keys=True)


def usage_table(directory: Path | None = None) -> str:
    """Markdown table for usage and repository artifact reports."""
    lines = [
        "| Task | Tokens in | Tokens out | Est. cost (USD) | Token waste | Context waste | Rework |",
        "|---|---|---|---|---|---|---|",
    ]
    lines += [
        (
            f"| {row['task']} | {row['tokensIn']} | {row['tokensOut']} | {row['estimatedUsd']:.4f} | "
            f"{row['tokenWaste']} | {row['contextWaste']} | {row['reworkWaste']} |"
        )
        for row in usage_rows(directory)
    ]
    text = "\n".join(lines) + "\n"
    extra = _receipt_section(directory)
    if not extra:
        return text
    return text + extra


TELEMETRY_RELPATH=Path(".chaos-engine-state/host-telemetry.json")
def _f(v):
 try:return None if v is None or isinstance(v,bool) else float(v)
 except (TypeError,ValueError):return None
def _w06(p,s):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);t=p.with_name(f".{p.name}.{os.getpid()}.tmp");fd=os.open(t,os.O_CREAT|os.O_TRUNC|os.O_WRONLY,0o600)
 try:os.write(fd,s.encode())
 finally:os.close(fd)
 os.chmod(t,0o600);os.replace(t,p);return p
def parse_statusline_payload(p,*,now=None):
 cx,rc=p.get("context_window") or {},p.get("prompt_cache") or {}
 i,w,u=_f(cx.get("total_input_tokens")) or 0,_f(cx.get("context_window_size")) or 0,cx.get("current_usage") or {}
 cr,cw,ac=_f(u.get("cache_read_input_tokens")) or 0,_f(u.get("cache_creation_input_tokens")) or 0,_f(cx.get("used_percentage"))
 d=cr+cw+(_f(u.get("input_tokens",i)) or 0);ht=round(cr/d,4) if d else _f(rc.get("hit_ratio"))
 return {"schema_version":1,"updated_at":round(now or time.time(),3),"full_window_pct":round(i*100/w,2) if w>0 else None,"autocompact_used_pct":round(ac,2) if ac is not None else None,"prompt_cache":{"warm":bool(ht and ht>=.5 and cr>0),"hit_ratio":ht,"cache_write_tokens":int(cw),"last_miss_cause":str(rc.get("last_miss_cause") or "")[:80] or None}}
def write_host_telemetry(wd,r):return _w06(Path(wd)/TELEMETRY_RELPATH,json.dumps(r,sort_keys=True)+"\n")
def read_fresh_host_telemetry(wd,*,max_age_seconds=300.,now=None):
 try:r=json.loads((Path(wd)/TELEMETRY_RELPATH).read_text(encoding="utf-8"))
 except (OSError,ValueError):return None
 return r if isinstance(r,dict) and (ts:=_f(r.get("updated_at"))) is not None and 0<=(now or time.time())-ts<max_age_seconds else None
def statusline_cli(wd,*,raw_stdin="",as_json=False):
 r=None
 try:
  if raw_stdin.strip():r=parse_statusline_payload(json.loads(raw_stdin));write_host_telemetry(wd,r)
  else:r=read_fresh_host_telemetry(wd)
 except Exception:pass  # nosec B110
 print(json.dumps(r or {}) if as_json else f"CE ctx={r['full_window_pct']} ac={r['autocompact_used_pct']}" if r else "CE ctx=?");return 0


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if argv[:2] == ["usage", "report"]:
        argv = ["report"] + argv[2:]
    elif argv and argv[0] == "usage":
        argv = ["usage"] + argv[1:]
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    rec = sub.add_parser("record", help="append a local or cloud usage event")
    rec.add_argument("--session-id", required=True)
    rec.add_argument("--channel", required=True, choices=sorted(CHANNELS))
    rec.add_argument("--prompt-tokens", type=int, required=True)
    rec.add_argument("--completion-tokens", type=int, required=True)
    rec.add_argument(
        "--runtime-class",
        default="unknown",
        choices=sorted(RUNTIME_CLASSES),
        help="coarse runtime class (never a model id)",
    )

    summ = sub.add_parser("summarize", help="JSON totals + cost estimate")
    summ.add_argument("--session-id", required=True)
    summ.add_argument("--text", action="store_true", help="print retrospective text instead of JSON")

    usage_cmd = sub.add_parser("usage", help="Markdown table of task token usage (#6414)")
    usage_cmd.add_argument("--fixture", type=Path, default=None, help="directory of ledger JSON files")
    usage_cmd.add_argument("--json", action="store_true", help="print rows as JSON")
    usage_cmd.add_argument("--statusline", action="store_true")
    usage_cmd.add_argument("--project", type=Path, default=Path("."))

    report_cmd = sub.add_parser("report", help="Task routing usage report (REQ-14)")
    report_cmd.add_argument("--task", type=str, default=None, help="specific task ID to report")
    report_cmd.add_argument("--fixture", type=Path, default=None, help="directory of task-routing-usage JSON files")
    report_cmd.add_argument("--json", action="store_true", help="print rows as JSON")

    args = parser.parse_args(argv)
    try:
        if args.command == "report":
            print(format_task_usage_report(args.task, fixture_dir=args.fixture))
            return 0
        if args.command == "usage":
            if args.statusline:
                raw = sys.stdin.read() if not sys.stdin.isatty() else ""
                return statusline_cli(args.project, raw_stdin=raw, as_json=args.json)
            print(usage_json(args.fixture) if args.json else usage_table(args.fixture).rstrip("\n"))
            return 0
        if args.command == "record":
            ledger = record(
                args.session_id,
                channel=args.channel,
                prompt_tokens=args.prompt_tokens,
                completion_tokens=args.completion_tokens,
                runtime_class=args.runtime_class,
            )
            print(json.dumps({"ok": True, "totals": ledger["totals"]}, sort_keys=True))
            return 0
        if args.command == "summarize":
            summary = summarize(args.session_id)
            if args.text:
                print(format_retrospective(summary))
            else:
                print(json.dumps(summary, sort_keys=True))
            return 0
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(f"unknown command: {args.command}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
