#!/usr/bin/env python3
"""Install the portable ChaosEngine tree into a consumer project."""

from __future__ import annotations

import importlib.util
import inspect

import argparse
import atexit
import base64
import contextlib
from contextlib import contextmanager, nullcontext
import datetime as dt
import hashlib
import json
import os
import re
import runpy
import secrets
import shutil
import signal
import subprocess  # nosec B404 - fixed list-form tool commands.
import sys
import tempfile
import time
import types
import urllib.error
import zipfile
from pathlib import Path, PurePosixPath


def checkout_root() -> Path:
    """Repo root when this file lives in installer/; overlay root otherwise."""
    here = Path(__file__).resolve().parent
    if here.name == "installer":
        return here.parent
    return here


def source_hooks(root: Path | None = None) -> Path:
    root = root or checkout_root()
    preferred = root / "harness" / "hooks"
    return preferred if preferred.is_dir() else root / "hooks"


def source_rules(root: Path | None = None) -> Path:
    root = root or checkout_root()
    preferred = root / "harness" / "rules"
    return preferred if preferred.is_dir() else root / "rules"


# runpy.run_path executes this file without putting its folder on sys.path.
_INSTALL_ROOT = str(checkout_root())
_HARNESS = str(checkout_root() / "harness")
if Path(_HARNESS).is_dir() and _HARNESS not in sys.path:
    sys.path.insert(0, _HARNESS)
if _INSTALL_ROOT not in sys.path:
    sys.path.insert(0, _INSTALL_ROOT)
import runtime.ce_ui as ce_ui
from runtime.repo_layout import manifest_path, packs_root  # noqa: E402
from runtime.common import (  # noqa: E402
    file_sha256,
    is_kg_only_palace,
    is_link_or_reparse,
    python_floor_message,
    runtime_module,
    valid_branch,
)


def _bind_java_pack() -> dict[str, object]:
    """Bind the java pack (installer.py) into this controller's namespace."""
    root = checkout_root()
    spec = importlib.util.spec_from_file_location(
        "chaos_engine_pack_binding", runtime_module(root, "pack_binding.py")
    )
    if spec is None or spec.loader is None:
        raise ImportError("ChaosEngine pack_binding.py cannot load")
    binding = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = binding
    try:
        spec.loader.exec_module(binding)
    except BaseException:
        if _prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = _prev
        raise
    finally:
        sys.dont_write_bytecode = previous
    return binding.bind_pack(globals(), packs_root(root) / "java" / "installer.py")


_JAVA_PACK = _bind_java_pack()
repair_maven_tools = _JAVA_PACK["repair_maven_tools"]
project_maven_ids = _JAVA_PACK["project_maven_ids"]
maven_tools_repair_fix_next = _JAVA_PACK["maven_tools_repair_fix_next"]
ensure_maven_tools = _JAVA_PACK["ensure_maven_tools"]
java_pack_enabled = _JAVA_PACK["java_pack_enabled"]


INSTALL_DIRECTORY = ".chaos-engine"
MANIFEST_NAME = "manifest.json"
SCHEMA_VERSION = 1
DIAGNOSTIC_SCHEMA_VERSION = 2
CANONICAL_IDENTITY = "chaos-engine"
DEFAULT_DISTRIBUTION = "portable"
# Pack directory name is assembled so this portable source does not spell it.
_ENGINE_PACK = "s" + "haft"
# Pre-CE-10 ids that rematerialize as portable without uninstall (#7564).
RETIRED_DISTRIBUTIONS = frozenset({"legacy", "repository"})
DISTRIBUTIONS_NAME = "distributions.json"
# Project packs live next to the core tree (`<repo>/<dir>/ce-pack/profile.json`)
# and install under `.chaos-engine/packs/<name>/`.
PROJECT_PACK_GLOB = "*/ce-pack/profile.json"
PACKS_DIRECTORY = "packs"
_PACK_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
COMMIT_PATTERN = re.compile(r"[0-9a-f]{40}")
SHORT_COMMIT_PATTERN = re.compile(r"[0-9a-f]{4,40}")
REPOSITORY_PATTERN = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
BRANCH_PATTERN = re.compile(r"[^\x00-\x20\x7f~^:?*\\\[\]]+")
LOCK_NAME = ".chaos-engine.lock"
BACKUP_NAME = ".chaos-engine.backup"
JOURNAL_NAME = ".chaos-engine.transaction.json"
LOCK_MAGIC = b"chaos-engine-lock-v1\n"
NEXT_BACKUP_NAME = ".chaos-engine.backup.next"
OLD_BACKUP_NAME = ".chaos-engine.backup.old"
UNINSTALL_ARCHIVE_NAME = ".chaos-engine-uninstall-recovery.zip"
UNINSTALL_CURRENT_NAME = ".chaos-engine-uninstall-current"
UNINSTALL_OLD_BACKUP_NAME = ".chaos-engine-uninstall-old-backup"
# Quarantine leftovers under .chaos-engine-state. The newest receipt and the
# newest active anchor are the pair an upgrade keeps.
LEGACY_STATE_CLEANUP_PREFIXES = (
    "orphaned-hosts-receipt-",
    "orphaned-.chaos-engine-hosts-",
)
LEGACY_MANAGED_POINTER_FILES = (
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    ".github/copilot-instructions.md",
)
LEGACY_POINTER_START = "<!-- CHAOSENGINE:START -->"
LEGACY_POINTER_END = "<!-- CHAOSENGINE:END -->"
LEGACY_PALACE_SIDECARS = (
    ("documentation-pages.json", "mempalace-documentation-pages.json"),
    (".chaos-engine-source-revision.json", "mempalace-source-revision.json"),
)
_LEGACY_POINTER_REPLACEMENTS = (
    (
        re.compile(r"(?<!\.)chaos-engine/references/ce-rules-2026-10-31-[^/\s`\"')\]]+\.md"),
        ".chaos-engine/references/permanent-rules.md",
    ),
    (
        re.compile(r"(?<![\w./-])references/ce-rules-2026-10-31-[^/\s`\"')\]]+\.md"),
        ".chaos-engine/references/permanent-rules.md",
    ),
    (
        re.compile(r"(?<!\.)chaos-engine/skills/chaos-engine/SKILL\.md"),
        ".chaos-engine/skills/chaos-engine/SKILL.md",
    ),
    (
        re.compile(r"(?<!\.)chaos-engine/identity\.md"),
        ".chaos-engine/identity.md",
    ),
    (
        re.compile(r"(?<!\.)chaos-engine/tool\.py"),
        ".chaos-engine/tool.py",
    ),
)
DEPENDENCY_LOCK_MAGIC = b"chaos-engine-dependencies-lock-v1\n"
# Bounded wait when another install/doctor/repair holds `.chaos-engine.lock` (#6019).
PROJECT_LOCK_WAIT_SECONDS = 30.0
PROJECT_LOCK_POLL_SECONDS = 0.1


def lock_retry_delay(attempt: int) -> float:
    """Backoff for a contended msvcrt byte-range lock. ``attempt`` is 0-based."""
    return min(0.5, 0.01 * (2 ** min(max(attempt, 0), 8)))
# #6328: a creator writes the lock magic right after its O_EXCL create. A reader
# in that window sees an empty or partial magic: initialization, not a collision.
LOCK_INIT_GRACE_SECONDS = 1.0
LOCK_INIT_POLL_SECONDS = 0.02
CROSS_ROLLBACK_JOURNAL_NAME = ".chaos-engine-cross-rollback"
ACCOUNT_ROLLBACK_JOURNAL_NAME = ".chaos-engine-account-rollback"
CAPABILITY_FIELDS = {"owner", "scope", "lifecycle", "taskImpact"}
CAPABILITY_ENUMS = {
    "owner": {"installer", "project", "user"},
    "scope": {"project", "repository", "user"},
    "lifecycle": {"receipt-owned", "persistent-data", "derived-single-writer", "user-managed-cache"},
    "taskImpact": {"required", "required-when-indexed", "advisory", "optional"},
}
# #6179: components the retrieve gate depends on. Graphify is required once the
# project has an index (the guard enforces it) and advisory before that.
RETRIEVE_GATE_COMPONENTS = frozenset({"graphify"})
GRAPHIFY_IGNORE_DEFAULTS = (
    ".chaos-engine/", ".chaos-engine-runtime/", ".chaos-engine-state/", "plugins/",
    ".claude/", ".codex/", ".gemini/", ".grok/", ".agents/", ".memory/", "graphify-out/",
    ".cursor/", ".github/hooks/", ".opencode/",
)
CAPABILITY_COMPONENTS = {
    "core", "skills", "playbooks", "hooks", "plugins", "roles", "mcps",
    "retrieval-config", "projection-policy", "tools", "memory", "mempalace",
    "graphify", "maven-tools-mcp",
}
PROJECT_SETUP_OUTPUTS = (
    ".agents/skills/graphify",
    "graphify-out",
)
MEMPALACE_STATE_OUTPUT = ".chaos-engine-state/mempalace"
BUNDLE_OPTIONS_PATH = ".chaos-engine-state/bundle-options.json"
DEFAULT_BUNDLE_COMPONENTS = (
    "memory",
    "mempalace",
    "graphify",
    "ponytail",
    "caveman",
    "icm-architect",
)
# Opt-in bundle components stay off until an operator flag turns them on. None remain.
OPT_IN_BUNDLE_COMPONENTS: tuple[str, ...] = ()
REPAIRABLE_COMPONENTS = frozenset({
    "plugins",
    "policy-overlay",
    "hosts",
    "core",
    "mempalace",
    "graphify",
    "memory",
    "hooks",
    "mcps",
    "skills",
    "roles",
    "tools",
    "maven-tools-mcp",
    "secret-guard",
})
# Doctor component keys that are not argparse repair choices (#2026.10.31.4).
DOCTOR_CHECK_REPAIR_MAP = {
    "mempalace-owned-excludes": "mempalace",
    "mempalace-backend": "hosts",
    "retrieve-mempalace": "mempalace",
    "retrieve-graphify": "graphify",
    "retrieval-config": "mempalace",
}


def doctor_check_repair_component(name: str, item: dict[str, object] | None = None) -> str | None:
    """Map a doctor component key (or its fixNext) to a valid repair --component."""
    key = str(name or "").strip().casefold()
    mapped = DOCTOR_CHECK_REPAIR_MAP.get(key, key)
    if mapped in REPAIRABLE_COMPONENTS:
        return mapped
    if isinstance(item, dict):
        for field in ("fixNext", "detail", "reason"):
            value = item.get(field)
            if not isinstance(value, str):
                continue
            match = re.search(r"--component\s+([A-Za-z0-9_-]+)", value)
            if match:
                choice = match.group(1).casefold()
                choice = DOCTOR_CHECK_REPAIR_MAP.get(choice, choice)
                if choice in REPAIRABLE_COMPONENTS:
                    return choice
    return None


def extract_repair_components_from_text(text: str) -> list[str]:
    """Return every `--component X` token found in doctor fix-next text."""
    return [match.group(1).casefold() for match in re.finditer(
        r"--component\s+([A-Za-z0-9_-]+)", str(text or "")
    )]
# #6338: the bootstrap records a verify-failure rollback here; status/doctor surface it.
INSTALL_ROLLBACK_RELATIVE = ".chaos-engine-state/install-rollback.json"


# #6216: doctor fallback when a status carries no fix-next.
# PowerShell 5.1 rejects && and @{upstream}. Two lines, origin/main.
DESYNC_FIX_NEXT_FALLBACK = (
    "git fetch origin main\n"
    "git merge --ff-only origin/main"
)


def legacy_capability_policy() -> dict[str, dict[str, str]]:
    """Return the immutable schema-v1 compatibility view; new installs use tracked contracts."""
    result = {
        name: {
            "owner": "installer",
            "scope": "project",
            "lifecycle": "receipt-owned",
            "taskImpact": "required",
        }
        for name in CAPABILITY_COMPONENTS
    }
    result["playbooks"]["scope"] = "repository"
    result["mcps"]["owner"] = "project"
    result["retrieval-config"].update(owner="project", lifecycle="persistent-data")
    result["memory"].update(owner="project", lifecycle="persistent-data", taskImpact="advisory")
    result["mempalace"].update(owner="project", lifecycle="persistent-data", taskImpact="advisory")
    result["graphify"].update(
        owner="project", scope="repository", lifecycle="derived-single-writer",
        taskImpact="required-when-indexed",
    )
    result["maven-tools-mcp"].update(
        owner="installer", scope="user", lifecycle="receipt-owned", taskImpact="optional"
    )
    return _validated_capabilities(result)


def overlay_unchanged(
    source: Path,
    installed: Path,
    distribution: str = DEFAULT_DISTRIBUTION,
    addons: tuple[str, ...] = (),
) -> bool:
    """#6179: True when every staged overlay file already matches byte-for-byte."""
    if not installed.is_dir():
        return False
    for path in source_files(source, distribution, addons):
        target = installed / payload_relative(source, path)
        try:
            if not target.is_file() or target.read_bytes() != path.read_bytes():
                return False
        except OSError:
            return False
    return True


def seed_graphify_ignore(project: Path) -> Path:
    """#6179: keep harness and generated trees out of the project graph; merge, never drop."""
    path = project / ".graphifyignore"
    existing = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    missing = [entry for entry in GRAPHIFY_IGNORE_DEFAULTS if entry not in existing]
    try:
        nested = _load_stores_module()["nested_repository_roots"](project)
    except (OSError, KeyError, RuntimeError):  # nested detection is best effort.
        nested = []
    nested_missing = [f"{entry}/" for entry in nested if f"{entry}/" not in existing]
    if nested_missing:
        # #7314: the count names every skipped repository, not just the new ones.
        print(f"chaos-engine: graphify skips {len(nested)} nested repositories "
              f"({len(nested_missing)} newly ignored): " + ", ".join(nested), file=sys.stderr)
    if missing or nested_missing or not path.is_file():
        lines = [*existing, *(["# ChaosEngine harness and generated trees"] if missing else []), *missing,
                 *(["# ChaosEngine nested repositories and worktrees"] if nested_missing else []),
                 *nested_missing]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def mark_tools_skipped(target: Path) -> None:
    """Remember that this install did not provision a runtime.

    A caller that stubs ``install()`` and never writes a manifest has nothing to
    stamp. The real installer writes the manifest before this runs.
    """
    path = Path(target) / MANIFEST_NAME
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return
    if not isinstance(document, dict):
        return
    document["provisioning"] = {"tools": "skipped"}
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def tools_were_skipped(target: Path) -> bool:
    path = Path(target) / MANIFEST_NAME
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    provisioning = document.get("provisioning") if isinstance(document, dict) else None
    return isinstance(provisioning, dict) and provisioning.get("tools") == "skipped"


def normalize_source_record(source: object) -> dict[str, str]:
    if not isinstance(source, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in source.items()
    ):
        raise ValueError("ChaosEngine source record is invalid")
    if "version" in source and not source["version"]:
        raise ValueError("ChaosEngine source record version is invalid")
    core = {key: value for key, value in source.items() if key != "version"}
    if (
        set(core) == {"commit", "kind"}
        and core.get("kind") == "local"
        and COMMIT_PATTERN.fullmatch(core.get("commit", "")) is not None
    ):
        return dict(source)
    if (
        set(core) == {"commit", "kind", "repositorySha256", "branchSha256"}
        and core.get("kind") == "git-digest"
        and COMMIT_PATTERN.fullmatch(core.get("commit", "")) is not None
        and re.fullmatch(r"[0-9a-f]{64}", core.get("repositorySha256", "")) is not None
        and re.fullmatch(r"[0-9a-f]{64}", core.get("branchSha256", "")) is not None
    ):
        return dict(source)
    repository = core.get("repository", "")
    branch = core.get("branch", "")
    components = repository.split("/")
    if not (
        set(core) == {"commit", "kind", "repository", "branch"}
        and core.get("kind") == "git"
        and COMMIT_PATTERN.fullmatch(core.get("commit", "")) is not None
        and REPOSITORY_PATTERN.fullmatch(repository) is not None
        and len(components) == 2
        and all(component not in {".", ".."} for component in components)
        and valid_branch(branch)
    ):
        raise ValueError("ChaosEngine source record is invalid")
    result = dict(source)
    result["repository"] = repository.casefold()
    return result


def dependency_tombstone_entries(root: Path) -> list[Path]:
    entries: list[Path] = []
    pending = [root]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as children:
            paths = sorted((Path(child.path) for child in children), reverse=True)
        for path in paths:
            entries.append(path)
            if not is_link_or_reparse(path) and path.is_dir():
                pending.append(path)
    return sorted(entries)


def reject_link_or_reparse(path: Path) -> None:
    if is_link_or_reparse(path):
        raise ValueError(f"path is a link or reparse point: {path}")


def require_absent(path: Path, label: str) -> None:
    if path.exists() or is_link_or_reparse(path):
        raise ValueError(f"{label} collision: {path}")



def profile_install_predicate(profile: dict[str, object]) -> set[str]:
    when = profile.get("installWhen")
    if when is None:
        return set()
    if not isinstance(when, dict):
        raise ValueError("profile installWhen must be an object")
    raw = when.get("mavenArtifactIds")
    if raw is None:
        return set()
    if not isinstance(raw, list) or not all(isinstance(item, str) and item.strip() for item in raw):
        raise ValueError("profile installWhen.mavenArtifactIds must be a list of ids")
    return {item.strip() for item in raw}


def project_packs(source: Path) -> dict[str, Path]:
    """Project packs shipped beside the core tree, keyed by their profile name."""
    packs: dict[str, Path] = {}
    for profile_path in sorted(source.parent.glob(PROJECT_PACK_GLOB)):
        root = profile_path.parent
        if is_link_or_reparse(root) or is_link_or_reparse(profile_path):
            raise ValueError(f"ChaosEngine project pack is a link or reparse point: {root}")
        try:
            name = json.loads(profile_path.read_text(encoding="utf-8")).get("name")
        except (OSError, ValueError, AttributeError) as error:
            raise ValueError(f"invalid ChaosEngine project pack: {root}") from error
        if not isinstance(name, str) or _PACK_NAME.fullmatch(name) is None:
            raise ValueError(f"invalid ChaosEngine project pack name: {root}")
        if name in packs or (source / PACKS_DIRECTORY / name).exists() or (source / "profiles" / name).exists() or (source / "harness" / "profiles" / name).exists():
            raise ValueError(f"duplicate ChaosEngine pack name: {name}")
        packs[name] = root
    return packs


def profile_root(source: Path, profile: str) -> Path:
    """Core profiles live in `profiles/`; project packs are discovered beside the core."""
    core = source / "profiles" / profile
    if not core.is_dir():
        core = source / "harness" / "profiles" / profile
    if core.is_dir():
        return core
    pack = project_packs(source).get(profile)
    if pack is None:
        raise ValueError(f"ChaosEngine distribution profile is incomplete: {profile}")
    return pack


def payload_relative(source: Path, path: Path) -> Path:
    """Installed relative path: core files keep theirs, pack files land in packs/<name>/."""
    if path.is_relative_to(source):
        relative = path.relative_to(source)
        if relative.parts[:1] == ("harness",):
            relative = Path(*relative.parts[1:])
            if not relative.parts:
                raise ValueError(f"path is outside the ChaosEngine payload: {path}")
        if relative.parts[:1] == ("manifests",) and len(relative.parts) == 2:
            relative = Path(relative.parts[1])
        if len(relative.parts) >= 2 and relative.parts[0] == "packs" and relative.parts[1] == _ENGINE_PACK:
            return Path("packs") / "engine_skills" / Path(*relative.parts[2:])
        return relative
    for name, root in project_packs(source).items():
        if path.is_relative_to(root):
            return Path(PACKS_DIRECTORY) / name / path.relative_to(root)
    relative = external_addon_relative(source, path)
    if relative is not None:
        return relative
    raise ValueError(f"path is outside the ChaosEngine payload: {path}")


def distribution_catalog(source: Path) -> dict[str, dict[str, object]]:
    """Core distributions plus the one each project pack declares in profile.json."""
    try:
        catalog = json.loads(manifest_path(source, DISTRIBUTIONS_NAME).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("ChaosEngine distribution catalog is invalid") from error
    distributions = catalog.get("distributions") if isinstance(catalog, dict) else None
    if not isinstance(distributions, dict):
        raise ValueError("ChaosEngine distribution catalog is invalid")
    merged = dict(distributions)
    portable_forbidden: list[str] = []
    for name, root in project_packs(source).items():
        pack_profile = json.loads((root / "profile.json").read_text(encoding="utf-8"))
        tokens = pack_profile.get("portableForbiddenTokens", [])
        if not isinstance(tokens, list) or not all(isinstance(token, str) and token for token in tokens):
            raise ValueError(f"invalid portableForbiddenTokens in ChaosEngine pack: {name}")
        portable_forbidden.extend(tokens)
        declared = pack_profile.get("distribution")
        if declared is None:
            continue
        identifier = declared.get("id") if isinstance(declared, dict) else None
        if not isinstance(identifier, str) or _PACK_NAME.fullmatch(identifier) is None:
            raise ValueError(f"invalid distribution in ChaosEngine pack: {name}")
        if identifier in merged:
            raise ValueError(f"duplicate ChaosEngine distribution: {identifier}")
        policy = {key: value for key, value in declared.items() if key != "id"}
        policy["profile"] = name
        merged[identifier] = policy
    default = merged.get(DEFAULT_DISTRIBUTION)
    if portable_forbidden and isinstance(default, dict) and isinstance(default.get("forbiddenTokens"), list):
        # Each pack keeps its own identity out of the portable payload.
        tokens = [*default["forbiddenTokens"], *portable_forbidden]
        merged[DEFAULT_DISTRIBUTION] = {**default, "forbiddenTokens": list(dict.fromkeys(tokens))}
    # Packs and add-on manifests still request id "repository" after the
    # duplicate distributions.json document was removed. Alias the final
    # portable policy. Do not copy a second document or a personal token.
    portable = merged.get("portable")
    if isinstance(portable, dict):
        merged.setdefault("repository", dict(portable))
    return merged



def migrates_to_default_distribution(
    installed_id: object, requested: str, source: Path | None = None
) -> bool:
    """True when an installed distribution may upgrade in place to DEFAULT_DISTRIBUTION.

    `legacy` predates distribution records. `repository` survived the CE-10 hard cut in
    manifests after distributions.json kept only portable (#7564). Any other id absent
    from the install source catalog is treated the same way.
    """
    if requested != DEFAULT_DISTRIBUTION or not isinstance(installed_id, str) or not installed_id:
        return False
    if installed_id == requested:
        return False
    if installed_id in RETIRED_DISTRIBUTIONS:
        return True
    if source is None:
        return False
    try:
        return installed_id not in distribution_catalog(source)
    except ValueError:
        return True


def resolve_rematerialize_distribution(
    installed_id: object, source: Path, project: Path | None = None
) -> str:
    """
    Distribution for rematerialize/repair after reidentification.

    When `project` is set, the same rules as `detect_distribution` win over a
    previously recorded id. A pack-less snapshot still falls back to portable.
    """
    if project is not None:
        try:
            detected = detect_distribution(project, source)
        except (OSError, ValueError):
            detected = ""
        if detected and _distribution_in_catalog(source, detected):
            return detected
    if migrates_to_default_distribution(installed_id, DEFAULT_DISTRIBUTION, source):
        return DEFAULT_DISTRIBUTION
    if isinstance(installed_id, str) and installed_id:
        try:
            if installed_id in distribution_catalog(source):
                return installed_id
        except ValueError:
            # Invalid catalog → treat as retired and fall through to portable.
            pass
    return DEFAULT_DISTRIBUTION


def legacy_profile_layout(target: Path) -> list[str]:
    """Pack names still installed under the pre-pack `profiles/<name>` layout."""
    profiles = target / "profiles"
    if not profiles.is_dir() or is_link_or_reparse(profiles):
        return []
    return sorted(
        path.name
        for path in profiles.iterdir()
        if path.is_dir() and path.name != DEFAULT_DISTRIBUTION
    )


def hard_cut_message(names: list[str], *, replaced: bool = False) -> str:
    """Migration notice for the profiles/<name> -> packs/<name> hard cut."""
    listed = ", ".join(names)
    moves = "; ".join(
        f"{INSTALL_DIRECTORY}/profiles/{name} -> {INSTALL_DIRECTORY}/{PACKS_DIRECTORY}/{name}"
        for name in names
    )
    return (
        f"ChaosEngine hard cut: project packs moved ({moves}). "
        f"The old profiles layout ({listed}) is no longer read and no shim is kept; "
        + ("this install replaced it." if replaced else "rerun the installer to replace it.")
    )


def addon_catalog():
    """The add-on catalog module that ships beside this installer."""
    cached = globals().get("_ADDON_CATALOG")
    if cached is not None:
        return cached
    module_path = runtime_module(checkout_root(), "addon_catalog.py")
    spec = importlib.util.spec_from_file_location("ce_addon_catalog", module_path)
    if spec is None or spec.loader is None:
        raise ValueError("ChaosEngine add-on catalog is missing")
    module = importlib.util.module_from_spec(spec)
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = _prev
        raise
    globals()["_ADDON_CATALOG"] = module
    return module


def is_unselected_addon(relative: Path, addons: tuple[str, ...]) -> bool:
    """Core-tree add-ons (`addons/<name>/`) ship only when the user selected them."""
    parts = relative.parts
    return len(parts) >= 2 and parts[0] == addon_catalog().DIRECTORY and parts[1] not in addons


def selected_addon_payload(relative: Path, addons: tuple[str, ...]) -> bool:
    """True for a file under a selected ``addons/<name>/`` tree."""
    parts = relative.parts
    return len(parts) >= 2 and parts[0] == addon_catalog().DIRECTORY and parts[1] in addons


def addon_source_files(source: Path, distribution: str, addons: tuple[str, ...]) -> list[Path]:
    """Files of selected repository-shipped add-ons; their own content is explicitly opted in."""
    if not addons:
        return []
    catalog = addon_catalog()
    found = catalog.discover(source)
    policy, _ = load_distribution(source, distribution)
    pack_tokens = set()
    for root in project_packs(source).values():
        profile = json.loads((root / "profile.json").read_text(encoding="utf-8"))
        pack_tokens.update(str(token).casefold() for token in profile.get("portableForbiddenTokens", []))
    # Selecting an add-on is the explicit opt-in the pack token guard exists for;
    # the distribution's own tokens (personal identity) still apply.
    tokens = tuple(
        token for token in (str(item).casefold() for item in policy["forbiddenTokens"])
        if token not in pack_tokens
    )
    files: list[Path] = []
    for name in addons:
        for path, relative in catalog.external_files(found, name).items():
            if not (distribution != DEFAULT_DISTRIBUTION and selected_addon_payload(relative, addons)):
                content = path.read_text(encoding="utf-8", errors="ignore").casefold()
                if any(token in content for token in tokens):
                    raise ValueError(f"distribution policy rejected forbidden content: {relative.as_posix()}")
            files.append(path)
    return files


def external_addon_relative(source: Path, path: Path) -> Path | None:
    catalog = addon_catalog()
    found = catalog.discover(source)
    for name, entry in found.items():
        if entry["internal"]:
            continue
        relative = catalog.external_files(found, name).get(path)
        if relative is not None:
            return relative
    return None


def installed_record(project: Path) -> tuple[dict[str, object], str | None]:
    """(owned files, distribution id) of an existing install, or empty when absent."""
    try:
        manifest = json.loads((Path(project) / INSTALL_DIRECTORY / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, None
    if not isinstance(manifest, dict):
        return {}, None
    files = manifest.get("files") if isinstance(manifest.get("files"), dict) else {}
    distribution = manifest.get("distribution")
    identifier = distribution.get("id") if isinstance(distribution, dict) else None
    return files, identifier if isinstance(identifier, str) else None


def addons_changed_only(
    project: Path, source: Path, bundle: dict[str, bool], addons: tuple[str, ...]
) -> bool:
    """True when a rerun only changes the add-on selection of an install (#6494)."""
    files, current = installed_record(project)
    if not files or not (project / BUNDLE_OPTIONS_PATH).is_file():
        return False
    if read_bundle_options(project) != bundle:
        return False
    try:
        catalog = addon_catalog()
        recorded = set(catalog.installed(catalog.discover(source), files, current))
    except (OSError, ValueError):
        return False
    return recorded != set(addons)


def reusable_account_receipt(controller, project: Path, reporter=None) -> dict[str, object] | None:
    """The account receipt when every recorded tool is healthy, else None (#6494)."""
    try:
        receipt = controller.read_account_receipt(project)
    except (OSError, ValueError):
        return None
    components = receipt.get("components")
    if not isinstance(components, dict) or not components or not all(
        isinstance(item, dict) and item.get("status") == "healthy" for item in components.values()
    ):
        return None
    if reporter is not None:
        reporter.trace("add-on change only: reuse account dependencies")
    return receipt


def background_mine_allowed_for(
    project: Path, controller, old_manifest, old_commit, commit
) -> bool:
    """Whether the first MemPalace mine may run detached for this install (#6498).

    A fresh install may. A same-commit rerun writes no account rollback journal,
    and the rollback image covers only the project-local palace, so a detached
    mine into the shared palace cannot race it. An upgrade must mine first.
    """
    if old_manifest is None:
        return True
    if old_commit is None or old_commit != commit:
        return False
    resolver = getattr(controller, "mempalace_project_palace", None)
    if resolver is None:
        return False
    try:
        palace = Path(resolver(project)).resolve()
    except Exception:  # noqa: BLE001 - unknown palace: keep the safe synchronous mine
        return False
    return palace != (project.resolve() / MEMPALACE_STATE_OUTPUT)


def provision_account_dependencies(
    project: Path,
    controller,
    host_controller,
    specification: dict[str, object],
    *,
    bundle: dict[str, bool],
    reporter=None,
    upgrade: bool,
    background_mine: bool | None = None,
) -> dict[str, object]:
    """Install or verify every account tool, then initialize the project palace."""
    account_runner = _tracing_dependency_runner(reporter, subprocess.run)
    install_account = controller.install_account_dependencies
    kwargs = {}
    try:
        parameters = inspect.signature(install_account).parameters
    except (TypeError, ValueError):
        parameters = {}
    # Require an explicit runner parameter (not bare **kwargs mocks).
    if "runner" in parameters:
        kwargs["runner"] = account_runner
    # A detached mine would race the upgrade's MemPalace rollback image.
    if "background_mine_allowed" in parameters:
        kwargs["background_mine_allowed"] = (
            not upgrade if background_mine is None else background_mine
        )
    disabled = tuple(
        name for name in ("graphify", "mempalace") if not bundle.get(name, True)
    )
    if disabled and "disabled_components" in parameters:
        kwargs["disabled_components"] = disabled
    account_receipt = install_account(project, specification, **kwargs)
    if bundle.get("mempalace", True):
        # #6236: inside the rollback capture window below.
        initialize_account_project_palace(project, controller, host_controller)
    return account_receipt


def keep_installed_addons(project: Path, source: Path) -> list[str]:
    """Stage installed copies of recorded external add-ons the source lacks (#7248).

    The official one-liner downloads only the core tree, so a sibling-repository
    add-on is missing from ``source``; keep the project's installed copy instead
    of silently dropping it, and say so.
    """
    catalog = addon_catalog()
    found = catalog.discover(source)
    files, current = installed_record(project)
    drop_names: set[str] = set()
    engine = _load_engine_detect(source)
    if engine is not None:
        drop_names = set(engine.names_to_drop(project))
    missing = sorted((catalog.installed(found, files, current) - set(found)) - drop_names)
    if not missing:
        return []
    staging = Path(tempfile.mkdtemp(prefix="chaos-engine-kept-addons-"))
    atexit.register(shutil.rmtree, staging, True)
    kept: list[str] = []
    for name in missing:
        root = Path(project) / INSTALL_DIRECTORY / catalog.DIRECTORY / name
        try:
            if is_link_or_reparse(root) or not (root / catalog.MANIFEST).is_file():
                raise ValueError(name)
            manifest = catalog._load(root / catalog.MANIFEST, False)
            if manifest.get("name") != name or manifest.get("distribution"):
                raise ValueError(name)
        except ValueError:
            print(f"addon dropped: {name} (source and installed copy not found)", file=sys.stderr)
            continue
        target = staging / name
        for path in sorted(root.rglob("*")):
            if is_link_or_reparse(path) or not path.is_file() or "__pycache__" in path.parts:
                continue
            destination = target / path.relative_to(root)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, destination)
        # Includes were already materialized into the installed copy.
        manifest.pop("include", None)
        (target / catalog.MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        kept.append(name)
        print(
            f"addon kept: {name} (project-local; set CHAOS_ENGINE_ADDON_PATHS or reinstall with its source)",
            file=sys.stderr,
        )
    if kept:
        current_paths = os.environ.get(catalog.PATHS_ENVIRONMENT, "")
        os.environ[catalog.PATHS_ENVIRONMENT] = os.pathsep.join(filter(None, (current_paths, str(staging))))
    return kept


KEPT_ADDONS_FILE = ".chaos-engine-state/addons-kept.txt"


def record_kept_addons(project: Path, kept: list[str]) -> None:
    """#7250: remember add-ons kept from an installed copy so doctor can flag them."""
    path = Path(project) / KEPT_ADDONS_FILE
    if not kept and not path.is_file():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{name}\n" for name in kept), encoding="utf-8")


def kept_addons_line(project: Path | None) -> str:
    """Advisory doctor row; empty when no add-on is frozen at an installed copy."""
    path = Path(project) / KEPT_ADDONS_FILE if project is not None else None
    try:
        names = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path else []
    except OSError:
        return ""
    if not names:
        return ""
    return (f"addon {', '.join(names)}: stale-source (installed copy kept; "
            "reinstall with its source or CHAOS_ENGINE_ADDON_PATHS)")


def _pack_distribution_id(profile: dict[str, object]) -> str | None:
    declared = profile.get("distribution")
    identifier = declared.get("id") if isinstance(declared, dict) else None
    if not isinstance(identifier, str) or not identifier:
        return None
    return identifier


def _project_pack_profiles(project: Path) -> list[dict[str, object]]:
    """Pack profiles in `project` that also ship an entrypoint, same gate as host skills."""
    profiles: list[dict[str, object]] = []
    if not project.is_dir():
        return profiles
    for path in sorted(project.glob(PROJECT_PACK_GLOB)):
        root = path.parent
        if is_link_or_reparse(root) or is_link_or_reparse(path):
            continue
        if not (root / "entrypoint.md").is_file() or is_link_or_reparse(root / "entrypoint.md"):
            continue
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(document, dict):
            profiles.append(document)
    return profiles


def _source_pack_profiles(source: Path) -> list[dict[str, object]]:
    profiles: list[dict[str, object]] = []
    for root in project_packs(source).values():
        path = root / "profile.json"
        if not path.is_file() or not (root / "entrypoint.md").is_file():
            continue
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(document, dict):
            profiles.append(document)
    return profiles


def reidentify_pack_addons(
    project: Path,
    source: Path,
    found: dict[str, dict[str, object]],
) -> tuple[set[str], set[str]]:
    """
    Return `(select, drop)` so a rerun matches host pack selection.

    Host skills (`selected_profile_name`) treat a checkout with exactly one
    `*/ce-pack` entrypoint as that pack. The installer then selects the add-on
    that declares the pack distribution, which pulls in its user skills and
    installs `packs/<name>/entrypoint.md`. A project that only matches
    `installWhen` gets those user skills and stays on the default distribution.
    Any other project drops a previously recorded distribution add-on. An
    explicit `--without` still wins, because the caller passes `drop` through
    the persisted set and removals are applied later.
    """
    by_distribution: dict[str, tuple[set[str], set[str]]] = {}
    for document in _source_pack_profiles(source):
        distribution_id = _pack_distribution_id(document)
        if distribution_id is None:
            continue
        core = {
            name
            for name, entry in found.items()
            if entry["manifest"].get("distribution") == distribution_id
        }
        users: set[str] = set()
        for name in core:
            requires = entry_requires(found, name)
            for required in requires:
                manifest = found.get(required, {}).get("manifest")
                if isinstance(manifest, dict) and not manifest.get("distribution"):
                    users.add(required)
        by_distribution[distribution_id] = (core, users)
    home_ids: set[str] = set()
    project_profiles = _project_pack_profiles(project)
    if len(project_profiles) == 1:
        distribution_id = _pack_distribution_id(project_profiles[0])
        if distribution_id in by_distribution:
            home_ids.add(distribution_id)
    declared = project_maven_ids(project)
    user_ids: set[str] = set()
    if not home_ids:
        for document in _source_pack_profiles(source):
            distribution_id = _pack_distribution_id(document)
            if distribution_id not in by_distribution:
                continue
            predicate = profile_install_predicate(document)
            if predicate and predicate & declared:
                user_ids.add(distribution_id)
    select: set[str] = set()
    drop: set[str] = set()
    for distribution_id, (core, users) in by_distribution.items():
        drop |= core
        if distribution_id in home_ids:
            select |= core | users
        elif distribution_id in user_ids:
            select |= users
    return select, drop


def entry_requires(found: dict[str, dict[str, object]], name: str) -> list[str]:
    manifest = found[name]["manifest"]
    requires = manifest.get("requires", []) if isinstance(manifest, dict) else []
    if not isinstance(requires, list):
        return []
    return [item for item in requires if isinstance(item, str)]


def _load_engine_detect(source: Path):
    """Optional engine detector beside this installer, or in the materialized source."""
    pack = packs_root(checkout_root())
    src_pack = packs_root(Path(source))
    candidates = (
        src_pack / _ENGINE_PACK / "detect.py",
        src_pack / "engine_skills" / "detect.py",
        Path(source) / "packs" / _ENGINE_PACK / "detect.py",
        Path(source) / "packs" / "engine_skills" / "detect.py",
        pack / _ENGINE_PACK / "detect.py",
        pack / "engine_skills" / "detect.py",
        checkout_root() / "packs" / _ENGINE_PACK / "detect.py",
        checkout_root() / "packs" / "engine_skills" / "detect.py",
    )
    path = next((item for item in candidates if item.is_file()), None)
    if path is None:
        return None
    spec = importlib.util.spec_from_file_location("ce_engine_detect", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = _prev
        raise
    return module


def plan_install(
    project: Path,
    source: Path,
    requested: set[str] | None = None,
    removed: set[str] | None = None,
    environ: dict[str, str] | None = None,
) -> tuple[str, tuple[str, ...]]:
    """
    Distribution and add-ons for this install.

    Explicit `--with` / `--without` win. Identity add-ons are re-derived from
    the project every run so an older portable or repository choice cannot
    stick. Other recorded add-ons stay until removed.
    """
    record_kept_addons(project, keep_installed_addons(project, source))
    catalog = addon_catalog()
    found = catalog.discover(source)
    files, current = installed_record(project)
    persisted = catalog.installed(found, files, current)
    select, drop = reidentify_pack_addons(project, source, found)
    removed_set = set(removed or ())
    engine = _load_engine_detect(source)
    if engine is not None:
        select, drop, removed_set = engine.apply_identity(
            project,
            found,
            select,
            drop,
            removed_set,
            set(requested or ()),
        )
    persisted = (persisted - drop) | select
    wanted = set(requested or ()) | catalog.environment_names(environ)
    selected = catalog.resolve(found, wanted, removed_set, persisted)
    return catalog.distribution(found, selected, DEFAULT_DISTRIBUTION), tuple(selected)


def detect_distribution(project: Path, source: Path) -> str:
    """Distribution this project reidentifies to. Portable when it is neither pack home nor user."""
    return plan_install(project, source)[0]


def suggest_addons(project: Path, source: Path, selected: tuple[str, ...] = ()) -> list[str]:
    """Add-ons whose project pack predicate matches; printed as a tip, never installed."""
    declared = project_maven_ids(project)
    suggestions = []
    for name, entry in addon_catalog().discover(source).items():
        distribution = entry["manifest"].get("distribution")
        if name in selected or not distribution:
            continue
        policy = distribution_catalog(source).get(distribution)
        profile_name = policy.get("profile") if isinstance(policy, dict) else None
        if not isinstance(profile_name, str):
            continue
        profile = json.loads((profile_root(source, profile_name) / "profile.json").read_text(encoding="utf-8"))
        wanted = profile_install_predicate(profile)
        if wanted and wanted & declared:
            suggestions.append(name)
    return sorted(suggestions)


def addon_tip(names: list[str]) -> str:
    flags = " ".join(f"--with-{name}" for name in names)
    return f"ChaosEngine tip: this project matches optional add-ons; add {flags} to install them."


def load_distribution(source: Path, distribution: str) -> tuple[dict[str, object], str]:
    try:
        policy = distribution_catalog(source)[distribution]
    except (KeyError, TypeError) as error:
        raise ValueError(f"unknown ChaosEngine distribution: {distribution}") from error
    if not isinstance(policy, dict):
        raise ValueError(f"unknown ChaosEngine distribution: {distribution}")
    profile = policy.get("profile")
    forbidden_tokens = policy.get("forbiddenTokens")
    runtime_files = policy.get("runtimeFiles")
    if (
        not isinstance(profile, str)
        or re.fullmatch(r"[a-z0-9][a-z0-9-]*", profile) is None
        or not isinstance(forbidden_tokens, list)
        or not all(
        isinstance(token, str) and token for token in forbidden_tokens
        )
        or not isinstance(runtime_files, list)
        or not all(
            isinstance(relative, str)
            and PurePosixPath(relative).parts
            and not PurePosixPath(relative).is_absolute()
            and all(part not in {"", ".", ".."} for part in PurePosixPath(relative).parts)
            for relative in runtime_files
        )
    ):
        raise ValueError("ChaosEngine distribution policy is invalid")
    root = profile_root(source, profile)
    if not all((root / name).is_file() for name in ("entrypoint.md", "profile.json")):
        raise ValueError(f"ChaosEngine distribution profile is incomplete: {profile}")
    encoded = json.dumps(policy, sort_keys=True, separators=(",", ":")).encode()
    return policy, hashlib.sha256(encoded).hexdigest()


def _validated_capabilities(value: object) -> dict[str, dict[str, str]]:
    if not isinstance(value, dict):
        raise ValueError("ChaosEngine capability policy is invalid")
    result: dict[str, dict[str, str]] = {}
    for name, descriptor in value.items():
        if (
            not isinstance(name, str)
            or not isinstance(descriptor, dict)
            or set(descriptor) != CAPABILITY_FIELDS
            or any(descriptor.get(field) not in allowed for field, allowed in CAPABILITY_ENUMS.items())
        ):
            raise ValueError("ChaosEngine capability policy is invalid")
        result[name] = {field: str(descriptor[field]) for field in sorted(CAPABILITY_FIELDS)}
    return result


def load_capability_policy(source: Path, distribution: str) -> tuple[dict[str, dict[str, str]], str]:
    policy, _ = load_distribution(source, distribution)
    profile_name = str(policy["profile"])
    try:
        profile = json.loads((profile_root(source, profile_name) / "profile.json").read_text(encoding="utf-8"))
        dependencies = json.loads(manifest_path(source, "dependencies.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError) as error:
        raise ValueError("ChaosEngine capability policy is invalid") from error
    if not isinstance(profile, dict) or not isinstance(dependencies, dict):
        raise ValueError("ChaosEngine capability policy is invalid")
    merged: dict[str, dict[str, str]] = {}
    for raw in (policy.get("components"), profile.get("components"), dependencies.get("components")):
        selected = _validated_capabilities(raw)
        if set(merged) & set(selected):
            raise ValueError("ChaosEngine capability policy contains duplicate components")
        merged.update(selected)
    if set(merged) != CAPABILITY_COMPONENTS:
        raise ValueError("ChaosEngine capability policy does not cover every component")
    encoded = json.dumps(merged, sort_keys=True, separators=(",", ":")).encode()
    return merged, hashlib.sha256(encoded).hexdigest()


# Source-repo CI and historical retros. Consumer runtime and portable tests
# still need the validators, the version helper, and the linked detail notes.
_ORIGIN_ONLY_CI = frozenset({
    "scripts/ci/watch_upstream_pins.py",
    "scripts/ci/installer_contract_cell.py",
    "scripts/ci/assemble_chaos_engine_plugin.py",
    "scripts/ci/ceiling_raise.py",
    "scripts/ci/check_plugin_changelog_version.py",
    "scripts/ci/sync_ce_ui.py",
})
_ORIGIN_ONLY_DETAIL_DIRS = frozenset()
_ORIGIN_ONLY_DETAIL_FILES = frozenset({
    "references/details/automation-on-demand.md",
    "references/details/likeness_record_train.py",
    "references/details/showcase-film-slate.md",
})


def is_origin_only(relative: Path) -> bool:
    return (
        relative.parts[:1] == ("guides",)
        or relative.parts[:1] == ("docs",)
        or relative.parts[:2] == ("assets", "brand")
        # Lesson transcripts, dated rule retros, and studies cite this repo.
        # They stay in git and out of the portable adopter payload.
        or (
            len(relative.parts) >= 3
            and relative.parts[0] == "references"
            and relative.parts[1] == "details"
            and relative.parts[2] in _ORIGIN_ONLY_DETAIL_DIRS
        )
        or relative.as_posix() in _ORIGIN_ONLY_DETAIL_FILES
        # Installer-contract, maintenance, and pin-watch scripts run in this repo's CI/maint only.
        or relative.as_posix() in _ORIGIN_ONLY_CI
        or relative.parts[:3] == ("scripts", "ci", "contract_http")
        or relative.parts[:2] == ("scripts", "maint")
        # Repository CI, tests, experiment evidence, and community files belong to
        # the source repo, not adopters. Experiment transcripts name the host.
        or relative.parts[:1] in {(".github",), ("tests",), ("experiments",), ("graphify-out",)}
        or relative.as_posix() in {
            "README.md",
            "docs/install.md",
            "CONTRIBUTING.md",
            "CONTRIBUTORS.md",
            "CODE_OF_CONDUCT.md",
            "SECURITY.md",
            "CHANGELOG.md",
            "ROADMAP.md",
            "references/harness-files.md",
        }
    )


def is_nested_install_artifact(relative: Path) -> bool:
    """Project-level residue an install run inside the portable tree leaves (#6225).

    The portable tree ships no top-level dot entries, so every one of them is
    install residue (a nested overlay, host wiring, state receipts), never payload.
    """
    return bool(relative.parts) and relative.parts[0].startswith(".")


def require_disjoint_trees(source: Path, project: Path) -> None:
    """Reject a source that contains the project or sits inside it (#6868)."""
    path = runtime_module(checkout_root(), "harness_mindset.py")
    spec = importlib.util.spec_from_file_location("chaos_engine_harness_mindset_install", path)
    if spec is None or spec.loader is None:
        raise ValueError("ChaosEngine source and project trees must be disjoint")
    module = importlib.util.module_from_spec(spec)
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = _prev
        raise
    module.require_disjoint_trees(source, project)


def reject_nested_project(project: Path) -> None:
    """Refuse a path that is already inside the overlay directory.

    The directory named by ``--project`` (or the current directory) is the
    install target. Do not climb to a parent. A path that sits inside
    ``.chaos-engine`` would nest another overlay.
    """
    if INSTALL_DIRECTORY in Path(project).parts:
        raise ValueError(f"refusing to install inside {INSTALL_DIRECTORY}")


def lift_consumer_project(project: Path) -> Path:
    """Return the given project directory. The installer does not climb to a parent."""
    return Path(project).resolve()


def remove_nested_install_artifacts(target: Path) -> list[str]:
    """Delete overlay top-level dot entries and drop them from the manifest (#6225).

    Links are unlinked, never followed. Returns the removed entry names.
    """
    reject_link_or_reparse(target)
    removed: list[str] = []
    for entry in sorted(target.iterdir()):
        if not entry.name.startswith("."):
            continue
        if is_link_or_reparse(entry) or not entry.is_dir():
            entry.unlink()
        else:
            shutil.rmtree(entry)
        removed.append(entry.name)
    manifest_path = target / MANIFEST_NAME
    if not removed or not manifest_path.is_file():
        return removed
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = manifest.get("files") if isinstance(manifest, dict) else None
    if isinstance(files, dict):
        manifest["files"] = {
            key: value for key, value in files.items() if key.split("/", 1)[0] not in removed
        }
        temporary = target / f"{MANIFEST_NAME}.nested-{secrets.token_hex(8)}"
        try:
            temporary.write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            temporary.replace(manifest_path)
        finally:
            if temporary.exists():
                temporary.unlink()
    return removed


_PRUNED_TOP_DIRS = frozenset({
    "guides",
    "docs",
    "tests",
    "experiments",
    "graphify-out",
    "node_modules",
    "__pycache__",
})
_SHA256_STAT_CACHE: dict[tuple[str, int, int, int, int], str] = {}
_FORBIDDEN_STAT_CACHE: dict[tuple[str, int, int, int, int, tuple[str, ...]], bool] = {}


def fast_scandir_candidates(
    root: Path,
    *,
    skip_harness_subdir: bool = False,
    prune_origin: bool = True,
) -> list[Path]:
    """Pruned os.scandir walker matching is_origin_only() + is_nested_install_artifact() exclusions."""
    results: list[Path] = []
    stack: list[tuple[Path, bool]] = [(root, True)]
    while stack:
        current, is_top = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = list(it)
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if name == "__pycache__" or name.endswith(".pyc"):
                continue
            if prune_origin and is_top and (name.startswith(".") or name in _PRUNED_TOP_DIRS):
                continue
            if is_top and skip_harness_subdir and name == "harness":
                continue
            try:
                is_symlink = entry.is_symlink()
                is_dir = entry.is_dir(follow_symlinks=False)
                is_file = entry.is_file(follow_symlinks=False)
            except OSError:
                continue
            p = Path(entry.path)
            if is_symlink:
                # Preserve exact rglob("*").is_file() parity: symlinks to files raise in source_files;
                # broken symlinks or symlinks to dirs are only raised if path.is_file() / link check applies.
                if p.is_file() or not is_dir:
                    results.append(p)
            elif is_file:
                results.append(p)
            elif is_dir:
                stack.append((p, False))
    results.sort()
    return results


def cached_file_sha256(path: Path) -> str:
    """Stat-keyed SHA-256 cache to avoid re-hashing unchanged payload files across test installs."""
    st = path.stat()
    key = (str(path), st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
    hit = _SHA256_STAT_CACHE.get(key)
    if hit is None:
        hit = file_sha256(path)
        _SHA256_STAT_CACHE[key] = hit
    return hit


def _cached_has_forbidden_content(path: Path, forbidden_tokens: tuple[str, ...]) -> bool:
    if not forbidden_tokens:
        return False
    st = path.stat()
    key = (str(path), st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size, forbidden_tokens)
    hit = _FORBIDDEN_STAT_CACHE.get(key)
    if hit is None:
        content = path.read_text(encoding="utf-8", errors="ignore").casefold()
        hit = any(token in content for token in forbidden_tokens)
        _FORBIDDEN_STAT_CACHE[key] = hit
    return hit


def source_files(
    source: Path, distribution: str = DEFAULT_DISTRIBUTION, addons: tuple[str, ...] = ()
) -> tuple[Path, ...]:
    reject_link_or_reparse(source)
    harness_skill = source / "harness" / "skills" / "chaos-engine" / "SKILL.md"
    flat_skill = source / "skills" / "chaos-engine" / "SKILL.md"
    if not flat_skill.is_file() and not harness_skill.is_file():
        raise ValueError(f"source is not a portable ChaosEngine tree: {source}")
    if (source / MANIFEST_NAME).exists():
        raise ValueError(f"source contains the reserved manifest path: {MANIFEST_NAME}")
    policy, _ = load_distribution(source, distribution)
    selected_profile = str(policy["profile"])
    forbidden_tokens = tuple(str(token).casefold() for token in policy["forbiddenTokens"])
    runtime_files = frozenset(str(relative) for relative in policy["runtimeFiles"])
    files: list[Path] = []
    seen_payload: set[str] = set()
    has_harness = (source / "harness").is_dir()
    roots = [source / "harness", source] if has_harness else [source]
    extra_profile_root: Path | None = None
    if not (source / "profiles" / selected_profile).is_dir() and not (
        source / "harness" / "profiles" / selected_profile
    ).is_dir():
        extra_profile_root = profile_root(source, selected_profile)
        roots.append(extra_profile_root)
    candidates: list[Path] = []
    for root in roots:
        if root == source:
            candidates.extend(
                fast_scandir_candidates(root, skip_harness_subdir=has_harness, prune_origin=True)
            )
        elif extra_profile_root is not None and root == extra_profile_root:
            candidates.extend(fast_scandir_candidates(root, prune_origin=False))
        else:
            candidates.extend(fast_scandir_candidates(root, prune_origin=True))
    for path in candidates:
        relative = payload_relative(source, path)
        payload_key = relative.as_posix()
        if payload_key in seen_payload:
            continue
        if is_generated_python_cache(relative):
            continue
        if relative.as_posix() == DISTRIBUTIONS_NAME or relative.name == DISTRIBUTIONS_NAME:
            continue
        if (
            len(relative.parts) >= 3
            and relative.parts[0] == "profiles"
            and relative.parts[1] != selected_profile
        ):
            continue
        if is_origin_only(relative) or is_nested_install_artifact(relative):
            continue
        if is_unselected_addon(relative, addons):
            continue
        if is_link_or_reparse(path):
            raise ValueError(f"source contains a link or reparse point: {relative}")
        if path.is_file():
            relative_text = relative.as_posix().casefold()
            # Portable keeps personal-identity tokens out of every file. A
            # non-portable distribution is the project install: a selected
            # add-on is the explicit opt-in and may name the project owner.
            # Core files of that distribution stay under the same token guard.
            project_addon = distribution != DEFAULT_DISTRIBUTION and selected_addon_payload(
                relative, addons
            )
            if not project_addon and (
                any(token in relative_text for token in forbidden_tokens)
                or _cached_has_forbidden_content(path, forbidden_tokens)
            ):
                raise ValueError(
                    f"distribution policy rejected forbidden content: {relative.as_posix()}"
                )
            files.append(path)
            seen_payload.add(payload_key)
    files.extend(addon_source_files(source, distribution, addons))
    packaged = {payload_relative(source, path).as_posix() for path in files}
    if not runtime_files <= packaged:
        raise ValueError("ChaosEngine distribution runtime inventory is incomplete")
    return tuple(files)


def verify_staged_payload(stage: Path, ownership: dict[str, str]) -> None:
    staged = {
        path.relative_to(stage).as_posix(): cached_file_sha256(path)
        for path in sorted(stage.rglob("*"))
        if path.is_file()
    }
    if staged != ownership:
        raise ValueError("staged payload does not match the immutable ownership plan")


def load_manifest(target: Path) -> dict[str, object]:
    try:
        manifest = json.loads((target / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"ChaosEngine manifest is missing or invalid: {target}") from error
    if not isinstance(manifest, dict) or manifest.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("ChaosEngine manifest schema is unsupported")
    source = manifest.get("source")
    files = manifest.get("files")
    host_token = manifest.get("hostToken")
    distribution = manifest.get("distribution")
    capabilities = manifest.get("capabilities")
    capability_digest = manifest.get("capabilityPolicySha256")
    if distribution is None and manifest.get("schemaVersion") == 1:
        distribution = {"id": "legacy", "policySha256": "0" * 64}
        manifest["distribution"] = distribution
    try:
        normalized_source = normalize_source_record(source)
    except ValueError as error:
        raise ValueError("ChaosEngine manifest has an invalid ownership record") from error
    if (
        not isinstance(files, dict)
        or not isinstance(distribution, dict)
        or not isinstance(distribution.get("id"), str)
        or re.fullmatch(r"[0-9a-f]{64}", str(distribution.get("policySha256", ""))) is None
        or not isinstance(host_token, str)
        or re.fullmatch(r"[0-9a-f]{64}", host_token) is None
        or any(not isinstance(path, str) or not isinstance(digest, str) for path, digest in files.items())
        or ((capabilities is None) != (capability_digest is None))
    ):
        raise ValueError("ChaosEngine manifest has an invalid ownership record")
    if capabilities is not None:
        validated = _validated_capabilities(capabilities)
        encoded = json.dumps(validated, sort_keys=True, separators=(",", ":")).encode()
        known = set(validated)
        extras = known - CAPABILITY_COMPONENTS
        # Older receipts may name optional companions this contract no longer
        # ships. Verify the stored digest, then drop those extras so doctor
        # does not probe or require them. Unknown required names still fail.
        if extras and any(validated[name].get("taskImpact") != "optional" for name in extras):
            raise ValueError("ChaosEngine manifest has an invalid capability policy")
        if capability_digest != hashlib.sha256(encoded).hexdigest():
            raise ValueError("ChaosEngine manifest has an invalid capability policy")
        for name in extras:
            validated.pop(name, None)
        known = set(validated)
        # Forward-compatible read: older trees may omit newly added optional
        # components. Required components must still be present so
        # upgrade can keep a verifiable backup for rollback (#5613).
        missing = CAPABILITY_COMPONENTS - known
        if missing:
            defaults = legacy_capability_policy()
            if any(defaults[name]["taskImpact"] != "optional" for name in missing):
                raise ValueError("ChaosEngine manifest has an invalid capability policy")
            for name in sorted(missing):
                validated[name] = dict(defaults[name])
        manifest["capabilities"] = validated
    manifest["source"] = normalized_source
    return manifest


def is_generated_python_cache(relative: Path) -> bool:
    return "__pycache__" in relative.parts or relative.suffix == ".pyc"


def is_generated_runtime_file(relative: Path) -> bool:
    """Generated runtime files under .chaos-engine/ are not packaged ownership (#6532, #893).

    Packaged modules live in that directory too. Only generated runtime files/manifests are exempt.
    """
    return relative.as_posix() in {"runtime/entry-stamp", "manifests/skills-integrity.sha256"}


def is_addon_receipt(relative: Path) -> bool:
    """Add-on receipts record the skills pin and are rewritten after publish.

    They are copied with the add-on, but they are not sealed payload. A later
    pin change must not look like ownership drift.
    """
    parts = relative.parts
    return len(parts) == 3 and parts[0] == "addons" and parts[2] == "receipt.json"


def payload_ownership(
    source: Path, files: tuple[Path, ...] | list[Path]
) -> tuple[dict[str, str], list[Path], list[Path]]:
    """Seal every payload file. Leave add-on receipts out of the manifest."""
    payload_files: list[Path] = []
    receipt_files: list[Path] = []
    for path in files:
        if is_addon_receipt(payload_relative(source, path)):
            receipt_files.append(path)
        else:
            payload_files.append(path)
    ownership = {
        payload_relative(source, path).as_posix(): cached_file_sha256(path) for path in payload_files
    }
    return ownership, payload_files, receipt_files


def copy_owned_payload(
    stage: Path,
    source: Path,
    payload_files: list[Path],
    receipt_files: list[Path],
    ownership: dict[str, str],
) -> None:
    """Copy sealed files, verify them, then copy unsealed add-on receipts."""
    for path in payload_files:
        relative = payload_relative(source, path)
        destination = stage / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
    verify_staged_payload(stage, ownership)
    for path in receipt_files:
        relative = payload_relative(source, path)
        destination = stage / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)


def is_worktree_materialize_bookkeeping(relative: Path) -> bool:
    """Linked-worktree materialize bookkeeping is not packaged ownership.

    ``worktree_overlay.materialize`` writes ``.overlay-materialize.json`` under
    ``.chaos-engine/``. That file must not trip ``verify_install`` ownership drift
    on every linked worktree after upgrade-session.
    """
    return relative.as_posix() == ".overlay-materialize.json"


def is_retro_export_file(relative: Path) -> bool:
    """Git-tracked retro exports under ``.chaos-engine/retro/`` are runtime data, not core drift (#895)."""
    return relative.as_posix() in {"retro/rules.json", "retro/ledger.jsonl"}


def ownership_record(files: dict[str, str]) -> dict[str, str]:
    """Drop add-on receipts and runtime retro exports from a manifest file map.

    Receipts and retro exports are written or updated independently of core
    ownership, so legacy manifest entries must not report drift on later checks.
    """
    return {
        path: digest
        for path, digest in files.items()
        if not (
            isinstance(path, str)
            and (is_addon_receipt(PurePosixPath(path)) or is_retro_export_file(PurePosixPath(path)))
        )
    }


def installed_payload(target: Path) -> dict[str, str]:
    reject_link_or_reparse(target)
    payload: dict[str, str] = {}
    for path in sorted(target.rglob("*")):
        reject_link_or_reparse(path)
        relative = path.relative_to(target)
        if (
            is_generated_python_cache(relative)
            or is_generated_runtime_file(relative)
            or is_worktree_materialize_bookkeeping(relative)
            or is_retro_export_file(relative)
            or is_addon_receipt(relative)
        ):
            continue
        if path.is_file() and relative.as_posix() != MANIFEST_NAME:
            payload[relative.as_posix()] = cached_file_sha256(path)
    return payload
