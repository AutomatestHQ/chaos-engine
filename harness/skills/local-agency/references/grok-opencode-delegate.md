# Grok / OpenCode delegate contract (REQ-6 & REQ-12)

Loaded on demand by the Grok CLI orchestrator. Do **not** write `~/.grok/config.toml` to load this rule; pass it at session start instead.

## Role split

|Actor|Responsibility|
|-|-|
|Grok CLI (orchestrator)|Plans the task, writes the bounded brief, invokes `skills/local-agency/scripts/delegate.py`, owns **all** diff review and `git apply`/commit.|
|OpenCode agent (delegate runner)|Executes the brief inside an isolated git worktree using ephemeral config, runs acceptance tests, produces `report.json` + `diff.patch`.|

## How to load on Grok CLI

Pass the delegate rule at session start **without** touching durable config:

```bash
grok --rules skills/local-agency/references/grok-opencode-delegate.md
# or, when installed via tool.py maintain:
grok --rules .chaos-engine/skills/local-agency/references/grok-opencode-delegate.md
```

Do **not** write `~/.grok/config.toml`, do **not** add custom model or subagent blocks to it.

## Brief rules (what the orchestrator writes)

- **`allowed_files`**: repo-relative paths only; never absolute paths or glob wildcards.
- **Exact intended behaviour**: one paragraph describing the expected end state of each file.
- **`"do not edit tests"`**: explicit line forbidding any test-file changes unless the brief says otherwise.
- **Single standalone acceptance command**: a shell command that runs outside OpenCode's 120 s bash timeout (e.g. `python3 -m pytest path/to/test.py -x --timeout=30`).

## Exit code table

|Code|Name|Meaning|
|-|-|-|
|`0`|`PASS`|All acceptance tests passed, diff reviewed and applied.|
|`10`|`RUNTIME_DOWN`|Loopback OpenCode runtime not reachable.|
|`11`|`TEST_FAIL`|Acceptance tests failed.|
|`12`|`NO_CHANGE`|Agent returned 0 but changed zero files.|
|`13`|`SCOPE_VIOLATION`|Agent wrote files outside `allowed_files`.|
|`14`|`AGENT_TIMEOUT`|Agent exceeded `agent_timeout` wall-clock limit.|
|`15`|`QUOTA_OR_AUTH`|Cloud spend cap, quota-daily, or auth failure.|

## Review & retry rules

On **`0 PASS`**:
1. Read `diff.patch` from the report directory.
2. Call `apply_reviewed_diff(report_dir)` then `record_review_receipt(report_dir, approved=True, reviewer="grok")`.

On **`11 TEST_FAIL`**:
- One sharper retry only; quote the failing assertions in the new brief.

On **`10 RUNTIME_DOWN`**:
- **Never** retry local. Escalate straight to cloud (`-m <provider/model>`) or orchestrator takeover.

On **`spend-cap` / `quota-daily` / `auth`** (exit 15):
- **0 retries**. Escalate to orchestrator takeover immediately.

## Credential & config hygiene

- Loopback key name: `"local"` or `"local-dummy"`.
- Cloud keys live in environment variables only — never in durable files.
- Durable `~/.grok/config.toml` and `~/.config/opencode` are **never** written, mutated, or probed by installer or runtime.
- Sibling optional headless Gemini CLI rule: pin model with `--model <name>` and set `GEMINI_CLI_TRUST_WORKSPACE=1`. Never use `"auto"` or `"default"`.

## Ephemeral config

Use `OPENCODE_CONFIG` or `OPENCODE_CONFIG_CONTENT` env vars to inject a temporary OpenCode config containing only the READY local loopback provider. The config is scoped to the delegate subprocess and discarded after exit.
