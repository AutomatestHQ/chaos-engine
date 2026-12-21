#!/usr/bin/env python3
"""Local watch pack for one video, plus a citation lint.

A pack is a contact sheet (one row per sampled tile, with that tile's
timestamp), a transcript file (empty is allowed), and an ARTIFACTS.md map.
Claims about what is on screen or what was said must cite a timestamp that
is one of those tiles or transcript cues.

Extracting frames with ffmpeg or a speech binary is not done here. When
those binaries are absent the extractor reports ``env-unavailable`` and
returns. Injected frames and cues still build a pack. This module does not
download URLs and does not call out to whisper, yt-dlp, ElevenLabs, or
Deepgram.

A review report that inlines 30 or more full-resolution frames fails.
The sheet is the viewable evidence; pasting every frame is not.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

EXTRACT_BINARIES = ("ffmpeg", "ffprobe", "whisper")
# A review that pastes this many full-resolution frames fails.
FULL_FRAME_LIMIT = 30
SHEET_NAME = "contact-sheet.md"
TRANSCRIPT_NAME = "transcript.json"
MAP_NAME = "ARTIFACTS.md"
INDEX_NAME = "tiles.json"

_TS = re.compile(
    r"(?<!\d)(?:(\d+):)?(\d+):(\d{2})(?:\.(\d+))?(?!\d)"
)
_TS_SECONDS = re.compile(r"(?<!\d)(\d+(?:\.\d+)?)s\b", re.IGNORECASE)
_CLAIM = re.compile(
    r"(?i)\b("
    r"title|on[- ]screen|shows|shown|reads|said|says|saying|"
    r"spoken|caption|visible|frame|heard|narrat|"
    r"logo|button|icon|headline|banner|background|colou?r|"
    r"subtitle|avatar|thumbnail"
    r")\b"
)
_DATA_URI = re.compile(r"data:image/[a-zA-Z0-9.+-]+;base64,", re.IGNORECASE)
_MD_IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)")
_HTML_IMAGE = re.compile(
    r"<img\b[^>]*\bsrc=[\"']([^\"']+)[\"']", re.IGNORECASE
)

def parse_timestamp(value: Any) -> int | None:
    """Return milliseconds. Accepts seconds, ``0:04``, ``1:02:03``, or ``4s``."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(round(float(value) * 1000))
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("ms"):
        try:
            return int(round(float(text[:-2])))
        except ValueError:
            return None
    seconds_only = _TS_SECONDS.fullmatch(text)
    if seconds_only:
        return int(round(float(seconds_only.group(1)) * 1000))
    clock = _TS.fullmatch(text)
    if clock:
        hours = int(clock.group(1) or 0)
        minutes = int(clock.group(2))
        secs = int(clock.group(3))
        frac = clock.group(4)
        millis = 0
        if frac:
            millis = int(round(float(f"0.{frac}") * 1000))
        return ((hours * 60 + minutes) * 60 + secs) * 1000 + millis
    try:
        return int(round(float(text) * 1000))
    except ValueError:
        return None

def format_timestamp(millis: int) -> str:
    """Clock form used in sheets and citations (``0:04``, ``1:02:03``)."""
    if millis < 0:
        millis = 0
    total_s, ms = divmod(millis, 1000)
    hours, rem = divmod(total_s, 3600)
    minutes, seconds = divmod(rem, 60)
    if ms:
        frac = f"{ms:03d}".rstrip("0")
        body = f"{seconds:02d}.{frac}"
    else:
        body = f"{seconds:02d}"
    if hours:
        return f"{hours}:{minutes:02d}:{body}"
    return f"{minutes}:{body}"

def missing_extract_binaries() -> list[str]:
    return [name for name in EXTRACT_BINARIES if shutil.which(name) is None]

def timestamps_in_text(text: str) -> list[int]:
    found: list[int] = []
    for match in _TS.finditer(text or ""):
        parsed = parse_timestamp(match.group(0))
        if parsed is not None:
            found.append(parsed)
    for match in _TS_SECONDS.finditer(text or ""):
        parsed = parse_timestamp(match.group(0))
        if parsed is not None:
            found.append(parsed)
    return found

def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text or "")
    return [part.strip() for part in parts if part.strip()]

def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))

def _cue_millis(item: dict[str, Any]) -> int | None:
    for key in ("t", "time", "at", "start", "s"):
        if key in item:
            return parse_timestamp(item.get(key))
    return None

def _frame_millis(item: dict[str, Any]) -> int | None:
    for key in ("t", "time", "at", "start", "s"):
        if key in item:
            return parse_timestamp(item.get(key))
    return None

def load_pack_times(pack: Path) -> set[int]:
    """Tile times plus transcript cue times. An empty transcript adds none."""
    times: set[int] = set()
    index_path = pack / INDEX_NAME
    if index_path.is_file():
        payload = _load_json(index_path)
        for item in payload.get("tiles") or []:
            if isinstance(item, dict) and "ms" in item:
                times.add(int(item["ms"]))
    transcript_path = pack / TRANSCRIPT_NAME
    if transcript_path.is_file():
        payload = _load_json(transcript_path)
        cues = payload.get("cues") if isinstance(payload, dict) else payload
        if isinstance(cues, list):
            for item in cues:
                if isinstance(item, dict):
                    parsed = _cue_millis(item)
                    if parsed is not None:
                        times.add(parsed)
    return times

def cite(pack: Path, text: str) -> list[str]:
    """Fail claims whose timestamps are not a tile or a transcript cue.

    A claim is a sentence about what is on screen or what was said. Each
    timestamp it cites must be in the pack. A claim with no timestamp fails.
    """
    allowed = load_pack_times(pack)
    problems: list[str] = []
    for sentence in _sentences(text):
        if not _CLAIM.search(sentence):
            continue
        cited = timestamps_in_text(sentence)
        if not cited:
            problems.append(f"uncited-claim: {sentence}")
            continue
        for millis in cited:
            if millis not in allowed:
                label = format_timestamp(millis)
                problems.append(f"timestamp-not-in-pack: {label}")
    return problems

def inline_full_frames(text: str) -> int:
    """Count inlined full-resolution frames (data URIs and ``full`` image refs)."""
    count = len(_DATA_URI.findall(text or ""))
    for pattern in (_MD_IMAGE, _HTML_IMAGE):
        for match in pattern.finditer(text or ""):
            target = match.group(1).strip()
            if target.lower().startswith("data:image"):
                continue
            path = target.split("?")[0].replace("\\", "/").lower()
            name = path.rsplit("/", 1)[-1]
            if name.startswith("contact-sheet."):
                continue
            if path.startswith("tiles/") or "/tiles/" in path or "full" in name or name.startswith("frame-full"):
                count += 1
    return count

def lint_report(text: str) -> list[str]:
    """Reject a report that inlines 30 or more full-resolution frames."""
    count = inline_full_frames(text)
    if count >= FULL_FRAME_LIMIT:
        return [f"pasted-frames: {count}"]
    return []

def _read_frames(path: Path) -> list[dict[str, Any]]:
    payload = _load_json(path)
    if isinstance(payload, dict):
        payload = payload.get("frames") or payload.get("tiles") or []
    if not isinstance(payload, list):
        raise ValueError("frames manifest must be a list")
    frames: list[dict[str, Any]] = []
    for item in payload:
        if not isinstance(item, dict):
            raise ValueError("frame entry must be an object")
        millis = _frame_millis(item)
        if millis is None:
            raise ValueError("frame entry needs a timestamp")
        raw_path = item.get("path") or item.get("file") or item.get("src")
        if not raw_path:
            raise ValueError("frame entry needs a path")
        source = Path(str(raw_path))
        if not source.is_absolute():
            source = (path.parent / source).resolve()
        frames.append({"ms": millis, "path": source, "label": format_timestamp(millis)})
    frames.sort(key=lambda item: int(item["ms"]))
    return frames

def _read_cues(path: Path | None) -> list[dict[str, Any]]:
    if path is None:
        return []
    payload = _load_json(path)
    if isinstance(payload, dict):
        payload = payload.get("cues") or payload.get("lines") or []
    if not isinstance(payload, list):
        raise ValueError("cues manifest must be a list")
    cues: list[dict[str, Any]] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        millis = _cue_millis(item)
        if millis is None:
            continue
        if "text" in item or "line" in item:
            text = str(item.get("text") or item.get("line") or "").strip()
        else:
            text = ""
        cues.append({"ms": millis, "t": format_timestamp(millis), "text": text})
    cues.sort(key=lambda item: int(item["ms"]))
    return cues

def _write_sheet(pack: Path, frames: list[dict[str, Any]]) -> None:
    lines = [
        "# Contact sheet",
        "",
        "One row per tile. Open the tile file; do not paste full-resolution frames into a review.",
        "",
        "| tile | timestamp | file |",
        "| --- | --- | --- |",
    ]
    tiles_dir = pack / "tiles"
    tiles_dir.mkdir(parents=True, exist_ok=True)
    index: list[dict[str, Any]] = []
    for number, frame in enumerate(frames):
        suffix = Path(frame["path"]).suffix or ".bin"
        dest_name = f"tile-{number:03d}-{frame['label'].replace(':', '')}{suffix}"
        dest = tiles_dir / dest_name
        dest.write_bytes(Path(frame["path"]).read_bytes())
        rel = dest.relative_to(pack).as_posix()
        lines.append(f"| {number} | {frame['label']} | `{rel}` |")
        index.append({"ms": frame["ms"], "t": frame["label"], "file": rel})
    (pack / SHEET_NAME).write_text("\n".join(lines) + "\n", encoding="utf-8")
    (pack / INDEX_NAME).write_text(
        json.dumps({"tiles": index}, indent=2) + "\n", encoding="utf-8"
    )

def _write_transcript(pack: Path, cues: list[dict[str, Any]]) -> None:
    body = {"cues": [{"t": cue["t"], "ms": cue["ms"], "text": cue["text"]} for cue in cues]}
    (pack / TRANSCRIPT_NAME).write_text(
        json.dumps(body, indent=2) + "\n", encoding="utf-8"
    )

def _write_map(pack: Path, missing: list[str]) -> None:
    extract = "env-unavailable" if missing else "binaries-present"
    missing_line = ", ".join(missing) if missing else "none"
    text = "\n".join(
        [
            "# ARTIFACTS",
            "",
            f"- contact sheet: `{SHEET_NAME}`",
            f"- transcript: `{TRANSCRIPT_NAME}`",
            f"- tile index: `{INDEX_NAME}`",
            f"- extract: {extract}",
            f"- missing binaries: {missing_line}",
            "",
            "Cite a tile timestamp or a transcript cue. Do not inline full-resolution frames.",
            "",
        ]
    )
    (pack / MAP_NAME).write_text(text, encoding="utf-8")

def build_pack(
    out: Path,
    frames_manifest: Path,
    cues_manifest: Path | None,
) -> dict[str, Any]:
    """Write the sheet, the transcript, and the map. Never raises for missing binaries."""
    missing = missing_extract_binaries()
    frames = _read_frames(frames_manifest)
    cues = _read_cues(cues_manifest)
    out.mkdir(parents=True, exist_ok=True)
    _write_sheet(out, frames)
    _write_transcript(out, cues)
    _write_map(out, missing)
    return {
        "status": "env-unavailable" if missing else "ok",
        "extract": "env-unavailable" if missing else "binaries-present",
        "missing": missing,
        "pack": str(out),
        "sheet": SHEET_NAME,
        "transcript": TRANSCRIPT_NAME,
        "map": MAP_NAME,
        "tiles": len(frames),
        "cues": len(cues),
    }

def extract_unavailable(video: Path | None) -> dict[str, Any]:
    """Report the binary extract path without crashing when tools are absent."""
    missing = missing_extract_binaries()
    return {
        "status": "env-unavailable",
        "extract": "env-unavailable",
        "missing": missing,
        "video": str(video) if video else "",
    }

def _cmd_build(args: argparse.Namespace) -> int:
    if not args.frames:
        payload = extract_unavailable(Path(args.video) if args.video else None)
        json.dump(payload, sys.stdout)
        sys.stdout.write("\n")
        return 0
    payload = build_pack(
        Path(args.out),
        Path(args.frames),
        Path(args.cues) if args.cues else None,
    )
    json.dump(payload, sys.stdout)
    sys.stdout.write("\n")
    return 0

def _cmd_cite(args: argparse.Namespace) -> int:
    text = args.text
    if args.text_file:
        text = Path(args.text_file).read_text(encoding="utf-8")
    problems = cite(Path(args.pack), text or "")
    payload = {"ok": not problems, "problems": problems}
    json.dump(payload, sys.stdout)
    sys.stdout.write("\n")
    return 1 if problems else 0

def _cmd_lint_report(args: argparse.Namespace) -> int:
    text = Path(args.report).read_text(encoding="utf-8")
    problems = lint_report(text)
    if args.pack:
        problems = cite(Path(args.pack), text) + problems
    payload = {"ok": not problems, "problems": problems}
    json.dump(payload, sys.stdout)
    sys.stdout.write("\n")
    return 1 if problems else 0

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build a one-video watch pack and lint citations.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    build = sub.add_parser("build", help="write a pack from injected frames and cues")
    build.add_argument("--out", required=True)
    build.add_argument("--frames", help="JSON list of {t, path}")
    build.add_argument("--cues", help="JSON list of {t, text}; omit for an empty transcript")
    build.add_argument("--video", help="unused extract input; missing binaries → env-unavailable")
    build.set_defaults(func=_cmd_build)

    cite_cmd = sub.add_parser("cite", help="lint claims against pack timestamps")
    cite_cmd.add_argument("--pack", required=True)
    cite_cmd.add_argument("--text", default="")
    cite_cmd.add_argument("--text-file")
    cite_cmd.set_defaults(func=_cmd_cite)

    report = sub.add_parser("lint-report", help="reject inlined full-resolution frames")
    report.add_argument("--report", required=True)
    report.add_argument("--pack", help="also run the citation lint")
    report.set_defaults(func=_cmd_lint_report)
    return parser

def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except FileNotFoundError as exc:
        json.dump({"status": "error", "error": str(exc)}, sys.stdout)
        sys.stdout.write("\n")
        return 1

if __name__ == "__main__":
    sys.exit(main())
