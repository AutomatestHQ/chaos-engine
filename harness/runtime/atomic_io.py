"""Atomic text and JSON writes + cross-platform advisory file locking. Stdlib only."""
from __future__ import annotations
import contextlib
import errno
import itertools
import json
import os
import stat
import threading
import time
from collections.abc import Iterator
from pathlib import Path
_NONCE = itertools.count()
_THREAD_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: dict[str, threading.RLock] = {}
_LOCK_DEPTH: dict[tuple[str, int], int] = {}
def _thread_lock_for(key: str) -> threading.RLock:
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _THREAD_LOCKS[key] = lock
        return lock
def _lock_file_path(path: Path | str) -> Path:
    target = Path(path)
    if target.name.endswith(".lock"):
        return target
    return target.with_name(f".{target.name}.lock")
def _try_acquire_os_lock(fd: int) -> bool:
    if os.name == "nt":
        import msvcrt
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    import fcntl
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False
    except OSError as exc:
        if exc.errno in {errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK}:
            return False
        raise
def _release_os_lock(fd: int) -> None:
    if os.name == "nt":
        import msvcrt
        with contextlib.suppress(OSError):
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        return
    import fcntl
    with contextlib.suppress(OSError):
        fcntl.flock(fd, fcntl.LOCK_UN)
@contextlib.contextmanager
def file_lock(
    path: Path | str,
    timeout: float = 10.0,
    *,
    poll_interval: float = 0.02,
) -> Iterator[Path]:
    """Cross-platform exclusive advisory file lock (POSIX fcntl.flock, Windows msvcrt)."""
    lock_path = _lock_file_path(path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + max(0.0, float(timeout))
    sleep_step = max(0.001, float(poll_interval))
    try:
        key = str(lock_path.resolve())
    except OSError:
        key = str(lock_path)
    tlock = _thread_lock_for(key)
    remaining = max(0.0, deadline - time.monotonic())
    if not tlock.acquire(timeout=remaining):
        raise TimeoutError(f"timed out acquiring thread lock on {lock_path}")
    depth_key = (key, threading.get_ident())
    with _THREAD_LOCKS_GUARD:
        prev_depth = _LOCK_DEPTH.get(depth_key, 0)
        _LOCK_DEPTH[depth_key] = prev_depth + 1
    handle = None
    os_locked = False
    try:
        if prev_depth == 0:
            handle = lock_path.open("a+b")
            fd = handle.fileno()
            while True:
                if _try_acquire_os_lock(fd):
                    os_locked = True
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"timed out acquiring file lock on {lock_path}")
                time.sleep(min(sleep_step, max(0.001, deadline - time.monotonic())))
        yield lock_path
    finally:
        with _THREAD_LOCKS_GUARD:
            cur = _LOCK_DEPTH.get(depth_key, 1) - 1
            if cur <= 0:
                _LOCK_DEPTH.pop(depth_key, None)
            else:
                _LOCK_DEPTH[depth_key] = cur
        if handle is not None:
            if os_locked:
                _release_os_lock(handle.fileno())
            with contextlib.suppress(OSError):
                handle.close()
        tlock.release()
def _fsync_dir(directory: Path) -> None:
    """Fsync a directory FD on POSIX so rename/unlink entries survive crash. No-op on Windows."""
    if os.name != "posix":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    fd = os.open(str(directory), flags)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
_DIR_FSYNC_IGNORED = frozenset(
    code for name in ("EACCES", "EROFS", "EINVAL", "EPERM", "EOPNOTSUPP", "ENOTSUP", "ENOSYS")
    if (code := getattr(errno, name, None)) is not None
)
def _seal_dirs(start: Path, *, seal_ancestors: bool) -> None:
    if os.name != "posix":
        return
    resolved = start.resolve()
    try:
        _fsync_dir(resolved)
    except OSError as exc:
        if exc.errno in _DIR_FSYNC_IGNORED:
            return
        raise
    if not seal_ancestors:
        return
    seen: set[Path] = {resolved}
    for anc in resolved.parents:
        if anc in seen:
            break
        seen.add(anc)
        try:
            _fsync_dir(anc)
        except OSError as exc:
            if exc.errno in _DIR_FSYNC_IGNORED:
                break
            raise
def read_regular_file(path: Path | str, limit: int = 65536) -> bytes:
    """Read a regular file without following symlinks or blocking on FIFOs (POSIX O_NOFOLLOW|O_NONBLOCK)."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise ValueError("limit must be a non-negative int")
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    before: os.stat_result | None = None
    if nofollow == 0:
        target = Path(path)
        before = os.lstat(target)
        is_junction = getattr(target, "is_junction", None)
        if stat.S_ISLNK(before.st_mode) or (callable(is_junction) and is_junction()):
            raise OSError(errno.ELOOP, "refusing symlink or junction", str(path))
    flags = os.O_RDONLY | nofollow | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(str(path), flags)
    try:
        opened = os.fstat(fd)
        if before is not None and not os.path.samestat(before, opened):
            raise OSError(errno.ELOOP, "path changed during open (TOCTOU)", str(path))
        if not stat.S_ISREG(opened.st_mode):
            raise ValueError(f"not a regular file: {path}")
        chunks: list[bytes] = []
        total = 0
        want = limit + 1
        while total < want:
            buf = os.read(fd, min(65536, want - total))
            if not buf:
                break
            chunks.append(buf)
            total += len(buf)
        data = b"".join(chunks)
        if len(data) > limit:
            raise ValueError(f"file exceeds {limit} byte limit: {path}")
        return data
    finally:
        os.close(fd)
def atomic_write_bytes(path: Path, data: bytes, *, fsync: bool = True, seal_ancestors: bool = False, mode: int = 0o600) -> None:
    """Write via O_CREAT|O_EXCL|O_NOFOLLOW sibling temp file, os.replace, and POSIX dir fsync."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp: Path | None = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.{next(_NONCE)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    created = False
    try:
        fd = os.open(str(tmp), flags, mode)
        created = True
        try:
            if mode != 0o600 and os.name == "posix" and hasattr(os, "fchmod"):
                os.fchmod(fd, mode)
            view, sent = memoryview(data), 0
            while sent < len(view):
                n = os.write(fd, view[sent:])
                if n <= 0:
                    raise OSError("short write")
                sent += n
            if fsync:
                os.fsync(fd)
        finally:
            os.close(fd)
        _replace(tmp, target)
        tmp = None
        if fsync:
            _seal_dirs(target.parent, seal_ancestors=seal_ancestors)
    finally:
        if created and tmp is not None:
            tmp.unlink(missing_ok=True)
def atomic_write_text(path: Path, text: str, *, encoding: str = "utf-8", fsync: bool = True, seal_ancestors: bool = False, mode: int = 0o600, newline: str | None = "\n") -> None:
    """Write text atomically (O_CREAT|O_EXCL|O_NOFOLLOW, os.replace, dir fsync)."""
    if newline != "":
        norm = text.replace("\r\n", "\n").replace("\r", "\n")
        sep = os.linesep if newline is None else newline
        text = norm if sep == "\n" else norm.replace("\n", sep)
    atomic_write_bytes(path, text.encode(encoding), fsync=fsync, seal_ancestors=seal_ancestors, mode=mode)
def atomic_write_json(path: Path, payload: object, *, indent: int | None = 2, sort_keys: bool = True, fsync: bool = True, seal_ancestors: bool = False, mode: int = 0o600) -> None:
    """Serialize JSON with a trailing newline and write it atomically."""
    atomic_write_text(path, json.dumps(payload, indent=indent, sort_keys=sort_keys) + "\n", fsync=fsync, seal_ancestors=seal_ancestors, mode=mode)
def _replace(source: Path, target: Path) -> None:
    delay = 0.01
    for attempt in range(3):
        try:
            os.replace(source, target)
            return
        except PermissionError as error:
            winerror = getattr(error, "winerror", None)
            if winerror not in {5, 32} or attempt == 2:
                raise
            time.sleep(delay)
            delay *= 2
