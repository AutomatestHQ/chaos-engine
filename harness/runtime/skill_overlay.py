#!/usr/bin/env python3
"""Cross-repo skill-overlay resolver, portable hub exporter, and backup/import validator."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path


def _user_cache_dir() -> Path:
    """ChaosEngine user cache. Import works as a package or a standalone runtime script."""
    try:
        from user_paths import cache_dir
    except ImportError:
        from runtime.user_paths import cache_dir
    return cache_dir()


SKILL_REPOS: tuple[dict[str, object], ...] = (
    {"id": "chaos-engine", "repo": "AutomatestHQ/chaos-engine", "kind": "public", "siblings": ("chaos-engine",), "skill_dirs": ("harness/skills", "addons")},
    {"id": "shaft-skills", "repo": "AutomatestHQ/shaft", "kind": "public", "siblings": ("shaft", "SHAFT_ENGINE"), "skill_dirs": ("shaft-skills",)},
    {"id": "chaos-cut", "repo": "AutomatestHQ/chaos-cut", "kind": "public", "siblings": ("chaos-cut",), "skill_dirs": (".", "skills")},
    {"id": "chaos-control", "repo": "AutomatestHQ/chaos-control", "kind": "public", "siblings": ("chaos-control",), "skill_dirs": ("skills",)},
    {"id": "chaos-terminal", "repo": "AutomatestHQ/chaos-terminal", "kind": "public", "siblings": ("chaos-terminal",), "skill_dirs": ("skills",)},
    {"id": "automatest-docs", "repo": "ShaftHQ/shafthq.github.io", "kind": "public", "siblings": ("shafthq.github.io",), "skill_dirs": (".", "static/.well-known/agent-skills")},
    {"id": "automatest-brain", "repo": "AutomatestHQ/automatest-brain", "kind": "private-overlay", "env": "AUTOMATEST_BRAIN_DIR", "siblings": (), "skill_dirs": (".", "skills", "brand/automatest/skills", "brand/automatest/from-chaos-cut/skills")},
    {"id": "omg-brain", "repo": "AutomatestHQ/omg-brain", "kind": "private-overlay", "env": "OMG_BRAIN_DIR", "siblings": (), "skill_dirs": (".", "skills", "brand/omg/skills", "brand/omg/from-chaos-cut")},
    {"id": "brand-overlay", "repo": "optional-brand-overlay", "kind": "private-overlay", "env_list": ("CHAOS_ENGINE_SKILL_OVERLAY_PATH", "CHAOSCUT_BRAND_OVERLAY", "CHAOSCUT_BRAND_OVERLAY_PATH", "SKILL_OVERLAY_PATH"), "siblings": (), "skill_dirs": (".", "skills", "from-chaos-cut/skills")},
)
_REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_HEX_RE = re.compile(r"^[0-9a-f]{7,40}$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
_DISPOSITIONS = frozenset({"public-portable", "private-overlay", "brand-neutral-template"})
_JS_REMAP = frozenset({".mjs", ".tsx", ".ts", ".jsx", ".cjs"})
_TXT_REMAP = frozenset({".toml", ".rs", ".lock", ".patch", ".service", ".conf", ".sudoers", ".ini", ""})
_SKIP_NAMES = frozenset({".git", "__pycache__", ".DS_Store", ".pytest_cache", ".chaos-engine-state", ".chaos-engine-user", "graphify-out", "knowledge", ".memory"})


def skill_repo_registry() -> list[dict[str, object]]:
    return [dict(item) for item in SKILL_REPOS]


def filter_active_source_repos(repos: list[dict[str, object]]) -> list[dict[str, object]]:
    """Keep only active, non-archived, non-disabled, non-fork repository records."""
    return [
        dict(r)
        for r in repos
        if isinstance(r, dict) and not r.get("archived") and not r.get("disabled") and not r.get("fork")
    ]


def _env_dirs(var: str) -> list[Path]:
    out: list[Path] = []
    for raw in os.environ.get(var, "").split(os.pathsep):
        tok = raw.strip()
        if tok:
            p = Path(tok).expanduser()
            if p.is_dir() and not p.is_symlink() and p.resolve() not in out:
                out.append(p.resolve())
    return out


def skill_cache_root() -> Path:
    """Return the standard cache directory for optional public skill-repo clones."""
    override = os.environ.get("CHAOS_ENGINE_SKILL_CACHE", "").strip()
    if override:
        return Path(override).expanduser()
    return _user_cache_dir() / "skill-repos"


def _usable_dir(path: Path) -> Path | None:
    if path.is_dir() and not path.is_symlink():
        return path.resolve()
    return None


def _cache_checkout(entry: dict[str, object], cache_root: Path | None = None) -> Path | None:
    root = cache_root if cache_root is not None else skill_cache_root()
    if _usable_dir(root) is None:
        return None
    names = (str(entry["id"]), *(str(s) for s in entry.get("siblings", ()) or ()))
    for name in names:
        if not name or "/" in name or "\\" in name or name in {".", ".."}:
            continue
        hit = _usable_dir(root / name)
        if hit is not None:
            return hit
    return None


def _expand_nested_skill_dirs(base: Path, subs: tuple[str, ...]) -> list[Path]:
    """Collect explicit skill_dirs plus generic brand/*/skills and from-chaos-cut subtrees."""
    dirs: list[Path] = []

    def _push(d: Path) -> None:
        if d.is_symlink() or not d.is_dir():
            return
        if base.parent.name == "brand":
            if base.parent.is_symlink() or base.parent.parent.is_symlink():
                return
            root_anchor = base.parent
        else:
            root_anchor = base
        if root_anchor.is_symlink():
            return
        try:
            rel = d.relative_to(root_anchor)
        except ValueError:
            if base.parent.name == "brand" and d.is_relative_to(base.parent.parent):
                root_anchor = base.parent.parent
                rel = d.relative_to(root_anchor)
            else:
                return
        cur = root_anchor
        for part in rel.parts:
            cur = cur / part
            if cur.is_symlink():
                return
        if d not in dirs:
            dirs.append(d)

    for s in subs:
        if s == ".":
            _push(base)
        elif s and "\\" not in s and not Path(s).is_absolute() and ".." not in Path(s).parts:
            _push(base / s)

    brand_roots: list[Path] = []
    bdir = base / "brand"
    if bdir.is_dir() and not bdir.is_symlink():
        for sub in sorted(bdir.iterdir()):
            if sub.is_dir() and not sub.is_symlink() and sub.name not in _SKIP_NAMES:
                brand_roots.append(sub)
    if (base / "from-chaos-cut").is_dir() and not (base / "from-chaos-cut").is_symlink():
        brand_roots.append(base)
    if base.parent.name == "brand" and not base.parent.is_symlink():
        _push(base.parent.parent / "skills")
        _push(base.parent.parent)

    for br in brand_roots:
        _push(br / "skills")
        fcc = br / "from-chaos-cut"
        if fcc.is_dir() and not fcc.is_symlink():
            _push(fcc)
            for lvl1 in sorted(fcc.iterdir()):
                if lvl1.is_dir() and not lvl1.is_symlink() and lvl1.name not in _SKIP_NAMES:
                    _push(lvl1)
    return dirs


def configured_overlay_roots(repo_root: Path | None = None, *, include_siblings: bool = True) -> list[dict[str, object]]:
    roots: list[dict[str, object]] = []
    seen: set[Path] = set()

    def _add(src: str, kind: str, base: Path, subs: tuple[str, ...]) -> None:
        if not base.is_dir() or base.is_symlink():
            return
        res = base.resolve()
        if res in seen:
            return
        seen.add(res)
        dirs = _expand_nested_skill_dirs(res, subs)
        if dirs:
            roots.append({"source_id": src, "kind": kind, "root": res, "skill_dirs": dirs})

    by_id = {str(entry["id"]): entry for entry in SKILL_REPOS}
    brand_dirs = tuple(by_id["brand-overlay"]["skill_dirs"])  # type: ignore[arg-type]
    brain_dirs = tuple(by_id["automatest-brain"]["skill_dirs"])  # type: ignore[arg-type]
    omg_dirs = tuple(by_id["omg-brain"]["skill_dirs"])  # type: ignore[arg-type]
    generic_dirs = (*brand_dirs, "shaft-skills", "harness/skills")
    for p in _env_dirs("CHAOS_ENGINE_SKILL_OVERLAY_PATH") + _env_dirs("SKILL_OVERLAY_PATH"):
        _add("skill-overlay-path", "overlay", p, generic_dirs)
    for p in _env_dirs("CHAOSCUT_BRAND_OVERLAY"):
        _add("brand-overlay", "private-overlay", p, brand_dirs)
    for p in _env_dirs("AUTOMATEST_BRAIN_DIR"):
        _add("automatest-brain", "private-overlay", p, brain_dirs)
    for p in _env_dirs("OMG_BRAIN_DIR"):
        _add("omg-brain", "private-overlay", p, omg_dirs)
    for p in _env_dirs("CHAOSCUT_BRAND_OVERLAY_PATH"):
        _add(f"brand-overlay:{p.name}", "private-overlay", p, brand_dirs)

    cache_root = skill_cache_root()
    for entry in SKILL_REPOS:
        if str(entry.get("kind")) != "public" or str(entry["id"]) == "chaos-engine":
            continue
        hit = _cache_checkout(entry, cache_root)
        if hit is not None:
            _add(str(entry["id"]), "public", hit, tuple(entry["skill_dirs"]))  # type: ignore[arg-type]

    if include_siblings and repo_root is not None:
        base_res = Path(repo_root).resolve()
        for entry in SKILL_REPOS[1:]:
            if str(entry.get("kind")) != "public":
                continue
            for sib in entry.get("siblings", ()):  # type: ignore[union-attr]
                cand = base_res.parent / str(sib)
                if cand.is_dir() and not cand.is_symlink() and cand.resolve() != base_res:
                    _add(str(entry["id"]), str(entry["kind"]), cand, tuple(entry["skill_dirs"]))  # type: ignore[arg-type]
    return roots


def _frontmatter_name(skill_md: Path) -> str | None:
    try:
        head = skill_md.read_text(encoding="utf-8", errors="replace")[:2048]
    except OSError:
        return None
    m = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n", head, re.S)
    if not m:
        return None
    for line in m.group(1).splitlines():
        if line.startswith("name:"):
            val = line.split(":", 1)[1].strip().strip("\"'")
            if _SLUG_RE.fullmatch(val):
                return val
    return None


def discover_external_skills(repo_root: Path | None = None, *, include_siblings: bool = True) -> dict[str, dict[str, object]]:
    catalog: dict[str, dict[str, object]] = {}

    def _record(name: str, item: dict[str, object], md_path: Path) -> None:
        if name and name not in catalog:
            catalog[name] = {
                "name": name,
                "source_id": str(item["source_id"]),
                "kind": str(item["kind"]),
                "path": str(md_path),
            }

    for item in configured_overlay_roots(repo_root, include_siblings=include_siblings):
        root_dir = Path(str(item["root"]))
        for sdir in item["skill_dirs"]:  # type: ignore[union-attr]
            sp = Path(sdir)
            if sp == root_dir and (sp / "SKILL.md").is_file() and not (sp / "SKILL.md").is_symlink():
                fm_name = _frontmatter_name(sp / "SKILL.md") or sp.name
                _record(fm_name, item, sp / "SKILL.md")
            for child in sorted(sp.iterdir()):
                if child.name in _SKIP_NAMES or child.is_symlink() or not child.is_dir():
                    continue
                md = child / "SKILL.md"
                if md.is_file() and not md.is_symlink():
                    _record(child.name, item, md)
    return catalog


def _safe_non_symlink_file(base: Path, target: Path) -> bool:
    try:
        rel = target.relative_to(base)
    except ValueError:
        return False
    cur = base
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            return False
    return target.is_file() and target.resolve().is_relative_to(base.resolve())


def resolve_skill_path(skill_name: str, repo_root: Path | None = None, *, include_siblings: bool = True) -> Path | None:
    clean = skill_name.strip().strip("/")
    if not clean or "/" in clean or "\\" in clean or clean in {".", ".."}:
        return None
    if repo_root is not None:
        base = Path(repo_root).resolve()
        for cand in (base / "harness/skills" / clean / "SKILL.md", base / "skills" / clean / "SKILL.md", base / "addons" / clean / "SKILL.md"):
            if _safe_non_symlink_file(base, cand):
                return cand
        if (base / "addons").is_dir() and not (base / "addons").is_symlink():
            for nested in sorted((base / "addons").glob(f"*/skills/{clean}/SKILL.md")):
                if _safe_non_symlink_file(base, nested):
                    return nested
    hit = discover_external_skills(repo_root, include_siblings=include_siblings).get(clean)
    return Path(str(hit["path"])) if hit else None


def normalize_portable_frontmatter(text: str, fallback_name: str) -> tuple[str, str]:
    """Normalize SKILL.md YAML frontmatter to portable single-line quoted name & description."""
    m = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", text, re.S)
    body = text
    name = fallback_name
    desc = f"Portable skill package for {fallback_name}."
    if m:
        raw_fm, body = m.group(1), m.group(2)
        lines = raw_fm.splitlines()
        idx = 0
        while idx < len(lines):
            line = lines[idx]
            km = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
            if not km:
                idx += 1
                continue
            key, rest = km.group(1), km.group(2).strip()
            idx += 1
            if rest in {">", ">-", "|", "|-"} or not rest:
                parts: list[str] = []
                while idx < len(lines) and (lines[idx].startswith("  ") or lines[idx].startswith("\t") or not lines[idx].strip()):
                    if lines[idx].strip():
                        parts.append(lines[idx].strip())
                    idx += 1
                val = " ".join(parts) if parts else rest
            else:
                val = rest.strip("\"'")
            if key == "name" and val:
                raw_n = val.strip()
                if ".." in raw_n or raw_n.startswith("."):
                    raise ValueError(f"invalid portable skill name: {val!r}")
                name = re.sub(r"[^a-z0-9._-]+", "-", raw_n.lower()).strip(".-")
                if not name or ".." in name or name.startswith(".") or not _SLUG_RE.fullmatch(name):
                    raise ValueError(f"invalid portable skill name: {val!r}")
            elif key == "description" and val:
                desc = re.sub(r"\s+", " ", val).strip()
    if not name or ".." in name or name.startswith(".") or not _SLUG_RE.fullmatch(name):
        raise ValueError(f"invalid portable skill name: {name!r}")
    esc_desc = desc.replace("\\", "\\\\").replace('"', '\\"')
    clean_fm = f'---\nname: "{name}"\ndescription: "{esc_desc}"\n---\n\n'
    return name, clean_fm + body.lstrip("\r\n")


def _remap_rel_path(rel_posix: str) -> str:
    if rel_posix == "SKILL.md":
        return rel_posix
    p = Path(rel_posix)
    suf = p.suffix.lower()
    if suf in _JS_REMAP:
        return p.with_suffix(".js").as_posix() if suf else f"{rel_posix}.js"
    if suf in _TXT_REMAP:
        return (p.with_suffix(".txt") if suf else Path(f"{rel_posix}.txt")).as_posix()
    return rel_posix


def export_portable_skill(
    skill_dir: Path,
    out_dir: Path,
    *,
    max_zip_entries: int = 88,
    repo_meta: dict[str, object] | None = None,
) -> dict[str, object]:
    """Export a single skill directory into a portable <=max_zip_entries ZIP package."""
    if repo_meta is not None and not filter_active_source_repos([repo_meta]):
        raise ValueError("refusing export from archived, disabled, or forked source repository")
    src = Path(skill_dir).resolve()
    skill_md = src / "SKILL.md"
    if not src.is_dir() or not skill_md.is_file() or skill_md.is_symlink():
        raise ValueError(f"missing SKILL.md in {src}")

    remapped: dict[str, str] = {}
    files_to_pack: list[tuple[str, bytes]] = []
    subdirs: set[str] = set()
    for root, dnames, fnames in os.walk(src, followlinks=False):
        dnames[:] = sorted(d for d in dnames if d not in _SKIP_NAMES and not (Path(root) / d).is_symlink())
        for fn in sorted(fnames):
            if fn in _SKIP_NAMES or fn.endswith(".pyc"):
                continue
            fp = Path(root) / fn
            if fp.is_symlink() or not fp.is_file():
                continue
            rel = fp.relative_to(src).as_posix()
            if rel == "SKILL.md":
                continue
            mapped = _remap_rel_path(rel)
            if mapped != rel:
                remapped[rel] = mapped
            parent = Path(mapped).parent.as_posix()
            if parent != ".":
                parts = parent.split("/")
                for i in range(1, len(parts) + 1):
                    subdirs.add("/".join(parts[:i]) + "/")
            files_to_pack.append((mapped, fp.read_bytes()))

    skill_name, norm_md = normalize_portable_frontmatter(skill_md.read_text(encoding="utf-8"), src.name)
    for old_rel, new_rel in sorted(remapped.items(), key=lambda kv: -len(kv[0])):
        pat = re.compile(rf"(?<![A-Za-z0-9_./-])(\./)?{re.escape(old_rel)}(?![A-Za-z0-9_./-])")
        norm_md = pat.sub(lambda m, rep=new_rel: (m.group(1) or "") + rep, norm_md)
    files_to_pack.insert(0, ("SKILL.md", norm_md.encode("utf-8")))

    total_entries = len(files_to_pack) + len(subdirs)
    if total_entries > max_zip_entries:
        raise ValueError(f"archive entry count {total_entries} exceeds max_zip_entries {max_zip_entries}")

    out_root = Path(out_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    raw_zip_path = out_root / f"{skill_name}.zip"
    if raw_zip_path.is_symlink():
        raise ValueError(f"refusing to overwrite symlink archive: {raw_zip_path}")
    zip_path = raw_zip_path.resolve()
    if zip_path.parent != out_root:
        raise ValueError(f"portable archive path escapes out_dir: {skill_name!r}")
    epoch = (1980, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for d_entry in sorted(subdirs):
            zi = zipfile.ZipInfo(d_entry, date_time=epoch)
            zi.create_system = 3
            zi.external_attr = 0o040755 << 16
            zi.compress_type = zipfile.ZIP_STORED
            zf.writestr(zi, b"")
        for arc_rel, payload in sorted(files_to_pack, key=lambda kv: (kv[0] != "SKILL.md", kv[0])):
            zi = zipfile.ZipInfo(arc_rel, date_time=epoch)
            zi.create_system = 3
            zi.external_attr = 0o100644 << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, payload)
    return {
        "ok": True,
        "skill_name": skill_name,
        "zip_path": str(zip_path),
        "file_count": len(files_to_pack),
        "dir_count": len(subdirs),
        "total_entries": total_entries,
        "max_zip_entries": max_zip_entries,
        "remapped": remapped,
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_backup_before_delete(targets: list[str | Path], backup_roots: list[str | Path]) -> dict[str, object]:
    if not targets:
        return {"ok": False, "verified": [], "missing_or_mismatched": [{"target": "", "reason": "empty-targets"}]}
    digests: dict[str, Path] = {}
    for raw_r in backup_roots:
        rp = Path(raw_r).expanduser()
        if rp.is_dir():
            for f in sorted(rp.resolve().rglob("*")):
                if f.is_file() and not f.is_symlink():
                    digests.setdefault(_sha256(f), f)
    verified, missing = [], []
    for raw_t in targets:
        tp = Path(raw_t).expanduser()
        if not tp.is_file() or tp.is_symlink():
            missing.append({"target": str(raw_t), "reason": "target-missing-or-symlink"})
            continue
        d = _sha256(tp)
        if d in digests:
            verified.append({"target": str(raw_t), "backup_path": str(digests[d]), "sha256": d})
        else:
            missing.append({"target": str(raw_t), "reason": "backup-missing-or-sha256-mismatch"})
    return {"ok": not missing and len(verified) == len(targets), "verified": verified, "missing_or_mismatched": missing}


def validate_repo_import_manifest(manifest: dict[str, object], *, dest_root: Path | None = None, verify_files: bool = False) -> list[str]:
    if not isinstance(manifest, dict):
        return ["manifest-not-object"]
    errs: list[str] = []
    if manifest.get("schema_version") != 1:
        errs.append("schema_version")
    for k in ("source_repo", "dest_repo"):
        if not isinstance(manifest.get(k), str) or "/" not in str(manifest[k]).strip():
            errs.append(k)
    if not isinstance(manifest.get("source_commit"), str) or not _HEX_RE.fullmatch(str(manifest["source_commit"]).strip()):
        errs.append("source_commit")
    entries = manifest.get("entries")
    if not isinstance(entries, list) or not entries:
        return [*errs, "entries"]
    for i, row in enumerate(entries):
        if not isinstance(row, dict):
            errs.append(f"entries[{i}]")
            continue
        for k in ("source_path", "dest_path", "license"):
            v = row.get(k)
            if not isinstance(v, str) or not v.strip() or "\\" in v or Path(v).is_absolute() or ".." in Path(v).parts or "\x00" in v:
                errs.append(f"entries[{i}].{k}")
        sha = row.get("sha256")
        if not isinstance(sha, str) or not _SHA_RE.fullmatch(sha.strip()):
            errs.append(f"entries[{i}].sha256")
        if row.get("disposition") not in _DISPOSITIONS:
            errs.append(f"entries[{i}].disposition")
        if verify_files and dest_root is not None and isinstance(row.get("dest_path"), str) and isinstance(sha, str):
            base_d = Path(dest_root).resolve()
            raw_dp = row["dest_path"]
            cur = base_d
            bad_sym = False
            for part in Path(raw_dp).parts:
                if part in ("", ".", "..") or "\\" in part:
                    bad_sym = True
                    break
                cur = cur / part
                if cur.is_symlink():
                    bad_sym = True
                    break
            dp = cur.resolve()
            if bad_sym or Path(raw_dp).is_absolute() or not dp.is_relative_to(base_d) or not dp.is_file() or _sha256(dp) != sha.strip():
                errs.append(f"entries[{i}].dest_verify")
    return errs



def _safe_non_symlink_path(base: Path, target: Path) -> bool:
    try:
        rel = target.relative_to(base)
    except ValueError:
        return False
    cur = base
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            return False
    return (target.is_file() or target.is_dir()) and target.resolve().is_relative_to(base.resolve())


def resolve_chaos_uri(
    uri: str,
    repo_root: Path | None = None,
    *,
    include_siblings: bool = True,
) -> dict[str, object]:
    """Resolve logical chaos://<repo-id>/<path> URI without hardcoding sibling paths."""
    raw_in = str(uri or "")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw_in):
        return {"status": "BROKEN", "uri": raw_in, "repo_id": "", "rel_path": "", "path": None, "reason": "control-char"}
    raw = raw_in.strip()
    m = re.fullmatch(r"chaos://([a-z0-9][a-z0-9._-]*)/([^?#\s]+)", raw)
    if not m:
        return {"status": "BROKEN", "uri": raw, "repo_id": "", "rel_path": "", "path": None, "reason": "malformed-uri"}
    repo_id, rel_path = m.group(1), m.group(2)
    rel_no_trail = rel_path[:-1] if rel_path.endswith("/") else rel_path
    parts = rel_no_trail.split("/") if rel_no_trail else []
    if (
        not parts
        or rel_path.startswith("/")
        or "\\" in rel_path
        or Path(rel_path).is_absolute()
        or any(p in {"", ".", ".."} for p in parts)
        or (len(parts[0]) >= 2 and parts[0][1] == ":" and parts[0][0].isalpha())
    ):
        return {"status": "BROKEN", "uri": raw, "repo_id": repo_id, "rel_path": rel_path, "path": None, "reason": "unsafe-path"}
    by_id = {str(entry["id"]): entry for entry in SKILL_REPOS}
    entry = by_id.get(repo_id)
    if entry is None:
        return {"status": "BROKEN", "uri": raw, "repo_id": repo_id, "rel_path": rel_path, "path": None, "reason": "unknown-repo-id"}
    base_res = Path(repo_root).resolve() if repo_root is not None else None
    if repo_id == "chaos-engine" and base_res is not None:
        target = base_res / rel_path
        if _safe_non_symlink_path(base_res, target):
            return {"status": "RESOLVED", "uri": raw, "repo_id": repo_id, "rel_path": rel_path, "path": str(target.resolve())}
        return {"status": "BROKEN", "uri": raw, "repo_id": repo_id, "rel_path": rel_path, "path": None, "reason": "missing-in-local-repo"}
    # Search configured overlay roots matching repo_id
    for root_info in configured_overlay_roots(base_res, include_siblings=include_siblings):
        sid = str(root_info["source_id"])
        if sid == repo_id or sid.startswith(f"{repo_id}:"):
            cand_root = Path(str(root_info["root"])).resolve()
            cand = cand_root / rel_path
            if _safe_non_symlink_path(cand_root, cand):
                return {"status": "RESOLVED", "uri": raw, "repo_id": repo_id, "rel_path": rel_path, "path": str(cand.resolve())}
            return {"status": "BROKEN", "uri": raw, "repo_id": repo_id, "rel_path": rel_path, "path": None, "reason": "missing-in-mounted-repo"}
    return {"status": "OPTIONAL_ABSENT", "uri": raw, "repo_id": repo_id, "rel_path": rel_path, "path": None, "reason": "repo-not-mounted"}


def verify_chaos_links(repo_root: Path, *, include_siblings: bool = True) -> dict[str, object]:
    """Scan markdown files under harness/ and addons/ for chaos:// URIs and verify resolution."""
    base = Path(repo_root).resolve()
    uri_re = re.compile(r"chaos://[a-z0-9][a-z0-9._-]*/[^\s)\]`\"'>]+")
    checked = 0
    broken: list[dict[str, object]] = []
    optional_absent: list[dict[str, object]] = []
    for sub in ("harness/skills", "harness/references", "addons"):
        sdir = base / sub
        if not sdir.is_dir():
            continue
        for md in sorted(sdir.rglob("*.md")):
            if md.is_symlink() or not md.is_file():
                continue
            rel_md = md.relative_to(base).as_posix()
            for uri in uri_re.findall(md.read_text(encoding="utf-8", errors="replace")):
                checked += 1
                res = resolve_chaos_uri(uri, repo_root=base, include_siblings=include_siblings)
                if res["status"] == "BROKEN":
                    broken.append({"file": rel_md, **res})
                elif res["status"] == "OPTIONAL_ABSENT":
                    optional_absent.append({"file": rel_md, **res})
    return {"ok": not broken, "checked": checked, "broken": broken, "optional_absent": optional_absent}


def resolve_skill_repo(repo_id: str, repo_root: Path | None = None, *, include_siblings: bool = True) -> Path | None:
    """Resolve a registered skill repo: env overlay, then cache, then public sibling."""
    clean = str(repo_id or "").strip()
    by_id = {str(entry["id"]): entry for entry in SKILL_REPOS}
    entry = by_id.get(clean)
    if entry is None:
        return None
    if clean == "chaos-engine" and repo_root is not None:
        hit = _usable_dir(Path(repo_root))
        if hit is not None:
            return hit
    for root_info in configured_overlay_roots(repo_root, include_siblings=include_siblings):
        sid = str(root_info["source_id"])
        if sid == clean or sid.startswith(f"{clean}:"):
            return Path(str(root_info["root"]))
    return None


def skill_repo_status(repo_root: Path | None = None, *, include_siblings: bool = True) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for entry in skill_repo_registry():
        repo_id = str(entry["id"])
        path = resolve_skill_repo(repo_id, repo_root, include_siblings=include_siblings)
        rows.append({
            "id": repo_id,
            "repo": entry.get("repo"),
            "kind": entry.get("kind"),
            "resolved": str(path) if path is not None else None,
            "present": path is not None,
        })
    return rows


def fetch_public_skill_repos(
    *,
    cache_dir: Path | None = None,
    repo_ids: list[str] | None = None,
    update: bool = False,
) -> dict[str, object]:
    """Clone missing public skill repos into the cache. Private brains are never fetched here."""
    dest_root = Path(cache_dir).expanduser() if cache_dir is not None else skill_cache_root()
    dest_root.mkdir(parents=True, exist_ok=True)
    if dest_root.is_symlink():
        return {"ok": False, "error": "cache-dir-is-symlink", "results": []}
    wanted = {str(x) for x in repo_ids} if repo_ids else None
    results: list[dict[str, object]] = []
    ok = True
    for entry in SKILL_REPOS:
        repo_id = str(entry["id"])
        if str(entry.get("kind")) != "public" or repo_id == "chaos-engine":
            continue
        if wanted is not None and repo_id not in wanted:
            continue
        slug = str(entry.get("repo") or "")
        if not _REPO_SLUG_RE.fullmatch(slug):
            ok = False
            results.append({"id": repo_id, "status": "invalid-repo", "repo": slug})
            continue
        dest = dest_root / repo_id
        if dest.is_symlink():
            ok = False
            results.append({"id": repo_id, "status": "symlink-dest", "path": str(dest)})
            continue
        if dest.is_dir() and not update:
            results.append({"id": repo_id, "status": "present", "path": str(dest.resolve())})
            continue
        url = f"https://github.com/{slug}.git"
        cmd = ["git", "clone", "--depth", "1", "--", url, str(dest)] if not dest.exists() else ["git", "-C", str(dest), "pull", "--ff-only"]
        try:
            proc = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            ok = False
            results.append({"id": repo_id, "status": "fetch-failed", "error": str(exc)})
            continue
        if proc.returncode != 0:
            ok = False
            results.append({"id": repo_id, "status": "fetch-failed", "error": (proc.stderr or proc.stdout or "")[-400:]})
            continue
        results.append({"id": repo_id, "status": "fetched" if not update else "updated", "path": str(dest.resolve())})
    if wanted is not None:
        known = {str(e["id"]) for e in SKILL_REPOS if str(e.get("kind")) == "public"}
        for missing in sorted(wanted - known - {"chaos-engine"}):
            ok = False
            results.append({"id": missing, "status": "unknown-or-private"})
    return {"ok": ok, "cache_dir": str(dest_root.resolve()), "results": results}


def audit_tree_zip_budgets(repo_root: Path, *, max_zip_entries: int = 88) -> dict[str, object]:
    """Audit skill directories for portable ZIP entry count <= max_zip_entries."""
    base = Path(repo_root).resolve()
    rows: list[dict[str, object]] = []
    violations: list[dict[str, object]] = []
    for sub in ("harness/skills", ".chaos-engine-user/skills"):
        sdir = base / sub
        if not sdir.is_dir():
            continue
        for child in sorted(sdir.iterdir()):
            if not child.is_dir() or child.is_symlink() or not (child / "SKILL.md").is_file():
                continue
            files = 0
            subdirs: set[str] = set()
            for r, dnames, fnames in os.walk(child, followlinks=False):
                dnames[:] = sorted(d for d in dnames if d not in _SKIP_NAMES and not (Path(r) / d).is_symlink())
                for fn in sorted(fnames):
                    if fn in _SKIP_NAMES or fn.endswith(".pyc"):
                        continue
                    fp = Path(r) / fn
                    if fp.is_symlink() or not fp.is_file():
                        continue
                    parent = fp.relative_to(child).parent.as_posix()
                    if parent != ".":
                        parts = parent.split("/")
                        for i in range(1, len(parts) + 1):
                            subdirs.add("/".join(parts[:i]) + "/")
                    files += 1
            total = files + len(subdirs)
            row = {"skill": child.name, "path": child.relative_to(base).as_posix(), "file_count": files, "dir_count": len(subdirs), "total_entries": total, "max_zip_entries": max_zip_entries}
            rows.append(row)
            if total > max_zip_entries:
                violations.append(row)
    return {"ok": not violations, "count": len(rows), "violations": violations, "skills": rows}

def main(argv: list[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if raw_args and raw_args[0] == "fetch":
        fp = argparse.ArgumentParser(prog="skill_overlay_ctl.py fetch")
        fp.add_argument("--repo", action="append", default=[])
        fp.add_argument("--cache-dir", type=Path, default=None)
        fp.add_argument("--update", action="store_true")
        ns = fp.parse_args(raw_args[1:])
        report = fetch_public_skill_repos(cache_dir=ns.cache_dir, repo_ids=ns.repo or None, update=ns.update)
        print(json.dumps(report, indent=2))
        return 0 if report["ok"] else 1
    if raw_args and raw_args[0] == "export-portable":
        ep = argparse.ArgumentParser(prog="skill_overlay_ctl.py export-portable")
        ep.add_argument("--skill-dir", type=Path, required=True)
        ep.add_argument("--out-dir", type=Path, required=True)
        ep.add_argument("--max-zip-entries", type=int, default=88)
        ep.add_argument("--repo-meta-json", type=str, default=None)
        ns = ep.parse_args(raw_args[1:])
        meta = json.loads(ns.repo_meta_json) if ns.repo_meta_json else None
        try:
            rep = export_portable_skill(ns.skill_dir, ns.out_dir, max_zip_entries=ns.max_zip_entries, repo_meta=meta)
        except ValueError as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
            return 1
        print(json.dumps(rep, indent=2))
        return 0

    ap = argparse.ArgumentParser(description="Cross-repo skill overlay & audit helper")
    ap.add_argument("--root", type=Path, default=None)
    ap.add_argument("--list-registry", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--discover", action="store_true")
    ap.add_argument("--resolve", type=str, default=None)
    ap.add_argument("--verify-backup", nargs="*", default=None)
    ap.add_argument("--backup-root", action="append", default=[])
    ap.add_argument("--validate-import-manifest", type=Path, default=None)
    ap.add_argument("--dest-root", type=Path, default=None)
    ap.add_argument("--verify-links", action="store_true")
    ap.add_argument("--audit-tree", action="store_true")
    ap.add_argument("--max-zip-entries", type=int, default=88)
    args = ap.parse_args(raw_args)
    if args.list_registry:
        print(json.dumps(skill_repo_registry(), indent=2))
        return 0
    if args.status:
        print(json.dumps(skill_repo_status(args.root), indent=2))
        return 0
    if args.discover:
        print(json.dumps(discover_external_skills(args.root), indent=2))
        return 0
    if args.resolve:
        hit = resolve_skill_path(args.resolve, args.root)
        if hit:
            print(hit)
            return 0
        return 1
    if args.verify_backup is not None:
        rep = verify_backup_before_delete(args.verify_backup, args.backup_root)
        print(json.dumps(rep, indent=2))
        return 0 if rep["ok"] else 1
    if args.validate_import_manifest is not None:
        doc = json.loads(args.validate_import_manifest.read_text(encoding="utf-8"))
        errs = validate_repo_import_manifest(doc, dest_root=args.dest_root, verify_files=args.dest_root is not None)
        print(json.dumps({"ok": not errs, "errors": errs}, indent=2))
        return 0 if not errs else 1
    if args.verify_links:
        rep = verify_chaos_links(args.root or Path.cwd())
        print(json.dumps(rep, indent=2))
        return 0 if rep["ok"] else 1
    if args.audit_tree:
        rep = audit_tree_zip_budgets(args.root or Path.cwd(), max_zip_entries=args.max_zip_entries)
        print(json.dumps(rep, indent=2))
        return 0 if rep["ok"] else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
