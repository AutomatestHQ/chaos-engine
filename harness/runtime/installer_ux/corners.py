"""Pure corner-case functions for issue 448 SC-006.

Every function here is data-in/data-out: no platform calls, no network, no
file writes except the documented fallback probe. Testable on Linux.
"""
from __future__ import annotations
import os
from pathlib import Path
# Antivirus lock retry: 5 attempts, delays 0.1, 0.2, 0.4, 0.8, 1.6 seconds.
ANTIVIRUS_RETRY_DELAYS = (0.1, 0.2, 0.4, 0.8, 1.6)
def antivirus_retry_delays() -> tuple[float, ...]:
    """Backoff sequence for an antivirus file lock."""
    return ANTIVIRUS_RETRY_DELAYS
def antivirus_exclusion_hint() -> str:
    """Copy-paste hint when the lock persists through all five retries."""
    return (
        "Antivirus held .chaos-engine/ through five retries. fix-next: add the "
        "project folder to your antivirus exclusion list, then rerun the install."
    )
def is_windows_store_python(executable: str | os.PathLike[str]) -> bool:
    """True when the interpreter is the Windows Store alias (WindowsApps\\python3.exe)."""
    name = os.fspath(executable).replace("\\", "/").casefold()
    return name.endswith("/windowsapps/python3.exe") or name.endswith("windowsapps/python3.exe")
def prefer_managed_python_over_store(executable: str | os.PathLike[str] | list | tuple) -> str:
    """Skip WindowsApps\\python3.exe in favor of py -3 or a managed interpreter."""
    candidates = list(executable) if isinstance(executable, (list, tuple)) else [executable]
    for candidate in candidates:
        if not is_windows_store_python(candidate):
            return str(candidate)
    return "py -3"
def is_wsl_mnt_path(project: str | os.PathLike[str]) -> bool:
    """True when the project lives on /mnt/<drive> (WSL)."""
    text = os.fspath(project).replace("\\", "/")
    parts = [part for part in text.split("/") if part]
    return len(parts) >= 2 and parts[0] == "mnt" and len(parts[1]) == 1 and parts[1].isalpha()
def refuse_escaped_symlink(repo: str | os.PathLike[str], target: str | os.PathLike[str]) -> bool:
    """True when a symlink's resolved target is outside the repo root."""
    root = Path(repo).resolve()
    link = Path(target)
    if not link.is_symlink():
        return False
    try:
        resolved = link.resolve()
    except OSError:
        return True
    try:
        resolved.relative_to(root)
    except ValueError:
        return True
    return False
def wsl_cache_path_hint(project: str | os.PathLike[str] | None = None) -> str:
    """WSL repo warns and places heavy caches on a native Linux cache path."""
    return (
        "ChaosEngine is running on WSL (/mnt/<drive>). Heavy caches move to the "
        "native Linux cache path ($XDG_CACHE_HOME/chaos-engine) so "
        "cross-filesystem sync stays fast."
    )
def long_paths_enabled_message() -> str:
    """LongPathsEnabled preflight message (Windows-only semantics, pure on Linux)."""
    return (
        "Windows LongPathsEnabled is off; long .chaos-engine paths may truncate. "
        "fix-next: Set-ItemProperty -Path 'HKLM:\\System\\CurrentControlSet\\Control\\FileSystem' "
        "-Name LongPathsEnabled -Value 1; restart PowerShell; rerun install."
    )
def fallback_bin_dir(home: str | os.PathLike[str], bin_dir: str | os.PathLike[str] | None = None) -> Path:
    """Unwritable home or bin dir falls back to .chaos-engine/bin/ relative to home."""
    if bin_dir:
        return Path(bin_dir)
    home_path = Path(home)
    fallback = home_path / ".chaos-engine" / "bin"
    try:
        fallback.mkdir(parents=True, exist_ok=True)
        probe = fallback / ".chaos-engine-write-probe"
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
        return fallback
    except OSError:
        return Path(".chaos-engine/bin")
def musl_warning() -> str:
    """musl emits a warning; no libc switch happens on Linux."""
    return "ChaosEngine on musl libc: some prebuilt wheels may need recompilation."
