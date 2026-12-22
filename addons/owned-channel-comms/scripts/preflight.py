"""Post preflight for owned-channel communications.

Checks platform caps, voice-profile mismatches, placeholders, client-name
scrub denylist, prices, UTF-8 mojibake, and mixed RTL/LTR direction.

Also provides a schedule preflight (--schedule) that validates time-zone
consistency between local_time/local_zone and scheduler_zone/scheduler_entry.

Stdlib only — zero network or subprocess send paths.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

PLATFORM_CAPS: dict[str, int] = {
    "linkedin": 3000,
    "x": 280,
    "facebook": 63206,
    "instagram": 2200,
    "youtube_description": 5000,
    "newsletter": 0,  # no hard cap — depends on provider
}

def detect_mojibake(text: str) -> list[str]:
    """Detect double-encoded or mis-decoded UTF-8 in *text*.

    Catches U+FFFD replacement characters and sequences that look like UTF-8
    bytes decoded as Latin-1 / cp1252 (e.g. ``cafÃ©`` instead of ``cafe``).
    """
    findings: list[str] = []

    # 1. Replacement character is always a red flag.
    if "\ufffd" in text:
        findings.append("utf8-mojibake: U+FFFD replacement character found")

    # 2. Typical mojibake sequences: common UTF-8 multibyte chars decoded as
    #    Latin-1 produce recognizable patterns like Ã, Â, Ø, Ù, â€™,
    #    f0a5 (emoji start bytes), etc.
    #    We try re-decoding the text as latin-1 back to bytes and see if those
    #    bytes form valid UTF-8.  If so, the original was likely double-encoded.
    #    Only trigger when text contains non-ASCII chars — pure ASCII will
    #    always round-trip through latin-1→UTF-8 harmlessly.
    has_non_ascii = any(ord(ch) > 127 for ch in text)
    if has_non_ascii:
        try:
            raw = text.encode("latin-1")
            raw.decode("utf-8")
            findings.append("utf8-mojibake: text appears to be UTF-8 decoded as latin-1 (re-encodable)")
        except (UnicodeDecodeError, UnicodeEncodeError):
            pass

    return findings

def _has_rtl(text: str) -> bool:
    """Return True if *text* contains any RTL characters."""
    rtl_ranges = [
        (0x0590, 0x08FF),  # Hebrew + Arabic + general Arabic block
        (0xFB50, 0xFDFD),  # Arabic presentation forms
        (0xFE70, 0xFEFF),  # Arabic presentation forms-b
    ]
    for ch in text:
        cp = ord(ch)
        for lo, hi in rtl_ranges:
            if lo <= cp <= hi:
                return True
    return False

def _has_ltr(text: str) -> bool:
    """Return True if *text* contains any LTR (non-whitespace C1) characters."""
    has_ltr = False
    for ch in text:
        if ch.isspace():
            continue
        cp = ord(ch)
        # Basic Latin, Latin-1 Supplement, etc. are LTR.
        if cp < 0x0600:
            has_ltr = True
    return has_ltr

def detect_mixed_rtl_ltr(text: str) -> list[str]:
    """Return findings when text mixes RTL and LTR scripts."""
    if _has_rtl(text) and _has_ltr(text):
        return ["rtl-ltr-direction: mixed RTL and LTR scripts detected"]
    return []

def detect_bilingual_punctuation_bugs(text: str) -> list[str]:
    """Flag Arabic questions ending with ASCII '?' instead of Arabic '؟'."""
    findings: list[str] = []
    for idx, line in enumerate(text.splitlines(), 1):
        if re.search(r"[\u0600-\u06FF][^\n.!؟]*\?", line):
            findings.append(
                f"arabic-ascii-question-mark: line {idx} ends an Arabic question with ASCII '?' instead of '؟'"
            )
    return findings

def validate_voice_profile(
    profile: dict,
    *,
    channel: str,
    draft_text: str = "",
) -> list[str]:
    """Validate *profile* against *channel* and *draft_text*.

    Returns a list of finding strings (empty == valid).
    """
    findings: list[str] = []

    kind = profile.get("kind", "")
    if kind not in ("personal", "org"):
        findings.append(f"voice-profile-invalid-kind: expected 'personal' or 'org', got {kind!r}")

    channels = profile.get("channels", [])
    is_org_channel = channel.startswith("org:") or any(
        ch.startswith("org:") for ch in channels
    )

    # personal profile on org channel → mismatch
    if kind == "personal" and is_org_channel:
        findings.append("voice-profile-mismatch: personal profile used on org channel")

    # channel not in declared channels → mismatch
    bare = channel.removeprefix("org:")
    if bare not in channels and channel not in channels:
        findings.append("voice-profile-mismatch: channel not listed in profile channels")

    # Pronoun mismatch check
    pronouns = profile.get("pronouns", "")
    if pronouns == "i" and draft_text:
        # Personal 'I' should not appear with plural org indicators
        has_we = bool(re.search(r"\bwe\b|\bour\b|\bours\b", draft_text, re.IGNORECASE))
        has_i = bool(re.search(r"\bi\b|\bmy\b|\bi'm\b|\bi've\b", draft_text, re.IGNORECASE))
        if has_we and has_i:
            findings.append("voice-profile-pronoun-mismatch: mixed 'I' and 'we' in draft")

    # Banned claims & Voice Card banned_words hard check (#710)
    banned = profile.get("banned_claims", [])
    for claim in banned:
        if claim.lower() in (draft_text or "").lower():
            findings.append(f"voice-profile-banned-claim: '{claim}' found in draft")
    for word in profile.get("banned_words", []):
        phrase = str(word).strip()
        if phrase and re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", draft_text or "", re.IGNORECASE):
            findings.append(f"voice-profile-banned-word: '{phrase}' found in draft")

    first_line = next((ln.strip() for ln in (draft_text or "").splitlines() if ln.strip()), "")
    if first_line:
        for opener in profile.get("banned_openers", []):
            phrase = str(opener).strip()
            if phrase and first_line.casefold().startswith(phrase.casefold()):
                findings.append(f"voice-profile-banned-opener: opening line starts with banned opener '{phrase}'")

    return findings


def normalize_message_fingerprint(text: str) -> str:
    import hashlib
    cleaned = re.sub(r"[\u200b-\u200f\ufeff]", "", text or "")
    return hashlib.sha256(" ".join(cleaned.split()).casefold().encode("utf-8")).hexdigest()


def detect_double_send(
    text: str,
    *,
    channel: str,
    thread_id: str | None = None,
    recent_sends: Iterable[dict] = (),
    window_seconds: int = 86400,
    allow_followup_in_thread: bool = False,
    now_utc: datetime | None = None,
) -> list[str]:
    fp = normalize_message_fingerprint(text)
    ref_now = now_utc or datetime.now(timezone.utc)
    n_chan = channel.strip().casefold()
    n_thr = (thread_id or "").strip()
    for entry in recent_sends or ():
        if not isinstance(entry, dict):
            continue
        e_chan = str(entry.get("channel", "")).strip().casefold()
        if not e_chan or e_chan != n_chan:
            continue
        raw_ts = entry.get("sent_at")
        if isinstance(raw_ts, str) and raw_ts.strip():
            try:
                dt = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
                dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
                if abs((ref_now - dt).total_seconds()) > window_seconds:
                    continue
            except ValueError:
                pass
        e_thr = str(entry.get("thread_id", "")).strip()
        e_fp = str(entry.get("fingerprint", "")).strip() or normalize_message_fingerprint(str(entry.get("text", "")))
        if n_thr and e_thr == n_thr and not allow_followup_in_thread:
            return [f"double-send-thread: thread '{n_thr}' already has a recent outbound reply"]
        if e_fp == fp and (not n_thr or not e_thr or e_thr == n_thr):
            return ["double-send-duplicate: identical normalized message already sent inside guard window"]
    return []


def preflight_post(
    text: str,
    *,
    platform: str,
    voice_profile: dict,
    channel: str,
    denylist: Iterable[str] = (),
    allow_prices: bool = False,
    project_root: Path | None = None,
    thread_id: str | None = None,
    recent_sends: Iterable[dict] = (),
    double_send_window_seconds: int = 86400,
    allow_followup_in_thread: bool = False,
) -> dict:
    """Run the full preflight on *text* for the given platform/profile/channel.

    Returns ``{"status": "PASS"|"FAIL", "findings": [...], "hold": "awaiting-owner"}``.
    """
    findings: list[dict] = []

    # 1. Voice profile mismatch + banned_words hard block
    vp_findings = validate_voice_profile(voice_profile, channel=channel, draft_text=text)
    for f in vp_findings:
        if "voice-profile-banned-word" in f:
            findings.append({"code": "banned-word", "detail": f})
        elif "voice-profile-banned-opener" in f:
            findings.append({"code": "banned-opener", "detail": f})
        elif "voice-profile-mismatch" in f or "voice-profile-invalid-kind" in f:
            findings.append({"code": "voice-profile-mismatch", "detail": f})

    # 2. Platform length cap
    cap = PLATFORM_CAPS.get(platform)
    if cap is not None and cap > 0 and len(text) > cap:
        findings.append({"code": "length-cap", "detail": f"platform '{platform}' cap is {cap}, text is {len(text)}"})

    # 3. Placeholder tokens
    placeholder_patterns = [
        r"<PLACEHOLDER>",
        r"\{\{.*?\}\}",
        r"\[TODO\]",
        r"\bTBD\b",
    ]
    for pat in placeholder_patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            findings.append({"code": "placeholder-leftover", "detail": f"found '{m.group()}' at pos {m.start()}"})

    # 4. Client-name scrub denylist
    for token in denylist:
        if token.casefold() in text.casefold():
            findings.append({"code": "denylist-hit", "detail": f"denied marker '{token}' found"})

    # 5. Price check
    price_pattern = r"\$[\d,]+(?:\.\d{2})?\b"
    has_prices = bool(re.search(price_pattern, text))
    profile_allow = voice_profile.get("allow_prices", False)
    if has_prices and not allow_prices and not profile_allow:
        findings.append({"code": "disallowed-price", "detail": "prices found but not allowed"})

    # 6. Mojibake check
    mojibake_findings = detect_mojibake(text)
    for f in mojibake_findings:
        if "utf8-mojibake" in f:
            findings.append({"code": "utf8-mojibake", "detail": f})

    # 7. Mixed RTL/LTR direction sanity & bilingual punctuation
    for f in detect_bilingual_punctuation_bugs(text):
        findings.append({"code": "arabic-ascii-question-mark", "detail": f})

    if not voice_profile.get("allow_bilingual_tech_tokens", False):
        dir_findings = detect_mixed_rtl_ltr(text)
        for f in dir_findings:
            if "rtl-ltr-direction" in f:
                findings.append({"code": "rtl-ltr-direction", "detail": f})

    for f in detect_double_send(text, channel=channel, thread_id=thread_id, recent_sends=recent_sends, window_seconds=double_send_window_seconds, allow_followup_in_thread=allow_followup_in_thread):
        findings.append({"code": "double-send", "detail": f})

    status = "PASS" if not findings else "FAIL"
    return {"status": status, "findings": findings, "hold": "awaiting-owner"}

def validate_schedule(
    *,
    local_time: str,
    local_zone: str,
    scheduler_zone: str | None,
    scheduler_entry: str,
) -> dict:
    """Validate scheduled-post time-zone consistency.

    Checks that:
    1. scheduler_zone is provided (IANA timezone).
    2. The UTC instant from local_time/local_zone matches the UTC instant
       from scheduler_entry/scheduler_zone within 60 seconds.
    3. The scheduled instant is not in the past.

    Returns status, findings, ``scheduled_utc``, and the owner-zone echo
    (``owner_zone``, ``owner_local``) once both instants parse.
    """
    findings: list[dict] = []
    scheduled_utc: str | None = None

    def _pack(
        status: str,
        *,
        owner_zone: str | None = None,
        owner_local: str | None = None,
    ) -> dict:
        return {
            "status": status,
            "findings": findings,
            "scheduled_utc": scheduled_utc,
            "owner_zone": owner_zone,
            "owner_local": owner_local,
        }

    # 1. scheduler_zone must be present
    if not scheduler_zone or not scheduler_zone.strip():
        findings.append({
            "code": "scheduler-zone-missing",
            "detail": "scheduler_zone is required for schedule preflight",
        })
        return _pack("FAIL")

    # 2. Parse local_time in local_zone
    try:
        local_dt = datetime.fromisoformat(local_time)
        local_tz = ZoneInfo(local_zone)
        local_aware = local_dt.replace(tzinfo=local_tz)
        local_utc = local_aware.astimezone(timezone.utc)
    except (ValueError, ZoneInfoNotFoundError) as e:
        findings.append({
            "code": "local-time-invalid",
            "detail": f"Cannot parse local_time '{local_time}' in zone '{local_zone}': {e}",
        })
        return _pack("FAIL")

    # 3. Parse scheduler_entry in scheduler_zone
    try:
        sched_dt = datetime.fromisoformat(scheduler_entry)
        sched_tz = ZoneInfo(scheduler_zone)
        sched_aware = sched_dt.replace(tzinfo=sched_tz)
        sched_utc = sched_aware.astimezone(timezone.utc)
        scheduled_utc = sched_utc.isoformat()
    except (ValueError, ZoneInfoNotFoundError) as e:
        findings.append({
            "code": "scheduler-entry-invalid",
            "detail": f"Cannot parse scheduler_entry '{scheduler_entry}' in zone '{scheduler_zone}': {e}",
        })
        return _pack("FAIL")

    # 4. Check UTC mismatch (must be within 60 seconds)
    delta_seconds = abs((local_utc - sched_utc).total_seconds())
    if delta_seconds > 60:
        findings.append({
            "code": "timezone-mismatch",
            "detail": f"UTC from local ({local_utc.isoformat()}) differs from scheduler UTC ({sched_utc.isoformat()}) by {delta_seconds:.0f}s (>60s)",
        })

    # 5. Check if scheduled instant is in the past
    now_utc = datetime.now(timezone.utc)
    if sched_utc < now_utc:
        findings.append({
            "code": "scheduled-in-past",
            "detail": f"Scheduled instant {sched_utc.isoformat()} is in the past (now: {now_utc.isoformat()})",
        })

    status = "PASS" if not findings else "FAIL"
    owner_local = sched_utc.astimezone(local_tz).isoformat()
    return _pack(status, owner_zone=local_zone, owner_local=owner_local)

def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(description="Post preflight for owned-channel comms")
    parser.add_argument("--text-file", type=Path, help="File containing the draft text")
    parser.add_argument("--platform", required=True, help="Platform name (e.g. x, linkedin)")
    parser.add_argument("--channel", required=True, help="Channel identifier")
    parser.add_argument("--profile-json", type=Path, help="Voice profile JSON file")
    parser.add_argument("--thread-id", type=str, default=None)
    parser.add_argument("--recent-sends-json", type=Path, default=None)
    parser.add_argument("--json", action="store_true", help="Output JSON")

    # Schedule preflight flags
    parser.add_argument("--schedule", action="store_true", help="Run schedule time-zone preflight")
    parser.add_argument("--local-time", type=str, help="Local time in ISO format (e.g. 2024-06-15T14:30:00)")
    parser.add_argument("--local-zone", type=str, help="IANA timezone for local_time (e.g. America/New_York)")
    parser.add_argument("--scheduler-zone", type=str, help="IANA timezone for scheduler_entry")
    parser.add_argument("--scheduler-entry", type=str, help="Scheduler entry time in ISO format")

    args = parser.parse_args(argv)

    # If --schedule flag is set, run schedule preflight
    if args.schedule:
        result = validate_schedule(
            local_time=args.local_time or "",
            local_zone=args.local_zone or "",
            scheduler_zone=args.scheduler_zone,
            scheduler_entry=args.scheduler_entry or "",
        )

        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(f"Status: {result['status']}")
            for f in result["findings"]:
                print(f"  [{f['code']}] {f['detail']}")
            if result.get("scheduled_utc"):
                print(f"Scheduled UTC: {result['scheduled_utc']}")
            if result.get("owner_zone"):
                print(f"Owner zone: {result['owner_zone']}")
            if result.get("owner_local"):
                print(f"Owner local: {result['owner_local']}")

        return 1 if result["status"] == "FAIL" else 0

    # Otherwise run standard post preflight
    text = ""
    if args.text_file:
        if args.text_file == Path("-"):
            text = sys.stdin.read()
        else:
            text = args.text_file.read_text(encoding="utf-8")
    else:
        text = sys.stdin.read()

    profile: dict = {}
    if args.profile_json:
        profile = json.loads(args.profile_json.read_text(encoding="utf-8"))

    if args.recent_sends_json:
        recent_sends = json.loads(args.recent_sends_json.read_text(encoding="utf-8"))
        if not isinstance(recent_sends, list):
            print("recent-sends-json must be a JSON list", file=sys.stderr)
            return 2
    else:
        recent_sends = ()
    result = preflight_post(text, platform=args.platform, voice_profile=profile, channel=args.channel, thread_id=args.thread_id, recent_sends=recent_sends)

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"Status: {result['status']}")
        for f in result["findings"]:
            print(f"  [{f['code']}] {f['detail']}")
        print(f"Hold: {result['hold']}")

    return 1 if result["status"] == "FAIL" else 0

if __name__ == "__main__":
    raise SystemExit(main())
