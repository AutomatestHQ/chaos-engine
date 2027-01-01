#!/usr/bin/env python3
"""Interim OP13 / ColorOS ADB sideload pre-flight helper (D24-A, #1547).

Preserves ``verifier_verify_adb_installs=1`` and never automates lockscreen,
PIN, biometric, or OS-consent bypasses. Performs read-only ``dumpsys power``
and ``dumpsys window`` checks, caps ``adb install -r`` at 45s, and exits cleanly
with ``blocking: unverifiable`` when awaiting the ColorOS InstallGuideActivity tap.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from typing import Callable

INSTALL_GUIDE_ACTIVITY = "com.oplus.stdsp/.extappdetail.model.scan.ui.InstallGuideActivity"
DEFAULT_INSTALL_TIMEOUT_S = 45
AWAKE_RE = re.compile(r"mWakefulness\s*=\s*Awake|Display Power:\s*state=ON", re.IGNORECASE)
Runner = Callable[..., subprocess.CompletedProcess[str]]


def _default_runner(cmd: list[str], *, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout)


def _adb_base(serial: str = "") -> list[str]:
    return ["adb", "-s", serial] if serial else ["adb"]


def inspect_device_readiness(*, serial: str = "", runner: Runner = _default_runner) -> dict[str, object]:
    """Read-only check of screen wakefulness and ColorOS InstallGuideActivity presence."""
    base = _adb_base(serial)
    try:
        power_proc = runner([*base, "shell", "dumpsys", "power"], timeout=15)
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return {
            "ok": False,
            "awake": False,
            "consentDialogVisible": False,
            "status": "blocking: unverifiable (adb dumpsys power failed)",
        }
    if power_proc.returncode != 0:
        return {
            "ok": False,
            "awake": False,
            "consentDialogVisible": False,
            "status": "blocking: unverifiable (adb dumpsys power failed)",
        }
    awake = bool(AWAKE_RE.search(power_proc.stdout))

    try:
        win_proc = runner([*base, "shell", "dumpsys", "window"], timeout=15)
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return {
            "ok": False,
            "awake": awake,
            "consentDialogVisible": False,
            "status": "blocking: unverifiable (adb dumpsys window failed)",
        }
    if win_proc.returncode != 0:
        return {
            "ok": False,
            "awake": awake,
            "consentDialogVisible": False,
            "status": "blocking: unverifiable (adb dumpsys window failed)",
        }
    win_text = f"{win_proc.stdout}\n{win_proc.stderr}"
    consent_visible = INSTALL_GUIDE_ACTIVITY in win_text or "com.oplus.stdsp" in win_text

    if not awake:
        return {
            "ok": False,
            "awake": False,
            "consentDialogVisible": consent_visible,
            "status": "blocking: unverifiable (device screen asleep; wake phone before sideload)",
        }
    if consent_visible:
        return {
            "ok": False,
            "awake": True,
            "consentDialogVisible": True,
            "status": "blocking: unverifiable (awaiting ColorOS InstallGuideActivity tap)",
        }
    return {
        "ok": True,
        "awake": True,
        "consentDialogVisible": False,
        "status": "ready",
    }


def sideload_apk_bounded(
    apk_path: Path,
    *,
    serial: str = "",
    timeout_seconds: int = DEFAULT_INSTALL_TIMEOUT_S,
    runner: Runner = _default_runner,
) -> dict[str, object]:
    """Run read-only pre-flight then bounded ``adb install -r`` without mutating verifier settings."""
    apk = Path(apk_path).resolve()
    if not apk.is_file():
        return {"ok": False, "status": "error: apk not found", "apk": str(apk)}

    bounded_timeout = min(max(1, int(timeout_seconds)), DEFAULT_INSTALL_TIMEOUT_S)
    readiness = inspect_device_readiness(serial=serial, runner=runner)
    if not readiness["ok"]:
        return {**readiness, "apk": str(apk), "installed": False}

    base = _adb_base(serial)
    try:
        proc = runner([*base, "install", "-r", str(apk)], timeout=bounded_timeout)
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "awake": True,
            "consentDialogVisible": True,
            "installed": False,
            "apk": str(apk),
            "timeoutSeconds": bounded_timeout,
            "status": "blocking: unverifiable (awaiting ColorOS InstallGuideActivity tap)",
        }
    except (FileNotFoundError, OSError) as exc:
        return {
            "ok": False,
            "awake": True,
            "installed": False,
            "apk": str(apk),
            "status": f"blocking: unverifiable (adb install error: {exc})",
        }

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        return {
            "ok": False,
            "awake": True,
            "installed": False,
            "apk": str(apk),
            "status": f"adb install failed (rc={proc.returncode}): {detail[:200]}",
        }
    return {
        "ok": True,
        "awake": True,
        "installed": True,
        "apk": str(apk),
        "status": "installed",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="adb_sideload_preflight.py", description=__doc__)
    parser.add_argument("--apk", type=Path, default=None, help="APK to sideload after read-only pre-flight")
    parser.add_argument("--serial", default="", help="Optional ADB device serial")
    parser.add_argument("--timeout", type=int, default=DEFAULT_INSTALL_TIMEOUT_S)
    args = parser.parse_args(argv)
    if args.apk is None:
        report = inspect_device_readiness(serial=args.serial)
    else:
        report = sideload_apk_bounded(args.apk, serial=args.serial, timeout_seconds=args.timeout)
    print(json.dumps(report, sort_keys=True))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
