"""CLI helper to validate and atomically write admin-merge-receipt.json (0600) (#1405)."""
from __future__ import annotations

import json
import os
import stat
import sys
from collections.abc import Callable
from pathlib import Path

_RECEIPT_MOD = None


def _load_receipt_mod():
    global _RECEIPT_MOD
    if _RECEIPT_MOD is None:
        hooks_dir = Path(__file__).resolve().parents[1]
        if str(hooks_dir.parent) not in sys.path:
            sys.path.insert(0, str(hooks_dir.parent))
        from hooks import _part_loader
        _RECEIPT_MOD = _part_loader.load_module(
            "ce_admin_receipt_cli_policy",
            Path(__file__).resolve().with_name("admin_receipt.py"),
            cache=True,
        )
    return _RECEIPT_MOD


def _reject_symlink_ancestors(parent: Path) -> None:
    cur = parent if parent.is_absolute() else (Path.cwd() / parent)
    if ".." in cur.parts:
        raise ValueError(f"refusing traversal in receipt directory: {cur}")
    while True:
        if os.path.lexists(cur):
            lst = os.lstat(cur)
            is_root_alias = (
                sys.platform == "darwin"
                and len(cur.parts) == 2
                and cur.parts[0] == "/"
                and cur.parts[1] in {"tmp", "var", "etc"}
                and stat.S_ISLNK(lst.st_mode)
                and os.readlink(cur) in {f"private/{cur.parts[1]}", f"/private/{cur.parts[1]}"}
            )
            if not is_root_alias and (stat.S_ISLNK(lst.st_mode) or getattr(cur, "is_junction", lambda: False)()):
                raise ValueError(f"refusing symlink receipt directory: {cur}")
            if not is_root_alias and not stat.S_ISDIR(lst.st_mode):
                raise ValueError(f"refusing non-directory receipt parent: {cur}")
        if cur.parent == cur:
            break
        cur = cur.parent


def _write_atomic_0600(target: Path, payload: bytes) -> None:
    import tempfile
    parent = target.parent
    _reject_symlink_ancestors(parent)
    parent.mkdir(parents=True, exist_ok=True)
    _reject_symlink_ancestors(parent)
    if os.path.lexists(target):
        lst = os.lstat(target)
        if stat.S_ISLNK(lst.st_mode):
            raise ValueError(f"refusing symlink receipt path: {target}")
        if not stat.S_ISREG(lst.st_mode):
            raise ValueError(f"refusing non-regular receipt path: {target}")
    fd, tmp_name = tempfile.mkstemp(prefix=".admin-merge-receipt.", suffix=".tmp", dir=parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            if hasattr(os, "fchmod"):
                os.fchmod(fh.fileno(), 0o600)
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def write_receipt(
    *,
    repo: str,
    pr_number: int,
    review_rounds: int,
    ci_rounds: int,
    p1_failures: int,
    followup_issues: list[str],
    out_path: Path | None = None,
    cwd: Path | None = None,
    issue_verifier: Callable[[str, str, int, str], tuple[bool, str]] | None = None,
) -> Path:
    ar = _load_receipt_mod()
    if type(pr_number) is not int or pr_number <= 0:
        raise ValueError("pr_number must be a positive integer.")
    doc = {
        "repo": repo,
        "pr_number": pr_number,
        "review_rounds": review_rounds,
        "ci_rounds": ci_rounds,
        "p1_failures": p1_failures,
        "followup_issues": list(followup_issues),
    }
    err = ar.validate_admin_receipt(doc, target_repo=repo, target_pr=pr_number, issue_verifier=issue_verifier)
    if err:
        raise ValueError(err)
    base = Path.cwd() if cwd is None else Path(cwd)
    if out_path is not None and str(out_path).strip() in {"", "."}:
        raise ValueError("admin receipt --out path must not be empty.")
    explicit = None
    if out_path is not None:
        raw_out = Path(out_path)
        explicit = raw_out if raw_out.is_absolute() else (base / raw_out)
    resolved, path_err = ar._resolve_receipt_path(base, {}, explicit)
    if path_err or resolved is None:
        raise ValueError(path_err or "admin receipt path unavailable.")
    payload = (json.dumps(doc, indent=2, sort_keys=True) + "\n").encode("utf-8")
    if len(payload) > ar.MAX_RECEIPT_BYTES:
        raise ValueError("admin receipt exceeds size limit.")
    _write_atomic_0600(resolved, payload)
    return resolved


def main(
    argv: list[str] | None = None,
    *,
    cwd: Path | None = None,
    issue_verifier: Callable[[str, str, int, str], tuple[bool, str]] | None = None,
) -> int:
    import argparse
    parser = argparse.ArgumentParser(
        prog="tool.py admin-merge-receipt",
        description="Validate required fields + open ci-followup issue and atomically write admin-merge-receipt.json (0600).",
    )
    parser.add_argument("--repo", required=True, help="owner/repo")
    parser.add_argument("--pr-number", required=True, type=int, help="positive pull request number")
    parser.add_argument("--review-rounds", required=True, type=int, help="integer in 1..2")
    parser.add_argument("--ci-rounds", required=True, type=int, help="integer >= 2")
    parser.add_argument("--p1-failures", required=True, type=int, help="must be 0")
    parser.add_argument("--followup-issue", action="append", required=True, dest="followup_issues", help="open ci-followup issue HTTPS URL (repeatable)")
    parser.add_argument("--out", type=str, default=None, help="output path (defaults to CHAOS_ENGINE_ADMIN_RECEIPT or <state_dir>/admin-merge-receipt.json)")
    args = parser.parse_args(argv)
    try:
        out_arg = None
        if args.out is not None:
            if not args.out.strip():
                raise ValueError("admin receipt --out path must not be empty.")
            out_arg = Path(args.out)
        target = write_receipt(
            repo=args.repo,
            pr_number=args.pr_number,
            review_rounds=args.review_rounds,
            ci_rounds=args.ci_rounds,
            p1_failures=args.p1_failures,
            followup_issues=args.followup_issues,
            out_path=out_arg,
            cwd=cwd,
            issue_verifier=issue_verifier,
        )
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(str(target))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
