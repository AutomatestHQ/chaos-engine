# Opt in or out

Every behavioral module in ChaosEngine is governed by a clear boolean switch:

- **Default-on features (5 pillars, secret guard, delete guard, sticky plan):** require an explicit **opt-out** flag (`--without-*` or `[components] ... = false`) to disable.
- **Default-off features (orchestrated subagent teams, paid remote APIs/TTS, MCP leasing):** require an explicit **opt-in** flag (`--orchestrated`, `--paid-tts`, `--with-mcp`) or env var to enable.

```mermaid
flowchart LR
    accTitle: Opt-in and opt-out
    accDescr: Default-on switches turn off with a flag. Default-off switches turn on with a flag.
    On[Default On: single mode, 5 pillars, guards] -->|disable| OffFlag[--without-* / stop phrase]
    Off[Default Off: orchestrated teams, paid TTS] -->|enable| OnFlag[--orchestrated / --paid-tts]
```

## Runtime phrase switches

Even mid-conversation without restarting your session or editing config files:

| Spoken / typed phrase | Effect | Re-enable |
| --- | --- | --- |
| `stop caveman` | Drops ultra-compressed style compression for the session | `caveman: ultra` |
| `stop ponytail` | Drops anti-sycophancy directness framing | `ponytail: ultra` |
| `normal mode` | Restores standard conversational tone (disables both companions) | Re-invoke pillared profile |
| `solo` / `single` | Keeps all edits in one branch without subagent fan-out | `--orchestrated` |

See every recognized phrase and keyword in the [keywords glossary](../reference/keywords.md) and installer flags in [install.md](../install.md).

## Next steps

- [Configure ChaosEngine](configure.md)
- [Safety gates](../explanation/safety-gates.md)
- [Keywords glossary](../reference/keywords.md)
