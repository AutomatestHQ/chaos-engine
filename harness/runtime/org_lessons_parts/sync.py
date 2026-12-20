"""Atomic sync (REQ-10/12/13/16/17): staging + rename-with-retry; offline keeps last good pack."""
from __future__ import annotations
import hashlib
import json
import shutil
import time
from pathlib import Path
from typing import Any, Callable
from runtime import user_overlay
from runtime.org_lessons_parts.config import HubConfig, consume_allowed
from runtime.org_lessons_parts.constants import GIT_TIMEOUT, SCHEMA_VERSION
from runtime.org_lessons_parts import hub_git
from runtime.org_lessons_parts.schema import emit_lesson, split_frontmatter, validate_lesson_dict
FaultInjection = Callable[[str], None] | None
ONLY_LESSONS_PREFIX = "lessons/"
PACK_NAME = "PACK.json"
# REQ-13: only lessons/*.md and PACK.json are read. Everything else is skipped + counted.
def _is_readable(path: str) -> bool:
    norm = path.replace("\\", "/").lstrip("./")
    if norm == PACK_NAME:
        return True
    if norm.startswith(ONLY_LESSONS_PREFIX) and norm.endswith(".md"):
        # direct children of lessons/
        rest = norm[len(ONLY_LESSONS_PREFIX):]
        if rest and "/" not in rest and not rest.startswith("."):
            return True
    return False
def _is_lesson_file(path: str) -> bool:
    norm = path.replace("\\", "/").lstrip("./")
    if not norm.startswith(ONLY_LESSONS_PREFIX) or not norm.endswith(".md"):
        return False
    rest = norm[len(ONLY_LESSONS_PREFIX):]
    return bool(rest) and "/" not in rest and not rest.startswith(".")
def _tree_sha(root: Path) -> dict[str, str]:
    import hashlib
    result: dict[str, str] = {}
    if not root.exists():
        return result
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            try:
                rel = path.relative_to(root).as_posix()
                result[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                continue
    return result
def _state_file(project: Path, hub_id: str) -> Path:
    return hub_git.state_root(project) / "synced" / f"{hub_id}.json"
def _load_state(path: Path) -> dict:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        return document if isinstance(document, dict) else {}
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
def _restamp_provenance(lesson: dict, hub_id: str) -> dict:
    """Synced lessons carry origin=org-hub, trust=verified, non-empty verifiedBy (REQ-12)."""
    out = dict(lesson)
    provenance = dict(out.get("provenance") or {})
    verified_by = str(provenance.get("verifiedBy") or "").strip() or hub_id
    verified_at = provenance.get("verifiedAt")
    if verified_at in (None, ""):
        verified_at = "synced"
    provenance.update(
        {
            "origin": "org-hub",
            "trust": "verified",
            "verifiedBy": verified_by,
            "verifiedAt": verified_at,
        }
    )
    out["provenance"] = provenance
    return out
def _overlay_root(project: Path) -> Path:
    return user_overlay.project_overlay(Path(project))
def org_lessons_root(project: Path, hub_id: str) -> Path:
    return _overlay_root(project) / "org-lessons" / hub_id
def snapshot_outside_org_lessons(project: Path) -> dict[str, str]:
    """sha256 map of every overlay path outside org-lessons/ (REQ-10)."""
    root = _overlay_root(project)
    result: dict[str, str] = {}
    if not root.exists():
        return result
    org_lessons = root / "org-lessons"
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            try:
                if org_lessons in path.parents or path == org_lessons:
                    continue
            except ValueError:
                pass
            result[path.relative_to(root).as_posix()] = _sha256(path)
    return result
def _sha256(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()
def _detect_local_edits(target: Path, previous_tree: dict[str, str]) -> list[str]:
    current = _tree_sha(target)
    edits: list[str] = []
    for rel, sha in current.items():
        if previous_tree.get(rel) != sha:
            edits.append(rel)
    for rel in previous_tree:
        if rel not in current:
            edits.append(rel)
    return sorted(set(edits))
def _preserve_edits(target: Path, edits: list[str], project: Path, hub_id: str) -> list[str]:
    kept: list[str] = []
    if not edits:
        return kept
    dest_root = Path(project) / ".chaos-engine-state" / "kept-edits" / "org-lessons" / hub_id
    for rel in edits:
        src = target / rel
        if not src.is_file():
            continue
        dest = dest_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(src, dest)
            kept.append(rel)
        except OSError:
            continue
    return kept
def _fault(injection: FaultInjection, name: str) -> None:
    if injection is not None:
        injection(name)
def _atomic_swap(target: Path, build: Callable[[Path], None], *, fault_injection: FaultInjection = None) -> None:
    """Staging dir + rename-with-retry. Mid-swap failure leaves previous pack intact."""
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    token = f"{__import__('os').getpid()}-{time.time_ns()}"
    staging = parent / f".staging-{target.name}-{token}"
    backup = parent / f".backup-{target.name}-{token}"
    backup_made = False
    renamed_in = False
    try:
        staging.mkdir(parents=True)
        build(staging)
        _fault(fault_injection, "staging-built")
        if target.exists():
            hub_git.rename_with_retry(target, backup)
            backup_made = True
        _fault(fault_injection, "mid-swap")
        hub_git.rename_with_retry(staging, target)
        renamed_in = True
        _fault(fault_injection, "after-rename")
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
    except Exception:
        # rollback: previous pack intact + readable; no staging/backup left
        if renamed_in and target.exists():
            shutil.rmtree(target, ignore_errors=True)
            renamed_in = False
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        if backup_made and backup.exists() and not target.exists():
            hub_git.rename_with_retry(backup, target)
        elif backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        raise
def sync(project: Path, *, timeout: int = GIT_TIMEOUT, fault_injection: FaultInjection = None) -> dict:
    """Sync hub pack into <overlay>/org-lessons/<hubId>. Offline keeps last good pack (REQ-16)."""
    project = Path(project)
    result: dict[str, Any] = {"ok": True, "stale": False}
    from runtime.org_lessons_parts.config import load_config
    cfg = load_config(project)  # raises ConfigError; feature off handled by caller
    assert cfg is not None
    result["hubId"] = cfg.hubId
    state_path = _state_file(project, cfg.hubId)
    previous = _load_state(state_path)
    target = org_lessons_root(project, cfg.hubId)
    outside_before = snapshot_outside_org_lessons(project)
    try:
        cache = hub_git.ensure_cache(project, cfg, timeout=timeout)
        hub_git.check_remote_url(cache, cfg)
        ref = hub_git.pack_ref(cache, cfg)
        if cfg.requireSigned:
            hub_git.verify_signed(cache, ref)  # SignatureError keeps previous pack
        tree = hub_git.list_tree(cache, ref)
        # REQ-13: read ONLY lessons/*.md + PACK.json; skip everything else + count.
        readable = [p for p in tree if _is_readable(p)]
        skipped = sorted(p for p in tree if not _is_readable(p))
        result["skippedFiles"] = len(skipped)
        hub_pack_raw = hub_git.read_ref(cache, ref, PACK_NAME)
        hub_pack: dict = {}
        if hub_pack_raw:
            try:
                parsed = json.loads(hub_pack_raw)
                hub_pack = parsed if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                hub_pack = {}
        pack_version = str(hub_pack.get("packVersion") or "") or "1"
        harness_min = str(hub_pack.get("harnessMinVersion") or "") or "0.0.0"
        retired = sorted(str(x) for x in (hub_pack.get("retired") or []) if isinstance(x, str))
        has_pack_manifest = hub_pack_raw is not None and isinstance(hub_pack.get("active"), list)
        active_sha: dict[str, str] = {}
        for item in hub_pack.get("active") or []:
            if isinstance(item, dict) and item.get("path") and item.get("sha256"):
                active_sha[str(item["path"])] = str(item["sha256"]).lower()
        from runtime.org_lessons_parts.gates import core_gate_violations
        # which lessons are active: verify schema, PACK.json digest, and core-gate safety
        retired_ids = set(retired)
        lessons: list[tuple[str, dict, str]] = []
        for rel in sorted(p for p in readable if _is_lesson_file(p)):
            raw = hub_git.read_ref(cache, ref, rel)
            if raw is None:
                continue
            expected_digest = active_sha.get(rel)
            if expected_digest:
                actual_digest = hashlib.sha256(raw.encode("utf-8")).hexdigest().lower()
                if actual_digest != expected_digest:
                    skipped.append(rel)
                    result["skippedFiles"] = len(skipped)
                    continue
            fields, body, _fm = split_frontmatter(raw)
            if has_pack_manifest and not expected_digest:
                lid = str(fields.get("id") or "")
                lstatus = str(fields.get("status") or "")
                if lstatus != "retired" and lid not in retired_ids:
                    skipped.append(rel)
                    result["skippedFiles"] = len(skipped)
                    continue
            if validate_lesson_dict(fields, body) or core_gate_violations(fields, body):
                skipped.append(rel)
                result["skippedFiles"] = len(skipped)
                continue
            lessons.append((rel, fields, body))
        # determine active vs retired
        active_lessons: list[tuple[str, dict, str, str]] = []
        for rel, fields, body in lessons:
            lesson_id = str(fields.get("id"))
            status = str(fields.get("status"))
            if status == "retired" or lesson_id in retired_ids:
                retired_ids.add(lesson_id)
                continue
            active_lessons.append((rel, fields, body, status))
        retired_sorted = sorted(retired_ids)
        # capture pre-swap local edits vs previous snapshot
        previous_tree = previous.get("tree") if isinstance(previous.get("tree"), dict) else {}
        local_edits = _detect_local_edits(target, previous_tree) if target.exists() else []
        kept_edits = _preserve_edits(target, local_edits, project, cfg.hubId)
        outside_before = outside_before  # snapshot already taken
        active_entries: list[dict] = []
        staged_lessons: list[tuple[str, str]] = []
        for rel, fields, body, status in active_lessons:
            restamped = _restamp_provenance(fields, cfg.hubId)
            text = emit_lesson(restamped, body)
            name = Path(rel).name
            staged_lessons.append((name, text))
            active_entries.append({"id": restamped["id"], "path": f"lessons/{name}"})
        active_entries.sort(key=lambda item: item["id"])
        def build(staging: Path) -> None:
            lessons_dir = staging / "lessons"
            lessons_dir.mkdir(parents=True, exist_ok=True)
            for name, text in staged_lessons:
                (lessons_dir / name).write_text(text, encoding="utf-8")
            # build synced PACK with sha256 of synced (restamped) bytes
            active_full: list[dict] = []
            for name, text in sorted(staged_lessons):
                sha = _sha256_bytes(text.encode("utf-8"))
                lesson_id = split_frontmatter(text)[0].get("id")
                status = split_frontmatter(text)[0].get("status")
                enforcement = split_frontmatter(text)[0].get("enforcement")
                active_full.append(
                    {
                        "id": str(lesson_id),
                        "path": f"lessons/{name}",
                        "sha256": sha,
                        "status": str(status),
                        "enforcement": str(enforcement),
                    }
                )
            active_full.sort(key=lambda item: item["id"])
            pack = {
                "schema": SCHEMA_VERSION,
                "packVersion": pack_version,
                "harnessMinVersion": harness_min,
                "active": active_full,
                "retired": retired_sorted,
            }
            (staging / PACK_NAME).write_text(json.dumps(pack, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        try:
            _atomic_swap(target, build, fault_injection=fault_injection)
        except hub_git.GitError:
            raise
        except Exception as error:  # noqa: BLE001 - mid-swap failure: previous pack intact
            raise hub_git.GitError(f"atomic swap failed: {type(error).__name__}") from error
        # verify nothing outside org-lessons changed
        outside_after = snapshot_outside_org_lessons(project)
        # org-hub.json inside overlay must remain byte-identical (not under org-lessons)
        if outside_after != outside_before:
            raise RuntimeError("sync modified overlay path outside org-lessons")
        tree_now = _tree_sha(target)
        state = {
            "hubId": cfg.hubId,
            "packVersion": pack_version,
            "harnessMinVersion": harness_min,
            "tree": tree_now,
            "lastSync": time.time(),
            "skippedFiles": result["skippedFiles"],
            "keptEdits": len(kept_edits),
            "keptEditsList": kept_edits,
            "stale": False,
            "commit": hub_git.resolve_commit(cache, ref),
        }
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        result.update(
            {
                "ok": True,
                "stale": False,
                "packVersion": pack_version,
                "skippedFiles": result["skippedFiles"],
                "keptEdits": len(kept_edits),
            }
        )
        return result
    except hub_git.SignatureError as error:
        # keep previous pack; doctor error/signature
        state_path.parent.mkdir(parents=True, exist_ok=True)
        previous["stale"] = True
        previous["signatureError"] = True
        state_path.write_text(json.dumps(previous, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        result.update({"ok": False, "state": "error", "reason": "signature", "error": str(error)})
        return result
    except (hub_git.Offline, hub_git.NeedsAuth) as error:
        # offline / network failure / 10s timeout: exit 0 semantics, keep last good pack, stale
        state_path.parent.mkdir(parents=True, exist_ok=True)
        previous["stale"] = True
        previous["lastError"] = "offline"
        state_path.write_text(json.dumps(previous, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        result.update({"ok": True, "stale": True, "offline": True, "reason": "offline", "error": type(error).__name__})
        return result
    except hub_git.RemoteMismatch as error:
        result.update({"ok": False, "state": "error", "reason": "remote", "error": str(error)})
        return result
    except hub_git.GitError as error:
        result.update({"ok": False, "state": "error", "reason": "git", "error": str(error)})
        return result
    except Exception as error:  # noqa: BLE001 - never propagate; previous pack intact
        result.update({"ok": False, "state": "error", "reason": "swap", "error": type(error).__name__})
        return result
def _sha256_bytes(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()
def sync_offline_result(project: Path, cfg: HubConfig) -> dict:
    return {"ok": True, "stale": True, "hubId": cfg.hubId}
def sync_on_upgrade(project: Path, *, timeout: int = GIT_TIMEOUT) -> None:
    """Best-effort sync when syncOnUpgrade: true. Never raises or blocks upgrade (10s)."""
    try:
        from runtime.org_lessons_parts.config import load_config, consume_allowed
        cfg = load_config(Path(project))
        if cfg is None:
            return
        if not cfg.syncOnUpgrade:
            return
        if not consume_allowed(cfg, Path(project)):
            return
        sync(Path(project), timeout=min(timeout, GIT_TIMEOUT))
    except Exception:  # noqa: BLE001 - never raise, never block upgrade
        return
