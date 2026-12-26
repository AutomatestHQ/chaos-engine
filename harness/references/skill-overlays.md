# Cross-Repo Skill Overlays

Use `python3 .chaos-engine/runtime/skill_overlay.py` so any ChaosEngine user can discover and load skills from the Automatest family repos. Public repos are listed by default. Private brains load only when an env var or explicit overlay path is set. Paths never hard-code a username. The source-tree wrapper is `python3 scripts/skill_overlay_ctl.py` (repo-only).

## Public registry

| Id | Repo | Skill dirs |
| --- | --- | --- |
| `chaos-engine` | `AutomatestHQ/chaos-engine` | `harness/skills`, `addons` |
| `shaft-skills` | `AutomatestHQ/shaft` | `shaft-skills` |
| `chaos-cut` | `AutomatestHQ/chaos-cut` | repo root, `skills` |
| `chaos-control` | `AutomatestHQ/chaos-control` | `skills` |
| `chaos-terminal` | `AutomatestHQ/chaos-terminal` | `skills` |
| `automatest-docs` | `ShaftHQ/shafthq.github.io` | repo root, `static/.well-known/agent-skills` |

## Private overlays (opt-in)

| Id | Env var | When it loads |
| --- | --- | --- |
| `automatest-brain` | `AUTOMATEST_BRAIN_DIR` | Only when that path exists |
| `omg-brain` | `OMG_BRAIN_DIR` | Only when that path exists |
| `brand-overlay` | `CHAOSCUT_BRAND_OVERLAY`, `CHAOSCUT_BRAND_OVERLAY_PATH`, `CHAOS_ENGINE_SKILL_OVERLAY_PATH`, `SKILL_OVERLAY_PATH` | Only when a listed path exists |

Sibling folders named like a private brain are ignored until the matching env var is set. This matches ChaosCut `brand_overlay_paths.py` and `tests/overlay_support.py`.

## Resolve order

1. Env overlay paths listed above.
2. Standard cache dir: `CHAOS_ENGINE_SKILL_CACHE`, else the ChaosEngine user cache `skill-repos` folder (`user_paths.cache_dir()`; Linux default `$XDG_CACHE_HOME/chaos-engine/skill-repos` or `~/.cache/chaos-engine/skill-repos`). Cache entries use the registry id (`chaos-cut`, `shaft-skills`, …).
3. Public sibling checkout next to the current repo. Private brains skip this step.

## Commands

```bash
python3 .chaos-engine/runtime/skill_overlay.py --list-registry
python3 .chaos-engine/runtime/skill_overlay.py --status --root .
python3 .chaos-engine/runtime/skill_overlay.py --discover --root .
python3 .chaos-engine/runtime/skill_overlay.py --resolve shaft-developer --root .
python3 .chaos-engine/runtime/skill_overlay.py fetch
python3 .chaos-engine/runtime/skill_overlay.py fetch --repo chaos-cut --cache-dir "$CHAOS_ENGINE_SKILL_CACHE"
```

Source checkout (repo-only): `python3 scripts/skill_overlay_ctl.py --list-registry`.

`fetch` clones missing **public** repos into the cache. It does not clone private brains.

Nested overlay traversal still indexes root `SKILL.md`, `skills/*`, `brand/*/skills/*`, and `brand/*/from-chaos-cut/**`. `filter_active_source_repos` rejects archived, disabled, and fork sources. Portable export, `chaos://` URIs, `--verify-links`, and `--audit-tree` stay on the same CLI.
