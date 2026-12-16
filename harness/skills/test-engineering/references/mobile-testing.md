# Mobile testing

On demand. Load only for mobile UI runs.

## 1. Environment

Run `python3 .chaos-engine/scripts/ci/env_doctor.py` before the run. If `absent` or `unready`, route to `test-env-setup` (owner approval required before installs or boots).

## 2. Safety cards

Obey these cards as-is:

- [Mobile client automation](../../../references/execution-workflows.md#mobile-client-automation-portable)
- [Mobile retro harness](../../../references/mobile-retro-harness.md)
- [Appium driver npm recover](../../../references/appium-driver-npm-recover.md)

## 3. Patterns

Load [mobile automation patterns](mobile-automation-patterns.md) (locators, gestures, WebView, lifecycle), [Appium server & drivers](appium-server-drivers.md), and [Android AVD & iOS simctl](mobile-devices-emulators.md). Pick devices by risk; OWASP MASVS stays here, attacks in `security-audit`.

Load [Android CLI APK & Keystore resilience](android-cli-apk-and-keystore.md) (DEX, signing, PKCE, StrongBox/TEE) and [Appium resilience & locators](appium-resilience-and-locators.md) (`Locators.java`, HTTP 500 parity, write shields). Defer syntax to any installed project automation pack.

## 4. Cross-OS (#879)

- **macOS:** GUI `PATH` strips Homebrew/SDK/`JAVA_HOME`; avoid GNU `xargs -r`, `setsid -f`, `mktemp -d -p`, `readlink -f`, `ps --sort`/`-C`, `ip route`, `getent hosts`; use `route -n get default`, `16384`-byte `vm_stat`, `qemu-system-aarch64`, `-gpu auto`.
- **Windows:** `pwsh` `HttpResponseMessage` (`$_.ErrorDetails.Message`, `Headers` `-join ","`); `Get-Process`/`Get-CimInstance` vs `pgrep`; scoped `MSYS_NO_PATHCONV=1` (never global `MSYS2_ARG_CONV_EXCL="*"`); `.exe`/`.cmd`/`.bat` > extensionless shims. See [env-matrix](../../test-env-setup/references/env-matrix.md#cross-os-macos--windows-879).
