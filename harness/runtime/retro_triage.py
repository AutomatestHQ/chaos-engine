#!/usr/bin/env python3
"""Stage-first retrospective collection, sanitization, 4-way classification, dedupe & apply."""

from __future__ import annotations

import contextlib, hashlib, json, os, re, sqlite3, subprocess, sys, urllib.parse
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _sib(name: str, *, hook: bool = False):
    b = Path(__file__).resolve().parents[1]
    if str(b) not in sys.path:
        sys.path.insert(0, str(b))
    from hooks import _part_loader
    p = (b / ("hooks" if hook else "runtime")) / name
    return _part_loader.load_module(f"ce_tri_{'h_' if hook else ''}{name[:-3]}", p) if p.is_file() else None


_FILL = frozenset({"", "none", "n/a", "nil", "nothing actionable", "nothing-durable", "no durable lesson", "-"})
_HOME_RE = re.compile(r"(?:[A-Za-z]:\\Users\\[^\\/\s\"']+|/(?:home|Users)/[^/\s\"']+)")
_WS_RE = re.compile(r"(?:[A-Za-z]:\\[^\s\"']+|/(?:media|mnt|workspace|tmp|var|private|opt)/[^\s\"']+)")
_MAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
_DUMP_RE = re.compile(r"(?i)\b(?:raw\s+system\s+prompt|system\s+prompt\s+dump|full\s+transcript)\b")
_HRSD_RE = re.compile(r"(?i)\bhrsd-[a-z0-9_.-]+")
_ECO_RE = re.compile(r"(?i)\b(?:ecosystem|cross-repo|multi-repo|automatest-brain|shared\s+brain|shaft(?:_engine)?|chaos-cut|chaos-terminal|chaos-control|chaos-hub|shafthq\.github\.io)\b")
_GOTCHA_RE = re.compile(r"(?i)\b(?:never|always|gotcha|pitfall|invariant|avoid|forbid|must\s+not|prevent)\b")
_FP_RE = re.compile(r"<!--\s*ce-retro-fp:([a-f0-9]{16})\s*-->", re.I)
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_DEST = {
    "brain": "distill-to-brain", "distill": "distill-to-brain", "distill-to-brain": "distill-to-brain",
    "local": "distill-to-brain", "user": "distill-to-brain", "external-brain": "distill-to-brain",
    "issue": "track-as-enhancement", "enhancement": "track-as-enhancement", "track": "track-as-enhancement",
    "track-as-enhancement": "track-as-enhancement", "upstream": "track-as-enhancement",
    "both": "both", "drop": "drop-duplicate", "drop-duplicate": "drop-duplicate",
}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _rl():
    return _sib("retro_ledger.py")


def _s(v: Any, df: str = "") -> str:
    return str(v if v is not None else df).strip()


def _git(proj: Path, *args: str) -> str:
    with contextlib.suppress(Exception):
        p = subprocess.run(["git", "-C", str(proj), *args], capture_output=True, text=True, timeout=2.0, check=False)
        if p.returncode == 0:
            return p.stdout or ""
    return ""


def _fp(s: str, nat: str = "") -> str:
    n = " ".join(sorted(_rl()._tokens(s))) or " ".join(s.casefold().split())
    return hashlib.sha256(f"{nat.casefold()}::{n}".encode()).hexdigest()[:16]


def _gh_ok(res: Any) -> tuple[bool, str]:
    if isinstance(res, tuple):
        return res[0] == 0, _s(res[1] if len(res) > 1 else "")
    if isinstance(res, str):
        return True, res
    return getattr(res, "returncode", 0) in (0, None), _s(getattr(res, "stdout", ""))


def sanitize_finding(text: str, *, target: str = "brain", project: Path | None = None) -> str:
    """Redact secrets, env values, home/private paths, emails, and `hrsd-*`/`excludedPaths`."""
    s = " ".join(str(text or "").split())
    if not s or _DUMP_RE.search(s):
        raise ValueError("empty or unsafe finding")
    heal, root = _sib("chaosbrain_heal.py"), _rl()._repo_root_for_retro(project)
    if scrub := getattr(heal, "_scrub_secrets", None):
        s = scrub(s, project=project)
    s = re.sub(r"(?i)((?:api[_-]?key|secret|password|passwd|access[_-]?token|token|auth|credential)\s*[:=]\s*['\"]?)([^'\"\s,;]{4,})", r"\1[REDACTED]", s)
    if (res_ext := getattr(heal, "resolve_external_brain", None)) and (ext := res_ext(None)) and (lm := getattr(heal, "_load_external_brain_manifest", None)):
        for ex in lm(ext).get("excludedPaths") or []:
            if xs := _s(ex):
                ep = Path(os.path.expandvars(xs)).expanduser()
                cands = {xs, str(ep)} | ({str(ep.resolve())} if ep.exists() else set())
                for c in sorted(cands, key=len, reverse=True):
                    s = s.replace(c, "<excluded-path>")
                if (bn := ep.name).casefold().startswith("hrsd-"):
                    s = s.replace(bn, "<client-workspace>")
    s = _HOME_RE.sub("<home>", _HRSD_RE.sub("<client-workspace>", _MAIL_RE.sub("<email>", s)))
    if target in {"upstream", "external-brain"}:
        if project is not None:
            for c in {str(project), str(root)}:
                if len(c) > 3:
                    s = s.replace(c, "<workspace>")
        s = _WS_RE.sub("<workspace>", s)
        if target == "upstream" and project is not None and root.name.casefold().startswith("hrsd-"):
            s = re.sub(re.escape(root.name), "<client-workspace>", s, flags=re.I)
    if not (s := s.strip()):
        raise ValueError("empty after sanitize")
    return s[:240]


def _up_repo(proj: Path) -> str:
    if _REPO_RE.fullmatch(ev := os.environ.get("CHAOS_ENGINE_UPSTREAM_REPO", "").strip()):
        return ev
    with contextlib.suppress(OSError, UnicodeDecodeError, IndexError):
        if _REPO_RE.fullmatch(ln := (proj / "scripts" / "ci" / "chaos-engine-upstream.txt").read_text(encoding="utf-8").splitlines()[0].strip()):
            return ln
    return "AutomatestHQ/chaos-engine"


def _infer_repo(proj: Path) -> str:
    m = re.search(r"github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?$", _git(proj, "remote", "get-url", "origin").strip())
    return m.group(1) if m else _up_repo(proj)


def collect_session_findings(project: Path | None, session_id: str, *, note: str | None = None, repo: str | None = None) -> list[dict[str, Any]]:
    """Collect unified findings from retro_parser, subagents, scratch notes, significance, and learning queue."""
    proj, sid, out, seen, rp = _rl()._repo_root_for_retro(project), _s(session_id), [], set(), _sib("retro_parser.py")

    def _pt(t: Any, ld: str = "single-loop") -> tuple[str, list[str]]:
        return rp.classify_portability(str(t or ""), loop_depth=ld) if rp else ("upstream-harness", ["harness"])

    def _add(raw: Any, nat: str, src: str, pol: str = "", sf: list[str] | None = None, ld: str = "single-loop", pt: str = "workspace-local", tr: str = "", url: str = "", meta: dict[str, Any] | None = None) -> None:
        if not (rc := " ".join(str(raw or "").split())) or rc.casefold() in _FILL:
            return
        with contextlib.suppress(ValueError):
            bt, ut = sanitize_finding(rc, target="brain", project=proj), sanitize_finding(rc, target="upstream", project=proj)
            if (f := _fp(bt, nat)) not in seen:
                seen.add(f)
                out.append({"fingerprint": f, "text": bt, "sanitized_text": bt, "upstream_text": ut, "nature": nat, "polarity": pol, "source": src, "surfaces": list(sf or ["workflow"]), "loop_depth": ld, "portability_class": pt, "target_repo": tr or (repo or ""), "url": url, "meta": dict(meta or {})})

    if isinstance(note, str) and note.strip() and rp:
        pd = rp.parse_retrospective(note)
        ld = _s(pd.get("loop_depth"), "single-loop")
        for r in pd.get("rules") or []:
            _add(r.get("canonical_text") or r.get("text"), "behavior", "retro_parser", _s(r.get("polarity")), r.get("surfaces"), _s(r.get("loop_depth"), "single-loop"), _s(r.get("portability_class"), "workspace-local"), meta={"section": r.get("section", "")})
        for e in pd.get("enhancements") or []:
            if _s(e.get("kind")).lower() in {"awaiting approval", "awaiting confirmation"}:
                pt, sf = _pt(e.get("text"), ld)
                _add(e.get("text"), "enhancement", "retro_parser", sf=sf, ld=ld, pt=pt, url=_s(e.get("url")))

    if sid:
        if agg := getattr(_sib("learning_session.py"), "aggregate_subagent_enhancements", None):
            for it in (agg(sid, proj).get("items") or []):
                tr = _s(it.get("repo"))
                tr = "" if tr == "unscoped" else (_infer_repo(Path(tr)) if tr and not _REPO_RE.fullmatch(tr) and Path(tr).exists() else tr)
                pt, sf = _pt(it.get("text"))
                _add(it.get("text"), "enhancement", "subagent_enhancement", sf=sf, pt=pt, tr=tr, meta={"agent": it.get("agent", "")})
        if ln := getattr(_sib("session_scratch.py", hook=True), "load_notes", None):
            for sn in ln(proj, sid):
                if (k := _s(sn.get("kind")).casefold()) in {"enhancement", "prevention"}:
                    pt, sf = _pt(sn.get("text"))
                    _add(sn.get("text"), k if k == "prevention" else "enhancement", "session_scratch", sf=sf, pt=pt)

    if lm := getattr(_sib("significance.py"), "load_marks", None):
        for it in (lm(proj).get("items") or []):
            if isinstance(it, dict) and _s(it.get("sessionId") or it.get("session_id")) in {"", sid}:
                _add(it.get("note"), "gotcha", "significance", sf=["hooks", "workflow"], pt="user-global", meta={"kind": it.get("kind", "")})

    if qd := getattr(_sib("learning.py"), "queue_document", None):
        up = _sib("user_paths.py")
        lst = (up.workspace_state_dir(proj) / "learning") if up else (proj / ".chaos-engine-state" / "learning")
        with contextlib.suppress(Exception):
            for qi in (qd(lst).get("items") or []):
                if isinstance(qi, dict) and _s(qi.get("status"), "queued") == "queued":
                    _add(qi.get("lesson") or qi.get("proposedChange") or qi.get("title"), "enhancement", "learning_queue", tr=_s(qi.get("upstream")))
    return out


def classify_finding(finding: dict[str, Any] | str, *, project: Path | None = None) -> dict[str, Any]:
    """Deterministic 4-way classification (`distill-to-brain` | `track-as-enhancement` | `both` | `drop-duplicate`)."""
    proj = _rl()._repo_root_for_retro(project)
    item = {"text": finding} if isinstance(finding, str) else dict(finding)
    raw = _s(item.get("sanitized_text") or item.get("text"))
    try:
        bt, ut = sanitize_finding(raw, target="brain", project=proj), sanitize_finding(_s(item.get("upstream_text"), raw), target="upstream", project=proj)
    except ValueError:
        return {"disposition": "drop-duplicate", "nature": _s(item.get("nature"), "behavior"), "brain_targets": [], "issue_repo": "", "rationale": "empty or unsafe", "confidence": 1.0, "sanitized_text": "", "upstream_text": "", "fingerprint": _fp(raw)}

    nat, src = _s(item.get("nature"), "behavior"), _s(item.get("source"), "manual")
    sf, ld, pt, tr = list(item.get("surfaces") or ["workflow"]), _s(item.get("loop_depth"), "single-loop"), _s(item.get("portability_class"), "workspace-local"), _s(item.get("target_repo"))
    if (rp := _sib("retro_parser.py")) and sf == ["workflow"] and src == "manual":
        pt, sf = rp.classify_portability(bt, loop_depth=ld)
    res_ext = getattr(_sib("chaosbrain_heal.py"), "resolve_external_brain", None)
    ext = res_ext(proj) if res_ext else None
    bt_list = ["local-retro", "local-chaosbrain"] + (["external-brain"] if ext and (bool(_ECO_RE.search(bt)) or pt == "user-global") else [])
    b_targets, irepo, disp, why, conf = [], "", "distill-to-brain", "", 0.85

    if item.get("url"):
        disp, why, conf = "drop-duplicate", f"already tracked at {item['url']}", 0.95
    elif src == "retro_parser" and nat == "behavior":
        b_targets = bt_list
        if ld == "double-loop" or (set(sf) & {"hooks", "cli", "skills", "hosts", "stores", "installer", "tui"}):
            disp, irepo, why, conf = "both", (tr or _up_repo(proj)), f"durable {ld} + harness ({', '.join(sf)})", 0.9
        else:
            why, conf = f"reusable lesson ({', '.join(sf)})", 0.88
    elif nat in {"enhancement", "prevention"} or src in {"subagent_enhancement", "session_scratch", "learning_queue"}:
        irepo = tr if _REPO_RE.fullmatch(tr) else (_infer_repo(proj) if (src == "learning_queue" and not tr) else _up_repo(proj))
        if nat == "prevention" or _GOTCHA_RE.search(bt):
            disp, b_targets, why, conf = "both", bt_list, f"prevention/gotcha + issue on {irepo}", 0.88
        else:
            disp, why, conf = "track-as-enhancement", f"queued for {irepo}", 0.9
    elif nat == "gotcha" or src == "significance":
        b_targets, conf = bt_list, 0.82
        disp, irepo, why = ("both", (tr or _up_repo(proj)), f"recurring gotcha on {irepo}") if ("hooks" in sf or "repeated-failure" in _s((item.get("meta") or {}).get("kind"))) else ("distill-to-brain", "", "friction gotcha")
    else:
        b_targets, why, conf = ["local-retro", "local-chaosbrain"], "workspace lesson", 0.75

    return {**item, "disposition": disp, "nature": nat, "brain_targets": b_targets, "issue_repo": irepo, "rationale": why, "confidence": conf, "sanitized_text": bt, "upstream_text": ut, "fingerprint": item.get("fingerprint") or _fp(bt, nat)}


def _gh_run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, timeout=1.5, check=False)


def _dedupe_local(proj: Path, text: str, fp: str, toks: set[str]) -> tuple[str, str]:
    rl, heal = _rl(), _sib("chaosbrain_heal.py")
    hit = lambda s, thr=0.72: rl._jaccard(toks, rl._tokens(s)) >= thr
    for m in rl.list_memories(proj, scope="all"):
        if m.get("status") not in {"superseded", "quarantined", "abandoned"} and hit(_s(m.get("text"))):
            return "local_memory", _s(m.get("id"))
    rdir = rl._workspace_retro_dir(proj)
    for p in (rl._read_json(rdir / "pending-approvals.json", {"items": []}).get("items") or []):
        if isinstance(p, dict) and p.get("status") in {"tracked-upstream", "approved-local", "approved-user"} and (p.get("fingerprint") == fp or hit(_s(p.get("title")), 0.78)):
            return "local_pending", _s(p.get("id"))
    if rl._rule_sig(text) in set(rl._read_json(rdir / "meta-archive" / "rejected.json", {"signatures": []}).get("signatures") or []):
        return "local_rejected", "meta-archive/rejected.json"
    if (evp := proj / ".memory" / "events.jsonl").is_file():
        with contextlib.suppress(OSError):
            for idx, ln in enumerate(evp.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                with contextlib.suppress(ValueError):
                    if isinstance(ev := (json.loads(ln) if ln.strip() else None), dict) and any(hit(t) for t in [_s(ev.get("title")), *(str(x) for k in ("lessons", "gotchas", "domain_rules") for x in (ev.get(k) or []))] if t):
                        return "memory_events", f".memory/events.jsonl:{idx}"
    for wd in (proj / ".chaos-engine-user" / "wiki", proj / "docs" / "business-kb"):
        if wd.is_dir():
            for md in sorted(wd.rglob("*.md"))[:80]:
                with contextlib.suppress(OSError):
                    c = md.read_text(encoding="utf-8", errors="ignore")[:2000]
                    if hit(c, 0.75) or (text.casefold() in c.casefold() and len(text) >= 16):
                        return "wiki", md.relative_to(proj).as_posix()
    if (rp := getattr(heal, "_resolve_palace_dir", None)) and (kg := Path(rp(proj)) / "knowledge_graph.sqlite3").is_file():
        with contextlib.suppress(sqlite3.Error), sqlite3.connect(kg, timeout=2.0) as conn:
            for subj, obj in conn.execute("SELECT subject, object FROM triples WHERE valid_to IS NULL OR valid_to = '' LIMIT 200"):
                if hit(_s(obj), 0.75):
                    return "knowledge_graph", _s(subj, "kg")
    if (re_fn := getattr(heal, "resolve_external_brain", None)) and (ext := re_fn(proj)) and (lp := ext / "knowledge" / "retrospective-lessons.md").is_file():
        with contextlib.suppress(OSError):
            for lno, ln in enumerate(lp.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if ln.strip().startswith("-") and hit(ln):
                    return "external_brain", f"retrospective-lessons.md:{lno}"
    if (proj / ".git").exists():
        for ln in _git(proj, "log", "-n", "30", "--oneline").splitlines():
            sha, _, subj = ln.partition(" ")
            if hit(subj, 0.65):
                return "git_log", sha.strip()
    return "", ""


def dedupe_finding(item: dict[str, Any], *, project: Path | None = None, gh_runner=None, gh_only: bool = False) -> dict[str, Any]:
    """Deduplicate against local ChaosBrain, external brain, recent git commits, and GitHub issues."""
    rl = _rl()
    proj, text = rl._repo_root_for_retro(project), _s(item.get("sanitized_text") or item.get("text"))
    fp, toks = _s(item.get("fingerprint")) or _fp(text, _s(item.get("nature"))), rl._tokens(text)
    if not gh_only and (hit := _dedupe_local(proj, text, fp, toks))[0]:
        return {"duplicate": True, "matched_in": hit[0], "matched_ref": hit[1], "gh_dedupe": "skipped", "fingerprint": fp}
    irepo = _s(item.get("issue_repo"))
    if not irepo or (gh_runner is None and os.environ.get("CHAOS_ENGINE_OFFLINE", "").strip() == "1"):
        return {"duplicate": False, "matched_in": "", "matched_ref": "", "gh_dedupe": "offline" if irepo else "skipped", "fingerprint": fp}
    try:
        ok, out = _gh_ok((gh_runner or _gh_run)(["gh", "issue", "list", "--repo", irepo, "--state", "all", "--limit", "20", "--search", _s(item.get("upstream_text"), text)[:100], "--json", "number,title,url,body"]))
        if not ok:
            return {"duplicate": False, "matched_in": "", "matched_ref": "", "gh_dedupe": "offline", "fingerprint": fp}
        for c in (json.loads(out or "[]") or []):
            if isinstance(c, dict):
                body, title, url = _s(c.get("body")), _s(c.get("title")), _s(c.get("url"))
                m = _FP_RE.search(body)
                if (m and m.group(1).casefold() == fp.casefold()) or rl._jaccard(toks, rl._tokens(f"{title} {body}")) >= 0.65 or (text.casefold() in f"{title}\n{body}".casefold() and len(text) >= 12):
                    return {"duplicate": True, "matched_in": "github_issue", "matched_ref": url or f"#{c.get('number')}", "gh_dedupe": "checked", "fingerprint": fp}
        return {"duplicate": False, "matched_in": "", "matched_ref": "", "gh_dedupe": "checked", "fingerprint": fp}
    except Exception:
        return {"duplicate": False, "matched_in": "", "matched_ref": "", "gh_dedupe": "offline", "fingerprint": fp}


def _sync_pending(proj: Path, staged: list[dict[str, Any]], ep_id: str, now: str) -> None:
    rl = _rl()
    rdir = rl._workspace_retro_dir(proj)
    with rl._retro_lock(rdir):
        doc = rl._read_json(rdir / "pending-approvals.json", {"schema_version": 3, "items": []})
        doc["schema_version"], pitems, synced = 3, list(doc.get("items") or []), []
        by_fp = {_s(p.get("fingerprint")): p for p in pitems if isinstance(p, dict) and p.get("fingerprint")}
        by_t = {_s(p.get("title")).casefold(): p for p in pitems if isinstance(p, dict)}
        for it in staged:
            if it.get("disposition") == "drop-duplicate" or not (title := str(it.get("sanitized_text") or it.get("text") or "")[:160]):
                continue
            fp = _s(it.get("fingerprint"))
            ex_d = {"triage_id": it["id"], "disposition": it["disposition"], "brain_targets": list(it.get("brain_targets") or []), "issue_repo": _s(it.get("issue_repo")), "fingerprint": fp, "dedupe": dict(it.get("dedupe") or {}), "updated_at": now}
            if (ex := by_fp.get(fp) or by_t.get(title.casefold())) is not None:
                ex.update(ex_d)
                synced.append(ex)
                continue
            row = {"id": rl._next_id(pitems, "APR"), "origin_section": _s((it.get("meta") or {}).get("section") or it.get("source"), "triage"), "source_memory_id": None, "candidate_kind": _s(it.get("nature"), "enhancement"), "portability_class": _s(it.get("portability_class"), "workspace-local"), "loop_depth": _s(it.get("loop_depth"), "single-loop"), "title": title, "sanitized_text": _s(it.get("sanitized_text")), "upstream_text": _s(it.get("upstream_text")), "rationale": _s(it.get("rationale"))[:200], "target_surface": ", ".join(it.get("surfaces") or ["workflow"]), "proof_anchor": ep_id or _s(it.get("source")), "status": "pending", "tracked_url": None, "created_at": now, **ex_d}
            pitems.append(row)
            by_fp[fp] = by_t[title.casefold()] = row
            synced.append(row)
        doc["items"] = pitems
        rl._atomic_write_json(rdir / "pending-approvals.json", doc)
    if synced:
        with contextlib.suppress(OSError):
            rl._sync_user_pending(proj, synced)


def _counts(items: list[dict[str, Any]]) -> dict[str, int]:
    pend = [r for r in items if r.get("status") in {"pending", "offline-queued"}]
    return {"total": len(items), "pending": len(pend), "distill_to_brain": sum(1 for r in pend if r.get("disposition") == "distill-to-brain"), "track_as_enhancement": sum(1 for r in pend if r.get("disposition") == "track-as-enhancement"), "both": sum(1 for r in pend if r.get("disposition") == "both"), "drop_duplicate": sum(1 for r in items if r.get("disposition") == "drop-duplicate")}


def stage_triage_batch(project: Path | None, findings: list[dict[str, Any]], *, session_id: str = "", episode_id: str = "", gh_runner=None) -> dict[str, Any]:
    """Classify, dedupe, and stage findings into `pending-triage.json` + v3 `pending-approvals.json`."""
    rl = _rl()
    proj, now = rl._repo_root_for_retro(project), _now()
    tpath = rl._workspace_retro_dir(proj) / "pending-triage.json"
    edoc = rl._read_json(tpath, {"schema_version": 1, "items": []})
    items = [r for r in (edoc.get("items") or []) if isinstance(r, dict)]
    by_fp, seq, staged, gh_st = {_s(r.get("fingerprint")): r for r in items if r.get("fingerprint")}, list(items), [], set()
    for raw in findings:
        clf = classify_finding(raw, project=proj)
        if not clf.get("sanitized_text"):
            continue
        fp, prev = str(clf["fingerprint"]), by_fp.get(str(clf["fingerprint"]))
        if prev and prev.get("status") in {"applied", "dropped"}:
            continue
        dd = dedupe_finding(clf, project=proj, gh_runner=gh_runner)
        gh_st.add(_s(dd.get("gh_dedupe"), "skipped"))
        clf["dedupe"] = dd
        if dd.get("duplicate"):
            clf["recommended_disposition"], clf["disposition"], clf["rationale"] = clf["disposition"], "drop-duplicate", f"duplicate ({dd['matched_in']}: {dd['matched_ref']})"
        tid = _s(prev.get("id")) if (prev and prev.get("status") in {"pending", "deferred", "offline-queued"}) else rl._next_id(seq, "TRI")
        st = "dropped" if clf["disposition"] == "drop-duplicate" else (_s(prev.get("status")) if (prev and prev.get("status") in {"deferred", "offline-queued"}) else "pending")
        keep = {k: prev[k] for k in ("defer_sessions", "enhancement_url", "tracked_url", "brain_committed") if prev and k in prev}
        row = {"id": tid, "session_id": _s(session_id), "episode_id": _s(episode_id), "status": st, "created_at": (prev or {}).get("created_at") or now, "updated_at": now, **keep, **clf}
        if prev and prev.get("id") == tid:
            items[items.index(prev)] = row
        else:
            items.append(row)
            seq.append(row)
        by_fp[fp] = row
        staged.append(row)
    pitems = items[-200:]
    counts = _counts(pitems)
    gs = "offline" if "offline" in gh_st else ("checked" if "checked" in gh_st else "skipped")
    doc = {"schema_version": 1, "session_id": _s(session_id or edoc.get("session_id")), "episode_id": _s(episode_id or edoc.get("episode_id")), "updated_at": now, "gh_dedupe": gs, "counts": counts, "items": pitems}
    rl._atomic_write_json(tpath, doc)
    _sync_pending(proj, staged, _s(episode_id), now)
    return {"state": "offline" if gs == "offline" else ("empty" if counts["pending"] == 0 else "default"), "path": str(tpath), **doc}


def load_triage_batch(project: Path | None) -> dict[str, Any]:
    rl = _rl()
    tpath = rl._workspace_retro_dir(project) / "pending-triage.json"
    doc = rl._read_json(tpath, {"schema_version": 1, "session_id": "", "episode_id": "", "items": [], "counts": {}})
    items = [r for r in (doc.get("items") or []) if isinstance(r, dict)]
    counts = _counts(items)
    doc.update({"items": items, "counts": counts, "path": str(tpath), "state": "empty" if not counts["pending"] else ("offline" if doc.get("gh_dedupe") == "offline" else "default")})
    return doc


def has_staged_triage_for_session(project: Path | None, session_id: str) -> bool:
    sid = _s(session_id)
    return bool(sid) and any(_s(r.get("session_id")) == sid and r.get("status") in {"pending", "offline-queued"} for r in (load_triage_batch(project).get("items") or []))


def _issue_body(project: Path, item: dict[str, Any]) -> str:
    te, fp = _sib("ticket_evidence.py"), _s(item.get("fingerprint"))
    text = _s(item.get("upstream_text") or item.get("sanitized_text") or item.get("text"))
    tip, pack = _git(project, "rev-parse", "--short=7", "HEAD").strip() or "0000000", ""
    if ev_pack := getattr(te, "evidence_pack", None):
        fields = {"Date": datetime.now(UTC).strftime("%Y-%m-%d"), "Tip SHA": tip, "PR/issue URLs": f"https://github.com/{item.get('issue_repo') or _up_repo(project)}", "CI run/job URLs": "unrecorded", "Representative log excerpt": text[:160] or "unrecorded", "Checkpoint": _s(item.get("episode_id") or item.get("session_id"), "retro-triage")}
        try:
            pack = ev_pack(fields)
        except ValueError:
            pack = ev_pack({}, waiver=True)
    return f"## Summary\n\n{text}\n\n**Nature:** `{item.get('nature', 'enhancement')}` · **Surfaces:** `{', '.join(item.get('surfaces') or ['workflow'])}`\n\n{pack}\n<!-- ce-retro-fp:{fp} -->\n"


def _apply_override(it: dict[str, Any], rd: str, proj: Path) -> bool:
    if rd.startswith("repo:"):
        rv = rd.split(":", 1)[1].strip()
        if not _REPO_RE.fullmatch(rv):
            raise ValueError(f"invalid repo override: {rd}")
        it["issue_repo"], it["disposition"] = rv, "track-as-enhancement"
        return True
    if (mp := _DEST.get(rd.casefold())) is None:
        raise ValueError(f"unsupported override destination: {rd}")
    if mp == "drop-duplicate":
        it["disposition"] = "drop-duplicate"
        return False
    it["disposition"] = mp
    if rd.casefold() == "external-brain":
        it["brain_targets"] = ["local-retro", "local-chaosbrain", "external-brain"]
    elif mp in {"distill-to-brain", "both"} and not it.get("brain_targets"):
        it["brain_targets"] = ["local-retro", "local-chaosbrain"]
    if mp in {"track-as-enhancement", "both"} and not it.get("issue_repo"):
        it["issue_repo"] = _up_repo(proj)
    return True


def _exec_gh(proj: Path, it: dict[str, Any], gh_runner, offline: bool) -> str:
    rt, ut = str(it["issue_repo"]), _s(it.get("upstream_text") or it.get("sanitized_text") or it.get("text"))[:120]
    body = _issue_body(proj, it)
    prefill = f"https://github.com/{rt}/issues/new?{urllib.parse.urlencode({'title': ut, 'body': body[:1600]})}"
    if offline or os.environ.get("CHAOS_ENGINE_OFFLINE", "").strip() == "1":
        it["enhancement_url"], it["status"] = prefill, "offline-queued"
        return ""
    rechk = dedupe_finding(it, project=proj, gh_runner=gh_runner)
    if rechk.get("duplicate") and rechk.get("matched_in") == "github_issue":
        it["tracked_url"], it["status"] = _s(rechk.get("matched_ref")), "applied"
        return ""
    url = ""
    with contextlib.suppress(Exception):
        ok, out = _gh_ok((gh_runner or _gh_run)(["gh", "issue", "create", "--repo", rt, "--title", ut, "--body", body]))
        if ok:
            lns = [l.strip() for l in out.splitlines() if l.strip()]
            if lns and lns[-1].startswith("https://"):
                url = lns[-1]
    if url:
        it["tracked_url"], it["status"] = url, "applied"
        return url
    it["enhancement_url"], it["status"] = prefill, "offline-queued"
    return ""


def apply_triage_decisions(
    project: Path | None, *, approve_all: bool = False, approve_ids: list[str] | None = None,
    overrides: dict[str, str] | None = None, drop_ids: list[str] | None = None, defer_ids: list[str] | None = None,
    defer_sessions: int = 3, gh_runner=None, offline: bool = False,
) -> dict[str, Any]:
    """Execute ONLY owner-confirmed triage decisions (brain distillation + GH enhancement tracking)."""
    rl, heal = _rl(), _sib("chaosbrain_heal.py")
    proj, now = rl._repo_root_for_retro(project), _now()
    rdir = rl._workspace_retro_dir(proj)
    tpath = rdir / "pending-triage.json"
    doc = rl._read_json(tpath, {"schema_version": 1, "items": []})
    items = [r for r in (doc.get("items") or []) if isinstance(r, dict)]
    pitems = [p for p in (rl._read_json(rdir / "pending-approvals.json", {"items": []}).get("items") or []) if isinstance(p, dict)]

    app_s, drp_s, def_s = ({x.strip() for x in (s or []) if x.strip()} for s in (approve_ids, drop_ids, defer_ids))
    ov_m = {k.strip(): v.strip() for k, v in (overrides or {}).items() if k.strip() and v.strip()}
    known = {_s(r.get("id")) for r in items}
    for p in pitems:
        pid, tid = _s(p.get("id")), _s(p.get("triage_id"))
        if pid and pid in (app_s | set(ov_m)) and pid not in known and tid not in known:
            items.append({"id": tid or pid, "status": "pending", **classify_finding({"text": _s(p.get("sanitized_text") or p.get("title")), "nature": _s(p.get("candidate_kind"), "enhancement"), "portability_class": _s(p.get("portability_class"), "upstream-harness"), "loop_depth": _s(p.get("loop_depth"), "single-loop"), "surfaces": [s.strip() for s in _s(p.get("target_surface"), "workflow").split(",") if s.strip()], "target_repo": _s(p.get("issue_repo"))}, project=proj)})
    if not items:
        return {"state": "empty", "applied": [], "dropped": [], "deferred": [], "offline_queued": [], "brain_commits": 0, "issues_created": []}

    applied, dropped, deferred, offline_q, created, rules, ext_res = [], [], [], [], [], [], []
    def _pend(pid: str, act: str, **kw: Any) -> None:
        if pid:
            with contextlib.suppress(KeyError):
                rl.update_pending_status(proj, pid, act, **kw)

    for it in items:
        tid, fp = _s(it.get("id")), _s(it.get("fingerprint"))
        pr = next((p for p in pitems if p.get("triage_id") == tid or p.get("id") == tid or (fp and p.get("fingerprint") == fp)), None)
        pid = _s(pr.get("id")) if pr else ""
        keys = {k for k in (tid, pid) if k}
        if it.get("status") not in {"pending", "deferred", "offline-queued"} and not (keys & (app_s | set(ov_m) | drp_s | def_s)):
            continue
        if keys & drp_s:
            it.update({"status": "dropped", "disposition": "drop-duplicate", "updated_at": now})
            dropped.append(it)
            _pend(pid, "reject", reason="dropped in retro triage")
            continue
        if keys & def_s:
            it.update({"status": "deferred", "defer_sessions": max(1, int(defer_sessions)), "updated_at": now})
            deferred.append(it)
            _pend(pid, "defer", sessions=defer_sessions)
            continue

        ov_k = next((k for k in keys if k in ov_m), None)
        if (not approve_all and not (keys & app_s) and ov_k is None) or (approve_all and it.get("disposition") == "drop-duplicate" and ov_k is None and not (keys & app_s)):
            continue
        if (ov_k is not None and not _apply_override(it, ov_m[ov_k], proj)) or str(it.get("disposition") or "distill-to-brain") == "drop-duplicate":
            it.update({"status": "dropped", "updated_at": now})
            dropped.append(it)
            _pend(pid, "reject", reason="dropped in retro triage")
            continue

        disp = str(it.get("disposition") or "distill-to-brain")
        if disp in {"distill-to-brain", "both"} and not it.get("brain_committed"):
            pol = _s(it.get("polarity") or ("STOP" if it.get("nature") == "prevention" else "KEEP")).upper()
            rules.append({"polarity": pol if pol in {"KEEP", "STOP", "START"} else "KEEP", "canonical_text": _s(it.get("sanitized_text") or it.get("text")), "loop_depth": _s(it.get("loop_depth"), "single-loop"), "portability_class": _s(it.get("portability_class"), "workspace-local"), "surfaces": list(it.get("surfaces") or ["workflow"]), "nature": _s(it.get("nature"), "behavior")})
            if "external-brain" in (it.get("brain_targets") or []) and (we := getattr(heal, "write_external_brain_lesson", None)):
                ext_res.append(we(proj, it, confirmed=True))
            it["brain_committed"] = True

        if disp in {"track-as-enhancement", "both"} and it.get("issue_repo"):
            if url := _exec_gh(proj, it, gh_runner, offline):
                created.append(url)
            if it.get("status") == "offline-queued":
                offline_q.append(it)
        else:
            it["status"] = "applied"
        it["updated_at"] = now
        if it["status"] == "applied":
            applied.append(it)
            tu = it.get("tracked_url")
            _pend(pid, "approve", target="upstream" if tu else ("user" if it.get("portability_class") == "user-global" else "local"), track_url=tu)

    bcommits = 0
    if rules:
        ep, sid = _s(doc.get("episode_id")), _s(doc.get("session_id"))
        bcommits = len(rl.commit_confirmed_memories(proj, rules, episode_id=ep, session_id=sid).get("memories") or [])
        if wb := getattr(heal, "chaosbrain_writeback", None):
            summary = {"episode_id": ep or "retro-confirmed", "session_id": sid, "title": str(rules[0]["canonical_text"])[:100], "lessons": [f"[{r['polarity']}] {r['canonical_text']}" for r in rules if r["nature"] != "gotcha"], "gotchas": [r["canonical_text"] for r in rules if r["nature"] == "gotcha"], "domain_rules": [r["canonical_text"] for r in rules if r["nature"] == "domain_rule"]}
            with contextlib.suppress(Exception): wb(proj, summary, confirmed=True)

    doc["updated_at"], doc["items"] = now, items
    rl._atomic_write_json(tpath, doc)
    return {"state": "offline" if offline_q else "default", "path": str(tpath), "applied": applied, "dropped": dropped, "deferred": deferred, "offline_queued": offline_q, "brain_commits": bcommits, "external_brain": ext_res, "issues_created": created}
