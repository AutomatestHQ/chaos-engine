#!/usr/bin/env python3
"""Harness pre-push helpers that live in this repo.

``ce_version_bump_failures`` is the VERSION gate. The push hook calls
``overlay_pre_push_failures(project)`` with no changed-path list. An empty
list does not invent a version-bump diff. The same call still runs the offline
``run:`` steps that precede ``Harness eval suite``. An explicit file count and
cap still report ``file cap N > M``. There is no absolute tracked-file ceiling.
``installer/bootstrap.py`` fails only when its bytes differ from a fresh
``build_bootstrap.py`` run. The root ``bootstrap.py`` forwarder is not that bundle.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

VERSION_FILE = "VERSION"
_CE_UI_PATHS = frozenset({"bootstrap.py", "installer/bootstrap.py", "runtime/ce_ui.py"})
_RETRIEVE_PATHS = frozenset({"bootstrap.py", "installer/bootstrap.py", "runtime/retrieve.py"})
_GENERATED_BUNDLE = frozenset({"installer/bootstrap.py"})
_GENERATED_BUNDLE_DENIAL = (
    "generated bundle denied: edit installer/bootstrap_parts and run "
    "python3 scripts/ci/build_bootstrap.py"
)

def _is_harness_path(item: str) -> bool:
    """A path under ``tests/`` or ``docs/`` is not a harness path."""
    return item not in {"tests", "docs"} and not item.startswith(("tests/", "docs/"))

def ce_version_bump_failures(root: Path, paths: list[str]) -> list[str]:
    """Require VERSION when harness paths change.

    A path list that already contains ``VERSION`` passes. ``.chaos-engine-state/no-version-bump``
    waives the check for a local run. An empty list is not a diff. Paths under
    ``tests/`` or ``docs/`` are not harness paths.
    """
    normalized = [item.replace("\\", "/").removeprefix("./") for item in paths if item]
    if not normalized or VERSION_FILE in normalized:
        return []
    if (root / ".chaos-engine-state" / "no-version-bump").is_file():
        return []
    if not any(_is_harness_path(item) for item in normalized):
        return []
    return [
        "ce-version-bump: harness paths changed without VERSION; "
        "bump VERSION or add <!-- chaos-engine:no-version-bump --> / label ce-no-version-bump"
    ]

_EMBED_WATCH = frozenset({"VERSION", "bootstrap.py", "installer/bootstrap.py"})

def ce_version_embed_failures(root: Path, paths: list[str]) -> list[str]:
    """Fail when a VERSION or bootstrap edit leaves ``_EMBEDDED_VERSION`` behind."""
    normalized = [item.replace("\\", "/").removeprefix("./") for item in paths if item]
    if not any(item in _EMBED_WATCH for item in normalized):
        return []
    if not (root / "VERSION").is_file():
        return []
    script = root / "scripts" / "ci" / "ce_version.py"
    if not script.is_file():
        return []
    try:
        module = _load(root, "scripts/ci/ce_version.py", "ce_version_embed_gate")
        module.check_tree(root)
    except ValueError as exc:
        if "_EMBEDDED_VERSION" in str(exc):
            return [f"ce-version-embed: {exc}"]
    except (ImportError, OSError):
        return []
    return []

def _load_sync_ce_ui(root: Path):
    path = root / "scripts" / "ci" / "sync_ce_ui.py"
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("ce_sync_ce_ui_fast", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def ce_ui_sync_failures(root: Path) -> list[str]:
    """Fail when ``bootstrap.py`` no longer matches ``runtime/ce_ui.py``."""
    module = _load_sync_ce_ui(root)
    from runtime.repo_layout import ensure_import_path, installer_entry, runtime_root

    ensure_import_path(root)
    source = runtime_root(root) / "ce_ui.py"
    target = installer_entry(root, "bootstrap.py")
    if module is None or not source.is_file() or not target.is_file():
        return []
    try:
        drifted = not module.matches(target, source)
    except SystemExit as error:
        return [f"ce_ui inline drift: {error}"]
    if not drifted:
        return []
    return ["ce_ui inline drift: run python3 scripts/ci/sync_ce_ui.py"]

def retrieve_router_sync_failures(root: Path) -> list[str]:
    """Fail when bootstrap inlines a retrieve-router block that drifted.

    No generated block means there is nothing to compare. The check only
    reads the two files.
    """
    from runtime.repo_layout import ensure_import_path, installer_entry, runtime_root

    ensure_import_path(root)
    bootstrap = installer_entry(root, "bootstrap.py")
    retrieve = runtime_root(root) / "retrieve.py"
    if not bootstrap.is_file() or not retrieve.is_file():
        return []
    text = bootstrap.read_text(encoding="utf-8")
    start = "# >>> generated: retrieve_router\n"
    end = "# <<< generated: retrieve_router\n"
    if start not in text or end not in text:
        return []
    begin = text.index(start) + len(start)
    finish = text.index(end)
    if finish < begin:
        return ["retrieve router inline drift: markers out of order"]
    inline = text[begin:finish]
    body = retrieve.read_text(encoding="utf-8")
    if inline.strip() and inline not in body and body not in inline:
        return ["retrieve router inline drift: re-sync runtime/retrieve.py into bootstrap.py"]
    return []

def _normalized_paths(paths: list[str] | None) -> list[str]:
    return [item.replace("\\", "/").removeprefix("./") for item in (paths or []) if item]

_MODULE_CACHE: dict[Path, object] = {}
_OFFLINE_CACHE: dict[str, list[str]] = {}
_VERSION_RE = re.compile(r"^(2\.0\.0|[1-9][0-9]*\.[0-9]{8}\.[0-9]+|0\.[1-4]\.[0-9]{8}\.[0-9]+)$")
_MD_LINK = re.compile(r"\]\(([^)\s#]+)(#[^)]*)?\)")
_LAYOUT_FILES = (
    "VERSION",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "install.sh",
    "install.ps1",
    "bootstrap.py",
    "install.py",
)

def _load_file(path: Path, name: str):
    resolved = path.resolve()
    cached = _MODULE_CACHE.get(resolved)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(name, resolved)
    if spec is None or spec.loader is None:
        raise ImportError(str(resolved))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _MODULE_CACHE[resolved] = module
    return module

def _load(root: Path, relative: str, name: str):
    return _load_file(root / relative, name)

# Harness source and an installed overlay both keep the helper under runtime/.
# Flat chaos-engine/ and .chaos-engine/ copies stay as a fallback, not the only lookup.
_CLIENT_NAME_SCRUB_RELATIVE = (
    "harness/runtime/client_name_scrub.py",
    ".chaos-engine/runtime/client_name_scrub.py",
    "chaos-engine/runtime/client_name_scrub.py",
    "runtime/client_name_scrub.py",
    ".chaos-engine/client_name_scrub.py",
    "chaos-engine/client_name_scrub.py",
)

def _git_text(root: Path, *args: str) -> str | None:
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    if completed.returncode != 0:
        return None
    token = (completed.stdout or "").strip()
    return token or None

def _as_absolute(root: Path, text: str) -> Path:
    path = Path(text)
    if path.is_absolute():
        return path
    return (root / path).resolve()

def _client_name_scrub_bases(root: Path) -> list[Path]:
    """This checkout, plus the primary worktree when ``root`` is a linked worktree."""
    bases = [root]
    toplevel = _git_text(root, "rev-parse", "--show-toplevel")
    common = _git_text(root, "rev-parse", "--git-common-dir")
    if toplevel is None or common is None:
        return bases
    if _as_absolute(root, toplevel).resolve() != root.resolve():
        return bases
    main = _as_absolute(root, common).parent.resolve()
    if main != root.resolve() and main.is_dir():
        bases.append(main)
    return bases

def _client_name_scrub_path(root: Path) -> Path | None:
    for base in _client_name_scrub_bases(root):
        for relative in _CLIENT_NAME_SCRUB_RELATIVE:
            path = base / relative
            if path.is_file():
                return path
    return None

def client_name_scrub_failures(
    root: Path, *, environ: dict[str, str] | None = None
) -> list[str]:
    """Skip when the helper or the denylist is absent.

    A fresh worktree whose helper is under ``runtime/`` must not fail closed
    with a moved-tree error. Sparse fixtures without the helper return [].
    """
    path = _client_name_scrub_path(Path(root))
    if path is None:
        return []
    module = _load_file(path, "ce_client_name_scrub_" + str(path.stat().st_ino))
    return list(module.client_name_scrub_failures(Path(root), environ=environ))

def _head_tree(root: Path) -> str | None:
    completed = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD^{tree}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        return None
    token = completed.stdout.strip()
    return token or None

def _file_cap_failures(
    _root: Path,
    count: int | None = None,
    cap: int | None = None,
) -> list[str]:
    """Return ``file cap {count} > {cap}`` when both numbers are passed and count is over cap.

    Omitted numbers are not a failure. Hygiene has no absolute tracked-file ceiling.
    """
    if count is None or cap is None:
        return []
    if count > cap:
        return [f"file cap {count} > {cap}"]
    return []

def _hygiene_failures(root: Path) -> list[str]:
    """Surface ``check_repo_hygiene.py`` findings as failure strings.

    Fixture roots that only carry a ce_ui sample have no hygiene script.
    """
    if not (root / "scripts" / "ci" / "check_repo_hygiene.py").is_file():
        return []
    module = _load(root, "scripts/ci/check_repo_hygiene.py", "ce_hygiene_offline")
    failures: list[str] = []
    measured = module.bundle_bytes(root)
    if measured > module.BUNDLE_CAP:
        failures.append(f"bundle_bytes: {measured} > {module.BUNDLE_CAP}")
    failures.extend(f"invariant: {problem}" for problem in module.invariant_problems(root))
    _prose, asserts = module.markdown_prose_counts(root)
    if asserts and _prose * 10 >= asserts:
        failures.append(f"markdown_prose_share: {_prose}/{asserts}")
    for name, check in (
        ("banned_tracked", module.banned_tracked),
        ("line_ceiling", module.line_ceiling),
        ("purity_failures", module.purity_failures),
        ("dead_modules", module.dead_modules),
        ("prose_pin_files", module.prose_pin_files),
        ("direct_session_env_reads", getattr(module, "direct_session_env_reads", lambda _r: [])),
        ("install_ps1_bom", getattr(module, "install_ps1_bom_failures", lambda _r: [])),
    ):
        failures.extend(f"{name}: {item}" for item in check(root))
    failures.extend(
        f"size_failures: {item}" for item in module.size_failures(root)
    )
    bootstrap = subprocess.run(
        [sys.executable, str(root / "scripts" / "ci" / "build_bootstrap.py"), "--check"],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
    )
    if bootstrap.returncode != 0:
        failures.append("bootstrap_sync: drift; run python3 scripts/ci/build_bootstrap.py --check")
    return failures

def _ceiling_failures(root: Path) -> list[str]:
    module = _load(root, "scripts/ci/ceiling_raise.py", "ce_ceiling_offline")
    try:
        return list(module.compare(root, "HEAD"))
    except (OSError, RuntimeError) as exc:
        return [str(exc)]

def _root_layout_failures(root: Path) -> list[str]:
    failures: list[str] = []
    skill = (root / "harness/skills/chaos-engine/SKILL.md").is_file() or (
        root / "skills/chaos-engine/SKILL.md"
    ).is_file()
    if not skill:
        failures.append("missing harness/skills/chaos-engine/SKILL.md or skills/chaos-engine/SKILL.md")
    for name in _LAYOUT_FILES:
        if not (root / name).is_file():
            failures.append(f"missing {name}")
    tool = (root / "harness/tool.py").is_file() or (root / "tool.py").is_file()
    if not tool:
        failures.append("missing harness/tool.py or tool.py")
    distributions = (root / "harness/manifests/distributions.json").is_file() or (
        root / "distributions.json"
    ).is_file()
    if not distributions:
        failures.append("missing harness/manifests/distributions.json or distributions.json")
    if (root / "chaos-engine").exists():
        failures.append("unexpected wrapping chaos-engine/ directory")
    version_path = root / "VERSION"
    version = version_path.read_text(encoding="utf-8").strip() if version_path.is_file() else ""
    if _VERSION_RE.fullmatch(version) is None:
        failures.append("VERSION must be 2.0.0, 2.YYYYMMDD.N, 1.YYYYMMDD.N or 0.Q.YYYYMMDD.n")
    changelog = root / "CHANGELOG.md"
    if version and (not changelog.is_file() or version not in changelog.read_text(encoding="utf-8")):
        failures.append(f"CHANGELOG.md does not mention VERSION {version}")
    return failures

def _python_syntax_failures(root: Path) -> list[str]:
    listed = subprocess.run(
        ["git", "-C", str(root), "ls-files", "*.py"],
        capture_output=True,
        text=True,
        check=False,
    )
    if listed.returncode != 0:
        return [listed.stderr.strip() or "git ls-files failed"]
    failures: list[str] = []
    for relative in listed.stdout.split():
        path = root / relative
        try:
            compile(path.read_bytes(), relative, "exec")
        except (OSError, SyntaxError) as exc:
            failures.append(f"{relative}: {exc}")
    return failures

_PRUNE_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        ".opencode",
        ".chaos-engine-state",
        ".chaos-engine",
        ".venv",
        "__pycache__",
        ".chaos-engine-user",
        "graphify-out",
    }
)

def _tracked_repo_files(
    root: Path,
    *,
    suffix: str | None = None,
    prune_vendor: bool = False,
) -> list[Path]:
    """Tracked repository files via ``git ls-files -z``, falling back to pruned walk."""
    root = Path(root)
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    try:
        top = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        )
        if Path(top.stdout.strip()).resolve() == root.resolve():
            listed = subprocess.run(
                ["git", "-C", str(root), "ls-files", "-z"],
                capture_output=True,
                check=True,
                env=env,
            )
            results: list[Path] = []
            for raw in listed.stdout.split(b"\0"):
                if not raw:
                    continue
                rel = raw.decode("utf-8", "surrogateescape").replace("\\", "/")
                if prune_vendor and "vendor" in rel.split("/"):
                    continue
                if suffix and not rel.endswith(suffix):
                    continue
                candidate = root / rel
                if candidate.is_file():
                    results.append(candidate)
            return results
    except (OSError, subprocess.CalledProcessError):
        pass
    prune = _PRUNE_DIRS | ({"vendor"} if prune_vendor else set())
    results = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if name not in prune)
        for name in sorted(filenames):
            if suffix and not name.endswith(suffix):
                continue
            results.append(Path(dirpath) / name)
    return results

def _json_syntax_failures(root: Path) -> list[str]:
    failures: list[str] = []
    for path in _tracked_repo_files(root, suffix=".json"):
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeError) as exc:
            failures.append(f"{path}: {exc}")
    return failures

def _command_failures(argv: list[str]) -> list[str]:
    completed = subprocess.run(argv, capture_output=True, text=True, check=False)
    if completed.returncode == 0:
        return []
    detail = (completed.stderr or completed.stdout).strip()
    return [detail or " ".join(argv)]

def _sync_ce_ui_check(root: Path) -> list[str]:
    module = _load(root, "scripts/ci/sync_ce_ui.py", "ce_sync_ce_ui_offline")
    try:
        matched = module.matches()
    except SystemExit as exc:
        return [f"ce_ui inline drift: {exc}"]
    if matched:
        return []
    return ["ce_ui inline drift: run python3 scripts/ci/sync_ce_ui.py"]

def _brand_mark_check(root: Path) -> list[str]:
    module = _load(root, "scripts/ci/render_brand_mark.py", "ce_brand_mark_offline")
    try:
        code = module.main(["--check"])
    except SystemExit as exc:
        code = exc.code or 1
    if code:
        return ["brand mark drift: run python3 scripts/ci/render_brand_mark.py"]
    return []

def _shell_syntax_failures(root: Path) -> list[str]:
    script = root / "install.sh"
    failures: list[str] = []
    if not script.is_file():
        failures.append("missing install.sh")
    else:
        failures.extend(_command_failures(["bash", "-n", str(script)]))
        failures.extend(_command_failures(["sh", "-n", str(script)]))
        if shutil.which("shellcheck"):
            failures.extend(_command_failures(["shellcheck", "-s", "sh", str(script)]))
    failures.extend(_sync_ce_ui_check(root))
    failures.extend(_brand_mark_check(root))
    caliber = root / "scripts" / "ci" / "check_caliber_brand.py"
    if caliber.is_file():
        failures.extend(_command_failures([sys.executable, str(caliber)]))
    return failures

def _markdown_link_failures(root: Path) -> list[str]:
    failures: list[str] = []
    for path in _tracked_repo_files(root, suffix=".md", prune_vendor=True):
        dirpath = str(path.parent)
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in _MD_LINK.finditer(text):
            target = match.group(1)
            if re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", target) or target.startswith("/") or "{" in target:
                continue
            if not os.path.exists(os.path.normpath(os.path.join(dirpath, target))):
                failures.append(f"{path}: {target}")
    return failures

def _committed_text(root: Path, relative: str) -> str | None:
    """Blob at HEAD. ``None`` when this root is not a git checkout or the path is absent.

    A push publishes the commit. A dirty worktree copy of a generated page must
    not fail the contract when that commit is clean.
    """
    completed = subprocess.run(
        ["git", "-C", str(root), "show", f"HEAD:{relative}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode != 0:
        return None
    return completed.stdout

def _dead_reference_failures(root: Path) -> list[str]:
    if not (root / "scripts" / "ci" / "dead_reference.py").is_file():
        return []
    module = _load(root, "scripts/ci/dead_reference.py", "ce_dead_reference_offline")
    return list(module.dangling_references(root))

def _reference_failures(root: Path) -> list[str]:
    if not (root / "scripts" / "docs" / "gen_reference.py").is_file():
        return []
    module = _load(root, "scripts/docs/gen_reference.py", "ce_gen_reference_offline")
    failures: list[str] = []
    for relative, text in module.rendered(root).items():
        current = _committed_text(root, relative)
        if current is None:
            path = root / relative
            current = path.read_text(encoding="utf-8") if path.is_file() else ""
        if current != text:
            failures.append(f"{relative} drifted; run python3 scripts/docs/gen_reference.py")
    return failures

def _harness_map_failures(root: Path) -> list[str]:
    if not (root / "harness" / "runtime" / "harness_map.py").is_file():
        return []
    from runtime.repo_layout import ensure_import_path

    ensure_import_path(root)
    module = _load(root, "harness/runtime/harness_map.py", "ce_harness_map_offline")
    try:
        code = module.main(["--check"], repo=root)
    except SystemExit as exc:
        code = exc.code or 1
    if code:
        return ["harness map is stale; run python3 harness/runtime/harness_map.py --write"]
    return []

def _source_inventory_failures(root: Path) -> list[str]:
    script = root / "scripts" / "ci" / "validate_chaos_engine_readme.py"
    if not script.is_file():
        return []
    module = _load(root, "scripts/ci/validate_chaos_engine_readme.py", "ce_source_inventory_offline")
    errors = list(module.validate(root))
    if errors:
        return [f"source inventory drift: {item}" for item in errors]
    return []

def _script_failures(root: Path, rel: str, name: str, msg: str, argv: list[str] | None = None) -> list[str]:
    script = root / rel
    if not script.is_file():
        return []
    module = _load(root, rel, name)
    main = getattr(module, "main", None)
    if main is None:
        return []
    try:
        code = main([] if argv is None else argv)
    except SystemExit as exc:
        code = exc.code or 1
    except TypeError:
        try:
            code = main()
        except SystemExit as exc:
            code = exc.code or 1
    return [msg] if code else []

def _docs_mode_failures(root: Path, mode: str) -> list[str]:
    module = _load(root, "scripts/ci/docs_drift.py", "ce_docs_drift_offline")
    if mode == "--markdown":
        return list(module.markdown_findings(root))
    if mode == "--links":
        return list(module.link_findings(root))
    if mode == "--mermaid":
        return list(module.mermaid_findings(root))
    return list(module.gate_findings(root, None))

OfflineCheck = Callable[[Path], list[str]]

# Step names are the ``run:`` steps in job offline-checks before Harness eval suite.

OFFLINE_RUN_REGISTRY: dict[str, OfflineCheck] = {
    "Ceiling ratchet": _ceiling_failures,
    "Repo hygiene": _hygiene_failures,
    "Undefined names": lambda r: _script_failures(r, "scripts/ci/check_undefined_names.py", "ce_undefined_names_offline", "undefined names check failed; run python3 scripts/ci/check_undefined_names.py"),
    "Dead references": _dead_reference_failures,
    "Stage gates": lambda r: _script_failures(r, "scripts/ci/check_stage_gates.py", "ce_sg", "stage gates failed"),
    "Root layout": _root_layout_failures,
    "Python syntax": _python_syntax_failures,
    "JSON syntax": _json_syntax_failures,
    "Shell syntax": _shell_syntax_failures,
    "Markdown relative links": _markdown_link_failures,
    "Thin-router content pins": lambda r: _script_failures(r, "scripts/ci/check_thin_router.py", "ce_thin_router_offline", "thin-router content pins failed; run python3 scripts/ci/check_thin_router.py"),
    "Generated reference check": _reference_failures,
    "Harness map": _harness_map_failures,
    "Source inventory": _source_inventory_failures,
    "Docs drift": lambda root: _docs_mode_failures(root, ""),
    "Markdown lint": lambda root: _docs_mode_failures(root, "--markdown"),
    "Link and anchor check": lambda root: _docs_mode_failures(root, "--links"),
    "Mermaid validation": lambda root: _docs_mode_failures(root, "--mermaid"),
    "Verify no test files stranded across shards": lambda r: _script_failures(r, "scripts/ci/run_test_shard.py", "ce_stranded_tests_offline", "stranded tests detected across shards", ["--total", "6", "--verify-no-stranded-tests"]),
    "Skill OS portability": lambda r: _script_failures(r, "scripts/ci/validate_skill_os_portability.py", "ce_os_portability_offline", "skill OS portability failed; run python3 scripts/ci/validate_skill_os_portability.py --check", ["--check", "--root", str(r)]),
    "Render snapshot PR diff": lambda r: _script_failures(r, "scripts/ci/render_snapshot.py", "ce_render_snapshot_offline", "render snapshot failed; run python3 scripts/ci/render_snapshot.py --root .", ["--root", str(r)]),
}

def _offline_uncached(root: Path) -> list[str]:
    """Hygiene is first. Later registry steps keep CI order.

    A fixture root with no ``check_repo_hygiene.py`` keeps the pre-shift-left
    skip. A real checkout still runs syntax, root layout, and generated-bundle drift.
    """
    if not (root / "scripts" / "ci" / "check_repo_hygiene.py").is_file():
        return []
    failures = list(_hygiene_failures(root))
    for name, check in OFFLINE_RUN_REGISTRY.items():
        if name == "Repo hygiene":
            continue
        try:
            failures.extend(check(root))
        except (OSError, RuntimeError, ValueError, ImportError) as exc:
            failures.append(f"{name}: {exc}")
    return failures

def _offline_cached(root: Path) -> list[str]:
    key = _head_tree(root)
    if key is not None and key in _OFFLINE_CACHE:
        return list(_OFFLINE_CACHE[key])
    found = _offline_uncached(root)
    if key is not None:
        _OFFLINE_CACHE[key] = list(found)
    return found

def _fresh_bundle_bytes(root: Path) -> bytes | None:
    """Bytes ``build_bootstrap.py`` would write, or None when it cannot run."""
    script = root / "scripts" / "ci" / "build_bootstrap.py"
    if not script.is_file():
        return None
    try:
        module = _load(root, "scripts/ci/build_bootstrap.py", "ce_build_bootstrap_pre_push")
        payload = module.bundle_bytes()
    except (OSError, ImportError, SystemExit, AttributeError, RuntimeError, TypeError):
        return None
    if isinstance(payload, str):
        return payload.encode("utf-8")
    if isinstance(payload, bytes):
        return payload
    return None

def _generated_bundle_failures(root: Path, paths: list[str]) -> list[str]:
    touched = [item for item in paths if item in _GENERATED_BUNDLE]
    if not touched:
        return []
    expected = _fresh_bundle_bytes(root)
    for relative in touched:
        try:
            current = (root / relative).read_bytes()
        except OSError:
            current = None
        if expected is None or current != expected:
            return [_GENERATED_BUNDLE_DENIAL]
    return []

def _powershell_bom_failures(root: Path, paths: list[str]) -> list[str]:
    """Fail when ``install.ps1`` or a touched ``.ps1`` file starts with a UTF-8 BOM."""
    candidates: list[Path] = []
    seen: set[Path] = set()
    root_ps1 = root / "install.ps1"
    if root_ps1.is_file():
        candidates.append(root_ps1)
        seen.add(root_ps1)
    for rel in paths:
        if rel.lower().endswith(".ps1"):
            cand = root / rel
            if cand.is_file() and cand not in seen:
                candidates.append(cand)
                seen.add(cand)
    failures: list[str] = []
    for path in candidates:
        try:
            head = path.read_bytes()[:3]
        except OSError:
            continue
        if head == b"\xef\xbb\xbf":
            rel = path.relative_to(root).as_posix()
            failures.append(f"powershell-bom: {rel} starts with UTF-8 BOM (strip leading 0xEF 0xBB 0xBF)")
    return failures

def _portable_installer_neutrality_failures(root: Path, paths: list[str]) -> list[str]:
    """Fail when portable ``installer/install_parts/`` names the repository profile."""
    parts_dir = root / "installer" / "install_parts"
    if not parts_dir.is_dir():
        return []
    if paths and not any(item.startswith(("installer/install_parts/", "installer/install.py")) for item in paths):
        return []
    failures: list[str] = []
    for py_file in sorted(parts_dir.glob("*.py")):
        try:
            text = py_file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "shaft" in text.casefold():
            rel = py_file.relative_to(root).as_posix()
            failures.append(
                f"installer-neutrality: {rel} contains repository-specific token 'shaft'; split or parameterize it"
            )
    return failures

_DERIVED_ARTIFACTS = (
    "docs/source-inventory.md",
    "harness/references/harness-map.md",
    "harness/manifests/harness-index.json",
    "harness/references/catalog.md",
    "harness/manifests/always-loaded-budget.json",
    "installer/bootstrap.py",
    "harness/runtime/ce_ui.py",
    "docs/reference/settings.md",
    "docs/reference/keywords.md",
    "docs/agents/reference.md",
    "llms.txt",
)

_HOOK_LAZY_PROBE = r"""
import io, json, os, re, runpy, sys
root, raw_payload = sys.argv[1], sys.argv[2]
harness = os.path.join(root, "harness")
if harness not in sys.path:
    sys.path.insert(0, harness)
patterns = []
orig_compile = re.compile
def _wrapped_compile(pat, flags=0):
    if isinstance(pat, str):
        patterns.append(pat)
    return orig_compile(pat, flags)
re.compile = _wrapped_compile
sys.stdin = io.StringIO(raw_payload)
os.chdir(root)
sys.argv = ["guard.py"]
code = 0
try:
    runpy.run_path(os.path.join(harness, "hooks", "guard.py"), run_name="__main__")
except SystemExit as exc:
    code = exc.code if isinstance(exc.code, int) else 0
banned = ("urllib.request", "ssl", "http.client", "email", "inspect", "shutil", "dataclasses")
present = [m for m in banned if m in sys.modules]
del_group = any("delete|cleanup" in p or "delete-check" in p for p in patterns)
sys.stdout.write("\n" + json.dumps({"code": code, "present": present, "delete_group": del_group}))
"""

_HOOK_IMPORT_PROBE = r"""
import importlib, os, pathlib, sys
root = sys.argv[1]
harness = os.path.join(root, "harness")
hooks_dir = pathlib.Path(harness) / "hooks"
for entry in (root, harness, str(hooks_dir)):
    if entry not in sys.path:
        sys.path.insert(0, entry)
facades = (
    "guard",
    "kernel",
    "retrieve_justification",
    "delegation_gate",
    "lifecycle",
    "fast_path",
    "receipt_shim",
    "entry_gate",
    "continuation_gate",
)
for mod_name in facades:
    if (hooks_dir / f"{mod_name}.py").is_file():
        importlib.import_module(mod_name)
parts = (
    ("harness.hooks.guard_parts.01", hooks_dir / "guard_parts" / "01.py"),
)
for mod_name, file_path in parts:
    if file_path.is_file():
        importlib.import_module(mod_name)
"""

def _dirty_generated_artifact_failures(root: Path) -> list[str]:
    """Fail when CI-checked derived artifacts have uncommitted edits (uncached live check, #848)."""
    if not (root / ".git").exists():
        return []
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain", "--", *_DERIVED_ARTIFACTS],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []
    dirty: list[str] = []
    for raw_line in proc.stdout.splitlines():
        if len(raw_line) < 4:
            continue
        item = raw_line[3:].strip()
        if " -> " in item:
            item = item.split(" -> ", 1)[1].strip()
        item = item.strip('"')
        if item and item not in dirty:
            dirty.append(item)
    if not dirty:
        return []
    return [
        f"dirty-generated: uncommitted derived artifact(s) ({', '.join(dirty)}); "
        f"stage and commit before pushing (git add -- {' '.join(dirty)} && git commit)"
    ]

def _hook_lazy_and_standalone_failures(root: Path, paths: list[str]) -> list[str]:
    """Verify hook allow-path lazy imports and standalone module imports when hooks change (#848)."""
    import tempfile

    if paths and not any(item.startswith(("harness/hooks/", "harness/runtime/install_options.py")) for item in paths):
        return []
    guard_py = root / "harness" / "hooks" / "guard.py"
    if not guard_py.is_file():
        return []
    failures: list[str] = []
    with tempfile.TemporaryDirectory(prefix="ce-hook-probe-") as iso:
        iso_root = Path(iso)
        base_env = os.environ.copy()
        base_env["PYTHONPATH"] = str(root / "harness")
        base_env["HOME"] = str(iso_root / "h")
        base_env["USERPROFILE"] = str(iso_root / "h")
        base_env["LOCALAPPDATA"] = str(iso_root / "la")
        base_env["APPDATA"] = str(iso_root / "ad")
        base_env["XDG_DATA_HOME"] = str(iso_root / "xd")
        base_env["XDG_STATE_HOME"] = str(iso_root / "xs")
        base_env["CHAOS_ENGINE_STATE_DIR"] = str(iso_root / "s")
        base_env["CHAOS_ENGINE_USER_DIR"] = str(iso_root / "u")
        base_env["CHAOS_ENGINE_USER_HOME"] = str(iso_root / "uh")
        base_env["CHAOS_ENGINE_TASKS_DIR"] = str(iso_root / "tasks")
        base_env["CHAOS_ENGINE_CONFIG_HOME"] = str(iso_root / "cfg")
        base_env["CHAOS_ENGINE_CACHE_HOME"] = str(iso_root / "cache")
        base_env["CHAOS_ENGINE_PROJECT_DIR"] = str(root)
        for drop_key in (
            "CHAOS_ENGINE_HOOK_LAYER",
            "CHAOS_ENGINE_EFFECTIVE_IDENTITY_POLICY",
            "CHAOS_ENGINE_RESOLVED_IDENTITY",
        ):
            base_env.pop(drop_key, None)
        payloads = (
            ("Read", {"hook_event_name": "PreToolUse", "tool_name": "Read", "session_id": "prepush-read", "cwd": str(root), "tool_input": {"file_path": "harness/hooks/fast_path.py"}}),
            ("Bash", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": "prepush-bash", "cwd": str(root), "tool_input": {"command": "git status"}}),
        )
        for label, payload in payloads:
            try:
                proc = subprocess.run(
                    [sys.executable, "-c", _HOOK_LAZY_PROBE, str(root), json.dumps(payload)],
                    cwd=root,
                    env=base_env,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=20,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                failures.append(f"hook-lazy-import: {label} probe error: {exc}")
                continue
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or [""]
                failures.append(f"hook-lazy-import: {label} probe failed: {detail[0]}")
                continue
            try:
                report = json.loads((proc.stdout or "").strip().splitlines()[-1])
            except (ValueError, IndexError):
                failures.append(f"hook-lazy-import: {label} probe returned unparsable output")
                continue
            if report.get("present") or report.get("delete_group") or report.get("code") != 0:
                failures.append(
                    f"hook-lazy-import: {label} allow path imported {report.get('present')} "
                    f"(delete_group={report.get('delete_group')}, code={report.get('code')})"
                )
        try:
            imp_proc = subprocess.run(
                [sys.executable, "-c", _HOOK_IMPORT_PROBE, str(root)],
                cwd=root,
                env=base_env,
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
            if imp_proc.returncode != 0:
                err_lines = (imp_proc.stderr or imp_proc.stdout).strip().splitlines()
                tail = err_lines[-1] if err_lines else "import error"
                failures.append(f"hook-standalone-import: {tail}")
        except (OSError, subprocess.SubprocessError) as exc:
            failures.append(f"hook-standalone-import: {exc}")
    return failures

def _upstream_changed_paths(root: Path) -> list[str] | None:
    """Return paths changed since @{u}, or None when upstream diff is unavailable."""
    if not (root / ".git").exists():
        return None
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "diff", "--name-only", "@{u}..HEAD"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]

def overlay_pre_push_failures(
    root: Path,
    paths: list[str] | None = None,
    *,
    file_count: int | None = None,
    file_cap: int | None = None,
) -> list[str]:
    """Hook entry. No path list still runs file cap and offline structure checks."""
    root = Path(root)
    failures = _offline_cached(root)
    failures.extend(_file_cap_failures(root, file_count, file_cap))
    failures.extend(client_name_scrub_failures(root))
    normalized = _normalized_paths(paths)
    failures.extend(_powershell_bom_failures(root, normalized))
    failures.extend(_portable_installer_neutrality_failures(root, normalized))
    failures.extend(_dirty_generated_artifact_failures(root))
    failures.extend(_hook_lazy_and_standalone_failures(root, normalized))
    if _skill_doc_paths(normalized):
        failures.extend(skill_doc_contract_failures(root))
    failures.extend(ce_version_bump_failures(root, normalized))
    failures.extend(ce_version_embed_failures(root, normalized))
    if normalized:
        failures.extend(_docs_drift_failures(root, normalized))
    elif not (root / "scripts" / "ci" / "check_repo_hygiene.py").is_file():
        failures.extend(_docs_drift_failures(root, _upstream_changed_paths(root)))
    if not normalized:
        return failures
    failures.extend(_generated_bundle_failures(root, normalized))
    if any(item in _CE_UI_PATHS for item in normalized):
        failures.extend(ce_ui_sync_failures(root))
    if any(item in _RETRIEVE_PATHS for item in normalized):
        failures.extend(retrieve_router_sync_failures(root))
    return failures

def _docs_drift_failures(root: Path, paths: list[str] | None) -> list[str]:
    """Run the docs-drift gate when the diff touches a scanned file."""
    path = root / "scripts" / "ci" / "docs_drift.py"
    if not path.is_file():
        return []
    spec = importlib.util.spec_from_file_location("ce_docs_drift_pre_push", path)
    if spec is None or spec.loader is None:
        return []
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.gate_findings(root, paths)

def skill_budget_findings(root: Path) -> tuple[list[str], list[str]]:
    """Failures above the skill byte cap, warnings in the top 5 percent."""
    import json

    max_bytes = 20000
    budget_path = root / "scripts/ci/agent_guidance_budget.json"
    if budget_path.is_file():
        document = json.loads(budget_path.read_text(encoding="utf-8"))
        max_bytes = int(document["skill_budgets"]["skills"]["max_skill_md_bytes"])
    warn_at = int(max_bytes * 0.95)
    failures: list[str] = []
    warnings: list[str] = []
    skills = root / "chaos-engine" / "skills"
    if not skills.is_dir():
        return failures, warnings
    for skill in sorted(skills.glob("*/SKILL.md")):
        size = skill.stat().st_size
        name = skill.parent.name
        if size > max_bytes:
            failures.append(f"{name} skill is {size} bytes, over {max_bytes}")
        elif size >= warn_at:
            warnings.append(f"{name} skill is {size} bytes, near {max_bytes}")
    return failures, warnings

def _skill_doc_paths(paths: list[str]) -> bool:
    """True when the diff touches a skill or a reference."""
    prefixes = ("harness/skills/", "harness/references/", "skills/", "references/")
    return any(item.startswith(prefixes) for item in paths)

def skill_doc_contract_failures(root: Path) -> list[str]:
    """AGENTS marker, always-loaded bytes, and YAML-folded skill descriptions."""
    root = Path(root)
    agents_path = root / "AGENTS.md"
    hosts_path = root / "harness" / "runtime" / "hosts.py"
    budget_path = root / "harness" / "manifests" / "always-loaded-budget.json"
    index_path = root / "harness" / "runtime" / "harness_index.py"
    if not (agents_path.is_file() and hosts_path.is_file() and budget_path.is_file()):
        return []
    failures: list[str] = []
    failures.extend(_agents_marker_failures(root, agents_path, hosts_path))
    failures.extend(_always_loaded_budget_failures(root, budget_path))
    thin_router = root / "scripts" / "ci" / "check_thin_router.py"
    if thin_router.is_file():
        router_mod = _load_file(thin_router, "ce_thin_router_skill_doc")
        failures.extend(getattr(router_mod, "check_skill_router_pins", lambda _r: [])(root))
    if index_path.is_file():
        failures.extend(_skill_frontmatter_failures(root, index_path))
    return failures

OFFLINE_RUN_REGISTRY["Skill-doc contract"] = skill_doc_contract_failures

def _agents_marker_failures(root: Path, agents_path: Path, hosts_path: Path) -> list[str]:
    import importlib.util

    spec = importlib.util.spec_from_file_location("ce_hosts_skill_doc", hosts_path)
    if spec is None or spec.loader is None:
        return ["skill-doc: hosts.py did not load"]
    module = importlib.util.module_from_spec(spec)
    harness = str(root / "harness")
    inserted = harness not in sys.path
    if inserted:
        sys.path.insert(0, harness)
    try:
        spec.loader.exec_module(module)
        expected = module.instruction_block()
    except (OSError, ImportError, AttributeError, RuntimeError, ValueError) as exc:
        return [f"skill-doc: instruction_block: {exc}"]
    finally:
        if inserted and sys.path and sys.path[0] == harness:
            sys.path.pop(0)
    text = agents_path.read_text(encoding="utf-8")
    start = text.find("<!-- CHAOSENGINE:START -->")
    end = text.find("<!-- CHAOSENGINE:END -->")
    if start < 0 or end < start:
        return ["skill-doc: AGENTS.md missing CHAOSENGINE markers"]
    block = text[start : end + len("<!-- CHAOSENGINE:END -->")]
    if not block.endswith("\n"):
        block += "\n"
    if block != expected:
        return ["skill-doc: AGENTS CHAOSENGINE marker != hosts.instruction_block()"]
    return []

def _always_loaded_budget_failures(root: Path, budget_path: Path) -> list[str]:
    import json
    import os
    import subprocess
    import tempfile

    tool = root / "tool.py"
    bot = root / "harness" / "references" / "bot-entry.md"
    agents = root / "AGENTS.md"
    if not (tool.is_file() and bot.is_file()):
        return []
    env = os.environ.copy()
    try:
        isolate = Path(tempfile.mkdtemp(prefix="ce-skill-doc-"))
        for key, name in (
            ("CHAOS_ENGINE_MEMPALACE", "palace"),
            ("CHAOS_ENGINE_GRAPHIFY_OUT", "graph"),
            ("CHAOS_ENGINE_STORE_REGISTRY", "registry"),
            ("CHAOS_ENGINE_TASKS_DIR", "tasks"),
        ):
            path = isolate / name
            path.mkdir(parents=True, exist_ok=True)
            env[key] = str(path)
        env["CHAOS_ENGINE_USER_OVERLAY"] = str(isolate / "user-overlay-absent")
        home = isolate / "home"
        home.mkdir(parents=True, exist_ok=True)
        env["HOME"] = str(home)
        env["USERPROFILE"] = str(home)
        entry = subprocess.check_output(
            [sys.executable, str(tool), "entry", "--full"],
            cwd=root,
            env=env,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        return [f"skill-doc: entry --full: {exc}"]
    measured = len(entry) + len(bot.read_bytes()) + len(agents.read_bytes())
    try:
        recorded = int(json.loads(budget_path.read_text(encoding="utf-8"))["bytes"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return [f"skill-doc: always-loaded-budget.json: {exc}"]
    if recorded != measured:
        return [f"skill-doc: always-loaded budget {recorded} != measured {measured}"]
    return []

def _skill_frontmatter_failures(root: Path, index_path: Path) -> list[str]:
    import importlib.util
    import re

    spec = importlib.util.spec_from_file_location("ce_harness_index_skill_doc", index_path)
    if spec is None or spec.loader is None:
        return ["skill-doc: harness_index.py did not load"]
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        payload = module.build_index()
    except (OSError, ImportError, AttributeError, RuntimeError, ValueError) as exc:
        return [f"skill-doc: harness index: {exc}"]
    failures: list[str] = []
    fold = re.compile(r"(?ms)^---\n.*?^description:\s*(.+?)\n(?:[a-z_-]+:|---)")
    for entry in payload.get("entries") or []:
        if entry.get("kind") != "portable":
            continue
        relative = entry.get("path") or ""
        skill = root / "harness" / relative
        if not skill.is_file():
            continue
        text = skill.read_text(encoding="utf-8")
        match = fold.search(text)
        if match is None:
            failures.append(f"skill-doc: {relative} has no frontmatter description")
            continue
        value = re.sub(r"^[>|][-+]?\s*", "", match.group(1).strip())
        folded = " ".join(value.strip("\"'").split())
        if folded != entry.get("description"):
            failures.append(f"skill-doc: {entry.get('name')} frontmatter != index description")
        if entry.get("name") == "chaos-engine":
            body = text.split("---", 2)[-1]
            description = entry.get("description") or ""
            if description and description in body:
                failures.append("skill-doc: chaos-engine router body repeats its description")
        name = entry.get("name") or ""
        if name == "security-audit":
            if not (100 <= len(folded) <= 160) or "repository we own" not in folded or "executable security" not in folded:
                failures.append(f"skill-doc: security-audit description contract violated (len={len(folded)})")
        elif name == "test-engineering":
            if not (45 <= len(folded) <= 145):
                failures.append(f"skill-doc: test-engineering description length {len(folded)} outside [45, 145]")
        elif name == "test-env-setup":
            if not (45 <= len(folded) <= 150):
                failures.append(f"skill-doc: {name} description length {len(folded)} outside [45, 150]")
        elif name != "chaos-engine":
            if not (30 <= len(folded) <= 65):
                failures.append(f"skill-doc: {name} description length {len(folded)} outside [30, 65]")
        if name == "self-improve":
            size = skill.stat().st_size
            if size > 3200:
                failures.append(f"skill-doc: self-improve/SKILL.md size {size} exceeds 3200 bytes")
            retro = (
                "Write the learning retrospective only after the merge SHA exists "
                "and after subagents and monitors have exited. A non-required check "
                "must not start the note and must not be the only reason the note waits."
            )
            if retro not in " ".join(text.split()):
                failures.append("skill-doc: self-improve/SKILL.md missing required retrospective waiting sentence")
    cit_script = root / "scripts" / "ci" / "validate_skill_cli_citations.py"
    if cit_script.is_file():
        c_spec = importlib.util.spec_from_file_location("ce_cli_citations_pre_push", cit_script)
        if c_spec is not None and c_spec.loader is not None:
            c_mod = importlib.util.module_from_spec(c_spec)
            c_spec.loader.exec_module(c_mod)
            failures.extend(c_mod.citation_findings(root))
    return failures

def main(argv: list[str] | None = None) -> int:
    """Fast CLI: ``overlay_pre_push.py <root>`` prints failures, if any."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "--skill-doc":
        root = Path(args[1]) if len(args) > 1 else Path.cwd()
        failures = skill_doc_contract_failures(root)
        for item in failures:
            print(item, file=sys.stderr)
        return 1 if failures else 0
    root = Path(args[0]) if args else Path.cwd()
    paths = args[1:] or None
    failures = overlay_pre_push_failures(root, paths)
    for item in failures:
        print(item, file=sys.stderr)
    return 1 if failures else 0

if __name__ == "__main__":
    raise SystemExit(main())
