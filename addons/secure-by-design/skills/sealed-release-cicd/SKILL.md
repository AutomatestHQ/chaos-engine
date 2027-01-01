---
name: sealed-release-cicd
description: Use when separating unsealed CI template builds from local sealed releases, preserving zero-relogin signing keys, or enforcing SHA-pinned CI and CWE-798 PII gates.
license: MIT
disable-model-invocation: true
---

# Sealed Release CI/CD & Supply-Chain Hygiene

## 1. Unsealed CI Template vs. Local Sealed Builds
Never commit live lock bundles, keystores, or personal identifiers into git or CI artifacts:
- **Repository & CI (`unsealed template`):** Commit only sanitized template configs (`REPLACE_WITH_*` placeholders) and build unsealed verification artifacts in CI (compile, unit/parity tests, unsigned or ephemeral-debug APK, template daemon ZIP).
- **Local Sealed Release (`sealed build`):** Run a local sealer script that reads `0600` secrets from a gitignored `.secrets/` directory (`0700`), injects partitioned configs (client artifact NEVER receives server keystore password; server NEVER receives client private key), and verifies a negative rogue-cert handshake test before packaging.

## 2. Zero-Relogin Release Signing & Keystore Persistence
- Persist one `RSA-4096` release signing keystore outside the repo (`0600`) and reuse it across every release so OS package managers perform in-place upgrades without wiping app data, OAuth tokens, or hardware Keystore entries.
- Never pass keystore/key passwords on CLI `argv` (`CWE-214`); inject via environment variables (`-storepass:env`, Gradle env props) or GitHub Actions encrypted Secrets (`ANDROID_KEYSTORE_BASE64`, `ANDROID_KEY_ALIAS`, `ANDROID_KEYSTORE_PASSWORD`).
- Publish `SHA256SUMS.txt` alongside every release archive; require install/upgrade scripts to verify `sha256sum` and abort on mismatch before extracting.

## 3. Supply-Chain Pinning & CWE-798 Zero-PII Gates
- **40-Char SHA Pinning:** Pin every GitHub Action (`uses: owner/repo@<40-hex-sha> # vX.Y.Z`) and enforce an automated CI audit step that fails if any workflow uses a mutable tag (`@v4`, `@main`).
- **Pre-Commit & CI Zero-PII Hygiene Gate (`CWE-798`):** Fail CI on any tracked match for private keys (`BEGIN .* PRIVATE KEY`), keystores (`*.p12`, `*.jks`, `*.keystore`), real OAuth client IDs, raw MAC addresses, RFC-1918 LAN IPs outside docs examples, or non-placeholder lock properties.
- **Artifact Pruning Discipline:** Keep only the active sealed release pair in distribution storage; exclude `chaos-control-e2ee-vault-v3.json`, `queue/`, and `results/`.
- **Vault Isolation & Dual-Transport Parity:** Never overwrite the 12-key cloud-sealer vault with 1-key public `export-vault-bundle`; sync `files["registry.json"]` in place. Before sealing, verify `CCB1.` Quick Tunnel + Cloud Drive Queue Bus parity (`# X-ChaosControl-Managed: v4`, `drive_worker_configured: true`, offline `ChaosEnvelope v3` round-trip).
- **Two-Tier Public Release & Universal Contract (`D21-A`/`D25-A`):** Never store permanent owner RSA-4096 keystores in GitHub Secrets. Public GitHub Releases emit at most `*-template-debug-signed.apk` (zero APKs for `chaos-control`); owner-sealed fleet releases run locally via each repo's `scripts/release/release_contract.py` (`preflight`, `build-sealed`, `verify`, `publish-drive`, `upgrade-local`) orchestrated by thin `scripts/release/chaos_release.py`, enforcing `--min-sdk-version 24` v2/v3 signing, zero `*.idsig`, and upload-then-`rclone check --one-way`-then-archive to `archived-superseded/v<old-calver>/`.
