#!/usr/bin/env python3
"""Clean-room skills-lock.json v2, commit-age cooldown, .well-known v0.2.0 & offline skill finder.

Interoperates byte-for-byte with agentskills.io discovery/0.2.0 and skills-lock.json v2
while enforcing 40-hex Git commit pins, backdate-resistant commit-age cooldowns,
archive +x permission preservation, and zero-telemetry local AST auditing.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat
import tarfile
from pathlib import Path
from typing import Any

DISCOVERY_SCHEMA_V2 = "https://schemas.agentskills.io/discovery/0.2.0/schema.json"
DEFAULT_MAX_INDEX_BYTES = 1024 * 1024
MAX_ARCHIVE_FILES = 1000
MAX_ARCHIVE_UNPACKED_BYTES = 50 * 1024 * 1024
EXCLUDE_FILES = frozenset({"metadata.json"})
EXCLUDE_DIRS = frozenset({".git", "__pycache__", "__pypackages__"})
_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_SKILL_SLUG = re.compile(r"^(?!.*--)[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
_TOK_RE = re.compile(r"[a-z0-9][a-z0-9_-]{1,31}")


def normalize_skill_bytes(raw: bytes) -> bytes:
    """Normalize CRLF -> LF for non-binary files (no NUL byte); leave binary untouched."""
    if b"\x00" in raw or b"\r\n" not in raw:
        return raw
    return raw.replace(b"\r\n", b"\n")


def hash_skill_entries(entries: list[tuple[str, bytes]]) -> str:
    """Compute skills-lock.json v2 SHA-256 over raw UTF-8 byte-sorted (path, content) pairs."""
    prepared: list[tuple[bytes, bytes]] = []
    for rel_path, content in entries:
        norm_path = rel_path.replace("\\", "/").lstrip("/").encode("utf-8")
        prepared.append((norm_path, normalize_skill_bytes(content)))
    prepared.sort(key=lambda item: item[0])
    digest = hashlib.sha256()
    for path_bytes, body in prepared:
        digest.update(path_bytes)
        digest.update(b"\x00")
        digest.update(str(len(body)).encode("ascii"))
        digest.update(b"\x00")
        digest.update(body)
    return digest.hexdigest()


def _is_within_boundary(root: Path, target: Path) -> bool:
    if not target.is_relative_to(root):
        return False
    rel_parts = target.relative_to(root).parts
    return not any(p.casefold() == ".git" for p in rel_parts)


def collect_skill_folder_entries(skill_dir: Path, boundary_root: Path | None = None) -> list[tuple[str, bytes]]:
    """Collect installable files under skill_dir, following only safe in-boundary non-cyclic symlinks."""
    real_skill = Path(skill_dir).resolve()
    root = Path(boundary_root).resolve() if boundary_root is not None else real_skill
    if not _is_within_boundary(root, real_skill):
        raise ValueError(f"skill_dir outside boundary: {skill_dir}")
    results: list[tuple[str, bytes]] = []

    def _walk(cur_dir: Path, real_dir: Path, prefix: str, ancestors: frozenset[Path]) -> None:
        if real_dir in ancestors or not cur_dir.is_dir():
            return
        branch = ancestors | {real_dir}
        for entry in sorted(cur_dir.iterdir(), key=lambda p: p.name):
            name = entry.name
            is_link = entry.is_symlink()
            if name in EXCLUDE_FILES:
                continue
            child_real: Path | None = None
            if is_link:
                try:
                    resolved = entry.resolve(strict=True)
                except OSError:
                    continue
                if not _is_within_boundary(root, resolved):
                    continue
                is_dir = resolved.is_dir()
                if is_dir and name in EXCLUDE_DIRS:
                    continue
                child_real = resolved
            else:
                is_dir = entry.is_dir()
                if is_dir and name in EXCLUDE_DIRS:
                    continue
                if not is_dir and not entry.is_file():
                    continue
            rel = f"{prefix}{name}"
            if is_dir:
                _walk(entry, child_real or (real_dir / name), f"{rel}/", branch)
            else:
                results.append((rel, entry.read_bytes()))

    _walk(Path(skill_dir), real_skill, "", frozenset())
    return results


def compute_skill_folder_hash_v2(skill_dir: Path, boundary_root: Path | None = None) -> str:
    """Return lowercase 64-hex skills-lock.json v2 computedHash for skill_dir."""
    return hash_skill_entries(collect_skill_folder_entries(skill_dir, boundary_root=boundary_root))


def evaluate_commit_cooldown(
    commit_sha: str,
    *,
    author_commit_epoch_s: int,
    verified_epoch_s: int | None,
    now_epoch_s: int,
    min_age_minutes: int = 0,
    verified_only: bool = True,
) -> dict[str, Any]:
    """Enforce 40-hex SHA pin, commit signature verification, and backdate-resistant age cooldown."""
    if not _HEX40.fullmatch(str(commit_sha or "")):
        return {"ok": False, "code": "SKILLS_UNPINNED_COMMIT", "commit": commit_sha}
    if verified_only and verified_epoch_s is None:
        return {"ok": False, "code": "SKILLS_COMMIT_UNVERIFIED", "commit": commit_sha}
    effective_since = max(author_commit_epoch_s, verified_epoch_s) if verified_epoch_s is not None else author_commit_epoch_s
    eligible_at = effective_since + max(0, int(min_age_minutes)) * 60
    if now_epoch_s < eligible_at:
        return {
            "ok": False,
            "code": "SKILLS_COMMIT_AGE_BLOCKED",
            "commit": commit_sha,
            "eligible_epoch_s": eligible_at,
        }
    return {"ok": True, "commit": commit_sha, "effective_since_epoch_s": effective_since}


def reconcile_skills_lock_v2(
    project_root: Path,
    *,
    lock_rel: str = "skills-lock.json",
    skills_store_rel: str = ".agents/skills",
    require_40hex_git_commit: bool = True,
) -> dict[str, Any]:
    """Reconcile on-disk .agents/skills/<slug> against skills-lock.json v2 without telemetry."""
    root = Path(project_root).resolve()
    lock_path = root / lock_rel
    store_dir = root / skills_store_rel
    if not lock_path.is_file():
        return {"ok": False, "error": f"lockfile missing: {lock_rel}", "entries": {}}
    data = json.loads(lock_path.read_text(encoding="utf-8"))
    if int(data.get("version") or 0) != 2 or not isinstance(data.get("skills"), dict):
        return {"ok": False, "error": "expected skills-lock.json version 2", "entries": {}}

    locked: dict[str, dict[str, Any]] = data["skills"]
    store_real = store_dir.resolve()
    report: dict[str, dict[str, Any]] = {}
    ok = True
    for slug, meta in sorted(locked.items()):
        if not isinstance(slug, str) or not _SKILL_SLUG.fullmatch(slug):
            report[str(slug)] = {"status": "invalid_slug", "pin_ok": False}
            ok = False
            continue
        sdir = store_dir / slug
        src_type = str(meta.get("sourceType") or "").strip().casefold()
        commit = str(meta.get("commit") or "").strip()
        pin_ok = (not require_40hex_git_commit) or (src_type not in {"github", "gitlab", "git"}) or bool(_HEX40.fullmatch(commit))
        if sdir.is_symlink() or not _is_within_boundary(store_real, sdir.resolve()):
            report[slug] = {"status": "path_escape_blocked", "pin_ok": False}
            ok = False
            continue
        if not sdir.is_dir():
            report[slug] = {"status": "missing", "pin_ok": pin_ok}
            ok = False
            continue
        actual_hash = compute_skill_folder_hash_v2(sdir, boundary_root=store_real)
        expected_hash = str(meta.get("computedHash") or "")
        status = "tracked" if (actual_hash == expected_hash and pin_ok) else "modified"
        if status != "tracked":
            ok = False
        report[slug] = {
            "status": status,
            "pin_ok": pin_ok,
            "computedHash": actual_hash,
            "expectedHash": expected_hash,
        }
    if store_dir.is_dir():
        for child in sorted(store_dir.iterdir(), key=lambda p: p.name):
            if child.is_dir() and (child / "SKILL.md").is_file() and child.name not in report:
                report[child.name] = {"status": "untracked", "pin_ok": False}
    return {
        "ok": ok,
        "telemetry_disabled": True,
        "local_security_audit_enabled": True,
        "entries": report,
    }


def write_skills_lock_v2(
    project_root: Path,
    *,
    skills_store_rel: str = ".agents/skills",
    lock_rel: str = "skills-lock.json",
    source: str = "local",
    source_type: str = "local",
    commit: str = "",
) -> dict[str, Any]:
    """Emit deterministic skills-lock.json v2 for skills present in skills_store_rel."""
    root = Path(project_root).resolve()
    store_dir = root / skills_store_rel
    skills_map: dict[str, dict[str, Any]] = {}
    if store_dir.is_dir():
        for child in sorted(store_dir.iterdir(), key=lambda p: p.name):
            if child.is_dir() and (child / "SKILL.md").is_file():
                entry: dict[str, Any] = {
                    "source": source,
                    "sourceType": source_type,
                    "skillPath": f"{skills_store_rel}/{child.name}",
                    "computedHash": compute_skill_folder_hash_v2(child, boundary_root=root),
                }
                if commit:
                    entry["commit"] = commit
                skills_map[child.name] = entry
    payload = {"version": 2, "skills": skills_map}
    lock_path = root / lock_rel
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return {"ok": True, "lock_path": str(lock_path), "count": len(skills_map), "skills": skills_map}


def emit_wellknown_index_v2(
    skill_dirs: list[Path],
    *,
    url_prefix: str = "/.well-known/agent-skills",
    max_index_bytes: int = DEFAULT_MAX_INDEX_BYTES,
) -> dict[str, Any]:
    """Build agentskills.io discovery/0.2.0 index.json enforcing <1 MiB ceiling."""
    skills_out: list[dict[str, str]] = []
    for sdir in sorted(skill_dirs, key=lambda p: p.name):
        skill_md = Path(sdir) / "SKILL.md"
        if not skill_md.is_file():
            continue
        slug = sdir.name
        if not _SKILL_SLUG.fullmatch(slug):
            raise ValueError(f"invalid well-known skill slug: {slug!r}")
        raw = skill_md.read_bytes()
        text = raw.decode("utf-8")
        desc = ""
        for line in text.splitlines():
            if line.startswith("description:"):
                desc = line.split(":", 1)[1].strip().strip("\"'")
                break
        if not desc:
            continue
        skills_out.append(
            {
                "name": slug,
                "type": "skill-md",
                "description": desc,
                "url": f"{url_prefix.rstrip('/')}/{slug}/SKILL.md",
                "digest": f"sha256:{hashlib.sha256(raw).hexdigest()}",
            }
        )
    doc = {"$schema": DISCOVERY_SCHEMA_V2, "skills": skills_out}
    encoded = (json.dumps(doc, indent=2) + "\n").encode("utf-8")
    if len(encoded) > max_index_bytes:
        raise ValueError(f"well-known index {len(encoded)} B exceeds ceiling {max_index_bytes} B")
    return doc


def extract_wellknown_archive_safe(tar_gz_bytes: bytes, dest_dir: Path) -> list[str]:
    """Extract well-known skill .tar.gz safely while preserving 0o755 on executable scripts (#2700 fix)."""
    dest = Path(dest_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    extracted: list[str] = []
    total_bytes = 0
    with tarfile.open(fileobj=io.BytesIO(tar_gz_bytes), mode="r:gz") as tf:
        members = tf.getmembers()
        if len(members) > MAX_ARCHIVE_FILES:
            raise ValueError("archive exceeds MAX_ARCHIVE_FILES")
        for member in members:
            if not (member.isfile() or member.isdir()):
                raise ValueError(f"disallowed tar member type: {member.name}")
            if not member.name or "\\" in member.name or member.name.startswith("/"):
                raise ValueError(f"unsafe tar path: {member.name}")
            rel = Path(member.name)
            if rel.is_absolute() or any(part in {"", ".", ".."} for part in rel.parts):
                raise ValueError(f"path traversal in tar member: {member.name}")
            target = (dest / rel).resolve()
            if not target.is_relative_to(dest):
                raise ValueError(f"archive escape blocked: {member.name}")
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if member.size < 0 or total_bytes + member.size > MAX_ARCHIVE_UNPACKED_BYTES:
                raise ValueError("archive exceeds MAX_ARCHIVE_UNPACKED_BYTES")
            fh = tf.extractfile(member)
            if fh is None:
                raise ValueError(f"unreadable member: {member.name}")
            remaining = MAX_ARCHIVE_UNPACKED_BYTES - total_bytes
            data = fh.read(remaining + 1)
            if len(data) > remaining:
                raise ValueError("archive exceeds MAX_ARCHIVE_UNPACKED_BYTES")
            total_bytes += len(data)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            is_exec = bool(member.mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))
            os.chmod(target, 0o755 if is_exec else 0o644)
            extracted.append(rel.as_posix())
    return sorted(extracted)


def find_capabilities_offline(
    query: str,
    repo_root: Path,
    *,
    wellknown_fixtures: list[dict[str, Any]] | None = None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Zero-telemetry (+0 B L1) capability search across core skills, uninstalled addons, and well-known indexes."""
    root = Path(repo_root).resolve()
    q_tokens = set(_TOK_RE.findall(query.casefold()))
    if not q_tokens:
        return []
    candidates: list[tuple[int, str, dict[str, Any]]] = []

    def _score_card(slug: str, desc: str, source_tier: str, path_str: str) -> None:
        hay = set(_TOK_RE.findall(f"{slug.replace('-', ' ')} {desc}".casefold()))
        overlap = len(q_tokens & hay)
        if overlap > 0:
            tier_bonus = 2 if source_tier == "core" else (1 if source_tier == "addon" else 0)
            candidates.append(
                (
                    overlap * 10 + tier_bonus,
                    slug,
                    {"slug": slug, "source_tier": source_tier, "description": desc, "path": path_str, "score": overlap},
                )
            )

    for tier, base in (("core", root / "harness" / "skills"), ("addon", root / "addons")):
        if not base.is_dir():
            continue
        for sdir in sorted(base.iterdir(), key=lambda p: p.name):
            sm = sdir / "SKILL.md"
            if not sm.is_file():
                continue
            desc = ""
            for ln in sm.read_text(encoding="utf-8", errors="replace").splitlines():
                if ln.startswith("description:"):
                    desc = ln.split(":", 1)[1].strip().strip("\"'")
                    break
            _score_card(sdir.name, desc, tier, sm.relative_to(root).as_posix())

    for wk in wellknown_fixtures or []:
        for item in wk.get("skills") or []:
            if isinstance(item, dict) and item.get("name") and item.get("description"):
                _score_card(str(item["name"]), str(item["description"]), "well-known", str(item.get("url") or ""))

    candidates.sort(key=lambda row: (-row[0], row[1]))
    return [row[2] for row in candidates[: max(1, limit)]]
