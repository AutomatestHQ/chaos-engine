"""Structural check for a retrospective ``## Enhancements`` block.
Reads that block only. It does not classify the rest of the chat.
"""
from __future__ import annotations
import re
_HEADING = re.compile(r"(?im)^(#{2,4})[ \t]+enhancements[ \t]*:?[ \t]*$")
_ANY_HEADING = re.compile(r"(?m)^(#{1,6})[ \t]+(.+?)\s*$")
_NESTED_PACK = re.compile(r"(?i)^evidence[ \t]+pack\b")
_BULLET = re.compile(r"^(?:[-*+]|\d+[.)])\s+(.*\S)\s*$")
_DISPOSITION_KINDS = r"shipped|tracked|rejected|awaiting approval|awaiting confirmation"
_MARK = re.compile(
 rf"^(?:"
 rf"`(?P<q1>{_DISPOSITION_KINDS})\s*:`|"
 rf"`(?P<q2>{_DISPOSITION_KINDS})`\s*:|"
 rf"\*\*(?P<b1>{_DISPOSITION_KINDS})\s*:\*\*|"
 rf"\*\*(?P<b2>{_DISPOSITION_KINDS})\*\*\s*:|"
 rf"(?P<p>{_DISPOSITION_KINDS})\s*:"
 rf")\s*(?P<rest>.*?)\s*$",
 re.IGNORECASE,
)
_URL = re.compile(
 r"https://github\.com/[^\s)]+/(?:pull|issues|commit)/[^\s)]+",
 re.IGNORECASE,
)
_BANNED_EXACT = frozenset({"later"})
_BANNED_PARTS = ("out of scope", "separate decision")
def _block(note: str) -> str | None:
 match = _HEADING.search(note or "")
 if match is None:
  return None
 level = len(match.group(1))
 rest = (note or "")[match.end() :]
 for heading in _ANY_HEADING.finditer(rest):
  if len(heading.group(1)) <= level and not _NESTED_PACK.match(heading.group(2)):
   return rest[: heading.start()]
 return rest
def _normalize(reason: str) -> str:
 text = reason.casefold().replace("-", " ")
 text = re.sub(r"[^a-z0-9 ]+", " ", text)
 return " ".join(text.split())
def _rows(block: str) -> tuple[list[str], list[tuple[str | None, str]]]:
 errors: list[str] = []
 rows: list[tuple[str | None, str]] = []
 for raw in block.splitlines():
  bullet = _BULLET.match(raw.strip())
  if bullet is None:
   continue
  body = bullet.group(1).strip()
  mark = _MARK.match(body)
  if mark is None:
   errors.append(f"unmarked enhancement: {body}")
   rows.append((None, body))
   continue
  kind = next(
   (
    group
    for group in (mark.group("q1"), mark.group("q2"), mark.group("b1"), mark.group("b2"), mark.group("p"))
    if group is not None
   ),
   "",
  ).lower()
  rest = mark.group("rest").strip()
  if kind in {"shipped", "tracked"}:
   if _URL.search(rest) is None:
    errors.append(f"{kind} enhancement lacks a GitHub URL: {body}")
   rows.append((kind, rest))
   continue
  if kind in {"awaiting approval", "awaiting confirmation"}:
   if not rest:
    errors.append(f"{kind} enhancement lacks a draft")
   rows.append((kind, rest))
   continue
  reason = _normalize(rest)
  if not reason:
   errors.append("rejected enhancement lacks a reason")
  elif reason in _BANNED_EXACT or any(part in reason for part in _BANNED_PARTS):
   errors.append(f"rejected enhancement reason is not a disposition: {rest}")
  rows.append(("rejected", rest))
 return errors, rows
def enhancement_errors(note: str) -> list[str]:
 block = _block(note)
 if block is None:
  return ["missing ## Enhancements block"]
 errors, rows = _rows(block)
 _BULLET_RE = re.compile(r"^\s*[-*+]\s*(.*)")
 nothing = any(_BULLET_RE.sub(r"\1", line).casefold() == "nothing actionable" for line in block.splitlines())
 tracked = any(kind == "tracked" for kind, _rest in rows)
 awaiting = any(kind in {"awaiting approval", "awaiting confirmation"} for kind, _rest in rows)
 unmarked = any(kind is None for kind, _rest in rows)
 if nothing and (tracked or awaiting or unmarked):
  errors.append(
   "nothing actionable is invalid while a tracked or unmarked enhancement remains"
  )
 return errors
_SURFACES = frozenset({"rule", "gate", "playbook", "memory", "memory module"})
_INLINE_ITEM = re.compile(
 r"(?i)^(?:[-*+]\s*)?(enhancement|prevention)\s*:\s*(.+?)\s*\|\s*proof\s*:\s*(.+?)\s*\|\s*surface\s*:\s*"
 r"(rule|gate|playbook|memory(?:[ \t]+module)?)\s*$"
)
_KIND_ITEM = re.compile(r"(?i)^(?:[-*+]\s*)?(enhancement|prevention)\s*:\s*(.+?)\s*$")
_PROOF_ITEM = re.compile(r"(?i)^(?:[-*+]\s*)?proof\s*:\s*(.+?)\s*$")
_SURFACE_ITEM = re.compile(
 r"(?i)^(?:[-*+]\s*)?surface\s*:\s*(rule|gate|playbook|memory(?:[ \t]+module)?)\s*$"
)
def abstractable_harness_items(note: str) -> list[dict[str, str]]:
 """Enhancement or prevention rows that name external proof and a harness surface."""
 items: list[dict[str, str]] = []
 current: dict[str, str] | None = None
 def finish() -> None:
  nonlocal current
  if current is None:
   return
  surface = current.get("surface", "")
  if current.get("text") and current.get("proof") and surface in _SURFACES:
   items.append({
    "kind": current.get("kind", "enhancement"),
    "text": current["text"],
    "proof": current["proof"],
    "surface": surface,
   })
  current = None
 for raw in (note or "").splitlines():
  line = raw.strip()
  inline = _INLINE_ITEM.match(line)
  if inline:
   finish()
   items.append({
    "kind": inline.group(1).lower(),
    "text": inline.group(2).strip(),
    "proof": inline.group(3).strip(),
    "surface": re.sub(r"\s+", " ", inline.group(4).lower()),
   })
   continue
  kind = _KIND_ITEM.match(line)
  if kind:
   finish()
   current = {"kind": kind.group(1).lower(), "text": kind.group(2).strip()}
   continue
  if current is None:
   continue
  proof = _PROOF_ITEM.match(line)
  if proof:
   current["proof"] = proof.group(1).strip()
   continue
  surface = _SURFACE_ITEM.match(line)
  if surface:
   current["surface"] = re.sub(r"\s+", " ", surface.group(1).lower())
 finish()
 return items
def tracked_urls(note: str) -> list[str]:
 block = _block(note)
 if block is None:
  return []
 _errors, rows = _rows(block)
 urls: list[str] = []
 for kind, rest in rows:
  if kind != "tracked":
   continue
  urls.extend(_URL.findall(rest))
 return list(dict.fromkeys(urls))
_UGD_HEADING = re.compile(r"(?im)^(#{2,4})[ \t]+user-gated[ \t]+decisions[ \t]*:?[ \t]*$")
_UGD_NONE_LINE_RE = re.compile(
 r"(?i)^(?:[-*]\s+)?`?none\s*(?:—|--|-|:)\s*zero\s+undecided\s+user-gated\s+decisions\.?`?$"
)
_UGD_TABLE_HDR_RE = re.compile(r"(?i)^\|\s*decision\s*\|\s*options\s*\|\s*recommendation\s*\|?$")
_UGD_TABLE_SEP_RE = re.compile(r"^\|\s*:?-{2,}:?\s*\|\s*:?-{2,}:?\s*\|\s*:?-{2,}:?\s*\|?$")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_FENCED_BLOCK_RE = re.compile(r"(?m)^(`{3,}|~{3,})[^\n]*\n.*?^\1[ \t]*$", re.S)
_UNESCAPED_PIPE_RE = re.compile(r"(?<!\\)\|")
_PLACEHOLDER_CELL_RE = re.compile(r"^(?:[:.\-_\s]+|tbd|todo|n/?a|none|<[^>]+>)$", re.I)
def _mask_markdown_noise(text: str) -> str:
 return _HTML_COMMENT_RE.sub("", _FENCED_BLOCK_RE.sub("", text or ""))
def _section_block(note: str, heading_re: re.Pattern[str]) -> str | None:
 match = heading_re.search(note or "")
 if match is None:
  return None
 level = len(match.group(1))
 rest = (note or "")[match.end() :]
 for heading in _ANY_HEADING.finditer(rest):
  if len(heading.group(1)) <= level:
   return rest[: heading.start()]
 return rest
def _split_table_cells(line: str) -> list[str]:
 inner = line.strip()
 if inner.startswith("|"):
  inner = inner[1:]
 if inner.endswith("|") and not inner.endswith(r"\|"):
  inner = inner[:-1]
 return [c.replace(r"\|", "|").strip() for c in _UNESCAPED_PIPE_RE.split(inner)]
def user_gated_decisions_errors(note: str) -> list[str]:
 """Validate presence & structure of ``## User-Gated Decisions`` in an RSI Closing Brief (#1539)."""
 masked = _mask_markdown_noise(note)
 block = _section_block(masked, _UGD_HEADING)
 if block is None:
  return ["missing ## User-Gated Decisions section"]
 lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
 if not lines:
  return ["## User-Gated Decisions section is empty"]
 has_none = any(_UGD_NONE_LINE_RE.match(ln) for ln in lines)
 hdr_idx = next((i for i, ln in enumerate(lines) if _UGD_TABLE_HDR_RE.match(ln)), None)
 if has_none and hdr_idx is not None:
  return ["## User-Gated Decisions cannot combine explicit None with a decision table"]
 if has_none:
  extra = [ln for ln in lines if not _UGD_NONE_LINE_RE.match(ln)]
  if extra:
   return ["## User-Gated Decisions explicit None cannot be mixed with extra rows or notes"]
  return []
 if hdr_idx is None:
  return [
   "## User-Gated Decisions must contain a `| Decision | Options | Recommendation |` table "
   "or explicit `None — zero undecided user-gated decisions`"
  ]
 if hdr_idx + 2 >= len(lines) or not _UGD_TABLE_SEP_RE.match(lines[hdr_idx + 1]):
  return ["## User-Gated Decisions table missing separator or decision rows"]
 table_rows: list[str] = []
 for ln in lines[hdr_idx + 2 :]:
  if not ln.startswith("|"):
   break
  table_rows.append(ln)
 if not table_rows:
  return ["## User-Gated Decisions table has no populated rows"]
 for row in table_rows:
  if _UGD_TABLE_SEP_RE.match(row):
   return ["## User-Gated Decisions table contains extra separator row"]
  cells = [_c.strip("`*_~ \t") for _c in _split_table_cells(row)]
  if len(cells) < 3 or any(not c or _PLACEHOLDER_CELL_RE.match(c) for c in cells[:3]):
   return ["## User-Gated Decisions table contains empty or placeholder cells"]
 return []
def rsi_closing_brief_errors(note: str) -> list[str]:
 """Combined RSI closeout check: ``## Enhancements`` + ``## User-Gated Decisions`` (#1539)."""
 return [*enhancement_errors(note), *user_gated_decisions_errors(note)]
