# Cross-Agent Skill Sync & Privacy Firewall

Synchronize skills and L2 cards cleanly between ChaosEngine and external agent skill directories using `tool.py skill-sync`.

## Commands

```bash
# Inspect and dry-run import with subtract-before-add deduplication
chaos-engine tool skill-sync --import-from /path/to/ext-skills --verify-privacy --dry-run

# Export verified ChaosEngine cards/skills to a companion skill pack behind the privacy gate
chaos-engine tool skill-sync --export-to /path/to/pack --verify-privacy
```

## Subtract-Before-Add & Exit-2 Privacy Firewall

`skill-sync` exits `2` and refuses transfer on any hit:
- Machine/workspace paths (`<workspace>/`, `<home>/`, `<Users>/`, `C:\<Users>\`).
- PII, email addresses, secret tokens (`sk-`, `ghp_`, `AKIA`, PEM keys), or `runtime.client_name_scrub` denylist hits.
- Non-slug `SKILL.md` names (must be lowercase `a-z0-9-`, `<= 64` chars, matching parent folder).
- Non-commercial licenses (`non-commercial`, `noncommercial`, `-nc`, `proprietary`, `all rights reserved`).

## Single-Source Scope & Archive Hygiene

- **One repo per scope:** keep generic harness/orchestration/`design-skills` here and domain media/hardware pipelines in their owning repo (no mirror-brain repos).
- **Archives as evidence:** separate private handoffs from public specs, use neutral placeholders (`the owner`, `<brand>`), and mark archived counts/routes historical on import.
