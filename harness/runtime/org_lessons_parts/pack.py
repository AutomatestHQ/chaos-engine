"""Deterministic pack manifest PACK.json (REQ-9)."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
from runtime.org_lessons_parts.constants import SCHEMA_VERSION
from runtime.org_lessons_parts.schema import split_frontmatter, validate_lesson_dict
HARNESS_ROOT = Path(__file__).resolve().parents[2]
def harness_version() -> str:
    try:
        from runtime.version_resolver import resolve_version
        resolved = resolve_version(HARNESS_ROOT.parent, allow_remote=True)
        if resolved.version:
            return resolved.version
    except Exception:
        pass
    path = HARNESS_ROOT / "VERSION"
    if path.is_file():
        try:
            value = path.read_text(encoding="utf-8").strip()
            if value:
                return value
        except OSError:
            pass
    return "0.0.0"
def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
def _canonical(obj: object) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
def build_pack(hub_dir: Path, *, pack_version: str | None = None, harness_min_version: str | None = None) -> dict:
    hub_dir = Path(hub_dir)
    lessons_dir = hub_dir / "lessons"
    active: list[dict] = []
    retired: list[str] = []
    invalid: list[str] = []
    lesson_files = sorted(lessons_dir.glob("*.md")) if lessons_dir.is_dir() else []
    for path in lesson_files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            invalid.append(path.name)
            continue
        fields, body, _raw = split_frontmatter(text)
        errors = validate_lesson_dict(fields, body)
        if errors:
            invalid.append(path.name)
            continue
        lesson_id = str(fields.get("id"))
        status = str(fields.get("status"))
        if status == "retired":
            retired.append(lesson_id)
            continue
        active.append(
            {
                "id": lesson_id,
                "path": f"lessons/{path.name}",
                "sha256": _sha256_file(path),
                "status": status,
                "enforcement": str(fields.get("enforcement")),
            }
        )
    active.sort(key=lambda item: item["id"])
    retired.sort()
    harness_min = harness_min_version or harness_version()
    # deterministic packVersion: content digest of sorted active + retired
    digest_source = _canonical({"active": active, "retired": retired})
    resolved_pack_version = pack_version or hashlib.sha256(digest_source.encode("utf-8")).hexdigest()[:16]
    pack = {
        "schema": SCHEMA_VERSION,
        "packVersion": resolved_pack_version,
        "harnessMinVersion": harness_min,
        "active": active,
        "retired": retired,
    }
    return pack
def pack_json_bytes(pack: dict) -> bytes:
    return (json.dumps(pack, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
def write_pack(hub_dir: Path, **kwargs) -> dict:
    pack = build_pack(hub_dir, **kwargs)
    out = Path(hub_dir) / "PACK.json"
    out.write_bytes(pack_json_bytes(pack))
    return pack
