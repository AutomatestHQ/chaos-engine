#!/usr/bin/env python3
"""Build and verify the slim installer payload tarball excluding tests/docs/evals (#1575)."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tarfile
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


def _list_candidate_relpaths(source: Path) -> list[str]:
    if (source / ".git").exists():
        proc = subprocess.run(
            ["git", "-C", str(source), "ls-files", "-z"],
            capture_output=True,
            check=False,
        )
        if proc.returncode == 0:
            items = [p.decode("utf-8", errors="surrogateescape") for p in proc.stdout.split(b"\0") if p]
            return sorted(items)
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(source):
        dirnames[:] = sorted(d for d in dirnames if d not in {".git", "__pycache__"})
        base = Path(dirpath)
        for name in sorted(filenames):
            p = base / name
            if p.is_symlink():
                continue
            found.append(p.relative_to(source).as_posix())
    return sorted(found)


def slim_archive_name(commit: str) -> str:
    norm = commit.strip().lower()
    if not COMMIT_RE.fullmatch(norm):
        raise ValueError(f"commit must be a 40-hex SHA, got {commit!r}")
    return f"chaos-engine-slim-{norm}.tar.gz"


def build_slim_payload(source: Path, commit: str, output: Path) -> dict[str, object]:
    """Build deterministic slim installer `.tar.gz` and matching `.sha256` sidecar."""
    source_root = Path(source).resolve()
    norm_commit = commit.strip().lower()
    if not COMMIT_RE.fullmatch(norm_commit):
        raise ValueError(f"commit must be a 40-hex SHA, got {commit!r}")
    if not source_root.is_dir():
        raise FileNotFoundError(f"source directory not found: {source_root}")

    selected: list[tuple[str, Path]] = []
    total_raw = 0
    for rel in _list_candidate_relpaths(source_root):
        if not is_allowlisted_relative(rel):
            continue
        candidate = source_root / rel
        if candidate.is_symlink() or not candidate.is_file():
            continue
        resolved = candidate.resolve()
        if not resolved.is_relative_to(source_root):
            raise ValueError(f"path escapes source root: {rel}")
        size = resolved.stat().st_size
        if size > MAX_FILE_BYTES:
            raise ValueError(f"file exceeds slim payload cap ({size} > {MAX_FILE_BYTES}): {rel}")
        total_raw += size
        if total_raw > MAX_TOTAL_BYTES:
            raise ValueError(f"slim payload raw bytes exceed cap ({total_raw} > {MAX_TOTAL_BYTES})")
        selected.append((rel, resolved))

    if len(selected) > MAX_MEMBERS:
        raise ValueError(f"member count exceeds cap ({len(selected)} > {MAX_MEMBERS})")
    present = {rel for rel, _ in selected}
    missing = [req for req in REQUIRED_MEMBERS if req not in present]
    if missing:
        raise FileNotFoundError(f"slim payload missing required files: {', '.join(missing)}")

    out_path = Path(output).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_name(out_path.name + ".tmp")
    prefix = f"chaos-engine-{norm_commit}"
    try:
        with tmp_path.open("wb") as raw_fh:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw_fh, compresslevel=9, mtime=0) as gz_fh:
                with tarfile.open(fileobj=gz_fh, mode="w", format=tarfile.PAX_FORMAT) as tf:
                    for rel, path in selected:
                        data = path.read_bytes()
                        st = path.stat()
                        info = tarfile.TarInfo(name=f"{prefix}/{rel}")
                        info.size = len(data)
                        info.mtime = 0
                        info.uid = 0
                        info.gid = 0
                        info.uname = ""
                        info.gname = ""
                        info.mode = 0o755 if bool(st.st_mode & stat.S_IXUSR) else 0o644
                        import io

                        tf.addfile(info, io.BytesIO(data))
        os.replace(tmp_path, out_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise

    digest = hashlib.sha256(out_path.read_bytes()).hexdigest()
    sha_path = out_path.with_name(out_path.name + ".sha256")
    sha_tmp = sha_path.with_name(sha_path.name + ".tmp")
    sha_tmp.write_text(f"{digest}  {out_path.name}\n", encoding="utf-8")
    os.replace(sha_tmp, sha_path)

    return {
        "ok": True,
        "commit": norm_commit,
        "fileCount": len(selected),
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
    line = sidecar.read_text(encoding="utf-8").strip()
    want_name = expected_name or arch_path.name
    m = re.fullmatch(r"([0-9a-fA-F]{64})(?:\s+\*?" + re.escape(want_name) + r")?", line)
    if not m:
        raise ValueError(f"invalid sha256 sidecar for {want_name}")
    want = m.group(1).lower()
    got = hashlib.sha256(arch_path.read_bytes()).hexdigest()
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
