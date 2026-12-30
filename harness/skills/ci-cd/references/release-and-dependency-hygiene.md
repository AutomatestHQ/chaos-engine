# Dependency, Supply-Chain, Release & Changelog Hygiene

Load when bumping dependencies, configuring lockfiles, auditing CVEs/SBOMs, curating releases/changelogs, or cutting tags. Cross-check security exposure with [security-audit](../../security-audit/SKILL.md).

## 1. Dependency & Lockfile Discipline

| Ecosystem | Pinning & Lockfile Rule | Audit Command |
| --- | --- | --- |
| Python | Pin exact transitive versions in lockfile/constraints; verify SHA hashes where supported | `pip-audit` / `uv pip audit` |
| Node / TS | Commit `package-lock.json` / `pnpm-lock.yaml`; use `npm ci` in CI (never float `^` on CLI tools) | `npm audit --audit-level=high` |
| Java / JVM | Pin plugin & dependency versions in POM/Gradle version catalog + lockfile | `dependency-check` / OWASP |
| Go / Rust | Commit `go.sum` / `Cargo.lock`; run `govulncheck` / `cargo audit` on release branches | `govulncheck ./...` / `cargo audit` |
| GitHub Actions | Pin third-party `uses:` actions to immutable 40-char commit SHAs, not floating `@vN` tags | `actions/checkout@<sha>` |

## 2. Safe Major-Version Upgrade Playbook

1. Read upstream release notes and breaking-change migration guides before bumping.
2. Isolate dependency bumps from unrelated feature edits so `git bisect` stays sharp.
3. Run full unit, integration, and cross-OS build/pack verification after the bump.
4. Confirm minimum supported runtime versions (`engines`, `requires-python`, JVM target) match CI matrix.

## 3. SemVer, Changelog & Reproducible Release Checklist

- **SemVer contract:** `MAJOR` = breaking public API/schema/CLI removal, `MINOR` = backwards-compatible capability, `PATCH` = bug/security fix.
- **Changelog curation:** group entries cleanly (`Breaking`, `Added`, `Fixed`, `Security`, `Deprecated`) citing PR/issue numbers; exclude internal noise commits.
- **Reproducible artifacts:** verify version tags match package manifests, publish checksums (`.sha256`) + build attestation, and test clean install/upgrade from the built artifact.
- **ELF floor:** native Linux binaries pass `readelf -d` `DT_NEEDED` against the base-OS allowlist and `objdump -T` `GLIBC_*` symbols `<= 2.35`, then a container install/smoke/remove gate. `python3 scripts/ci/elf_floor.py` (repo-only) is the offline check.
- **Mobile (APK/IPA):** [mobile-build-sign-sideload.md](../../test-engineering/references/mobile-build-sign-sideload.md) (PKCS#12 APK, `macos-15` `xtool` `.ipa`, Apple EULA).

## 4. Bundled Tarball Advisories & Advisory Floor Tests

- **Bundled `.tgz` (`inBundle: true`) transitive packages:** `package.json` `overrides` do not rewrite nested dependencies physically packed inside upstream `bundleDependencies` tarballs unpacked by `npm ci --ignore-scripts`. Pair lockfile hoisting with post-`npm ci` disk replacement for below-floor bundled copies.
- **Gate triggers & semver floor assertions:** Include `**/package.json` and `**/package-lock.json` in CI dependency-review path filters, and assert semver `>=` advisory floors in unit tests rather than exact version literals that block future patch upgrades.
