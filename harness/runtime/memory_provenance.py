#!/usr/bin/env python3
"""
Memory provenance, trust levels, and quarantine (#6520 / AgentPoison).
Every learned item records origin + trust. Untrusted origins stay quarantined so
retrieval and skill promotion skip them until a verifier passes.
"""
from __future__ import annotations
import argparse
import json
import re
import time
from pathlib import Path
from typing import Any
SCHEMA_VERSION = 1
TRUSTED_ORIGINS = frozenset(
    {
        "owner",
        "learning-session",
        "verifier",
        "doctor",
        "ci",
        "legacy",
    }
)
UNTRUSTED_ORIGINS = frozenset(
    {
        "web",
        "tool-output",
        "other-agent",
        "unknown",
    }
)
ORG_HUB_ORIGIN = "org-hub"
ORIGINS = TRUSTED_ORIGINS | UNTRUSTED_ORIGINS | {ORG_HUB_ORIGIN}
TRUST_LEVELS = frozenset({"trusted", "verified", "quarantined"})
_TRUST_CANONICAL = {"trusted": "trusted", "verified": "verified", "quarantined": "quarantined"}
ORIGIN_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
PROVENANCE_KEYS = frozenset({"origin", "trust", "verifiedBy", "verifiedAt", "ingestedUntrustedOrigins", "derivedFromQuarantined"})
_CAUSE = re.compile(r"\b(root cause|caused by|the cause is|because)\b", re.I)
_HYPOTHESIS = re.compile(r"\bhypothesis\b", re.I)
_VERIFIED_WORD = re.compile(r"\bverified\b", re.I)
def _note_text(note: object) -> str:
    if isinstance(note, str):
        return note
    if isinstance(note, dict):
        parts = []
        for key in ("text", "body", "note", "content", "cause", "summary"):
            if note.get(key) is not None:
                parts.append(str(note[key]))
        return "\n".join(parts)
    return ""
def accept_memory_note(note: object) -> dict[str, Any]:
    """Reject a cause that has no explicit hypothesis or verified marker."""
    text = _note_text(note)
    if not _CAUSE.search(text):
        return {"ok": True, "rejected": False, "reasons": []}
    marked = bool(_HYPOTHESIS.search(text) or _VERIFIED_WORD.search(text))
    if isinstance(note, dict) and not marked:
        if str(note.get("hypothesis") or "").strip():
            marked = True
        verified = note.get("verified")
        if verified is True or (isinstance(verified, str) and verified.strip()):
            marked = True
    if marked:
        return {"ok": True, "rejected": False, "reasons": []}
    return {
        "ok": False,
        "rejected": True,
        "reasons": ["cause-without-hypothesis-or-verified"],
    }
def normalize_origin(value: object) -> str:
    raw = re.sub(r"[^a-z0-9_-]+", "-", str(value or "").strip().casefold())[:32]
    if not raw or ORIGIN_RE.fullmatch(raw) is None:
        return "unknown"
    return raw
def default_trust(origin: str) -> str:
    name = normalize_origin(origin)
    if name in TRUSTED_ORIGINS:
        return "trusted"
    return "quarantined"
def stamp_fields(
    *,
    origin: str = "unknown",
    trust: str | None = None,
    verified_by: str | None = None,
    verified_at: int | None = None,
    ingested_untrusted_origins: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Return provenance fields to merge into a learned item."""
    origin_name = normalize_origin(origin)
    tainted = sorted({normalize_origin(o) for o in (ingested_untrusted_origins or ()) if normalize_origin(o) not in TRUSTED_ORIGINS})
    derived_q = bool(tainted)
    if trust is None:
        level = "quarantined" if derived_q else default_trust(origin_name)
    else:
        raw_level = str(trust).strip().casefold()
        level = _TRUST_CANONICAL.get(raw_level, "")
        if not level:
            raise ValueError(f"invalid trust level: {trust}")
        if level in {"trusted", "verified"} and derived_q and not verified_by:
            raise ValueError("untrusted origin cannot be stamped trusted; use verify()")
        if level == "trusted" and origin_name not in TRUSTED_ORIGINS:
            raise ValueError("untrusted origin cannot be stamped trusted; use verify()")
    fields: dict[str, Any] = {"origin": origin_name, "trust": level}
    if derived_q:
        fields["ingestedUntrustedOrigins"] = tainted
        fields["derivedFromQuarantined"] = True
    if level == "verified":
        by = normalize_origin(verified_by or "verifier")
        fields["verifiedBy"] = by
        fields["verifiedAt"] = int(verified_at if verified_at is not None else time.time())
    return fields
def stamp_item(
    item: dict[str, Any],
    *,
    origin: str = "unknown",
    trust: str | None = None,
    ingested_untrusted_origins: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Return a shallow copy of item with provenance fields applied."""
    if not isinstance(item, dict):
        raise ValueError("item must be a dict")
    stamped = dict(item)
    stamped.update(stamp_fields(origin=origin, trust=trust, ingested_untrusted_origins=ingested_untrusted_origins))
    return stamped
def read_provenance(item: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize provenance on read. Legacy items without fields are trusted."""
    if not isinstance(item, dict):
        return stamp_fields(origin="unknown", trust="quarantined")
    origin = item.get("origin")
    trust = item.get("trust")
    nested = item.get("provenance") if isinstance(item.get("provenance"), dict) else {}
    raw_tainted_src = item.get("ingestedUntrustedOrigins") if "ingestedUntrustedOrigins" in item else nested.get("ingestedUntrustedOrigins")
    if raw_tainted_src is None:
        raw_tainted: list[Any] = []
    elif isinstance(raw_tainted_src, list):
        raw_tainted = raw_tainted_src
    else:
        raw_tainted = [str(raw_tainted_src)]
    derived_q = bool(item.get("derivedFromQuarantined")) or bool(nested.get("derivedFromQuarantined")) or bool(raw_tainted)
    if origin is None and trust is None:
        if nested and (nested.get("origin") is not None or nested.get("trust") is not None):
            origin = nested.get("origin")
            trust = nested.get("trust")
            item = {**item, **{k: nested.get(k) for k in ("verifiedBy", "verifiedAt") if nested.get(k) is not None}}
        else:
            source = item.get("source")
            inferred = normalize_origin(source) if source else "legacy"
            if inferred not in ORIGINS:
                inferred = "legacy"
            if derived_q:
                return {"origin": inferred if inferred in TRUSTED_ORIGINS else "legacy", "trust": "quarantined", "ingestedUntrustedOrigins": [normalize_origin(o) for o in raw_tainted], "derivedFromQuarantined": True}
            return stamp_fields(origin=inferred if inferred in TRUSTED_ORIGINS else "legacy", trust="trusted")
    origin_name = normalize_origin(origin or "unknown")
    level = str(trust or default_trust(origin_name)).strip().casefold()
    if level not in TRUST_LEVELS:
        level = default_trust(origin_name)
    if derived_q and level == "trusted":
        level = "quarantined"
    fields: dict[str, Any] = {"origin": origin_name, "trust": level}
    if derived_q:
        fields["ingestedUntrustedOrigins"] = [normalize_origin(o) for o in raw_tainted]
        fields["derivedFromQuarantined"] = True
    if level == "verified":
        fields["verifiedBy"] = normalize_origin(item.get("verifiedBy") or "verifier")
        try:
            fields["verifiedAt"] = int(item.get("verifiedAt") or 0)
        except (TypeError, ValueError):
            fields["verifiedAt"] = 0
    return fields
def is_retrievable(item: dict[str, Any] | None) -> bool:
    return read_provenance(item).get("trust") in {"trusted", "verified"}
def is_promotable(item: dict[str, Any] | None) -> bool:
    """Skill / playbook promotion requires verified, or trusted from a trusted origin.
    #474 REQ-12/REQ-14: origin ``org-hub`` items are NOT promotable until a
    local promote (``promote_local``) marks them ``promotedLocally``; org-hub
    is never in ``TRUSTED_ORIGINS``.
    """
    prov = read_provenance(item)
    trust = prov.get("trust")
    origin = prov.get("origin")
    if origin == ORG_HUB_ORIGIN:
        if prov.get("derivedFromQuarantined"):
            return False
        locally = isinstance(item, dict) and (
            item.get("promotedLocally") is True
            or (isinstance(item.get("provenance"), dict) and item["provenance"].get("promotedLocally") is True)
            or prov.get("promotedLocally") is True
        )
        return bool(locally)
    if trust == "verified":
        return True
    if trust == "trusted" and origin in TRUSTED_ORIGINS:
        return True
    return False
def promote_local(item: dict[str, Any], *, by: str = "owner", at: int | None = None) -> dict[str, Any]:
    """Local promote for org-hub items: mark ``promotedLocally`` (REQ-12/REQ-14)."""
    if not isinstance(item, dict):
        raise ValueError("item must be a dict")
    prov = read_provenance(item)
    updated = dict(item)
    merged = {k: prov.get(k) for k in PROVENANCE_KEYS if prov.get(k) is not None}
    merged["promotedLocally"] = True
    if isinstance(updated.get("provenance"), dict):
        updated["provenance"] = {**updated["provenance"], "promotedLocally": True}
    updated["promotedLocally"] = True
    updated.update(stamp_fields(origin=str(prov.get("origin") or "unknown"), trust="verified", verified_by=by, verified_at=at))
    updated["promotedLocally"] = True
    return updated
def filter_retrievable(items: list[Any], *, limit: int | None = None) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if not is_retrievable(item):
            continue
        selected.append(item)
        if limit is not None and len(selected) >= limit:
            break
    return selected
def filter_promotable(items: list[Any]) -> list[dict[str, Any]]:
    return [item for item in items if isinstance(item, dict) and is_promotable(item)]
def verify_item(
    item: dict[str, Any],
    *,
    by: str = "verifier",
    at: int | None = None,
) -> dict[str, Any]:
    """Promote a quarantined (or trusted) item to verified after an external check."""
    if not isinstance(item, dict):
        raise ValueError("item must be a dict")
    prov = read_provenance(item)
    updated = dict(item)
    updated.update(
        stamp_fields(
            origin=str(prov.get("origin") or "unknown"),
            trust="verified",
            verified_by=by,
            verified_at=at,
        )
    )
    return updated
def summarize_items(items: list[Any]) -> dict[str, Any]:
    trusted = quarantined = verified = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        level = read_provenance(item).get("trust")
        if level == "trusted":
            trusted += 1
        elif level == "verified":
            verified += 1
        else:
            quarantined += 1
    total = trusted + verified + quarantined
    return {
        "schemaVersion": SCHEMA_VERSION,
        "kind": "memory-provenance-summary",
        "total": total,
        "trusted": trusted,
        "verified": verified,
        "quarantined": quarantined,
        "status": "healthy" if total else "absent",
    }
def doctor_provenance_summary(project: Path | None = None) -> dict[str, Any]:
    """Aggregate provenance across the heuristics store (primary learned-item home)."""
    root = (project or Path.cwd()).resolve()
    for candidate in (root, *root.parents):
        if (
            (candidate / ".chaos-engine").is_dir()
            or (candidate / "harness" / "tool.py").is_file()
            or (candidate / "installer" / "install.py").is_file()
        ):
            root = candidate
            break
    path = root / ".chaos-engine-state" / "heuristics" / "index.json"
    items: list[Any] = []
    if path.is_file():
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            document = {}
        raw = document.get("items") if isinstance(document, dict) else None
        if isinstance(raw, list):
            items = raw
    summary = summarize_items(items)
    summary["store"] = "heuristics"
    summary["path"] = str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
    return summary
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    summary = sub.add_parser("summary")
    summary.add_argument("--project", type=Path, default=None)
    stamp = sub.add_parser("stamp")
    stamp.add_argument("--origin", required=True)
    stamp.add_argument("--trust", default=None)
    verify = sub.add_parser("verify")
    verify.add_argument("--origin", default="unknown")
    verify.add_argument("--by", default="verifier")
    args = parser.parse_args(argv)
    try:
        if args.command == "summary":
            out_doc = doctor_provenance_summary(args.project)
        elif args.command == "stamp":
            tier = _TRUST_CANONICAL.get(str(args.trust).strip().casefold()) if args.trust is not None else None
            if args.trust is not None and tier is None:
                raise ValueError("invalid trust level")
            out_doc = stamp_fields(origin=args.origin, trust=tier)
        else:
            item = {"text": "probe", "origin": args.origin, "trust": "quarantined"}
            out_doc = verify_item(item, by=args.by)
        __import__("sys").stdout.write(json.dumps(out_doc, sort_keys=True) + "\n")
        return 0
    except ValueError as error:
        print(str(error), file=__import__("sys").stderr)
        return 2
if __name__ == "__main__":
    raise SystemExit(main())
