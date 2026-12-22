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

## Upstream Placement: Nothing Reusable Stays Only With One Agent

Owner rule (2026-12-22): everything reusable is upstream. A lesson, rule, skill, or tool that lives only in an agent's memory, chat history, or a local box folder is not saved.

1. **Audit:** list agent-only memory, local skill copies, and local notes or scripts. Compare each item with the repos that own its scope.
2. **Route by scope:** generic engineering lessons, workflows, gates, and patterns go to the public harness or product repo as a skill, spec, or issue. Owner preferences, brand rules, and personal context go to the owner's private brain repo. Larger design items become issues instead of silent implementations.
3. **Patch gaps only:** if a repo already covers an item, add only the missing rule. Do not duplicate.
4. **Never upstream secrets** (passwords, tokens, card details, one-time codes), even to a private repo. Apply [privacy-safe authoring](../../docs-hygiene/references/privacy-safe-authoring.md) to public repos.
5. **Coverage manifest:** record each item and its upstream home, or why it was excluded (secret, client material, stale, ephemeral), in the private brain repo. Local memory and chat notes are not tracking.
