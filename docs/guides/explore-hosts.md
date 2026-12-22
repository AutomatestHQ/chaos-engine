# Explore host discovery

Promoted overlay skills stay inside the user-owned overlay (`.chaos-engine-user/`) rather than duplicating files into receipt-owned host paths. On every `SessionStart`, `tool.py entry` lists active promoted skills by exact path and refreshes `.chaos-engine-state/user-overlay-pointer.md` plus the `USER-OVERLAY` route block. Removing or uninstalling the pointer never deletes user overlay notes or drafted skills.

"Native discovery" below records whether the host runtime natively autoloads external overlay paths outside its own skill directory. Every host currently routes deterministically via `tool.py entry` + `tool.py retrieve` + `tool.py explore` (plus Domain Vault `tool.py vault` and Business KB `tool.py kb`).

| Host | Native discovery | Discovery & fallback flow |
| --- | --- | --- |
| claude | no | `tool.py entry` lists promoted skill paths; inspect or load with `tool.py explore` / `tool.py retrieve`. |
| codex | no | `tool.py entry` lists promoted skill paths; fallback: `tool.py explore` / `tool.py kb`. |
| grok | no | `tool.py entry` lists promoted skill paths; fallback: `tool.py explore`. |
| gemini | no | `tool.py entry` lists promoted skill paths (`launch.js` injects hook context); fallback: `tool.py explore`. |
| copilot | no | `tool.py entry` lists promoted skill paths; fallback: `tool.py explore`. |
| opencode | no | `tool.py entry` lists promoted skill paths; fallback: `tool.py explore`. |
| cursor | no | `tool.py entry` lists promoted skill paths; fallback: `tool.py explore`. |
| antigravity | no | `tool.py entry` lists promoted skill paths; fallback: `tool.py explore`. |
| grok-bot | no | `tool.py entry` lists promoted skill paths; fallback: `tool.py explore`. |
| openbot | no | `tool.py entry` lists promoted skill paths; fallback: `tool.py explore`. |

Skill contract: [explore.md](explore.md). Related: [start-developer.md](start-developer.md).
