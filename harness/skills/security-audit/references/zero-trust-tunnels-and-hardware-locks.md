# Zero-Trust CGNAT Tunnels, Encrypted Rendezvous Beacons & Hardware-Lock Resilience

Defensive architecture and read-only audit / in-repo negative-test oracles for workstation daemons, edge WebSocket tunnels, and mobile hardware-bound clients. Do not include exploit procedures, active attack payloads, or unauthorized traffic (`verify.py` `scan_posture`).

## 1. Dual-Listener Split-Trust Daemon (`ASVS v5.0.0-V9`, `MASVS-NETWORK-1`/`2`)

Separate direct local-network transport trust from untrusted edge reverse-proxy ingress (`CWE-300`, `CWE-294`):

- **Direct LAN / Mesh Listener (`0.0.0.0:<tls_port>`):** Enforce TLS 1.3 mutual authentication (client X.509 certificate + SPKI SHA-256 pinning) plus Linux kernel L2 neighbor verification (`/proc/net/arp` MAC binding for direct `RFC 1918` peers).
- **Loopback Reverse-Proxy Listener (`127.0.0.1:<tunnel_port>`):** Bind TLS-terminating reverse proxies and CGNAT WebSocket tunnels (`cloudflared`, `wss://` edge relays) strictly to `127.0.0.1` and treat the proxy as an **untrusted byte pipe**. Mandate an **inner application-layer E2EE channel**:
  1. Mutual SPKI-pinned `ECDSA P-256` authentication over the ephemeral `ECDH P-256` handshake transcript.
  2. `HKDF-SHA256` (`RFC 5869`) session key derivation with distinct domain-separated `info` labels per direction.
  3. `AES-256-GCM` framing binding explicit direction tags (`C2S` vs `S2C`) and strictly monotonic 64-bit sequence numbers in the nonce/AAD so edge proxies remain cryptographically blind and replayed, reflected, or spliced frames fail AEAD verification closed.

## 2. Encrypted Ephemeral Rendezvous Beacons (Post-Reboot 5G Discovery)

When an ephemeral CGNAT tunnel hostname (`wss://...`) rotates across reboots without static DNS:

- Publish an **SPKI-pinned `ECDSA P-256`-signed, `HKDF-SHA256` + `AES-256-GCM`-encrypted rendezvous beacon** (`{wss_url, issued_at_epoch, boot_nonce, ttl_s}`) indexed solely under a non-secret `SHA-256(domain_label || routing_seed)` routing tag.
- **Verification oracle:** Clients reject unsigned, expired, clock-skewed, or non-monotonic `boot_nonce` beacons *before* decrypting or dialing the resolved `wss://` URL (`CWE-347`, `CWE-294`).

## 3. Android Raw TLS SNI over `wss://`, Same-Attempt Fallback & `RFC 8252` PKCE

- **Explicit TLS SNI & hostname verification (`CWE-295`):** Raw Android `SSLSocketFactory.createSocket(...)` wrappers over `wss://` must explicitly set `SSLParameters.setServerNames(List.of(new SNIHostName(host)))` and verify `HttpsURLConnection.getDefaultHostnameVerifier().verify(host, sslSocket.getSession())` before upgrading WebSocket frames.
- **Same-attempt LAN-to-WSS failover:** Bound direct `RFC 1918` LAN socket connect timeouts (`<= 1,500 ms`) and fail over **within the same connection attempt** to the beacon-resolved `wss://` tunnel endpoint so 5G cellular clients never stall in multi-cycle exponential backoff against unreachable private LAN routes.
- **Native OAuth 2.0 PKCE URI scheme (`RFC 8252`, `CWE-346`):** Enforce `S256` PKCE with a single-slash reversed-client-ID custom URI scheme (`<reversed-client-id>:/oauth2redirect`), forbidding `127.0.0.1` loopback OAuth listeners on native Android clients.

## 4. Hardware-Lock Resilience Across Removable USB Docks (`CWE-208`)

Single-NIC MAC locks brick workstation daemons whenever a removable USB-C/Thunderbolt Ethernet adapter is unplugged onto built-in Wi-Fi:

- **Immutable DMI/platform identity + constant-time masked bit-matching:** Bind host identity to immutable motherboard and OS installation anchors (`/sys/class/dmi/id/product_uuid`, `/sys/class/dmi/id/board_serial`, `/etc/machine-id`) compared via constant-time digest matching (`hmac.compare_digest` / `MessageDigest.isEqual` over fixed-length `SHA-256` digests with a required platform quorum bitmask).
- **`0600` HMAC-sealed host-dock attestation:** Persist authorized dock/NIC topology transitions in a `0600` owner-only `HMAC-SHA256`-sealed attestation record keyed to the immutable `(product_uuid || board_serial || machine_id)` tuple. Unplugging a USB dock onto Wi-Fi preserves zero-downtime startup continuity, while copying state or binaries onto foreign motherboard hardware fails attestation closed.
