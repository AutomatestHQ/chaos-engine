#!/usr/bin/env python3
"""Install and remove receipt-bound project adapters for coding agents."""

from __future__ import annotations

import contextlib

import base64
import ctypes
import errno
import hashlib
import hmac
import importlib.util
import json
import os
import platform
import re
import secrets
import shlex
import shutil
import sqlite3
import stat
import subprocess  # nosec B404 - probes resolved local tool executables.
import sys
import time
from pathlib import Path, PurePosixPath

if "_ce_load_module" not in globals():
    try:
        from hooks._part_loader import (
            load_cached as _ce_load_cached,
            load_module as _ce_load_module,
            load_optional as _ce_load_optional,
        )
    except ImportError:
        _ce_root = str(Path(__file__).resolve().parents[2])
        if _ce_root not in sys.path:
            sys.path.insert(0, _ce_root)
        from hooks._part_loader import (
            load_cached as _ce_load_cached,
            load_module as _ce_load_module,
            load_optional as _ce_load_optional,
        )


def _load_common():
    try:
        import runtime.common as module
    except ImportError:
        module = _ce_load_module("runtime.common", Path(__file__).resolve().parent / "common.py", cache=True)
    return module


is_link_or_reparse = _load_common().is_link_or_reparse


def _source_root() -> Path:
    """Repo root when runtime lives under harness/; overlay/runtime parent otherwise."""
    runtime = Path(__file__).resolve().parent
    parent = runtime.parent
    return parent.parent if parent.name == "harness" else parent


def _layout_vendor_root():
    try:
        from runtime.repo_layout import vendor_root
    except ImportError:
        from repo_layout import vendor_root
    return vendor_root(_source_root())


def _bind_java_pack() -> dict[str, object]:
    """Bind the java pack (maven_tools.py) into this controller's namespace."""
    runtime = Path(__file__).resolve().parent
    repo = _source_root()
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        binding = _ce_load_module("chaos_engine_pack_binding", runtime / "pack_binding.py")
    finally:
        sys.dont_write_bytecode = previous
    try:
        from runtime.repo_layout import packs_root
    except ImportError:
        from repo_layout import packs_root
    return binding.bind_pack(globals(), packs_root(repo) / "java" / "maven_tools.py")


_JAVA_PACK = _bind_java_pack()
LEGACY_MAVEN_TOOLS_SERVER = _JAVA_PACK["LEGACY_MAVEN_TOOLS_SERVER"]
remove_exact_legacy_native_maven_codex_block = _JAVA_PACK["remove_exact_legacy_native_maven_codex_block"]
maven_tools_data_root = _JAVA_PACK["maven_tools_data_root"]
maven_tools_cache_root = _JAVA_PACK["maven_tools_cache_root"]
exact_legacy_native_maven_server = _JAVA_PACK["exact_legacy_native_maven_server"]
discover_maven_tools_runtime = _JAVA_PACK["discover_maven_tools_runtime"]
_add_maven_server = _JAVA_PACK["_add_maven_server"]


RECEIPT_NAME = ".chaos-engine-hosts.json"
ROLLBACK_PREVIOUS_RECEIPT = "rollbackPreviousReceipt"
ROLLBACK_PREVIOUS_ACCOUNT_RECEIPT = "rollbackPreviousAccountReceipt"
ROLLBACK_PREVIOUS_MEMPALACE_STATE = "rollbackPreviousMempalaceState"
ANCHOR_NAME = ".chaos-engine-hosts.anchor"
ACTIVE_ANCHOR_PREFIX = ".chaos-engine-hosts.active-"
REMOVING_ANCHOR_PREFIX = ".chaos-engine-hosts.removing-"
STATE_ANCHOR_DIR = ".chaos-engine-state"
STATE_ACTIVE_ANCHOR_PREFIX = "hosts.active-"
STATE_REMOVING_ANCHOR_PREFIX = "hosts.removing-"
ANCHOR_TOKEN = re.compile(r"^[0-9a-f]{64}$")
SCHEMA_VERSION = 1
PLUGIN_NAME = "chaos-engine"
def _vendor_pin_commit(name: str, root: Path | None = None) -> str:
    """Read one vendored companion commit from that companion's PIN.json."""
    base = Path(root) if root is not None else _source_root()
    try:
        from runtime.repo_layout import vendor_root
    except ImportError:
        from repo_layout import vendor_root
    pin = vendor_root(base) / name / "PIN.json"
    if not pin.is_file():
        pin = base / "vendor" / name / "PIN.json"
    document = json.loads(pin.read_text(encoding="utf-8"))
    commit = document.get("commit") if isinstance(document, dict) else None
    if not isinstance(commit, str) or re.fullmatch(r"[0-9a-f]{40}", commit) is None:
        raise ValueError(f"vendor pin commit is invalid: {name}")
    return commit


CAVEMAN_PLUGIN_NAME = "caveman"
CAVEMAN_PLUGIN_VERSION = "0.1.0"
CAVEMAN_UPSTREAM_COMMIT = _vendor_pin_commit("caveman")
PONYTAIL_PLUGIN_NAME = "ponytail"
PONYTAIL_PLUGIN_VERSION = "0.1.0"
PONYTAIL_UPSTREAM_COMMIT = _vendor_pin_commit("ponytail")
ICM_ARCHITECT_PLUGIN_NAME = "icm-architect"
ICM_ARCHITECT_PLUGIN_VERSION = "0.1.0"
ICM_ARCHITECT_UPSTREAM_COMMIT = _vendor_pin_commit("icm-architect")
# Intensity companions (SessionStart required) stay caveman/ponytail.
# ICM Architect is an installer-owned advisory skill companion (#6001).
COMPANION_PLUGIN_NAMES = (
    CAVEMAN_PLUGIN_NAME,
    PONYTAIL_PLUGIN_NAME,
    ICM_ARCHITECT_PLUGIN_NAME,
)
INTENSITY_COMPANION_PLUGIN_NAMES = (CAVEMAN_PLUGIN_NAME, PONYTAIL_PLUGIN_NAME)
ADVISORY_COMPANION_PLUGIN_NAMES = (ICM_ARCHITECT_PLUGIN_NAME,)
MEMORY_SCHEMA_FILES = (
    "config.schema.json",
    "object.schema.json",
    "relation.schema.json",
    "event.schema.json",
    "patch.schema.json",
)
SQLITE_EXACT_SCHEMA = {
    "meta": {"key": ("TEXT", 0, 1), "value": ("TEXT", 1, 0)},
    "collections": {
        "id": ("INTEGER", 0, 1),
        "name": ("TEXT", 1, 0),
        "dimension": ("INTEGER", 0, 0),
        "created_at": ("TEXT", 1, 0),
    },
    "documents": {
        "collection_id": ("INTEGER", 1, 1),
        "id": ("TEXT", 1, 2),
        "document": ("TEXT", 1, 0),
        "metadata_json": ("TEXT", 1, 0),
        "embedding": ("BLOB", 1, 0),
        "dim": ("INTEGER", 1, 0),
        "created_at": ("TEXT", 1, 0),
        "updated_at": ("TEXT", 1, 0),
    },
}
SQLITE_EXACT_INDEXES = {
    "collections": {(1, ("name",))},
    "documents": {
        (0, ("collection_id",)),
        (1, ("collection_id", "id")),
    },
}
MEMPALACE_MCP_ENV = {
    "MEMPALACE_EMBEDDING_MODEL": "minilm",
    "MEMPALACE_BACKEND": "sqlite_exact",
}
MEMPALACE_MCP_ENV_TOML = (
    'env = { MEMPALACE_EMBEDDING_MODEL = "minilm", '
    'MEMPALACE_BACKEND = "sqlite_exact" }\n'
)
CHROMA_SCHEMA = {
    "collections": {
        "id": ("TEXT", 0, 1), "name": ("TEXT", 1, 0),
        "dimension": ("INTEGER", 0, 0), "database_id": ("TEXT", 1, 0),
        "config_json_str": ("TEXT", 0, 0), "schema_str": ("TEXT", 0, 0),
    },
    "segments": {
        "id": ("TEXT", 0, 1), "type": ("TEXT", 1, 0),
        "scope": ("TEXT", 1, 0), "collection": ("TEXT", 1, 0),
    },
    "embeddings_queue": {
        "seq_id": ("INTEGER", 0, 1), "created_at": ("TIMESTAMP", 1, 0),
        "operation": ("INTEGER", 1, 0), "topic": ("TEXT", 1, 0),
        "id": ("TEXT", 1, 0), "vector": ("BLOB", 0, 0),
        "encoding": ("TEXT", 0, 0), "metadata": ("TEXT", 0, 0),
    },
}
LEGACY_MANAGED_PATHS = (
    ".agents/skills/chaos-engine/SKILL.md",
    ".claude/skills/chaos-engine/SKILL.md",
    ".github/skills/chaos-engine/SKILL.md",
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    ".github/copilot-instructions.md",
    ".mcp.json",
    ".gemini/settings.json",
    ".codex/config.toml",
)


def default_mempalace_wing(project_name: str) -> str:
    """Return the shared `{repository}_main` wing for a new MemPalace config."""
    safe = re.sub(r"[^a-z0-9]+", "_", project_name.casefold()).strip("_") or "project"
    return f"{safe}_main"


def project_identity_name(project: Path) -> str:
    """Return the repository identity, independent of a checkout/worktree folder name."""
    try:
        result = subprocess.run(  # nosec B603 B607 - fixed git query, no shell.
            ["git", "-C", str(project), "config", "--get", "remote.origin.url"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return project.name
    if result.returncode == 0:
        remote = result.stdout.strip().rstrip("/\\")
        candidate = re.split(r"[/\\:]", remote)[-1]
        if candidate.casefold().endswith(".git"):
            candidate = candidate[:-4]
        if candidate:
            return candidate
    return project.name


def _memory_project_valid(project_config: object) -> bool:
    return (
        isinstance(project_config, dict)
        and set(project_config) == {"id", "name"}
        and isinstance(project_config.get("id"), str)
        and re.fullmatch(r"project\.[a-z0-9][a-z0-9-]*", project_config["id"]) is not None
        and isinstance(project_config.get("name"), str)
        and bool(project_config["name"].strip())
    )


def _memory_options_valid(memory_options: object, required: set[str]) -> bool:
    budget = memory_options.get("defaultTokenBudget") if isinstance(memory_options, dict) else None
    return (
        isinstance(memory_options, dict)
        and set(memory_options) == required
        and isinstance(memory_options.get("autoIndex"), bool)
        and isinstance(budget, int)
        and not isinstance(budget, bool)
        and 501 <= budget <= 50000
        and (
            "saveContextPacks" not in required
            or isinstance(memory_options.get("saveContextPacks"), bool)
        )
    )


def validate_memory_config(content: bytes) -> None:
    try:
        config = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("invalid Memory configuration") from error
    if not isinstance(config, dict) or not _memory_project_valid(config.get("project")):
        raise ValueError("invalid Memory configuration")
    version = config.get("version")
    if version == 5:
        valid = set(config) == {"version", "project", "memory"} and _memory_options_valid(
            config.get("memory"), {"autoIndex", "defaultTokenBudget"}
        )
    elif version == 4:
        git_options = config.get("git")
        valid = (
            set(config) == {"version", "project", "memory", "git"}
            and _memory_options_valid(
                config.get("memory"),
                {"autoIndex", "defaultTokenBudget", "saveContextPacks"},
            )
            and isinstance(git_options, dict)
            and set(git_options) == {"trackContextPacks"}
            and isinstance(git_options.get("trackContextPacks"), bool)
        )
    else:
        valid = False
    if not valid:
        raise ValueError("invalid Memory configuration")


def migrate_memory_config(content: bytes) -> bytes:
    validate_memory_config(content)
    config = json.loads(content)
    if config.get("version") == 5:
        return content if content.endswith(b"\n") else content + b"\n"
    memory = config["memory"]
    migrated = {
        "version": 5,
        "project": config["project"],
        "memory": {
            "autoIndex": memory["autoIndex"],
            "defaultTokenBudget": memory["defaultTokenBudget"],
        },
    }
    payload = (json.dumps(migrated, indent=2, sort_keys=True) + "\n").encode()
    validate_memory_config(payload)
    return payload


def memory_schema_assets() -> Path:
    root = Path(__file__).resolve().parents[1]
    try:
        from repo_layout import harness_root
    except ImportError:
        from runtime.repo_layout import harness_root

    preferred = harness_root(root) / "schemas" / "memory-v5"
    if preferred.is_dir():
        return preferred
    preferred = root / "schemas" / "memory-v5"
    if preferred.is_dir():
        return preferred
    return root / "assets" / "memory-v5"


def validate_memory_storage(project: Path) -> None:
    schema_root = project / ".memory/schema"
    for name in MEMORY_SCHEMA_FILES:
        try:
            schema = json.loads((schema_root / name).read_bytes())
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("invalid Memory storage") from error
        if not isinstance(schema, (dict, bool)):
            raise ValueError("invalid Memory storage")
    for relative in (".memory/memory", ".memory/relations"):
        if not (project / relative).is_dir():
            raise ValueError("invalid Memory storage")
    try:
        events = (project / ".memory/events.jsonl").read_text(encoding="utf-8")
        for line in events.splitlines():
            if line.strip() and not isinstance(json.loads(line), dict):
                raise ValueError("invalid Memory storage")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("invalid Memory storage") from error


# Mirrors dependencies.MEMPALACE_OWNED_EXCLUDES (#6540); a test keeps them equal.
MEMPALACE_OWNED_EXCLUDES = (
    "mempalace.yaml",
    ".memory/**",
    "graphify-out/**",
    ".chaos-engine/**",
    ".chaos-engine-runtime/**",
    ".chaos-engine-state/**",
    ".chaos-engine.backup/**",
    ".chaos-engine.backup.*/**",
    ".chaos-engine-*.json",
    ".chaos-engine.*",
    "plugins/chaos-engine/**",
    "plugins/caveman/**",
    "plugins/ponytail/**",
    "plugins/icm-architect/**",
    "**/skills/chaos-engine/**",
    ".claude/agents/chaos-engine-*",
    ".codex/agents/chaos-engine-*",
    ".chaos-engine-account-rollback/**",
    "**/*.min.js",
    "**/*.min.css",
    "**/*.bundle.js",
    "**/*-embedded.html",
)


def merge_owned_mempalace_excludes_bytes(content: bytes) -> bytes:
    """Append missing owned exclude_patterns; preserve every existing entry (#7465).

    Quoted and unquoted list items both count as present (same optional-quote rule as
    ``missing_owned_mempalace_excludes``). An owned pattern the user removed is
    re-added by design on the next merge.
    """
    text = content.decode("utf-8")
    present: set[str] = set()
    block = re.search(r"(?ms)^exclude_patterns\s*:\s*\n((?:[ \t]+.*\n?|\s*\n)*)", text)
    if block is not None:
        # Optional quotes — unquoted owned lines must not be treated as missing.
        for match in re.finditer(
            r"(?m)^\s*-\s*['\"]?([^'\"#\n]+?)['\"]?\s*$",
            block.group(1),
        ):
            present.add(match.group(1))
    else:
        flow = re.search(r"(?m)^exclude_patterns\s*:\s*\[([^\]]*)\]\s*$", text)
        if flow is not None:
            for item in flow.group(1).split(","):
                item = item.strip().strip("'\"")
                if item:
                    present.add(item)
    missing = [pattern for pattern in MEMPALACE_OWNED_EXCLUDES if pattern not in present]

    if not missing:
        return content
    addition = "".join(f"  - '{pattern}'\n" for pattern in missing)
    if not re.search(r"(?m)^exclude_patterns\s*:", text):
        separator = "" if not text or text.endswith("\n") else "\n"
        block_text = "exclude_patterns:\n" + "".join(
            f"  - '{pattern}'\n" for pattern in MEMPALACE_OWNED_EXCLUDES
        )
        return (text + separator + block_text).encode()
    flow = re.search(r"(?m)^(exclude_patterns\s*:\s*)\[([^\]]*)\]\s*$", text)
    if flow is not None:
        prior = [item.strip().strip("'\"") for item in flow.group(2).split(",") if item.strip()]
        seen = set(prior)
        ordered = list(prior)
        for pattern in MEMPALACE_OWNED_EXCLUDES:
            if pattern not in seen:
                ordered.append(pattern)
                seen.add(pattern)
        rebuilt = "exclude_patterns:\n" + "".join(
            f"  - '{pattern}'\n" for pattern in ordered
        )
        return (text[: flow.start()] + rebuilt + text[flow.end() :].lstrip("\n")).encode()
    if block is None:
        return content
    return (text[: block.end()] + addition + text[block.end() :]).encode()


def ensure_owned_mempalace_excludes(project: Path) -> bool:
    """Merge missing owned excludes on disk (#7465). Safe for consumer tracked yaml."""
    configuration = Path(project).resolve() / "mempalace.yaml"
    if is_link_or_reparse(configuration) or not configuration.is_file():
        return False
    before = configuration.read_bytes()
    after = merge_owned_mempalace_excludes_bytes(before)
    if after == before:
        return False
    configuration.write_bytes(after)
    return True


def validate_mempalace_config(content: bytes) -> None:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("invalid MemPalace configuration") from error
    wing_value = (
        r'(?:[A-Za-z_][A-Za-z0-9_.-]*|'
        r'"(?:[^"\\\r\n]|\\(?:[0abtnvfre "/\\N_LP]|x[0-9A-Fa-f]{2}|'
        r'u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8}))+"|'
        r"'(?:[^'\r\n]|'')+')"
    )
    wing_matches = re.findall(rf"(?m)^wing:\s*{wing_value}\s*$", text)
    rooms = re.search(
        r"(?ms)^rooms:\s*\n(?P<body>.*?)(?=^[A-Za-z_][\w-]*:\s*$|\Z)",
        text,
    )
    excludes = re.search(
        r"(?ms)^exclude_patterns:\s*\n(?P<body>.*?)(?=^[A-Za-z_][\w-]*:\s*$|\Z)",
        text,
    )
    if (
        len(wing_matches) != 1
        or rooms is None
        or re.search(r"(?m)^\s*- name:\s*\S+", rooms.group("body")) is None
        or re.search(r"(?m)^\s*description:\s*\S+", rooms.group("body")) is None
        or (
            excludes is not None
            and re.search(r"(?m)^\s*-\s+\S+", excludes.group("body")) is None
        )
    ):
        raise ValueError("invalid MemPalace configuration")


def retrieval_configs_healthy(project: Path) -> bool:
    try:
        validate_memory_config((project / ".memory/config.json").read_bytes())
        validate_memory_storage(project)
        validate_mempalace_config((project / "mempalace.yaml").read_bytes())
    except (OSError, ValueError):
        return False
    return True


LEGACY_MEMORY_V5_OBJECT_FIELDS = frozenset(
    {
        "body_path", "content_hash", "created_at", "evidence", "facets", "id",
        "origin", "scope", "source", "status", "superseded_by", "tags", "title",
        "type", "updated_at",
    }
)
LEGACY_MEMORY_V5_REQUIRED_FIELDS = frozenset(
    {
        "body_path", "content_hash", "created_at", "evidence", "id", "scope", "source",
        "status", "tags", "title", "type", "updated_at",
    }
)
LEGACY_MEMORY_V5_TYPES = frozenset(
    {
        "architecture", "constraint", "decision", "fact", "gotcha", "project",
        "question", "source", "synthesis", "workflow",
    }
)
LEGACY_MEMORY_V5_RELATION_FIELDS = frozenset(
    {
        "confidence", "content_hash", "created_at", "evidence", "from", "id",
        "predicate", "status", "to", "updated_at",
    }
)
LEGACY_MEMORY_V5_RELATION_REQUIRED_FIELDS = frozenset(
    {"content_hash", "created_at", "from", "id", "predicate", "status", "to", "updated_at"}
)
LEGACY_MEMORY_V5_PREDICATES = frozenset(
    {"affects", "derived_from", "documents", "mentions", "related_to", "summarizes", "supersedes", "supports"}
)


def legacy_memory_v5_objects_compatible(project: Path) -> bool:
    """Recognize the historical v5 corpus without rewriting persistent data."""
    try:
        config = json.loads((project / ".memory/config.json").read_bytes())
        if not isinstance(config, dict) or config.get("version") != 5:
            return False
        validate_memory_config((project / ".memory/config.json").read_bytes())
        validate_memory_storage(project)
        root = project / ".memory/memory"
        objects = sorted(root.rglob("*.json"))
        relations = sorted((project / ".memory/relations").rglob("*.json"))
        if (
            is_link_or_reparse(root)
            or not objects
            or any(is_link_or_reparse(path) for path in root.rglob("*"))
        ):
            return False
        for path in objects:
            value = json.loads(path.read_bytes())
            if not isinstance(value, dict) or not LEGACY_MEMORY_V5_REQUIRED_FIELDS <= set(value):
                return False
            if not set(value) <= LEGACY_MEMORY_V5_OBJECT_FIELDS:
                return False
            if value.get("type") not in LEGACY_MEMORY_V5_TYPES:
                return False
            if not all(isinstance(value.get(key), str) and value[key] for key in (
                "id", "title", "body_path", "content_hash", "created_at", "updated_at", "status",
            )):
                return False
            if not isinstance(value.get("source"), dict) or not isinstance(value.get("scope"), dict):
                return False
            if not isinstance(value.get("tags"), list) or not isinstance(value.get("evidence"), list):
                return False
            if "facets" in value and not isinstance(value["facets"], dict):
                return False
            if "origin" in value and not isinstance(value["origin"], dict):
                return False
            if "superseded_by" in value and not isinstance(value["superseded_by"], str):
                return False
            body_relative = Path(value["body_path"])
            body = project / ".memory" / body_relative
            if (
                body_relative.is_absolute()
                or project / ".memory" not in body.resolve().parents
                or is_link_or_reparse(body)
                or not body.is_file()
            ):
                return False
        relation_root = project / ".memory/relations"
        if is_link_or_reparse(relation_root) or any(
            is_link_or_reparse(path) for path in relation_root.rglob("*")
        ):
            return False
        for path in relations:
            value = json.loads(path.read_bytes())
            if not isinstance(value, dict) or not LEGACY_MEMORY_V5_RELATION_REQUIRED_FIELDS <= set(value):
                return False
            if not set(value) <= LEGACY_MEMORY_V5_RELATION_FIELDS:
                return False
            if value.get("predicate") not in LEGACY_MEMORY_V5_PREDICATES:
                return False
            if not all(isinstance(value.get(key), str) and value[key] for key in (
                "id", "from", "to", "content_hash", "created_at", "updated_at", "status",
            )):
                return False
            if "confidence" in value and not isinstance(value["confidence"], str):
                return False
            if "evidence" in value and not isinstance(value["evidence"], list):
                return False
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return False
    return True


def memory_schema_validation_failure(output: str) -> bool:
    try:
        payload = json.loads(output)
    except json.JSONDecodeError:
        return False
    error = payload.get("error") if isinstance(payload, dict) else None
    return isinstance(error, dict) and error.get("code") == "MemorySchemaValidationFailed"


def memory_schema_issue_paths(output: str) -> list[str]:
    """List `path field` pairs from a MemorySchemaValidationFailed payload."""
    try:
        issues = json.loads(output)["error"]["details"]["issues"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return ["see `memory check --json`"]
    found = [
        f"{item.get('path')} {item.get('field', '')}".strip()
        for item in issues
        if isinstance(item, dict) and item.get("path")
    ]
    return sorted(set(found)) or ["see `memory check --json`"]


def account_command_environment(account_commands: dict[str, str] | None = None) -> dict[str, str]:
    """Build a probe environment from the receipt-managed Node executable."""
    environment = os.environ.copy()
    node = account_commands.get("node") if account_commands is not None else None
    if isinstance(node, str):
        try:
            managed_node = Path(node).resolve(strict=True)
        except (OSError, RuntimeError):
            managed_node = None
        if managed_node is not None and managed_node.is_file():
            environment["PATH"] = os.pathsep.join((
                str(managed_node.parent), environment.get("PATH", ""),
            ))
    return environment


RUNTIME_MEMORY_OBJECT_TYPES = frozenset(
    {"project", "feature", "decision", "gotcha", "question"}
)
LEGACY_MEMORY_TYPE_MAP = {
    "architecture": "feature",
    "constraint": "gotcha",
    "workflow": "feature",
    "fact": "gotcha",
    "synthesis": "feature",
    "source": "feature",
}
RUNTIME_MEMORY_PREDICATES = frozenset({"affects", "depends_on", "supersedes", "related_to"})
LEGACY_MEMORY_PREDICATE_MAP = {
    "mentions": "related_to",
    "documents": "related_to",
    "derived_from": "related_to",
    "supports": "related_to",
    "summarizes": "related_to",
    "affects": "affects",
    "supersedes": "supersedes",
    "related_to": "related_to",
}
RUNTIME_MEMORY_OBJECT_FIELDS = frozenset(
    {
        "anchors",
        "body_path",
        "content_hash",
        "created_at",
        "evidence",
        "id",
        "origin",
        "source",
        "stage",
        "status",
        "superseded_by",
        "tags",
        "title",
        "type",
        "updated_at",
    }
)


def _normalize_memory_evidence(evidence: object) -> list[dict[str, str]]:
    if not isinstance(evidence, list):
        return []
    normalized: list[dict[str, str]] = []
    for item in evidence:
        if (
            isinstance(item, dict)
            and isinstance(item.get("kind"), str)
            and isinstance(item.get("id"), str)
            and item["kind"]
            and item["id"]
        ):
            kind = item["kind"]
            if kind not in {"memory", "relation", "file", "commit", "task", "source"}:
                kind = "source"
            normalized.append({"kind": kind, "id": item["id"]})
        elif isinstance(item, str) and item:
            kind = "file" if ("/" in item or item.endswith((".md", ".py", ".json", ".xml"))) else "source"
            if item.startswith("http://") or item.startswith("https://"):
                kind = "source"
            normalized.append({"kind": kind, "id": item})
    return normalized


def _mapped_memory_type(value: dict[str, object]) -> str:
    mapped_type = value.get("type")
    if mapped_type in RUNTIME_MEMORY_OBJECT_TYPES:
        return str(mapped_type)
    return LEGACY_MEMORY_TYPE_MAP.get(str(mapped_type), "gotcha")


def _remap_memory_id(old_id: object, mapped_type: str) -> str:
    if not isinstance(old_id, str) or "." not in old_id:
        return f"{mapped_type}.migrated"
    rest = old_id.split(".", 1)[1]
    return f"{mapped_type}.{rest}"


def _memory_object_content_hash(sidecar: dict[str, object], body: str) -> str:
    """Match scripts/ci/validate_agent_setup.memory_content_hash (Memory CLI recipe)."""
    payload = {key: value for key, value in sidecar.items() if key != "content_hash"}
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    blob = canonical + "\n" + body.replace("\r\n", "\n")
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _remap_evidence_memory_ids(
    evidence: list[dict[str, str]], id_map: dict[str, str]
) -> list[dict[str, str]]:
    remapped: list[dict[str, str]] = []
    for item in evidence:
        if item.get("kind") == "memory" and item.get("id") in id_map:
            remapped.append({"kind": "memory", "id": id_map[item["id"]]})
        else:
            remapped.append(item)
    return remapped


def _migrate_one_memory_object(
    value: dict[str, object], id_map: dict[str, str]
) -> dict[str, object]:
    mapped_type = _mapped_memory_type(value)
    old_id = value.get("id")
    new_id = id_map.get(str(old_id), _remap_memory_id(old_id, mapped_type))
    evidence = _remap_evidence_memory_ids(
        _normalize_memory_evidence(value.get("evidence")), id_map
    )
    migrated: dict[str, object] = {
        "type": mapped_type,
        "id": new_id,
        "evidence": evidence,
    }
    superseded = value.get("superseded_by")
    if isinstance(superseded, str) and superseded in id_map:
        migrated["superseded_by"] = id_map[superseded]
    for key in RUNTIME_MEMORY_OBJECT_FIELDS:
        if key in {"type", "evidence", "id", "superseded_by", "content_hash"}:
            continue
        if key in value:
            migrated[key] = value[key]
    if "superseded_by" in value and "superseded_by" not in migrated:
        migrated["superseded_by"] = value["superseded_by"]
    return migrated


def _rewrite_memory_events(project: Path, id_map: dict[str, str]) -> bytes | None:
    events_path = project / ".memory/events.jsonl"
    if not events_path.is_file():
        return None
    original = events_path.read_bytes()
    rewritten_lines: list[str] = []
    for line in original.decode("utf-8").splitlines():
        if not line.strip():
            rewritten_lines.append(line)
            continue
        event = json.loads(line)
        if isinstance(event, dict):
            eid = event.get("id")
            if isinstance(eid, str) and eid in id_map:
                event["id"] = id_map[eid]
            rewritten_lines.append(
                json.dumps(event, separators=(",", ":"), ensure_ascii=False)
            )
        else:
            rewritten_lines.append(line)
    payload = ("\n".join(rewritten_lines) + ("\n" if rewritten_lines else "")).encode()
    events_path.write_bytes(payload)
    return original


def migrate_legacy_memory_store(project: Path) -> dict[str, object]:
    """Rewrite historical Memory objects to the runtime schema. Fail closed."""
    from datetime import datetime, timezone

    project = Path(project)
    if not legacy_memory_v5_objects_compatible(project):
        return {"status": "skipped", "reason": "not-legacy-v5"}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = project / ".memory/.backup" / f"pre-runtime-{stamp}"
    root = project / ".memory/memory"
    try:
        backup.mkdir(parents=True, exist_ok=True)
        shutil.copytree(root, backup / "memory")
        relations = project / ".memory/relations"
        if relations.is_dir():
            shutil.copytree(relations, backup / "relations")
        events = project / ".memory/events.jsonl"
        if events.is_file():
            shutil.copy2(events, backup / "events.jsonl")
    except OSError as error:
        return {"status": "failed", "reason": f"backup-failed:{error}"}
    originals: list[tuple[Path, bytes]] = []
    try:
        objects: list[tuple[Path, dict[str, object], bytes]] = []
        id_map: dict[str, str] = {}
        seen_new: dict[str, str] = {}
        for path in sorted(root.rglob("*.json")):
            original = path.read_bytes()
            value = json.loads(original)
            if not isinstance(value, dict):
                raise ValueError("memory object is not a JSON object")
            mapped_type = _mapped_memory_type(value)
            old_id = str(value.get("id") or "")
            new_id = _remap_memory_id(old_id, mapped_type)
            prior = seen_new.get(new_id)
            if prior is not None and prior != old_id:
                raise ValueError(f"memory id collision: {old_id} and {prior} -> {new_id}")
            seen_new[new_id] = old_id
            id_map[old_id] = new_id
            objects.append((path, value, original))
        for path, value, original in objects:
            migrated = _migrate_one_memory_object(value, id_map)
            body_relative = migrated.get("body_path")
            if isinstance(body_relative, str) and body_relative:
                body_file = project / ".memory" / body_relative
                body = body_file.read_text(encoding="utf-8")
                migrated["content_hash"] = _memory_object_content_hash(migrated, body)
            payload = json.dumps(migrated, indent=2, sort_keys=True).encode() + b"\n"
            originals.append((path, original))
            path.write_bytes(payload)
        relations_root = project / ".memory/relations"
        allowed_relation = {
            "id", "from", "predicate", "to", "status", "confidence",
            "evidence", "content_hash", "created_at", "updated_at",
        }
        for path in sorted(relations_root.rglob("*.json")):
            original = path.read_bytes()
            value = json.loads(original)
            if not isinstance(value, dict):
                raise ValueError("memory relation is not a JSON object")
            rewritten = {key: value[key] for key in allowed_relation if key in value}
            for key in ("from", "to"):
                current = rewritten.get(key)
                if isinstance(current, str) and current in id_map:
                    rewritten[key] = id_map[current]
            predicate = rewritten.get("predicate")
            if predicate not in RUNTIME_MEMORY_PREDICATES:
                rewritten["predicate"] = LEGACY_MEMORY_PREDICATE_MAP.get(
                    str(predicate), "related_to"
                )
            if "evidence" in rewritten:
                rewritten["evidence"] = _remap_evidence_memory_ids(
                    _normalize_memory_evidence(rewritten.get("evidence")), id_map
                )
            originals.append((path, original))
            path.write_bytes(
                json.dumps(rewritten, indent=2, sort_keys=True).encode() + b"\n"
            )
        events_original = _rewrite_memory_events(project, id_map)
        if events_original is not None:
            originals.append((project / ".memory/events.jsonl", events_original))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError) as error:
        for path, original in reversed(originals):
            try:
                path.write_bytes(original)
            except OSError:
                # Best-effort restore; backup under .memory/.backup remains authoritative.
                pass
        return {"status": "failed", "reason": f"transform-failed:{error}"}
    return {"status": "migrated", "backup": str(backup), "objects": len(objects)}


_MEMORY_PROBE_CACHE: dict[tuple[str, int, int], tuple[float, dict[str, str]]] = {}
_MEMORY_PROBE_RUNNERS: dict[tuple[str, int, int], int] = {}


def _memory_store_dir(project: Path) -> Path:
    local = project / ".memory"
    if local.is_dir():
        return local
    try:
        from runtime.user_paths import workspace_state_dir

        ext = workspace_state_dir(project) / "memory"
        if ext.is_dir():
            return ext
    except ImportError:
        pass
    return local


def _memory_store_fingerprint(project: Path) -> tuple[str, int, int]:
    store = _memory_store_dir(project)
    if not store.is_dir():
        return (str(project.resolve()), 0, 0)
    count = 0
    newest_ns = 0
    for entry in store.rglob("*"):
        try:
            st = entry.stat()
        except OSError:
            continue
        if entry.is_file() and not entry.name.endswith(".lock"):
            count += 1
            if st.st_mtime_ns > newest_ns:
                newest_ns = st.st_mtime_ns
    return (str(project.resolve()), count, newest_ns)


def _dynamic_memory_timeout(object_count: int) -> int:
    # Scale cleanly from 45s base up to 120s on large/mounted disks
    return min(120, max(45, 45 + (object_count // 150) * 15))


def _clear_stale_memory_locks(project: Path, *, max_age_seconds: float = 30.0) -> list[str]:
    store = _memory_store_dir(project)
    removed: list[str] = []
    if not store.is_dir():
        return removed
    now = time.time()
    for lock_file in store.rglob("*.lock"):
        try:
            if now - lock_file.stat().st_mtime >= max_age_seconds:
                lock_file.unlink(missing_ok=True)
                removed.append(lock_file.name)
        except OSError:
            continue
    return removed


def _fast_inprocess_memory_check(project: Path) -> dict[str, str]:
    # Under-100ms stdlib fallback when subprocess CLI times out on cold/mounted storage.
    store = _memory_store_dir(project)
    if not store.exists():
        return {"status": "healthy", "mode": "inprocess-empty-store"}
    corrupt: list[str] = []
    checked = 0
    for jf in sorted(store.rglob("*.json"))[:500]:
        try:
            doc = json.loads(jf.read_text(encoding="utf-8"))
            if not isinstance(doc, (dict, list)):
                corrupt.append(jf.name)
            checked += 1
        except (OSError, UnicodeError, json.JSONDecodeError):
            corrupt.append(jf.name)
    if corrupt:
        return {
            "status": "recovery-required",
            "code": "memory-store-schema-invalid",
            "reason": f"corrupt memory JSON objects: {', '.join(corrupt[:5])}",
        }
    return {
        "status": "degraded",
        "code": "memory-check-timeout-self-healed",
        "reason": f"memory CLI timed out on slow filesystem; verified {checked} store JSON file(s) in-process",
    }


def retrieval_runtime_status(
    project: Path,
    account_commands: dict[str, str] | None = None,
    *,
    migrate: bool = False,
) -> dict[str, str]:
    tool = project / ".chaos-engine/tool.py"
    environment = account_command_environment(account_commands)
    fp = _memory_store_fingerprint(project)
    cached = _MEMORY_PROBE_CACHE.get(fp)
    if (
        cached is not None
        and (time.monotonic() - cached[0]) < 60.0
        and cached[1].get("status") == "healthy"
        and _MEMORY_PROBE_RUNNERS.get(fp) in {None, id(subprocess.run)}
    ):
        return dict(cached[1])
    timeout_sec = _dynamic_memory_timeout(fp[1])

    def _legacy_result() -> dict[str, str]:
        return {
            "status": "compatible-legacy",
            "compatibility": "legacy-v5-read-only",
            "reason": "installed Memory runtime rejects known legacy v5 storage",
        }

    def _try_migrate() -> dict[str, str] | None:
        if not migrate or not legacy_memory_v5_objects_compatible(project):
            return None
        migrated = migrate_legacy_memory_store(project)
        if migrated.get("status") != "migrated":
            return None
        return retrieval_runtime_status(
            project, account_commands, migrate=False
        )

    for arguments in (("status", "--json"), ("check", "--json")):
        result = None
        for attempt in range(2):
            try:
                result = subprocess.run(  # nosec B603 - fixed owned launcher and arguments.
                    [sys.executable, str(tool), "memory", *arguments],
                    cwd=project,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=timeout_sec,
                    env=environment,
                )
                break
            except subprocess.TimeoutExpired:
                if attempt == 0:
                    _clear_stale_memory_locks(project)
                    continue
                return _fast_inprocess_memory_check(project)
        assert result is not None
        if result.returncode != 0:
            if memory_schema_validation_failure(result.stdout) and legacy_memory_v5_objects_compatible(project):
                retried = _try_migrate()
                if retried is not None:
                    return retried
                return _legacy_result()
            if memory_schema_validation_failure(result.stdout):
                # Store data, not the CLI: name the objects so the fix is an edit (#6234).
                return {
                    "status": "recovery-required",
                    "reason": "memory store fails the CLI schema: "
                    + ", ".join(memory_schema_issue_paths(result.stdout))[:240],
                    "code": "memory-store-schema-invalid",
                }
            detail = (result.stderr or result.stdout or "memory tool exited non-zero").strip()
            return {
                "status": "recovery-required",
                "reason": f"memory {' '.join(arguments)} failed: {detail[:240]}",
                "code": f"memory-{arguments[0]}-exit",
            }
        try:
            payload = json.loads(result.stdout or "")
        except json.JSONDecodeError:
            return {
                "status": "recovery-required",
                "reason": f"memory {' '.join(arguments)} did not return JSON",
                "code": f"memory-{arguments[0]}-invalid-json",
            }
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            return {
                "status": "recovery-required",
                "reason": f"memory {' '.join(arguments)} reported not ok",
                "code": f"memory-{arguments[0]}-not-ok",
            }
        if arguments[0] == "check" and payload.get("data", {}).get("valid") is not True:
            if legacy_memory_v5_objects_compatible(project):
                retried = _try_migrate()
                if retried is not None:
                    return retried
                return _legacy_result()
            return {
                "status": "recovery-required",
                "reason": "memory check reported invalid store",
                "code": "memory-check-invalid-store",
            }
    healthy_doc = {"status": "healthy"}
    _MEMORY_PROBE_CACHE[fp] = (time.monotonic(), dict(healthy_doc))
    _MEMORY_PROBE_RUNNERS[fp] = id(subprocess.run)
    return healthy_doc


def retrieval_runtime_healthy(project: Path) -> bool:
    return retrieval_runtime_status(project).get("status") == "healthy"


def _sqlite_runtime_valid(
    database: Path,
    *,
    required_schema: dict[str, dict[str, tuple[str, int, int]]] | None = None,
    required_indexes: dict[str, set[tuple[int, tuple[str, ...]]]] | None = None,
    collection: str | None = None,
) -> bool:
    wal = Path(f"{database}-wal")
    shared_memory = Path(f"{database}-shm")
    if not database.is_file() or any(
        is_link_or_reparse(path) for path in (database, wal, shared_memory)
    ):
        return False
    wal_exists = wal.exists()
    shared_memory_exists = shared_memory.exists()
    if wal_exists != shared_memory_exists or (
        wal_exists and (not wal.is_file() or not shared_memory.is_file())
    ):
        return False
    try:
        query = "mode=ro" if wal_exists else "mode=ro&immutable=1"
        with contextlib.closing(
            sqlite3.connect(
                f"{database.resolve().as_uri()}?{query}",
                uri=True,
            )
        ) as connection:
            return _sqlite_connection_ok(
                connection,
                required_schema=required_schema,
                required_indexes=required_indexes,
                collection=collection,
            )
    except (OSError, sqlite3.DatabaseError):
        return False


def _sqlite_connection_ok(
    connection: sqlite3.Connection,
    *,
    required_schema: dict[str, dict[str, tuple[str, int, int]]] | None = None,
    required_indexes: dict[str, set[tuple[int, tuple[str, ...]]]] | None = None,
    collection: str | None = None,
) -> bool:
    connection.execute("PRAGMA trusted_schema=OFF")
    if connection.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
        return False
    if required_schema is not None and not all(
        expected
        == {
            str(row[1]): (str(row[2]).upper(), int(row[3]), int(row[5]))
            for row in connection.execute(f"PRAGMA table_info({table})")
        }
        for table, expected in required_schema.items()
    ):
        return False
    if required_indexes is not None:
        for table, expected in required_indexes.items():
            actual = set()
            for row in connection.execute(f"PRAGMA index_list({table})"):
                columns = tuple(
                    str(column[2])
                    for column in connection.execute(
                        f"PRAGMA index_info({str(row[1])})"
                    )
                )
                actual.add((int(row[2]), columns))
            if not expected <= actual:
                return False
    if collection is not None and connection.execute(
        "SELECT 1 FROM collections WHERE name = ?",
        (collection,),
    ).fetchone() != (1,):
        return False
    return True


def repository_map_resolver_present(project: Path) -> bool:
    return (project / "tools/repository-map/resolve_mempalace.py").is_file()


def _operator_python() -> str:
    """Operator CLI spelling: Windows py -3, POSIX python3."""
    return "py -3" if os.name == "nt" else "python3"


def centralized_mempalace_status() -> dict[str, str]:
    cli = _operator_python()
    return {
        "status": "degraded",
        "detail": (
            "Centralized MemPalace is the operator path; "
            f"use {cli} scripts/agents/knowledge_stores.py status"
        ),
    }


_STORES_STATUS = None


def _stores_status_module():
    """Load stores.py for resolve_palace. Does not create a palace directory."""
    global _STORES_STATUS
    if _STORES_STATUS is not None:
        return _STORES_STATUS
    path = Path(__file__).resolve().with_name("stores.py")
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        module = _ce_load_module("chaos_engine_hosts_stores_status", path)
    except (OSError, ImportError, SyntaxError):
        return None
    finally:
        sys.dont_write_bytecode = previous
    _STORES_STATUS = module
    return module


def _palace_env_set() -> bool:
    for name in ("CHAOS_ENGINE_MEMPALACE", "SHA" + "FT_MEMPALACE"):
        if os.environ.get(name, "").strip():
            return True
    return False


def _status_palace(project: Path) -> Path:
    """Palace to classify. A shaft resolver keeps the local path for existing probes.

    Non-git projects without an override use the local palace. That is the path
    stores.resolve_palace returns, and skipping git keeps a mocked MCP launcher
    quiet. A git checkout or an override calls stores.resolve_palace and does
    not create a directory.
    """
    local = project / ".chaos-engine-state" / "mempalace"
    if repository_map_resolver_present(project):
        return local
    if not _palace_env_set() and not (Path(project) / ".git").exists():
        return local
    module = _stores_status_module()
    if module is None:
        return local
    try:
        resolved = Path(module.resolve_palace(project))
    except (OSError, RuntimeError, TypeError, ValueError, AttributeError):
        return local
    # A missing resolver path must not hide the checkout palace doctor and
    # account init already use. An existing central palace still wins.
    # Ignore a palace dir holding only KMW knowledge_graph companions unless explicitly pinned.
    try:
        if resolved.exists() and resolved.resolve() != local.resolve():
            kg_only = {
                "knowledge_graph.sqlite3",
                "knowledge_graph.sqlite3-wal",
                "knowledge_graph.sqlite3-shm",
            }
            if _palace_env_set() or is_link_or_reparse(resolved) or not resolved.is_dir():
                return resolved
            try:
                children = list(resolved.iterdir())
                if not (children and all(c.is_file() and not is_link_or_reparse(c) and c.name in kg_only for c in children)):
                    return resolved
            except OSError:
                return resolved
    except OSError:
        return local
    return local


def mempalace_sidecar_paths(palace: Path) -> tuple[Path, Path]:
    """Documentation and revision sidecars live beside the palace, not inside it."""
    parent = Path(palace).parent
    return (
        parent / "mempalace-documentation-pages.json",
        parent / "mempalace-source-revision.json",
    )


def resolved_central_palace(project: Path) -> Path | None:
    """Return the resolver palace path when it is absolute and printable."""
    resolver = project / "tools/repository-map/resolve_mempalace.py"
    if not resolver.is_file():
        return None
    try:
        completed = subprocess.run(  # nosec B603 - owned resolver, no shell.
            [sys.executable, str(resolver)],
            cwd=project,
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    palace = completed.stdout.strip()
    if completed.returncode != 0 or not palace:
        return None
    path = Path(palace)
    return path if path.is_absolute() else None


_MEMPALACE_OPERATOR_BACKUP = re.compile(
    r"^(?:.*\.(?:bak|backup|old|orig)(?:\..*)?|.*~|sqlite_exact\.sqlite3(?:-wal|-shm)?\.(?:bak|backup).*)$",
    re.IGNORECASE,
)


def _corrupt_palace_gate(palace: Path) -> dict[str, str] | None:
    """Load stores.corrupt_palace_gate. Doctor reports quarantine + rebuild, not hits."""
    path = Path(__file__).resolve().with_name("stores.py")
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        module = _ce_load_module("chaos_engine_stores_doctor_gate", path)
    finally:
        sys.dont_write_bytecode = previous
    return module.corrupt_palace_gate(palace)


def quarantine_mempalace_operator_backups(
    palace: Path, children: list[Path] | None = None
) -> list[Path]:
    """Move clearly-operator bak/backup siblings outside the allowlist when safe (#5630)."""
    if is_link_or_reparse(palace) or not palace.is_dir():
        return []
    try:
        entries = list(children) if children is not None else list(palace.iterdir())
    except OSError:
        return []
    quarantine_root = palace / ".chaos-engine-quarantine"
    moved: list[Path] = []
    for child in entries:
        if is_link_or_reparse(child) or not child.is_file():
            continue
        if _MEMPALACE_OPERATOR_BACKUP.fullmatch(child.name) is None:
            continue
        try:
            quarantine_root.mkdir(parents=True, exist_ok=True)
            destination = quarantine_root / child.name
            if destination.exists() or is_link_or_reparse(destination):
                destination = quarantine_root / f"{child.name}.{secrets.token_hex(4)}"
            child.replace(destination)
            moved.append(destination)
        except OSError:
            continue
    return moved


def attempt_mempalace_sqlite_exact_heal(palace: Path) -> bool:
    """Bounded FTS5 rebuild for malformed sqlite_exact inverted indexes (#5630)."""
    exact = palace / "sqlite_exact.sqlite3"
    if is_link_or_reparse(exact) or not exact.is_file():
        return False
    connection = None
    try:
        # Read-only probe first — avoid writable opens (and WAL sidecars) unless
        # quick_check specifically reports FTS corruption.
        connection = sqlite3.connect(f"{exact.resolve().as_uri()}?mode=ro", uri=True)
        connection.execute("PRAGMA trusted_schema=OFF")
        quick = connection.execute("PRAGMA quick_check(1)").fetchone()
        detail = " ".join(str(part) for part in (quick or ()))
        if quick == ("ok",) or "fts" not in detail.casefold():
            return False
        connection.close()
        connection = None
        connection = sqlite3.connect(str(exact.resolve()))
        connection.execute("PRAGMA trusted_schema=OFF")
        tables = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
            )
        }
        if "docs_fts" not in tables:
            return False
        connection.execute("INSERT INTO docs_fts(docs_fts) VALUES('rebuild')")
        connection.commit()
        return connection.execute("PRAGMA quick_check(1)").fetchone() == ("ok",)
    except (OSError, sqlite3.DatabaseError):
        return False
    finally:
        if connection is not None:
            connection.close()



def _classify_missing_exact_after_quarantine(palace: Path) -> dict[str, str]:
    """#7431: quarantine leftovers without a live sqlite are recovery-required."""
    quarantine = palace / ".chaos-engine-quarantine"
    try:
        has_quarantine = quarantine.is_dir() and any(quarantine.iterdir())
    except OSError:
        # Unreadable quarantine dir: treat as absent and fall through to init.
        has_quarantine = False
    if has_quarantine:
        return {
            "status": "recovery-required",
            "detail": (
                "MemPalace sqlite was quarantined and no live database remains; "
                f"run {_operator_python()} .chaos-engine/tool.py stores refresh"
            ),
        }
    return {"status": "initialization-required", "backend": "sqlite_exact"}


def _classify_exact_mempalace(
    palace: Path,
    exact: Path,
    wal: Path,
    shared_memory: Path,
    sidecar: Path,
    mined: Path,
) -> dict[str, str]:
    """Classify the sqlite-exact palace after unknown children are quarantined."""
    if sidecar.exists():
        if not sidecar.is_dir() or is_link_or_reparse(sidecar):
            return {
                "status": "recovery-required",
                "detail": "MemPalace state contains unrecognized recoverable data",
            }
        try:
            sidecar_children = list(sidecar.iterdir())
        except OSError:
            return {
                "status": "recovery-required",
                "detail": "MemPalace state is unreadable or contains a link or reparse point",
            }
        if any(
            child.name != "origin.json" or is_link_or_reparse(child)
            for child in sidecar_children
        ):
            return {
                "status": "recovery-required",
                "detail": "MemPalace state contains unrecognized recoverable data",
            }
    if mined.exists():
        try:
            mined_healthy = (
                not is_link_or_reparse(mined)
                and mined.is_file()
                and mined.read_bytes() in {b"current\n", b"current\r\n"}
            )
        except OSError:
            mined_healthy = False
        if not mined_healthy:
            return {
                "status": "recovery-required",
                "detail": "MemPalace state contains unrecognized recoverable data",
            }
    wal_exists = wal.exists()
    shared_memory_exists = shared_memory.exists()
    if not exact.exists() and (wal_exists or shared_memory_exists):
        return {
            "status": "recovery-required",
            "detail": "SQLite-exact MemPalace WAL state has no database",
        }
    if exact.exists():
        # Never open the DB (even for FTS heal) when WAL/SHM pairing is broken —
        # a probe connection can create a missing sidecar and hide the defect.
        if wal_exists != shared_memory_exists:
            return {
                "status": "recovery-required",
                "detail": "SQLite-exact MemPalace state is unreadable or malformed",
            }
        # #7118: a torn snapshot must not look like a healthy or partial store.
        gate = _corrupt_palace_gate(palace)
        if gate is not None:
            return {"status": "recovery-required", "detail": gate["detail"]}
        if not _sqlite_runtime_valid(
            exact,
            required_schema=SQLITE_EXACT_SCHEMA,
            required_indexes=SQLITE_EXACT_INDEXES,
            collection="mempalace_drawers",
        ):
            if attempt_mempalace_sqlite_exact_heal(palace):
                if _sqlite_runtime_valid(
                    exact,
                    required_schema=SQLITE_EXACT_SCHEMA,
                    required_indexes=SQLITE_EXACT_INDEXES,
                    collection="mempalace_drawers",
                ):
                    return {"status": "healthy", "backend": "sqlite_exact"}
            return {
                "status": "recovery-required",
                "detail": "SQLite-exact MemPalace state is unreadable or malformed",
            }
        return {"status": "healthy", "backend": "sqlite_exact"}
    return _classify_missing_exact_after_quarantine(palace)


def mempalace_directory_status(palace: Path) -> dict[str, str]:
    """Classify one MemPalace directory without importing its native backend."""
    if is_link_or_reparse(palace):
        return {
            "status": "recovery-required",
            "detail": "MemPalace state is a link or reparse point",
        }
    if not palace.exists():
        return {"status": "initialization-required", "backend": "sqlite_exact"}
    if not palace.is_dir():
        return {
            "status": "recovery-required",
            "detail": "MemPalace state path is not a directory",
        }

    chroma = palace / "chroma.sqlite3"
    exact = palace / "sqlite_exact.sqlite3"
    try:
        children = list(palace.iterdir())
    except OSError:
        return {
            "status": "recovery-required",
            "detail": "MemPalace state is unreadable or contains a link or reparse point",
        }
    if any(is_link_or_reparse(child) for child in children):
        return {
            "status": "recovery-required",
            "detail": "MemPalace state is unreadable or contains a link or reparse point",
        }
    if chroma.exists():
        if not _sqlite_runtime_valid(
            chroma,
            required_schema=CHROMA_SCHEMA,
        ):
            return {
                "status": "recovery-required",
                "detail": "Legacy Chroma MemPalace state is unreadable or malformed",
            }
        chroma_names = {
            chroma.name,
            f"{chroma.name}-wal",
            f"{chroma.name}-shm",
        }
        segment = re.compile(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
        )
        if any(
            child.name not in chroma_names
            and child.name != ".chaos-engine-quarantine"
            and child.name != ".quick-check-stamp.json"
            and (not child.is_dir() or segment.fullmatch(child.name) is None)
            for child in children
        ):
            return {
                "status": "recovery-required",
                "detail": "Legacy Chroma MemPalace state is mixed or unrecognized",
            }
        return {
            "status": "migration-required",
            "detail": (
                "Legacy Chroma/HNSW MemPalace state requires migration; "
                "ChaosEngine will not open its native index"
            ),
        }

    wal = Path(f"{exact}-wal")
    shared_memory = Path(f"{exact}-shm")
    sidecar = palace / ".mempalace"
    mined = palace / ".mined"
    logstream = palace / "logstream.sqlite3"
    allowed_names = {
        path.name
        for path in (
            exact,
            wal,
            shared_memory,
            sidecar,
            mined,
            logstream,
            Path(f"{logstream}-wal"),
            Path(f"{logstream}-shm"),
            palace / "replica.json",
            palace / "documentation-pages.json",
            palace / ".chaos-engine-source-revision.json",
            palace / "mempalace-documentation-pages.json",
            palace / "mempalace-source-revision.json",
            palace / "knowledge_graph.sqlite3",
            Path(f"{palace / 'knowledge_graph.sqlite3'}-wal"),
            Path(f"{palace / 'knowledge_graph.sqlite3'}-shm"),
            palace / ".quick-check-stamp.json",
        )
    }
    unrecognized = [child for child in children if child.name not in allowed_names]
    if unrecognized:
        quarantine_mempalace_operator_backups(palace, unrecognized)
        try:
            children = list(palace.iterdir())
        except OSError:
            return {
                "status": "recovery-required",
                "detail": "MemPalace state is unreadable or contains a link or reparse point",
            }
        # Quarantine directory itself is operator-owned recovery state; allow it.
        allowed_with_quarantine = set(allowed_names) | {".chaos-engine-quarantine"}
        if any(child.name not in allowed_with_quarantine for child in children):
            return {
                "status": "recovery-required",
                "detail": "MemPalace state contains unrecognized recoverable data",
            }
    return _classify_exact_mempalace(palace, exact, wal, shared_memory, sidecar, mined)


def mempalace_runtime_status(project: Path) -> dict[str, str]:
    """Classify project-local or centralized MemPalace state.

    Uses stores.resolve_palace when no shaft resolver is present. Does not
    create .chaos-engine-state/mempalace. A healthy central palace wins over
    a local directory the resolver did not select.
    """
    if repository_map_resolver_present(project):
        central = resolved_central_palace(project)
        if central is not None and central.exists():
            central_status = mempalace_directory_status(central)
            if central_status.get("status") == "healthy":
                return central_status
    palace = _status_palace(project)
    if is_link_or_reparse(palace):
        return {
            "status": "recovery-required",
            "detail": "MemPalace state is a link or reparse point",
        }
    if not palace.exists():
        central = resolved_central_palace(project)
        if central is not None and central.exists():
            status = mempalace_directory_status(central)
            if status.get("status") != "initialization-required":
                return status
        if repository_map_resolver_present(project):
            return centralized_mempalace_status()
        return {"status": "initialization-required", "backend": "sqlite_exact"}
    status = mempalace_directory_status(palace)
    if (
        status.get("status") == "initialization-required"
        and repository_map_resolver_present(project)
    ):
        central = resolved_central_palace(project)
        if central is not None and central.exists():
            central_status = mempalace_directory_status(central)
            if central_status.get("status") != "initialization-required":
                return central_status
        return centralized_mempalace_status()
    return status


