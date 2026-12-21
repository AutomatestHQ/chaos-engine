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

## Canonical Single-Source Routing & Archive Hygiene

- **One canonical repository per scope (no mirror-brain repos):** keep generic harness, orchestration, security, and portable `design-skills` lessons in `AutomatestHQ/chaos-engine`; route product- or studio-specific domain pipelines (such as media rendering, voice/lexicon models, or hardware fan/VRAM governors) directly to their owning domain repository. Never maintain parallel mirror copies across a secondary "brain" repository.
- **Archives are evidence, not active charters:** keep private operational handoffs (deadlines, trackers, account contacts) separate from public role specs, use neutral placeholders (`the owner`, `<brand>`, `<channel>`) in portable skills, and mark historical counts, titles, and retired routes as historical before importing from archived snapshots.
