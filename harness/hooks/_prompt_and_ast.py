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
_REFLECTION_NAMES = frozenset({
    "__doc__", "__dict__", "__code__", "__globals__", "func_doc", "func_globals",
    "getdoc", "get_docstring", "getsource", "getsourcelines", "getmembers",
    "inspect", "currentframe", "stack", "_getframe", "attrgetter", "importlib",
    "co_consts", "f_globals", "f_locals", "f_code", "f_builtins",
    "gi_frame", "gi_code", "cr_frame", "cr_code",
    "format", "format_map", "pydoc", "dis",
    "eval", "exec", "compile", "__import__", "setattr", "getattr", "delattr",
    "__setattr__", "__delattr__", "__getattribute__", "globals", "locals", "vars",
})
_READONLY_CI_SCRIPTS = frozenset({
    ("scripts", "ci", "check_repo_hygiene.py"),
    ("scripts", "ci", "docs_drift.py"),
    ("scripts", "ci", "check_generator_drift.py"),
    ("scripts", "ci", "validate_agent_setup.py"),
    ("scripts", "ci", "check_always_loaded_budget.py"),
    ("scripts", "ci", "check_caliber_brand.py"),
    ("scripts", "ci", "check_mobile_narrow_pty_and_trampolines.py"),
    ("scripts", "ci", "check_notices.py"),
    ("scripts", "maint", "harness_self_review.py"),
})
_FLAG_CHECK_CI_SCRIPTS = frozenset({
    ("scripts", "ci", "build_bootstrap.py"),
    ("scripts", "ci", "sync_ce_ui.py"),
    ("scripts", "docs", "gen_reference.py"),
    ("harness", "runtime", "harness_map.py"),
    ("harness", "runtime", "harness_index.py"),
})
_NO_WRITE_CI_SCRIPTS = frozenset({
    ("scripts", "ci", "validate_chaos_engine_readme.py"),
    ("scripts", "ci", "validate_skills.py"),
})
_SAFE_READONLY_FLAGS = frozenset({
    "--check", "--all", "--json", "--quiet", "-q", "--verbose", "-v",
    "--help", "-h", "--schedule-core", "--single-agent",
    "--include-untracked", "--host-parity", "--markdown", "--links",
    "--mermaid", "--render",
    "--skip-external", "--offline", "--strict", "--strict-wave-mob-ins", "--emit-manifest",
})
def antigravity_parent_session_id(session_id: str = "", event: dict | None = None) -> str:
    """Return Antigravity rootConversationId when event or env proves subagent lineage (#1021, #1033)."""
    import json
    def _s(value: object) -> str:
        if not isinstance(value, str):
            return ""
        s = value.strip()
        return s if s and all(32 <= ord(ch) != 127 for ch in s) else ""
    def _pair(d: dict, *keys: str) -> tuple[str, bool]:
        vs = [d[k] for k in keys if d.get(k) not in (None, "")]
        if any(not isinstance(v, str) or any(ord(ch) < 32 or ord(ch) == 127 for ch in v) for v in vs):
            return "", True
        cs = {v.strip() for v in vs if v.strip()}
        return (next(iter(cs)) if len(cs) == 1 else ""), len(cs) > 1
    cur = _s(session_id)
    if not cur:
        return ""
    def _valid(conv: object, root: object) -> str:
        c, r = _s(conv), _s(root)
        if not c or not r or c == r:
            return ""
        return r if (cur == c or cur == f"{r}:agent:{c}") else ""
    if isinstance(event, dict):
        ev_conv, cb = _pair(event, "conversationId", "conversation_id")
        ev_sid, sb = _pair(event, "session_id", "sessionId")
        ev_root, rb = _pair(event, "rootConversationId", "root_conversation_id")
        if cb or sb or rb or (ev_conv and ev_sid and ev_conv != ev_sid):
            return ""
        ev_cur = ev_conv or ev_sid
        if "rootConversationId" in event or "root_conversation_id" in event:
            return _valid(ev_cur, ev_root)
        if ev_cur:
            ev_child = cur.split(":agent:", 1)[1] if ":agent:" in cur else cur
            if ev_cur != cur and ev_cur != ev_child:
                return ""
        if ev_conv and isinstance(event.get("tool"), dict):
            return ""
    raw_meta_env = os.environ.get("ANTIGRAVITY_SOURCE_METADATA")
    if raw_meta_env is not None and raw_meta_env != "":
        raw_meta = raw_meta_env.strip()
        if not raw_meta:
            return ""
        try:
            meta = json.loads(raw_meta)
        except (ValueError, TypeError):
            return ""
        if not isinstance(meta, dict):
            return ""
        return _valid(meta.get("conversationId"), meta.get("rootConversationId"))
    return _valid(
        os.environ.get("ANTIGRAVITY_CONVERSATION_ID"),
        os.environ.get("ANTIGRAVITY_ROOT_CONVERSATION_ID"),
    )
def _is_chaos_engine_repo(root: Path) -> bool:
    return (
        (root / "harness" / "manifests" / "harness-index.json").is_file()
        and (root / "scripts" / "ci" / "agent_harness_parity.json").is_file()
    )
def is_readonly_ci_script_call(resolved_script: Path, trailing_args: list[str], root: Path) -> bool:
    """Allow known ChaosEngine CI validators only in strictly read-only mode (#1021)."""
    try:
        if not _is_chaos_engine_repo(root):
            return False
        rel = resolved_script.resolve().relative_to(root.resolve()).parts
    except (ValueError, OSError):
        return False
    args = [str(a).strip() for a in trailing_args if str(a).strip()]
    if rel == ("scripts", "ci", "overlay_pre_push.py"):
        return [str(a) for a in trailing_args] == ["--skill-doc"]
    if rel == ("scripts", "ci", "run_test_shard.py"):
        seen_verify = False
        seen_total = False
        idx = 0
        while idx < len(args):
            tok = args[idx]
            if tok == "--verify-no-stranded-tests" and not seen_verify:
                seen_verify = True
                idx += 1
                continue
            if tok == "--total" and not seen_total and idx + 1 < len(args):
                val = args[idx + 1]
                if not re.fullmatch(r"[1-9][0-9]?", val) or int(val) > 64:
                    return False
                seen_total = True
                idx += 2
                continue
            if tok.startswith("--total=") and not seen_total:
                val = tok.split("=", 1)[1]
                if not re.fullmatch(r"[1-9][0-9]?", val) or int(val) > 64:
                    return False
                seen_total = True
                idx += 1
                continue
            return False
        return seen_verify
    for arg in args:
        flag = arg.split("=", 1)[0]
        if flag.startswith("-") and flag not in _SAFE_READONLY_FLAGS:
            return False
    arg_set = set(args)
    if rel in _READONLY_CI_SCRIPTS or rel in _NO_WRITE_CI_SCRIPTS:
        return True
    if rel in _FLAG_CHECK_CI_SCRIPTS:
        return "--check" in arg_set
    return False
def iter_python_cli_targets(words: list[str], py_bin_re, py_short_c_re) -> list[tuple[str, str, list[str]]]:
    """Extract ``('code', src, [])`` or ``('script', path, trailing_args)`` from argv tokens."""
    found: list[tuple[str, str, list[str]]] = []
    index = 0
    while index < len(words):
        if py_bin_re.fullmatch(Path(words[index]).name) is None:
            index += 1
            continue
        index += 1
        seen_module = False
        seen_code = False
        while index < len(words) and words[index].startswith("-") and words[index] != "-":
            flag = words[index]
            index += 1
            if flag == "-m" and index < len(words):
                seen_module = True
                index += 1
                break
            if flag == "-c" and index < len(words):
                found.append(("code", words[index], []))
                index += 1
                seen_code = True
                break
            c_match = py_short_c_re.fullmatch(flag)
            if c_match is not None:
                inline_tail = c_match.group(1)
                if inline_tail:
                    found.append(("code", inline_tail, []))
                    seen_code = True
                    break
                if index < len(words):
                    found.append(("code", words[index], []))
                    index += 1
                    seen_code = True
                    break
            if flag in {"-W", "-X"} and index < len(words):
                index += 1
        if not seen_module and not seen_code and index < len(words) and not words[index].startswith("-"):
            found.append(("script", words[index], words[index + 1 :]))
            index += 1
    return found
_SAFE_PARSER_METHODS = frozenset({"add_argument", "parse_args", "parse_known_args"})
_SAFE_PARSER_ACTIONS = frozenset({"store", "store_true", "store_false", "store_const", "append", "count", "version"})
_SAFE_LITERAL_IMPORTS = frozenset({"argparse", "ast", "base64", "json", "pathlib", "re", "sys", "zlib"})
_SAFE_LITERAL_FROM_IMPORTS = frozenset({
    ("__future__", "annotations"),
    ("pathlib", "Path"),
    ("runtime.repo_layout", "ensure_import_path"),
    ("runtime.repo_layout", "installer_entry"),
    ("runtime.repo_layout", "installer_root"),
    ("runtime.repo_layout", "runtime_root"),
})
_SAFE_MOD_ATTRS = {
    "argparse": frozenset({"ArgumentParser"}),
    "ast": frozenset({"parse", "literal_eval", "Assign", "Name"}),
    "base64": frozenset({"b85encode", "b85decode"}),
    "json": frozenset({"loads", "dumps", "JSONDecodeError"}),
    "re": frozenset({"compile", "search", "match", "fullmatch", "sub", "IGNORECASE", "MULTILINE", "DOTALL"}),
    "sys": frozenset({"path", "argv", "stderr", "exit"}),
    "zlib": frozenset({"compress", "decompress", "error"}),
}
_SAFE_LITERAL_BANNED_NAMES = frozenset({
    "builtins", "open", "exec", "eval", "compile", "getattr", "setattr", "delattr",
    "globals", "locals", "vars", "type", "super", "object", "breakpoint", "input",
    "BaseException", "Exception",
})
_SAFE_NON_SYSTEM_EXIT_EXCS = frozenset({
    "ArithmeticError", "AssertionError", "AttributeError", "EOFError",
    "FileExistsError", "FileNotFoundError", "ImportError", "IndexError",
    "IsADirectoryError", "KeyError", "LookupError", "ModuleNotFoundError",
    "NameError", "NotADirectoryError", "NotImplementedError", "OSError",
    "OverflowError", "PermissionError", "RuntimeError", "SyntaxError",
    "TimeoutError", "TypeError", "UnicodeDecodeError", "UnicodeEncodeError",
    "UnicodeError", "ValueError", "ZeroDivisionError",
})
_SAFE_MOD_EXCS = frozenset({("zlib", "error"), ("json", "JSONDecodeError")})
_DISALLOWED_LITERAL_NODES = (
    "With", "AsyncWith", "TryStar", "Match", "Lambda", "ClassDef",
    "TypeAlias", "TypeVar", "ParamSpec", "TypeVarTuple",
)
def _literal_allowlist_state(tree) -> tuple[bool, set[str], dict[str, int], dict[str, int], set[int]]:
    """Verify strict import/syntax allowlist before masking docstrings or SystemExit (#1031)."""
    import ast
    disallowed = tuple(getattr(ast, name) for name in _DISALLOWED_LITERAL_NODES if hasattr(ast, name))
    bind_counts: dict[str, int] = {}
    store_counts: dict[str, int] = {}
    plain_imports: dict[str, int] = {}
    print_stderr_ids: set[int] = set()
    annotation_object_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.arg) and isinstance(node.annotation, ast.Name) and node.annotation.id == "object":
            annotation_object_ids.add(id(node.annotation))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.annotation, ast.Name) and node.annotation.id == "object":
            annotation_object_ids.add(id(node.annotation))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and isinstance(node.returns, ast.Name) and node.returns.id == "object":
            annotation_object_ids.add(id(node.returns))
    for node in ast.walk(tree):
        if isinstance(node, disallowed):
            return False, set(), {}, {}, set()
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname or alias.name not in _SAFE_LITERAL_IMPORTS:
                    return False, set(), {}, {}, set()
                plain_imports[alias.name] = plain_imports.get(alias.name, 0) + 1
        elif isinstance(node, ast.ImportFrom):
            if node.level != 0:
                return False, set(), {}, {}, set()
            for alias in node.names:
                if alias.asname or (node.module, alias.name) not in _SAFE_LITERAL_FROM_IMPORTS:
                    return False, set(), {}, {}, set()
                bind_counts[alias.name] = bind_counts.get(alias.name, 0) + 1
        elif isinstance(node, ast.Name):
            if node.id in _SAFE_LITERAL_BANNED_NAMES and id(node) not in annotation_object_ids:
                return False, set(), {}, {}, set()
            if node.id.startswith("__") and node.id not in {"__name__", "__file__", "__doc__"}:
                return False, set(), {}, {}, set()
            if isinstance(node.ctx, (ast.Store, ast.Del)):
                bind_counts[node.id] = bind_counts.get(node.id, 0) + 1
                store_counts[node.id] = store_counts.get(node.id, 0) + 1
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_") or isinstance(node.ctx, (ast.Store, ast.Del)):
                return False, set(), {}, {}, set()
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            bind_counts[node.name] = bind_counts.get(node.name, 0) + 1
        elif isinstance(node, ast.arg):
            bind_counts[node.arg] = bind_counts.get(node.arg, 0) + 1
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bind_counts[node.name] = bind_counts.get(node.name, 0) + 1
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
            for kw in node.keywords:
                if kw.arg == "file" and isinstance(kw.value, ast.Attribute) and isinstance(kw.value.value, ast.Name) and kw.value.value.id == "sys" and kw.value.attr == "stderr":
                    print_stderr_ids.add(id(kw.value))
    bound = set(bind_counts)
    for mod in plain_imports:
        if mod in bound:
            return False, set(), {}, {}, set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in _SAFE_MOD_ATTRS:
            if node.value.id in plain_imports:
                if node.attr not in _SAFE_MOD_ATTRS[node.value.id]:
                    return False, set(), {}, {}, set()
                if node.value.id == "sys" and node.attr == "stderr" and (id(node) not in print_stderr_ids or "print" in bound):
                    return False, set(), {}, {}, set()
        elif isinstance(node, ast.Name) and node.id == "sys" and id(node) not in {
            id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "sys"
        }:
            return False, set(), {}, {}, set()
    return True, bound, bind_counts, store_counts, set(plain_imports)
def _benign_argparse_doc_node_ids(tree, bound: set[str], bind_counts: dict[str, int], store_counts: dict[str, int], plain_imports: set[str]) -> set[int]:
    """Allow ``parser = argparse.ArgumentParser(description=__doc__)`` inside allowlisted scripts (#1031)."""
    import ast
    if "argparse" not in plain_imports or "__doc__" in bound:
        return set()
    doc_ids: set[int] = set()
    parser_vars: dict[str, list] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Try):
            return set()
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            call = node.value
            if (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Name)
                and call.func.value.id == "argparse"
                and call.func.attr == "ArgumentParser"
                and not call.args
                and len(call.keywords) == 1
                and call.keywords[0].arg == "description"
                and isinstance(call.keywords[0].value, ast.Name)
                and call.keywords[0].value.id == "__doc__"
            ):
                parser_vars.setdefault(node.targets[0].id, []).append(call.keywords[0].value)
                doc_ids.add(id(call.keywords[0].value))
    if not parser_vars:
        return set()
    safe_receivers: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _SAFE_PARSER_METHODS:
            if isinstance(node.func.value, ast.Name) and node.func.value.id in parser_vars:
                if node.func.attr == "add_argument":
                    if any(not isinstance(a, ast.Constant) for a in node.args):
                        return set()
                    for kw in node.keywords:
                        if kw.arg is None or not isinstance(kw.value, ast.Constant):
                            return set()
                        if kw.arg == "action" and (
                            not isinstance(kw.value.value, str) or kw.value.value not in _SAFE_PARSER_ACTIONS
                        ):
                            return set()
                elif any(kw.arg not in {"args", "namespace"} for kw in node.keywords):
                    return set()
                safe_receivers.add(id(node.func.value))
    for var, doc_nodes in parser_vars.items():
        if len(doc_nodes) != 1 or bind_counts.get(var) != 1 or store_counts.get(var) != 1:
            return set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == var and isinstance(node.ctx, ast.Load) and id(node) not in safe_receivers:
                return set()
    return doc_ids
def _safe_system_exit_literal_ids(tree, bound: set[str], plain_imports: set[str]) -> set[int]:
    """Return ``raise SystemExit("...")`` literal node ids inside allowlisted scripts (#1031)."""
    import ast
    if "SystemExit" in bound or "SystemExit" in plain_imports:
        return set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            if node.type is None or node.name is not None:
                return set()
            elts = node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]
            for elt in elts:
                if isinstance(elt, ast.Name):
                    if elt.id not in _SAFE_NON_SYSTEM_EXIT_EXCS or elt.id in bound or elt.id in plain_imports:
                        return set()
                elif (
                    isinstance(elt, ast.Attribute)
                    and isinstance(elt.value, ast.Name)
                    and (elt.value.id, elt.attr) in _SAFE_MOD_EXCS
                    and elt.value.id in plain_imports
                ):
                    continue
                else:
                    return set()
    ids: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Raise)
            and isinstance(node.exc, ast.Call)
            and isinstance(node.exc.func, ast.Name)
            and node.exc.func.id == "SystemExit"
            and not node.exc.keywords
            and len(node.exc.args) == 1
            and isinstance(node.exc.args[0], ast.Constant)
            and isinstance(node.exc.args[0].value, str)
        ):
            ids.add(id(node.exc.args[0]))
    return ids
def has_reflection_primitive(tree, *, ignore_node_ids: frozenset[int] | set[int] = frozenset()) -> bool:
    """True when AST references docstring/reflection primitives that can read masked literals."""
    import ast
    def _const_str(node) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left = _const_str(node.left)
            right = _const_str(node.right)
            if left is not None and right is not None:
                return left + right
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in _REFLECTION_NAMES and id(node) not in ignore_node_ids:
            return True
        if isinstance(node, ast.Attribute) and node.attr in _REFLECTION_NAMES:
            return True
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            joined = _const_str(node)
            if joined and any(k in joined for k in ("__doc__", "__dict__", "__globals__", "__code__")):
                return True
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if any(k in node.value for k in ("__doc__", "__dict__", "__globals__", "__code__")):
                return True
    return False
def non_target_literal_ids(tree) -> set[int]:
    """Return docstring and uncatchable ``raise SystemExit`` literal ids under strict allowlist (#1021, #1031)."""
    import ast
    if tree is None:
        return set()
    ok, bound, bind_counts, store_counts, plain_imports = _literal_allowlist_state(tree)
    if not ok:
        return set()
    ignore_doc_ids = _benign_argparse_doc_node_ids(tree, bound, bind_counts, store_counts, plain_imports)
    if has_reflection_primitive(tree, ignore_node_ids=ignore_doc_ids):
        return set()
    ids: set[int] = _safe_system_exit_literal_ids(tree, bound, plain_imports)
    def _mark_docstring(body) -> None:
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            ids.add(id(body[0].value))
    _mark_docstring(getattr(tree, "body", ()))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            _mark_docstring(node.body)
    return ids
