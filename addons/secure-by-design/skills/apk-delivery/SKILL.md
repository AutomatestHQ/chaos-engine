---
name: apk-delivery
description: Use when packaging, sealing, verifying, archiving, and distributing a signed Android APK paired with a companion daemon release.
license: MIT
---

# Sealed APK & Companion Daemon Delivery

Parameterized release runbook for Android APK + companion server daemon pairs (`<release-dir>`, `<artifact-store-id>`, `<signing-key-alias>`). Zero hardcoded Drive IDs, secrets, or key fingerprints.

## Release Sealing Checklist

1. **Manifest:** Check `<release-dir>/SHA256SUMS.txt` (`sha256sum -c`); abort on mismatch.
2. **Signing:** Verify `apksigner verify --print-certs` SHA-256 matches permanent `RSA-4096` `<signing-key-alias>` outside git. No debug certs.
3. **Upload-before-prune:** Upload/verify `<app.apk>` + daemon `.zip` in `<artifact-store-id>` before archiving prior builds.
4. **Zip fallback:** Keep `.zip`-wrapped APK fallback with direct `.apk` links + SHA-256.
5. **Handoff:** Emit mobile APK link + SHA-256 and zero-rebuild daemon upgrade prompt (verify `.zip`, atomic swap, keep `tmux`/secrets).
6. **Cloud-Queue Gate:** For blank/`CCB1.` `DEFAULT_WS_URL`, require `chaos-control-relay.service` `# X-ChaosControl-Managed: v4` + `0600` `gdrive-queue.env` (`/health` `drive_worker_configured: true`). Pair `CHAOS_EXPECTED_OWNER_HASH` with `CHAOS_OWNER_PBKDF2_SALT_B64` (or omit) for `verify_drive_file_single_owner`. Sync `files["registry.json"]` in place in the 12-key `chaos-control-e2ee-vault-v3.json` (never overwrite with `export-vault-bundle`); exclude vault, `queue/`, `results/` from pruning. Verify offline `ChaosEnvelope v3` round-trip and Linux `gi` (AT-SPI2).
- **Default Release-on-Change & Standalone Signing Guide (`docs/SIGNING_AND_RELEASE.md`):** Every mobile/companion app repository must ship a standalone, zero-PII `docs/SIGNING_AND_RELEASE.md` linked from `README.md` (`addons/secure-by-design/scripts/verify_app_release_readiness.py`). Whenever new work lands on `main`, execute the full commit-derived CalVer build, permanent `RSA-4096` sealing/signing, companion daemon hot-upgrade, and upload-before-archive release flow by default.
- **Universal Release Contract & Flat-Latest Drive Parity (`D21-A`/`D24-A`/`D25-A`):** Zero permanent owner RSA-4096 keystores in GitHub Secrets (`chaos-control` publishes zero public APKs; `chaos-terminal`/`chaos-vr`/`chaos-hub` publish only `*-template-debug-signed.apk`; owner-sealed APKs go solely to private Google Drive). Keep only active CalVer artifacts in `gdrive:<app>/`, upload fresh digest-suffixed artifacts + verify `rclone check --one-way` (`0 differences found`) before moving prior builds to `gdrive:<app>/archived-superseded/v<old-calver>/`. Drive releases via `scripts/release/release_contract.py` (`preflight`, `build-sealed`, `verify`, `publish-drive`, `upgrade-local`) orchestrated by thin `scripts/release/chaos_release.py`. Preserve `verifier_verify_adb_installs=1` on OP13 via read-only `scripts/release/adb_sideload_preflight.py` (`45s` cap -> clean `blocking: unverifiable`).
