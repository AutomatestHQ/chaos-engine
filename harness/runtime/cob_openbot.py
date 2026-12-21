"""Clean-room CopilotKit OpenBot lessons, kept separate from Nightly Labs openbot (#1146)."""
from __future__ import annotations
import json, re, time
from pathlib import Path
INITIATORS = frozenset({"person", "routine", "responsibility", "handoff", "deployment", "unknown"})
REASONING = frozenset({"anthropic.redacted_thinking", "openai.encrypted_content", "google.thought_signature"})
FAMILY = (("anthropic", re.compile(r"(^|[./:])claude-")), ("google", re.compile(r"(^|[./:])gemini-")), ("xai", re.compile(r"(^|[./:])grok-")), ("openai", re.compile(r"(^|[./:])(gpt-|o[0-9]+(-|$)|codex-)")))
HANDOFF_MAX_DEPTH = 3
HANDOFF_MAX_PER_RUN = 8
UNATTENDED_STEP_CAP = 100
RUNS_PER_HOUR = 30
RUNS_PER_DAY = 720
AGED_TOOL_TOKENS = 150000
def family_of(model_id: str) -> str:
    text = str(model_id or "").casefold()
    for name, pat in FAMILY:
        if pat.search(text):
            return name
    return "unknown"
def route_for(auth_kind: str, endpoint_host: str, model_id: str, policy: dict | None = None) -> dict:
    policy = policy or {}
    routes = policy.get("routes") if isinstance(policy.get("routes"), list) else []
    host = str(endpoint_host or "").casefold()
    for row in routes:
        if str(row.get("sign_in") or "") == auth_kind and str(row.get("host") or "").casefold() == host:
            return dict(row)
    for row in routes:
        if str(row.get("host") or "").casefold() == host:
            return dict(row)
    fam = family_of(model_id)
    for row in routes:
        if str(row.get("family") or "") == fam:
            return dict(row)
    return {"family": fam, "verified": False, "absent_cache_read": "unknown"}
def normalize_usage(raw: dict, route: dict) -> dict:
    verified = bool(route.get("verified"))
    cached = raw.get("cache_read")
    if cached is None:
        cached_out = 0 if verified and route.get("absent_cache_read") == "zero" else "unknown"
    else:
        cached_out = cached
    inp = raw.get("input")
    if route.get("input_includes_cached") and isinstance(inp, int) and isinstance(cached, int):
        inp = max(0, inp - cached)
    return {"input": inp if inp is not None else "unknown", "cache_read": cached_out, "verified": verified}
def carry_reasoning(blocks: list, from_family: str, to_family: str) -> list:
    kept = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        kind = str(block.get("type") or "")
        if kind not in REASONING:
            kept.append(block)
            continue
        if from_family != to_family or not block.get("signature"):
            continue
        kept.append(block)
    return kept
def narrow_tools(catalog: list[str], skill_tools: list[str] | None, *, classified: bool = True) -> dict:
    names = [str(x) for x in catalog]
    if not skill_tools or len(names) <= 12 or not classified:
        return {"tools": names, "narrowed": False, "event": "mcp.tools_narrowed"}
    allow = set(skill_tools)
    picked = [n for n in names if n in allow]
    return {"tools": picked or names, "narrowed": bool(picked), "event": "mcp.tools_narrowed"}
def defer_tools(tools: list[str], core: list[str] | None = None) -> dict:
    if len(tools) <= 50:
        return {"resident": list(tools), "deferred": []}
    keep = [t for t in tools if t in set(core or tools[:8])]
    return {"resident": keep, "deferred": [t for t in tools if t not in keep]}
def concurrent_ok(n: int) -> bool:
    return int(n) <= 10
def evict_aged(steps: list[dict], cumulative_tokens: int) -> list[dict]:
    if cumulative_tokens <= AGED_TOOL_TOKENS or len(steps) <= 2:
        return steps
    kept = []
    for i, step in enumerate(steps):
        if i >= len(steps) - 2 or step.get("kind") in {"user", "skill"}:
            kept.append(step)
        else:
            kept.append({"kind": "digest", "pointer": step.get("digest") or "scratch"})
    return kept
def receipt_ok(initiator_kind: str, watched: bool) -> dict:
    kind = initiator_kind if initiator_kind in INITIATORS else "unknown"
    return {"initiator_kind": kind, "watched": bool(watched)}
def unattended_block(initiator_kind: str, watched: bool, *, hour_runs: int, day_runs: int, steps: int, handoff_depth: int, handoffs: int) -> str:
    if initiator_kind == "person" and watched:
        return ""
    if hour_runs >= RUNS_PER_HOUR or day_runs >= RUNS_PER_DAY:
        return "CE_UNATTENDED_RATE_CAP"
    if steps > UNATTENDED_STEP_CAP:
        return "CE_UNATTENDED_STEP_CAP"
    if handoff_depth > HANDOFF_MAX_DEPTH or handoffs > HANDOFF_MAX_PER_RUN:
        return "CE_HANDOFF_CAP"
    return ""
def parts_not_loaded(parts: list[dict]) -> dict:
    clean = []
    for part in parts:
        name = str(part.get("name") or "")[:80]
        if name and not all(32 <= ord(ch) < 127 for ch in name):
            name = ""
        clean.append({"part": str(part.get("part") or ""), "reason": str(part.get("reason") or "failed"), **({"name": name} if name else {})})
    return {"type": "CUSTOM", "name": "chaos.parts-not-loaded", "value": {"parts": clean}}
def tool_result_frame(call_id: str, content: str) -> dict:
    return {"type": "TOOL_CALL_RESULT", "toolCallId": call_id, "content": str(content)}
def export_tenant(out_dir: Path, skills: list[dict]) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for skill in skills:
        tools = [str(t) for t in (skill.get("skill_tools") or skill.get("allowed-tools") or [])]
        rows.append({"id": skill.get("id"), "skill_tools": tools, "narrows": True})
    skill_lines = ["pure_narrowing: true", "skills:"]
    for row in rows:
        skill_lines.append(f"- id: {row['id']}")
        skill_lines.append("  narrows: true")
        if row["skill_tools"]:
            skill_lines.append("  skill_tools:")
            for tool in row["skill_tools"]:
                skill_lines.append(f"  - {tool}")
        else:
            skill_lines.append("  skill_tools: []")
    (out / "skills.yaml").write_text("\n".join(skill_lines) + "\n", encoding="utf-8")
    (out / "agents.yaml").write_text("protocol: \"1.0\"\nendpoint: agui_stream\nreject:\n- channels.allowed_groups\n", encoding="utf-8")
    cedar = (
        "forbid (principal, action, resource)\n"
        "when { context.mutating == true && !context.chaos_session_acked };\n"
    )
    (out / "chaos-entry-gate.cedar").write_text(cedar, encoding="utf-8")
    capsule = {"kind": "skill", "id": "chaos-engine-bootstrap", "pinned": True, "entry": "tool.py entry --full"}
    (out / "bootstrap-skill.json").write_text(json.dumps(capsule, indent=2) + "\n", encoding="utf-8")
    return {"skills": len(rows), "host": "copilotkit-openbot", "cedar_policy": "chaos-entry-gate.cedar", "bootstrap_skill": capsule}
def load_policy(path: Path | None = None) -> dict:
    target = Path(path) if path else Path(__file__).with_name("model_call_policy.json")
    return json.loads(target.read_text(encoding="utf-8")) if target.is_file() else {"routes": []}
