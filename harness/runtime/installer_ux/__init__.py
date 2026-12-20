"""Installer UX for issue 448: three-question wizard, dry-run preview, [CODE] errors.

Pure functions are tested without Windows; the shell wrappers call them only
where the behavior lives in install.sh / install.ps1.
"""
from __future__ import annotations
from .corners import (
    ANTIVIRUS_RETRY_DELAYS,
    antivirus_exclusion_hint,
    antivirus_retry_delays,
    fallback_bin_dir,
    is_wsl_mnt_path,
    is_windows_store_python,
    long_paths_enabled_message,
    musl_warning,
    prefer_managed_python_over_store,
    wsl_cache_path_hint,
)
from .errors import (
    Failure,
    format_failure,
    report_failure,
)
from .preview import (
    diff_line,
    preview_diff,
)
from .wizard import (
    HOOKLESS_BOTS,
    ROLES,
    prompt_skipped,
    run_wizard,
)
__all__ = [
    "ANTIVIRUS_RETRY_DELAYS",
    "HOOKLESS_BOTS",
    "ROLES",
    "Failure",
    "format_failure",
    "report_failure",
    "diff_line",
    "preview_diff",
    "prompt_skipped",
    "run_wizard",
    "antivirus_exclusion_hint",
    "antivirus_retry_delays",
    "fallback_bin_dir",
    "is_wsl_mnt_path",
    "is_windows_store_python",
    "long_paths_enabled_message",
    "musl_warning",
    "prefer_managed_python_over_store",
    "wsl_cache_path_hint",
]
