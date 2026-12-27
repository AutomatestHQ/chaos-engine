"""Per-scope install manifests, idempotent merges, and upgrade reporting (#857)."""
from __future__ import annotations
import base64
import hashlib
import json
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
    from runtime import atomic_io
    atomic_io.atomic_write_bytes(path, data)
def atomic_write_text(path: Path, text: str, *, encoding: str = "utf-8") -> None:
    atomic_write_bytes(path, text.encode(encoding))
def write_if_changed(path: Path, data: bytes) -> bool:
    """Write *data* atomically only when *path* differs. Preserves mtime on no-op."""
    if path.is_file() and not path.is_symlink():
        try:
            if path.read_bytes() == data: return False
        except OSError: pass
    atomic_write_bytes(path, data); return True
def parse_version_tuple(version: str | None) -> tuple[int, ...] | None:
    """Parse ``0.4.20261115.5`` or ``2.20261214.4`` into comparable integer tuples."""
    raw = str(version or "").strip().lstrip("vV")
    parts = raw.split(".") if raw else []
    if not (parts and all(p.isascii() and p.isdigit() for p in parts)):
        return None
    nums = tuple(int(p) for p in parts)
    if len(nums) == 4 and 1 <= nums[1] <= 4 and len(parts[2]) == 8:
        return (nums[0], nums[2], nums[3])
    if len(nums) in {3, 4} and len(parts[0]) == 4 and len(parts[1]) == 2 and len(parts[2]) == 2:
        return (0, int(parts[0] + parts[1] + parts[2]), nums[3] if len(nums) == 4 else 0)
    return nums
def compare_versions(installed: str | None, requested: str | None) -> int | None:
    """Return -1 if installed < requested, 0 if equal, 1 if installed > requested, or None."""
    left, right = parse_version_tuple(installed), parse_version_tuple(requested)
    if left is None or right is None: return None
    return -1 if left < right else (1 if left > right else 0)
def project_manifest_path(project: Path) -> Path:
    return Path(project) / PROJECT_MANIFEST_RELATIVE
def user_manifest_path(data_root: Path) -> Path:
    return Path(data_root) / USER_MANIFEST_NAME
def read_install_manifest(path: Path) -> dict[str, object] | None:
    if not path.is_file() or path.is_symlink(): return None
    try: loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError): return None
    return loaded if isinstance(loaded, dict) and isinstance(loaded.get("entries"), list) else None
def write_install_manifest(path: Path, *, scope: str, commit: str, version: str, entries: list[dict[str, object]]) -> bool:
    doc = {"schemaVersion": SCHEMA_VERSION, "scope": scope, "commit": commit, "version": version, "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "entries": entries}
    existing = read_install_manifest(path)
    if existing is not None and {k: v for k, v in existing.items() if k != "updatedAt"} == {k: v for k, v in doc.items() if k != "updatedAt"}:
        return False
    atomic_write_text(path, json.dumps(doc, indent=2, sort_keys=True) + "\n")
    return True
def _detect_installed_version(root: Path) -> str:
    mf = root / "manifest.json"
    if mf.is_file() and not mf.is_symlink():
        try:
            doc = json.loads(mf.read_text(encoding="utf-8"))
            src = doc.get("source") if isinstance(doc, dict) else None
            ver = src.get("version") if isinstance(src, dict) else None
            if isinstance(ver, str) and ver.strip():
                return ver.strip()
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass
    vf = root / "VERSION"
    if vf.is_file() and not vf.is_symlink():
        try: return vf.read_text(encoding="utf-8").strip()
        except OSError: pass
    return ""
def _m_entry(path: str, scope: str, kind: str, sha: str, version: str) -> dict[str, object]:
    return {"path": path, "scope": scope, "kind": kind, "sha256": sha, "ownerVersion": version, "fragment": None}
def synthesize_legacy_manifest(project: Path | None, *, scope: str, home: Path | None = None, data_root: Path | None = None) -> dict[str, object] | None:
    """Build a baseline manifest from legacy receipts when install-manifest.json is absent."""
    if scope == "project" and project is not None:
        if (existing := read_install_manifest(project_manifest_path(project))) is not None: return existing
        entries, commit, version = [], "", _detect_installed_version(project / ".chaos-engine")
        cm = project / ".chaos-engine" / "manifest.json"
        if cm.is_file() and not cm.is_symlink():
            try:
                cdoc = json.loads(cm.read_text(encoding="utf-8"))
                src = cdoc.get("source") if isinstance(cdoc, dict) else None
                if isinstance(src, dict): commit = str(src.get("commit") or "")
                for rel, digest in sorted((cdoc.get("files") if isinstance(cdoc, dict) and isinstance(cdoc.get("files"), dict) else {}).items()):
                    if isinstance(rel, str) and isinstance(digest, str): entries.append(_m_entry(f".chaos-engine/{rel}", "project", "owned-file", digest, version))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError): pass
        hr = project / ".chaos-engine-hosts.json"
        if hr.is_file() and not hr.is_symlink():
            try:
                hdoc = json.loads(hr.read_text(encoding="utf-8"))
                commit = commit or str(hdoc.get("coreCommit") or "")
                for rel, encoded in sorted((hdoc.get("after") if isinstance(hdoc, dict) and isinstance(hdoc.get("after"), dict) else {}).items()):
                    if not isinstance(rel, str) or not isinstance(encoded, str): continue
                    try: raw = base64.b64decode(encoded)
                    except ValueError: continue
                    kind = "merged-block" if rel in {"AGENTS.md", "CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md"} else (
                        "merged-entry" if rel in {".gitignore", ".gitattributes", ".mcp.json", ".gemini/settings.json", ".codex/config.toml"} or rel.endswith(("hooks.json", "settings.json", "lifecycle.json")) else "owned-file"
                    )
                    entries.append(_m_entry(rel, "project", kind, sha256_bytes(raw), version))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError): pass
        leg = project / ".opencode" / "plugins" / "chaos-engine-receipt.js"
        if leg.is_file() and not leg.is_symlink(): entries.append(_m_entry(".opencode/plugins/chaos-engine-receipt.js", "project", "owned-file", sha256_file(leg), version))
        return None if (not entries and not (project / ".chaos-engine").is_dir()) else {"schemaVersion": SCHEMA_VERSION, "scope": "project", "commit": commit, "version": version, "entries": entries, "synthesized": True}
    if scope == "user" and data_root is not None:
        if (existing := read_install_manifest(user_manifest_path(data_root))) is not None: return existing
        rp = data_root / "user-receipt.json"
        if not rp.is_file() or rp.is_symlink(): return None
        try: udoc = json.loads(rp.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError): return None
        entries, commit, version = [], (str(udoc.get("commit") or "") if isinstance(udoc, dict) else ""), ""
        if commit: version = _detect_installed_version(data_root / "payload" / commit)
        for item in (udoc.get("files") if isinstance(udoc, dict) else None) or ():
            if not isinstance(item, dict) or not item.get("path"): continue
            p_str, p_obj = str(item["path"]), Path(str(item["path"]))
            kind = "merged-block" if p_obj.name in {"CLAUDE.md", "AGENTS.md", "AGENTS.override.md", "GEMINI.md", "copilot-instructions.md", "chaos-engine-user.md"} else ("merged-entry" if p_obj.name in {"settings.json", "hooks.json"} else "owned-file")
            digest = str(item.get("sha256") or "")
            if not digest and p_obj.is_file() and not p_obj.is_symlink():
                try: digest = sha256_file(p_obj)
                except OSError: digest = ""
            entries.append(_m_entry(p_str, "user", kind, digest, version))
        if home is not None:
            for lrel in (".grok/hooks/chaos-engine.json", ".copilot/hooks/chaos-engine.json", ".config/opencode/plugins/chaos-engine-user.js"):
                lp = home / lrel
                if lp.is_file() and not lp.is_symlink(): entries.append(_m_entry(str(lp), "user", "owned-file", sha256_file(lp), version))
        return {"schemaVersion": SCHEMA_VERSION, "scope": "user", "commit": commit, "version": version, "entries": entries, "synthesized": True}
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
    prev_map = {str(i["path"]): i for i in (previous.get("entries") or () if isinstance(previous, dict) else ()) if isinstance(i, dict) and i.get("path")}
    new_map = {str(i["path"]): i for i in desired_entries if i.get("path")}
    added, changed, removed, kept_edited, unchanged = [], [], [], [], []
    for path_key, new_item in new_map.items():
        if path_key not in prev_map:
            added.append(path_key); continue
        old_item, old_sha, new_sha = prev_map[path_key], str(prev_map[path_key].get("sha256") or ""), str(new_item.get("sha256") or "")
        disk_path = (root / path_key) if (root is not None and not Path(path_key).is_absolute()) else Path(path_key)
        live_sha = ""
        if disk_path.is_file() and not disk_path.is_symlink():
            try: live_sha = sha256_file(disk_path)
            except OSError: pass
        if old_item.get("kind") == "owned-file" and old_sha and live_sha and live_sha != old_sha and live_sha != new_sha and not overwrite_edits:
            kept_edited.append(path_key)
        elif (new_sha and live_sha == new_sha) or (old_sha == new_sha and live_sha == old_sha):
            unchanged.append(path_key)
        else:
            changed.append(path_key)
    for path_key, old_item in prev_map.items():
        if path_key in new_map:
            continue
        old_sha = str(old_item.get("sha256") or "")
        disk_path = (root / path_key) if (root is not None and not Path(path_key).is_absolute()) else Path(path_key)
        if not disk_path.exists() and not disk_path.is_symlink():
            removed.append(path_key); continue
        if old_item.get("kind") == "owned-file" and disk_path.is_file() and not disk_path.is_symlink():
            try: live_sha = sha256_file(disk_path)
            except OSError: live_sha = ""
            if old_sha and live_sha != old_sha:
                kept_edited.append(path_key); continue
        removed.append(path_key)
    return ManifestDiff(added=tuple(sorted(added)), changed=tuple(sorted(changed)), removed=tuple(sorted(removed)), kept_edited=tuple(sorted(kept_edited)), unchanged=tuple(sorted(unchanged)))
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
                return MarkerMergeResult(original, "handoff", handoff_reason="multiple marker pairs include non-ChaosEngine content")
        rebuilt_parts, cursor = [], 0
        for idx, (begin, span_end) in enumerate(spans):
            rebuilt_parts.append(existing[cursor:begin])
            if idx == 0: rebuilt_parts.append(desired)
            cursor = span_end
        rebuilt_parts.append(existing[cursor:])
        return MarkerMergeResult("".join(rebuilt_parts).encode("utf-8"), "healed", healed_duplicates=len(spans) - 1)
    begin, span_end = spans[0]
    current_block = existing[begin:span_end]
    if not _is_ce_owned_block(current_block, recorded_fragment=recorded_fragment):
        return MarkerMergeResult(original, "handoff", handoff_reason="markers exist but the interior is not a ChaosEngine block")
    if recorded_fragment is not None and current_block.strip() != recorded_fragment.strip() and current_block.strip() != desired.strip() and keep_edits:
        return MarkerMergeResult(original, "kept_edited")
    out_text = (existing[:begin] + desired + existing[span_end:]) if placement == "bottom" else _insert_top(existing[:begin] + existing[span_end:], desired)
    out = out_text.encode("utf-8")
    return MarkerMergeResult(original, "unchanged") if out == original else MarkerMergeResult(out, "updated")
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
def _entry_cmd(entry: dict) -> str | None:
    return next((entry.get(k) for k in ("command", "bash", "powershell") if isinstance(entry.get(k), str)), None)
def _strip_ce_from_handler_list(items: list[object], *, recorded_commands: frozenset[str], is_ce_command) -> tuple[list[object], int]:
    """Remove only CE entries inside nested hook groups, keeping foreign handlers in the same group."""
    kept: list[object] = []
    removed = 0
    for item in items:
        if isinstance(item, str):
            if item in recorded_commands or is_ce_command(item):
                removed += 1; continue
            kept.append(item); continue
        if not isinstance(item, dict):
            kept.append(item); continue
        nested = item.get("hooks")
        if isinstance(nested, list):
            new_nested: list[object] = []
            for sub in nested:
                cmd = _entry_cmd(sub) if isinstance(sub, dict) else None
                if isinstance(cmd, str) and (cmd in recorded_commands or is_ce_command(cmd)):
                    removed += 1; continue
                new_nested.append(sub)
            if new_nested:
                kept.append({**item, "hooks": new_nested})
            elif not nested:
                kept.append(item)
            continue
        cmd = _entry_cmd(item)
        if isinstance(cmd, str) and (cmd in recorded_commands or is_ce_command(cmd)):
            removed += 1; continue
        kept.append(item)
    return kept, removed
def merge_json_hooks_preserving_format(path: Path, *, desired_by_event: dict[str, list[dict[str, object]]], is_ce_command, recorded_commands: tuple[str, ...] = (), top_defaults: dict[str, object] | None = None) -> tuple[bytes, bool]:
    """Merge hook events preserving key order, indent, and foreign handlers in shared groups."""
    original, document, indent = b"", {}, 2
    if path.is_file() and not path.is_symlink():
        original = path.read_bytes()
        try: text = original.decode("utf-8")
        except UnicodeDecodeError as error: raise ValueError(f"Unparsable JSON in {path}: invalid UTF-8") from error
        if text.strip():
            try: loaded = json.loads(text)
            except json.JSONDecodeError as error: raise ValueError(f"Unparsable JSON in {path}: {error.msg}") from error
            if not isinstance(loaded, dict): raise ValueError(f"Unparsable JSON in {path}: top-level value must be an object")
            document, indent = loaded, _detect_json_indent(text)
    for key, value in (top_defaults or {}).items():
        document.setdefault(key, value)
    hooks = document.setdefault("hooks", {})
    if not isinstance(hooks, dict): raise ValueError(f"Unparsable JSON in {path}: 'hooks' must be an object")
    cmd_set, already_exact = frozenset(recorded_commands), bool(original)
    for event_name, desired_entries in desired_by_event.items():
        current_list = hooks.get(event_name)
        if current_list is None:
            current_list = hooks[event_name] = []
            already_exact = False
        if not isinstance(current_list, list): continue
        stripped, removed = _strip_ce_from_handler_list(current_list, recorded_commands=cmd_set, is_ce_command=is_ce_command)
        desired_tail = list(desired_entries)
        if removed == len(desired_tail) and len(current_list) == len(stripped) + len(desired_tail):
            if [item for item in current_list if item not in stripped] != desired_tail: already_exact = False
        else:
            already_exact = False
        hooks[event_name] = [*stripped, *desired_tail]
    if already_exact: return original, False
    serialized = (json.dumps(document, indent=indent, sort_keys=False) + "\n").encode("utf-8")
    return (original, False) if serialized == original else (serialized, True)
def strip_json_hooks_preserving_format(path: Path, *, is_ce_command, recorded_commands: tuple[str, ...] = ()) -> tuple[bytes, bool]:
    """Remove only CE hook handlers from *path* without disturbing foreign handlers or formatting."""
    if not path.is_file() or path.is_symlink(): return b"", False
    original = path.read_bytes()
    try:
        text = original.decode("utf-8")
        loaded = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Unparsable JSON in {path}: {error}") from error
    if not isinstance(loaded, dict) or not isinstance(loaded.get("hooks"), dict): return original, False
    indent, cmd_set, total_removed, hooks = _detect_json_indent(text), frozenset(recorded_commands), 0, loaded["hooks"]
    for event_name, entries in list(hooks.items()):
        if isinstance(entries, list):
            stripped, removed = _strip_ce_from_handler_list(entries, recorded_commands=cmd_set, is_ce_command=is_ce_command)
            if removed:
                total_removed += removed; hooks[event_name] = stripped
    if not total_removed: return original, False
    serialized = (json.dumps(loaded, indent=indent, sort_keys=False) + "\n").encode("utf-8")
    return serialized, serialized != original
def write_upgrade_report(project: Path | None, *, state_root: Path | None = None, from_version: str = "", to_version: str = "", from_commit: str = "", to_commit: str = "", diff: ManifestDiff | None = None, kept_edited: list[str] | tuple[str, ...] = (), healed: list[str] | tuple[str, ...] = (), handoffs: list[str] | tuple[str, ...] = (), retired_removed: list[str] | tuple[str, ...] = ()) -> Path:
    """Write ``.chaos-engine-state/upgrade-report.md`` (or user state report)."""
    if state_root is not None: report_path = Path(state_root) / "upgrade-report.md"
    elif project is not None: report_path = Path(project) / UPGRADE_REPORT_RELATIVE
    else:
        from runtime.user_paths import state_dir
        report_path = state_dir() / "upgrade-report.md"
    lines = ["# ChaosEngine Upgrade Report", "", f"- Transition: `{from_version or from_commit[:12] or 'fresh'}` -> `{to_version or to_commit[:12] or 'current'}`"]
    if diff is not None:
        lines.append(f"- Summary: add {len(diff.added)} · change {len(diff.changed)} · remove {len(diff.removed)} · keep {len(diff.kept_edited)} edited · unchanged {len(diff.unchanged)}")
    all_kept = sorted(set(kept_edited) | (set(diff.kept_edited) if diff is not None else set()))
    for heading, items, code in (("Kept user-edited files", all_kept, True), ("Removed retired files", sorted(set(retired_removed)), True), ("Healed duplicates", healed, False), ("Merge handoffs", handoffs, True)):
        if items: lines.extend(["", f"## {heading}", *[f"- `{p}`" if code else f"- {p}" for p in items]])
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
        kind = "merged-block" if item.get("fragment") is not None else ("merged-entry" if p_obj.name in {"settings.json", "hooks.json"} else "owned-file")
        manifest_entries.append({"path": p_str, "scope": "user", "kind": kind, "sha256": str(item.get("sha256") or (sha256_file(p_obj) if p_obj.is_file() else "")), "ownerVersion": version_str, "fragment": item.get("fragment")})
    write_install_manifest(user_manifest_path(data_root), scope="user", commit=commit, version=version_str, entries=manifest_entries)
    if kept_edited or healed:
        write_upgrade_report(None, state_root=state_root, from_commit=previous_commit, to_commit=commit, to_version=version_str, kept_edited=kept_edited, healed=healed)
def restore_user_files_on_uninstall(files: list[dict[str, object]], *, start_marker: str, end_marker: str, user_skill: str, is_ce_command) -> None:
    """Strip CE blocks/hooks on uninstall without clobbering user edits made since install."""
    import base64
    for item in files:
        path = Path(str(item["path"]))
        if not path.is_file() and not path.is_symlink(): continue
        if item.get("fragment") is not None:
            res = merge_marker_block_idempotent(path.read_bytes(), "", start_marker=start_marker, end_marker=end_marker, recorded_fragment=str(item["fragment"]), keep_edits=False)
            cleaned = res.content.decode("utf-8").replace(start_marker, "").replace(end_marker, "").strip("\n")
            if cleaned: atomic_write_text(path, cleaned + "\n")
            elif not item.get("existed"): path.unlink()
            continue
        if path.name in {"settings.json", "hooks.json"} and item.get("existed"):
            if path.parent.name == "config" and path.name == "hooks.json":
                try:
                    raw_text = path.read_text(encoding="utf-8")
                    doc = json.loads(raw_text)
                    if isinstance(doc, dict) and user_skill in doc:
                        indent = _detect_json_indent(raw_text); del doc[user_skill]
                        atomic_write_text(path, json.dumps(doc, indent=indent, sort_keys=False) + "\n")
                        continue
                except (OSError, UnicodeDecodeError, json.JSONDecodeError): pass
            try:
                stripped, changed = strip_json_hooks_preserving_format(path, is_ce_command=is_ce_command)
                if changed: atomic_write_bytes(path, stripped)
                continue
            except ValueError: pass
        if item.get("existed") and item.get("pre_b64"): atomic_write_bytes(path, base64.b64decode(str(item["pre_b64"])))
        elif path.is_file() and not path.is_symlink(): path.unlink()
def validate_json_files(paths: object) -> None:
    """Fail loudly if any existing non-symlink JSON target is unreadable or invalid."""
    for target in paths:
        p = Path(target)
        if not p.is_file() or p.is_symlink():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as err:
            raise ValueError(f"invalid JSON in {p}: {err}") from err
        if not isinstance(doc, dict):
            raise ValueError(f"expected JSON object in {p}")
def payload_path_commit(raw: str | Path) -> str | None:
    """Return lowercase 7..40-hex commit segment when *raw* names ``payload/<sha>[/harness]``."""
    parts = [p for p in str(raw).replace("\\", "/").split("/") if p]
    if parts and parts[-1].casefold() == "harness":
        parts = parts[:-1]
    if len(parts) >= 2 and parts[-2].casefold() == "payload" and re.fullmatch(r"[0-9a-f]{7,40}", parts[-1].casefold()):
        return parts[-1].casefold()
    return None
def _commits_compatible(left: str, right: str) -> bool:
    if not left or not right:
        return False
    if left == right:
        return True
    return min(len(left), len(right)) >= 7 and (left.startswith(right) or right.startswith(left))
def check_payload_source_commit(source: str | Path, commit: str) -> None:
    """Raise ValueError when a payload/<sha> source directory disagrees with *commit*."""
    tgt = str(commit).strip().casefold()
    raw_p = Path(source)
    try:
        resolved_p = raw_p.resolve()
    except (OSError, RuntimeError) as err:
        raise ValueError(f"unresolvable source path {source}: {err}") from err
    for cand in (raw_p, resolved_p):
        src_sha = payload_path_commit(cand)
        if src_sha and not _commits_compatible(src_sha, tgt):
            raise ValueError(f"source-commit-mismatch: payload source {cand} is {src_sha}, expected {commit}")
def read_json_object(path: Path) -> dict[str, object]:
    """Read a JSON dict from *path*, returning ``{}`` when absent or unreadable."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}
def receipt_source_commit_mismatch(receipt_doc: object) -> str:
    """Return error detail when user-receipt source payload commit != receipt commit."""
    if not isinstance(receipt_doc, dict):
        return ""
    commit = str(receipt_doc.get("commit") or "").strip().casefold()
    source = str(receipt_doc.get("source") or "").strip()
    if re.fullmatch(r"[0-9a-f]{7,40}", commit) is None or not source:
        return ""
    src_sha = payload_path_commit(source)
    if src_sha and not _commits_compatible(src_sha, commit):
        return f"user-receipt.json source payload commit {src_sha[:12]} != receipt commit {commit[:12]}"
    return ""
PATH_BLOCK_START = "# >>> chaos-engine path >>>"
PATH_BLOCK_END = "# <<< chaos-engine path <<<"
USER_PATH_RECEIPT_NAME = "user-path-files.json"
def _escape_dq(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`")
def _escape_fish_sq(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")
def _safe_path_expr(bindir: Path, home: Path, *, fish: bool = False) -> str:
    raw = str(bindir)
    if any(ch in raw for ch in ("\n", "\r", "\x00")):
        raise ValueError(f"invalid PATH directory containing control character: {raw!r}")
    try:
        rel = bindir.relative_to(home).as_posix()
        if rel and not rel.startswith("..") and not any(ch in rel for ch in ('$', '"', '\\', '`', "'")):
            return f'"$HOME/{rel}"'
    except ValueError:
        pass
    return f"'{_escape_fish_sq(raw)}'" if fish else f'"{_escape_dq(raw)}"'
def format_path_export_line(bindir: Path, home: Path, *, fish: bool = False) -> str:
    """Return a single manual shell line that prepends *bindir* to ``PATH``."""
    expr = _safe_path_expr(bindir, home, fish=fish)
    return f"fish_add_path {expr}" if fish else f'export PATH={expr}:"$PATH"'
def _render_path_block(bindir: Path, home: Path, *, fish: bool = False) -> str:
    expr = _safe_path_expr(bindir, home, fish=fish)
    if fish:
        body = f"if test -d {expr}\n    fish_add_path {expr}\nend"
    else:
        body = f'case ":$PATH:" in\n  *:{expr}:*) ;;\n  *) export PATH={expr}:"$PATH" ;;\nesac'
    return f"{PATH_BLOCK_START}\n{body}\n{PATH_BLOCK_END}\n"
def _replace_path_block(text: str, block: str) -> str:
    pat = re.compile(re.escape(PATH_BLOCK_START) + r".*?" + re.escape(PATH_BLOCK_END) + r"[ \t]*\r?\n?", re.S)
    m = pat.search(text)
    if m:
        return text[:m.start()] + block + pat.sub("", text[m.end():])
    sep = "" if (not text or text.endswith("\n")) else "\n"
    pad = "\n" if text and not text.endswith("\n\n") else ""
    return f"{text}{sep}{pad}{block}"
def _strip_path_block(text: str) -> tuple[str, bool]:
    pat = re.compile(r"\n?" + re.escape(PATH_BLOCK_START) + r".*?" + re.escape(PATH_BLOCK_END) + r"[ \t]*\r?\n?", re.S)
    cleaned, count = pat.subn("\n", text)
    if not count:
        return text, False
    cleaned = cleaned.strip("\n")
    return (cleaned + "\n" if cleaned else ""), True
def bin_dir_on_path(bindir: Path, *, path_env: str | None = None) -> bool:
    """Return True when *bindir* appears as an entry in ``PATH``."""
    import os
    raw = os.environ.get("PATH", "") if path_env is None else path_env
    if not raw:
        return False
    def _norm(p: str) -> str:
        try:
            return os.path.normcase(os.path.normpath(os.path.expanduser(p)))
        except OSError:
            return os.path.normcase(os.path.normpath(p))
    targets = {_norm(str(bindir))}
    try:
        targets.add(_norm(str(bindir.resolve())))
    except OSError:
        pass
    for entry in raw.split(os.pathsep):
        entry = entry.strip()
        if not entry:
            continue
        if _norm(entry) in targets:
            return True
        try:
            if _norm(str(Path(entry).expanduser().resolve())) in targets:
                return True
        except OSError:
            continue
    return False
def _path_rc_targets(home: Path, shell_name: str) -> list[tuple[Path, bool]]:
    targets: list[tuple[Path, bool]] = [(home / ".profile", False)]
    bp = home / ".bash_profile"
    if bp.is_file() and not bp.is_symlink():
        try:
            if ".profile" not in bp.read_text(encoding="utf-8", errors="ignore"):
                targets.append((bp, False))
        except OSError:
            pass
    if shell_name == "bash" or (home / ".bashrc").exists():
        targets.append((home / ".bashrc", False))
    if shell_name == "zsh" or (home / ".zshrc").exists() or (home / ".zprofile").exists():
        targets.append((home / ".zshrc", False))
    if shell_name == "zsh" or (home / ".zprofile").exists():
        targets.append((home / ".zprofile", False))
    if shell_name == "fish" or (home / ".config" / "fish").is_dir():
        targets.append((home / ".config" / "fish" / "conf.d" / "chaos-engine.fish", True))
    seen: set[Path] = set()
    out: list[tuple[Path, bool]] = []
    for path, is_fish in targets:
        if path not in seen:
            seen.add(path)
            out.append((path, is_fish))
    return out
def _has_symlink_ancestor(path: Path, stop_at: Path) -> bool:
    return path.is_symlink() or any(p.is_symlink() for p in path.parents if p != stop_at and stop_at in p.parents)
def wire_user_bin_path(
    home: Path,
    bindir: Path,
    *,
    data_root: Path | None = None,
    shell: str | None = None,
    modify: bool = True,
    os_name: str | None = None,
) -> dict[str, object]:
    """Idempotently add a marked ``PATH`` block to POSIX shell rc files (#1351)."""
    import os
    raw_shell = (os.environ.get("SHELL", "") if shell is None else shell).strip()
    shell_name = Path(raw_shell).name.casefold() if raw_shell else ""
    is_fish = shell_name == "fish"
    eff_os = os.name if os_name is None else os_name
    if eff_os == "nt":
        manual = f'Add "{bindir}" to your user PATH environment variable.'
        return {"modified": [], "unchanged": [], "skipped": [], "manual": manual, "shell": shell_name}
    manual = format_path_export_line(bindir, home, fish=is_fish)
    if not modify:
        return {"modified": [], "unchanged": [], "skipped": [], "manual": manual, "shell": shell_name}
    receipt_p = (data_root / USER_PATH_RECEIPT_NAME) if data_root is not None else None
    prior_entries: dict[str, dict[str, object]] = {}
    if receipt_p is not None and not receipt_p.is_symlink():
        doc = read_json_object(receipt_p)
        for row in doc.get("files") if isinstance(doc.get("files"), list) else ():
            if isinstance(row, dict) and row.get("path"):
                prior_entries[str(row["path"])] = dict(row)
    modified: list[str] = []
    unchanged: list[str] = []
    skipped: list[str] = []
    recorded: dict[str, dict[str, object]] = dict(prior_entries)
    for rc_path, rc_fish in _path_rc_targets(home, shell_name):
        if _has_symlink_ancestor(rc_path, home):
            skipped.append(str(rc_path))
            continue
        block = _render_path_block(bindir, home, fish=rc_fish)
        existed = rc_path.is_file()
        try:
            old_text = rc_path.read_text(encoding="utf-8") if existed else ""
        except (OSError, UnicodeDecodeError):
            skipped.append(str(rc_path))
            continue
        new_text = _replace_path_block(old_text, block)
        if not existed:
            rc_path.parent.mkdir(parents=True, exist_ok=True)
        if new_text != old_text or not existed:
            atomic_write_text(rc_path, new_text)
            modified.append(str(rc_path))
        else:
            unchanged.append(str(rc_path))
        prev = prior_entries.get(str(rc_path))
        recorded[str(rc_path)] = {
            "path": str(rc_path),
            "created": bool(prev.get("created")) if prev is not None else (not existed),
            "fish": rc_fish,
        }
    if receipt_p is not None and recorded and not receipt_p.is_symlink():
        receipt_p.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(
            receipt_p,
            json.dumps({"schema": 1, "files": [recorded[k] for k in sorted(recorded)]}, indent=2, sort_keys=True) + "\n",
        )
    return {"modified": modified, "unchanged": unchanged, "skipped": skipped, "manual": manual, "shell": shell_name}
def remove_user_bin_path(home: Path, *, data_root: Path | None = None) -> list[str]:
    """Remove marked ChaosEngine ``PATH`` blocks from POSIX shell rc files (#1351)."""
    receipt_p = (data_root / USER_PATH_RECEIPT_NAME) if data_root is not None else None
    created_map: dict[str, bool] = {}
    candidates: list[Path] = []
    if receipt_p is not None and receipt_p.is_file() and not receipt_p.is_symlink():
        doc = read_json_object(receipt_p)
        for row in doc.get("files") if isinstance(doc.get("files"), list) else ():
            if isinstance(row, dict) and row.get("path"):
                rp = Path(str(row["path"]))
                created_map[str(rp)] = bool(row.get("created"))
                candidates.append(rp)
    for rel in (".profile", ".bash_profile", ".bashrc", ".zshrc", ".zprofile", ".config/fish/conf.d/chaos-engine.fish"):
        p = home / rel
        if p not in candidates:
            candidates.append(p)
    cleaned: list[str] = []
    for rc_path in candidates:
        if _has_symlink_ancestor(rc_path, home) or not rc_path.is_file():
            continue
        try:
            old_text = rc_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        new_text, changed = _strip_path_block(old_text)
        if not changed:
            continue
        if not new_text and (created_map.get(str(rc_path)) or rc_path.name == "chaos-engine.fish"):
            rc_path.unlink()
        else:
            atomic_write_text(rc_path, new_text)
        cleaned.append(str(rc_path))
    if receipt_p is not None and receipt_p.is_file() and not receipt_p.is_symlink():
        receipt_p.unlink()
    return cleaned
