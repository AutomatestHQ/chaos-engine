#!/usr/bin/env python3
"""CLI entrypoint for `tool.py retro {record,show,memories,pending,triage,apply,approve,reject,defer,promote,feedback,meta}` (#787)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any


def _ce_load_module(module_name: str, path, *, cache: bool = True, check_mtime: bool = True):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)


def _sibling(name: str):
    path = Path(__file__).resolve().with_name(name)
    mod = _ce_load_module(f"ce_retro_cli_{name[:-3]}", path)
    return mod


def _project_root() -> Path:
    try:
        up = _sibling("user_paths.py")
        return up.invocation_project_root(Path(__file__).resolve().parents[1])
    except Exception:
        return Path.cwd()


def _resolve_ui_mode() -> str:
    env_mode = os.environ.get("CHAOSENGINE_UI_MODE", "").strip().casefold()
    if env_mode in {"tty", "log", "json", "quiet"}:
        return env_mode
    if os.environ.get("CHAOS_ENGINE_QUIET", "").strip() == "1":
        return "quiet"
    if os.environ.get("CHAOS_ENGINE_JSON", "").strip() == "1":
        return "json"
    return "log" if not sys.stdout.isatty() else "tty"


def _emit(payload: dict[str, Any], *, as_json: bool = False, render_state: str = "default") -> None:
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True))
        return
    ui_mode = _resolve_ui_mode()
    if "counts" in payload and "items" in payload:
        renderer = _sibling("retro_render.py")
        rendered = renderer.render_triage_card(payload, state=render_state, mode=ui_mode)
        if rendered:
            print(rendered, end="")
        return
    if "episode" in payload or "memories" in payload or "pending" in payload:
        renderer = _sibling("retro_render.py")
        rendered = renderer.render_retro_card(payload, state=render_state, mode=ui_mode)
        if rendered:
            print(rendered, end="")
        return
    if ui_mode == "quiet":
        if render_state in {"error", "permission-denied"} or payload.get("status") == "quarantined":
            msg = payload.get("error") or f"memory {payload.get('id')} auto-quarantined"
            print(f"[retro:{render_state}] {msg}")
        return
    print(json.dumps(payload, indent=2, sort_keys=True))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tool.py retro", description="Cross-session retrospective memory & approval ledger")
    sub = parser.add_subparsers(dest="cmd")

    p_rec = sub.add_parser("record")
    p_rec.add_argument("--file")
    p_rec.add_argument("--stdin", action="store_true")
    p_rec.add_argument("--session-id", default="")
    p_rec.add_argument("--commit", action="store_true")
    p_rec.add_argument("--json", action="store_true")

    p_show = sub.add_parser("show")
    p_show.add_argument("--episode")
    p_show.add_argument("--descend")
    p_show.add_argument("--json", action="store_true")

    p_mem = sub.add_parser("memories")
    p_mem.add_argument("--polarity", choices=("keep", "stop", "start"))
    p_mem.add_argument("--status")
    p_mem.add_argument("--scope", choices=("all", "workspace", "user"), default="all")
    p_mem.add_argument("--json", action="store_true")

    p_pend = sub.add_parser("pending")
    p_pend.add_argument("--kind")
    p_pend.add_argument("--scope", choices=("workspace", "user", "upstream"))
    p_pend.add_argument("--json", action="store_true")

    p_app = sub.add_parser("approve")
    p_app.add_argument("id")
    p_app.add_argument("--target", choices=("local", "user", "upstream"), default=None)
    p_app.add_argument("--track-url")
    p_app.add_argument("--execute", action="store_true")
    p_app.add_argument("--json", action="store_true")

    p_tri = sub.add_parser("triage")
    p_tri.add_argument("--session-id", default="")
    p_tri.add_argument("--file")
    p_tri.add_argument("--note")
    p_tri.add_argument("--refresh-dedupe", action="store_true")
    p_tri.add_argument("--json", action="store_true")

    p_apl = sub.add_parser("apply")
    p_apl.add_argument("--approve-all", action="store_true")
    p_apl.add_argument("--approve", action="append", default=[])
    p_apl.add_argument("--override", action="append", default=[])
    p_apl.add_argument("--drop", action="append", default=[])
    p_apl.add_argument("--defer", action="append", default=[])
    p_apl.add_argument("--defer-sessions", type=int, default=3)
    p_apl.add_argument("--offline", action="store_true")
    p_apl.add_argument("--json", action="store_true")

    p_rej = sub.add_parser("reject")
    p_rej.add_argument("id")
    p_rej.add_argument("--reason", default="")
    p_rej.add_argument("--json", action="store_true")

    p_def = sub.add_parser("defer")
    p_def.add_argument("id")
    p_def.add_argument("--sessions", type=int, default=3)
    p_def.add_argument("--json", action="store_true")

    p_pro = sub.add_parser("promote")
    p_pro.add_argument("id")
    p_pro.add_argument("--to", choices=("check", "skill", "upstream-draft"), default="check")
    p_pro.add_argument("--json", action="store_true")

    p_fb = sub.add_parser("feedback")
    p_fb.add_argument("id")
    g_fb = p_fb.add_mutually_exclusive_group(required=True)
    g_fb.add_argument("--helpful", action="store_true")
    g_fb.add_argument("--harmful", action="store_true")
    p_fb.add_argument("--note", default="")
    p_fb.add_argument("--json", action="store_true")

    p_meta = sub.add_parser("meta")
    p_meta.add_argument("--rollback")
    p_meta.add_argument("--json", action="store_true")

    p_distill = sub.add_parser("distill")
    p_distill.add_argument("--file")
    p_distill.add_argument("--knowledge-dir", required=True)
    p_distill.add_argument("--manifest")
    p_distill.add_argument("--apply", action="store_true")
    p_distill.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if not args.cmd:
        parser.print_help()
        return 2

    ledger = _sibling("retro_ledger.py")
    project = _project_root()

    if args.cmd == "record":
        if args.file:
            try:
                text = Path(args.file).read_text(encoding="utf-8")
            except OSError as exc:
                print(str(exc), file=sys.stderr)
                return 2
        elif args.stdin:
            text = sys.stdin.read()
        else:
            print("retro record requires --file or --stdin", file=sys.stderr)
            return 2
        res = ledger.ingest_retrospective(project, text, session_id=args.session_id, stage_only=not args.commit)
        if res.get("state") in {"error", "permission-denied"}:
            _emit(res, as_json=args.json, render_state=str(res["state"]))
            return 2
        _emit(res, as_json=args.json, render_state=str(res.get("state") or "default"))
        return 0

    if args.cmd == "distill":
        import re as _re

        distill = _sibling("retro_distill.py")
        scrub_mod = _sibling("client_name_scrub.py")
        findings_raw: list[str] = []
        if args.file:
            try:
                findings_raw = [
                    _re.sub(r"^\s*(?:[-*]\s+|\d+\.\s+)", "", ln).strip()
                    for ln in Path(args.file).read_text(encoding="utf-8").splitlines()
                    if ln.strip() and not ln.lstrip().startswith("#")
                ]
            except OSError as exc:
                print(str(exc), file=sys.stderr)
                return 2
        excluded_paths: list[str] = []
        if args.manifest:
            mpath = Path(args.manifest)
            if mpath.is_symlink() or not mpath.is_file():
                print(f"invalid or missing manifest: {mpath}", file=sys.stderr)
                return 2
            try:
                manifest_doc = json.loads(mpath.read_text(encoding="utf-8"))
                if not isinstance(manifest_doc, dict):
                    print(f"invalid manifest (expected JSON object): {mpath}", file=sys.stderr)
                    return 2
                for ex in manifest_doc.get("excludedPaths") or []:
                    if isinstance(ex, str) and ex.strip():
                        excluded_paths.append(os.path.expandvars(ex.strip()))
            except (OSError, json.JSONDecodeError, UnicodeError) as exc:
                print(f"manifest read/parse error: {exc}", file=sys.stderr)
                return 2
        denylist = scrub_mod.load_denylist(project)
        try:
            res = distill.distill_retro_findings(
                findings_raw,
                Path(args.knowledge_dir),
                excluded_paths=excluded_paths,
                denylist=denylist,
                stage_only=not args.apply,
            )
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if args.manifest:
            try:
                res["manifest"] = distill.detect_manifest_staleness(
                    Path(args.manifest),
                    apply=bool(args.apply),
                )
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            if args.apply and res["manifest"].get("status") in {"missing", "invalid"}:
                print(f"manifest check failed: {res['manifest'].get('status')}", file=sys.stderr)
                return 2
        _emit(res, as_json=args.json, render_state="distilled")
        return 0

    if args.cmd == "show":
        try:
            res = ledger.show_episode(project, episode_id=args.episode, descend_id=args.descend)
        except KeyError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        _emit(res, as_json=args.json)
        return 0

    if args.cmd == "memories":
        items = ledger.list_memories(project, polarity=args.polarity, status=args.status, scope=args.scope)
        _emit({"memories": items}, as_json=args.json)
        return 0

    if args.cmd == "pending":
        items = ledger.list_pending(project, kind=args.kind, scope=args.scope)
        _emit({"pending": items}, as_json=args.json)
        return 0

    if args.cmd == "triage":
        triage, note_text = _sibling("retro_triage.py"), args.note
        if args.file:
            try:
                note_text = Path(args.file).read_text(encoding="utf-8")
            except OSError as exc:
                print(str(exc), file=sys.stderr)
                return 2
        res = triage.load_triage_batch(project)
        findings = triage.collect_session_findings(project, args.session_id, note=note_text) if (note_text or args.session_id) else []
        if args.refresh_dedupe and (act := [r for r in (res.get("items") or []) if r.get("status") not in {"applied", "dropped"}]):
            sfp = {f.get("fingerprint") for f in findings if f.get("fingerprint")}
            findings.extend(r for r in act if r.get("fingerprint") not in sfp)
        if findings:
            res = triage.stage_triage_batch(project, findings, session_id=args.session_id or res.get("session_id", ""))
        _emit(res, as_json=args.json, render_state=str(res.get("state") or "default"))
        return 0

    if args.cmd == "apply":
        overrides: dict[str, str] = {}
        for spec in args.override:
            if "=" not in spec:
                print(f"invalid --override format (expected ID=DEST): {spec}", file=sys.stderr)
                return 2
            k, v = spec.split("=", 1)
            overrides[k.strip()] = v.strip()
        if not (args.approve_all or args.approve or overrides or args.drop or args.defer):
            print("retro apply requires --approve-all, --approve, --override, --drop, or --defer", file=sys.stderr)
            return 2
        try:
            res = _sibling("retro_triage.py").apply_triage_decisions(
                project, approve_all=args.approve_all, approve_ids=args.approve, overrides=overrides,
                drop_ids=args.drop, defer_ids=args.defer, defer_sessions=args.defer_sessions, offline=args.offline,
            )
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        _emit(res, as_json=args.json, render_state=str(res.get("state") or "default"))
        return 0

    if args.cmd in {"approve", "reject", "defer"}:
        if args.cmd == "approve" and getattr(args, "execute", False):
            ov = {args.id: args.target} if args.target else None
            t_res = _sibling("retro_triage.py").apply_triage_decisions(project, approve_ids=[args.id], overrides=ov, track_url=args.track_url, target_override=args.target)
            if t_res.get("applied") or t_res.get("offline_queued"):
                _emit(t_res, as_json=args.json, render_state=str(t_res.get("state") or "default"))
                return 0
        try:
            res = ledger.update_pending_status(
                project,
                args.id,
                args.cmd,
                target=getattr(args, "target", None) or "local",
                track_url=getattr(args, "track_url", None),
                reason=getattr(args, "reason", ""),
                sessions=getattr(args, "sessions", 3),
            )
        except KeyError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        _emit(res, as_json=args.json)
        return 0

    if args.cmd == "promote":
        try:
            res = ledger.promote_rule(project, args.id, to=args.to)
        except KeyError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        _emit(res, as_json=args.json)
        return 0

    if args.cmd == "feedback":
        try:
            res = ledger.record_memory_feedback(
                project,
                args.id,
                outcome="helpful" if args.helpful else "harmful",
                note=args.note,
            )
        except KeyError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        _emit(res, as_json=args.json)
        return 0

    if args.cmd == "meta":
        if args.rollback:
            try:
                res = ledger.rollback_meta(project, args.rollback)
            except KeyError as exc:
                print(str(exc), file=sys.stderr)
                return 1
            _emit(res, as_json=args.json)
            return 0
        _emit(ledger.compute_meta_kpis(project), as_json=args.json)
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
