# Appium 2 / 3 / 4 Server, Drivers & Parallel Isolation

Load when installing/configuring Appium servers, selecting official drivers, wiring W3C `appium:` capabilities, or isolating parallel mobile workers.

## 1. Machine Audit & Approval Gate

Always audit first via `python3 .chaos-engine/scripts/ci/env_doctor.py` and `appium driver doctor <driver>`. Ask the owner before installing Appium drivers or plugins (Iron Law 7).

## 2. Official Drivers & Base Path

| Driver | Target Platform | Key Prerequisite |
| --- | --- | --- |
| `uiautomator2` | Android native/hybrid | `ANDROID_HOME` platform-tools + SDK |
| `xcuitest` | iOS / iPadOS (macOS only) | Full Xcode + WebDriverAgent signing |
| `espresso` | Android gray-box | Target APK instrumented / test APK |
| `chromium` / `gecko` | Mobile browser engines | Matching browser / WebDriver |
| `mac2` / `safari` / `wincore` | macOS desktop / Safari / Windows desktop | Platform SDK / WinAppDriver |

- Appium 2/3/4 defaults to base path `/` (health check `GET /status`). Legacy `/wd/hub` requires `--base-path /wd/hub`.
- Keep `--relaxed-security` / `execute-driver` plugin **disabled** on shared CI servers.

## 3. W3C Capabilities & Parallel Port Isolation

Prefix all non-standard caps with `appium:` (`platformName`, `appium:automationName`, `appium:deviceName`, `appium:udid`, `appium:app`). When running multiple devices in parallel, isolate **every** port per worker:

| Capability | Purpose | Per-Worker Isolation |
| --- | --- | --- |
| `appium:udid` | Bind session to exact device/simulator | Required when >= 2 targets attached |
| `appium:systemPort` | Android UiAutomator2 HTTP server (`8200-8299`) | Unique port per Android worker |
| `appium:wdaLocalPort` | iOS WebDriverAgent forward port (`8100-8199`) | Unique port per iOS worker |
| `appium:chromedriverPort` | Hybrid WebView Chromedriver port | Unique port per Android WebView worker |

## Linked Skills

- [mobile-devices-emulators.md](mobile-devices-emulators.md) | [mobile-automation-patterns.md](mobile-automation-patterns.md) | [env-matrix.md](../../test-env-setup/references/env-matrix.md)
