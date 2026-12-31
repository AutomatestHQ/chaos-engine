#!/usr/bin/env python3
"""Multi-repo history consolidation preflight & bloat firewall (`tool.py git-consolidate-plan`, #712)."""
from __future__ import annotations
import argparse
import json
import re
import subprocess  # nosec B404
import sys
from pathlib import Path
from typing import Any
from runtime import client_name_scrub
DEFAULT_MAX_BLOB_BYTES = 1048576
_SECRET_PAT = re.compile(r"(?:AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]+PRIVATE KEY-----)")
def _scan_git_repo_objects(repo: Path, max_blob_bytes: int, denylist: tuple[str, ...]) -> tuple[list[dict[str, Any]], list[str]]:
    bloated: list[dict[str, Any]] = []
    flagged_paths: list[str] = []
    if not (repo / ".git").exists() and not (repo / "HEAD").is_file():
        return bloated, flagged_paths
    rev = subprocess.run(["git", "-C", str(repo), "rev-list", "--objects", "--all"], capture_output=True, text=True, check=False)
    if rev.returncode == 0 and rev.stdout.strip():
        lines = rev.stdout.splitlines()
        batch_in = "\n".join(ln.split(" ", 1)[0] for ln in lines if ln.strip()) + "\n"
        names = {ln.split(" ", 1)[0]: (ln.split(" ", 1)[1] if " " in ln else "") for ln in lines if ln.strip()}
        cat = subprocess.run(
            ["git", "-C", str(repo), "cat-file", "--batch-check=%(objecttype) %(objectsize) %(objectname)"],
            input=batch_in,
            capture_output=True,
            text=True,
            check=False,
        )
        for row in cat.stdout.splitlines():
            parts = row.split(" ", 2)
            if len(parts) == 3 and parts[0] == "blob":
                size, oid = int(parts[1]), parts[2]
                if size > max_blob_bytes:
                    bloated.append({"repo": repo.name, "path": names.get(oid, oid), "bytes": size, "oid": oid})
    for p in sorted(repo.rglob("*")):
        if not p.is_file() or ".git" in p.parts:
            continue
        if p.stat().st_size > max_blob_bytes and not any(b.get("path") == p.relative_to(repo).as_posix() for b in bloated):
            bloated.append({"repo": repo.name, "path": p.relative_to(repo).as_posix(), "bytes": p.stat().st_size, "oid": "working-tree"})
        txt = p.read_text(encoding="utf-8", errors="replace") if p.stat().st_size <= max_blob_bytes else ""
        if _SECRET_PAT.search(txt) or (denylist and client_name_scrub.findings_in_text(txt, denylist, surface=p.name)):
            flagged_paths.append(f"{repo.name}:{p.relative_to(repo).as_posix()}")
    return bloated, flagged_paths
def plan_consolidation(
    sources: list[Path],
    *,
    target: Path,
    max_blob_bytes: int = DEFAULT_MAX_BLOB_BYTES,
    archive_dir: str = "issues-archive",
    retire_sources: bool = False,
    confirm_token: str = "",
    remote_verified: bool = False,
    denylist: tuple[str, ...] | None = None,
) -> tuple[int, dict[str, Any]]:
    """Validate pre-rewrite binary bloat, flagged files, archive targets, and restore proof."""
    deny = denylist if denylist is not None else client_name_scrub.load_denylist()
    all_bloat: list[dict[str, Any]] = []
    all_flagged_paths: list[str] = []
    plan_steps: list[dict[str, Any]] = []
    has_confirm = bool(confirm_token.strip())
    for src in sources:
        if not src.exists():
            return 2, {"status": "FAIL", "error": f"missing source repo: {src}"}
        bloat, hits = _scan_git_repo_objects(src, max_blob_bytes, deny)
        all_bloat.extend(bloat)
        all_flagged_paths.extend(hits)
        subdir = src.name.removesuffix(".git")
        plan_steps.append({
            "source": str(src),
            "mirror": str(target / ".mirrors" / f"{subdir}.git"),
            "filter_command": ["git", "filter-repo", "--to-subdirectory-filter", subdir],
            "issues_archive": f"{archive_dir}/{subdir}/issues.json",
        })
    reasons: list[str] = []
    if all_bloat:
        reasons.append(f"binary bloat > {max_blob_bytes} B detected ({len(all_bloat)} objects); quarantine to Releases/LFS before filter-repo")
    if all_flagged_paths:
        reasons.append(f"secret/client scan hits in source history ({len(all_flagged_paths)} files)")
    if retire_sources and (not remote_verified or not has_confirm):
        reasons.append("retiring sources requires verified remote restore proof and explicit --confirm-token")
    code = 2 if reasons else 0
    return code, {
        "status": "FAIL" if reasons else "PASS",
        "reasons": reasons,
        "binary_bloat_quarantine": all_bloat,
        "secret_hits": all_flagged_paths,
        "steps": plan_steps,
    }
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="tool.py git-consolidate-plan", description=__doc__)
    p.add_argument("--source", type=Path, action="append", required=True)
    p.add_argument("--target", type=Path, required=True)
    p.add_argument("--max-blob-bytes", type=int, default=DEFAULT_MAX_BLOB_BYTES)
    p.add_argument("--archive-dir", default="issues-archive")
    p.add_argument("--retire-sources", action="store_true")
    p.add_argument("--confirm-token", default="")
    p.add_argument("--remote-verified", action="store_true")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    code, res = plan_consolidation(
        a.source,
        target=a.target,
        max_blob_bytes=a.max_blob_bytes,
        archive_dir=a.archive_dir,
        retire_sources=a.retire_sources,
        confirm_token=a.confirm_token,
        remote_verified=a.remote_verified,
    )
    sys.stdout.write(json.dumps(res, indent=2) + "\n")
    return code
if __name__ == "__main__":
    raise SystemExit(main())
