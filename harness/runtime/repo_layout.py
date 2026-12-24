"""Dual-layout path helpers for flat and harness/ checkouts."""
from __future__ import annotations
from pathlib import Path
def harness_root(repo: Path) -> Path:
    """Return repo/harness when identity.md lives there, else repo."""
    repo = Path(repo)
    candidate = repo / "harness"
    if (candidate / "identity.md").is_file():
        return candidate
    return repo
def installer_root(repo: Path) -> Path:
    """Return repo/installer when install.py lives there, else repo."""
    repo = Path(repo)
    candidate = repo / "installer"
    if (candidate / "install.py").is_file():
        return candidate
    return repo
def installer_entry(repo: Path, name: str) -> Path:
    """Prefer installer/<name> when present, else repo/<name>."""
    repo = Path(repo)
    preferred = repo / "installer" / name
    if preferred.is_file():
        return preferred
    return repo / name
def manifest_path(repo: Path, name: str) -> Path:
    """Resolve a manifest under harness/manifests, then manifests/, then repo root."""
    repo = Path(repo)
    filename = Path(name).name
    preferred = repo / "harness" / "manifests" / filename
    nested = repo / "manifests" / filename
    legacy = repo / filename
    for candidate in (preferred, nested, legacy):
        if candidate.is_file():
            return candidate
    if preferred.parent.is_dir():
        return preferred
    if nested.parent.is_dir():
        return nested
    return legacy
def find_manifest(start: Path, name: str) -> Path:
    """Walk parents from ``start`` until manifest_path finds a file."""
    start = Path(start).resolve()
    here = start if start.is_dir() else start.parent
    for parent in (here, *here.parents):
        path = manifest_path(parent, name)
        if path.is_file():
            return path
    return manifest_path(here, name)
def evals_experiments_root(repo: Path) -> Path:
    """Return evals/experiments when present, else experiments."""
    repo = Path(repo)
    preferred = repo / "evals" / "experiments"
    if preferred.is_dir():
        return preferred
    return repo / "experiments"
def harness_suite_manifest(start: Path) -> Path:
    """Locate evals/harness-suite/manifest.json from a file or repo root."""
    start = Path(start).resolve()
    here = start if start.is_dir() else start.parent
    for parent in (here, *here.parents):
        candidate = parent / "evals" / "harness-suite" / "manifest.json"
        if candidate.is_file():
            return candidate
    return here / "evals" / "harness-suite" / "manifest.json"
def install_doc(repo: Path) -> Path:
    """Return docs/install.md when present, else root install markdown."""
    repo = Path(repo)
    preferred = repo / "docs" / "install.md"
    if preferred.is_file():
        return preferred
    legacy = repo / "INSTALL.md"
    if legacy.is_file():
        return legacy
    return preferred
def brand_root(repo: Path) -> Path:
    """Return the first brand directory that exists.
    Preference: the design-skills pack that ships with an install, then the
    repo source tree under docs/brand, then a legacy checkout that still has
    the old assets directory. A missing pack raises.
    """
    repo = Path(repo)
    candidates = (
        repo / "addons" / "design-skills" / "brand",
        repo / "docs" / "brand",
        repo / "assets" / "brand",
    )
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError(
        f"brand pack missing under {repo}: expected addons/design-skills/brand or docs/brand"
    )
def skills_root(repo: Path) -> Path:
    """Prefer harness_root/skills, else repo/skills."""
    repo = Path(repo)
    preferred = harness_root(repo) / "skills"
    if preferred.is_dir():
        return preferred
    return repo / "skills"
def references_root(repo: Path) -> Path:
    """Prefer harness_root/references, else repo/references."""
    repo = Path(repo)
    preferred = harness_root(repo) / "references"
    if preferred.is_dir():
        return preferred
    return repo / "references"
THIN_REFERENCE_ROUTERS = {
    "execution-workflows.md": "workflows",
}
def reference_corpus(repo: Path, name: str) -> str:
    """Prose for a reference. Split routers concatenate their topic files.
    A known thin router is not the prose source once its topic directory
    exists. Callers that only need the link index read the router file.
    """
    root = references_root(repo)
    topic_name = THIN_REFERENCE_ROUTERS.get(name)
    if topic_name:
        topics = root / topic_name
        files = sorted(topics.glob("*.md")) if topics.is_dir() else []
        if files:
            return "\n\n".join(path.read_text(encoding="utf-8") for path in files)
    return (root / name).read_text(encoding="utf-8")
def execution_workflows_corpus(repo: Path) -> str:
    """Full execution-workflow prose after the topic split (#596).
    ``execution-workflows.md`` is only the router. Tests and doc greps that need
    section bodies read the ``workflows/*.md`` topics through this helper.
    """
    return reference_corpus(repo, "execution-workflows.md")
def _prefer_dir(repo: Path, name: str) -> Path:
    repo = Path(repo)
    preferred = repo / "harness" / name
    if preferred.is_dir():
        return preferred
    return repo / name
def runtime_root(repo: Path) -> Path:
    """Prefer harness/runtime when present, else repo/runtime."""
    return _prefer_dir(repo, "runtime")
def hooks_root(repo: Path) -> Path:
    """Prefer harness/hooks when present, else repo/hooks."""
    return _prefer_dir(repo, "hooks")
def rules_root(repo: Path) -> Path:
    """Prefer harness/rules when present, else repo/rules."""
    return _prefer_dir(repo, "rules")
def tool_entry(repo: Path) -> Path:
    """Prefer harness/tool.py when present, else repo/tool.py."""
    repo = Path(repo)
    preferred = repo / "harness" / "tool.py"
    if preferred.is_file():
        return preferred
    return repo / "tool.py"
def packs_root(repo: Path) -> Path:
    """Prefer harness/packs when present, else repo/packs."""
    return _prefer_dir(repo, "packs")
def vendor_root(repo: Path) -> Path:
    """Prefer harness/vendor when present, else repo/vendor."""
    return _prefer_dir(repo, "vendor")
def plugin_adapters_root(repo: Path) -> Path:
    """Prefer harness/plugin-adapters when present, else repo/plugin-adapters."""
    return _prefer_dir(repo, "plugin-adapters")
def agent_plugins_root(repo: Path) -> Path:
    """Prefer harness/agent-plugins when present, else repo/agent-plugins."""
    return _prefer_dir(repo, "agent-plugins")
def ensure_import_path(repo: Path) -> None:
    """Put harness/ then repo root on sys.path so ``import runtime`` works."""
    import sys
    repo = Path(repo)
    for candidate in (repo / "harness", repo):
        text = str(candidate)
        if candidate.is_dir() and text not in sys.path:
            sys.path.insert(0, text)
def extract_leading_project(argv: list[str] | None = None) -> tuple[Path | None, list[str]]:
    """Extract optional leading ``--project <dir>`` / ``--project=<dir>`` before subcommand (#862)."""
    args = list(argv or ())
    explicit: str | None = None
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--project":
            if index + 1 >= len(args) or not str(args[index + 1]).strip() or str(args[index + 1]).startswith("-"):
                raise ValueError("usage: tool.py [--project DIR] <tool|retrieve> [args...]")
            explicit = args[index + 1]
            index += 2
            continue
        if arg.startswith("--project="):
            raw = arg.split("=", 1)[1]
            if not raw.strip() or raw.startswith("-"):
                raise ValueError("usage: tool.py [--project DIR] <tool|retrieve> [args...]")
            explicit = raw
            index += 1
            continue
        break
    project = Path(explicit).expanduser().resolve() if explicit is not None else None
    return project, args[index:]
def run_with_leading_project(installed_root: Path, argv: list[str], help_flags, help_fn, dispatch_fn) -> int:
    """Resolve leading ``--project <dir>``, switch cwd/env cleanly, and dispatch (#862)."""
    import os
    import sys
    try:
        leading_project, rem = extract_leading_project(argv)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    if leading_project is not None:
        if not leading_project.is_dir():
            print(f"tool.py: --project directory not found: {leading_project}", file=sys.stderr)
            return 2
        if not rem:
            print("usage: tool.py [--project DIR] <tool|retrieve> [args...]", file=sys.stderr)
            return 2
    elif not rem:
        print("usage: tool.py <tool|retrieve> [args...]\ntry: tool.py --help", file=sys.stderr)
        return 2
    if rem[0] in help_flags:
        print(help_fn(), end="")
        return 0
    prev_cwd, prev_env = Path.cwd(), os.environ.get("CHAOS_ENGINE_PROJECT_DIR")
    try:
        if leading_project is not None:
            os.chdir(leading_project)
            os.environ["CHAOS_ENGINE_PROJECT_DIR"] = str(leading_project)
        return int(dispatch_fn(installed_root, rem[0], rem[1:]))
    except (OSError, RuntimeError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return int(getattr(error, "exit_code", 1))
    finally:
        if leading_project is not None:
            try:
                os.chdir(prev_cwd)
            except OSError:
                pass
            if prev_env is None:
                os.environ.pop("CHAOS_ENGINE_PROJECT_DIR", None)
            else:
                os.environ["CHAOS_ENGINE_PROJECT_DIR"] = prev_env
def _bad_project_arg() -> ValueError:
    err = ValueError("--project requires a directory path")
    err.exit_code = 2  # type: ignore[attr-defined]
    return err
def resolve_invocation_project(
    installed_root: Path, arguments: list[str] | None = None
) -> tuple[Path, list[str]]:
    """Resolve consumer project root across project and user-only installs, stripping --project."""
    explicit: str | None = None
    remaining: list[str] = []
    args = list(arguments or ())
    idx = 0
    while idx < len(args):
        arg = args[idx]
        if arg == "--":
            remaining.extend(args[idx:])
            break
        if arg == "--project":
            if idx + 1 >= len(args) or not args[idx + 1].strip() or args[idx + 1].startswith("-"):
                raise _bad_project_arg()
            explicit = args[idx + 1]
            idx += 2
            continue
        if arg.startswith("--project="):
            raw = arg.split("=", 1)[1]
            if not raw.strip() or raw.startswith("-"):
                raise _bad_project_arg()
            explicit = raw
            idx += 1
            continue
        remaining.append(arg)
        idx += 1
    if explicit is not None:
        return Path(explicit).expanduser().resolve(), remaining
    import os
    env_project = os.environ.get("CHAOS_ENGINE_PROJECT_DIR", "").strip()
    if env_project:
        candidate = Path(env_project).expanduser().resolve()
        if candidate.is_dir():
            return candidate, remaining
    resolved = Path(installed_root).resolve()
    if resolved.name in {".chaos-engine", "harness"}:
        return resolved.parent, remaining
    cwd = Path.cwd().resolve()
    for candidate in (cwd, *cwd.parents):
        if (candidate / ".chaos-engine").is_dir() or (candidate / ".git").exists():
            return candidate, remaining
    return cwd, remaining
def resolve_overlay_root(installed_root: Path, project: Path) -> Path:
    """Return *installed_root* if it contains manifest.json, else *project*/.chaos-engine."""
    installed_root = Path(installed_root)
    if (installed_root / "manifest.json").is_file():
        return installed_root
    overlay = Path(project) / ".chaos-engine"
    if (overlay / "manifest.json").is_file():
        return overlay
    return installed_root
_DUAL_SOURCE_DIRS = (
    "harness", "installer", "addons", "scripts", "evals", "profiles", "packs",
    "schemas", "hooks", "rules", "runtime", "skills", "references", "companions",
    "vendor", "plugin-adapters", "agent-plugins",
)
_DUAL_ROOT_FILES = (
    "VERSION", "LICENSE", "THIRD_PARTY_NOTICES.md", "install.py",
    "bootstrap.py", "install.sh", "install.ps1", "tool.py", "distributions.json",
)
_SKIP_SNAPSHOT_NAMES = frozenset({"__pycache__", ".git", ".chaos-engine", ".chaos-engine-state"})
def _snapshot_ignore(source_root: Path, *, skip_top_tests: bool = False):
    source_resolved = source_root.resolve()
    def _ignore(directory: str, names: list[str]) -> set[str]:
        dir_path = Path(directory)
        at_root = skip_top_tests and dir_path.resolve() == source_resolved
        ignored: set[str] = set()
        for name in names:
            if (
                name in _SKIP_SNAPSHOT_NAMES
                or name.endswith(".pyc")
                or (at_root and name == "tests")
                or (dir_path / name).is_symlink()
            ):
                ignored.add(name)
        return ignored
    return _ignore
def stage_local_reinstall_snapshot(project: Path) -> Path | None:
    """Copy a local harness source tree (legacy or dual-layout) outside *project*."""
    import shutil
    import tempfile
    project = Path(project)
    source = project / "chaos-engine"
    if not source.is_symlink() and (source / "install.py").is_file():
        snapshot = Path(tempfile.mkdtemp(prefix="chaos-engine-maintain-")) / "chaos-engine"
        shutil.copytree(source, snapshot, ignore=_snapshot_ignore(source, skip_top_tests=True))
    elif (
        (project / "harness" / "identity.md").is_file()
        and (project / "installer" / "install.py").is_file()
        and (project / "install.py").is_file()
    ):
        snapshot = Path(tempfile.mkdtemp(prefix="chaos-engine-maintain-")) / "chaos-engine"
        snapshot.mkdir(parents=True, exist_ok=True)
        for name in _DUAL_ROOT_FILES:
            candidate = project / name
            if candidate.is_file() and not candidate.is_symlink():
                shutil.copy2(candidate, snapshot / name)
        for dirname in _DUAL_SOURCE_DIRS:
            sub = project / dirname
            if sub.is_dir() and not sub.is_symlink():
                shutil.copytree(sub, snapshot / dirname, ignore=_snapshot_ignore(sub))
    else:
        return None
    for kind in ("ce-pack", "ce-addons"):
        for path in sorted(project.glob(f"*/{kind}")):
            if path.is_symlink() or not path.is_dir():
                continue
            destination = snapshot.parent / path.parent.name / kind
            if destination.exists() or path.resolve() == destination.resolve():
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(path, destination, ignore=_snapshot_ignore(path))
    return snapshot
