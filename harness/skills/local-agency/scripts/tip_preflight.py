#!/usr/bin/env python3
"""
Tip-churn local preflight for ChaosEngine PRs (#6161: #6164 #6165 #6169).

Run before every push so Bandit B607, README inventory drift, stale
Memory ``content_hash``, the content-scan planted ``--self-test``, a stale
generated harness map, and undocumented Python commands in Markdown land in
the same tip as the edit that caused them instead of costing a PR Gate +
fresh-installer matrix cycle:

    python3 chaos-engine/skills/local-agency/scripts/tip_preflight.py
    python3 chaos-engine/skills/local-agency/scripts/tip_preflight.py --rehash .memory/memory/<type>/<slug>.json

``classify_failure`` maps a CI summary line to a known fingerprint so
babysitters fetch a bounded excerpt instead of a full failed log (#6167).
Stdlib only; portable across every host.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess  # nosec B404 - list argv with an absolute git from shutil.which.
import sys
from pathlib import Path

SUBPROCESS_FUNCS = frozenset({"run", "call", "check_call", "check_output", "Popen"})

def _bare_argv0(node: ast.Call) -> str | None:
    """Find the bare argument for subprocess functions."""
    if not isinstance(node.func, ast.Attribute) or node.func.attr not in SUBPROCESS_FUNCS:
        return None
    if not isinstance(node.func.value, ast.Name) or node.func.value.id != "subprocess":
        return None
    first = node.args[0] if node.args else None
    if not isinstance(first, (ast.List, ast.Tuple)) or not first.elts:
        return None
    head = first.elts[0]
    if not (isinstance(head, ast.Constant) and isinstance(head.value, str)) or "/" in head.value or "\\" in head.value:
        return None
    return head.value

def _suppressed(lines: list[str], node: ast.Call) -> bool:
    """Check if the line is suppressed."""
    return any("nosec" in line and "B607" in line for line in lines[node.lineno - 1 : (node.end_lineno or node.lineno)])

def b607_findings(source: str, filename: str) -> list[str]:
    """Find B607 subprocess findings."""
    tree = ast.parse(source, filename=filename)
    lines = source.splitlines()
    pairs = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _bare_argv0(node)
            if name is None:
                continue
            if _suppressed(lines, node):
                continue
            pairs.append((node.lineno, f"{filename}:{node.lineno}: B607 partial executable path {name!r}; resolve once with shutil.which() and pass the absolute path"))

    return [message for _, message in sorted(pairs)]


KNOWN_FINGERPRINTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("graphify-empty-output-after-version", re.compile(r"graphify(?:\.exe)?\b.*(?:no process output|graphify-empty-output-after-version)", re.IGNORECASE)),
    ("inventory-drift", re.compile(r"source-derived inventory drift: [\w-]+")),
    ("bandit-b607", re.compile(r"\bB607\b|Bandit_B607")),
    ("memory-content-hash", re.compile(r"memory-content-hash|ObjectContentHashMismatch|content_hash .* does not match")),
    ("static-analysis-action-required", re.compile(r"\bACTION_REQUIRED\b"))
)


def classify_failure(text: str) -> str | None:
    """Return the first known fingerprint found in a failure summary/log, else None."""
    for fingerprint, regex in KNOWN_FINGERPRINTS:
        if regex.search(text):
            return fingerprint
    return None


def memory_content_hash(sidecar: dict, body: str) -> str:
    """Memory CLI content_hash recipe (mirrors validate_agent_setup.memory_content_hash)."""
    payload = {key: sidecar[key] for key in sidecar if key != "content_hash"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    blob = canonical + "\n" + body.replace("\r\n", "\n")
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _sidecar_rel(path: str) -> str | None:
    """Map a touched Memory path to its sidecar path."""
    path = path.replace("\\", "/")
    if not path.startswith(".memory/memory/") or not (path.endswith(".md") or path.endswith(".json")):
        return None
    if path.endswith(".md"):
        path = path[:-3] + ".json"
    return path if path.endswith(".json") else None


def memory_hash_failures(root: Path, paths: list[str]) -> list[str]:
    """Recompute content_hash for touched .memory/memory objects; report mismatches before push."""
    sidecars = {_sidecar_rel(p) for p in paths if _sidecar_rel(p) is not None}
    failures = []
    for rel in sorted(sidecars):
        sidecar_path = root / rel
        if not sidecar_path.is_file():
            continue
        sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
        body_path = sidecar.get("body_path")
        if not isinstance(body_path, str) or not (root / ".memory" / body_path).is_file():
            failures.append(f"{rel}: body_path {body_path!r} is missing")
            continue
        body_file = root / ".memory" / body_path
        actual = memory_content_hash(sidecar, body_file.read_text(encoding="utf-8"))
        if sidecar.get("content_hash") != actual:
            failures.append(f"{rel}: memory-content-hash stale (recorded {sidecar.get('content_hash')!r}, recomputed {actual!r}); run tip_preflight.py --rehash {rel} or memory save --stdin")
    return failures


def rehash_memory_object(root: Path, rel: str) -> str:
    """Rewrite only the stored content_hash of one sidecar; return the new hash."""
    sidecar_path = root / rel
    text = sidecar_path.read_text(encoding="utf-8")
    sidecar = json.loads(text)
    body = (root / ".memory" / sidecar["body_path"]).read_text(encoding="utf-8")
    new_hash = memory_content_hash(sidecar, body)
    sidecar["content_hash"] = new_hash
    sidecar_path.write_text(json.dumps(sidecar, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return new_hash


def default_base(root: Path) -> str:
    """Portable base ref: the remote default branch, else upstream, else HEAD."""
    git = shutil.which("git")
    if git is None:
        return "HEAD"
    for argv in [
        ["symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"],
        ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"]
    ]:
        result = subprocess.run([git] + argv, cwd=root, capture_output=True, text=True, check=False)  # nosec B603 - absolute git from shutil.which, list argv
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    return "HEAD"


def changed_paths(root: Path, base: str | None = None) -> list[str]:
    """Paths changed versus base plus staged and unstaged edits (order-preserving, unique)."""
    base = base or default_base(root)
    git = shutil.which("git")
    if git is None:
        return []
    paths: list[str] = []
    for args in (["diff", "--name-only", f"{base}...HEAD"], ["diff", "--name-only", "HEAD"], ["diff", "--name-only", "--cached"]):
        completed = subprocess.run([git, *args], cwd=root, capture_output=True, text=True, check=False)  # nosec B603 - absolute git from shutil.which, list argv
        if completed.returncode != 0:
            continue
        paths.extend([line.strip() for line in completed.stdout.splitlines() if line.strip()])
    return list(dict.fromkeys(paths))


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    _had = spec.name in sys.modules
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _had:
            sys.modules[spec.name] = _prev
        else:
            sys.modules.pop(spec.name, None)
        raise
    return module


def inventory_drift(root: Path, validator=None) -> list[str]:
    """Mirror Agent Guidance Gate README inventory validation before push."""
    if validator is None:
        script = root / "scripts/ci/validate_chaos_engine_readme.py"
        if not script.is_file():
            return []
        module = _load_module("ce_tip_preflight_readme", script)
        if module is None:
            return []
        validator = module.validate
    return [f"{error}; refresh with python3 scripts/ci/validate_chaos_engine_readme.py --write in the same commit" for error in validator(root)]


_HARNESS_PREFIXES = (".chaos-engine", "chaos-engine")
_MAP_STALE = "references/harness-map.md is stale: run python3 chaos-engine/runtime/harness_map.py --write"
_ADDED_COMMAND = re.compile(
    r"(?<![A-Za-z0-9_])(?:python3|py\s+-3|python)\s+(?P<path>[\w./-]+\.py)"
)


def _strip_harness_prefix(relative: str) -> str:
    normalized = relative.replace("\\", "/")
    for prefix in _HARNESS_PREFIXES:
        if normalized.startswith(prefix + "/"):
            return normalized[len(prefix) + 1 :]
    return normalized


def _touches_harness_map(relative: str) -> bool:
    normalized = _strip_harness_prefix(relative)
    return bool(re.fullmatch(r"runtime/[^/]+\.py", normalized)) or normalized == "references/harness-map.md"


def _harness_bases(root: Path, paths: list[str]) -> list[Path]:
    ordered: list[Path] = []
    for relative in paths:
        normalized = relative.replace("\\", "/")
        for prefix in _HARNESS_PREFIXES:
            if normalized.startswith(prefix + "/"):
                candidate = root / prefix
                if candidate not in ordered:
                    ordered.append(candidate)
                break
    for prefix in (*_HARNESS_PREFIXES, ""):
        candidate = root / prefix if prefix else root
        if candidate not in ordered:
            ordered.append(candidate)
    return ordered


def harness_map_failures(root: Path, paths: list[str]) -> list[str]:
    """Fail when a touched runtime file or the map itself leaves the map stale."""
    if not any(_touches_harness_map(path) for path in paths):
        return []
    for base in _harness_bases(root, paths):
        script = base / "runtime/harness_map.py"
        if not script.is_file():
            continue
        target = base / "references/harness-map.md"
        if not target.is_file():
            return [_MAP_STALE]
        module = _load_module("ce_tip_harness_map", script)
        if module is None:
            return [f"harness-map: cannot load {script.as_posix()}; {_MAP_STALE}"]
        if module.render(base) != target.read_text(encoding="utf-8"):
            return [_MAP_STALE]
    return []


def _parse_added_diff(text: str, relatives: list[str]) -> dict[str, list[tuple[int, str]]]:
    added: dict[str, list[tuple[int, str]]] = {relative: [] for relative in relatives}
    current: str | None = None
    line_number = 0
    for line in text.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
            continue
        if line.startswith("@@"):
            match = re.search(r"\+(\d+)", line)
            line_number = int(match.group(1)) if match else 0
            continue
        if current is None:
            continue
        if line.startswith("+") and not line.startswith("+++"):
            added.setdefault(current, []).append((line_number, line[1:]))
            line_number += 1
        elif line.startswith(" "):
            line_number += 1
    return added


def _added_markdown_lines(root: Path, relatives: list[str]) -> dict[str, list[tuple[int, str]]] | None:
    """Added lines on the committed tip and in the uncommitted diff.

    ``git diff HEAD`` misses a command that is already committed. The pre-push
    check is that tip, plus any staged or unstaged lines. None means git could
    not produce a diff.
    """
    git = shutil.which("git")
    if git is None:
        return None
    base = default_base(root)
    specs = []
    if base != "HEAD":
        specs.append([f"{base}...HEAD"])
    specs.append(["HEAD"])
    merged: dict[str, list[tuple[int, str]]] = {relative: [] for relative in relatives}
    seen: set[tuple[str, str]] = set()
    for spec in specs:
        result = subprocess.run(
            [git, "diff", *spec, "--", *relatives],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )  # nosec B603 - absolute git from shutil.which, list argv
        if result.returncode != 0:
            return None
        for relative, rows in _parse_added_diff(result.stdout, relatives).items():
            for line_number, text in rows:
                key = (relative, text)
                if key in seen:
                    continue
                seen.add(key)
                merged.setdefault(relative, []).append((line_number, text))
    return merged


def _install_script(root: Path) -> Path | None:
    for candidate in (root / "install.py", root / "installer" / "install.py"):
        if candidate.is_file():
            return candidate
    return None


def _checkout_root() -> Path | None:
    """Repo root that owns install.py and the chaos-engine skill.

    The skill lives at harness/skills/chaos-engine/SKILL.md in this tree, and
    install.py may be the repo shim or installer/install.py.
    """
    for parent in Path(__file__).resolve().parents:
        skill = parent / "skills" / "chaos-engine" / "SKILL.md"
        if not skill.is_file():
            skill = parent / "harness" / "skills" / "chaos-engine" / "SKILL.md"
        if _install_script(parent) is not None and skill.is_file():
            return parent
    return None


def _installed_py_paths(root: Path) -> frozenset[str] | None:
    """Relative portable source paths from install.py, loaded by path."""
    layouts: list[Path] = []
    if (root / "install.py").is_file():
        layouts.append(root)
    checkout = _checkout_root()
    if checkout is not None and checkout not in layouts:
        layouts.append(checkout)
    for layout in layouts:
        script = _install_script(layout)
        if script is None:
            continue
        try:
            module = _load_module("ce_tip_install", script)
            if module is None:
                continue
            installed: set[str] = set()
            for path in module.source_files(layout, "portable"):
                relative = path.relative_to(layout).as_posix()
                if relative.startswith("harness/"):
                    relative = relative[len("harness/") :]
                installed.add(relative)
            return frozenset(installed)
        except (OSError, ValueError, AttributeError, SyntaxError):
            continue
    return None


def command_failures(root: Path, paths: list[str]) -> list[str]:
    """Fail when an added Markdown line documents a command that is not installed."""
    relatives = [path for path in paths if path.replace("\\", "/").endswith(".md")]
    if not relatives:
        return []
    added = _added_markdown_lines(root, relatives)
    if added is None:
        return ["git diff unavailable: cannot read added Markdown lines; do not skip the repo-only check"]
    installed = _installed_py_paths(root)
    if installed is None:
        installed = frozenset()
    failures: list[str] = []
    for relative in relatives:
        normalized = relative.replace("\\", "/")
        for line_number, line in added.get(normalized, []):
            if "repo-only" in line.lower():
                continue
            for match in _ADDED_COMMAND.finditer(line):
                candidate = match.group("path").removeprefix("./")
                prefix = ".chaos-engine/"
                if candidate.startswith(prefix) and candidate[len(prefix) :] in installed:
                    continue
                failures.append(
                    f"{normalized}:{line_number}: added command {candidate!r} is not installed; mark the line repo-only"
                )
    return failures


def b607_failures(root: Path, paths: list[str]) -> list[str]:
    """Bandit B607 local blocking preflight for changed Python files."""
    failures = []
    for path in paths:
        if path.endswith(".py"):
            file = root / path
            if file.is_file():
                failures.extend(b607_findings(file.read_text(encoding="utf-8"), path))
    return failures


def content_scan_self_test_failures(root: Path) -> list[str]:
    """Run content_scan_preflight planted self-test (L2 adoption).

    Prefer source-tree helper; fall back to installed overlay. Missing helper
    (scratch trees) is a no-op. Non-zero self-test exit is a tip failure:
    plant detected ⇒ 0; plant missed ⇒ 2.
    """
    helper = None
    for candidate in (
        root / "chaos-engine" / "runtime" / "content_scan_preflight.py",
        root / "chaos-engine" / "content_scan_preflight.py",
        root / "runtime" / "content_scan_preflight.py",
        root / ".chaos-engine" / "runtime" / "content_scan_preflight.py",
        root / ".chaos-engine" / "content_scan_preflight.py",
    ):
        if candidate.is_file():
            helper = candidate
            break
    if helper is None:
        return []
    module = _load_module("ce_tip_content_scan_preflight", helper)
    if module is None:
        return [f"content-scan: cannot load {helper.as_posix()}"]
    code = int(module.planted_self_test())
    if code == 0:
        return []
    return [
        f"content-scan --self-test exited {code} "
        "(plant must be detected for PASS; missed plant means broken/name-only scan)"
    ]



def worker_ce_entry_self_test_failures(root: Path) -> list[str]:
    """Planted self-test: bad brief fails, good brief passes (#7639 N1)."""
    script = root / "chaos-engine/skills/local-agency/scripts/worker_ce_entry.py"
    if not script.is_file():
        return []
    module = _load_module("ce_tip_worker_ce_entry", script)
    if module is None:
        return [f"worker_ce_entry: cannot load {script.as_posix()}"]
    bad = module.lint_brief("goal: fix a bug\n")
    good = module.lint_brief(
        "ce_load: required\nRun: python3 .chaos-engine/tool.py entry\ngoal: x\n"
    )
    failures: list[str] = []
    if not bad:
        failures.append("worker_ce_entry: planted bad brief did not fail")
    if good:
        failures.append(f"worker_ce_entry: planted good brief failed: {good}")
    return failures


# Same trees as scripts/ci/validate_chaos_engine_readme.py PACKAGED_PYTHON_SKIP.
# A slash entry skips that directory only (docs/research, not all of docs/).
PACKAGED_PYTHON_SKIP = frozenset({"tests", "scripts", ".github", ".git", ".chaos-engine", ".chaos-engine-state", "experiments", "docs/research"})


def _skipped_packaged_python(relative: str) -> bool:
    parts = relative.replace("\\", "/").split("/")
    if parts[0] in PACKAGED_PYTHON_SKIP:
        return True
    return len(parts) >= 2 and f"{parts[0]}/{parts[1]}" in PACKAGED_PYTHON_SKIP


def harness_source(root: Path) -> bool:
    """True when this checkout is the harness repository, not an adopter tree.

    The harness keeps install.py and VERSION at the repository root. Adopter
    product Python must not run the harness README inventory.
    """
    return (root / "install.py").is_file() and (root / "VERSION").is_file()


def inventory_python(path: str, *, harness: bool) -> bool:
    """True when this changed path can move the README python-libraries table."""
    normalized = path.replace("\\", "/")
    if not normalized.endswith(".py"):
        return False
    if normalized.startswith("chaos-engine/"):
        return True
    if not harness:
        return False
    return not _skipped_packaged_python(normalized)


def skill_catalog_failures(root: Path, paths: list[str]) -> list[str]:
    """Fail when a changed portable skill is absent from ``harness-index.json``."""
    index_path = root / "harness" / "manifests" / "harness-index.json"
    if not index_path.is_file():
        index_path = root / "manifests" / "harness-index.json"
    if not index_path.is_file():
        index_path = root / "harness-index.json"
    if not index_path.is_file():
        return []
    try:
        entries = json.loads(index_path.read_text(encoding="utf-8")).get("entries")
    except (OSError, UnicodeError, json.JSONDecodeError):
        return ["harness index is unreadable"]
    if not isinstance(entries, list):
        return []
    indexed = {str(entry.get("path")) for entry in entries if isinstance(entry, dict) and entry.get("path")}
    failures: list[str] = []
    for path in paths:
        normalized = path.replace("\\", "/")
        match = re.fullmatch(r"(?:(?:harness|chaos-engine)/)?(skills/[^/]+/SKILL\.md)", normalized)
        if match is None:
            continue
        if match.group(1) not in indexed:
            failures.append(f"skill missing from harness-index.json: {match.group(1)}")
    return failures


def census_failures(root: Path, paths: list[str]) -> list[str]:
    """Fail when a skill or runtime edit would break the file or byte census."""
    interesting = False
    for path in paths:
        normalized = path.replace("\\", "/")
        if re.fullmatch(r"(?:chaos-engine/)?skills/[^/]+/SKILL\.md", normalized):
            interesting = True
        elif re.fullmatch(r"(?:chaos-engine/|\.chaos-engine/)?runtime/[^/]+\.py", normalized):
            interesting = True
    if not interesting:
        return []
    script = root / "scripts" / "ci" / "check_repo_hygiene.py"
    if not script.is_file():
        return []
    module = _load_module("ce_tip_repo_hygiene", script)
    if module is None:
        return []
    return [f"repo census: {item}" for item in module.size_failures(root)]


ALWAYS_LOADED_SURFACES = frozenset(
    {
        "AGENTS.md",
        "identity.md",
        "companions/ethics-card.md",
        "companions/style-card.md",
        "skills/chaos-engine/SKILL.md",
        "references/bot-entry.md",
    }
)


def contract_test_grep_targets(
    root: Path,
    changed_paths: list[str],
    removed_paths: list[str] | None = None,
) -> dict[str, list[str]]:
    """Return matching test files for edited always-loaded paths or removed refs (#486)."""
    targets: list[str] = []
    for raw in changed_paths:
        norm = raw.replace("\\", "/").removeprefix("chaos-engine/")
        if norm in ALWAYS_LOADED_SURFACES:
            targets.append(norm)
    for raw in removed_paths or []:
        norm = raw.replace("\\", "/").removeprefix("chaos-engine/")
        if norm.startswith(("references/", "companions/")) or norm in ALWAYS_LOADED_SURFACES:
            targets.append(norm)
    if not targets:
        return {}
    tests_dir = root / "tests"
    if not tests_dir.is_dir():
        return {}
    test_files = sorted(tests_dir.rglob("test_*.py"))
    test_texts = {
        path: path.read_text(encoding="utf-8", errors="replace")
        for path in test_files
    }
    matches: dict[str, list[str]] = {}
    for target in dict.fromkeys(targets):
        base = Path(target).name
        hits = [
            path.relative_to(root).as_posix()
            for path, body in test_texts.items()
            if target in body or (base and base in body)
        ]
        matches[target] = hits
    return matches


def preflight_failures(root: Path, paths: list[str], *, inventory_validator=None) -> list[str]:
    """One tip-churn preflight: B607 + Memory hash + self-tests + inventory + map + commands."""
    failures = (
        b607_failures(root, paths)
        + memory_hash_failures(root, paths)
        + content_scan_self_test_failures(root)
        + worker_ce_entry_self_test_failures(root)
        + harness_map_failures(root, paths)
        + skill_catalog_failures(root, paths)
        + census_failures(root, paths)
        + command_failures(root, paths)
    )
    if any(inventory_python(path, harness=harness_source(root)) for path in paths):
        failures += inventory_drift(root, inventory_validator)
    return failures


def main(argv: list[str] | None = None) -> int:
    """CLI: exit 1 with one line per failure; exit 0 prints 'tip preflight: pass'."""
    parser = argparse.ArgumentParser(description="Tip churn preflight checks")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Root directory")
    parser.add_argument("--base", type=str, default=None, help="Base ref (default: remote default branch, else upstream)")
    parser.add_argument("--rehash", type=str, default=None, help="Rehash specific path")
    parser.add_argument("paths", nargs="*", help="Paths to check")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    if args.rehash:
        print(f"rehashed {args.rehash}: {rehash_memory_object(root, args.rehash)}")
        return 0

    paths = args.paths or changed_paths(root, args.base)
    failures = preflight_failures(root, paths, inventory_validator=None)

    if failures:
        for failure in failures:
            print(f"tip preflight: {failure}", file=sys.stderr)
        return 1
    else:
        print("tip preflight: pass")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
