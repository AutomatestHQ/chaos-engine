#!/usr/bin/env python3
"""Automated retrospective knowledge distillation & shared-brain manifest drift detection (#968)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import subprocess  # nosec B404 - fixed read-only git rev-parse argv, no shell.
from pathlib import Path
from typing import Any

PILLAR_FILES: dict[str, str] = {
    "invariant": "invariants-and-contracts.md",
    "architecture": "ecosystem-architecture.md",
    "product": "product-knowledge.md",
    "business": "business-knowledge.md",
    "lesson": "retrospective-lessons.md",
}

_PILLAR_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "invariant",
        re.compile(r"\b(invariant|gotcha|never\b|must\s+not|contract|freeze|budget\s+cap|size_cap|bundle_cap|ceiling|hard\s+rule)\b", re.I),
    ),
    (
        "architecture",
        re.compile(r"\b(architecture|pipeline|service|relay|daemon|schema|migration|worktree|protocol|module|adr-\d+)\b", re.I),
    ),
    (
        "product",
        re.compile(r"\b(ux|user[- ]facing|feature|onboarding|workflow|product|course|template|caption|viewer|landing)\b", re.I),
    ),
    (
        "business",
        re.compile(r"\b(pricing|revenue|monetiz|license|spdx|commercial|sponsor|roi|cost|budget|customer|sla)\b", re.I),
    ),
)

_SECRET_RE = re.compile(
    r"(?:(?<![A-Za-z0-9_])(?:Bearer|Basic)\s+[A-Za-z0-9._\-+/=]{6,}"
    r"|(?<![A-Za-z0-9_])(?:sk-|sk_(?:live|test)_|pk_(?:live|test)_|rk_(?:live|test)_|gh[pousr]_|github_pat_|glpat-|xox[baprs]-|AKIA)[A-Za-z0-9_\-]{8,}"
    r"|(?<![A-Za-z0-9_])AIza[A-Za-z0-9_\-]{16,}"
    r"|(?<![A-Za-z0-9_])eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{6,}"
    r"|-----BEGIN [A-Z ]+ PRIVATE KEY-----[\s\S]*?-----END [A-Z ]+ PRIVATE KEY-----)"
)
_URL_USERINFO_RE = re.compile(r"(://)[^/\s:@]+:[^/\s@]+@")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_HOME_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[\\/]Users[\\/][^\\/\s'\")]+|/(?:home|Users)/[^/\s'\")]+|/(?:media|mnt|opt|tmp|var|private)/[^\s'\")]+)"
)
_HRSD_RE = re.compile(r"\bhrsd-[A-Za-z0-9._-]+\b", re.I)
_KV_SECRET_RE = re.compile(
    r"(?i)((?:api[_-]?key|secret|password|passwd|access[_-]?token|token|authorization|auth|credential)\s*[:=]\s*)(\"[^\"]+\"|'[^']+'|[^'\"\s,;]{4,})"
)
_PLACEHOLDER_CMD_RE = re.compile(r"^\s*(?:|todo|tbd|n/?a|none|placeholder|<[^>]+>|echo\s+.*todo.*)$", re.I)
_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "into", "when", "only", "not", "are", "was", "were", "has", "have",
})


def _tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]{3,}", str(text or "").casefold())
        if tok not in _STOPWORDS
    }


def _fingerprint(text: str) -> str:
    norm = " ".join(re.findall(r"[a-z0-9]+", str(text or "").casefold()))
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def scrub_distill_text(text: str, *, excluded_paths: list[str] | tuple[str, ...] = (), denylist: tuple[str, ...] = ()) -> str:
    """Scrub secrets, emails, home/excluded paths, client identifiers, and denylist tokens."""
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return ""
    cleaned = _SECRET_RE.sub("[REDACTED]", cleaned)
    cleaned = _URL_USERINFO_RE.sub(r"\1[REDACTED]@", cleaned)
    cleaned = _KV_SECRET_RE.sub(r"\1[REDACTED]", cleaned)
    for raw_ex in excluded_paths:
        ex = str(raw_ex or "").strip()
        if ex:
            cleaned = cleaned.replace(ex, "<excluded-path>")
    cleaned = _HOME_PATH_RE.sub("<home>", cleaned)
    cleaned = _HRSD_RE.sub("<client-workspace>", cleaned)
    cleaned = _EMAIL_RE.sub("<email>", cleaned)
    for token in denylist:
        if len(token) >= 3:
            cleaned = re.sub(re.escape(token), "<client>", cleaned, flags=re.I)
    return cleaned.strip()


def route_pillar(text: str, *, category: str = "") -> str:
    """Classify a finding into one canonical ChaosBrain knowledge pillar key."""
    cat = str(category or "").strip().casefold()
    if cat in PILLAR_FILES:
        return cat
    for pillar, pattern in _PILLAR_RULES:
        if pattern.search(text):
            return pillar
    return "lesson"


def _existing_bullets(path: Path) -> list[str]:
    if not path.is_file():
        return []
    bullets: list[str] = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if stripped.startswith(("- ", "* ")):
                bullets.append(stripped[2:].strip())
    except OSError:
        return []
    return bullets


def _is_duplicate(candidate: str, existing: list[str], *, threshold: float = 0.72) -> bool:
    cand_fp = _fingerprint(candidate)
    cand_toks = _tokens(candidate)
    for line in existing:
        if _fingerprint(line) == cand_fp:
            return True
        if cand_toks and _jaccard(cand_toks, _tokens(line)) >= threshold:
            return True
    return False


def _atomic_write_text(path: Path, text: str) -> None:
    if path.is_symlink():
        raise ValueError(f"refusing to write through symlink: {path}")
    if path.parent.is_symlink():
        raise ValueError(f"refusing to write inside symlinked directory: {path.parent}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(tmp, flags, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
        except Exception:
            if tmp.exists() or tmp.is_symlink():
                tmp.unlink(missing_ok=True)
            raise
        os.replace(tmp, path)
    finally:
        if tmp.exists() or tmp.is_symlink():
            tmp.unlink(missing_ok=True)


def distill_retro_findings(
    findings: list[dict[str, Any] | str],
    knowledge_dir: Path,
    *,
    excluded_paths: list[str] | tuple[str, ...] = (),
    denylist: tuple[str, ...] = (),
    stage_only: bool = True,
    dedupe_threshold: float = 0.72,
) -> dict[str, Any]:
    """Deduplicate, secret-scrub, and route retrospective findings into structured knowledge pillars."""
    kdir = Path(knowledge_dir)
    cache: dict[str, list[str]] = {
        key: _existing_bullets(kdir / fname) for key, fname in PILLAR_FILES.items()
    }
    routed: list[dict[str, str]] = []
    skipped_duplicates: list[dict[str, str]] = []
    dropped_empty = 0

    for raw in findings:
        raw_fault_side = ""
        raw_memory_mode = ""
        if isinstance(raw, dict):
            has_prov = (
                raw.get("origin") is not None
                or raw.get("trust") is not None
                or isinstance(raw.get("provenance"), dict)
            )
            if has_prov:
                try:
                    from runtime import memory_provenance
                except ImportError:
                    import sys as _sys
                    _h = str(Path(__file__).resolve().parents[1])
                    if _h not in _sys.path:
                        _sys.path.insert(0, _h)
                    from runtime import memory_provenance

                if not memory_provenance.is_retrievable(raw):
                    continue
            raw_text = str(raw.get("text") or raw.get("lesson") or "")
            raw_cat = str(raw.get("category") or raw.get("pillar") or "")
            fs_in = str(raw.get("fault_side") or raw.get("faultSide") or "").strip().casefold()
            mm_in = str(raw.get("memory_mode") or raw.get("memoryMode") or "").strip().casefold()
            if fs_in or mm_in:
                try:
                    from runtime import brain_bridge
                except ImportError:
                    import sys as _sys
                    _h = str(Path(__file__).resolve().parents[1])
                    if _h not in _sys.path:
                        _sys.path.insert(0, _h)
                    from runtime import brain_bridge

                if fs_in:
                    raw_fault_side = brain_bridge.validate_fault_side(fs_in)
                if mm_in:
                    raw_memory_mode = brain_bridge.validate_memory_fault_mode(mm_in)
        else:
            raw_text = str(raw or "")
            raw_cat = ""
        cleaned = scrub_distill_text(raw_text, excluded_paths=excluded_paths, denylist=denylist)
        if not cleaned:
            dropped_empty += 1
            continue
        pillar = route_pillar(cleaned, category=raw_cat)
        existing = cache[pillar]
        if _is_duplicate(cleaned, existing, threshold=dedupe_threshold):
            skipped_duplicates.append({"pillar": pillar, "file": PILLAR_FILES[pillar], "text": cleaned})
            continue
        existing.append(cleaned)
        entry = {"pillar": pillar, "file": PILLAR_FILES[pillar], "text": cleaned, "fingerprint": _fingerprint(cleaned)}
        if raw_fault_side:
            entry["faultSide"] = raw_fault_side
        if raw_memory_mode:
            entry["memoryMode"] = raw_memory_mode
        routed.append(entry)

    written_files: list[str] = []
    if not stage_only and routed:
        kdir.mkdir(parents=True, exist_ok=True)
        grouped: dict[str, list[dict[str, str]]] = {}
        for item in routed:
            grouped.setdefault(item["file"], []).append(item)
        for fname, items in sorted(grouped.items()):
            target = kdir / fname
            if target.is_symlink():
                raise ValueError(f"refusing to write through symlink: {target}")
            if target.exists():
                content = target.read_text(encoding="utf-8", errors="replace").rstrip() + "\n"
            else:
                heading = fname[:-3].replace("-", " ").title()
                content = f"# {heading}\n\n"
            additions = "".join(f"- {item['text']}\n" for item in items)
            _atomic_write_text(target, content + additions)
            written_files.append(str(target))

    return {
        "schemaVersion": 1,
        "kind": "retro-distill",
        "stageOnly": stage_only,
        "knowledgeDir": str(kdir),
        "routed": routed,
        "skippedDuplicates": skipped_duplicates,
        "droppedEmpty": dropped_empty,
        "writtenFiles": written_files,
    }


def _git_head_sha(repo_path: Path) -> str:
    try:
        proc = subprocess.run(  # nosec B603 - fixed git rev-parse argv.
            ["git", "-C", str(repo_path), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _read_repo_version(repo_path: Path) -> str:
    for rel in ("VERSION", "package.json", "pyproject.toml"):
        p = repo_path / rel
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if rel == "VERSION":
            line = text.strip().splitlines()[0].strip() if text.strip() else ""
            if line:
                return line
        elif rel == "package.json":
            try:
                ver = json.loads(text).get("version")
                if isinstance(ver, str) and ver.strip():
                    return ver.strip()
            except (json.JSONDecodeError, ValueError):
                pass
        elif rel == "pyproject.toml":
            m = re.search(r'(?m)^version\s*=\s*["\']([^"\']+)["\']', text)
            if m:
                return m.group(1).strip()
    return ""


def detect_manifest_staleness(
    manifest_path: Path,
    repo_roots: dict[str, Path] | None = None,
    *,
    apply: bool = False,
) -> dict[str, Any]:
    """Detect (and optionally reconcile) drifted version, HEAD SHA, verifyCommand, and entrypoints in manifest.json."""
    mpath = Path(manifest_path)
    if not mpath.is_file():
        return {"schemaVersion": 1, "kind": "manifest-staleness", "status": "missing", "drift": []}
    try:
        doc = json.loads(mpath.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return {"schemaVersion": 1, "kind": "manifest-staleness", "status": "invalid", "drift": []}
    repos = doc.get("repos") if isinstance(doc, dict) else None
    if not isinstance(repos, list):
        return {"schemaVersion": 1, "kind": "manifest-staleness", "status": "invalid", "drift": []}
    roots = repo_roots or {}
    drift: list[dict[str, Any]] = []
    updated = False
    for entry in repos:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        raw_path_field = entry.get("path")
        raw_path_str = raw_path_field.strip() if isinstance(raw_path_field, str) else ""
        raw_path = roots.get(name) or (Path(raw_path_str) if raw_path_str else None)
        if raw_path is None or not Path(raw_path).is_dir():
            drift.append({"repo": name, "field": "path", "issue": "missing-repo-root"})
            continue
        rpath = Path(raw_path)
        live_head = _git_head_sha(rpath)
        head_key = "head" if "head" in entry or "headSha" not in entry else "headSha"
        rec_head = str(entry.get("head") or entry.get("headSha") or "").strip()
        if live_head and not rec_head:
            drift.append({"repo": name, "field": "head", "issue": "missing-recorded-head", "live": live_head})
            if apply:
                entry[head_key] = live_head
                updated = True
        elif live_head and rec_head and live_head != rec_head:
            drift.append({"repo": name, "field": "head", "recorded": rec_head, "live": live_head})
            if apply:
                entry[head_key] = live_head
                updated = True
        live_ver = _read_repo_version(rpath)
        rec_ver = str(entry.get("version") or "").strip()
        if live_ver and not rec_ver:
            drift.append({"repo": name, "field": "version", "issue": "missing-recorded-version", "live": live_ver})
            if apply:
                entry["version"] = live_ver
                updated = True
        elif live_ver and rec_ver and live_ver != rec_ver:
            drift.append({"repo": name, "field": "version", "recorded": rec_ver, "live": live_ver})
            if apply:
                entry["version"] = live_ver
                updated = True
        vcmd = str(entry.get("verifyCommand") or "").strip()
        if _PLACEHOLDER_CMD_RE.match(vcmd):
            drift.append({"repo": name, "field": "verifyCommand", "recorded": vcmd, "issue": "placeholder-or-empty"})
        rpath_resolved = rpath.resolve()
        raw_eps = entry.get("entrypoints")
        if raw_eps is not None and not isinstance(raw_eps, list):
            drift.append({"repo": name, "field": "entrypoints", "issue": "invalid-entrypoints"})
            raw_eps = []
        for ep in raw_eps or []:
            ep_str = str(ep or "").strip()
            if not ep_str:
                continue
            ep_path = Path(ep_str)
            if ep_path.is_absolute():
                drift.append({"repo": name, "field": "entrypoints", "recorded": ep_str, "issue": "unsafe-entrypoint"})
                continue
            try:
                resolved_ep = (rpath_resolved / ep_path).resolve()
                if not resolved_ep.is_relative_to(rpath_resolved):
                    drift.append({"repo": name, "field": "entrypoints", "recorded": ep_str, "issue": "unsafe-entrypoint"})
                    continue
            except OSError:
                drift.append({"repo": name, "field": "entrypoints", "recorded": ep_str, "issue": "unsafe-entrypoint"})
                continue
            if not resolved_ep.exists():
                drift.append({"repo": name, "field": "entrypoints", "recorded": ep_str, "issue": "missing-entrypoint"})
    if apply and updated:
        _atomic_write_text(mpath, json.dumps(doc, indent=2, sort_keys=True) + "\n")
    return {
        "schemaVersion": 1,
        "kind": "manifest-staleness",
        "status": "drifted" if drift else "fresh",
        "applied": bool(apply and updated),
        "drift": drift,
    }
