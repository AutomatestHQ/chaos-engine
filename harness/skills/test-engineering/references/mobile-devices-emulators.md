# Mobile Emulators & Simulators (Android AVD & iOS `simctl`)

Load when auditing, creating, or booting Android emulators (`avdmanager`/`emulator`/`adb`) or iOS simulators (`xcrun simctl`) locally or in CI.

## 1. Iron Law 7 Approval & Doctor First

Run `python3 .chaos-engine/scripts/ci/env_doctor.py` before suggesting any SDK download, image pull, AVD creation, or boot. Obtain explicit owner approval first (`fixNext` hints are advisory, not approval).

## 2. Local Host Thermal, VRAM & Resource Governance (Laptops / Workstations)

Prevent thermal runaway (`k10temp Tctl` / `Package id 0 >= 95 C` hardware trips) and GPU VRAM OOM collisions before booting any local AVD:

- **Pre-Flight Thermal Gate & 30s Watchdog:** Probe `sensors` (`Tctl` / `Package id 0`) or `/sys/class/hwmon` before boot and every `30s` during runs. Hold/pause test dispatch when `> 88 C`; execute `adb emu kill` immediately at `>= 92 C` and wait until `< 75 C` before at most **1** bounded relaunch (never enter infinite emulator relaunch loops; abort and report `Blocked` if thermals re-cross `88 C`).
- **Lightweight AVD Profile & CPU/RAM Caps:** Default local runs to `<= 1080x2340` profiles (e.g. `Pixel_5_API_36`), never `1344x2992` flagship skins with `-no-snapshot`. Cap hardware flags to `-cores 4 -memory 2048`, launch under `nice -n 10` (and `taskset` core affinity / `4G` bounded memory scope where supported), and reuse Quickboot snapshots (`-no-snapshot-save` after one clean seeded snapshot).
- **Resident LLM VRAM Coexistence:** Check `nvidia-smi` before choosing a renderer. When local LLM/embedding servers (`llama-server`, `ollama`, ONNX) hold GPU VRAM (e.g. `>= 4.5 GB` on a `6 GB` dGPU), **forbid `-gpu host`**; keep `-gpu swiftshader_indirect` paired with the lightweight `1080x2340` 4-core cap.
- **Single-Emulator Lock & Finite-Shell Daemon Lifetime:** Refuse boot when `pgrep '^qemu-system'` already shows an active instance, and arm `trap 'adb emu kill >/dev/null 2>&1 || true' EXIT`. Because finite shell tool invocations reap background `nohup ... &` child trees on return, either launch the emulator via an explicit persistent daemon/job wrapper or run boot + `adb wait-for-device` + test command + `adb emu kill` inside one single guarded shell scope.

## 3. Android AVD (Headed Local vs Headless CI)

- Check hardware acceleration (`KVM` on Linux, `HVF` on macOS, `WHPX` on Windows) via `emulator -accel-check`, matching ABI (`x86_64` on Intel/AMD; `arm64-v8a` on Apple Silicon / arm64).
- **Guarded single-scope boot & teardown:**

```bash
pgrep '^qemu-system' >/dev/null && { echo "emulator already running"; exit 1; }
trap 'adb emu kill >/dev/null 2>&1 || true' EXIT
nice -n 10 emulator -avd Pixel_5_API_36 -cores 4 -memory 2048 -no-window \
  -gpu swiftshader_indirect -no-audio -no-boot-anim -no-snapshot-save &
adb wait-for-device
until [ "$(adb shell getprop sys.boot_completed | tr -d '\r')" = "1" ]; do sleep 2; done
adb shell settings put global window_animation_scale 0
adb shell settings put global transition_animation_scale 0
adb shell settings put global animator_duration_scale 0
```

- Never clear or kill personal/shared devices.

## 4. iOS Simulator (`xcrun simctl`, macOS Only)

- Requires full Xcode (`xcode-select -p` -> `/Applications/Xcode.app/Contents/Developer`), not Command Line Tools alone:

```bash
xcrun simctl list devices available
xcrun simctl boot "<UDID>" && xcrun simctl bootstatus "<UDID>" -b
# Optional headed UI: open -a Simulator --args -CurrentDeviceUDID "<UDID>"
xcrun simctl shutdown "<UDID>"
```

## Linked Skills

- [appium-server-drivers.md](appium-server-drivers.md) | [mobile-automation-patterns.md](mobile-automation-patterns.md) | [browserstack.md](../../test-env-setup/references/browserstack.md) | [env-matrix.md](../../test-env-setup/references/env-matrix.md)
