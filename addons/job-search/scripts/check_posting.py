#!/usr/bin/env python3
"""Offline posting stop check. Reads local text only. No network."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Prohibition verb near an AI term. Bare "AI-powered" marketing does not match.
_AI_PROHIBITIONS = (
    re.compile(r"\bdo not use\s+ai\b", re.I),
    re.compile(r"\bdon'?t use\s+ai\b", re.I),
    re.compile(r"\bmust be your own words\b", re.I),
    re.compile(r"\bai[-\s]?generated answers will be rejected\b", re.I),
    re.compile(r"\banswers must be (?:the applicant's|your) own\b", re.I),
    re.compile(r"\bno ai[-\s](?:generated|assisted)\b", re.I),
    re.compile(r"\b(?:without|forbids?|prohibit(?:s|ed)?|ban(?:s|ned)?)\b(?:\W+\w+){0,6}\W+\bai\b", re.I),
    re.compile(r"\bai\b(?:\W+\w+){0,4}\W+\b(?:prohibited|forbidden|not allowed|will be rejected)\b", re.I),
)

_RECORDING = (
    re.compile(r"\bvideo(?:\s+\w+){0,3}\s+(?:answer|response|interview|question|required)\b", re.I),
    re.compile(r"\b(?:record|submit|upload)\b(?:\s+\w+){0,4}\s+(?:a\s+|an\s+|your\s+)?(?:video|voice)\b", re.I),
    re.compile(r"\bvoice(?:\s+\w+){0,2}\s+(?:answer|response|recording|note|required)\b", re.I),
    re.compile(r"\brecorded[-\s]?answer\b", re.I),
    re.compile(r"\bone-way\s+(?:video|interview)\b", re.I),
    re.compile(r"\brecording[-\s]?only\b", re.I),
)

EXIT = {"ok": 0, "needs-owner-words": 2, "needs-owner-recording": 3}

def extra_phrases(path: Path | None) -> tuple[str, ...]:
    if path is None or not path.is_file():
        return ()
    lines = (line.split("#", 1)[0].strip() for line in path.read_text(encoding="utf-8").splitlines())
    return tuple(line for line in lines if line)

def classify(text: str, phrases: tuple[str, ...] = ()) -> dict:
    hits: list[dict[str, str]] = []
    for pattern in _AI_PROHIBITIONS:
        match = pattern.search(text)
        if match:
            hits.append({"kind": "words", "phrase": match.group(0)})
            break
    folded = text.casefold()
    for phrase in phrases:
        if phrase.casefold() in folded:
            hits.append({"kind": "words", "phrase": phrase})
            break
    for pattern in _RECORDING:
        match = pattern.search(text)
        if match:
            hits.append({"kind": "recording", "phrase": match.group(0)})
            break
    kinds = {hit["kind"] for hit in hits}
    if "recording" in kinds:
        status = "needs-owner-recording"
    elif "words" in kinds:
        status = "needs-owner-words"
    else:
        status = "ok"
    return {"status": status, "hits": hits}

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline posting stop check")
    parser.add_argument("posting", nargs="?", type=Path, help="Posting text file")
    parser.add_argument("--text", help="Posting text on the command line")
    parser.add_argument("--phrases", type=Path, help="Extra AI-prohibition phrases, one per line")
    args = parser.parse_args(argv)
    if args.text is not None:
        text = args.text
    elif args.posting is not None:
        text = args.posting.read_text(encoding="utf-8")
    else:
        text = sys.stdin.read()
    result = classify(text, extra_phrases(args.phrases))
    json.dump(result, sys.stdout)
    sys.stdout.write("\n")
    return EXIT[result["status"]]

if __name__ == "__main__":
    raise SystemExit(main())
