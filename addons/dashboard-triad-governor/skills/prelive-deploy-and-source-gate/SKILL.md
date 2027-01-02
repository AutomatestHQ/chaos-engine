---
name: prelive-deploy-and-source-gate
description: Use when running the 4-gate pre-live deploy auditor and steganographic watermark or SPDX firewall.
license: MIT
---

# Pre-Live Deploy and Source Gate

Module: `../../scripts/dashboard_triad_governor.py`.

- `scan_prompt_and_spdx_firewall(text, endpoints, licenses)`: flags hidden steganographic codepoints (preserving valid Arabic and emoji ZWJ), blocks firewalled SaaS/MCP domains, AGPL/GPL copyleft licenses, and unlicensed subdirs.
- `audit_prelive_deploy_and_sources(bundle)`: verifies resized images, cache-deception and `Cache-Control: no-store` auth headers, non-tautological RLS policies, and read-only project-scoped data sources.
