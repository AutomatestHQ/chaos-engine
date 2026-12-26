---
name: owned-channel-comms
description: Use when writing or triaging posts, replies, or inbox threads on owned channels.
---

# Owned-channel communications

## Voice profiles

- Stored in `.chaos-engine-user/voice-profiles/<name>.json`.
- Each profile has `kind` (`personal` or `org`), pronoun rules, sign-off style,
  banned claims, language/dialect, and `channels` list.
- A draft MUST declare which voice profile it uses.
- Channel/voice mismatch blocks: if the channel is an org channel but the profile
  kind is `personal`, or the channel is not listed in the profile's channels,
  refuse to proceed until corrected.
- Load [voice-card-onboarding](references/voice-card-onboarding.md) for empirical 15–30 sample Voice Card extraction and diff-learning. Multilingual guard: [multilingual-comms-guard.md](references/multilingual-comms-guard.md).

## Post preflight

Run `scripts/preflight.py` on the exact final text before any send or schedule:

1. Owner confirmation hold per [`outbound-send.md`](../../harness/references/work-github-playbook.md#outbound-send).
2. Platform character caps — check against built-in limits.
3. Mixed RTL/LTR script and direction sanity check.
4. UTF-8 mojibake detection (double-encoded or mis-decoded text).
5. Leftover placeholder tokens (`<PLACEHOLDER>`, `{{...}}`, `[TODO]`, `TBD`).
6. Client-name scrub denylist + price check via `runtime.client_name_scrub`.

## Browser-input mechanics note

Web composers may:
- Drop line breaks on paste.
- Scramble RTL/bidi spans.
- Mangle emojis or UTF-8 characters.
- Treat `Enter` in web messengers as newline rather than send, or drop a stale clipboard/tab buffer.

Rules for live rich editors and social posting (complementing static `scripts/preflight.py` and `--schedule` / `#620`):
- **No synthetic keystrokes for RTL/Arabic.** Insert text via explicit UTF-8 input/clipboard APIs — never `xdotool`-style key-event injection.
- **Read back before send, inspect live after send.** Verify first line, last line, newline count, mixed-script order, and signature count in the composer; confirm the live URL/thread shows a single delivered post (and check for duplicate replies right before posting).
- **Identity-switch & exclusion-list hygiene.** Verify active identity (personal profile vs brand page) and audience before posting; immediately switch back to the default identity after acting as a page in a group. Enforce owner-defined exclusion lists on shares/mentions, and scope brand aliases/signatures strictly to brand channels.
- **Edit vs delete-and-repost boundary.** Reversible text edits may happen in place when authorized. Delete-and-repost (e.g., unswappable media defect) is irreversible and always requires fresh explicit owner approval — a past repair lesson is never standing delete permission.
- **Sign-in wall.** Confirm live identity before composing. A public URL can load while Chrome is logged out. On login/2FA/CAPTCHA, stop and hand off.
- **YouTube thumbnail.** After publish, compare public maxresdefault with the source custom thumbnail.

## Scheduling

When scheduling a post, run `scripts/preflight.py --schedule` to validate time-zone consistency:

1. **Native scheduler**: Use the platform's native scheduling UI (LinkedIn, X, Facebook, etc.).
2. **Check UI zone**: Confirm the scheduler's displayed time zone matches your intended posting zone.
3. **Convert via UTC**: The preflight converts both `local_time`/`local_zone` and `scheduler_entry`/`scheduler_zone` to UTC and verifies they match within 60 seconds.
4. **Read-back**: After scheduling, read back the scheduled UTC time from the platform and record it. The JSON result exposes `scheduled_utc`.
5. **Report owner zone**: Always report the scheduled time in both the scheduler's zone and the owner's local zone. The JSON result echoes `owner_zone` and `owner_local`.

**Preflight flags:**
- `--local-time`: Your intended posting time in ISO format (e.g., `2024-06-15T14:30:00`).
- `--local-zone`: IANA timezone for local_time (e.g., `America/New_York`).
- `--scheduler-zone`: IANA timezone shown by the scheduler UI.
- `--scheduler-entry`: The time entered in the scheduler UI in ISO format.

**Failure modes:**
- `scheduler-zone-missing`: scheduler_zone not provided.
- `timezone-mismatch`: UTC from local vs scheduler differs by >60 seconds.
- `scheduled-in-past`: The scheduled instant is before now.

## Inbox triage

- Load [inbox-triage](references/inbox-triage.md) for inbox classification and response drafting.
- Never auto-send without explicit owner authority — see [`outbound-send.md`](../../harness/references/work-github-playbook.md#outbound-send).

## Privacy

- No owner or client data, secrets, or business names in shipped files.
- All per-owner voice data lives in `.chaos-engine-user/voice-profiles/`.
