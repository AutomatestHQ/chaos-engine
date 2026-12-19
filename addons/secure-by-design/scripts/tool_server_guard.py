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
import json
import os
import signal
import subprocess
import sys
import threading
import time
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
}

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
_WILDCARD_HOSTS = frozenset({"0.0.0.0", "::"})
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


def scan_python_tool_server(
    path_or_source: str | Path,
    *,
    source: str | None = None,
) -> list[Finding]:
    """Statically scan Python source for MCP / tool-server vulnerability classes."""
    if source is None:
        path = Path(path_or_source)
        path_str = str(path).replace("\\", "/")
        text = path.read_text(encoding="utf-8")
    else:
        path_str = str(path_or_source).replace("\\", "/")
        text = source

    tree = ast.parse(text, filename=path_str)
    lines = text.splitlines()
    findings: list[Finding] = []
    seen: set[tuple[str, int, int]] = set()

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
        owner, name = _call_name(node)

        # CE-MCP-SHELL-001
        if (owner == "os" and name in {"system", "popen"}) or (
            owner == "commands" and name in {"getoutput", "getstatusoutput"}
        ):
            add("CE-MCP-SHELL-001", node, f"Avoid shell execution via {owner}.{name}().")

        # CE-MCP-SHELL-002
        if (owner == "subprocess" and name in _SUBPROCESS_FUNCS) or name == "create_subprocess_shell":
            if name == "create_subprocess_shell" or _has_keyword_true(node, "shell"):
                add(
                    "CE-MCP-SHELL-002",
                    node,
                    f"Avoid shell execution via {name}() with shell=True.",
                )

        # CE-MCP-EXEC-001
        if owner is None and name in {"eval", "exec"}:
            add("CE-MCP-EXEC-001", node, f"Avoid dynamic code execution via {name}().")
        elif owner is None and name == "compile":
            mode_val = None
            if len(node.args) >= 3 and isinstance(node.args[2], ast.Constant):
                mode_val = node.args[2].value
            for kw in node.keywords:
                if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                    mode_val = kw.value.value
            if mode_val in {"exec", "eval", "single"}:
                add("CE-MCP-EXEC-001", node, f"Avoid dynamic compile(..., mode={mode_val!r}).")

        # CE-MCP-ARG-001
        if owner == "subprocess" and name in _SUBPROCESS_FUNCS and node.args:
            cmd_names = _collect_names(node.args[0])
            raw_hits = sorted(cmd_names & _RAW_ARG_NAMES)
            if raw_hits and not (func_ctx and _func_contains_call(func_ctx, _ARG_VALIDATION_FUNCS)):
                add(
                    "CE-MCP-ARG-001",
                    node,
                    f"Unvalidated argument pass-through ({', '.join(raw_hits)}) to subprocess.{name}().",
                )

        # CE-MCP-AUTH-001: wildcard host binding
        if name in {"run", "HTTPServer", "ThreadingHTTPServer"}:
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

        # CE-MCP-PATH-001: unconfined file operations inside a function
        if func_ctx is not None:
            params = _func_param_names(func_ctx)
            is_file_op = (
                (owner is None and name == "open")
                or (owner == "os" and name in _FILE_OPS_OS)
                or (owner == "shutil" and name in _FILE_OPS_SHUTIL)
                or (isinstance(node.func, ast.Attribute) and name in _FILE_OPS_METHOD)
            )
            if is_file_op:
                confined = _func_contains_call(func_ctx, _PATH_CONFINEMENT_FUNCS)
                if not confined:
                    arg_names = _collect_names(node.args[0]) if node.args else set()
                    if isinstance(node.func, ast.Attribute) and name in _FILE_OPS_METHOD:
                        arg_names |= _collect_names(node.func.value)
                    tainted = sorted(arg_names & params)
                    if tainted:
                        add(
                            "CE-MCP-PATH-001",
                            node,
                            f"File operation {name}() uses unconfined parameter(s): {', '.join(tainted)}.",
                        )

    def walk(node: ast.AST, func_ctx: ast.FunctionDef | ast.AsyncFunctionDef | None) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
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
        exe_key = executable if executable in self.allowed_executables else Path(executable).name
        if exe_key not in self.allowed_executables:
            raise PermissionError(f"Executable not allowlisted: {executable}")

        if self._per_exe_flags is not None:
            allowed = self._per_exe_flags.get(exe_key, frozenset())
        else:
            allowed = self._global_flags or frozenset()

        argv: list[str] = [executable]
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
        popen_kwargs: dict[str, Any] = {
            "shell": False,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "cwd": str(cwd) if cwd is not None else None,
            "env": dict(env) if env is not None else None,
        }
        if os.name == "posix":
            popen_kwargs["start_new_session"] = True
        elif hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP

        proc = subprocess.Popen(argv, **popen_kwargs)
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
            proc.wait(timeout=5.0)

        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)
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
            try:
                subprocess.run(  # nosec B603 - fixed argv, no shell
                    ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5.0,
                    check=False,
                )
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
        if max_entries <= 0 or max_bytes <= 0 or default_ttl_seconds <= 0:
            raise ValueError("max_entries, max_bytes, and default_ttl_seconds must be positive")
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
        now = self._clock()
        with self._lock:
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
        if ttl <= 0:
            self.delete(key)
            return False
        size = self._estimate_size(value) if size_bytes is None else int(size_bytes)
        if size > self._max_bytes:
            return False
        now = self._clock()
        with self._lock:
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
        now = self._clock()
        with self._lock:
            self._evict_expired(now)
            return {
                "entries": len(self._entries),
                "total_bytes": self._total_bytes,
                "max_entries": self._max_entries,
                "max_bytes": self._max_bytes,
            }


def resolve_confined_path(root: str | Path, candidate: str | Path) -> Path:
    """Resolve candidate strictly inside root; raise ValueError on escape."""
    cand_str = str(candidate)
    if not cand_str or "\x00" in cand_str or "\x00" in str(root):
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
            files.extend(sorted(p.rglob("*.py")))
        elif p.suffix == ".py":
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
    for path in py_files:
        all_findings.extend(scan_python_tool_server(path))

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
