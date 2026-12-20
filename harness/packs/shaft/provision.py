"""Unified once-per-project, delta-optimized SHAFT toolchain provisioner."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path

_SESSION_PROVISIONED: set[tuple[str, str]] = set()
_OFFLINE_COOLDOWN_SECONDS = 300.0


def _load_sibling(filename: str, mod_name: str):
    existing = sys.modules.get(mod_name)
    if existing is not None:
        return existing
    path = Path(__file__).resolve().with_name(filename)
    if not path.is_file():
        raise FileNotFoundError(f"missing SHAFT pack module: {path}")
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    _had = mod_name in sys.modules
    _prev = sys.modules.get(mod_name)
    sys.modules[mod_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _had:
            sys.modules[mod_name] = _prev
        else:
            sys.modules.pop(mod_name, None)
        raise
    return module


def _detect():
    return _load_sibling("detect.py", "ce_shaft_detect")


def _sync():
    sync_path = Path(__file__).resolve().with_name("sync.py")
    if "bootstrap" not in sys.modules:
        here = Path(__file__).resolve()
        roots = []
        for idx in (2, 3):
            if idx < len(here.parents):
                roots.append(here.parents[idx])
        for root in roots:
            loaded = False
            for cand in (root / "installer" / "bootstrap.py", root / "bootstrap.py"):
                if cand.is_file():
                    spec = importlib.util.spec_from_file_location("bootstrap", cand)
                    if spec is not None and spec.loader is not None:
                        bmod = importlib.util.module_from_spec(spec)
                        _had = "bootstrap" in sys.modules
                        _prev = sys.modules.get("bootstrap")
                        sys.modules["bootstrap"] = bmod
                        try:
                            spec.loader.exec_module(bmod)
                        except BaseException:
                            if _had:
                                sys.modules["bootstrap"] = _prev
                            else:
                                sys.modules.pop("bootstrap", None)
                            raise
                        loaded = True
                        break
            if loaded:
                break
    return _load_sibling(sync_path.name, "ce_shaft_sync")


def is_protected_checkout(project: Path, *, environ: Mapping[str, str] | None = None) -> bool:
    """Honor CHAOS_ENGINE_PROTECTED_CHECKOUTS (#6239) to avoid unexpected writes."""
    env = os.environ if environ is None else environ
    items = [item for item in str(env.get("CHAOS_ENGINE_PROTECTED_CHECKOUTS", "")).split(os.pathsep) if item]
    if not items:
        return False
    proj = Path(project)
    try:
        resolved = proj.resolve()
    except OSError:
        resolved = proj
    for item in items:
        cand = Path(item)
        if proj == cand:
            return True
        try:
            cand_resolved = cand.resolve()
        except OSError:
            continue
        if resolved == cand_resolved or cand_resolved in resolved.parents:
            return True
    return False


def _canonical_project(project: Path) -> Path:
    raw = Path(project)
    try:
        return Path(os.path.realpath(str(raw)))
    except OSError:
        return raw.resolve()


def _effective_scope(project: Path, scope: str, *, environ: Mapping[str, str] | None = None) -> str:
    if scope in {"user", "project"}:
        return scope
    if scope == "both":
        return "project"
    env = os.environ if environ is None else environ
    explicit = str(env.get("CHAOS_ENGINE_SCOPE") or "").strip().casefold()
    if explicit == "user":
        return "user"
    canonical = _canonical_project(project)
    if (canonical / ".chaos-engine").is_dir():
        return "project"
    return "user"


def sentinel_path(
    project: Path,
    *,
    scope: str = "auto",
    environ: Mapping[str, str] | None = None,
) -> Path:
    """Return atomic per-project provisioning sentinel path."""
    detect = _detect()
    canonical = _canonical_project(project)
    eff = _effective_scope(canonical, scope, environ=environ)
    if eff == "project":
        return canonical / ".chaos-engine-state" / "shaft-provision.json"
    env_dict = dict(os.environ if environ is None else environ)
    return detect.user_workspace_sentinel_path(canonical, environ=env_dict)


def _read_sentinel(path: Path) -> dict[str, object]:
    if not path.is_file() or path.is_symlink():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _local_artifacts_intact(
    canonical: Path,
    sentinel: dict[str, object],
    *,
    eff_scope: str,
    environ: Mapping[str, str],
) -> bool:
    detect = _detect()
    if eff_scope == "project":
        if sentinel.get("kind") == "core":
            addon_dir = canonical / ".chaos-engine" / "addons" / detect.CORE
            return addon_dir.is_dir() or (canonical / "shaft-skills" / "ce-pack").is_dir()
        receipt = canonical / ".chaos-engine" / "addons" / detect.USER / "receipt.json"
        if not receipt.is_file():
            return False
    else:
        tag = str(sentinel.get("tag") or "")
        if sentinel.get("kind") != "core" and tag:
            shared_receipt = detect.shared_cache_root(environ) / "skills" / tag / "receipt.json"
            if not shared_receipt.is_file():
                return False
    comps = sentinel.get("components")
    if isinstance(comps, dict) and comps.get("toolsProvisioned") is True:
        readiness = detect.doctor_readiness(canonical, environ=environ) or {}
        cli_status = (readiness.get("shaft-cli") or {}).get("status")
        mcp_status = (readiness.get("shaft-mcp") or {}).get("status")
        if cli_status in {"missing", "outdated"} or mcp_status in {"missing", "outdated"}:
            return False
    return True


def check_provisioned_o1(
    project: Path,
    *,
    scope: str = "auto",
    environ: Mapping[str, str] | None = None,
) -> dict[str, object] | None:
    """O(1) instant skip check for subsequent commands inside a SHAFT project."""
    env = dict(os.environ if environ is None else environ)
    if str(env.get("CHAOS_ENGINE_SHAFT_FORCE", "")).strip() == "1":
        return None
    detect = _detect()
    if detect.is_auto_tools_disabled(env):
        return {"status": "opt-out"}
    if detect.no_auto(env):
        return {"status": "disabled"}
    canonical = _canonical_project(project)
    if detect.USER in detect.denied(canonical):
        return {"status": "opt-out"}
    if scope == "both":
        proj_res = check_provisioned_o1(canonical, scope="project", environ=env)
        user_res = check_provisioned_o1(canonical, scope="user", environ=env)
        if proj_res is None or user_res is None:
            return None
        if proj_res.get("status") == "already-provisioned" and user_res.get("status") == "already-provisioned":
            return proj_res
        return None
    eff = _effective_scope(canonical, scope, environ=env)
    spath = sentinel_path(canonical, scope=eff, environ=env)
    doc = _read_sentinel(spath)
    if not doc:
        return None
    info = detect.detect(canonical)
    if info.get("kind") == "none":
        return {"status": "absent"}
    fp = detect.project_fingerprint(canonical, info=info, environ=env)
    memo_key = (str(spath), str(fp["digest"]))
    if memo_key in _SESSION_PROVISIONED and doc.get("status") == "provisioned":
        return {
            "status": "already-provisioned",
            "cached": True,
            "version": fp["version"],
            "tag": str(doc.get("tag") or ""),
            "scope": str(doc.get("scope") or eff),
            "sentinel": str(spath),
        }
    if doc.get("canonicalKey") != fp["canonicalKey"] or doc.get("digest") != fp["digest"]:
        return None
    status = str(doc.get("status") or "")
    if status == "provisioned" and _local_artifacts_intact(canonical, doc, eff_scope=eff, environ=env):
        _SESSION_PROVISIONED.add(memo_key)
        return {
            "status": "already-provisioned",
            "cached": True,
            "version": fp["version"],
            "tag": str(doc.get("tag") or ""),
            "scope": str(doc.get("scope") or eff),
            "sentinel": str(spath),
        }
    if status == "deferred-offline":
        retry_after = doc.get("retryAfter")
        if isinstance(retry_after, (int, float)) and time.time() < float(retry_after):
            return {
                "status": "deferred-offline",
                "cached": True,
                "version": fp["version"],
                "retryAfter": float(retry_after),
                "sentinel": str(spath),
            }
    return None


def clear_project_sentinel(
    project: Path,
    *,
    scope: str = "auto",
    environ: Mapping[str, str] | None = None,
) -> bool:
    """Remove per-project SHAFT provisioning sentinel on uninstall/rollback."""
    canonical = _canonical_project(project)
    removed = False
    candidates: list[Path] = []
    if scope in {"auto", "project", "both", "all"}:
        candidates.append(canonical / ".chaos-engine-state" / "shaft-provision.json")
    if scope in {"auto", "user", "both", "all"}:
        candidates.append(sentinel_path(canonical, scope="user", environ=environ))
    for path in candidates:
        if path.is_file() and not path.is_symlink():
            with contextlib.suppress(OSError):
                path.unlink()
                removed = True
    _SESSION_PROVISIONED.clear()
    return removed


def _write_sentinel(path: Path, payload: dict[str, object], sync_mod) -> None:
    if path.is_symlink():
        return
    data = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    sync_mod._atomic_write_bytes(path, data)


def _installed_project_skills_result(canonical: Path, info: dict[str, object], detect) -> dict[str, object] | None:
    """Return existing project skill status if core publish already installed addons."""
    if info.get("kind") == "core":
        if (canonical / ".chaos-engine" / "addons" / detect.CORE).is_dir():
            return {"status": "installed", "downloads": 0, "tag": "local", "receipt": {"tag": "local", "commit": "local"}}
        return None
    receipt_path = canonical / ".chaos-engine" / "addons" / detect.USER / "receipt.json"
    if not receipt_path.is_file() or receipt_path.is_symlink():
        return None
    try:
        doc = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(doc, dict) or not doc.get("tag"):
        return None
    return {"status": "installed", "downloads": 0, "tag": str(doc.get("tag") or ""), "receipt": doc}


def ensure_shaft_provisioned(
    project: Path,
    *,
    trigger: str = "installer",
    scope: str = "auto",
    source: Path | None = None,
    opener=None,
    runner=None,
    force: bool = False,
    dry_run: bool = False,
    offline: bool = False,
    skip_tools: bool = False,
    skip_pack_post_install: bool = False,
    clients: tuple[str, ...] | list[str] | None = None,
    requested: set[str] | None = None,
    removed: set[str] | None = None,
    quiet_stdout: bool = False,
    environ: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Ensure SHAFT skills, CLI, MCP, and Maven deps are provisioned once per project."""
    if scope == "both":
        proj_res = ensure_shaft_provisioned(
            project,
            trigger=trigger,
            scope="project",
            source=source,
            opener=opener,
            runner=runner,
            force=force,
            dry_run=dry_run,
            offline=offline,
            skip_tools=skip_tools,
            skip_pack_post_install=skip_pack_post_install,
            clients=clients,
            requested=requested,
            removed=removed,
            quiet_stdout=quiet_stdout,
            environ=environ,
        )
        if proj_res.get("status") in {"absent", "opt-out", "disabled", "dry-run", "skipped-protected"}:
            return proj_res
        user_res = ensure_shaft_provisioned(
            project,
            trigger=trigger,
            scope="user",
            source=source,
            opener=opener,
            runner=runner,
            force=force,
            dry_run=dry_run,
            offline=offline,
            skip_tools=skip_tools,
            skip_pack_post_install=skip_pack_post_install,
            clients=clients,
            requested=requested,
            removed=removed,
            quiet_stdout=quiet_stdout,
            environ=environ,
        )
        return {**proj_res, "scope": "both", "userScope": user_res}
    env = dict(os.environ if environ is None else environ)
    canonical = _canonical_project(project)
    if is_protected_checkout(canonical, environ=env) and trigger in {"session-start", "cli-first-run"}:
        return {"status": "skipped-protected", "protected": True}
    detect = _detect()
    sync_mod = _sync()
    eff_scope = _effective_scope(canonical, scope, environ=env)
    force_run = force or str(env.get("CHAOS_ENGINE_SHAFT_FORCE", "")).strip() == "1"
    is_dry = dry_run or str(env.get("CHAOS_ENGINE_DRY_RUN", "")).strip() == "1"
    is_offline = offline or str(env.get("CHAOS_ENGINE_OFFLINE", "")).strip() == "1"

    if not force_run and not is_dry:
        fast = check_provisioned_o1(canonical, scope=eff_scope, environ=env)
        if fast is not None:
            if not (fast.get("status") == "deferred-offline" and trigger == "installer"):
                return fast

    info = detect.detect(canonical)
    explicit = detect._canon(requested) & set(detect.NAMES)
    if info.get("kind") == "none" and not explicit:
        return {"status": "absent"}
    if detect.is_auto_tools_disabled(env):
        return {"status": "opt-out"}
    if detect.no_auto(env) and not explicit:
        return {"status": "disabled"}
    if detect.USER in detect.denied(canonical) and detect.USER not in explicit:
        return {"status": "opt-out"}
    if is_dry:
        return {
            "status": "dry-run",
            "kind": info.get("kind"),
            "version": info.get("version"),
            "scope": eff_scope,
        }

    fp = detect.project_fingerprint(canonical, info=info, environ=env)
    spath = sentinel_path(canonical, scope=eff_scope, environ=env)
    active_opener = opener or urllib.request.urlopen
    active_runner = subprocess.run if runner is None else runner
    stream = sys.stderr if quiet_stdout else sys.stdout
    with sync_mod._shaft_cache_lock("provision", environ=env):
        if not force_run:
            rechecked = check_provisioned_o1(canonical, scope=eff_scope, environ=env)
            if rechecked is not None and not (rechecked.get("status") == "deferred-offline" and trigger == "installer"):
                return rechecked

        if eff_scope == "project":
            existing_proj = _installed_project_skills_result(canonical, info, detect) if trigger == "installer" else None
            if existing_proj is not None:
                skills_res = existing_proj
            elif trigger == "installer" and (canonical / ".chaos-engine" / "manifest.json").is_file():
                # Never write unsealed files into an already-sealed project overlay (#920).
                if info.get("kind") == "core":
                    skills_res = {"status": "skipped", "downloads": 0, "tag": "local", "receipt": {"tag": "local", "commit": "local"}}
                else:
                    skills_res = sync_mod.prepare_user_scope(
                        canonical,
                        active_opener,
                        requested=requested,
                        removed=removed,
                        environ=env,
                        quiet_stdout=quiet_stdout,
                    )
            else:
                src_path = Path(source) if source is not None else None
                src_is_git = src_path is not None and ((src_path / ".git").exists() or (src_path.parent / ".git").exists())
                stage = src_path if (src_path is not None and not src_is_git) else (canonical / ".chaos-engine")
                skills_res = sync_mod.prepare(
                    canonical,
                    stage,
                    active_opener,
                    requested=requested,
                    removed=removed,
                )
        else:
            skills_res = sync_mod.prepare_user_scope(
                canonical,
                active_opener,
                requested=requested,
                removed=removed,
                environ=env,
                quiet_stdout=quiet_stdout,
            )

        skills_status = str(skills_res.get("status") or "")
        tag = str(skills_res.get("tag") or info.get("version") or "")
        commit = str((skills_res.get("receipt") or {}).get("commit") or skills_res.get("commit") or "")
        if skills_res.get("offline") is True or (skills_status in {"offline", "kept"} and is_offline):
            deferred = {
                "schemaVersion": 1,
                "canonicalRoot": fp["canonicalRoot"],
                "canonicalKey": fp["canonicalKey"],
                "kind": fp["kind"],
                "version": fp["version"],
                "digest": fp["digest"],
                "scope": eff_scope,
                "trigger": trigger,
                "status": "deferred-offline",
                "retryAfter": time.time() + _OFFLINE_COOLDOWN_SECONDS,
                "error": str(skills_res.get("error") or "offline"),
            }
            if not is_protected_checkout(canonical, environ=env):
                _write_sentinel(spath, deferred, sync_mod)
            if not sync_mod._quiet(environ=env):
                print(
                    f"warning: SHAFT provisioning deferred ({deferred['error']}); will retry automatically.",
                    file=stream,
                    flush=True,
                )
            return deferred

        tools_res = sync_mod.provision_agentic_tools(
            canonical,
            active_opener,
            skip_tools=skip_tools,
            skip_pack_post_install=skip_pack_post_install,
            offline=is_offline,
            dry_run=False,
            runner=active_runner,
            environ=env,
            clients=clients,
            quiet_stdout=quiet_stdout,
            resolved_tag=tag,
            resolved_commit=commit,
        )
        tools_status = str(tools_res.get("status") or "")
        tools_reason = str(tools_res.get("reason") or "")
        offline_hit = (
            skills_status == "offline"
            or skills_res.get("offline") is True
            or (tools_status == "skipped" and tools_reason == "offline")
            or (tools_status == "failed" and int(tools_res.get("returncode") or 0) == 4)
            or (
                tools_status == "failed"
                and any(tok in str(tools_res.get("error") or "").casefold() for tok in ("offline", "timed out", "urlopen", "name or service", "connection"))
            )
        )
        if offline_hit:
            deferred = {
                "schemaVersion": 1,
                "canonicalRoot": fp["canonicalRoot"],
                "canonicalKey": fp["canonicalKey"],
                "kind": fp["kind"],
                "version": fp["version"],
                "tag": tag,
                "digest": fp["digest"],
                "scope": eff_scope,
                "trigger": trigger,
                "status": "deferred-offline",
                "retryAfter": time.time() + _OFFLINE_COOLDOWN_SECONDS,
                "error": str(tools_res.get("error") or skills_res.get("error") or "offline"),
            }
            if not is_protected_checkout(canonical, environ=env):
                _write_sentinel(spath, deferred, sync_mod)
            if not sync_mod._quiet(environ=env):
                print(
                    f"warning: SHAFT provisioning deferred ({deferred['error']}); will retry automatically.",
                    file=stream,
                    flush=True,
                )
            return deferred

        tools_provisioned = tools_status in {"installed", "unchanged"}
        skills_ready = skills_status in {"installed", "dry-run"} or (skills_status == "kept" and bool(tag))
        if skills_ready and tools_provisioned:
            final_status = "provisioned"
        elif skills_ready and tools_status == "skipped" and tools_reason in {"ci", "skip-tools"}:
            final_status = "provisioned-skills-only"
        else:
            final_status = "partial"

        record = {
            "schemaVersion": 1,
            "canonicalRoot": fp["canonicalRoot"],
            "canonicalKey": fp["canonicalKey"],
            "kind": fp["kind"],
            "version": fp["version"],
            "tag": tag,
            "commit": commit,
            "digest": fp["digest"],
            "scope": eff_scope,
            "trigger": trigger,
            "status": final_status,
            "provisionedAt": time.time(),
            "components": {
                "shaft-skills": skills_status,
                "tools": tools_status,
                "toolsProvisioned": tools_provisioned,
                "client": tools_res.get("client") or "",
            },
        }
        if final_status == "provisioned" and not is_protected_checkout(canonical, environ=env):
            _write_sentinel(spath, record, sync_mod)
            _SESSION_PROVISIONED.add((str(spath), str(fp["digest"])))
        elif final_status in {"provisioned-skills-only", "partial"} and not is_protected_checkout(canonical, environ=env):
            _write_sentinel(spath, record, sync_mod)
        return {
            "status": final_status,
            "scope": eff_scope,
            "trigger": trigger,
            "version": fp["version"],
            "tag": tag,
            "skills": skills_res,
            "tools": tools_res,
            "sentinel": str(spath),
        }


ensure_provisioned = ensure_shaft_provisioned


def format_shaft_session_line(result: Mapping[str, object] | None, project: Path | None = None) -> str:
    """Return one concise prompt/session summary line in SHAFT projects; empty for non-SHAFT projects."""
    if not isinstance(result, Mapping):
        return ""
    status = str(result.get("status") or "").strip()
    if status in {"", "absent", "disabled", "opt-out", "ignored"}:
        return ""
    if project is not None:
        with contextlib.suppress(Exception):
            if _detect().detect(Path(project)).get("kind") == "none":
                return ""
    elif status == "deferred":
        return ""
    tag = str(result.get("tag") or result.get("version") or "pinned")
    if status in {"provisioned", "already-provisioned"}:
        return f"SHAFT pack: active (version={tag}; shaft-developer skill, shaft-cli, and shaft-mcp ready)."
    if status == "provisioned-skills-only":
        return f"SHAFT pack: skills active (version={tag}; run tool.py doctor for shaft-cli/mcp status)."
    if status in {"deferred", "deferred-offline", "partial"}:
        return f"SHAFT pack: detected (version={tag}, status={status}; run tool.py doctor when online)."
    return f"SHAFT pack: {status} (version={tag})."


def maybe_auto_provision_for_command(
    project: Path,
    *,
    installed_root: Path | None = None,
    trigger: str = "cli-first-run",
    scope: str = "auto",
    environ: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Best-effort Trigger B hook/CLI entrypoint; never raises or writes to stdout."""
    del installed_root
    env = os.environ if environ is None else environ
    try:
        return ensure_shaft_provisioned(
            Path(project),
            trigger=trigger,
            scope=scope,
            quiet_stdout=True,
            environ=env,
        )
    except Exception as exc:  # noqa: BLE001 - auto-provision must never brick normal CLI commands
        if not str(env.get("CHAOS_ENGINE_QUIET") or "") == "1":
            print(f"warning: SHAFT auto-provision deferred ({exc})", file=sys.stderr, flush=True)
        return {"status": "deferred", "error": str(exc)}
