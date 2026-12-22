#!/usr/bin/env python3
"""Ubuntu 24.04+ unprivileged-userns AppArmor doctor preflight (#1174)."""
from __future__ import annotations

import argparse
import json
import platform
import shutil
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

APPARMOR_USERNS_SYSCTL = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")
UNPRIV_USERNS_CLONE_SYSCTL = Path("/proc/sys/kernel/unprivileged_userns_clone")
CHAOS_BWRAP_PROFILE_PATH = Path("/etc/apparmor.d/chaos-bwrap")
APPARMOR_PROFILES_LIST = Path("/sys/kernel/security/apparmor/profiles")


@dataclass(frozen=True)
class DoctorReport:
    ok: bool
    status: str
    fail_closed: bool
    allow_unsandboxed_fallback: bool
    runtime: str | None
    apparmor_restrict_userns: int | None
    unprivileged_userns_clone: int | None
    profile_present: bool
    profile_loaded: bool | None
    remediation_path: str
    remediation_profile: str
    detail: str


def render_apparmor_profile(binary_path: str = "/usr/bin/bwrap") -> str:
    return (
        "abi <abi/4.0>,\n"
        "include <tunables/global>\n\n"
        f"profile chaos-bwrap {binary_path} flags=(unconfined) {{\n"
        "  userns,\n"
        "  include if exists <local/chaos-bwrap>\n"
        "}\n"
    )


def _read_sysctl_int(path: Path) -> int | None:
    try:
        raw = path.read_text(encoding="utf-8").strip()
        return int(raw) if raw else None
    except (OSError, ValueError):
        return None


def _check_profile_loaded(profiles_path: Path, name: str = "chaos-bwrap") -> bool | None:
    try:
        text = profiles_path.read_text(encoding="utf-8")
    except OSError:
        return None
    return any(line.split(" ", 1)[0] == name for line in text.splitlines())


def diagnose_linux_userns(
    *,
    os_name: str | None = None,
    sysctl_path: Path = APPARMOR_USERNS_SYSCTL,
    clone_sysctl_path: Path = UNPRIV_USERNS_CLONE_SYSCTL,
    profile_path: Path = CHAOS_BWRAP_PROFILE_PATH,
    loaded_profiles_path: Path = APPARMOR_PROFILES_LIST,
    which_fn: Callable[[str], str | None] = shutil.which,
    userns_probe_fn: Callable[[], tuple[bool, str]] | None = None,
) -> DoctorReport:
    """Preflight Linux unprivileged userns; never degrade silently to unsandboxed host."""
    sys_os = os_name if os_name is not None else platform.system()
    if sys_os != "Linux":
        return DoctorReport(
            False, "unsupported_os", True, False, None, None, None, False, None, "", "", f"OS {sys_os} != Linux"
        )
    bwrap = which_fn("bwrap")
    nsjail = which_fn("nsjail")
    runtime = bwrap or nsjail
    restrict = _read_sysctl_int(sysctl_path)
    clone_ok = _read_sysctl_int(clone_sysctl_path)
    prof_present = profile_path.is_file()
    prof_loaded = _check_profile_loaded(loaded_profiles_path)
    template = render_apparmor_profile(bwrap or "/usr/bin/bwrap")
    rem_path = str(profile_path)

    if runtime is None:
        return DoctorReport(
            False, "missing_runtime", True, False, None, restrict, clone_ok, prof_present, prof_loaded,
            rem_path, template, "Neither bwrap nor nsjail found on PATH; refuse unsandboxed fallback.",
        )
    if clone_ok == 0:
        return DoctorReport(
            False, "blocked_userns_clone", True, False, runtime, restrict, clone_ok, prof_present, prof_loaded,
            rem_path, template, "kernel.unprivileged_userns_clone=0 blocks user namespaces.",
        )
    if restrict == 1 and (not prof_present or prof_loaded is False):
        return DoctorReport(
            False, "blocked_apparmor_userns", True, False, runtime, restrict, clone_ok, prof_present, prof_loaded,
            rem_path, template, "apparmor_restrict_unprivileged_userns=1 without active chaos-bwrap profile.",
        )
    if userns_probe_fn is not None:
        probe_ok, msg = userns_probe_fn()
        if not probe_ok:
            return DoctorReport(
                False, "userns_probe_failed", True, False, runtime, restrict, clone_ok, prof_present, prof_loaded,
                rem_path, template, msg or "UserNS probe failed; refuse unsandboxed fallback.",
            )
    return DoctorReport(
        True, "ok", True, False, runtime, restrict, clone_ok, prof_present, prof_loaded,
        rem_path, template, "Linux unprivileged userns ready.",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = diagnose_linux_userns()
    if args.json:
        print(json.dumps(asdict(report), indent=2))
    else:
        print(f"status={report.status} ok={report.ok} fallback={report.allow_unsandboxed_fallback} detail={report.detail}")
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
