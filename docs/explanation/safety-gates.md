# Safety gates

Source of truth: [ethics card](../../harness/companions/ethics-card.md), [router](../../harness/skills/chaos-engine/SKILL.md#check-and-deliver).

Every host enforces identical non-negotiable guardrails before destructive writes, secret exposure, outbound sends, or unverified "done" claims can occur.

```mermaid
flowchart TD
    accTitle: Hook and hookless entry
    accDescr: Both hooked hosts and hookless CLI hosts pass through the shared guard kernel and pre-done checks.
    Hook[Hook Host: PreToolUse / BeforeTool] --> Kernel[guard.py / hook_daemon.py]
    Plain[Hookless Host: tool.py entry + CLI] --> Kernel
    Kernel --> Secret[Secret & PII Scrub Guard]
    Kernel --> Delete[Protected Delete Guard]
    Kernel --> Budget[50-Read / Budget & Pre-Done Gate]
```

## Active runtime protections

- **Secret & PII protection (`secret_guard.py`):** Blocks accidental credential commits, scrubs API keys/emails during `tool.py intake`, and injects visual DOM blur CSS during `tool.py guide-video` recordings.
- **Delete & force-push guard (`delete_guard.py`, `force_push_approve.py`):** Prevents silent deletion of user data, worktree overlays, or unapproved history rewrites.
- **Prompt / budget hygiene (`always-loaded-budget.json`, `agent_guidance_budget.json`, `check_repo_hygiene.py`):** Keeps always-loaded system context `<= 9,500 B`, enforces UTF-8 explicit encoding across `harness/` and `installer/`, and blocks bare `.read_text()`/`os.kill` regressions in CI.
- **Mechanical pre-done gate (`pre_done_review.py`):** Verifies plan completion, test execution without weakened assertions, and Business KB sync (`vault lint`) before closing product domain changes.

## Next steps

- [Delivery loop](delivery-loop.md)
- [Settings reference](../reference/settings.md)
- [Install & flags](../install.md)
