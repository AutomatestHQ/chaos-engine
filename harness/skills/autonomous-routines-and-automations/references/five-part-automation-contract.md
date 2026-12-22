# Five-Part Automation Contract

1. **`trigger`:** Explicit cron or narrow webhook/CI filter (never unfiltered push/inbox streams).
2. **`instructions`:** Versioned `SKILL.md`, **`no_change_policy`** (quiet no-op), **`missing_source_policy`** (fail loud).
3. **`execution`:** Pin `model`, `max_turns`, `permission_mode = "dontAsk"`.
4. **`state_file`:** Watermark dedup; gate shared memory writes behind review.
5. **`tools`:** Minimal read/CLI allowlist; keep **Irreversible-5** (`send/publish/buy/delete/sign`) human-gated.
