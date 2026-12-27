---
name: skill-curator
description: "Use when curating skills, enforcing split-SPDX provenance and referral firewalls, quoting YAML frontmatter for skills.sh, verifying non-author verdicts, auditing retracted diagnoses, or compiling conversational paste capsules."
license: MIT
---

# Skill Curator & Non-Author Verifier (`+0 B` L1)

Opt-in stdlib Wave MSK (`#1366`) helper: `addons/skill-curator/scripts/muse_skill_curator_and_verifier.py` (`Apache-2.0`; plugin router `MIT`). Tests: `tests/scripts/test_muse_skill_curator_and_verifier.py`.

Provenance/referral firewall, `skills.sh` YAML quoting, safety scanner (`${CLAUDE_PLUGIN_ROOT}` stripping), 4-level coexistence, non-author verifier (`author_id != verifier_id`), `14d`/`30d` archive-never-delete audits (`deleted_count == 0`), `2200`/`1375` budgets, `80-150`-line redacted capsules.
