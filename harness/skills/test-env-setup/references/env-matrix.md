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

For Hub+Node set `SE_NODE_MAX_SESSIONS` and `SE_NODE_OVERRIDE_MAX_SESSIONS=true`. Dynamic Grid mounts Docker socket (trusted hosts only). Pick arm64 `node-chromium`/`node-firefox` manifests on arm64. Probe `GET /status` (`value.ready == true`; fallback `/wd/hub/status`), `GET /graphql`. Video: `selenium/video` sidecar. Offline: `SE_OFFLINE=true`, `SE_CACHE_PATH`.

## Appium 3 and 4

Node floors: Appium 3 `^20.19 || ^22.12 || >=24`, Appium 4 `^22.22.2 || ^24.15 || >=26` (`class=appium4` -> `appium@4`, else `appium@3`). Listen on `http://127.0.0.1:4723/` (`/status`; `/wd/hub` legacy).

After approval: `appium driver install uiautomator2` and `xcuitest`; verify via `appium driver doctor uiautomator2` and `appium driver list --installed --json` (`npx --no-install`). Missing tarball: [appium-driver-npm-recover](../../../references/appium-driver-npm-recover.md) (`--source=npm <pkg>@<ver>`). Disable `execute-driver` on shared servers.

## Android SDK and AVD

`ANDROID_HOME` == `ANDROID_SDK_ROOT` (else `unready`). Prefer `android sdk --version` / `android emulator list`; fallback `cmdline-tools/latest/bin` (`sdkmanager`, `avdmanager`).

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

macOS only (`ios-sim`=`skipped` on Linux/Windows). Needs full Xcode (`xcode-select -p`) + WebDriverAgent signing: `xcrun simctl boot <udid> && xcrun simctl bootstatus <udid> -b`.

## Playwright, Testcontainers & Grids

After approval, `npx playwright install`. Avoid `npx playwright install --with-deps` behind restricted proxies/rootless containers (installs OS libs); bake libs first and set `PLAYWRIGHT_BROWSERS_PATH` for `npx --no-install playwright --version`. Testcontainers needs `docker info` (`DOCKER_HOST` on Colima/OrbStack/rootless; `TESTCONTAINERS_RYUK_DISABLED=true` when Ryuk cannot reach containers). Guides: [appium-server-drivers.md](../../test-engineering/references/appium-server-drivers.md), [mobile-devices-emulators.md](../../test-engineering/references/mobile-devices-emulators.md), [browserstack.md](browserstack.md), [lambdatest.md](lambdatest.md).

## Self-healing diagnostics & 1-click setup (#880)

- **`GET /api/system` `diagnostics`:** `{id, severity, scope, title, detail, fixType, fixAction, fixLabel, fixCommand}` (`error|warn`, `global|android|ios`, `action|command|tab`) + `checks`.
- **`POST /api/setup/action`:** idempotent `install-appium`, `install-appium-drivers`, `appium-start`, `create-default-avd`, `boot-emulator`, `xcode-first-launch`, `download-ios-runtime`, `build-ios-sim-app`, session refresh; `sudo xcode-select` stays `fixType: "command"`.
- **Banner + prompt:** dismissible `role="alert"` banner, setup badge, inline Fix, SSE auto-clear after `setup`, copyable 1-line AI prompt (`LOCAL-SETUP-GUIDE.md`) auditing JDK/Maven/Node/Appium/SDK/Xcode.

## Cross-OS macOS & Windows (#879)

- **macOS (BSD/Apple Silicon):** GUI `PATH` strips `/opt/homebrew/bin`, `/usr/local/bin`, NVM/Volta/asdf/mise, `~/Library/Android/sdk`, `JAVA_HOME`. Avoid `xargs -r`, `setsid -f`, `mktemp -d -p`, `readlink -f`, `ps -C`/`--sort`, `free -g`, `ip route`, `getent hosts`; use `route -n get default`, `dscacheutil`/Python `socket`, `16384` `vm_stat`, `qemu-system-aarch64`, `-gpu auto`.
- **Windows (`pwsh`/Git Bash):** `HttpResponseMessage` lacks `GetResponseStream()` (`$_.ErrorDetails.Message` / `Content.ReadAsStringAsync()`, `$resp.Headers[...]` `string[]` `-join ","`). Use `Get-Process`/`Get-CimInstance` vs `pgrep` (`qemu-system-*.exe`); scope `MSYS_NO_PATHCONV=1` to `--base-path /` (never global `MSYS2_ARG_CONV_EXCL="*"` breaking `mvn`); `.exe`/`.cmd`/`.bat` > extensionless npm shims.
