#!/usr/bin/env python3
"""Opt-in sticky GitHub comment for one live plan. Off unless the owner enables it."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

_DIR = str(Path(__file__).resolve().parent)
_HARNESS_DIR = str(Path(_DIR).parent)
for _entry in (_DIR, _HARNESS_DIR):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

import atomic_io  # noqa: E402
import proc_utils  # noqa: E402

OWNERS_DIR = ".owners"

RATE_S = 60
_PRICE = re.compile(
    r"\$\s?\d[\d,]*(?:\.\d+)?|\b\d[\d,]*(?:\.\d+)?\s?(?:USD|EUR|GBP)\b",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"(?:#|/(?:pull|issues)/)(\d+)\b")


def comment_marker(task: str) -> str:
    return f"<!-- ce-plan:{task} -->"


def linked_number(plan: dict) -> str | None:
    """Return the PR or issue number stored on plan evidence, if one is linked."""
    for step in plan.get("steps") or []:
        for item in step.get("evidence") or []:
            if str(item.get("kind") or "") not in {"pr", "url"}:
                continue
            ref = str(item.get("ref") or "").strip()
            if ref.isdigit():
                return ref
            match = _NUMBER.search(ref)
            if match:
                return match.group(1)
    return None


def render_comment(plan: dict) -> str:
    import plan_render

    task = str(plan.get("task") or "")
    markdown = plan_render.render(plan, "md").rstrip()
    chart = plan_render.render(plan, "mermaid").rstrip()
    return f"{markdown}\n\n```mermaid\n{chart}\n```\n{comment_marker(task)}\n"


def scrub_text(text: str, denylist: tuple[str, ...]) -> str:
    import content_scan_preflight
    import secret_guard

    raw = secret_guard.ASSIGNMENT.sub(b"[redacted]", text.encode("utf-8"))
    raw = secret_guard.TOKEN.sub(b"[redacted]", raw)
    cleaned = raw.decode("utf-8", errors="replace")
    for token in denylist:
        if token:
            cleaned = content_scan_preflight.token_pattern(token).sub("[redacted]", cleaned)
    return _PRICE.sub("[redacted]", cleaned)


def sticky_enabled(root: Path) -> bool:
    import install_config

    resolved = install_config.resolve_config(root, environ={})
    return bool(resolved.values.get("plan.sticky_comment"))


def _state_path(root: Path) -> Path:
    return root / ".chaos-engine-state" / "plan-sticky.json"


def _load_state(root: Path) -> dict:
    path = _state_path(root)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"tasks": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("tasks"), dict):
        return {"tasks": {}}
    return payload


def _save_state(root: Path, payload: dict) -> None:
    path = _state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _default_runner(argv: list[str], cwd: Path):
    return subprocess.run(  # nosec B603 - fixed gh argv, no shell
        argv,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def _comments(stdout: str) -> list[dict]:
    text = (stdout or "").strip()
    if not text:
        return []
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = []
        decoder = json.JSONDecoder()
        index = 0
        while index < len(text):
            while index < len(text) and text[index].isspace():
                index += 1
            if index >= len(text):
                break
            item, index = decoder.raw_decode(text, index)
            if isinstance(item, list):
                payload.extend(item)
            elif isinstance(item, dict):
                payload.append(item)
    if isinstance(payload, dict):
        payload = payload.get("comments") or []
    if not isinstance(payload, list):
        return []
    return [item for item in payload if isinstance(item, dict)]


def publish(
    plan: dict,
    *,
    root: Path,
    runner=None,
    now: float | None = None,
    enabled: bool | None = None,
    denylist: tuple[str, ...] | None = None,
    target: str | None = None,
) -> dict[str, str]:
    """Edit one sticky comment, or skip. Never raises for a GitHub failure."""
    if enabled is None:
        enabled = sticky_enabled(root)
    if not enabled:
        return {"status": "disabled"}
    moment = time.time() if now is None else now
    task = str(plan.get("task") or "")
    state = _load_state(root)
    prior = state["tasks"].get(task) if isinstance(state["tasks"].get(task), dict) else {}
    last = prior.get("at")
    if isinstance(last, (int, float)) and moment - float(last) < RATE_S:
        return {"status": "rate-limited"}
    number = target or linked_number(plan)
    if not number:
        return {
            "status": "unlinked",
            "warning": "plan-sticky: skipped; the plan has no linked pull request or issue",
        }
    from client_name_scrub import load_denylist

    names = load_denylist(root) if denylist is None else denylist
    body = scrub_text(render_comment(plan), tuple(names))
    run = runner or _default_runner
    try:
        repo = run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"], root)
    except OSError:
        return {"status": "skipped", "warning": "plan-sticky: skipped; gh is not available"}
    if getattr(repo, "returncode", 1) != 0:
        return {"status": "skipped", "warning": "plan-sticky: skipped; gh is not authenticated"}
    slug = str(repo.stdout or "").strip()
    if not slug or "/" not in slug:
        return {"status": "skipped", "warning": "plan-sticky: skipped; gh is not authenticated"}
    listed = run(["gh", "api", "--paginate", f"repos/{slug}/issues/{number}/comments"], root)
    if getattr(listed, "returncode", 1) != 0:
        return {"status": "skipped", "warning": "plan-sticky: skipped; gh is not authenticated"}
    marker = comment_marker(task)
    existing = next(
        (item for item in _comments(listed.stdout) if marker in str(item.get("body") or "")),
        None,
    )
    if existing is not None:
        comment_id = str(existing.get("id") or "")
        argv = [
            "gh",
            "api",
            "--method",
            "PATCH",
            f"repos/{slug}/issues/comments/{comment_id}",
            "--raw-field",
            f"body={body}",
        ]
        status = "updated"
    else:
        argv = [
            "gh",
            "api",
            "--method",
            "POST",
            f"repos/{slug}/issues/{number}/comments",
            "--raw-field",
            f"body={body}",
        ]
        status = "created"
    wrote = run(argv, root)
    if getattr(wrote, "returncode", 1) != 0:
        return {"status": "skipped", "warning": "plan-sticky: skipped; gh is not authenticated"}
    comment_id = str((existing or {}).get("id") or "")
    if status == "created":
        try:
            comment_id = str(json.loads(wrote.stdout or "{}").get("id") or "")
        except json.JSONDecodeError:
            comment_id = ""
    state["tasks"][task] = {"at": moment, "comment_id": comment_id, "number": number}
    _save_state(root, state)
    return {"status": status}


def after_change(plan: dict, *, root: Path) -> None:
    """Plan commands call this after a local save. A skip does not fail the plan."""
    try:
        result = publish(plan, root=root)
    except Exception as exc:  # noqa: BLE001 - the plan save already succeeded
        print(f"plan-sticky: skipped ({exc})", file=sys.stderr)
        return
    warning = result.get("warning")
    if warning:
        print(warning, file=sys.stderr)


# ---------------------------------------------------------------------------
# Shared (session_id, window_key, project_root) ownership & liveness helpers (#838)
# ---------------------------------------------------------------------------


def normalize_project_root(project: Path | str | None) -> str:
    """Canonical POSIX root string for cross-repo ownership checks."""
    if project is None:
        return ""
    try:
        return Path(project).resolve().as_posix()
    except OSError:
        return str(project).replace("\\", "/")


_NAME_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]{1,96}$")


def _slug_owned_by_other(base_slug: str, session_id: str, *, root: Path | None = None) -> bool:
    """True when *base_slug* is already owned on disk by a different session ID."""
    dirs: list[Path] = []
    env_tasks = os.environ.get("CHAOS_ENGINE_TASKS_DIR", "").strip()
    if env_tasks:
        dirs.append(Path(env_tasks))
    else:
        try:
            import user_paths
            dirs.append(user_paths.tasks_root())
            if root is not None:
                dirs.append(user_paths.chaos_state_root(Path(root)) / "tasks")
        except Exception:
            if root is not None:
                dirs.append(Path(root) / ".chaos-engine-state" / "tasks")
    for tdir in dirs:
        odoc = {}
        try:
            op = plan_owner_path(tdir, base_slug)
            if op.is_file():
                odoc = json.loads(op.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            odoc = {}
        owner_sid = str(odoc.get("sessionId") or "").strip() if isinstance(odoc, dict) else ""
        if owner_sid and owner_sid != session_id:
            return True
        if (tdir / f"{base_slug}.plan.json").is_file() and (tdir / ".sessions").is_dir():
            try:
                for sp in (tdir / ".sessions").glob("*.json"):
                    sdoc = json.loads(sp.read_text(encoding="utf-8"))
                    if isinstance(sdoc, dict) and str(sdoc.get("task") or "") == base_slug:
                        other = str(sdoc.get("sessionId") or "").strip()
                        if other and other != session_id:
                            return True
            except (OSError, json.JSONDecodeError):
                pass
    return False


def session_plan_slug(session_id: object, *, terminal_key: str = "", root: Path | None = None) -> str:
    """Collision-free plan task slug for *session_id* / *terminal_key* (#838).

    Preserves ``session-<sid[:12]>`` whenever unowned or owned by *session_id*,
    and appends an 8-char SHA-256 suffix when another long session already
    claims the same 12-char prefix (e.g. concurrent UUIDv7 sessions).
    """
    raw = str(session_id or "").strip()
    clean_sid = raw.split("__agent__", 1)[0].strip() if "__agent__" in raw else raw
    if clean_sid:
        safe = re.sub(r"[^A-Za-z0-9_.-]", "-", clean_sid)
        prefix = safe[:12].strip(".-") or "s"
        base = re.sub(r"[^A-Za-z0-9_.-]", "-", f"session-{prefix}")[:96].strip(".-")
        base_ok = base if _NAME_SLUG_RE.match(base) else "session"
        if len(clean_sid) <= 12 or not _slug_owned_by_other(base_ok, clean_sid, root=root):
            return base_ok
        digest = hashlib.sha256(clean_sid.encode("utf-8")).hexdigest()[:8]
        candidate = f"session-{prefix}-{digest}"[:96].strip(".-")
        return candidate if _NAME_SLUG_RE.match(candidate) else "session"
    tkey = str(terminal_key or "").strip()
    if tkey:
        r_tok = normalize_project_root(root)
        wh = hashlib.sha256(f"{r_tok}|{tkey}".encode("utf-8")).hexdigest()[:12]
        return f"win-{wh}"
    return "session"


def _persistent_host_pid() -> int:
    """Resolve a persistent ancestor host/shell PID so short-lived hook/CLI exits do not reap live bindings."""
    ppid = os.getppid()
    if ppid <= 1:
        return 0
    if not Path("/proc").is_dir():
        return ppid
    cur = ppid
    seen: set[int] = set()
    for _ in range(5):
        if cur <= 1 or cur in seen:
            break
        seen.add(cur)
        pdir = Path("/proc") / str(cur)
        try:
            comm = (pdir / "comm").read_text(encoding="utf-8", errors="ignore").strip().casefold()
            stat_txt = (pdir / "stat").read_text(encoding="utf-8", errors="ignore")
            cmdline = (pdir / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore")
        except OSError:
            return cur if cur > 1 else 0
        rp = stat_txt.rfind(")")
        fields = stat_txt[rp + 2 :].split() if rp >= 0 else []
        parent = int(fields[1]) if len(fields) > 1 and fields[1].isdigit() else 0
        is_wrapper = (
            comm in {"sh", "dash", "env"}
            or (comm in {"bash", "zsh", "fish", "pwsh"} and bool(re.search(r"(?:^|\s)-[A-Za-z]*c(?:\s|$)", cmdline)))
            or (comm.startswith("python") and any(tok in cmdline for tok in ("guard.py", "tool.py", "launch.py", "reflection.py")))
        )
        if not is_wrapper or parent <= 1:
            return cur
        cur = parent
    return cur if cur > 1 else 0


def proc_start_ticks(pid: int | None = None) -> int:
    """Linux `/proc/<pid>/stat` starttime (field 22) to catch PID recycling, else 0."""
    target = os.getpid() if pid is None else pid
    if isinstance(target, bool) or not isinstance(target, int) or target <= 0:
        return 0
    stat_file = Path("/proc") / str(target) / "stat"
    try:
        txt = stat_file.read_text(encoding="utf-8")
    except OSError:
        return 0
    rparen = txt.rfind(")")
    if rparen < 0:
        return 0
    fields = txt[rparen + 2 :].split()
    if len(fields) > 19 and fields[19].isdigit():
        return int(fields[19])
    return 0


def binding_owner_meta(root: Path | None = None, *, pid: int | None = None) -> dict[str, object]:
    """Persistent host/shell PID + normalized project root metadata for `.sessions`/`.terminals` records."""
    pid_val = int(pid) if pid is not None else _persistent_host_pid()
    meta: dict[str, object] = {}
    if pid_val > 1:
        meta["pid"] = pid_val
        meta["procStart"] = proc_start_ticks(pid_val)
    r_str = normalize_project_root(root)
    if r_str:
        meta["projectRoot"] = r_str
    return meta


def record_is_live(doc: dict, *, now: float | None = None, ttl: float = 43200.0, fresh_fn=None) -> bool:
    """True when binding record is fresh AND its creator PID (if present) is alive (#838)."""
    if not doc:
        return False
    pid = doc.get("pid")
    if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0:
        if not proc_utils.pid_alive(pid):
            return False
        recorded_start = doc.get("procStart")
        if isinstance(recorded_start, int) and not isinstance(recorded_start, bool) and recorded_start > 0:
            actual_start = proc_start_ticks(pid)
            if actual_start > 0 and actual_start != recorded_start:
                return False
    if callable(fresh_fn):
        return bool(fresh_fn(doc, now=now, ttl=ttl))
    ts = doc.get("updatedAt") if doc.get("updatedAt") is not None else doc.get("startedAt")
    if not isinstance(ts, (int, float)) or isinstance(ts, bool) or ts <= 0:
        return True
    cur = time.time() if now is None else float(now)
    if (cur >= 1_000_000_000) != (float(ts) >= 1_000_000_000):
        return True
    return (cur - float(ts)) <= ttl


def plan_owner_path(tasks_dir: Path, task: str) -> Path:
    return Path(tasks_dir) / OWNERS_DIR / f"{task}.json"


def write_plan_owner(
    tasks_dir: Path,
    task: str,
    *,
    root: Path | None = None,
    session_id: str = "",
    terminal_key: str = "",
    explicit_root: bool = False,
) -> None:
    clean_task = str(task or "").strip()
    if not clean_task or not tasks_dir:
        return
    path = plan_owner_path(tasks_dir, clean_task)
    prev: dict = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                prev = loaded
        except (OSError, json.JSONDecodeError):
            prev = {}
    in_root = normalize_project_root(root)
    prev_root = str(prev.get("projectRoot") or "").strip()
    r_str = in_root if (explicit_root or not prev_root) else prev_root
    sid = str(session_id or "").strip() or str(prev.get("sessionId") or "").strip()
    tkey = str(terminal_key or "").strip() or str(prev.get("terminalKey") or "").strip()
    if not (r_str or sid or tkey):
        return
    payload = {
        "task": clean_task,
        "projectRoot": r_str,
        "sessionId": sid,
        "terminalKey": tkey,
        "updatedAt": round(time.time(), 3),
    }
    try:
        atomic_io.atomic_write_json(path, payload, indent=2, sort_keys=True)
    except OSError:
        pass


def unlink_plan_owner(tasks_dir: Path, task: str) -> None:
    try:
        plan_owner_path(tasks_dir, task).unlink(missing_ok=True)
    except OSError:
        pass


def plan_matches_root(tasks_dir: Path, task: str, root: Path | None) -> bool:
    """False when *task* has an owner sidecar belonging to a different canonical repo root."""
    if root is None:
        return True
    owner_file = plan_owner_path(tasks_dir, task)
    if not owner_file.is_file():
        return True
    try:
        data = json.loads(owner_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return True
    if not isinstance(data, dict):
        return True
    recorded = str(data.get("projectRoot") or "").strip()
    if not recorded:
        return True
    return recorded == normalize_project_root(root)
