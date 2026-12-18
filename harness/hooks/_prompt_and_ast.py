"""Shared quoted-CLI stripping and inline-Python AST checks (#855 WS-1)."""

from __future__ import annotations

import os
import re
from pathlib import Path

_FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_BACKTICK_RE = re.compile(r"`[^`\n]+`")
_QUOTED_CLI_EXAMPLE_RE = re.compile(
    r"""(?:"[^"\n]*(?:--|\b(?:gh|git|tool\.py|pytest|python3?)\s+)[^"\n]*"|'[^'\n]*(?:--|\b(?:gh|git|tool\.py|pytest|python3?)\s+)[^'\n]*')""",
    re.IGNORECASE,
)

_READ_MODE_LIT_RE = re.compile(r"^[rtb]+$", re.IGNORECASE)
_SAFE_OPEN_KWARGS = frozenset({"mode", "encoding", "errors", "newline", "buffering", "closefd"})
_PY_ALLOWED_IMPORTS = frozenset({
    "pathlib", "json", "re", "hashlib", "tomllib", "collections",
    "itertools", "functools", "math", "difflib", "ast", "datetime", "typing",
})
_PY_ALLOWED_FROM_EXPORTS = {
    "pathlib": frozenset({"Path", "PurePath", "PurePosixPath", "PureWindowsPath"}),
    "json": frozenset({"loads", "load", "dumps"}),
    "re": frozenset({"compile", "search", "match", "fullmatch", "findall", "finditer", "sub", "split", "IGNORECASE", "MULTILINE", "DOTALL"}),
    "collections": frozenset({"Counter", "defaultdict", "deque", "OrderedDict", "namedtuple"}),
    "hashlib": frozenset({"sha256", "sha512", "sha1", "md5", "blake2b", "blake2s"}),
    "tomllib": frozenset({"loads", "load"}),
    "itertools": frozenset({"islice", "chain", "groupby"}),
    "functools": frozenset({"partial", "reduce", "lru_cache"}),
    "math": frozenset({"ceil", "floor", "sqrt", "log"}),
    "difflib": frozenset({"unified_diff", "ndiff", "SequenceMatcher"}),
    "ast": frozenset({"parse", "literal_eval", "walk"}),
    "datetime": frozenset({"datetime", "date", "time", "timedelta", "timezone"}),
    "typing": frozenset({"Any", "Optional", "Sequence", "Mapping"}),
}
_PY_BANNED_NAMES = frozenset({
    "eval", "exec", "compile", "__import__", "getattr", "setattr", "delattr",
    "globals", "locals", "vars", "breakpoint", "input", "__builtins__",
    "builtins", "__loader__", "__spec__", "FileIO", "os", "io", "sys",
    "subprocess", "shutil", "importlib",
})
_PY_MUTATING_ATTRS = frozenset({
    "write", "writelines", "write_text", "write_bytes", "unlink", "rmdir",
    "rename", "renames", "replace", "chmod", "lchmod", "chown", "lchown",
    "fchmod", "fchown", "touch", "mkdir", "makedirs", "symlink_to", "hardlink_to",
    "truncate", "ftruncate", "remove", "removedirs", "popen", "system",
    "execv", "execl", "execvp", "execlp", "execve", "spawnv", "spawnvp",
    "posix_spawn", "link", "symlink", "utime", "mknod", "mkfifo",
    "copy", "copy_into", "move", "move_into", "copyfile2", "copyfileobj",
    "magic_open", "fdopen", "sendfile", "copy_file_range", "posixpath", "ntpath",
    "codecs", "dump", "extract", "extractall", "extractfile", "urlretrieve",
    "mkdtemp", "mkstemp",
    "os", "io", "sys", "subprocess", "shutil", "importlib", "builtins", "FileIO",
})
_SCRIPT_MUTATE_METHODS = frozenset({
    "write_text", "write_bytes", "writelines", "unlink", "rmdir", "rmtree",
    "mkdir", "makedirs", "touch", "symlink_to", "hardlink_to", "truncate",
    "ftruncate", "dump",
})
_OS_SHUTIL_MUTATE = frozenset({
    "remove", "removedirs", "rmdir", "rmtree", "rename", "renames", "replace",
    "unlink", "move", "move_into", "copy", "copy2", "copyfile", "copytree",
    "copy_into", "chmod", "chown", "link", "symlink", "system", "popen", "open",
})
_FALLBACK_MUTATE_RE = re.compile(
    r"\b(?:write_text|write_bytes|unlink|remove|rmtree|move|open)\b"
)


def strip_quoted_cli_examples(text: str) -> str:
    """Remove fenced/backticked snippets and quoted CLI examples before verb checks."""
    stripped = _FENCED_CODE_RE.sub(" ", text)
    stripped = _INLINE_BACKTICK_RE.sub(" ", stripped)
    return _QUOTED_CLI_EXAMPLE_RE.sub(" ", stripped)


def unwrap_nonposix_code(raw_code: str, shlex_mod=None) -> str | None:
    """Strip outer cmd.exe quote delimiters when ``shlex.split(..., posix=False)`` ran."""
    if raw_code[:1] not in {"'", '"'}:
        return raw_code
    if shlex_mod is None:
        import shlex as shlex_mod
    try:
        parts = shlex_mod.split(raw_code, posix=True)
    except ValueError:
        return None
    return parts[0] if len(parts) == 1 else None


def extract_inline_python_code(raw_seg: str, *, posix: bool | None = None) -> str | None:
    """Extract inline ``-c`` Python snippet from *raw_seg* via lazy ``shlex``."""
    import shlex

    posix_mode = (os.name != "nt") if posix is None else posix
    try:
        tokens = shlex.split(raw_seg, posix=posix_mode)
    except ValueError:
        return None
    idx = 0
    while idx < len(tokens) and "=" in tokens[idx] and not tokens[idx].startswith(("=", "-")):
        name = tokens[idx].split("=", 1)[0]
        if not name.replace("_", "").isalnum():
            break
        idx += 1
    if idx < len(tokens) and Path(tokens[idx]).name.casefold() in {"env", "env.exe"}:
        idx += 1
        while idx < len(tokens):
            tok = tokens[idx]
            if tok.startswith("-") or ("=" in tok and tok.split("=", 1)[0].replace("_", "").isalnum()):
                idx += 1
                continue
            break
    if idx >= len(tokens):
        return None
    exe = Path(tokens[idx]).name.casefold()
    if exe.endswith(".exe"):
        exe = exe[:-4]
    if not (exe == "py" or exe.startswith("python")):
        return None
    idx += 1
    while idx < len(tokens):
        tok = tokens[idx]
        if tok == "-c":
            raw_code = tokens[idx + 1] if idx + 1 < len(tokens) else None
            if raw_code is None:
                return None
            return raw_code if posix_mode else unwrap_nonposix_code(raw_code, shlex)
        if tok.startswith("-c") and len(tok) > 2:
            raw_code = tok[2:]
            return raw_code if posix_mode else unwrap_nonposix_code(raw_code, shlex)
        if tok.startswith("-") and tok not in {"-", "--"}:
            idx += 1
            continue
        return None
    return None


def is_readonly_open_call(call) -> bool:
    """Verify an ``ast.Call`` to ``open`` or ``.open`` uses only read-only modes."""
    import ast

    is_method = isinstance(call.func, ast.Attribute)
    mode_idx = 0 if is_method else 1
    for arg in call.args:
        if isinstance(arg, ast.Starred):
            return False
    if len(call.args) > mode_idx:
        mode_node = call.args[mode_idx]
        if not (
            isinstance(mode_node, ast.Constant)
            and isinstance(mode_node.value, str)
            and _READ_MODE_LIT_RE.match(mode_node.value)
        ):
            return False
    for kw in call.keywords:
        if kw.arg is None or kw.arg not in _SAFE_OPEN_KWARGS:
            return False
        if kw.arg == "mode" and not (
            isinstance(kw.value, ast.Constant)
            and isinstance(kw.value.value, str)
            and _READ_MODE_LIT_RE.match(kw.value.value)
        ):
            return False
    return True


def inline_python_is_readonly(code: str) -> bool:
    """Strict AST allowlist proving inline Python cannot mutate files or evade analysis (#848)."""
    import ast

    if not code or not code.strip():
        return False
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, TypeError):
        return False
    open_callees = {
        node.func
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and (
            (isinstance(node.func, ast.Name) and node.func.id == "open")
            or (isinstance(node.func, ast.Attribute) and node.func.attr == "open")
        )
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if str(alias.name or "") not in _PY_ALLOWED_IMPORTS:
                    return False
        elif isinstance(node, ast.ImportFrom):
            mod = str(node.module or "")
            allowed_exports = _PY_ALLOWED_FROM_EXPORTS.get(mod)
            if node.level != 0 or not allowed_exports:
                return False
            for alias in node.names:
                if alias.name == "*" or alias.name not in allowed_exports:
                    return False
        elif isinstance(node, ast.Name):
            if node.id in _PY_BANNED_NAMES:
                return False
            if node.id == "open" and node not in open_callees:
                return False
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_") or node.attr in _PY_MUTATING_ATTRS:
                return False
            if node.attr == "open" and node not in open_callees:
                return False
        elif isinstance(node, ast.Call):
            if not isinstance(node.func, (ast.Name, ast.Attribute)):
                return False
            if (
                (isinstance(node.func, ast.Name) and node.func.id == "open")
                or (isinstance(node.func, ast.Attribute) and node.func.attr == "open")
            ) and not is_readonly_open_call(node):
                return False
    return True


def python_source_mutates_files(source: str) -> bool:
    """AST check: True when Python *source* calls file-mutating APIs or non-readonly open()."""
    import ast

    if not source or not source.strip():
        return False
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, TypeError):
        return bool(_FALLBACK_MUTATE_RE.search(source))
    mod_aliases: dict[str, str] = {}
    from_aliases: dict[str, tuple[str, str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mod_aliases[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom):
            mod = str(node.module or "")
            for alias in node.names:
                from_aliases[alias.asname or alias.name] = (mod, alias.name)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name):
            if func.id in {"exec", "eval", "compile", "__import__"}:
                return True
            if func.id == "open" and not is_readonly_open_call(node):
                return True
            if func.id in from_aliases:
                mod, orig = from_aliases[func.id]
                if mod in {"os", "shutil"} and (orig in _OS_SHUTIL_MUTATE or orig in _SCRIPT_MUTATE_METHODS):
                    return True
        elif isinstance(func, ast.Attribute):
            attr = func.attr
            mod_name = mod_aliases.get(func.value.id, func.value.id) if isinstance(func.value, ast.Name) else ""
            if attr == "dump" and mod_name == "ast":
                continue
            if attr in _SCRIPT_MUTATE_METHODS:
                return True
            if attr == "open":
                if mod_name == "os":
                    return True
                if not is_readonly_open_call(node):
                    return True
            if attr in _OS_SHUTIL_MUTATE and mod_name in {"os", "shutil"}:
                return True
    return False
