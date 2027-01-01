---
name: apk-delivery
description: Use when packaging, sealing, verifying, archiving, and distributing a signed Android APK paired with a companion daemon release.
license: MIT
---

# Sealed APK & Companion Daemon Delivery

Parameterized release runbook for Android APK + companion server daemon pairs (`<release-dir>`, `<artifact-store-id>`, `<signing-key-alias>`). Zero hardcoded Drive IDs, secrets, or key fingerprints.

## Release Sealing Checklist

1. **Manifest integrity:** Generate and verify `<release-dir>/SHA256SUMS.txt` covering both APK and companion daemon archive (`sha256sum -c SHA256SUMS.txt` on Linux, `shasum -a 256 -c SHA256SUMS.txt` on macOS); abort on any mismatch before upload or install.
2. **Permanent signing identity:** Inspect the APK certificate (`apksigner verify --print-certs <release-dir>/<app.apk>`) and compare its SHA-256 fingerprint explicitly against the expected permanent `RSA-4096` fingerprint for `<signing-key-alias>` stored outside git; abort on mismatch. Never ship debug or ephemeral certificates (preserves in-place upgrades, OAuth tokens, and hardware Keystore entries).
3. **Upload-before-prune zero-downtime ordering:** Upload and verify the new sealed `<app.apk>` and companion daemon `.zip` (SHA-256 checksums + reachable links in `<artifact-store-id>`) *before* archiving or removing superseded releases, so a mid-upload failure never leaves zero installable builds. Archive prior pairs out of the active slot and record superseded IDs so stale binaries cannot be reinstalled by accident.
4. **Host chip `.zip` fallback:** If an assistant or delivery surface rejects raw `.apk` file chips/attachments, provide a `.zip`-wrapped copy as fallback while preserving direct-install `.apk` links and SHA-256 checksums in `<artifact-store-id>`.
5. **Paired handoff output (zero-rebuild daemon upgrade):** Emit both (a) the mobile APK install link + SHA-256 checksum from `<artifact-store-id>` and (b) a workstation companion daemon upgrade prompt that fetches and `SHA-256`-verifies the sealed daemon `.zip` (never rebuilding an unsealed JAR/binary from git source), swaps atomically, and restarts user services cleanly without killing active `tmux` sessions or touching user secrets.
- **Default Release-on-Change & Standalone Signing Guide (`docs/SIGNING_AND_RELEASE.md`):** Every mobile/companion app repository must ship a standalone, zero-PII `docs/SIGNING_AND_RELEASE.md` linked from `README.md` (`addons/secure-by-design/scripts/verify_app_release_readiness.py`). Whenever new work lands on `main`, execute the full commit-derived CalVer build, permanent `RSA-4096` sealing/signing, companion daemon hot-upgrade, and upload-before-archive release flow by default.
- **Universal Release Contract & Flat-Latest Drive Parity (`D21-A`/`D24-A`/`D25-A`):** Zero permanent owner RSA-4096 keystores in GitHub Secrets (`chaos-control` publishes zero public APKs; `chaos-terminal`/`chaos-vr`/`chaos-hub` publish only `*-template-debug-signed.apk`; owner-sealed APKs go solely to private Google Drive). Keep only active CalVer artifacts in `gdrive:<app>/`, upload fresh digest-suffixed artifacts + verify `rclone check --one-way` (`0 differences found`) before moving prior builds to `gdrive:<app>/archived-superseded/v<old-calver>/`. Drive releases via `scripts/release/release_contract.py` (`preflight`, `build-sealed`, `verify`, `publish-drive`, `upgrade-local`) orchestrated by thin `scripts/release/chaos_release.py`. Preserve `verifier_verify_adb_installs=1` on OP13 via read-only `scripts/release/adb_sideload_preflight.py` (`45s` cap -> clean `blocking: unverifiable`).
