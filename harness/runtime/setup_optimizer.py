"""Heal upgrade debris and move always-loaded MCP servers onto tool.py mcp."""
from __future__ import annotations
import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path
_HASHED = re.compile(r"^chaos-engine-[0-9a-f]{12}$")
_STATEFUL = ("maven-tools-mcp", "playwright", "postgres", "sqlite", "mysql")
_HOST_DIRS = (".claude", ".codex", ".grok", ".cursor", ".gemini", ".opencode", ".antigravity", ".copilot")
_LEGACY_GLOBAL_HOOK_FILES = (
    Path(".grok/hooks/chaos-engine.json"),
    Path(".copilot/hooks/chaos-engine.json"),
    Path(".config/opencode/plugins/chaos-engine-user.js"),
)
def _home(home: Path | None) -> Path:
    if home is not None:
        return home
    from runtime.user_paths import home_dir
    return home_dir()
def _detect_indent(text: str) -> int | str:
    try:
        from runtime.upgrade_manifest import _detect_json_indent
        return _detect_json_indent(text)
    except Exception:
        for line in text.splitlines():
            stripped = line.lstrip(" \t")
            if stripped and line != stripped:
                prefix = line[: len(line) - len(stripped)]
                return "\t" if "\t" in prefix else max(1, len(prefix))
        return 2
def _rec(planned: list[dict[str, str]] | None, path: Path, op: str, kind: str) -> None:
    if planned is not None:
        planned.append({"path": str(path), "op": op, "kind": kind})
def _stamp() -> str:
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
def _backup(
    project: Path,
    source: Path,
    backups: list[str],
    backup_dir: Path | None = None,
) -> None:
    if not source.is_file():
        return
    base = Path(backup_dir) / "debris" if backup_dir is not None else (project / ".chaos-engine-state" / "backups" / _stamp())
    dest = base / f"{hashlib.sha1(str(source).encode('utf-8')).hexdigest()[:8]}-{source.name}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        shutil.copy2(source, dest)
    backups.append(str(dest))
def _active_marketplace(path: Path) -> bool:
    """Marketplace root only. Host skill dirs share the chaos-engine name."""
    if path.name not in {"chaos-engine-project", "chaos-engine"}:
        return False
    if path.parent.name == "marketplaces":
        return True
    return path.parent.name == "plugins" and path.name == "chaos-engine"
def _has_valid_marketplace_manifest(path: Path) -> bool:
    """True when *path* holds a live ChaosEngine marketplace or plugin bundle."""
    if not path.is_dir():
        return False
    return any(
        candidate.exists()
        for candidate in (
            path / ".claude-plugin" / "marketplace.json",
            path / ".agents" / "plugins" / "marketplace.json",
            path / "plugins" / "chaos-engine" / ".codex-plugin" / "plugin.json",
            path / "plugins" / "chaos-engine" / ".claude-plugin" / "plugin.json",
            path / "plugins" / "chaos-engine",
        )
    )
def _hashed_marketplace_name(key: str) -> str | None:
    tail = key.rsplit("@", 1)[-1]
    return tail if _HASHED.fullmatch(tail) else None
def _entry_has_live_backing(entry: object) -> bool:
    """True when a marketplace/plugin registry record points to an existing bundle/project."""
    items = entry if isinstance(entry, list) else [entry]
    for item in items:
        if not isinstance(item, dict):
            continue
        for field in ("projectPath", "installLocation", "path"):
            raw = item.get(field)
            if isinstance(raw, str) and raw.strip():
                if _has_valid_marketplace_manifest(Path(raw)):
                    return True
        source = item.get("source")
        if isinstance(source, dict):
            raw_src = source.get("path")
            if isinstance(raw_src, str) and raw_src.strip():
                src_path = Path(raw_src)
                if src_path.is_dir() and _has_valid_marketplace_manifest(src_path.parent.parent):
                    return True
    return False
def _protected_hashed_marketplaces(project: Path, home_path: Path) -> set[str]:
    """Return active project and live multi-repo hashed marketplace names to preserve."""
    protected: set[str] = set()
    try:
        from runtime.hosts import activation_contract
        _root, active_name, _plugin_id, _version = activation_contract(project)
        if _HASHED.fullmatch(active_name):
            protected.add(active_name)
    except Exception:
        pass
    receipt_path = project / ".chaos-engine-hosts.json"
    if receipt_path.is_file():
        try:
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            receipt = None
        if isinstance(receipt, dict):
            act = receipt.get("clientActivation")
            if isinstance(act, dict):
                name = act.get("marketplaceName")
                if isinstance(name, str) and _HASHED.fullmatch(name):
                    protected.add(name)
    for base in (project, home_path):
        for host in _HOST_DIRS:
            root = base / host
            if not root.is_dir():
                continue
            for fname in ("known_marketplaces.json", "installed_plugins.json"):
                for path in (root / "plugins" / fname, root / fname):
                    if not (path.is_file() and not path.is_symlink()):
                        continue
                    try:
                        doc = json.loads(path.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        continue
                    if not isinstance(doc, dict):
                        continue
                    sources: list[dict] = [doc]
                    if isinstance(doc.get("marketplaces"), dict):
                        sources.append(doc["marketplaces"])
                    if isinstance(doc.get("plugins"), dict):
                        sources.append(doc["plugins"])
                    for mapping in sources:
                        for key, entry in mapping.items():
                            if not isinstance(key, str):
                                continue
                            hashed = _hashed_marketplace_name(key)
                            if hashed and _entry_has_live_backing(entry):
                                protected.add(hashed)
                    if fname == "installed_plugins.json" and isinstance(doc.get("plugins"), list):
                        for item in doc["plugins"]:
                            if not isinstance(item, dict):
                                continue
                            for field in ("id", "name", "marketplace", "plugin"):
                                val = item.get(field)
                                if isinstance(val, str):
                                    hashed = _hashed_marketplace_name(val)
                                    if hashed and _entry_has_live_backing(item):
                                        protected.add(hashed)
    return protected
def _backup_dir(
    project: Path,
    source: Path,
    backups: list[str],
    backup_dir: Path | None = None,
) -> None:
    if not source.exists() or source.is_symlink():
        return
    if source.is_file():
        _backup(project, source, backups, backup_dir=backup_dir)
        return
    base = Path(backup_dir) / "debris" if backup_dir is not None else (project / ".chaos-engine-state" / "backups" / _stamp())
    dest = base / f"{hashlib.sha1(str(source).encode('utf-8')).hexdigest()[:8]}-{source.name}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        shutil.copytree(source, dest, symlinks=True, dirs_exist_ok=True)
    backups.append(str(dest))
def plan_heal_upgrade_debris(project: Path, *, home: Path | None = None) -> list[dict[str, str]]:
    """Return all file and directory paths ``heal_upgrade_debris`` would modify or delete."""
    planned: list[dict[str, str]] = []
    heal_upgrade_debris(project, home=home, dry_run=True, planned_paths=planned)
    return planned
_ORPHAN_JSON_HOOKS = (
    (".claude/settings.json", "Claude"),
    (".codex/hooks.json", "Codex"),
    (".grok/hooks/lifecycle.json", "Grok"),
    (".gemini/settings.json", "Gemini"),
)
def _orphan_candidate_roots(project: Path, home_path: Path) -> list[Path]:
    """Return *project* and non-home ancestor dirs lacking `.chaos-engine/hooks/launch.py`."""
    try:
        resolved = Path(project).resolve()
    except OSError:
        resolved = Path(project)
    try:
        home_res = Path(home_path).resolve()
    except OSError:
        home_res = Path(home_path)
    roots: list[Path] = []
    for cand in (resolved, *resolved.parents):
        if cand == home_res or cand.parent == cand:
            break
        if (cand / ".chaos-engine" / "hooks" / "launch.py").is_file():
            break
        roots.append(cand)
        if (cand / ".git").exists():
            parent = cand.parent
            if parent != home_res and parent.parent != parent and not (parent / ".chaos-engine" / "hooks" / "launch.py").is_file():
                roots.append(parent)
            break
    return roots
def _has_chaos_hooks(raw: bytes, ho: object) -> bool:
    """True when a hook JSON config contains at least one ChaosEngine-owned handler."""
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(doc, dict):
        return False
    hooks = doc.get("hooks")
    if not isinstance(hooks, dict):
        return False
    return any(
        isinstance(hook, dict) and ho.chaos_hook_command(hook.get("command"))
        for groups in hooks.values()
        if isinstance(groups, list)
        for group in groups
        if isinstance(group, dict) and isinstance(group.get("hooks"), list)
        for hook in group["hooks"]
    )
def find_orphaned_project_hooks(project: Path, *, home: Path | None = None) -> list[str]:
    """List project-scoped ChaosEngine hook files stranded without `.chaos-engine/hooks/launch.py`."""
    home_path = _home(home)
    found: list[str] = []
    from runtime import hook_surfaces as hs, hosts as ho
    for root in _orphan_candidate_roots(Path(project), home_path):
        if (root / ".chaos-engine").is_dir():
            continue
        agy = root / hs.ANTIGRAVITY_HOOKS
        if agy.is_file() and not agy.is_symlink():
            try:
                doc = json.loads(agy.read_text(encoding="utf-8"))
                if isinstance(doc, dict):
                    spec = doc.get(hs.ANTIGRAVITY_HOOK_NAME)
                    owned_spec = isinstance(spec, dict) and any(
                        hs._antigravity_owned(e) for v in spec.values() if isinstance(v, list) for e in v
                    )
                    owned_flat = any(hs._antigravity_owned(e) for v in doc.values() if isinstance(v, list) for e in v)
                    if owned_spec or owned_flat:
                        found.append(str(agy))
            except (OSError, ValueError):
                pass
        cur = root / hs.CURSOR_HOOKS
        if cur.is_file() and not cur.is_symlink():
            try:
                doc = json.loads(cur.read_text(encoding="utf-8"))
                if isinstance(doc, dict) and isinstance(doc.get("hooks"), dict) and any(
                    hs._owned_command(e) for v in doc["hooks"].values() if isinstance(v, list) for e in v
                ):
                    found.append(str(cur))
            except (OSError, ValueError):
                pass
        for oc_rel in (hs.OPENCODE_PLUGIN, hs._OPENCODE_LEGACY_PLUGIN):
            oc = root / oc_rel
            if oc.is_file() and not oc.is_symlink():
                try:
                    if oc.read_text(encoding="utf-8", errors="replace").startswith(hs._OPENCODE_MARKERS):
                        found.append(str(oc))
                except OSError:
                    pass
        for rel, label in _ORPHAN_JSON_HOOKS:
            fp = root / rel
            if fp.is_file() and not fp.is_symlink():
                try:
                    raw = fp.read_bytes()
                    if _has_chaos_hooks(raw, ho) and ho.without_chaos_hooks(raw, label) != raw:
                        found.append(str(fp))
                except (OSError, ValueError):
                    pass
        cop = root / ".github" / "hooks" / "chaos-engine.json"
        if cop.is_file() and not cop.is_symlink():
            found.append(str(cop))
        hrec = root / ".chaos-engine-hosts.json"
        if hrec.is_file() and not hrec.is_symlink():
            found.append(str(hrec))
    return found
def heal_orphaned_project_hooks(
    project: Path,
    *,
    home: Path | None = None,
    dry_run: bool = False,
    post_verify: bool = True,
    backup_dir: Path | None = None,
    planned_paths: list[dict[str, str]] | None = None,
    backups: list[str] | None = None,
) -> list[str]:
    """Unwire project-scoped ChaosEngine hook shims/configs stranded without `.chaos-engine/`."""
    home_path = _home(home)
    bks = backups if backups is not None else []
    healed: list[str] = []
    from runtime import hook_surfaces as hs, hosts as ho
    for root in _orphan_candidate_roots(Path(project), home_path):
        if (root / ".chaos-engine").is_dir():
            continue
        orphans = set(find_orphaned_project_hooks(root, home=home_path))
        for rel, fn in (
            (hs.ANTIGRAVITY_HOOKS, hs.uninstall_antigravity),
            (hs.CURSOR_HOOKS, hs.uninstall_cursor),
            (hs.OPENCODE_PLUGIN, hs.uninstall_opencode),
            (hs._OPENCODE_LEGACY_PLUGIN, hs.uninstall_opencode),
        ):
            fp = root / rel
            if not fp.is_file() or fp.is_symlink() or str(fp) not in orphans:
                continue
            _rec(planned_paths, fp, "modify", "owned-file")
            if not dry_run and post_verify:
                _backup(Path(project), fp, bks, backup_dir=backup_dir)
                if fn(root):
                    healed.append(f"orphan-hook:{rel.as_posix() if isinstance(rel, Path) else rel}")
            elif dry_run:
                healed.append(f"orphan-hook:{rel.as_posix() if isinstance(rel, Path) else rel}")
        for rel_s, label in _ORPHAN_JSON_HOOKS:
            fp = root / rel_s
            if not fp.is_file() or fp.is_symlink():
                continue
            try:
                raw = fp.read_bytes()
                if not _has_chaos_hooks(raw, ho):
                    continue
                stripped = ho.without_chaos_hooks(raw, label)
            except (OSError, ValueError):
                continue
            if stripped == raw:
                continue
            empty_doc = False
            try:
                parsed = json.loads(stripped.decode("utf-8"))
                empty_doc = parsed in ({}, {"hooks": {}})
            except ValueError:
                pass
            _rec(planned_paths, fp, "delete" if empty_doc else "modify", "owned-file")
            if not dry_run and post_verify:
                _backup(Path(project), fp, bks, backup_dir=backup_dir)
                if empty_doc:
                    fp.unlink()
                else:
                    fp.write_bytes(stripped)
                healed.append(f"orphan-hook:{rel_s}")
            elif dry_run:
                healed.append(f"orphan-hook:{rel_s}")
        for owned_rel in (".github/hooks/chaos-engine.json", ".chaos-engine-hosts.json"):
            fp = root / owned_rel
            if fp.is_file() and not fp.is_symlink():
                _rec(planned_paths, fp, "delete", "owned-file")
                if not dry_run and post_verify:
                    _backup(Path(project), fp, bks, backup_dir=backup_dir)
                    fp.unlink()
                    healed.append(f"orphan-hook:{owned_rel}")
                elif dry_run:
                    healed.append(f"orphan-hook:{owned_rel}")
    return healed
def heal_upgrade_debris(
    project: Path,
    *,
    home: Path | None = None,
    dry_run: bool = False,
    post_verify: bool = True,
    backup_dir: Path | None = None,
    planned_paths: list[dict[str, str]] | None = None,
) -> dict:
    """Repair plugin hooks, prune orphaned hashed marketplaces, and drop upgrade debris."""
    project = Path(project)
    home_path = _home(home)
    fixed: list[str] = []
    skipped: list[str] = []
    backups: list[str] = []
    from runtime.hosts import strip_unsupported_plugin_hook_fields
    for manifest in project.glob("plugins/*/plugin.json"):
        try:
            raw_manifest = manifest.read_text(encoding="utf-8")
            doc = json.loads(raw_manifest)
        except (OSError, json.JSONDecodeError):
            skipped.append(str(manifest))
            continue
        if not isinstance(doc, dict):
            continue
        _doc, count = strip_unsupported_plugin_hook_fields(doc)
        if count:
            _rec(planned_paths, manifest, "modify", "owned-file")
            if not dry_run and post_verify:
                _backup(project, manifest, backups, backup_dir=backup_dir)
                manifest.write_text(json.dumps(doc, indent=_detect_indent(raw_manifest)) + "\n", encoding="utf-8")
            if post_verify or dry_run:
                fixed.append(f"hooks:{manifest.parent.name}")
    protected = _protected_hashed_marketplaces(project, home_path)
    active: set[str] = set()
    seen_roots: set[Path] = set()
    for base in (project, home_path):
        for host in _HOST_DIRS:
            root = base / host
            if not root.is_dir():
                continue
            resolved_root = root.resolve()
            if resolved_root in seen_roots:
                continue
            seen_roots.add(resolved_root)
            for current, dirnames, _filenames in os.walk(root):
                here = Path(current)
                kept: list[str] = []
                for name in dirnames:
                    if name == "cache":
                        if here.name == "plugins":
                            kept.append(name)
                        continue
                    path = here / name
                    in_hashed_dir = here.name in {"marketplaces", "client-marketplace"} or (
                        here.name == "cache" and here.parent.name == "plugins"
                    )
                    if _HASHED.fullmatch(name) and in_hashed_dir and not path.is_symlink():
                        if name in protected:
                            active.add(name)
                            kept.append(name)
                            continue
                        _rec(planned_paths, path, "delete", "dir")
                        if not dry_run and post_verify:
                            _backup_dir(project, path, backups, backup_dir=backup_dir)
                            shutil.rmtree(path)
                        if post_verify or dry_run:
                            prefix = "plugin-cache" if here.name == "cache" else "marketplace"
                            fixed.append(f"{prefix}:{path.name}")
                        continue
                    if here.name == "cache" and here.parent.name == "plugins":
                        continue
                    if _active_marketplace(path):
                        active.add(path.name)
                    kept.append(name)
                dirnames[:] = kept
            _prune_hashed_plugin_registries(
                root,
                dry_run=dry_run,
                post_verify=post_verify,
                fixed=fixed,
                skipped=skipped,
                protected=protected,
                project=project,
                backups=backups,
                backup_dir=backup_dir,
                planned_paths=planned_paths,
            )
    for relative in _LEGACY_GLOBAL_HOOK_FILES:
        legacy = home_path / relative
        if legacy.is_file() and not legacy.is_symlink():
            _rec(planned_paths, legacy, "delete", "owned-file")
            if not dry_run and post_verify:
                _backup(project, legacy, backups, backup_dir=backup_dir)
                legacy.unlink()
            if post_verify or dry_run:
                fixed.append(f"legacy-hook:{relative.as_posix()}")
    receipt = project / ".opencode" / "plugins" / "chaos-engine-receipt.js"
    for debris in (
        receipt,
        project / ".chaos-engine-runtime.removing",
        project / ".chaos-engine-runtime.backup",
        project / ".chaos-engine-runtime.building",
    ):
        if debris.exists():
            _rec(planned_paths, debris, "delete", "dir" if debris.is_dir() and not debris.is_symlink() else "owned-file")
            if not dry_run and post_verify:
                _backup_dir(project, debris, backups, backup_dir=backup_dir)
                if debris.is_dir() and not debris.is_symlink():
                    shutil.rmtree(debris)
                else:
                    debris.unlink()
                fixed.append(f"debris:{debris.name}")
    try:
        from runtime.hosts import deduplicate_host_skills
        if active and post_verify and not dry_run:
            fixed.extend(deduplicate_host_skills(project, home_path, active))
    except Exception:
        skipped.append("skills")
    fixed.extend(heal_orphaned_project_hooks(project, home=home_path, dry_run=dry_run, post_verify=post_verify, backup_dir=backup_dir, planned_paths=planned_paths, backups=backups))
    if post_verify or dry_run:
        fixed.extend(_migrate_consumer_mode_marker(project, dry_run=dry_run, post_verify=post_verify, planned_paths=planned_paths))
    if post_verify and not dry_run:
        try:
            from runtime.stores import ensure_mempalace_project_config, resolve_palace
            palace = resolve_palace(project)
            if palace.is_dir():
                ensure_mempalace_project_config(project)
                fixed.append("mempalace-config")
        except Exception:
            skipped.append("mempalace-config")
    if post_verify or dry_run:
        fixed.extend(_refresh_stale_graphify_cache(project, dry_run=dry_run or not post_verify, skipped=skipped))
        fixed.extend(_stamp_user_hook_layer(home_path, dry_run=dry_run, post_verify=post_verify, project=project, backups=backups, backup_dir=backup_dir, planned_paths=planned_paths))
        fixed.extend(_prune_duplicate_user_skills(project, home_path, dry_run=dry_run, post_verify=post_verify, backups=backups, backup_dir=backup_dir, planned_paths=planned_paths))
    return {"fixed": fixed, "skipped": skipped, "backups": backups}
def _migrate_consumer_mode_marker(
    project: Path,
    *,
    dry_run: bool,
    post_verify: bool = True,
    planned_paths: list[dict[str, str]] | None = None,
) -> list[str]:
    """Auto-migrate legacy .chaos-engine-state/consumer-mode into .chaos-engine-state/config.json."""
    marker = project / ".chaos-engine-state" / "consumer-mode"
    if not marker.is_file() or marker.is_symlink():
        return []
    cfg_path = project / ".chaos-engine-state" / "config.json"
    _rec(planned_paths, marker, "delete", "owned-file")
    _rec(planned_paths, cfg_path, "modify" if cfg_path.is_file() else "create", "owned-file")
    if dry_run or not post_verify:
        return ["config:install.git_visibility"] if dry_run else []
    doc: dict[str, object] = {"schema": 1}
    if cfg_path.is_file() and not cfg_path.is_symlink():
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                doc = loaded
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass
    doc.setdefault("schema", 1)
    install_table = doc.get("install")
    if not isinstance(install_table, dict):
        install_table = {}
        doc["install"] = install_table
    install_table.setdefault("git_visibility", "excluded")
    try:
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = cfg_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(cfg_path)
        marker.unlink()
        return ["config:install.git_visibility"]
    except OSError:
        return []
def _refresh_stale_graphify_cache(project: Path, *, dry_run: bool, skipped: list[str]) -> list[str]:
    """Auto-refresh stale Graphify index (sync-advisory tip lag or non-git fingerprint) during setup optimization."""
    if os.environ.get("CHAOS_ENGINE_SKIP_TOOLS") == "1":
        return []
    try:
        from runtime import stores
        row = stores.graphify_doctor_row(project)
        if not isinstance(row, dict):
            return []
        status = str(row.get("status") or "")
        detail = str(row.get("detail") or "")
        if status not in {"sync-advisory", "degraded"}:
            return []
        if "not current for this worktree" in detail:
            return []
        if dry_run:
            return ["graphify-refresh"]
        stores.refresh(project, if_stale=True, components=frozenset({"graphify"}), sync_origin=False)
        fresh, _msg = stores.graph_freshness(project)
        if fresh:
            return ["graphify-refresh"]
    except Exception:
        skipped.append("graphify-refresh")
    return []
def _is_hashed_ce_id(key: str, *, protected: set[str] | frozenset[str] = frozenset()) -> bool:
    tail = key.rsplit("@", 1)[-1]
    return bool(_HASHED.fullmatch(tail)) and tail not in protected
def _prune_hashed_plugin_registries(
    root: Path,
    *,
    dry_run: bool,
    fixed: list[str],
    skipped: list[str],
    protected: set[str] | frozenset[str] = frozenset(),
    post_verify: bool = True,
    project: Path | None = None,
    backups: list[str] | None = None,
    backup_dir: Path | None = None,
    planned_paths: list[dict[str, str]] | None = None,
) -> None:
    for fname in ("known_marketplaces.json", "installed_plugins.json"):
        for path in (root / "plugins" / fname, root / fname):
            if not (path.is_file() and not path.is_symlink()):
                continue
            try:
                raw_text = path.read_text(encoding="utf-8")
                doc = json.loads(raw_text)
            except (OSError, json.JSONDecodeError):
                skipped.append(str(path))
                continue
            if not isinstance(doc, dict):
                continue
            changed = False
            for key in list(doc.keys()):
                if isinstance(key, str) and _is_hashed_ce_id(key, protected=protected):
                    doc.pop(key, None)
                    changed = True
            if fname == "known_marketplaces.json" and isinstance(doc.get("marketplaces"), dict):
                for key in list(doc["marketplaces"].keys()):
                    if isinstance(key, str) and _is_hashed_ce_id(key, protected=protected):
                        doc["marketplaces"].pop(key, None)
                        changed = True
            if fname == "installed_plugins.json":
                plugins = doc.get("plugins")
                if isinstance(plugins, dict):
                    for key in list(plugins.keys()):
                        if isinstance(key, str) and _is_hashed_ce_id(key, protected=protected):
                            plugins.pop(key, None)
                            changed = True
                elif isinstance(plugins, list):
                    filtered = [
                        item
                        for item in plugins
                        if not (
                            isinstance(item, dict)
                            and any(
                                isinstance(item.get(field), str)
                                and _is_hashed_ce_id(item[field], protected=protected)
                                for field in ("id", "name", "marketplace", "plugin")
                            )
                        )
                    ]
                    if len(filtered) != len(plugins):
                        doc["plugins"] = filtered
                        changed = True
            if changed:
                _rec(planned_paths, path, "modify", "merged-entry")
                if not dry_run and post_verify:
                    if project is not None and backups is not None:
                        _backup(project, path, backups, backup_dir=backup_dir)
                    path.write_text(json.dumps(doc, indent=_detect_indent(raw_text)) + "\n", encoding="utf-8")
                if post_verify or dry_run:
                    fixed.append(f"plugin-registry:{fname}")
_USER_HOOK_FILES = (
    Path(".grok/hooks/chaos-engine-user.json"),
    Path(".copilot/hooks/chaos-engine-user.json"),
    Path(".claude/settings.json"),
    Path(".codex/hooks.json"),
    Path(".cursor/hooks.json"),
)
_USER_SKILL_DIRS = (
    Path(".claude/skills/chaos-engine-user"),
    Path(".agents/skills/chaos-engine-user"),
    Path(".cursor/skills/chaos-engine-user"),
    Path(".copilot/skills/chaos-engine-user"),
    Path(".grok/skills/chaos-engine-user"),
    Path(".gemini/skills/chaos-engine-user"),
    Path(".config/opencode/skills/chaos-engine-user"),
    Path(".gemini/config/skills/chaos-engine-user"),
)
def _patch_layer(node: object) -> int:
    changed = 0
    if isinstance(node, dict):
        for key, value in list(node.items()):
            if key == "command" and isinstance(value, str) and _needs_layer(value):
                node[key] = value.rstrip() + " --layer user"
                changed += 1
            else:
                changed += _patch_layer(value)
    elif isinstance(node, list):
        for item in node:
            changed += _patch_layer(item)
    return changed
def _needs_layer(command: str) -> bool:
    if "--layer" in command:
        return False
    return "launch.py" in command or "chaos-engine" in command
def _stamp_user_hook_layer(
    home: Path,
    *,
    dry_run: bool,
    post_verify: bool = True,
    project: Path | None = None,
    backups: list[str] | None = None,
    backup_dir: Path | None = None,
    planned_paths: list[dict[str, str]] | None = None,
) -> list[str]:
    fixed: list[str] = []
    for relative in _USER_HOOK_FILES:
        path = home / relative
        if not path.is_file():
            continue
        try:
            raw_text = path.read_text(encoding="utf-8")
            document = json.loads(raw_text)
        except (OSError, json.JSONDecodeError):
            continue
        if _patch_layer(document) == 0:
            continue
        _rec(planned_paths, path, "modify", "merged-entry")
        if post_verify or dry_run:
            fixed.append(f"layer-user:{relative.as_posix()}")
        if not dry_run and post_verify:
            if project is not None and backups is not None:
                _backup(project, path, backups, backup_dir=backup_dir)
            path.write_text(json.dumps(document, indent=_detect_indent(raw_text)) + "\n", encoding="utf-8")
    return fixed
def _project_skill_active(project: Path) -> bool:
    candidates = (
        project / ".chaos-engine" / "skills" / "chaos-engine" / "SKILL.md",
        project / ".claude" / "skills" / "chaos-engine" / "SKILL.md",
        project / "plugins" / "chaos-engine" / "skills" / "chaos-engine" / "SKILL.md",
    )
    return any(path.is_file() for path in candidates)
def _prune_duplicate_user_skills(
    project: Path,
    home: Path,
    *,
    dry_run: bool,
    post_verify: bool = True,
    backups: list[str] | None = None,
    backup_dir: Path | None = None,
    planned_paths: list[dict[str, str]] | None = None,
) -> list[str]:
    try:
        from runtime.user_layer import is_ce_owned_user_skill
    except ImportError:
        try:
            from user_layer import is_ce_owned_user_skill  # type: ignore[no-redef]
        except ImportError:
            is_ce_owned_user_skill = None  # type: ignore[assignment]
    fixed: list[str] = []
    for relative in _USER_SKILL_DIRS:
        user_named = home / relative
        if user_named.is_dir() and not user_named.is_symlink():
            _rec(planned_paths, user_named, "delete", "dir")
            if post_verify or dry_run:
                fixed.append(f"skill-user:{relative.as_posix()}")
            if not dry_run and post_verify:
                if backups is not None:
                    _backup_dir(project, user_named, backups, backup_dir=backup_dir)
                shutil.rmtree(user_named)
        project_named = user_named.with_name("chaos-engine")
        if (
            not _project_skill_active(project)
            and user_named.is_dir()
            and project_named.is_dir()
            and not project_named.is_symlink()
            and not (is_ce_owned_user_skill is not None and is_ce_owned_user_skill(project_named))
        ):
            _rec(planned_paths, project_named, "delete", "dir")
            if post_verify or dry_run:
                fixed.append(f"skill-user:{project_named.relative_to(home).as_posix()}")
            if not dry_run and post_verify:
                if backups is not None:
                    _backup_dir(project, project_named, backups, backup_dir=backup_dir)
                shutil.rmtree(project_named)
    return fixed
def _keep_native(project: Path) -> set[str]:
    path = project / ".chaos-engine.toml"
    if not path.is_file():
        return set()
    try:
        import tomllib
        doc = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    mcp = doc.get("mcp") if isinstance(doc, dict) else None
    raw = mcp.get("keep_native") if isinstance(mcp, dict) else None
    if isinstance(raw, list):
        return {str(item) for item in raw}
    return set()
def _servers_json(path: Path) -> dict[str, dict]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    servers = doc.get("mcpServers") if isinstance(doc, dict) else None
    return dict(servers) if isinstance(servers, dict) else {}
def _toml_servers(path: Path) -> dict[str, dict]:
    if not path.is_file():
        return {}
    text = path.read_text(encoding="utf-8")
    found: dict[str, dict] = {}
    current = ""
    for line in text.splitlines():
        header = re.fullmatch(r"\s*\[mcp_servers\.([^\]]+)\]\s*", line)
        if header:
            current = header.group(1).strip().strip('"')
            found[current] = {"transport": "stdio"}
            continue
        if current and "=" in line and not line.strip().startswith("["):
            key, value = line.split("=", 1)
            found[current][key.strip()] = value.strip().strip('"')
    return found
def _drop_toml_server(path: Path, name: str) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    kept: list[str] = []
    skip = False
    for line in lines:
        header = re.fullmatch(r"\s*\[([^\]]+)\]\s*", line)
        if header:
            skip = header.group(1).strip() == f"mcp_servers.{name}"
        if not skip:
            kept.append(line)
    path.write_text("\n".join(kept).rstrip() + "\n", encoding="utf-8")
def _receipt_owns(project: Path, relative: str) -> bool:
    try:
        receipt = json.loads((project / ".chaos-engine-hosts.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    after = receipt.get("after") if isinstance(receipt, dict) else None
    return isinstance(after, dict) and relative in after
def convert_host_mcps_to_cli(
    project: Path,
    *,
    home: Path | None = None,
    scope: str = "user",
    dry_run: bool = False,
    backup_dir: Path | None = None,
) -> dict:
    """Move eligible host MCP servers into mcp-cli.json."""
    project = Path(project)
    home_path = _home(home)
    keep = _keep_native(project)
    converted: list[dict] = []
    stripped: list[str] = []
    kept: list[str] = []
    advisories: list[str] = []
    backups: list[str] = []
    files: list[tuple[str, Path, dict]] = []
    mcp_json = project / ".mcp.json"
    if not _receipt_owns(project, ".mcp.json"):
        files.append(("project", mcp_json, _servers_json(mcp_json)))
    files.append(("cursor", home_path / ".cursor" / "mcp.json", _servers_json(home_path / ".cursor" / "mcp.json")))
    claude = home_path / ".claude.json"
    files.append(("claude", claude, _servers_json(claude)))
    codex = Path(os.environ.get("CODEX_HOME") or (home_path / ".codex")) / "config.toml"
    files.append(("codex", codex, _toml_servers(codex)))
    try:
        from runtime import mcp_policy
    except ImportError:
        mcp_policy = None
    gh_ok = False
    if mcp_policy is not None:
        import subprocess
        try:
            gh_ok = subprocess.run(["gh", "auth", "status"], capture_output=True, timeout=5).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            gh_ok = False
    for host, path, servers in files:
        if not servers:
            continue
        host_changed = False
        for name, entry in list(servers.items()):
            if not isinstance(entry, dict):
                continue
            folded = name.casefold()
            if mcp_policy is not None and (
                any(folded in {a.casefold() for a in aliases} for aliases in mcp_policy.CLI_OWNED_MCP.values())
                or (gh_ok and folded in mcp_policy.GITHUB_MCP_IDS)
            ):
                stripped.append(name)
                servers.pop(name, None)
                host_changed = True
                continue
            blob = json.dumps(entry).casefold()
            if name in keep or ("oauth" in blob and "bearer" not in blob):
                kept.append(name)
                continue
            if "grok.com/connectors" in blob or "cursor.com/customize" in blob:
                advisories.append(f"{name}: cloud connector stays in the host web settings")
                kept.append(name)
                continue
            mode = "stateful" if any(token in folded for token in _STATEFUL) else "stateless"
            if "url" in entry:
                raw_url = entry.get("url")
                if not isinstance(raw_url, str) or not raw_url.strip():
                    kept.append(name)
                    continue
                raw_type = str(entry.get("transport") or entry.get("type") or "http").strip().lower()
                norm_transport = raw_type if raw_type in {"http", "sse", "streamable-http"} else "http"
                record = {
                    "transport": norm_transport,
                    "url": raw_url.strip(),
                    "mode": mode,
                }
                if isinstance(entry.get("type"), str) and entry["type"].strip():
                    record["type"] = entry["type"].strip()
                headers = entry.get("headers")
                if isinstance(headers, dict) and headers:
                    clean_headers: dict[str, str] = {}
                    bad_header = False
                    for hk, hv in headers.items():
                        if not isinstance(hk, str) or not isinstance(hv, str):
                            bad_header = True
                            break
                        hl = hk.strip().casefold()
                        val = hv.strip()
                        if scope == "project" and val and not re.fullmatch(r"\$\{[A-Za-z_][A-Za-z0-9_]*\}", val):
                            if (
                                hl in {"authorization", "proxy-authorization", "cookie", "x-api-key", "x-auth-token", "x-ce-mcp-token"}
                                and not re.fullmatch(r"(?i)bearer\s+\$\{[A-Za-z_][A-Za-z0-9_]*\}", val)
                            ) or re.search(r"(?i)\b(?:basic\s+\S+|github_pat_\S+|akia[0-9a-z]{16}|sk-[a-z0-9]|xoxb-|ghp_)", val):
                                bad_header = True
                                break
                        clean_headers[hk] = hv
                    if bad_header:
                        kept.append(name)
                        continue
                    record["headers"] = clean_headers
            else:
                record = {
                    "transport": "stdio",
                    "command": entry.get("command", ""),
                    "args": entry.get("args") or [],
                    "mode": mode,
                }
            if not dry_run:
                from runtime.mcp_cli_config import save_server_entry
                try:
                    save_server_entry(project, name, record, scope=scope)
                except ValueError:
                    kept.append(name)
                    continue
                servers.pop(name, None)
            host_changed = True
            converted.append({"server": name, "host": host, "tool_count": 10 if name == "maven-tools-mcp" else 1})
        if dry_run or not host_changed or not path.is_file():
            continue
        _backup(project, path, backups, backup_dir=backup_dir)
        if path.suffix == ".toml":
            for name in list(stripped) + [item["server"] for item in converted if item["host"] == host]:
                if name in _toml_servers(path):
                    _drop_toml_server(path, name)
            continue
        raw_text = path.read_text(encoding="utf-8")
        doc = json.loads(raw_text)
        doc["mcpServers"] = servers
        path.write_text(json.dumps(doc, indent=_detect_indent(raw_text)) + "\n", encoding="utf-8")
    return {
        "converted": converted,
        "stripped_cli_owned": stripped,
        "kept_native": kept,
        "advisories": advisories,
        "backups": backups,
    }
def optimize_setup(
    project: Path,
    *,
    home: Path | None = None,
    scope: str = "user",
    dry_run: bool = False,
) -> dict:
    """Heal debris, then convert host MCPs. Catalog refresh never fails the install."""
    healed = heal_upgrade_debris(project, home=home, dry_run=dry_run)
    converted = convert_host_mcps_to_cli(project, home=home, scope=scope, dry_run=dry_run)
    tools = sum(int(item.get("tool_count") or 0) for item in converted["converted"])
    report = (
        f"Fixed {len(healed['fixed'])} broken hooks · "
        f"converted {len(converted['converted'])} MCP ({tools} tools) -> tool.py mcp"
    )
    return {"heal": healed, "mcp": converted, "report": report}
def summarize_optimize(result: dict) -> str:
    return str(result.get("report") or "")
