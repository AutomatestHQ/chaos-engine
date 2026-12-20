"""Dry-run preview of installer mutations: create, merge with backup path, skip.

Prints the diff before any file is written. Marker-only merge is supported.
"""
from __future__ import annotations
import base64
import hashlib
import json
from pathlib import Path
class DiffLine:
    """One planned mutation line: action, path, and optional backup."""
    def __init__(self, action: str, path: str, *, backup: str | None = None) -> None:
        self.action = action
        self.path = path
        self.backup = backup
    def __str__(self) -> str:
        if self.action == "merge" and self.backup:
            return f"merge {self.path} (backup {self.backup})"
        if self.action == "skip":
            return f"skip  {self.path}"
        return f"create {self.path}"
    def __repr__(self) -> str:  # pragma: no cover - debugging
        return f"DiffLine({self.action!r}, {self.path!r}, backup={self.backup!r})"
def diff_line(action: str, path: str | Path, *, backup: str | Path | None = None) -> DiffLine:
    """Build one dry-run diff line."""
    return DiffLine(action=str(action), path=str(path), backup=str(backup) if backup is not None else None)
def preview_diff(
    lines: list[DiffLine],
    *,
    dry_run: bool = True,
) -> str:
    """Render the dry-run diff. Empty when nothing changes."""
    if not dry_run:
        return ""
    if not lines:
        return "No changes: overlay already matches source.\n"
    out = ["Dry-run: no files will be written.\n", "Planned mutations:"]
    for line in lines:
        out.append(f"  {line}")
    out.append("")
    return "\n".join(out) + "\n"
def marker_merge_line(path: str | Path, marker_start: str, marker_end: str) -> DiffLine:
    """A marker-only merge: only the CHAOSENGINE marker region is merged."""
    return diff_line("merge", path, backup=f"{path}.backup")
STALE_UNINSTALL_PLAN = (
    "uninstall plan is stale; regenerate with uninstall --dry-run --scope project"
)
_ACTIVE_MARKERS = (b"chaos-engine", b"chaosengine", b"chaosengine-harness")
def _read_json(path: Path) -> object | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
def _image_bytes(project: Path, content: object) -> bytes | None:
    if content is None:
        return None
    if isinstance(content, dict):
        blob = content.get("blob")
        if isinstance(blob, str) and blob.startswith(".chaos-engine-state/backups/"):
            path = project / blob
            try:
                return path.read_bytes()
            except OSError:
                return b""
        return None
    if isinstance(content, str):
        try:
            return base64.b64decode(content, validate=True)
        except (ValueError, TypeError):
            return content.encode("utf-8")
    return None
def restored_leaves_chaosengine_active(body: bytes | None) -> bool:
    """True when restored bytes would still turn ChaosEngine on."""
    if not body:
        return False
    folded = body.lower()
    return any(marker in folded for marker in _ACTIVE_MARKERS)
def _escapes_project(project: Path, relative: str) -> bool:
    if relative.startswith(("/", "\\")) or ".." in Path(relative).parts:
        return True
    try:
        (project / relative).resolve().relative_to(project.resolve())
    except ValueError:
        return True
    return False
def _blob_refs(node: object, refs: set[str], depth: int = 0) -> None:
    if depth > 8:
        return
    if isinstance(node, dict):
        digest = node.get("sha256")
        blob = node.get("blob")
        if (
            isinstance(digest, str)
            and isinstance(blob, str)
            and len(digest) == 64
            and blob == f".chaos-engine-state/backups/{digest}"
        ):
            refs.add(blob)
        for value in node.values():
            _blob_refs(value, refs, depth + 1)
    elif isinstance(node, list):
        for item in node:
            _blob_refs(item, refs, depth + 1)
def snapshot_retained_blobs(project: Path) -> dict[str, bytes]:
    """Bytes of backup blobs still named by a retained receipt."""
    saved: dict[str, bytes] = {}
    for relative in retained_receipt_blobs(project):
        path = project / relative
        if path.is_file() and not path.is_symlink():
            saved[relative] = path.read_bytes()
    return saved
def release_uninstalled_blobs(project: Path, raw: bytes) -> None:
    """Delete blobs named by *raw* unless a retained receipt still names them."""
    refs: set[str] = set()
    try:
        parsed: object = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        parsed = None
    if parsed is not None:
        _blob_refs(parsed, refs)
    retained = retained_receipt_blobs(project)
    for relative in sorted(refs - retained):
        path = project / relative
        if path.is_file() and not path.is_symlink():
            path.unlink()
def restore_retained_blobs(project: Path, saved: dict[str, bytes]) -> None:
    """Put retained blobs back after uninstall deletes the live receipt's copies."""
    for relative, body in saved.items():
        path = project / relative
        if path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
def retained_receipt_blobs(project: Path) -> set[str]:
    """Blob paths named by historical receipts kept under ``.chaos-engine-state/receipts``."""
    refs: set[str] = set()
    root = project / ".chaos-engine-state" / "receipts"
    if not root.is_dir():
        return refs
    for path in sorted(root.glob("*.json")):
        if not path.is_file() or path.is_symlink():
            continue
        parsed = _read_json(path)
        if parsed is not None:
            _blob_refs(parsed, refs)
    return refs
def project_uninstall_plan(project: Path) -> dict[str, object]:
    """Read-only project uninstall plan. Dry-run and real uninstall both call this."""
    project = project.resolve()
    receipt_path = project / ".chaos-engine-hosts.json"
    parsed = _read_json(receipt_path) if receipt_path.is_file() and not receipt_path.is_symlink() else None
    before = parsed.get("before") if isinstance(parsed, dict) else None
    if not isinstance(before, dict):
        before = {}
    retained = retained_receipt_blobs(project)
    own_blobs: set[str] = set()
    if parsed is not None:
        _blob_refs(parsed, own_blobs)
    deletions: list[str] = []
    core = project / ".chaos-engine"
    if core.exists():
        deletions.append(".chaos-engine")
    if receipt_path.exists():
        deletions.append(".chaos-engine-hosts.json")
    for blob in sorted(own_blobs - retained):
        if (project / blob).is_file():
            deletions.append(blob)
    restores: list[dict[str, object]] = []
    outside: list[str] = []
    fingerprint_parts: list[bytes] = []
    try:
        fingerprint_parts.append(receipt_path.read_bytes() if receipt_path.is_file() else b"")
    except OSError:
        fingerprint_parts.append(b"")
    for relative in sorted(str(key) for key in before):
        raw_key = relative if relative in before else next(
            (key for key in before if str(key) == relative), relative
        )
        body = _image_bytes(project, before.get(raw_key))
        active = restored_leaves_chaosengine_active(body)
        row = {"path": relative, "chaosengine_still_active": active}
        restores.append(row)
        fingerprint_parts.append(relative.encode("utf-8") + b"\0" + (body or b""))
        if _escapes_project(project, relative):
            outside.append(relative)
    digest = hashlib.sha256(b"\n".join(fingerprint_parts)).hexdigest()
    return {
        "status": "dry-run",
        "scope": "project",
        "deletions": deletions,
        "restores": restores,
        "outside_writes": outside,
        "retained_blobs": sorted(own_blobs & retained),
        "fingerprint": digest,
    }
def refuse_stale_plan(project: Path, reviewed_fingerprint: str) -> dict[str, object]:
    """Stop when the tree no longer matches the reviewed plan."""
    plan = project_uninstall_plan(project)
    if str(plan["fingerprint"]) != str(reviewed_fingerprint):
        raise RuntimeError(STALE_UNINSTALL_PLAN)
    return plan
def render_uninstall_preview(plan: dict[str, object]) -> str:
    """Text preview: deletions, restores, outside writes, active-restore flags."""
    lines = [
        "Dry-run: no files will be written.",
        "scope: project",
        f"fingerprint: {plan.get('fingerprint')}",
        "Deletions:",
    ]
    deletions = plan.get("deletions") or []
    lines.extend(f"  delete {path}" for path in deletions)  # type: ignore[union-attr]
    if not deletions:
        lines.append("  (none)")
    lines.append("Restores:")
    restores = plan.get("restores") or []
    if not restores:
        lines.append("  (none)")
    for row in restores:  # type: ignore[union-attr]
        flag = " LEAVES_CHAOSENGINE_ACTIVE" if row.get("chaosengine_still_active") else ""
        lines.append(f"  restore {row.get('path')}{flag}")
    lines.append("Writes outside the project:")
    outside = plan.get("outside_writes") or []
    lines.extend(f"  write {path}" for path in outside)  # type: ignore[union-attr]
    if not outside:
        lines.append("  (none)")
    return "\n".join(lines) + "\n"
