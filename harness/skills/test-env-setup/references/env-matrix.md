# Environment matrix

Run `python3 .chaos-engine/scripts/ci/env_doctor.py` first. Ask the owner before every install, image pull, SDK download, or emulator boot. Pins below are exact. Grid, Appium, and Playwright commands match across Linux, macOS, and Windows; Android acceleration and iOS differ by OS.

## Selenium Grid 4

Tag `4.54.0-20261124` on `selenium/standalone-chromium`, `selenium/hub`, `selenium/node-chromium`, `selenium/node-firefox`:

```yaml
services:
  selenium:
    image: selenium/standalone-chromium:4.54.0-20261124
    shm_size: 2gb
    ports: ["4444:4444"]
```

For Hub + Node set `SE_NODE_MAX_SESSIONS` and `SE_NODE_OVERRIDE_MAX_SESSIONS=true` on the node. Dynamic Grid mounts the Docker socket (root-equivalent RCE risk if untrusted) — run only on trusted hosts. On arm64, pick `node-chromium`/`node-firefox` tags publishing arm64 manifests. Probe `GET /status` (`value.ready == true`; fallback `/wd/hub/status`) and `GET /graphql`. Video uses a `selenium/video` sidecar aimed at the node. Offline Selenium Manager uses `SE_OFFLINE=true` and `SE_CACHE_PATH`.

## Appium 3 and 4

Node floors: Appium 3 `^20.19 || ^22.12 || >=24`, Appium 4 `^22.22.2 || ^24.15 || >=26` (`class=appium4` prefers `appium@4`, else `appium@3`). Listen on `http://127.0.0.1:4723/` (`/status`; `/wd/hub` only for legacy clients).

After approval: `appium driver install uiautomator2` and `xcuitest`, verify with `appium driver doctor uiautomator2` and `appium driver list --installed --json` (or `npx --no-install`). Missing tarball: [appium-driver-npm-recover](../../../references/appium-driver-npm-recover.md) (`--source=npm <pkg>@<ver>`). Keep `execute-driver` disabled on shared servers.

## Android SDK and AVD

`ANDROID_HOME` and `ANDROID_SDK_ROOT` must match (mismatch = `unready`). Prefer `android sdk --version` / `android emulator list` when present; else legacy `cmdline-tools/latest/bin` (`sdkmanager`, `avdmanager`).

| OS | Accel | ABI |
| --- | --- | --- |
| Linux | KVM + `/dev/kvm`, `emulator -accel-check` == 0 | `x86_64` or `arm64-v8a` |
| macOS | HVF, `emulator -accel-check` == 0 | `arm64-v8a` or `x86_64` |
| Windows | WHPX, `emulator -accel-check` == 0 | `x86_64` |

CI image: `system-images;android-35;google_apis;<abi>` (`google_apis_playstore` only if Play needed). After approval:
`sdkmanager --install "system-images;android-35;google_apis;x86_64"` and `avdmanager create avd -n ci -k "system-images;android-35;google_apis;x86_64" --device pixel`.

```bash
emulator -avd ci -no-window -no-audio -no-boot-anim -no-snapshot-save
adb wait-for-device && adb shell getprop sys.boot_completed  # wait for 1
adb shell settings put global window_animation_scale 0
adb shell settings put global transition_animation_scale 0
adb shell settings put global animator_duration_scale 0
```

Stop with `adb emu kill`.

## iOS Simulator

macOS only (`ios-sim` = `skipped` on Linux/Windows). Requires full Xcode (`xcode-select -p` -> Xcode) and a signing identity for XCUITest WebDriverAgent: `xcrun simctl boot <udid> && xcrun simctl bootstatus <udid> -b`.

## Playwright, Testcontainers & Grids

After approval, `npx playwright install`. Avoid `npx playwright install --with-deps` behind restricted proxies or rootless containers (it installs OS packages); bake OS libs into the image first and set `PLAYWRIGHT_BROWSERS_PATH` for `npx --no-install playwright --version`. Testcontainers needs `docker info` (`DOCKER_HOST` on Colima/OrbStack/rootless; `TESTCONTAINERS_RYUK_DISABLED=true` when Ryuk cannot reach containers). Deep guides: [appium-server-drivers.md](../../test-engineering/references/appium-server-drivers.md), [mobile-devices-emulators.md](../../test-engineering/references/mobile-devices-emulators.md), [browserstack.md](browserstack.md), [lambdatest.md](lambdatest.md).
