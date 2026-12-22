"""Windows filesystem helpers. Stdlib only. POSIX uses the direct call."""
from __future__ import annotations
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path
_RETRYABLE = {5, 32, 145}
def _winerror(error: BaseException) -> int | None:
    code = getattr(error, "winerror", None)
    return code if isinstance(code, int) else None
def _clear_readonly(path: str) -> None:
    try:
        os.chmod(path, stat.S_IWRITE)
    except OSError:
        return
def _onexc(function, path, exc) -> None:  # noqa: ANN001
    error = exc[1] if isinstance(exc, tuple) and len(exc) > 1 else exc
    if isinstance(error, BaseException) and _winerror(error) in {5, 32}:
        _clear_readonly(path)
        function(path)
        return
    raise error if isinstance(error, BaseException) else OSError(path)
def safe_rmtree(path: Path, *, retries: int = 5) -> None:
    target = Path(path)
    delay = 0.1
    last: BaseException | None = None
    for attempt in range(max(1, retries)):
        try:
            if sys.version_info >= (3, 12):
                shutil.rmtree(target, onexc=_onexc)
            else:
                shutil.rmtree(target, onerror=_onexc)
            return
        except PermissionError as error:
            last = error
        except OSError as error:
            if _winerror(error) not in _RETRYABLE and not isinstance(error, PermissionError):
                raise
            last = error
        if attempt + 1 >= retries:
            break
        time.sleep(delay)
        delay *= 2
    if last is not None:
        raise last
def safe_replace(src: Path, dst: Path, *, retries: int = 5) -> None:
    delay = 0.1
    last: BaseException | None = None
    for attempt in range(max(1, retries)):
        try:
            os.replace(src, dst)
            return
        except PermissionError as error:
            last = error
        except OSError as error:
            if _winerror(error) not in {5, 32}:
                raise
            last = error
        if attempt + 1 >= retries:
            break
        time.sleep(delay)
        delay *= 2
    if last is not None:
        raise last
def safe_link(target: Path, link_path: Path) -> str:
    target = Path(target)
    link_path = Path(link_path)
    try:
        os.symlink(target, link_path, target_is_directory=target.is_dir())
        return "symlink"
    except OSError as error:
        if _winerror(error) != 1314:
            raise
    if target.is_dir():
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link_path), str(target)],
            check=True,
        )
        return "junction"
    shutil.copy2(target, link_path)
    return "copy"
