#!/usr/bin/env python3
"""Build and verify the slim installer payload tarball excluding tests/docs/evals (#1575)."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import tarfile
import threading
from pathlib import Path, PurePosixPath

COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# Keep strictly in sync with root `install` extractor allowlist.
ALLOWLIST_PREFIXES: tuple[str, ...] = ("installer/", "harness/", "addons/", "hooks/")
ALLOWLIST_EXACT: frozenset[str] = frozenset(
    {
        "VERSION",
        "docs/brand/palette.json",
        "install.sh",
        "install.ps1",
        "install.py",
        "bootstrap.py",
        "tool.py",
        "scripts/ci/chaos_engine_harness_eval_suite.py",
        "scripts/ci/ce_version.py",
        "scripts/ci/env_doctor.py",
    }
)
REQUIRED_MEMBERS: tuple[str, ...] = (
    "VERSION",
    "harness/skills/chaos-engine/SKILL.md",
    "installer/bootstrap.py",
    "installer/install.py",
)
MAX_MEMBERS = 100_000
MAX_FILE_BYTES = 2_097_152
MAX_TOTAL_BYTES = 33_554_432
MAX_SIDECAR_BYTES = 4096


def is_allowlisted_relative(rel: str) -> bool:
    """Return True iff POSIX relative path belongs in the slim installer payload."""
    if not rel or rel.startswith(("/", "\\")) or "\\" in rel:
        return False
    parts = PurePosixPath(rel).parts
    if not parts or any(p in ("", ".", "..", "__pycache__", ".git") for p in parts):
        return False
    if rel.endswith((".pyc", ".pyo")):
        return False
    return rel in ALLOWLIST_EXACT or rel.startswith(ALLOWLIST_PREFIXES)


def _has_symlink_component(root: Path, rel: str) -> bool:
    cur = root
    for part in PurePosixPath(rel).parts:
        cur = cur / part
        if cur.is_symlink():
            return True
    return False


def _git_commit_entries(source_root: Path, commit: str) -> list[tuple[str, int, bytes]]:
    """Read allowlisted blob bytes and git modes directly from immutable commit tree."""
    rev = subprocess.run(
        ["git", "-C", str(source_root), "rev-parse", "--verify", f"{commit}^{{commit}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if rev.returncode != 0 or rev.stdout.strip().lower() != commit:
        raise ValueError(f"commit {commit} not found in git repository {source_root}")

    ls = subprocess.run(
        ["git", "-C", str(source_root), "ls-tree", "-r", "-z", commit],
        capture_output=True,
        check=False,
    )
    if ls.returncode != 0:
        raise RuntimeError(f"git ls-tree failed for {commit}: {ls.stderr.decode('utf-8', errors='replace')}")

    candidates: list[tuple[str, int, str]] = []
    for raw_rec in ls.stdout.split(b"\0"):
        if not raw_rec or b"\t" not in raw_rec:
            continue
        meta_b, path_b = raw_rec.split(b"\t", 1)
        meta_parts = meta_b.decode("ascii", errors="strict").split()
        if len(meta_parts) != 3:
            continue
        git_mode, obj_type, oid = meta_parts
        if obj_type != "blob" or git_mode not in {"100644", "100755"}:
            continue
        rel = path_b.decode("utf-8", errors="surrogateescape")
        if not is_allowlisted_relative(rel):
            continue
        tar_mode = 0o755 if git_mode == "100755" else 0o644
        candidates.append((rel, tar_mode, oid))

    candidates.sort(key=lambda item: item[0])
    if len(candidates) > MAX_MEMBERS:
        raise ValueError(f"member count exceeds cap ({len(candidates)} > {MAX_MEMBERS})")

    if not candidates:
        return []

    batch_in = "".join(f"{oid}\n" for _, _, oid in candidates).encode("ascii")
    cat = subprocess.Popen(
        ["git", "-C", str(source_root), "cat-file", "--batch"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert cat.stdin is not None and cat.stdout is not None and cat.stderr is not None
    write_errors: list[BaseException] = []
    stderr_chunks: list[bytes] = []

    def _feed_stdin() -> None:
        assert cat.stdin is not None
        try:
            mv = memoryview(batch_in)
            for off in range(0, len(mv), 16384):
                cat.stdin.write(mv[off : off + 16384])
            cat.stdin.flush()
        except BrokenPipeError:
            pass
        except BaseException as exc:
            write_errors.append(exc)
        finally:
            try:
                cat.stdin.close()
            except OSError:
                pass

    def _drain_stderr() -> None:
        assert cat.stderr is not None
        try:
            stderr_chunks.append(cat.stderr.read())
        except OSError:
            pass
        finally:
            try:
                cat.stderr.close()
            except OSError:
                pass

    writer = threading.Thread(target=_feed_stdin, daemon=True)
    err_reader = threading.Thread(target=_drain_stderr, daemon=True)
    writer.start()
    err_reader.start()

    entries: list[tuple[str, int, bytes]] = []
    total_raw = 0
    try:
        for rel, tar_mode, oid in candidates:
            header = cat.stdout.readline().decode("ascii", errors="strict").strip()
            parts = header.split()
            if len(parts) != 3 or parts[0] != oid or parts[1] != "blob":
                raise RuntimeError(f"unexpected git cat-file header for {rel}: {header!r}")
            size = int(parts[2])
            if size < 0 or size > MAX_FILE_BYTES:
                raise ValueError(f"file exceeds slim payload cap ({size} > {MAX_FILE_BYTES}): {rel}")
            total_raw += size
            if total_raw > MAX_TOTAL_BYTES:
                raise ValueError(f"slim payload raw bytes exceed cap ({total_raw} > {MAX_TOTAL_BYTES})")
            data = cat.stdout.read(size)
            if len(data) != size:
                raise RuntimeError(f"truncated git blob read for {rel}")
            nl = cat.stdout.read(1)
            if nl != b"\n":
                raise RuntimeError(f"malformed git cat-file framing for {rel}")
            entries.append((rel, tar_mode, data))
        writer.join(timeout=30)
        rc = cat.wait(timeout=30)
        err_reader.join(timeout=10)
        if write_errors:
            raise write_errors[0]
        if rc != 0:
            err = b"".join(stderr_chunks).decode("utf-8", errors="replace")
            raise RuntimeError(f"git cat-file --batch failed ({rc}): {err}")
    finally:
        for stream in (cat.stdin, cat.stdout, cat.stderr):
            try:
                if stream is not None and not stream.closed:
                    stream.close()
            except OSError:
                pass
        if cat.poll() is None:
            try:
                cat.kill()
            except OSError:
                pass
            try:
                cat.wait(timeout=5)
            except subprocess.SubprocessError:
                pass
        writer.join(timeout=5)
        err_reader.join(timeout=5)
    return entries


def _fs_dir_entries(source_root: Path) -> list[tuple[str, int, bytes]]:
    """Fallback reader for non-git directory fixtures with strict symlink & size guards."""
    rels: list[str] = []
    for dirpath, dirnames, filenames in os.walk(source_root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in {".git", "__pycache__"})
        base = Path(dirpath)
        for name in sorted(filenames):
            p = base / name
            if p.is_symlink():
                continue
            rel = p.relative_to(source_root).as_posix()
            if is_allowlisted_relative(rel):
                rels.append(rel)
    rels.sort()
    if len(rels) > MAX_MEMBERS:
        raise ValueError(f"member count exceeds cap ({len(rels)} > {MAX_MEMBERS})")

    entries: list[tuple[str, int, bytes]] = []
    total_raw = 0
    for rel in rels:
        if _has_symlink_component(source_root, rel):
            continue
        candidate = source_root / rel
        if not candidate.is_file():
            continue
        resolved = candidate.resolve()
        if not resolved.is_relative_to(source_root):
            raise ValueError(f"path escapes source root: {rel}")
        with resolved.open("rb") as fh:
            data = fh.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise ValueError(f"file exceeds slim payload cap ({len(data)} > {MAX_FILE_BYTES}): {rel}")
        total_raw += len(data)
        if total_raw > MAX_TOTAL_BYTES:
            raise ValueError(f"slim payload raw bytes exceed cap ({total_raw} > {MAX_TOTAL_BYTES})")
        st = resolved.stat()
        tar_mode = 0o755 if bool(st.st_mode & stat.S_IXUSR) else 0o644
        entries.append((rel, tar_mode, data))
    return entries


def slim_archive_name(commit: str) -> str:
    norm = commit.strip().lower()
    if not COMMIT_RE.fullmatch(norm):
        raise ValueError(f"commit must be a 40-hex SHA, got {commit!r}")
    return f"chaos-engine-slim-{norm}.tar.gz"


def _sha256_file_stream(path: Path) -> str:
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def build_slim_payload(source: Path, commit: str, output: Path) -> dict[str, object]:
    """Build deterministic slim installer `.tar.gz` and matching `.sha256` sidecar."""
    source_root = Path(source).resolve()
    norm_commit = commit.strip().lower()
    if not COMMIT_RE.fullmatch(norm_commit):
        raise ValueError(f"commit must be a 40-hex SHA, got {commit!r}")
    if not source_root.is_dir():
        raise FileNotFoundError(f"source directory not found: {source_root}")

    if (source_root / ".git").exists():
        entries = _git_commit_entries(source_root, norm_commit)
    else:
        entries = _fs_dir_entries(source_root)

    present = {rel for rel, _, _ in entries}
    missing = [req for req in REQUIRED_MEMBERS if req not in present]
    if missing:
        raise FileNotFoundError(f"slim payload missing required files: {', '.join(missing)}")
    total_raw = sum(len(data) for _, _, data in entries)

    out_path = Path(output).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_name(out_path.name + ".tmp")
    prefix = f"chaos-engine-{norm_commit}"
    try:
        with tmp_path.open("wb") as raw_fh:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw_fh, compresslevel=9, mtime=0) as gz_fh:
                with tarfile.open(fileobj=gz_fh, mode="w", format=tarfile.PAX_FORMAT) as tf:
                    for rel, tar_mode, data in entries:
                        info = tarfile.TarInfo(name=f"{prefix}/{rel}")
                        info.size = len(data)
                        info.mtime = 0
                        info.uid = 0
                        info.gid = 0
                        info.uname = ""
                        info.gname = ""
                        info.mode = tar_mode
                        tf.addfile(info, io.BytesIO(data))
        os.replace(tmp_path, out_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise

    digest = _sha256_file_stream(out_path)
    sha_path = out_path.with_name(out_path.name + ".sha256")
    sha_tmp = sha_path.with_name(sha_path.name + ".tmp")
    try:
        sha_tmp.write_text(f"{digest}  {out_path.name}\n", encoding="utf-8")
        os.replace(sha_tmp, sha_path)
    except BaseException:
        sha_tmp.unlink(missing_ok=True)
        raise

    return {
        "ok": True,
        "commit": norm_commit,
        "fileCount": len(entries),
        "rawBytes": total_raw,
        "bytes": out_path.stat().st_size,
        "sha256": digest,
        "archive": str(out_path),
        "sha256File": str(sha_path),
    }


def verify_slim_payload(archive: Path, sha256_file: Path, *, expected_name: str | None = None) -> str:
    """Fail-closed SHA-256 verification of a slim payload archive against its `.sha256` sidecar."""
    arch_path = Path(archive)
    sidecar = Path(sha256_file)
    if not arch_path.is_file() or not sidecar.is_file():
        raise ValueError("missing archive or sha256 sidecar")
    with sidecar.open("rb") as fh:
        raw = fh.read(MAX_SIDECAR_BYTES + 1)
    if len(raw) > MAX_SIDECAR_BYTES:
        raise ValueError("sha256 sidecar exceeds size cap")
    line = raw.decode("utf-8", errors="strict").strip()
    want_name = expected_name or arch_path.name
    m = re.fullmatch(r"([0-9a-fA-F]{64})[ \t]+\*?" + re.escape(want_name), line)
    if not m:
        raise ValueError(f"invalid sha256 sidecar for {want_name}")
    want = m.group(1).lower()
    got = _sha256_file_stream(arch_path)
    if got != want:
        raise ValueError(f"SHA-256 mismatch for {want_name}: got {got}, want {want}")
    return got


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("."), help="Source repository root")
    parser.add_argument("--commit", required=True, help="40-hex commit SHA")
    parser.add_argument("--output", type=Path, required=True, help="Output .tar.gz path")
    args = parser.parse_args(argv)
    result = build_slim_payload(args.source, args.commit, args.output)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
