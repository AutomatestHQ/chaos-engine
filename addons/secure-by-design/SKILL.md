---
name: secure-by-design
description: Use when designing mTLS/OIDC pairing, sealed CI/CD, ANR-proof mobile clients, agentic CLI turn detectors, terminal UX, apk-delivery, MCP tool-server guards, or passive E2E security gates.
license: MIT
---

# Secure-by-Design Engineering & Resilience Router

Opt-in pack (`+0 B` always-loaded L1 growth). Load **one** skill below per task. Every pattern here is provider-neutral and zero-PII: never commit real emails, MAC addresses, device serials, LAN IPs, SPKI digests, OAuth client IDs, keystore passwords, or tokens.

| Task | Load skill |
| --- | --- |
| Hardware-locked mTLS 1.3 + SPKI pinning, OIDC PKCE, dual-pin rotation, pairing config | [zero-trust-mtls-pairing](skills/zero-trust-mtls-pairing/SKILL.md) |
| Zero-relogin release signing, template-vs-sealed CI split, SHA-pinned actions, PII gates | [sealed-release-cicd](skills/sealed-release-cicd/SKILL.md) |
| Mobile resume ANR/freeze elimination, Keystore caching, HWUI cache self-heal, WCAG themes | [mobile-resilience-and-anr-proofing](skills/mobile-resilience-and-anr-proofing/SKILL.md) |
| Agentic CLI PTY/tmux turn-end vs sub-command exit & prompt detection state machines | [agentic-cli-turn-detection](skills/agentic-cli-turn-detection/SKILL.md) |
| Soft-wrap unbroken copy, persistent session naming, resize-free HUDs, one-line setup prompts | [mobile-terminal-ux-patterns](skills/mobile-terminal-ux-patterns/SKILL.md) |
| Sealed Android APK + companion daemon manifest, RSA-4096 cert check, archive & paired handoff | [apk-delivery](skills/apk-delivery/SKILL.md) |
| Python MCP/tool-server AST guard, bounded subprocess, TTL cache & path confinement | [mcp-tool-server-hardening](skills/mcp-tool-server-hardening/SKILL.md) |
| Final-stage passive E2E security posture (headers, cookies, CORS, browser exposure, authz matrix) | [e2e-security-gate](skills/e2e-security-gate/SKILL.md) |

Scripts (stdlib, 0 net): `scripts/cve_triage_and_ssvc_governor.py`.
