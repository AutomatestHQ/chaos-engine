"""org-lesson.v1 schema: stdlib YAML frontmatter, validation, id, dedup (REQ-3)."""
from __future__ import annotations
import json
import re
from datetime import date
from pathlib import Path
from typing import Any
from runtime.org_lessons_parts.constants import (
    CONFIDENCE_LEVELS,
    ENFORCEMENT_LEVELS,
    EVIDENCE_FIELDS,
    EVIDENCE_KINDS,
    ID_RE,
    LESSON_FIELDS,
    LESSON_REQUIRED,
    LESSON_STATUSES,
    MAX_BODY_CHARS,
    MAX_FENCED_BLOCK_LINES,
    PROVENANCE_FIELDS,
    SCHEMA_VERSION,
    SCOPE_FIELDS,
    SCOPE_LEVELS,
)
ID_RE_FULL = re.compile(r"^ol-[0-9a-f]{8}$")
SOURCE_HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
CREATED_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHINGLE_SIZE = 5
SHINGLE_THRESHOLD = 0.8
# ---------------------------------------------------------------------------
# Normalization + deterministic id
# ---------------------------------------------------------------------------
def normalize_text(value: object) -> str:
    """LF-normalized, stripped, lowercased, whitespace-collapsed. Cross-platform."""
    text = str(value or "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text
def normalize_trigger(value: object) -> str:
    return normalize_text(value)
def lesson_id(rule: object, trigger: object) -> str:
    """``ol-`` + first 8 hex of sha256(normalized rule + LF + normalized trigger)."""
    import hashlib
    payload = normalize_text(rule) + "\n" + normalize_text(trigger)
    return ID_RE + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:8]
def source_hash(text: object) -> str:
    import hashlib
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    return "sha256:" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()
def _tokens(text: str) -> list[str]:
    """Word tokens for shingling; punctuation stripped, no minimum length."""
    return re.findall(r"[a-z0-9]+", normalize_text(text))
def shingles(text: object, size: int = SHINGLE_SIZE) -> set[tuple[str, ...]]:
    words = _tokens(str(text or ""))
    if len(words) < size:
        return {tuple(words)} if words else set()
    return {tuple(words[index : index + size]) for index in range(len(words) - size + 1)}
def jaccard(left: set, right: set) -> float:
    union = left | right
    if not union:
        return 0.0
    return len(left & right) / len(union)
def dedup_text(trigger: object, rule: object) -> str:
    """Normalized ``trigger + rule`` for 5-word shingling (REQ-6)."""
    return normalize_text(str(trigger or "")) + " " + normalize_text(str(rule or ""))
def is_near_duplicate(left_trigger: object, left_rule: object, right_trigger: object, right_rule: object, *, threshold: float = SHINGLE_THRESHOLD) -> bool:
    left = shingles(dedup_text(left_trigger, left_rule))
    right = shingles(dedup_text(right_trigger, right_rule))
    return jaccard(left, right) >= threshold
# ---------------------------------------------------------------------------
# Minimal stdlib YAML (subset sufficient for frontmatter; PyYAML used if present)
# ---------------------------------------------------------------------------
def _stdlib_scalar(text: str) -> Any:
    text = text.strip()
    if not text:
        return None
    if text[0] == text[-1] and text[0] in ("'", '"') and len(text) >= 2:
        if text[0] == '"':
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return text[1:-1]
        return text[1:-1].replace("''", "'")
    low = text.lower()
    if low in ("null", "~", ""):
        return None
    if low == "true":
        return True
    if low == "false":
        return False
    if re.fullmatch(r"-?\d+", text):
        try:
            return int(text)
        except ValueError:
            pass
    if re.fullmatch(r"-?\d+\.\d+", text):
        try:
            return float(text)
        except ValueError:
            pass
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if not inner:
            return []
        return [_stdlib_scalar(part.strip()) for part in _split_flow(inner)]
    if text.startswith("{") and text.endswith("}"):
        inner = text[1:-1].strip()
        if not inner:
            return {}
        result: dict[str, Any] = {}
        for part in _split_flow(inner):
            if ":" in part:
                key, _, value = part.partition(":")
                result[_stdlib_scalar(key.strip())] = _stdlib_scalar(value.strip())
        return result
    return text
def _split_flow(text: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    current = []
    quote = None
    for ch in text:
        if quote:
            current.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            current.append(ch)
            continue
        if ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(current))
            current = []
            continue
        current.append(ch)
    if current:
        parts.append("".join(current))
    return parts
def _stdlib_yaml(text: str) -> Any:
    """Small indentation-based YAML-subset parser (no external dependency)."""
    lines = [line.replace("\t", "    ") for line in text.split("\n")]
    pos = 0
    def parse_block(indent: int) -> Any:
        nonlocal pos
        # Determine list vs map vs scalar at this indent.
        items: list[Any] = []
        mapping: dict[Any, Any] = {}
        mode = None
        while pos < len(lines):
            raw = lines[pos]
            stripped = raw.strip()
            if not stripped or stripped.startswith("#"):
                pos += 1
                continue
            cur_indent = len(raw) - len(raw.lstrip(" "))
            if cur_indent < indent:
                break
            if stripped.startswith("- ") or stripped == "-":
                if mode == "map":
                    break
                mode = "list"
                content = stripped[1:].strip()
                pos += 1
                if not content:
                    items.append(parse_block(cur_indent + 1))
                elif _is_key_value(content):
                    # inline map start in list item
                    key, _, value = content.partition(":")
                    entry: dict[Any, Any] = {}
                    value = value.strip()
                    key = _stdlib_scalar(key.strip())
                    if value:
                        entry[key] = _stdlib_scalar(value)
                    else:
                        entry[key] = parse_block(cur_indent + 2) if _has_child(cur_indent + 2, lines, pos) else None
                    # gather following indented keys for this list item
                    while pos < len(lines):
                        nxt = lines[pos]
                        ns = nxt.strip()
                        if not ns or ns.startswith("#"):
                            pos += 1
                            continue
                        ni = len(nxt) - len(nxt.lstrip(" "))
                        if ni <= cur_indent:
                            break
                        if ns.startswith("- "):
                            break
                        if _is_key_value(ns):
                            k, _, v = ns.partition(":")
                            k = _stdlib_scalar(k.strip())
                            v = v.strip()
                            pos += 1
                            if v:
                                entry[k] = _stdlib_scalar(v)
                            else:
                                entry[k] = parse_block(ni + 1) if _has_child(ni + 1, lines, pos) else None
                        else:
                            break
                    items.append(entry)
                else:
                    items.append(_stdlib_scalar(content))
            elif _is_key_value(stripped):
                if mode == "list":
                    break
                mode = "map"
                key, _, value = stripped.partition(":")
                key = _stdlib_scalar(key.strip())
                value = value.strip()
                pos += 1
                if value in ("|", "|-", "|+", ">", ">-", ">+"):
                    block_lines: list[str] = []
                    base = cur_indent + 1
                    while pos < len(lines):
                        nxt = lines[pos]
                        ns = nxt.strip()
                        ni = len(nxt) - len(nxt.lstrip(" "))
                        if ns and ni < base:
                            break
                        block_lines.append(nxt[base:] if len(nxt) >= base else "")
                        pos += 1
                    text_val = "\n".join(block_lines).strip("\n")
                    mapping[key] = text_val if value.startswith("|") else " ".join(text_val.split())
                elif value:
                    mapping[key] = _stdlib_scalar(value)
                else:
                    if _has_child(cur_indent + 1, lines, pos):
                        mapping[key] = parse_block(cur_indent + 1)
                    else:
                        mapping[key] = None
            else:
                # bare scalar line
                if mode is None and cur_indent >= indent:
                    return _stdlib_scalar(stripped)
                break
        if mode == "list":
            return items
        if mode == "map":
            return mapping
        return None
    def _has_child(indent: int, lines: list[str], pos: int) -> bool:
        for raw in lines[pos:]:
            stripped = raw.strip()
            if not stripped or stripped.startswith("#"):
                continue
            cur = len(raw) - len(raw.lstrip(" "))
            return cur >= indent
        return False
    return parse_block(0)
def _is_key_value(text: str) -> bool:
    if ":" not in text:
        return False
    key = text.split(":", 1)[0].strip()
    if not key:
        return False
    # avoid matching "a: b" inside quotes at start
    if key[0] in ("'", '"'):
        return True
    return not key.startswith(("http", "https"))
def parse_yaml(text: str) -> Any:
    """Parse YAML; prefer PyYAML when available, else stdlib subset."""
    try:
        import yaml  # type: ignore
    except ImportError:
        return _stdlib_yaml(text)
    try:
        return yaml.safe_load(text)
    except Exception as error:  # noqa: BLE001 - fall back to stdlib on parse failure
        try:
            return _stdlib_yaml(text)
        except Exception:
            raise error
# ---------------------------------------------------------------------------
# Frontmatter
# ---------------------------------------------------------------------------
def split_frontmatter(text: str) -> tuple[dict[str, Any], str, str]:
    """Return (fields, body, raw_frontmatter_text)."""
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not raw.startswith("---"):
        return {}, raw, ""
    lines = raw.split("\n")
    if lines[0].strip() != "---":
        return {}, raw, ""
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() in ("---", "..."):
            end = index
            break
    if end is None:
        return {}, raw, ""
    fm_text = "\n".join(lines[1:end])
    body = "\n".join(lines[end + 1 :])
    try:
        fields = parse_yaml(fm_text)
    except Exception:
        fields = None
    if not isinstance(fields, dict):
        return {}, body, fm_text
    return fields, body, fm_text
def emit_lesson(lesson: dict[str, Any], body: str = "") -> str:
    """Canonical markdown: ``---`` + JSON-scalar YAML + body."""
    lines = ["---"]
    for key in LESSON_REQUIRED:
        if key not in lesson:
            continue
        lines.append(f"{key}: {json.dumps(lesson[key], ensure_ascii=False, sort_keys=True)}")
    for key in sorted(lesson):
        if key not in LESSON_FIELDS and key in lesson:
            lines.append(f"{key}: {json.dumps(lesson[key], ensure_ascii=False, sort_keys=True)}")
    lines.append("---")
    body_text = (body or "").replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    return "\n".join(lines) + "\n" + (body_text + "\n" if body_text else "")
# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def _err(errors: list[str], category: str, field: str, message: str) -> None:
    errors.append(f"{category}: {field}: {message}")
def _check_fenced_blocks(body: str, errors: list[str]) -> None:
    in_fence = False
    fence_len = 0
    for line in body.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            marker = stripped[:3]
            if not in_fence:
                in_fence = True
                fence_len = 0
            else:
                if fence_len > MAX_FENCED_BLOCK_LINES:
                    _err(errors, "schema", "body", f"fenced code block exceeds {MAX_FENCED_BLOCK_LINES} lines")
                in_fence = False
                fence_len = 0
            continue
        if in_fence:
            fence_len += 1
    if in_fence and fence_len > MAX_FENCED_BLOCK_LINES:
        _err(errors, "schema", "body", f"fenced code block exceeds {MAX_FENCED_BLOCK_LINES} lines")
def _validate_string_list(value: object, field: str, errors: list[str]) -> None:
    if not isinstance(value, list):
        _err(errors, "schema", field, "must be a list")
        return
    for item in value:
        if not isinstance(item, str):
            _err(errors, "schema", field, "entries must be strings")
def validate_lesson_dict(lesson: object, body: str = "", *, check_id: bool = True) -> list[str]:
    """Return category-prefixed error strings. Never echoes matched values."""
    errors: list[str] = []
    if not isinstance(lesson, dict):
        return ["schema: root: must be a mapping"]
    for key in lesson:
        if key not in LESSON_FIELDS:
            _err(errors, "schema", str(key), "unknown field rejected")
    for required in LESSON_REQUIRED:
        if required not in lesson:
            _err(errors, "schema", required, "missing required field")
    if lesson.get("schema") != SCHEMA_VERSION:
        _err(errors, "schema", "schema", "must be 1")
    # id
    lesson_id_value = lesson.get("id")
    if isinstance(lesson_id_value, str) and ID_RE_FULL.fullmatch(lesson_id_value):
        if check_id and isinstance(lesson.get("rule"), str) and isinstance(lesson.get("trigger"), str):
            expected = lesson_id(lesson.get("rule"), lesson.get("trigger"))
            if expected != lesson_id_value:
                _err(errors, "id", "id", "does not match deterministic sha256 of normalized rule + trigger")
    else:
        _err(errors, "id", "id", "invalid id format; expected ol- + 8 lowercase hex")
    # strings
    for field in ("title", "trigger", "rule", "rationale", "harnessVersion"):
        if field in lesson and (not isinstance(lesson[field], str) or not lesson[field].strip()):
            _err(errors, "schema", field, "must be a non-empty string")
    # scope
    scope = lesson.get("scope")
    if isinstance(scope, dict):
        for key in scope:
            if key not in SCOPE_FIELDS:
                _err(errors, "schema", f"scope.{key}", "unknown field rejected")
        level = scope.get("level")
        if level not in SCOPE_LEVELS:
            _err(errors, "schema", "scope.level", "must be one of org, team, tech, domain")
        for key in ("team", "tech", "domain"):
            if key in scope and (not isinstance(scope[key], str) or not scope[key].strip()):
                _err(errors, "schema", f"scope.{key}", "must be a non-empty string")
    else:
        _err(errors, "schema", "scope", "must be a mapping")
    # evidence
    evidence = lesson.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        _err(errors, "schema", "evidence", "must be a non-empty list")
    else:
        for index, item in enumerate(evidence):
            if not isinstance(item, dict):
                _err(errors, "schema", f"evidence[{index}]", "must be a mapping")
                continue
            for key in item:
                if key not in EVIDENCE_FIELDS:
                    _err(errors, "schema", f"evidence[{index}].{key}", "unknown field rejected")
            if item.get("kind") not in EVIDENCE_KINDS:
                _err(errors, "schema", f"evidence[{index}].kind", "invalid evidence kind; must be tests|ci|doctor|review")
            if not isinstance(item.get("summary"), str) or not item.get("summary", "").strip():
                _err(errors, "schema", f"evidence[{index}].summary", "must be a non-empty string")
    # enums
    if lesson.get("confidence") not in CONFIDENCE_LEVELS:
        _err(errors, "schema", "confidence", "must be low|medium|high")
    if lesson.get("status") not in LESSON_STATUSES:
        _err(errors, "schema", "status", "must be proposed|active|deprecated|retired")
    if lesson.get("enforcement") not in ENFORCEMENT_LEVELS:
        _err(errors, "schema", "enforcement", "must be advisory|org")
    confirmations = lesson.get("confirmations")
    if not isinstance(confirmations, int) or isinstance(confirmations, bool) or confirmations < 1:
        _err(errors, "schema", "confirmations", "must be an integer >= 1")
    _validate_string_list(lesson.get("supersedes"), "supersedes", errors)
    _validate_string_list(lesson.get("conflictsWith"), "conflictsWith", errors)
    # sourceHash
    source_hash_value = lesson.get("sourceHash")
    if not isinstance(source_hash_value, str) or not SOURCE_HASH_RE.fullmatch(source_hash_value):
        _err(errors, "schema", "sourceHash", "must match sha256:<64 hex>")
    # created
    created = lesson.get("created")
    if not isinstance(created, str) or not CREATED_RE.fullmatch(created):
        _err(errors, "schema", "created", "must be YYYY-MM-DD")
    else:
        try:
            date.fromisoformat(created)
        except ValueError:
            _err(errors, "schema", "created", "invalid calendar date")
    # provenance
    provenance = lesson.get("provenance")
    if isinstance(provenance, dict):
        for key in provenance:
            if key not in PROVENANCE_FIELDS:
                _err(errors, "schema", f"provenance.{key}", "unknown field rejected")
        for required in sorted(PROVENANCE_FIELDS):
            if required not in provenance:
                _err(errors, "schema", f"provenance.{required}", "missing required field")
        if not isinstance(provenance.get("origin"), str) or not provenance.get("origin", "").strip():
            _err(errors, "schema", "provenance.origin", "must be a non-empty string")
        if not isinstance(provenance.get("trust"), str) or not provenance.get("trust", "").strip():
            _err(errors, "schema", "provenance.trust", "must be a non-empty string")
        if not isinstance(provenance.get("verifiedBy"), str) or not provenance.get("verifiedBy", "").strip():
            _err(errors, "schema", "provenance.verifiedBy", "must be a non-empty string")
        if provenance.get("verifiedAt") in (None, ""):
            _err(errors, "schema", "provenance.verifiedAt", "must be non-empty")
    else:
        _err(errors, "schema", "provenance", "must be a mapping")
    # body
    if len(body) > MAX_BODY_CHARS:
        _err(errors, "schema", "body", f"exceeds {MAX_BODY_CHARS} chars")
    _check_fenced_blocks(body, errors)
    return errors
def validate_lesson_text(text: str, *, check_id: bool = True) -> tuple[list[str], dict[str, Any], str]:
    fields, body, _raw = split_frontmatter(text)
    errors = validate_lesson_dict(fields, body, check_id=check_id)
    return errors, fields, body
def validate_lesson_file(path: str | Path, *, check_id: bool = True) -> list[str]:
    """Validate one lesson markdown file. Returns category-prefixed errors, never values."""
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ["schema: file: unreadable"]
    errors, _fields, _body = validate_lesson_text(text, check_id=check_id)
    # file name must match id
    if p.name.endswith(".md"):
        stem = p.stem
        if ID_RE_FULL.fullmatch(stem):
            fields, _body, _raw = split_frontmatter(text)
            if fields.get("id") != stem:
                errors.append("id: filename: does not match id field")
    return errors
