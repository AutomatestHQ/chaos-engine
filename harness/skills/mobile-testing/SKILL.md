---
name: mobile-testing
description: "Use when authoring Android/iOS UI tests: probe host, then locators, deep links, permissions, reset."
license: MIT
---

# Mobile testing

On demand. Load this file only for a mobile UI run.

## 1. Environment

Run `python3 .chaos-engine/scripts/ci/env_doctor.py` before the run. When a required check is `absent` or `unready`, route to the `test-env-setup` skill. Installs and boots go through that skill after the owner says yes.

## 2. Safety cards

Obey these cards. Leave their rules where they are:

- [Mobile client automation](../../references/execution-workflows.md#mobile-client-automation-portable)
- [Mobile retro harness](../../references/mobile-retro-harness.md)
- [Appium driver npm recover](../../references/appium-driver-npm-recover.md)

## 3. Patterns

Load [mobile automation patterns](references/mobile-automation-patterns.md) for locator order, page-source limits, deep links, permissions, state reset, W3C gestures, WebView, and the lifecycle. Load [Appium server & drivers](references/appium-server-drivers.md) for W3C caps & port isolation; [Android AVD & iOS simctl](references/mobile-devices-emulators.md) for emulator/simulator flows. Pick devices by product risk. OWASP MASVS: secure storage, TLS, no secrets in logs. Attack steps stay in `security-audit`.

Load [Android CLI APK & Keystore resilience](references/android-cli-apk-and-keystore.md) for zero-Gradle DEX alignment, upgrade signing continuity, RFC 8252 PKCE redirects, One UI startup guards, and 3-tier StrongBox/TEE fallback, and [Appium resilience & locators](references/appium-resilience-and-locators.md) for `Locators.java` factories, HTTP 500 parity, and method-aware write shields.

When the project uses an installed automation pack, defer driver and locator syntax to that pack's router.
