#!/usr/bin/env python3
"""Session ledger for MemPalace and Graphify checks.
Reads and searches run. A broad search records `retrieveOwed` for the hook
session until that session has one `used`, `skipped`, or `degraded` retrieve.
Cheap one-file reads do not owe a retrieve. A command that only touches paths
outside this checkout, such as a log download and unzip into a scratch
directory, is not a project read. A Python stdin heredoc stays one program
when the interpreter is a path (`venv/bin/python - <<`). The body is not
split into shell commands. Downloading a GitHub Actions job log
(`gh api` `.../actions/jobs/<id>/logs`, `gh run view --log` / `--log-failed`,
or curl of that logs URL) is not a project read and does not require
MemPalace or Graphify, including a pipeline that only filters that download
(`sed`, `head`, `tail`) or writes it under a scratch directory. A project
file opened in the same command still requires a retrieve. Running a script
is not reading it, harness
files (everything `harness-index.json` names) are exempt, the project root is
walked up like `retrieve.project_root()`, and a graph with no project nodes
fails open as `skipped(no-project-index)` (#6174). The ledger is the portable
core; every host hook calls this module. Host adapters keep no second copy.
"""
from __future__ import annotations
import contextlib
import hashlib
import importlib.util
import json
import os
import re
class _LazyPattern:
    """Compile this pattern on first use so other rule groups stay unbuilt."""
    __slots__ = ("_pattern", "_flags", "_compiled")
    def __init__(self, pattern, flags=0):
        self._pattern = pattern
        self._flags = flags
        self._compiled = None
    def _get(self):
        compiled = self._compiled
        if compiled is None:
            compiled = re.compile(self._pattern, self._flags)
            self._compiled = compiled
        return compiled
    def __getattr__(self, name):
        return getattr(self._get(), name)
import subprocess  # nosec B404 - fixed git argv for worktree scope
import sys
import time
from pathlib import Path
if "_ce_load_module" not in globals():
    try:
        from hooks._part_loader import (
            load_cached as _ce_load_cached,
            load_module as _ce_load_module,
            load_optional as _ce_load_optional,
            safe_home as _ce_safe_home,
        )
    except ImportError:
        _ce_root = str(Path(__file__).resolve().parents[2])
        if _ce_root not in sys.path:
            sys.path.insert(0, _ce_root)
        from hooks._part_loader import (
            load_cached as _ce_load_cached,
            load_module as _ce_load_module,
            load_optional as _ce_load_optional,
            safe_home as _ce_safe_home,
        )
def _overlay_module(name: str) -> Path:
    """Prefer runtime/<name> at the tree root; fall back to a flat file."""
    tree = Path(__file__).resolve().parents[1]
    nested = tree / "runtime" / name
    return nested if nested.is_file() else tree / name
STORES = frozenset({"mempalace", "graphify", "local-index"})
RECEIPT_NAME = ".chaos-engine-state/retrieve-justification.json"
CITATION_LIMIT = 200
BLOCK_REASON = (
    "File read or search requires a MemPalace or Graphify check that cites "
    "this path. Run `python3 .chaos-engine/tool.py retrieve --store graphify "
    "\"<what calls or depends on this>\"` or `--store mempalace "
    "\"<what happened around this>\"`, then read only the cited paths. "
    "The same rule is `chaos-engine/references/host-parity-matrix.md`. "
    "When retrieve is degraded, doctor prints blocking row `retrieve-mempalace` "
    "or `retrieve-graphify` with the backend reason. Repair with "
    "`python3 .chaos-engine/install.py repair --project . --component mempalace` "
    "or `--component graphify`. Do not auto-migrate ~/.mempalace."
)
_PATH = _LazyPattern(r"(?<![\w@])((?:[\w.-]+/)+[\w.-]+\.[\w.]+)")
_SOURCE_LINE = _LazyPattern(r"(?m)^[ \t]*Source:\s*(\S+)")
_READ_TOOLS = frozenset({"Read", "Grep", "Glob"})
_FILE_HEADS = frozenset(
    {
        "rg",
        "grep",
        "ag",
        "ack",
        "fd",
        "find",
        "cat",
        "head",
        "tail",
        "less",
        "more",
        "bat",
        "nl",
        "sed",
    }
)
_HOST_POINTERS = frozenset(
    {
        "AGENTS.md",
        "CLAUDE.md",
        "GEMINI.md",
        ".github/copilot-instructions.md",
    }
)
_INSTRUCTION_MARKERS = (
    "chaos-engine/references/",
    "chaos-engine/skills/",
    "chaos-engine/profiles/",
    ".chaos-engine/references/",
    ".chaos-engine/skills/",
    ".chaos-engine/profiles/",
    "chaos-engine/packs/",
    "/ce-pack/",
)
_STORE_HEADS = frozenset({"mempalace", "graphify"})
_GRAPH_CLEAR_COMMANDS = frozenset({"query", "explain", "affected", "path", "god-nodes"})
_PY = frozenset({"py", "python", "python3"})
_SHELL_PATH = _LazyPattern(
    r"(?<![\w@])((?:~|\$\{?HOME\}?|[A-Za-z]:)?/?\.?[\w.-]+(?:/[\w.-]+)+\.[\w.]+)"
)
_JOB_LOG_DOWNLOAD = _LazyPattern(
    r"actions/jobs/\d+/logs\b|gh(?:\.exe)?\s+run\s+(?:view\b[^\n;&|]*--log(?:-failed)?\b|download\b)",
    re.IGNORECASE,
)
_STDIN_FILTERS = frozenset({"sed", "head", "tail", "cat", "tr", "cut", "awk"})
_SED_PROGRAM = _LazyPattern(r"^[sSyY]([^\w\s])")
_RUNNERS = frozenset(
    {"node", "bash", "sh", "zsh", "pwsh", "powershell", "npx", "deno", "bun", "uv", "java", "mvn", "gradle", "make"}
)
_SEARCH_HEADS = frozenset({"rg", "grep", "ag", "ack", "fd", "find"})
_ALWAYS_ALLOWED_SHELL_HEADS = frozenset({
    "ps", "pgrep", "pkill", "kill", "killall", "lsof", "ss", "netstat",
    "env", "printenv", "which", "where", "command", "type", "pwd", "date",
    "uname", "whoami", "wc", "sort", "uniq", "tr", "cut", "jq",
})
_READ_ONLY_GIT_SUBCMDS = frozenset({
    "diff", "show", "log", "status", "branch", "rev-parse", "ls-files",
    "merge-base", "describe", "tag", "worktree", "remote", "config",
})
_RECENT_SESSION_SECONDS = 1800
_FALLBACK_ROOTS = (
    ".chaos-engine/", "chaos-engine/", ".chaos-engine-state/", "plugins/", ".agents/", ".claude/",
    ".claude-plugin/", ".codex/", ".codex-plugin/", ".gemini/", ".grok/", ".opencode/", ".cursor/",
    ".github/hooks/", ".github/skills/", ".memory/",
)
_FALLBACK_FILES = (
    "AGENTS.md", "CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md", ".mcp.json",
    "mempalace.yaml", ".graphifyignore",
)
_LOCATOR = _LazyPattern(r"`([^`\s]+\.md)`")
_RECEIPT_FIELD = _LazyPattern(
    r"(?mi)^\s*(?:[-*]\s*)?retrieve:\s*(used|skipped\([^)\n]+\)|exempt\(harness\))\s*$"
)
NO_PROJECT_INDEX = "no-project-index"
GRAPHIFY_CACHE_ABSENT = "graphify-cache-absent"
SESSION_TTL_SECONDS = 12 * 60 * 60
_ANONYMOUS_SESSION = "anonymous"
RETRIEVE_COMMAND = (
    'python3 .chaos-engine/tool.py retrieve --store graphify '
    '"<what calls or depends on this>"'
)
BROAD_SEARCH_NOTE = (
    "Broad search recorded retrieveOwed for this session. Before stop, run "
    + RETRIEVE_COMMAND
)
def _norm(value: str) -> str:
    text = value.replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    return text
def _index_payload() -> dict:
    here = Path(__file__).resolve()
    path = None
    for parent in here.parents:
        for relative in (
            parent / "harness" / "manifests" / "harness-index.json",
            parent / "manifests" / "harness-index.json",
            parent / "harness-index.json",
        ):
            if relative.is_file():
                path = relative
                break
        if path is not None:
            break
    if path is None:
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}
def harness_roots() -> tuple[tuple[str, ...], frozenset[str]]:
    """Harness roots and files from the generated index (fallback: built-in copy)."""
    payload = _index_payload()
    roots = payload.get("harnessRoots")
    files = payload.get("harnessFiles")
    if not (isinstance(roots, list) and roots and all(isinstance(item, str) for item in roots)):
        roots = list(_FALLBACK_ROOTS)
    if not (isinstance(files, list) and all(isinstance(item, str) for item in files)):
        files = list(_FALLBACK_FILES)
    return tuple(roots), frozenset(files)
def is_harness_path(path: str, project: Path | None = None) -> bool:
    """True for ChaosEngine harness paths: always readable, never gated."""
    wanted = _project_relative(project, path) if project is not None else _norm(path)
    if not wanted or wanted.startswith("../"):
        return False
    roots, files = harness_roots()
    if wanted in files:
        return True
    return any(wanted == root.rstrip("/") or wanted.startswith(root) for root in roots)
def project_root(start: Path | None = None) -> Path:
    """Same walk-up as `retrieve.project_root()`: citations are visible from subdirectories."""
    try:
        here = (start or Path.cwd()).resolve()
    except OSError:
        return Path(start or ".")
    while not here.exists() and here != here.parent:
        here = here.parent
    if here.is_file():
        here = here.parent
    for candidate in (here, *here.parents):
        try:
            if (candidate / ".chaos-engine" / "install.py").is_file() or (
                candidate / "installer" / "install.py"
            ).is_file():
                return candidate
        except OSError:
            continue
    if os.environ.get("CHAOS_ENGINE_HOOK_LAYER") == "user":
        for candidate in (here, *here.parents):
            try:
                if (candidate / ".git").exists():
                    return candidate
            except OSError:
                continue
        env_project = os.environ.get("CHAOS_ENGINE_PROJECT_DIR", "").strip()
        if env_project:
            try:
                cand = Path(env_project).expanduser().resolve()
                if cand.is_dir():
                    return cand
            except OSError:
                pass
    return here
def _resolve_existing_ancestor_rj(path: Path) -> Path:
    probe = path
    tail: list[str] = []
    while not probe.exists():
        parent = probe.parent
        if parent == probe:
            break
        tail.append(probe.name)
        probe = parent
    try:
        base = probe.resolve()
    except OSError:
        base = probe
    for part in reversed(tail):
        base = base / part
    return base
def _repo_root_for_target(path: Path) -> Path | None:
    """Return enclosing ChaosEngine or git repo root if *path* lies inside one."""
    cur = _resolve_existing_ancestor_rj(path)
    try:
        if cur.is_file():
            cur = cur.parent
    except OSError:
        cur = cur.parent
    non_project_roots: set[Path] = set()
    raw_specials: list[Path] = []
    try:
        from hooks._part_loader import non_project_host_roots as _host_roots
        non_project_roots.update(_host_roots())
    except ImportError:
        pass
    home = _ce_safe_home()
    if home is not None:
        raw_specials.append(home)
    for env_key in ("TMPDIR", "TEMP", "TMP"):
        env_val = os.environ.get(env_key, "").strip()
        if env_val:
            raw_specials.append(Path(env_val))
    raw_specials.extend([Path("/tmp"), Path("/var/tmp"), Path("/dev/shm")])
    for special in raw_specials:
        try:
            non_project_roots.add(special.resolve())
        except (OSError, RuntimeError):
            pass
    for candidate in (cur, *cur.parents):
        try:
            resolved = candidate.resolve()
            has_repo_anchor = (
                (candidate / ".chaos-engine" / "install.py").is_file()
                or (candidate / "installer" / "install.py").is_file()
                or (candidate / ".git").exists()
            )
            if has_repo_anchor or (
                resolved not in non_project_roots and (candidate / ".chaos-engine-state").is_dir()
            ):
                return project_root(candidate)
        except OSError:
            continue
    return None
def _is_cd_flag_rj(tok: str) -> bool:
    return tok.startswith("-") and len(tok) > 1 and tok != "--" and set(tok[1:]) <= {"P", "L", "e", "@"}
def _command_target_paths(commands: tuple[str, ...]) -> list[str]:
    import shlex
    found: list[str] = []
    for cmd in commands:
        for segment in re.split(r"(?:&&|\|\||[;\n\r])", str(cmd or "")):
            seg = segment.strip().lstrip("(").rstrip(")").strip()
            if not seg:
                continue
            try:
                tokens = shlex.split(seg, posix=(os.name != "nt"))
            except ValueError:
                tokens = seg.split()
            if tokens and tokens[0] in {"cd", "chdir", "pushd"}:
                j = 1
                while j < len(tokens) and _is_cd_flag_rj(tokens[j]):
                    j += 1
                if j < len(tokens) and tokens[j] == "--":
                    j += 1
                if j < len(tokens):
                    next_tok = tokens[j]
                    if next_tok not in {"-", "~"} and not next_tok.startswith("$"):
                        found.append(next_tok)
            idx = 0
            while idx < len(tokens):
                tok = tokens[idx]
                if tok in {"-m", "--message"} and idx + 1 < len(tokens):
                    idx += 2
                    continue
                if tok in {"-C", "--project", "--repo"} and idx + 1 < len(tokens):
                    next_tok = tokens[idx + 1]
                    if next_tok not in {"--", "-", "~"} and not next_tok.startswith("$"):
                        found.append(next_tok)
                    idx += 2
                    continue
                if tok.startswith(("--project=", "--repo=")):
                    found.append(tok.split("=", 1)[1])
                elif not tok.startswith("-") and ("/" in tok or "\\" in tok):
                    found.append(tok)
                idx += 1
    return found
def target_project_root(
    cwd: Path | None,
    tool_input: object = None,
    commands: tuple[str, ...] = (),
) -> Path:
    """Resolve repo root from target file/command paths before falling back to *cwd* (#789)."""
    base = Path(cwd) if cwd is not None and str(cwd).strip() else Path.cwd()
    raw_paths: list[str] = []
    if isinstance(tool_input, dict):
        raw_paths.extend(_input_paths(tool_input))
        for key in ("file_path", "path", "TargetFile", "AbsolutePath", "target_directory"):
            val = tool_input.get(key)
            if isinstance(val, str) and val.strip() and val.strip() not in raw_paths:
                raw_paths.append(val.strip())
    raw_paths.extend(_command_target_paths(commands))
    for raw in raw_paths:
        text = str(raw or "").strip().strip("\"'")
        if not text or "://" in text:
            continue
        p = Path(text).expanduser()
        if not p.is_absolute():
            p = base / p
        hit = _repo_root_for_target(p)
        if hit is not None:
            return hit
    return project_root(base)
def session_start_locators(text: str) -> list[str]:
    """Backticked markdown paths SessionStart tells the agent to read."""
    found: list[str] = []
    for match in _LOCATOR.finditer(text or ""):
        path = _norm(match.group(1))
        if "/" in path and path not in found:
            found.append(path)
    return found
_OVERLAY_EXCUSE = _LazyPattern(
    r"no\s+\.chaos-engine overlay|no installed \.chaos-engine/tool\.py",
    re.IGNORECASE,
)
def retrieve_receipt_field(text: str) -> str | None:
    """Instruction-only hosts record `retrieve: used|skipped(reason)|exempt(harness)`.
    A missing-overlay skip is not a receipt. ``exempt(harness)`` is not one either
    when the same text excuses a missing overlay.
    """
    match = _RECEIPT_FIELD.search(text or "")
    if match is None:
        return None
    field = match.group(1)
    if _OVERLAY_EXCUSE.search(field):
        return None
    if field.casefold().startswith("exempt(") and _OVERLAY_EXCUSE.search(text or ""):
        return None
    return field
def _primary_worktree_root(project: Path) -> Path | None:
    dot_git = Path(project) / ".git"
    try:
        if not dot_git.is_file():
            return None
        first = dot_git.read_text(encoding="utf-8", errors="ignore").splitlines()[0].strip()
    except (OSError, IndexError):
        return None
    if not first.lower().startswith("gitdir:"):
        return None
    raw = first.split(":", 1)[1].strip()
    if not raw:
        return None
    gitdir = Path(raw)
    if not gitdir.is_absolute():
        gitdir = (Path(project) / gitdir).resolve()
    common_file = gitdir / "commondir"
    if common_file.is_file():
        try:
            rel = common_file.read_text(encoding="utf-8", errors="ignore").strip()
            common = Path(rel)
            if not common.is_absolute():
                common = (gitdir / common).resolve()
            return common.parent
        except OSError:
            return None
    if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
        return gitdir.parent.parent.parent
    return None
def _graph_json(project: Path) -> Path:
    configured = os.environ.get("CHAOS_ENGINE_GRAPHIFY_OUT")
    if configured:
        return Path(configured) / "graph.json"
    local = Path(project) / "graphify-out" / "graph.json"
    if local.is_file():
        return local
    primary = _primary_worktree_root(project)
    if primary is not None:
        primary_local = primary / "graphify-out" / "graph.json"
        if primary_local.is_file():
            return primary_local
    mod = _user_paths_rj()
    if mod is not None and hasattr(mod, "data_dir"):
        seen: set[str] = set()
        for root_cand in (Path(project), primary):
            if root_cand is None:
                continue
            try:
                key = os.path.normcase(str(root_cand.resolve()))
            except OSError:
                continue
            if key in seen:
                continue
            seen.add(key)
            digest = hashlib.sha256(key.encode()).hexdigest()[:12]
            cand = mod.data_dir() / "projects" / digest / "graphify-out" / "graph.json"
            if cand.is_file():
                return cand
    return local
def _node_path(node: object) -> str:
    if not isinstance(node, dict):
        return ""
    for key in ("source_file", "file", "path", "source"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""
def project_index_state(project: Path) -> str:
    """`ok`, `missing`, `corrupt`, or `no-project-index` when the graph holds only harness nodes."""
    graph = _graph_json(project)
    try:
        stat = graph.stat()
    except OSError:
        return "missing"
    stamp = [int(stat.st_mtime_ns), int(stat.st_size)]
    cached = _load_payload(project).get("indexState")
    if isinstance(cached, dict) and cached.get("stamp") == stamp and isinstance(cached.get("state"), str):
        return cached["state"]
    try:
        payload = json.loads(graph.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return "corrupt"
    if not isinstance(payload, dict):
        return "corrupt"
    nodes = payload.get("nodes")
    nodes = nodes if isinstance(nodes, list) else []
    state = NO_PROJECT_INDEX
    for node in nodes:
        path = _node_path(node)
        if path and not is_harness_path(path, project):
            state = "ok"
            break
    record = _load_payload(project)
    if record or receipt_path(project).parent.is_dir() or state == NO_PROJECT_INDEX:
        record["indexState"] = {"stamp": stamp, "state": state}
        record.setdefault("schemaVersion", 1)
        _write_payload(project, record)
    return state
def _record_no_project_index(project: Path) -> None:
    payload = _load_payload(project)
    outcomes = payload.get("outcomes")
    kept = [item for item in outcomes if isinstance(item, dict)] if isinstance(outcomes, list) else []
    if any(item.get("reason") == NO_PROJECT_INDEX for item in kept):
        return
    kept.append({"store": "graphify", "status": "skipped", "query": "", "reason": NO_PROJECT_INDEX})
    payload["outcomes"] = kept[-32:]
    payload.setdefault("schemaVersion", 1)
    payload.setdefault("citations", [])
    _write_payload(project, payload)
def _project_relative(project: Path, target: str) -> str:
    """Host reads pass absolute paths. The ledger stores repo-relative ones."""
    wanted = _norm(target)
    if not wanted:
        return ""
    roots = {_norm(str(Path(project))), _norm(str(Path(project).resolve()))}
    for root in roots:
        if root and (wanted == root or wanted.startswith(root + "/")):
            return wanted[len(root) :].lstrip("/")
    return wanted
def _instruction_markdown(wanted: str) -> bool:
    if not wanted.endswith(".md"):
        return False
    if wanted in _HOST_POINTERS:
        return True
    return any(marker in wanted for marker in _INSTRUCTION_MARKERS)
def extract_citations(text: str) -> list[str]:
    """Return repo-relative paths named by one store result."""
    found: list[str] = []
    for match in _PATH.finditer(text or ""):
        path = _norm(match.group(1))
        if "://" in path:
            continue
        if path.startswith(".") and not is_harness_path(path):
            continue
        found.append(path)
    for match in _SOURCE_LINE.finditer(text or ""):
        name = _norm(match.group(1).strip("`,;"))
        if name and "://" not in name:
            found.append(name)
    unique: list[str] = []
    for path in found:
        if path not in unique:
            unique.append(path)
    return unique[:CITATION_LIMIT]
_USER_PATHS_RJ_MOD: object | None = None
def _user_paths_rj():
    global _USER_PATHS_RJ_MOD
    if _USER_PATHS_RJ_MOD is not None:
        return _USER_PATHS_RJ_MOD
    import importlib.util
    for parent_idx in (1, 2):
        parents = Path(__file__).resolve().parents
        if parent_idx < len(parents):
            cand = parents[parent_idx] / "runtime" / "user_paths.py"
            if cand.is_file():
                mod = _ce_load_module("_ce_user_paths_rj", cand)
                _USER_PATHS_RJ_MOD = mod
                return mod
    return None
def _workspace_state_rj(project: Path) -> Path:
    mod = _user_paths_rj()
    if mod is not None:
        return mod.workspace_state_dir(Path(project))
    return Path(project) / ".chaos-engine-state"
def _rewrite_cli_rj(text: str, project: Path | None = None) -> str:
    mod = _user_paths_rj()
    if mod is not None and hasattr(mod, "rewrite_cli_paths"):
        return mod.rewrite_cli_paths(text, project=project)
    return text
def receipt_path(project: Path) -> Path:
    return _workspace_state_rj(project) / "retrieve-justification.json"
def load_citations(project: Path) -> list[str]:
    raw = _load_payload(project).get("citations")
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, str)]
HEAL_ARTIFACTS = frozenset({
    ".chaos-engine-state/heal-handoff.md",
    ".chaos-engine-state/doctor-failure.json",
    ".chaos-engine-state/install-trace.json",
    ".chaos-engine-state/install-console.log",
})
HEAL_ARTIFACT_CAP = 65536
ROUTER_SUFFIXES = (
    "skills/chaos-engine/SKILL.md",
    "chaos-engine/identity.md",
    ".chaos-engine/identity.md",
    "chaos-engine/bootstrap.py",
)
_FAIL_OPEN = frozenset({"degraded", "skipped"})
RETRIEVE_LEDGER_CORRUPT = (
    f"{RECEIPT_NAME} is corrupt. "
    "Remove the corrupt file so the harness can write a fresh one."
)
def _payload_is_corrupt(project: Path) -> bool:
    """True when the ledger file exists and is not a JSON object.
    A missing file is an empty ledger, not a corrupt one.
    """
    path = receipt_path(project)
    if not path.is_file():
        return False
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return True
    return not isinstance(payload, dict)
def corrupt_payload_reason(project: Path) -> str | None:
    if not _payload_is_corrupt(project):
        return None
    return RETRIEVE_LEDGER_CORRUPT
def _load_payload(project: Path) -> dict:
    path = receipt_path(project)
    if _payload_is_corrupt(project):
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}
def _write_payload(project: Path, payload: dict) -> None:
    """Atomically replace the ledger. A crash must not leave a partial JSON file.
    A corrupt file stays in place until it is removed. Replacing it here would
    drop the failure the gate just named.
    """
    if _payload_is_corrupt(project):
        return
    destination = receipt_path(project)
    destination.parent.mkdir(parents=True, exist_ok=True)
    import tempfile
    descriptor, temporary = tempfile.mkstemp(
        dir=destination.parent,
        prefix=".retrieve-justification.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        os.replace(temporary, destination)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise
def _citable(project: Path, path: str) -> bool:
    """#6179: only existing repository files enter the ledger (no tqdm or cache noise)."""
    wanted = _norm(path)
    if not wanted or wanted.startswith(("../", "/")) or ".." in wanted.split("/"):
        return False
    try:
        return (Path(project) / wanted).is_file()
    except OSError:
        return False
def _mindset_module():
    cached = getattr(_mindset_module, "module", None)
    if cached is not None:
        return cached
    import importlib.util
    mindset_path = _overlay_module("harness_mindset.py")
    module = _ce_load_module("chaos_engine_harness_mindset_cite", mindset_path)
    _mindset_module.module = module
    return module
def _note_cited_paths(project: Path, paths: list[str]) -> None:
    """Flip retrieve-usage cited when a ledger citation or a Read names that path."""
    wanted = [path for path in paths if path]
    if not wanted:
        return
    try:
        module = _mindset_module()
        if module is None:
            return
        for path in wanted:
            module.note_path_read(project, path)
    except (OSError, TypeError, ValueError, ImportError):
        return
def _retrieve_module():
    """Load retrieve.py for the shared Source-basename resolver."""
    cached = getattr(_retrieve_module, "module", None)
    if cached is not None:
        return cached
    import importlib.util
    retrieve_path = _overlay_module("retrieve.py")
    module = _ce_load_module("chaos_engine_retrieve_source_paths", retrieve_path)
    _retrieve_module.module = module
    return module
def _tracked_source_paths(project: Path, text: str) -> list[str]:
    """Repo paths for MemPalace ``Source:`` basenames that name one tracked file."""
    if "Source:" not in (text or ""):
        return []
    try:
        module = _retrieve_module()
        if module is None:
            return []
        hits = module._source_name_hits(Path(project), text)
    except (OSError, TypeError, ValueError, ImportError):
        return []
    paths: list[str] = []
    for hit in hits:
        if not isinstance(hit, dict) or not hit.get("path"):
            continue
        path = str(hit["path"])
        if path not in paths:
            paths.append(path)
    return paths
def _citable_citations(project: Path, text: str) -> list[str]:
    """Existing files named by the store text, with Source basenames resolved."""
    found = extract_citations(text)
    found.extend(_tracked_source_paths(project, text))
    fresh: list[str] = []
    for path in found:
        if path and path not in fresh and _citable(project, path):
            fresh.append(path)
    return fresh
def record_citations(project: Path, store: str, text: str, session_id: str | None = None) -> list[str]:
    """Append paths from a MemPalace or Graphify result. Other stores no-op."""
    return record_store_outcome(project, store, "used", "", text, session_id=session_id)
_SESSION_ENV_KEYS = (
    "CHAOS_ENGINE_SESSION_ID",
    "CODEX_THREAD_ID",
    "OPENCODE_SESSION_ID",
    "ANTIGRAVITY_CONVERSATION_ID",
)
def _session_key(session_id: str | None) -> str:
    """Hook session id, else host/harness session env var, else one anonymous key."""
    if not str(session_id or "").strip():
        for key in _SESSION_ENV_KEYS:
            if val := os.environ.get(key, "").strip():
                session_id = val
                break
    text = _scope_antigravity_env_session(str(session_id or "").strip())
    if not text:
        return _ANONYMOUS_SESSION
    if len(text) > 128:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]
        return f"{text[:95]}:{digest}"
    return text
def _live_sessions(payload: dict, now: float | None = None) -> dict:
    """Drop expired session rows. One session's retrieve does not outlive the TTL."""
    moment = time.time() if now is None else now
    raw = payload.get("sessions")
    if not isinstance(raw, dict):
        return {}
    kept: dict = {}
    for key, row in raw.items():
        if not isinstance(key, str) or not isinstance(row, dict):
            continue
        updated = row.get("updated")
        if isinstance(updated, (int, float)) and moment - float(updated) <= SESSION_TTL_SECONDS:
            kept[key] = row
    return kept
def _parent_session_candidates(
    session_id: str | None,
    *,
    is_subagent: bool = False,
    parent_session_id: str | None = None,
) -> list[str]:
    raw = str(session_id or "").strip()
    out: list[str] = []
    explicit = str(parent_session_id or "").strip()
    if explicit and explicit != raw and explicit not in out:
        out.append(explicit)
    if ":agent:" in raw:
        parent = raw.split(":agent:", 1)[0].strip()
        if parent and parent != raw and parent not in out:
            out.append(parent)
    if is_subagent or ":agent:" in raw:
        env_parent = os.environ.get("CHAOS_ENGINE_PARENT_SESSION_ID", "").strip()
        if env_parent and env_parent != raw and env_parent not in out:
            out.append(env_parent)
    return out
def _resolve_session_row(
    project: Path,
    session_id: str | None,
    *,
    is_subagent: bool = False,
    parent_session_id: str | None = None,
) -> dict | None:
    """Exact session row, parent subagent lineage row, or newest live row when blank."""
    sessions = _live_sessions(_load_payload(project))
    blank = session_id is None or not str(session_id).strip()
    if not blank:
        row = sessions.get(_session_key(session_id))
        if isinstance(row, dict) and row.get("retrieved"):
            return row
        first_parent: dict | None = None
        for parent_sid in _parent_session_candidates(session_id, is_subagent=is_subagent, parent_session_id=parent_session_id):
            parent_row = sessions.get(_session_key(parent_sid))
            if isinstance(parent_row, dict) and parent_row.get("retrieved"):
                return parent_row
            if first_parent is None and isinstance(parent_row, dict):
                first_parent = parent_row
        return row if isinstance(row, dict) else first_parent
    now = time.time()
    best: dict | None = None
    best_updated = -1.0
    for row in sessions.values():
        if not isinstance(row, dict):
            continue
        updated = row.get("updated")
        if not isinstance(updated, (int, float)):
            continue
        if now - float(updated) > _RECENT_SESSION_SECONDS:
            continue
        if float(updated) >= best_updated:
            best = row
            best_updated = float(updated)
    if best is not None:
        return best
    row = sessions.get(_session_key(session_id))
    return row if isinstance(row, dict) else None
def _apply_retrieved(sessions: dict, session_id: str | None) -> None:
    key = _session_key(session_id)
    row = dict(sessions.get(key) or {})
    row["retrieved"] = True
    row["retrieveOwed"] = False
    row["announce"] = False
    row["updated"] = time.time()
    sessions[key] = row
def _receipt_session(payload: dict, session_id: str | None) -> str:
    """Session a receipt clears: the PreToolUse await marker, else env, else anonymous."""
    if not str(session_id or "").strip():
        awaiting = payload.get("awaitingReceipt")
        if isinstance(awaiting, str) and awaiting.strip():
            return awaiting.strip()[:128]
    return _session_key(session_id)
def forget_denied_retrieve(project: Path, session_id: str | None, commands: tuple[str, ...]) -> None:
    """Drop awaitingReceipt after a denied retrieve. Leave retrieved: true alone."""
    attempted = False
    for command in commands:
        for segment in _pipeline_parts(command):
            if _retrieve_attempt(segment):
                attempted = True
                break
        if attempted:
            break
    if not attempted:
        return
    payload = _load_payload(project)
    if payload.get("awaitingReceipt") != _session_key(session_id):
        return
    payload.pop("awaitingReceipt", None)
    _write_payload(project, payload)
def _mark_awaiting_receipt(project: Path, session_id: str | None) -> None:
    """Remember which hook session is about to retrieve. Do not clear retrieveOwed yet."""
    payload = _load_payload(project)
    payload["awaitingReceipt"] = _session_key(session_id)
    payload.setdefault("schemaVersion", 1)
    _write_payload(project, payload)
def _mark_session(
    project: Path,
    session_id: str | None,
    *,
    owe: bool = False,
    retrieved: bool = False,
    nudge_shown: bool = False,
) -> None:
    """Record retrieveOwed or clear it. A retrieved session does not owe again."""
    now = time.time()
    payload = _load_payload(project)
    sessions = _live_sessions(payload, now)
    key = _session_key(session_id)
    row = dict(sessions.get(key) or {})
    if retrieved:
        row["retrieved"] = True
        row["retrieveOwed"] = False
        row["announce"] = False
    elif owe and not row.get("retrieved"):
        if not row.get("retrieveOwed"):
            row["announce"] = True
        row["retrieveOwed"] = True
    elif not nudge_shown:
        return
    if nudge_shown:
        row["nudgeShown"] = True
    row["updated"] = now
    sessions[key] = row
    payload["sessions"] = sessions
    payload.setdefault("schemaVersion", 1)
    _write_payload(project, payload)
def note_retrieve_demanded(project: Path, session_id: str | None) -> None:
    """Remember that Stop already asked this project session for a retrieve.
    The mark lives on the project ledger. A shared temp session id from
    another checkout must not hide this project's debt.
    """
    payload = _load_payload(project)
    sessions = _live_sessions(payload)
    key = _session_key(session_id)
    row = dict(sessions.get(key) or {})
    row["retrieveDemanded"] = True
    row["updated"] = time.time()
    sessions[key] = row
    payload["sessions"] = sessions
    payload.setdefault("schemaVersion", 1)
    _write_payload(project, payload)
def note_retrieve_blocked(project: Path, session_id: str | None) -> None:
    """Remember that this guard denied the project retrieve command.
    A later Stop does not ask for that command again. ``retrieved`` stays false.
    """
    payload = _load_payload(project)
    sessions = _live_sessions(payload)
    key = _session_key(session_id)
    row = dict(sessions.get(key) or {})
    if row.get("retrieved"):
        return
    row["retrieveBlocked"] = True
    row["updated"] = time.time()
    sessions[key] = row
    payload["sessions"] = sessions
    payload.setdefault("schemaVersion", 1)
    _write_payload(project, payload)
def retrieve_blocked(project: Path, session_id: str | None) -> bool:
    """True when this guard denied the project retrieve and it has not been paid."""
    sessions = _live_sessions(_load_payload(project))
    row = sessions.get(_session_key(session_id))
    return isinstance(row, dict) and bool(row.get("retrieveBlocked")) and not row.get("retrieved")
def record_cross_repo(workspace_root: Path, target_repo: Path, session_id: str | None = None, *, mutated: bool = False) -> None:
    """Link a sibling repository touched during this session to *workspace_root*'s ledger (#905)."""
    try:
        ws_resolved = Path(workspace_root).resolve()
        target_resolved = Path(target_repo).resolve()
    except OSError:
        return
    if ws_resolved == target_resolved:
        return
    now = time.time()
    payload = _load_payload(ws_resolved)
    sessions = _live_sessions(payload, now)
    key = _session_key(session_id)
    row = dict(sessions.get(key) or {})
    existing = [str(item) for item in (row.get("crossRepos") or []) if isinstance(item, str) and item.strip()]
    target_str = str(target_resolved)
    if target_str not in existing:
        existing.append(target_str)
    row["crossRepos"] = existing[-16:]
    if mutated:
        muts = [str(x) for x in (row.get("mutatedCrossRepos") or []) if isinstance(x, str) and x.strip()]
        if target_str not in muts: muts.append(target_str)
        row["mutatedCrossRepos"] = muts[-16:]
    row["updated"] = now
    sessions[key] = row
    payload["sessions"] = sessions
    payload.setdefault("schemaVersion", 1)
    _write_payload(ws_resolved, payload)
def _single_project_retrieve_gap(project: Path, session_id: str) -> str | None:
    corrupt = corrupt_payload_reason(project)
    if corrupt:
        return corrupt
    sessions = _live_sessions(_load_payload(project))
    row = sessions.get(_session_key(session_id))
    if not isinstance(row, dict) or row.get("retrieved") or not row.get("retrieveOwed"):
        return None
    if row.get("retrieveBlocked") or row.get("retrieveDemanded"):
        return None
    return _rewrite_cli_rj(RETRIEVE_COMMAND, project)
def session_retrieve_gap(project: Path, session_id: str) -> str | None:
    """Retrieve command while this session owes one, else None.
    No broad search means ``retrieveOwed`` is absent, so Stop does not ask.
    A denied project retrieve clears the ask until a later successful retrieve.
    Invalid JSON or a non-object denies Stop. A missing file does not.
    Checks both *project* and any recorded sibling ``crossRepos`` (#905).
    """
    direct = _single_project_retrieve_gap(project, session_id)
    if direct:
        return direct
    sessions = _live_sessions(_load_payload(project))
    row = sessions.get(_session_key(session_id))
    if isinstance(row, dict):
        for raw_repo in row.get("crossRepos") or ():
            if not isinstance(raw_repo, str) or not raw_repo.strip():
                continue
            repo_path = Path(raw_repo)
            if not repo_path.is_dir():
                continue
            try:
                from runtime import user_paths as _up_rj
                if _up_rj.is_user_payload_root(repo_path):
                    continue
            except Exception:
                rp = repo_path.resolve()
                if (
                    rp.name not in {".chaos-engine", "harness"}
                    and rp.parent.name == "payload"
                    and (rp / "tool.py").is_file()
                    and (rp / "install.py").is_file()
                ):
                    continue
            if raw_repo not in set(row.get("mutatedCrossRepos") or ()) and not _cross_repo_mutated(repo_path):
                continue
            gap = _single_project_retrieve_gap(repo_path, session_id)
            if gap:
                return f"{gap} --repo {repo_path}"
    return None
def retrieved_since(project: Path, since: float) -> bool:
    """True when any live session recorded a retrieve at or after `since` (bot and CLI share it)."""
    sessions = _live_sessions(_load_payload(project))
    return any(
        isinstance(row, dict) and row.get("retrieved") and float(row.get("updated") or 0) >= since
        for row in sessions.values()
    )
def broad_search_context(project: Path, session_id: str | None) -> str | None:
    """One non-blocking line for the first broad search in this session."""
    if not receipt_path(project).is_file():
        return None
    now = time.time()
    with _rj_lock(project):
        payload = _load_payload(project)
        sessions = _live_sessions(payload, now)
        key = _session_key(session_id)
        row = sessions.get(key)
        if not isinstance(row, dict) or not row.get("announce"):
            return None
        row = dict(row)
        row["announce"] = False
        row["updated"] = now
        sessions[key] = row
        payload["sessions"] = sessions
        payload.setdefault("schemaVersion", 1)
        _write_payload(project, payload)
    return _rewrite_cli_rj(BROAD_SEARCH_NOTE, project)
@contextlib.contextmanager
def _rj_lock(project: Path):
    lp = receipt_path(project).with_suffix(".lock")
    lp.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lp), os.O_CREAT | os.O_RDWR | (0 if os.name == "nt" else getattr(os, "O_NOFOLLOW", 0)), 0o600)
    with os.fdopen(fd, "a+b") as fh:
        if os.name == "nt":
            import msvcrt as _m
            fh.seek(0, 2)
            if not fh.tell(): fh.write(b"\0"); fh.flush()
            locked = False
            for _ in range(50):
                fh.seek(0)
                try: _m.locking(fh.fileno(), _m.LK_NBLCK, 1); locked = True; break
                except OSError: time.sleep(0.02)
            if not locked:
                raise TimeoutError(f"retrieve-justification lock timeout: {lp}")
            try: yield
            finally:
                with contextlib.suppress(OSError): fh.seek(0); _m.locking(fh.fileno(), _m.LK_UNLCK, 1)
        else:
            import fcntl as _f
            _f.flock(fh.fileno(), _f.LOCK_EX)
            try: yield
            finally:
                with contextlib.suppress(OSError): _f.flock(fh.fileno(), _f.LOCK_UN)
def record_store_outcome(
    project: Path,
    store: str,
    status: str,
    query: str,
    text: str = "",
    reason: str = "",
    session_id: str | None = None,
) -> list[str]:
    """Record a store attempt. used, skipped, and degraded clear that session's owed flag."""
    chosen = str(store or "").casefold()
    if chosen not in STORES:
        return []
    with _rj_lock(project):
        payload_in = _load_payload(project)
        citations = payload_in.get("citations")
        current = [item for item in citations if isinstance(item, str)] if isinstance(citations, list) else []
        fresh = _citable_citations(project, text) if status == "used" else []
        for path in fresh:
            if path not in current:
                current.append(path)
        current = current[-CITATION_LIMIT:]
        outcomes = payload_in.get("outcomes")
        kept = [item for item in outcomes if isinstance(item, dict)] if isinstance(outcomes, list) else []
        if status == "used":
            kept = [item for item in kept if not (isinstance(item, dict) and item.get("store") == chosen and item.get("status") == "degraded")]
        if status in _FAIL_OPEN:
            outcome = {"store": chosen, "status": status, "query": str(query or "")[:500]}
            if reason:
                outcome["reason"] = str(reason)[:120]
            kept.append(outcome)
            kept = kept[-32:]
        sessions = _live_sessions(payload_in)
        clears = status in {"used", "skipped", "degraded"}
        if clears:
            _apply_retrieved(sessions, _receipt_session(payload_in, session_id))
        payload = {"schemaVersion": 1, "store": chosen, "citations": current, "outcomes": kept, "sessions": sessions}
        if not clears and isinstance(payload_in.get("awaitingReceipt"), str):
            payload["awaitingReceipt"] = payload_in["awaitingReceipt"]
        previous = payload_in.get("indexState")
        if isinstance(previous, dict):
            payload["indexState"] = previous
        _write_payload(project, payload)
        _note_cited_paths(project, fresh)
        return fresh
def clear_backend_mismatch(project: Path) -> None:
    """Forget a recorded MemPalace backend mismatch so the next retrieve re-probes (#6212)."""
    with _rj_lock(project):
        payload = _load_payload(project)
        outcomes = payload.get("outcomes")
        if not isinstance(outcomes, list):
            return
        payload["outcomes"] = [item for item in outcomes if not (isinstance(item, dict) and item.get("store") == "mempalace" and item.get("reason") == "backend-mismatch")]
        _write_payload(project, payload)
def backend_mismatch_recorded(project: Path) -> bool:
    """True when MemPalace backend-mismatch was already recorded for this project."""
    outcomes = _load_payload(project).get("outcomes")
    if not isinstance(outcomes, list):
        return False
    for item in outcomes:
        if not isinstance(item, dict):
            continue
        if item.get("store") != "mempalace" or item.get("status") != "degraded":
            continue
        if item.get("reason") == "backend-mismatch":
            return True
    return False
def _allowlisted(project: Path, target: str) -> bool:
    """Router files, named memory topics, and small heal artifacts need no citation."""
    wanted = _norm(target)
    if not wanted:
        return False
    if wanted.endswith(ROUTER_SUFFIXES) or wanted in ROUTER_SUFFIXES:
        return True
    if _instruction_markdown(wanted):
        return True
    lowered = wanted.casefold()
    if "/memory-v2/" in f"/{lowered}" and "/topics/" in f"/{lowered}" and lowered.endswith(".md"):
        return True
    if wanted not in HEAL_ARTIFACTS and not any(wanted.endswith("/" + name) for name in HEAL_ARTIFACTS):
        return False
    relative = wanted if wanted in HEAL_ARTIFACTS else next(
        name for name in HEAL_ARTIFACTS if wanted.endswith("/" + name)
    )
    candidate = Path(project) / relative
    try:
        if candidate.is_symlink() or not candidate.is_file():
            return True
        return candidate.stat().st_size <= HEAL_ARTIFACT_CAP
    except OSError:
        return True
def _prefix_allowed(project: Path, target: str) -> bool:
    """A cited file unlocks its directory for the rest of this ledger."""
    wanted = _norm(target)
    if not wanted or wanted.endswith("/"):
        return False
    for citation in load_citations(project):
        cited = _norm(citation)
        if "/" not in cited:
            continue
        prefix = cited.rsplit("/", 1)[0] + "/"
        if wanted.startswith(prefix):
            return True
    return False
def _path_named_in_query(target: str, query: str) -> bool:
    wanted = _norm(target)
    if not wanted:
        return False
    text = _norm(query)
    if wanted in text:
        return True
    base = wanted.rsplit("/", 1)[-1]
    return bool(base) and base in query.replace("\\", "/").split()
def _fail_open(project: Path, target: str) -> bool:
    outcomes = _load_payload(project).get("outcomes")
    if not isinstance(outcomes, list):
        return False
    for item in outcomes:
        if not isinstance(item, dict) or item.get("status") not in _FAIL_OPEN:
            continue
        if _path_named_in_query(target, str(item.get("query") or "")):
            return True
    return False
def _oversize_heal_artifact(project: Path, relative: str) -> bool:
    """#6219: harness exemption never covers a heal artifact above the read cap."""
    if relative not in HEAL_ARTIFACTS:
        return False
    candidate = Path(project) / relative
    try:
        return candidate.is_file() and not candidate.is_symlink() and candidate.stat().st_size > HEAL_ARTIFACT_CAP
    except OSError:
        return False
def read_allowed(project: Path, target: str) -> bool:
    """True when this path may be read without another store round trip."""
    relative = _project_relative(project, target)
    if is_harness_path(relative) and not _oversize_heal_artifact(project, relative):
        return True
    return (
        _allowlisted(project, relative)
        or cites(project, relative)
        or _prefix_allowed(project, relative)
        or _fail_open(project, relative)
        or _no_project_index(project)
    )
def _no_project_index(project: Path) -> bool:
    if project_index_state(project) != NO_PROJECT_INDEX:
        return False
    _record_no_project_index(project)
    return True
def cites(project: Path, target: str) -> bool:
    """True when a recorded check names this file or its basename-only hit."""
    wanted = _norm(target)
    if not wanted:
        return False
    base = wanted.rsplit("/", 1)[-1]
    for citation in load_citations(project):
        cited = _norm(citation)
        if not cited:
            continue
        if wanted == cited or wanted.endswith("/" + cited) or cited.endswith("/" + wanted):
            return True
        if "/" not in cited and cited == base:
            return True
    return False
def _command_head(tokens: list[str]) -> tuple[str, list[str]]:
    index = 0
    while index < len(tokens):
        item = tokens[index]
        if "=" in item and not item.startswith("-") and index == 0:
            index += 1
            continue
        head = item.replace("\\", "/").rsplit("/", 1)[-1].casefold()
        return head, tokens[index + 1 :]
    return "", []
def _segments_with_separators(command: str) -> list[tuple[str, str]]:
    """Split on &&, ||, ;, and newlines outside quotes, keeping the preceding separator."""
    parts: list[tuple[str, str]] = []
    buf: list[str] = []
    quote = ""
    pending_sep = ""
    index = 0
    text = command or ""
    while index < len(text):
        character = text[index]
        if quote:
            buf.append(character)
            if character == quote and text[index - 1] != "\\":
                quote = ""
            index += 1
            continue
        if character in {"'", '"'}:
            quote = character
            buf.append(character)
            index += 1
            continue
        if character == "\\" and index + 1 < len(text) and text[index + 1] == "\n":
            index += 2
            continue
        if text.startswith("&&", index) or text.startswith("||", index):
            sep = text[index : index + 2]
            part = "".join(buf).strip()
            if part:
                parts.append((part, pending_sep))
            buf = []
            pending_sep = sep
            index += 2
            continue
        if character in {";", "\n"}:
            part = "".join(buf).strip()
            if part:
                parts.append((part, pending_sep))
            buf = []
            pending_sep = character
            index += 1
            continue
        buf.append(character)
        index += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append((tail, pending_sep))
    return parts
def _segments(command: str) -> list[str]:
    """Split on &&, ||, ;, and newlines outside quotes. A quoted separator stays put.
    A backslash-newline is a shell continuation, not a split. ``_shell_block``
    removes a python heredoc body before this split, so that program stays one
    program and the shell around it is still scanned.
    """
    return [part for part, _sep in _segments_with_separators(command)]
def _checkout_root(path: Path) -> Path | None:
    """Nearest parent that is a ChaosEngine checkout, or None for scratch dirs."""
    current = path if path.is_dir() else path.parent
    for candidate in (current, *current.parents):
        if (candidate / "installer" / "install.py").is_file() or (
            candidate / ".chaos-engine" / "install.py"
        ).is_file():
            return candidate
        if candidate.parent == candidate:
            break
    return None
def _unquote(raw: str) -> str:
    """Strip one matching pair of quotes from a shell token."""
    text = (raw or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        return text[1:-1]
    return text
def _read_operand(token: str) -> str | None:
    """Path this token opens, or None when it is not a file-read operand.
    Output redirects (``>/dev/null``, ``2>&1``, ``2>/dev/null``) and fd copies
    are not checkout paths. ``<file`` opens file. A bare ``<`` is only the
    operator; the next token stays the path.
    """
    text = _unquote(token)
    if not text or text.startswith("<<") or re.fullmatch(r"\d*<&.*", text):
        return None
    if re.fullmatch(r"(?:&>>?|\d*>&|\d*>>?|\d*>\|).*", text):
        return None
    attached = re.fullmatch(r"\d*<(.*)", text)
    if attached:
        return attached.group(1) or None
    return text
_LOCAL_FILE_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]"})
def _file_url_path(text: str) -> str | None:
    """Local path from ``file://``, or None for http(s) and remote file hosts."""
    if not text.casefold().startswith("file:"):
        return None
    rest = text[5:]
    if rest.startswith("///"):
        return rest[2:]
    if rest.startswith("//"):
        host, separator, tail = rest[2:].partition("/")
        if separator and host.casefold() in _LOCAL_FILE_HOSTS:
            return "/" + tail
        return None
    return rest if rest.startswith("/") else None
def _resolved_absolute(text: str) -> Path | None:
    """Absolute local path, or None when the token is relative or a remote URL."""
    if "://" in text and _file_url_path(text) is None:
        return None
    expanded = _expand_local_path(_file_url_path(text) or text)
    candidate = Path(expanded) if expanded else None
    if candidate is None or not candidate.is_absolute():
        return None
    try:
        return candidate.resolve()
    except OSError:
        return candidate
def exploratory_project_path(project: Path, raw: str) -> bool:
    """True when a shell or tool path is a read of this checkout or another one."""
    return _exploratory_project_path_impl(project, raw)
def _git_common_dir(path: Path) -> str | None:
    start = path if path.is_dir() else path.parent
    try:
        proc = subprocess.run(  # nosec B603 B607 - fixed git argv
            ["git", "-C", str(start), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True,
            text=True,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None
def _worktree_relative(project: Path, candidate: Path) -> str | None:
    """Repo-relative path when ``candidate`` is another worktree of ``project``."""
    try:
        candidate = candidate.resolve()
    except OSError:
        return None
    project_common = _git_common_dir(Path(project))
    other_common = _git_common_dir(candidate)
    if not project_common or project_common != other_common:
        return None
    try:
        top = subprocess.run(  # nosec B603 B607 - fixed git argv
            ["git", "-C", str(candidate if candidate.is_dir() else candidate.parent), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if top.returncode != 0 or not top.stdout.strip():
        return None
    try:
        return candidate.relative_to(Path(top.stdout.strip()).resolve()).as_posix()
    except ValueError:
        return None
def _ledger_path(project: Path, raw: str) -> str:
    """Checkout-relative path so harness exemptions apply in linked worktrees."""
    text = _unquote(raw)
    local = _file_url_path(text) or text
    candidate = Path(local)
    if not candidate.is_absolute():
        shared = _worktree_relative(project, (Path(project) / candidate))
        if shared:
            return shared
        return _norm(local)
    resolved = _resolved_absolute(text)
    if resolved is None:
        return _norm(local)
    try:
        root = Path(project).resolve()
    except OSError:
        return _norm(str(resolved))
    if resolved == root or root in resolved.parents:
        return _project_relative(project, str(resolved))
    checkout = _checkout_root(resolved)
    if checkout is None:
        return _norm(str(resolved))
    try:
        return resolved.relative_to(checkout.resolve()).as_posix()
    except ValueError:
        return _norm(str(resolved))
def _cheap_named_files(project: Path, paths: list[str]) -> bool:
    """One named file is a cheap read. A directory, glob, or oversized heal log is not.
    A store query costs more tokens than opening the file the task already named.
    Broad search stays gated. This matches the Read tool and ``rg`` on one file.
    """
    exploratory = [path for path in paths if exploratory_project_path(project, path)]
    if len(exploratory) != 1:
        return False
    for raw in exploratory:
        relative = _ledger_path(project, raw)
        if _oversize_heal_artifact(project, relative):
            return False
        if not _looks_like_file(project, raw):
            return False
    return True
def _ungated(project: Path, paths: list[str]) -> bool:
    """True when an exploratory project path is not yet on the citation ledger."""
    gated = [_ledger_path(project, path) for path in paths if exploratory_project_path(project, path)]
    return bool(gated) and not all(read_allowed(project, path) for path in gated)
def _shell_read_paths(text: str) -> list[str]:
    """Slash paths, including `.chaos-engine/...`, that a shell command can open."""
    found: list[str] = []
    for match in _SHELL_PATH.finditer(text or ""):
        path = _norm(match.group(1))
        if "://" in path or path.startswith(".."):
            continue
        if path not in found:
            found.append(path)
    return found
def _is_store_segment(segment: str) -> bool:
    try:
        import shlex
        tokens = shlex.split(segment, posix=True)
    except ValueError:
        return False
    head, arguments = _command_head(tokens)
    if head in _STORE_HEADS:
        return True
    if head not in _PY:
        return False
    if "-c" in arguments or "-" in arguments:
        return False
    scripts = [item.replace("\\", "/").casefold() for item in arguments]
    joined = " ".join(scripts)
    if any(item.endswith("tool.py") for item in scripts) and any(
        name in scripts for name in ("mempalace", "graphify", "retrieve", "--help", "-h")
    ):
        return True
    if any(item.endswith("retrieve.py") for item in scripts):
        return True
    if "knowledge_stores.py" in joined and any(
        name in scripts for name in ("search", "--help", "-h")
    ):
        return True
    return False
def _paths_in_segment(segment: str) -> list[str]:
    _head, arguments = _command_head(_tokens_no_out_redir(segment))
    paths: list[str] = []
    for item in arguments:
        if item.startswith("-"):
            continue
        text = _read_operand(item)
        if text and ("/" in text or "." in text):
            paths.append(text)
    return paths
def _only_store_scripts(paths: list[str]) -> bool:
    scripts = ("tool.py", "retrieve.py", "knowledge_stores.py")
    return bool(paths) and all(path.endswith(scripts) for path in paths)
def _tokens(segment: str) -> list[str]:
    try:
        import shlex
        return shlex.split(segment, posix=True)
    except ValueError:
        return []
def segment_kind(segment: str) -> str:
    """`store`, `run` (executing a script is not reading it), `read`, or `other`."""
    if _is_store_segment(segment):
        return "store"
    tokens = _tokens(segment)
    head, arguments = _command_head(tokens)
    if head in _PY:
        if "-c" in arguments or "-" in arguments:  # #6219: stdin/heredoc scripts read too
            return "read"
        if "-m" in arguments:
            return "run"
        return "run" if any(item.endswith(".py") for item in arguments if not item.startswith("-")) else "other"
    if head in _RUNNERS:
        return "run"
    if head in _FILE_HEADS:
        return "read"
    if not tokens and "python" in segment.casefold() and " -c" in segment:
        return "read"
    return "other"
def _pipeline_parts(command: str) -> list[str]:
    parts: list[str] = []
    for segment in _segments(command):
        parts.extend(piece.strip() for piece in re.split(r"(?<!\|)\|(?!\|)", segment) if piece.strip())
    return parts
def _long_option_operand(arguments: list[str], index: int) -> tuple[str | None, str, int]:
    """Return inline value, flag name, and the index of the next argument."""
    token = arguments[index]
    if token.startswith("--") and "=" in token:
        name, inline = token.split("=", 1)
        return inline, name, index + 1
    return None, token, index + 1
def _sed_filter_files(arguments: list[str]) -> list[str]:
    """Sed file operands. A script from -e, -f, or the first program is not a path."""
    files: list[str] = []
    index = 0
    saw_script = False
    while index < len(arguments):
        inline, name, nxt = _long_option_operand(arguments, index)
        if name in {"-f", "--file"}:
            saw_script = True
            operand = inline if inline is not None else (arguments[nxt] if nxt < len(arguments) else "")
            if operand:
                files.append(_read_operand(operand) or operand)
            index = nxt + (0 if inline is not None or nxt >= len(arguments) else 1)
            continue
        if name in {"-e", "--expression"}:
            saw_script = True
            index = nxt + (0 if inline is not None or nxt >= len(arguments) else 1)
            continue
        if name.startswith("-"):
            index = nxt
            continue
        text = _read_operand(name) or ""
        program = (
            not saw_script
            and bool(text)
            and (_SED_PROGRAM.match(text) is not None or text.startswith("/") or text[:1].isdigit())
        )
        if program:
            saw_script = True
        elif _operand_has_path_chars(name):
            files.append(text)
        index = nxt
    return files
def _awk_filter_files(arguments: list[str]) -> list[str]:
    """Awk file operands. The program and -F/-v values are not checkout paths."""
    files: list[str] = []
    index = 0
    saw_script = False
    seen_positional = False
    while index < len(arguments):
        inline, name, nxt = _long_option_operand(arguments, index)
        if name in {"-f", "--file"}:
            saw_script = True
            operand = inline if inline is not None else (arguments[nxt] if nxt < len(arguments) else "")
            if operand:
                files.append(_read_operand(operand) or operand)
            index = nxt + (0 if inline is not None or nxt >= len(arguments) else 1)
            continue
        if name in {"-F", "-v", "--field-separator", "--assign"}:
            index = nxt + (0 if inline is not None or nxt >= len(arguments) else 1)
            continue
        if name.startswith("-"):
            index = nxt
            continue
        if not saw_script and not seen_positional:
            index = nxt
            seen_positional = True
            continue
        if _operand_has_path_chars(name):
            files.append(_read_operand(name) or name)
        index = nxt
    return files
def _stdin_filter_files(head: str, arguments: list[str]) -> list[str]:
    """File operands of a stdin filter. Programs, flags, and output redirect targets are not checkout paths."""
    if head in {"tr", "cut"}:
        return []
    if head == "sed":
        return _sed_filter_files(arguments)
    if head == "awk":
        return _awk_filter_files(arguments)
    return [
        _read_operand(token) or token
        for token in arguments
        if _operand_has_path_chars(token)
    ]
def _git_read_only(arguments: list[str]) -> bool:
    for arg in arguments:
        if arg.startswith("-"):
            continue
        return arg in _READ_ONLY_GIT_SUBCMDS
    return False
def _jq_reads_many_checkout_files(project: Path, arguments: list[str]) -> bool:
    files = [
        text
        for token in arguments
        if (text := _read_operand(token))
        and not text.startswith("-")
        and exploratory_project_path(project, text)
        and (_operand_has_path_chars(token) or "." in text or "/" in text)
    ]
    return len(files) > 1
def _resolve_cwd_path(cwd: Path | None, raw: str) -> str:
    """Resolve a relative operand against *cwd*, leaving absolute paths, ~, and URLs safe."""
    text = _unquote(raw)
    if not text or ("://" in text and _file_url_path(text) is None):
        return raw
    if (expanded := _expand_local_path(text)) != text:
        return expanded
    if cwd is None or _file_url_path(text) is not None or _is_windows_drive_path(text) or Path(text).is_absolute():
        return raw
    return os.path.abspath(str(Path(cwd) / text)) + ("/" if text.endswith("/") else "")
def _read_segment_block(project: Path, segment: str, cwd: Path | None = None) -> bool:
    head, arguments = _command_head(_tokens_no_out_redir(segment))
    if head in _ALWAYS_ALLOWED_SHELL_HEADS and not (
        head == "jq" and _jq_reads_many_checkout_files(project, arguments)
    ):
        return False
    if head == "git" and _git_read_only(arguments):
        return False
    if head in _STDIN_FILTERS and not _stdin_filter_files(head, arguments):
        return False
    if head in _PY or not head:
        paths = _shell_read_paths(segment)
    elif head in _STDIN_FILTERS:
        paths = _stdin_filter_files(head, arguments)
    else:
        paths = _paths_in_segment(segment)
    if cwd is not None:
        paths = [_resolve_cwd_path(cwd, path) for path in paths]
    if _cheap_named_files(project, paths) and not _FIND_OPEN.search(segment):
        return False
    if head in _PY or not head:
        return _ungated(project, paths)
    if _ungated(project, paths):
        return True
    if paths:
        return False
    if head in _SEARCH_HEADS:
        if cwd is not None and not exploratory_project_path(project, str(cwd)):
            return False
        return not _no_project_index(project)
    return False
_PY_HEREDOC = _LazyPattern(
    r"(?:^|[\s;&|(/\\])(?:py3?|python\d*(?:\.\d+)*)(?:\.exe)?\s+-\s*<<"
)
_HEREDOC_DELIM = _LazyPattern(r"\s*(?:'([^'\n]+)'|\"([^\"\n]+)\"|([A-Za-z_]\w*))")
_GLOB_FLAGS = frozenset({"-g", "--glob", "--include", "-G"})
_FIND_OPEN = _LazyPattern(r"(?:^|\s)-(?:execdir|exec|okdir|ok)\b")
def _looks_like_file(project: Path, raw: str) -> bool:
    """True for one file, a harness path, or a path outside the checkout."""
    text = _unquote(raw)
    if not text or text.endswith("/") or any(character in text for character in "*?["):
        return False
    if not exploratory_project_path(project, text):
        return True
    relative = _ledger_path(project, text)
    if is_harness_path(relative, project) and not _oversize_heal_artifact(project, relative):
        return True
    candidate = Path(text)
    if not candidate.is_absolute():
        candidate = Path(project) / text
    try:
        if candidate.is_dir():
            return False
        if candidate.is_file():
            return True
    except OSError:
        return bool(Path(text).suffix)
    return bool(Path(text).suffix)
def _search_path_owes(project: Path, raw: str, cwd: Path | None = None) -> bool:
    """True when this path makes a search broad (project directory, glob, or missing non-file)."""
    text = _resolve_cwd_path(cwd, _unquote(raw))
    if not text or not exploratory_project_path(project, text):
        return False
    relative = _ledger_path(project, text)
    if is_harness_path(relative, project) and not _oversize_heal_artifact(project, relative):
        return False
    return not _looks_like_file(project, text)
def _has_glob(tool_input: dict) -> bool:
    for key in ("glob", "glob_pattern", "include"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            return True
    return False
def _index_allows_without_retrieve(project: Path, paths: list[str], cwd: Path | None = None) -> bool:
    """A graph with no project nodes fails open and records skipped(no-project-index)."""
    probes = [_resolve_cwd_path(cwd, raw) for raw in paths] if paths else [str(cwd or ".")]
    project_paths = []
    for raw in probes:
        if not exploratory_project_path(project, raw):
            continue
        relative = _ledger_path(project, raw)
        if is_harness_path(relative, project) and not _oversize_heal_artifact(project, relative):
            continue
        project_paths.append(raw)
    if not project_paths:
        return False
    return _no_project_index(project)
def _tool_search_owes(project: Path, tool_name: str, tool_input: dict) -> bool:
    """Grep/Glob with no file, a directory, or a glob can dump more than a receipt."""
    if tool_name not in {"Grep", "Glob"}:
        return False
    paths = _input_paths(tool_input)
    if not paths:
        return True
    if any(_search_path_owes(project, path) for path in paths):
        return True
    return _has_glob(tool_input) and not all(_looks_like_file(project, path) for path in paths)
def _positionals(arguments: list[str]) -> tuple[list[str], bool]:
    found: list[str] = []
    globbed = False
    index = 0
    while index < len(arguments):
        item = arguments[index]
        if item in _GLOB_FLAGS:
            globbed = True
            index += 2 if index + 1 < len(arguments) else 1
            continue
        if item.startswith("--glob=") or item.startswith("--include="):
            globbed = True
            index += 1
            continue
        if item == "--":
            found.extend(
                argument
                for argument in arguments[index + 1 :]
                if _read_operand(argument) == _unquote(argument)
            )
            break
        if _read_operand(item) != _unquote(item):
            index += 1
            continue
        if item.startswith("-"):
            index += 1
            continue
        found.append(item)
        index += 1
    return found, globbed
