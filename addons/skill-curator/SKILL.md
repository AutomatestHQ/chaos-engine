---
name: skill-curator
description: "Use when curating skills, enforcing split-SPDX provenance and referral firewalls, quoting YAML frontmatter for skills.sh, verifying non-author verdicts, auditing retracted diagnoses, or compiling conversational paste capsules."
license: Apache-2.0
---

# Skill Curator & Non-Author Verifier (`+0 B` L1)

Opt-in pure-stdlib Wave MSK (`#1366`) helper module: `addons/skill-curator/scripts/muse_skill_curator_and_verifier.py`.

Verified via `tests/scripts/test_muse_skill_curator_and_verifier.py`.

## Guarantees

- Split-SPDX provenance and referral funnel firewall (`UNDETERMINED_ORIGIN_IMPORT_BLOCKED`, `AFFILIATE_REFERRAL_FUNNEL_BLOCKED`).
- Strict `skills.sh` YAML frontmatter quoting, UTF-8 BOM stripping, and `metadata.internal: true`.
- Context-aware safety scanner separating fenced placeholder examples from imperative danger patterns, stripping `${CLAUDE_PLUGIN_ROOT}/`.
- 4-level 3-shingle Jaccard coexistence router and non-author verdict gate (`author_id != verifier_id`).
- Archive-never-delete `14d`/`30d` baseline auditor (`pin`/`lock` immune, `deleted_count == 0`), `2200`/`1375`-char summary budgets, and `80-150`-line redacted paste capsules.
