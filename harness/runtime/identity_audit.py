#!/usr/bin/env python3
"""Content-free identity audit log, circuit breaker, notices, and 4.5 formatter (#809)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import json
import os
from pathlib import Path
import re
import time

HOURLY_NOTICE = "host sent no session id; lifecycle gates OFF; stateless guards ON; run doctor"
AUDIT_FILENAME = "identity-health.jsonl"
POLICY_STATE_FILENAME = "identity-policy.json"
CIRCUIT_BREAKER_THRESHOLD = 3
CIRCUIT_BREAKER_WINDOW_SECONDS = 60
DOCTOR_FAIL_THRESHOLD = 3
DOCTOR_FAIL_WINDOW_SECONDS = 3600
MESSAGE_MAX_BYTES = 1024

_HOST_HOOK_FILES_DISPLAY = {
    "claude": "~/.claude/settings.json",
    "codex": "~/.codex/hooks.json",
    "cursor": "~/.cursor/hooks.json",
    "grok": "~/.grok/hooks/chaos-engine-user.json",
    "gemini": "~/.gemini/settings.json",
    "copilot": "~/.copilot/hooks/chaos-engine-user.json",
    "opencode": "~/.config/opencode/plugins/chaos-engine.js",
    "antigravity": "~/.gemini/config/hooks.json",
    "grok-bot": "host hook config",
    "openbot": "host hook config",
}
_INSTRUCTION_ONLY_FALLBACK = frozenset({"grok-bot", "openbot"})

_NON_SESSION_HEALTH_EVENTS = frozenset({"HooksCLI", "UserUninstall"})

_HOST_ENV_LABELS = {
    "codex": "CODEX_THREAD_ID",
    "grok": "GROK_SESSION_ID",
    "opencode": "OPENCODE_SESSION_ID",
}


def append_health_event(
    *,
    state_root: Path,
    host: str,
    event: str,
    tier: str,
    source: str,
    policy: str,
    decision: str,
    code: str,
    raw_fields: Sequence[str] = (),
    env_markers: Sequence[str] = (),
    gate: str = "",
    now: float | None = None,
) -> None:
    """Append a strictly content-free identity telemetry record."""
    ts = round(float(time.time() if now is None else now), 6)
    record: dict[str, object] = {
        "schemaVersion": 1,
        "ts": ts,
        "host": (host or "unknown").strip().lower(),
        "event": event or "",
        "tier": tier or "none",
        "source": source or "none",
        "strong": tier in {"T0", "T1"},
        "policy": policy or "strict",
        "decision": decision or "allow",
        "code": code or "CE_OK",
        "rawFields": [str(k) for k in raw_fields],
        "envMarkers": [str(k) for k in env_markers],
    }
    if gate:
        record["gate"] = gate
    path = state_root / AUDIT_FILENAME
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
    except OSError:
        return


def _read_health_records(state_root: Path, max_lines: int = 2000) -> list[dict[str, object]]:
    path = state_root / AUDIT_FILENAME
    if max_lines <= 0 or not path.is_file() or path.is_symlink():
        return []
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            pos = handle.tell()
            if pos == 0:
                return []
            chunks: list[bytes] = []
            newlines = 0
            while pos > 0 and newlines <= max_lines + 1:
                step = min(65536, pos)
                pos -= step
                handle.seek(pos)
                block = handle.read(step)
                chunks.append(block)
                newlines += block.count(b"\n")
            data = b"".join(reversed(chunks))
        lines = data.decode("utf-8", errors="replace").splitlines()[-max_lines:]
    except OSError:
        return []
    out: list[dict[str, object]] = []
    for line in lines:
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def read_policy_state(state_root: Path) -> dict[str, object]:
    path = state_root / POLICY_STATE_FILENAME
    if not path.is_file() or path.is_symlink():
        return {"schemaVersion": 1, "hosts": {}}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schemaVersion": 1, "hosts": {}}
    if not isinstance(doc, dict):
        return {"schemaVersion": 1, "hosts": {}}
    hosts = doc.get("hosts")
    return {"schemaVersion": 1, "hosts": dict(hosts) if isinstance(hosts, dict) else {}}


def _write_policy_state(state_root: Path, state: dict[str, object]) -> None:
    path = state_root / POLICY_STATE_FILENAME
    try:
        state_root.mkdir(parents=True, exist_ok=True)
        tmp = state_root / f".{POLICY_STATE_FILENAME}.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(path)
    except OSError:
        return


def reset_circuit_breaker(state_root: Path, host: str) -> None:
    norm = host.strip().lower()
    state = read_policy_state(state_root)
    hosts = state.get("hosts", {})
    if isinstance(hosts, dict) and norm in hosts:
        del hosts[norm]
        _write_policy_state(state_root, state)


def clear_expired_circuit_breakers(
    state_root: Path,
    host: str | None = None,
    *,
    now: float | None = None,
    max_age_seconds: float = DOCTOR_FAIL_WINDOW_SECONDS,
) -> list[str]:
    """Remove expired circuit-breaker entries for one host or all hosts (#940)."""
    ts = time.time() if now is None else float(now)
    state = read_policy_state(state_root)
    hosts = state.get("hosts", {})
    if not isinstance(hosts, dict) or not hosts:
        return []
    targets = [host.strip().lower()] if host else list(hosts.keys())
    cleared: list[str] = []
    for name in targets:
        entry = hosts.get(name)
        if not isinstance(entry, dict) or entry.get("reason") != "circuit-breaker":
            continue
        triggered_at = float(entry.get("triggeredAt") or 0)
        summary = summarize_host_health(state_root, name, now=ts)
        expired = ts - triggered_at >= max_age_seconds
        healed = summary.get("state") == "healthy" and int(summary.get("recentDenies") or 0) == 0
        if expired or healed:
            del hosts[name]
            cleared.append(name)
    if cleared:
        _write_policy_state(state_root, state)
    return cleared


def effective_identity_policy(
    *,
    host: str,
    layer: str,
    state_root: Path,
    data_root: Path,
    env: Mapping[str, str] | None = None,
    reliability: str | None = None,
) -> str:
    env_map = os.environ if env is None else env
    norm = (host or "").strip().lower()
    state = read_policy_state(state_root)
    hosts = state.get("hosts", {})
    if isinstance(hosts, dict):
        entry = hosts.get(norm)
        if isinstance(entry, dict) and entry.get("policy") == "degrade":
            return "degrade"
    env_val = str(env_map.get("CHAOS_ENGINE_IDENTITY_POLICY") or "").strip().lower()
    if env_val in {"strict", "degrade"}:
        return env_val
    if layer == "user":
        receipt_path = data_root / "user-receipt.json"
        if receipt_path.is_file() and not receipt_path.is_symlink():
            try:
                rec = json.loads(receipt_path.read_text(encoding="utf-8"))
                pol = str((rec if isinstance(rec, dict) else {}).get("identityPolicy") or "").strip().lower()
                if pol in {"strict", "degrade"}:
                    return pol
            except (OSError, ValueError):
                pass
        return "degrade"
    if reliability is not None:
        return "strict" if reliability == "verified" else "degrade"
    return "strict"


def maybe_trip_circuit_breaker(
    *,
    state_root: Path,
    host: str,
    policy: str,
    tier: str,
    now: float | None = None,
) -> bool:
    """Switch host from strict to degrade after 3+ weak-identity denies within 60s."""
    if policy != "strict" or tier not in {"T2", "T3", "none"}:
        return False
    norm = (host or "unknown").strip().lower()
    ts = time.time() if now is None else float(now)
    cutoff = ts - CIRCUIT_BREAKER_WINDOW_SECONDS
    recent = 0
    for rec in _read_health_records(state_root):
        if (
            str(rec.get("host") or "").lower() == norm
            and float(rec.get("ts") or 0) >= cutoff
            and rec.get("decision") == "deny"
            and str(rec.get("code") or "").startswith("CE_SESSION_REQUIRED")
            and rec.get("tier") in {"T2", "T3", "none"}
        ):
            recent += 1
    if recent < CIRCUIT_BREAKER_THRESHOLD:
        return False
    state = read_policy_state(state_root)
    hosts = state.setdefault("hosts", {})
    if isinstance(hosts, dict):
        hosts[norm] = {
            "policy": "degrade",
            "triggeredAt": int(ts),
            "reason": "circuit-breaker",
        }
        _write_policy_state(state_root, state)
    append_health_event(
        state_root=state_root,
        host=norm,
        event="CircuitBreaker",
        tier=tier,
        source="circuit-breaker",
        policy="degrade",
        decision="allow",
        code="CE_CIRCUIT_BREAKER",
        now=ts,
    )
    return True


def should_emit_hourly_notice(
    state_root: Path,
    host: str,
    *,
    now: float | None = None,
    mark: bool = True,
) -> bool:
    safe_host = re.sub(r"[^a-z0-9_-]+", "_", (host or "unknown").strip().lower()) or "unknown"
    marker = state_root / "identity" / f"notice-{safe_host}.ts"
    ts = int(time.time() if now is None else now)
    if marker.is_file() and not marker.is_symlink():
        try:
            prev = int(marker.read_text(encoding="utf-8").strip() or "0")
            if ts - prev < 3600:
                return False
        except (OSError, ValueError):
            pass
    if mark:
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(f"{ts}\n", encoding="utf-8")
        except OSError:
            pass
    return True


def format_gate_block_message(
    *,
    gate: str,
    host: str,
    python_bin: str = "python3",
    tool_path: str = "tool.py",
    hook_file: str = "",
    data_dir: str = "",
) -> str:
    """Format the <=1 KB Section 4.5 recovery message."""
    norm = (host or "unknown").strip().lower()
    env_label = _HOST_ENV_LABELS.get(norm, "GROK_SESSION_ID")
    hf = hook_file or _HOST_HOOK_FILES_DISPLAY.get(norm, "host hook config")
    dd = data_dir or "~/.local/share/chaos-engine"

    def _render(py_s: str, tool_s: str, hf_s: str, dd_s: str) -> str:
        return (
            f"ChaosEngine blocked this action (CE_SESSION_REQUIRED_FOR_GATE, gate={gate}).\n"
            f'Why: host "{norm}" sent no session id (tried: session_id, conversation_id, {env_label}, transcript_path, process fingerprint), so "{gate}" cannot confirm the required earlier step happened in this session.\n'
            "Not affected: read-only commands, ChaosEngine doctor/install/repair/uninstall, and all other commands.\n"
            f"Fix: `{py_s} {tool_s} doctor --host {norm}`, or `{py_s} {tool_s} hooks disable --host {norm}` (undo: `hooks enable`).\n"
            f"If every command is blocked: remove this host's ChaosEngine entries from {hf_s}, or create {dd_s}/hooks.disabled.{norm}, from any editor or terminal outside the agent."
        )

    msg = _render(python_bin, tool_path, hf, dd)
    if len(msg.encode("utf-8")) <= MESSAGE_MAX_BYTES:
        return msg
    msg = _render(Path(python_bin).name, "tool.py", Path(hf).name if "/" in hf else hf, "~/.../chaos-engine")
    encoded = msg.encode("utf-8")
    if len(encoded) > MESSAGE_MAX_BYTES:
        msg = encoded[: MESSAGE_MAX_BYTES - 3].decode("utf-8", errors="ignore") + "..."
    return msg


def _load_host_manifest(manifest_path: Path | None = None) -> dict[str, dict[str, object]]:
    """Return host id -> {'hooks': list, 'identity': dict} from host-adapter.v1.json."""
    path = manifest_path or (Path(__file__).resolve().parents[1] / "schemas" / "host-adapter.v1.json")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        entries = doc.get("hosts", []) if isinstance(doc, dict) else []
    except (OSError, ValueError):
        entries = []
    out: dict[str, dict[str, object]] = {}
    for entry in entries:
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            hooks = entry.get("hooks")
            identity = entry.get("identity")
            out[entry["id"]] = {
                "hooks": list(hooks) if isinstance(hooks, list) else [],
                "identity": dict(identity) if isinstance(identity, dict) else {},
            }
    if out:
        return out
    return {
        h: {
            "hooks": [] if h in _INSTRUCTION_ONLY_FALLBACK else ["PreToolUse"],
            "identity": {"reliability": "none" if h in _INSTRUCTION_ONLY_FALLBACK else "unverified"},
        }
        for h in _HOST_HOOK_FILES_DISPLAY
    }


def summarize_host_health(
    state_root: Path,
    host: str,
    *,
    policy: str = "degrade",
    now: float | None = None,
    baseline_ts: float = 0.0,
    records: Sequence[dict[str, object]] | None = None,
) -> dict[str, object]:
    """Compute Doctor `identity:<host>` status and metrics (#809 Section 4.8)."""
    norm = (host or "unknown").strip().lower()
    ts = time.time() if now is None else float(now)
    hour_ago = ts - DOCTOR_FAIL_WINDOW_SECONDS
    source_records = _read_health_records(state_root) if records is None else records
    records = [
        r
        for r in source_records
        if str(r.get("host") or "").lower() == norm
        and str(r.get("event") or "") not in _NON_SESSION_HEALTH_EVENTS
    ]
    tiers: dict[str, int] = {}
    raw_fields: set[str] = set()
    env_markers: set[str] = set()
    recent_denies = 0
    recent_weak = 0
    recent_strong = 0
    last_weak_idx = -1
    last_strong_idx = -1
    last_deny: dict[str, object] | None = None
    active_records = [rec for rec in records if float(rec.get("ts") or 0) >= hour_ago]
    for rec in records:
        tier = str(rec.get("tier") or "none")
        tiers[tier] = tiers.get(tier, 0) + 1
        for f in rec.get("rawFields", []) if isinstance(rec.get("rawFields"), list) else ():
            raw_fields.add(str(f))
        for m in rec.get("envMarkers", []) if isinstance(rec.get("envMarkers"), list) else ():
            env_markers.add(str(m))
        rec_ts = float(rec.get("ts") or 0)
        code = str(rec.get("code") or "")
        if rec.get("decision") == "deny":
            last_deny = {
                "ts": rec.get("ts"),
                "code": code,
                "gate": rec.get("gate", ""),
                "tier": tier,
            }
            if rec_ts >= hour_ago and code.startswith("CE_SESSION_REQUIRED"):
                recent_denies += 1
    base_ts = float(baseline_ts or 0.0)
    for idx, rec in enumerate(active_records):
        tier = str(rec.get("tier") or "none")
        if tier in {"T0", "T1"}:
            recent_strong += 1
            last_strong_idx = idx
        elif tier in {"T2", "T3", "none"}:
            rec_ts = float(rec.get("ts") or 0.0)
            if base_ts > 0.0 and rec_ts <= base_ts and recent_denies == 0:
                continue
            recent_weak += 1
            last_weak_idx = idx

    if recent_denies >= DOCTOR_FAIL_THRESHOLD:
        state = "recovery-required"
    elif recent_weak > 0 and not (last_strong_idx > last_weak_idx and recent_denies == 0):
        state = "degraded"
    elif recent_strong > 0:
        state = "healthy"
    else:
        state = "unknown"

    return {
        "host": norm,
        "state": state,
        "policy": policy,
        "tiers": tiers,
        "rawFields": sorted(raw_fields),
        "envMarkers": sorted(env_markers),
        "recentDenies": recent_denies,
        "lastDeny": last_deny,
    }


def build_identity_components(
    *,
    state_root: Path,
    data_root: Path,
    hooked_hosts: Sequence[str],
    hook_status: str,
    probe_passed: bool,
    baseline_ts: float = 0.0,
    cursor_fail_closed: bool = False,
    env: Mapping[str, str] | None = None,
    manifest_path: Path | None = None,
    now: float | None = None,
) -> dict[str, dict[str, object]]:
    """Build Doctor `identity:<host>` rows for all 10 supported hosts (#1106)."""
    manifest = _load_host_manifest(manifest_path)
    hooked_set = {str(h).strip().lower() for h in hooked_hosts if str(h).strip()}
    active_set = hooked_set | ({"cursor"} if cursor_fail_closed else set())
    all_hosts = sorted(set(manifest) | active_set)
    shared_records = _read_health_records(state_root)
    env_map = os.environ if env is None else env
    components: dict[str, dict[str, object]] = {}
    for h in all_hosts:
        entry = manifest.get(h) or {}
        id_meta = entry.get("identity") if isinstance(entry.get("identity"), dict) else {}
        hooks_list = entry.get("hooks") if isinstance(entry.get("hooks"), list) else None
        rel = str(id_meta.get("reliability") or "unverified")
        if (hooks_list is not None and len(hooks_list) == 0) or rel == "none":
            components[f"identity:{h}"] = {
                "host": h,
                "state": "not-applicable",
                "policy": "instruction-only",
                "tiers": {},
                "rawFields": [],
                "envMarkers": [],
                "recentDenies": 0,
                "lastDeny": None,
                "status": "healthy",
                "identityState": "instruction-only",
                "detail": "instruction-only bot; no hook session identity applicable",
                "taskImpact": "advisory",
            }
            continue
        wired = h in active_set
        pol = effective_identity_policy(
            host=h, layer="user", state_root=state_root, data_root=data_root, env=env_map, reliability=rel,
        )
        summary = summarize_host_health(
            state_root, h, policy=pol, now=now, baseline_ts=baseline_ts, records=shared_records,
        )
        id_state = str(summary["state"])
        recent_denies = int(summary.get("recentDenies") or 0)
        if wired and hook_status == "recovery-required" and h in hooked_set:
            id_state = "recovery-required"
        elif h == "cursor" and cursor_fail_closed and summary.get("lastDeny"):
            id_state = "recovery-required"
        elif wired and id_state == "unknown" and probe_passed and recent_denies == 0:
            id_state = "probe-verified"
        elif not wired and id_state == "unknown":
            id_state = "not-configured"
        comp_status = (
            "recovery-required" if id_state == "recovery-required"
            else "healthy" if id_state in {"healthy", "probe-verified", "not-configured"}
            else "advisory"
        )
        if id_state == "probe-verified":
            id_detail = "4/4 hook sandbox probes verified; awaiting first live session"
            id_fix = ""
        elif id_state == "healthy":
            id_detail = "live session identity verified"
            id_fix = ""
        elif id_state == "not-configured":
            id_detail = f"host {h} hooks not enabled in user scope (opt-in via --user-hooks)"
            id_fix = ""
        elif id_state == "recovery-required":
            id_detail = f"host {h} blocked session-less calls ({recent_denies} recent denies)"
            id_fix = f"Run `chaosengine-harness heal` or `chaosengine-harness doctor --scope user --fix` (hooks: `{_HOST_HOOK_FILES_DISPLAY.get(h, 'host hook config')}`)."
        elif id_state == "degraded":
            id_detail = f"host {h} logged weak identity in recent sessions"
            id_fix = f"Restart {h} to reload hooks, open a live {h} session, or run `chaosengine-harness heal`."
        else:
            id_detail = "no hook probes or live sessions recorded yet"
            id_fix = "Run `chaosengine-harness doctor --scope user --fix` to run 4/4 hook probes."
        row: dict[str, object] = {
            **summary,
            "status": comp_status,
            "identityState": id_state,
            "detail": id_detail,
            "taskImpact": "required" if id_state == "recovery-required" else "optional",
        }
        if id_fix:
            row["fixNext"] = id_fix
        components[f"identity:{h}"] = row
    return components
