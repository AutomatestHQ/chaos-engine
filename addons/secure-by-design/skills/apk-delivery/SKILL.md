---
name: apk-delivery
description: Use when packaging, sealing, verifying, archiving, and distributing a signed Android APK paired with a companion daemon release.
license: MIT
---

# Sealed APK & Companion Daemon Delivery

Parameterized release runbook for Android APK + companion server daemon pairs (`<release-dir>`, `<artifact-store-id>`, `<signing-key-alias>`). Zero hardcoded Drive IDs, secrets, or key fingerprints.

## Release Sealing Checklist

1. **Manifest integrity:** Generate and verify `SHA256SUMS.txt` covering both APK and companion daemon archive (`sha256sum -c SHA256SUMS.txt`); abort on any mismatch before upload or install.
2. **Permanent signing identity:** Verify the APK signing certificate matches the expected permanent `RSA-4096` release fingerprint stored outside git (`apksigner verify --print-certs <app.apk>`). Never ship debug or ephemeral certificates (preserves in-place upgrades, OAuth tokens, and hardware Keystore entries).
3. **Archive superseded releases:** Move prior sealed APK/daemon pairs out of the active release slot into an archive location (record superseded IDs) so stale binaries cannot be reinstalled by accident.
4. **Paired handoff output:** Emit both (a) the mobile APK install link + SHA-256 checksum and (b) the workstation companion daemon upgrade prompt (fetching, verifying `SHA256SUMS.txt`, and restarting cleanly without touching user secrets).
