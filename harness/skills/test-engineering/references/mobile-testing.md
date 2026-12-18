# Mobile testing

On demand for mobile UI runs.

## 1. Environment

- **Route 0 (remote):** Paired `ChaosControl` (`org.automatest.chaoscontrol`) via TLS relay/queue without local ADB: use **Route 0** ([android-background-control.md](android-background-control.md)); skip `adb` doctor.
- **Local:** `python3 .chaos-engine/scripts/ci/env_doctor.py`; `absent`/`unready` -> `test-env-setup` (owner approval first).

## 2. Safety & Patterns

[Mobile client](../../../references/execution-workflows.md#mobile-client-automation-portable) · [Mobile retro](../../../references/mobile-retro-harness.md) · [Appium recover](../../../references/appium-driver-npm-recover.md) · [patterns](mobile-automation-patterns.md) · [Appium drivers](appium-server-drivers.md) · [AVD/simctl](mobile-devices-emulators.md) · [APK/Keystore](android-cli-apk-and-keystore.md) · [resilience](appium-resilience-and-locators.md). MASVS stays here; attacks in `security-audit`.

## 3. Background Android Control

1. **Route 0 (`ChaosControl` v3.2 Relay + Queue):** Remote default (`MAX_APPROVALS = 1` Phase 0–3, dual-slot Android + Desktop, intermediate `"stop_bg_on_complete": false` guard, 90s idle watchdog, 3-layer observation) -> [android-background-control.md](android-background-control.md) · [chaos-control-multidevice-v3.md](chaos-control-multidevice-v3.md).
2. **Route A (`scripts/android_bg_ctl.py`):** Local ADB `VirtualDisplay`.
3. **Route B (`shaft-cli` / `shaft-mcp`):** Persistent Appium.

## 4. Cross-OS (#879)

- **macOS:** GUI `PATH` strips Homebrew/SDK/`JAVA_HOME`; avoid GNU `xargs -r`, `setsid -f`, `mktemp -d -p`, `readlink -f`, `ps --sort`/`-C`, `ip route`, `getent hosts`; use `route -n get default`, `16384`-byte `vm_stat`, `qemu-system-aarch64`, `-gpu auto`.
- **Windows:** `pwsh` `HttpResponseMessage` (`$_.ErrorDetails.Message`, `Headers` `-join ","`); `Get-Process`/`Get-CimInstance` vs `pgrep`; scoped `MSYS_NO_PATHCONV=1` (never global `MSYS2_ARG_CONV_EXCL="*"`); `.exe`/`.cmd`/`.bat` > extensionless shims. See [env-matrix](../../test-env-setup/references/env-matrix.md#cross-os-macos--windows-879).
