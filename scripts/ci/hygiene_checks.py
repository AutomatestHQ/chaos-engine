"""Cohesive pure-stdlib checks imported and re-exported by check_repo_hygiene.py."""

from __future__ import annotations

import ast
import hashlib
import os
import re
import subprocess
from pathlib import Path

_IMPORT_SKIP = frozenset(
    {
        "__future__", "argparse", "ast", "collections", "contextlib", "copy",
        "dataclasses", "datetime", "enum", "functools", "hashlib", "html",
        "importlib", "io", "itertools", "json", "math", "os", "pathlib",
        "platform", "re", "shlex", "shutil", "stat", "string", "sys",
        "tempfile", "textwrap", "time", "tomllib", "typing", "unittest",
        "urllib", "uuid", "warnings", "zipfile", "pytest", "yaml",
    }
)
# Local store prefixes (.memory/, .mempalace/), user-scope state (.chaos-engine-user/),
# and runtime state (.chaos-engine-state/) are excluded during untracked census.
_HOST_PREFIXES = (
    ".grok/", ".memory/", ".mempalace/", ".chaos-engine-user/", ".chaos-engine-state/",
    ".agents/", ".claude/", ".codex/", ".cursor/", ".gemini/", ".opencode/",
)
PROSE_SKIP = ("link", "frontmatter", "budget", "route", "hygiene")
_BLOCK_MARK = re.compile(r"^([>|])([+-]?)$")

def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()

def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""

def prose_pin_files(root: Path) -> list[str]:
    """Tests that only open Markdown and assert an English sentence."""
    root = Path(root)
    tests = root / "tests"
    if not tests.is_dir():
        return []
    flagged: list[str] = []
    for path in sorted(tests.rglob("*.py")):
        if not path.is_file():
            continue
        relative = _relative(root, path)
        if any(token in relative for token in PROSE_SKIP):
            continue
        text = _read(path)
        if executes_harness(text):
            continue
        if _markdown_prose_pin(text):
            flagged.append(relative)
    return flagged

def executes_harness(text: str) -> bool:
    """True when the test source runs a harness module, CLI, or hook."""
    if re.search(r"(?m)^\s*(?:import\s+subprocess\b|from\s+subprocess\b)", text):
        return True
    if re.search(r"(?<![\w.])subprocess\s*\.", text):
        return True
    if re.search(r"(?m)^\s*(?:import|from)\s+(?:runtime|hooks|rules)\b", text):
        return True
    if (
        "spec_from_file_location" in text
        or "run_path" in text
        or "runpy" in text
        or "import_module" in text
    ):
        return True
    if re.search(r"(?:runtime|hooks|rules)/[A-Za-z_]", text) or "tool.py" in text:
        return True
    for match in re.finditer(r"(?m)^\s*(?:import|from)\s+([A-Za-z_][\w.]*)", text):
        if match.group(1).split(".", 1)[0] not in _IMPORT_SKIP:
            return True
    return False

def markdown_prose_counts(root: Path) -> tuple[int, int]:
    """English Markdown asserts, then every assert, under tests/."""
    root = Path(root)
    tests = root / "tests"
    prose = 0
    total = 0
    if not tests.is_dir():
        return 0, 0
    for path in tests.rglob("*.py"):
        if not path.is_file():
            continue
        text = _read(path)
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not _is_assertion(node):
                continue
            total += 1
            if _assertion_is_markdown_prose(node, text):
                prose += 1
    return prose, total

def _markdown_prose_pin(text: str) -> bool:
    if not _reads_markdown(text):
        return False
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return False
    return any(
        _is_assertion(node) and any(_english_prose(value) for value in _string_consts(node))
        for node in ast.walk(tree)
    )

def _reads_markdown(text: str) -> bool:
    for match in re.finditer(r"read_text|\bopen\s*\(", text):
        window = text[max(0, match.start() - 400) : match.end() + 400]
        if ".md" in window:
            return True
    return False

def _is_assertion(node: ast.AST) -> bool:
    if isinstance(node, ast.Assert):
        return True
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr.startswith("assert")
    if isinstance(func, ast.Name):
        return func.id.startswith("assert")
    return False

def _string_consts(node: ast.AST) -> list[str]:
    return [
        child.value
        for child in ast.walk(node)
        if isinstance(child, ast.Constant) and isinstance(child.value, str)
    ]

def _english_prose(value: str) -> bool:
    if len(value) < 24 or " " not in value:
        return False
    return sum(character.isalpha() for character in value) >= 12

def _assertion_is_markdown_prose(node: ast.AST, text: str) -> bool:
    if not any(_english_prose(value) for value in _string_consts(node)):
        return False
    segment = ast.get_source_segment(text, node) or ""
    if ".md" in segment:
        return True
    start = getattr(node, "lineno", 1)
    end = getattr(node, "end_lineno", start)
    lines = text.splitlines()
    window = "\n".join(lines[max(0, start - 8) : end])
    return ".md" in window and ("read_text" in window or "open(" in window)

def dead_modules(root: Path) -> list[str]:
    """runtime/*.py and rules/*.py (under harness/ or flat root) with no caller outside tests/ and docs/."""
    root = Path(root)
    texts: list[tuple[Path, str]] = []
    for path in root.rglob("*.py"):
        if not path.is_file():
            continue
        parts = path.relative_to(root).parts
        if "tests" in parts or "docs" in parts or "__pycache__" in parts:
            continue
        texts.append((path.resolve(), _read(path)))
    failing: list[str] = []
    seen: set[Path] = set()
    for directory in ("harness/runtime", "harness/rules", "runtime", "rules"):
        base = root / directory
        if not base.is_dir():
            continue
        for module in sorted(base.glob("*.py")):
            if not module.is_file() or module.name == "__init__.py":
                continue
            identity = module.resolve()
            if identity in seen:
                continue
            seen.add(identity)
            relative = _relative(root, module)
            stem = module.stem
            if any(_calls_module(text, stem) for path, text in texts if path != identity):
                continue
            failing.append(relative)
    return sorted(failing)

def _calls_module(text: str, stem: str) -> bool:
    escaped = re.escape(stem)
    if re.search(rf"(?:runtime|rules)/{escaped}(?![A-Za-z0-9_])", text):
        return True
    if re.search(rf"import {escaped}(?![A-Za-z0-9_])", text):
        return True
    if re.search(rf"\.{escaped}(?![A-Za-z0-9_])", text):
        return True
    return re.search(rf"""['\"]{escaped}(?:\.py)?['\"]""", text) is not None

def banned_tracked(root: Path) -> list[str]:
    """Paths ending in .pyc .docx .pdf, or containing cache and runner junk."""
    root = Path(root)
    paths = _git_ls_files(root)
    if paths is None:
        paths = _walk_files(root)
    failing = [relative for relative in paths if _banned_path(relative)]
    return sorted(dict.fromkeys(failing))

def _git_ls_files(root: Path) -> list[str] | None:
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    try:
        top = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
            capture_output=True, check=True, env=env, text=True,
        )
        if Path(top.stdout.strip()).resolve() != root.resolve():
            return None
        listed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"],
            capture_output=True, check=True, env=env,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return [
        item.decode("utf-8", "surrogateescape").replace("\\", "/")
        for item in listed.stdout.split(b"\0")
        if item
    ]

def _walk_files(root: Path) -> list[str]:
    if not root.is_dir():
        return []
    return [
        relative
        for path in root.rglob("*")
        if path.is_file() and not (relative := _relative(root, path)).startswith(_HOST_PREFIXES)
    ]

def _banned_path(relative: str) -> bool:
    lowered = relative.replace("\\", "/").casefold()
    return lowered.endswith((".pyc", ".docx", ".pdf")) or any(
        token in lowered for token in ("__pycache__", "jquery", "surefire-")
    )

def folded_purpose(text: str) -> str:
    """Prose of a YAML ``description``, including folded and literal blocks."""
    lines = text.splitlines()
    start = 0
    end = len(lines)
    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() in {"---", "..."}:
                start, end = 1, index
                break
    block = lines[start:end]
    for index, line in enumerate(block):
        match = re.match(r"^\s*description:\s*(.*)$", line)
        if match:
            return _render_description(match.group(1).strip(), block[index + 1 :])
    return ""

def _render_description(value: str, following: list[str]) -> str:
    marker = _BLOCK_MARK.fullmatch(value.strip())
    if marker is None:
        return value.strip().strip('"').strip("'")
    collected: list[str] = []
    for line in following:
        if not line.strip():
            collected.append("")
            continue
        if line[:1] in (" ", "\t"):
            collected.append(line)
            continue
        break
    content = [line for line in collected if line.strip()]
    if not content:
        return ""
    indent = min(len(line) - len(line.lstrip(" \t")) for line in content)
    parts = [line[indent:].strip() for line in content]
    joiner = "\n" if marker.group(1) == "|" else " "
    return joiner.join(parts).strip()

def _census_paths(root: Path, include_untracked: bool = False) -> list[str]:
    tracked = _git_ls_files(root)
    if tracked is None:
        return [
            relative
            for relative in _walk_files(root)
            if "__pycache__" not in Path(relative).parts and not relative.endswith(".pyc")
        ]
    if include_untracked:
        return tracked + _git_untracked(root)
    return tracked

def _git_untracked(root: Path) -> list[str]:
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    try:
        listed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-o", "--exclude-standard", "-z"],
            capture_output=True, check=True, env=env,
        )
    except (OSError, subprocess.CalledProcessError):
        return []
    paths = [
        item.decode("utf-8", "surrogateescape").replace("\\", "/")
        for item in listed.stdout.split(b"\0")
        if item
    ]
    return [relative for relative in paths if not relative.startswith(_HOST_PREFIXES)]

def unencoded_file_io(root: Path) -> list[str]:
    """AST check: .read_text() / .write_text() in harness/ and installer/ must set encoding=."""
    root = Path(root)
    flagged: list[str] = []
    for sub in ("harness", "installer"):
        base = root / sub
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            try:
                tree = ast.parse(_read(path), filename=str(path))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    if node.func.attr in ("read_text", "write_text"):
                        if not any(kw.arg == "encoding" for kw in node.keywords):
                            flagged.append(f"{_relative(root, path)}:{node.lineno}:{node.func.attr}")
    return flagged

def _sys_aliases(tree: ast.AST) -> set[str]:
    names = {"sys"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "sys":
                    names.add(alias.asname or alias.name)
    return names

def _is_sys_modules_attr(node: ast.AST, aliases: set[str]) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id in aliases
        and node.attr == "modules"
    )

def _is_const_false(test: ast.AST) -> bool:
    return isinstance(test, ast.Constant) and not bool(test.value)

def _stmt_mutates_sys_modules(stmt: ast.stmt, aliases: set[str]) -> bool:
    for node in _iter_non_nested(stmt):
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, (ast.Store, ast.Del)) and _is_sys_modules_attr(node.value, aliases):
            return True
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"pop", "__setitem__", "setdefault"}
            and _is_sys_modules_attr(node.func.value, aliases)
        ):
            return True
    return False

def _has_early_exit(stmt: ast.stmt) -> bool:
    return any(isinstance(n, (ast.Raise, ast.Return, ast.Break, ast.Continue)) for n in _iter_non_nested(stmt))

def _is_const_false_expr(test: ast.AST) -> bool:
    if _is_const_false(test):
        return True
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and isinstance(test.operand, ast.Constant):
        return bool(test.operand.value)
    return False

def _iter_non_nested(node: ast.AST):
    """Yield AST descendants without entering nested defs/classes/lambdas or dead branches."""
    stack = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(cur, ast.If) and _is_const_false_expr(cur.test):
            stack.extend(cur.orelse)
            continue
        yield cur
        stack.extend(ast.iter_child_nodes(cur))

def _has_base_exception_rollback(handlers: list[ast.ExceptHandler], aliases: set[str]) -> bool:
    for handler in handlers:
        ht = handler.type
        is_base = (
            ht is None
            or (isinstance(ht, ast.Name) and ht.id == "BaseException")
            or (isinstance(ht, ast.Tuple) and any(isinstance(elt, ast.Name) and elt.id == "BaseException" for elt in ht.elts))
        )
        if not is_base or not handler.body:
            continue
        last_mut = -1
        for idx, stmt in enumerate(handler.body):
            if _stmt_mutates_sys_modules(stmt, aliases):
                last_mut = idx
        if last_mut < 0 or not isinstance(handler.body[-1], ast.Raise) or (len(handler.body) - 1) <= last_mut:
            continue
        if any(_has_early_exit(stmt) for stmt in handler.body[:last_mut]):
            continue
        return True
    return False

def _check_block_exec_modules(
    stmts: list[ast.stmt], aliases: set[str], registered: bool,
    out: list[int], is_root: bool = False, in_rollback: bool = False,
) -> bool:
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(stmt, ast.If):
            if _is_const_false(stmt.test):
                registered = _check_block_exec_modules(stmt.orelse, aliases, registered, out, in_rollback=in_rollback)
                continue
            if _calls_spec_from_file_location(stmt.test):
                registered = False
            r_then = _check_block_exec_modules(stmt.body, aliases, registered, out, in_rollback=in_rollback)
            r_else = _check_block_exec_modules(stmt.orelse, aliases, registered, out, in_rollback=in_rollback) if stmt.orelse else registered
            registered = r_then and r_else
            continue
        if isinstance(stmt, ast.Try):
            # Governance-Approved: #1024 require BaseException sys.modules rollback around exec_module.
            try_rollback = in_rollback or _has_base_exception_rollback(stmt.handlers, aliases)
            r_try = _check_block_exec_modules(stmt.body, aliases, registered, out, in_rollback=try_rollback)
            r_handlers = [_check_block_exec_modules(h.body, aliases, registered and r_try, out, in_rollback=in_rollback) for h in stmt.handlers]
            r_else = _check_block_exec_modules(stmt.orelse, aliases, r_try, out, in_rollback=in_rollback) if stmt.orelse else r_try
            post = all([r_else, *r_handlers])
            registered = _check_block_exec_modules(stmt.finalbody, aliases, post, out, in_rollback=in_rollback) if stmt.finalbody else post
            continue
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            registered = _check_block_exec_modules(stmt.body, aliases, registered, out, in_rollback=in_rollback)
            continue
        if isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
            r_body = _check_block_exec_modules(stmt.body, aliases, registered, out, in_rollback=in_rollback)
            if stmt.orelse:
                r_orelse = _check_block_exec_modules(stmt.orelse, aliases, registered and r_body, out, in_rollback=in_rollback)
                registered = registered and r_body and r_orelse
            else:
                registered = registered and r_body
            continue
        if isinstance(stmt, ast.Assign) and any(
            isinstance(t, ast.Subscript) and _is_sys_modules_attr(t.value, aliases) for t in stmt.targets
        ):
            registered = True
            continue
        for node in ast.walk(stmt):
            if isinstance(node, ast.Call):
                if _is_spec_from_file_call(node):
                    registered = False
                elif isinstance(node.func, ast.Attribute):
                    if node.func.attr == "setdefault" and _is_sys_modules_attr(node.func.value, aliases):
                        registered = True
                    elif node.func.attr == "exec_module":
                        if not registered or not in_rollback:
                            out.append(node.lineno)
                        registered = False
    return registered

def _is_spec_from_file_call(node: ast.Call) -> bool:
    func = node.func
    return (isinstance(func, ast.Attribute) and func.attr == "spec_from_file_location") or (
        isinstance(func, ast.Name) and func.id == "spec_from_file_location"
    )

def _calls_spec_from_file_location(expr: ast.AST) -> bool:
    return any(isinstance(n, ast.Call) and _is_spec_from_file_call(n) for n in ast.walk(expr))

def bare_exec_module(root: Path) -> list[str]:
    """AST check: every .exec_module() in harness/, addons/, and installer/ must register sys.modules[...] first."""
    root = Path(root)
    flagged: list[str] = []
    for sub in ("harness", "addons", "installer"):
        base = root / sub
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            rel = _relative(root, path)
            try:
                tree = ast.parse(_read(path), filename=str(path))
            except SyntaxError:
                continue
            aliases = _sys_aliases(tree)
            bad_lines: list[int] = []
            _check_block_exec_modules(tree.body, aliases, False, bad_lines, is_root=True)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    _check_block_exec_modules(node.body, aliases, False, bad_lines)
            for lineno in sorted(set(bad_lines)):
                flagged.append(f"{rel}:{lineno}:exec_module")
    return flagged

_HOT_PATH_BANNED_IMPORTS = frozenset({"tempfile", "dataclasses", "inspect", "shutil"})
_HOT_PATH_ALLOW_FUNCS = frozenset({
    "_scratch_edit", "_outside_project_edit", "_safe_home", "_home_dir",
    "_is_safe_inspection_or_gh_command", "is_exempt_tool_call", "decide", "main",
})

def _module_level_banned_imports(stmts: list[ast.stmt]) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for stmt in stmts:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                mod = alias.name.split(".", 1)[0]
                if mod in _HOT_PATH_BANNED_IMPORTS:
                    found.append((stmt.lineno, mod))
        elif isinstance(stmt, ast.ImportFrom):
            mod = (stmt.module or "").split(".", 1)[0]
            if mod in _HOT_PATH_BANNED_IMPORTS:
                found.append((stmt.lineno, mod))
        elif isinstance(stmt, (ast.If, ast.With, ast.AsyncWith, ast.For, ast.AsyncFor, ast.While)):
            found.extend(_module_level_banned_imports(stmt.body))
            found.extend(_module_level_banned_imports(getattr(stmt, "orelse", [])))
        elif isinstance(stmt, ast.Try):
            found.extend(_module_level_banned_imports(stmt.body))
            found.extend(_module_level_banned_imports(stmt.orelse))
            found.extend(_module_level_banned_imports(stmt.finalbody))
            for handler in stmt.handlers:
                found.extend(_module_level_banned_imports(handler.body))
    return found

def hook_hot_path_hygiene(root: Path) -> list[str]:
    """AST check: ban bare Path.home() and module/allow-path heavy imports in harness/hooks/."""
    root = Path(root)
    hooks_dir = root / "harness" / "hooks"
    if not hooks_dir.is_dir():
        return []
    flagged: list[str] = []
    for path in sorted(hooks_dir.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        try:
            tree = ast.parse(_read(path), filename=str(path))
        except SyntaxError:
            continue
        rel = _relative(root, path)
        for lineno, mod in _module_level_banned_imports(tree.body):
            flagged.append(f"{rel}:{lineno}:module_import:{mod}")
        allow_safe_home = rel == "harness/hooks/_part_loader.py"
        safe_home_lines: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if allow_safe_home and node.name == "safe_home":
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Call):
                            safe_home_lines.add(sub.lineno)
                if node.name in _HOT_PATH_ALLOW_FUNCS or node.name.startswith("allow"):
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Import):
                            for alias in sub.names:
                                mod = alias.name.split(".", 1)[0]
                                if mod in _HOT_PATH_BANNED_IMPORTS:
                                    flagged.append(f"{rel}:{sub.lineno}:allow_path_import:{mod}")
                        elif isinstance(sub, ast.ImportFrom):
                            mod = (sub.module or "").split(".", 1)[0]
                            if mod in _HOT_PATH_BANNED_IMPORTS:
                                flagged.append(f"{rel}:{sub.lineno}:allow_path_import:{mod}")
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "home":
                val = node.func.value
                is_path_home = (isinstance(val, ast.Name) and val.id == "Path") or (
                    isinstance(val, ast.Attribute) and val.attr == "Path"
                )
                if is_path_home and node.lineno not in safe_home_lines:
                    flagged.append(f"{rel}:{node.lineno}:bare_Path_home")
    return flagged

_DIRECT_SESSION_ENV_RE = re.compile(
    r"""\bos\.(?:getenv\s*\(|environ(?:\.(?:get|setdefault|pop)\s*\(\s*|\[))\s*["']CHAOS_ENGINE_SESSION_ID["']"""
)
_SESSION_ENV_EXEMPT_PATHS = frozenset({
    "harness/runtime/user_paths.py", "runtime/user_paths.py",
    "harness/runtime/session_identity.py", "runtime/session_identity.py",
})

def direct_session_env_reads(root: Path) -> list[str]:
    """Flag runtime/hook modules reading CHAOS_ENGINE_SESSION_ID directly (#867)."""
    root = Path(root)
    flagged: list[str] = []
    seen: set[Path] = set()
    for sub in ("harness/runtime", "harness/hooks", "runtime", "hooks"):
        target_dir = root / sub
        if not target_dir.is_dir():
            continue
        for path in sorted(target_dir.rglob("*.py")):
            if not path.is_file():
                continue
            rel = _relative(root, path)
            if rel in _SESSION_ENV_EXEMPT_PATHS:
                continue
            identity = path.resolve()
            if identity in seen:
                continue
            seen.add(identity)
            for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if _DIRECT_SESSION_ENV_RE.search(line):
                    flagged.append(f"{rel}:{lineno}:direct_session_env_read")
    return flagged

_MD_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}[^`]*|~{3,}[^~]*)$")
_MD_FENCE_TOKEN_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_MD_FENCE_CLOSE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})\s*$")
_MD_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*$")
_MD_ANCHOR_TAG_RE = re.compile(r"""<a\b[^>]*\b(?:id|name)\s*=\s*["']([^"']+)["']""", re.I)
_MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)")
_MD_LINE_FRAG_RE = re.compile(r"^L(\d+)(?:-L?(\d+))?$")

def _github_heading_slug(heading: str) -> str:
    text = re.sub(r"\s+#+\s*$", "", heading.strip())
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"`([^`]*)`", r"\1", text).lower()
    return "".join(
        "-" if ch.isspace() else ch
        for ch in text
        if ch.isalnum() or ch in ("_", "-") or ch.isspace()
    )

def _step_fence(line: str, fence: tuple[str, int] | None) -> tuple[bool, tuple[str, int] | None]:
    """Track Markdown code fences by marker char and minimum closing length."""
    if fence is None:
        match = _MD_FENCE_TOKEN_RE.match(line)
        if _MD_FENCE_RE.match(line) and match:
            token = match.group(1)
            return True, (token[0], len(token))
        return False, None
    close = _MD_FENCE_CLOSE_RE.match(line)
    if close and close.group(1)[0] == fence[0] and len(close.group(1)) >= fence[1]:
        return True, None
    return True, fence

def _markdown_anchors_and_lines(path: Path) -> tuple[set[str], int]:
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    lines = _read(path).splitlines()
    fence: tuple[str, int] | None = None
    for line in lines:
        in_fence, fence = _step_fence(line, fence)
        if in_fence:
            continue
        for tag in _MD_ANCHOR_TAG_RE.findall(line):
            anchors.add(tag.casefold())
        match = _MD_HEADING_RE.match(line)
        if match:
            base = _github_heading_slug(match.group(1))
            if base:
                idx = counts.get(base, 0)
                counts[base] = idx + 1
                anchors.add(base if idx == 0 else f"{base}-{idx}")
    return anchors, len(lines)

def markdown_fragment_failures(
    root: Path, *, paths: tuple[Path, ...] | None = None, include_untracked: bool = False
) -> list[str]:
    """Validate internal Markdown #anchor slugs and #L<n> line bounds offline (#871)."""
    root = Path(root)
    targets = list(paths) if paths is not None else [
        root / rel for rel in _census_paths(root, include_untracked=include_untracked) if rel.endswith(".md") and (root / rel).is_file()
    ]
    cache: dict[Path, tuple[set[str], int]] = {}
    failures: list[str] = []
    for source in sorted(targets):
        if not source.is_file():
            continue
        rel = _relative(root, source)
        fence: tuple[str, int] | None = None
        for lineno, raw_line in enumerate(_read(source).splitlines(), 1):
            in_fence, fence = _step_fence(raw_line, fence)
            if in_fence:
                continue
            cleaned_line = re.sub(r"`[^`]*`", "", raw_line)
            for target_ref in _MD_LINK_RE.findall(cleaned_line):
                if "://" in target_ref or target_ref.startswith(("mailto:", "tel:", "conversation:", "artifact:")):
                    continue
                file_part, sep, frag = target_ref.partition("#")
                if not sep or not frag:
                    continue
                target_file = source if not file_part else (source.parent / file_part).resolve()
                if target_file.suffix.casefold() != ".md" and file_part and not _MD_LINE_FRAG_RE.fullmatch(frag):
                    continue
                if not target_file.is_file():
                    continue
                info = cache.get(target_file)
                if info is None:
                    info = _markdown_anchors_and_lines(target_file)
                    cache[target_file] = info
                anchors, line_total = info
                line_match = _MD_LINE_FRAG_RE.fullmatch(frag)
                if line_match:
                    start_ln = int(line_match.group(1))
                    end_ln = int(line_match.group(2) or start_ln)
                    if start_ln < 1 or end_ln > line_total or start_ln > end_ln:
                        failures.append(f"{rel}:{lineno}:bad_line_ref:{target_ref} (lines=1..{line_total})")
                elif frag.casefold() not in anchors:
                    failures.append(f"{rel}:{lineno}:bad_anchor:{target_ref}")
    return failures

def gitignore_duplicate_failures(root: Path) -> list[str]:
    """Flag duplicate non-comment ignore rules in .gitignore (#871)."""
    gitignore = Path(root) / ".gitignore"
    if not gitignore.is_file():
        return []
    seen: dict[str, int] = {}
    failures: list[str] = []
    for lineno, raw in enumerate(_read(gitignore).splitlines(), 1):
        entry = raw.strip()
        if not entry or entry.startswith("#"):
            continue
        if entry in seen:
            failures.append(f".gitignore:{lineno}:duplicate:{entry} (first line {seen[entry]})")
        else:
            seen[entry] = lineno
    return failures

def install_ps1_bom_failures(root: Path) -> list[str]:
    """Fail immediately when install.ps1 begins with a UTF-8 BOM (#868)."""
    ps1 = Path(root) / "install.ps1"
    if not ps1.is_file():
        return []
    if ps1.read_bytes().startswith(b"\xef\xbb\xbf"):
        return ["install.ps1: utf8-bom present; Windows PowerShell script must remain UTF-8 no BOM"]
    return []

_SHARED_RULES_START_RE = re.compile(
    r"^<!-- ce-shared-rules:start source=([0-9a-f]{40}) sha256=([0-9a-f]{64}) -->$"
)
_SHARED_RULES_END = "<!-- ce-shared-rules:end -->"
_SHARED_RULES_ANY_START_RE = re.compile(r"^<!--\s*ce-shared-rules:start\b")
_SHARED_RULES_ANY_END_RE = re.compile(r"^<!--\s*ce-shared-rules:end\b")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_REPO_OVERRIDE_HEADING = "## This repository"
_ADR_FILE_RE = re.compile(r"^\d{4}-.+\.md$", re.IGNORECASE)
_ADR_DIRS = ("docs/adrs", "docs/adr", "docs/decisions")

def _shared_rules_candidate_paths(root: Path, *, include_untracked: bool = False) -> list[Path]:
    """Return tracked (and optionally untracked) Markdown files plus root AGENTS.md."""
    root_path = Path(root)
    tracked = _git_ls_files(root_path)
    if tracked is not None:
        rel_paths = set(tracked)
        if include_untracked:
            rel_paths.update(_git_untracked(root_path))
    else:
        rel_paths = {rel for rel in _walk_files(root_path) if rel.casefold().endswith(".md")}
    candidates: list[Path] = []
    for rel in sorted(rel_paths):
        if rel.casefold().endswith(".md"):
            full = root_path / rel
            if full.is_file():
                candidates.append(full)
    agents = root_path / "AGENTS.md"
    if agents.is_file() and agents not in candidates:
        candidates.append(agents)
    return candidates

def _is_indented_code_line(line: str) -> bool:
    return line.startswith("    ") or line.startswith("\t")

def shared_rules_stamp_failures(root: Path, *, include_untracked: bool = False) -> list[str]:
    """Verify optional sha256-stamped shared rules blocks (#1115).

    Blocks use::

        <!-- ce-shared-rules:start source=<40-hex> sha256=<64-hex> -->
        ...
        <!-- ce-shared-rules:end -->

    Body lines strictly between the markers are LF-normalized, joined with
    ``"\\n"`` (plus a trailing ``"\\n"`` when non-empty), and hashed with
    SHA-256. Any non-blank text outside stamped blocks must appear under a
    ``## This repository`` section.
    """
    root_path = Path(root)
    failures: list[str] = []
    for path in _shared_rules_candidate_paths(root_path, include_untracked=include_untracked):
        rel = _relative(root_path, path)
        try:
            raw = path.read_text(encoding="utf-8-sig")
        except OSError:
            continue
        except UnicodeDecodeError:
            failures.append(f"{rel}:1:invalid_utf8:cannot decode file as UTF-8")
            continue
        normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
        lines = normalized.split("\n")
        fence: tuple[str, int] | None = None
        has_marker = False
        for line in lines:
            in_fence, fence = _step_fence(line, fence)
            if in_fence or _is_indented_code_line(line):
                continue
            stripped = line.strip()
            if _SHARED_RULES_ANY_START_RE.match(stripped) or _SHARED_RULES_ANY_END_RE.match(stripped):
                has_marker = True
                break
        if not has_marker:
            continue

        fence = None
        in_block = False
        in_invalid_block = False
        in_override = False
        expected_sha = ""
        start_line = 0
        body_lines: list[str] = []
        for lineno, line in enumerate(lines, 1):
            in_fence, fence = _step_fence(line, fence)
            if in_block:
                stripped = line.strip()
                if not in_fence and _SHARED_RULES_ANY_END_RE.match(stripped):
                    if stripped != _SHARED_RULES_END:
                        failures.append(f"{rel}:{lineno}:invalid_shared_rules_end:{stripped}")
                    else:
                        body = ("\n".join(body_lines) + "\n") if body_lines else ""
                        actual_sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
                        if actual_sha != expected_sha:
                            failures.append(
                                f"{rel}:{start_line}:sha256_mismatch:expected={expected_sha} actual={actual_sha}"
                            )
                    in_block = False
                    fence = None
                    body_lines = []
                    expected_sha = ""
                elif not in_fence and _SHARED_RULES_ANY_START_RE.match(stripped):
                    failures.append(f"{rel}:{lineno}:nested_shared_rules_start")
                    body_lines.append(line)
                else:
                    body_lines.append(line)
                continue

            if in_invalid_block:
                stripped = line.strip()
                if not in_fence and _SHARED_RULES_ANY_END_RE.match(stripped):
                    in_invalid_block = False
                    fence = None
                elif not in_fence and _SHARED_RULES_ANY_START_RE.match(stripped):
                    failures.append(f"{rel}:{lineno}:nested_shared_rules_start")
                continue

            if in_fence:
                if not in_override and line.strip():
                    failures.append(f"{rel}:{lineno}:unisolated_override:outside '## This repository'")
                continue

            if _is_indented_code_line(line):
                if not in_override and line.strip():
                    failures.append(f"{rel}:{lineno}:unisolated_override:outside '## This repository'")
                continue

            stripped = line.strip()
            if _SHARED_RULES_ANY_START_RE.match(stripped):
                match = _SHARED_RULES_START_RE.fullmatch(stripped)
                if not match:
                    failures.append(f"{rel}:{lineno}:invalid_shared_rules_header:{stripped}")
                    in_invalid_block = True
                    in_override = False
                    fence = None
                    start_line = lineno
                    continue
                in_block = True
                in_override = False
                fence = None
                start_line = lineno
                expected_sha = match.group(2)
                body_lines = []
            elif _SHARED_RULES_ANY_END_RE.match(stripped):
                failures.append(f"{rel}:{lineno}:orphan_shared_rules_end")
            elif stripped == _REPO_OVERRIDE_HEADING:
                in_override = True
            elif stripped and not in_override:
                failures.append(f"{rel}:{lineno}:unisolated_override:outside '## This repository'")

        if in_block or in_invalid_block:
            failures.append(f"{rel}:{start_line}:unclosed_shared_rules_block")
    return failures

def _strip_markdown_comments_and_fences(text: str) -> str:
    """Remove fenced code blocks first, then HTML comments, before ADR index matching."""
    kept: list[str] = []
    fence: tuple[str, int] | None = None
    for line in text.splitlines():
        in_fence, fence = _step_fence(line, fence)
        if in_fence:
            continue
        kept.append(line)
    return _HTML_COMMENT_RE.sub(" ", "\n".join(kept))

def _adr_name_indexed(name: str, searchable_text: str) -> bool:
    pattern = re.compile(rf"(?<![A-Za-z0-9_.\-]){re.escape(name)}(?![A-Za-z0-9_.\-])")
    return pattern.search(searchable_text) is not None

def adr_index_failures(root: Path, *, include_untracked: bool = False) -> list[str]:
    """Ensure every NNNN-*.md ADR file is listed in its directory README.md (#1115)."""
    root_path = Path(root)
    failures: list[str] = []
    tracked = _git_ls_files(root_path)
    allowed_rels: set[str] | None = None
    if tracked is not None:
        allowed_rels = set(tracked)
        if include_untracked:
            allowed_rels.update(_git_untracked(root_path))

    for rel_dir in _ADR_DIRS:
        adr_dir = root_path / rel_dir
        if not adr_dir.is_dir():
            continue
        adrs = sorted(
            (entry for entry in adr_dir.rglob("*") if entry.is_file() and _ADR_FILE_RE.fullmatch(entry.name)),
            key=lambda p: _relative(root_path, p),
        )
        if allowed_rels is not None:
            adrs = [entry for entry in adrs if _relative(root_path, entry) in allowed_rels]
        if not adrs:
            continue
        readme = adr_dir / "README.md"
        if not readme.is_file():
            failures.append(f"{rel_dir}:missing_adr_index:README.md required for {len(adrs)} ADR file(s)")
            continue
        try:
            index_text = readme.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError):
            failures.append(f"{rel_dir}/README.md:unreadable_adr_index:cannot decode README.md as UTF-8")
            continue
        searchable = _strip_markdown_comments_and_fences(index_text)
        for entry in adrs:
            rel_entry = _relative(root_path, entry)
            if not _adr_name_indexed(entry.name, searchable):
                failures.append(f"{rel_entry}:unindexed_adr:not listed in README.md")
    return failures
