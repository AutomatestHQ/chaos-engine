"""Fail-closed unified/V4A patch applier. Ambiguous hunks raise CE_AMBIGUOUS_HUNK."""
from __future__ import annotations
import re
import sys
from pathlib import Path
_FENCE = re.compile(r"^```(?:diff|patch|udiff)?\s*$", re.I)
class AmbiguousHunk(ValueError):
    def __init__(self, path: str) -> None:
        super().__init__(f"CE_AMBIGUOUS_HUNK:{path}")
        self.path = path
def unwrap_patch(text: str) -> str:
    lines = str(text or "").splitlines()
    if lines and _FENCE.match(lines[0].strip()):
        lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
    return "\n".join(lines) + ("\n" if lines else "")
def _hunks(body: str) -> list[tuple[list[str], list[str]]]:
    hunks: list[tuple[list[str], list[str]]] = []
    old: list[str] = []
    new: list[str] = []
    in_hunk = False
    for line in body.splitlines():
        if line.startswith("@@") or line.startswith("*** "):
            if in_hunk:
                hunks.append((old, new))
            old, new, in_hunk = [], [], True
            continue
        if not in_hunk:
            continue
        if line.startswith("\\"):
            continue
        if line.startswith("-"):
            old.append(line[1:])
        elif line.startswith("+"):
            new.append(line[1:])
        else:
            ctx = line[1:] if line.startswith(" ") else line
            old.append(ctx)
            new.append(ctx)
    if in_hunk:
        hunks.append((old, new))
    return hunks
def _files(text: str) -> list[tuple[str, str]]:
    raw = unwrap_patch(text)
    files: list[tuple[str, str]] = []
    current = ""
    buf: list[str] = []
    def flush() -> None:
        if current:
            files.append((current, "\n".join(buf)))
    for line in raw.splitlines():
        if line.startswith("+++ "):
            flush()
            name = line[4:].strip()
            current = name[2:] if name.startswith("b/") else name
            buf = []
            continue
        if line.startswith("*** Update File:") or line.startswith("*** Add File:"):
            flush()
            current = line.split(":", 1)[1].strip()
            buf = []
            continue
        if current:
            buf.append(line)
    flush()
    return files
def _apply_one(original: str, hunks: list[tuple[list[str], list[str]]], path: str) -> str:
    text = original
    for old, new in hunks:
        needle = "\n".join(old)
        if not needle:
            text = text + ("\n" if text and not text.endswith("\n") else "") + "\n".join(new)
            continue
        count = text.count(needle)
        if count != 1:
            raise AmbiguousHunk(path)
        text = text.replace(needle, "\n".join(new), 1)
    return text
def apply_patch(text: str, *, root: Path | None = None) -> dict[str, str]:
    base = Path(root or Path.cwd())
    written: dict[str, str] = {}
    for rel, body in _files(text):
        path = (base / rel).resolve()
        if not str(path).startswith(str(base.resolve())):
            raise ValueError(f"patch path escapes root: {rel}")
        original = path.read_text(encoding="utf-8") if path.is_file() else ""
        updated = _apply_one(original, _hunks(body), rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(updated, encoding="utf-8")
        written[rel] = updated
    return written
def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(args[0]) if args else Path.cwd()
    try:
        apply_patch(sys.stdin.read(), root=root)
    except AmbiguousHunk as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
