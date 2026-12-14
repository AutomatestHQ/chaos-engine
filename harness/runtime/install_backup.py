"""Single-source-of-truth install planner, project guardrail, and scoped backup/rollback (#857)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess  # nosec B404 - fixed git/powershell argv, never shell=True
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from runtime.upgrade_manifest import (
    ManifestDiff,
    atomic_write_text,
    compare_versions,
    diff_manifests,
    project_manifest_path,
    sha256_file,
    synthesize_legacy_manifest,
    user_manifest_path,
)
from runtime.user_paths import data_dir, home_dir, state_dir

DEFAULT_BACKUP_MAX_MB = 50.0
MIN_FREE_MARGIN_BYTES = 64 * 1024 * 1024

PROJECT_MARKERS = frozenset({
    ".git",
    ".chaos-engine",
    ".chaos-engine-user",
    ".chaos-engine.toml",
    ".chaos-engine.local.toml",
    "package.json",
    "pyproject.toml",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
    "go.mod",
    "Cargo.toml",
    "AGENTS.md",
})
PROJECT_MARKER_GLOBS = ("build.gradle*", "settings.gradle*", "*.sln", "*.csproj")

_SYSTEM_DIRS_POSIX = frozenset({
    "/",
    "/bin",
    "/sbin",
    "/usr",
    "/etc",
    "/var",
    "/opt",
    "/tmp",
    "/private/tmp",
    "/System",
    "/Library",
    "/Applications",
})
_SYSTEM_DIRS_WIN = frozenset({
    "c:\\windows",
    "c:\\program files",
    "c:\\program files (x86)",
    "c:\\programdata",
})

_LEGACY_USER_HOOK_FILES = (
    ".grok/hooks/chaos-engine.json",
    ".copilot/hooks/chaos-engine.json",
    ".config/opencode/plugins/chaos-engine-user.js",
)
_LEGACY_USER_SKILL_HOSTS = (
    ".claude/skills/chaos-engine-user",
    ".agents/skills/chaos-engine-user",
    ".cursor/skills/chaos-engine-user",
    ".copilot/skills/chaos-engine-user",
    ".grok/skills/chaos-engine-user",
    ".gemini/skills/chaos-engine-user",
    ".opencode/skills/chaos-engine-user",
    ".gemini/config/skills/chaos-engine-user",
)


class ProjectCheckError(ValueError):
    """Raised when ``Check project`` refuses the target directory or downgrade."""

    def __init__(self, message: str, *, fix_next: str, exit_code: int = 2) -> None:
        self.fix_next = fix_next
        self.exit_code = exit_code
        super().__init__(message)


class BackupGuardError(RuntimeError):
    """Raised when ``Back up`` fails free-space or size-cap checks before copying."""

    def __init__(self, message: str, *, fix_next: str) -> None:
        self.fix_next = fix_next
        super().__init__(message)


@dataclass
class ProjectCheckResult:
    project: Path
    scope: str
    is_git_repo: bool
    markers: tuple[str, ...]
    project_version: str = ""
    user_version: str = ""
    project_commit: str = ""
    user_commit: str = ""
    is_upgrade: bool = False
    warning: str = ""


@dataclass
class PlanEntry:
    path: str
    scope: str  # project | user
    op: str  # create | modify | delete | keep_edited | unchanged
    kind: str  # owned-file | merged-block | merged-entry | dir | symlink | git-config | registry | scheduled-job
    existed: bool = False
    size_before: int = 0
    sha256_before: str = ""
    reason: str = ""
    pinned_previous: bool = False


@dataclass
class InstallPlan:
    project: Path
    scope: str
    entries: list[PlanEntry] = field(default_factory=list)
    from_version: str = ""
    to_version: str = ""
    from_commit: str = ""
    to_commit: str = ""
    diff: ManifestDiff | None = None
    kept_edited: tuple[str, ...] = ()
    retired_paths: tuple[str, ...] = ()
    pinned_payload: str = ""

    def backup_candidates(self) -> list[PlanEntry]:
        return [
            entry
            for entry in self.entries
            if entry.op in {"modify", "delete"}
            and entry.existed
            and not entry.pinned_previous
            and entry.kind not in {"git-config", "registry", "scheduled-job"}
        ]

    def summary_counts(self) -> dict[str, int]:
        counts = {"create": 0, "modify": 0, "delete": 0, "keep_edited": 0, "unchanged": 0}
        for entry in self.entries:
            if entry.op in counts:
                counts[entry.op] += 1
        return counts

    def dry_run_rows(self) -> list[dict[str, object]]:
        rows: list[dict[str, object]] = []
        for entry in self.entries:
            action = {
                "create": "add",
                "modify": "update",
                "delete": "remove",
                "keep_edited": "edited",
                "unchanged": "unchanged",
            }.get(entry.op, entry.op)
            rows.append({
                "path": entry.path,
                "scope": entry.scope,
                "op": entry.op,
                "action": action,
                "kind": entry.kind,
                "existed": entry.existed,
                "reason": entry.reason,
            })
        return rows


@dataclass
class InstallBackup:
    backup_dir: Path
    manifest_path: Path
    file_count: int
    total_bytes: int
    pinned_payload: str = ""


@dataclass
class RollbackReport:
    backup_dir: Path
    restored: int = 0
    removed: int = 0
    kept_changed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    git_config_restored: bool = False
    path_restored: bool = False
    receipt_restored: bool = False
    python_kept: bool = True
    backup_removed: bool = False
    restore_command: str = ""


def _read_version_file(root: Path) -> str:
    vf = root / "VERSION"
    if vf.is_file() and not vf.is_symlink():
        try:
            return vf.read_text(encoding="utf-8").strip()
        except OSError:
            pass
    return ""


def _read_project_core_info(project: Path) -> tuple[str, str]:
    core = project / ".chaos-engine"
    version = _read_version_file(core)
    commit = ""
    manifest_file = core / "manifest.json"
    if manifest_file.is_file() and not manifest_file.is_symlink():
        try:
            doc = json.loads(manifest_file.read_text(encoding="utf-8"))
            src = doc.get("source") if isinstance(doc, dict) else None
            if isinstance(src, dict):
                commit = str(src.get("commit") or "")
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass
    return version, commit


def _read_user_layer_info(data_root: Path) -> tuple[str, str]:
    receipt_path = data_root / "user-receipt.json"
    if not receipt_path.is_file() or receipt_path.is_symlink():
        return "", ""
    try:
        doc = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return "", ""
    if not isinstance(doc, dict):
        return "", ""
    commit = str(doc.get("commit") or "")
    version = _read_version_file(data_root / "payload" / commit) if commit else ""
    return version, commit


def _is_fs_or_drive_root(resolved: Path) -> bool:
    if resolved == resolved.parent:
        return True
    try:
        return os.path.ismount(resolved)
    except OSError:
        return False


def _is_system_dir(resolved: Path) -> bool:
    raw = str(resolved)
    if os.name == "nt":
        return raw.rstrip("\\/").casefold() in _SYSTEM_DIRS_WIN
    return raw in _SYSTEM_DIRS_POSIX


def _git_toplevel(project: Path) -> tuple[bool, Path | None, Path | None]:
    git = shutil.which("git")
    if not git:
        has_dotgit = (project / ".git").exists()
        return has_dotgit, project if has_dotgit else None, (project / ".git" if has_dotgit else None)
    try:
        top = subprocess.run(  # nosec B603 B607 - fixed git argv
            [git, "-C", str(project), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        if top.returncode != 0 or not top.stdout.strip():
            has_dotgit = (project / ".git").exists()
            return has_dotgit, project if has_dotgit else None, (project / ".git" if has_dotgit else None)
        toplevel = Path(top.stdout.strip()).resolve()
        common = subprocess.run(  # nosec B603 B607 - fixed git argv
            [git, "-C", str(project), "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        cdir = None
        if common.returncode == 0 and common.stdout.strip():
            cand = Path(common.stdout.strip())
            cdir = cand if cand.is_absolute() else (project / cand).resolve()
        return True, toplevel, cdir
    except (OSError, subprocess.TimeoutExpired):
        has_dotgit = (project / ".git").exists()
        return has_dotgit, project if has_dotgit else None, (project / ".git" if has_dotgit else None)


def _find_project_markers(project: Path) -> list[str]:
    found: list[str] = []
    for name in sorted(PROJECT_MARKERS):
        if (project / name).exists():
            found.append(name)
    for pattern in PROJECT_MARKER_GLOBS:
        matches = sorted(project.glob(pattern))
        if matches:
            found.append(matches[0].name)
    return found


def check_project_target(
    project: Path,
    *,
    scope: str = "project",
    allow_non_project: bool = False,
    requested_commit: str | None = None,
    requested_version: str | None = None,
    allow_downgrade: bool = False,
    home: Path | None = None,
    data_root: Path | None = None,
    enforce_markers: bool = True,
) -> ProjectCheckResult:
    """Validate project target directory and refuse unsafe dirs or unapproved downgrades."""
    resolved = Path(project).expanduser().resolve()
    if not resolved.exists() or not resolved.is_dir():
        raise ProjectCheckError(
            f"project is not a directory: {project}",
            fix_next="cd into an existing project folder and rerun",
        )
    resolved_home = (home or home_dir()).resolve()
    resolved_data = (data_root or data_dir()).resolve()

    project_version, project_commit = _read_project_core_info(resolved)
    user_version, user_commit = _read_user_layer_info(resolved_data)

    if requested_version and not allow_downgrade:
        for label, installed_ver in (
            ("project", project_version if scope != "user" else ""),
            ("user", user_version if scope in {"user", "both"} else ""),
        ):
            if installed_ver and compare_versions(installed_ver, requested_version) == 1:
                raise ProjectCheckError(
                    f"installed {installed_ver} ({label}) is newer than requested {requested_version}",
                    fix_next="rerun with --allow-downgrade, or install the newer version",
                )

    if scope == "user":
        return ProjectCheckResult(
            project=resolved,
            scope=scope,
            is_git_repo=False,
            markers=(),
            project_version=project_version,
            user_version=user_version,
            project_commit=project_commit,
            user_commit=user_commit,
            is_upgrade=bool(user_commit or user_version),
        )

    is_root = _is_fs_or_drive_root(resolved)
    is_home = resolved == resolved_home
    is_sys = _is_system_dir(resolved)
    if not allow_non_project and (is_root or is_home or is_sys):
        raise ProjectCheckError(
            f"{resolved} is not a project (refused root/home/system directory)",
            fix_next="cd into your project folder and rerun, or pass --allow-non-project",
        )

    is_git, toplevel, _common = _git_toplevel(resolved)
    markers = _find_project_markers(resolved)
    warning = ""
    if is_git and toplevel is not None and toplevel != resolved:
        warning = f'not at git top-level; consider cd "{toplevel}"'

    if enforce_markers and not allow_non_project and not is_git and not markers:
        raise ProjectCheckError(
            f"{resolved} is not a project (no git repo or project files)",
            fix_next="cd into your project folder and rerun, or pass --allow-non-project",
        )

    return ProjectCheckResult(
        project=resolved,
        scope=scope,
        is_git_repo=is_git,
        markers=tuple(markers),
        project_version=project_version,
        user_version=user_version,
        project_commit=project_commit,
        user_commit=user_commit,
        is_upgrade=bool(project_commit or project_version or (scope == "both" and user_commit)),
        warning=warning,
    )


def _entry_size(path: Path) -> int:
    if path.is_symlink():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    if path.is_dir():
        total = 0
        for child in path.rglob("*"):
            if child.is_file() and not child.is_symlink():
                try:
                    total += child.stat().st_size
                except OSError:
                    pass
        return total
    return 0


def _add_path_entry(
    entries: list[PlanEntry],
    seen: set[tuple[str, str]],
    *,
    path_str: str,
    disk_path: Path,
    scope: str,
    op_if_exists: str,
    op_if_missing: str,
    kind: str,
    reason: str = "",
    pinned_previous: bool = False,
) -> None:
    key = (scope, path_str)
    if key in seen:
        return
    seen.add(key)
    existed = disk_path.exists() or disk_path.is_symlink()
    op = op_if_exists if existed else op_if_missing
    size_before = _entry_size(disk_path) if existed and op in {"modify", "delete"} else 0
    sha_before = ""
    if existed and disk_path.is_file() and not disk_path.is_symlink() and op in {"modify", "delete", "keep_edited"}:
        try:
            sha_before = sha256_file(disk_path)
        except OSError:
            sha_before = ""
    entries.append(
        PlanEntry(
            path=path_str,
            scope=scope,
            op=op,
            kind=kind,
            existed=existed,
            size_before=size_before,
            sha256_before=sha_before,
            reason=reason,
            pinned_previous=pinned_previous,
        )
    )


def _collect_project_entries(
    entries: list[PlanEntry],
    seen: set[tuple[str, str]],
    project: Path,
    source: Path | None,
    options: dict[str, object],
    prev_manifest: dict[str, object] | None,
) -> tuple[list[str], list[str]]:
    from runtime import hosts as hosts_mod
    from runtime.hook_surfaces import CURSOR_HOOKS, OPENCODE_PLUGIN, _OPENCODE_LEGACY_PLUGIN

    kept_edited: list[str] = []
    retired_paths: list[str] = []
    overwrite_edits = bool(options.get("overwrite_edits", False))
    commit = str(options.get("commit") or "")
    target_version = _read_version_file(source) if source is not None else ""
    if not target_version and source is not None:
        target_version = _read_version_file(source / "harness")

    managed = list(hosts_mod.managed_paths())
    for extra in (CURSOR_HOOKS, OPENCODE_PLUGIN, ".graphifyignore"):
        if extra not in managed:
            managed.append(extra)
    merged_block_set = set(hosts_mod.MARKER_POLICY_FILES)
    merged_entry_set = {
        ".gitignore",
        ".gitattributes",
        ".graphifyignore",
        ".mcp.json",
        ".gemini/settings.json",
        ".codex/config.toml",
        ".claude/settings.json",
        ".codex/hooks.json",
        ".agents/hooks.json",
        ".grok/hooks/lifecycle.json",
        ".github/hooks/chaos-engine.json",
        ".agents/plugins/marketplace.json",
        ".claude-plugin/marketplace.json",
        CURSOR_HOOKS,
    }
    prev_entries = {
        str(item["path"]): item
        for item in (prev_manifest.get("entries") or () if isinstance(prev_manifest, dict) else ())
        if isinstance(item, dict) and item.get("path")
    }

    for rel in managed:
        disk = project / rel
        if rel in merged_block_set:
            kind = "merged-block"
        elif rel in merged_entry_set:
            kind = "merged-entry"
        else:
            kind = "owned-file"
        op_exists = "modify"
        if kind == "owned-file" and rel not in hosts_mod.LIVE_PERSISTENT_PATHS and disk.is_file() and not disk.is_symlink():
            prev_row = prev_entries.get(rel)
            if prev_row and prev_row.get("sha256"):
                try:
                    live_sha = sha256_file(disk)
                except OSError:
                    live_sha = ""
                if live_sha and live_sha != prev_row.get("sha256") and not overwrite_edits:
                    op_exists = "keep_edited"
                    kept_edited.append(rel)
        _add_path_entry(
            entries,
            seen,
            path_str=rel,
            disk_path=disk,
            scope="project",
            op_if_exists=op_exists,
            op_if_missing="create",
            kind=kind,
            reason="host adapter",
        )

    # Core .chaos-engine tree + receipts + user overlay
    if (project / ".chaos-engine").exists():
        _add_path_entry(
            entries,
            seen,
            path_str=".chaos-engine",
            disk_path=project / ".chaos-engine",
            scope="project",
            op_if_exists="modify",
            op_if_missing="create",
            kind="dir",
            reason="core tree",
        )
    elif source is not None and (source / "install.py").is_file() or (source is not None and (source / "harness" / "install.py").is_file()):
        src_root = source / "harness" if (source / "harness" / "install.py").is_file() else source
        for item in sorted(src_root.rglob("*")):
            if item.is_file() and "__pycache__" not in item.parts:
                rel = f".chaos-engine/{item.relative_to(src_root).as_posix()}"
                _add_path_entry(
                    entries,
                    seen,
                    path_str=rel,
                    disk_path=project / rel,
                    scope="project",
                    op_if_exists="modify",
                    op_if_missing="create",
                    kind="owned-file",
                    reason="core tree",
                )
    else:
        _add_path_entry(
            entries,
            seen,
            path_str=".chaos-engine",
            disk_path=project / ".chaos-engine",
            scope="project",
            op_if_exists="modify",
            op_if_missing="create",
            kind="dir",
            reason="core tree",
        )

    for receipt_rel, reason in (
        (".chaos-engine-hosts.json", "hosts receipt"),
        (".chaos-engine-dependencies.json", "dependencies receipt"),
        (".chaos-engine-state/install-manifest.json", "install manifest"),
        (".chaos-engine-state/hook-python", "hook python pointer"),
    ):
        _add_path_entry(
            entries,
            seen,
            path_str=receipt_rel,
            disk_path=project / receipt_rel,
            scope="project",
            op_if_exists="modify",
            op_if_missing="create",
            kind="owned-file",
            reason=reason,
        )

    if (project / ".chaos-engine-user").exists():
        _add_path_entry(
            entries,
            seen,
            path_str=".chaos-engine-user",
            disk_path=project / ".chaos-engine-user",
            scope="project",
            op_if_exists="modify",
            op_if_missing="create",
            kind="dir",
            reason="user overlay",
        )

    # Graphify outputs
    for g_rel in (".agents/skills/graphify", "graphify-out"):
        if (project / g_rel).exists() or not options.get("without_graphify"):
            _add_path_entry(
                entries,
                seen,
                path_str=g_rel,
                disk_path=project / g_rel,
                scope="project",
                op_if_exists="modify",
                op_if_missing="create",
                kind="dir",
                reason="graphify output",
            )

    # Git hooks & git config
    is_git, _top, common_dir = _git_toplevel(project)
    if is_git and common_dir is not None:
        hooks_dir = common_dir / "chaos-engine-hooks"
        for hook_name in ("pre-commit", "pre-push", "pre-rebase", "secret_guard.py"):
            hp = hooks_dir / hook_name
            _add_path_entry(
                entries,
                seen,
                path_str=str(hp),
                disk_path=hp,
                scope="project",
                op_if_exists="modify",
                op_if_missing="create",
                kind="owned-file",
                reason="git hooks",
            )
        entries.append(PlanEntry(
            path="git:core.hooksPath",
            scope="project",
            op="modify",
            kind="git-config",
            existed=True,
            reason="git hooks config",
        ))
        entries.append(PlanEntry(
            path="git:chaosengine.chainedHooksPath",
            scope="project",
            op="modify",
            kind="git-config",
            existed=True,
            reason="git hooks chain",
        ))

    # Legacy project files + retired receipt paths
    legacy_receipt = project / _OPENCODE_LEGACY_PLUGIN
    if legacy_receipt.exists():
        _add_path_entry(
            entries,
            seen,
            path_str=_OPENCODE_LEGACY_PLUGIN,
            disk_path=legacy_receipt,
            scope="project",
            op_if_exists="delete",
            op_if_missing="delete",
            kind="owned-file",
            reason="legacy opencode plugin",
        )
        retired_paths.append(_OPENCODE_LEGACY_PLUGIN)

    if isinstance(prev_manifest, dict):
        managed_set = set(managed)
        for item in prev_manifest.get("entries") or ():
            if not isinstance(item, dict) or not item.get("path"):
                continue
            rel = str(item["path"])
            if rel.startswith(".chaos-engine/") or rel in managed_set or (project / rel).is_dir():
                continue
            if ("project", rel) in seen:
                continue
            disk = project / rel
            if disk.is_file() and not disk.is_symlink():
                prev_sha = str(item.get("sha256") or "")
                try:
                    live_sha = sha256_file(disk)
                except OSError:
                    live_sha = ""
                if prev_sha and live_sha != prev_sha and not overwrite_edits:
                    _add_path_entry(
                        entries,
                        seen,
                        path_str=rel,
                        disk_path=disk,
                        scope="project",
                        op_if_exists="keep_edited",
                        op_if_missing="unchanged",
                        kind="owned-file",
                        reason="retired but user-edited",
                    )
                    kept_edited.append(rel)
                else:
                    _add_path_entry(
                        entries,
                        seen,
                        path_str=rel,
                        disk_path=disk,
                        scope="project",
                        op_if_exists="delete",
                        op_if_missing="delete",
                        kind="owned-file",
                        reason="retired upstream",
                    )
                    retired_paths.append(rel)

    # setup_optimizer dry-run planned paths
    if not options.get("no_optimize", False) and not options.get("skip_tools", False):
        try:
            from runtime import setup_optimizer

            for row in setup_optimizer.plan_heal_upgrade_debris(project):
                p_str = str(row.get("path") or "")
                if not p_str:
                    continue
                p_obj = Path(p_str)
                try:
                    rel_or_abs = p_obj.relative_to(project).as_posix()
                    row_scope = "project"
                except ValueError:
                    rel_or_abs = str(p_obj)
                    row_scope = "user"
                _add_path_entry(
                    entries,
                    seen,
                    path_str=rel_or_abs,
                    disk_path=p_obj,
                    scope=row_scope,
                    op_if_exists=str(row.get("op") or "modify"),
                    op_if_missing=str(row.get("op") or "modify"),
                    kind=str(row.get("kind") or "owned-file"),
                    reason="heal_upgrade_debris",
                )
            converted = setup_optimizer.convert_host_mcps_to_cli(project, dry_run=True)
            if converted.get("converted"):
                _add_path_entry(
                    entries,
                    seen,
                    path_str=".chaos-engine-state/mcp-cli.json",
                    disk_path=project / ".chaos-engine-state" / "mcp-cli.json",
                    scope="project",
                    op_if_exists="modify",
                    op_if_missing="create",
                    kind="owned-file",
                    reason="mcp-cli conversion",
                )
        except Exception:
            pass

    if options.get("with_maven_tools"):
        _add_path_entry(
            entries,
            seen,
            path_str=".chaos-engine-state/maven-tools.json",
            disk_path=project / ".chaos-engine-state" / "maven-tools.json",
            scope="project",
            op_if_exists="modify",
            op_if_missing="create",
            kind="owned-file",
            reason="maven tools",
        )
    del commit, target_version
    return kept_edited, retired_paths


def _collect_user_entries(
    entries: list[PlanEntry],
    seen: set[tuple[str, str]],
    home: Path,
    data_root: Path,
    state_root: Path,
    options: dict[str, object],
    prev_manifest: dict[str, object] | None,
) -> tuple[list[str], str]:
    from runtime import user_layer

    kept_edited: list[str] = []
    commit = str(options.get("commit") or "")
    hosts_arg = options.get("user_hosts") or options.get("hosts")
    selected = set(user_layer._selected_hosts(hosts_arg))
    hooks_enabled = not bool(options.get("no_user_hooks", False))
    hook_hosts = set(
        user_layer._selected_hook_hosts(
            selected_hosts=tuple(selected),
            explicit_hosts=hosts_arg,
            user_hooks=options.get("user_hooks", user_layer._UNSET),
            hooks=hooks_enabled,
        )
    )
    overwrite_edits = bool(options.get("overwrite_edits", False))

    prev_receipt_path = data_root / "user-receipt.json"
    prev_commit = ""
    if prev_receipt_path.is_file():
        try:
            prev_doc = json.loads(prev_receipt_path.read_text(encoding="utf-8"))
            prev_commit = str(prev_doc.get("commit") or "")
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            prev_commit = ""

    pinned_payload = ""
    if prev_commit and prev_commit != commit and (data_root / "payload" / prev_commit).is_dir():
        pinned_payload = str(data_root / "payload" / prev_commit)
        entries.append(PlanEntry(
            path=pinned_payload,
            scope="user",
            op="unchanged",
            kind="dir",
            existed=True,
            reason="pinned previous payload",
            pinned_previous=True,
        ))

    core_user_files = [
        (data_root / "user-receipt.json", "owned-file", "user receipt"),
        (user_manifest_path(data_root), "owned-file", "user manifest"),
        (data_root / "current" / "launch.py", "owned-file", "user launcher"),
        (data_root / "current" / "tool.py", "owned-file", "user tool forwarder"),
        (data_root / "bin" / ("chaosengine-harness.cmd" if os.name == "nt" else "chaosengine-harness"), "owned-file", "user cli shim"),
        (data_root / "user.properties", "owned-file", "user tool paths"),
        (state_root / "hook-python", "owned-file", "hook python pointer"),
    ]
    for path_obj, kind, reason in core_user_files:
        _add_path_entry(
            entries,
            seen,
            path_str=str(path_obj),
            disk_path=path_obj,
            scope="user",
            op_if_exists="modify",
            op_if_missing="create",
            kind=kind,
            reason=reason,
        )

    if commit:
        _add_path_entry(
            entries,
            seen,
            path_str=str(data_root / "payload" / commit),
            disk_path=data_root / "payload" / commit,
            scope="user",
            op_if_exists="modify",
            op_if_missing="create",
            kind="dir",
            reason="user payload",
        )

    gemini_root = Path(os.environ.get("GEMINI_HOME") or (home / ".gemini"))
    codex_home = user_layer._host_dir(home, "codex")
    claude_home = user_layer._host_dir(home, "claude")
    copilot_home = user_layer._host_dir(home, "copilot")
    opencode_home = user_layer._host_dir(home, "opencode")
    grok_home = user_layer._host_dir(home, "grok")

    host_files: list[tuple[str, Path, str]] = []
    if "claude" in selected:
        host_files.extend([
            ("merged-block", claude_home / "CLAUDE.md", "claude user instructions"),
            ("owned-file", claude_home / "skills" / user_layer.CANONICAL_SKILL_NAME / "SKILL.md", "claude user skill"),
        ])
    if "claude" in hook_hosts:
        host_files.append(("merged-entry", claude_home / "settings.json", "claude user hooks"))
    if "codex" in selected:
        codex_md = codex_home / ("AGENTS.override.md" if (codex_home / "AGENTS.override.md").is_file() else "AGENTS.md")
        host_files.extend([
            ("merged-block", codex_md, "codex user instructions"),
            ("owned-file", home / ".agents" / "skills" / user_layer.CANONICAL_SKILL_NAME / "SKILL.md", "codex user skill"),
        ])
    if "codex" in hook_hosts:
        host_files.append(("merged-entry", codex_home / "hooks.json", "codex user hooks"))
    if "cursor" in selected:
        host_files.extend([
            ("owned-file", home / ".cursor" / "skills" / user_layer.CANONICAL_SKILL_NAME / "SKILL.md", "cursor user skill"),
            ("owned-file", home / ".cursor" / "commands" / f"{user_layer.CANONICAL_SKILL_NAME}.md", "cursor user command"),
        ])
    if "cursor" in hook_hosts:
        host_files.append(("merged-entry", home / ".cursor" / "hooks.json", "cursor user hooks"))
    if "gemini" in selected:
        host_files.extend([
            ("merged-block", gemini_root / "GEMINI.md", "gemini user instructions"),
            ("owned-file", gemini_root / "skills" / user_layer.CANONICAL_SKILL_NAME / "SKILL.md", "gemini user skill"),
            ("owned-file", gemini_root / "commands" / f"{user_layer.CANONICAL_SKILL_NAME}.toml", "gemini user command"),
        ])
    if "gemini" in hook_hosts:
        host_files.append(("merged-entry", gemini_root / "settings.json", "gemini user hooks"))
    if "copilot" in selected:
        host_files.extend([
            ("merged-block", copilot_home / "copilot-instructions.md", "copilot user instructions"),
            ("owned-file", copilot_home / "skills" / user_layer.CANONICAL_SKILL_NAME / "SKILL.md", "copilot user skill"),
        ])
    if "copilot" in hook_hosts:
        host_files.append(("owned-file", copilot_home / "hooks" / "chaos-engine-user.json", "copilot user hooks"))
    if "opencode" in selected:
        host_files.extend([
            ("owned-file", opencode_home / "skills" / user_layer.CANONICAL_SKILL_NAME / "SKILL.md", "opencode user skill"),
            ("owned-file", opencode_home / "commands" / f"{user_layer.CANONICAL_SKILL_NAME}.md", "opencode user command"),
            ("merged-block", opencode_home / "AGENTS.md", "opencode user instructions"),
        ])
    if "opencode" in hook_hosts:
        host_files.append(("owned-file", opencode_home / "plugins" / "chaos-engine-user" / "index.js", "opencode user plugin"))
    if "grok" in selected:
        host_files.extend([
            ("owned-file", grok_home / "skills" / user_layer.CANONICAL_SKILL_NAME / "SKILL.md", "grok user skill"),
            ("merged-block", grok_home / "rules" / "chaos-engine-user.md", "grok user instructions"),
        ])
    if "grok" in hook_hosts:
        host_files.append(("owned-file", grok_home / "hooks" / "chaos-engine-user.json", "grok user hooks"))
    if "antigravity" in selected:
        host_files.append(("owned-file", gemini_root / "config" / "skills" / user_layer.CANONICAL_SKILL_NAME / "SKILL.md", "antigravity user skill"))
    if "antigravity" in hook_hosts:
        host_files.append(("merged-entry", gemini_root / "config" / "hooks.json", "antigravity user hooks"))

    desired_paths: set[str] = {str(p) for p, _, _ in core_user_files}
    for kind, path_obj, reason in host_files:
        desired_paths.add(str(path_obj))
        _add_path_entry(
            entries,
            seen,
            path_str=str(path_obj),
            disk_path=path_obj,
            scope="user",
            op_if_exists="modify",
            op_if_missing="create",
            kind=kind,
            reason=reason,
        )

    # Legacy user files & skill dirs deleted during install/upgrade (U1)
    for rel in _LEGACY_USER_HOOK_FILES:
        lp = home / rel
        if lp.exists() and not lp.is_symlink():
            _add_path_entry(
                entries,
                seen,
                path_str=str(lp),
                disk_path=lp,
                scope="user",
                op_if_exists="delete",
                op_if_missing="delete",
                kind="owned-file",
                reason="legacy user hook",
            )
    for rel in _LEGACY_USER_SKILL_HOSTS:
        sp = (gemini_root / rel.split(".gemini/", 1)[1]) if rel.startswith(".gemini/") else (home / rel)
        if sp.is_dir() and not sp.is_symlink():
            _add_path_entry(
                entries,
                seen,
                path_str=str(sp),
                disk_path=sp,
                scope="user",
                op_if_exists="delete",
                op_if_missing="delete",
                kind="dir",
                reason="legacy user skill dir",
            )

    # Retired / unselected host files from previous user manifest (U6)
    if isinstance(prev_manifest, dict):
        for item in prev_manifest.get("entries") or ():
            if not isinstance(item, dict) or not item.get("path"):
                continue
            p_str = str(item["path"])
            if p_str in desired_paths or ("user", p_str) in seen:
                continue
            disk = Path(p_str)
            if not disk.is_file() or disk.is_symlink():
                continue
            if item.get("kind") in {"merged-block", "merged-entry"}:
                _add_path_entry(
                    entries,
                    seen,
                    path_str=p_str,
                    disk_path=disk,
                    scope="user",
                    op_if_exists="modify",
                    op_if_missing="unchanged",
                    kind=str(item.get("kind")),
                    reason="strip unselected host",
                )
            else:
                prev_sha = str(item.get("sha256") or "")
                try:
                    live_sha = sha256_file(disk)
                except OSError:
                    live_sha = ""
                if prev_sha and live_sha != prev_sha and not overwrite_edits:
                    _add_path_entry(
                        entries,
                        seen,
                        path_str=p_str,
                        disk_path=disk,
                        scope="user",
                        op_if_exists="keep_edited",
                        op_if_missing="unchanged",
                        kind="owned-file",
                        reason="unselected host but user-edited",
                    )
                    kept_edited.append(p_str)
                else:
                    _add_path_entry(
                        entries,
                        seen,
                        path_str=p_str,
                        disk_path=disk,
                        scope="user",
                        op_if_exists="delete",
                        op_if_missing="delete",
                        kind="owned-file",
                        reason="unselected host cleanup",
                    )

    # Store refresh schedule & Windows PATH
    if not options.get("no_store_schedule", False):
        if os.name == "nt":
            sched_files = [data_root / "stores-refresh.cmd", home / "AppData/Local/ChaosEngine/stores-refresh.cmd"]
        elif sys.platform == "darwin":
            sched_files = [home / "Library/LaunchAgents/com.chaosengine.stores.refresh.plist"]
        else:
            sched_files = [
                home / ".config/systemd/user/chaosengine-stores.timer",
                home / ".config/systemd/user/chaosengine-stores.service",
            ]
        for sf in sched_files:
            _add_path_entry(
                entries,
                seen,
                path_str=str(sf),
                disk_path=sf,
                scope="user",
                op_if_exists="modify",
                op_if_missing="create",
                kind="scheduled-job",
                reason="store refresh schedule",
            )
    if os.name == "nt":
        entries.append(PlanEntry(
            path="registry:HKCU\\Environment\\Path",
            scope="user",
            op="modify",
            kind="registry",
            existed=True,
            reason="user PATH shim dir",
        ))
    return kept_edited, pinned_payload


def plan_install_changes(
    project: Path,
    source: Path | None,
    options: dict[str, object] | None = None,
) -> InstallPlan:
    """Build the unified install/upgrade change plan for backup and ``--dry-run``."""
    opts = dict(options or {})
    project = Path(project).resolve()
    scope = str(opts.get("scope") or "project")
    home = Path(opts["home"]).resolve() if opts.get("home") else home_dir()
    data_root = Path(opts["data_root"]).resolve() if opts.get("data_root") else data_dir()
    state_root = Path(opts["state_root"]).resolve() if opts.get("state_root") else state_dir()

    proj_ver, proj_commit = _read_project_core_info(project) if scope != "user" else ("", "")
    user_ver, user_commit = _read_user_layer_info(data_root) if scope in {"user", "both"} else ("", "")
    to_ver = ""
    if source is not None:
        to_ver = _read_version_file(source) or _read_version_file(source / "harness")
    to_commit = str(opts.get("commit") or "")

    entries: list[PlanEntry] = []
    seen: set[tuple[str, str]] = set()
    kept_edited: list[str] = []
    retired_paths: list[str] = []
    pinned_payload = ""

    if scope in {"project", "both"}:
        prev_proj = synthesize_legacy_manifest(project, scope="project", home=home, data_root=data_root)
        k_proj, r_proj = _collect_project_entries(entries, seen, project, source, opts, prev_proj)
        kept_edited.extend(k_proj)
        retired_paths.extend(r_proj)
    if scope in {"user", "both"}:
        prev_user = synthesize_legacy_manifest(None, scope="user", home=home, data_root=data_root)
        k_user, pinned_payload = _collect_user_entries(entries, seen, home, data_root, state_root, opts, prev_user)
        kept_edited.extend(k_user)

    return InstallPlan(
        project=project,
        scope=scope,
        entries=entries,
        from_version=proj_ver or user_ver,
        to_version=to_ver,
        from_commit=proj_commit or user_commit,
        to_commit=to_commit,
        kept_edited=tuple(sorted(set(kept_edited))),
        retired_paths=tuple(sorted(set(retired_paths))),
        pinned_payload=pinned_payload,
    )


def _read_git_config_value(project: Path, key: str) -> str | None:
    git = shutil.which("git")
    if not git or not (project / ".git").exists():
        return None
    try:
        done = subprocess.run(  # nosec B603 B607 - fixed git argv
            [git, "-C", str(project), "config", "--local", "--get", key],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    return done.stdout.rstrip("\r\n")


def _write_git_config_value(project: Path, key: str, value: str | None) -> bool:
    git = shutil.which("git")
    if not git or not (project / ".git").exists():
        return False
    try:
        if value is None:
            done = subprocess.run(  # nosec B603 B607
                [git, "-C", str(project), "config", "--local", "--unset-all", key],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
            return done.returncode in {0, 5}
        done = subprocess.run(  # nosec B603 B607
            [git, "-C", str(project), "config", "--local", key, value],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        return done.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _read_windows_user_path() -> str | None:
    if os.name != "nt":
        return None
    try:
        import winreg  # type: ignore[import-not-found]

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ) as key:
            value, _regtype = winreg.QueryValueEx(key, "Path")
            return str(value)
    except OSError:
        return None


def _write_windows_user_path(value: str | None) -> bool:
    if os.name != "nt" or value is None:
        return False
    try:
        import winreg  # type: ignore[import-not-found]

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "Path", 0, winreg.REG_EXPAND_SZ, value)
        return True
    except OSError:
        return False


def _resolve_entry_path(project: Path, raw_path: str) -> Path:
    candidate = Path(raw_path)
    return candidate if candidate.is_absolute() else (project / candidate)


def create_install_backup(
    plan: InstallPlan,
    *,
    backup_dir: Path | None = None,
    state_root: Path | None = None,
    max_mb: float | None = None,
) -> InstallBackup:
    """Copy existing modify/delete plan entries to user state backup dir and write manifest.json."""
    if max_mb is None:
        env_cap = os.environ.get("CHAOS_ENGINE_BACKUP_MAX_MB", "").strip()
        try:
            max_mb = float(env_cap) if env_cap else DEFAULT_BACKUP_MAX_MB
        except ValueError:
            max_mb = DEFAULT_BACKUP_MAX_MB
    max_bytes = max(1, int(max_mb * 1024 * 1024))

    candidates = plan.backup_candidates()
    total_bytes = sum(entry.size_before for entry in candidates)
    if total_bytes > max_bytes:
        offenders = sorted(candidates, key=lambda item: item.size_before, reverse=True)[:5]
        detail = ", ".join(f"{item.path} ({item.size_before // 1024} KB)" for item in offenders)
        raise BackupGuardError(
            f"backup size {total_bytes / (1024 * 1024):.1f} MB exceeds {max_mb:.0f} MB cap: {detail}",
            fix_next="increase CHAOS_ENGINE_BACKUP_MAX_MB or inspect the largest paths above",
        )

    base_state = Path(state_root) if state_root is not None else state_dir()
    backups_parent = base_state / "backups"
    backups_parent.mkdir(parents=True, exist_ok=True)

    needed_bytes = total_bytes + max(MIN_FREE_MARGIN_BYTES, total_bytes // 10)
    usage = shutil.disk_usage(backups_parent)
    if usage.free < needed_bytes:
        need_mb = max(1, needed_bytes // (1024 * 1024))
        free_mb = usage.free // (1024 * 1024)
        raise BackupGuardError(
            f"need {need_mb} MB, {free_mb} MB free on {backups_parent}",
            fix_next="free space or set CHAOS_ENGINE_STATE_DIR to a larger volume, then rerun",
        )

    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    target_dir = Path(backup_dir) if backup_dir is not None else (backups_parent / f"{stamp}-{os.getpid()}")
    target_dir.mkdir(parents=True, exist_ok=True)
    files_root = target_dir / "files"
    files_root.mkdir(parents=True, exist_ok=True)

    manifest_entries: list[dict[str, object]] = []
    copied_count = 0
    for idx, entry in enumerate(plan.entries):
        record: dict[str, object] = {
            "index": idx,
            "path": entry.path,
            "scope": entry.scope,
            "op": entry.op,
            "kind": entry.kind,
            "existed": entry.existed,
            "pinnedPrevious": entry.pinned_previous,
            "sha256Before": entry.sha256_before,
            "sizeBefore": entry.size_before,
            "mode": None,
            "symlinkTarget": None,
            "backupRel": None,
            "sha256Written": None,
        }
        if entry.kind == "git-config":
            key = entry.path.split("git:", 1)[1]
            record["gitConfigValue"] = _read_git_config_value(plan.project, key)
            manifest_entries.append(record)
            continue
        if entry.kind == "registry" and entry.path.startswith("registry:HKCU"):
            record["registryValue"] = _read_windows_user_path()
            manifest_entries.append(record)
            continue
        if entry.op in {"modify", "delete"} and entry.existed and not entry.pinned_previous:
            src = _resolve_entry_path(plan.project, entry.path)
            if src.is_symlink():
                try:
                    record["symlinkTarget"] = os.readlink(src)
                except OSError:
                    record["symlinkTarget"] = None
            elif src.is_file():
                try:
                    record["mode"] = src.stat().st_mode & 0o777
                except OSError:
                    record["mode"] = None
                rel_backup = f"{idx}/{src.name}"
                dest = files_root / rel_backup
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                record["backupRel"] = rel_backup
                copied_count += 1
            elif src.is_dir():
                rel_backup = f"{idx}/{src.name}"
                dest = files_root / rel_backup
                shutil.copytree(src, dest, symlinks=True, dirs_exist_ok=True)
                record["backupRel"] = rel_backup
                record["isDir"] = True
                copied_count += 1
        manifest_entries.append(record)

    manifest_doc = {
        "schemaVersion": 1,
        "project": str(plan.project),
        "scope": plan.scope,
        "createdAt": stamp,
        "fromVersion": plan.from_version,
        "toVersion": plan.to_version,
        "fromCommit": plan.from_commit,
        "toCommit": plan.to_commit,
        "pinnedPayload": plan.pinned_payload,
        "entries": manifest_entries,
    }
    manifest_path = target_dir / "manifest.json"
    atomic_write_text(manifest_path, json.dumps(manifest_doc, indent=2, sort_keys=True) + "\n")
    return InstallBackup(
        backup_dir=target_dir,
        manifest_path=manifest_path,
        file_count=copied_count,
        total_bytes=total_bytes,
        pinned_payload=plan.pinned_payload,
    )


def record_created_hashes(backup_dir: Path, project: Path | None = None) -> None:
    """Record SHA-256 of newly created plan files so rollback detects concurrent external edits."""
    manifest_path = Path(backup_dir) / "manifest.json"
    if not manifest_path.is_file():
        return
    try:
        doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return
    if not isinstance(doc, dict) or not isinstance(doc.get("entries"), list):
        return
    proj = Path(project) if project is not None else Path(str(doc.get("project") or "."))
    changed = False
    for row in doc["entries"]:
        if not isinstance(row, dict):
            continue
        if row.get("op") != "create":
            continue
        dest = _resolve_entry_path(proj, str(row.get("path") or ""))
        if dest.is_file() and not dest.is_symlink():
            try:
                digest = sha256_file(dest)
            except OSError:
                continue
            if row.get("sha256Written") != digest:
                row["sha256Written"] = digest
                changed = True
    if changed:
        atomic_write_text(manifest_path, json.dumps(doc, indent=2, sort_keys=True) + "\n")


def _restore_file_from_backup(backup_file: Path, dest: Path, mode: int | None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.restore.{os.getpid()}")
    shutil.copy2(backup_file, tmp)
    if mode is not None:
        try:
            os.chmod(tmp, mode)
        except OSError:
            pass
    os.replace(tmp, dest)


def restore_install_backup(backup_dir: Path) -> RollbackReport:
    """Restore manifest entries in reverse order without touching foreign paths."""
    backup_root = Path(backup_dir)
    manifest_path = backup_root / "manifest.json"
    report = RollbackReport(backup_dir=backup_root)
    if not manifest_path.is_file():
        report.failed.append(f"missing backup manifest: {manifest_path}")
        report.restore_command = f"python3 .chaos-engine/install.py rollback --backup {backup_root}"
        return report

    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    project = Path(str(doc.get("project") or "."))
    entries = list(doc.get("entries") or ())
    files_root = backup_root / "files"
    dirs_to_prune: list[Path] = []

    for row in reversed(entries):
        if not isinstance(row, dict):
            continue
        op = str(row.get("op") or "")
        kind = str(row.get("kind") or "")
        path_str = str(row.get("path") or "")
        if row.get("pinnedPrevious"):
            continue
        try:
            if kind == "git-config":
                key = path_str.split("git:", 1)[1]
                if _write_git_config_value(project, key, row.get("gitConfigValue")):
                    report.git_config_restored = True
                continue
            if kind == "registry" and path_str.startswith("registry:HKCU"):
                if _write_windows_user_path(row.get("registryValue")):
                    report.path_restored = True
                continue

            dest = _resolve_entry_path(project, path_str)
            if op == "create":
                if dest.is_dir() and not dest.is_symlink():
                    # If the installer created a directory (e.g. .chaos-engine or payload/<commit>), remove created tree.
                    if kind == "dir":
                        shutil.rmtree(dest)
                        report.removed += 1
                    else:
                        dirs_to_prune.append(dest)
                    continue
                if dest.is_symlink():
                    dest.unlink()
                    report.removed += 1
                    continue
                if dest.is_file():
                    written_sha = row.get("sha256Written")
                    if isinstance(written_sha, str) and written_sha:
                        current_sha = sha256_file(dest)
                        if current_sha != written_sha:
                            report.kept_changed.append(path_str)
                            continue
                    dest.unlink()
                    report.removed += 1
                    parent = dest.parent
                    while parent != project and parent != parent.parent:
                        dirs_to_prune.append(parent)
                        if len(dirs_to_prune) > 1000:
                            break
                        parent = parent.parent
                continue

            if op in {"modify", "delete"}:
                if not row.get("existed"):
                    if dest.is_file() or dest.is_symlink():
                        dest.unlink()
                        report.removed += 1
                    continue
                sym_target = row.get("symlinkTarget")
                if isinstance(sym_target, str):
                    if dest.is_symlink() and os.readlink(dest) == sym_target:
                        continue
                    if dest.exists() or dest.is_symlink():
                        dest.unlink()
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    os.symlink(sym_target, dest)
                    report.restored += 1
                    continue
                backup_rel = row.get("backupRel")
                if not isinstance(backup_rel, str):
                    continue
                src_backup = files_root / backup_rel
                if row.get("isDir"):
                    if src_backup.is_dir():
                        if dest.exists() and not dest.is_symlink():
                            shutil.rmtree(dest)
                        shutil.copytree(src_backup, dest, symlinks=True, dirs_exist_ok=True)
                        report.restored += 1
                    continue
                if src_backup.is_file():
                    before_sha = str(row.get("sha256Before") or "")
                    if dest.is_file() and not dest.is_symlink() and before_sha:
                        try:
                            if sha256_file(dest) == before_sha:
                                continue
                        except OSError:
                            pass
                    mode = row.get("mode") if isinstance(row.get("mode"), int) else None
                    _restore_file_from_backup(src_backup, dest, mode)
                    if dest.name == "user-receipt.json":
                        report.receipt_restored = True
                    report.restored += 1
        except Exception as error:  # noqa: BLE001 - continue best-effort restore and record failure
            report.failed.append(f"{path_str}: {error}")

    for directory in sorted(set(dirs_to_prune), key=lambda p: len(p.parts), reverse=True):
        try:
            if directory.is_dir() and not directory.is_symlink() and not any(directory.iterdir()):
                directory.rmdir()
        except OSError:
            pass

    if not report.failed:
        shutil.rmtree(backup_root, ignore_errors=True)
        report.backup_removed = not backup_root.exists()
    else:
        report.backup_removed = False
        report.restore_command = f"python3 .chaos-engine/install.py rollback --backup {backup_root}"
    return report


def cleanup_install_backup(backup_dir: Path, *, keep_backup: bool = False) -> bool:
    """Remove *backup_dir* on success unless *keep_backup* is True. Returns True if removed."""
    target = Path(backup_dir)
    if keep_backup:
        return False
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)
    return not target.exists()
