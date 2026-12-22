"""Out-of-tree fail-closed worktree snapshot. Rejects $HOME. Skips >2 MiB untracked."""
from __future__ import annotations
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from runtime.git_safe import git_safe_argv
MAX_UNTRACKED = 2 * 1024 * 1024
class SnapshotError(RuntimeError):
    pass
def _home() -> Path:
    from runtime.user_paths import home_dir
    return home_dir().resolve()
def _git(root: Path, *args: str, runner=None) -> subprocess.CompletedProcess[str]:
    git = shutil.which("git") or "git"
    run = runner or subprocess.run
    return run(git_safe_argv(git, "-C", str(root), *args), capture_output=True, text=True, check=False)
def snapshot(root: Path, dest: Path, *, runner=None) -> dict:
    root = Path(root).resolve()
    dest = Path(dest)
    if root == _home() or root == Path(root.anchor):
        raise SnapshotError("snapshot refuses $HOME roots")
    dest.mkdir(parents=True, exist_ok=True)
    listed = _git(root, "ls-files", "-co", "--exclude-standard", runner=runner)
    if listed.returncode == 128:
        raise SnapshotError("git add/list failed with exit 128")
    if listed.returncode != 0:
        raise SnapshotError(listed.stderr.strip() or "git ls-files failed")
    files: list[str] = []
    skipped: list[str] = []
    for rel in listed.stdout.splitlines():
        rel = rel.strip()
        if not rel:
            continue
        src = root / rel
        if not src.is_file() or src.is_symlink():
            continue
        tracked = _git(root, "ls-files", "--error-unmatch", rel, runner=runner)
        if tracked.returncode != 0 and src.stat().st_size > MAX_UNTRACKED:
            skipped.append(rel)
            continue
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        files.append(rel)
    add = _git(root, "add", "-A", "--dry-run", runner=runner)
    if add.returncode == 128:
        raise SnapshotError("git add failed with exit 128")
    meta = {"root": str(root), "files": files, "skipped": skipped}
    (dest / ".ce-snapshot.json").write_text(json.dumps(meta, sort_keys=True) + "\n", encoding="utf-8")
    return meta
def restore(dest: Path, root: Path) -> dict:
    dest = Path(dest)
    root = Path(root).resolve()
    if root == _home():
        raise SnapshotError("snapshot refuses $HOME roots")
    meta = json.loads((dest / ".ce-snapshot.json").read_text(encoding="utf-8"))
    restored = []
    for rel in meta.get("files") or []:
        src = dest / rel
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        restored.append(rel)
    return {"restored": restored}
def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 3 or args[0] not in {"save", "restore"}:
        print("usage: tool.py snapshot save|restore ROOT DEST", file=sys.stderr)
        return 2
    try:
        if args[0] == "save":
            print(json.dumps(snapshot(Path(args[1]), Path(args[2])), sort_keys=True))
        else:
            print(json.dumps(restore(Path(args[2]), Path(args[1])), sort_keys=True))
    except SnapshotError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
