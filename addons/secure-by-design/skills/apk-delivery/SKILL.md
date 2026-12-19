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
3. **Archive superseded releases:** Move prior sealed APK/daemon pairs out of the active `<artifact-store-id>` release slot into an archive location (record superseded IDs) so stale binaries cannot be reinstalled by accident.
4. **Paired handoff output:** Emit both (a) the mobile APK install link + SHA-256 checksum from `<artifact-store-id>` and (b) the workstation companion daemon upgrade prompt (fetching, verifying `SHA256SUMS.txt`, and restarting cleanly without touching user secrets).
