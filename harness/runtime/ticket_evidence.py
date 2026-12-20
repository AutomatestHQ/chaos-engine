"""Evidence packs and Learning Session stop/start enhancement drafts (#602)."""
from __future__ import annotations
import re
import sys
from pathlib import Path
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
HEADING = "## Evidence pack"
WAIVER = "<!-- evidence-pack: waived -->"
_FIELDS = (
    "Date",
    "Tip SHA",
    "PR/issue URLs",
    "CI run/job URLs",
    "Representative log excerpt",
    "Checkpoint",
)
_SHA = re.compile(r"\b[0-9a-f]{7,40}\b", re.IGNORECASE)
_URL = re.compile(r"https://github\.com/\S+")
_SECTION = re.compile(
    r"(?im)^(?:#{1,3}\s*)?(?:stop doing|start doing|stop|start)\s*:?\s*$"
)
_NEXT = re.compile(
    r"(?im)^(?:#{1,3}\s*)?(?:what happened|why it happened|continue doing|"
    r"stop doing|start doing|next action|enhancements|continue|stop|start|why)\b"
)
_SKIP = re.compile(
    r"(?i)nothing actionable|already shipped|already tracked|already-shipped|already-tracked"
)
def evidence_pack(fields: dict[str, str], *, waiver: bool = False) -> str:
    """Render the pack. Required cells must be non-empty unless waived."""
    if waiver:
        return f"{HEADING}\n\n{WAIVER}\n"
    missing = [name for name in _FIELDS if not str(fields.get(name) or "").strip()]
    if missing:
        raise ValueError("evidence pack missing: " + ", ".join(missing))
    tip = fields["Tip SHA"].strip()
    if _SHA.search(tip) is None:
        raise ValueError("evidence pack tip SHA is not a commit id")
    if _URL.search(fields["PR/issue URLs"]) is None:
        raise ValueError("evidence pack needs a public GitHub URL")
    rows = ["| Field | Value |", "| --- | --- |"]
    for name in _FIELDS:
        cell = " ".join(str(fields[name]).split())
        rows.append(f"| {name} | {cell} |")
    return HEADING + "\n\n" + "\n".join(rows) + "\n"
def pack_errors(body: str) -> list[str]:
    """Fail closed when a harness issue body omits the pack."""
    text = body or ""
    if WAIVER in text:
        return []
    if HEADING not in text:
        return ["issue body lacks ## Evidence pack"]
    errors = [f"evidence pack lacks {name}" for name in _FIELDS if name not in text]
    return errors
def harness_issue_body(
    summary: str,
    fields: dict[str, str],
    *,
    embed_paths: list[str] | None = None,
    waiver: bool = False,
) -> str:
    """Bug or enhancement body. Refuses to emit a body without a pack."""
    pack = evidence_pack(fields, waiver=waiver)
    embed = ""
    if embed_paths:
        lines = "\n".join(f"- `{path}`" for path in embed_paths)
        embed = f"\n## Skill embed\n\n{lines}\n"
    body = f"## Summary\n\n{summary.strip()}\n\n{pack}{embed}"
    errors = pack_errors(body)
    if errors:
        raise ValueError("; ".join(errors))
    return body
def _section_lines(note: str, title: str) -> list[str]:
    """Delegate section extraction to shared retro_parser.py (#787 BUG-04)."""
    import importlib.util
    from pathlib import Path
    rp_path = Path(__file__).resolve().with_name("retro_parser.py")
    if rp_path.is_file():
        mod = _ce_load_module("ce_retro_parser_te", rp_path)
        parsed = mod.parse_retrospective(note)
        key = "stop_doing" if title.casefold().startswith("stop") else ("start_doing" if title.casefold().startswith("start") else "")
        if key and key in parsed["sections"]:
            return list(parsed["sections"][key])
    lines = (note or "").splitlines()
    start = None
    for index, line in enumerate(lines):
        if _SECTION.match(line.strip()) and title in line.casefold():
            start = index + 1
            break
    if start is None:
        return []
    picked: list[str] = []
    for line in lines[start:]:
        if _NEXT.match(line.strip()):
            break
        text = line.strip().lstrip("-* ").strip()
        if text:
            picked.append(text)
    return picked
def stop_start_drafts(note: str, fields: dict[str, str]) -> list[dict[str, str]]:
    """Novel stop/start lines become awaiting-approval enhancement drafts.

    Empty, nothing-actionable, already-shipped, and already-tracked lines are skipped.
    """
    drafts: list[dict[str, str]] = []
    for label in ("stop", "start"):
        for text in _section_lines(note, label):
            if _SKIP.search(text):
                continue
            if "github.com/" in text and re.search(r"/issues/\d+", text):
                continue
            summary = (
                f"{label.title()} doing: {text}\n\n"
                "File only after owner approval. Closing requires the skill embed paths."
            )
            body = harness_issue_body(
                summary,
                fields,
                embed_paths=[
                    "harness/skills/self-improve/SKILL.md",
                    "harness/skills/self-improve/references/session-procedure.md",
                    "harness/references/harness-learn.md",
                ],
            )
            drafts.append({
                "disposition": f"awaiting approval: {text}",
                "body": body,
            })
    return drafts
