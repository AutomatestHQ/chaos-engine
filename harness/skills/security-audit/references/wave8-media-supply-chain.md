# Wave-8 Supply Chain (#1218)
Clean-room; `+0 B` L1; extends [sc12](../../../../scripts/security/ce_sc12_supply_chain_lint.py) via `scan_media_supply_chain` in [verify.py](../verify.py).
- `CE-SC13-SELF-MUTATE`: `yt-dlp -U`/`--update`
- `CE-SC13-COOKIE-DB`: `--cookies-from-browser`
- `CE-SC13-CONSENT-CLICK`: `shadowRoot...click()`
- `CE-SC13-TELEMETRY`: `npx hyperframes events`
- `CE-SC13-NAMED-PIPE`: `mod-script-pipe`
- `CE-SC13-LICENSE-NOASSERTION`: missing root `LICENSE`/`NOASSERTION`
- `CE-SC13-UNATTRIBUTED-FONT`: `.ttf`/`.otf` absent from `PROVENANCE`/`THIRD_PARTY_NOTICES`
- `CE-SC13-BUNDLED-MP3`: `.mp3` under `MIT` without clean notice
