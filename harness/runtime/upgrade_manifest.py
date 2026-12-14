"""Per-scope install manifests, idempotent merges, and upgrade reporting (#857)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

PROJECT_MANIFEST_RELATIVE = Path(".chaos-engine-state") / "install-manifest.json"
UPGRADE_REPORT_RELATIVE = Path(".chaos-engine-state") / "upgrade-report.md"
USER_MANIFEST_NAME = "user-install-manifest.json"
SCHEMA_VERSION = 1

_CE_FINGERPRINTS = (
    ".chaos-engine/",
    "chaos-engine",
    "chaosengine",
    "CHAOSENGINE",
    "tool.py",
    "launch.py",
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write *data* via temp file + fsync + os.replace so readers never see partial bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    try:
        with tmp.open("wb") as handle:
            handle.write(data)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def atomic_write_text(path: Path, text: str, *, encoding: str = "utf-8") -> None:
    atomic_write_bytes(path, text.encode(encoding))


def write_if_changed(path: Path, data: bytes) -> bool:
    """Write *data* atomically only when *path* differs. Preserves mtime on no-op."""
    if path.is_file() and not path.is_symlink():
        try:
            if path.read_bytes() == data:
                return False
        except OSError:
            pass
    atomic_write_bytes(path, data)
    return True


def parse_version_tuple(version: str | None) -> tuple[int, ...] | None:
    """Parse ``0.4.20261115.5`` or ``1.20261214.4`` into comparable integer tuples."""
    raw = str(version or "").strip().lstrip("vV")
    if not raw:
        return None
    parts = raw.split(".")
    if not parts or not all(part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def compare_versions(installed: str | None, requested: str | None) -> int | None:
    """Return -1 if installed < requested, 0 if equal, 1 if installed > requested, or None."""
    left = parse_version_tuple(installed)
    right = parse_version_tuple(requested)
    if left is None or right is None:
        return None
    if left < right:
        return -1
    if left > right:
        return 1
    return 0


def project_manifest_path(project: Path) -> Path:
    return Path(project) / PROJECT_MANIFEST_RELATIVE


def user_manifest_path(data_root: Path) -> Path:
    return Path(data_root) / USER_MANIFEST_NAME


def read_install_manifest(path: Path) -> dict[str, object] | None:
    if not path.is_file() or path.is_symlink():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(loaded, dict) or not isinstance(loaded.get("entries"), list):
        return None
    return loaded


def write_install_manifest(
    path: Path,
    *,
    scope: str,
    commit: str,
    version: str,
    entries: list[dict[str, object]],
) -> bool:
    doc = {
        "schemaVersion": SCHEMA_VERSION,
        "scope": scope,
        "commit": commit,
        "version": version,
        "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "entries": entries,
    }
    existing = read_install_manifest(path)
    if existing is not None:
        comparable_existing = {k: v for k, v in existing.items() if k != "updatedAt"}
        comparable_new = {k: v for k, v in doc.items() if k != "updatedAt"}
        if comparable_existing == comparable_new:
            return False
    atomic_write_text(path, json.dumps(doc, indent=2, sort_keys=True) + "\n")
    return True


def _detect_installed_version(root: Path) -> str:
    ver_file = root / "VERSION"
    if ver_file.is_file() and not ver_file.is_symlink():
        try:
            return ver_file.read_text(encoding="utf-8").strip()
        except OSError:
            pass
    return ""


def synthesize_legacy_manifest(
    project: Path | None,
    *,
    scope: str,
    home: Path | None = None,
    data_root: Path | None = None,
) -> dict[str, object] | None:
    """Build a baseline manifest from legacy receipts when install-manifest.json is absent."""
    if scope == "project" and project is not None:
        existing = read_install_manifest(project_manifest_path(project))
        if existing is not None:
            return existing
        entries: list[dict[str, object]] = []
        commit = ""
        version = _detect_installed_version(project / ".chaos-engine")
        core_manifest = project / ".chaos-engine" / "manifest.json"
        if core_manifest.is_file() and not core_manifest.is_symlink():
            try:
                core_doc = json.loads(core_manifest.read_text(encoding="utf-8"))
                src = core_doc.get("source") if isinstance(core_doc, dict) else None
                if isinstance(src, dict):
                    commit = str(src.get("commit") or "")
                files = core_doc.get("files") if isinstance(core_doc, dict) else None
                if isinstance(files, dict):
                    for rel, digest in sorted(files.items()):
                        if isinstance(rel, str) and isinstance(digest, str):
                            entries.append({
                                "path": f".chaos-engine/{rel}",
                                "scope": "project",
                                "kind": "owned-file",
                                "sha256": digest,
                                "ownerVersion": version,
                                "fragment": None,
                            })
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass
        hosts_receipt = project / ".chaos-engine-hosts.json"
        if hosts_receipt.is_file() and not hosts_receipt.is_symlink():
            try:
                hdoc = json.loads(hosts_receipt.read_text(encoding="utf-8"))
                commit = commit or str(hdoc.get("coreCommit") or "")
                after = hdoc.get("after") if isinstance(hdoc, dict) else None
                if isinstance(after, dict):
                    import base64

                    for rel, encoded in sorted(after.items()):
                        if not isinstance(rel, str) or not isinstance(encoded, str):
                            continue
                        try:
                            raw = base64.b64decode(encoded)
                        except ValueError:
                            continue
                        kind = "owned-file"
                        if rel in {"AGENTS.md", "CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md"}:
                            kind = "merged-block"
                        elif (
                            rel in {".gitignore", ".gitattributes", ".mcp.json", ".gemini/settings.json", ".codex/config.toml"}
                            or rel.endswith("hooks.json")
                            or rel.endswith("settings.json")
                            or rel.endswith("lifecycle.json")
                        ):
                            kind = "merged-entry"
                        entries.append({
                            "path": rel,
                            "scope": "project",
                            "kind": kind,
                            "sha256": sha256_bytes(raw),
                            "ownerVersion": version,
                            "fragment": None,
                        })
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass
        legacy_opencode = project / ".opencode" / "plugins" / "chaos-engine-receipt.js"
        if legacy_opencode.is_file() and not legacy_opencode.is_symlink():
            entries.append({
                "path": ".opencode/plugins/chaos-engine-receipt.js",
                "scope": "project",
                "kind": "owned-file",
                "sha256": sha256_file(legacy_opencode),
                "ownerVersion": version,
                "fragment": None,
            })
        if not entries and not (project / ".chaos-engine").is_dir():
            return None
        return {
            "schemaVersion": SCHEMA_VERSION,
            "scope": "project",
            "commit": commit,
            "version": version,
            "entries": entries,
            "synthesized": True,
        }

    if scope == "user" and data_root is not None:
        existing = read_install_manifest(user_manifest_path(data_root))
        if existing is not None:
            return existing
        receipt_path = data_root / "user-receipt.json"
        if not receipt_path.is_file() or receipt_path.is_symlink():
            return None
        entries = []
        commit = ""
        version = ""
        try:
            udoc = json.loads(receipt_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        if isinstance(udoc, dict):
            commit = str(udoc.get("commit") or "")
            if commit:
                version = _detect_installed_version(data_root / "payload" / commit)
            for item in udoc.get("files") or ():
                if not isinstance(item, dict) or not item.get("path"):
                    continue
                p_str = str(item["path"])
                p_obj = Path(p_str)
                kind = "owned-file"
                if p_obj.name in {"CLAUDE.md", "AGENTS.md", "AGENTS.override.md", "GEMINI.md", "copilot-instructions.md", "chaos-engine-user.md"}:
                    kind = "merged-block"
                elif p_obj.name in {"settings.json", "hooks.json"}:
                    kind = "merged-entry"
                digest = str(item.get("sha256") or "")
                if not digest and p_obj.is_file() and not p_obj.is_symlink():
                    try:
                        digest = sha256_file(p_obj)
                    except OSError:
                        digest = ""
                entries.append({
                    "path": p_str,
                    "scope": "user",
                    "kind": kind,
                    "sha256": digest,
                    "ownerVersion": version,
                    "fragment": None,
                })
        if home is not None:
            for legacy_rel in (
                ".grok/hooks/chaos-engine.json",
                ".copilot/hooks/chaos-engine.json",
                ".config/opencode/plugins/chaos-engine-user.js",
            ):
                lp = home / legacy_rel
                if lp.is_file() and not lp.is_symlink():
                    entries.append({
                        "path": str(lp),
                        "scope": "user",
                        "kind": "owned-file",
                        "sha256": sha256_file(lp),
                        "ownerVersion": version,
                        "fragment": None,
                    })
        return {
            "schemaVersion": SCHEMA_VERSION,
            "scope": "user",
            "commit": commit,
            "version": version,
            "entries": entries,
            "synthesized": True,
        }
    return None


@dataclass(frozen=True)
class ManifestDiff:
    added: tuple[str, ...]
    changed: tuple[str, ...]
    removed: tuple[str, ...]
    kept_edited: tuple[str, ...]
    unchanged: tuple[str, ...]


def diff_manifests(
    previous: dict[str, object] | None,
    desired_entries: list[dict[str, object]],
    *,
    root: Path | None = None,
    overwrite_edits: bool = False,
) -> ManifestDiff:
    """Compute added/changed/removed/kept_edited/unchanged between manifests."""
    prev_map: dict[str, dict[str, object]] = {}
    if isinstance(previous, dict):
        for item in previous.get("entries") or ():
            if isinstance(item, dict) and item.get("path"):
                prev_map[str(item["path"])] = item
    new_map: dict[str, dict[str, object]] = {
        str(item["path"]): item for item in desired_entries if item.get("path")
    }
    added: list[str] = []
    changed: list[str] = []
    removed: list[str] = []
    kept_edited: list[str] = []
    unchanged: list[str] = []

    for path_key, new_item in new_map.items():
        if path_key not in prev_map:
            added.append(path_key)
            continue
        old_item = prev_map[path_key]
        old_sha = str(old_item.get("sha256") or "")
        new_sha = str(new_item.get("sha256") or "")
        disk_path = (root / path_key) if (root is not None and not Path(path_key).is_absolute()) else Path(path_key)
        live_sha = ""
        if disk_path.is_file() and not disk_path.is_symlink():
            try:
                live_sha = sha256_file(disk_path)
            except OSError:
                live_sha = ""
        if (
            old_item.get("kind") == "owned-file"
            and old_sha
            and live_sha
            and live_sha != old_sha
            and live_sha != new_sha
            and not overwrite_edits
        ):
            kept_edited.append(path_key)
        elif new_sha and live_sha == new_sha:
            unchanged.append(path_key)
        elif old_sha and new_sha and old_sha == new_sha and not live_sha:
            changed.append(path_key)
        elif old_sha == new_sha and live_sha == old_sha:
            unchanged.append(path_key)
        else:
            changed.append(path_key)

    for path_key, old_item in prev_map.items():
        if path_key in new_map:
            continue
        old_sha = str(old_item.get("sha256") or "")
        disk_path = (root / path_key) if (root is not None and not Path(path_key).is_absolute()) else Path(path_key)
        if not disk_path.exists() and not disk_path.is_symlink():
            removed.append(path_key)
            continue
        if old_item.get("kind") == "owned-file" and disk_path.is_file() and not disk_path.is_symlink():
            try:
                live_sha = sha256_file(disk_path)
            except OSError:
                live_sha = ""
            if old_sha and live_sha != old_sha:
                kept_edited.append(path_key)
                continue
        removed.append(path_key)

    return ManifestDiff(
        added=tuple(sorted(added)),
        changed=tuple(sorted(changed)),
        removed=tuple(sorted(removed)),
        kept_edited=tuple(sorted(kept_edited)),
        unchanged=tuple(sorted(unchanged)),
    )


def _find_marker_spans(text: str, start_marker: str, end_marker: str) -> list[tuple[int, int]] | None:
    spans: list[tuple[int, int]] = []
    pos = 0
    while True:
        begin = text.find(start_marker, pos)
        if begin == -1:
            if text.find(end_marker, pos) != -1:
                return None
            break
        end = text.find(end_marker, begin + len(start_marker))
        if end == -1:
            return None
        next_begin = text.find(start_marker, begin + len(start_marker))
        if next_begin != -1 and next_begin < end:
            return None
        span_end = end + len(end_marker)
        if span_end < len(text) and text[span_end] == "\n":
            span_end += 1
        spans.append((begin, span_end))
        pos = span_end
    return spans


def _is_ce_owned_block(interior: str, *, recorded_fragment: str | None = None) -> bool:
    if recorded_fragment is not None and interior == recorded_fragment:
        return True
    lower = interior.casefold()
    return any(token.casefold() in lower for token in _CE_FINGERPRINTS)


def _insert_top(existing: str, block: str) -> str:
    bom = "\ufeff" if existing.startswith("\ufeff") else ""
    body = existing[len(bom) :]
    front_matter = ""
    if body.startswith("---\n") or body.startswith("---\r\n"):
        lines = body.splitlines(keepends=True)
        for index in range(1, len(lines)):
            if lines[index].strip() == "---":
                front_matter = "".join(lines[: index + 1])
                body = "".join(lines[index + 1 :])
                break
    prefix = bom + front_matter
    if prefix and not prefix.endswith("\n"):
        prefix += "\n"
    normalized = block if block.endswith("\n") else block + "\n"
    rest = body.lstrip("\r\n")
    if rest:
        return prefix + normalized + "\n" + rest
    return prefix + normalized


@dataclass(frozen=True)
class MarkerMergeResult:
    content: bytes
    status: str  # unchanged | updated | healed | kept_edited | handoff
    healed_duplicates: int = 0
    handoff_reason: str | None = None


def merge_marker_block_idempotent(
    before: bytes | None,
    instruction: str,
    *,
    start_marker: str,
    end_marker: str,
    recorded_fragment: str | None = None,
    placement: str = "top",
    keep_edits: bool = True,
) -> MarkerMergeResult:
    """Idempotently merge one CE marker block, healing duplicate CE pairs and preserving user edits."""
    original = b"" if before is None else before
    try:
        existing = original.decode("utf-8")
    except UnicodeDecodeError:
        return MarkerMergeResult(original, "handoff", handoff_reason="file is not valid UTF-8")

    desired = instruction if instruction.endswith("\n") else instruction + "\n"
    spans = _find_marker_spans(existing, start_marker, end_marker)
    if spans is None:
        return MarkerMergeResult(original, "handoff", handoff_reason="marker count is not balanced")
    if not spans:
        if placement == "bottom":
            sep = "\n" if existing and not existing.endswith("\n") else ""
            out = (existing + sep + desired).encode("utf-8")
        else:
            out = _insert_top(existing, desired).encode("utf-8")
        return MarkerMergeResult(out, "unchanged" if out == original else "updated")

    if len(spans) > 1:
        for begin, span_end in spans:
            if not _is_ce_owned_block(existing[begin:span_end], recorded_fragment=recorded_fragment):
                return MarkerMergeResult(
                    original,
                    "handoff",
                    handoff_reason="multiple marker pairs include non-ChaosEngine content",
                )
        rebuilt_parts: list[str] = []
        cursor = 0
        for idx, (begin, span_end) in enumerate(spans):
            rebuilt_parts.append(existing[cursor:begin])
            if idx == 0:
                rebuilt_parts.append(desired)
            cursor = span_end
        rebuilt_parts.append(existing[cursor:])
        out = "".join(rebuilt_parts).encode("utf-8")
        return MarkerMergeResult(out, "healed", healed_duplicates=len(spans) - 1)

    begin, span_end = spans[0]
    current_block = existing[begin:span_end]
    if not _is_ce_owned_block(current_block, recorded_fragment=recorded_fragment):
        return MarkerMergeResult(
            original,
            "handoff",
            handoff_reason="markers exist but the interior is not a ChaosEngine block",
        )
    if (
        recorded_fragment is not None
        and current_block.strip() != recorded_fragment.strip()
        and current_block.strip() != desired.strip()
        and keep_edits
    ):
        return MarkerMergeResult(original, "kept_edited")

    if placement == "bottom":
        out_text = existing[:begin] + desired + existing[span_end:]
    else:
        remainder = existing[:begin] + existing[span_end:]
        out_text = _insert_top(remainder, desired)
    out = out_text.encode("utf-8")
    if out == original:
        return MarkerMergeResult(original, "unchanged")
    return MarkerMergeResult(out, "updated")


def merge_ignore_lines_idempotent(
    before: bytes | None,
    desired_block: str,
    *,
    start_marker: str,
    end_marker: str,
    owned_lines: tuple[str, ...] = (),
) -> tuple[bytes, str]:
    """Deduplicate managed ignore lines and ensure exactly one managed block."""
    original = b"" if before is None else before
    try:
        existing = original.decode("utf-8")
    except UnicodeDecodeError:
        return original, "unchanged"
    desired = desired_block if desired_block.endswith("\n") else desired_block + "\n"
    spans = _find_marker_spans(existing, start_marker, end_marker)
    healed = 0
    if spans:
        parts: list[str] = []
        cursor = 0
        for begin, span_end in spans:
            parts.append(existing[cursor:begin])
            cursor = span_end
        parts.append(existing[cursor:])
        cleaned = "".join(parts)
        healed = max(0, len(spans) - 1)
    else:
        cleaned = existing

    owned_set = {line.strip() for line in owned_lines if line.strip()}
    if owned_set:
        kept_lines = [
            line
            for line in cleaned.splitlines(keepends=True)
            if line.strip() not in owned_set
        ]
        cleaned = "".join(kept_lines)

    cleaned_stripped = cleaned.rstrip("\r\n")
    out_text = f"{cleaned_stripped}\n{desired}" if cleaned_stripped else desired
    out = out_text.encode("utf-8")
    if out == original:
        return original, "unchanged"
    return out, "healed" if healed else "updated"


def _detect_json_indent(text: str) -> int | str:
    for line in text.splitlines():
        if line.startswith("\t"):
            return "\t"
        match = re.match(r"^( +)\"[^\"]+\"", line)
        if match:
            return len(match.group(1))
    return 2


def _strip_ce_from_handler_list(
    items: list[object],
    *,
    recorded_commands: frozenset[str],
    is_ce_command,
) -> tuple[list[object], int]:
    """Remove only CE entries inside nested hook groups, keeping foreign handlers in the same group."""
    kept: list[object] = []
    removed = 0
    for item in items:
        if isinstance(item, str):
            if item in recorded_commands or is_ce_command(item):
                removed += 1
                continue
            kept.append(item)
            continue
        if not isinstance(item, dict):
            kept.append(item)
            continue
        nested = item.get("hooks")
        if isinstance(nested, list):
            new_nested: list[object] = []
            for sub in nested:
                if isinstance(sub, dict):
                    cmd = next(
                        (
                            sub.get(k)
                            for k in ("command", "bash", "powershell")
                            if isinstance(sub.get(k), str)
                        ),
                        None,
                    )
                    if isinstance(cmd, str) and (cmd in recorded_commands or is_ce_command(cmd)):
                        removed += 1
                        continue
                new_nested.append(sub)
            if new_nested:
                updated_group = dict(item)
                updated_group["hooks"] = new_nested
                kept.append(updated_group)
            elif not nested:
                kept.append(item)
            continue
        cmd = next(
            (
                item.get(k)
                for k in ("command", "bash", "powershell")
                if isinstance(item.get(k), str)
            ),
            None,
        )
        if isinstance(cmd, str) and (cmd in recorded_commands or is_ce_command(cmd)):
            removed += 1
            continue
        kept.append(item)
    return kept, removed


def merge_json_hooks_preserving_format(
    path: Path,
    *,
    desired_by_event: dict[str, list[dict[str, object]]],
    is_ce_command,
    recorded_commands: tuple[str, ...] = (),
    top_defaults: dict[str, object] | None = None,
) -> tuple[bytes, bool]:
    """Merge hook events preserving key order, indent, and foreign handlers in shared groups.

    Raises ValueError on unparsable JSON (never silently no-ops).
    Returns ``(new_bytes, changed)`` where ``changed`` is False when already up-to-date.
    """
    original = b""
    document: dict[str, object] = {}
    indent: int | str = 2
    if path.is_file() and not path.is_symlink():
        original = path.read_bytes()
        try:
            text = original.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError(f"Unparsable JSON in {path}: invalid UTF-8") from error
        if text.strip():
            try:
                loaded = json.loads(text)
            except json.JSONDecodeError as error:
                raise ValueError(f"Unparsable JSON in {path}: {error.msg}") from error
            if not isinstance(loaded, dict):
                raise ValueError(f"Unparsable JSON in {path}: top-level value must be an object")
            document = loaded
            indent = _detect_json_indent(text)

    if top_defaults:
        for key, value in top_defaults.items():
            document.setdefault(key, value)
    hooks = document.get("hooks")
    if hooks is None:
        hooks = {}
        document["hooks"] = hooks
    if not isinstance(hooks, dict):
        raise ValueError(f"Unparsable JSON in {path}: 'hooks' must be an object")

    cmd_set = frozenset(recorded_commands)
    already_exact = bool(original)
    for event_name, desired_entries in desired_by_event.items():
        current_list = hooks.get(event_name)
        if current_list is None:
            current_list = []
            hooks[event_name] = current_list
            already_exact = False
        if not isinstance(current_list, list):
            continue
        stripped, removed = _strip_ce_from_handler_list(
            current_list,
            recorded_commands=cmd_set,
            is_ce_command=is_ce_command,
        )
        desired_tail = list(desired_entries)
        if removed == len(desired_tail) and len(current_list) == len(stripped) + len(desired_tail):
            existing_ce = [item for item in current_list if item not in stripped]
            if existing_ce != desired_tail:
                already_exact = False
        else:
            already_exact = False
        hooks[event_name] = [*stripped, *desired_tail]

    if already_exact:
        return original, False
    serialized = (json.dumps(document, indent=indent, sort_keys=False) + "\n").encode("utf-8")
    if serialized == original:
        return original, False
    return serialized, True


def strip_json_hooks_preserving_format(
    path: Path,
    *,
    is_ce_command,
    recorded_commands: tuple[str, ...] = (),
) -> tuple[bytes, bool]:
    """Remove only CE hook handlers from *path* without disturbing foreign handlers or formatting."""
    if not path.is_file() or path.is_symlink():
        return b"", False
    original = path.read_bytes()
    try:
        text = original.decode("utf-8")
        loaded = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Unparsable JSON in {path}: {error}") from error
    if not isinstance(loaded, dict) or not isinstance(loaded.get("hooks"), dict):
        return original, False
    indent = _detect_json_indent(text)
    cmd_set = frozenset(recorded_commands)
    total_removed = 0
    hooks = loaded["hooks"]
    for event_name, entries in list(hooks.items()):
        if not isinstance(entries, list):
            continue
        stripped, removed = _strip_ce_from_handler_list(
            entries,
            recorded_commands=cmd_set,
            is_ce_command=is_ce_command,
        )
        if removed:
            total_removed += removed
            hooks[event_name] = stripped
    if not total_removed:
        return original, False
    serialized = (json.dumps(loaded, indent=indent, sort_keys=False) + "\n").encode("utf-8")
    return serialized, serialized != original


def write_upgrade_report(
    project: Path | None,
    *,
    state_root: Path | None = None,
    from_version: str = "",
    to_version: str = "",
    from_commit: str = "",
    to_commit: str = "",
    diff: ManifestDiff | None = None,
    kept_edited: list[str] | tuple[str, ...] = (),
    healed: list[str] | tuple[str, ...] = (),
    handoffs: list[str] | tuple[str, ...] = (),
    retired_removed: list[str] | tuple[str, ...] = (),
) -> Path:
    """Write ``.chaos-engine-state/upgrade-report.md`` (or user state report)."""
    if state_root is not None:
        report_path = Path(state_root) / "upgrade-report.md"
    elif project is not None:
        report_path = Path(project) / UPGRADE_REPORT_RELATIVE
    else:
        from runtime.user_paths import state_dir

        report_path = state_dir() / "upgrade-report.md"

    lines = [
        "# ChaosEngine Upgrade Report",
        "",
        f"- Transition: `{from_version or from_commit[:12] or 'fresh'}` -> `{to_version or to_commit[:12] or 'current'}`",
    ]
    if diff is not None:
        lines.append(
            f"- Summary: add {len(diff.added)} · change {len(diff.changed)} · "
            f"remove {len(diff.removed)} · keep {len(diff.kept_edited)} edited · unchanged {len(diff.unchanged)}"
        )
    all_kept = sorted(set(kept_edited) | (set(diff.kept_edited) if diff is not None else set()))
    if all_kept:
        lines.extend(["", "## Kept user-edited files", *[f"- `{p}`" for p in all_kept]])
    if retired_removed:
        lines.extend(["", "## Removed retired files", *[f"- `{p}`" for p in sorted(set(retired_removed))]])
    if healed:
        lines.extend(["", "## Healed duplicates", *[f"- {item}" for item in healed]])
    if handoffs:
        lines.extend(["", "## Merge handoffs", *[f"- `{p}`" for p in handoffs]])
    lines.append("")
    atomic_write_text(report_path, "\n".join(lines))
    return report_path


def prune_unselected_user_files(
    records: list[dict[str, object]],
    prev_entry_map: dict[str, dict[str, object]],
    *,
    keep_edits: bool,
    kept_edited: list[str],
) -> None:
    """Remove unselected user host files when unmodified; keep and report edited ones (U6)."""
    active_paths = {str(item["path"]) for item in records}
    for p_str, old_row in prev_entry_map.items():
        if p_str in active_paths:
            continue
        p_obj = Path(p_str)
        if not p_obj.is_file() or p_obj.is_symlink() or old_row.get("kind") != "owned-file":
            continue
        old_sha = str(old_row.get("sha256") or "")
        try:
            live_sha = sha256_file(p_obj)
        except OSError:
            live_sha = ""
        if old_sha and live_sha != old_sha and keep_edits:
            kept_edited.append(p_str)
            records.append({"path": p_str, "existed": True, "sha256": live_sha, "keptEdited": True})
        else:
            p_obj.unlink()


def record_user_manifest_and_report(
    *,
    data_root: Path,
    project: Path,
    state_root: Path,
    commit: str,
    previous_commit: str,
    version_str: str,
    records: list[dict[str, object]],
    kept_edited: list[str],
    healed: list[str],
) -> None:
    """Persist user-install-manifest.json and upgrade-report.md if edits/heals occurred."""
    manifest_entries: list[dict[str, object]] = []
    for item in records:
        p_str = str(item.get("path") or "")
        if not p_str:
            continue
        p_obj = Path(p_str)
        kind = "owned-file"
        if item.get("fragment") is not None:
            kind = "merged-block"
        elif p_obj.name in {"settings.json", "hooks.json"}:
            kind = "merged-entry"
        manifest_entries.append({
            "path": p_str,
            "scope": "user",
            "kind": kind,
            "sha256": str(item.get("sha256") or (sha256_file(p_obj) if p_obj.is_file() else "")),
            "ownerVersion": version_str,
            "fragment": item.get("fragment"),
        })
    write_install_manifest(
        user_manifest_path(data_root),
        scope="user",
        commit=commit,
        version=version_str,
        entries=manifest_entries,
    )
    if kept_edited or healed:
        has_proj = (Path(project) / ".chaos-engine").is_dir()
        write_upgrade_report(
            project if has_proj else None,
            state_root=None if has_proj else state_root,
            from_commit=previous_commit,
            to_commit=commit,
            to_version=version_str,
            kept_edited=kept_edited,
            healed=healed,
        )


def restore_user_files_on_uninstall(
    files: list[dict[str, object]],
    *,
    start_marker: str,
    end_marker: str,
    user_skill: str,
    is_ce_command,
) -> None:
    """Strip CE blocks/hooks on uninstall without clobbering user edits made since install."""
    import base64

    for item in files:
        path = Path(str(item["path"]))
        if not path.is_file() and not path.is_symlink():
            continue
        if item.get("fragment") is not None:
            res = merge_marker_block_idempotent(
                path.read_bytes(),
                "",
                start_marker=start_marker,
                end_marker=end_marker,
                recorded_fragment=str(item["fragment"]),
                keep_edits=False,
            )
            cleaned = res.content.decode("utf-8").replace(start_marker, "").replace(end_marker, "").strip("\n")
            if cleaned:
                atomic_write_text(path, cleaned + "\n")
            elif not item.get("existed"):
                path.unlink()
            continue
        if path.name in {"settings.json", "hooks.json"} and item.get("existed"):
            if path.parent.name == "config" and path.name == "hooks.json":
                try:
                    raw_text = path.read_text(encoding="utf-8")
                    doc = json.loads(raw_text)
                    if isinstance(doc, dict) and user_skill in doc:
                        indent = _detect_json_indent(raw_text)
                        del doc[user_skill]
                        atomic_write_text(path, json.dumps(doc, indent=indent, sort_keys=False) + "\n")
                        continue
                except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                    pass
            try:
                stripped, changed = strip_json_hooks_preserving_format(path, is_ce_command=is_ce_command)
                if changed:
                    atomic_write_bytes(path, stripped)
                continue
            except ValueError:
                pass
        if item.get("existed") and item.get("pre_b64"):
            atomic_write_bytes(path, base64.b64decode(str(item["pre_b64"])))
        elif path.is_file() and not path.is_symlink():
            path.unlink()

