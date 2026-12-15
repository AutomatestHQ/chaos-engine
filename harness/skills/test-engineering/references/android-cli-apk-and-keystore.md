# Zero-Gradle Android CLI APK Pipeline & Hardware Keystore Resilience

Load when building, signing, upgrading, or auditing native Android apps (API 29-35) from headless Linux/CI terminals without Gradle daemons, or when diagnosing flagship One UI / StrongBox launch and session persistence failures.

## 1. Deterministic Pure-CLI APK Build & In-Place Upgrade Continuity (API 29-35)

Build reproducible APKs directly with Android SDK `build-tools` (`aapt2`, `javac`, `d8`, `zipalign`, `apksigner`):

1. **Compile resources & generate `R.java`:**
   ```bash
   aapt2 compile --dir app/src/main/res -o build/res.zip
   aapt2 link -I "$ANDROID_HOME/platforms/android-35/android.jar" \
     --manifest app/src/main/AndroidManifest.xml \
     --java build/gen --min-sdk-version 29 --target-sdk-version 35 \
     -o build/base.apk build/res.zip
   ```
2. **Compile bytecode & DEX (`Java 11` target):**
   ```bash
   javac --release 11 -encoding UTF-8 \
     -cp "$ANDROID_HOME/platforms/android-35/android.jar" \
     -d build/classes $(find app/src/main/java build/gen -name '*.java')
   d8 --min-api 29 --lib "$ANDROID_HOME/platforms/android-35/android.jar" \
     --output build/dex $(find build/classes -name '*.class')
   ```
3. **Uncompressed `ZIP_STORED` `classes.dex` + 4-byte `zipalign` before signing:**
   Android 11-15 (API 30-35) directly `mmap`s `classes.dex` and `resources.arsc` from the installed APK. Packing `classes.dex` with `ZIP_DEFLATED` or running `zipalign` *after* `apksigner` triggers `INSTALL_PARSE_FAILED_UNEXPECTED_EXCEPTION` or invalidates the APK Signature Scheme v2/v3 block:
   ```bash
   cp build/base.apk build/unaligned.apk
   (cd build/dex && zip -q -0 ../unaligned.apk classes*.dex)
   zipalign -f -p 4 build/unaligned.apk build/aligned.apk
   zipalign -c -p 4 build/aligned.apk
   ```
4. **Persistent PKCS#12 v2+v3 signing across monotonic `versionCode` upgrades:**
   Ephemeral debug keystores break `adb install -r` (`INSTALL_FAILED_UPDATE_INCOMPATIBLE`), forcing an uninstall that wipes `AndroidKeyStore` hardware keys and OAuth tokens. Sign every build with a persistent `0600` PKCS#12 keystore (passphrase via `env:` or `file:`, never CLI argv) and increment `android:versionCode` monotonically:
   ```bash
   apksigner sign --ks "$SIGNING_P12_PATH" --ks-type PKCS12 \
     --ks-pass env:SIGNING_KS_PASS \
     --v1-signing-enabled false --v2-signing-enabled true --v3-signing-enabled true \
     --out build/app-release.apk build/aligned.apk
   apksigner verify --verbose build/app-release.apk
   ```

## 2. Native Android OAuth 2.0 PKCE Redirects (`RFC 8252`)

- Use a **single-slash reversed-client-ID custom URI scheme** (`<reversed-client-id>:/oauth2redirect`) registered via an `<intent-filter>` (`VIEW`, `DEFAULT`, `BROWSABLE`) paired with `S256` PKCE (`CodeVerifier`).
- Never bind `http://127.0.0.1:<port>` loopback listeners for native Android OAuth client IDs: Google OAuth Android client policy rejects loopback redirect URIs inside Custom Tabs with `Error 400: invalid_request`.

## 3. Flagship Startup Guards & 3-Tier Hardware Keystore Fallback (One UI / API 35)

- **`AbsListView.setOnScrollListener` synchronous construction trap:** On Android / One UI API 35, `ListView.setOnScrollListener(...)` fires `onScroll(...)` synchronously *inside* registration before downstream sibling views (such as floating jump-to-latest pills) are assigned, crashing launch with `NullPointerException`. Initialize all referenced UI fields before registering listeners and null-guard every callback view reference.
- **On-screen `Activity.onCreate` diagnostic fallback & off-UI KDF:** Wrap `onCreate` initialization in a `try / catch (Throwable t)` fallback rendering a selectable monospace diagnostic view (sanitized stack trace + `versionCode`, zero secrets) so field crashes without `adb` never fail as a blank window. Run `210,000+` round `PBKDF2WithHmacSHA256` derivations strictly on a background executor, never on the UI Looper.
- **3-tier `AndroidKeyStore` StrongBox-to-TEE fallback cascade:** Flagship Dedicated Secure Elements (Knox StrongBox / Titan M2) frequently reject **256-bit** StrongBox symmetric `AES/GCM/NoPadding` key generation (`StrongBoxUnavailableException` / `ProviderException`) while supporting **128-bit** StrongBox or **256-bit** Hardware TEE. Probe deterministically:
  1. `StrongBox AES-256-GCM` (`setIsStrongBoxBacked(true)`, `setKeySize(256)`)
  2. `StrongBox AES-128-GCM` (`setIsStrongBoxBacked(true)`, `setKeySize(128)`)
  3. `Hardware TEE AES-256-GCM` (`setIsStrongBoxBacked(false)`, `setKeySize(256)`, verifying hardware backing via `KeyInfo.getSecurityLevel() >= SECURITY_LEVEL_TRUSTED_ENVIRONMENT` on API 31+ or `KeyInfo.isInsideSecureHardware()` on API 29-30).
