#!/usr/bin/env python3
"""``tool.py hooks status|probe|disable|enable|promote`` CLI (#809)."""
from __future__ import annotations
import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import sys
from runtime import identity_audit, session_identity, user_layer, user_paths
def _all_hosts_or_one(host: str | None) -> tuple[str, ...]:
    if host and host.strip():
        norm = user_layer._HOST_ALIASES.get(host.strip().lower(), host.strip().lower())
        return (norm,)
    return user_layer.HOSTS
def _hooks_status(host: str | None, *, as_json: bool) -> int:
    data = user_paths.data_dir()
    state = user_paths.state_dir()
    global_off = (data / "hooks.disabled").is_file()
    contracts = session_identity.load_host_identity_contracts()
    receipt = {}
    rec_path = data / "user-receipt.json"
    if rec_path.is_file() and not rec_path.is_symlink():
        try:
            receipt = json.loads(rec_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            receipt = {}
    hooked = set(receipt.get("hookHosts") or ())
    promoted = set(receipt.get("promotedHooks") or ())
    rows = {}
    for h in _all_hosts_or_one(host):
        host_off = (data / f"hooks.disabled.{h}").is_file()
        rel = str((contracts.get(h) or {}).get("reliability") or "unverified")
        pol = identity_audit.effective_identity_policy(
            host=h, layer="user", state_root=state, data_root=data, env=os.environ, reliability=rel,
        )
        summary = identity_audit.summarize_host_health(state, h, policy=pol)
        rows[h] = {
            **summary,
            "hooksWired": h in hooked,
            "disabled": global_off or host_off,
            "disabledBy": "global" if global_off else ("sentinel" if host_off else ""),
            "promotedFailClosed": h in promoted,
            "reliability": rel,
        }
    out = {"globalDisabled": global_off, "hosts": rows}
    if as_json:
        print(json.dumps(out, sort_keys=True))
    else:
        print(f"hooks globalDisabled={global_off}")
        for h, row in rows.items():
            print(f"{h}: state={row['state']} policy={row['policy']} wired={row['hooksWired']} disabled={row['disabled']} tiers={row['tiers']}")
    return 0
def _hooks_probe(host: str | None, *, as_json: bool) -> int:
    data = user_paths.data_dir()
    payload = user_layer.active_user_payload(data)
    launch = data / "current" / "launch.py"
    tool = data / "current" / "tool.py"
    if payload is None or not launch.is_file():
        payload = Path(__file__).resolve().parents[1]
        launch = payload / "hooks" / "launch.py"
        tool = payload / "tool.py"
    hosts = _all_hosts_or_one(host) if (host and host.strip()) else ("claude", "cursor", "grok")
    res = user_layer.probe_user_hooks(
        hosts,
        payload_root=payload,
        launch=launch,
        current_tool=tool,
        home=user_paths.home_dir(),
    )
    if as_json:
        print(json.dumps(res, sort_keys=True))
    else:
        for h, row in res["hosts"].items():
            print(f"probe {h}: {'ok' if row['passed'] else 'FAILED'} {row.get('detail', '')}")
    return 0 if res["passed"] else 1
def _verify_owner_confirmation(token: str | None) -> bool:
    env_req = os.environ.get("CHAOS_ENGINE_HOOKS_DISABLE_OWNER_CODE", "").strip().lower()
    required = env_req in {"1", "true", "yes", "on"}
    if not required:
        try:
            from runtime import install_config
            resolved = install_config.resolve_config(Path.cwd())
            required = bool(resolved.values.get("hooks.disable_requires_owner_code"))
        except Exception:
            required = False
    if not required:
        return True
    supplied = str(token or "").strip()
    if not supplied:
        return False
    hash_file = user_paths.data_dir() / "owner-code.sha256"
    if hash_file.is_file() and not hash_file.is_symlink():
        expected = hash_file.read_text(encoding="utf-8").strip().lower()
        actual = hashlib.sha256(supplied.encode("utf-8")).hexdigest().lower()
        return hmac.compare_digest(actual, expected)
    env_expected = str(os.environ.get("CHAOS_ENGINE_OWNER_CONFIRM_TOKEN") or "").strip()
    if env_expected:
        return hmac.compare_digest(supplied, env_expected)
    return False
def _hooks_disable(host: str | None, *, token: str | None, as_json: bool) -> int:
    if not _verify_owner_confirmation(token):
        print("CE_OWNER_CODE_REQUIRED: pass owner confirmation token to disable hooks.", file=sys.stderr)
        return 2
    data = user_paths.data_dir()
    state = user_paths.state_dir()
    data.mkdir(parents=True, exist_ok=True)
    if host and host.strip():
        norm = user_layer._HOST_ALIASES.get(host.strip().lower(), host.strip().lower())
        sentinel = data / f"hooks.disabled.{norm}"
        target_host = norm
    else:
        sentinel = data / "hooks.disabled"
        target_host = "all"
    sentinel.write_text("disabled by tool.py hooks disable\n", encoding="utf-8")
    identity_audit.append_health_event(
        state_root=state,
        host=target_host,
        event="HooksCLI",
        tier="none",
        source="cli.hooks.disable",
        policy="disabled",
        decision="allow",
        code="CE_HOOKS_DISABLED_CMD",
    )
    msg = f"ChaosEngine hooks disabled ({target_host}): created {sentinel}"
    print(msg, file=sys.stderr)
    if as_json:
        print(json.dumps({"status": "disabled", "host": target_host, "sentinel": str(sentinel)}))
    else:
        print(msg)
    return 0
def _hooks_enable(host: str | None, *, as_json: bool) -> int:
    data = user_paths.data_dir()
    state = user_paths.state_dir()
    removed: list[str] = []
    if host and host.strip():
        norm = user_layer._HOST_ALIASES.get(host.strip().lower(), host.strip().lower())
        sentinel = data / f"hooks.disabled.{norm}"
        target_host = norm
        if sentinel.is_file() and not sentinel.is_symlink():
            sentinel.unlink()
            removed.append(str(sentinel))
        identity_audit.reset_circuit_breaker(state, norm)
    else:
        sentinel = data / "hooks.disabled"
        target_host = "all"
        if sentinel.is_file() and not sentinel.is_symlink():
            sentinel.unlink()
            removed.append(str(sentinel))
        for h in user_layer.HOSTS:
            identity_audit.reset_circuit_breaker(state, h)
    identity_audit.append_health_event(
        state_root=state,
        host=target_host,
        event="HooksCLI",
        tier="none",
        source="cli.hooks.enable",
        policy="enabled",
        decision="allow",
        code="CE_HOOKS_ENABLED_CMD",
    )
    if as_json:
        print(json.dumps({"status": "enabled", "host": target_host, "removed": removed}))
    else:
        print(f"ChaosEngine hooks enabled ({target_host})")
    return 0
def _hooks_promote(host: str | None, *, as_json: bool) -> int:
    target = user_layer._HOST_ALIASES.get((host or "cursor").strip().lower(), (host or "cursor").strip().lower())
    data = user_paths.data_dir()
    state = user_paths.state_dir()
    home = user_paths.home_dir()
    summary = identity_audit.summarize_host_health(state, target)
    strong_count = int(summary["tiers"].get("T0", 0)) + int(summary["tiers"].get("T1", 0))
    if strong_count <= 0:
        msg = f"Refusing hooks promote for {target}: no strong-identity (T0/T1) event observed yet."
        print(msg, file=sys.stderr)
        if as_json:
            print(json.dumps({"status": "refused", "host": target, "reason": msg}))
        return 1
    payload = user_layer.active_user_payload(data)
    launch = data / "current" / "launch.py"
    tool = data / "current" / "tool.py"
    if payload is None or not launch.is_file():
        print("CE_NO_USER_INSTALL: install --scope user first", file=sys.stderr)
        return 1
    probe = user_layer.probe_user_hooks((target,), payload_root=payload, launch=launch, current_tool=tool, home=home)
    if not probe["passed"]:
        print(f"Refusing hooks promote for {target}: live probe failed", file=sys.stderr)
        return 1
    if target == "cursor":
        cursor_hooks = home / ".cursor" / "hooks.json"
        if cursor_hooks.is_file():
            cursor_hooks.write_bytes(user_layer._merge_cursor_hooks(cursor_hooks, launch, fail_closed=True))
    rec_path = data / "user-receipt.json"
    if rec_path.is_file() and not rec_path.is_symlink():
        try:
            rec = json.loads(rec_path.read_text(encoding="utf-8"))
            promoted = list(dict.fromkeys([*rec.get("promotedHooks", []), target]))
            rec["promotedHooks"] = promoted
            rec_path.write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        except (OSError, ValueError):
            pass
    identity_audit.append_health_event(
        state_root=state,
        host=target,
        event="HooksCLI",
        tier="T0",
        source="cli.hooks.promote",
        policy="promoted",
        decision="allow",
        code="CE_HOOKS_PROMOTED",
    )
    if as_json:
        print(json.dumps({"status": "promoted", "host": target}))
    else:
        print(f"Promoted {target} user hooks to failClosed: true")
    return 0
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tool.py hooks")
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("status", "probe", "enable", "promote"):
        sp = sub.add_parser(name)
        sp.add_argument("--host", default=None)
        sp.add_argument("--scope", default="user")
        sp.add_argument("--json", action="store_true")
    sp_dis = sub.add_parser("disable")
    sp_dis.add_argument("--host", default=None)
    sp_dis.add_argument("--scope", default="user")
    sp_dis.add_argument("--code", dest="owner_token", default=None)
    sp_dis.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.action == "status":
        return _hooks_status(args.host, as_json=args.json)
    if args.action == "probe":
        return _hooks_probe(args.host, as_json=args.json)
    if args.action == "disable":
        return _hooks_disable(args.host, token=args.owner_token, as_json=args.json)
    if args.action == "enable":
        return _hooks_enable(args.host, as_json=args.json)
    if args.action == "promote":
        return _hooks_promote(args.host, as_json=args.json)
    return 2
