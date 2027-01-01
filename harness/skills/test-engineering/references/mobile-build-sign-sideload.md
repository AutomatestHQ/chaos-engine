# Mobile Build, Sign & Sideload (Android APK & iOS `xtool` IPA)

Cross-OS (Linux, Win+WSL2, macOS). Run `env_doctor.py` read-only first; ask owner before installs/auth/device writes.

## 1. Android APK

- **Deps:** JDK 21, `ANDROID_HOME==ANDROID_SDK_ROOT`, `zipalign`, `apksigner`, `adb`, Gradle (pure-CLI: [android-cli-apk-and-keystore.md](android-cli-apk-and-keystore.md)).
- **Build:** `./gradlew assembleRelease` · Win `.\gradlew.bat assembleRelease` (`.bat`/`.exe`, no global `MSYS2_ARG_CONV_EXCL="*"`).
- **Sign:** `zipalign` before `apksigner` (else v2/v3 breaks). Persistent `0600` PKCS#12 (`env:`/`file:` pass) + monotonic `versionCode` keeps `AndroidKeyStore` across `adb install -r` (`--v1-signing-enabled false` needs `minSdk>=24`; Win: `apksigner.bat`, `$env:SIGNING_P12_PATH`):

```bash
zipalign -f -p 4 build/in.apk build/a.apk && zipalign -c -p 4 build/a.apk
apksigner sign --ks "$SIGNING_P12_PATH" --ks-type PKCS12 --ks-pass env:SIGNING_KS_PASS \
  --v1-signing-enabled false --v2-signing-enabled true --v3-signing-enabled true \
  --out build/rel.apk build/a.apk && apksigner verify --verbose build/rel.apk
```

- **Sideload:** `adb devices` -> `adb install -r build/rel.apk`; remote -> Route 0 `ChaosControl` ([android-background-control.md](android-background-control.md)).
- **OP13 / ColorOS Consent Pre-Flight (`D24-A`, repo-only):** Preserve `verifier_verify_adb_installs=1`; never automate lockscreen/PIN/biometric/OS-consent taps. Run `python3 scripts/release/adb_sideload_preflight.py --apk build/rel.apk` (read-only `dumpsys power` awake check + `dumpsys window` `com.oplus.stdsp/.extappdetail.model.scan.ui.InstallGuideActivity` probe + bounded `45s` `adb install -r` timeout -> clean `blocking: unverifiable` when awaiting owner tap).
- **Universal Contract (`D21-A`/`D25-A`):** Use `scripts/release/release_contract.py` (`preflight`/`build-sealed`/`verify`/`publish-drive`/`upgrade-local`) + `scripts/release/chaos_release.py` (full JDK `javac` required, `--min-sdk-version 24` v2/v3, zero `*.idsig`, upload + `rclone check --one-way` before archiving to `archived-superseded/v<old>/`).

## 2. iOS `.ipa` (`xtool` & `xcodebuild`)

`xtool` (`xtool-org/xtool`, MIT, `v1.27.0`/`2.0.0-beta.6`; Linux/macOS/WSL2 only—no native Win binary).

- **Prebuilt `.ipa` (Zero `Xcode.xip`):** `xtool install` skips Swift/Xcode/`EnsureSDKOperation`. Needs `xtool`, `zip`, `unzip` (+ `usbmuxd` Linux/WSL2; `APPIMAGE_EXTRACT_AND_RUN=1` no FUSE):

```bash
xtool auth login && xtool devices --no-wait # Apple ID (GrandSlam+Omnisette) or ASC .p8; status: xtool auth status
xtool install --udid <udid> A.ipa           # AutoSigner+RCodesignSigner sign/install
xtool launch --udid <udid> <id>             # Uninstall: xtool uninstall --udid <udid> <id>
```

- **WSL2:** Admin `usbipd list` -> `bind --busid <id>` -> `attach --wsl --busid <id>`; run `usbmuxd`. On `AFCClient.Error.muxError`, run host TCP usbmuxd forwarder + `USBMUXD_SOCKET_ADDRESS=<host>:<port>`.
- **Source:** Linux/WSL2: download `Xcode.xip` (`developer.apple.com/download/all/?q=Xcode`), v1.x `xtool sdk install [--slim] <Xcode.xip>` (v2.0+ extract `Xcode.app` -> `xtool xcode install <Xcode.app>`/`XTL_XCODE_APP`), `xtool dev build -c release --ipa` (`xtool/<P>.ipa`). macOS: Darwin SDK (`--swift-sdk arm64-apple-ios` Swift 6.1-6.3; `--build-system swiftbuild --triple arm64-apple-ios` Swift >= 6.4); native `xcodebuild -scheme <S> -destination 'generic/platform=iOS' -archivePath build/A.xcarchive archive` + `xcodebuild -exportArchive -archivePath build/A.xcarchive -exportPath build/ipa -exportOptionsPlist ExportOptions.plist`.
- **Zero-Secret CI:** `macos-15` only: `xtool dev build -c release --ipa` emits `arm64-apple-ios` unsigned/adhoc (`RCodesignSigner`) `xtool/<P>.ipa`, zero secrets.

## 3. Apple EULA & Redaction Law

- `xtool` is MIT; `Xcode.xip`/`.xtoolsdk` follow **Apple Xcode & Apple SDKs Agreement** — **NEVER** commit, cache, vendor, or redistribute them.
- **Zero PII:** Never log Apple IDs, team IDs, `.p8`, UDIDs, or tokens (`env_doctor.py` redacts `xtool auth status` -> `authenticated=true|false`, `xtool devices --no-wait` -> `devices=<N>`).

## 4. Five `xtool` Gotchas

1. **Auto `.library` (`Package.swift`):** `.library(name:"<App>", targets:["<App>"])` (not `.executable`/`.static`/`.dynamic`), `@main struct <App>App: App`; `Packer` builds `xtool/.xtool-tmp/Package.swift`+`stub.c`.
2. **`xtool.yml`:** `version: 1` + (`bundleID`|`orgID`); opt `product`, `infoPath`, `entitlementsPath`, `iconPath` (`.png`), `resources`, `extensions`, `skipLSP`.
3. **No `$(...)` in `infoPath`:** verbatim `PropertyListSerialization`; forbid `$(EXECUTABLE_NAME)`, `$(MARKETING_VERSION)`, `$(CURRENT_PROJECT_VERSION)`.
4. **Add `DTPlatformName=iphoneos`:** `Packer` omits it; add `<key>DTPlatformName</key><string>iphoneos</string>` (`ios_ipa_acceptance.py`/farms).
5. **CLI/archive:** `xtool devices --no-wait`, `zip`+`unzip` (`ProcessZIPCompressor`), `APPIMAGE_EXTRACT_AND_RUN=1` no FUSE.

## 5. 1-Line Setup & Prompt

- **Doctor:** `python3 .chaos-engine/scripts/ci/env_doctor.py --text` (Win `py -3 ...`; `--strict mobile-android`|`mobile-ios-xtool`).
- **Prompt:** `Run env_doctor.py read-only, then guide me baby-steps (approval before installs/auth/device writes) to build, sign, verify & sideload <APK|xtool IPA> on <Linux|Win+WSL2|macOS> per mobile-build-sign-sideload.md without secrets or Xcode.xip.`
