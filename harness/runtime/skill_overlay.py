#!/usr/bin/env python3
"""Cross-repo skill-overlay resolver, backup verifier, and import-manifest validator."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

SKILL_REPOS: tuple[dict[str, object], ...] = (
    {"id": "chaos-engine", "repo": "AutomatestHQ/chaos-engine", "kind": "public", "siblings": ("chaos-engine",), "skill_dirs": ("harness/skills", "addons")},
    {"id": "shaft-skills", "repo": "AutomatestHQ/shaft", "kind": "public", "siblings": ("shaft", "SHAFT_ENGINE"), "skill_dirs": ("shaft-skills",)},
    {"id": "chaos-cut", "repo": "AutomatestHQ/chaos-cut", "kind": "public", "siblings": ("chaos-cut",), "skill_dirs": ("skills",)},
    {"id": "chaos-control", "repo": "AutomatestHQ/chaos-control", "kind": "public", "siblings": ("chaos-control",), "skill_dirs": ("skills",)},
    {"id": "chaos-terminal", "repo": "AutomatestHQ/chaos-terminal", "kind": "public", "siblings": ("chaos-terminal",), "skill_dirs": ("skills",)},
    {"id": "automatest-brain", "repo": "AutomatestHQ/automatest-brain", "kind": "private-overlay", "env": "AUTOMATEST_BRAIN_DIR", "siblings": ("automatest-brain",), "skill_dirs": ("skills", "brand/automatest/skills", "brand/automatest/from-chaos-cut/skills")},
    {"id": "brand-overlay", "repo": "optional-brand-overlay", "kind": "private-overlay", "env_list": ("CHAOS_ENGINE_SKILL_OVERLAY_PATH", "CHAOSCUT_BRAND_OVERLAY", "CHAOSCUT_BRAND_OVERLAY_PATH", "SKILL_OVERLAY_PATH"), "siblings": (), "skill_dirs": (".", "skills", "from-chaos-cut/skills")},
)
_HEX_RE = re.compile(r"^[0-9a-f]{7,40}$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_DISPOSITIONS = frozenset({"public-portable", "private-overlay", "brand-neutral-template"})


def skill_repo_registry() -> list[dict[str, object]]:
    return [dict(item) for item in SKILL_REPOS]


def _env_dirs(var: str) -> list[Path]:
    out: list[Path] = []
    for raw in os.environ.get(var, "").split(os.pathsep):
        tok = raw.strip()
        if tok:
            p = Path(tok).expanduser()
            if p.is_dir() and p.resolve() not in out:
                out.append(p.resolve())
    return out


def configured_overlay_roots(repo_root: Path | None = None, *, include_siblings: bool = True) -> list[dict[str, object]]:
    roots: list[dict[str, object]] = []
    seen: set[Path] = set()

    def _add(src: str, kind: str, base: Path, subs: tuple[str, ...]) -> None:
        res = base.resolve()
        if res in seen or not res.is_dir():
            return
        seen.add(res)
        dirs = [res if s == "." else res / s for s in subs if (res if s == "." else res / s).is_dir()]
        if dirs:
            roots.append({"source_id": src, "kind": kind, "root": res, "skill_dirs": dirs})

    for p in _env_dirs("CHAOS_ENGINE_SKILL_OVERLAY_PATH") + _env_dirs("SKILL_OVERLAY_PATH"):
        _add("skill-overlay-path", "overlay", p, (".", "skills", "shaft-skills", "harness/skills"))
    for p in _env_dirs("CHAOSCUT_BRAND_OVERLAY"):
        _add("brand-overlay", "private-overlay", p, (".", "skills", "from-chaos-cut/skills"))
    for p in _env_dirs("AUTOMATEST_BRAIN_DIR"):
        _add("automatest-brain", "private-overlay", p, ("skills", "brand/automatest/skills", "brand/automatest/from-chaos-cut/skills"))
    for p in _env_dirs("CHAOSCUT_BRAND_OVERLAY_PATH"):
        _add(f"brand-overlay:{p.name}", "private-overlay", p, (".", "skills", "from-chaos-cut/skills"))

    if include_siblings and repo_root is not None:
        base_res = Path(repo_root).resolve()
        for entry in SKILL_REPOS[1:]:
            for sib in entry.get("siblings", ()):  # type: ignore[union-attr]
                cand = base_res.parent / str(sib)
                if cand.is_dir() and cand.resolve() != base_res:
                    _add(str(entry["id"]), str(entry["kind"]), cand, tuple(entry["skill_dirs"]))  # type: ignore[arg-type]
    return roots


def discover_external_skills(repo_root: Path | None = None, *, include_siblings: bool = True) -> dict[str, dict[str, object]]:
    catalog: dict[str, dict[str, object]] = {}
    for item in configured_overlay_roots(repo_root, include_siblings=include_siblings):
        for sdir in item["skill_dirs"]:  # type: ignore[union-attr]
            for child in sorted(Path(sdir).iterdir()):
                if child.is_dir() and not child.is_symlink() and (child / "SKILL.md").is_file() and child.name not in catalog:
                    catalog[child.name] = {"name": child.name, "source_id": str(item["source_id"]), "kind": str(item["kind"]), "path": str(child / "SKILL.md")}
    return catalog


def resolve_skill_path(skill_name: str, repo_root: Path | None = None, *, include_siblings: bool = True) -> Path | None:
    clean = skill_name.strip().strip("/")
    if not clean or "/" in clean or "\\" in clean or clean in {".", ".."}:
        return None
    if repo_root is not None:
        base = Path(repo_root).resolve()
        for cand in (base / "harness/skills" / clean / "SKILL.md", base / "skills" / clean / "SKILL.md", base / "addons" / clean / "SKILL.md"):
            if cand.is_file():
                return cand
        if (base / "addons").is_dir():
            for nested in sorted((base / "addons").glob(f"*/skills/{clean}/SKILL.md")):
                if nested.is_file():
                    return nested
    hit = discover_external_skills(repo_root, include_siblings=include_siblings).get(clean)
    return Path(str(hit["path"])) if hit else None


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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Cross-repo skill overlay & audit helper")
    ap.add_argument("--root", type=Path, default=None)
    ap.add_argument("--list-registry", action="store_true")
    ap.add_argument("--discover", action="store_true")
    ap.add_argument("--resolve", type=str, default=None)
    ap.add_argument("--verify-backup", nargs="*", default=None)
    ap.add_argument("--backup-root", action="append", default=[])
    ap.add_argument("--validate-import-manifest", type=Path, default=None)
    ap.add_argument("--dest-root", type=Path, default=None)
    args = ap.parse_args(argv)
    if args.list_registry:
        print(json.dumps(skill_repo_registry(), indent=2))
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
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
