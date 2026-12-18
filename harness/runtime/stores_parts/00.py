#!/usr/bin/env python3
"""Shared MemPalace and Graphify locations for every ChaosEngine checkout.

One Git repository has one palace and one graphify-out. Linked worktrees and
other branches resolve those same paths. A second clone of the same origin
reuses those paths when they already hold a palace database or ``graph.json``.
Refresh reuses one detached snapshot of the default-branch tip and does not
reset a checkout. ``~/.mempalace`` is never read or migrated.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess  # nosec B404 - fixed git and store CLIs, no shell.
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, TypeGuard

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



DEFAULT_PALACE_BACKEND = "hybrid"
FALLBACK_PALACE_BACKEND = "sqlite_exact"
PALACE_BACKEND = FALLBACK_PALACE_BACKEND
_PALACE_CHOICES = frozenset({"hybrid", "chromadb", "sqlite_exact"})
GENERIC_MARKER = ".chaos-engine-source-revision.json"
LEGACY_MARKER = ".sha" + "ft-source-revision.json"
LOCK_NAME = "stores.lock"
ATTEMPT_STAMP = "stores-refresh-attempted"
STORE_SNAPSHOT = "store-snapshot"
GRAPHIFY_GRAPH_COMMANDS = frozenset({
    "query",
    "path",
    "explain",
    "diagnose",
    "affected",
    "god-nodes",
    "cluster-only",
})
Runner = Callable[[list[str], Path], object]


def _git_executable() -> str:
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("git is not on PATH")
    return git


def _git(cwd: Path, *args: str) -> str:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    is_network = bool(args and args[0] in {"fetch", "pull", "push", "clone", "ls-remote", "submodule"})
    run_kwargs: dict[str, object] = {
        "cwd": cwd,
        "capture_output": True,
        "text": True,
        "check": False,
        "stdin": subprocess.DEVNULL,
        "env": env,
    }
    if is_network:
        run_kwargs["timeout"] = 120
    try:
        completed = subprocess.run(  # nosec B603 - fixed git argv, no shell.
            [_git_executable(), *args],
            **run_kwargs,
        )
    except subprocess.TimeoutExpired as error:
        subcmd = args[0] if args else "command"
        raise RuntimeError(f"git {subcmd} timed out after 120s") from error
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "git failed").strip()
        raise RuntimeError(detail)
    return completed.stdout.strip()


def _override(names: tuple[str, ...]) -> Path | None:
    for name in names:
        if name not in os.environ:
            continue
        configured = os.environ[name].strip()
        if not configured:
            raise RuntimeError(f"{name} must not be blank")
        path = Path(configured).expanduser()
        if not path.is_absolute():
            raise RuntimeError(f"{name} must be absolute")
        return path.resolve()
    return None


def _fast_git_common_dir(cwd: Path) -> Path | None:
    """Pure-Python fast path for resolving the git common directory.

    Returns None when GIT_DIR or GIT_WORK_TREE is set (fall back to _git),
    or when no .git file/directory is found.
    """
    if "GIT_DIR" in os.environ or "GIT_WORK_TREE" in os.environ:
        return None
    root = cwd.resolve()
    candidates: list[Path] = [root, *root.parents]
    for candidate in candidates:
        dotgit = candidate / ".git"
        if dotgit.is_dir():
            # A palace directory under .git has no HEAD or refs. Stop here.
            marker = (dotgit / "HEAD").is_file() or (dotgit / "packed-refs").is_file() or (dotgit / "refs").is_dir()
            if marker:
                return dotgit.resolve()
            return None
        if dotgit.is_file():
            try:
                first_line = dotgit.read_text(encoding="utf-8").strip()
            except (OSError, UnicodeDecodeError):
                continue
            if not first_line.startswith("gitdir: "):
                continue
            target = first_line[len("gitdir: "):]
            if Path(target).is_absolute():
                gdir = Path(target).resolve()
            else:
                gdir = (candidate / target).resolve()
            commfile = gdir / "commondir"
            if commfile.is_file():
                try:
                    ct = commfile.read_text(encoding="utf-8").strip()
                except (OSError, UnicodeDecodeError):
                    if (gdir / "HEAD").is_file():
                        return gdir
                    continue
                if not Path(ct).is_absolute():
                    ct = (gdir / ct).resolve()
                else:
                    ct = Path(ct).resolve()
                return ct
            elif (gdir / "HEAD").is_file():
                return gdir
    return None


def resolve_common_dir(cwd: Path) -> Path | None:
    """Return the shared git directory, or None when cwd is not a repository."""
    fast = _fast_git_common_dir(cwd)
    if fast is not None:
        return fast
    try:
        raw = _git(cwd, "rev-parse", "--git-common-dir")
    except RuntimeError:
        return None
    if not raw:
        return None
    common = Path(raw)
    if not common.is_absolute():
        common = (cwd / common).resolve()
    return common.resolve()


def _main_worktree(cwd: Path, common: Path) -> Path:
    """Main worktree for ``common``; a separate git dir is not inside it (#7278)."""
    if common.name == ".git":
        return common.parent.resolve()
    try:
        listing = _git(cwd, "worktree", "list", "--porcelain")
    except RuntimeError:
        listing = ""
    first = listing.split("\n\n", 1)[0].splitlines() if listing else []
    if first and first[0].startswith("worktree ") and "bare" not in first:
        listed = Path(first[0][len("worktree "):]).resolve()
        # `git init --separate-git-dir` records no main worktree; git then lists the git dir itself.
        if listed != common.resolve():
            return listed
    try:
        top = _git(cwd, "rev-parse", "--show-toplevel")
    except RuntimeError:
        top = ""
    return Path(top).resolve() if top else cwd.resolve()


def resolve_primary_root(cwd: Path) -> Path:
    """Return the main worktree that owns shared store files."""
    common = resolve_common_dir(cwd)
    if common is None:
        return cwd.resolve()
    return _main_worktree(cwd, common)


def _explicit_user_scope(cwd: Path) -> bool:
    """True when user scope is active (explicit env/config or active user-scope invocation)."""
    chosen = os.environ.get("CHAOS_ENGINE_SCOPE", "").strip().casefold()
    if chosen in {"user", "both"}:
        return True
    if chosen:
        return False
    if os.environ.get("CHAOS_ENGINE_HOOK_LAYER") == "user" or os.environ.get(
        "CHAOS_ENGINE_USER_PAYLOAD", ""
    ).strip():
        return True
    try:
        from runtime.install_config import resolve_config

        resolved = resolve_config(cwd)
    except (OSError, RuntimeError, ValueError, TypeError, ImportError):
        return False
    scope = str(resolved.values.get("install.scope") or "").strip().casefold()
    source = str(resolved.sources.get("install.scope") or "default")
    if scope in {"user", "both"} and source != "default":
        return True
    if scope in {"user", "both"} and os.environ.get("CHAOS_ENGINE_USER_DIR", "").strip():
        from runtime.user_paths import data_dir

        if (data_dir() / "user-receipt.json").is_file():
            return True
    return False


def _keeps_in_tree_stores(cwd: Path, primary: Path) -> bool:
    if (cwd / ".chaos-engine").is_dir() or (primary / ".chaos-engine").is_dir():
        return True
    common = resolve_common_dir(cwd)
    if common is not None and _store_populated("palace", common / "chaos-engine" / "mempalace"):
        return True
    return (cwd / "graphify-out").exists() or (primary / "graphify-out").exists()


def user_scoped_project_state(cwd: Path) -> Path | None:
    """XDG ``projects/<hash>/`` only for an explicit user-scope install.

    Bare repositories keep ``.git/chaos-engine`` and the worktree
    ``graphify-out``. The hash is the primary worktree, so linked worktrees
    share one directory. A project overlay, an existing git palace, or a
    local ``graphify-out`` stays in the repository.
    """
    if resolve_common_dir(cwd) is None:
        return None
    if not _explicit_user_scope(cwd):
        return None
    primary = resolve_primary_root(cwd)
    root = cwd.resolve()
    if _keeps_in_tree_stores(root, primary):
        return None
    digest = hashlib.sha256(os.path.normcase(str(primary)).encode()).hexdigest()[:12]
    from runtime.user_paths import data_dir

    return data_dir() / "projects" / digest


def _local_palace(cwd: Path) -> Path:
    state = user_scoped_project_state(cwd)
    if state is not None:
        return state / "mempalace"
    common = resolve_common_dir(cwd)
    if common is not None:
        return common / "chaos-engine" / "mempalace"
    return cwd.resolve() / ".chaos-engine-state" / "mempalace"


def resolve_palace(cwd: Path) -> Path:
    """Return the one sqlite_exact palace for this repository."""
    configured = _override(("CHAOS_ENGINE_MEMPALACE", "SHA" + "FT_MEMPALACE"))
    if configured is not None:
        return configured
    return _shared_or_local(cwd, _local_palace(cwd), "palace")


def _env_palace_backend() -> str | None:
    chosen = os.environ.get("CHAOS_ENGINE_MEMPALACE_BACKEND", "").strip().lower()
    if chosen in _PALACE_CHOICES:
        return chosen
    return None


def _chroma_ready(palace: Path) -> bool:
    database = palace / "chroma.sqlite3"
    return database.is_file() and not database.is_symlink()


def resolve_palace_backend(cwd: Path) -> str:
    """``hybrid`` when pinned or a Chroma store exists, else ``sqlite_exact``."""
    chosen = _env_palace_backend()
    if chosen:
        return chosen
    if _chroma_ready(resolve_palace(cwd)):
        return DEFAULT_PALACE_BACKEND
    return FALLBACK_PALACE_BACKEND


def mempalace_backend_flag(palace: Path) -> str:
    """CLI backend. Semantic modes ask MemPalace for chromadb."""
    chosen = _env_palace_backend()
    if chosen is None:
        chosen = DEFAULT_PALACE_BACKEND if _chroma_ready(palace) else FALLBACK_PALACE_BACKEND
    if chosen in {"hybrid", "chromadb"}:
        return "chromadb"
    return FALLBACK_PALACE_BACKEND


NESTED_REPOSITORY_PRUNE = frozenset({".git", "node_modules", ".chaos-engine", ".chaos-engine-state",
                                      ".chaos-engine-runtime", "graphify-out", ".memory", "target"})


def nested_repository_roots(project: Path) -> list[str]:
    """Relative POSIX paths of Git repositories or worktrees below ``project``.

    A directory holding a ``.git`` directory or file (worktree, submodule) is a
    nested repository; it is reported once and never descended into. The root
    itself is not reported. Symlinked directories are not followed.
    """
    root = project.resolve()
    found: list[str] = []
    for current, directories, _files in os.walk(root, followlinks=False):
        here = Path(current)
        kept = []
        for name in sorted(directories):
            if name in NESTED_REPOSITORY_PRUNE:
                continue
            child = here / name
            if child.is_symlink():
                continue
            marker = child / ".git"
            if marker.is_dir() or marker.is_file():
                found.append(child.relative_to(root).as_posix())
                continue
            kept.append(name)
        directories[:] = kept
    return found


def palace_candidates(cwd: Path) -> list[Path]:
    """Every location a palace for this project may live in (#state relocation)."""
    project = cwd.resolve()
    candidates = [project / ".chaos-engine-state" / "mempalace"]
    common = resolve_common_dir(cwd)
    if common is not None:
        candidates.append(common / "chaos-engine" / "mempalace")
    in_tree = project / ".git" / "chaos-engine" / "mempalace"
    if in_tree not in candidates:
        candidates.append(in_tree)
    return candidates


def legacy_palace(cwd: Path) -> Path:
    """Project-local palace written by older host MCP args. Do not delete it."""
    return cwd.resolve() / ".chaos-engine-state" / "mempalace"


def palace_migration_hint(cwd: Path) -> str | None:
    """Hint when the legacy directory exists and is not the shared palace."""
    legacy = legacy_palace(cwd)
    canonical = resolve_palace(cwd)
    try:
        if legacy.is_symlink() or not legacy.is_dir():
            return None
        if legacy.resolve() == canonical.resolve():
            return None
    except OSError:
        return None
    return (
        "legacy MemPalace directory "
        f"{legacy} differs from the shared palace {canonical}; "
        "leave that data in place and point MCP at the shared palace"
    )


def _local_graph_out(cwd: Path) -> Path:
    state = user_scoped_project_state(cwd)
    if state is not None:
        return state / "graphify-out"
    common = resolve_common_dir(cwd)
    if common is not None:
        return _main_worktree(cwd, common) / "graphify-out"
    return cwd.resolve() / "graphify-out"


def resolve_graph_out(cwd: Path) -> Path:
    """Return the one graphify-out directory for this repository."""
    configured = _override(("CHAOS_ENGINE_GRAPHIFY_OUT", "SHA" + "FT_GRAPHIFY_OUT"))
    if configured is not None:
        return configured
    return _shared_or_local(cwd, _local_graph_out(cwd), "graph")


ACCOUNT_RECEIPT_NAME = ".chaos-engine-dependencies.json"


def _origin_url(cwd: Path) -> str | None:
    try:
        raw = _git(cwd, "remote", "get-url", "origin")
    except RuntimeError:
        return None
    return raw.strip() or None


def _registry_dir() -> Path:
    """User registry of populated stores, keyed by origin URL.

    ``CHAOS_ENGINE_STORE_REGISTRY`` isolates tests from the real home directory.
    """
    override = os.environ.get("CHAOS_ENGINE_STORE_REGISTRY", "").strip()
    if override:
        path = Path(override).expanduser()
        if not path.is_absolute():
            raise RuntimeError("CHAOS_ENGINE_STORE_REGISTRY must be absolute")
        return path
    from runtime.user_paths import data_dir, legacy_data_dir, prefer_existing

    return prefer_existing(data_dir() / "store-registry", legacy_data_dir() / "store-registry").resolve()


def _registry_path(origin: str) -> Path:
    digest = hashlib.sha256(origin.encode("utf-8")).hexdigest()[:16]
    return _registry_dir() / f"{digest}.json"


def _read_record(origin: str) -> dict[str, Any]:
    path = _registry_path(origin)
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return document if isinstance(document, dict) else {}


def _write_record(origin: str, record: dict[str, Any]) -> None:
    path = _registry_path(origin)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    temporary.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def _store_populated(kind: str, path: Path) -> bool:
    names = ("sqlite_exact.sqlite3", "chroma.sqlite3") if kind == "palace" else ("graph.json",)
    return any(
        (candidate := path / name).is_file() and not candidate.is_symlink() for name in names
    )


def _remember_receipt(cwd: Path, record: dict[str, Any], origin: str) -> None:
    source = cwd.resolve() / ACCOUNT_RECEIPT_NAME
    if source.is_symlink() or not source.is_file():
        return
    destination = _registry_path(origin).with_name(_registry_path(origin).stem + "-receipt.json")
    temporary = destination.with_name(f".{destination.name}.{secrets.token_hex(4)}.tmp")
    shutil.copyfile(source, temporary)
    temporary.replace(destination)
    record["receipt"] = str(destination)


def _remember(cwd: Path, origin: str, kind: str, location: Path) -> None:
    record = _read_record(origin)
    record["origin"] = origin
    record[kind] = str(location)
    roots = [item for item in record.get("roots", []) if isinstance(item, str)]
    root = str(cwd.resolve())
    if root not in roots:
        roots.append(root)
    record["roots"] = roots
    _remember_receipt(cwd, record, origin)
    _write_record(origin, record)


def _registered_path(origin: str, kind: str) -> Path | None:
    raw = _read_record(origin).get(kind)
    if not isinstance(raw, str) or not raw:
        return None
    path = Path(raw)
    if not _store_populated(kind, path):
        return None
    return path


def _shared_or_local(cwd: Path, local: Path, kind: str) -> Path:
    """Prefer this checkout's populated store, else the one already mined for its origin."""
    origin = _origin_url(cwd)
    if origin is None:
        return local
    try:
        if _store_populated(kind, local):
            _remember(cwd, origin, kind, local)
            return local
        shared = _registered_path(origin, kind)
        if shared is not None:
            _remember(cwd, origin, kind, shared)
            return shared
    except OSError:
        return local
    return local


def registered_roots(cwd: Path) -> list[Path]:
    """Checkout roots that share this origin, including ``cwd``."""
    roots: list[Path] = []
    origin = _origin_url(cwd)
    if origin is not None:
        for item in _read_record(origin).get("roots", []):
            if isinstance(item, str) and item:
                roots.append(Path(item))
    current = cwd.resolve()
    if current not in roots:
        roots.append(current)
    return roots


def registered_account_receipt(cwd: Path) -> Path | None:
    """User-scoped account receipt copied from a checkout of this origin."""
    origin = _origin_url(cwd)
    if origin is None:
        return None
    raw = _read_record(origin).get("receipt")
    if not isinstance(raw, str) or not raw:
        return None
    path = Path(raw)
    if path.is_symlink() or not path.is_file():
        return None
    return path


def repository_relative(source: str, roots: list[Path]) -> str | None:
    """Repository-relative POSIX path for a drawer ``source_file`` under one of ``roots``."""
    text = str(source).strip()
    if not text:
        return None
    path = Path(text)
    if not path.is_absolute():
        if any(part == ".." for part in path.parts):
            return None
        return path.as_posix()
    for root in roots:
        try:
            relative = path.resolve().relative_to(Path(root).resolve())
        except (ValueError, OSError):
            continue
        return relative.as_posix()
    return None


def equivalent_source_files(source: str, roots: list[Path]) -> list[str]:
    """Other ``source_file`` strings that name the same repository-relative file."""
    relative = repository_relative(source, roots)
    if relative is None:
        return []
    values: list[str] = []
    if relative != source:
        values.append(relative)
    for root in roots:
        try:
            absolute = str((Path(root) / relative).resolve())
        except OSError:
            continue
        if absolute != source and absolute not in values:
            values.append(absolute)
    return values


def palace_records_source(cwd: Path, relative: str) -> bool:
    """True when the shared palace already has a drawer for this repository-relative file."""
    database = resolve_palace(cwd) / "sqlite_exact.sqlite3"
    if not database.is_file() or database.is_symlink():
        return False
    roots = registered_roots(cwd)
    wanted = Path(relative).as_posix()
    try:
        connection = sqlite3.connect(sqlite_ro_uri(database), uri=True)
    except sqlite3.Error:
        return False
    try:
        try:
            rows = connection.execute(
                "SELECT json_extract(metadata_json, '$.source_file') FROM documents"
            ).fetchall()
        except sqlite3.Error:
            return False
    finally:
        connection.close()
    return any(
        isinstance(stored, str) and repository_relative(stored, roots) == wanted
        for (stored,) in rows
    )


def inject_mempalace_arguments(arguments: list[str], palace: Path) -> list[str]:
    """Place ``--palace`` and ``--backend`` before the MemPalace subcommand.

    A caller-supplied ``--palace`` keeps its path but still gets the pinned
    backend, so an ambient backend selection cannot pick another one (#6212).
    """
    if "--backend" in arguments:
        return list(arguments)
    if "--palace" in arguments:
        return ["--backend", mempalace_backend_flag(palace), *arguments]
    if arguments and arguments[0].startswith("-"):
        return list(arguments)
    return [
        "--palace",
        str(palace),
        "--backend",
        mempalace_backend_flag(palace),
        *arguments,
    ]


def store_smoke_commands() -> dict[str, list[str]]:
    """Smoke probes that must return a real hit, not only ``--help``."""
    return {
        "graphify": ["query", "chaos-engine"],
        "mempalace": ["search", "chaos-engine"],
    }


def inject_graphify_arguments(arguments: list[str], graph_json: Path) -> list[str]:
    """Point graph-reading Graphify subcommands at the shared graph.json."""
    if not arguments or arguments[0] not in GRAPHIFY_GRAPH_COMMANDS:
        return list(arguments)
    if "--graph" in arguments:
        return list(arguments)
    return [*arguments, "--graph", str(graph_json)]


DEFAULT_BRANCH_FALLBACKS = ("main", "master")


def _read_ref(common: Path, ref: str) -> str | None:
    """Resolve a ref path to a 40-char SHA, following symref hops up to 4."""
    current_ref = ref
    for _hop in range(4):
        refpath = common / current_ref
        if refpath.is_file():
            try:
                content = refpath.read_text(encoding="utf-8").strip()
            except (OSError, UnicodeDecodeError):
                content = ""
            if content.startswith("ref: "):
                current_ref = content[len("ref: "):].strip()
                continue
            if len(content) == 40 and all(c in "0123456789abcdef" for c in content):
                return content
        # Fallback to packed-refs when the loose ref is not found or is a symref.
        packed = common / "packed-refs"
        if packed.is_file():
            try:
                lines = packed.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                lines = []
            for line in lines:
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or stripped.startswith("^"):
                    continue
                parts = stripped.split()
                if len(parts) >= 2 and parts[1] == current_ref:
                    sha = parts[0]
                    if len(sha) == 40 and all(c in "0123456789abcdef" for c in sha):
                        return sha
        return None
    return None


def default_branch_commit(cwd: Path) -> str:
    """Return the local default-branch tip. Does not fetch."""
    # Fast path: read git metadata files directly when no env overrides.
    if "GIT_DIR" not in os.environ and "GIT_WORK_TREE" not in os.environ:
        common = _fast_git_common_dir(cwd)
        if common is not None:
            seen: set[str] = set()
            # Check refs/remotes/origin/HEAD (symbolic or direct SHA).
            head_ref = common / "refs" / "remotes" / "origin" / "HEAD"
            if head_ref.is_file():
                try:
                    head_content = head_ref.read_text(encoding="utf-8").strip()
                except (OSError, UnicodeDecodeError):
                    head_content = ""
                if head_content.startswith("ref: "):
                    symref = head_content[len("ref: "):].strip()
                    sha = _read_ref(common, symref)
                    if sha:
                        seen.add(symref)
                        seen.add("refs/remotes/origin/HEAD")
                        return sha
                else:
                    sha = head_content.strip()
                    if len(sha) == 40 and all(c in "0123456789abcdef" for c in sha):
                        seen.add("refs/remotes/origin/HEAD")
                        return sha
            # Check origin/main and origin/master.
            for fb in DEFAULT_BRANCH_FALLBACKS:
                ref = f"refs/remotes/origin/{fb}"
                if ref not in seen:
                    sha = _read_ref(common, ref)
                    if sha:
                        seen.add(ref)
                        return sha
            # Check config file for [remote "..."] to confirm remotes exist.
            config_path = common / "config"
            if config_path.is_file():
                try:
                    cfg_text = config_path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    cfg_text = ""
                if "[remote " in cfg_text:
                    # Remotes exist but no ref resolved; fall through to _git.
                    pass
            # No remote refs found — fall back to _git (handles local-only repos).
    # Fallback: use the original _git-based implementation.
    candidates: list[str] = []
    try:
        symbolic = _git(cwd, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    except RuntimeError:
        symbolic = ""
    if symbolic:
        candidates.append(symbolic)
    # #6216: conventional names only as a fallback when origin/HEAD is unset.
    candidates.extend(f"refs/remotes/origin/{name}" for name in DEFAULT_BRANCH_FALLBACKS)
    try:
        remotes = _git(cwd, "remote")
    except RuntimeError:
        remotes = "unknown"
    if not remotes:
        # #6493: a local-only repository has no remote default branch to fetch;
        # its local main/master is the default branch.
        candidates.extend(f"refs/heads/{name}" for name in DEFAULT_BRANCH_FALLBACKS)
    seen: set[str] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        try:
            sha = _git(cwd, "rev-parse", "--verify", "--quiet", candidate)
        except RuntimeError:
            continue
        if len(sha) == 40 and all(character in "0123456789abcdef" for character in sha):
            return sha
    raise RuntimeError(
        "default-branch commit is not available locally. fix-next: git fetch"
    )


def _marker_path(graph_out: Path) -> Path | None:
    generic = graph_out / GENERIC_MARKER
    if generic.is_file():
        return generic
    legacy = graph_out / LEGACY_MARKER
    if legacy.is_file():
        return legacy
    return None


def _read_marker(graph_out: Path) -> dict[str, object] | None:
    path = _marker_path(graph_out)
    if path is None:
        return None
    import json

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _manifest_digest(graph_out: Path) -> str | None:
    manifest = graph_out / "manifest.json"
    if not manifest.is_file():
        return None
    return hashlib.sha256(manifest.read_bytes()).hexdigest()


_JOINT_RANK = {
    "fresh": 0,
    "default-fresh-worktree-drift": 1,
    "stale": 2,
    "missing": 3,
    "degraded": 4,
}


def _hex_revision(value: object) -> str | None:
    if not isinstance(value, str) or len(value) != 40:
        return None
    if any(character not in "0123456789abcdef" for character in value):
        return None
    return value


def _worktree_head(cwd: Path) -> str | None:
    try:
        return _hex_revision(_git(cwd, "rev-parse", "--verify", "--quiet", "HEAD"))
    except RuntimeError:
        return None


def _graph_index_facts(cwd: Path) -> tuple[str | None, str]:
    graph_out = resolve_graph_out(cwd)
    if not (graph_out / "graph.json").is_file():
        return None, "missing"
    digest = _manifest_digest(graph_out)
    marker = _read_marker(graph_out)
    indexed = None
    expected = None
    if isinstance(marker, dict):
        indexed = _hex_revision(marker.get("indexed_revision"))
        if isinstance(marker.get("manifest_sha256"), str):
            expected = marker.get("manifest_sha256")
    if digest is None or (indexed is not None and expected != digest):
        return indexed, "degraded"
    if indexed is None or expected != digest:
        return indexed, "missing"
    return indexed, "ok"


def _palace_index_facts(cwd: Path) -> tuple[str | None, str]:
    palace = resolve_palace(cwd)
    recorded = palace_indexed_revision(palace)
    if not palace_drawer_count(palace):
        return recorded, "missing"
    if recorded is None:
        return None, "missing"
    return recorded, "ok"


def _memory_index_facts(cwd: Path) -> tuple[str | None, str]:
    primary = resolve_primary_root(cwd)
    if not (primary / ".memory" / "config.json").is_file():
        return None, "unconfigured"
    common = resolve_common_dir(cwd)
    state_root = common if common is not None else (primary / ".chaos-engine-state")
    recorded = memory_indexed_revision(state_root)
    if recorded is None:
        return None, "missing"
    return recorded, "ok"


def _component_joint(kind: str, indexed: str | None, tip: str, head: str) -> str:
    if kind == "unconfigured":
        return "unconfigured"
    if kind == "degraded":
        return "degraded"
    if kind != "ok" or not indexed:
        return "missing"
    if not tip or indexed != tip:
        return "stale"
    if head and head != indexed:
        return "default-fresh-worktree-drift"
    return "fresh"


def _show_indexed(kind: str, indexed: str | None) -> str:
    if kind == "unconfigured":
        return "unconfigured"
    if indexed:
        return indexed
    if kind == "degraded":
        return "degraded"
    return "missing"


def _head_equals(kind: str, indexed: str | None, head: str) -> str:
    if kind == "unconfigured":
        return "n/a"
    if not indexed or not head:
        return "false"
    return "true" if indexed == head else "false"


def store_consistency(cwd: Path) -> dict[str, object]:
    """Indexed revision, default tip, worktree HEAD, and one joint state (#534)."""
    git = is_git_work_tree(cwd)
    tip = ""
    try:
        tip = default_branch_commit(cwd) if git else project_content_revision(cwd)
    except RuntimeError:
        tip = ""
    head = _worktree_head(cwd) or "" if git else tip
    facts = {
        "graphify": _graph_index_facts(cwd),
        "mempalace": _palace_index_facts(cwd),
        "memory": _memory_index_facts(cwd),
    }
    states = [_component_joint(kind, indexed, tip, head) for indexed, kind in facts.values()]
    joint = "fresh"
    for state in states:
        if state != "unconfigured" and _JOINT_RANK[state] > _JOINT_RANK[joint]:
            joint = state
    graph_indexed, graph_kind = facts["graphify"]
    note = ""
    if graph_kind == "ok" and tip and graph_indexed == tip and head and head != tip:
        note = "index is the default-branch snapshot, not current for this worktree"
    rows: dict[str, object] = {}
    for name, (indexed, kind) in facts.items():
        rows[name] = {
            "indexed": _show_indexed(kind, indexed),
            "equals": _head_equals(kind, indexed, head),
            "state": _component_joint(kind, indexed, tip, head),
        }
    return {"joint": joint, "tip": tip, "head": head, "note": note, **rows}


def format_store_consistency(report: dict[str, object]) -> str:
    """One line. ``tool.py stores status`` prints this from ``graph_freshness``."""
    parts = [
        f"joint={report['joint']}",
        f"tip={report['tip'] or 'missing'}",
        f"head={report['head'] or 'missing'}",
    ]
    for name in ("graphify", "mempalace", "memory"):
        row = report[name]
        if not isinstance(row, dict):
            continue
        parts.append(f"indexed_{name}={row['indexed']}")
        parts.append(f"head_equals_indexed_{name}={row['equals']}")
    if report.get("note"):
        parts.append(str(report["note"]))
    return " ".join(parts)


def _consistency_text(cwd: Path) -> str:
    try:
        if not is_git_work_tree(cwd):
            return ""
        return format_store_consistency(store_consistency(cwd))
    except (OSError, RuntimeError):
        return ""


def _worktree_has_symbol(cwd: Path, symbol: str) -> bool:
    if not symbol or not is_git_work_tree(cwd):
        return False
    try:
        _git(cwd, "grep", "-F", "-I", "-n", symbol, "--", ".")
    except RuntimeError:
        return False
    return True


def graph_symbol_miss(cwd: Path, symbol: str) -> str:
    """A feature-only symbol is a default-branch index gap, not a worktree miss."""
    graph_file = resolve_graph_out(cwd) / "graph.json"
    try:
        body = graph_file.read_text(encoding="utf-8") if graph_file.is_file() else ""
    except OSError:
        body = ""
    if symbol and symbol in body:
        return ""
    report = store_consistency(cwd)
    text = format_store_consistency(report)
    if _worktree_has_symbol(cwd, symbol) and report.get("note"):
        return (
            f"{symbol} is absent from the Graphify index. "
            "The index is the default-branch snapshot, not current for this worktree. "
            + text
        )
    return text


def _is_non_repo_user_store_dir(cwd: Path) -> bool:
    """True when *cwd* is the user-scope ChaosEngine data/state dir rather than a repository (#934)."""
    if is_git_work_tree(cwd):
        return False
    try:
        resolved = cwd.resolve()
    except OSError:
        return False
    from runtime.user_paths import data_dir, legacy_data_dir, legacy_state_dir, state_dir

    for base in (data_dir(), legacy_data_dir(), state_dir(), legacy_state_dir()):
        try:
            if resolved == base.resolve():
                return True
        except OSError:
            continue
    return False


def _child_git_repos(cwd: Path) -> list[Path]:
    """Direct child git repositories under a non-git parent workspace (#934)."""
    if is_git_work_tree(cwd):
        return []
    try:
        resolved = cwd.resolve()
        if not resolved.is_dir():
            return []
        children = []
        for entry in sorted(resolved.iterdir(), key=lambda p: p.name.casefold()):
            if entry.is_symlink() or not entry.is_dir():
                continue
            if (entry / ".git").exists():
                children.append(entry)
        return children
    except OSError:
        return []


def graph_freshness(cwd: Path) -> tuple[bool, str]:
    """Report whether the shared graph matches the local default-branch tip."""
    if _is_non_repo_user_store_dir(cwd):
        return True, "user-scope ChaosEngine dir (no repository revision marker required)"
    child_repos = _child_git_repos(cwd)
    if child_repos and not (cwd / ".chaos-engine").is_dir():
        statuses: list[str] = []
        all_ok = True
        for repo in child_repos:
            repo_graph = resolve_graph_out(repo) / "graph.json"
            if not repo_graph.is_file():
                statuses.append(f"{repo.name}:absent")
                continue
            ok, msg = graph_freshness(repo)
            statuses.append(f"{repo.name}:{'fresh' if ok else msg.split(' ', 1)[0]}")
            if not ok and "not current for this worktree" not in msg:
                all_ok = False
        return all_ok, "multi-repo (" + ", ".join(statuses) + ")"
    graph_out = resolve_graph_out(cwd)
    graph_json = graph_out / "graph.json"
    if not graph_json.is_file():
        return False, "absent - shared Graphify cache is not built"
    digest = _manifest_digest(graph_out)
    if digest is None:
        return False, "stale - shared Graphify cache has no manifest.json"
    marker = _read_marker(graph_out)
    if not isinstance(marker, dict):
        return False, "stale - shared Graphify cache has no indexed revision marker"
    indexed = marker.get("indexed_revision")
    expected = marker.get("manifest_sha256")
    if not isinstance(indexed, str) or len(indexed) != 40:
        return False, "stale - indexed revision marker has no valid revision"
    if not isinstance(expected, str) or expected != digest:
        return False, "stale - Graphify manifest changed after revision marker"
    if not is_git_work_tree(cwd):
        requested = project_content_revision(cwd)
        if indexed != requested:
            return False, f"stale - indexed={indexed} requested={requested} (non-git fingerprint)"
        return True, str(graph_out)
    try:
        requested = default_branch_commit(cwd)
    except RuntimeError as error:
        return False, str(error)
    report = _consistency_text(cwd)
    if indexed != requested:
        suffix = f" {report}" if report else ""
        return False, f"stale - indexed={indexed} requested={requested}{suffix}"
    # Worktree drift is not a rebuild. The bool stays false so retrieve
    # cannot call the default-branch snapshot current for this worktree.
    if report and "not current for this worktree" in report:
        return False, report
    if report:
        return True, report
    return True, str(graph_out)


def write_marker(graph_out: Path, revision: str) -> Path:
    """Bind the shared cache to the revision that was indexed."""
    import json

    digest = _manifest_digest(graph_out)
    if digest is None:
        raise RuntimeError("Graphify manifest.json is absent; extract did not finish")
    graph_out.mkdir(parents=True, exist_ok=True)
    marker = graph_out / GENERIC_MARKER
    temporary = marker.with_suffix(marker.suffix + ".tmp")
    temporary.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "indexed_revision": revision,
                "manifest_sha256": digest,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    temporary.replace(marker)
    return marker


# #7303/#7487: emitted for never-indexed non-git graphs; severity maps to warning.
NON_GIT_GRAPHIFY_DETAIL = (
    "n/a - not a git repository; Graphify freshness binds to a git revision"
)


def is_git_work_tree(cwd: Path) -> bool:
    """False only when git positively says cwd is outside any work tree."""
    if _fast_git_common_dir(cwd) is not None:
        return True
    try:
        _git(cwd, "rev-parse", "--git-dir")
    except RuntimeError:
        return False
    except OSError:
        return True
    return True


_FINGERPRINT_SKIP = frozenset({
    ".git", ".chaos-engine-runtime", "graphify-out", "graphify-out.replacing",
    ".memory", "target", "node_modules", "__pycache__", ".chaos-engine-state",
})
_FINGERPRINT_HOST_FILES = frozenset({
    "AGENTS.md", "AGENT.md", "AGENTS.override.md", "CLAUDE.md", "CLAUDE.local.md",
    "GEMINI.md", "opencode.json", "mempalace.yaml", "entities.json",
})
_FINGERPRINT_NESTED_HOST_FILES = frozenset({
    "AGENTS.md", "AGENT.md", "AGENTS.override.md", "CLAUDE.md", "CLAUDE.local.md", "GEMINI.md",
})

def _load_fingerprint_inventory_globs() -> tuple[str, ...]:
    inv_path = Path(__file__).resolve().parents[2] / "references" / "instruction-inventory.json"
    if not inv_path.is_file():
        return ()
    try:
        doc = json.loads(inv_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return ()
    globs: list[str] = []
    for section in ("class_i", "class_p"):
        rows = doc.get(section)
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get("glob"), str):
                    g = row["glob"].strip()
                    if g and not g.startswith("."):
                        globs.append(g)
    return tuple(globs)

def _is_managed_instruction_path(relative_posix: str, name: str, *, is_root: bool, inv_globs: tuple[str, ...]) -> bool:
    if name in _FINGERPRINT_NESTED_HOST_FILES:
        return True
    if is_root and name in _FINGERPRINT_HOST_FILES:
        return True
    if name.endswith(".local.toml") or name.endswith(".local.json"):
        return True
    if inv_globs:
        rel_path = Path(relative_posix)
        for pattern in inv_globs:
            if rel_path.match(pattern):
                return True
    return False

def project_content_revision(cwd: Path) -> str:
    """40-hex blake2b of sorted relative paths + file bytes for a non-git tree. #7487/#736"""
    root = Path(cwd).resolve()
    inv_globs = _load_fingerprint_inventory_globs()
    digest = hashlib.blake2b(digest_size=20)
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            name for name in dirnames
            if name not in _FINGERPRINT_SKIP and name != "plugins" and not name.startswith(".")
        )
        relative_dir = Path(dirpath).resolve().relative_to(root)
        if any(part in _FINGERPRINT_SKIP for part in relative_dir.parts):
            dirnames[:] = []
            continue
        is_root = not relative_dir.parts
        for name in sorted(filenames):
            if name.startswith(".") or name.endswith(".pyc"):
                continue
            rel_posix = name if is_root else f"{relative_dir.as_posix()}/{name}"
            if _is_managed_instruction_path(rel_posix, name, is_root=is_root, inv_globs=inv_globs):
                continue
            path = Path(dirpath) / name
            try:
                if not path.is_file() or path.is_symlink():
                    continue
            except OSError:
                continue
            files.append(path)
    for path in files:
        rel = path.resolve().relative_to(root).as_posix().encode("utf-8")
        digest.update(rel)
        digest.update(b"\0")
        try:
            digest.update(path.read_bytes())
        except OSError:
            digest.update(b"?")
        digest.update(b"\n")
    return digest.hexdigest()


def store_revision(cwd: Path) -> str:
    """One revision for the marker and the next doctor: git tip, else content hash."""
    if is_git_work_tree(cwd):
        return default_branch_commit(cwd)
    return project_content_revision(cwd)


def _has_commit(cwd: Path) -> bool:
    """True when HEAD resolves; unknown git state counts as having one."""
    try:
        _git(cwd, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    except RuntimeError:
        try:
            _git(cwd, "rev-parse", "--git-dir")
        except (RuntimeError, OSError):
            return True
        return False
    except OSError:
        return True
    return True


def _git_metadata_husk(cwd: Path) -> bool:
    """True when ``.git`` is a husk: missing objects/refs, or a born HEAD object is gone.

    A symbolic unborn HEAD stays a normal empty repository. Only a linked
    worktree (``worktrees/<name>``) climbs to the common dir, so a valid
    worktree is not a husk and a ``modules/`` gitdir stays one. This check
    does not import the installer and does not suggest a commit on a husk.
    """
    marker = cwd / ".git"
    if not marker.exists():
        return False
    common = marker
    if marker.is_file():
        try:
            raw = marker.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return True
        target: Path | None = None
        for line in raw.splitlines():
            if line.startswith("gitdir:"):
                target = Path(line.split(":", 1)[1].strip())
                break
        if target is None:
            return True
        if not target.is_absolute():
            target = (marker.parent / target).resolve()
        else:
            target = target.resolve()
        # Only …/worktrees/<name> climbs; a modules/ gitdir stays on its own gitdir.
        if target.parent.name == "worktrees" and (target.parent.parent / "objects").is_dir():
            common = target.parent.parent
        else:
            common = target
    objects = common / "objects"
    refs = common / "refs"
    if not objects.is_dir() or not refs.is_dir():
        return True
    head = common / "HEAD"
    try:
        text = head.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return True
    if text.startswith("ref:"):
        return False
    if len(text) < 4 or any(character not in "0123456789abcdefABCDEF" for character in text):
        return False
    loose = objects / text[:2] / text[2:]
    if loose.is_file():
        return False
    pack = objects / "pack"
    if pack.is_dir() and any(pack.glob("*.pack")):
        return False
    return True


def graphify_doctor_row(cwd: Path) -> dict[str, str] | None:
    """Doctor row for an existing shared graph. Missing caches stay the setup plan."""
    if _is_non_repo_user_store_dir(cwd):
        return None
    if _child_git_repos(cwd) and not (cwd / ".chaos-engine").is_dir():
        fresh, message = graph_freshness(cwd)
        return {
            "status": "healthy" if fresh else "sync-advisory",
            "detail": message,
            **(
                {}
                if fresh
                else {"fixNext": f"{python_cli()} {_tool_cli_st(cwd)} stores refresh --if-stale --project <repo>"}
            ),
        }
    graph_out = resolve_graph_out(cwd)
    if not graph_out.exists():
        return None
    fresh, message = graph_freshness(cwd)
    if fresh:
        return {"status": "healthy", "detail": message}
    if (
        "not current for this worktree" in message
        and not message.startswith("stale - indexed=")
    ):
        return {
            "status": "sync-advisory",
            "detail": message,
            "fixNext": "index is the default-branch snapshot; not current for this worktree",
        }
    # Classify a husk before git rev-parse. A directory .git missing objects/refs
    # makes HEAD^{commit} walk into a parent repository and look committed.
    if _git_metadata_husk(cwd):
        return {
            "status": "absent",
            "detail": "git-husk blocks Graphify until git metadata is restored",
            "fixNext": (
                "git-husk: restore git metadata using references/box-durability.md "
                "before Graphify can index"
            ),
        }
    tool_cli = _tool_cli_st(cwd)
    install_cli = _install_cli_st(cwd)
    if not is_git_work_tree(cwd):
        # #7487: fingerprint-stale → repair. Never-indexed keeps #7303 warning detail.
        fix = f"{python_cli()} {install_cli} repair --project . --component graphify"
        if "non-git fingerprint" in message:
            return {"status": "degraded", "detail": message, "fixNext": fix}
        return {
            "status": "degraded",
            "detail": NON_GIT_GRAPHIFY_DETAIL,
            "fixNext": fix,
        }
    if not _has_commit(cwd):
        # #6499: repair cannot index a repository with no commits; say so.
        return {
            "status": "absent",
            "detail": "waiting for the first commit - Graphify indexes a revision",
            "fixNext": (
                "commit once (git add <tracked-safe paths> && git commit -m init), then "
                f"{python_cli()} {install_cli} repair --project . --component graphify"
            ),
        }
    if _readable_tip_lag(message, graph_out):
        # A readable graph behind the tip is still a lead. Stale stays on the
        # retrieve receipt (#6409). Doctor must not call that degraded.
        return {
            "status": "sync-advisory",
            "detail": message,
            "fixNext": f"{python_cli()} {tool_cli} stores refresh --if-stale",
        }
    if message.startswith("stale - shared Graphify cache has no indexed revision marker"):
        # Present files with no stamp are not a failed install. A bad stamp stays degraded.
        return {
            "status": "sync-advisory",
            "detail": message,
            "fixNext": f"{python_cli()} {tool_cli} stores refresh --if-stale",
        }
    return {
        "status": "degraded",
        "detail": message,
        "fixNext": f"{python_cli()} {install_cli} repair --project . --component graphify",
    }


def _readable_tip_lag(message: str, graph_out: Path) -> bool:
    """
    True only when the graph parses and the sole gap is the branch tip.

    A file larger than 2 bytes can still be corrupt. Doctor must not call that
    sync-advisory (#7824).
    """
    graph = graph_out / "graph.json"
    if not (message.startswith("stale - indexed=") and graph.is_file() and graph.stat().st_size > 2):
        return False
    try:
        parsed = json.loads(graph.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        return False
    return isinstance(parsed, (dict, list))


def _user_home() -> Path:
    from runtime.user_paths import home_dir

    return home_dir()


def home_palace_note() -> str:
    """Name a Chroma home palace without opening or migrating it."""
    chroma = _user_home() / ".mempalace" / "palace" / "chroma.sqlite3"
    if chroma.is_file():
        return "ignored-chroma"
    return ""


def read_wing(root: Path) -> str | None:
    """Return the single wing declared in mempalace.yaml, when present."""
    path = root / "mempalace.yaml"
    if not path.is_file():
        return None
    found: list[str] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("wing:"):
            continue
        value = stripped.split(":", 1)[1].strip()
        if value:
            found.append(value)
    if len(found) == 1:
        return found[0]
    return None


class RefreshBusy(RuntimeError):
    """Another process holds the shared store refresh lock."""


class SnapshotRefused(RuntimeError):
    """A store snapshot or restore was refused because the refresh lease is held (#7118)."""


CORRUPT_PALACE_DETAIL = "corrupt → quarantine + rebuild"


@contextmanager
def refresh_lock(common_dir: Path) -> Iterator[None]:
    """Hold the repository store lock. A second refresh exits without building."""
    lock_dir = common_dir / "chaos-engine"
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / LOCK_NAME
    lock_file = lock_path.open("a+b")
    if lock_file.seek(0, os.SEEK_END) == 0:
        lock_file.write(b"\0")
        lock_file.flush()
    lock_file.seek(0)
    try:
        if os.name == "nt":
            import msvcrt  # pylint: disable=import-outside-toplevel

            msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl  # pylint: disable=import-outside-toplevel

            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        lock_file.close()
        raise RefreshBusy("store refresh is already running") from error
    try:
        yield
    finally:
        lock_file.seek(0)
        if os.name == "nt":
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        lock_file.close()


_QUICK_CHECK_CACHE: dict[str, tuple[int, int, int, int, str]] = {}
_QUICK_CHECK_STAMP_FILE = ".quick-check-stamp.json"
_SQLITE_HEADER_MAGIC = b"SQLite format 3\x00"

def _sqlite_stat_signature(resolved: Path, wal: Path) -> tuple[int, int, int, int] | None:
    try:
        st = resolved.stat()
    except OSError:
        return None
    wal_size = 0
    wal_mtime = 0
    if wal.is_file():
        try:
            wst = wal.stat()
            wal_size = int(wst.st_size)
            wal_mtime = int(wst.st_mtime_ns)
        except OSError:
            pass
    return (int(st.st_size), int(st.st_mtime_ns), wal_size, wal_mtime)

def _read_quick_check_stamp(resolved: Path, sig: tuple[int, int, int, int]) -> str | None:
    key = str(resolved)
    mem = _QUICK_CHECK_CACHE.get(key)
    if mem is not None and mem[:4] == sig:
        return mem[4]
    stamp_path = resolved.parent / _QUICK_CHECK_STAMP_FILE
    if not stamp_path.is_file() or stamp_path.is_symlink():
        return None
    try:
        doc = json.loads(stamp_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(doc, dict):
        return None
    entry = doc.get(resolved.name)
    if (
        isinstance(entry, dict)
        and entry.get("sig") == list(sig)
        and entry.get("result") == "ok"
    ):
        _QUICK_CHECK_CACHE[key] = (*sig, "ok")
        return "ok"
    return None

def _write_quick_check_stamp(resolved: Path, sig: tuple[int, int, int, int]) -> None:
    key = str(resolved)
    _QUICK_CHECK_CACHE[key] = (*sig, "ok")
    stamp_path = resolved.parent / _QUICK_CHECK_STAMP_FILE
    try:
        doc: dict[str, object] = {}
        if stamp_path.is_file() and not stamp_path.is_symlink():
            try:
                loaded = json.loads(stamp_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    doc = loaded
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                doc = {}
        import threading as _threading

        doc[resolved.name] = {"sig": list(sig), "result": "ok"}
        tmp = stamp_path.with_name(f"{_QUICK_CHECK_STAMP_FILE}.{os.getpid()}.{_threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(doc, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(stamp_path)
    except OSError:
        pass

def sqlite_quick_check(database: Path, *, bound: int = 1, max_seconds: float = 1.5) -> str:
    """Time-bounded, Ctrl+C-interruptible, stamp-cached ``PRAGMA quick_check`` (#7118)."""
    if not database.is_file():
        return "missing"
    resolved = database.resolve()
    wal = resolved.with_name(resolved.name + "-wal")
    sig = _sqlite_stat_signature(resolved, wal)
    if sig is None:
        return "missing"
    if sig[0] == 0:
        return "file is not a database"
    if sig[0] >= 16:
        try:
            with resolved.open("rb") as fh:
                header = fh.read(100)
            if not header.startswith(_SQLITE_HEADER_MAGIC) or len(header) < 100:
                return "file is not a database"
        except OSError as error:
            return str(error)
    else:
        return "file is not a database"
    cached = _read_quick_check_stamp(resolved, sig)
    if cached is not None:
        return cached
    limit = max(1, int(bound))
    query = "mode=ro" if wal.is_file() else "mode=ro&immutable=1"
    budget = max(0.05, float(max_seconds))
    deadline = time.monotonic() + budget
    state = {"timed_out": False, "interrupted": None}

    def _on_step() -> int:
        if time.monotonic() > deadline:
            state["timed_out"] = True
            return 1
        return 0

    connection = None
    row = None
    try:
        connection = sqlite3.connect(f"{resolved.as_uri()}?{query}", uri=True)
        connection.execute("PRAGMA query_only=ON")
        connection.set_progress_handler(_on_step, 5000)
        try:
            row = connection.execute(f"PRAGMA quick_check({limit})").fetchone()
        except KeyboardInterrupt:
            raise
        except sqlite3.OperationalError as error:
            if not state["timed_out"] or "interrupted" not in str(error).casefold():
                return str(error)
            connection.set_progress_handler(None, 0)
            schema_row = connection.execute("SELECT count(*) FROM sqlite_schema").fetchone()
            page_row = connection.execute("PRAGMA page_count").fetchone()
            free_row = connection.execute("PRAGMA freelist_count").fetchone()
            page_count = int(page_row[0]) if page_row else 0
            free_count = int(free_row[0]) if free_row else 0
            if schema_row is None or page_count < 1 or free_count < 0 or free_count > page_count:
                return "quick_check structural fallback failed"
            row = ("ok",)
    except KeyboardInterrupt:
        raise
    except sqlite3.Error as error:
        return str(error)
    finally:
        if connection is not None:
            try:
                connection.set_progress_handler(None, 0)
            except sqlite3.Error:
                pass
            connection.close()
    if not row:
        return "quick_check returned nothing"
    verdict = str(row[0])
    if verdict == "ok":
        post_sig = _sqlite_stat_signature(resolved, wal)
        if post_sig == sig:
            _write_quick_check_stamp(resolved, sig)
    return verdict


def quarantine_corrupt_palace(palace: Path) -> Path:
    """Move a torn sqlite_exact image out of the live palace (#7118)."""
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    destination = palace / ".chaos-engine-quarantine" / f"corrupt-{stamp}"
    if destination.exists():
        destination = destination.with_name(f"{destination.name}-{secrets.token_hex(2)}")
    destination.mkdir(parents=True)
    for suffix in ("", "-wal", "-shm"):
        source = palace / f"sqlite_exact.sqlite3{suffix}"
        if source.is_file() and not source.is_symlink():
            source.rename(destination / source.name)
    return destination


def corrupt_palace_gate(palace: Path) -> dict[str, str] | None:
    """Quarantine a palace whose bounded quick_check is not ok.

    A locked database is left alone: a live mine is not corruption. Returns
    None when the palace is missing or consistent.
    """
    database = palace / "sqlite_exact.sqlite3"
    if not database.is_file():
        return None
    detail = sqlite_quick_check(database)
    if detail == "ok" or "locked" in detail.casefold():
        return None
    try:
        quarantined = quarantine_corrupt_palace(palace)
        quarantine = str(quarantined)
    except OSError:
        quarantine = ""
    return {
        "detail": CORRUPT_PALACE_DETAIL,
        "quickCheck": detail,
        "quarantine": quarantine,
        "fixNext": f"{python_cli()} {_tool_cli_st(palace.parent)} stores refresh",
    }


def _user_paths_st():
    try:
        up_path = Path(__file__).resolve().with_name("user_paths.py")
        if not up_path.is_file():
            up_path = Path(__file__).resolve().parents[1] / "user_paths.py"
        if up_path.is_file():
            import importlib.util as _ilu

            mod = _ce_load_module("_ce_user_paths_st", up_path)
            return mod
    except Exception:
        pass
    return None


def _tool_cli_st(project: Path | None = None) -> str:
    mod = _user_paths_st()
    if mod is not None and hasattr(mod, "tool_cli_for_root"):
        return mod.tool_cli_for_root(project=project)
    return ".chaos-engine/tool.py"


def _install_cli_st(project: Path | None = None) -> str:
    mod = _user_paths_st()
    if mod is not None and hasattr(mod, "install_cli_for_root"):
        return mod.install_cli_for_root(project=project)
    return ".chaos-engine/install.py"


def _backup_sqlite(source: Path, destination: Path) -> str:
    """Crash-consistent copy via the SQLite backup API. A bare file copy is never a snapshot."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        destination.unlink()
    src = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
    dst = sqlite3.connect(destination)
    try:
        src.backup(dst)
        dst.commit()
    finally:
        dst.close()
        src.close()
    status = sqlite_quick_check(destination)
    if status != "ok":
        destination.unlink(missing_ok=True)
        raise RuntimeError(f"store snapshot failed quick_check: {status}")
    return status


def snapshot_palace_database(cwd: Path, destination: Path) -> str:
    """Snapshot the shared palace, or refuse while a refresh/mine holds the lease.

    #7118 writer: the torn file beside
    ``.git/chaos-engine/mempalace/sqlite_exact.sqlite3`` was not produced by
    ``ensure_store_snapshot`` (that path is a detached git worktree) or by
    ``stores refresh`` (mempalace mine writes the live database; it does not
    copy it). The page and index damage matches a file copy of the main
    database without its WAL while a mine held this lease. That copy is a box
    snapshot outside the harness: it must stay idle of the lease. This
    function is the harness snapshot. It uses the SQLite backup API, then
    ``quick_check``.
    """
    palace = resolve_palace(cwd)
    source = palace / "sqlite_exact.sqlite3"
    if not source.is_file():
        raise RuntimeError("palace database is missing")

    def copy() -> str:
        return _backup_sqlite(source, destination)

    common = resolve_common_dir(cwd)
    if common is None:
        return copy()
    try:
        with refresh_lock(common):
            return copy()
    except RefreshBusy as error:
        raise SnapshotRefused("store snapshot refused: refresh lease is held") from error


def restore_palace_database(cwd: Path, snapshot: Path) -> str:
    """Restore a snapshot with the backup API, or refuse while the lease is held.

    A snapshot that fails ``quick_check`` is not restored. A published image
    that then fails ``quick_check`` is quarantined and reported as corrupt.
    """
    incoming = sqlite_quick_check(snapshot)
    if incoming != "ok":
        raise RuntimeError(f"{CORRUPT_PALACE_DETAIL}: snapshot {incoming}")

    def publish() -> str:
        palace = resolve_palace(cwd)
        palace.mkdir(parents=True, exist_ok=True)
        staging = palace / ".sqlite_exact.restore.part"
        target = palace / "sqlite_exact.sqlite3"
        try:
            _backup_sqlite(snapshot, staging)
            for suffix in ("-wal", "-shm"):
                sidecar = palace / f"sqlite_exact.sqlite3{suffix}"
                if sidecar.is_file() and not sidecar.is_symlink():
                    sidecar.unlink()
            staging.replace(target)
        except BaseException:
            if staging.exists():
                staging.unlink(missing_ok=True)
            raise
        status = sqlite_quick_check(target)
        if status != "ok":
            quarantine_corrupt_palace(palace)
            raise RuntimeError(f"{CORRUPT_PALACE_DETAIL}: restored {status}")
        return status

    common = resolve_common_dir(cwd)
    if common is None:
        return publish()
    try:
        with refresh_lock(common):
            return publish()
    except RefreshBusy as error:
        raise SnapshotRefused("store restore refused: refresh lease is held") from error


STORE_COMMAND_WALL_SECONDS = 900
DEFAULT_STORE_MAX_WALL_SECONDS = 7200
DEFAULT_IF_STALE_MAX_WALL_SECONDS = 300


def store_if_stale_wall_seconds() -> float | None:
    """Bounded wall-clock ceiling for ``stores refresh --if-stale`` (default 300s; 0/none = unbounded)."""
    return _parse_wall_budget_env(
        "CHAOS_ENGINE_STORE_IF_STALE_WALL_SECONDS",
        float(DEFAULT_IF_STALE_MAX_WALL_SECONDS),
    )


def _parse_wall_budget_env(name: str, default: float | None) -> float | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    if raw.casefold() in {"0", "none", "off", "false", "unbounded"}:
        return None
    try:
        value = float(raw)
    except ValueError:
        return default
    if value <= 0 or value != value:
        return None
    return value


def store_wall_seconds() -> float | None:
    """Idle-progress wall budget in seconds (0/none = unbounded while progress advances)."""
    return _parse_wall_budget_env("CHAOS_ENGINE_STORE_WALL_SECONDS", float(STORE_COMMAND_WALL_SECONDS))


def store_max_wall_seconds() -> float | None:
    """Hard safety wall-clock ceiling in seconds (default 7200; 0/none = unbounded)."""
    return _parse_wall_budget_env("CHAOS_ENGINE_STORE_MAX_WALL_SECONDS", float(DEFAULT_STORE_MAX_WALL_SECONDS))


from contextvars import ContextVar

_ACTIVE_WALL_CAP: ContextVar[tuple[float | None, bool, float | None] | None] = ContextVar("_ACTIVE_WALL_CAP", default=None)


def _run(
    runner: Runner,
    command: list[str],
    cwd: Path,
    *,
    progress_paths: list[Path] | tuple[Path, ...] | None = None,
) -> None:
    if runner is subprocess.run:
        active = _ACTIVE_WALL_CAP.get()
        if active is None:
            effective_max_wall = store_max_wall_seconds()
            extend_wall = True
            effective_wall = store_wall_seconds()
        else:
            cap_val, extend_wall, deadline = active
            if cap_val is None:
                effective_max_wall = None
                effective_wall = store_wall_seconds()
            else:
                remaining = max(0.01, deadline - time.monotonic()) if deadline is not None else cap_val
                effective_max_wall = remaining
                effective_wall = min(store_wall_seconds() or remaining, remaining)
        completed = run_until_stalled(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
            stdin=subprocess.DEVNULL,
            wall_clock_seconds=effective_wall,
            max_wall_clock_seconds=effective_max_wall,
            extend_wall_on_progress=extend_wall,
            progress_paths=progress_paths,
        )
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "command failed").strip()
            raise RuntimeError(detail or "command failed")
        return
    result = runner(command, cwd)
    if isinstance(result, int) and result != 0:
        raise RuntimeError(f"command failed with exit {result}")


def palace_drawer_count(palace: Path) -> int | None:
    """Documents in a sqlite_exact palace; None when absent or unreadable (#6377)."""
    database = palace / "sqlite_exact.sqlite3"
    if not database.is_file():
        return None
    try:
        connection = sqlite3.connect(sqlite_ro_uri(database), uri=True)
        try:
            row = connection.execute("select count(*) from documents").fetchone()
        finally:
            connection.close()
    except sqlite3.Error:
        return None
    return int(row[0]) if row else 0


def palace_marker_path(palace: Path) -> Path:
    """Source revision lives beside the palace so the palace directory stays healthy."""
    return palace.parent / PALACE_SOURCE_SIDECAR


def palace_documentation_path(palace: Path) -> Path:
    return palace.parent / PALACE_DOCS_SIDECAR


def _read_indexed_revision(path: Path) -> str | None:
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    revision = payload.get("indexed_revision")
    if not isinstance(revision, str) or len(revision) != 40:
        return None
    if any(character not in "0123456789abcdef" for character in revision):
        return None
    return revision


def palace_indexed_revision(palace: Path) -> str | None:
    """Revision recorded after a palace mine, or None when the stamp is absent.

    A legacy stamp inside the palace is copied beside it and then removed.
    """
    sidecar = palace_marker_path(palace)
    legacy = palace / GENERIC_MARKER
    revision = _read_indexed_revision(sidecar)
    if revision:
        legacy.unlink(missing_ok=True)
        return revision
    revision = _read_indexed_revision(legacy)
    if revision is None:
        return None
    try:
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        if not sidecar.is_file():
            sidecar.write_bytes(legacy.read_bytes())
        legacy.unlink(missing_ok=True)
    except OSError:
        return revision
    return revision


def write_palace_marker(palace: Path, revision: str) -> Path:
    """Bind the shared palace to the revision that was mined. Sidecar, not inside."""
    palace.mkdir(parents=True, exist_ok=True)
    marker = palace_marker_path(palace)
    marker.parent.mkdir(parents=True, exist_ok=True)
    temporary = marker.with_suffix(marker.suffix + ".tmp")
    temporary.write_text(
        json.dumps(
            {"schema_version": 1, "indexed_revision": revision},
            separators=(",", ":"),
        )
        + "\n",
        encoding="utf-8",
    )
    temporary.replace(marker)
    (palace / GENERIC_MARKER).unlink(missing_ok=True)
    return marker


def memory_marker_path(common_or_state: Path) -> Path:
    return common_or_state / "chaos-engine" / "memory-sync-revision.json"


def memory_indexed_revision(common_or_state: Path) -> str | None:
    return _read_indexed_revision(memory_marker_path(common_or_state))


def write_memory_marker(common_or_state: Path, revision: str) -> Path:
    """Bind the shared memory sync state to the revision that was synced (#488)."""
    marker = memory_marker_path(common_or_state)
    marker.parent.mkdir(parents=True, exist_ok=True)
    temporary = marker.with_suffix(marker.suffix + ".tmp")
    temporary.write_text(
        json.dumps(
            {"schema_version": 1, "indexed_revision": revision},
            separators=(",", ":"),
        )
        + "\n",
        encoding="utf-8",
    )
    temporary.replace(marker)
    return marker


def _component_current(cwd: Path, component: str) -> bool:
    if component == "graphify":
        fresh, message = graph_freshness(cwd)
        if fresh:
            return True
        # Matches the default tip. A feature-branch HEAD is not a reason to rebuild.
        return (
            "not current for this worktree" in message
            and not message.startswith("stale - indexed=")
        )
    if component == "mempalace":
        # #6377: an initialized but never-mined palace is not current.
        # A palace with rows is current only when those rows match this tip.
        palace = resolve_palace(cwd)
        if not palace_drawer_count(palace):
            return False
        recorded = palace_indexed_revision(palace)
        if recorded is None:
            return False
        try:
            return recorded == store_revision(cwd)
        except RuntimeError:
            return False
    if component == "memory":
        primary = resolve_primary_root(cwd)
        if not (primary / ".memory" / "config.json").is_file():
            return True
        common = resolve_common_dir(cwd)
        state_root = common if common is not None else (primary / ".chaos-engine-state")
        recorded = memory_indexed_revision(state_root)
        if recorded is None:
            return False
        try:
            return recorded == store_revision(cwd)
        except RuntimeError:
            return False
    raise RuntimeError(f"unsupported store component: {component}")


_DOC_SUFFIXES = {".md", ".mdx"}
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
_SKIP_DOC_PARTS = frozenset({".git", "node_modules", "target"})
_SECTION_TEXT_LIMIT = 600
_GRAPHIFY_IGNORE = ".graphifyignore"


def _ignore_regex(pattern: str) -> re.Pattern[str]:
    """Translate one gitignore glob: ``**`` spans directories, ``*`` and ``?`` do not."""
    out: list[str] = []
    index = 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            out.append("(?:.*/)?")
            index += 3
        elif pattern.startswith("**", index):
            out.append(".*")
            index += 2
        elif pattern[index] == "*":
            out.append("[^/]*")
            index += 1
        elif pattern[index] == "?":
            out.append("[^/]")
            index += 1
        else:
            out.append(re.escape(pattern[index]))
            index += 1
    return re.compile("".join(out) + r"\Z")


def graphify_ignore_rules(root: Path) -> list[tuple[bool, bool, bool, re.Pattern[str]]]:
    """Rules from ``root/.graphifyignore`` that the documentation pass honours.

    Each rule is ``(negated, directory_only, anchored, regex)``. A bare document-suffix
    rule (``*.md``) keeps pages out of Graphify's code extract, which this pass replaces,
    so it does not drop pages here; every path and directory rule does.
    """
    path = root / _GRAPHIFY_IGNORE
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    rules: list[tuple[bool, bool, bool, re.Pattern[str]]] = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        line = line[1:] if negated else line
        directory_only = line.endswith("/")
        line = line.rstrip("/")
        bare = line[3:] if line.startswith("**/") else line
        if not directory_only and "/" not in bare and bare in {"*" + suffix for suffix in _DOC_SUFFIXES}:
            continue
        anchored = "/" in line
        if not line:
            continue
        rules.append((negated, directory_only, anchored, _ignore_regex(line.lstrip("/"))))
    return rules


def graphify_ignored(relative: str, rules: list[tuple[bool, bool, bool, re.Pattern[str]]]) -> bool:
    """True when a repo-relative file path, or a directory above it, matches the rules (last wins)."""
    parts = relative.split("/")
    candidates = [("/".join(parts[:end]), end < len(parts)) for end in range(1, len(parts) + 1)]
    ignored = False
    for negated, directory_only, anchored, regex in rules:
        for candidate, is_directory in candidates:
            if directory_only and not is_directory:
                continue
            target = candidate if anchored else candidate.rsplit("/", 1)[-1]
            if regex.match(target):
                ignored = not negated
                break
    return ignored


def _documentation_files(root: Path) -> list[Path]:
    files: list[Path] = []
    if not root.is_dir():
        return files
    rules = graphify_ignore_rules(root)
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in _DOC_SUFFIXES:
            continue
        relative = path.relative_to(root)
        if any(part in _SKIP_DOC_PARTS for part in relative.parts):
            continue
        if rules and graphify_ignored(relative.as_posix(), rules):
            continue
        files.append(path)
    return sorted(files)


def _anchor(heading: str, seen: dict[str, int]) -> str:
    """GitHub-style heading anchor, suffixed ``-N`` when repeated on the page."""
    slug = re.sub(r"[^\w\- ]", "", heading.casefold()).strip().replace(" ", "-") or "section"
    count = seen.get(slug, 0)
    seen[slug] = count + 1
    return slug if count == 0 else f"{slug}-{count}"


def _section_text(lines: list[str]) -> str:
    return " ".join(" ".join(lines).split())[:_SECTION_TEXT_LIMIT]


def index_documentation(root: Path) -> dict:
    """File Markdown and MDX pages: headings, links, and one bounded text chunk per section.

    This is the zero-LLM documentation pass. External mine and code-only
    extract commands still run; refresh merges this result afterward. Pages
    that ``.graphifyignore`` excludes are skipped, and headings inside fenced
    code blocks are text, not sections.
    """
    pages: list[dict] = []
    for path in _documentation_files(root):
        headings: list[str] = []
        links: list[str] = []
        sections: list[dict] = []
        preamble: list[str] = []
        body = preamble
        trail: list[tuple[int, str]] = []
        seen: dict[str, int] = {}
        fenced = False
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if _FENCE_RE.match(line):
                fenced = not fenced
            heading = None if fenced else _HEADING_RE.match(line)
            if heading:
                level = len(heading.group(1))
                title = heading.group(2).strip()
                headings.append(title)
                trail = [item for item in trail if item[0] < level] + [(level, title)]
                body = []
                sections.append({
                    "heading": title,
                    "level": level,
                    "trail": [item[1] for item in trail],
                    "anchor": _anchor(title, seen),
                    "lines": body,
                })
                continue
            body.append(line)
            links.extend(match.group(1) for match in _LINK_RE.finditer(line))
        for section in sections:
            section["text"] = _section_text(section.pop("lines"))
        pages.append({
            "path": path.relative_to(root).as_posix(),
            "headings": headings,
            "links": links,
            "text": _section_text(preamble),
            "sections": sections,
        })
    return {"pages": pages}


def _documentation_labels(page: dict) -> tuple[str, str, list[tuple[str, str, str]]]:
    """Page label, page text, and (anchor, label, text) per section, as the graph files them."""
    label = str(page.get("path") or "")
    headings = page.get("headings") or []
    if headings:
        label = str(headings[0])
    sections = [section for section in page.get("sections") or [] if isinstance(section, dict)]
    page_text = str(page.get("text") or "")
    if sections and sections[0].get("level") == 1:
        title_section, sections = sections[0], sections[1:]
        page_text = " ".join(part for part in (page_text, str(title_section.get("text") or "")) if part)
    filed: list[tuple[str, str, str]] = []
    for section in sections:
        trail = [str(item) for item in section.get("trail") or [] if str(item) != label]
        section_label = " › ".join([label, *trail]) if trail else label
        filed.append((str(section.get("anchor") or "section"), section_label, str(section.get("text") or "")))
    return label, page_text, filed


def documentation_texts(graph_out: Path) -> dict[tuple[str, str], str]:
    """(path, label) -> stored text for every filed page and section node. Missing filing -> {}."""
    try:
        indexed = json.loads((graph_out / "documentation-pages.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return {}
    pages = indexed.get("pages") if isinstance(indexed, dict) else None
    texts: dict[tuple[str, str], str] = {}
    for page in pages if isinstance(pages, list) else []:
        if not isinstance(page, dict) or not page.get("path"):
            continue
        path = str(page["path"])
        label, page_text, sections = _documentation_labels(page)
        texts.setdefault((path, label), page_text[:_SECTION_TEXT_LIMIT])
        for _anchor, section_label, text in sections:
            joined = texts.get((path, section_label))
            texts[(path, section_label)] = f"{joined} {text}".strip() if joined else text
    return texts


def _documentation_link_destination(page_path: str, link: str) -> tuple[str, str] | None:
    import posixpath
    from urllib.parse import unquote, urlsplit

    try:
        destination = urlsplit(link)
    except ValueError:
        return None
    if destination.scheme or destination.netloc or link.startswith("//"):
        return None
    path = unquote(destination.path)
    if path.startswith("/"):
        path = posixpath.normpath(path.lstrip("/"))
    elif path:
        path = posixpath.normpath(posixpath.join(posixpath.dirname(page_path), path))
    else:
        path = page_path
    # A decoded '#' in the path is a filename character, separate from the anchor.
    return path, unquote(destination.fragment)


def _documentation_edge(source: str, target: str, kind: str) -> dict:
    return {
        "source": source,
        "target": target,
        "kind": kind,
        "relation": kind,
        "confidence": "EXTRACTED",
        "source_file": source.removeprefix("docs:"),
    }


def _is_documentation_id(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and value.startswith("docs:")
