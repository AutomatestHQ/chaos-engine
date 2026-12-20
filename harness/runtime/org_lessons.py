"""Organization Lessons Hub facade + CLI (#474).

Public entrypoints for the Integration phase:

- ``main(argv, project=...) -> int``        (CLI ``tool.py lessons ...``)
- ``doctor_row(project) -> dict``           (doctor hook)
- ``sync_on_upgrade(project) -> None``      (syncOnUpgrade hook)

S0 REQ-1..REQ-19, S1 REQ-20, S2 REQ-21. S3 REQ-22 deferred.
No auth/token field in org-hub.json. No ``--force`` / no ``--skip-redaction``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from runtime.org_lessons_parts.config import ConfigError, config_safe_url, env_opted_out, load_config
from runtime.org_lessons_parts.pack import write_pack
from runtime.org_lessons_parts.propose import flush_outbox, propose
from runtime.org_lessons_parts.review import review_proposal, validate_hub
from runtime.org_lessons_parts.schema import validate_lesson_file
from runtime.org_lessons_parts.sync import sync
from runtime.org_lessons_parts.sync import sync_on_upgrade as _sync_on_upgrade

# Re-exports
STATE_OFF = "off"
STATE_OK = "ok"
STATE_STALE = "stale"
STATE_ERROR = "error"
STATE_OPTED_OUT = "opted-out"


def sync_on_upgrade(project: Path) -> None:
    """Best-effort sync when syncOnUpgrade: true. Never raises; 10s timeout (REQ-17)."""
    try:
        _sync_on_upgrade(Path(project))
    except Exception:  # noqa: BLE001
        return


def _org_state(project: Path) -> Path:
    return Path(project) / ".chaos-engine-state" / "org-hub"


def _count_dir(path: Path, pattern: str = "*") -> int:
    if not path.is_dir():
        return 0
    return sum(1 for p in path.rglob(pattern) if p.is_file())


def _load_synced(project: Path, hub_id: str) -> dict:
    path = _org_state(project) / "synced" / f"{hub_id}.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}


def _pack_root(project: Path, hub_id: str) -> Path:
    from runtime import user_overlay

    return user_overlay.project_overlay(Path(project)) / "org-lessons" / hub_id


def _synced_pack_version(project: Path, hub_id: str) -> str:
    pack = _pack_root(project, hub_id) / "PACK.json"
    try:
        doc = json.loads(pack.read_text(encoding="utf-8"))
        return str(doc.get("packVersion") or "")
    except (OSError, UnicodeError, json.JSONDecodeError):
        return ""


def _conflicts(project: Path, hub_id: str) -> list[str]:
    from runtime.org_lessons_parts.schema import split_frontmatter

    root = _pack_root(project, hub_id) / "lessons"
    found: set[str] = set()
    if root.is_dir():
        for path in sorted(root.glob("*.md")):
            try:
                fields, _b, _f = split_frontmatter(path.read_text(encoding="utf-8"))
            except OSError:
                continue
            for other in fields.get("conflictsWith") or []:
                found.add(str(fields.get("id") or path.stem))
                found.add(str(other))
    return sorted(found)


def doctor_row(project: Path) -> dict:
    """REQ-18. ``{state, reason, hubId, url, pack, ageDays, outbox, quarantine, skippedFiles, keptEdits, conflicts}``.

    Feature off -> ZERO git/network subprocesses, state="off".
    Invalid config -> state="error", reason="config". userinfo stripped from url.
    """
    project = Path(project)
    row = {
        "state": STATE_OFF,
        "reason": "",
        "hubId": "",
        "url": "",
        "pack": "",
        "ageDays": None,
        "outbox": 0,
        "quarantine": 0,
        "skippedFiles": 0,
        "keptEdits": 0,
        "conflicts": [],
    }
    # opt-out env
    if env_opted_out():
        row["state"] = STATE_OPTED_OUT
        row["reason"] = "CHAOS_ENGINE_ORG_HUB=off"
        return row
    # feature off -> no git/network at all
    from runtime.org_lessons_parts.config import config_paths

    project_path, user_path = config_paths(project)
    if not project_path.is_file() and not user_path.is_file():
        row["state"] = STATE_OFF
        return row
    try:
        cfg = load_config(project)
    except ConfigError as error:
        row["state"] = STATE_ERROR
        row["reason"] = "config"
        row["error"] = str(error)  # never contains a secret value
        return row
    if cfg is None:
        row["state"] = STATE_OFF
        return row
    row["hubId"] = cfg.hubId
    row["url"] = config_safe_url(cfg)
    # per-repo opt-out
    if not cfg.contribute and not cfg.consume:
        row["state"] = STATE_OPTED_OUT
        row["reason"] = "opted-out"
    state = _load_synced(project, cfg.hubId)
    row["pack"] = _synced_pack_version(project, cfg.hubId) or str(state.get("packVersion") or "")
    last_sync = state.get("lastSync")
    if isinstance(last_sync, (int, float)):
        import time

        row["ageDays"] = max(0, int((time.time() - float(last_sync)) // 86400))
    row["outbox"] = _count_dir(_org_state(project) / "outbox", "*.md")
    row["quarantine"] = _count_dir(_org_state(project) / "quarantine", "*.md")
    row["skippedFiles"] = int(state.get("skippedFiles") or 0)
    row["keptEdits"] = int(state.get("keptEdits") or 0)
    row["conflicts"] = _conflicts(project, cfg.hubId)
    pack_exists = (_pack_root(project, cfg.hubId) / "PACK.json").is_file()
    stale_flag = bool(state.get("stale") or state.get("lastError"))
    if row["state"] == STATE_OPTED_OUT:
        pass
    elif state.get("signatureError"):
        row["state"] = STATE_ERROR
        row["reason"] = "signature"
    elif stale_flag:
        row["state"] = STATE_STALE
        row["reason"] = str(state.get("lastError") or "stale")
    elif not pack_exists:
        row["state"] = STATE_OK  # no pack synced yet
    else:
        row["state"] = STATE_OK
    # kept-edits warning
    if row["keptEdits"] and row["state"] == STATE_OK:
        row["reason"] = "kept-edits"
    return row


def main(argv: list[str] | None = None, *, project: Path | str | None = None) -> int:
    """CLI. ``main(argv, project=...)``. No ``--force`` / no ``--skip-redaction``."""
    argv = list(argv if argv is not None else sys.argv[1:])
    if argv and argv[0] == "lessons":
        argv = argv[1:]
    project_path = Path(project) if project is not None else Path(".")
    parser = argparse.ArgumentParser(prog="tool.py lessons", description="Organization Lessons Hub (#474)")
    parser.add_argument("--project", default=None)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("sync", help="atomic sync from hub")
    propose_p = sub.add_parser("propose", help="validate + redact + push PR/MR")
    propose_p.add_argument("file", nargs="?", default=None)
    propose_p.add_argument("--file", dest="file_opt", default=None)
    propose_p.add_argument("--flush", action="store_true", help="retry outbox items")
    # NOTE: no --force, no --skip-redaction
    validate_p = sub.add_parser("validate", help="validate a lesson file or a hub")
    validate_p.add_argument("target", nargs="?", default=None)
    validate_p.add_argument("--hub", default=None)
    validate_p.add_argument("--file", default=None)
    pack_p = sub.add_parser("pack", help="write deterministic PACK.json")
    pack_p.add_argument("--hub", required=True)
    status_p = sub.add_parser("status", help="doctor row")
    status_p.add_argument("--json", action="store_true")
    review_p = sub.add_parser("review", help="verdict-only reviewer")
    review_p.add_argument("--hub", required=True)
    review_p.add_argument("--file", required=True)

    args = parser.parse_args(argv)
    if args.project:
        project_path = Path(args.project)

    try:
        if args.command == "sync":
            return _cmd_sync(project_path)
        if args.command == "propose":
            return _cmd_propose(project_path, args)
        if args.command == "validate":
            return _cmd_validate(project_path, args)
        if args.command == "pack":
            return _cmd_pack(args)
        if args.command == "status":
            return _cmd_status(project_path)
        if args.command == "review":
            return _cmd_review(args)
    except ConfigError as error:
        print(json.dumps({"ok": False, "state": "error", "reason": "config", "error": str(error)}, sort_keys=True))
        return 1
    return 2


def _cmd_sync(project: Path) -> int:
    # REQ-1: feature off -> zero git/network; doctor off
    from runtime.org_lessons_parts.config import config_paths

    project_path, user_path = config_paths(project)
    if not project_path.is_file() and not user_path.is_file():
        print(json.dumps({"ok": True, "state": "off"}, sort_keys=True))
        return 0
    if env_opted_out():
        print(json.dumps({"ok": True, "state": "opted-out"}, sort_keys=True))
        return 0
    try:
        cfg = load_config(project)
    except ConfigError as error:
        print(json.dumps({"ok": False, "state": "error", "reason": "config", "error": str(error)}, sort_keys=True))
        return 1
    if cfg is None:
        print(json.dumps({"ok": True, "state": "off"}, sort_keys=True))
        return 0
    # per-repo opt-out: consume false -> no sync
    if not cfg.consume:
        print(json.dumps({"ok": True, "state": "opted-out", "reason": "consume=false"}, sort_keys=True))
        return 0
    result = sync(project)
    print(json.dumps(result, sort_keys=True, default=str))
    return 0  # offline keeps last good pack; exits 0


def _cmd_propose(project: Path, args: argparse.Namespace) -> int:
    # REQ-1 feature-off + per-repo opt-out checked BEFORE any git/network
    from runtime.org_lessons_parts.config import config_paths, contribute_allowed

    project_path, user_path = config_paths(project)
    if not project_path.is_file() and not user_path.is_file():
        print(json.dumps({"ok": False, "state": "off", "reason": "off"}, sort_keys=True))
        return 1
    if env_opted_out():
        print(json.dumps({"ok": False, "state": "opted-out", "reason": "opted-out"}, sort_keys=True))
        return 1
    try:
        cfg = load_config(project)
    except ConfigError as error:
        print(json.dumps({"ok": False, "state": "error", "reason": "config", "error": str(error)}, sort_keys=True))
        return 1
    if cfg is None or not contribute_allowed(cfg, project):
        print(json.dumps({"ok": False, "state": "opted-out", "reason": "opted-out"}, sort_keys=True))
        return 1
    if getattr(args, "flush", False):
        result = flush_outbox(project, cfg=cfg)
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("ok") else 1
    file_arg = args.file or args.file_opt
    if not file_arg:
        print(json.dumps({"ok": False, "state": "error", "reason": "no-lesson"}, sort_keys=True))
        return 1
    result = propose(project, Path(file_arg), cfg=cfg)
    print(json.dumps(result, sort_keys=True, default=str))
    # per-repo opt-out exit nonzero "opted-out"
    if result.get("state") == "opted-out":
        return 1
    if result.get("reason") == "opted-out":
        return 1
    return 0 if result.get("ok") else 1


def _cmd_validate(project: Path, args: argparse.Namespace) -> int:
    hub = args.hub
    target = args.target or args.file
    if hub:
        result = validate_hub(Path(hub), fix_conflicts=True)
        print(json.dumps(result, sort_keys=True))
        return 0 if result["ok"] else 1
    if not target:
        print(json.dumps({"ok": False, "errors": ["no target"]}, sort_keys=True))
        return 1
    errors = validate_lesson_file(Path(target))
    print(json.dumps({"ok": not errors, "errors": errors}, sort_keys=True))
    return 0 if not errors else 1


def _cmd_pack(args: argparse.Namespace) -> int:
    pack = write_pack(Path(args.hub))
    print(json.dumps(pack, sort_keys=True))
    return 0


def _cmd_status(project: Path) -> int:
    print(json.dumps(doctor_row(project), sort_keys=True))
    return 0


def _cmd_review(args: argparse.Namespace) -> int:
    verdict = review_proposal(Path(args.hub), Path(args.file))
    print(json.dumps(verdict, sort_keys=True))
    return 0  # verdict-only; no merge/branch-write


def _lazy_draft():
    from runtime.org_lessons_parts.learning import draft_from_learning_session as _d

    return _d


def draft_from_learning_session(project, notes, *, consent_path=None, max_drafts=3):  # noqa: ANN001
    """REQ-20. Wire Learning Session project-track + verified notes into outbox drafts.

    ``draft_from_learning_session(project, notes, *, consent_path=None, max_drafts=3)``
    One-time per-machine consent (``org-hub-consent.json``, default deny).
    """
    return _lazy_draft()(project, notes, consent_path=consent_path, max_drafts=max_drafts)


if __name__ == "__main__":
    raise SystemExit(main())
