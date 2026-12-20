#!/usr/bin/env python3
"""Compare a design brief to an artifact dump. NFC only. Stdlib only."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

_HB_RE = re.compile(r"^HB[A-Za-z0-9_-]+$")
_DOWN = frozenset({"p2", "p3", "minor", "nit", "low", "info", "waived", "accepted"})
def enforce_hard_ban_non_downgrade(findings: list[dict], active_hard_bans: set[str] | None = None) -> dict:
 act = {str(h).strip().casefold() for h in (active_hard_bans or set()) if str(h).strip()}
 out, blk, opn = [], [], []
 for raw in findings:
  r = dict(raw); h = str(r.get("hard_ban_id") or "").strip()
  refuted = str(r.get("status") or "open").strip().casefold() == "refuted" and bool(str(r.get("evidence") or "").strip())
  if h and (_HB_RE.match(h) or h.casefold() in act) and not refuted:
   if str(r.get("severity") or "").strip().casefold() in _DOWN or r.get("waived"):
    blk.append(h); r.update(severity="P0", waived=False, non_downgradable=True)
   opn.append(h)
  out.append(r)
 return {"findings": out, "blocked_downgrades": blk, "open_hard_bans": opn, "ok": not blk and not opn}
def format_delta_rereview_context(changed_files_or_frames: list[str], fixed_issue_ids: list[str]) -> dict:
 return {"changed_files_or_frames": list(changed_files_or_frames), "fixed_issue_ids": list(fixed_issue_ids), "rule": "inspect changed regions hardest; do not re-report verified-fixed items"}


def payload_hash(texts: list[str], colours: list[str]) -> str:
    raw = json.dumps(
        {"required_hex": colours, "required_texts": texts},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(raw).hexdigest()


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _norm_hex(value: str) -> str:
    text = value.strip().lower()
    if not text.startswith("#"):
        text = "#" + text
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("brief")
    parser.add_argument("artifact")
    parser.add_argument("--owner-approved", action="store_true")
    args = parser.parse_args(argv)
    brief = json.loads(Path(args.brief).read_text(encoding="utf-8"))
    artifact = json.loads(Path(args.artifact).read_text(encoding="utf-8"))
    texts = [str(item) for item in brief.get("required_texts", [])]
    colours = [_norm_hex(str(item)) for item in brief.get("required_hex", brief.get("required_colours", []))]
    boxes = [_nfc(str(item)) for item in artifact.get("boxes", [])]
    problems: list[str] = []
    warnings: list[str] = []
    for required in texts:
        if _nfc(required) not in boxes:
            problems.append(f"missing required text: {required}")
    fills = artifact.get("fills", [])
    for colour in colours:
        used = [fill for fill in fills if _norm_hex(str(fill.get("hex", ""))) == colour]
        if not used:
            problems.append(f"required hex unused: {colour}")
            continue
        if all(float(fill.get("height", 0)) < 8 for fill in used):
            warnings.append(f"warning: {colour} is only a decorative strip under 8px")
    current = payload_hash(texts, colours)
    approved = str(brief.get("approved_sha256") or "")
    round_no = int(brief.get("round") or 1)
    if round_no > 1 and approved and approved != current and not args.owner_approved:
        problems.append(f"brief changed after round 1 approved_sha256={approved} current_sha256={current}")
    extra: dict = {}
    raw_hbs = brief.get("hard_bans")
    if raw_hbs or "findings" in artifact:
        hb_ids = set(raw_hbs.keys() if isinstance(raw_hbs, dict) else (raw_hbs or []))
        hb_check = enforce_hard_ban_non_downgrade(list(artifact.get("findings") or []), hb_ids)
        extra["hard_ban_gate"] = {"blocked_downgrades": hb_check["blocked_downgrades"], "open_hard_bans": hb_check["open_hard_bans"]}
        for h in hb_check["blocked_downgrades"]:
            problems.append(f"hard-ban {h} cannot be downgraded or waived")
        for h in hb_check["open_hard_bans"]:
            if h not in hb_check["blocked_downgrades"]:
                problems.append(f"open hard-ban violation: {h}")
    if "changed_files_or_frames" in brief or "fixed_issue_ids" in brief:
        extra["delta_rereview"] = format_delta_rereview_context(
            list(brief.get("changed_files_or_frames") or []), list(brief.get("fixed_issue_ids") or [])
        )
    status = "fail" if problems else "pass"
    print(json.dumps({
        "approved_sha256": approved,
        "current_sha256": current,
        "problems": problems,
        "status": status,
        "warnings": warnings,
        **extra,
    }, ensure_ascii=False, sort_keys=True))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
