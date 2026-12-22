---
name: zero-trust-mtls-pairing
description: Use when designing hardware-bound mTLS 1.3 + SPKI pinning, OIDC PKCE S256 auth, dual-pin cert rotation, or externalized pairing configs.
license: MIT
---

# Zero-Trust mTLS Pairing & Defense-in-Depth

## 1. Four-Layer Admission Architecture (Fail-Closed)
Require all four independent gates before opening an authenticated session; abort startup (`EX_CONFIG=78`) if any lock file is missing, unreadable, or still contains template placeholders:
1. **Host & Device Identity Binding (`CWE-287`):** Bind server startup to host hardware anchors (DMI/machine-id/NIC) and verify client device identity (hardware serial / kernel L2 ARP MAC on LAN fast-path). Store only stretched salted digests (`PBKDF2-HMAC-SHA256`, `>=210,000` iterations, 256-bit CSPRNG salt) — never raw PII.
2. **Mutual `TLSv1.3` + Leaf `SPKI` Pinning (`CWE-295`, `CWE-319`):** Disable cleartext (`cleartextTrafficPermitted="false"`) and TLS <=1.2. Enforce `setNeedClientAuth(true)` and custom `X509ExtendedTrustManager` requiring `chain.length == 1`, `BasicConstraints: critical, CA:FALSE`, `checkValidity()`, and exact `SHA-256(SubjectPublicKeyInfo)` match. Zero public CA fallback (immune to user-installed proxy CAs).
3. **Native OIDC `PKCE S256` (`RFC 8252`, `CWE-347`):** Use system browser / Custom Tabs (never embedded `WebView`) with zero `client_secret`, 128-bit `state` & `nonce`, and `S256` code challenge. Verify JWTs server-side against a hardcoded HTTPS JWKS endpoint only (blocks `API7:2023` SSRF; ignore `jku`/`x5u`/embedded JWK headers), enforcing `alg == RS256`/`ES256` and `>=2048`-bit RSA keys.
4. **Constant-Time Verification & Command Isolation (`CWE-208`, `CWE-78`, `CWE-214`):** Compare all hashes, SPKI digests, `state`, and `nonce` via `MessageDigest.isEqual`. Never pass secrets on process `argv` (use `-storepass:env` / env vars). Never invoke shell concatenation for PTY/multiplexer commands (`List<String>` argv + strict `^[A-Za-z0-9._-]{1,64}$` validation).

## 2. Dual-Pin Certificate Rotation & Externalized Pairing
- **External Config vs. Sealed Fallback:** Support an external `0600` `pairing.yaml` + env overrides (`PAIRING_CONFIG`, `SERVER_SPKI_PIN`, `ALLOWED_SUBJECT_HASH`) while keeping a static sealed fallback for air-gapped single-owner builds.
- **Zero-Downtime Dual-Pin Window:** Accept `{current_spki, next_spki}` simultaneously during rotation; ship the new cert, verify clients connect with `next_spki`, then promote `next -> current` and revoke the old pin.
- **Ephemeral Bootstrap (`pair` CLI):** Short-lived (<=120s) single-use QR/PAKE code exchanges public SPKI pins and generates keys on-device inside hardware Keystore/StrongBox so private keys never cross the network.
- **Conscrypt/Relay SNI & E2EE:** On mobile `wss://` relay fallbacks, explicitly set TLS SNI on Conscrypt sockets and wrap payloads in SPKI-pinned ECDH + AES-256-GCM with monotonic replay guards (`API4:2023` frame/session caps).
