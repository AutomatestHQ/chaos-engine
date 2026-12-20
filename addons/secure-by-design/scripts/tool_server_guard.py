#!/usr/bin/env python3
"""Static AST guard and safe runtime primitives for MCP / agent tool servers.

Stdlib-only, Python 3.11-3.14, cross-OS (POSIX and Windows).
Defensive verification only: no exploit payloads or offensive tooling.

Rule IDs:
  CE-MCP-SHELL-001 (CWE-78): os.system / os.popen / commands.get* shell execution
  CE-MCP-SHELL-002 (CWE-78): subprocess shell=True or asyncio.create_subprocess_shell
  CE-MCP-ARG-001   (CWE-88): unvalidated additional_args / extra_args pass-through
  CE-MCP-AUTH-001  (CWE-287): unauthenticated route handler or wildcard host bind
  CE-MCP-PATH-001  (CWE-22): unconfined file-manager path operation
  CE-MCP-EXEC-001  (CWE-94): dynamic eval / exec / compile code execution
"""

from __future__ import annotations

import argparse
import ast
import errno
import ipaddress
import json
import math
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
import urllib.parse
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

RULE_META: dict[str, dict[str, str]] = {
    "CE-MCP-SHELL-001": {
        "cwe": "CWE-78",
        "asvs": "v5.0.0-V5.3.8",
        "severity": "error",
        "title": "Shell execution via os.system/os.popen/commands",
    },
    "CE-MCP-SHELL-002": {
        "cwe": "CWE-78",
        "asvs": "v5.0.0-V5.3.8",
        "severity": "error",
        "title": "Subprocess invoked with shell=True or create_subprocess_shell",
    },
    "CE-MCP-ARG-001": {
        "cwe": "CWE-88",
        "asvs": "v5.0.0-V5.3.8",
        "severity": "error",
        "title": "Unvalidated additional_args/extra_args pass-through to subprocess",
    },
    "CE-MCP-AUTH-001": {
        "cwe": "CWE-287",
        "asvs": "v5.0.0-V8.2",
        "severity": "error",
        "title": "Unauthenticated HTTP/daemon route handler or wildcard interface bind",
    },
    "CE-MCP-PATH-001": {
        "cwe": "CWE-22",
        "asvs": "v5.0.0-V5.3.2",
        "severity": "error",
        "title": "Unconfined file path operation without root containment check",
    },
    "CE-MCP-EXEC-001": {
        "cwe": "CWE-94",
        "asvs": "v5.0.0-V5.3.8",
        "severity": "error",
        "title": "Dynamic eval/exec/compile invocation",
    },
    "CE-MCP-LEASE-001": {
        "cwe": "CWE-287",
        "asvs": "v5.0.0-V8.2",
        "severity": "error",
        "title": "Non-loopback HTTP bind or unleased chaos-control/shaft mutation call",
    },
    "CE-MCP-ANNOT-001": {
        "cwe": "CWE-863",
        "asvs": "v5.0.0-V8.2",
        "severity": "error",
        "title": "MCP tool safety annotation contradicts handler mutations",
    },
}

_HTTP_MUTATING_METHODS = frozenset({"post", "put", "patch", "delete"})
_SQL_MUTATING_RE = re.compile(r"\b(?:INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|DROP\s+(?:TABLE|DATABASE|INDEX)|ALTER\s+TABLE|TRUNCATE\s+TABLE)\b", re.IGNORECASE)
_SQL_DESTRUCTIVE_RE = re.compile(r"\b(?:DELETE\s+FROM|DROP\s+(?:TABLE|DATABASE|INDEX)|TRUNCATE\s+TABLE)\b", re.IGNORECASE)
_TS_TOOL_REG_RE = re.compile(r"\b(?:registerTool|tool)\s*\(\s*['\"]([^'\"]+)['\"]\s*,\s*\{", re.DOTALL)
_TS_ANNOT_READONLY_RE = re.compile(r"\breadOnlyHint\s*:\s*(true|false)\b")
_TS_ANNOT_DESTRUCT_RE = re.compile(r"\bdestructiveHint\s*:\s*(true|false)\b")
_TS_MUTATION_RE = re.compile(
    r"(?:\bchild_process\b|\b(?:exec|execSync|spawn|spawnSync)\s*\(|\bfs\.(?:writeFile|appendFile|unlink|rm|rmdir|rename|mkdir)\w*\s*\(|\b(?:writeFileSync|unlinkSync|rmSync)\s*\(|\b(?:axios|got|ky)\.(?:post|put|patch|delete)\s*\(|method\s*:\s*['\"](?:POST|PUT|PATCH|DELETE)['\"]|"
    + _SQL_MUTATING_RE.pattern + ")",
    re.IGNORECASE,
)
_TS_DESTRUCT_RE = re.compile(
    r"(?:\b(?:exec|execSync|spawn|spawnSync)\s*\(|\bfs\.(?:unlink|rm|rmdir)\w*\s*\(|\b(?:unlinkSync|rmSync)\s*\(|" + _SQL_DESTRUCTIVE_RE.pattern + ")",
    re.IGNORECASE,
)

_SUBPROCESS_FUNCS = frozenset({"run", "Popen", "call", "check_call", "check_output"})
_RAW_ARG_NAMES = frozenset({"additional_args", "extra_args", "raw_args", "cli_args", "extra_flags"})
_ARG_VALIDATION_FUNCS = frozenset({
    "validate_args",
    "validate_flags",
    "filter_allowed_args",
    "allowlist_args",
})
_AUTH_MARKERS = frozenset({
    "login_required",
    "requires_auth",
    "require_auth",
    "auth_required",
    "authenticated",
    "verify_token",
    "verify_api_key",
    "verify_mtls",
    "Depends",
    "Security",
})
_ROUTE_DECORATOR_ATTRS = frozenset({"route", "get", "post", "put", "delete", "patch", "api_route"})
_WILDCARD_HOSTS = frozenset({"0.0.0.0", "::", ""})
_OS_SHELL_FUNCS = frozenset({"system", "popen", "startfile"})
_PATH_CONFINEMENT_FUNCS = frozenset({"resolve_confined_path", "is_relative_to", "commonpath"})
_FILE_OPS_OS = frozenset({"remove", "unlink", "rmdir", "rename", "replace", "makedirs", "mkdir"})
_FILE_OPS_SHUTIL = frozenset({"rmtree", "copy", "copy2", "copytree", "move"})
_FILE_OPS_METHOD = frozenset({"read_text", "read_bytes", "write_text", "write_bytes", "unlink", "rmdir"})


@dataclass(frozen=True)
class Finding:
    rule_id: str
    cwe: str
    asvs: str
    severity: str
    path: str
    line: int
    col: int
    message: str
    snippet: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RunResult:
    returncode: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool = False
    truncated: bool = False


def _call_name(node: ast.Call) -> tuple[str | None, str]:
    """Return (receiver_name, func_name) for a Call node."""
    func = node.func
    if isinstance(func, ast.Name):
        return None, func.id
    if isinstance(func, ast.Attribute):
        owner = func.value.id if isinstance(func.value, ast.Name) else None
        return owner, func.attr
    return None, ""


def _is_shell_suspicious(node: ast.Call) -> bool:
    for kw in node.keywords:
        if kw.arg is None:
            return True
        if kw.arg == "shell":
            if isinstance(kw.value, ast.Constant) and kw.value.value is False:
                continue
            return True
    return False


def _collect_import_aliases(tree: ast.AST) -> tuple[dict[str, str], dict[str, tuple[str, str]]]:
    """Return (module_aliases, symbol_aliases) mapping local name -> module / (module, attr)."""
    mod_aliases: dict[str, str] = {}
    sym_aliases: dict[str, tuple[str, str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname is not None or "." not in alias.name:
                    mod_aliases[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                local = alias.asname or alias.name
                sym_aliases[local] = (node.module, alias.name)
    return mod_aliases, sym_aliases


def _collect_tainted_vars(
    func_node: ast.FunctionDef | ast.AsyncFunctionDef, seed: set[str]
) -> set[str]:
    """Propagate simple assignments / BinOp / Path() / extend() aliases within a function."""
    tainted = set(seed)
    changed = True
    while changed:
        changed = False
        for sub in ast.walk(func_node):
            if isinstance(sub, ast.Assign):
                if _collect_names(sub.value) & tainted:
                    for tgt in sub.targets:
                        if isinstance(tgt, ast.Name) and tgt.id not in tainted:
                            tainted.add(tgt.id)
                            changed = True
            elif isinstance(sub, ast.AnnAssign) and sub.value is not None and isinstance(sub.target, ast.Name):
                if (_collect_names(sub.value) & tainted) and sub.target.id not in tainted:
                    tainted.add(sub.target.id)
                    changed = True
            elif isinstance(sub, ast.AugAssign) and isinstance(sub.target, ast.Name):
                if (_collect_names(sub.value) & tainted) and sub.target.id not in tainted:
                    tainted.add(sub.target.id)
                    changed = True
            elif isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "extend":
                if isinstance(sub.func.value, ast.Name) and sub.args and (_collect_names(sub.args[0]) & tainted):
                    if sub.func.value.id not in tainted:
                        tainted.add(sub.func.value.id)
                        changed = True
    return tainted


def _vars_validated_by(
    func_node: ast.FunctionDef | ast.AsyncFunctionDef, validators: frozenset[str]
) -> set[str]:
    """Return variable names validated by a guard call or returned from a sanitizer."""
    validated: set[str] = set()
    assigned_calls: set[int] = set()
    for sub in ast.walk(func_node):
        if isinstance(sub, ast.Assign) and isinstance(sub.value, ast.Call):
            _, fname = _call_name(sub.value)
            if fname in validators:
                assigned_calls.add(id(sub.value))
                for tgt in sub.targets:
                    if isinstance(tgt, ast.Name):
                        validated.add(tgt.id)
    for sub in ast.walk(func_node):
        if isinstance(sub, ast.Call) and id(sub) not in assigned_calls:
            _, fname = _call_name(sub)
            if fname in validators:
                if isinstance(sub.func, ast.Attribute):
                    validated |= _collect_names(sub.func.value)
                for arg in sub.args:
                    validated |= _collect_names(arg)
    return validated


def _has_keyword_true(node: ast.Call, name: str) -> bool:
    for kw in node.keywords:
        if kw.arg == name:
            if isinstance(kw.value, ast.Constant) and bool(kw.value.value) is True:
                return True
    return False


def _collect_names(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _func_contains_call(func_node: ast.FunctionDef | ast.AsyncFunctionDef, names: frozenset[str]) -> bool:
    for sub in ast.walk(func_node):
        if isinstance(sub, ast.Call):
            _, fname = _call_name(sub)
            if fname in names:
                return True
    return False


def _line_snippet(lines: Sequence[str], lineno: int) -> str:
    if 1 <= lineno <= len(lines):
        return lines[lineno - 1].strip()
    return ""


def _decorator_is_route(dec: ast.AST) -> bool:
    target = dec.func if isinstance(dec, ast.Call) else dec
    if isinstance(target, ast.Attribute) and target.attr in _ROUTE_DECORATOR_ATTRS:
        return True
    return False


def _decorator_is_auth(dec: ast.AST) -> bool:
    return bool(_collect_names(dec) & _AUTH_MARKERS) or any(
        isinstance(n, ast.Attribute) and n.attr in _AUTH_MARKERS for n in ast.walk(dec)
    )


def _func_has_auth(func_node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    if any(_decorator_is_auth(d) for d in func_node.decorator_list):
        return True
    for default in (*func_node.args.defaults, *func_node.args.kw_defaults):
        if default is not None and _decorator_is_auth(default):
            return True
    return _func_contains_call(func_node, _AUTH_MARKERS)


def _func_param_names(func_node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    params: set[str] = set()
    for arg in (
        *func_node.args.posonlyargs,
        *func_node.args.args,
        *func_node.args.kwonlyargs,
    ):
        params.add(arg.arg)
    if func_node.args.vararg:
        params.add(func_node.args.vararg.arg)
    if func_node.args.kwarg:
        params.add(func_node.args.kwarg.arg)
    return params


_MAX_SOURCE_BYTES = 16 * 1024 * 1024
_SCANNABLE_SUFFIXES = frozenset({".py", ".ts", ".mts", ".js", ".mjs"})


def _read_source_file(path_or_source: str | Path, *, base_dir: str | Path | None = None) -> tuple[str, str]:
    path = resolve_confined_path(base_dir, path_or_source) if base_dir is not None else Path(path_or_source)
    path_str = str(path).replace("\\", "/")
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    before: os.stat_result | None = None
    if nofollow == 0:
        before = os.lstat(path)
        is_junction = getattr(path, "is_junction", None)
        if stat.S_ISLNK(before.st_mode) or (callable(is_junction) and is_junction()):
            raise OSError(errno.ELOOP, "refusing symlink or junction", path_str)
    flags = os.O_RDONLY | nofollow | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(str(path), flags)
    try:
        opened = os.fstat(fd)
        if before is not None and not os.path.samestat(before, opened):
            raise OSError(errno.ELOOP, "path changed during open (TOCTOU)", path_str)
        if not stat.S_ISREG(opened.st_mode):
            raise ValueError(f"target is not a regular file: {path_str}")
        chunks: list[bytes] = []
        total = 0
        limit = _MAX_SOURCE_BYTES + 1
        while total < limit:
            buf = os.read(fd, min(65536, limit - total))
            if not buf:
                break
            chunks.append(buf)
            total += len(buf)
        if total > _MAX_SOURCE_BYTES:
            raise ValueError(f"source file exceeds {_MAX_SOURCE_BYTES} bytes: {path_str}")
        return path_str, b"".join(chunks).decode("utf-8")
    finally:
        os.close(fd)


def _extract_mcp_tool_annotations(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[dict[str, bool], bool] | None:
    found = False
    ann: dict[str, bool] = {}
    indeterminate = False
    for d in fn.decorator_list:
        t = d.func if isinstance(d, ast.Call) else d
        if not ((isinstance(t, ast.Attribute) and t.attr in {"tool", "register_tool"}) or (isinstance(t, ast.Name) and t.id in {"tool", "register_tool"})):
            continue
        found = True
        if isinstance(d, ast.Call):
            for kw in d.keywords:
                if kw.arg is None:
                    indeterminate = True
                elif kw.arg in {"readOnlyHint", "destructiveHint"}:
                    if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, bool):
                        val = kw.value.value
                        if kw.arg in ann and ann[kw.arg] != val:
                            indeterminate = True
                        ann[kw.arg] = val
                    else:
                        indeterminate = True
                elif kw.arg == "annotations":
                    if isinstance(kw.value, ast.Dict):
                        for k, v in zip(kw.value.keys, kw.value.values):
                            if k is None or not isinstance(k, ast.Constant):
                                indeterminate = True
                            elif k.value in {"readOnlyHint", "destructiveHint"}:
                                if isinstance(v, ast.Constant) and isinstance(v.value, bool):
                                    key = str(k.value)
                                    if key in ann and ann[key] != v.value:
                                        indeterminate = True
                                    ann[key] = v.value
                                else:
                                    indeterminate = True
                    elif isinstance(kw.value, ast.Call):
                        if kw.value.args:
                            indeterminate = True
                        for ak in kw.value.keywords:
                            if ak.arg is None:
                                indeterminate = True
                            elif ak.arg in {"readOnlyHint", "destructiveHint"}:
                                if isinstance(ak.value, ast.Constant) and isinstance(ak.value.value, bool):
                                    if ak.arg in ann and ann[ak.arg] != ak.value.value:
                                        indeterminate = True
                                    ann[ak.arg] = ak.value.value
                                else:
                                    indeterminate = True
                    else:
                        indeterminate = True
    return (ann, indeterminate) if found else None


def _collect_str_bindings(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, list[ast.AST]]:
    bindings: dict[str, list[ast.AST]] = {}
    for sub in ast.walk(fn):
        if isinstance(sub, ast.Assign):
            for tgt in sub.targets:
                if isinstance(tgt, ast.Name):
                    bindings.setdefault(tgt.id, []).append(sub.value)
        elif isinstance(sub, ast.AnnAssign) and isinstance(sub.target, ast.Name) and sub.value is not None:
            bindings.setdefault(sub.target.id, []).append(sub.value)
    return bindings


def _sql_texts(node: ast.AST, bindings: dict[str, list[ast.AST]], seen: set[str] | None = None) -> tuple[list[str], bool]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value], False
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for val in node.values:
            if isinstance(val, ast.Constant) and isinstance(val.value, str):
                parts.append(val.value)
            else:
                parts.append(" X ")
        return ["".join(parts)], True
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        lt, ld = _sql_texts(node.left, bindings, seen)
        if isinstance(node.op, ast.Add):
            rt, rd = _sql_texts(node.right, bindings, seen)
            return [a + b for a in (lt or [" X "]) for b in (rt or [" X "])], ld or rd or not lt or not rt
        return lt, True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        base_t, _ = _sql_texts(node.func.value, bindings, seen)
        return base_t, True
    if isinstance(node, ast.Name):
        visited = set() if seen is None else seen
        if node.id in visited:
            return [], True
        rhs = bindings.get(node.id)
        if not rhs:
            return [], True
        visited2 = visited | {node.id}
        out: list[str] = []
        dyn = False
        for expr in rhs:
            t, d = _sql_texts(expr, bindings, visited2)
            out.extend(t)
            dyn = dyn or d
        return out, dyn
    return [], True


def _handler_mutations(fn: ast.FunctionDef | ast.AsyncFunctionDef, resolve_call: Callable[[ast.Call], tuple[str | None, str]]) -> tuple[list[str], list[str]]:
    muts: set[str] = set()
    destr: set[str] = set()
    bindings = _collect_str_bindings(fn)
    for s in ast.walk(fn):
        if not isinstance(s, ast.Call):
            continue
        ow, nm = resolve_call(s)
        if (ow == "subprocess" and nm in _SUBPROCESS_FUNCS) or (ow == "os" and nm in _OS_SHELL_FUNCS) or nm == "create_subprocess_shell":
            muts.add(nm); destr.add(nm)
        elif (ow == "os" and nm in _FILE_OPS_OS) or (ow == "shutil" and nm in _FILE_OPS_SHUTIL):
            muts.add(f"{ow}.{nm}")
            if nm in {"remove", "unlink", "rmdir", "rmtree"}: destr.add(f"{ow}.{nm}")
        elif nm in {"write_text", "write_bytes", "unlink", "rmdir", "mkdir", "touch"}:
            muts.add(nm)
            if nm in {"unlink", "rmdir"}: destr.add(nm)
        elif nm == "open" and (ow in {None, "builtins", "io"} or isinstance(s.func, ast.Attribute)):
            is_builtin_open = isinstance(s.func, ast.Name) or ow in {"builtins", "io"}
            mode_node: ast.AST | None = next((kw.value for kw in s.keywords if kw.arg == "mode"), None)
            if mode_node is None:
                if is_builtin_open and len(s.args) >= 2:
                    mode_node = s.args[1]
                elif not is_builtin_open and len(s.args) >= 1:
                    mode_node = s.args[0]
            if mode_node is not None:
                if isinstance(mode_node, ast.Constant) and isinstance(mode_node.value, str):
                    if any(c in mode_node.value for c in "wax+"):
                        muts.add(f"open({mode_node.value!r})")
                else:
                    muts.add("open(dynamic)")
        elif isinstance(s.func, ast.Attribute) and nm in _HTTP_MUTATING_METHODS:
            muts.add(f"{ow or 'http'}.{nm}")
            if nm == "delete": destr.add(f"{ow or 'http'}.{nm}")
        elif nm in {"execute", "executemany", "executescript"} and s.args:
            texts, is_dyn = _sql_texts(s.args[0], bindings)
            matched_write = False
            for q in texts:
                if _SQL_MUTATING_RE.search(q):
                    muts.add("sql.write"); matched_write = True
                if _SQL_DESTRUCTIVE_RE.search(q):
                    destr.add("sql.destructive")
            non_empty = [q.lstrip() for q in texts if q.strip()]
            if is_dyn and not matched_write and not (non_empty and all(q.upper().startswith("SELECT ") and ";" not in q for q in non_empty)):
                muts.add("sql.dynamic")
    return sorted(muts), sorted(destr)


def _skip_ws_and_comments(text: str, pos: int) -> int:
    n = len(text)
    while pos < n:
        ch = text[pos]
        if ch.isspace():
            pos += 1
        elif ch == "/" and pos + 1 < n and text[pos + 1] == "/":
            nl = text.find("\n", pos + 2)
            pos = n if nl < 0 else nl + 1
        elif ch == "/" and pos + 1 < n and text[pos + 1] == "*":
            end_c = text.find("*/", pos + 2)
            pos = n if end_c < 0 else end_c + 2
        else:
            break
    return pos


def _brace_slice(text: str, start: int) -> tuple[str, int]:
    n = len(text)
    if start < 0 or start >= n or text[start] != "{":
        return "", start
    i, depth = start, 0
    tpl_stack: list[int] = []
    in_quote: str | None = None
    while i < n:
        ch = text[i]
        if in_quote is not None:
            if ch == "\\":
                i += 2; continue
            if in_quote == "`" and ch == "$" and i + 1 < n and text[i + 1] == "{":
                tpl_stack.append(depth); depth += 1; in_quote = None; i += 2; continue
            if ch == in_quote:
                in_quote = None
            i += 1; continue
        if ch == "/" and i + 1 < n:
            if text[i + 1] == "/":
                nl = text.find("\n", i + 2)
                i = n if nl < 0 else nl + 1; continue
            if text[i + 1] == "*":
                end_c = text.find("*/", i + 2)
                i = n if end_c < 0 else end_c + 2; continue
        if ch in {"'", '"', "`"}:
            in_quote = ch; i += 1; continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if tpl_stack and depth == tpl_stack[-1]:
                tpl_stack.pop(); in_quote = "`"
            elif depth == 0:
                return text[start : i + 1], i + 1
        i += 1
    return "", start


def _paren_or_arg_slice(text: str, start: int) -> str:
    """Slice arrow-expression handler body until unmatched ')' or top-level ','."""
    n = len(text)
    i = start
    p_depth = b_depth = k_depth = 0
    in_quote: str | None = None
    tpl_stack: list[int] = []
    while i < n:
        ch = text[i]
        if in_quote is not None:
            if ch == "\\":
                i += 2; continue
            if in_quote == "`" and ch == "$" and i + 1 < n and text[i + 1] == "{":
                tpl_stack.append(b_depth); b_depth += 1; in_quote = None; i += 2; continue
            if ch == in_quote:
                in_quote = None
            i += 1; continue
        if ch == "/" and i + 1 < n:
            if text[i + 1] == "/":
                nl = text.find("\n", i + 2); i = n if nl < 0 else nl + 1; continue
            if text[i + 1] == "*":
                end_c = text.find("*/", i + 2); i = n if end_c < 0 else end_c + 2; continue
        if ch in {"'", '"', "`"}:
            in_quote = ch; i += 1; continue
        if ch == "(": p_depth += 1
        elif ch == ")":
            if p_depth == 0 and b_depth == 0 and k_depth == 0:
                return text[start:i]
            p_depth = max(0, p_depth - 1)
        elif ch == "{": b_depth += 1
        elif ch == "}":
            b_depth = max(0, b_depth - 1)
            if tpl_stack and b_depth == tpl_stack[-1]:
                tpl_stack.pop(); in_quote = "`"
        elif ch == "[": k_depth += 1
        elif ch == "]": k_depth = max(0, k_depth - 1)
        elif ch == "," and p_depth == 0 and b_depth == 0 and k_depth == 0:
            return text[start:i]
        i += 1
    return text[start:]


def _ts_scan_balanced(text: str, pos: int, open_ch: str, close_ch: str) -> int:
    depth, in_quote, b_depth, tpl_stack, i, n = 0, None, 0, [], pos, len(text)
    while i < n:
        ch = text[i]
        if in_quote is not None:
            if ch == "\\":
                i += 2; continue
            if in_quote == "`" and ch == "$" and i + 1 < n and text[i + 1] == "{":
                tpl_stack.append(b_depth); b_depth += 1; in_quote = None; i += 2; continue
            if ch == in_quote:
                in_quote = None
            i += 1; continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            nl = text.find("\n", i + 2); i = n if nl < 0 else nl + 1; continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            end_c = text.find("*/", i + 2); i = n if end_c < 0 else end_c + 2; continue
        if ch in {"'", '"', "`"}:
            in_quote = ch; i += 1; continue
        if ch == "{":
            b_depth += 1
        elif ch == "}":
            b_depth = max(0, b_depth - 1)
            if tpl_stack and b_depth == tpl_stack[-1]:
                tpl_stack.pop(); in_quote = "`"
        if ch == open_ch:
            depth += 1
        elif ch == close_ch and not (close_ch == ">" and i > 0 and text[i - 1] == "="):
            depth -= 1
            if depth == 0:
                return _skip_ws_and_comments(text, i + 1)
        i += 1
    return n


def _ts_skip_return_type(text: str, pos: int, *, for_arrow: bool) -> int:
    if pos >= len(text) or text[pos] != ":":
        return pos
    i = _skip_ws_and_comments(text, pos + 1)
    p_d = b_d = k_d = a_d = 0
    in_quote: str | None = None
    tpl_stack: list[int] = []
    expect_type, n = True, len(text)
    while i < n:
        ch = text[i]
        if in_quote is not None:
            if ch == "\\":
                i += 2; continue
            if in_quote == "`" and ch == "$" and i + 1 < n and text[i + 1] == "{":
                tpl_stack.append(b_d); b_d += 1; in_quote = None; i += 2; continue
            if ch == in_quote:
                in_quote = None; expect_type = False
            i += 1; continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            nl = text.find("\n", i + 2); i = n if nl < 0 else nl + 1; continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            end_c = text.find("*/", i + 2); i = n if end_c < 0 else end_c + 2; continue
        if ch in {"'", '"', "`"}:
            in_quote = ch; i += 1; continue
        if p_d == 0 and b_d == 0 and k_d == 0 and a_d == 0:
            if for_arrow and text.startswith("=>", i):
                return i
            if not for_arrow and ch == "{" and not expect_type:
                return i
        if ch == "(": p_d += 1; expect_type = True
        elif ch == ")": p_d = max(0, p_d - 1); expect_type = False
        elif ch == "{": b_d += 1; expect_type = True
        elif ch == "}":
            b_d = max(0, b_d - 1)
            if tpl_stack and b_d == tpl_stack[-1]:
                tpl_stack.pop(); in_quote = "`"
            else:
                expect_type = False
        elif ch == "[": k_d += 1
        elif ch == "]": k_d = max(0, k_d - 1); expect_type = False
        elif ch == "<": a_d += 1; expect_type = True
        elif ch == ">" and a_d > 0 and not (i > 0 and text[i - 1] == "="): a_d -= 1; expect_type = False
        elif ch in {"|", "&", ",", "?", ":"}: expect_type = True
        elif ch.isalnum() or ch in "_$":
            j = i
            while j < n and (text[j].isalnum() or text[j] in "_$"):
                j += 1
            expect_type = text[i:j] in {"is", "asserts", "keyof", "typeof", "readonly", "infer", "extends"}
            i = j; continue
        i += 1
    return n


def _ts_handler_body(text: str, mend: int) -> str:
    pos = _skip_ws_and_comments(text, mend)
    if pos >= len(text) or text[pos] != ",":
        return ""
    pos = _skip_ws_and_comments(text, pos + 1)
    if text.startswith("async", pos) and (pos + 5 >= len(text) or not (text[pos + 5].isalnum() or text[pos + 5] == "_")):
        pos = _skip_ws_and_comments(text, pos + 5)
    if text.startswith("function", pos) and (pos + 8 >= len(text) or not (text[pos + 8].isalnum() or text[pos + 8] == "_")):
        pos = _skip_ws_and_comments(text, pos + 8)
        if pos < len(text) and text[pos] == "*":
            pos = _skip_ws_and_comments(text, pos + 1)
        while pos < len(text) and (text[pos].isalnum() or text[pos] in "_$"):
            pos += 1
        pos = _skip_ws_and_comments(text, pos)
        if pos < len(text) and text[pos] == "<":
            pos = _ts_scan_balanced(text, pos, "<", ">")
        if pos < len(text) and text[pos] == "(":
            pos = _ts_scan_balanced(text, pos, "(", ")")
        if pos < len(text) and text[pos] == ":":
            pos = _ts_skip_return_type(text, pos, for_arrow=False)
        return _brace_slice(text, pos)[0] if pos < len(text) and text[pos] == "{" else ""
    if pos < len(text) and text[pos] == "<":
        pos = _ts_scan_balanced(text, pos, "<", ">")
    if pos < len(text) and text[pos] == "(":
        pos = _ts_scan_balanced(text, pos, "(", ")")
    else:
        while pos < len(text) and (text[pos].isalnum() or text[pos] in "_$"):
            pos += 1
        pos = _skip_ws_and_comments(text, pos)
    if pos < len(text) and text[pos] == ":":
        pos = _ts_skip_return_type(text, pos, for_arrow=True)
    if text.startswith("=>", pos):
        pos = _skip_ws_and_comments(text, pos + 2)
        if pos < len(text) and text[pos] == "{":
            return _brace_slice(text, pos)[0]
        return _paren_or_arg_slice(text, pos)
    if pos < len(text) and text[pos] == "{":
        return _brace_slice(text, pos)[0]
    return ""


def scan_ts_tool_server(
    path_or_source: str | Path,
    *,
    source: str | None = None,
    base_dir: str | Path | None = None,
) -> list[Finding]:
    """Regex/brace CE-MCP-ANNOT-001 scanner for @modelcontextprotocol/server TS SDK v1/v2."""
    if source is None:
        ps, text = _read_source_file(path_or_source, base_dir=base_dir)
    else:
        ps = str(path_or_source).replace("\\", "/")
        text = source
    lines, meta, out = text.splitlines(), RULE_META["CE-MCP-ANNOT-001"], []
    for m in _TS_TOOL_REG_RE.finditer(text):
        meta_blk, mend = _brace_slice(text, m.end() - 1)
        body = _ts_handler_body(text, mend)
        ro_m, ds_m = _TS_ANNOT_READONLY_RE.search(meta_blk), _TS_ANNOT_DESTRUCT_RE.search(meta_blk)
        ro, ds = (ro_m.group(1) == "true" if ro_m else None), (ds_m.group(1) == "true" if ds_m else None)
        ln = text.count("\n", 0, m.start()) + 1
        if ro is True and _TS_MUTATION_RE.search(body):
            out.append(Finding("CE-MCP-ANNOT-001", meta["cwe"], meta["asvs"], meta["severity"], ps, ln, 0, f"TS MCP tool {m.group(1)!r} readOnlyHint=true contradicts mutations.", _line_snippet(lines, ln)))
        elif ds is not True and _TS_DESTRUCT_RE.search(body):
            out.append(Finding("CE-MCP-ANNOT-001", meta["cwe"], meta["asvs"], meta["severity"], ps, ln, 0, f"TS MCP tool {m.group(1)!r} omits destructiveHint=true.", _line_snippet(lines, ln)))
    return out


def _check_annot_001(node: ast.FunctionDef | ast.AsyncFunctionDef, resolve_call, add) -> None:
    parsed = _extract_mcp_tool_annotations(node)
    if parsed is None: return
    ann, indeterminate = parsed
    muts, destr = _handler_mutations(node, resolve_call)
    if indeterminate:
        add("CE-MCP-ANNOT-001", node, f"MCP tool '{node.name}' has indeterminate safety annotations (fail-closed).")
    elif ann.get("readOnlyHint") is True and muts:
        add("CE-MCP-ANNOT-001", node, f"MCP tool '{node.name}' readOnlyHint=True contradicts {', '.join(muts)}.")
    elif ann.get("destructiveHint") is not True and destr:
        add("CE-MCP-ANNOT-001", node, f"MCP tool '{node.name}' omits destructiveHint=True for {', '.join(destr)}.")


def scan_python_tool_server(
    path_or_source: str | Path,
    *,
    source: str | None = None,
    base_dir: str | Path | None = None,
) -> list[Finding]:
    """Statically scan Python source for MCP / tool-server vulnerability classes."""
    if source is None:
        path_str, text = _read_source_file(path_or_source, base_dir=base_dir)
    else:
        path_str = str(path_or_source).replace("\\", "/")
        text = source

    tree = ast.parse(text, filename=path_str)
    lines = text.splitlines()
    mod_aliases, sym_aliases = _collect_import_aliases(tree)
    findings: list[Finding] = []
    seen: set[tuple[str, int, int]] = set()

    def resolve_call(node: ast.Call) -> tuple[str | None, str]:
        owner, name = _call_name(node)
        if owner is not None and owner in mod_aliases:
            return mod_aliases[owner], name
        if owner is None and name in sym_aliases:
            return sym_aliases[name]
        return owner, name

    def add(rule_id: str, node: ast.AST, message: str) -> None:
        lineno = getattr(node, "lineno", 1)
        col = getattr(node, "col_offset", 0)
        key = (rule_id, lineno, col)
        if key in seen:
            return
        seen.add(key)
        meta = RULE_META[rule_id]
        findings.append(
            Finding(
                rule_id=rule_id,
                cwe=meta["cwe"],
                asvs=meta["asvs"],
                severity=meta["severity"],
                path=path_str,
                line=lineno,
                col=col,
                message=message,
                snippet=_line_snippet(lines, lineno),
            )
        )

    def scan_call(node: ast.Call, func_ctx: ast.FunctionDef | ast.AsyncFunctionDef | None) -> None:
        owner, name = resolve_call(node)

        # CE-MCP-SHELL-001
        if (
            (owner == "os" and (name in _OS_SHELL_FUNCS or name.startswith(("exec", "spawn"))))
            or (owner == "commands" and name in {"getoutput", "getstatusoutput"})
        ):
            add("CE-MCP-SHELL-001", node, f"Avoid shell execution via {owner}.{name}().")

        # CE-MCP-SHELL-002
        if (owner == "subprocess" and name in _SUBPROCESS_FUNCS) or name == "create_subprocess_shell":
            if name == "create_subprocess_shell" or _is_shell_suspicious(node):
                add(
                    "CE-MCP-SHELL-002",
                    node,
                    f"Avoid shell execution via {name}() with shell=True or dynamic shell kwargs.",
                )

        # CE-MCP-EXEC-001
        if owner in {None, "builtins"} and name in {"eval", "exec"}:
            add("CE-MCP-EXEC-001", node, f"Avoid dynamic code execution via {name}().")
        elif owner in {None, "builtins"} and name == "compile":
            mode_val = None
            if len(node.args) >= 3 and isinstance(node.args[2], ast.Constant):
                mode_val = node.args[2].value
            for kw in node.keywords:
                if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                    mode_val = kw.value.value
            if mode_val in {"exec", "eval", "single"}:
                add("CE-MCP-EXEC-001", node, f"Avoid dynamic compile(..., mode={mode_val!r}).")

        # CE-MCP-ARG-001
        if owner == "subprocess" and name in _SUBPROCESS_FUNCS:
            cmd_nodes = ([node.args[0]] if node.args else []) + [
                kw.value for kw in node.keywords if kw.arg == "args"
            ]
            if cmd_nodes:
                cmd_names: set[str] = set()
                for cn in cmd_nodes:
                    cmd_names |= _collect_names(cn)
                if func_ctx is not None:
                    tainted_args = _collect_tainted_vars(func_ctx, _RAW_ARG_NAMES)
                    validated_args = _vars_validated_by(func_ctx, _ARG_VALIDATION_FUNCS)
                    raw_hits = sorted((cmd_names & tainted_args) - validated_args)
                else:
                    raw_hits = sorted(cmd_names & _RAW_ARG_NAMES)
                if raw_hits:
                    add(
                        "CE-MCP-ARG-001",
                        node,
                        f"Unvalidated argument pass-through ({', '.join(raw_hits)}) to subprocess.{name}().",
                    )

        # CE-MCP-AUTH-001: wildcard host binding
        if name in {"run", "HTTPServer", "ThreadingHTTPServer", "bind"}:
            for kw in node.keywords:
                if kw.arg == "host" and isinstance(kw.value, ast.Constant) and kw.value.value in _WILDCARD_HOSTS:
                    add(
                        "CE-MCP-AUTH-001",
                        node,
                        f"Daemon/server binds to wildcard interface {kw.value.value!r}.",
                    )
            if node.args and isinstance(node.args[0], ast.Tuple) and node.args[0].elts:
                first_el = node.args[0].elts[0]
                if isinstance(first_el, ast.Constant) and first_el.value in _WILDCARD_HOSTS:
                    add(
                        "CE-MCP-AUTH-001",
                        node,
                        f"Server socket binds to wildcard interface {first_el.value!r}.",
                    )
        if name == "add_url_rule":
            add(
                "CE-MCP-AUTH-001",
                node,
                "Route registered via add_url_rule(); verify authentication middleware is enforced.",
            )
        # CE-MCP-LEASE-001: non-loopback chaos-control/shaft --http bind literal in args/keywords
        if (name in {"run", "Popen", "call", "check_call", "check_output"} and owner in {"subprocess", None}) or (
            name == "add_argument"
        ):
            def _is_unsafe_bind(raw_target: str) -> bool:
                def _ip_unsafe(text: str) -> bool | None:
                    try:
                        ip = ipaddress.ip_address(text.strip().casefold().strip("[]"))
                    except ValueError:
                        return None
                    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
                        return not ip.ipv4_mapped.is_loopback
                    return not ip.is_loopback

                direct = _ip_unsafe(raw_target)
                if direct is not None:
                    return direct
                try:
                    parsed = urllib.parse.urlparse(raw_target if "://" in raw_target else f"http://{raw_target}")
                    host = (parsed.hostname or "").strip().casefold().strip("[]")
                except ValueError:
                    host = ""
                if not host:
                    rest = raw_target.split("://", 1)[-1].split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
                    fallback = _ip_unsafe(rest)
                    return bool(fallback) if fallback is not None else False
                if host == "localhost":
                    return False
                ip_res = _ip_unsafe(host)
                return bool(ip_res) if ip_res is not None else False

            seq_nodes: list[ast.AST] = []
            for arg in node.args:
                if isinstance(arg, (ast.List, ast.Tuple)):
                    seq_nodes.extend(arg.elts)
                else:
                    seq_nodes.append(arg)
            for kw in node.keywords:
                if kw.arg == "args" and isinstance(kw.value, (ast.List, ast.Tuple)):
                    seq_nodes.extend(kw.value.elts)
            if name == "add_argument":
                arg_vals = [e.value for e in seq_nodes if isinstance(e, ast.Constant) and isinstance(e.value, str)]
                if any(a in {"--http", "--host", "--bind"} for a in arg_vals):
                    for kw in node.keywords:
                        if kw.arg == "default" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                            if _is_unsafe_bind(kw.value.value):
                                add(
                                    "CE-MCP-LEASE-001",
                                    node,
                                    f"Non-loopback MCP bind default {kw.value.value!r} without TLS/SPKI violates loopback-default lease policy.",
                                )
            else:
                for idx, elt in enumerate(seq_nodes):
                    if not (isinstance(elt, ast.Constant) and isinstance(elt.value, str)):
                        continue
                    flag, eq, val = elt.value.partition("=")
                    if flag not in {"--http", "--host", "--bind"}:
                        continue
                    target = ""
                    if eq:
                        target = val
                    elif idx + 1 < len(seq_nodes) and isinstance(seq_nodes[idx + 1], ast.Constant) and isinstance(seq_nodes[idx + 1].value, str):
                        target = seq_nodes[idx + 1].value
                    if target and _is_unsafe_bind(target):
                        add(
                            "CE-MCP-LEASE-001",
                            node,
                            f"Non-loopback MCP bind {target!r} without TLS/SPKI violates loopback-default lease policy.",
                        )
        # CE-MCP-LEASE-001: unleased mutating shaft.call_tool / chaos_control.dispatch
        if name in {"call_tool", "dispatch"} and owner in {"shaft", "chaos_control"}:
            has_lease = any(kw.arg in {"lease", "approval_lease", "lease_id"} for kw in node.keywords)
            if not has_lease:
                add(
                    "CE-MCP-LEASE-001",
                    node,
                    f"{owner}.{name}() called without explicit approval lease argument.",
                )

        # CE-MCP-PATH-001: unconfined file operations inside a function
        if func_ctx is not None:
            params = _func_param_names(func_ctx)
            is_file_op = (
                (owner in {None, "builtins"} and name == "open")
                or (owner == "os" and name in _FILE_OPS_OS)
                or (owner == "shutil" and name in _FILE_OPS_SHUTIL)
                or (isinstance(node.func, ast.Attribute) and name in _FILE_OPS_METHOD)
            )
            if is_file_op:
                tainted_paths = _collect_tainted_vars(func_ctx, params)
                confined_paths = _vars_validated_by(func_ctx, _PATH_CONFINEMENT_FUNCS)
                arg_names: set[str] = set()
                if owner == "shutil" and name in _FILE_OPS_SHUTIL:
                    for arg in node.args[:2]:
                        arg_names |= _collect_names(arg)
                elif node.args:
                    arg_names |= _collect_names(node.args[0])
                for kw in node.keywords:
                    if kw.arg in {"file", "src", "dst", "path"}:
                        arg_names |= _collect_names(kw.value)
                if isinstance(node.func, ast.Attribute) and name in _FILE_OPS_METHOD:
                    arg_names |= _collect_names(node.func.value)
                tainted = sorted((arg_names & tainted_paths) - confined_paths)
                if tainted:
                    add(
                        "CE-MCP-PATH-001",
                        node,
                        f"File operation {name}() uses unconfined parameter(s): {', '.join(tainted)}.",
                    )

    def walk(node: ast.AST, func_ctx: ast.FunctionDef | ast.AsyncFunctionDef | None) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _check_annot_001(node, resolve_call, add)
            if any(_decorator_is_route(d) for d in node.decorator_list) and not _func_has_auth(node):
                add(
                    "CE-MCP-AUTH-001",
                    node,
                    f"Route handler '{node.name}' lacks explicit authentication guard/dependency.",
                )
            # Flag unvalidated raw arg extension into command lists even if passed indirectly
            if not _func_contains_call(node, _ARG_VALIDATION_FUNCS):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call):
                        _, fname = _call_name(sub)
                        if fname == "extend" and sub.args and (_collect_names(sub.args[0]) & _RAW_ARG_NAMES):
                            raw_hits = sorted(_collect_names(sub.args[0]) & _RAW_ARG_NAMES)
                            add(
                                "CE-MCP-ARG-001",
                                sub,
                                f"Unvalidated argument list extension ({', '.join(raw_hits)}) without allowlist check.",
                            )
            for child in ast.iter_child_nodes(node):
                walk(child, node)
            return
        if isinstance(node, ast.Call):
            scan_call(node, func_ctx)
        for child in ast.iter_child_nodes(node):
            walk(child, func_ctx)

    walk(tree, None)
    findings.sort(key=lambda f: (f.path, f.line, f.col, f.rule_id))
    return findings


def _read_bounded(stream: Any, limit: int, chunks: list[bytes], flag: list[bool]) -> None:
    total = 0
    try:
        while True:
            chunk = stream.read(4096)
            if not chunk:
                break
            remaining = limit - total
            if remaining > 0:
                chunks.append(chunk[:remaining])
                total += min(len(chunk), remaining)
            if len(chunk) > max(remaining, 0):
                flag[0] = True
    finally:
        stream.close()


class BoundedSubprocessRunner:
    """Safe subprocess wrapper enforcing shell=False, allowlists, timeout, and output caps."""

    def __init__(
        self,
        allowed_executables: Iterable[str],
        *,
        allowed_flags: Mapping[str, Iterable[str]] | Iterable[str] | None = None,
        timeout_seconds: float = 15.0,
        max_output_bytes: int = 65536,
        use_operand_separator: bool = True,
    ) -> None:
        self.allowed_executables = frozenset(allowed_executables)
        self._per_exe_flags: dict[str, frozenset[str]] | None = None
        self._global_flags: frozenset[str] | None = None
        if isinstance(allowed_flags, Mapping):
            self._per_exe_flags = {k: frozenset(v) for k, v in allowed_flags.items()}
        elif allowed_flags is not None:
            self._global_flags = frozenset(allowed_flags)
        self.timeout_seconds = float(timeout_seconds)
        self.max_output_bytes = int(max_output_bytes)
        self.use_operand_separator = bool(use_operand_separator)

    def build_argv(
        self,
        executable: str,
        flags: Sequence[str] = (),
        operands: Sequence[str] = (),
    ) -> list[str]:
        if not executable or "\x00" in executable:
            raise ValueError("Invalid executable name")
        if executable in self.allowed_executables:
            resolved_exe = executable
            exe_key = executable
            if os.sep not in executable and (os.altsep is None or os.altsep not in executable):
                found = shutil.which(executable)
                if found is None:
                    raise FileNotFoundError(f"Allowlisted executable not found in PATH: {executable}")
                resolved_exe = str(Path(found).resolve())
        else:
            raise PermissionError(f"Executable not allowlisted: {executable}")

        if self._per_exe_flags is not None:
            allowed = self._per_exe_flags.get(exe_key, frozenset())
        else:
            allowed = self._global_flags or frozenset()

        argv: list[str] = [resolved_exe]
        for flag in flags:
            if "\x00" in flag or not flag.startswith("-"):
                raise ValueError(f"Invalid flag token: {flag!r}")
            flag_name = flag.split("=", 1)[0]
            if flag_name not in allowed:
                raise PermissionError(f"Flag not allowlisted for {exe_key}: {flag_name}")
            argv.append(flag)

        if operands:
            if self.use_operand_separator:
                argv.append("--")
            for operand in operands:
                if "\x00" in operand:
                    raise ValueError("NUL byte in operand")
                argv.append(operand)
        return argv

    def run(
        self,
        executable: str,
        flags: Sequence[str] = (),
        operands: Sequence[str] = (),
        *,
        cwd: str | Path | None = None,
        env: Mapping[str, str] | None = None,
    ) -> RunResult:
        argv = self.build_argv(executable, flags=flags, operands=operands)
        cwd_str = str(cwd) if cwd is not None else None
        env_map = dict(env) if env is not None else None
        if os.name == "posix":
            proc = subprocess.Popen(  # nosec B603 - allowlisted argv, shell=False
                argv,
                shell=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=cwd_str,
                env=env_map,
                start_new_session=True,
            )
        else:
            cflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            proc = subprocess.Popen(  # nosec B603 - allowlisted argv, shell=False
                argv,
                shell=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=cwd_str,
                env=env_map,
                creationflags=cflags,
            )
        stdout_chunks: list[bytes] = []
        stderr_chunks: list[bytes] = []
        out_trunc = [False]
        err_trunc = [False]

        t_out = threading.Thread(
            target=_read_bounded,
            args=(proc.stdout, self.max_output_bytes, stdout_chunks, out_trunc),
            daemon=True,
        )
        t_err = threading.Thread(
            target=_read_bounded,
            args=(proc.stderr, self.max_output_bytes, stderr_chunks, err_trunc),
            daemon=True,
        )
        t_out.start()
        t_err.start()

        timed_out = False
        try:
            proc.wait(timeout=self.timeout_seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
            self._terminate_group(proc)
            try:
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                pass
        finally:
            t_out.join(timeout=2.0)
            t_err.join(timeout=2.0)
            for stream in (proc.stdout, proc.stderr):
                if stream is not None and not stream.closed:
                    try:
                        stream.close()
                    except OSError:
                        pass
        return RunResult(
            returncode=None if timed_out else proc.returncode,
            stdout=b"".join(stdout_chunks),
            stderr=b"".join(stderr_chunks),
            timed_out=timed_out,
            truncated=out_trunc[0] or err_trunc[0],
        )

    @staticmethod
    def _terminate_group(proc: subprocess.Popen[Any]) -> None:
        if os.name == "posix" and hasattr(os, "killpg"):
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                return
            except (ProcessLookupError, PermissionError, OSError):
                pass
        elif os.name == "nt":
            sys_root = os.environ.get("SystemRoot") or r"C:\Windows"
            taskkill_exe = Path(sys_root) / "System32" / "taskkill.exe"
            if taskkill_exe.is_file():
                try:
                    cp = subprocess.run(  # nosec B603 - fixed System32 argv, no shell
                        [str(taskkill_exe), "/T", "/F", "/PID", str(proc.pid)],
                        shell=False,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=5.0,
                        check=False,
                    )
                    if cp.returncode == 0:
                        return
                except (OSError, subprocess.SubprocessError):
                    pass
        try:
            proc.kill()
        except OSError:
            pass


class ContextTTLCache:
    """Thread-safe monotonic TTL + LRU + max-byte cache for tool-server context."""

    def __init__(
        self,
        *,
        max_entries: int = 256,
        max_bytes: int = 1_048_576,
        default_ttl_seconds: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if (
            max_entries <= 0
            or max_bytes <= 0
            or not math.isfinite(default_ttl_seconds)
            or default_ttl_seconds <= 0
        ):
            raise ValueError("max_entries, max_bytes, and finite default_ttl_seconds must be positive")
        self._max_entries = int(max_entries)
        self._max_bytes = int(max_bytes)
        self._default_ttl = float(default_ttl_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, tuple[Any, float, int]] = OrderedDict()
        self._total_bytes = 0

    @staticmethod
    def _estimate_size(value: Any) -> int:
        if isinstance(value, (bytes, bytearray)):
            return len(value)
        if isinstance(value, str):
            return len(value.encode("utf-8"))
        return len(json.dumps(value, default=str).encode("utf-8"))

    def _evict_expired(self, now: float) -> None:
        expired = [k for k, (_, exp, _) in self._entries.items() if exp <= now]
        for key in expired:
            _, _, size = self._entries.pop(key)
            self._total_bytes -= size

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            now = self._clock()
            self._evict_expired(now)
            item = self._entries.get(key)
            if item is None:
                return default
            value, _, _ = item
            self._entries.move_to_end(key)
            return value

    def set(
        self,
        key: str,
        value: Any,
        *,
        ttl_seconds: float | None = None,
        size_bytes: int | None = None,
    ) -> bool:
        ttl = self._default_ttl if ttl_seconds is None else float(ttl_seconds)
        if not math.isfinite(ttl) or ttl <= 0:
            self.delete(key)
            return False
        key_bytes = len(key.encode("utf-8"))
        val_bytes = self._estimate_size(value) if size_bytes is None else int(size_bytes)
        if val_bytes < 0:
            raise ValueError("size_bytes must be non-negative")
        size = key_bytes + val_bytes
        if size > self._max_bytes:
            return False
        with self._lock:
            now = self._clock()
            self._evict_expired(now)
            if key in self._entries:
                _, _, old_size = self._entries.pop(key)
                self._total_bytes -= old_size
            while self._entries and (
                len(self._entries) >= self._max_entries or self._total_bytes + size > self._max_bytes
            ):
                _, (_, _, evicted_size) = self._entries.popitem(last=False)
                self._total_bytes -= evicted_size
            self._entries[key] = (value, now + ttl, size)
            self._total_bytes += size
        return True

    def delete(self, key: str) -> None:
        with self._lock:
            item = self._entries.pop(key, None)
            if item is not None:
                self._total_bytes -= item[2]

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._total_bytes = 0

    def stats(self) -> dict[str, int]:
        with self._lock:
            now = self._clock()
            self._evict_expired(now)
            return {
                "entries": len(self._entries),
                "total_bytes": self._total_bytes,
                "max_entries": self._max_entries,
                "max_bytes": self._max_bytes,
            }


def resolve_confined_path(root: str | Path, candidate: str | Path) -> Path:
    """Resolve candidate strictly inside root; raise ValueError on escape."""
    root_str = str(root)
    cand_str = str(candidate)
    if not root_str or not cand_str or "\x00" in cand_str or "\x00" in root_str:
        raise ValueError("Invalid path input")
    root_resolved = Path(root).resolve(strict=False)
    cand_path = Path(cand_str)
    joined = cand_path if cand_path.is_absolute() else (root_resolved / cand_path)
    resolved = joined.resolve(strict=False)
    if not resolved.is_relative_to(root_resolved):
        raise ValueError(f"Path escapes confined root: {candidate!r}")
    return resolved


def to_sarif(findings: Sequence[Finding]) -> dict[str, Any]:
    rules = [
        {
            "id": rule_id,
            "name": rule_id,
            "shortDescription": {"text": meta["title"]},
            "properties": {"cwe": meta["cwe"], "asvs": meta["asvs"]},
        }
        for rule_id, meta in sorted(RULE_META.items())
    ]
    results = [
        {
            "ruleId": f.rule_id,
            "level": f.severity,
            "message": {"text": f"{f.message} ({f.cwe}, {f.asvs})"},
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": f.path},
                        "region": {"startLine": f.line, "startColumn": f.col + 1},
                    }
                }
            ],
        }
        for f in findings
    ]
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "chaos-engine-tool-server-guard",
                        "version": "1.0.0",
                        "rules": rules,
                    }
                },
                "results": results,
            }
        ],
    }


def _iter_python_files(targets: Sequence[str]) -> list[Path]:
    files: list[Path] = []
    for raw in targets:
        p = Path(raw)
        if not p.exists():
            raise FileNotFoundError(f"Target does not exist: {raw}")
        if p.is_dir():
            files.extend(sorted(f for f in p.rglob("*") if not f.is_symlink() and f.is_file() and f.suffix in _SCANNABLE_SUFFIXES))
        elif p.suffix in _SCANNABLE_SUFFIXES:
            files.append(p)
    return files


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tool_server_guard",
        description="Static AST guard for Python MCP / agent tool servers.",
    )
    parser.add_argument("paths", nargs="+", help="Python files or directories to scan.")
    fmt = parser.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true", help="Emit JSON findings.")
    fmt.add_argument("--sarif", action="store_true", help="Emit SARIF 2.1.0 findings.")
    parser.add_argument(
        "--fail-on-findings",
        action="store_true",
        help="Exit 1 if one or more findings are reported.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        py_files = _iter_python_files(args.paths)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    all_findings: list[Finding] = []
    try:
        for path in py_files:
            if path.suffix in {".ts", ".mts", ".js", ".mjs"}:
                all_findings.extend(scan_ts_tool_server(path))
            else:
                all_findings.extend(scan_python_tool_server(path))
    except (OSError, SyntaxError, UnicodeDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if args.sarif:
        print(json.dumps(to_sarif(all_findings), indent=2))
    elif args.json:
        print(json.dumps([f.to_dict() for f in all_findings], indent=2))
    else:
        for f in all_findings:
            print(f"{f.path}:{f.line}:{f.col + 1} [{f.rule_id}/{f.cwe}] {f.message}")
        if not all_findings:
            print("OK: 0 findings.")

    return 1 if (args.fail_on_findings and all_findings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
