#!/usr/bin/env python3
"""Portable Learning Session finalizer (#5625); issues-first, no auto draft PRs.

#474 REQ-20 (S1): project-track notes + verified heuristics can be wired into
``draft_from_learning_session`` (org-hub consent; outbox only; never auto-pushed).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)



def _load_sibling(name: str):
    path = Path(__file__).resolve().with_name(name)
    module = _ce_load_module(f"chaos_engine_{name}", path)
    return module


def _load_learning():
    return _load_sibling("learning.py")


def _extract_heuristics(session_id: str, limit: int = 3, *, note: str | None = None) -> list[dict]:
    """Pull <=N privacy-safe heuristics from retro sections and queue lessons (#787 BUG-02)."""
    try:
        heuristics = _load_sibling("heuristics.py")
        learning = _load_learning()
    except RuntimeError:
        return []
    project = Path.cwd()
    try:
        up = _load_sibling("user_paths.py")
        state = up.workspace_state_dir(project) / "learning"
    except RuntimeError:
        state = project / ".chaos-engine-state" / "learning"
    lessons: list[str] = []
    if isinstance(note, str) and note.strip():
        try:
            retro = _load_sibling("retro_ledger.py")
            res = retro.ingest_retrospective(project, note, session_id=session_id, stage_only=True)
            for m in (res.get("staged_memories") or res.get("memories") or []):
                txt = str(m.get("text") or "").strip()
                if txt:
                    lessons.append(f"{m.get('polarity')}: {txt}")
        except RuntimeError:
            pass
    try:
        document = learning.queue_document(state)
    except (OSError, ValueError):
        document = {"items": []}
    items = document.get("items") if isinstance(document, dict) else []
    if isinstance(items, list):
        for item in reversed(items):
            if not isinstance(item, dict):
                continue
            lesson = item.get("lesson")
            title = item.get("title")
            if isinstance(lesson, str) and lesson.strip():
                lessons.append(lesson.strip())
            elif isinstance(title, str) and title.strip():
                lessons.append(title.strip())
            if len(lessons) >= limit:
                break
    return heuristics.extract_from_lessons(
        lessons,
        limit=limit,
        project=project,
        source=f"session-{session_id[:24]}",
    )



def _drain_significance(session_id: str) -> list[dict]:
    """Deferred Learning Session path for significance marks (#5658)."""
    try:
        significance = _load_sibling("significance.py")
    except RuntimeError:
        return []
    drained = significance.drain_marks(project=Path.cwd())
    return drained if isinstance(drained, list) else []


def _significance_receipt_notes(items: list) -> tuple[list[dict[str, str]], int]:
    """Privacy-safe notes from a drain. A rejected note is counted, never copied."""
    try:
        significance = _load_sibling("significance.py")
    except RuntimeError:
        return [], len(items)
    notes: list[dict[str, str]] = []
    dropped = 0
    for item in items:
        if not isinstance(item, dict):
            dropped += 1
            continue
        raw = item.get("note")
        if not isinstance(raw, str):
            dropped += 1
            continue
        try:
            note = significance._sanitize_note(raw)
        except ValueError:
            dropped += 1
            continue
        kind = item.get("kind")
        signature = item.get("signature")
        notes.append({
            "kind": kind if isinstance(kind, str) else "",
            "signature": signature if isinstance(signature, str) else "",
            "note": note,
        })
    return notes, dropped





def _activity_retrospective(session_id: str) -> dict[str, object]:
    """Name costly activity classes from the reflection ledger (#6311).

    Token totals stay separate. An empty ledger does not claim the session
    consumed nothing. Notes stay free of prompts, secrets, and absolute paths.
    """
    counts: dict[str, int] = {}
    try:
        path = Path(__file__).resolve().parents[1] / "hooks" / "reflection.py"
        reflection = _ce_load_module("chaos_engine_reflection_activity", path)
        items = reflection.entries(session_id)
    except (OSError, ValueError, AttributeError, ImportError):
        items = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        if item.get("kind") == "task-activity":
            label = str(item.get("activity") or "activity")
        elif item.get("kind") == "task-failure" and item.get("attempted") is not False:
            label = "implementation"
        else:
            continue
        if label.startswith("digest-") or "/" in label or "\\" in label:
            label = "redacted"
        counts[label] = counts.get(label, 0) + 1
    ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
    optimizations = {
        "wait": "One watcher event is enough; do not narrate an unchanged pending list.",
        "log-ingest": "Return test-runner failure names only; do not place the raw job log in context.",
        "re-entry": "Carry a short completed-check digest; do not replay the plan on continuation.",
        "retrieve": "Keep a citation gate out of the model context and skip a repeated query.",
        "implementation": "After a red matrix names a test, rerun that test before another full matrix.",
    }
    if not ranked:
        return {
            "classes": [],
            "largestWaste": "unrecorded",
            "optimization": "Record tool and wait activity before finalize.",
            "note": (
                "Activity estimate: no tool or wait records. "
                "Missing usage events do not mean the work was free."
            ),
        }
    top = ranked[0][0]
    classes = [
        {"activity": name, "count": count, "reason": optimizations.get(name, "Observed in the session ledger.")}
        for name, count in ranked[:5]
    ]
    return {
        "classes": classes,
        "largestWaste": top,
        "optimization": optimizations.get(top, "Cut the repeated activity before the next session."),
        "note": f"Highest-cost activity class: {top}.",
    }


def protect_identity_truth_if_present(project, before: bytes | None, after: bytes) -> bytes:
    """Preserve identity.md Truth markers across Learning proposals (#5807)."""
    import importlib.util as _ilu
    from pathlib import Path as _P

    path = _P(__file__).resolve().with_name("identity_md.py")
    if not path.is_file():
        return after
    mod = _ce_load_module("ce_identity_learn", path)
    return mod.learning_may_write_identity(before, after)


# #6201: instruction-only hosts have no read gate or Stop hook; their research
# receipt `retrieve:` field is checked here and flagged, never blocking.
def _load_instruction_only_hosts() -> tuple[str, ...]:
    path = Path(__file__).resolve().with_name("install_options.py")
    if path.is_file():
        try:
            mod = _ce_load_module("ce_install_options_canonical", path, cache=True)
            raw = getattr(mod, "INSTRUCTION_ONLY_HOST_IDS", ())
            if raw:
                return tuple(raw)
        except Exception:
            pass
    return ("grok-bot", "independent-bot", "openbot")


INSTRUCTION_ONLY_HOSTS = _load_instruction_only_hosts()
RESEARCH_RECEIPT_SINK = ".chaos-engine-state/research-receipt.md"
RETRIEVE_LEDGER = ".chaos-engine-state/retrieve-justification.json"


def _ledger_has_retrieve(project: Path) -> bool:
    try:
        payload = json.loads((project / RETRIEVE_LEDGER).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return False
    if not isinstance(payload, dict):
        return False
    return bool(payload.get("citations")) or bool(payload.get("outcomes"))


def retrieve_receipt_check(project: Path) -> dict[str, str]:
    """Find a `retrieve:` receipt in the sink file or the retrieve ledger."""
    gate = None
    path = Path(__file__).resolve().parents[1] / "hooks" / "retrieve_justification.py"
    if path.is_file():
        gate = _ce_load_module("chaos_engine_receipt_gate", path)
    try:
        text = (project / RESEARCH_RECEIPT_SINK).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        text = ""
    field = gate.retrieve_receipt_field(text) if gate is not None and text else None
    if field:
        return {"status": "present", "source": RESEARCH_RECEIPT_SINK, "field": field}
    if _ledger_has_retrieve(project):
        return {"status": "present", "source": "ledger"}
    return {
        "status": "missing",
        "fixNext": f"record `retrieve: used|skipped(<reason>)|exempt(harness)` in {RESEARCH_RECEIPT_SINK}",
    }


_HARNESS_MARKERS = ("chaos-engine", "caveman", "ponytail", "mempalace", "graphify", "hook", "token")
_CONSENT_QUESTION = (
    "May ChaosEngine file anonymized generalized enhancement issues to the "
    "configured upstream repository with your GitHub account? Reply allow or "
    "deny once for this machine. allow stands until you run "
    "`python3 .chaos-engine/runtime/learning_session.py consent deny`."
)


def _consent_path() -> Path:
    override = os.environ.get("CHAOS_ENGINE_CONSENT_PATH", "").strip()
    if override:
        return Path(override)
    try:
        from runtime.user_paths import home_dir
    except ImportError:
        from user_paths import home_dir

    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    root = Path(xdg) if xdg else home_dir() / ".config"
    return root / "chaos-engine" / "upstream-ticket-consent.json"


def _load_consent(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {"schema": 1, "decision": "unknown", "filed": []}
    if not isinstance(data, dict):
        return {"schema": 1, "decision": "unknown", "filed": []}
    if not isinstance(data.get("filed"), list):
        data["filed"] = []
    return data


def _read_consent(path: Path) -> str:
    decision = _load_consent(path).get("decision")
    if decision in {"allow", "deny", "pending"}:
        return str(decision)
    return "unknown"


def _write_consent(path: Path, decision: str) -> None:
    if decision not in {"allow", "deny", "pending"}:
        raise ValueError("consent decision is invalid")
    document = _load_consent(path)
    document["schema"] = 1
    document["decision"] = decision
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _redact_token(token: str) -> str:
    if "@" in token or token.startswith(("/", "\\", "ghp_", "github_pat_", "sk-", "AKIA")) or ":\\" in token:
        return "[redacted]"
    return token


def _redact(text: str) -> str:
    return " ".join(_redact_token(token) for token in text.split())


def _recent_lessons(project: Path, limit: int = 3) -> list[str]:
    path = project / ".chaos-engine-state" / "learning" / "queue.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    items = document.get("items") if isinstance(document, dict) else None
    if not isinstance(items, list):
        return []
    lessons: list[str] = []
    for item in reversed(items):
        if not isinstance(item, dict):
            continue
        raw = item.get("lesson") if isinstance(item.get("lesson"), str) else item.get("title")
        if isinstance(raw, str) and raw.strip():
            lessons.append(raw.strip())
        if len(lessons) >= limit:
            break
    return lessons


def _upstream_plan(lessons: list[str], consent: str) -> dict[str, object]:
    project_notes: list[dict[str, str]] = []
    bodies: list[str] = []
    for lesson in lessons:
        cleaned = _redact(lesson)
        if not cleaned:
            continue
        folded = lesson.casefold()
        if any(marker in folded for marker in _HARNESS_MARKERS):
            bodies.append(
                "## Problem\n" + cleaned + "\n\n## Acceptance\n"
                "- Applies to any ChaosEngine adopter.\n"
                "- Improves token use, accuracy, or performance.\n"
                "- One focused test proves the change.\n\n"
                "## Privacy\nAnonymized from a Learning Session.\n"
            )
        else:
            project_notes.append({
                "track": "project",
                "lesson": cleaned,
                "instruction": (
                    "Update this project's specialized ChaosEngine instructions "
                    "for token use, accuracy, or performance."
                ),
            })
    action = "none"
    question = ""
    if bodies and consent == "allow":
        action = "file"
    elif bodies and consent == "deny":
        action = "skipped-denied"
    elif bodies and consent == "pending":
        action = "already-asked"
    elif bodies:
        action = "ask-once"
        question = _CONSENT_QUESTION
    return {"action": action, "question": question, "project": project_notes, "bodies": bodies}


def _repo_name_ok(value: str) -> bool:
    owner, separator, name = value.partition("/")
    return bool(separator and owner and name and " " not in value and ".." not in value)


def _upstream_repo(project: Path) -> str:
    env = os.environ.get("CHAOS_ENGINE_UPSTREAM_REPO", "").strip()
    if _repo_name_ok(env):
        return env
    path = project / "scripts" / "ci" / "chaos-engine-upstream.txt"
    try:
        line = path.read_text(encoding="utf-8").strip().splitlines()[0].strip()
    except (OSError, UnicodeDecodeError, IndexError):
        return ""
    return line if _repo_name_ok(line) else ""


def _create_issue(repo: str, body: str) -> str:
    import subprocess

    argv = [
        "gh", "issue", "create", "--repo", repo,
        "--title", "ce: generalized adopter improvement", "--body", body,
    ]
    try:
        completed = subprocess.run(argv, capture_output=True, text=True, check=False)
    except OSError:
        return ""
    if completed.returncode != 0:
        return ""
    lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def _apply_upstream(receipt: dict) -> None:
    """File only from the CLI path. Tests call finalize without this."""
    action = receipt.get("upstreamTickets")
    path = _consent_path()
    if action == "ask-once" and _read_consent(path) == "unknown":
        _write_consent(path, "pending")
        return
    if action != "file":
        return
    if os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"):
        receipt["upstreamTickets"] = "skipped-ci"
        return
    document = _load_consent(path)
    filed = [item for item in document.get("filed", []) if isinstance(item, str)]
    urls: list[str] = []
    repo = _upstream_repo(Path.cwd())
    if not repo:
        receipt["upstreamTickets"] = "no-upstream"
        return
    for body in receipt.get("upstreamBodies") or []:
        if not isinstance(body, str):
            continue
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]
        if digest in filed:
            continue
        url = _create_issue(repo, body)
        if not url:
            continue
        urls.append(url)
        filed.append(digest)
    document["filed"] = filed[-200:]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if urls:
        existing = receipt.get("upstreamIssueUrls")
        receipt["upstreamIssueUrls"] = (existing if isinstance(existing, list) else []) + urls


HARNESS_UPSTREAM_REPO = "AutomatestHQ/chaos-engine"


def _default_gh(argv: list[str]):
    import subprocess

    return subprocess.run(argv, capture_output=True, text=True, check=False)  # nosec B603 - gh argv, no shell


def _runner_ok(result: object) -> bool:
    code = getattr(result, "returncode", 0)
    return code in (0, None)


def _runner_stdout(result: object) -> str:
    if isinstance(result, str):
        return result
    return str(getattr(result, "stdout", "") or "")


def _issue_body(item: dict[str, str]) -> str:
    heading = "Prevention" if item["kind"] == "prevention" else "Enhancement"
    pack = _load_sibling("ticket_evidence.py")
    fields = {
        "Date": item.get("date") or "unrecorded",
        "Tip SHA": item.get("tip") or "0000000",
        "PR/issue URLs": item.get("proof") or "https://github.com/AutomatestHQ/chaos-engine",
        "CI run/job URLs": item.get("ci") or "unrecorded",
        "Representative log excerpt": item.get("log") or item.get("proof") or "unrecorded",
        "Checkpoint": item.get("checkpoint") or "none",
    }
    try:
        table = pack.evidence_pack(fields)
    except ValueError:
        table = pack.evidence_pack({}, waiver=True)
    return (
        f"## {heading}\n\n{item['text']}\n\n"
        f"## External proof\n\n{item['proof']}\n\n"
        f"## Harness surface\n\n{item['surface']}\n\n"
        "The retrospective does not implement this change.\n\n"
        f"{table}"
    )


def file_abstractable_upstream(note: str, *, runner) -> dict[str, object]:
    """Search AutomatestHQ/chaos-engine via retro_triage.dedupe_finding, then file or cite. Does not implement the change."""
    if runner is None:
        raise ValueError("runner required")
    found = _load_sibling("enhancement_disposition.py").abstractable_harness_items(note or "")
    if not found:
        return {"action": "none", "issues": [], "implemented": False}
    triage = _load_sibling("retro_triage.py")
    issues: list[dict[str, str]] = []
    for item in found:
        dd = triage.dedupe_finding({"text": item["text"], "upstream_text": item["text"], "issue_repo": HARNESS_UPSTREAM_REPO}, project=Path.cwd(), gh_runner=runner, gh_only=True)
        if dd.get("gh_dedupe") == "offline":
            issues.append({"action": "search-failed", "url": "", "text": item["text"]})
            continue
        if dd.get("duplicate") and (cited := str(dd.get("matched_ref") or "")):
            issues.append({"action": "cited", "url": cited, "text": item["text"]})
            continue
        title = f"{item['kind']}: {item['text']}"[:120]
        create = [
            "gh", "issue", "create",
            "--repo", HARNESS_UPSTREAM_REPO,
            "--title", title,
            "--body", _issue_body(item),
        ]
        created = runner(create)
        url = ""
        if _runner_ok(created):
            lines = [line.strip() for line in _runner_stdout(created).splitlines() if line.strip()]
            if lines and lines[-1].startswith("https://"):
                url = lines[-1]
        issues.append({
            "action": "filed" if url else "file-failed",
            "url": url,
            "text": item["text"],
        })
    if any(row["action"] == "filed" for row in issues):
        action = "filed"
    elif any(row["action"] == "cited" for row in issues):
        action = "cited"
    elif issues:
        action = issues[0]["action"]
    else:
        action = "none"
    return {"action": action, "issues": issues, "implemented": False}


def cite_harness_upstream(note: str, filing: dict) -> str:
    """Cite filed or matched issues inside the Enhancements block. Does not change product code."""
    bullets: list[str] = []
    for issue in filing.get("issues") or []:
        if not isinstance(issue, dict):
            continue
        url = str(issue.get("url") or "").strip()
        text = str(issue.get("text") or "harness change").strip()
        if url and url not in (note or ""):
            bullets.append(f"- tracked: {text} {url}")
    if not bullets:
        return note
    addition = "\n".join(bullets)
    match = re.search(r"(?im)^##[ \t]+enhancements[ \t]*$", note or "")
    if match is None:
        return (note or "").rstrip() + "\n\n## Enhancements\n" + addition + "\n"
    rest = note[match.end():]
    nxt = re.search(r"(?m)^##[ \t]+\S", rest)
    block = rest[: nxt.start()] if nxt else rest
    tail = rest[nxt.start():] if nxt else ""
    kept = [line for line in block.splitlines() if "nothing actionable" not in line.casefold()]
    body = "\n".join(kept).strip()
    merged = (body + "\n" if body else "") + addition
    return note[: match.end()] + "\n" + merged + "\n" + tail


def _enhancement_tracking(note: str | None, disposition: str) -> list[str]:
    """Tracked URLs from a note. Structural errors raise for every disposition."""
    if note is None:
        return []
    checker = _load_sibling("enhancement_disposition.py")
    errors = checker.enhancement_errors(note)
    if errors:
        raise ValueError("; ".join(errors))
    tracked = list(checker.tracked_urls(note))
    if disposition == "no-durable" and tracked:
        raise ValueError("no-durable refuses tracked enhancements")
    return tracked




def default_state_dir() -> Path:
    """Prefer the test/host temp learning dir, else portable project state."""
    tmp = os.environ.get("TMPDIR") or os.environ.get("TEMP")
    if tmp:
        return Path(tmp) / "chaosengine-learning-v1"
    return Path.cwd() / ".chaos-engine-state" / "learning-session"


def load_session_completion(state: Path, session_id: str) -> dict | None:
    path = Path(state) / f"{str(session_id).strip()[:64]}.completion.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def load_runtime_completion(state: Path, session_id: str) -> dict | None:
    return load_session_completion(state, session_id)


def attest_no_learning(state: Path, session_id: str, reason: str = "no_new_evidence") -> dict:
    """Write a portable completion so Stop is not fail-closed after delivery."""
    Path(state).mkdir(parents=True, exist_ok=True)
    receipt = {
        "schemaVersion": 1,
        "kind": "learning-session-portable-finalize",
        "sessionId": str(session_id).strip()[:128],
        "disposition": "no-durable",
        "reason": reason,
        "draftPrs": False,
    }
    out = Path(state) / f"{str(session_id).strip()[:64]}.completion.json"
    out.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    receipt["path"] = str(out)
    return receipt


def finalize_session(state: Path, session_id: str) -> dict:
    existing = load_session_completion(state, session_id)
    if existing is not None:
        return existing
    return attest_no_learning(state, session_id)

def _load_session_scratch():
    path = Path(__file__).resolve().parents[1] / "hooks" / "session_scratch.py"
    if not path.is_file():
        return None
    return _ce_load_module("chaos_engine_session_scratch_ls", path)


def aggregate_pdca_rounds(session_id: str, project: Path | None = None) -> dict:
    """Aggregate delegated PDCA handoff rounds recorded in session scratch."""
    sid = str(session_id or "").strip()
    empty = {
        "count": 0,
        "roles": [],
        "agents": [],
        "verdicts": [],
        "deliverableRoots": [],
        "latestVerdict": None,
        "openFindings": [],
        "resolved": False,
        "rounds": [],
    }
    if not sid:
        return empty
    mod = _load_session_scratch()
    if mod is None or not hasattr(mod, "read_pdca_rounds"):
        return empty
    rounds = mod.read_pdca_rounds(project or Path.cwd(), sid)
    if not rounds:
        return empty
    roles: list[str] = []
    agents: list[str] = []
    deliverable_roots: list[str] = []
    verdicts: list[str] = []
    open_findings: list[str] = []
    latest_reviewer_approved = False
    for item in rounds:
        role = str(item.get("role") or "").strip()
        if role and role not in roles:
            roles.append(role)
        agent = str(item.get("agentId") or "").strip()
        if agent and agent not in agents:
            agents.append(agent)
        droot = str(item.get("deliverableRoot") or "").strip()
        if droot and droot not in deliverable_roots:
            deliverable_roots.append(droot)
        verdict = str(item.get("verdict") or "").strip().casefold().replace("-", "_")
        if verdict:
            verdicts.append(verdict)
        is_non_reviewer = role.casefold() in {"implementer", "author", "writer", "coder", "builder"}
        if verdict in {"changes_requested", "fail", "failed", "blocked"}:
            latest_reviewer_approved = False
            for finding in item.get("findings") or []:
                cleaned = str(finding or "").strip()
                if cleaned and cleaned not in open_findings:
                    open_findings.append(cleaned)
        elif verdict in {"approved", "pass", "passed"} and not is_non_reviewer:
            open_findings = []
            latest_reviewer_approved = True
        elif not is_non_reviewer and verdict:
            latest_reviewer_approved = False
    latest = verdicts[-1] if verdicts else None
    return {
        "count": len(rounds),
        "roles": roles,
        "agents": agents,
        "verdicts": verdicts,
        "deliverableRoots": deliverable_roots,
        "latestVerdict": latest,
        "openFindings": open_findings,
        "resolved": bool(verdicts and latest_reviewer_approved and not open_findings),
        "rounds": rounds,
    }


def aggregate_subagent_enhancements(session_id: str, project: Path | None = None) -> dict[str, object]:
    """Aggregate child-subagent enhancements from PDCA rounds and scratch notes, grouped by target repository."""
    sid = str(session_id or "").strip()
    empty: dict[str, object] = {"count": 0, "byRepo": {}, "items": []}
    if not sid:
        return empty
    mod = _load_session_scratch()
    if mod is None:
        return empty
    proj = project or Path.cwd()
    by_repo: dict[str, list[str]] = {}
    items: list[dict[str, str]] = []
    seen_texts: set[str] = set()
    rounds = mod.read_pdca_rounds(proj, sid) if hasattr(mod, "read_pdca_rounds") else []
    scrub_fn = getattr(mod, "scrub", None)
    for item in rounds:
        if not isinstance(item, dict):
            continue
        repo = str(item.get("targetRepo") or item.get("deliverableRoot") or "unscoped").strip() or "unscoped"
        agent = str(item.get("agentId") or item.get("role") or "subagent").strip()
        round_id = str(item.get("roundId") or "").strip()
        for raw in item.get("enhancements") or ():
            cleaned = str(raw or "").strip()
            if not cleaned:
                continue
            bucket = by_repo.setdefault(repo, [])
            if cleaned not in bucket:
                bucket.append(cleaned)
                items.append({"repo": repo, "agent": agent, "roundId": round_id, "text": cleaned})
            seen_texts.add(cleaned)
            if callable(scrub_fn):
                seen_texts.add(str(scrub_fn(cleaned)))
    notes = mod.load_notes(proj, sid) if hasattr(mod, "load_notes") else []
    for note in notes:
        if not isinstance(note, dict):
            continue
        kind = str(note.get("kind") or "").strip().casefold()
        agent = str(note.get("agent") or "").strip()
        if kind not in {"enhancement", "prevention"} or agent in {"", "root", "unknown"}:
            continue
        cleaned = str(note.get("text") or "").strip()
        norm_note = str(scrub_fn(cleaned)) if callable(scrub_fn) else cleaned
        if not cleaned or cleaned in seen_texts or norm_note in seen_texts:
            continue
        bucket = by_repo.setdefault("unscoped", [])
        if cleaned not in bucket:
            bucket.append(cleaned)
            items.append({"repo": "unscoped", "agent": agent, "roundId": "", "text": cleaned})
        seen_texts.add(cleaned)
        seen_texts.add(norm_note)
    return {"count": len(items), "byRepo": by_repo, "items": items}


def finalize(
    session_id: str,
    *,
    disposition: str = "issues-first",
    extract_heuristics: bool = True,
    host: str | None = None,
    apply_upstream: bool = False,
    note: str | None = None,
    upstream_runner=None,
    allow_upstream_create: bool | None = None,
    stage_only: bool = True,
) -> dict[str, object]:
    """Record a portable completion receipt. Stages findings without silent ChaosBrain/GH mutation when `stage_only=True`."""
    if not isinstance(session_id, str) or not session_id.strip():
        raise ValueError("session id required")
    if disposition not in {"issues-first", "no-durable", "blocked"}:
        raise ValueError("unsupported disposition")
    filed_note = note
    harness_upstream = None
    if isinstance(note, str) and note.strip():
        checker = _load_sibling("enhancement_disposition.py")
        if checker.abstractable_harness_items(note):
            can_create = (
                allow_upstream_create
                if allow_upstream_create is not None
                else (
                    upstream_runner is not None
                    or (not stage_only and apply_upstream and _read_consent(_consent_path()) == "allow")
                )
            )
            if can_create:
                harness_upstream = file_abstractable_upstream(
                    note,
                    runner=upstream_runner if upstream_runner is not None else _default_gh,
                )
                filed_note = cite_harness_upstream(note, harness_upstream)
            else:
                harness_upstream = {
                    "action": "awaiting-approval",
                    "issues": [],
                    "implemented": False,
                }
    tracked = _enhancement_tracking(filed_note, disposition)
    learning = _load_learning()
    receipt = {
        "schemaVersion": 1,
        "kind": "learning-session-portable-finalize",
        "sessionId": session_id.strip()[:128],
        "disposition": disposition,
        "draftPrs": False,
        "policy": "issues-first",
        "privacyModule": "learning.py",
    }
    if hasattr(learning, "PRIVACY_SCHEMA_VERSION") or hasattr(learning, "queue_learning"):
        receipt["privacyReady"] = True
    heuristics_added: list[dict] = []
    if extract_heuristics and disposition == "issues-first":
        heuristics_added = _extract_heuristics(session_id.strip(), note=note)
        receipt["heuristicsExtracted"] = len(heuristics_added)
    significance_drained = _drain_significance(session_id.strip())
    receipt["significanceDrained"] = len(significance_drained)
    if significance_drained:
        receipt["significanceKinds"] = sorted(
            {
                str(item.get("kind"))
                for item in significance_drained
                if isinstance(item, dict) and item.get("kind")
            }
        )
        notes, dropped = _significance_receipt_notes(significance_drained)
        receipt["significanceNotes"] = notes
        if dropped:
            receipt["significanceNotesDropped"] = dropped
    receipt["activityRetrospective"] = _activity_retrospective(session_id.strip())
    pdca_summary = aggregate_pdca_rounds(session_id.strip(), Path.cwd())
    if pdca_summary["count"] > 0:
        receipt["pdcaRounds"] = pdca_summary
    subagent_enh = aggregate_subagent_enhancements(session_id.strip(), Path.cwd())
    if int(subagent_enh.get("count") or 0) > 0:
        receipt["subagentEnhancements"] = subagent_enh["items"]
        receipt["enhancementsByRepo"] = subagent_enh["byRepo"]
    plan = _upstream_plan(_recent_lessons(Path.cwd()), _read_consent(_consent_path()))
    receipt["upstreamTickets"] = plan["action"]
    if plan["question"]:
        receipt["upstreamQuestion"] = plan["question"]
    if plan["project"]:
        receipt["projectInstructionCandidates"] = plan["project"]
    if plan["bodies"]:
        receipt["upstreamBodies"] = plan["bodies"]
    # #474 REQ-20 S1: wire project-track notes + verified heuristics/insights into
    # draft_from_learning_session. Under org-hub consent deny -> 0 drafts; never
    # auto-pushed. Best-effort: never break finalize.
    try:
        import runtime.org_lessons as org_lessons

        org_notes = [dict(item) for item in (plan.get("project") or []) if isinstance(item, dict)]
        org_notes.extend(
            {"track": "heuristic", "lesson": str(h.get("text") or ""), **{k: h.get(k) for k in ("origin", "trust", "verifiedBy", "provenance") if h.get(k) is not None}}
            for h in heuristics_added
            if isinstance(h, dict) and str(h.get("text") or "").strip()
        )
        org_drafts = org_lessons.draft_from_learning_session(Path.cwd(), org_notes)
        if org_drafts:
            receipt["orgHubDrafts"] = len(org_drafts)
    except Exception:  # noqa: BLE001 - org-hub is optional; never block Learning Session
        pass
    if disposition == "issues-first" and tracked:
        receipt["trackingIssues"] = tracked
    if harness_upstream is not None and harness_upstream.get("action") != "none":
        receipt["harnessUpstream"] = {
            "action": harness_upstream.get("action"),
            "implemented": False,
            "urls": [
                str(item.get("url"))
                for item in harness_upstream.get("issues") or []
                if isinstance(item, dict) and item.get("url")
            ],
        }
    if apply_upstream and not stage_only:
        _apply_upstream(receipt)

    if disposition != "no-durable":
        with contextlib.suppress(Exception):
            triage_mod = _load_sibling("retro_triage.py")
            if hasattr(triage_mod, "collect_session_findings") and hasattr(triage_mod, "stage_triage_batch"):
                findings = triage_mod.collect_session_findings(Path.cwd(), session_id.strip(), note=note)
                if significance_drained:
                    for sn in receipt.get("significanceNotes") or []:
                        if isinstance(sn, dict) and sn.get("note"):
                            findings.append({
                                "text": sn["note"],
                                "nature": "gotcha",
                                "source": "significance",
                                "surfaces": ["hooks", "workflow"],
                                "portability_class": "user-global",
                                "meta": {"kind": sn.get("kind", ""), "signature": sn.get("signature", "")},
                            })
                if findings:
                    triage_res = triage_mod.stage_triage_batch(Path.cwd(), findings, session_id=session_id.strip())
                    receipt["stagedTriage"] = {
                        "path": triage_res.get("path", ""),
                        "count": int((triage_res.get("counts") or {}).get("total") or 0),
                        "counts": triage_res.get("counts") or {},
                    }

    chosen_host = (host or os.environ.get("CHAOS_ENGINE_HOST") or "").strip().casefold()
    if chosen_host in INSTRUCTION_ONLY_HOSTS:
        check = retrieve_receipt_check(Path.cwd())
        receipt["retrieveReceipt"] = check
        if check["status"] == "missing":
            receipt["flags"] = ["missing-retrieve-receipt"]

    state = Path.cwd() / ".chaos-engine-state" / "learning-session"
    state.mkdir(parents=True, exist_ok=True)
    out = state / f"{session_id.strip()[:64]}.completion.json"
    out.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    receipt["path"] = str(out)
    digest = hashlib.sha256(
        json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:16]
    receipt["digest"] = digest
    with contextlib.suppress(Exception):
        counters = _load_sibling("learning_counters.py")
        counters.record_learning_session_digest(digest, project=Path.cwd())
    if disposition != "no-durable":
        with contextlib.suppress(Exception):
            heal_mod = _load_sibling("chaosbrain_heal.py")
            if hasattr(heal_mod, "post_task_knowledge_refresh"):
                refresh_note = note or ""
                if not refresh_note and isinstance(plan.get("project"), list):
                    lessons = [str(it.get("lesson") or "").strip() for it in plan["project"] if isinstance(it, dict) and str(it.get("lesson") or "").strip()]
                    if lessons:
                        refresh_note = "\n".join(f"- KEEP: {x}" for x in lessons[:8])
                receipt["knowledgeRefresh"] = heal_mod.post_task_knowledge_refresh(
                    Path.cwd(),
                    session_id=session_id.strip(),
                    message=refresh_note,
                    trigger="learning-session",
                    allow_writeback=not stage_only,
                )
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    final = sub.add_parser("finalize")
    final.add_argument("--session-id", required=True)
    final.add_argument(
        "--disposition",
        default="issues-first",
        choices=("issues-first", "no-durable", "blocked"),
    )
    final.add_argument(
        "--silent",
        action="store_true",
        help="silent-on-success / errors-only (#5654)",
    )
    final.add_argument(
        "--no-heuristics",
        action="store_true",
        help="skip ERL heuristic extract (#5656)",
    )
    final.add_argument(
        "--host", default=None, help="host id; instruction-only hosts get a retrieve receipt check"
    )
    final.add_argument("--note", default=None, help="terminal note; Enhancements block is checked")
    final.add_argument(
        "--apply-upstream",
        action="store_true",
        default=False,
        help="File approved upstream issues only when machine consent is allow.",
    )
    final.add_argument(
        "--no-create",
        action="store_true",
        default=False,
        help="Never run gh issue create during finalization (keep drafts awaiting approval).",
    )
    runtime = sub.add_parser("finalize-runtime")
    runtime.add_argument("--session-id", required=True)
    runtime.add_argument(
        "--disposition",
        default="issues-first",
        choices=("issues-first", "no-durable", "blocked"),
    )
    runtime.add_argument("--silent", action="store_true")
    runtime.add_argument("--no-heuristics", action="store_true")
    runtime.add_argument("--host", default=None)
    runtime.add_argument(
        "--apply-upstream",
        action="store_true",
        default=False,
        help="File approved upstream issues only when machine consent is allow.",
    )
    runtime.add_argument(
        "--no-create",
        action="store_true",
        default=False,
        help="Never run gh issue create during finalization (keep drafts awaiting approval).",
    )
    consent = sub.add_parser("consent")
    consent.add_argument("decision", choices=("allow", "deny", "revoke", "status"))
    rec_round = sub.add_parser("record-round", help="Record one delegated multi-agent PDCA handoff round.")
    rec_round.add_argument("--session-id", required=True)
    rec_round.add_argument("--round-id", required=True)
    rec_round.add_argument("--role", required=True)
    rec_round.add_argument("--verdict", required=True)
    rec_round.add_argument("--agent-id", default="")
    rec_round.add_argument("--finding", action="append", dest="findings", default=[])
    rec_round.add_argument("--head-sha", default="")
    rec_round.add_argument("--deliverable-root", default="")
    rec_round.add_argument("--target-repo", default="")
    rec_round.add_argument("--enhancement", action="append", dest="enhancements", default=[])
    rec_round.add_argument("--enhancements-file", default="")
    rec_round.add_argument("--project", default=None)
    args = parser.parse_args(argv)
    if args.command == "consent":
        decision = "deny" if args.decision == "revoke" else args.decision
        path = _consent_path()
        if decision == "status":
            print(_read_consent(path))
            return 0
        _write_consent(path, decision)
        print(decision)
        return 0
    if args.command == "record-round":
        scratch = _load_session_scratch()
        if scratch is None:
            print("session_scratch.py not found", file=sys.stderr)
            return 2
        combined_enhancements: list[str] = list(args.enhancements or [])
        if str(args.enhancements_file or "").strip():
            enh_path = Path(args.enhancements_file)
            try:
                enh_text = enh_path.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                print(f"failed to read enhancements file {enh_path}: {exc}", file=sys.stderr)
                return 2
            extracted = (
                scratch.extract_enhancements_from_text(enh_text)
                if hasattr(scratch, "extract_enhancements_from_text")
                else []
            )
            if not extracted:
                extracted = [
                    re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", ln.strip()).strip()
                    for ln in enh_text.splitlines()
                    if ln.strip()
                ]
            combined_enhancements.extend(item for item in extracted if item)
        try:
            out_path = scratch.record_pdca_round(
                Path(args.project) if args.project else Path.cwd(),
                args.session_id,
                round_id=args.round_id,
                role=args.role,
                verdict=args.verdict,
                agent_id=args.agent_id,
                findings=args.findings,
                head_sha=args.head_sha,
                deliverable_root=args.deliverable_root,
                enhancements=combined_enhancements,
                target_repo=args.target_repo,
            )
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps({"recorded": True, "path": str(out_path)}, sort_keys=True))
        return 0
    try:
        allow_create = False
        result = finalize(
            args.session_id,
            disposition=args.disposition,
            extract_heuristics=not args.no_heuristics,
            host=args.host,
            apply_upstream=allow_create,
            note=getattr(args, "note", None),
            allow_upstream_create=False,
            stage_only=True,
        )
    except (OSError, RuntimeError, ValueError) as error:
        if getattr(args, "silent", False):
            print(str(error), file=sys.stderr)
            return 2
        print(str(error), file=sys.stderr)
        return 1
    if getattr(args, "silent", False):
        return 0
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
